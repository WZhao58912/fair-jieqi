"""Tests for public-information belief states and layout sampling."""

from collections import Counter

import pytest

from app.core.fair import BLACK_DARK_POOL, RED_DARK_POOL, deterministic_shuffle
from app.game.belief import BeliefState
from app.game.board import BLACK, RED, Board
from app.game.engine import JieqiEngine


def hidden_signature(board):
    return tuple(
        (r, c, piece.code, piece.face_up, piece.initial_owner)
        for r, row in enumerate(board.grid)
        for c, piece in enumerate(row)
        if piece is not None
    )


def dark_pool(board, side):
    return Counter(
        piece.code
        for row in board.grid
        for piece in row
        if piece is not None and not piece.face_up and piece.initial_owner == side
    )


def test_initial_belief_has_matching_pools_and_slots():
    public = Board.new_game(RED_DARK_POOL + BLACK_DARK_POOL).public_state()
    belief = BeliefState(public)
    for side in (RED, BLACK):
        assert sum(belief.pools[side].values()) == 15
        assert len(belief.dark_slots[side]) == 15

    sampled = belief.sample_board(seed="initial-sample")
    assert sampled.public_state() == public
    assert dark_pool(sampled, RED) == belief.pools[RED]
    assert dark_pool(sampled, BLACK) == belief.pools[BLACK]


def test_sampling_respects_public_flips_captures_and_batch_seed():
    public = Board.new_game(RED_DARK_POOL + BLACK_DARK_POOL).public_state()
    public[3][0] = None
    public[4][0] = {"state": "UP", "code": "R_JU"}
    public[3][2] = None  # R_PAO was publicly captured from this dark slot.
    public[6][0] = None  # B_ZU was publicly captured from this dark slot.
    captures = ["R_PAO", "B_ZU"]
    belief = BeliefState(public, captures)
    assert sum(belief.pools[RED].values()) == 13
    assert len(belief.dark_slots[RED]) == 13
    assert belief.pools[RED]["R_JU"] == 1
    assert belief.pools[RED]["R_PAO"] == 1
    assert belief.pools[BLACK]["B_ZU"] == 4

    samples = belief.sample_engines(BLACK, count=4, seed="batch-seed")
    assert len(samples) == 4
    assert all(engine.turn == BLACK for engine in samples)
    assert all(engine.board.public_state() == public for engine in samples)
    assert all(dark_pool(engine.board, RED) == belief.pools[RED] for engine in samples)
    assert len({hidden_signature(engine.board) for engine in samples}) > 1


def test_sampling_is_deterministic_and_does_not_mutate_observation():
    public = Board.new_game(deterministic_shuffle("real", "red", "black")).public_state()
    before = [row[:] for row in public]
    belief = BeliefState(public)
    first = belief.sample_board(seed="repeatable")
    second = belief.sample_board(seed="repeatable")
    assert hidden_signature(first) == hidden_signature(second)
    assert belief.public_state() == before
    assert public == before


def test_same_public_view_produces_same_samples_regardless_of_real_layout():
    engine_a = JieqiEngine(Board.new_game(deterministic_shuffle("server-a", "red-a", "black-a")))
    engine_b = JieqiEngine(Board.new_game(deterministic_shuffle("server-b", "red-b", "black-b")))
    assert engine_a.board.public_state() == engine_b.board.public_state()
    belief_a = BeliefState(engine_a.board.public_state())
    belief_b = BeliefState(engine_b.board.public_state())
    assert hidden_signature(belief_a.sample_board(seed="shared")) == hidden_signature(
        belief_b.sample_board(seed="shared")
    )


def test_belief_rejects_inconsistent_public_history():
    public = Board.new_game(RED_DARK_POOL + BLACK_DARK_POOL).public_state()
    public[3][0] = None  # Removing a dark piece without revealing its identity is impossible.
    with pytest.raises(ValueError, match="information is inconsistent"):
        BeliefState(public)


def test_sample_count_and_rng_arguments_are_validated():
    public = Board.new_game(RED_DARK_POOL + BLACK_DARK_POOL).public_state()
    belief = BeliefState(public)
    assert belief.sample_engines(RED, count=0) == []
    with pytest.raises(ValueError, match="non-negative"):
        belief.sample_engines(RED, count=-1)
