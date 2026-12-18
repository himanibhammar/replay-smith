"""Agent-visible regression test for TB-002."""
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


def test_task_is_readable_after_comment_removed_and_task_reassigned(client):
    h = login(client, "alice")
    assert call(client, h, "POST", "/projects/1/tasks", {"title": "fix login"}).status_code == 200
    assert call(client, h, "PUT", "/tasks/1/assignee", {"user_id": 3}).status_code == 200
    cid = call(client, h, "POST", "/tasks/1/comments", {"text": "looking"}).json()["data"]["id"]
    assert call(client, h, "DELETE", f"/comments/{cid}").status_code == 200
    assert call(client, h, "PUT", "/tasks/1/assignee", {"user_id": 2}).status_code == 200
    r = call(client, h, "GET", "/tasks/1")
    assert r.status_code == 200, r.text
