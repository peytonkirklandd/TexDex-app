"""Local storage: accounts, log-in sessions, pending IDs and catches.

This is a small SQLite database in one file, used for tests and offline
development. When SUPABASE_URL is set, the app uses supabase_store.py
instead, which has the same functions (tables in app/supabase/schema.sql).
Every function takes the database path, so tests can use a throwaway file.

The "collection" is not a table. It is worked out from the catches table
whenever it is needed (see dex.py), so the two can never disagree.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT UNIQUE NOT NULL,
    display_name  TEXT NOT NULL,
    avatar        TEXT NOT NULL DEFAULT '🤠',
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    is_public     INTEGER NOT NULL DEFAULT 1    -- 1 = shown on leaderboards (the default)
);
CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pending (
    id         TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    photo_file TEXT NOT NULL,
    photo_hash TEXT NOT NULL,
    latitude   REAL,
    longitude  REAL,
    guesses    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS catches (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    species_id TEXT NOT NULL,
    photo_file TEXT NOT NULL,
    photo_hash TEXT NOT NULL,
    latitude   REAL,
    longitude  REAL,
    region     TEXT NOT NULL DEFAULT '',
    tier       TEXT NOT NULL,
    confidence REAL NOT NULL,
    xp         INTEGER NOT NULL,
    caught_at  TEXT NOT NULL,
    notes      TEXT NOT NULL DEFAULT ''
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect(db_path):
    """Open the database, hand it over, then save and close. One short-lived
    connection per call keeps things simple and safe with Flask's threads."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row  # rows behave like dicts
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path) -> None:
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)
        # Databases made before these columns existed don't have them, and
        # CREATE TABLE IF NOT EXISTS won't add them, so add them here.
        _add_column(conn, "catches", "notes", "TEXT NOT NULL DEFAULT ''")
        _add_column(conn, "users", "is_public", "INTEGER NOT NULL DEFAULT 1")
        # Profiles became public by default. Existing accounts are switched
        # over ONCE; user_version (a number SQLite keeps in the file) records
        # that it happened, so anyone who goes private afterwards stays private.
        if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
            conn.execute("UPDATE users SET is_public = 1")
            conn.execute("PRAGMA user_version = 1")


def _add_column(conn, table: str, column: str, definition: str) -> None:
    if column not in {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


# ---------- accounts ----------

def hash_password(password: str, salt: str) -> str:
    """We never store the password itself, only a scrambled version.
    PBKDF2 repeats the scrambling 200,000 times so guessing is slow, and the
    random per-user salt means two users with the same password get
    different results."""
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return digest.hex()


def create_user(db_path, username: str, password: str, display_name: str) -> int | None:
    """Returns the new user's id, or None if the username is taken."""
    salt = secrets.token_hex(16)
    try:
        with connect(db_path) as conn:
            cur = conn.execute(
                "INSERT INTO users (username, display_name, password_hash, salt, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (username, display_name, hash_password(password, salt), salt, now()),
            )
            return cur.lastrowid
    except sqlite3.IntegrityError:
        return None


def check_login(db_path, username: str, password: str) -> int | None:
    """Returns the user's id if the password is right, else None."""
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if row is None:
        return None
    # compare_digest takes the same time whether the guess is close or not,
    # so timing the response does not leak anything.
    if hmac.compare_digest(row["password_hash"], hash_password(password, row["salt"])):
        return row["id"]
    return None


def change_password(db_path, user_id: int, username: str, current: str, new: str) -> bool:
    """Set a new password, but only if `current` is right. A fresh salt goes
    with the new hash. False (nothing changed) if `current` is wrong."""
    if check_login(db_path, username, current) != user_id:
        return False
    salt = secrets.token_hex(16)
    with connect(db_path) as conn:
        conn.execute("UPDATE users SET password_hash = ?, salt = ? WHERE id = ?",
                     (hash_password(new, salt), salt, user_id))
    return True


def get_user(db_path, user_id: int) -> dict | None:
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT id, username, display_name, avatar, created_at, is_public "
            "FROM users WHERE id = ?", (user_id,),
        ).fetchone()
    if row is None:
        return None
    user = dict(row)
    user["is_public"] = bool(user["is_public"])  # SQLite has no true/false, only 1/0
    return user


