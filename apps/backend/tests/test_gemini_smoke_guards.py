import json

from replaysmith.engine.budget import gemini_smoke


def test_dry_run_prints_request_without_key_and_reservation(capsys, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert gemini_smoke.main([]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["would_send"]["headers"]["Authorization"] == "Bearer <REDACTED>"
    assert d["would_send"]["body"]["max_tokens"] == 256 and d["would_send"]["body"]["reasoning_effort"] == "low"
    assert 0 < d["worst_case_reservation_inr"] < d["smoke_allocation_inr"]


def test_send_refused_without_explicit_approval_flag(capsys):
    assert gemini_smoke.main(["--send"]) == 2


def test_send_with_approval_but_no_key_is_not_sent(capsys, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert gemini_smoke.main(["--send", "--user-approved-in-chat"]) == 3
