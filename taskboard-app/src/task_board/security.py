"""Deterministic password hashing and HMAC bearer tokens (test-grade, fast)."""
import base64
import hashlib
import hmac

from task_board.config import TOKEN_SECRET


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 1000).hex()


def verify_password(password: str, salt: str, expected: str) -> bool:
    return hmac.compare_digest(hash_password(password, salt), expected)


def make_token(user_id: int) -> str:
    sig = hmac.new(TOKEN_SECRET, str(user_id).encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{user_id}.{sig}".encode()).decode().rstrip("=")


def parse_token(token: str):
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        uid, sig = raw.split(".", 1)
        good = hmac.new(TOKEN_SECRET, uid.encode(), hashlib.sha256).hexdigest()[:32]
        return int(uid) if hmac.compare_digest(sig, good) else None
    except Exception:
        return None