def update_profile(db_path, user_id: int, display_name: str, avatar: str,
                   is_public: bool) -> None:
    with connect(db_path) as conn:
        conn.execute("UPDATE users SET display_name = ?, avatar = ?, is_public = ? WHERE id = ?",
                     (display_name, avatar, int(is_public), user_id))


# ---------- log-in sessions ----------

def create_session(db_path, user_id: int) -> str:
    token = secrets.token_urlsafe(32)  # long random string, impossible to guess
    with connect(db_path) as conn:
        conn.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token, user_id, now()))
    return token


def user_for_session(db_path, token: str | None) -> int | None:
    if not token:
        return None
    with connect(db_path) as conn:
        row = conn.execute("SELECT user_id FROM sessions WHERE token = ?", (token,)).fetchone()
    return row["user_id"] if row else None


def delete_session(db_path, token: str) -> None:
    with connect(db_path) as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


# The server calls these four. supabase_store.py has the same four, so the
# server works the same with either storage. A "session" is
# {"user_id", "token", "cookies"}: "cookies" are what to set in the browser.

COOKIE = "texdex_session"


def _session(db_path, user_id: int) -> dict:
    return {"user_id": user_id, "token": None,
            "cookies": {COOKIE: create_session(db_path, user_id)}}


def sign_up(db_path, username: str, password: str, display_name: str) -> dict | None:
    """Create the account and log in. None if the username is taken."""
    user_id = create_user(db_path, username, password, display_name)
    return None if user_id is None else _session(db_path, user_id)


def log_in(db_path, username: str, password: str) -> dict | None:
    user_id = check_login(db_path, username, password)
    return None if user_id is None else _session(db_path, user_id)


def who_is(db_path, cookies) -> dict | None:
    user_id = user_for_session(db_path, cookies.get(COOKIE))
    return None if user_id is None else {"user_id": user_id, "token": None, "cookies": {}}


def log_out(db_path, cookies) -> None:
    if cookies.get(COOKIE):
        delete_session(db_path, cookies[COOKIE])


# ---------- pending IDs (photo identified, waiting for the user to confirm) ----------

def add_pending(db_path, user_id, photo_file, photo_hash, latitude, longitude, guesses) -> str:
    pending_id = secrets.token_urlsafe(12)
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO pending VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (pending_id, user_id, photo_file, photo_hash, latitude, longitude,
             json.dumps(guesses), now()),
        )
    return pending_id


def clear_pending(db_path, user_id: int) -> list[str]:
    """Delete a user's unconfirmed IDs and return their photo files so the
    caller can delete those too. Called before each new photo: a user only
    has one ID in flight, and an abandoned one still holds an exact location
    that we do not want lying around (it may be a protected species)."""
    with connect(db_path) as conn:
        rows = conn.execute("SELECT photo_file FROM pending WHERE user_id = ?", (user_id,)).fetchall()
        conn.execute("DELETE FROM pending WHERE user_id = ?", (user_id,))
    return [r["photo_file"] for r in rows]


def take_pending(db_path, user_id: int, pending_id: str) -> dict | None:
    """Fetch AND remove a pending ID, so it can only be confirmed once.
    Only the user who took the photo can take it."""
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM pending WHERE id = ? AND user_id = ?",
                           (pending_id, user_id)).fetchone()
        if row is None:
            return None
        conn.execute("DELETE FROM pending WHERE id = ?", (pending_id,))
    result = dict(row)
    result["guesses"] = json.loads(result["guesses"])
    return result


# ---------- catches ----------

def add_catch(db_path, *, user_id, species_id, photo_file, photo_hash, latitude, longitude,
              region, tier, confidence, xp) -> int:
    with connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO catches (user_id, species_id, photo_file, photo_hash, latitude, "
            "longitude, region, tier, confidence, xp, caught_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (user_id, species_id, photo_file, photo_hash, latitude, longitude, region, tier,
             confidence, xp, now()),
        )
        return cur.lastrowid


