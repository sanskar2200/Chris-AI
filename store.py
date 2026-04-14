import hashlib
import hmac
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from config import DATA_DIR

DB_PATH = Path(DATA_DIR) / "crisai.db"
PASSWORD_ITERATIONS = 120_000
DB_LOCK = threading.Lock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _ensure_parent_dir() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def _connect():
    _ensure_parent_dir()
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def init_db() -> None:
    with DB_LOCK:
        with _connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS profiles (
                    user_id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    age TEXT NOT NULL,
                    weight TEXT NOT NULL,
                    height TEXT NOT NULL,
                    goal TEXT NOT NULL,
                    experience TEXT NOT NULL,
                    frequency TEXT NOT NULL,
                    dietary_restrictions TEXT NOT NULL,
                    injuries TEXT NOT NULL,
                    completed INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS trainer_selections (
                    user_id INTEGER PRIMARY KEY,
                    trainer_id TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    trainer_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS meal_scans (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    meal_time TEXT NOT NULL,
                    description TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    calories INTEGER NOT NULL,
                    protein INTEGER NOT NULL,
                    carbs INTEGER NOT NULL,
                    fat INTEGER NOT NULL,
                    comment TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS body_logs (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    weight TEXT NOT NULL,
                    waist TEXT NOT NULL,
                    sleep TEXT NOT NULL,
                    soreness TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                """
            )


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        PASSWORD_ITERATIONS,
    ).hex()
    return f"{salt}${digest}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False

    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        PASSWORD_ITERATIONS,
    ).hex()
    return hmac.compare_digest(candidate, digest)


def _serialize_user(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
    }


def _default_profile(name: str = "") -> dict:
    return {
        "name": name or "",
        "age": "",
        "weight": "",
        "height": "",
        "goal": "",
        "experience": "",
        "frequency": "4 days / week",
        "dietaryRestrictions": "",
        "injuries": "",
        "completed": False,
    }


def _serialize_profile(row: sqlite3.Row | None, user_name: str = "") -> dict:
    if row is None:
        return _default_profile(user_name)

    return {
        "name": row["name"],
        "age": row["age"],
        "weight": row["weight"],
        "height": row["height"],
        "goal": row["goal"],
        "experience": row["experience"],
        "frequency": row["frequency"],
        "dietaryRestrictions": row["dietary_restrictions"],
        "injuries": row["injuries"],
        "completed": bool(row["completed"]),
    }


def _serialize_chat_message(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "role": row["role"],
        "content": row["content"],
        "created_at": row["created_at"],
    }


def _serialize_scan(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "date": row["created_at"],
        "mealTime": row["meal_time"],
        "description": row["description"],
        "fileName": row["file_name"],
        "calories": row["calories"],
        "protein": row["protein"],
        "carbs": row["carbs"],
        "fat": row["fat"],
        "comment": row["comment"],
    }


def _serialize_body_log(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "date": row["created_at"],
        "weight": row["weight"],
        "waist": row["waist"],
        "sleep": row["sleep"],
        "soreness": row["soreness"],
        "notes": row["notes"],
    }


def create_user(name: str, email: str, password: str) -> dict:
    created_at = _utc_now()
    password_hash = _hash_password(password)

    with DB_LOCK:
        with _connect() as connection:
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO users (name, email, password_hash, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (name.strip(), email.strip().lower(), password_hash, created_at),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("An account with that email already exists.") from exc

            user_id = cursor.lastrowid
            connection.execute(
                """
                INSERT INTO profiles (
                    user_id, name, age, weight, height, goal, experience, frequency,
                    dietary_restrictions, injuries, completed, updated_at
                )
                VALUES (?, ?, '', '', '', '', '', '4 days / week', '', '', 0, ?)
                """,
                (user_id, name.strip(), created_at),
            )

            row = connection.execute(
                "SELECT id, name, email FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()

    return _serialize_user(row)


def authenticate_user(email: str, password: str) -> dict | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT id, name, email, password_hash FROM users WHERE email = ?",
            (email.strip().lower(),),
        ).fetchone()

    if row is None or not _verify_password(password, row["password_hash"]):
        return None

    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
    }


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    created_at = _utc_now()

    with DB_LOCK:
        with _connect() as connection:
            connection.execute(
                "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
                (token, user_id, created_at),
            )

    return token


def delete_session(token: str) -> None:
    with DB_LOCK:
        with _connect() as connection:
            connection.execute("DELETE FROM sessions WHERE token = ?", (token,))


def get_user_by_session(token: str) -> dict | None:
    with _connect() as connection:
        row = connection.execute(
            """
            SELECT users.id, users.name, users.email
            FROM sessions
            JOIN users ON users.id = sessions.user_id
            WHERE sessions.token = ?
            """,
            (token,),
        ).fetchone()

    return _serialize_user(row)


def get_profile(user_id: int, user_name: str = "") -> dict:
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM profiles WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return _serialize_profile(row, user_name)


def save_profile(user_id: int, payload: dict) -> dict:
    profile = _default_profile()
    profile.update({
        "name": str(payload.get("name", "")).strip(),
        "age": str(payload.get("age", "")).strip(),
        "weight": str(payload.get("weight", "")).strip(),
        "height": str(payload.get("height", "")).strip(),
        "goal": str(payload.get("goal", "")).strip(),
        "experience": str(payload.get("experience", "")).strip(),
        "frequency": str(payload.get("frequency", "")).strip() or "4 days / week",
        "dietaryRestrictions": str(payload.get("dietaryRestrictions", "")).strip(),
        "injuries": str(payload.get("injuries", "")).strip(),
        "completed": bool(payload.get("completed", False)),
    })
    updated_at = _utc_now()

    with DB_LOCK:
        with _connect() as connection:
            connection.execute(
                """
                INSERT INTO profiles (
                    user_id, name, age, weight, height, goal, experience, frequency,
                    dietary_restrictions, injuries, completed, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    name = excluded.name,
                    age = excluded.age,
                    weight = excluded.weight,
                    height = excluded.height,
                    goal = excluded.goal,
                    experience = excluded.experience,
                    frequency = excluded.frequency,
                    dietary_restrictions = excluded.dietary_restrictions,
                    injuries = excluded.injuries,
                    completed = excluded.completed,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    profile["name"],
                    profile["age"],
                    profile["weight"],
                    profile["height"],
                    profile["goal"],
                    profile["experience"],
                    profile["frequency"],
                    profile["dietaryRestrictions"],
                    profile["injuries"],
                    int(profile["completed"]),
                    updated_at,
                ),
            )

    return get_profile(user_id)


def get_selected_trainer_id(user_id: int) -> str | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT trainer_id FROM trainer_selections WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return row["trainer_id"] if row else None


def save_selected_trainer(user_id: int, trainer_id: str) -> str:
    updated_at = _utc_now()
    with DB_LOCK:
        with _connect() as connection:
            connection.execute(
                """
                INSERT INTO trainer_selections (user_id, trainer_id, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    trainer_id = excluded.trainer_id,
                    updated_at = excluded.updated_at
                """,
                (user_id, trainer_id, updated_at),
            )
    return trainer_id


def list_chat_messages(user_id: int) -> dict:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, trainer_id, role, content, created_at
            FROM chat_messages
            WHERE user_id = ?
            ORDER BY datetime(created_at) ASC, id ASC
            """,
            (user_id,),
        ).fetchall()

    grouped = {}
    for row in rows:
        grouped.setdefault(row["trainer_id"], []).append(_serialize_chat_message(row))
    return grouped


def list_recent_chat_history(user_id: int, trainer_id: str, limit: int = 12) -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT role, content
            FROM chat_messages
            WHERE user_id = ? AND trainer_id = ?
            ORDER BY datetime(created_at) DESC, id DESC
            LIMIT ?
            """,
            (user_id, trainer_id, limit),
        ).fetchall()

    history = [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]
    return history


def create_chat_message(user_id: int, trainer_id: str, role: str, content: str) -> dict:
    created_at = _utc_now()
    with DB_LOCK:
        with _connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO chat_messages (user_id, trainer_id, role, content, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, trainer_id, role, content, created_at),
            )
            row = connection.execute(
                """
                SELECT id, role, content, created_at
                FROM chat_messages
                WHERE id = ?
                """,
                (cursor.lastrowid,),
            ).fetchone()

    return _serialize_chat_message(row)


def list_meal_scans(user_id: int) -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, meal_time, description, file_name, calories, protein, carbs, fat, comment, created_at
            FROM meal_scans
            WHERE user_id = ?
            ORDER BY datetime(created_at) DESC, id DESC
            """,
            (user_id,),
        ).fetchall()

    return [_serialize_scan(row) for row in rows]


def create_meal_scan(user_id: int, payload: dict) -> dict:
    scan_id = str(payload.get("id") or secrets.token_hex(12))
    created_at = str(payload.get("date") or _utc_now())

    with DB_LOCK:
        with _connect() as connection:
            connection.execute(
                """
                INSERT INTO meal_scans (
                    id, user_id, meal_time, description, file_name, calories,
                    protein, carbs, fat, comment, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    scan_id,
                    user_id,
                    str(payload.get("mealTime", "")).strip(),
                    str(payload.get("description", "")).strip(),
                    str(payload.get("fileName", "")).strip(),
                    int(payload.get("calories", 0)),
                    int(payload.get("protein", 0)),
                    int(payload.get("carbs", 0)),
                    int(payload.get("fat", 0)),
                    str(payload.get("comment", "")).strip(),
                    created_at,
                ),
            )
            row = connection.execute(
                """
                SELECT id, meal_time, description, file_name, calories, protein, carbs, fat, comment, created_at
                FROM meal_scans
                WHERE id = ?
                """,
                (scan_id,),
            ).fetchone()

    return _serialize_scan(row)


