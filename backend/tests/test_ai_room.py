"""Room-manager tests for AI games and PVP regressions."""

import asyncio
import json

from app.core.fair import commit_seed
from app.ws import manager as manager_module
from app.ws.manager import (
    BLACK,
    GAME_OVER,
    PLAYING,
    RED,
    SEED_REVEAL,
    RoomManager,
)


class FakeWebSocket:
    def __init__(self):
        self.messages = []

    async def send_text(self, raw):
        self.messages.append(json.loads(raw))

    def of_type(self, message_type):
        return [message for message in self.messages if message["type"] == message_type]


async def start_ai_game(monkeypatch):
    monkeypatch.setattr(manager_module, "AI_MOVE_DELAY", 0)
    rooms = RoomManager()
    ws = FakeWebSocket()
    room, side = rooms._create(ws, vs_ai=True)
    assert side == RED
    assert room.players[BLACK].is_ai
    await rooms._begin_seed_phase(room)
    assert room.players[BLACK].seed_hash == commit_seed(room.players[BLACK].seed)
    assert all("server_seed" not in message for message in ws.messages)

    await rooms._submit_seed_commit(room, RED, commit_seed("human-seed"))
    assert room.state == SEED_REVEAL
    reveal = ws.of_type("SEED_REVEAL_BEGIN")[0]
    assert reveal["p2_seed_hash"] == room.players[BLACK].seed_hash
    await rooms._submit_seed(room, RED, "human-seed")
    assert room.state == PLAYING
    return rooms, room, ws


def test_ai_seed_flow_and_automatic_reply(monkeypatch):
    async def run():
        rooms, room, ws = await start_ai_game(monkeypatch)
        await rooms._move(room, RED, (3, 0), (4, 0))
        assert room.ai_task is not None
        await asyncio.wait_for(room.ai_task, timeout=1)

        assert [move["side"] for move in room.moves] == [RED, BLACK]
        assert room.engine.turn == RED
        move_results = ws.of_type("MOVE_RESULT")
        assert [message["side"] for message in move_results] == [RED, BLACK]
        dark_cells = [
            cell for row in move_results[-1]["board"] for cell in row
            if cell and cell["state"] == "DARK"
        ]
        assert all(set(cell) == {"state", "initial_owner"} for cell in dark_cells)

    asyncio.run(run())


def test_disconnect_cancels_pending_ai_and_removes_room(monkeypatch):
    async def run():
        monkeypatch.setattr(manager_module, "AI_MOVE_DELAY", 10)
        rooms = RoomManager()
        ws = FakeWebSocket()
        room, _ = rooms._create(ws, vs_ai=True)
        await rooms._begin_seed_phase(room)
        await rooms._submit_seed_commit(room, RED, commit_seed("human-seed"))
        await rooms._submit_seed(room, RED, "human-seed")
        await rooms._move(room, RED, (3, 0), (4, 0))
        task = room.ai_task
        await rooms._disconnect(room, RED)
        try:
            await asyncio.wait_for(task, timeout=1)
        except asyncio.CancelledError:
            pass
        assert task.cancelled() or task.done()
        assert room.id not in rooms.rooms
        assert len(room.moves) == 1

    asyncio.run(run())


def test_pvp_does_not_schedule_ai(monkeypatch):
    async def run():
        monkeypatch.setattr(manager_module, "AI_MOVE_DELAY", 0)
        rooms = RoomManager()
        red_ws, black_ws = FakeWebSocket(), FakeWebSocket()
        room, _ = rooms._create(red_ws)
        joined_room, side = await rooms._join(black_ws, room.id)
        assert joined_room is room and side == BLACK
        await rooms._submit_seed_commit(room, RED, commit_seed("red-seed"))
        await rooms._submit_seed_commit(room, BLACK, commit_seed("black-seed"))
        await rooms._submit_seed(room, RED, "red-seed")
        await rooms._submit_seed(room, BLACK, "black-seed")
        await rooms._move(room, RED, (3, 0), (4, 0))
        await asyncio.sleep(0)
        assert room.ai_task is None
        assert len(room.moves) == 1
        assert len(black_ws.of_type("MOVE_RESULT")) == 1

    asyncio.run(run())


def test_ai_wins_when_human_refuses_to_reveal(monkeypatch):
    async def run():
        monkeypatch.setattr(manager_module, "REVEAL_TIMEOUT", 0.01)
        rooms = RoomManager()
        ws = FakeWebSocket()
        room, _ = rooms._create(ws, vs_ai=True)
        await rooms._begin_seed_phase(room)
        await rooms._submit_seed_commit(room, RED, commit_seed("human-seed"))
        await asyncio.sleep(0.03)
        assert room.state == GAME_OVER
        over = ws.of_type("GAME_OVER")[0]
        assert over["reason"] == "SEED_ABORT"
        assert over["winner"] == BLACK
        assert over["p2_seed"] == room.players[BLACK].seed

    asyncio.run(run())
