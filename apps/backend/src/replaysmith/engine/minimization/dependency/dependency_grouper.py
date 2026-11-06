"""Dependency-aware candidate grouping and transitive closure analysis."""

from collections import defaultdict
import logging
from typing import Dict, List, Optional, Set, Tuple

from replaysmith.engine.rebinding.models.value_graph import WorkflowValueGraph

logger = logging.getLogger("replaysmith.minimization.dependency")


class DependencyGrouper:
    """
    Analyzes WorkflowValueGraph dependency edges to identify producer-consumer closures,
    orphan consumer hazards, and atomic candidate grouping for minimization.
    """

    def __init__(self, value_graph: Optional[WorkflowValueGraph] = None) -> None:
        self.value_graph = value_graph
        self.producers_by_consumer: Dict[str, Set[str]] = defaultdict(set)
        self.consumers_by_producer: Dict[str, Set[str]] = defaultdict(set)
        self._build_dependency_maps()

    def _build_dependency_maps(self) -> None:
        if not self.value_graph:
            return
        for dep in self.value_graph.dependencies:
            # Only confirmed dependencies establish mandatory producer-consumer relationships.
            # Ambiguous candidates and unconfirmed inferred edges are not hard constraints.
            if not dep.is_confirmed:
                continue
            # Self-dependencies (e.g. login password) do not establish cross-interaction dependencies
            if dep.producer_interaction_id == dep.consumer_interaction_id:
                continue
            self.producers_by_consumer[dep.consumer_interaction_id].add(dep.producer_interaction_id)
            self.consumers_by_producer[dep.producer_interaction_id].add(dep.consumer_interaction_id)

    def get_producers(self, interaction_id: str) -> Set[str]:
        """Direct producers required by interaction_id."""
        return set(self.producers_by_consumer.get(interaction_id, set()))

    def get_consumers(self, interaction_id: str) -> Set[str]:
        """Direct consumers depending on interaction_id."""
        return set(self.consumers_by_producer.get(interaction_id, set()))

    def get_transitive_producers(self, interaction_id: str) -> Set[str]:
        """All transitive upstream producers required by interaction_id."""
        visited: Set[str] = set()
        queue = list(self.get_producers(interaction_id))
        while queue:
            curr = queue.pop(0)
            if curr not in visited:
                visited.add(curr)
                queue.extend(self.get_producers(curr) - visited)
        return visited

    def get_transitive_consumers(self, interaction_id: str) -> Set[str]:
        """All transitive downstream consumers that depend on interaction_id."""
        visited: Set[str] = set()
        queue = list(self.get_consumers(interaction_id))
        while queue:
            curr = queue.pop(0)
            if curr not in visited:
                visited.add(curr)
                queue.extend(self.get_consumers(curr) - visited)
        return visited

    def close_removal_set(self, proposed_removed_ids: Set[str]) -> Set[str]:
        """
        Dependency closure expansion for removals:
        If an interaction is removed, all of its downstream consumers must also be removed
        to prevent leaving un-resolvable orphan references in the retained workflow.
        """
        expanded: Set[str] = set(proposed_removed_ids)
        queue = list(proposed_removed_ids)
        while queue:
            curr = queue.pop(0)
            consumers = self.get_consumers(curr)
            for c in consumers:
                if c not in expanded:
                    expanded.add(c)
                    queue.append(c)
        return expanded

    def validate_dependency_closure(
        self,
        retained_ids: Set[str],
    ) -> Tuple[bool, List[str]]:
        """
        Verify whether the retained set is closed under producer dependencies.
        Returns (True, []) if every retained interaction has all its required producers
        also in retained_ids, or (False, violations) if orphan consumers exist.
        """
        violations: List[str] = []
        for consumer_id in retained_ids:
            required_producers = self.get_producers(consumer_id)
            missing = required_producers - retained_ids
            if missing:
                violations.append(
                    f"Interaction '{consumer_id}' requires missing producers: {sorted(missing)}"
                )
        return len(violations) == 0, violations

    def partition_into_dependency_groups(
        self,
        available_ids: List[str],
        max_groups: int = 2,
    ) -> List[List[str]]:
        """
        Group interaction IDs respecting dependency clustering where possible.
        Leaf nodes (no consumers) are grouped together first.
        """
        if not available_ids:
            return []
        if len(available_ids) <= max_groups:
            return [[iid] for iid in available_ids]

        # Separate leaves (interactions with no consumers among available_ids)
        available_set = set(available_ids)
        leaves: List[str] = []
        non_leaves: List[str] = []

        for iid in available_ids:
            active_consumers = self.get_consumers(iid) & available_set
            if not active_consumers:
                leaves.append(iid)
            else:
                non_leaves.append(iid)

        # If we have leaves, they form the first partition(s)
        groups: List[List[str]] = []
        if leaves and max_groups >= 2:
            groups.append(leaves)
            groups.append(non_leaves)
        else:
            # Fall back to equal chunking
            k, m = divmod(len(available_ids), max_groups)
            groups = [
                available_ids[i * k + min(i, m) : (i + 1) * k + min(i + 1, m)]
                for i in range(max_groups)
            ]

        return [g for g in groups if g]

