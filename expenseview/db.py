import os
import sqlite3
from pathlib import Path

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    NOT NULL,
    kind         TEXT    NOT NULL CHECK (kind IN ('bill', 'income')),
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    frequency    TEXT    NOT NULL,
    due_day      INTEGER,
    anchor_date  TEXT,
    notes        TEXT    NOT NULL DEFAULT ''
);

-- Only occurrences the user has touched get a row; everything else is derived
-- from the item's schedule.
CREATE TABLE IF NOT EXISTS occurrence_status (
    item_id      INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    due_date     TEXT    NOT NULL,
    cleared      INTEGER NOT NULL DEFAULT 0,
    amount_cents INTEGER,
    PRIMARY KEY (item_id, due_date)
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def database_path() -> Path:
    data_dir = Path(os.environ.get("EXPENSEVIEW_DATA_DIR", DEFAULT_DATA_DIR))
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "expenseview.db"


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or database_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn


def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
