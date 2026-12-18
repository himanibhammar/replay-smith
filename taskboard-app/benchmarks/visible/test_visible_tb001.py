"""Agent-visible regression test for TB-001 (what a repair agent is shown: the failing request sequence and the expected success)."""
import os
import pytest
from fastapi.testclient import TestClient
os.environ.setdefault("TASKBOARD_DB", ":memory:")
from task_board import db
from task_board.main import app

PW = {"alice": "AlicePass123!", "bob": "BobPass123!", "carol": "CarolPass123!"}


@pytest.fixture()
def client():
    db.reset()
    with TestClient(app) as c:
        yield c


def login(c, who):
    r = c.post("/api/v1/auth/login", json={"email": f"{who}@example.com", "password": PW[who]})
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["data"]["access_token"]}


def call(c, h, method, path, body=None):
    return c.request(method, "/api/v1" + path, headers=h, json=body)


def test_project_summary_succeeds_after_archiving_a_task(client):
    h = login(client, "alice")
    for t in ("write spec", "review", "ship"):
        assert call(client, h, "POST", "/projects/1/tasks", {"title": t}).status_code == 200
    assert call(client, h, "POST", "/tasks/2/archive").status_code == 200
    r = call(client, h, "GET", "/projects/1/summary")
    assert r.status_code == 200, r.text
