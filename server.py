import asyncio
import random

from contextlib import asynccontextmanager

import socketio
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

W, H = 800, 600
PADDLE_W, PADDLE_H = 10, 80
PADDLE_SPEED = 300
BALL_R = 8
BALL_SPEED = 280
MAX_BALL_SPEED = 700
DT = 1 / 60

state = {
    "left": None,
    "right": None,
    "spectators": set(),
    "next_id": 1,
    "score_left": 0,
    "score_right": 0,
    "left_y": H / 2 - PADDLE_H / 2,
    "right_y": H / 2 - PADDLE_H / 2,
    "ball": {"x": W / 2, "y": H / 2, "vx": 0, "vy": 0},
    "status": "Čekám na hráče...",
    "running": False,
}
lock = asyncio.Lock()


def reset_round():
    state["score_left"] = 0
    state["score_right"] = 0
    state["left_y"] = H / 2 - PADDLE_H / 2
    state["right_y"] = H / 2 - PADDLE_H / 2
    state["ball"] = {"x": W / 2, "y": H / 2, "vx": 0, "vy": 0}
    state["running"] = False
    state["status"] = "Čekám na druhého hráče..."


def update():
    left = state["left"]
    right = state["right"]
    if left is None or right is None:
        state["status"] = "Čekám na druhého hráče..."
        state["ball"]["x"] = W / 2
        state["ball"]["y"] = H / 2
        state["ball"]["vx"] = 0
        state["ball"]["vy"] = 0
        state["running"] = False
        return

    state["status"] = ""
    state["running"] = True

    for key, ykey in (("left", "left_y"), ("right", "right_y")):
        p = state[key]
        inp = (p["input"] if p else {}) or {}
        y = state[ykey]
        if inp.get("up"):
            y -= PADDLE_SPEED * DT
        if inp.get("down"):
            y += PADDLE_SPEED * DT
        if y < 0:
            y = 0
        if y > H - PADDLE_H:
            y = H - PADDLE_H
        state[ykey] = y

    b = state["ball"]
    if b["vx"] == 0 and b["vy"] == 0:
        b["vx"] = BALL_SPEED
        b["vy"] = random.uniform(-120, 120)

    b["x"] += b["vx"] * DT
    b["y"] += b["vy"] * DT

    if b["y"] - BALL_R < 0:
        b["y"] = BALL_R
        b["vy"] = abs(b["vy"])
    if b["y"] + BALL_R > H:
        b["y"] = H - BALL_R
        b["vy"] = -abs(b["vy"])

    left_x = 20
    if b["vx"] < 0 and b["x"] - BALL_R <= left_x + PADDLE_W and b["x"] - BALL_R >= left_x - 5:
        if state["left_y"] <= b["y"] <= state["left_y"] + PADDLE_H:
            b["x"] = left_x + PADDLE_W + BALL_R
            sp = min(MAX_BALL_SPEED, abs(b["vx"]) * 1.05)
            b["vx"] = sp
            hit = (b["y"] - (state["left_y"] + PADDLE_H / 2)) / (PADDLE_H / 2)
            b["vy"] = hit * 250

    right_x = W - 20 - PADDLE_W
    if b["vx"] > 0 and b["x"] + BALL_R >= right_x and b["x"] + BALL_R <= right_x + PADDLE_W + 5:
        if state["right_y"] <= b["y"] <= state["right_y"] + PADDLE_H:
            b["x"] = right_x - BALL_R
            sp = min(MAX_BALL_SPEED, abs(b["vx"]) * 1.05)
            b["vx"] = -sp
            hit = (b["y"] - (state["right_y"] + PADDLE_H / 2)) / (PADDLE_H / 2)
            b["vy"] = hit * 250

    if b["x"] + BALL_R < 0:
        state["score_right"] += 1
        b["x"] = W / 2
        b["y"] = H / 2
        b["vx"] = -BALL_SPEED
        b["vy"] = random.uniform(-120, 120)

    if b["x"] - BALL_R > W:
        state["score_left"] += 1
        b["x"] = W / 2
        b["y"] = H / 2
        b["vx"] = BALL_SPEED
        b["vy"] = random.uniform(-120, 120)


def snapshot():
    return {
        "ball": {"x": state["ball"]["x"], "y": state["ball"]["y"]},
        "paddles": {"left": state["left_y"], "right": state["right_y"]},
        "scores": {"left": state["score_left"], "right": state["score_right"]},
        "status": state["status"],
    }


# Socket.IO server - works over plain HTTP long polling too,
# which is required behind the school reverse proxy.
sio = socketio.AsyncServer(async_mode="asgi", cors_allowed_origins="*")


async def game_loop():
    while True:
        await asyncio.sleep(DT)
        async with lock:
            update()
            snap = snapshot()
        await sio.emit("state", snap)


@asynccontextmanager
async def lifespan(api):
    task = asyncio.create_task(game_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


api = FastAPI(lifespan=lifespan)


@api.get("/healthz")
async def healthz():
    return {"status": "ok"}


@sio.event
async def connect(sid, environ):
    async with lock:
        pid = state["next_id"]
        state["next_id"] += 1
        if state["left"] is None:
            role = 1
            state["left"] = {"id": pid, "sid": sid, "input": {"up": False, "down": False}}
        elif state["right"] is None:
            role = 2
            state["right"] = {"id": pid, "sid": sid, "input": {"up": False, "down": False}}
        else:
            role = 0
            state["spectators"].add(sid)

    await sio.emit("welcome", {"player": role, "width": W, "height": H}, to=sid)


@sio.event
async def input(sid, data):  # noqa: A001 - event name is "input"
    if not isinstance(data, dict):
        return
    async with lock:
        for role, key in ((1, "left"), (2, "right")):
            p = state[key]
            if p is not None and p["sid"] == sid:
                p["input"]["up"] = bool(data.get("up", False))
                p["input"]["down"] = bool(data.get("down", False))
                return


@sio.event
async def disconnect(sid):
    async with lock:
        if state["left"] is not None and state["left"]["sid"] == sid:
            state["left"] = None
        elif state["right"] is not None and state["right"]["sid"] == sid:
            state["right"] = None
        state["spectators"].discard(sid)
        reset_round()


api.mount("/", StaticFiles(directory="static", html=True), name="static")

# Socket.IO lives on /socket.io, everything else falls through to FastAPI.
app = socketio.ASGIApp(sio, other_asgi_app=api, socketio_path="/socket.io")
