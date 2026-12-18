#!/usr/bin/env python3
"""
NVIDIA Nemotron ASR Streaming - SentencePiece Whitespace Streamer (F4)
Architecture:
- Official NVIDIA Nemotron FastConformer-RNNT on CUDA
- DirectTokenStreamer with SentencePiece subword whitespace reconstruction (▁ /  )
- Emits words with proper natural spacing and syllable attachment in real-time
- Direct Background Target Injection (Ghostty / Tmux Session K8 on Workspace 1)
- Automatic Zero-Padding Flush Frame on speech pauses
- Instant kernel-level termination with os._exit(0)
"""

import os
import sys
import json
import subprocess
import threading
import queue
import time
import signal
import socket
import gc
import ctypes
from collections import deque
from datetime import datetime, timezone, timedelta
import numpy as np
import sounddevice as sd
import torch
from transformers import AutoProcessor, AutoModelForRNNT
from transformers.generation.streamers import BaseStreamer

TRANSCRIPT_DIR = os.path.expanduser("~/.local/share/nemotron_dictation/transcripts")
os.makedirs(TRANSCRIPT_DIR, exist_ok=True)
IST = timezone(timedelta(hours=5, minutes=30))

def append_transcript_log(text_block):
    """Appends completed speech utterance to a local daily transcript journal with IST timestamp."""
    if not text_block or not text_block.strip():
        return
    try:
        now = datetime.now(IST)
        date_str = now.strftime("%Y-%m-%d")
        time_str = now.strftime("%H:%M:%S")
        log_file = os.path.join(TRANSCRIPT_DIR, f"{date_str}.md")
        
        if not os.path.exists(log_file):
            with open(log_file, "w", encoding="utf-8") as f:
                f.write(f"# 🎙️ Nemotron STT Speech Journal — {date_str} (IST)\n\n")
        
        clean_text = text_block.strip()
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"- **[{time_str} IST]** {clean_text}\n\n")
            f.flush()
    except Exception:
        pass

try:
    libc = ctypes.CDLL("libc.so.6")
except Exception:
    libc = None

def get_current_rss_mb():
    """Returns current Resident Set Size (physical RAM) in MB."""
    try:
        with open("/proc/self/status", "r") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return 0.0

def trim_memory():
    """Forces immediate release of unused Python and PyTorch heap pages back to the Linux kernel."""
    try:
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        if libc is not None:
            libc.malloc_trim(0)
    except Exception:
        pass

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "nemotron_config.json")
PID_FILE = "/tmp/nemotron_dictation.pid"
PAUSE_FILE = "/tmp/nemotron_paused"
READY_FILE = "/tmp/nemotron_ready"
GLOBAL_OVERRIDE_FILE = "/tmp/nemotron_global_typing_override"

# --- Instant Idea Capture (F2) -------------------------------------------------
# While CAPTURE_MARKER exists, dictated text is written ONLY to CAPTURE_BUFFER.
# This branch beats both tmux (K8) and wtype (focused window), so the text cannot
# leak into Brave/Obsidian/the terminal no matter which window has focus.
CAPTURE_DIR = os.path.expanduser("~/.local/state/idea-capture")
CAPTURE_MARKER = os.path.join(CAPTURE_DIR, "active")
CAPTURE_BUFFER = os.path.join(CAPTURE_DIR, "buffer.log")
SAMPLE_RATE = 16000

DEFAULT_CONFIG = {
    "lookahead_latency_tokens": 6,
    "silence_flush_seconds": 0.35,
    "silence_energy_threshold": 0.0015,
    "device": "cuda",
    "compute_type": "float16",
    "model_path": "/home/adityaws/AI_MODELS/dictation_models/nemotron/en",
    "typing_target": "ghostty_background",
    "tmux_target_session": "K8",
    "allowed_titles": ["000_SCRATCHPAD_Brain_Dump"]
}

def load_config():
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "r") as f:
                return {**DEFAULT_CONFIG, **json.load(f)}
    except Exception:
        pass
    return DEFAULT_CONFIG

