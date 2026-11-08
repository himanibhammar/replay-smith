"""Unit and security configuration tests for Docker execution sandbox."""

from pathlib import Path
import pytest

from replaysmith.engine.repair.sandbox.docker_sandbox import (
    DockerExecutionSandbox,
    DockerSandboxConfig,
    DockerSandboxResult,
)


def test_docker_sandbox_config_defaults():
    cfg = DockerSandboxConfig()
    assert cfg.user == "1000:1000"
    assert cfg.no_new_privileges is True
    assert "ALL" in cfg.drop_capabilities
    assert cfg.read_only_source is True
    assert cfg.cpu_limit == "2.0"
    assert cfg.memory_limit == "1g"
    assert cfg.pids_limit == 100
    assert cfg.network_name == "replaysmith_sandbox_net"


def test_docker_sandbox_validates_workspace_path(tmp_path):
    sandbox = DockerExecutionSandbox()

    # Valid temp directory inside tmp_path
    safe_dir = tmp_path / "candidate_ws"
    safe_dir.mkdir()
    validated = sandbox.validate_workspace_path(safe_dir)
    assert validated == safe_dir.resolve()

    # Prohibited root directory
    with pytest.raises(ValueError):
        sandbox.validate_workspace_path(Path("/"))


def test_docker_sandbox_handles_docker_unavailable(monkeypatch):
    # Simulate environment where Docker is unavailable
    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: False))
    sandbox = DockerExecutionSandbox()
    assert not sandbox.is_docker_available()

    import asyncio
    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(sandbox.start_candidate_server(Path("dummy/path")))
    assert "SANDBOX_UNAVAILABLE" in str(exc_info.value)

