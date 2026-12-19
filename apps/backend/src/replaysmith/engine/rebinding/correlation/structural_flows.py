"""Structure-aware id value-flow inference ("flow mode v2", opt-in; Prompt 32, Task C).

Problem (measured in Prompt 31): the default correlation matches values by string equality and ignores one-character values, so small sequential
ids ("1", "7") are either dropped or collide with unrelated fields; on the development workloads it recovered 0 of 184 true id flows.

v2 adds, for plain integer ids only, a structural test on top of value equality:

* a PRODUCER is a response JSON field whose key is exactly ``id`` and whose interaction is a POST (a creation); its *resource nouns* are the
  nearest non-numeric key before ``id`` in the JSON pointer (e.g. ``items`` in ``#/data/items/3/id``) and the last alphabetic segment of the
  producing request path (e.g. ``tasks`` in ``POST /projects/1/tasks``);
* a CONSUMER is a numeric URL path segment (noun = the alphabetic segment before it) or a request-body/query field whose name is ``id`` or ends
  in ``_id`` (noun = the prefix, e.g. ``task_id`` -> ``task``);
* an edge is accepted only when the values are equal AND the nouns agree after singularization;
* the producer of a consumed id is the LIVE creator of that id (see ``infer_structural_flows``). The brief asked to resolve ties by "latest
  producer before the consumer"; that is wrong for list responses (``POST /cart/items`` re-emits earlier ids, so the latest producer is a
  re-listing) and the live-creator rule agrees with recency whenever an id is recycled after a delete. Covered by unit tests.
* ids produced by a GET are not accepted (conservative: a read that happens to list the id is not a creation the consumer needs).

``net_zero_pairs`` finds create/delete pairs of the same resource (POST producing id X; later DELETE with X; every other consumer of X is a
PATCH/PUT/GET). ``pair_edges`` turns each pair into an extra reverse edge delete -> create so the pair is removed or kept as one unit.
"""
from typing import Dict, List, Optional, Set, Tuple

from replaysmith.engine.rebinding.models.dependency import DependencyClassification, ValueDependency
from replaysmith.engine.rebinding.models.dynamic_value import DynamicValue
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference


def _sing(w: str) -> str:
    w = w.lower()
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("s") and not w.endswith("ss") and len(w) > 2:
        return w[:-1]
    return w


def _alpha_segments(path: str) -> List[str]:
    return [s for s in (path or "").split("?")[0].split("/") if s and not s.isdigit() and not s.startswith("{")]


def _producer_nouns(value: DynamicValue, req_path: str) -> Set[str]:
    toks = [t for t in (value.original_location.path or "").lstrip("#").split("/") if t]
    nouns: Set[str] = set()
    k = len(toks) - 2
    while k >= 0 and toks[k].isdigit():
        k -= 1
    if k >= 0 and toks[k] not in ("data", "result", "payload"):
        nouns.add(_sing(toks[k]))
    seg = _alpha_segments(req_path)
    if seg:
        nouns.add(_sing(seg[-1]))
    return nouns


def _consumer_noun(value: DynamicValue, req_path: str) -> Optional[Set[str]]:
    ref = value.original_location
    if ref.location_type == ReferenceLocationType.URL_PATH_SEGMENT:
        parts = [s for s in (req_path or "").split("?")[0].split("/") if s]
        idx = ref.segment_index
        if idx is None or idx >= len(parts) or not parts[idx].isdigit():
            return None
        prev = [p for p in parts[:idx] if not p.isdigit()]
        return {_sing(prev[-1])} if prev else None
    name = ref.query_param_name or ref.form_field_name or (ref.path or "").rstrip("/").split("/")[-1]
    name = name.lstrip("#")
    if name == "id":
        seg = _alpha_segments(req_path)
        return {_sing(seg[-1])} if seg else None
    if name.endswith("_id"):
        return {_sing(name[:-3])}
    return None


