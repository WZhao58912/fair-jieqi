"""Small public-information heuristic AI for Jieqi.

The chooser deliberately has no access to :class:`Board` or :class:`Piece`.
It only receives the same public board/capture data sent to clients and a list
of moves already validated by the server-side rule engine. Hidden identities
are therefore handled as expectations over the remaining public piece pool,
never read from the real layout.

This is intentionally a fast one-ply baseline, not a search engine. It prefers
captures (especially kings and valuable face-up pieces), reveals dark pieces,
and makes small positional improvements. A local seeded RNG only breaks ties.
"""

from __future__ import annotations

import random
from collections import Counter
from typing import Iterable, Optional, Sequence, Tuple

from ..core.fair import BLACK_DARK_POOL, RED_DARK_POOL
from .board import BLACK, RED

Coord = Tuple[int, int]
Move = Tuple[Coord, Coord]
PublicBoard = Sequence[Sequence[Optional[dict]]]

PIECE_VALUES = {
    "SHUAI": 100_000,
    "JIANG": 100_000,
    "JU": 900,
    "PAO": 450,
    "MA": 400,
    "XIANG": 200,
    "SHI": 200,
    "BING": 100,
    "ZU": 100,
}


def _kind(code: str) -> str:
    return code.split("_", 1)[1]


def _value(code: str) -> int:
    return PIECE_VALUES[_kind(code)]


def remaining_dark_pool(
    public_board: PublicBoard,
    captures: Iterable[str],
    side: str,
) -> Counter:
    """Return the possible identities left in ``side``'s dark pieces.

    Face-up non-king pieces on the board and all publicly revealed captures are
    removed from that side's initial 15-piece pool. Captured pieces are absent
    from the board, so they are subtracted exactly once.
    """
    if side not in (RED, BLACK):
        raise ValueError(f"unknown side: {side}")
    prefix = "R_" if side == RED else "B_"
    remaining = Counter(RED_DARK_POOL if side == RED else BLACK_DARK_POOL)

    for row in public_board:
        for cell in row:
            if cell and cell.get("state") == "UP":
                code = cell["code"]
                if code.startswith(prefix) and code in remaining:
                    remaining[code] -= 1
    for code in captures:
        if code.startswith(prefix) and code in remaining:
            remaining[code] -= 1

    if any(count < 0 for count in remaining.values()):
        raise ValueError("public piece history exceeds the initial dark pool")
    return Counter({code: count for code, count in remaining.items() if count > 0})


def expected_dark_value(public_board: PublicBoard, captures: Iterable[str], side: str) -> float:
    """Average material value of one still-hidden piece belonging to ``side``."""
    pool = remaining_dark_pool(public_board, captures, side)
    total = sum(pool.values())
    if total == 0:
        return 0.0
    return sum(_value(code) * count for code, count in pool.items()) / total


def choose_move(
    public_board: PublicBoard,
    captures: Iterable[str],
    candidates: Iterable[Move],
    side: str,
    seed: str = "",
) -> Optional[Move]:
    """Choose a legal move using public information only.

    ``candidates`` must come from the real rule engine. The returned move is
    always one of them; ``None`` means that no candidate was supplied. The same
    public view, candidate set and seed produce the same decision regardless of
    the hidden layout behind that view.
    """
    capture_list = list(captures)
    moves = sorted((tuple(frm), tuple(to)) for frm, to in candidates)
    if not moves:
        return None

    own_expected = expected_dark_value(public_board, capture_list, side)
    opponent = BLACK if side == RED else RED
    opponent_expected = expected_dark_value(public_board, capture_list, opponent)
    rng = random.Random(seed)
    tie_break = {move: rng.random() for move in moves}

    def score(move: Move) -> float:
        frm, to = move
        source = public_board[frm[0]][frm[1]]
        target = public_board[to[0]][to[1]]
        result = 0.0

        if target:
            if target["state"] == "UP":
                code = target["code"]
                result += 10 * _value(code)
                if _kind(code) in ("SHUAI", "JIANG"):
                    result += 1_000_000
            else:
                result += 10 * opponent_expected

        if source and source["state"] == "DARK":
            # Revealing information is useful when material gains are equal.
            result += 24 + own_expected / 100
        elif source:
            kind = _kind(source["code"])
            if target is None and kind in ("SHUAI", "JIANG"):
                result -= 12

        forward = to[0] - frm[0] if side == RED else frm[0] - to[0]
        result += 2 * forward
        result += (4 - abs(to[1] - 4)) * 0.5
        return result

    return max(moves, key=lambda move: (score(move), tie_break[move]))