# State
is_paused = False
is_running = True
is_scratchpad_focused = False
audio_queue = queue.Queue()
typing_queue = queue.Queue()
audio_stream = None
audio_stream_lock = threading.Lock()
last_audio_cb_ts = time.time()

class DirectTokenStreamer(BaseStreamer):
    """
    Direct Token Streamer with SentencePiece Whitespace Reconstruction:
    - Restores leading whitespace whenever subwords start with ▁ or  
    - Connects word syllables seamlessly
    - Emits words with zero caching delay
    """
    def __init__(self, tokenizer):
        self.tokenizer = tokenizer

    def put(self, value):
        if value is None:
            return
        if isinstance(value, torch.Tensor):
            tokens = value.tolist()
        else:
            tokens = [value]
        
        # Flatten batch dimension if present
        if isinstance(tokens, list) and len(tokens) > 0 and isinstance(tokens[0], list):
            tokens = tokens[0]

        for token_id in tokens:
            try:
                token_str = self.tokenizer.convert_ids_to_tokens(token_id)
                if token_str is None or token_str == "<unk>" or token_str.startswith("<"):
                    continue
                # SentencePiece space prefix check
                if token_str.startswith("▁") or token_str.startswith(" ") or token_str.startswith(" "):
                    clean_text = " " + token_str[1:]
                else:
                    clean_text = token_str
                
                if clean_text:
                    typing_queue.put(clean_text)
            except Exception:
                pass

    def end(self):
        pass

def signal_handler(sig, frame):
    global is_running
    is_running = False
    try:
        if os.path.exists(PID_FILE):
            os.remove(PID_FILE)
        if os.path.exists(READY_FILE):
            os.remove(READY_FILE)
    except Exception:
        pass
    os._exit(0)

signal.signal(signal.SIGTERM, signal_handler)
signal.signal(signal.SIGINT, signal_handler)

def pause_watcher():
    global is_paused
    last_state = False
    while is_running:
        current_state = os.path.exists(PAUSE_FILE)
        if current_state != last_state:
            is_paused = current_state
            last_state = current_state
        time.sleep(0.15)

def log_sp(msg):
    """Scratchpad log line (stdout goes to the systemd unit / journal)."""
    print(f"[Scratchpad] {msg}", flush=True)


def _hypr_dispatch(expr):
    """Call a Lua dispatcher through hyprctl.

    Omarchy 4 replaced the classic `hyprctl dispatch <name> <args>` syntax with a
    Lua shim: `hyprctl dispatch` wraps its argument as `hl.dispatch(<arg>)`. The old
    classic calls fail with "'hl.dispatch(...)' expected" and — because the previous
    implementation used capture_output=False — failed SILENTLY. That is why the
    scratchpad automation appeared to do nothing.
    """
    try:
        return subprocess.run(["hyprctl", "dispatch", expr],
                              capture_output=True, text=True, timeout=3)
    except Exception as e:
        log_sp(f"dispatch failed: {e}")
        return None


# Scratchpad layout: top of the vertical panel (HDMI-A-2 / workspace 1).
# 980x620 at (40,40) fits the 1080-wide logical width; the old 860@510 overflowed.
SCRATCHPAD_W, SCRATCHPAD_H = 980, 620
SCRATCHPAD_X, SCRATCHPAD_Y = 40, 0    # y=0: sticks to the very top of the panel (2026-12-12)
SCRATCHPAD_WS = "1"
_last_scratchpad_arrange = 0.0
_last_scratchpad_launch = 0.0


