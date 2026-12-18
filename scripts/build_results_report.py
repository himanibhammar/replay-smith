"""Build tables (Markdown, CSV, LaTeX) and figures (PDF+PNG) from STORED result files only.

Every output is derived from a file whose SHA-256 is recorded in report_manifest.json. A source that does not exist yet produces a clearly
marked PENDING placeholder, never zeros. Real-repair results do not exist and are always PENDING.
Usage: python scripts/build_results_report.py [--out storage/research/report] [--copy-to-paper]
"""
import argparse
import csv
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S = {  # logical name -> stored source
    "minimization_summary": "storage/research/minimization_comparison/summary.json",
    "minimization_results": "storage/research/minimization_comparison/results.jsonl",
    "taskboard_pipeline": "storage/research/taskboard/pipeline_summary.json",
    "http_class": "storage/research/http_class_improvement/summary.json",
    "validation_engine": "storage/benchmarks/ground_truth/engine_results.json",
    "evidence_sizes": "storage/benchmarks/ablation_specs_27d/manifest.json",
    "evidence_validity": "docs/research/evidence_validity_v2.json",
    "demoshop_bug002": "storage/benchmarks/ground_truth/BUG-002/pipeline_results_27d.json",
    "demoshop_bug003": "storage/benchmarks/ground_truth/BUG-003/pipeline_results_27d.json",
}
OKABE = {"replaydd": "#0072B2", "ddmin": "#E69F00", "probdd": "#009E73", "cdd_lite": "#CC79A7"}
ALGOS = ["replaydd", "ddmin", "probdd", "cdd_lite"]
PENDING = "PENDING"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def tex_escape(s) -> str:
    return str(s).replace("\\", "\\textbackslash{}").replace("_", "\\_").replace("%", "\\%").replace("&", "\\&").replace("#", "\\#")


def write_table(out: Path, name: str, title: str, header: list, rows: list, source_keys: list, manifest: dict, note: str = ""):
    (out / f"{name}.csv").write_text("\n".join([",".join(map(str, header))] + [",".join('"%s"' % str(c).replace('"', "'") for c in r) for r in rows]) + "\n", encoding="utf-8")
    md = [f"### {title}", ""] + (["> " + note, ""] if note else []) + ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + ["| " + " | ".join(map(str, r)) + " |" for r in rows]
    (out / f"{name}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    tex = ["\\begin{table}[t]", "\\centering\\small", f"\\caption{{{tex_escape(title)}}}", "\\begin{tabular}{" + "l" * len(header) + "}", "\\toprule",
           " & ".join(tex_escape(h) for h in header) + " \\\\", "\\midrule"] + [" & ".join(tex_escape(c) for c in r) + " \\\\" for r in rows] + ["\\bottomrule", "\\end{tabular}", "\\end{table}"]
    (out / f"{name}.tex").write_text("\n".join(tex) + "\n", encoding="utf-8")
    manifest["outputs"][name] = {"sources": source_keys, "status": "PENDING" if any(str(c) == PENDING for r in rows for c in r) or not rows else "BUILT"}


def pending_table(out, name, title, why, manifest, source_keys):
    write_table(out, name, title, ["status", "reason"], [[PENDING, why]], source_keys, manifest, note="PENDING placeholder: no data behind this table.")


def load(key, manifest):
    p = ROOT / S[key]
    if not p.exists():
        manifest["sources"][key] = {"path": S[key], "exists": False}
        return None
    manifest["sources"][key] = {"path": S[key], "exists": True, "sha256": sha(p)}
    return json.loads(p.read_text(encoding="utf-8")) if p.suffix == ".json" else p


