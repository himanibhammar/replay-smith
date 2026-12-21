"""Prompt 26 Task 3/4: hard total deadline, infra classification, no retry, partial output, option pass-through."""

import asyncio
import time

import pytest

from apps.backend.tests._fake_ollama import DIGEST, FakeOllama
from replaysmith.engine.repair.provider.client import InfrastructureError, InfrastructureTimeout, ProviderTimeoutError
from replaysmith.engine.repair.provider.models import LLMMessage, LLMRole, ProviderConfig
from replaysmith.engine.repair.provider.ollama_client import OllamaClient

MODEL = "qwen2.5-coder:7b-instruct"
MSG = [LLMMessage(role=LLMRole.USER, content="hi")]


def _client(url: str, *, deadline: float = 1.5, seed=None, **kw) -> OllamaClient:
    c = OllamaClient(ProviderConfig(provider_name="ollama", base_url=url, model_name=MODEL, seed=seed, **kw))
    c.timeout_seconds = deadline  # below ProviderConfig's 5 s floor, for fast tests
    return c


async def test_p26_deadline_respected_and_classified_infrastructure():
    with FakeOllama(MODEL, "slow") as srv:
        c = _client(srv.url, deadline=1.5)
        t0 = time.monotonic()
        with pytest.raises(InfrastructureTimeout) as ei:
            await c.generate(MSG)
        elapsed = time.monotonic() - t0
    exc = ei.value
    # Tolerance applies to the deadline itself (health check / client construction are outside it).
    assert 1.5 <= exc.wall_elapsed_seconds < 1.5 + 0.75
    assert elapsed < 1.5 + 4.0
    assert isinstance(exc, InfrastructureError) and isinstance(exc, ProviderTimeoutError)
    assert exc.kind == "INFRASTRUCTURE_TIMEOUT"
    assert exc.deadline_seconds == 1.5
    assert exc.suspected_system_suspend is False


async def test_p26_partial_output_recorded_on_timeout():
    with FakeOllama(MODEL, "slow") as srv:
        with pytest.raises(InfrastructureTimeout) as ei:
            await _client(srv.url, deadline=1.5).generate(MSG)
    assert ei.value.partial_output == "partial"


async def test_p26_no_retry_after_timeout():
    with FakeOllama(MODEL, "slow") as srv:
        with pytest.raises(InfrastructureTimeout):
            # Margin: on loaded/slow-localhost machines connection setup alone can take ~1 s, so a 1.0 s
            # deadline may expire before the request reaches the server (observed: 0 requests recorded).
            await _client(srv.url, deadline=3.0).generate(MSG)
        await asyncio.sleep(1.5)  # a retry would have shown up by now
        assert len(srv.chat_requests) == 1


async def test_p26_steady_trickle_cannot_evade_total_deadline():
    """Per-read timeouts reset on every chunk; the total deadline must not."""
    with FakeOllama(MODEL, "trickle") as srv:
        c = _client(srv.url, deadline=2.0)
        t0 = time.monotonic()
        with pytest.raises(InfrastructureTimeout) as ei:
            await c.generate(MSG)
        elapsed = time.monotonic() - t0
    assert 2.0 <= ei.value.wall_elapsed_seconds < 2.75
    assert elapsed < 6.0
    assert ei.value.partial_output.startswith("partial.")


async def test_p26_system_suspend_wall_clock_jump_triggers_deadline():
    """Simulate laptop sleep: wall clock jumps, monotonic clock does not (the Prompt 25 Ep2 failure mode)."""
    with FakeOllama(MODEL, "slow") as srv:
        c = _client(srv.url, deadline=600.0)
        real = time.time
        base = real()
        calls = {"n": 0}

        def jumping_wall() -> float:
            calls["n"] += 1
            return base + (1900.0 if calls["n"] > 6 else 0.0) + (real() - base)

        c._wall_clock = jumping_wall
        t0 = time.monotonic()
        with pytest.raises(InfrastructureTimeout) as ei:
            await c.generate(MSG)
        assert time.monotonic() - t0 < 12.0  # fired promptly, not after 600 s of monotonic time
    assert ei.value.wall_elapsed_seconds >= 600.0
    assert ei.value.monotonic_elapsed_seconds < 10.0
    assert ei.value.suspected_system_suspend is True
    assert len(srv.chat_requests) == 1