def arrange_scratchpad(allowed_titles):
    """Move/float/size/pin the Obsidian scratchpad the first time it is focused.

    Idempotent by design: once the window is floating it is left alone, so manual
    moves and resizes by the user are never fought.
    """
    global _last_scratchpad_arrange
    now = time.time()
    if now - _last_scratchpad_arrange < 2.0:
        return
    _last_scratchpad_arrange = now

    try:
        res = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=3)
        if res.returncode != 0:
            return
        clients = json.loads(res.stdout)
    except Exception:
        return

    sp = next((c for c in clients
               if c.get("class") in ("obsidian", "md.obsidian.Obsidian")
               and any(t in (c.get("title") or "") for t in allowed_titles)), None)
    if not sp:
        return

    addr = sp.get("address")
    if not addr:
        return

    if sp.get("fullscreen"):
        _hypr_dispatch(f"hl.dsp.window.fullscreen({{ window = 'address:{addr}', state = 0 }})")
        time.sleep(0.15)

    if not sp.get("floating"):
        _hypr_dispatch(f"hl.dsp.window.float({{ window = 'address:{addr}' }})")
        _hypr_dispatch(f"hl.dsp.window.move({{ window = 'address:{addr}', workspace = '{SCRATCHPAD_WS}' }})")
        time.sleep(0.15)
        _hypr_dispatch(f"hl.dsp.window.resize({{ window = 'address:{addr}', "
                       f"x = {SCRATCHPAD_W}, y = {SCRATCHPAD_H} }})")
        _hypr_dispatch(f"hl.dsp.window.move({{ window = 'address:{addr}', "
                       f"x = {SCRATCHPAD_X}, y = {SCRATCHPAD_Y} }})")
        log_sp("floated + placed on workspace 1")

    # PINNED on purpose (decided 2026-12-12 after testing):
    #   * pinned  -> renders ABOVE fullscreen/maximised windows, stays on its own
    #                monitor, never appears on the ultrawide. Requirement: the panel
    #                must remain visible when the terminal is fullscreen.
    #   * unpinned -> hidden by any fullscreen window (tested: fs=1 and fs=2 both).
    # Pinned windows do follow workspace switches on that monitor; that is accepted.
    if not sp.get("pinned"):
        _hypr_dispatch(f"hl.dsp.window.pin({{ window = 'address:{addr}' }})")
        log_sp("pinned (visible over fullscreen)")


