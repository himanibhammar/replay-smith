import os
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("TASKBOARD_DB", ":memory:")
from task_board import db                      # noqa: E402
from task_board.main import app               # noqa: E402

USERS = {"alice": ("alice@example.com", "AlicePass123!"), "bob": ("bob@example.com", "BobPass123!"),
         "carol": ("carol@example.com", "CarolPass123!"), "admin": ("admin@taskboard.internal", "AdminPass123!")}


@pytest.fixture()
def client():
    db.reset()
    with TestClient(app) as c:
        yield c


class Session:
    def __init__(self, client, who):
        self.c, email_pw = client, USERS[who]
        r = client.post("/api/v1/auth/login", json={"email": email_pw[0], "password": email_pw[1]})
        assert r.status_code == 200, r.text
        self.h = {"Authorization": "Bearer " + r.json()["data"]["access_token"]}

    def get(self, p, **kw): return self.c.get("/api/v1" + p, headers=self.h, **kw)
    def post(self, p, json=None): return self.c.post("/api/v1" + p, headers=self.h, json=json)
    def put(self, p, json=None): return self.c.put("/api/v1" + p, headers=self.h, json=json)
    def patch(self, p, json=None): return self.c.patch("/api/v1" + p, headers=self.h, json=json)
    def delete(self, p): return self.c.delete("/api/v1" + p, headers=self.h)


@pytest.fixture()
def alice(client): return Session(client, "alice")
@pytest.fixture()
def bob(client): return Session(client, "bob")
@pytest.fixture()
def carol(client): return Session(client, "carol")
@pytest.fixture()
def admin(client): return Session(client, "admin")
