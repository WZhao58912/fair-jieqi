"""SQLite persistence for finished games -- permanent audit & replay links.

Every completed game is stored with everything needed for independent
verification (seeds, commitment hash, layout) and replay (moves, captures).
The DB file defaults to ``games.db`` under backend/; override with JIEQI_DB.
"""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
from typing import Optional

_DEFAULT_DB = os.path.join(os.path.dirname(__file__), "..", "..", "games.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    server_seed TEXT NOT NULL,
    server_seed_hash TEXT NOT NULL,
    p1_seed TEXT,
    p2_seed TEXT,
    layout TEXT NOT NULL,
    winner TEXT,
    reason TEXT,
    moves TEXT NOT NULL,
    captures TEXT NOT NULL
)
"""


def _db_path() -> str:
    return os.environ.get("JIEQI_DB", _DEFAULT_DB)


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path())
    conn.execute(_SCHEMA)
    return conn


def save_game(
    *,
    server_seed: str,
    server_seed_hash: str,
    p1_seed: Optional[str],
    p2_seed: Optional[str],
    layout: list,
    winner: Optional[str],
    reason: Optional[str],
    moves: list,
    captures: list,
) -> str:
    """Persist a finished game; returns its short public id."""
    game_id = secrets.token_hex(4)  # 8 hex chars
    with _conn() as conn:
        conn.execute(
            "INSERT INTO games VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                game_id,
                time.time(),
                server_seed,
                server_seed_hash,
                p1_seed,
                p2_seed,
                json.dumps(layout, ensure_ascii=False),
                winner,
                reason,
                json.dumps(moves, ensure_ascii=False),
                json.dumps(captures, ensure_ascii=False),
            ),
        )
    return game_id


def load_game(game_id: str) -> Optional[dict]:
    """Return the full public audit record, or None if unknown id."""
    with _conn() as conn:
        row = conn.execute(
            "SELECT id, created_at, server_seed, server_seed_hash, p1_seed, p2_seed,"
            " layout, winner, reason, moves, captures FROM games WHERE id = ?",
            (game_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "game_id": row[0],
        "created_at": row[1],
        "server_seed": row[2],
        "server_seed_hash": row[3],
        "p1_seed": row[4],
        "p2_seed": row[5],
        "layout": json.loads(row[6]),
        "winner": row[7],
        "reason": row[8],
        "moves": json.loads(row[9]),
        "captures": json.loads(row[10]),
    }
