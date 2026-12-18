"""Business rules: projects, tasks, quota, assignment history and comments."""
from fastapi import HTTPException

from task_board import config
from task_board.db import q, q1, x


def _err(code: int, msg: str):
    raise HTTPException(status_code=code, detail=msg)


def _integrity(code: str, msg: str, **ctx):
    raise HTTPException(status_code=500, detail={"error_code": code, "message": msg, **ctx})


# ------------------------------------------------------------------ projects
def project_for_member(pid: int, uid: int):
    p = q1("SELECT * FROM projects WHERE id=?", (pid,))
    if not p:
        _err(404, "Project not found.")
    if not q1("SELECT 1 FROM members WHERE project_id=? AND user_id=?", (pid, uid)):
        _err(403, "You are not a member of this project.")
    return p


def create_project(uid: int, name: str):
    pid = x("INSERT INTO projects(name,owner_id) VALUES(?,?)", (name, uid))
    x("INSERT INTO members VALUES(?,?)", (pid, uid))
    return pid


def delete_project(pid: int, uid: int):
    p = project_for_member(pid, uid)
    if p["owner_id"] != uid:
        _err(403, "Only the owner can delete a project.")
    x("DELETE FROM comments WHERE task_id IN (SELECT id FROM tasks WHERE project_id=?)", (pid,))
    x("DELETE FROM tasks WHERE project_id=?", (pid,))
    x("DELETE FROM members WHERE project_id=?", (pid,))
    x("DELETE FROM projects WHERE id=?", (pid,))


def add_member(pid: int, uid: int, new_user: int):
    p = project_for_member(pid, uid)
    if p["owner_id"] != uid:
        _err(403, "Only the owner can add members.")
    if not q1("SELECT 1 FROM users WHERE id=?", (new_user,)):
        _err(404, "User not found.")
    x("INSERT OR IGNORE INTO members VALUES(?,?)", (pid, new_user))


def project_summary(pid: int, uid: int):
    project_for_member(pid, uid)
    by_status = {r["status"]: r["n"] for r in q("SELECT status, COUNT(*) n FROM tasks WHERE project_id=? GROUP BY status", (pid,))}
    total = q1("SELECT COUNT(*) n FROM tasks WHERE project_id=?", (pid,))["n"]
    if sum(by_status.values()) != total:
        _integrity("PROJECT_SUMMARY_INCONSISTENT", f"Project summary integrity failure: status counts add up to {sum(by_status.values())} but total is {total}.",
                   status_counts=by_status, total=total)
    return {"project_id": pid, "total": total, "open": by_status.get("open", 0), "done": by_status.get("done", 0), "archived": by_status.get("archived", 0)}


# ------------------------------------------------------------------ tasks
def task_for_member(tid: int, uid: int):
    t = q1("SELECT * FROM tasks WHERE id=?", (tid,))
    if not t:
        _err(404, "Task not found.")
    project_for_member(t["project_id"], uid)
    return t


def create_task(pid: int, uid: int, title: str):
    project_for_member(pid, uid)
    created = q1("SELECT COUNT(*) n FROM tasks WHERE project_id=? AND created_by=?", (pid, uid))["n"]
    if created >= config.TASK_QUOTA_PER_USER_PER_PROJECT:
        _err(429, f"Task quota exceeded: at most {config.TASK_QUOTA_PER_USER_PER_PROJECT} tasks per user per project.")
    return x("INSERT INTO tasks(project_id,title,created_by) VALUES(?,?,?)", (pid, title, uid))


def list_tasks(pid: int, uid: int, status):
    project_for_member(pid, uid)
    if status:
        return q("SELECT * FROM tasks WHERE project_id=? AND status=? ORDER BY id", (pid, status))
    return q("SELECT * FROM tasks WHERE project_id=? ORDER BY id", (pid,))


def update_task(tid: int, uid: int, title, status):
    task_for_member(tid, uid)
    if status is not None and status not in ("open", "done", "archived"):
        _err(422, "Invalid status.")
    if title is not None:
        x("UPDATE tasks SET title=? WHERE id=?", (title, tid))
    if status is not None:
        x("UPDATE tasks SET status=? WHERE id=?", (status, tid))


def history(t) -> list:
    return [int(v) for v in t["assignee_history"].split(",") if v]


def reassign(tid: int, uid: int, new_user: int):
    t = task_for_member(tid, uid)
    if not q1("SELECT 1 FROM members WHERE project_id=? AND user_id=?", (t["project_id"], new_user)):
        _err(422, "Assignee must be a project member.")
    hist = history(t) + [new_user]
    x("UPDATE tasks SET assignee_id=?, assignee_history=?, reassign_count=reassign_count+1 WHERE id=?", (new_user, ",".join(map(str, hist)), tid))


def get_task(tid: int, uid: int):
    t = task_for_member(tid, uid)
    if len(history(t)) != t["reassign_count"]:
        _integrity("ASSIGNEE_HISTORY_CORRUPT", f"Task assignee history integrity failure: {t['reassign_count']} reassignments recorded but history has {len(history(t))} entries.",
                   task_id=tid)
    return t


# ------------------------------------------------------------------ comments
def add_comment(tid: int, uid: int, text: str):
    task_for_member(tid, uid)
    return x("INSERT INTO comments(task_id,author_id,text) VALUES(?,?,?)", (tid, uid, text))


def list_comments(tid: int, uid: int):
    task_for_member(tid, uid)
    return q("SELECT * FROM comments WHERE task_id=? ORDER BY id", (tid,))


def delete_comment(cid: int, uid: int):
    c = q1("SELECT * FROM comments WHERE id=?", (cid,))
    if not c:
        _err(404, "Comment not found.")
    task_for_member(c["task_id"], uid)
    if c["author_id"] != uid:
        _err(403, "Only the author can delete a comment.")
    x("DELETE FROM comments WHERE id=?", (cid,))
    if q1("SELECT COUNT(*) n FROM comments WHERE task_id=?", (c["task_id"],))["n"] == 0:
        x("UPDATE tasks SET comments_emptied=1 WHERE id=?", (c["task_id"],))
