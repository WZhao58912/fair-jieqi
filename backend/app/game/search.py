"""Fixed-root, multi-world, depth-limited alpha-beta search prototype.

The public root move is fixed across every sampled world before any score is
aggregated. This prevents the root policy from choosing a different action
based on each world's hidden identities. Alpha-beta operates only on cloned,
hypothetical engines; the authoritative game state is never accepted here.

Known limitation: fixed roots prevent root-level hidden-information leakage,
but deeper players still see each sampled world perfectly (strategy fusion).
This is an offline baseline toward information-set search, not a claim of a
fully game-theoretic imperfect-information solution.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from .ai import Move, PIECE_VALUES, PublicBoard
from .belief import BeliefState
from .board import BLACK, RED, Piece
from .engine import JieqiEngine, MoveResult, crossed_river

TERMINAL_VALUE = 10_000_000


@dataclass
class SearchStats:
    nodes: int = 0
    leaves: int = 0
    prunes: int = 0
    root_simulations: int = 0


@dataclass
class SearchResult:
    move: Optional[Move]
    score: Optional[float]
    scores: Dict[Move, float]
    worlds: int
    depth: int
    stats: SearchStats


def _opponent(side: str) -> str:
    return BLACK if side == RED else RED


def _piece_value(piece: Piece) -> int:
    return PIECE_VALUES[piece.kind]


class FixedRootSearch:
    """Equal-weight multi-world search with a shared public root action."""

    def __init__(self, worlds: int = 8, depth: int = 2):
        if worlds <= 0:
            raise ValueError("worlds must be positive")
        if depth <= 0:
            raise ValueError("depth must be positive")
        self.worlds = worlds
        self.depth = depth
        self.name = f"fixed-root-w{worlds}-d{depth}"
        self.last_result: Optional[SearchResult] = None

    def search(
        self,
        public_board: PublicBoard,
        captures: Iterable[str],
        candidates: Iterable[Move],
        side: str,
        seed: str = "",
    ) -> SearchResult:
        """Score every legal root action across the same sampled worlds."""
        moves = sorted((tuple(frm), tuple(to)) for frm, to in candidates)
        stats = SearchStats()
        if not moves:
            return SearchResult(None, None, {}, self.worlds, self.depth, stats)

        belief = BeliefState(public_board, captures)
        worlds = belief.sample_engines(side, self.worlds, seed=f"{seed}:worlds")
        rng = random.Random(f"{seed}:tie")
        tie_break = {move: rng.random() for move in moves}
        scores: Dict[Move, float] = {}

        for root_move in moves:
            total = 0.0
            for world in worlds:
                child = world.clone()
                stats.root_simulations += 1
                result = child.apply_move(*root_move, side)
                if not result.ok:
                    raise RuntimeError(
                        f"public root move {root_move!r} was illegal in a sampled world: {result.error}"
                    )
                total += self._after_move(
                    child, result, self.depth - 1, -float("inf"), float("inf"), side, stats,
                )
            scores[root_move] = total / self.worlds

        best = max(moves, key=lambda move: (scores[move], tie_break[move]))
        self.last_result = SearchResult(
            best, scores[best], scores, self.worlds, self.depth, stats,
        )
        return self.last_result

    def choose_move(
        self,
        public_board: PublicBoard,
        captures: List[str],
        candidates: List[Move],
        side: str,
        seed: str = "",
    ) -> Optional[Move]:
        """Policy-compatible adapter used by the offline benchmark."""
        return self.search(public_board, captures, candidates, side, seed).move

    def _after_move(
        self,
        engine: JieqiEngine,
        result: MoveResult,
        depth: int,
        alpha: float,
        beta: float,
        root_side: str,
        stats: SearchStats,
    ) -> float:
        if result.game_over:
            stats.leaves += 1
            return self._terminal_value(result.winner, root_side, depth)
        if depth == 0:
            stats.leaves += 1
            return self._evaluate(engine, root_side)
        return self._alpha_beta(engine, depth, alpha, beta, root_side, stats)

    def _alpha_beta(
        self,
        engine: JieqiEngine,
        depth: int,
        alpha: float,
        beta: float,
        root_side: str,
        stats: SearchStats,
    ) -> float:
        stats.nodes += 1
        side = engine.turn
        moves = self._ordered_moves(engine, side)
        if not moves:
            # apply_move normally catches this on the preceding ply.
            stats.leaves += 1
            return self._terminal_value(_opponent(side), root_side, depth)

        maximizing = side == root_side
        best = -float("inf") if maximizing else float("inf")
        for move in moves:
            child = engine.clone()
            result = child.apply_move(*move, side)
            if not result.ok:
                raise RuntimeError(f"generated move {move!r} became illegal: {result.error}")
            score = self._after_move(child, result, depth - 1, alpha, beta, root_side, stats)
            if maximizing:
                best = max(best, score)
                alpha = max(alpha, best)
            else:
                best = min(best, score)
                beta = min(beta, best)
            if alpha >= beta:
                stats.prunes += 1
                break
        return best

    def _ordered_moves(self, engine: JieqiEngine, side: str) -> List[Move]:
        """Try high-value captures and flips first to improve pruning."""
        def order(move: Move) -> Tuple[int, int, Move]:
            frm, to = move
            source = engine.board.get(frm)
            target = engine.board.get(to)
            capture = _piece_value(target) if target is not None else 0
            flip = int(source is not None and not source.face_up)
            return (-capture, -flip, move)

        return sorted(engine.all_legal_moves(side), key=order)

    @staticmethod
    def _terminal_value(winner: Optional[str], root_side: str, depth: int) -> float:
        if winner is None:
            return 0.0
        # Prefer faster wins and delay unavoidable losses.
        magnitude = TERMINAL_VALUE + depth
        return magnitude if winner == root_side else -magnitude

    @staticmethod
    def _evaluate(engine: JieqiEngine, root_side: str) -> float:
        """Material and small positional terms from the root side's perspective."""
        enemy = _opponent(root_side)
        score = 0.0
        for r, row in enumerate(engine.board.grid):
            for c, piece in enumerate(row):
                if piece is None:
                    continue
                sign = 1 if piece.color == root_side else -1
                score += sign * _piece_value(piece)
                if piece.kind in ("SHUAI", "JIANG"):
                    continue
                score += sign * (4 - abs(c - 4)) * 0.5
                if piece.kind in ("BING", "ZU") and crossed_river((r, c), piece.color):
                    score += sign * 20
        if engine.is_in_check(root_side):
            score -= 60
        if engine.is_in_check(enemy):
            score += 60
        return score


def search_move(
    public_board: PublicBoard,
    captures: Iterable[str],
    candidates: Iterable[Move],
    side: str,
    seed: str = "",
    worlds: int = 8,
    depth: int = 2,
) -> SearchResult:
    """Convenience entry point for one fixed-root search decision."""
    return FixedRootSearch(worlds=worlds, depth=depth).search(
        public_board, captures, candidates, side, seed,
    )
