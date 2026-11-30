import asyncio
import random

from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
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
        "type": "state",
        "ball": {"x": state["ball"]["x"], "y": state["ball"]["y"]},
        "paddles": {"left": state["left_y"], "right": state["right_y"]},
        "scores": {"left": state["score_left"], "right": state["score_right"]},
        "status": state["status"],
    }


async def game_loop():
    while True:
        await asyncio.sleep(DT)
        async with lock:
            update()
            snap = snapshot()
            targets = []
            if state["left"]:
                targets.append(state["left"]["ws"])
            if state["right"]:
                targets.append(state["right"]["ws"])
            targets.extend(list(state["spectators"]))
        for ws in targets:
            try:
                await ws.send_json(snap)
            except Exception:
                pass


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(game_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(lifespan=lifespan)


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    await websocket.accept()
    pid = None
    role = 0
    async with lock:
        if state["left"] is None:
            role = 1
            pid = state["next_id"]
            state["next_id"] += 1
            state["left"] = {"id": pid, "ws": websocket, "input": {"up": False, "down": False}}
        elif state["right"] is None:
            role = 2
            pid = state["next_id"]
            state["next_id"] += 1
            state["right"] = {"id": pid, "ws": websocket, "input": {"up": False, "down": False}}
        else:
            role = 0
            pid = state["next_id"]
            state["next_id"] += 1
            state["spectators"].add(websocket)

    await websocket.send_json({"type": "welcome", "player": role, "width": W, "height": H})

    try:
        while True:
            data = await websocket.receive_json()
            if role in (1, 2):
                key = "left" if role == 1 else "right"
                async with lock:
                    p = state[key]
                    if p is not None and p["id"] == pid:
                        inp = p["input"]
                        inp["up"] = bool(data.get("up", False))
                        inp["down"] = bool(data.get("down", False))
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        async with lock:
            if role == 1:
                if state["left"] is not None and state["left"]["id"] == pid:
                    state["left"] = None
            elif role == 2:
                if state["right"] is not None and state["right"]["id"] == pid:
                    state["right"] = None
            else:
                state["spectators"].discard(websocket)
            if role in (1, 2):
                reset_round()


app.mount("/", StaticFiles(directory="static", html=True), name="static")
