import os
import asyncio
import threading
from datetime import datetime, timedelta, timezone

import databento as db
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

app = FastAPI(title="The Trading Floor Market API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

DATASET = "GLBX.MDP3"
SYMBOLS = {
    "MES": "MES.c.0",
    "ES": "ES.c.0",
    "MNQ": "MNQ.c.0",
    "NQ": "NQ.c.0",
}
ROOTS = list(SYMBOLS.keys())

def require_key():
    key = os.getenv("DATABENTO_API_KEY")
    if not key:
        raise HTTPException(
            status_code=503,
            detail="Live market data is not configured. Add DATABENTO_API_KEY to the server environment."
        )
    return key

@app.get("/api/health")
def health():
    return {"ok": True, "provider": "Databento", "dataset": DATASET, "symbols": ROOTS}

@app.get("/api/market")
def market(symbol: str = "MES", interval: int = 5):
    symbol = symbol.upper()
    if symbol not in SYMBOLS:
        raise HTTPException(400, "Unsupported market")
    if interval not in (1, 5, 15, 30, 60, 240, 1440):
        raise HTTPException(400, "Unsupported timeframe")

    key = require_key()
    now = datetime.now(timezone.utc)
    if interval == 1440:
        start = now - timedelta(days=90)
        schema = "ohlcv-1d"
    elif interval in (60, 240):
        start = now - timedelta(days=30)
        schema = "ohlcv-1h"
    else:
        # Pull enough 1-minute bars for the intraday timeframes.
        hours = 24 if interval == 1 else 72
        start = now - timedelta(hours=hours)
        schema = "ohlcv-1m"

    client = db.Historical(key)
    data = client.timeseries.get_range(
        dataset=DATASET,
        schema=schema,
        symbols=[SYMBOLS[symbol]],
        stype_in="continuous",
        start=start.isoformat(),
        end=now.isoformat(),
    )
    df = data.to_df()
    if df.empty:
        return {"symbol": symbol, "live": False, "candles": []}

    # Resample minute bars into requested timeframe when necessary.
    if interval in (5, 15, 30) and schema == "ohlcv-1m":
        rule = f"{interval}min"
        df = df.resample(rule).agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        ).dropna(subset=["open", "high", "low", "close"])
    elif interval == 240 and schema == "ohlcv-1h":
        df = df.resample("4h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        ).dropna(subset=["open", "high", "low", "close"])

    candles = []
    for idx, row in df.tail(800).iterrows():
        ts = idx.to_pydatetime() if hasattr(idx, "to_pydatetime") else idx
        candles.append({
            "time": int(ts.timestamp()),
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "volume": float(row["volume"]) if "volume" in row else 0,
        })

    return {"symbol": symbol, "live": True, "candles": candles}

class MarketHub:
    """One Databento Live session per server process; many browser subscribers."""
    def __init__(self):
        self.lock = threading.Lock()
        self.queues = {}  # queue -> event loop
        self.thread = None
        self.client = None
        self.running = False

    def add(self, loop):
        q = asyncio.Queue(maxsize=100)
        with self.lock:
            self.queues[q] = loop
            if not self.running:
                self.running = True
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()
        return q

    def remove(self, q):
        with self.lock:
            self.queues.pop(q, None)

    def _broadcast(self, payload):
        with self.lock:
            targets = list(self.queues.items())
        for q, loop in targets:
            def put(q=q, payload=payload):
                try:
                    if q.full():
                        q.get_nowait()
                    q.put_nowait(payload)
                except asyncio.QueueFull:
                    pass
            loop.call_soon_threadsafe(put)

    def _run(self):
        key = os.getenv("DATABENTO_API_KEY")
        if not key:
            self.running = False
            return

        while True:
            try:
                client = db.Live(key=key, reconnect_policy="reconnect")
                client.subscribe(
                    dataset=DATASET,
                    schema="ohlcv-1s",
                    stype_in="continuous",
                    symbols=[SYMBOLS[s] for s in ROOTS],
                )
                self.client = client

                def callback(record):
                    # OHLCV-1s records expose ts_event/open/high/low/close/volume.
                    if not hasattr(record, "open"):
                        return
                    symbol = getattr(record, "symbol", None)
                    if not symbol:
                        # Continuous subscriptions can emit the mapped raw symbol.
                        # Use instrument id mapping only if available; otherwise omit.
                        symbol = getattr(record, "stype_out_symbol", None)
                    if not symbol:
                        return
                    root = next((r for r in ROOTS if str(symbol).startswith(r)), None)
                    if not root:
                        return
                    self._broadcast({
                        "type": "bar",
                        "symbol": root,
                        "time": int(record.ts_event // 1_000_000_000),
                        "open": float(record.open),
                        "high": float(record.high),
                        "low": float(record.low),
                        "close": float(record.close),
                        "volume": float(record.volume),
                    })

                client.add_callback(callback)
                client.start()
                client.block_for_close()
            except Exception as exc:
                self._broadcast({"type": "status", "status": "reconnecting", "message": str(exc)[:180]})
                # Avoid a tight reconnect loop.
                import time
                time.sleep(3)
            finally:
                self.client = None

hub = MarketHub()

@app.websocket("/ws/markets")
async def markets_ws(websocket: WebSocket):
    await websocket.accept()
    if not os.getenv("DATABENTO_API_KEY"):
        await websocket.send_json({
            "type": "status",
            "status": "offline",
            "message": "DATABENTO_API_KEY is not configured on the server."
        })
        await websocket.close()
        return

    loop = asyncio.get_running_loop()
    q = hub.add(loop)
    try:
        await websocket.send_json({"type": "status", "status": "connecting"})
        while True:
            msg = await q.get()
            await websocket.send_json(msg)
    except WebSocketDisconnect:
        pass
    finally:
        hub.remove(q)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

@app.get("/")
def root():
    return FileResponse(os.path.join(PROJECT_ROOT, "index.html"))

app.mount("/", StaticFiles(directory=PROJECT_ROOT, html=True), name="site")