def launch_scratchpad(allowed_titles):
    """Open the scratchpad popout if no window matches. Rate-limited."""
    global _last_scratchpad_launch
    now = time.time()
    if now - _last_scratchpad_launch < 5.0:
        return
    _last_scratchpad_launch = now
    note = ("All Things/Agents/Learning_&_HomeLab_OS/Project_K8s_-_KUBESTRONAUT/"
            "Tasks_or_Projects_(around_KUBESTRONAUT)/2. Project_kubernetes/"
            "2. CKAD_Certification_Course_-_Certified_Kubernetes_Application_Developer_Course/"
            "000_SCRATCHPAD_Brain_Dump")
    try:
        subprocess.Popen(["obscli", "eval",
                          f"code=app.workspace.openLinkText('{note}','','window')"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log_sp("launched popout")
    except Exception as e:
        log_sp(f"launch failed: {e}")


def hyprland_event_listener():
    """Listen to Hyprland socket2 for real-time focus changes (to identify Scratchpad)."""
    global is_scratchpad_focused
    config = load_config()
    allowed_titles = config.get("allowed_titles", ["000_SCRATCHPAD_Brain_Dump"])

    signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not signature:
        try:
            uid = os.getuid()
            paths = [f"/run/user/{uid}/hypr/", "/tmp/hypr/"]
            for p in paths:
                if os.path.exists(p):
                    dirs = [d for d in os.listdir(p) if len(d) > 30]
                    if dirs:
                        signature = dirs[0]
                        break
        except Exception:
            pass

    if not signature:
        return

    uid = os.getuid()
    sock_path = f"/run/user/{uid}/hypr/{signature}/.socket2.sock"
    if not os.path.exists(sock_path):
        sock_path = f"/tmp/hypr/{signature}/.socket2.sock"

    while is_running:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.connect(sock_path)
                with client.makefile('r') as f:
                    # Initial check
                    res = subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True, text=True)
                    if res.returncode == 0:
                        try:
                            data = json.loads(res.stdout)
                            w_class = data.get("class", "")
                            w_title = data.get("title", "")
                            is_scratchpad_focused = (w_class in ["obsidian", "md.obsidian.Obsidian"] and any(t in w_title for t in allowed_titles))
                            if is_scratchpad_focused:
                                arrange_scratchpad(allowed_titles)
                        except Exception:
                            pass

                    for line in f:
                        if not is_running:
                            break
                        if "activewindow>>" in line:
                            try:
                                payload = line.split("activewindow>>")[1].strip()
                                parts = payload.split(",")
                                socket_class = parts[0].strip()
                                socket_title = ",".join(parts[1:]).strip()
                                if socket_class in ["obsidian", "md.obsidian.Obsidian"]:
                                    is_scratchpad_focused = any(t in socket_title for t in allowed_titles)
                                else:
                                    is_scratchpad_focused = False
                                if is_scratchpad_focused:
                                    arrange_scratchpad(allowed_titles)
                            except Exception:
                                pass
        except Exception:
            time.sleep(2)

def inject_text(text, config):
    """
    Dynamic Target Injection:
    0. If Instant Idea Capture is active (~/.local/state/idea-capture/active):
       -> append to the capture buffer ONLY. Highest priority, focus-independent.
    1. If Global Override (/tmp/nemotron_global_typing_override) is active OR Scratchpad is focused:
       -> Type directly into whatever window/cursor is currently active via wtype.
    2. If ghostty_background mode (default):
       -> Send keys directly into Ghostty/Tmux (Session K8) in background.
    3. Fallback -> active window via wtype.
    """
    # 0. Instant Idea Capture — absolute priority.
    if os.path.exists(CAPTURE_MARKER):
        try:
            with open(CAPTURE_BUFFER, "a", encoding="utf-8") as fh:
                fh.write(text)
            return
        except Exception as e:
            print(f"[IdeaCapture] buffer write failed: {e}", flush=True)

    is_global_override = os.path.exists(GLOBAL_OVERRIDE_FILE)

    # 1. Global Focused Window Override (Ctrl + F4) OR Obsidian Scratchpad focused
    if is_global_override or is_scratchpad_focused:
        try:
            subprocess.run(["wtype", text], check=False)
            return
        except Exception:
            pass

    typing_target = config.get("typing_target", "ghostty_background")
    target_session = config.get("tmux_target_session", "K8")

    # 2. Direct injection into target tmux session (K8)
    if typing_target == "ghostty_background":
        try:
            # Auto-snap: Exit tmux copy-mode (scrollback) so speech is never dropped or garbled into blue selection
            mode_chk = subprocess.run(["tmux", "display-message", "-p", "-t", target_session, "#{pane_in_mode}"], capture_output=True, text=True)
            if mode_chk.returncode == 0 and mode_chk.stdout.strip() == "1":
                subprocess.run(["tmux", "send-keys", "-t", target_session, "-X", "cancel"], capture_output=True)

            res = subprocess.run(["tmux", "send-keys", "-t", target_session, "-l", text], capture_output=True)
            if res.returncode == 0:
                return
        except Exception:
            pass

        # Fallback: Find any attached tmux session
        try:
            res_sessions = subprocess.run(
                ["tmux", "list-sessions", "-F", "#{session_name} #{session_attached}"],
                capture_output=True, text=True
            )
            if res_sessions.returncode == 0:
                for line in res_sessions.stdout.strip().splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and parts[1] == "1":
                        sname = parts[0]
                        res_inj = subprocess.run(["tmux", "send-keys", "-t", sname, "-l", text], capture_output=True)
                        if res_inj.returncode == 0:
                            return
        except Exception:
            pass

        # Fallback if no tmux session: type only if Ghostty is the active window
        try:
            res_win = subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True, text=True)
            if res_win.returncode == 0:
                win_data = json.loads(res_win.stdout)
                if win_data.get("class") == "com.mitchellh.ghostty":
                    subprocess.run(["wtype", text], check=False)
                    return
        except Exception:
            pass
        return

    # 3. Active window mode
    try:
        subprocess.run(["wtype", text], check=False)
    except Exception:
        pass

