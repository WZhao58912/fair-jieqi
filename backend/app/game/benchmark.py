"""Deterministic offline matches for evaluating Jieqi policies.

Policies receive only public board state, public captures, legal coordinates,
their side, and a per-ply seed. The authoritative layout stays inside this
benchmark and is never passed to a policy. Every layout is played twice with
the policies' colors swapped, reducing side and deal bias in comparisons.

Run from ``backend``::

    python -m app.game.benchmark --layouts 4 --opponent random --max-plies 200
"""

from __future__ import annotations

import argparse
import json
import random
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from ..core.fair import deterministic_shuffle
from .ai import Move, PublicBoard, choose_move
from .board import BLACK, RED, Board
from .engine import JieqiEngine
from .search import FixedRootSearch

PolicyChooser = Callable[[PublicBoard, List[str], List[Move], str, str], Optional[Move]]


@dataclass(frozen=True)
class Policy:
    name: str
    choose_move: PolicyChooser


def random_legal_move(
    public_board: PublicBoard,
    captures: List[str],
    candidates: List[Move],
    side: str,
    seed: str,
) -> Optional[Move]:
    """Uniform legal-move baseline; public arguments are intentionally unused."""
    if not candidates:
        return None
    return random.Random(seed).choice(sorted(candidates))


SIMPLE_POLICY = Policy("simple", choose_move)
RANDOM_POLICY = Policy("random", random_legal_move)


class IllegalPolicyMove(ValueError):
    """Raised when a policy returns something outside the supplied legal set."""


@dataclass
class GameRecord:
    red_policy: str
    black_policy: str
    winner: Optional[str]
    reason: str
    moves: List[dict]
    think_ms: Dict[str, float] = field(default_factory=lambda: {RED: 0.0, BLACK: 0.0})

    @property
    def plies(self) -> int:
        return len(self.moves)

    def decisions(self, side: str) -> int:
        return sum(move["side"] == side for move in self.moves)


@dataclass
class MatchResult:
    policy_a: str
    policy_b: str
    games: List[GameRecord]
    paired_layouts: int

    def summary(self) -> dict:
        names = (self.policy_a, self.policy_b)
        outcomes = {
            name: {"wins": 0, "losses": 0, "draws": 0, "think_ms": 0.0, "decisions": 0}
            for name in names
        }
        reasons = Counter()
        for game in self.games:
            reasons[game.reason] += 1
            by_side = {RED: game.red_policy, BLACK: game.black_policy}
            for side, name in by_side.items():
                outcomes[name]["think_ms"] += game.think_ms[side]
                outcomes[name]["decisions"] += game.decisions(side)
                if game.winner is None:
                    outcomes[name]["draws"] += 1
                elif game.winner == side:
                    outcomes[name]["wins"] += 1
                else:
                    outcomes[name]["losses"] += 1

        policies = {}
        for name, stats in outcomes.items():
            played = stats["wins"] + stats["losses"] + stats["draws"]
            decisions = stats["decisions"]
            policies[name] = {
                "wins": stats["wins"],
                "losses": stats["losses"],
                "draws": stats["draws"],
                "win_rate": stats["wins"] / played if played else 0.0,
                "score_rate": (stats["wins"] + stats["draws"] / 2) / played if played else 0.0,
                "average_move_ms": stats["think_ms"] / decisions if decisions else 0.0,
            }
        return {
            "games": len(self.games),
            "paired_layouts": self.paired_layouts,
            "average_plies": sum(game.plies for game in self.games) / len(self.games) if self.games else 0.0,
            "reasons": dict(sorted(reasons.items())),
            "policies": policies,
        }


def generate_layouts(count: int, seed: str) -> List[List[str]]:
    """Create reproducible independent deals for a paired match."""
    if count < 0:
        raise ValueError("layout count must be non-negative")
    return [
        deterministic_shuffle(
            f"{seed}:{index}:server",
            f"{seed}:{index}:red",
            f"{seed}:{index}:black",
        )
        for index in range(count)
    ]