async def test_p26_ok_path_streams_and_returns_usage():
    with FakeOllama(MODEL, "ok") as srv:
        resp = await _client(srv.url, deadline=5).generate(MSG)
    assert resp.content == "partial!"
    assert resp.usage.prompt_tokens == 7 and resp.usage.completion_tokens == 3
    assert resp.model == MODEL


async def test_p26_options_actually_sent_over_the_wire():
    with FakeOllama(MODEL, "ok") as srv:
        c = _client(srv.url, deadline=5, seed=424242, temperature=0.0, context_length=8192)
        await c.generate(MSG, max_tokens=64)
        opts = srv.chat_requests[0]["options"]
    assert opts["seed"] == 424242
    assert opts["temperature"] == 0.0
    assert opts["num_ctx"] == 8192
    assert opts["num_predict"] == 64
    assert c.last_request_options == opts


async def test_p26_seed_omitted_when_unset_and_server_version_readable():
    with FakeOllama(MODEL, "ok") as srv:
        c = _client(srv.url, deadline=5)
        await c.generate(MSG)
        assert "seed" not in srv.chat_requests[0]["options"]
        assert await c.get_server_version() == "0.0.0-fake"
        h = await c.health_check()
    assert h.details["digest"] == DIGEST


async def test_p26_runner_records_timeout_as_infrastructure_with_partial_output(tmp_path):
    from pathlib import Path

    from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
    from replaysmith.engine.repair.diagnostic import (
        DiagnosticRunOutcome,
        DiagnosticV22Runner,
        load_frozen_prompt20_context,
    )
    from replaysmith.engine.repair.diagnostic.protocol_v22 import build_v22_protocol_prompts

    repo = Path(__file__).resolve().parents[3]
    frozen = load_frozen_prompt20_context(repo)
    store = WorkflowArtifactStore(base_dir=tmp_path / "storage" / "workflows")
    runner = DiagnosticV22Runner(artifact_store=store, repo_root=repo, frozen_context=frozen)
    with FakeOllama(MODEL, "slow") as srv:
        man = await runner.run_single_episode(
            suite_id="s", execution_order=1, attempt_number=1, random_seed=1, model_identifier=MODEL,
            prompt_payload=build_v22_protocol_prompts(frozen), generation_params={},
            client=_client(srv.url, deadline=1.5),
        )
        assert len(srv.chat_requests) == 1
    assert man.outcome == DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE
    assert man.infrastructure_failure_kind == "INFRASTRUCTURE_TIMEOUT"
    assert man.partial_output_text == "partial"
    assert man.parse_success is False and man.attribution_categories == []  # not a model/reasoning failure
    assert 1.5 <= man.wall_elapsed_seconds < 2.25


async def test_p26_runner_manifest_records_seed_options_digest_version(tmp_path):
    from pathlib import Path

    from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
    from replaysmith.engine.repair.diagnostic import DiagnosticV22Runner, load_frozen_prompt20_context
    from replaysmith.engine.repair.diagnostic.protocol_v22 import build_v22_protocol_prompts
    from replaysmith.engine.repair.diagnostic.runner import _build_default_ollama_client

    repo = Path(__file__).resolve().parents[3]
    frozen = load_frozen_prompt20_context(repo)
    runner = DiagnosticV22Runner(
        artifact_store=WorkflowArtifactStore(base_dir=tmp_path / "storage" / "workflows"),
        repo_root=repo, frozen_context=frozen,
    )
    with FakeOllama(MODEL, "ok") as srv:
        man = await runner.run_single_episode(
            suite_id="s", execution_order=1, attempt_number=3, random_seed=20261125, model_identifier=MODEL,
            prompt_payload=build_v22_protocol_prompts(frozen),
            generation_params={"base_url": srv.url, "temperature": 0.2, "max_output_tokens": 77, "context_length": 4096},
            client=None,  # use the default factory so config -> wire pass-through is exercised end to end
        )
        wire = srv.chat_requests[0]["options"]
    assert man.sampling_seed == 20261125 + 3
    assert wire["seed"] == man.sampling_seed
    assert man.options_sent == wire
    assert wire["temperature"] == 0.2 and wire["num_ctx"] == 4096 and wire["num_predict"] == 77
    assert man.model_digest == DIGEST
    assert man.ollama_version == "0.0.0-fake"
    assert man.generation_params["seed"] == man.sampling_seed
