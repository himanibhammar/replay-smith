"""Replay execution context tracking runtime responses, extracted values, and secrets."""

from typing import Any, Dict, List, Optional
from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.replay.executor.secret_provider import InMemorySecretProvider, SecretProvider


class ReplayExecutionContext:
    """Stateful runtime execution context accumulating actual responses during replay."""

    def __init__(
        self,
        replay_id: str,
        workflow_id: str,
        authorized_target_origin: str,
        secret_provider: Optional[SecretProvider] = None,
        secret_bindings: Optional[Dict[str, str]] = None,
    ) -> None:
        self.replay_id = replay_id
        self.workflow_id = workflow_id
        self.authorized_target_origin = authorized_target_origin.strip().rstrip("/")
        self.secret_provider: SecretProvider = secret_provider or InMemorySecretProvider()
        self.secret_bindings: Dict[str, str] = secret_bindings or {}

        # Runtime observed responses indexed by interaction_id and sequence_index
        self._responses_by_id: Dict[str, NormalizedResponse] = {}
        self._responses_by_sequence: Dict[int, NormalizedResponse] = {}

        # Flattened runtime variables (e.g. {"order_id": "ord_123"})
        self._runtime_variables: Dict[str, Any] = {}

        self.current_sequence_index: int = 0
        self.is_cancelled: bool = False
        self.diagnostics: List[str] = []

    def record_response(
        self,
        interaction_id: str,
        sequence_index: int,
        response: NormalizedResponse,
        extracted_values: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Register an actual observed HTTP response and any extracted dynamic values."""
        self._responses_by_id[interaction_id] = response
        self._responses_by_sequence[sequence_index] = response
        if extracted_values:
            self._runtime_variables.update(extracted_values)
        self.current_sequence_index = sequence_index + 1

    def get_response(self, interaction_id: str) -> Optional[NormalizedResponse]:
        """Retrieve observed response by interaction UUID."""
        return self._responses_by_id.get(interaction_id)

    def get_response_by_sequence(self, sequence_index: int) -> Optional[NormalizedResponse]:
        """Retrieve observed response by sequence index."""
        return self._responses_by_sequence.get(sequence_index)

    def build_resolver_context(self) -> Dict[str, Any]:
        """
        Synthesize the runtime context dictionary expected by Prompt 05's ReferenceResolver.

        Format:
            - Producer responses mapped by interaction ID.
            - "responses": dictionary of producer responses.
            - "secrets": dictionary of injected secret credentials.
        """
        # Resolve secrets from provider based on bindings
        injected_secrets: Dict[str, str] = {}
        # 1. First add any bound secrets
        for placeholder_name, provider_key in self.secret_bindings.items():
            val = self.secret_provider.get_secret(provider_key)
            secret_val = val if val is not None else provider_key
            injected_secrets[placeholder_name] = secret_val
            injected_secrets[placeholder_name.lower()] = secret_val

        # 2. Also pass through any directly matching secret keys from in-memory provider if available
        if isinstance(self.secret_provider, InMemorySecretProvider):
            for k, v in self.secret_provider._secrets.items():
                injected_secrets[k] = v

        context: Dict[str, Any] = {
            "responses": self._responses_by_id,
            "secrets": injected_secrets,
            "credentials": injected_secrets,
        }
        # Include responses directly at root level as well
        context.update(self._responses_by_id)
        # Include extracted variables
        context.update(self._runtime_variables)

        return context

    def cancel(self) -> None:
        """Mark context as cancelled to abort further interaction executions."""
        self.is_cancelled = True
        self.diagnostics.append("Replay execution cancelled by operator or timeout.")

    def log_diagnostic(self, message: str) -> None:
        """Record diagnostic trace event."""
        self.diagnostics.append(message)
