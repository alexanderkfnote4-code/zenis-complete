"""
ZeNis Backend — FastAPI
Rulează pe Raspberry Pi Zero 2W
Port: 8000  |  http://zenis.local
"""

import os
import json
import asyncio
import logging
from pathlib import Path
from typing import Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# ── Încearcă să importe pyserial — nu crasha dacă lipsește ───────────────────
try:
    import serial
    import serial.tools.list_ports
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False

# ── Paths & Config ────────────────────────────────────────────────────────────
BASE_DIR       = Path(__file__).parent
FRONTEND_BUILD = BASE_DIR.parent / "frontend" / "build"
PATTERNS_DIR   = Path(os.getenv("ZENIS_PATTERNS", "/opt/zenis/patterns"))
SERIAL_PORT    = os.getenv("ZENIS_SERIAL", "/dev/ttyUSB0")
SERIAL_BAUD    = int(os.getenv("ZENIS_BAUD", "115200"))

PATTERNS_DIR.mkdir(parents=True, exist_ok=True)

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("zenis")

# ── Serial Manager ────────────────────────────────────────────────────────────
class SerialManager:
    def __init__(self):
        self.port: Optional[object] = None
        self.connected = False
        self.port_name = SERIAL_PORT

    def connect(self, port: str = None) -> bool:
        if not SERIAL_AVAILABLE:
            log.warning("pyserial nu e instalat")
            return False
        p = port or self.port_name
        try:
            self.port = serial.Serial(p, SERIAL_BAUD, timeout=1)
            self.connected = True
            self.port_name = p
            log.info(f"Serial conectat: {p} @ {SERIAL_BAUD}")
            return True
        except Exception as e:
            log.warning(f"Serial indisponibil ({p}): {e}")
            self.connected = False
            return False

    def disconnect(self):
        if self.port:
            try:
                self.port.close()
            except Exception:
                pass
        self.connected = False

    def send(self, data: str) -> bool:
        if not self.connected or not self.port:
            return False
        try:
            self.port.write((data.strip() + "\n").encode("utf-8"))
            return True
        except Exception as e:
            log.error(f"Serial write error: {e}")
            self.connected = False
            return False

    def readline(self) -> Optional[str]:
        if not self.connected or not self.port:
            return None
        try:
            if self.port.in_waiting:
                return self.port.readline().decode("utf-8", errors="ignore").strip()
        except Exception:
            self.connected = False
        return None

    def available_ports(self) -> list:
        if not SERIAL_AVAILABLE:
            return []
        return [p.device for p in serial.tools.list_ports.comports()]

    def send_pattern(self, thr_content: str, speed: int = 5) -> bool:
        lines = [l.strip() for l in thr_content.splitlines()
                 if l.strip() and not l.startswith("#")]
        if not lines:
            return False
        self.send(f"SPEED:{speed}")
        self.send(f"PATTERN_START:{len(lines)}")
        for line in lines:
            self.send(line)
        self.send("PATTERN_END")
        log.info(f"Pattern trimis: {len(lines)} puncte, speed={speed}")
        return True


ser = SerialManager()

# ── WebSocket Manager ─────────────────────────────────────────────────────────
class WSManager:
    def __init__(self):
        self.clients: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.clients.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.clients:
            self.clients.remove(ws)

    async def broadcast(self, data: dict):
        dead = []
        for client in self.clients:
            try:
                await client.send_json(data)
            except Exception:
                dead.append(client)
        for d in dead:
            self.clients.remove(d)


ws_mgr = WSManager()

# ── App State ─────────────────────────────────────────────────────────────────
state = {
    "playing": False,
    "paused": False,
    "current_pattern": None,
    "progress": 0.0,
    "speed": 50,
}

# ── Lifespan ──────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("ZeNis backend pornit.")
    ser.connect()  # încearcă serial — nu crasha dacă nu e Arduino
    yield
    ser.disconnect()
    log.info("ZeNis backend oprit.")

