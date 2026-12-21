"""Correctness and information-isolation tests for fixed-root search."""

import pytest

from app.core.fair import BLACK_DARK_POOL, RED_DARK_POOL, deterministic_shuffle
from app.game.board import BLACK, RED, Board
from app.game.engine import JieqiEngine
from app.game.search import FixedRootSearch, SearchStats, search_move


def initial_engine(seed="search-test"):
    return JieqiEngine(Board.new_game(deterministic_shuffle(seed, "red", "black")))


def brute_minimax(searcher, engine, depth, root_side):
    """No pruning: an independent reference for alpha-beta equivalence."""
    side = engine.turn
    moves = engine.all_legal_moves(side)
    if not moves:
        winner = BLACK if side == RED else RED
        return searcher._terminal_value(winner, root_side, depth)
    scores = []
    for move in moves:
        child = engine.clone()
        result = child.apply_move(*move, side)
        assert result.ok
        if result.game_over:
            score = searcher._terminal_value(result.winner, root_side, depth - 1)
        elif depth == 1:
            score = searcher._evaluate(child, root_side)
        else:
            score = brute_minimax(searcher, child, depth - 1, root_side)
        scores.append(score)
    return max(scores) if side == root_side else min(scores)


def test_empty_candidates_and_configuration_are_validated():
    result = search_move([], [], [], RED, worlds=1, depth=1)
    assert result.move is None
    assert result.score is None
    assert result.stats.root_simulations == 0
    with pytest.raises(ValueError, match="worlds"):
        FixedRootSearch(worlds=0)
    with pytest.raises(ValueError, match="depth"):
        FixedRootSearch(depth=0)


def test_search_finds_immediate_king_capture():
    public = [[None for _ in range(9)] for _ in range(10)]
    public[0][4] = {"state": "UP", "code": "R_SHUAI"}
    public[9][4] = {"state": "UP", "code": "B_JIANG"}
    public[4][4] = {"state": "UP", "code": "R_JU"}
    red_captures = RED_DARK_POOL.copy()
    red_captures.remove("R_JU")  # One rook remains face-up on the board.
    captures = red_captures + BLACK_DARK_POOL
    candidates = [((4, 4), (4, 5)), ((4, 4), (9, 4))]

    result = search_move(public, captures, candidates, RED, "king-win", worlds=2, depth=2)
    assert result.move == ((4, 4), (9, 4))
    assert result.score > 0
    assert result.stats.root_simulations == 4


def test_fixed_root_move_is_reused_in_every_world(monkeypatch):
    engine = initial_engine("fixed-root")
    public = engine.board.public_state()
    candidates = engine.all_legal_moves(RED)[:3]
    original_apply = JieqiEngine.apply_move
    root_calls = []

    def observing_apply(self, frm, to, side):
        if self.turn == RED:
            root_calls.append((frm, to))
        return original_apply(self, frm, to, side)

    monkeypatch.setattr(JieqiEngine, "apply_move", observing_apply)
    result = search_move(public, [], candidates, RED, "fixed-root", worlds=3, depth=2)
    assert result.move in candidates
    for move in candidates:
        assert root_calls.count(move) == 3
    assert result.stats.root_simulations == 9


def test_same_public_view_has_identical_search_result_across_real_layouts():
    engine_a = JieqiEngine(Board.new_game(deterministic_shuffle("real-a", "red-a", "black-a")))
    engine_b = JieqiEngine(Board.new_game(deterministic_shuffle("real-b", "red-b", "black-b")))
    assert engine_a.board.public_state() == engine_b.board.public_state()
    candidates = engine_a.all_legal_moves(BLACK)[:3]
    public_a = engine_a.board.public_state()
    public_b = engine_b.board.public_state()

    result_a = search_move(public_a, [], candidates, BLACK, "same-view", worlds=2, depth=2)
    result_b = search_move(public_b, [], candidates, BLACK, "same-view", worlds=2, depth=2)
    assert result_a.move == result_b.move
    assert result_a.scores == result_b.scores


def test_alpha_beta_matches_unpruned_minimax():
    engine = initial_engine("alpha-beta-reference")
    searcher = FixedRootSearch(worlds=1, depth=2)
    stats = SearchStats()
    actual = searcher._alpha_beta(
        engine, depth=2, alpha=-float("inf"), beta=float("inf"),
        root_side=RED, stats=stats,
    )
    expected = brute_minimax(searcher, engine, depth=2, root_side=RED)
    assert actual == expected
    assert stats.nodes > 0
    assert stats.prunes > 0


def test_engine_clone_does_not_share_mutable_board_state():
    original = initial_engine("clone")
    before = original.board.public_state()
    cloned = original.clone()
    move = original.all_legal_moves(RED)[0]
    result = cloned.apply_move(*move, RED)
    assert result.ok
    assert original.board.public_state() == before
    assert original.turn == RED
    assert cloned.turn == BLACK
