#!/usr/bin/env python3
"""
IdeaNode worker — transcribe audio dropped into ~/IdeaNode/inbox.

Design contract (frozen 2026-12-12):
  audio  inbox/<stem>.<ext>   written by phones, synced by Syncthing
  text   notes/<stem>.md      written ONLY here, atomic (.part -> mv)
  fail   failed/<stem>.<ext>  + notes/<stem>.error.md
  Link   text file = audio file with the same stem, .md instead.

Guarantees:
  * idempotent   - skip if notes/<stem>.md already exists
  * crash-safe   - flock, atomic writes, stale temp cleanup
  * never blocks - unreadable file goes to failed/, never silently dropped
  * cold start   - the process exits when the pending queue is empty, so the
                   model leaves VRAM. No idle daemon, by design.

Engines:
  parakeet  NVIDIA Parakeet RNNT 1.1B (most accurate model already on disk)
  whisper   faster-whisper large-v3-turbo (fallback)
"""

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

HOME = Path.home()
ROOT = HOME / "IdeaNode"
INBOX = ROOT / "inbox"
NOTES = ROOT / "notes"
FAILED = ROOT / "failed"
STATE = ROOT / ".state"

LOGSEQ_DIR = HOME / "Logseq Sync 17Sep2025" / "journals"
RUNTIME = HOME / ".local" / "state" / "idea-node"
LOGFILE = RUNTIME / "worker.log"
LOGSEQ_QUEUE = RUNTIME / "logseq-queue"

PARAKEET_PATH = HOME / "AI_MODELS/dictation_models/parakeet/rnnt_1.1b"
WHISPER_PATH = HOME / "AI_MODELS/dictation_models"

AUDIO_EXT = {".m4a", ".mp3", ".wav", ".ogg", ".opus", ".flac", ".aac", ".3gp", ".amr"}
TEMP_MARKS = (".syncthing.", "~syncthing~", ".part", ".tmp", ".swp", ".crdownload")

STABILITY_SECONDS = 10   # file size must be unchanged this long
STABLE_POLLS = 2
IDLE_GRACE = 20          # re-check the inbox this long after it looks empty


# ----------------------------------------------------------------------------- log
def log(msg: str) -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now().astimezone().isoformat(timespec='seconds')} {msg}"
    print(line, flush=True)
    with open(LOGFILE, "a") as fh:
        fh.write(line + "\n")


# ------------------------------------------------------------------- file helpers
def is_temp(p: Path) -> bool:
    n = p.name
    return any(m in n for m in TEMP_MARKS) or n.startswith(".")


def stable(p: Path) -> bool:
    """True only if the file stopped changing (Syncthing finished writing)."""
    try:
        first = p.stat().st_size
        time.sleep(STABILITY_SECONDS)
        return p.stat().st_size == first and first > 0
    except FileNotFoundError:
        return False


def probe_duration(path: Path) -> float:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=30, check=True,
        ).stdout.strip()
        return float(out)
    except Exception:
        return 0.0


def to_wav16(path: Path, dst: Path) -> None:
    """Any container/codec -> 16 kHz mono PCM wav."""
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(path),
         "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)],
        check=True, timeout=1800,
    )


def fmt_dur(sec: float) -> str:
    sec = int(round(sec))
    if sec >= 3600:
        return f"{sec // 3600}h{(sec % 3600) // 60:02d}m"
    if sec >= 60:
        return f"{sec // 60}m{sec % 60:02d}s"
    return f"{sec}s"


# ------------------------------------------------------------------------ engines
def transcribe_whisper(wav: Path) -> str:
    from faster_whisper import WhisperModel
    log("engine=whisper loading large-v3-turbo")
    model = WhisperModel(str(WHISPER_PATH), device="cuda", compute_type="float16")
    segs, _info = model.transcribe(
        str(wav), language="en", beam_size=5, vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
    )
    return " ".join(s.text.strip() for s in segs if s.text.strip())