def typing_worker(config):
    """Consumes real-time streaming tokens, dispatches to target, and auto-journals utterances to local disk."""
    current_utterance = []
    last_token_time = 0.0

    while is_running:
        try:
            text = typing_queue.get(timeout=0.1)
            if text is None:
                break
            inject_text(text, config)
            current_utterance.append(text)
            last_token_time = time.time()
            typing_queue.task_done()
        except queue.Empty:
            # Check for pause in speech (1.2s silence) to flush paragraph to transcript journal
            if current_utterance and (time.time() - last_token_time > 1.2):
                full_text = "".join(current_utterance).strip()
                if full_text:
                    append_transcript_log(full_text)
                current_utterance = []
            continue

    # Flush on shutdown
    if current_utterance:
        full_text = "".join(current_utterance).strip()
        if full_text:
            append_transcript_log(full_text)

def compute_rms(audio_chunk):
    if len(audio_chunk) == 0:
        return 0.0
    return float(np.sqrt(np.mean(audio_chunk ** 2)))

def audio_callback(indata, frames, time_info, status):
    global last_audio_cb_ts
    last_audio_cb_ts = time.time()
    if not is_paused:
        audio_queue.put(indata[:, 0].copy())


def start_audio_stream():
    """(Re)open the microphone stream on the current default input device."""
    global audio_stream, last_audio_cb_ts
    with audio_stream_lock:
        st = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            blocksize=1280,
            callback=audio_callback,
            dtype=np.float32
        )
        st.start()
        audio_stream = st
        last_audio_cb_ts = time.time()


def stop_audio_stream():
    global audio_stream
    with audio_stream_lock:
        st = audio_stream
        audio_stream = None
        if st is not None:
            try:
                st.stop()
            except Exception:
                pass
            try:
                st.close()
            except Exception:
                pass


def reopen_audio_stream(reason):
    """Reopen the mic stream after a device re-enumeration (KVM switch / USB replug)."""
    if not is_running:
        return
    print(f"🔄 Microphone stream stale ({reason}) — reopening...", flush=True)
    stop_audio_stream()
    for attempt in range(1, 6):
        if not is_running:
            return
        try:
            start_audio_stream()
            print("✅ Microphone stream reopened", flush=True)
            return
        except Exception as e:
            print(f"⚠️ Reopen attempt {attempt}/5 failed: {e}", flush=True)
            time.sleep(1.0)


def audio_watchdog():
    """Reopen the mic stream when audio callbacks stop (USB device re-enumerated).

    Skips while paused so the lock-screen pause state is never bypassed.
    """
    while is_running:
        time.sleep(2.0)
        if not is_running or is_paused:
            continue
        with audio_stream_lock:
            alive = audio_stream is not None
        if not alive:
            continue
        stalled_for = time.time() - last_audio_cb_ts
        if stalled_for > 3.0:
            reopen_audio_stream(f"no audio callbacks for {stalled_for:.1f}s")

def memory_watchdog():
    """Background watchdog: checks VmRSS every 15s and forces heap cleanup or clean restart if bloated."""
    while is_running:
        time.sleep(15)
        if not is_running:
            break
        trim_memory()
        rss_mb = get_current_rss_mb()
        if rss_mb > 2500.0:
            # Only recycle when not actively streaming speech
            if audio_queue.empty() and typing_queue.empty():
                print(f"⚠️ Memory ceiling crossed ({rss_mb:.1f} MB > 2500 MB). Recycling engine in-place...")
                try:
                    os.execv(sys.executable, [sys.executable] + sys.argv)
                except Exception:
                    pass

