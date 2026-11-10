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
    assert cfg.network_name == "replaysmith_repair_internal_net"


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


@pytest.mark.asyncio
async def test_docker_sandbox_live_security_audit(tmp_path):
    if not DockerExecutionSandbox.is_docker_available():
        pytest.skip("Docker daemon not available")

    sandbox = DockerExecutionSandbox()
    audit = await sandbox.verify_security_audit()
    assert audit["docker_available"] is True
    assert audit["network_audit"]["internal"] is True
    assert audit["hardening_policy"]["privileged"] is False
    assert audit["hardening_policy"]["docker_socket_mounted"] is False
    assert audit["hardening_policy"]["readonly_rootfs"] is True
    assert audit["hardening_policy"]["host_fallback_disabled"] is True

    if audit["base_image_present"]:
        src_dir = tmp_path / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        info = await sandbox.start_candidate_server(tmp_path, bug_mode=True)
        try:
            sec = info["security_audit"]
            assert sec["privileged"] is False
            assert sec["readonly_rootfs"] is True
            assert "ALL" in sec["cap_drop"]
            assert any("no-new-privileges" in o for o in sec["security_opt"])
            assert sec["user"] == "1000:1000"
            assert sec["docker_socket_mounted"] is False
            assert sec["sensitive_host_env_leaked"] == []
            assert sec["network_audit"]["internal"] is True
            assert sec["pids_limit"] == 100
        finally:
            await sandbox.stop_and_remove_container(info["container_name"])


@pytest.mark.asyncio
async def test_docker_sandbox_regression_and_suite_isolation(tmp_path):
    """Verify full end-to-end hardened Stage 3 (--internal network) and Stage 4 (--network none) isolation."""
    demo_src = Path("demo-shop/src")
    demo_tests = Path("demo-shop/tests")
    synth_test = Path("storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py")
    if not (DockerExecutionSandbox.is_docker_available() and demo_src.exists() and synth_test.exists()):
        pytest.skip("Docker daemon or benchmark files not available")

    sandbox = DockerExecutionSandbox()
    audit = await sandbox.verify_security_audit()
    if not (audit["base_image_present"] and audit["runner_image_present"]):
        pytest.skip("Sandbox images not present locally")

    import shutil
    ws = tmp_path / "ws"
    (ws / "demo-shop").mkdir(parents=True)
    shutil.copytree(demo_src, ws / "demo-shop" / "src")

    # Stage 3 on unpatched BUG-001 -> must fail cleanly inside --internal network
    reg_res = await sandbox.run_regression_in_sandbox(
        workspace_path=ws,
        test_file_path=synth_test,
        timeout_seconds=60.0,
        bug_mode=True,
    )
    assert reg_res["execution_mode"] == "docker_internal_sandbox"
    assert reg_res["passed"] is False
    assert "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL" in (reg_res.get("stdout") or "") or "500" in (reg_res.get("stdout") or "")
    for key in ("server_security_audit", "runner_security_audit"):
        sec = reg_res[key]
        assert sec["privileged"] is False
        assert sec["readonly_rootfs"] is True
        assert "ALL" in sec["cap_drop"]
        assert any("no-new-privileges" in o for o in sec["security_opt"])
        assert sec["user"] == "1000:1000"
        assert sec["docker_socket_mounted"] is False
        assert sec["sensitive_host_env_leaked"] == []
        assert sec["network_mode"] == "replaysmith_repair_internal_net"

    # Stage 4 in air-gapped --network none container
    suite_res = await sandbox.run_existing_suite_in_sandbox(
        workspace_path=ws,
        tests_dir=demo_tests,
        timeout_seconds=60.0,
        bug_mode=False,
    )
    assert suite_res["execution_mode"] == "docker_network_none"
    assert suite_res["passed"] is True
    assert suite_res["passed_count"] == 42
    assert suite_res["security_audit"]["network_mode"] == "none"
    assert suite_res["security_audit"]["readonly_rootfs"] is True
    assert suite_res["security_audit"]["privileged"] is False


