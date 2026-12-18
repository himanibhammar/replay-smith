"""Clean-application behaviour. Deliberately does NOT exercise the boundary/ordering conditions of the seeded defects."""


def test_login_ok_and_bad_credentials(client, alice):
    assert alice.get("/auth/me").json()["data"]["email"] == "alice@example.com"
    assert client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "nope"}).status_code == 401


def test_requires_authentication(client):
    assert client.get("/api/v1/projects").status_code == 401
    assert client.get("/api/v1/projects", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_seed_project_visible_to_members_only(alice, bob, carol):
    assert [p["name"] for p in alice.get("/projects").json()["data"]] == ["Onboarding"]
    assert [p["name"] for p in bob.get("/projects").json()["data"]] == ["Onboarding"]
    assert carol.get("/projects").json()["data"] == []
    assert carol.get("/projects/1").status_code == 403
    assert alice.get("/projects/99").status_code == 404


def test_create_project_and_membership(alice, carol):
    pid = alice.post("/projects", {"name": "Roadmap"}).json()["data"]["id"]
    assert carol.get(f"/projects/{pid}").status_code == 403
    assert alice.post(f"/projects/{pid}/members", {"user_id": 4}).status_code == 200
    assert carol.get(f"/projects/{pid}").status_code == 200
    assert carol.post(f"/projects/{pid}/members", {"user_id": 3}).status_code == 403
    assert alice.post(f"/projects/{pid}/members", {"user_id": 99}).status_code == 404


def test_delete_project_owner_only(alice, bob):
    assert bob.delete("/projects/1").status_code == 403
    assert alice.delete("/projects/1").status_code == 200
    assert alice.get("/projects/1").status_code == 404


def test_create_and_list_tasks_with_status_filter(alice):
    for t in ("a", "b", "c"):
        assert alice.post("/projects/1/tasks", {"title": t}).status_code == 200
    alice.patch("/tasks/2", {"status": "done"})
    assert [t["title"] for t in alice.get("/projects/1/tasks").json()["data"]] == ["a", "b", "c"]
    assert [t["title"] for t in alice.get("/projects/1/tasks", params={"status": "done"}).json()["data"]] == ["b"]


def test_task_validation(alice):
    assert alice.post("/projects/1/tasks", {"title": ""}).status_code == 422
    alice.post("/projects/1/tasks", {"title": "x"})
    assert alice.patch("/tasks/1", {"status": "weird"}).status_code == 422
    assert alice.get("/tasks/99").status_code == 404


def test_task_not_visible_to_non_members(alice, carol):
    alice.post("/projects/1/tasks", {"title": "x"})
    assert carol.get("/tasks/1").status_code == 403


def test_update_title_and_get_task(alice):
    alice.post("/projects/1/tasks", {"title": "old"})
    assert alice.patch("/tasks/1", {"title": "new"}).status_code == 200
    d = alice.get("/tasks/1").json()["data"]
    assert d["title"] == "new" and d["status"] == "open" and d["reassign_count"] == 0 and d["assignee_id"] is None


def test_summary_counts_open_and_done(alice):
    for t in ("a", "b", "c"):
        alice.post("/projects/1/tasks", {"title": t})
    alice.patch("/tasks/1", {"status": "done"})
    s = alice.get("/projects/1/summary").json()["data"]
    assert (s["total"], s["open"], s["done"], s["archived"]) == (3, 2, 1, 0)


def test_quota_allows_a_few_tasks_and_is_per_user(alice, bob):
    for i in range(3):
        assert alice.post("/projects/1/tasks", {"title": f"a{i}"}).status_code == 200
    assert bob.post("/projects/1/tasks", {"title": "b0"}).status_code == 200


def test_assign_requires_project_member(alice):
    alice.post("/projects/1/tasks", {"title": "x"})
    assert alice.put("/tasks/1/assignee", {"user_id": 4}).status_code == 422
    assert alice.put("/tasks/1/assignee", {"user_id": 3}).status_code == 200


def test_assignee_history_records_each_assignment_in_order(alice):
    alice.post("/projects/1/tasks", {"title": "x"})
    alice.put("/tasks/1/assignee", {"user_id": 3})
    alice.put("/tasks/1/assignee", {"user_id": 2})
    assert alice.get("/tasks/1/assignees").json()["data"] == [3, 2]
    d = alice.get("/tasks/1").json()["data"]
    assert d["assignee_id"] == 2 and d["reassign_count"] == 2


def test_comments_add_list_delete_by_author(alice, bob):
    alice.post("/projects/1/tasks", {"title": "x"})
    cid = alice.post("/tasks/1/comments", {"text": "hello"}).json()["data"]["id"]
    bob.post("/tasks/1/comments", {"text": "hi"})
    assert [c["text"] for c in alice.get("/tasks/1/comments").json()["data"]] == ["hello", "hi"]
    assert bob.delete(f"/comments/{cid}").status_code == 403
    assert alice.delete(f"/comments/{cid}").status_code == 200
    assert alice.delete(f"/comments/{cid}").status_code == 404


def test_deleting_a_comment_while_others_remain_keeps_flag_clear(alice, bob):
    alice.post("/projects/1/tasks", {"title": "x"})
    c1 = alice.post("/tasks/1/comments", {"text": "1"}).json()["data"]["id"]
    bob.post("/tasks/1/comments", {"text": "2"})
    alice.delete(f"/comments/{c1}")
    assert alice.get("/tasks/1").json()["data"]["comments_emptied"] is False


def test_admin_reset_requires_admin_and_reseeds(alice, admin):
    alice.post("/projects/1/tasks", {"title": "x"})
    assert alice.c.post("/api/v1/admin/reset", headers=alice.h).status_code == 403
    assert admin.c.post("/api/v1/admin/reset", headers=admin.h).status_code == 200
    assert alice.get("/projects/1/tasks").json()["data"] == []


def test_reset_is_deterministic_ids_restart(alice, admin):
    alice.post("/projects/1/tasks", {"title": "x"})
    admin.c.post("/api/v1/admin/reset", headers=admin.h)
    assert alice.post("/projects/1/tasks", {"title": "y"}).json()["data"]["id"] == 1


def test_coverage_endpoints_roundtrip(admin, alice):
    r = admin.c.post("/api/v1/admin/coverage/start", headers=admin.h, json={"session_id": "s1"})
    assert r.status_code == 200
    alice.get("/projects")
    stop = admin.c.post("/api/v1/admin/coverage/stop", headers=admin.h, json={"session_id": "s1"}).json()["data"]
    assert any(f.endswith("task_board/api.py") for f in stop["files"])


def test_health(client):
    assert client.get("/health").json()["status"] == "healthy"