def list_body_logs(user_id: int) -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, weight, waist, sleep, soreness, notes, created_at
            FROM body_logs
            WHERE user_id = ?
            ORDER BY datetime(created_at) DESC, id DESC
            """,
            (user_id,),
        ).fetchall()

    return [_serialize_body_log(row) for row in rows]


def create_body_log(user_id: int, payload: dict) -> dict:
    body_log_id = str(payload.get("id") or secrets.token_hex(12))
    created_at = str(payload.get("date") or _utc_now())

    with DB_LOCK:
        with _connect() as connection:
            connection.execute(
                """
                INSERT INTO body_logs (
                    id, user_id, weight, waist, sleep, soreness, notes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    body_log_id,
                    user_id,
                    str(payload.get("weight", "")).strip(),
                    str(payload.get("waist", "")).strip(),
                    str(payload.get("sleep", "")).strip(),
                    str(payload.get("soreness", "")).strip(),
                    str(payload.get("notes", "")).strip(),
                    created_at,
                ),
            )
            row = connection.execute(
                """
                SELECT id, weight, waist, sleep, soreness, notes, created_at
                FROM body_logs
                WHERE id = ?
                """,
                (body_log_id,),
            ).fetchone()

    return _serialize_body_log(row)


def build_app_state(user_id: int, user_name: str = "") -> dict:
    return {
        "user": get_user(user_id),
        "profile": get_profile(user_id, user_name),
        "selectedTrainerId": get_selected_trainer_id(user_id),
        "chats": list_chat_messages(user_id),
        "scans": list_meal_scans(user_id),
        "bodyLogs": list_body_logs(user_id),
    }


def get_user(user_id: int) -> dict | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT id, name, email FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    return _serialize_user(row)