def catches_for_user(db_path, user_id: int) -> list[dict]:
    """Oldest first."""
    with connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM catches WHERE user_id = ? ORDER BY id",
                            (user_id,)).fetchall()
    return [dict(r) for r in rows]


def get_catch(db_path, catch_id: int) -> dict | None:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM catches WHERE id = ?", (catch_id,)).fetchone()
    return dict(row) if row else None


def photo_already_used(db_path, user_id: int, photo_hash: str) -> bool:
    with connect(db_path) as conn:
        row = conn.execute("SELECT 1 FROM catches WHERE user_id = ? AND photo_hash = ?",
                           (user_id, photo_hash)).fetchone()
    return row is not None


def read_photo(db_path, catch: dict) -> bytes | None:
    photo = Path(catch["photo_file"])
    return photo.read_bytes() if photo.is_file() else None


def set_notes(db_path, user_id, catch_id: int, notes: str) -> bool:
    """Save a personal note on one of YOUR catches. False if the catch isn't
    yours (or doesn't exist). Notes are the only part of a catch that can be
    changed: species, place, date and XP stay as they were saved."""
    with connect(db_path) as conn:
        cur = conn.execute("UPDATE catches SET notes = ? WHERE id = ? AND user_id = ?",
                           (notes, catch_id, user_id))
        return cur.rowcount == 1


def delete_catch(db_path, user_id, catch_id: int) -> bool:
    """Delete one of YOUR catches and its photo file. False if it isn't
    yours (or doesn't exist). Nothing else needs changing: XP, levels,
    badges, streaks and "first logged" are all worked out from the catches
    that remain."""
    with connect(db_path) as conn:
        row = conn.execute("SELECT photo_file FROM catches WHERE id = ? AND user_id = ?",
                           (catch_id, user_id)).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM catches WHERE id = ?", (catch_id,))
    Path(row["photo_file"]).unlink(missing_ok=True)
    return True


def delete_account(db_path, user_id, username: str, password: str) -> bool:
    """Delete the account and everything in it (catches, photo files,
    unconfirmed IDs, log-in sessions), but only if `password` is right."""
    if check_login(db_path, username, password) != user_id:
        return False
    with connect(db_path) as conn:
        files = [r["photo_file"] for r in conn.execute(
            "SELECT photo_file FROM catches WHERE user_id = ? "
            "UNION ALL SELECT photo_file FROM pending WHERE user_id = ?", (user_id, user_id))]
        for table in ("catches", "pending", "sessions"):
            conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    for photo in files:
        Path(photo).unlink(missing_ok=True)
    return True


def first_logged(db_path, species_id: str) -> list[dict]:
    """Who logged this species first in each region: [{region, username,
    caught_at}], one per region. Catches with no region (no location) don't
    count. Worked out from the catches every time, so it can never disagree
    with them. Only the username is shared: no location, photo or notes."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT c.region, u.username, c.caught_at FROM catches c JOIN users u ON u.id = c.user_id "
            "WHERE c.species_id = ? AND c.region != '' ORDER BY c.caught_at, c.id",
            (species_id,)).fetchall()
    first = {}
    for row in rows:  # oldest first, so the first row seen per region wins
        first.setdefault(row["region"], dict(row))
    return list(first.values())


def public_catches(db_path) -> list[dict]:
    """Every catch by a PUBLIC profile, for the leaderboards: who (username,
    name, seal, picture) and what (species, region, tier, XP). No dates,
    locations, photos or notes. Private profiles are left out entirely."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT u.username, u.display_name, u.avatar, "
            "c.species_id, c.region, c.tier, c.xp FROM catches c JOIN users u ON u.id = c.user_id "
            "WHERE u.is_public = 1").fetchall()
    return [dict(r) for r in rows]


def all_catch_points(db_path) -> list[dict]:
    """Every user's catches for the shared map. The coordinates in the table
    are already blurred for protected species (see privacy.py)."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, user_id, species_id, latitude, longitude, region, tier, caught_at "
            "FROM catches WHERE latitude IS NOT NULL ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]
