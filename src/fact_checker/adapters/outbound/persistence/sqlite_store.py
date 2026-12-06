"""Small application SQLite database: users, owned sessions, confirmed jobs.

LangGraph checkpoints are deliberately stored in a *different* database.
"""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4


from fact_checker.application.errors import Conflict, NotFound


class SQLiteStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id),
                    busy INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS verification_jobs (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(id),
                    action_id TEXT NOT NULL UNIQUE,
                    plan_hash TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            # This MVP is started with one uvicorn worker: no run from a previous
            # process survives a restart. LangGraph checkpoints remain durable.
            con.execute("UPDATE sessions SET busy = 0")

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as con:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys = ON")
            with con:
                yield con

    def create_user(self, username: str, password_hash: str) -> dict:
        user_id = str(uuid4())
        with self._connect() as con:
            try:
                con.execute(
                    "INSERT INTO users(id, username, password_hash) VALUES (?, ?, ?)",
                    (user_id, username, password_hash),
                )
            except sqlite3.IntegrityError as exc:
                raise Conflict("Username already exists") from exc
        return {"id": user_id, "username": username}

    def get_user_by_name(self, username: str) -> dict | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT id, username, password_hash FROM users WHERE username = ?",
                (username,),
            ).fetchone()
        return dict(row) if row else None

    def get_user(self, user_id: str) -> dict | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT id, username FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        return dict(row) if row else None

    def create_session(self, user_id: str) -> str:
        session_id = str(uuid4())
        with self._connect() as con:
            con.execute(
                "INSERT INTO sessions(id, user_id) VALUES (?, ?)",
                (session_id, user_id),
            )
        return session_id

    def assert_owner(self, session_id: str, user_id: str) -> None:
        with self._connect() as con:
            row = con.execute(
                "SELECT 1 FROM sessions WHERE id = ? AND user_id = ?",
                (session_id, user_id),
            ).fetchone()
        if row is None:
            raise NotFound("Session not found")

    @contextmanager
    def lock_session(self, session_id: str, user_id: str):
        with self._connect() as con:
            changed = con.execute(
                "UPDATE sessions SET busy = 1 "
                "WHERE id = ? AND user_id = ? AND busy = 0",
                (session_id, user_id),
            ).rowcount
        if changed != 1:
            self.assert_owner(session_id, user_id)
            raise Conflict("Session is busy")
        try:
            yield
        finally:
            with self._connect() as con:
                con.execute(
                    "UPDATE sessions SET busy = 0 WHERE id = ? AND user_id = ?",
                    (session_id, user_id),
                )

    def create_job(self, session_id: str, action_id: str, plan_hash: str) -> None:
        with self._connect() as con:
            try:
                con.execute(
                    "INSERT INTO verification_jobs(id, session_id, action_id, plan_hash, status) "
                    "VALUES (?, ?, ?, ?, 'approved')",
                    (str(uuid4()), session_id, action_id, plan_hash),
                )
            except sqlite3.IntegrityError as exc:
                raise Conflict("Action already confirmed") from exc

    def set_job_status(self, action_id: str, status: str) -> None:
        with self._connect() as con:
            con.execute(
                "UPDATE verification_jobs SET status = ? WHERE action_id = ?",
                (status, action_id),
            )
