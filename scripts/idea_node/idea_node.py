#!/usr/bin/env python3
"""
idea_node.py — voice-note pipeline (Qwen3-ASR 1.7B -> Logseq daily note).

Flow (printed step by step on every run):
  1. Scan   ~/IdeaNode/inbox for audio files
  2. Index  ~/.local/state/idea-node/tracker.json  (who is done / new / failed)
  3. Sync   wait for the Syncthing IdeaNode folder to be idle
  4. Wait   file size stable (still being written?)
  5. ASR    Qwen3-ASR 1.7B (local, GPU, bf16) -> text
  6. Write  append to Logseq journals/YYYY_MM_DD.md under "## Voice Notes"
            (the day is read from the audio filename, not file mtime)

Idempotent: the tracker marks each stem done; the journal is also scanned for
the audio filename so a second append is impossible.

Usage:
  idea_node.py                 # process new files, print every step
  idea_node.py --status        # inventory only (files / done / new / failed)
  idea_node.py --dry-run       # show what would happen, call no model
  idea_node.py --no-sync-wait  # skip the Syncthing gate
  idea_node.py --force         # re-process a done file (by stem)
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

HOME = Path.home()
ROOT = HOME / "IdeaNode"
INBOX = ROOT / "inbox"
NOTES = ROOT / "notes"                       # legacy parakeet notes (backfill only)
STATE = ROOT / ".state"
LOGSEQ_DIR = HOME / "Logseq Sync 17Sep2025" / "journals"
RUNTIME = HOME / ".local" / "state" / "idea-node"
TRACKER = RUNTIME / "tracker.json"
LOGFILE = RUNTIME / "worker.log"
RUN_LOCK = RUNTIME / "run.lock"
SYNC_CONFIG = HOME / ".config" / "syncthing" / "config.xml"
SYNCTHING_FOLDER = "ideanode"

MODEL_DIR = HOME / "AI_MODELS/dictation_models/qwen3-asr"
ENGINE_NAME = "qwen3-asr-1.7b"

AUDIO_EXT = {".m4a", ".mp3", ".wav", ".ogg", ".opus", ".flac", ".aac", ".3gp", ".amr"}
TEMP_MARKS = (".syncthing.", "~syncthing~", ".part", ".tmp", ".swp", ".crdownload")
IGNORE_PREFIX = "."
STABLE_POLLS = 2
STABLE_INTERVAL = 1.5
SYNCTHING_TIMEOUT = 45


# ----------------------------------------------------------------------------- log
JSON_MODE = False


def emit_json(obj: dict) -> None:
    if JSON_MODE:
        print(json.dumps(obj, ensure_ascii=False))


def log(msg: str) -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now().astimezone().isoformat(timespec='seconds')} {msg}"
    if JSON_MODE:
        print(line, file=sys.stderr, flush=True)
    else:
        print(line, flush=True)
    with open(LOGFILE, "a") as fh:
        fh.write(line + "\n")


def stage(n: int, msg: str) -> None:
    log(f"[{n}/6] {msg}")


# ------------------------------------------------------------------------- tracker
def load_tracker() -> dict:
    if TRACKER.exists():
        try:
            data = json.loads(TRACKER.read_text())
            if isinstance(data, dict) and isinstance(data.get("files"), dict):
                return data
        except Exception as e:
            log(f"tracker unreadable ({e}) — starting fresh")
    return {"updated": None, "files": {}}


def save_tracker(t: dict) -> None:
    # TRACKER may be a symlink into the Logseq repo — replace the REAL file,
    # never the symlink itself.
    target = TRACKER.resolve() if TRACKER.is_symlink() else TRACKER
    target.parent.mkdir(parents=True, exist_ok=True)
    t["updated"] = datetime.now().astimezone().isoformat(timespec="seconds")
    tmp = target.with_name("." + target.name + ".part")
    tmp.write_text(json.dumps(t, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, target)


def backfill(t: dict, inbox_files: list[Path], exclude_stems: set[str]) -> int:
    """Mark files that already have a legacy notes/<stem>.md as done."""
    added = 0
    for p in inbox_files:
        if p.stem in t["files"] or p.stem in exclude_stems:
            continue
        legacy = NOTES / f"{p.stem}.md"
        if legacy.exists():
            t["files"][p.stem] = {
                "audio": p.name,
                "size": p.stat().st_size,
                "status": "done",
                "migrated": True,
                "legacy_note": str(legacy),
                "processed_at": datetime.fromtimestamp(legacy.stat().st_mtime)
                .astimezone().isoformat(timespec="seconds"),
            }
            added += 1
    return added


# ---------------------------------------------------------------- file scanning
def is_temp(p: Path) -> bool:
    n = p.name
    return (
        any(m in n for m in TEMP_MARKS)
        or n.startswith(IGNORE_PREFIX)
        or not p.is_file()
        or p.suffix.lower() not in AUDIO_EXT
    )


def inbox_audio() -> list[Path]:
    if not INBOX.is_dir():
        return []
    return sorted(p for p in INBOX.iterdir() if not is_temp(p))


def pending(t: dict, files: list[Path]) -> list[Path]:
    out = []
    for p in files:
        rec = t["files"].get(p.stem)
        if rec is None:
            out.append(p)
        elif rec.get("status") == "failed" and rec.get("attempts", 1) < 3:
            out.append(p)
    return out


# ------------------------------------------------------------------- date parse
RE_FOSSIFY = re.compile(r"^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})(?:_(.+))?$")
RE_RECORDING = re.compile(
    r"^recording(\d{4})-(\d{2})-(\d{2})[ _](\d{2})[-:](\d{2})[-:](\d{2})(?: \((\d+)\))?$"
)


def recorded_time(path: Path) -> tuple[datetime, str]:
    """Return (local datetime, device token) — day comes from the filename first."""
    m = RE_FOSSIFY.match(path.stem)
    if m:
        y, mo, d, h, mi, s, token = m.groups()
        dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s)).astimezone()
        return dt, (token or "unknown")
    m = RE_RECORDING.match(path.stem)
    if m:
        y, mo, d, h, mi, s, dup = m.groups()
        dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s)).astimezone()
        return dt, "moto"
    dt = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    return dt, "unknown"


# ------------------------------------------------------------------ syncthing gate
def _syncthing_apikey() -> str | None:
    try:
        txt = SYNC_CONFIG.read_text()
        m = re.search(r"<apikey>([^<]+)</apikey>", txt)
        return m.group(1).strip() if m else None
    except Exception:
        return None


def syncthing_status() -> dict | None:
    key = _syncthing_apikey()
    if not key:
        return None
    q = urllib.parse.urlencode({"folder": SYNCTHING_FOLDER})
    req = urllib.request.Request(
        f"http://127.0.0.1:8384/rest/db/status?{q}",
        headers={"X-API-Key": key},
    )
    try:
        with urllib.request.urlopen(req, timeout=2) as r:
            return json.loads(r.read())
    except Exception:
        return None


def wait_syncthing_idle(timeout: int = SYNCTHING_TIMEOUT) -> bool:
    """True when the IdeaNode folder is idle with nothing left to pull."""
    if not INBOX.is_dir():
        return True
    deadline = time.time() + timeout
    last_state = "unknown"
    consecutive = 0
    while time.time() < deadline:
        st = syncthing_status()
        if st is None:
            log("syncthing API unreachable — continuing with file stability only")
            return True
        busy = (
            st.get("state") != "idle"
            or st.get("needFiles", 0) != 0
            or st.get("needBytes", 0) != 0
            or st.get("pullErrors", 0) != 0
        )
        last_state = f"state={st.get('state')} needFiles={st.get('needFiles')} needBytes={st.get('needBytes')} pullErrors={st.get('pullErrors')}"
        if busy:
            consecutive = 0
            log(f"waiting for Syncthing: {last_state}")
        else:
            consecutive += 1
            if consecutive >= 2:
                log(f"syncthing idle ({last_state})")
                return True
        time.sleep(1.5)
    log(f"syncthing still busy after {timeout}s ({last_state}) — skipping this run")
    return False


def stable(path: Path) -> bool:
    """Wait until the file's size is unchanged for STABLE_POLLS checks."""
    try:
        prev = path.stat().st_size
        for i in range(STABLE_POLLS):
            time.sleep(STABLE_INTERVAL)
            cur = path.stat().st_size
            if cur != prev or cur == 0:
                return False
            prev = cur
        return True
    except FileNotFoundError:
        return False