def main():
    global is_running
    config = load_config()

    device = config.get("device", "cuda") if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if (device == "cuda" and config.get("compute_type") == "float16") else torch.float32
    lookahead = config.get("lookahead_latency_tokens", 6)
    silence_flush_dur = config.get("silence_flush_seconds", 0.35)
    silence_thresh = config.get("silence_energy_threshold", 0.0015)
    model_path = config.get("model_path", DEFAULT_CONFIG["model_path"])

    print("================================================================")
    print("🚀 Starting SentencePiece Spaced Nemotron Engine (F4)")
    print(f"⚡ Device: {device.upper()} | Lookahead: {lookahead} tokens | Target: {config.get('typing_target')}")
    print("================================================================")

    try:
        with open(PID_FILE, "w") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    try:
        if os.path.exists(READY_FILE):
            os.remove(READY_FILE)
    except Exception:
        pass

    threading.Thread(target=pause_watcher, daemon=True).start()
    threading.Thread(target=hyprland_event_listener, daemon=True).start()
    threading.Thread(target=typing_worker, args=(config,), daemon=True).start()
    threading.Thread(target=memory_watchdog, daemon=True).start()

    # 1. Load Official Model
    try:
        processor = AutoProcessor.from_pretrained(model_path)
        model = AutoModelForRNNT.from_pretrained(model_path, dtype=dtype).to(device)
        model.eval()
        processor.set_num_lookahead_tokens(lookahead)
    except Exception as e:
        subprocess.run(["notify-send", "Nemotron STT", f"Model Load Failed: {e}", "-i", "dialog-error", "-t", "4000"])
        sys.exit(1)

    # 2. Start Microphone Stream (1280 samples / 80ms chunks)
    start_audio_stream()
    threading.Thread(target=audio_watchdog, daemon=True).start()
    try:
        with open(READY_FILE, "w") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    subprocess.run(["notify-send", "Nemotron STT", "READY — Listening → Terminal", "-i", "microphone-sensitivity-high", "-t", "2000"])

    first_chunk_size = processor.num_samples_first_audio_chunk
    per_chunk_size = processor.num_samples_per_audio_chunk

    def get_audio_samples(required_samples, timeout=0.1):
        collected = []
        collected_len = 0
        start_t = time.time()
        while is_running and not is_paused and collected_len < required_samples:
            try:
                chunk = audio_queue.get(timeout=timeout)
                collected.append(chunk)
                collected_len += len(chunk)
            except queue.Empty:
                if (time.time() - start_t) > 0.5:
                    break
                continue
        if collected:
            arr = np.concatenate(collected)
            if len(arr) > required_samples:
                excess = arr[required_samples:]
                audio_queue.queue.appendleft(excess)
                return arr[:required_samples]
            elif len(arr) < required_samples:
                pad = np.zeros(required_samples - len(arr), dtype=np.float32)
                return np.concatenate([arr, pad])
            return arr
        return np.zeros(required_samples, dtype=np.float32)

    # 3. Memory-Safe Native Streaming Loop
    pre_roll_buffer = deque(maxlen=15)
    streamer = DirectTokenStreamer(processor.tokenizer)
    MAX_UTTERANCE_SECONDS = 10.0
    paused_trim_interval = 10.0
    last_paused_trim = 0.0

    try:
        while is_running:
            if is_paused:
                while not audio_queue.empty():
                    try:
                        audio_queue.get_nowait()
                    except queue.Empty:
                        break
                pre_roll_buffer.clear()
                now_paused = time.time()
                if now_paused - last_paused_trim >= paused_trim_interval:
                    trim_memory()
                    last_paused_trim = now_paused
                time.sleep(0.15)
                continue

            # Drain audio queue into pre_roll_buffer and detect speech onset
            try:
                chunk = audio_queue.get(timeout=0.1)
                pre_roll_buffer.append(chunk)
            except queue.Empty:
                continue

            # Prevent queue build-up when idle
            if audio_queue.qsize() > 25:
                while audio_queue.qsize() > 10:
                    try:
                        c = audio_queue.get_nowait()
                        pre_roll_buffer.append(c)
                    except queue.Empty:
                        break

            # Check for speech energy
            energy = compute_rms(chunk)
            if energy < silence_thresh:
                continue

            # Speech detected! Construct first_audio using pre-roll buffer
            pre_audio = np.concatenate(list(pre_roll_buffer)) if pre_roll_buffer else np.empty(0, dtype=np.float32)
            pre_roll_buffer.clear()

            if len(pre_audio) >= first_chunk_size:
                first_audio = pre_audio[-first_chunk_size:]
            else:
                needed = first_chunk_size - len(pre_audio)
                additional = get_audio_samples(needed, timeout=0.1)
                first_audio = np.concatenate([pre_audio, additional])[:first_chunk_size]

            # Run inference under torch.inference_mode()
            with torch.inference_mode():
                first_inputs = processor(
                    first_audio,
                    sampling_rate=SAMPLE_RATE,
                    is_streaming=True,
                    is_first_audio_chunk=True,
                    return_tensors="pt"
                ).to(device, dtype=model.dtype)

                def input_features_generator():
                    yield first_inputs.input_features[:, : processor.num_mel_frames_first_audio_chunk, :]

                    utterance_start_time = time.time()
                    last_speech_time = utterance_start_time
                    has_spoken = True
                    flushed = False

                    while is_running and not is_paused:
                        next_audio = get_audio_samples(per_chunk_size, timeout=0.1)
                        if not is_running or is_paused:
                            break

                        next_energy = compute_rms(next_audio)
                        now = time.time()

                        if next_energy > silence_thresh:
                            last_speech_time = now
                            has_spoken = True
                            flushed = False

                        next_inputs = processor(
                            next_audio,
                            sampling_rate=SAMPLE_RATE,
                            is_streaming=True,
                            is_first_audio_chunk=False,
                            return_tensors="pt"
                        ).to(device, dtype=model.dtype)

                        yield next_inputs.input_features

                        # Silence flush frame to release trailing lookahead tokens
                        if has_spoken and not flushed and (now - last_speech_time) >= silence_flush_dur:
                            silent_flush = np.zeros(per_chunk_size, dtype=np.float32)
                            flush_inputs = processor(
                                silent_flush,
                                sampling_rate=SAMPLE_RATE,
                                is_streaming=True,
                                is_first_audio_chunk=False,
                                return_tensors="pt"
                            ).to(device, dtype=model.dtype)
                            yield flush_inputs.input_features
                            flushed = True

                        # 1. Silence reset: If silence continues for 1.2s, end utterance cleanly!
                        if (now - last_speech_time) >= 1.2:
                            break

                        # 2. Hard Utterance Duration Cap (10.0s):
                        # Cleanly close generator after 10s to purge tensors.
                        # Real-time tokens are already typed; next chunk seamlessly begins next window.
                        if (now - utterance_start_time) >= MAX_UTTERANCE_SECONDS:
                            if has_spoken and not flushed:
                                silent_flush = np.zeros(per_chunk_size, dtype=np.float32)
                                flush_inputs = processor(
                                    silent_flush,
                                    sampling_rate=SAMPLE_RATE,
                                    is_streaming=True,
                                    is_first_audio_chunk=False,
                                    return_tensors="pt"
                                ).to(device, dtype=model.dtype)
                                yield flush_inputs.input_features
                            break

                gen_kwargs = {
                    **first_inputs,
                    "input_features": input_features_generator(),
                    "streamer": streamer,
                    "max_new_tokens": 4096
                }

                try:
                    model.generate(**gen_kwargs)
                except Exception:
                    pass

                # Explicit memory purge after every utterance
                del first_inputs
                del gen_kwargs
                trim_memory()

    except KeyboardInterrupt:
        pass
    except Exception as e:
        import traceback
        traceback.print_exc()
        try:
            subprocess.run(["notify-send", "Nemotron STT", f"Runtime Error: {e}", "-i", "dialog-error", "-t", "4000"])
        except Exception:
            pass
    finally:
        is_running = False
        stop_audio_stream()
        typing_queue.put(None)
        try:
            if os.path.exists(PID_FILE):
                os.remove(PID_FILE)
            if os.path.exists(READY_FILE):
                os.remove(READY_FILE)
        except Exception:
            pass


if __name__ == "__main__":
    main()