# ── FastAPI ───────────────────────────────────────────────────────────────────
app = FastAPI(title="ZeNis", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Pydantic models ───────────────────────────────────────────────────────────
class PatternSave(BaseModel):
    name: str
    thr: str
    speed: int = 5

class SpeedSet(BaseModel):
    speed: int

class SerialConn(BaseModel):
    port: str

# ── Status ────────────────────────────────────────────────────────────────────
@app.get("/api/status")
async def get_status():
    return {
        **state,
        "serial_connected": ser.connected,
        "serial_port":      ser.port_name,
        "serial_available": SERIAL_AVAILABLE,
    }

# ── Serial ────────────────────────────────────────────────────────────────────
@app.get("/api/serial/ports")
async def list_ports():
    return {"ports": ser.available_ports()}

@app.post("/api/serial/connect")
async def connect_serial(body: SerialConn):
    ok = ser.connect(body.port)
    if not ok:
        raise HTTPException(400, f"Nu pot conecta la {body.port}")
    return {"connected": True, "port": body.port}

@app.post("/api/serial/disconnect")
async def disconnect_serial():
    ser.disconnect()
    return {"connected": False}

# ── Patterns ──────────────────────────────────────────────────────────────────
@app.get("/api/patterns")
async def list_patterns():
    result = []
    for f in sorted(PATTERNS_DIR.glob("*.thr")):
        try:
            content = f.read_text()
            lines = [l for l in content.splitlines()
                     if l.strip() and not l.startswith("#")]
            result.append({
                "id":       f.stem,
                "name":     f.stem.replace("_", " "),
                "filename": f.name,
                "points":   len(lines),
                "size":     f.stat().st_size,
            })
        except Exception:
            pass
    return {"patterns": result}

@app.post("/api/patterns/save")
async def save_pattern(body: PatternSave):
    # Sanitize name
    safe = "".join(c if c.isalnum() or c in " _-" else "_" for c in body.name).strip()
    safe = safe.replace(" ", "_") or "pattern"
    filepath = PATTERNS_DIR / f"{safe}.thr"

    content = body.thr.strip()
    if not content.startswith("#"):
        content = (
            f"# ZeNis Pattern: {body.name}\n"
            f"# Speed: {body.speed}\n\n"
        ) + content

    filepath.write_text(content)
    log.info(f"Pattern salvat: {filepath}")
    return {"saved": True, "id": safe, "filename": filepath.name}

@app.delete("/api/patterns/{pattern_id}")
async def delete_pattern(pattern_id: str):
    f = PATTERNS_DIR / f"{pattern_id}.thr"
    if not f.exists():
        raise HTTPException(404, "Pattern negăsit")
    f.unlink()
    return {"deleted": True}

@app.get("/api/patterns/{pattern_id}/download")
async def download_pattern(pattern_id: str):
    f = PATTERNS_DIR / f"{pattern_id}.thr"
    if not f.exists():
        raise HTTPException(404, "Pattern negăsit")
    return FileResponse(str(f), filename=f.name, media_type="text/plain")

# ── Playback ──────────────────────────────────────────────────────────────────
@app.post("/api/play/{pattern_id}")
async def play_pattern(pattern_id: str, speed: int = 50):
    f = PATTERNS_DIR / f"{pattern_id}.thr"
    if not f.exists():
        raise HTTPException(404, "Pattern negăsit")
    if not ser.connected:
        raise HTTPException(503, "Arduino neconectat pe serial")

    ok = ser.send_pattern(f.read_text(), speed)
    if not ok:
        raise HTTPException(500, "Eroare trimitere la Arduino")

    state.update({"playing": True, "paused": False,
                  "current_pattern": pattern_id, "progress": 0.0, "speed": speed})
    await ws_mgr.broadcast({"event": "play_start", "pattern": pattern_id, "speed": speed})
    return {"playing": True, "pattern": pattern_id}

@app.post("/api/stop")
async def stop():
    ser.send("STOP")
    state.update({"playing": False, "paused": False,
                  "current_pattern": None, "progress": 0.0})
    await ws_mgr.broadcast({"event": "stopped"})
    return {"stopped": True}

@app.post("/api/pause")
async def pause():
    ser.send("PAUSE")
    state["paused"] = True
    state["playing"] = False
    await ws_mgr.broadcast({"event": "paused"})
    return {"paused": True}

@app.post("/api/resume")
async def resume():
    ser.send("RESUME")
    state["paused"] = False
    state["playing"] = True
    await ws_mgr.broadcast({"event": "resumed"})
    return {"resumed": True}

@app.post("/api/speed")
async def set_speed(body: SpeedSet):
    spd = max(1, min(100, body.speed))
    state["speed"] = spd
    ser.send(f"SPEED:{spd}")
    return {"speed": spd}

# ── WebSocket ─────────────────────────────────────────────────────────────────
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws_mgr.connect(ws)
    try:
        await ws.send_json({"event": "connected", **state,
                            "serial": ser.connected})
        while True:
            # Citim de la Arduino
            line = ser.readline()
            if line:
                if line.startswith("PROGRESS:"):
                    try:
                        pct = float(line.split(":")[1])
                        state["progress"] = pct
                        await ws_mgr.broadcast({"event": "progress", "progress": pct})
                    except ValueError:
                        pass
                elif line == "DONE":
                    state.update({"playing": False, "progress": 1.0})
                    await ws_mgr.broadcast({"event": "done"})
                elif line.startswith("ERR:"):
                    await ws_mgr.broadcast({"event": "error", "message": line[4:]})

            # Citim de la client WS
            try:
                msg = await asyncio.wait_for(ws.receive_json(), timeout=0.05)
                if msg.get("cmd") == "ping":
                    await ws.send_json({"event": "pong"})
            except asyncio.TimeoutError:
                pass
            except Exception:
                break

            await asyncio.sleep(0.1)

    except WebSocketDisconnect:
        pass
    finally:
        ws_mgr.disconnect(ws)

# ── Serve React (SPA) ─────────────────────────────────────────────────────────
if FRONTEND_BUILD.exists():
    # Servim fișierele statice React
    app.mount(
        "/static",
        StaticFiles(directory=str(FRONTEND_BUILD / "static")),
        name="static",
    )

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        # Fișiere specifice (favicon, manifest, etc.)
        specific = FRONTEND_BUILD / full_path
        if specific.exists() and specific.is_file():
            return FileResponse(str(specific))
        # Orice altceva → index.html (SPA routing)
        return FileResponse(str(FRONTEND_BUILD / "index.html"))

else:
    @app.get("/")
    async def no_frontend():
        return JSONResponse({
            "status": "ZeNis API rulează",
            "warning": "Frontend nu e build-uit",
            "fix": "cd /opt/zenis/frontend && npm run build",
            "api_docs": "/docs",
        })