def wait_stable(path: Path, timeout: int = 60) -> bool:
    """Keep polling until the file stops changing (or timeout)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if stable(path):
            return True
    return False


def syncthing_busy_info() -> tuple[bool, dict]:
    st = syncthing_status()
    if st is None:
        return False, {"state": "unknown"}
    info = {
        "state": st.get("state"),
        "needFiles": st.get("needFiles", 0),
        "needBytes": st.get("needBytes", 0),
        "pullErrors": st.get("pullErrors", 0),
    }
    busy = (
        info["state"] != "idle"
        or info["needFiles"] != 0
        or info["needBytes"] != 0
        or info["pullErrors"] != 0
    )
    return busy, info


# ---------------------------------------------------------------------- the ASR
def to_wav16(src: Path, dst: Path) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src),
         "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)],
        check=True, timeout=1800,
    )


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


class QwenASR:
    """Local Qwen3-ASR 1.7B loaded from the original-format checkpoint folder."""

    def __init__(self) -> None:
        import json as _json
        import torch
        from transformers import (
            AutoTokenizer, Qwen3ASRFeatureExtractor, Qwen3ASRProcessor,
            Qwen3ASRConfig, Qwen3ASRForConditionalGeneration,
        )
        import transformers.models.qwen3_asr.convert_qwen3_asr_to_hf as conv

        self.torch = torch
        t0 = time.time()
        self.model_dir = MODEL_DIR
        tok = AutoTokenizer.from_pretrained(str(MODEL_DIR))
        chat_template = _json.load(open(MODEL_DIR / "chat_template.json"))["chat_template"]
        self.proc = Qwen3ASRProcessor(Qwen3ASRFeatureExtractor(), tok, chat_template=chat_template)

        cfg = Qwen3ASRConfig(**conv.clean_config(MODEL_DIR, "asr"))
        model = Qwen3ASRForConditionalGeneration(cfg).to(torch.bfloat16)
        state = conv.load_state_dict(MODEL_DIR)
        state = conv.convert_state_dict(state, conv.STATE_DICT_MAPPING_ASR)
        res = model.load_state_dict(state, strict=True)
        del state
        if res.missing_keys or res.unexpected_keys:
            raise RuntimeError(
                f"model load mismatch: missing={len(res.missing_keys)} unexpected={len(res.unexpected_keys)}"
            )
        model.eval().to("cuda:0")
        self.model = model
        log(f"model ready in {time.time() - t0:.1f}s ({ENGINE_NAME})")

    def transcribe(self, wav: Path, language: str | None = None) -> str:
        torch = self.torch
        inputs = self.proc.apply_transcription_request(audio=str(wav), language=language)
        inputs["input_features"] = inputs["input_features"].to("cuda:0", dtype=torch.bfloat16)
        inputs["input_features_mask"] = inputs["input_features_mask"].to("cuda:0")
        inputs["input_ids"] = inputs["input_ids"].to("cuda:0")
        inputs["attention_mask"] = inputs["attention_mask"].to("cuda:0")
        t0 = time.time()
        with torch.inference_mode():
            out = self.model.generate(**inputs, max_new_tokens=2048, do_sample=False)
        seqs = out if isinstance(out, torch.Tensor) else out.sequences
        raw = self.proc.batch_decode(seqs, skip_special_tokens=True)[0]
        text = self.proc.extract_transcription(raw).strip()
        log(f"transcribed in {time.time() - t0:.1f}s — {len(text)} chars")
        return text


# --------------------------------------------------------- warm Qwen server client
QWEN_SERVER = "http://127.0.0.1:10311"


def qwen_server_state(timeout: float = 1.0) -> dict:
    try:
        with urllib.request.urlopen(QWEN_SERVER + "/health", timeout=timeout) as r:
            h = json.loads(r.read())
        if h.get("ok") is not True:
            return {"up": False, "state": "down"}
        state = "loading" if h.get("loading") else ("warm" if h.get("loaded") else "cold")
        return {
            "up": True, "state": state, "loaded": bool(h.get("loaded")),
            "loading": bool(h.get("loading")),
            "idle_seconds": h.get("idle_seconds"),
            "idle_unload_min": h.get("idle_unload_min"),
        }
    except Exception:
        return {"up": False, "state": "down"}


def qwen_server_health(timeout: float = 1.0) -> bool:
    return qwen_server_state(timeout).get("up") is True


def ensure_qwen_server(wait: int = 60) -> bool:
    "Make sure the warm Qwen server is up (start systemd unit if needed)."
    if qwen_server_health():
        return True
    try:
        subprocess.run(["systemctl", "--user", "start", "--no-block", "idea-qwen.service"],
                       capture_output=True, timeout=10)
    except Exception:
        pass
    deadline = time.time() + wait
    while time.time() < deadline:
        if qwen_server_health():
            return True
        time.sleep(1)
    return False


def remote_transcribe(wav: Path, timeout: float = 900) -> str | None:
    try:
        body = json.dumps({"wav": str(wav), "language": None}).encode()
        req = urllib.request.Request(
            QWEN_SERVER + "/transcribe", data=body,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read()).get("text", "")
    except Exception as e:
        log(f"qwen server transcribe failed: {e}")
        return None


# ------------------------------------------------------------------- journal I/O
HEADING_RE = re.compile(r"^#{1,6}\s+\S")
# Matches "## Voice Notes" and "## Voice Notes (Qwen3-ASR)" (2026-12-18: model moved to heading)
VOICE_RE = re.compile(r"^##\s+Voice Notes(\s*\([^)]*\))?\s*$", re.IGNORECASE)
MODEL_LABEL = "Qwen3-ASR"


def build_entry(dt: datetime, dur: float, text: str, audio_name: str) -> list[str]:
    sec = int(round(dur))
    dur_txt = f"{sec // 60}m{sec % 60:02d}s" if sec >= 60 else f"{sec}s"
    # model name lives once in the heading "## Voice Notes (Qwen3-ASR)" — not per line
    lines = [f"- {dt.strftime('%H:%M')} · {dur_txt}"]
    for para in text.splitlines() or [""]:
        if para.strip():
            lines.append(f"  {para.strip()}")
    lines.append(f"  audio:: {audio_name}")
    return lines


def note_path(stem: str) -> Path:
    return NOTES / f"{stem}_qwen.md"


def write_note_file(stem: str, text: str, dt: datetime, dur: float, device: str,
                    audio_name: str) -> Path:
    """Stage 1 output: one local transcription markdown per audio (never overwrites)."""
    NOTES.mkdir(parents=True, exist_ok=True)
    dest = note_path(stem)
    if dest.exists():
        return dest
    sec = int(round(dur))
    dur_txt = f"{sec // 60}m{sec % 60:02d}s" if sec >= 60 else f"{sec}s"
    body = f"""---
