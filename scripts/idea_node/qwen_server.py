#!/usr/bin/env python3
"""
qwen_server.py — warm local Qwen3-ASR server for IdeaNode (with idle unload).

- Loads Qwen3-ASR 1.7B lazily on the first /transcribe request.
- Keeps it warm for subsequent notes (2-4 s each).
- Unloads the model after QWEN_IDLE_UNLOAD_MIN minutes (default 15) with no
  requests, freeing the GPU memory; the tiny HTTP process stays up.
- /health reports model state (loaded/loading/idle_seconds).

Endpoints (loopback only, 127.0.0.1:10311):
  GET  /health      -> {"ok": true, "loaded": bool, "loading": bool, "idle_seconds": ...}
  POST /transcribe  {"wav": "/abs/path.wav", "language": null} -> {"text": "..."}
  POST /unload      -> unload model immediately (manual VRAM release / testing)
"""

from __future__ import annotations

import gc
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import idea_node as I

ASR = None
LOADING = False
LAST_USED: float | None = None
MODEL_LOCK = threading.Lock()
PORT = 10311
IDLE_MIN = float(os.environ.get("QWEN_IDLE_UNLOAD_MIN", "15"))
IDLE_SEC = IDLE_MIN * 60
CHECK_EVERY = 30


def unload_model(reason: str) -> None:
    global ASR, LAST_USED
    if ASR is None:
        return
    ASR = None
    LAST_USED = None
    gc.collect()
    try:
        import torch
        torch.cuda.empty_cache()
    except Exception:
        pass
    I.log(f"qwen-server model unloaded — VRAM freed ({reason})")


def idle_monitor() -> None:
    while True:
        time.sleep(CHECK_EVERY)
        with MODEL_LOCK:
            if ASR is not None and LAST_USED is not None and (time.time() - LAST_USED) >= IDLE_SEC:
                unload_model(f"idle for {IDLE_MIN:g} min")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        I.log("qwen-server " + (fmt % args))

    def _send(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send(200, {
                "ok": True,
                "loaded": ASR is not None,
                "loading": LOADING,
                "idle_seconds": round(time.time() - LAST_USED, 1) if LAST_USED else None,
                "idle_unload_min": IDLE_MIN,
            })
        else:
            self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        global ASR, LOADING, LAST_USED
        if self.path == "/unload":
            with MODEL_LOCK:
                unload_model("manual /unload")
            self._send(200, {"ok": True, "loaded": ASR is not None})
            return
        if self.path != "/transcribe":
            self._send(404, {"ok": False, "error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(n) or b"{}")
            wav = Path(payload["wav"])
            if not wav.exists():
                self._send(400, {"ok": False, "error": f"wav missing: {wav}"})
                return
            with MODEL_LOCK:
                if ASR is None:
                    LOADING = True
                    I.log("qwen-server lazy-loading Qwen3-ASR on GPU…")
                    try:
                        ASR = I.QwenASR()
                    finally:
                        LOADING = False
                t0 = time.time()
                text = ASR.transcribe(wav, language=payload.get("language"))
                LAST_USED = time.time()
                I.log(f"qwen-server transcribed in {time.time() - t0:.1f}s; last_used updated")
            self._send(200, {"ok": True, "text": text})
        except Exception as e:
            LOADING = False
            I.log(f"qwen-server ERROR: {type(e).__name__}: {e}")
            self._send(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})


def main() -> int:
    I.log(f"qwen-server starting (cold) on 127.0.0.1:{PORT} — "
          f"idle unload = {IDLE_MIN:g} min")
    threading.Thread(target=idle_monitor, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
