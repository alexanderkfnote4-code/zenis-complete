"""
ZeNis Backend — FastAPI
Raspberry Pi Zero 2W | Port 8000 | http://zenis.local
"""
import os, json, asyncio, logging
from pathlib import Path
from typing import Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

try:
    import serial, serial.tools.list_ports
    SERIAL_OK = True
except ImportError:
    SERIAL_OK = False

BASE        = Path(__file__).parent.parent
STATIC_DIR  = BASE / "static"
PATTERNS    = Path(os.getenv("ZENIS_PATTERNS", "/opt/zenis/patterns"))
SERIAL_PORT = os.getenv("ZENIS_SERIAL", "/dev/ttyUSB0")
SERIAL_BAUD = int(os.getenv("ZENIS_BAUD", "115200"))
PATTERNS.mkdir(parents=True, exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("zenis")

# ── Serial ────────────────────────────────────────────────────────────────────
class Serial:
    def __init__(self): self.s=None; self.ok=False; self.port=SERIAL_PORT
    def connect(self, port=None):
        if not SERIAL_OK: return False
        try:
            self.s=serial.Serial(port or self.port, SERIAL_BAUD, timeout=1)
            self.ok=True; self.port=port or self.port
            log.info(f"Serial OK: {self.port}"); return True
        except Exception as e:
            log.warning(f"Serial: {e}"); self.ok=False; return False
    def disconnect(self):
        try: self.s and self.s.close()
        except: pass
        self.ok=False
    def send(self, data):
        if not self.ok: return False
        try: self.s.write((data.strip()+"\n").encode()); return True
        except Exception as e:
            log.error(f"Serial send: {e}"); self.ok=False; return False
    def readline(self):
        if not self.ok: return None
        try:
            if self.s.in_waiting: return self.s.readline().decode("utf-8","ignore").strip()
        except: self.ok=False
        return None
    def ports(self):
        if not SERIAL_OK: return []
        return [p.device for p in serial.tools.list_ports.comports()]
    def send_pattern(self, content, speed=5):
        lines=[l.strip() for l in content.splitlines() if l.strip() and not l.startswith("#")]
        if not lines: return False
        self.send(f"SPEED:{speed}")
        self.send(f"PATTERN_START:{len(lines)}")
        for l in lines: self.send(l)
        self.send("PATTERN_END")
        log.info(f"Pattern: {len(lines)} pts speed={speed}"); return True

ser = Serial()

# ── WebSocket ─────────────────────────────────────────────────────────────────
class WS:
    def __init__(self): self.clients=[]
    async def connect(self, ws):
        await ws.accept(); self.clients.append(ws)
    def disconnect(self, ws):
        if ws in self.clients: self.clients.remove(ws)
    async def broadcast(self, data):
        dead=[]
        for c in self.clients:
            try: await c.send_json(data)
            except: dead.append(c)
        for d in dead: self.clients.remove(d)

ws = WS()
state = {"playing":False,"paused":False,"pattern":None,"progress":0.0,"speed":50}

@asynccontextmanager
async def lifespan(app):
    log.info("ZeNis start"); ser.connect(); yield
    ser.disconnect(); log.info("ZeNis stop")

app = FastAPI(title="ZeNis", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

class PatternSave(BaseModel): name:str; thr:str; speed:int=5
class SpeedSet(BaseModel): speed:int
class SerialConn(BaseModel): port:str

# ── API ───────────────────────────────────────────────────────────────────────
@app.get("/api/status")
def status():
    return {**state,"serial":ser.ok,"port":ser.port,"serial_lib":SERIAL_OK}

@app.get("/api/serial/ports")
def ports(): return {"ports":ser.ports()}

@app.post("/api/serial/connect")
def conn(b:SerialConn):
    if not ser.connect(b.port): raise HTTPException(400,f"Nu pot conecta la {b.port}")
    return {"ok":True,"port":b.port}

@app.post("/api/serial/disconnect")
def disconn(): ser.disconnect(); return {"ok":True}

@app.get("/api/patterns")
def list_patterns():
    r=[]
    for f in sorted(PATTERNS.glob("*.thr")):
        lines=[l for l in f.read_text().splitlines() if l.strip() and not l.startswith("#")]
        r.append({"id":f.stem,"name":f.stem.replace("_"," "),"points":len(lines)})
    return {"patterns":r}

@app.post("/api/patterns/save")
def save(b:PatternSave):
    safe="".join(c if c.isalnum() or c in" _-" else "_" for c in b.name).strip().replace(" ","_") or "pattern"
    f=PATTERNS/f"{safe}.thr"
    content=b.thr if b.thr.startswith("#") else f"# {b.name}\n# speed:{b.speed}\n\n"+b.thr
    f.write_text(content); log.info(f"Saved: {f}")
    return {"ok":True,"id":safe}

@app.delete("/api/patterns/{pid}")
def delete(pid:str):
    f=PATTERNS/f"{pid}.thr"
    if not f.exists(): raise HTTPException(404,"Not found")
    f.unlink(); return {"ok":True}

@app.get("/api/patterns/{pid}/download")
def download(pid:str):
    f=PATTERNS/f"{pid}.thr"
    if not f.exists(): raise HTTPException(404,"Not found")
    return FileResponse(str(f),filename=f.name,media_type="text/plain")

@app.post("/api/play/{pid}")
async def play(pid:str, speed:int=50):
    f=PATTERNS/f"{pid}.thr"
    if not f.exists(): raise HTTPException(404,"Pattern negăsit")
    if not ser.ok: raise HTTPException(503,"Arduino neconectat")
    if not ser.send_pattern(f.read_text(),speed): raise HTTPException(500,"Eroare serial")
    state.update({"playing":True,"paused":False,"pattern":pid,"progress":0.0,"speed":speed})
    await ws.broadcast({"event":"play","pattern":pid,"speed":speed})
    return {"ok":True}

@app.post("/api/stop")
async def stop():
    ser.send("STOP"); state.update({"playing":False,"paused":False,"pattern":None,"progress":0.0})
    await ws.broadcast({"event":"stopped"}); return {"ok":True}

@app.post("/api/pause")
async def pause():
    ser.send("PAUSE"); state.update({"playing":False,"paused":True})
    await ws.broadcast({"event":"paused"}); return {"ok":True}

@app.post("/api/resume")
async def resume():
    ser.send("RESUME"); state.update({"playing":True,"paused":False})
    await ws.broadcast({"event":"resumed"}); return {"ok":True}

@app.post("/api/speed")
async def speed(b:SpeedSet):
    s=max(1,min(100,b.speed)); state["speed"]=s; ser.send(f"SPEED:{s}"); return {"speed":s}

@app.websocket("/ws")
async def websocket(ws_conn: WebSocket):
    await ws.connect(ws_conn)
    try:
        await ws_conn.send_json({"event":"connected",**state,"serial":ser.ok})
        while True:
            line=ser.readline()
            if line:
                if line.startswith("PROGRESS:"):
                    try: p=float(line.split(":")[1]); state["progress"]=p; await ws.broadcast({"event":"progress","progress":p})
                    except: pass
                elif line=="DONE":
                    state.update({"playing":False,"progress":1.0}); await ws.broadcast({"event":"done"})
                elif line.startswith("ERR:"):
                    await ws.broadcast({"event":"error","message":line[4:]})
            try:
                msg=await asyncio.wait_for(ws_conn.receive_json(),timeout=0.05)
                if msg.get("cmd")=="ping": await ws_conn.send_json({"event":"pong"})
            except asyncio.TimeoutError: pass
            except: break
            await asyncio.sleep(0.1)
    except WebSocketDisconnect: pass
    finally: ws.disconnect(ws_conn)

# ── Serve frontend ────────────────────────────────────────────────────────────
INDEX = STATIC_DIR / "index.html"

@app.get("/")
def root():
    if INDEX.exists(): return FileResponse(str(INDEX))
    return JSONResponse({"status":"ZeNis API OK","docs":"/docs"})

@app.get("/{path:path}")
def spa(path:str):
    # Serve static files if they exist, else fallback to index.html
    f = STATIC_DIR / path
    if f.exists() and f.is_file(): return FileResponse(str(f))
    if INDEX.exists(): return FileResponse(str(INDEX))
    return JSONResponse({"error":"Frontend not found"},404)