def fig_style(plt):
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 120})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="storage/research/report")
    ap.add_argument("--copy-to-paper", action="store_true")
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"sources": {}, "outputs": {}, "figures": {}, "note": "Real-repair (model) results do not exist; the corresponding table is a PENDING placeholder."}

    # 1. minimization comparison
    ms = load("minimization_summary", manifest)
    if ms:
        rows = []
        for al in ALGOS:
            A, M = ms["algorithms"][al], ms["minimality"][al]
            f = lambda m: f"{A[m]['median']:.1f} [{A[m]['q1']:.1f}, {A[m]['q3']:.1f}]"
            rows.append([al, f("evaluations"), f("dependency_violating"), f("invalid_by_outcome"), f"{A['final_length']['median']:.1f}", f"{M['workflows_verified_1_minimal']}/{M['of']}"])
        write_table(out, "minimization", f"Minimization: median [IQR] per workflow (N={ms['n_workflows_complete']})",
                    ["algorithm", "evaluations", "dependency-violating", "invalid-by-outcome", "final length", "1-minimal verified"], rows, ["minimization_summary"], manifest,
                    note="ReplayDD pins the failing request; the baselines do not (declared confound). probdd = median of 3 reps.")
        prow = []
        for base in ALGOS[1:]:
            for m in ("evaluations", "dependency_violating", "invalid_by_outcome"):
                p = ms["paired"][base][m]
                prow.append([base, m, p["n_pairs"], f"{p['median_diff']:+.1f}", f"{p['replaydd_lower']}/{p['replaydd_higher']}/{p['n_ties']}", f"{p.get('wilcoxon_p', float('nan')):.4f}", f"{p.get('rank_biserial', float('nan')):+.2f}"])
        write_table(out, "minimization_paired", "ReplayDD vs baseline: paired Wilcoxon (descriptive)", ["baseline", "metric", "N", "median diff (RDD-base)", "lower/higher/tie", "p", "rank-biserial"], prow, ["minimization_summary"], manifest)
    else:
        pending_table(out, "minimization", "Minimization comparison", "minimization summary.json not produced yet", manifest, ["minimization_summary"])

    # 2. pipeline-stage success DemoShop vs TaskBoard
    rows, pend = [], False
    for key, bug in (("demoshop_bug002", "BUG-002"), ("demoshop_bug003", "BUG-003")):
        d = load(key, manifest)
        if d:
            rows.append(["DemoShop", bug, d["reproduction"]["assessment"], d["replaydd"]["status"], f"{d['replaydd']['original']}->{d['replaydd']['minimized']}", str(d["necessity"]["distribution"].get("TRIGGER", 0)),
                         d["synthesis"]["verification"], f"{d['localization']['tie_aware'].get('rank_interval') or 'not ranked'}"])
    tb = load("taskboard_pipeline", manifest)
    if tb:
        for bug, v in tb["per_bug"].items():
            rows.append(["TaskBoard", bug, f"{v['stages']['replay']['ok']}/{v['stages']['replay']['total']}", f"{v['stages']['replaydd']['ok']}/{v['stages']['replaydd']['total']}", v.get("replaydd_reduction", ""),
                         str(v.get("necessity_triggers_found", "")), f"{v['synthesis_discriminating']}/{v['stages']['synthesis']['total']}", str(v.get("localization_rank_interval") or "not ranked")])
    else:
        rows.append(["TaskBoard", "TB-001..003", PENDING, PENDING, PENDING, PENDING, PENDING, PENDING])
    write_table(out, "pipeline_stages", "Pipeline stages: DemoShop vs TaskBoard (counts are workflows ok/total for TaskBoard; single recorded workflow for DemoShop)",
                ["app", "bug", "replay", "ReplayDD", "steps", "triggers found", "visible test discriminates buggy/fixed", "defect rank interval"], rows, ["demoshop_bug002", "demoshop_bug003", "taskboard_pipeline"], manifest)

    # 3. HTTP-class improvement
    hc = load("http_class", manifest)
    if hc:
        loc = [[r["set"], r["bug"], r["mode"], str(r["rank_interval"]), r["tie_group"], r["top_tie_group_size"], r["defect_in_top_tie_group"]] for r in hc["rows"] if r["metric"] == "localization"]
        write_table(out, "http_class_localization", "HTTP-class improvement, localization: old vs new (control-dependence propagation)",
                    ["set", "bug", "mode", "defect rank interval", "defect tie group", "top tie group size", "defect in top tie group"], loc, ["http_class"], manifest)
        nec = []
        for r in hc["rows"]:
            if r["metric"] == "necessity":
                n = r.get("n", 1)
                ti = r["trigger_identified"] if r["set"] == "taskboard" else ("yes" if r["trigger_identified"] else "no")
                nec.append([r["set"], r["bug"], r["mode"], n, ti, r["false_triggers"], r.get("experiments")])
        write_table(out, "http_class_necessity", "HTTP-class improvement, Necessity Map: old vs new (neighbour mutations)",
                    ["set", "bug", "mode", "n", "ground-truth trigger labelled TRIGGER", "false TRIGGER labels", "experiments"], nec, ["http_class"], manifest)
    else:
        pending_table(out, "http_class", "HTTP-class improvement", "http_class_improvement summary.json not produced yet", manifest, ["http_class"])

    # 4. validation / overfitting (27B)
    ve = load("validation_engine", manifest)
    if ve:
        rows = []
        for k, r in ve.items():
            st = {s["name"]: s for s in r["stages"]}
            rows.append([k, "ACCEPT" if r["accepted"] else "REJECT", r["rejected_at"] or "-", st.get("visible_test", {}).get("verdict", "-"), st.get("demoshop_suite", {}).get("verdict", "-"), st.get("heldout_suite", {}).get("verdict", "-"), r["overfit_suspected"]])
        write_table(out, "validation", "Independent validation (host mode, 27B)", ["candidate", "verdict", "rejected at", "visible", "app suite", "held-out", "overfit"], rows, ["validation_engine"], manifest)
    else:
        pending_table(out, "validation", "Independent validation", "engine_results.json missing", manifest, ["validation_engine"])

    # 5. evidence sizes
    es = load("evidence_sizes", manifest)
    if es:
        rows = [[k, v["estimated_tokens"], v["budget"], v["hash"][:12], ", ".join(v["sections"]), "yes" if v.get("dropped") else "no"] for k, v in es.items()]
        write_table(out, "evidence_sizes", "Evidence packages (estimated tokens, chars/4)", ["package", "est. tokens", "budget", "sha256[:12]", "sections", "sections dropped"], rows, ["evidence_sizes"], manifest)
    else:
        pending_table(out, "evidence_sizes", "Evidence packages", "manifest missing", manifest, ["evidence_sizes"])

    # 6. repair ablation: ALWAYS pending
    pending_table(out, "repair_ablation", "Repair ablation C0/C1/C2 (accepted / attempts)", "no model repair has been run; billing and key not set. Do not fill with mock-rehearsal numbers.", manifest, [])

    # figures
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import numpy as np
        fig_style(plt)
        res = load("minimization_results", manifest)
        if res is not None:
            spec = importlib.util.spec_from_file_location("sumn", ROOT / "scripts" / "summarize_minimization_comparison.py")
            mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
            raw = [json.loads(l) for l in res.read_text().splitlines() if l.strip() and '"error"' not in l]
            col = mod.collapse(raw)
            wfs = sorted({k[0] for k in col if all((k[0], al) in col for al in ALGOS)})
            for metric, fname, ylab in (("evaluations", "fig_evaluations", "oracle evaluations per workflow"), ("dependency_violating", "fig_invalid_candidates", "dependency-violating candidates executed")):
                fig, ax = plt.subplots(figsize=(5.2, 3.6))
                data = [[col[(w, al)][metric] for w in wfs] for al in ALGOS]
                bp = ax.boxplot(data, tick_labels=ALGOS, widths=.5, showfliers=False, patch_artist=True)
                for patch, al in zip(bp["boxes"], ALGOS):
                    patch.set_facecolor(OKABE[al]); patch.set_alpha(.35)
                rng = np.random.default_rng(1)
                for i, (al, v) in enumerate(zip(ALGOS, data), 1):
                    ax.scatter(i + rng.uniform(-.12, .12, len(v)), v, s=14, color=OKABE[al], edgecolor="k", linewidths=.4, zorder=3)
                ax.set_ylabel(ylab); ax.set_title(f"N = {len(wfs)} workflows (probdd: median of 3 reps)", fontsize=9)
                fig.tight_layout()
                for ext in ("pdf", "png"):
                    fig.savefig(out / f"{fname}.{ext}")
                plt.close(fig)
                manifest["figures"][fname] = {"sources": ["minimization_results"], "n": len(wfs)}
        # localization rank distribution (DemoShop BUG-001..003 stored; TaskBoard when available)
        ev = load("evidence_validity", manifest)
        items = []
        if ev:
            for b, v in ev.items():
                li = v["localization"]
                items.append((b, li["rank_interval"][0] if li.get("defect_ranked") else None, li["rank_interval"][1] if li.get("defect_ranked") else None))
        if tb:
            for bug, v in tb["per_bug"].items():
                r = v.get("localization_rank_interval")
                items.append((bug, r[0] if r else None, r[1] if r else None))
        if items:
            fig, ax = plt.subplots(figsize=(5.2, 3.2))
            for i, (b, lo, hi) in enumerate(items):
                if lo is None:
                    ax.scatter([0], [i], marker="x", color="#D55E00", zorder=3); ax.text(1, i, "defect not ranked", va="center", fontsize=8)
                else:
                    ax.plot([lo, hi], [i, i], color="#0072B2", lw=5, solid_capstyle="butt"); ax.text(hi + .5, i, f"{lo}-{hi}", va="center", fontsize=8)
            ax.set_yticks(range(len(items))); ax.set_yticklabels([b for b, _, _ in items]); ax.set_xlabel("rank interval of the true defect line (ties give an interval)")
            ax.set_title(f"Localization of the true defect, N = {len(items)} bugs", fontsize=9)
            fig.tight_layout()
            for ext in ("pdf", "png"):
                fig.savefig(out / f"fig_localization_ranks.{ext}")
            plt.close(fig)
            manifest["figures"]["fig_localization_ranks"] = {"sources": ["evidence_validity"] + (["taskboard_pipeline"] if tb else []), "n": len(items)}
    except ImportError as e:
        manifest["figures_error"] = f"matplotlib/numpy missing: {e}"

    (out / "report_manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    pend = [k for k, v in manifest["outputs"].items() if v["status"] == "PENDING"]
    print(f"built {len(manifest['outputs'])} tables ({len(pend)} PENDING: {pend}), {len(manifest['figures'])} figures -> {out}")
    if a.copy_to_paper:
        tdir = ROOT / "paper" / "tables"; tdir.mkdir(parents=True, exist_ok=True)
        for t in manifest["outputs"]:
            shutil.copy2(out / f"{t}.tex", tdir / f"{t}.tex")
        for f in manifest["figures"]:
            shutil.copy2(out / f"{f}.pdf", tdir / f"{f}.pdf")


if __name__ == "__main__":
    main()
