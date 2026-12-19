"""Tests for the offline paired-match policy evaluator."""

import pytest

from app.core.fair import deterministic_shuffle
from app.game.ai import choose_move
from app.game.benchmark import (
    IllegalPolicyMove,
    Policy,
    RANDOM_POLICY,
    SIMPLE_POLICY,
    generate_layouts,
    play_game,
    play_paired_match,
)
from app.game.board import RED, Board
from app.game.engine import JieqiEngine


def one_layout():
    return deterministic_shuffle("benchmark", "red", "black")


def test_engine_exposes_all_initial_legal_moves():
    engine = JieqiEngine(Board.new_game(one_layout()))
    assert len(engine.all_legal_moves(RED)) == 44


def test_policy_receives_public_state_and_game_is_reproducible():
    observations = []

    def spy(public_board, captures, candidates, side, seed):
        observations.append(public_board)
        assert all(
            set(cell) == {"state", "initial_owner"}
            for row in public_board for cell in row
            if cell and cell["state"] == "DARK"
        )
        return candidates[0]

    layout = one_layout()
    first = play_game(layout, Policy("spy", spy), RANDOM_POLICY, "repeatable", max_plies=8)
    second = play_game(layout, Policy("spy", spy), RANDOM_POLICY, "repeatable", max_plies=8)
    assert first.moves == second.moves
    assert first.winner == second.winner
    assert first.reason == second.reason
    assert observations


def test_benchmark_rejects_illegal_policy_move():
    illegal = Policy("illegal", lambda public, captures, candidates, side, seed: ((0, 0), (0, 0)))
    with pytest.raises(IllegalPolicyMove):
        play_game(one_layout(), illegal, RANDOM_POLICY, max_plies=2)


def test_paired_match_swaps_colors_and_aggregates_outcomes():
    layouts = generate_layouts(2, "paired")
    assert layouts == generate_layouts(2, "paired")
    result = play_paired_match(SIMPLE_POLICY, RANDOM_POLICY, layouts, "paired", max_plies=4)
    assert len(result.games) == 4
    assert result.paired_layouts == 2
    assert result.games[0].red_policy == "simple"
    assert result.games[0].black_policy == "random"
    assert result.games[1].red_policy == "random"
    assert result.games[1].black_policy == "simple"

    summary = result.summary()
    assert summary["games"] == 4
    assert summary["paired_layouts"] == 2
    assert sum(summary["reasons"].values()) == 4
    for name in ("simple", "random"):
        stats = summary["policies"][name]
        assert stats["wins"] + stats["losses"] + stats["draws"] == 4
        assert 0 <= stats["score_rate"] <= 1
        assert stats["average_move_ms"] >= 0


def test_match_requires_distinct_policy_names_and_positive_ply_limit():
    with pytest.raises(ValueError, match="distinct"):
        play_paired_match(SIMPLE_POLICY, SIMPLE_POLICY, [], max_plies=2)
    with pytest.raises(ValueError, match="positive"):
        play_game(one_layout(), SIMPLE_POLICY, RANDOM_POLICY, max_plies=0)
