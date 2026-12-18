"""SQLite access (stdlib, one shared connection) and deterministic seed data. Reset drops and recreates everything."""
import sqlite3
import threading

from task_board import config
from task_board.security import hash_password

_conn = None
_lock = threading.RLock()

SCHEMA = """
CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE, name TEXT, salt TEXT, pw TEXT, is_admin INTEGER DEFAULT 0);
CREATE TABLE projects(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, owner_id INTEGER);
CREATE TABLE members(project_id INTEGER, user_id INTEGER, PRIMARY KEY(project_id, user_id));
CREATE TABLE tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, title TEXT, status TEXT DEFAULT 'open',
                   created_by INTEGER, assignee_id INTEGER, assignee_history TEXT DEFAULT '', reassign_count INTEGER DEFAULT 0,
                   comments_emptied INTEGER DEFAULT 0);
CREATE TABLE comments(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER, author_id INTEGER, text TEXT);
"""
SEED_USERS = [("admin@taskboard.internal", "Admin", "AdminPass123!", 1), ("alice@example.com", "Alice", "AlicePass123!", 0),
              ("bob@example.com", "Bob", "BobPass123!", 0), ("carol@example.com", "Carol", "CarolPass123!", 0)]


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(config.DB_PATH(), check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        reset()
    return _conn


def reset() -> dict:
    """Drop, recreate and seed. Deterministic: ids restart at 1."""
    global _conn
    with _lock:
        if _conn is None:
            _conn = sqlite3.connect(config.DB_PATH(), check_same_thread=False)
            _conn.row_factory = sqlite3.Row
        c = _conn
        for t in ("comments", "tasks", "members", "projects", "users"):
            c.execute(f"DROP TABLE IF EXISTS {t}")
        c.executescript(SCHEMA)
        for email, name, pw, admin in SEED_USERS:
            salt = email.split("@")[0]
            c.execute("INSERT INTO users(email,name,salt,pw,is_admin) VALUES(?,?,?,?,?)", (email, name, salt, hash_password(pw, salt), admin))
        c.execute("INSERT INTO projects(name,owner_id) VALUES('Onboarding',2)")
        c.executemany("INSERT INTO members VALUES(1,?)", [(2,), (3,)])
        c.commit()
        return {"users": len(SEED_USERS), "projects": 1}


def q(sql: str, args=()):
    with _lock:
        return conn().execute(sql, args).fetchall()


def q1(sql: str, args=()):
    r = q(sql, args)
    return r[0] if r else None


def x(sql: str, args=()):
    with _lock:
        cur = conn().execute(sql, args)
        conn().commit()
        return cur.lastrowid