def play_game(
    layout: Sequence[str],
    red_policy: Policy,
    black_policy: Policy,
    seed: str = "",
    max_plies: int = 300,
) -> GameRecord:
    """Play one game and reject any policy move outside its public legal set."""
    if max_plies <= 0:
        raise ValueError("max_plies must be positive")
    engine = JieqiEngine(Board.new_game(list(layout)))
    captures: List[str] = []
    moves: List[dict] = []
    record = GameRecord(red_policy.name, black_policy.name, None, "PLY_LIMIT", moves)

    while not engine.game_over and len(moves) < max_plies:
        side = engine.turn
        policy = red_policy if side == RED else black_policy
        candidates = engine.all_legal_moves(side)
        if not candidates:
            # Defensive invariant handling; apply_move normally adjudicates the
            # preceding move before this point.
            record.winner = BLACK if side == RED else RED
            record.reason = "CHECKMATE" if engine.is_in_check(side) else "STALEMATE"
            break

        started = time.perf_counter()
        decision = policy.choose_move(
            engine.board.public_state(), list(captures), list(candidates), side,
            f"{seed}:ply:{len(moves)}",
        )
        record.think_ms[side] += (time.perf_counter() - started) * 1000
        normalized = tuple(map(tuple, decision)) if decision is not None else None
        if normalized not in candidates:
            raise IllegalPolicyMove(f"{policy.name} returned {decision!r}; expected one of {candidates!r}")

        result = engine.apply_move(*normalized, side)
        if not result.ok:  # The candidate was prevalidated, so this is an invariant failure.
            raise RuntimeError(f"engine rejected a validated policy move: {result.error}")
        if result.captured:
            captures.append(result.captured["code"])
        moves.append({
            "side": side,
            "from": list(normalized[0]),
            "to": list(normalized[1]),
            "flipped": result.flipped,
            "captured": result.captured["code"] if result.captured else None,
        })
        if result.game_over:
            record.winner = result.winner
            record.reason = result.reason

    return record


def play_paired_match(
    policy_a: Policy,
    policy_b: Policy,
    layouts: Iterable[Sequence[str]],
    seed: str = "",
    max_plies: int = 300,
) -> MatchResult:
    """Play every layout twice, swapping policy colors in the second game."""
    layout_list = [list(layout) for layout in layouts]
    if policy_a.name == policy_b.name:
        raise ValueError("policy names must be distinct so match statistics are unambiguous")
    games: List[GameRecord] = []
    for index, layout in enumerate(layout_list):
        game_seed = f"{seed}:layout:{index}"
        games.append(play_game(layout, policy_a, policy_b, game_seed, max_plies))
        games.append(play_game(layout, policy_b, policy_a, game_seed, max_plies))
    return MatchResult(policy_a.name, policy_b.name, games, len(layout_list))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run paired offline Jieqi policy matches")
    parser.add_argument("--layouts", type=int, default=4, help="number of deals; each is played twice")
    parser.add_argument("--seed", default="search-ai-benchmark-v1")
    parser.add_argument("--max-plies", type=int, default=300)
    parser.add_argument("--opponent", choices=("random", "simple", "search"), default="random")
    parser.add_argument("--worlds", type=int, default=8, help="sampled worlds per search decision")
    parser.add_argument("--search-depth", type=int, default=2, help="search depth in half-moves")
    args = parser.parse_args()

    if args.opponent == "random":
        opponent = RANDOM_POLICY
    elif args.opponent == "simple":
        opponent = Policy("simple-mirror", choose_move)
    else:
        searcher = FixedRootSearch(worlds=args.worlds, depth=args.search_depth)
        opponent = Policy(searcher.name, searcher.choose_move)
    result = play_paired_match(
        SIMPLE_POLICY,
        opponent,
        generate_layouts(args.layouts, args.seed),
        seed=args.seed,
        max_plies=args.max_plies,
    )
    print(json.dumps(result.summary(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
