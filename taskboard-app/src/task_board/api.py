"""HTTP routes (all under /api/v1). Responses use the same envelope as DemoShop: {status, message, data}."""
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from task_board import services as svc
from task_board.db import q, q1
from task_board.security import make_token, parse_token, verify_password

router = APIRouter(prefix="/api/v1")


def ok(data=None, message: str = "OK"):
    return {"status": "success", "message": message, "data": data}


def current_user(authorization: Optional[str] = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing bearer token.")
    uid = parse_token(authorization[7:])
    u = q1("SELECT * FROM users WHERE id=?", (uid,)) if uid else None
    if not u:
        raise HTTPException(401, "Invalid token.")
    return u


def task_dict(t):
    return {"id": t["id"], "project_id": t["project_id"], "title": t["title"], "status": t["status"], "created_by": t["created_by"],
            "assignee_id": t["assignee_id"], "reassign_count": t["reassign_count"], "comments_emptied": bool(t["comments_emptied"])}


class Login(BaseModel):
    email: str
    password: str


class NameBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class MemberBody(BaseModel):
    user_id: int


class TaskBody(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class TaskPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=120)
    status: Optional[str] = None


class CommentBody(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@router.post("/auth/login")
async def login(b: Login):
    u = q1("SELECT * FROM users WHERE email=?", (b.email,))
    if not u or not verify_password(b.password, u["salt"], u["pw"]):
        raise HTTPException(401, "Invalid credentials.")
    return ok({"access_token": make_token(u["id"]), "token_type": "bearer", "user_id": u["id"]}, "Authentication successful.")


@router.get("/auth/me")
async def me(u=Depends(current_user)):
    return ok({"id": u["id"], "email": u["email"], "name": u["name"], "is_admin": bool(u["is_admin"])})


@router.get("/users")
async def users(u=Depends(current_user)):
    return ok([{"id": r["id"], "name": r["name"]} for r in q("SELECT id,name FROM users ORDER BY id")])


@router.post("/projects")
async def create_project(b: NameBody, u=Depends(current_user)):
    return ok({"id": svc.create_project(u["id"], b.name), "name": b.name}, "Project created.")


@router.get("/projects")
async def list_projects(u=Depends(current_user)):
    rows = q("SELECT p.* FROM projects p JOIN members m ON m.project_id=p.id WHERE m.user_id=? ORDER BY p.id", (u["id"],))
    return ok([{"id": r["id"], "name": r["name"], "owner_id": r["owner_id"]} for r in rows])


@router.get("/projects/{pid}")
async def get_project(pid: int, u=Depends(current_user)):
    p = svc.project_for_member(pid, u["id"])
    return ok({"id": p["id"], "name": p["name"], "owner_id": p["owner_id"],
               "members": [r["user_id"] for r in q("SELECT user_id FROM members WHERE project_id=? ORDER BY user_id", (pid,))]})


@router.delete("/projects/{pid}")
async def delete_project(pid: int, u=Depends(current_user)):
    svc.delete_project(pid, u["id"])
    return ok(None, "Project deleted.")


@router.post("/projects/{pid}/members")
async def add_member(pid: int, b: MemberBody, u=Depends(current_user)):
    svc.add_member(pid, u["id"], b.user_id)
    return ok(None, "Member added.")


@router.get("/projects/{pid}/summary")
async def summary(pid: int, u=Depends(current_user)):
    return ok(svc.project_summary(pid, u["id"]))


@router.post("/projects/{pid}/tasks")
async def create_task(pid: int, b: TaskBody, u=Depends(current_user)):
    tid = svc.create_task(pid, u["id"], b.title)
    return ok({"id": tid, "title": b.title, "status": "open"}, "Task created.")


@router.get("/projects/{pid}/tasks")
async def list_tasks(pid: int, status: Optional[str] = None, u=Depends(current_user)):
    return ok([task_dict(t) for t in svc.list_tasks(pid, u["id"], status)])


@router.get("/tasks/{tid}")
async def get_task(tid: int, u=Depends(current_user)):
    return ok(task_dict(svc.get_task(tid, u["id"])))


@router.patch("/tasks/{tid}")
async def patch_task(tid: int, b: TaskPatch, u=Depends(current_user)):
    svc.update_task(tid, u["id"], b.title, b.status)
    return ok(None, "Task updated.")


@router.post("/tasks/{tid}/archive")
async def archive_task(tid: int, u=Depends(current_user)):
    svc.update_task(tid, u["id"], None, "archived")
    return ok(None, "Task archived.")


@router.put("/tasks/{tid}/assignee")
async def assign(tid: int, b: MemberBody, u=Depends(current_user)):
    svc.reassign(tid, u["id"], b.user_id)
    return ok(None, "Task reassigned.")


@router.get("/tasks/{tid}/assignees")
async def assignees(tid: int, u=Depends(current_user)):
    return ok(svc.history(svc.task_for_member(tid, u["id"])))


@router.post("/tasks/{tid}/comments")
async def add_comment(tid: int, b: CommentBody, u=Depends(current_user)):
    return ok({"id": svc.add_comment(tid, u["id"], b.text)}, "Comment added.")


@router.get("/tasks/{tid}/comments")
async def list_comments(tid: int, u=Depends(current_user)):
    return ok([{"id": c["id"], "author_id": c["author_id"], "text": c["text"]} for c in svc.list_comments(tid, u["id"])])


@router.delete("/comments/{cid}")
async def delete_comment(cid: int, u=Depends(current_user)):
    svc.delete_comment(cid, u["id"])
    return ok(None, "Comment deleted.")
