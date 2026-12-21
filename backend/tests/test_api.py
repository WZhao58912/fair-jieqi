"""HTTP API tests: permanent game archive endpoint."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app import store
from app.core.fair import STANDARD_DARK_PIECES, commit_seed
from app.main import app
from app.ws.manager import BLACK, RED, RoomManager


@pytest.fixture()
def archived_game(tmp_path, monkeypatch):
    """Save one synthetic finished game into a throwaway DB."""
    monkeypatch.setenv("JIEQI_DB", str(tmp_path / "games.db"))
    layout = list(STANDARD_DARK_PIECES)
    game_id = store.save_game(
        server_seed="s" * 64,
        server_seed_hash=commit_seed("s" * 64),
        p1_seed="a" * 32,
        p2_seed="b" * 32,
        layout=layout,
        winner="red",
        reason="CHECKMATE",
        moves=[{"from": [1, 0], "to": [2, 0], "side": "red"}],
        captures=[{"by": "red", "piece": "B_ZU"}],
    )
    return game_id, layout


def test_get_archived_game(archived_game):
    game_id, layout = archived_game
    client = TestClient(app)
    resp = client.get(f"/api/games/{game_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["game_id"] == game_id
    assert data["layout"] == layout
    assert data["winner"] == "red"
    assert data["reason"] == "CHECKMATE"
    assert data["server_seed"] == "s" * 64
    # slot list is served alongside so clients can map layout -> squares
    assert len(data["layout_slots"]) == 30
    assert len(data["moves"]) == 1
    assert len(data["captures"]) == 1


def test_unknown_game_id_returns_404(archived_game):
    client = TestClient(app)
    resp = client.get("/api/games/deadbeef")
    assert resp.status_code == 404


class FakeWebSocket:
    def __init__(self):
        self.messages = []

    async def send_text(self, raw):
        self.messages.append(json.loads(raw))

    def of_type(self, message_type):
        return [m for m in self.messages if m["type"] == message_type]


def test_finished_game_is_archived_and_linked(tmp_path, monkeypatch):
    """A room that reaches GAME_OVER with a dealt layout lands in the DB,
    and the broadcast carries the new archive id."""
    monkeypatch.setenv("JIEQI_DB", str(tmp_path / "games.db"))

    async def run():
        rooms = RoomManager()
        ws = FakeWebSocket()
        room, side = rooms._create(ws, vs_ai=True)
        # simulate a started game: seeds revealed, layout dealt
        room.server_seed = "srv" * 20
        room.server_seed_hash = commit_seed(room.server_seed)
        room.players[RED].seed = "r" * 32
        room.players[BLACK].seed = "b" * 32
        room.layout = list(STANDARD_DARK_PIECES)
        room.moves = [{"side": RED, "from": [3, 0], "to": [4, 0], "flipped": "R_BING", "captured": None}]
        room.captures = []
        await rooms._broadcast_game_over(room, RED, "CHECKMATE")
        return ws

    ws = asyncio.run(run())
    over = ws.of_type("GAME_OVER")[0]
    game_id = over["game_id"]
    assert game_id and len(game_id) == 8

    record = store.load_game(game_id)
    assert record is not None
    assert record["winner"] == RED
    assert record["reason"] == "CHECKMATE"
    assert record["layout"] == list(STANDARD_DARK_PIECES)
    assert record["moves"] == [{"side": RED, "from": [3, 0], "to": [4, 0], "flipped": "R_BING", "captured": None}]


def test_seed_abort_game_is_not_archived(tmp_path, monkeypatch):
    """Games aborted before the deal (SEED_ABORT) must not be persisted."""
    monkeypatch.setenv("JIEQI_DB", str(tmp_path / "games.db"))

    async def run():
        rooms = RoomManager()
        ws = FakeWebSocket()
        room, side = rooms._create(ws, vs_ai=True)
        room.server_seed = "srv" * 20
        room.server_seed_hash = commit_seed(room.server_seed)
        room.players[RED].seed = None
        room.players[BLACK].seed = "b" * 32
        assert room.layout is None  # deal never happened
        await rooms._broadcast_game_over(room, BLACK, "SEED_ABORT")
        return ws

    ws = asyncio.run(run())
    over = ws.of_type("GAME_OVER")[0]
    assert over["game_id"] is None