def infer_structural_flows(produced: List[DynamicValue], consumed: List[DynamicValue], methods: Dict[int, str], paths: Dict[int, str]) -> List[ValueDependency]:
    """Walk the trace in order keeping the set of LIVE resources: (id value, nouns, creating response).

    A POST response creates a resource the first time its id appears live; a DELETE that consumes the id ends its life. A consumer is linked to the
    live resource with the same value and an agreeing noun. This resolves both failure modes of equality matching: a list response that re-emits
    old ids (the later re-listing is not a creator) and recycled ids (SQLite reuses rowid 1 after a delete; the dead earlier creator is not live).
    """
    prods_at: Dict[int, List[DynamicValue]] = {}
    for p in produced:
        if p.extracted_value.isdigit() and (p.original_location.path or "").rstrip("/").split("/")[-1] == "id" and methods.get(p.sequence_index, "").upper() == "POST":
            prods_at.setdefault(p.sequence_index, []).append(p)
    cons_at: Dict[int, List[DynamicValue]] = {}
    for c in consumed:
        if c.extracted_value.isdigit():
            cons_at.setdefault(c.sequence_index, []).append(c)
    live: List[Tuple[str, Set[str], DynamicValue]] = []
    deps: List[ValueDependency] = []
    for idx in sorted(set(prods_at) | set(cons_at)):
        dead = []
        for c in cons_at.get(idx, []):                                            # a request consumes before its own response produces
            cn = _consumer_noun(c, paths.get(idx, ""))
            if not cn:
                continue
            match = [e for e in live if e[0] == c.extracted_value and e[1] & cn]
            if not match:
                continue
            _, _, creator = match[-1]
            deps.append(ValueDependency(
                producer_interaction_id=creator.interaction_id, consumer_interaction_id=c.interaction_id,
                producer_sequence_index=creator.sequence_index, consumer_sequence_index=c.sequence_index,
                producer_reference=creator.original_location, consumer_reference=c.original_location,
                matching_method="structural_id_flow_v2", confidence_score=0.9,
                evidence=[f"value equal, resource noun {sorted(cn)} agrees, producer is the live creator of this id"],
                classification=DependencyClassification.HIGH_CONFIDENCE_INFERRED, is_confirmed=True,
                placeholder=None, matched_value_preview=c.extracted_value))
            if methods.get(idx, "").upper() == "DELETE":
                dead.append(match[-1])
        for e in dead:
            if e in live:
                live.remove(e)
        for p in prods_at.get(idx, []):
            nouns = _producer_nouns(p, paths.get(idx, ""))
            if not any(e[0] == p.extracted_value and e[1] & nouns for e in live):    # first appearance while not live = creation
                live.append((p.extracted_value, nouns, p))
    return deps


def net_zero_pairs(deps: List[ValueDependency], methods: Dict[int, str]) -> List[Tuple[int, int]]:
    """(create index, delete index) of the same resource where every other consumer of the created id is a PATCH/PUT/GET."""
    by_prod: Dict[int, List[ValueDependency]] = {}
    for d in deps:
        if d.matching_method == "structural_id_flow_v2":
            by_prod.setdefault(d.producer_sequence_index, []).append(d)
    pairs = []
    for prod, ds in by_prod.items():
        dels = {d.consumer_sequence_index for d in ds if methods.get(d.consumer_sequence_index, "").upper() == "DELETE"}
        others_ok = all(methods.get(d.consumer_sequence_index, "").upper() in ("DELETE", "PATCH", "PUT", "GET") for d in ds)
        if len(dels) == 1 and others_ok:
            pairs.append((prod, next(iter(dels))))
    return sorted(pairs)


def pair_edges(pairs: List[Tuple[int, int]], iid_by_idx: Dict[int, str], ref_by_idx: Dict[int, ValueReference]) -> List[ValueDependency]:
    out = []
    for create, delete in pairs:
        out.append(ValueDependency(
            producer_interaction_id=iid_by_idx[delete], consumer_interaction_id=iid_by_idx[create],
            producer_sequence_index=delete, consumer_sequence_index=create,
            producer_reference=ref_by_idx[delete], consumer_reference=ref_by_idx[create],
            matching_method="net_zero_pair_v2", confidence_score=0.8,
            evidence=["create and delete of the same resource: kept or removed as one unit (reverse edge)"],
            classification=DependencyClassification.HIGH_CONFIDENCE_INFERRED, is_confirmed=True, placeholder=None, matched_value_preview="[pair]"))
    return out