def _chunk_bounds(audio, sr, max_s=30, srch=2):
    """Split into <=max_s windows, cutting near the quietest point (±srch s)."""
    import numpy as np
    n = len(audio)
    if n <= max_s * sr:
        return [(0, n)]
    bounds, start = [], 0
    while start < n:
        end = start + max_s * sr
        if end >= n:
            bounds.append((start, n))
            break
        lo, hi = max(start + int(sr * 2), end - srch * sr), min(n, end + srch * sr)
        win = audio[lo:hi]
        if len(win) > sr // 2:
            frame = int(hi - lo) // 20 or 1
            idx = int(np.argmin([np.sum(win[i:i + frame] ** 2)
                                 for i in range(0, len(win) - frame, frame)]))
            end = lo + idx * frame
        bounds.append((start, end))
        start = end
    return bounds


def transcribe_parakeet(wav: Path) -> str:
    import numpy as np
    import soundfile as sf
    import torch
    from transformers import AutoModelForRNNT, AutoProcessor

    log("engine=parakeet loading rnnt_1.1b")
    proc = AutoProcessor.from_pretrained(str(PARAKEET_PATH))
    model = AutoModelForRNNT.from_pretrained(
        str(PARAKEET_PATH), dtype=torch.float16, low_cpu_mem_usage=True
    ).to("cuda")
    model.eval()

    audio, sr = sf.read(str(wav), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)

    parts = []
    for a, b in _chunk_bounds(audio, sr):
        clip = audio[a:b]
        if len(clip) < sr * 0.30:
            continue
        inputs = proc(clip, sampling_rate=sr, return_tensors="pt").to("cuda")
        with torch.inference_mode():
            out = model.generate(inputs.input_features.to(dtype=torch.float16))
        txt = proc.tokenizer.decode(out.sequences[0].tolist(), skip_special_tokens=True).strip()
        if txt:
            parts.append(txt)
    return " ".join(parts)


# ------------------------------------------------------------------------- output
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def sentence_list(text: str):
    out = []
    for para in re.split(r"\n{2,}", text):
        for s in SENT_SPLIT.split(para.replace("\n", " ").strip()):
            s = s.strip()
            if s:
                out.append(s)
    return out


def write_note(stem: str, text: str, audio_name: str, dur: float, engine: str,
               recorded: str, device: str) -> Path:
    NOTES.mkdir(parents=True, exist_ok=True)
    body = f"""---
source: idea-node
device: {device}
recorded: {recorded}
duration: {fmt_dur(dur)}
engine: {engine}
audio: {audio_name}
idea_status: raw
tags: []
---
# {recorded[:16].replace('T', ' ')}

{text}

## Triage
- [ ] file into:
"""
    dest = NOTES / f"{stem}.md"
    tmp = dest.with_suffix(".md.part")
    tmp.write_text(body)
    os.replace(tmp, dest)          # atomic: never a half-written synced file
    return dest


def logseq_running() -> bool:
    return subprocess.run(["pgrep", "-fi", "logseq"], capture_output=True).returncode == 0


def build_block(text: str, dur: float, audio: Path, when: datetime) -> str:
    sents = sentence_list(text) or ["(no speech detected)"]
    summary = sents[0][:110] + ("…" if len(sents[0]) > 110 else "")
    lines = [f"- {when.strftime('%H:%M')} — [{fmt_dur(dur)}] {summary}"]
    lines += [f"  - {s}" for s in sents]
    lines.append(f"  - audio path:: {audio}")
    return "\n".join(lines) + "\n"


def append_logseq(text: str, dur: float, audio: Path, when: datetime) -> str:
    """Returns 'appended' | 'queued' | 'skipped'."""
    payload = {"text": text, "dur": dur, "audio": str(audio), "when": when.isoformat()}
    if logseq_running():
        LOGSEQ_QUEUE.mkdir(parents=True, exist_ok=True)
        (LOGSEQ_QUEUE / f"{int(time.time() * 1000)}.json").write_text(json.dumps(payload))
        return "queued"
    if not LOGSEQ_DIR.is_dir():
        return "skipped"
    journal = LOGSEQ_DIR / f"{when.strftime('%Y_%m_%d')}.md"
    block = build_block(text, dur, audio, when)
    existing = journal.read_text() if journal.exists() else ""
    if str(audio) in existing:          # idempotent: never append twice
        return "skipped"
    tmp = journal.with_suffix(".md.part")
    tmp.write_text((existing.rstrip() + "\n\n" if existing.strip() else "") + block)
    os.replace(tmp, journal)
    return "appended"


