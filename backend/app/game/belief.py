"""Belief-state tracking and hidden-layout sampling from public information.

A :class:`BeliefState` is built only from ``Board.public_state()`` data and the
public capture log. It never accepts the real board, the real layout, or hidden
piece codes. Sampling creates *hypothetical* boards for offline/search use;
those boards must never be confused with the authoritative game board.
"""

from __future__ import annotations

import random
from collections import Counter
from typing import Dict, Iterable, List, Optional, Tuple

from .ai import PublicBoard, remaining_dark_pool
from .board import BLACK, COLS, RED, ROWS, Board, Coord, Piece, color_of
from .engine import JieqiEngine

SIDES = (RED, BLACK)


class BeliefState:
    """The public information set for one position.

    ``pools[side]`` contains the multiset of identities that can still occupy
    that side's dark slots. Under the current rules, dark pieces have never
    moved and ownership is fixed, so any remaining identity may be assigned to
    any of that side's dark slots without replacement.
    """

    def __init__(self, public_board: PublicBoard, captures: Iterable[str] = ()):
        if len(public_board) != ROWS or any(len(row) != COLS for row in public_board):
            raise ValueError("public board must have exactly 10 rows and 9 columns")

        self._public_board = tuple(
            tuple(dict(cell) if cell is not None else None for cell in row)
            for row in public_board
        )
        self.captures = tuple(captures)
        self.pools: Dict[str, Counter] = {
            side: remaining_dark_pool(self._public_board, self.captures, side)
            for side in SIDES
        }
        self.dark_slots: Dict[str, Tuple[Coord, ...]] = {RED: (), BLACK: ()}
        slots = {RED: [], BLACK: []}
        for r, row in enumerate(self._public_board):
            for c, cell in enumerate(row):
                if cell is None:
                    continue
                state = cell.get("state")
                if state == "DARK":
                    owner = cell.get("initial_owner")
                    if owner not in SIDES:
                        raise ValueError("dark cell has an invalid initial_owner")
                    slots[owner].append((r, c))
                elif state != "UP":
                    raise ValueError(f"unknown public cell state: {state}")
                elif not isinstance(cell.get("code"), str):
                    raise ValueError("face-up cell is missing its public code")
        self.dark_slots = {side: tuple(slots[side]) for side in SIDES}

        for side in SIDES:
            expected = sum(self.pools[side].values())
            actual = len(self.dark_slots[side])
            if expected != actual:
                raise ValueError(
                    f"{side} information is inconsistent: {actual} dark slots but "
                    f"{expected} remaining identities"
                )

    def public_state(self) -> PublicBoard:
        """Return a defensive copy suitable for a policy or client."""
        return [
            [dict(cell) if cell is not None else None for cell in row]
            for row in self._public_board
        ]

    @staticmethod
    def _rng(seed: Optional[str], rng: Optional[random.Random]) -> random.Random:
        if seed is not None and rng is not None:
            raise ValueError("pass either seed or rng, not both")
        return rng if rng is not None else random.Random(seed)

    def sample_board(
        self,
        seed: Optional[str] = None,
        rng: Optional[random.Random] = None,
    ) -> Board:
        """Sample one hypothetical current board without replacement.

        A single RNG can be passed to generate a reproducible sequence of
        distinct samples. Otherwise ``seed`` provides a reproducible one-off
        sample. The input public state is never mutated.
        """
        rng = self._rng(seed, rng)
        assignments: Dict[Coord, str] = {}
        for side in SIDES:
            identities = list(self.pools[side].elements())
            rng.shuffle(identities)
            assignments.update(zip(self.dark_slots[side], identities))

        board = Board()
        for r, row in enumerate(self._public_board):
            for c, cell in enumerate(row):
                if cell is None:
                    continue
                if cell["state"] == "UP":
                    code = cell["code"]
                    board.set((r, c), Piece(code, face_up=True, initial_owner=color_of(code)))
                else:
                    owner = cell["initial_owner"]
                    board.set((r, c), Piece(
                        assignments[(r, c)], face_up=False, initial_owner=owner,
                    ))
        return board

    def sample_engine(
        self,
        side_to_move: str,
        seed: Optional[str] = None,
        rng: Optional[random.Random] = None,
    ) -> JieqiEngine:
        """Create a hypothetical engine at the sampled position."""
        if side_to_move not in SIDES:
            raise ValueError(f"unknown side: {side_to_move}")
        return JieqiEngine(self.sample_board(seed=seed, rng=rng), first=side_to_move)

    def sample_engines(self, side_to_move: str, count: int, seed: str = "") -> List[JieqiEngine]:
        """Generate a reproducible batch using one continuous random stream."""
        if count < 0:
            raise ValueError("sample count must be non-negative")
        rng = random.Random(seed)
        return [self.sample_engine(side_to_move, rng=rng) for _ in range(count)]
