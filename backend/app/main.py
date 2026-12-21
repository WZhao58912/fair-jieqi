"""FastAPI entrypoint: HTTP health check + the game WebSocket route."""

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from .game.board import ALL_DARK_SLOTS
from .store import load_game
from .ws.manager import manager

app = FastAPI(title="Provably Fair Jieqi", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # local dev; tighten for production
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "rooms": len(manager.rooms)}


@app.get("/api/games/{game_id}")
def get_game(game_id: str) -> dict:
    """Permanent public audit record for a finished game.

    Returns everything needed to replay the game and independently verify
    the deal: both player seeds, the server seed and its commitment hash,
    the dealt layout, moves and captures.
    """
    record = load_game(game_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown game id")
    record["layout_slots"] = [list(c) for c in ALL_DARK_SLOTS]
    return record


@app.websocket("/ws")
async def game_ws(websocket: WebSocket) -> None:
    await manager.handle(websocket)
