"""Producer-consumer correlation engine for HTTP workflows."""

from collections import defaultdict
from typing import Dict, List, Set, Tuple

from replaysmith.engine.rebinding.correlation.confidence import (
    is_ignorable_value,
    score_dependency,
)
from replaysmith.engine.rebinding.models.dependency import (
    DependencyClassification,
    ValueDependency,
)
from replaysmith.engine.rebinding.models.dynamic_value import (
    DynamicValue,
    SensitivityClassification,
    ValueType,
)
from replaysmith.engine.rebinding.models.value_reference import ValueReference
from replaysmith.engine.rebinding.rebinding.placeholder_manager import PlaceholderManager


class CorrelationEngine:
    """Discovers dynamic producer-consumer value relationships across recorded workflow interactions."""

    @classmethod
    def correlate(
        cls,
        produced_values: List[DynamicValue],
        consumed_values: List[DynamicValue],
    ) -> Tuple[List[ValueDependency], List[DynamicValue]]:
        """
        Match produced values from responses against consumed values in subsequent requests.

        Returns:
            Tuple of (dependencies, unresolved_consumed_values)
        """
        dependencies: List[ValueDependency] = []
        unresolved: List[DynamicValue] = []

        # Index produced values by value string (and pseudonym hash for cross-category tokens)
        producers_by_value: Dict[str, List[DynamicValue]] = defaultdict(list)
        for prod in produced_values:
            val_str = prod.extracted_value
            if not is_ignorable_value(val_str):
                producers_by_value[val_str].append(prod)
                if val_str.startswith("PSEUDO_") and len(val_str.split("_")[-1]) >= 8:
                    pseudo_hash_key = f"PSEUDO_HASH_{val_str.split('_')[-1]}"
                    producers_by_value[pseudo_hash_key].append(prod)

        # Track which consumers found at least one confirmed producer
        for consumer in consumed_values:
            val_str = consumer.extracted_value
            if is_ignorable_value(val_str):
                continue

            # Candidate producers must strictly precede the consumer in sequence order
            matched_candidates = producers_by_value.get(val_str, [])
            if not matched_candidates and val_str.startswith("PSEUDO_") and len(val_str.split("_")[-1]) >= 8:
                pseudo_hash_key = f"PSEUDO_HASH_{val_str.split('_')[-1]}"
                matched_candidates = producers_by_value.get(pseudo_hash_key, [])

            candidates = [
                p
                for p in matched_candidates
                if p.sequence_index < consumer.sequence_index
            ]

            if not candidates:
                # Value was consumed without any prior producer in the workflow
                # Check if it is a sensitive pseudonym / credential requiring a {{secret.*}} binding
                if (
                    consumer.sensitivity in (SensitivityClassification.PSEUDONYMIZED_SECRET, SensitivityClassification.SENSITIVE_PROTECTED)
                    or consumer.extracted_value.startswith("PSEUDO_PASSWORD_")
                    or consumer.extracted_value.startswith("PSEUDO_API_KEY_")
                ):
                    secret_key = (
                        consumer.original_location.header_name
                        or consumer.original_location.cookie_name
                        or (consumer.original_location.path or "").strip("#/").split("/")[-1]
                        or "secret"
                    ).lower().replace("-", "_")
                    placeholder = PlaceholderManager.generate_placeholder(
                        producer=consumer,
                        secret_alias=secret_key,
                    )
                    dep = ValueDependency(
                        producer_interaction_id=consumer.interaction_id,
                        consumer_interaction_id=consumer.interaction_id,
                        producer_sequence_index=consumer.sequence_index,
                        consumer_sequence_index=consumer.sequence_index,
                        producer_reference=consumer.original_location,
                        consumer_reference=consumer.original_location,
                        matching_method="secret_provider",
                        confidence_score=1.0,
                        is_confirmed=True,
                        classification=DependencyClassification.PROTECTED_CREDENTIAL,
                        placeholder=placeholder,
                        matched_value_preview="[PROTECTED_SECRET]",
                        evidence=["External credential input mapped to secret placeholder"],
                    )
                    dependencies.append(dep)
                elif consumer.value_type in (
                    ValueType.UUID,
                    ValueType.TOKEN,
                    ValueType.SESSION_IDENTIFIER,
                    ValueType.IDENTIFIER,
                    ValueType.COOKIE,
                ):
                    unresolved.append(consumer)
                continue

            num_candidates = len(candidates)

            # Generate dependency edge for each candidate producer
            for producer in candidates:
                score, classification, is_confirmed, evidence = score_dependency(
                    producer=producer,
                    consumer=consumer,
                    candidate_producers_count=num_candidates,
                )

                placeholder = PlaceholderManager.generate_placeholder(producer)

                # Diagnostic preview
                if producer.sensitivity == SensitivityClassification.PSEUDONYMIZED_SECRET:
                    preview = "[PROTECTED_SECRET]"
                else:
                    preview = (
                        val_str
                        if len(val_str) <= 32
                        else f"{val_str[:29]}..."
                    )

                method = (
                    "exact_pseudonym_match"
                    if classification == DependencyClassification.PROTECTED_CREDENTIAL
                    else f"{producer.extraction_method}_to_{consumer.extraction_method}"
                )

                dep = ValueDependency(
                    producer_interaction_id=producer.interaction_id,
                    consumer_interaction_id=consumer.interaction_id,
                    producer_sequence_index=producer.sequence_index,
                    consumer_sequence_index=consumer.sequence_index,
                    producer_reference=producer.original_location,
                    consumer_reference=consumer.original_location,
                    matching_method=method,
                    confidence_score=score,
                    evidence=evidence,
                    classification=classification,
                    is_confirmed=is_confirmed,
                    placeholder=placeholder,
                    matched_value_preview=preview,
                )
                dependencies.append(dep)

        return dependencies, unresolved
