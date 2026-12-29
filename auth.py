import os
import re
import sqlite3
import secrets
import hashlib
import hmac
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get(
    "DEADPOOL_AUTH_DB", str(BASE_DIR / "deadpool_users.sqlite3")
))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

ITERATIONS = 600_000
SESSION_TTL = 30 * 24 * 60 * 60


def connect():
    if DATABASE_URL:
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)

    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def execute(db, query, params=()):
    if DATABASE_URL:
        query = query.replace("?", "%s")
    return db.execute(query, params)


def init_db():
    if DATABASE_URL:
        with connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id BIGSERIAL PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    password_salt TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    email_verified INTEGER NOT NULL DEFAULT 0,
                    created_at BIGINT NOT NULL,
                    last_login_at BIGINT
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id BIGINT NOT NULL REFERENCES users(id)
                        ON DELETE CASCADE,
                    created_at BIGINT NOT NULL,
                    expires_at BIGINT NOT NULL,
                    last_seen_at BIGINT NOT NULL
                )
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_sessions_user
                ON sessions(user_id)
            """)
    else:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        with connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    password_salt TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    email_verified INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL,
                    last_login_at INTEGER
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    last_seen_at INTEGER NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(id)
                        ON DELETE CASCADE
                )
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_sessions_user
                ON sessions(user_id)
            """)


def public_user(row):
    if not row:
        return None
    return {
        "id": row["id"],
        "email": row["email"],
        "role": row["role"],
        "email_verified": bool(row["email_verified"]),
        "created_at": row["created_at"],
    }


def _password_hash(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, ITERATIONS
    ).hex()


def register_user(email, password):
    email = email.strip().lower()

    if len(email) > 254 or not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+", email
    ):
        raise ValueError("invalid_email")

    if not isinstance(password, str) or not 10 <= len(password) <= 128:
        raise ValueError("invalid_password")

    salt = secrets.token_bytes(16)
    hashed = _password_hash(password, salt)
    now = int(time.time())

    try:
        with connect() as db:
            if DATABASE_URL:
                row = execute(db, """
                    INSERT INTO users
                    (email, password_hash, password_salt,
                     role, email_verified, created_at)
                    VALUES (?, ?, ?, 'user', 0, ?)
                    RETURNING *
                """, (email, hashed, salt.hex(), now)).fetchone()
            else:
                cursor = execute(db, """
                    INSERT INTO users
                    (email, password_hash, password_salt,
                     role, email_verified, created_at)
                    VALUES (?, ?, ?, 'user', 0, ?)
                """, (email, hashed, salt.hex(), now))
                row = execute(
                    db, "SELECT * FROM users WHERE id=?",
                    (cursor.lastrowid,)
                ).fetchone()
            return public_user(row)
    except Exception as exc:
        if isinstance(exc, sqlite3.IntegrityError):
            raise ValueError("email_exists") from exc
        if DATABASE_URL and exc.__class__.__name__ == "UniqueViolation":
            raise ValueError("email_exists") from exc
        raise


def authenticate_user(email, password):
    if not isinstance(email, str) or not isinstance(password, str):
        return None

    email = email.strip().lower()

    with connect() as db:
        row = execute(
            db, "SELECT * FROM users WHERE email=?", (email,)
        ).fetchone()

        if not row:
            _password_hash(str(password), b"\0" * 16)
            return None

        try:
            salt = bytes.fromhex(row["password_salt"])
            actual = _password_hash(password, salt)
        except (ValueError, TypeError):
            return None

        if not hmac.compare_digest(actual, row["password_hash"]):
            return None

        now = int(time.time())
        execute(
            db, "UPDATE users SET last_login_at=? WHERE id=?",
            (now, row["id"])
        )
        row = execute(
            db, "SELECT * FROM users WHERE id=?", (row["id"],)
        ).fetchone()
        return public_user(row)


def create_session(user_id):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    now = int(time.time())

    with connect() as db:
        execute(db, """
            INSERT INTO sessions
            (token_hash, user_id, created_at, expires_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?)
        """, (token_hash, user_id, now, now + SESSION_TTL, now))

    return token


def get_session_user(token):
    if not token or len(token) > 200:
        return None

    token_hash = hashlib.sha256(token.encode()).hexdigest()
    now = int(time.time())

    with connect() as db:
        execute(db, "DELETE FROM sessions WHERE expires_at < ?", (now,))
        row = execute(db, """
            SELECT users.*
            FROM sessions
            JOIN users ON users.id = sessions.user_id
            WHERE sessions.token_hash=? AND sessions.expires_at > ?
        """, (token_hash, now)).fetchone()

        if row:
            execute(db, """
                UPDATE sessions SET last_seen_at=?
                WHERE token_hash=?
            """, (now, token_hash))

        return public_user(row)


def revoke_session(token):
    if not token:
        return

    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with connect() as db:
        execute(
            db, "DELETE FROM sessions WHERE token_hash=?", (token_hash,)
        )
