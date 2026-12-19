"""Optional recording-time wrapper that makes an app emit NON-COLLIDING ("opaque") ids, without editing the app.

Used only to RECORD workloads for the `opaque` id regime. The replay target is always the normal app, so a replay can
only resolve a recorded id by inferring the value flow (that is the point of the regime).

    RS_APP=demoshop   -> demo_shop.main:app, CartItem/Cart/Order primary keys drawn from distinct offset ranges (70001.., 80001.., 90001..)
    RS_APP=taskboard  -> task_board.main:app, task/comment/new-project ids drawn from distinct offset ranges (70001.., 80001.., 60001..)

These are large integers, not UUIDs: they never collide with quantities, product ids, user ids or prices, which is the
property the regime is meant to provide. Run:  python -m uvicorn opaque_asgi:app   with PYTHONPATH = <workspace>/src;<this dir>.
"""
import itertools
import os

_which = os.environ.get("RS_APP", "")

if _which == "demoshop":
    from sqlalchemy import event
    from demo_shop.main import app                      # noqa: F401
    from demo_shop.models.cart import Cart, CartItem
    from demo_shop.models.order import Order
    for _cls, _start in ((CartItem, 70000), (Cart, 80000), (Order, 90000)):
        _ctr = itertools.count(_start + 1)
        def _assign(mapper, connection, target, _ctr=_ctr):
            if getattr(target, "id", None) is None:
                target.id = next(_ctr)
        event.listen(_cls, "before_insert", _assign)
elif _which == "taskboard":
    from task_board.main import app                     # noqa: F401
    from task_board import db as _db
    _orig = _db.reset

    def _reset_opaque():
        out = _orig()
        c = _db._conn
        for name, seq in (("tasks", 70000), ("comments", 80000), ("projects", 60000)):
            cur = c.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (seq, name))
            if cur.rowcount == 0:
                c.execute("INSERT INTO sqlite_sequence(name, seq) VALUES(?, ?)", (name, seq))
        c.commit()
        return out
    _db.reset = _reset_opaque
else:
    raise RuntimeError("set RS_APP=demoshop|taskboard")