def drain_logseq_queue() -> None:
    if logseq_running() or not LOGSEQ_QUEUE.is_dir():
        return
    for f in sorted(LOGSEQ_QUEUE.glob("*.json")):
        try:
            p = json.loads(f.read_text())
            append_logseq(p["text"], p["dur"], Path(p["audio"]),
                          datetime.fromisoformat(p["when"]))
            f.unlink()
        except Exception as e:
            log(f"logseq replay failed {f.name}: {e}")
            return


# --------------------------------------------------------------------------- main
def pending_files():
    if not INBOX.is_dir():
        return []
    return sorted(p for p in INBOX.iterdir()
                  if p.is_file() and p.suffix.lower() in AUDIO_EXT and not is_temp(p)
                  and not (NOTES / f"{p.stem}.md").exists())


def process(path: Path, engine: str, fallback: bool) -> bool:
    stem = path.stem
    device = stem.rsplit("_", 1)[-1] if "_" in stem else "unknown"
    recorded = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    dur = probe_duration(path)
    log(f"JOB {path.name} dur={fmt_dur(dur)} device={device}")

    with tempfile.TemporaryDirectory(dir=STATE) as td:
        wav = Path(td) / "a.wav"
        try:
            to_wav16(path, wav)
        except Exception as e:
            log(f"DECODE FAIL {path.name}: {e}")
            FAILED.mkdir(exist_ok=True)
            shutil.move(str(path), FAILED / path.name)
            (NOTES / f"{stem}.error.md").write_text(f"# decode failed\n\n{e}\n")
            return False

        used, text = engine, ""
        try:
            text = transcribe_parakeet(wav) if engine == "parakeet" else transcribe_whisper(wav)
        except Exception as e:
            log(f"ENGINE FAIL {engine}: {e}")
            if fallback and engine == "parakeet":
                try:
                    log("falling back to whisper")
                    text, used = transcribe_whisper(wav), "whisper"
                except Exception as e2:
                    log(f"FALLBACK FAIL: {e2}")
                    return False
            else:
                return False

    if not text.strip():
        text = "_(no speech detected)_"
    note = write_note(stem, text, path.name, dur, used, recorded.isoformat(), device)
    how = append_logseq(text, dur, path, recorded)
    log(f"DONE {note.name} engine={used} logseq={how} chars={len(text)}")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="parakeet", choices=["parakeet", "whisper"])
    ap.add_argument("--no-fallback", action="store_true")
    ap.add_argument("--once", action="store_true", help="single pass, no idle grace")
    args = ap.parse_args()

    for d in (INBOX, NOTES, FAILED, STATE, RUNTIME):
        d.mkdir(parents=True, exist_ok=True)

    lock_path = STATE / "worker.lock"
    lock = open(lock_path, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("another worker holds the lock — exiting")
        return 0

    # stale temp files from a crashed run
    for f in STATE.glob("tmp*"):
        if time.time() - f.stat().st_mtime > 3600:
            shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink()

    drain_logseq_queue()

    jobs = pending_files()
    if not jobs:
        log("queue empty — nothing to do, exiting (no model loaded)")
        return 0

    log(f"queue: {len(jobs)} file(s)")
    ok = 0
    for p in jobs:
        if not stable(p):
            log(f"SKIP (still being written): {p.name}")
            continue
        ok += 1 if process(p, args.engine, not args.no_fallback) else 0

    if not args.once and ok:
        time.sleep(IDLE_GRACE)
        rest = pending_files()
        if rest:
            log(f"late arrivals: {len(rest)} — continuing")
            for p in rest:
                if stable(p):
                    process(p, args.engine, not args.no_fallback)

    log(f"finished — {ok} transcribed. Exiting (VRAM released).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