source: idea-node
engine: {ENGINE_NAME}
device: {device}
recorded: {dt.isoformat()}
duration: {dur_txt}
audio: {audio_name}
day: {dt.strftime('%Y-%m-%d')}
---
# {dt.strftime('%Y-%m-%d %H:%M')}

{text}
"""
    tmp = dest.with_suffix(".md.part")
    tmp.write_text(body)
    os.replace(tmp, dest)
    return dest


def read_note_file(path: Path) -> str:
    """Read back the transcript text from a notes/<stem>.md file."""
    raw = path.read_text()
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        body = parts[2] if len(parts) >= 3 else raw
    else:
        body = raw
    body = body.lstrip("\n")
    lines = body.splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    return "\n".join(lines).strip()


def append_to_journal(day: str, entry: list[str], audio_name: str) -> tuple[str, Path]:
    """Append entry under '## Voice Notes' in journals/<day>.md. Returns (result, path)."""
    journal = LOGSEQ_DIR / f"{day}.md"
    existing = journal.read_text() if journal.exists() else ""
    marker = f"audio:: {audio_name}"
    if any(l.strip() == marker for l in existing.splitlines()):
        return "already-present", journal

    lines = existing.rstrip("\n").splitlines() if existing.strip() else []
    h_idx = next((i for i, l in enumerate(lines) if VOICE_RE.match(l.strip())), None)

    if h_idx is None:
        if lines:
            lines.append("")
        lines += [f"## Voice Notes ({MODEL_LABEL})", ""]
        insert_at = len(lines)
    else:
        end = len(lines)
        for j in range(h_idx + 1, len(lines)):
            if HEADING_RE.match(lines[j]):
                end = j
                break
        insert_at = end
        while insert_at > h_idx + 1 and lines[insert_at - 1].strip() == "":
            insert_at -= 1

    block = [""] + entry if insert_at > 0 and lines[insert_at - 1].strip() else entry
    if insert_at < len(lines):
        block = block + [""]
    lines[insert_at:insert_at] = block

    journal.parent.mkdir(parents=True, exist_ok=True)
    tmp = journal.with_suffix(".md.part")
    tmp.write_text("\n".join(lines).rstrip("\n") + "\n")
    os.replace(tmp, journal)
    return "appended", journal


# ------------------------------------------------------------------------- main
def pending_append(t: dict, files: list[Path]) -> list[Path]:
    """Audio files whose note exists but is not yet appended to the daily note."""
    out = []
    for p in files:
        rec = t["files"].get(p.stem)
        if rec and rec.get("status") == "transcribed":
            out.append(p)
    return out


def cmd_status(t: dict, files: list[Path]) -> int:
    done = [p for p in files if t["files"].get(p.stem, {}).get("status") == "done"]
    transcribed = [p for p in files if t["files"].get(p.stem, {}).get("status") == "transcribed"]
    failed = [p for p in files if t["files"].get(p.stem, {}).get("status") == "failed"]
    transcribing = [p for p in files if t["files"].get(p.stem, {}).get("status") == "transcribing"]
    new = pending(t, files)
    to_append = pending_append(t, files)
    appended_n = sum(
        1 for p in done
        if t["files"].get(p.stem, {}).get("append_result") in ("appended", "already-present")
    )
    no_speech_n = sum(1 for p in done if t["files"].get(p.stem, {}).get("append_result") == "no-speech")
    sync_busy, sync_info = syncthing_busy_info()
    any_work = bool(len(new) or len(to_append) or len(transcribing))
    info = {
        "audio": len(files),
        "transcribed": len(done) + len(transcribed),
        "appended": appended_n,
        "no_speech": no_speech_n,
        "done": len(done),
        "transcribing": len(transcribing),
        "in_progress": len(transcribing),
        "pending": len(new),
        "pending_transcribe": len(new),
        "pending_append": len(to_append),
        "failed": len(failed),
        "pending_files": [p.name for p in new],
        "pending_append_files": [p.name for p in to_append],
        "transcribing_files": [p.name for p in transcribing],
        "failed_files": [p.name for p in failed],
        "syncthing_busy": sync_busy,
        "syncthing": sync_info,
        "qwen_model": qwen_server_state(),
        "waiting_for_sync": bool(sync_busy and not any_work),
        "anything_to_do": bool(any_work or sync_busy),
        "index": str(TRACKER),
    }
    if JSON_MODE:
        emit_json(info)
        return 0
    print("IdeaNode index:", TRACKER)
    print(f"  audio in inbox : {info['audio']}")
    print(f"  transcribed    : {info['transcribed']}  (local notes in ~/IdeaNode/notes/)")
    print(f"  appended       : {info['appended']}  (in daily note ## Voice Notes)")
    print(f"  transcribing   : {info['transcribing']}")
    print(f"  to transcribe  : {info['pending_transcribe']}")
    print(f"  to append      : {info['pending_append']}")
    print(f"  failed         : {info['failed']}")
    print(f"  syncthing busy : {info['syncthing_busy']} ({info['syncthing']})")
    if new:
        print("  new files:")
        for p in new:
            print(f"    - {p.name}")
    if to_append:
        print("  awaiting append:")
        for p in to_append:
            print(f"    - {p.name}")
    if failed:
        print("  failed files:")
        for p in failed:
            rec = t["files"].get(p.stem, {})
            print(f"    - {p.name} ({rec.get('error', 'unknown error')})")
    return 0


def check_notes(t: dict, files: list[Path]) -> dict:
    """Confirm every transcribed note file exists, has text, and no audio is left untranscribed."""
    checked, missing = 0, []
    for p in files:
        rec = t["files"].get(p.stem, {})
        if rec.get("status") not in ("transcribed", "done"):
            continue
        if rec.get("append_result") == "no-speech":
            continue
        note = Path(rec.get("note") or note_path(p.stem))
        if not note.exists() or not read_note_file(note).strip():
            missing.append(p.name)
        else:
            checked += 1
    outstanding = [p.name for p in pending(t, files)]
    return {"ok": not missing and not outstanding, "stage": "note_written",
            "checked": checked, "missing": missing, "outstanding": outstanding}


def check_appended(t: dict, files: list[Path]) -> dict:
    """Confirm every appended entry exists in its journal and nothing is still awaiting append."""
    checked, missing = 0, []
    for p in files:
        rec = t["files"].get(p.stem, {})
        if rec.get("append_result") not in ("appended", "already-present"):
            continue
        journal = Path(rec.get("journal") or (LOGSEQ_DIR / (
            str(rec.get("day", "")).replace("-", "_") + ".md")))
        txt = journal.read_text() if journal.exists() else ""
        marker = f"audio:: {p.name}"
        if any(l.strip() == marker for l in txt.splitlines()):
            checked += 1
        else:
            missing.append(p.name)
    outstanding = [p.name for p in pending_append(t, files)]
    return {"ok": not missing and not outstanding, "stage": "appended_confirmed",
            "checked": checked, "missing": missing, "outstanding": outstanding}


def main() -> int:
    global JSON_MODE
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--json", action="store_true", help="machine-readable JSON summary on stdout (n8n)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-sync-wait", action="store_true")
    ap.add_argument("--force", metavar="STEM", help="re-process a specific stem")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--transcribe", action="store_true", help="stage 1 only: audio -> notes/<stem>_qwen.md")
    ap.add_argument("--append", action="store_true", help="stage 2 only: notes -> Logseq daily note")
    ap.add_argument("--verify-notes", action="store_true", help="confirm notes/<stem>_qwen.md exists and has text")
    ap.add_argument("--verify-appended", action="store_true", help="confirm journal has the audio:: entry")
    args = ap.parse_args()
    JSON_MODE = args.json

    for d in (INBOX, NOTES, STATE, RUNTIME):
        d.mkdir(parents=True, exist_ok=True)

    # read-only modes: no lock, no writes (safe while a transcribe run is in progress)
    if args.status or args.verify_notes or args.verify_appended:
        files = inbox_audio()
        t = load_tracker()
        if args.status:
            return cmd_status(t, files)
        if args.verify_notes:
            res = check_notes(t, files)
        else:
            res = check_appended(t, files)
        emit_json(res)
        if not JSON_MODE:
            print(res)
        return 0 if res["ok"] else 1

    lock = open(RUN_LOCK, "w")
    lock_deadline = time.time() + 300
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.time() > lock_deadline:
                log("another idea_node run still holds the lock after 300s — exiting")
                emit_json({"ok": False, "locked": True, "transcribed": [], "appended": [], "failed": []})
                return 1
            log("another idea_node run is busy — waiting for it to finish…")
            time.sleep(2)

    # 1. scan
    files = inbox_audio()
    stage(1, f"scan inbox: {len(files)} audio file(s)")

    # 2. tracker
    t = load_tracker()
    added = backfill(t, files, set())
    if added:
        save_tracker(t)
        log(f"backfilled {added} legacy note(s) as done")
    if args.force:
        t["files"].pop(args.force, None)
    jobs_t = pending(t, files)
    jobs_a = pending_append(t, files)
    done_n = sum(1 for p in files if t["files"].get(p.stem, {}).get("status") == "done")
    trans_n = sum(1 for p in files if t["files"].get(p.stem, {}).get("status") in ("done", "transcribed"))
    stage(2, f"tracker: {trans_n} transcribed · {done_n} done · "
             f"{len(jobs_t)} to transcribe · {len(jobs_a)} to append · index {TRACKER}")

    if args.status:
        return cmd_status(t, files)

    do_t = args.transcribe or not (args.transcribe or args.append)
    do_a = args.append or not (args.transcribe or args.append)
    summary: dict = {
        "ok": True,
        "stage": "both" if (do_t and do_a) else ("transcribe" if do_t else "append"),
        "audio": len(files),
        "pending_transcribe_before": len(jobs_t),
        "pending_append_before": len(jobs_a),
        "transcribed": [],
        "appended": [],
        "failed": [],
        "skipped": [],
    }

    if args.dry_run:
        for p in jobs_t:
            dt, device = recorded_time(p)
            log(f"WOULD transcribe {p.name} → notes/{p.stem}.md → journals/{dt.strftime('%Y_%m_%d')}.md")
            summary.setdefault("would_transcribe", []).append(
                {"audio": p.name, "day": dt.strftime("%Y-%m-%d"), "device": device})
        for p in jobs_a:
            log(f"WOULD append {p.name} → journals/{t['files'][p.stem].get('day', '?')}.md")
        emit_json(summary)
        return 0

    # ---------------------------------------------------------- stage 1: transcribe
    if do_t:
        if args.no_sync_wait:
            stage(3, "syncthing gate skipped (--no-sync-wait)")
        else:
            stage(3, "waiting for Syncthing folder 'ideanode' to be idle")
            if not wait_syncthing_idle():
                summary["ok"] = False
                summary["syncthing_busy"] = True
                emit_json(summary)
                return 0
            # files may have finished syncing while we waited — scan again
            files = inbox_audio()
            jobs_t = pending(t, files)
            jobs_a = pending_append(t, files)
            summary["audio"] = len(files)
            summary["pending_transcribe_before"] = len(jobs_t)
            summary["pending_append_before"] = len(jobs_a)

        asr: QwenASR | None = None
        server_ok: bool | None = None
        if not jobs_t:
            log("nothing new to transcribe (model not loaded)")
        for p in jobs_t[: args.limit or None]:
            dt, device = recorded_time(p)
            rec = t["files"].setdefault(p.stem, {
                "audio": p.name,
                "first_seen": datetime.now().astimezone().isoformat(timespec="seconds"),
            })
            rec.update({"audio": p.name, "size": p.stat().st_size, "recorded": dt.isoformat(),
                        "day": dt.strftime("%Y-%m-%d"), "device": device, "engine": ENGINE_NAME})

            stage(4, f"checking file: {p.name} ({p.stat().st_size} bytes)")
            if not wait_stable(p, timeout=60):
                log(f"SKIP (still changing after 60s): {p.name}")
                t["files"].pop(p.stem, None)
                save_tracker(t)
                summary["skipped"].append(p.name)
                continue

            rec["status"] = "transcribing"
            rec["started_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            save_tracker(t)

            dur = probe_duration(p)
            stage(5, f"transcribing with {ENGINE_NAME}: {p.name} ({dur:.1f}s) — ⏳ in progress")
            try:
                with tempfile.TemporaryDirectory(dir=STATE) as td:
                    wav = Path(td) / "a.wav"
                    to_wav16(p, wav)
                    if server_ok is None:
                        server_ok = ensure_qwen_server(60)
                        if server_ok:
                            log("warm Qwen server ready ✓ (no model reload)")
                        else:
                            log("warm Qwen server unavailable — loading model directly")
                    if server_ok:
                        text = remote_transcribe(wav)
                        if text is None:
                            log("server transcribe failed — falling back to direct model load")
                            server_ok = False
                    if not server_ok:
                        if asr is None:
                            asr = QwenASR()
                        text = asr.transcribe(wav, language=None)
                    if text is None:
                        raise RuntimeError("transcription failed")
            except Exception as e:
                rec["status"] = "failed"
                rec["attempts"] = rec.get("attempts", 0) + 1
                rec["error"] = f"{type(e).__name__}: {e}"
                save_tracker(t)
                log(f"FAILED {p.name}: {rec['error']}")
                summary["failed"].append({"audio": p.name, "error": rec["error"]})
                continue

            now = datetime.now().astimezone().isoformat(timespec="seconds")
            rec["duration_s"] = dur
            if not text:
                text_for_note = "_(no speech detected)_"
                np = write_note_file(p.stem, text_for_note, dt, dur, device, p.name)
                rec.update({"status": "done", "no_speech": True, "note": str(np),
                            "chars": 0, "transcribed_at": now, "append_result": "no-speech",
                            "processed_at": now})
                save_tracker(t)
                log(f"note written: notes/{np.name} — no speech detected (nothing to append)")
                summary["transcribed"].append({"audio": p.name, "day": dt.strftime("%Y-%m-%d"),
                                               "note": np.name, "result": "no-speech", "chars": 0})
                continue

            np = write_note_file(p.stem, text, dt, dur, device, p.name)
            rec.update({"status": "transcribed", "note": str(np), "chars": len(text),
                        "transcribed_at": now})
            save_tracker(t)
            log(f"note written: notes/{np.name} ({len(text)} chars)")
            summary["transcribed"].append({"audio": p.name, "day": dt.strftime("%Y-%m-%d"),
                                           "note": np.name, "result": "written", "chars": len(text)})

    # -------------------------------------------------------------- stage 2: append
    if do_a:
        jobs_a = pending_append(t, files)
        if not jobs_a:
            log("nothing awaiting append")
        for p in jobs_a:
            rec = t["files"].get(p.stem, {})
            note = Path(rec.get("note") or note_path(p.stem))
            if not note.exists():
                rec["status"] = "failed"
                rec["error"] = f"note missing: {note}"
                save_tracker(t)
                log(f"FAILED {p.name}: note missing: {note}")
                summary["failed"].append({"audio": p.name, "error": rec["error"]})
                continue
            text = read_note_file(note)
            dt = datetime.fromisoformat(rec["recorded"])
            dur = float(rec.get("duration_s") or probe_duration(p))
            day = dt.strftime("%Y_%m_%d")
            entry = build_entry(dt, dur, text, p.name)
            result, journal = append_to_journal(day, entry, p.name)
            now = datetime.now().astimezone().isoformat(timespec="seconds")
            rec.update({
                "status": "done",
                "journal": str(journal),
                "append_result": result,
                "appended_at": now,
                "processed_at": now,
                "chars": len(text),
            })
            save_tracker(t)
            summary["appended"].append({
                "audio": p.name, "day": dt.strftime("%Y-%m-%d"),
                "journal": journal.name, "result": result, "chars": len(text),
            })
            stage(6, f"{result}: {journal.name} → '## Voice Notes' ({p.name})")

    summary["done_after"] = sum(
        1 for p in files if t["files"].get(p.stem, {}).get("status") == "done")
    summary["pending_append_after"] = len(pending_append(t, files))
    log(f"finished — {len(summary['transcribed'])} transcribed · {len(summary['appended'])} appended · "
        f"{len(summary['failed'])} failed. Exiting.")
    if summary["failed"]:
        summary["ok"] = False
    emit_json(summary)
    return 0 if summary["failed"] == [] else 1


if __name__ == "__main__":
    sys.exit(main())
