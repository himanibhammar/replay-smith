"""Agent-visible regression test for TB-003."""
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


def test_a_user_can_create_five_tasks_in_a_project(client):
    h = login(client, "alice")
    for i in range(5):
        r = call(client, h, "POST", "/projects/1/tasks", {"title": f"task {i}"})
        assert r.status_code == 200, (i, r.text)
