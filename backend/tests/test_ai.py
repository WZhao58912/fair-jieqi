"""Tests for the public-information baseline AI."""

from app.core.fair import BLACK_DARK_POOL, RED_DARK_POOL, deterministic_shuffle
from app.game.ai import choose_move, expected_dark_value, remaining_dark_pool
from app.game.board import BLACK, RED, Board
from app.game.engine import JieqiEngine


def empty_public_board():
    return [[None for _ in range(9)] for _ in range(10)]


def all_candidates(engine, side):
    result = []
    for r in range(10):
        for c in range(9):
            piece = engine.board.get((r, c))
            if piece is not None and engine.operable(piece, side):
                result.extend(((r, c), to) for to in engine.legal_moves((r, c), side))
    return result


def test_remaining_pool_tracks_public_flips_and_captures():
    board = Board.new_game(RED_DARK_POOL + BLACK_DARK_POOL).public_state()
    assert sum(remaining_dark_pool(board, [], RED).values()) == 15
    assert expected_dark_value(board, [], RED) == 320

    board[3][0] = None
    board[4][0] = {"state": "UP", "code": "R_JU"}
    captures = ["R_PAO", "B_ZU"]
    red = remaining_dark_pool(board, captures, RED)
    black = remaining_dark_pool(board, captures, BLACK)
    assert sum(red.values()) == 13
    assert red["R_JU"] == 1
    assert red["R_PAO"] == 1
    assert sum(black.values()) == 14
    assert black["B_ZU"] == 4


def test_ai_prefers_more_valuable_face_up_capture():
    board = empty_public_board()
    board[4][0] = {"state": "UP", "code": "R_MA"}
    board[3][0] = {"state": "UP", "code": "B_PAO"}
    board[3][1] = {"state": "UP", "code": "B_JU"}
    candidates = [((4, 0), (3, 0)), ((4, 0), (3, 1))]
    assert choose_move(board, [], candidates, RED, "capture-test") == ((4, 0), (3, 1))


def test_ai_prioritizes_king_capture():
    board = empty_public_board()
    board[4][0] = {"state": "UP", "code": "R_BING"}
    board[3][0] = {"state": "UP", "code": "B_JU"}
    board[3][1] = {"state": "UP", "code": "B_JIANG"}
    candidates = [((4, 0), (3, 0)), ((4, 0), (3, 1))]
    assert choose_move(board, [], candidates, RED, "king-test") == ((4, 0), (3, 1))


def test_ai_is_deterministic_legal_and_handles_no_moves():
    board = Board.new_game(deterministic_shuffle("server", "red", "black")).public_state()
    candidates = [((6, 0), (5, 0)), ((7, 1), (5, 1)), ((9, 0), (8, 0))]
    first = choose_move(board, [], candidates, BLACK, "repeatable")
    second = choose_move(board, [], list(reversed(candidates)), BLACK, "repeatable")
    assert first == second
    assert first in candidates
    assert choose_move(board, [], [], BLACK, "repeatable") is None


def test_ai_cannot_distinguish_different_hidden_layouts():
    layout_a = deterministic_shuffle("server-a", "red-a", "black-a")
    layout_b = deterministic_shuffle("server-b", "red-b", "black-b")
    assert layout_a != layout_b
    engine_a = JieqiEngine(Board.new_game(layout_a))
    engine_b = JieqiEngine(Board.new_game(layout_b))
    public_a = engine_a.board.public_state()
    public_b = engine_b.board.public_state()
    assert public_a == public_b
    candidates_a = all_candidates(engine_a, BLACK)
    candidates_b = all_candidates(engine_b, BLACK)
    assert candidates_a == candidates_b
    assert choose_move(public_a, [], candidates_a, BLACK, "same-public-view") == choose_move(
        public_b, [], candidates_b, BLACK, "same-public-view"
    )
