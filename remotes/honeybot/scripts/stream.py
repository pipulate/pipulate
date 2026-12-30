#!/usr/bin/env python3
"""
🌊 Stream Orchestrator
The 'Mind' of the Honeybot.
Handles the intro, launches the visualizer, and maintains the heartbeat.
"""

import os
import re
import sys
import time
import datetime
try:
    import requests
except ImportError:
    requests = None
import subprocess
import threading
import shutil   # <--- Add this import
import tempfile # <--- Add this import
import queue
import atexit
import fcntl
import signal
from pathlib import Path


def _find_honeybot_nix_python() -> str:
    """Locate Honeybot's Nix python3-env (carrying rich/pyfiglet/yaml) for bare-SSH CLI triggers."""
    wrapper = Path("/run/current-system/sw/bin/stream")
    if wrapper.is_file():
        try:
            m = re.search(r"(/nix/store/[^\s\"']+python3[^\s\"']*-env/bin/python3)", wrapper.read_text(encoding="utf-8", errors="ignore"))
            if m and os.access(m.group(1), os.X_OK):
                return m.group(1)
        except OSError:
            pass
    for cmd_p in sorted(Path("/proc").glob("[0-9]*/cmdline")):
        try:
            cmd0 = cmd_p.read_bytes().split(b"\x00", 1)[0].decode("utf-8", errors="ignore")
            if "/nix/store/" in cmd0 and "-env/bin/python" in cmd0 and os.access(cmd0, os.X_OK):
                return cmd0
        except OSError:
            continue
    return sys.executable


if len(sys.argv) >= 2 and sys.argv[1].startswith("--") and os.environ.get("_HB_PY_UPGRADED") != "1":
    import importlib.util as _ilu
    if _ilu.find_spec("rich") is None or _ilu.find_spec("yaml") is None:
        _nix_py = _find_honeybot_nix_python()
        if _nix_py and os.path.realpath(_nix_py) != os.path.realpath(sys.executable):
            os.environ["_HB_PY_UPGRADED"] = "1"
            os.execv(_nix_py, [_nix_py, *sys.argv])

# --- Process Singleton ---
STREAM_LOCK_PATH = "/tmp/honeybot-stream.py.lock"
_stream_lock_handle = None
_is_singleton_owner = False
_shutting_down = threading.Event()
_graceful_reboot_requested = False


def _is_reboot_alice_cover_active(max_age: float = 300.0, stamp_path: str = "/tmp/honeybot_reboot_alice.ts") -> bool:
    """True while /tmp/honeybot_reboot_alice.ts is fresh so BGM bridges Falling Alice reboots without dead air."""
    p = Path(stamp_path)
    if not p.is_file():
        return False
    try:
        age = time.time() - float(p.read_text(encoding="utf-8").strip())
        return -5.0 <= age <= float(max_age)
    except (OSError, ValueError):
        return False


def _reap_orphaned_tts_and_overlays():
    """Kill orphaned TTS/overlay processes and clear stale stage/optics sentinels on boot and exit."""
    my_pid = os.getpid()
    keep_bgm = _is_reboot_alice_cover_active()
    for p in sorted(Path("/proc").glob("[0-9]*/cmdline")):
        try:
            pid = int(p.parent.name)
            if pid == my_pid:
                continue
            raw = p.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            is_bgm = ("honeybot-storytime-bgm" in raw) or ("aplay" in raw and "dripulate.wav" in raw)
            if is_bgm and keep_bgm:
                continue
            if (
                "--conjure-media" in raw
                or is_bgm
                or ("aplay" in raw and ("-t raw" in raw or "honeybot_tts" in raw or "tick.wav" in raw))
                or ("piper" in raw and "output_raw" in raw)
                or ("honeybot-updating-music" in raw)
            ):
                try:
                    os.kill(pid, signal.SIGCONT)
                except Exception:
                    pass
                os.kill(pid, signal.SIGKILL)
        except Exception:
            continue
    if _is_singleton_owner and os.environ.get("HONEYBOT_NO_AUDIO") != "1":
        for pat in ("conjure_window_overlay", "patronus_visual_shield", "honeybot_media_overlay", "HONEYBOT_LIVE_VIM", "firefox"):
            try:
                subprocess.run(["pkill", "-f", pat], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            except Exception:
                pass
    for glob_pat in ("honeybot_tts_*.raw", "honeybot_card_*.stop"):
        for tmp_f in Path("/tmp").glob(glob_pat):
            try:
                tmp_f.unlink(missing_ok=True)
            except OSError:
                pass
    for cue_f in Path("/tmp").glob("honeybot_cue_*.raw"):
        try:
            parts = cue_f.stem.split("_")
            owner_pid = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 0
            if _shutting_down.is_set() or (owner_pid != my_pid and not Path(f"/proc/{owner_pid}").exists()):
                cue_f.unlink(missing_ok=True)
        except OSError:
            pass
    for sentinel in ("/tmp/honeybot_weebo_active", "/tmp/honeybot_optics_slot.json", "/tmp/honeybot_ytstage_paused.json", "/tmp/honeybot_rickroll.json", "/tmp/honeybot_spotlight_say.json", "/tmp/honeybot_reboot_deferred.json"):
        try:
            Path(sentinel).unlink(missing_ok=True)
        except OSError:
            pass
    try:
        tk_p = Path("/tmp/honeybot_ticker.txt")
        if tk_p.is_file() and tk_p.read_text(encoding="utf-8", errors="ignore").lstrip().startswith(("SCHEDULED RESET IN", "# HONEYBOT_STATION_TICKER")):
            tk_p.unlink(missing_ok=True)
    except OSError:
        pass


def acquire_singleton_lock():
    """Ensure only one stream.py process owns the Honeybot visual/audio surface."""
    global _stream_lock_handle, _is_singleton_owner

    _stream_lock_handle = open(STREAM_LOCK_PATH, "w", encoding="utf-8")

    try:
        fcntl.flock(_stream_lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("⚠️ Another stream.py already owns the Honeybot surface. Exiting duplicate child.", flush=True)
        sys.exit(0)

    _stream_lock_handle.seek(0)
    _stream_lock_handle.truncate()
    _stream_lock_handle.write(str(os.getpid()))
    _stream_lock_handle.flush()
    _is_singleton_owner = True

    def _release_lock():
        try:
            fcntl.flock(_stream_lock_handle, fcntl.LOCK_UN)
            _stream_lock_handle.close()
        except Exception:
            pass

    atexit.register(_release_lock)


def register_signal_handlers():
    """Convert incoming SIGTERM/SIGUSR1 into a graceful reboot KeyboardInterrupt (idempotent on repeat signals)."""
    def _handler(signum, frame):
        global _graceful_reboot_requested
        if _graceful_reboot_requested:
            return
        _graceful_reboot_requested = True
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _handler)
    signal.signal(signal.SIGUSR1, _handler)


# --- Configuration ---
SHOW_DURATION_MINUTES = int(os.environ.get("HONEYBOT_SHOW_DURATION_MINUTES", "720"))  # 12-hour memory refresh cycle
REBOOT_WARN_LEAD_SECONDS = 120.0
REBOOT_ANNOUNCE_LEAD_SECONDS = 45.0
REBOOT_MAX_SAFE_VIEWERS = int(os.environ.get("HONEYBOT_REBOOT_MAX_VIEWERS", "1"))
VIEWERS_CACHE_MAX_AGE_SEC = float(os.environ.get("HONEYBOT_VIEWERS_MAX_AGE_SEC", "660.0"))
REBOOT_DEFERRED_STATUS_PATH = "/tmp/honeybot_reboot_deferred.json"
PITCH_INTERVAL = 420        # 7-minute Copper grid: hits Markdown -> White Rabbit -> Intermission -> JS Trapdoor -> 911 Optics

# Standby & wrap-up lines live canonically in forest.py (`forest` in Vim).
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from forest import STANDBY_INTRO_LINE, STANDBY_LOOP_LINES, STANDBY_MAINTENANCE_LINE
except ImportError:
    STANDBY_INTRO_LINE = "Breaking news! A new story was just published, and this episode of Story-Time is wrapping up so the new episode can begin."
    STANDBY_MAINTENANCE_LINE = "Minor maintenance is occurring and this article will continue reading in a moment..."
    STANDBY_LOOP_LINES = ()


def load_standby_speech(stream_file=None):
    """Read (STANDBY_INTRO_LINE, STANDBY_LOOP_LINES) fresh from stream.py on disk via AST.

    Allows an rsynced update to stream.py to play on the very next .deploy_standby
    bell without requiring a stream.py process restart.
    """
    import ast
    _reload_forest_module()
    intro = STANDBY_INTRO_LINE
    loop_lines = STANDBY_LOOP_LINES
    forest_p = Path(__file__).resolve().parent / "forest.py"
    target = Path(stream_file) if stream_file else (forest_p if forest_p.is_file() else Path(__file__).resolve())
    try:
        tree = ast.parse(target.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "STANDBY_INTRO_LINE":
                        val = ast.literal_eval(node.value)
                        if isinstance(val, str) and val.strip():
                            intro = val.strip()
                    elif isinstance(t, ast.Name) and t.id == "STANDBY_LOOP_LINES":
                        val = ast.literal_eval(node.value)
                        if isinstance(val, (tuple, list)) and val:
                            loop_lines = tuple(str(x) for x in val if str(x).strip())
    except Exception:
        pass
    return intro, loop_lines


def load_maintenance_line(stream_file=None):
    """Read STANDBY_MAINTENANCE_LINE fresh from stream.py on disk via AST."""
    import ast
    _reload_forest_module()
    line = STANDBY_MAINTENANCE_LINE
    forest_p = Path(__file__).resolve().parent / "forest.py"
    target = Path(stream_file) if stream_file else (forest_p if forest_p.is_file() else Path(__file__).resolve())
    try:
        tree = ast.parse(target.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "STANDBY_MAINTENANCE_LINE":
                        val = ast.literal_eval(node.value)
                        if isinstance(val, str) and val.strip():
                            line = val.strip()
    except Exception:
        pass
    return line

PITCH_TEXT = (
    "Welcome to A.I. Fishtank Story-Time — the live, unfiltered Engine X origin fishtank for Mike L E V dot eye N. "
    "Every HTTP arrival hits this screen the millisecond it touches the socket: orange marks A I retrieval agents, "
    "cyan tags external search and web referrals, blue diamonds verify R F C 94 21 cryptographic bot signatures, and red unmasks exploit scanners. "
    "Enterprises unlock this exact first-party telemetry upstream with chained D N S and Orange two Orange C D N log streams and the equivalent from Akamai, Fastly and the others, "
    "pairing R F C 91 10 Markdown negotiation with R F C 91 11 Vary Accept edge caching to retire delayed search consoles and brittle scrapers. "
    "Spin up the local-first toolkit yourself in sixty seconds at Sun Pug dot eye oh, or connect on Discord at Mike L E V dot eye N slash discord."
)

# Station-ID breaks cycle through short "installments" instead of replaying one
# fixed spiel. Each entry is text to speak plus an optional ASCII-art key (which
# must exist in imports.ascii_displays.FIGURATE_REGISTRY) that pops over the
# stream in voice-order. The index resets on process restart (episodic, by
# design): whoever tunes in starts the Pipulate story near its top.
# The forest roll (station-break beads) now lives in its own data module so it
# can be edited without touching this threading-heavy engine. Each bead is an
# ordered cue-list in the same SAY/PATRONUS/WINDOW grammar the trees use, played
# through the shared dispatch_cue (the cathedral-of-one collapse).
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import terms as _terms_mod
except ImportError:
    _terms_mod = None
try:
    import forest as _forest_mod
    STATION_SEGMENTS = _forest_mod.STATION_SEGMENTS
    ARCHIVED_STATION_BEADS = getattr(_forest_mod, "ARCHIVED_STATION_BEADS", {})
except ImportError:
    _forest_mod = None
    STATION_SEGMENTS = []
    ARCHIVED_STATION_BEADS = {}


def _polish_tts_text(text: str) -> str:
    """Apply master ear-orthography pronunciations from terms.py to any station-break or live line."""
    clean = (text or "").strip()
    if not clean:
        return clean
    clean = re.sub(r"\bSunpugio\b", "Sun pug ee oh", clean, flags=re.IGNORECASE)
    if _terms_mod is None:
        return clean
    try:
        return _terms_mod.apply_inline_tts_terms(clean).strip()
    except Exception:
        return clean


def _reload_forest_module():
    """Hot-reload terms.py and forest.py from disk so edits take effect without restarting stream.py."""
    global _forest_mod, _terms_mod, STATION_SEGMENTS, ARCHIVED_STATION_BEADS
    try:
        import importlib
        if _terms_mod is None:
            import terms as _terms_mod
        else:
            _terms_mod = importlib.reload(_terms_mod)
    except Exception:
        pass
    try:
        import importlib
        if _forest_mod is None:
            import forest as _forest_mod
        else:
            _forest_mod = importlib.reload(_forest_mod)
        STATION_SEGMENTS = getattr(_forest_mod, "STATION_SEGMENTS", [])
        ARCHIVED_STATION_BEADS = getattr(_forest_mod, "ARCHIVED_STATION_BEADS", {})
        for _k in (
            "STANDBY_INTRO_LINE", "STANDBY_MAINTENANCE_LINE", "STANDBY_LOOP_LINES",
            "MIKE_TURN_CUE_TEXT", "SHIPMUNK_TURN_CUE_TEXT",
            "TITTLE_BUMPER_LABEL", "TITTLE_BUMPER_LINES",
            "YOUTUBE_LIVE_BUMPER_LABEL", "YOUTUBE_LIVE_ATTRACT_LINE",
            "PODCAST_BRIDGE_LABEL", "PODCAST_BRIDGE_LINE",
            "REBOOT_WARN_TICKER", "REBOOT_ANNOUNCEMENT_TEXT",
        ):
            if hasattr(_forest_mod, _k):
                globals()[_k] = getattr(_forest_mod, _k)
        if "_build_tittle_bumper_cards" in globals():
            globals()["TITTLE_BUMPER_CARDS"] = _build_tittle_bumper_cards()
    except Exception:
        pass
    return _forest_mod


# Advances on each station break; wraps with modulo over STATION_SEGMENTS.
_station_index = 0


def next_slot(anchor, interval, now):
    """THE COPPER LIST: the next grid slot strictly AFTER `now`, re-derived
    from `anchor` every call.

    A Copper WAIT does not mean "wait N seconds." It means "wait until the
    beam reaches this position," which is why a Copper list cannot accumulate
    error: it never carries a running total, it re-reads the master clock.
    This is that, in arithmetic.

    THE SLOT-SKIP IS THE POINT, NOT A ROUNDING ARTIFACT. If a station break
    overruns and eats the slot behind it, that slot is DROPPED, never queued
    -- the grid does not shift and the next break lands where it always would
    have. The beam does not wait for you. Contrast the old
    `last_pitch_time = time.time()` reset, which measured break-END to
    break-START and therefore added the break's own duration to every cycle
    forever.

    Anchored to perform_show's start_time rather than to a fixed wall-clock
    epoch ON PURPOSE: a global grid would fire a break within seconds of a
    stream restart, and the old code's comment says that is exactly what it
    was avoiding. Absolute derivation, local anchor -- both properties kept.
    """
    if now < anchor:
        return anchor + interval
    return anchor + (int((now - anchor) // interval) + 1) * interval


sys.path.append(str(Path(__file__).parent))

try:
    import score
    from content_loader import (
        check_for_updates,
        check_standby,
        trigger_is_fresh,
        check_live_message,
        check_jukebox_request,
        has_pending_update,
        get_featured_article_id,
    )
except ImportError:
    score = None
    def check_live_message():
        return None
    def check_jukebox_request():
        return None
    def has_pending_update():
        return False
    def get_featured_article_id():
        return None

# --- Configuration ---
MODEL_DIR = Path.home() / ".local/share/piper_voices"
NORMA_MODEL_NAME = os.environ.get("HONEYBOT_NORMA_MODEL", "en_US-amy-low.onnx")
MODEL_NAME = NORMA_MODEL_NAME
MIKE_MODEL_NAME = os.environ.get("HONEYBOT_MIKE_MODEL", "en_US-ryan-low.onnx")
SHIPMUNK_MODEL_NAME = os.environ.get("HONEYBOT_SHIPMUNK_MODEL", "en_US-amy-low.onnx")
TTS_SAMPLE_RATE = int(os.environ.get("HONEYBOT_TTS_RATE", "22050"))
NORMA_TTS_SAMPLE_RATE = int(os.environ.get("HONEYBOT_NORMA_TTS_RATE", "16000"))
HUMAN_TTS_SAMPLE_RATE = int(os.environ.get("HONEYBOT_HUMAN_TTS_RATE", "17600"))
MIKE_TTS_SAMPLE_RATE = int(os.environ.get("HONEYBOT_MIKE_TTS_RATE", "19200"))
CHIPMUNK_TTS_SAMPLE_RATE = int(os.environ.get("HONEYBOT_CHIPMUNK_TTS_RATE", "22050"))
MIKE_TURN_CUE_TEXT = getattr(_forest_mod, "MIKE_TURN_CUE_TEXT", "Mike E, the Apprentice.")
SHIPMUNK_TURN_CUE_TEXT = getattr(_forest_mod, "SHIPMUNK_TURN_CUE_TEXT", "Shipmunk O'Theseus!")
CAST_VOICE_URLS = {
    "en_US-amy-low.onnx": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/amy/low",
    "en_US-ryan-low.onnx": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/low",
}


def ensure_cast_voice_models(model_dir: Path = MODEL_DIR) -> dict:
    """Idempotently ensure both declarative cast .onnx + .onnx.json files exist on disk."""
    import json as _json
    import urllib.request as _urlreq
    status = {}
    try:
        model_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return status
    wanted = [NORMA_MODEL_NAME, MIKE_MODEL_NAME]
    for m_name in wanted:
        url_base = CAST_VOICE_URLS.get(m_name)
        onnx_p = model_dir / m_name
        json_p = model_dir / f"{m_name}.json"
        if onnx_p.is_file() and onnx_p.stat().st_size > 0 and json_p.is_file() and json_p.stat().st_size > 0:
            status[m_name] = True
            continue
        if not url_base:
            status[m_name] = False
            continue
        ok = True
        for fname, dst, is_json in ((m_name, onnx_p, False), (f"{m_name}.json", json_p, True)):
            if dst.is_file() and dst.stat().st_size > 0:
                continue
            tmp = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
            url = f"{url_base}/{fname}?download=true"
            try:
                if shutil.which("curl"):
                    subprocess.run(
                        ["curl", "-fsSL", "-o", str(tmp), url],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=60,
                        check=True,
                    )
                else:
                    with _urlreq.urlopen(url, timeout=60) as resp, open(tmp, "wb") as out_f:
                        shutil.copyfileobj(resp, out_f)
                if not tmp.is_file() or tmp.stat().st_size == 0:
                    ok = False
                else:
                    if is_json:
                        _json.loads(tmp.read_text(encoding="utf-8"))
                    os.replace(tmp, dst)
            except Exception:
                ok = False
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        status[m_name] = ok and onnx_p.is_file() and json_p.is_file()
    return status


import contextlib

STAGE_STATE_PATH = "/tmp/honeybot_stage.json"
STATION_TICKER_PATH = "/tmp/honeybot_ticker.txt"
STATION_TICKER_HEADER = "# HONEYBOT_STATION_TICKER"
OPTICS_SLOT_PATH = "/tmp/honeybot_optics_slot.json"
RESTART_REQUEST_PATH = os.environ.get("HONEYBOT_RESTART_FILE", "/home/mike/www/mikelev.in/.restart_request")
STAGE_CURTAIN_SECONDS = float(os.environ.get("HONEYBOT_STAGE_CURTAIN_SEC", "0.0"))
_station_ticker_stack = []
_station_ticker_lock = threading.Lock()


def _extract_station_urls(text: str) -> str:
    fn = getattr(_forest_mod, "extract_spoken_urls_for_ticker", None)
    return fn(text) if callable(fn) else ""


def _resolve_bead_station_urls(bead) -> str:
    fn = getattr(_forest_mod, "resolve_bead_ticker", None)
    return fn(bead) if callable(fn) else ""


def _apply_station_ticker_top(ticker_path: str = STATION_TICKER_PATH) -> bool:
    p = Path(ticker_path)
    try:
        if p.is_file():
            cur = p.read_text(encoding="utf-8", errors="ignore").lstrip()
            if cur and not cur.startswith(STATION_TICKER_HEADER):
                return False
        top = _station_ticker_stack[-1] if _station_ticker_stack else ""
        if not top:
            if p.is_file():
                p.unlink(missing_ok=True)
            return True
        tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
        tmp.write_text(f"{STATION_TICKER_HEADER}\n{top}\n", encoding="utf-8")
        os.replace(tmp, p)
        return True
    except OSError:
        return False


def push_station_ticker(ticker_text: str, ticker_path: str = STATION_TICKER_PATH) -> str:
    clean = " | ".join(part.strip().upper() for part in str(ticker_text or "").split("|") if part.strip())
    if not clean:
        return ""
    with _station_ticker_lock:
        _station_ticker_stack.append(clean)
        _apply_station_ticker_top(ticker_path=ticker_path)
    return clean


def pop_station_ticker(token: str, ticker_path: str = STATION_TICKER_PATH) -> None:
    if not token:
        return
    with _station_ticker_lock:
        if token in _station_ticker_stack:
            _station_ticker_stack.pop(len(_station_ticker_stack) - 1 - _station_ticker_stack[::-1].index(token))
        _apply_station_ticker_top(ticker_path=ticker_path)


@contextlib.contextmanager
def station_ticker_override(ticker_text: str, ticker_path: str = STATION_TICKER_PATH):
    tok = push_station_ticker(ticker_text, ticker_path=ticker_path)
    try:
        yield bool(tok)
    finally:
        pop_station_ticker(tok, ticker_path=ticker_path)


def has_restart_pending(req_path: str = None) -> bool:
    """Non-consuming check so active Piper speech yields within 150ms on a chat RESTART."""
    return Path(req_path or RESTART_REQUEST_PATH).is_file()


def check_restart_request(req_path: str = None, max_age: float = 300.0) -> bool:
    """Atomically consume .restart_request and return True when fresh."""
    import json as _rjson
    p = Path(req_path or RESTART_REQUEST_PATH)
    if not p.is_file():
        return False
    raw = p.read_text(encoding="utf-8", errors="ignore").strip()
    p.unlink(missing_ok=True)
    if not raw:
        return True
    try:
        obj = _rjson.loads(raw)
        ts = float(obj.get("ts") or 0.0) if isinstance(obj, dict) else float(obj)
        return ts <= 0.0 or abs(time.time() - ts) <= float(max_age)
    except Exception:
        return True


def _strip_restart_overture(cues: list) -> list:
    """Drop OVERTURE and intro/overture BUMPERs on a chat RESTART so story speech begins immediately."""
    return [
        (cmd, val) for cmd, val in (cues or [])
        if cmd != "OVERTURE" and not (cmd == "BUMPER" and isinstance(val, dict) and val.get("slot") in ("pre_intro", "post_overture"))
    ]


def _handle_restart_interrupt():
    """Stop BGM/overlays, announce rewind, and return ('RESTART', active_jukebox_index_or_None)."""
    stop_storytime_bgm()
    narrator.interrupt()
    play_pinball_sfx("flipper")
    for pat in ("conjure_window_overlay", "patronus_visual_shield", "[f]alling_alice_overlay", MEDIA_OVERLAY_MARKER, "firefox"):
        subprocess.run(["pkill", "-f", pat], check=False)
    cur_jb = _active_article_meta.get("jukebox_index") if isinstance(_active_article_meta, dict) else None
    jb_int = int(cur_jb) if str(cur_jb or "").isdigit() else None
    narrator.say(f"Chat rewind! Restarting {f'story number {jb_int}' if jb_int else 'this story'} from the beginning.")
    return ("RESTART", jb_int)

def peek_jukebox_dj_tag(req_path: str = "/home/mike/www/mikelev.in/.jukebox_request") -> str:
    """Read sanitized 3-letter arcade dj_tag before check_jukebox_request() unlinks .jukebox_request."""
    import json as _jjson
    p = Path(req_path)
    try:
        obj = _jjson.loads(p.read_text(encoding="utf-8", errors="ignore")) if p.is_file() else {}
        tag = re.sub(r"[^A-Z0-9]", "", str((obj.get("dj_tag") if isinstance(obj, dict) else "") or "").upper())[:3]
        return tag if len(tag) >= 2 else ""
    except Exception:
        return ""

def format_jukebox_takeover_line(jb_idx: int, dj_tag: str = "") -> str:
    tag = re.sub(r"[^A-Z0-9]", "", str(dj_tag or "").upper())[:3]
    return f"Chat takeover! Spun on the Jukebox by arcade player {' '.join(tag)} — switching now to story number {int(jb_idx)}." if len(tag) >= 2 else f"Chat takeover! Switching now to story number {int(jb_idx)}."
_STAGE_CURTAIN_INTRO_RE = (
    "now i read", "reading entry", "reading article", "greetings",
)
_stage_seq = 0
_stage_write_lock = threading.Lock()
_active_stage_article = ""


def write_stage_state(
    speaker: str = "narrator",
    left: str = "curtain",
    right: str = "curtain",
    curtain_side: str = "",
    curtain_seconds: float = 0.0,
    stage_path: str = STAGE_STATE_PATH,
    hud_focus: str = "",
    article: str = None,
) -> dict:
    """Atomically write /tmp/honeybot_stage.json so logs.py flips stage portraits and HUD focus in voice-order."""
    import json as _json
    global _stage_seq
    now = time.time()
    art_val = str(_active_stage_article if article is None else article).strip()
    with _stage_write_lock:
        _stage_seq += 1
        payload = {
            "speaker": speaker,
            "left": left,
            "right": right,
            "hud_focus": str(hud_focus or ""),
            "article": art_val,
            "curtain_side": curtain_side,
            "curtain_until": round(now + curtain_seconds, 3) if (curtain_side and curtain_seconds > 0) else 0.0,
            "seq": _stage_seq,
            "updated_at": round(now, 3),
        }
        if stage_path:
            try:
                p = Path(stage_path)
                tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
                tmp.write_text(_json.dumps(payload), encoding="utf-8")
                os.replace(tmp, p)
            except Exception:
                pass
        return payload


_AI_SPEAKER_RE = (
    "gemini:", "gemini 4:", "gemini 3:", "gemini 2:",
    "gemini 4 argon high:", "gemini 4 carbon high:",
    "gemini 4 argon:", "gemini 4 carbon:",
    "gemini argon high:", "gemini carbon high:",
    "gemini argon:", "gemini carbon:",
    "gemini 3.1 pro:", "gemini pro:", "gemini flash:",
    "claude:", "claude 3:", "claude 4:", "claude opus:", "claude sonnet:",
    "chat g p t:", "chatgpt:", "a i:", "ai:",
    "a i editorial take", "ai editorial take", "book analysis",
)
_HUMAN_SPEAKER_RE = (
    "mike:", "mike levin:", "me:",
    "mike l e v dot eye n:", "mikelev.in:",
)
_HUMAN_TURN_PREFIX_RE = re.compile(
    r"^\s*(?:mike(?:\s+levin|\s+l\s+e\s+v\s+dot\s+eye\s+n|[- ]+e(?:\s+the\s+apprentice)?)?|mikelev\.in|me)\s*:\s*",
    re.IGNORECASE,
)
_AI_MODEL_MODIFIER_TOKEN = (
    r"(?:\d+(?:\.\d+)*"
    r"|argon|carbon|hydrogen|nitrogen|oxygen|neon|helium|krypton|xenon|radon"
    r"|pro|flash|ultra|nano|high|medium|low"
    r"|opus|sonnet|haiku|code|user|web|bot"
    r"|thinking|exp|experimental|preview|lite|mini|max|plus|turbo"
    r"|o\d+|o'theseus|oh|theseus|centroid"
    r"|[a-z][a-z0-9-]{1,15}(?=\s+(?:high|medium|low|pro|flash|ultra|nano|lite|mini|max|plus|thinking|preview|exp)\b))"
)
_AI_TURN_PREFIX_RE = re.compile(
    rf"^\s*(?:(?:gemini|claude|chat\s*g\s*p\s*t|chatgpt|openai|opus|sonnet|grok|shipmunk|chip)\b(?:\s+{_AI_MODEL_MODIFIER_TOKEN}){{0,6}}|a\s*i)\s*:\s*",
    re.IGNORECASE,
)
_NORMA_TURN_PREFIX_RE = re.compile(r"^\s*norma(?:\s+centroid)?\s*:\s*", re.IGNORECASE)
_HOST_TRANSIENT_RE = (
    "we interrupt", "we now return", "scheduled station", "scheduled observatory",
    "scheduled fishtank", "fishtank notice", "welcome inside a.i. fishtank",
    "welcome inside a i fishtank", "welcome to a.i. fishtank", "welcome to a i fishtank",
    "play a.i. fishtank", "play a i fishtank", "greetings, entity",
    "field note from the wire", "end of wire field note", "the story currently",
    "chat takeover", "switching now to story", "you can take control",
    "a new story was just published", "receiving updates", "minor maintenance", "signal check", "the article currently",
    "now i read", "resuming storytime", "returning to storytime", "notes from the wire",
    "breaking news", "to hear the next article", "to catch the brand-new",
    "if you are actually here", "none of this is trained", "this live-broadcast",
    "this is the signal", "see you in moments",
)


def run_tui_app(script_name, duration=None):
    """Launch a TUI script. If duration is set, kill it after N seconds."""
    script_path = Path(__file__).parent / script_name

    # --- NEW: Prepare Environment with Time Data ---
    # We copy the current env to preserve DISPLAY, PATH, etc.
    local_env = os.environ.copy()
    start_ts = time.time()
    if duration:
        local_env["SONAR_DURATION"] = str(duration)
        local_env["SONAR_START_TIME"] = str(start_ts)
    if script_name == "logs.py":
        local_env["SONAR_HOT_RELOAD"] = "1"
    # -----------------------------------------------

    proc = None
    tail_proc = None
    try:
        if script_name == "logs.py" and duration:
            total_sec = duration * 60
            lead_sec = REBOOT_ANNOUNCE_LEAD_SECONDS if total_sec > (REBOOT_ANNOUNCE_LEAD_SECONDS * 2) else 0.0
            deadline = start_ts + total_sec - lead_sec
            while not _shutting_down.is_set():
                if (deadline - time.time()) <= 0:
                    allowed, cur_v = can_scheduled_reboot_proceed()
                    if allowed:
                        _clear_reboot_deferred(cur_v)
                        announce_scheduled_reboot()
                        break
                    _note_reboot_deferred(cur_v)
                tail_proc = subprocess.Popen(
                    ["tail", "-f", "/var/log/nginx/access.log"],
                    stdout=subprocess.PIPE,
                )
                proc = subprocess.Popen(
                    [sys.executable, str(script_path)],
                    stdin=tail_proc.stdout,
                    env=local_env,
                )
                try:
                    while proc.poll() is None and not _shutting_down.is_set():
                        rem = deadline - time.time()
                        if rem > 0:
                            try:
                                proc.wait(timeout=min(rem, 2.0))
                                break
                            except subprocess.TimeoutExpired:
                                continue
                        allowed, cur_v = can_scheduled_reboot_proceed()
                        if allowed:
                            _clear_reboot_deferred(cur_v)
                            announce_scheduled_reboot()
                            proc.terminate()
                            break
                        _note_reboot_deferred(cur_v)
                        try:
                            proc.wait(timeout=5.0)
                            break
                        except subprocess.TimeoutExpired:
                            continue
                except KeyboardInterrupt:
                    if _graceful_reboot_requested:
                        announce_scheduled_reboot()
                    raise
                finally:
                    for child_p in (proc, tail_proc):
                        if child_p and child_p.poll() is None:
                            try:
                                child_p.terminate()
                                child_p.wait(timeout=1.0)
                            except Exception:
                                try:
                                    child_p.kill()
                                except Exception:
                                    pass
                if _shutting_down.is_set():
                    break
                time.sleep(0.2)
        else:
            if script_name == "logs.py":
                tail_proc = subprocess.Popen(
                    ["tail", "-f", "/var/log/nginx/access.log"],
                    stdout=subprocess.PIPE,
                )
                proc = subprocess.Popen(
                    [sys.executable, str(script_path)],
                    stdin=tail_proc.stdout,
                    env=local_env,
                )
            else:
                tail_proc = None
                proc = subprocess.Popen(
                    [sys.executable, str(script_path)],
                    env=local_env,
                )
            if duration:
                try:
                    proc.wait(timeout=duration * 60)
                except subprocess.TimeoutExpired:
                    proc.terminate()
            else:
                proc.wait()

    except KeyboardInterrupt:
        if script_name == "logs.py" and _graceful_reboot_requested:
            announce_scheduled_reboot()
        raise
    finally:
        for child_p in (proc, tail_proc):
            if child_p and child_p.poll() is None:
                try:
                    child_p.terminate()
                    child_p.wait(timeout=1.0)
                except Exception:
                    try:
                        child_p.kill()
                    except Exception:
                        pass


class Narrator(threading.Thread):
    """The Single Voice of Truth. Consumes text from a queue and speaks it."""
    def __init__(self):
        super().__init__()
        self.queue = queue.Queue()
        self.stop_event = threading.Event()
        self.daemon = True
        # Track the live audio pipeline so interrupt() can kill it mid-sentence.
        self._proc_lock = threading.RLock()
        self._play_lock = threading.Lock()
        self._onset_event = threading.Event()
        self._active_procs = []
        self._interrupt_gen = 0
        self._tts_seq = 0
        self._cue_cache = {}
        self._cue_lock = threading.Lock()
        self._dialogue_rate = NORMA_TTS_SAMPLE_RATE
        self._speaker_rate = NORMA_TTS_SAMPLE_RATE
        self._stage_dialogue_role = "prologue"
        self._reannounce_after_break = False
        self.live_operator_mode = threading.Event()
        self.exclusive_mode = threading.Event()

    def reset_for_article(self) -> None:
        """Park both portraits in Amiga Half-Brite ('inactive', 'inactive') under Norma Centroid until dialogue begins."""
        self._dialogue_rate = NORMA_TTS_SAMPLE_RATE
        self._speaker_rate = NORMA_TTS_SAMPLE_RATE
        self._stage_dialogue_role = "prologue"
        self._reannounce_after_break = False

    def resolve_voice_target(self, voice_key: str) -> tuple:
        """Return (model_path, sample_rate) for 'norma', 'mike', or 'shipmunk', with clean fallback if offline."""
        vk = (voice_key or "norma").strip().lower()
        if vk == "mike":
            m_path = MODEL_DIR / MIKE_MODEL_NAME
            j_path = MODEL_DIR / f"{MIKE_MODEL_NAME}.json"
            if m_path.is_file() and j_path.is_file():
                return m_path, MIKE_TTS_SAMPLE_RATE
            return MODEL_DIR / NORMA_MODEL_NAME, HUMAN_TTS_SAMPLE_RATE
        if vk == "shipmunk":
            s_path = MODEL_DIR / SHIPMUNK_MODEL_NAME
            if s_path.is_file():
                return s_path, CHIPMUNK_TTS_SAMPLE_RATE
            return MODEL_DIR / NORMA_MODEL_NAME, CHIPMUNK_TTS_SAMPLE_RATE
        return MODEL_DIR / NORMA_MODEL_NAME, NORMA_TTS_SAMPLE_RATE

    def _make_spec(self, voice: str, text: str, speaker: str, left: str, right: str, hud_focus: str = "") -> dict:
        model_map = {
            "norma": NORMA_MODEL_NAME,
            "mike": MIKE_MODEL_NAME,
            "shipmunk": SHIPMUNK_MODEL_NAME,
        }
        rate_map = {
            "norma": NORMA_TTS_SAMPLE_RATE,
            "mike": MIKE_TTS_SAMPLE_RATE,
            "shipmunk": CHIPMUNK_TTS_SAMPLE_RATE,
        }
        return {
            "voice": voice,
            "model": model_map.get(voice, NORMA_MODEL_NAME),
            "rate": rate_map.get(voice, NORMA_TTS_SAMPLE_RATE),
            "text": _polish_tts_text(text),
            "speaker": speaker,
            "left": left,
            "right": right,
            "hud_focus": hud_focus,
        }

    def plan_card_utterance(self, text: str) -> dict:
        """Build a single utterance spec for a CARD or live operator break-in."""
        clean = (text or "").strip()
        if self.live_operator_mode.is_set():
            return self._make_spec("mike", clean, "left", "active", "inactive")
        return self._make_spec("norma", clean, "narrator", "inactive", "inactive")

    def _split_fast_start_specs(self, specs: list) -> list:
        """Split the opening clause/sentence of long Mike/Shipmunk turns so voice-switch audio starts immediately."""
        if not specs:
            return []
        out = []
        split_done = False
        for spec in specs:
            txt = (spec.get("text") or "").strip()
            if not split_done and spec.get("voice") in ("mike", "shipmunk") and len(txt) > 65:
                split_pos = None
                m_sent = re.search(r"(?<!\bMr)(?<!\bMs)(?<!\bDr)(?<!\bvs)[.!?]\s+(?=[A-Z0-9\"'(*`])", txt[10:125])
                if m_sent:
                    split_pos = 10 + m_sent.end()
                else:
                    m_cl = re.search(r"(?:[;:]\s+|—\s*|,\s+)", txt[14:115])
                    if m_cl:
                        split_pos = 14 + m_cl.end()
                if split_pos and 12 <= split_pos < (len(txt) - 20):
                    head = txt[:split_pos].strip()
                    tail = txt[split_pos:].strip()
                    if head and tail:
                        out.append(dict(spec, text=head))
                        out.append(dict(spec, text=tail))
                        split_done = True
                        continue
            out.append(spec)
        return out

    def plan_utterances(self, text: str) -> list:
        """Plan zero-lag utterance specs across Norma Centroid, Mike-E, and Shipmunk O'Theseus!"""
        return self._split_fast_start_specs(self._plan_utterances_core(text))

    def _plan_utterances_core(self, text: str) -> list:
        raw = (text or "").strip()
        if not raw:
            return []
        if "{LIVE_REPORT:" in raw:
            try:
                _reload_forest_module()
                from forest import resolve_dynamic_report_speech
                raw = resolve_dynamic_report_speech(raw).strip()
            except Exception:
                pass
        is_heading = False
        if raw.startswith("[[HEADING]]"):
            is_heading = True
            raw = raw[len("[[HEADING]]"):].strip()
            if not raw:
                return []
        low = raw.lower()
        if self.live_operator_mode.is_set():
            need_cue = self._stage_dialogue_role != "left"
            self._stage_dialogue_role = "left"
            out = []
            if need_cue:
                out.append(self._make_spec("norma", MIKE_TURN_CUE_TEXT, "narrator", "curtain", "inactive"))
            out.append(self._make_spec("mike", raw, "left", "active", "inactive"))
            return out
        if low.startswith("signal check"):
            return [self._make_spec("norma", raw, "transient", "inactive", "inactive")]
        if any(low.startswith(p) for p in _HOST_TRANSIENT_RE) or (
            self.exclusive_mode.is_set()
            and not _HUMAN_TURN_PREFIX_RE.match(raw)
            and not _AI_TURN_PREFIX_RE.match(raw)
        ):
            return [self._make_spec("norma", raw, "narrator", "inactive", "inactive")]
        if low.startswith(("reading entry", "reading article", "setting the stage")):
            self._stage_dialogue_role = "prologue"
            self._reannounce_after_break = False
            return [self._make_spec("norma", raw, "narrator", "inactive", "inactive")]
        if low.startswith("technical journal entry"):
            self._stage_dialogue_role = "journal_ready"
            self._reannounce_after_break = False
            return [self._make_spec("norma", raw, "narrator", "inactive", "inactive")]
        if low.startswith(("ai editorial take", "a i editorial take", "book analysis")):
            self._stage_dialogue_role = "right"
            self._reannounce_after_break = False
            return [self._make_spec("norma", raw, "narrator", "inactive", "inactive")]
        if is_heading:
            if low == "the ai-edit method" and self._stage_dialogue_role != "left":
                self._stage_dialogue_role = "left"
                self._reannounce_after_break = True
            return [self._make_spec("norma", raw, "narrator", "inactive", "inactive")]

        m_norma = _NORMA_TURN_PREFIX_RE.match(raw)
        if m_norma:
            body_n = re.sub(r":\s*:", ":", raw[m_norma.end():]).strip()
            self._stage_dialogue_role = "narrator"
            self._reannounce_after_break = False
            return [self._make_spec("norma", body_n, "narrator", "inactive", "inactive")] if body_n else []

        m_human = _HUMAN_TURN_PREFIX_RE.match(raw)
        if m_human:
            body = re.sub(r":\s*:", ":", raw[m_human.end():]).strip()
            need_cue = (self._stage_dialogue_role != "left") or self._reannounce_after_break
            self._stage_dialogue_role = "left"
            self._reannounce_after_break = False
            out = []
            if need_cue:
                out.append(self._make_spec("norma", MIKE_TURN_CUE_TEXT, "left", "active", "inactive"))
            if body:
                out.append(self._make_spec("mike", body, "left", "active", "inactive"))
            return out

        m_ai = _AI_TURN_PREFIX_RE.match(raw)
        if m_ai:
            body = re.sub(r":\s*:", ":", raw[m_ai.end():]).strip()
            need_cue = (self._stage_dialogue_role != "right") or self._reannounce_after_break
            self._stage_dialogue_role = "right"
            self._reannounce_after_break = False
            out = []
            if need_cue:
                out.append(self._make_spec("norma", SHIPMUNK_TURN_CUE_TEXT, "right", "inactive", "active"))
            if body:
                out.append(self._make_spec("shipmunk", body, "right", "inactive", "active"))
            return out

        if self._stage_dialogue_role == "journal_ready":
            self._stage_dialogue_role = "left"
            self._reannounce_after_break = False
            return [
                self._make_spec("norma", MIKE_TURN_CUE_TEXT, "left", "active", "inactive"),
                self._make_spec("mike", raw, "left", "active", "inactive"),
            ]
        if self._stage_dialogue_role != "left" and low.startswith((
            "> same commands, run twice",
            "same commands, run twice",
            "1: before (probe):",
        )):
            self._stage_dialogue_role = "left"
            self._reannounce_after_break = False
            return [
                self._make_spec("norma", MIKE_TURN_CUE_TEXT, "left", "active", "inactive"),
                self._make_spec("mike", raw, "left", "active", "inactive"),
            ]
        if self._stage_dialogue_role != "right" and low.startswith((
            "context verified.",
            "context verified!",
            "tool calls this turn:",
            "tl;dr:",
            "too long, didn't read",
        )):
            self._stage_dialogue_role = "right"
            self._reannounce_after_break = False
            return [
                self._make_spec("norma", SHIPMUNK_TURN_CUE_TEXT, "right", "inactive", "active"),
                self._make_spec("shipmunk", raw, "right", "inactive", "active"),
            ]
        if self._stage_dialogue_role == "left":
            out = []
            if self._reannounce_after_break:
                self._reannounce_after_break = False
                out.append(self._make_spec("norma", MIKE_TURN_CUE_TEXT, "left", "active", "inactive"))
            out.append(self._make_spec("mike", raw, "left", "active", "inactive"))
            return out
        if self._stage_dialogue_role == "right":
            out = []
            if self._reannounce_after_break:
                self._reannounce_after_break = False
                out.append(self._make_spec("norma", SHIPMUNK_TURN_CUE_TEXT, "right", "inactive", "active"))
            out.append(self._make_spec("shipmunk", raw, "right", "inactive", "active"))
            return out
        return [self._make_spec("norma", raw, "narrator", "inactive", "inactive")]

    def resolve_speaker_rate(self, text: str) -> int:
        """Switch between brisk human pitch (17600 Hz) and Alvin AI pitch (22050 Hz) while preserving dialogue state across transient host cues."""
        low = (text or "").strip().lower()
        if not low:
            return self._speaker_rate
        if low.startswith("[[heading]]"):
            return NORMA_TTS_SAMPLE_RATE
        if self.exclusive_mode.is_set() or any(low.startswith(p) for p in _HOST_TRANSIENT_RE):
            return HUMAN_TTS_SAMPLE_RATE
        if any(low.startswith(p) for p in _AI_SPEAKER_RE) or _AI_TURN_PREFIX_RE.match(low):
            self._dialogue_rate = CHIPMUNK_TTS_SAMPLE_RATE
            self._speaker_rate = CHIPMUNK_TTS_SAMPLE_RATE
        elif any(low.startswith(p) for p in _HUMAN_SPEAKER_RE) or _HUMAN_TURN_PREFIX_RE.match(low):
            self._dialogue_rate = HUMAN_TTS_SAMPLE_RATE
            self._speaker_rate = HUMAN_TTS_SAMPLE_RATE
        else:
            self._speaker_rate = self._dialogue_rate
        return self._speaker_rate

    def sync_stage_for_utterance(self, text: str, sample_rate: int = None, stage_path: str = STAGE_STATE_PATH) -> dict:
        """Update /tmp/honeybot_stage.json at the exact moment ALSA playback begins."""
        low = (text or "").strip().lower()
        rate = int(sample_rate or self._speaker_rate or HUMAN_TTS_SAMPLE_RATE)
        if self.live_operator_mode.is_set():
            prev = self._stage_dialogue_role
            self._stage_dialogue_role = "left"
            c_side = "left" if prev != "left" else ""
            return write_stage_state("left", "active", "inactive", c_side, STAGE_CURTAIN_SECONDS if c_side else 0.0, stage_path=stage_path)
        if low.startswith("signal check"):
            return write_stage_state("transient", "inactive", "inactive", "", 0.0, stage_path=stage_path)
        if any(low.startswith(p) for p in _STAGE_CURTAIN_INTRO_RE):
            self._stage_dialogue_role = "narrator"
            return write_stage_state("narrator", "curtain", "curtain", "", 0.0, stage_path=stage_path)
        if self.exclusive_mode.is_set() or any(low.startswith(p) for p in _HOST_TRANSIENT_RE):
            return write_stage_state("narrator", "inactive", "inactive", "", 0.0, stage_path=stage_path)
        if not low:
            role = "right" if rate >= 20000 else ("left" if self._stage_dialogue_role == "left" else "narrator")
        elif rate >= 20000 or any(low.startswith(p) for p in _AI_SPEAKER_RE) or _AI_TURN_PREFIX_RE.match(low):
            role = "right"
        else:
            role = "left"
        if role == "right":
            c_side = "right" if self._stage_dialogue_role != "right" else ""
            self._stage_dialogue_role = "right"
            return write_stage_state("right", "inactive", "active", c_side, STAGE_CURTAIN_SECONDS if c_side else 0.0, stage_path=stage_path)
        if role == "left":
            c_side = "left" if self._stage_dialogue_role != "left" else ""
            self._stage_dialogue_role = "left"
            return write_stage_state("left", "active", "inactive", c_side, STAGE_CURTAIN_SECONDS if c_side else 0.0, stage_path=stage_path)
        return write_stage_state("narrator", "curtain", "curtain", "", 0.0, stage_path=stage_path)

    def _cleanup_item(self, item):
        """Remove any unplayed pre-synthesized .raw file when flushing the queue (preserving static turn-cue cache)."""
        if isinstance(item, tuple) and len(item) >= 2 and item[0] == "RAW":
            raw_path = item[1]
            if raw_path and os.path.exists(raw_path) and not os.path.basename(str(raw_path)).startswith("honeybot_cue_"):
                try:
                    os.remove(raw_path)
                except OSError:
                    pass

    def _synth_raw_with_voice(self, text: str, voice_key: str) -> tuple:
        """Synthesize `text` using `voice_key` ('norma'|'mike'|'shipmunk'); caches static turn cues for 0ms switches."""
        if not text or os.environ.get("HONEYBOT_NO_AUDIO") == "1" or not shutil.which("piper"):
            return None, 0
        model_path, actual_rate = self.resolve_voice_target(voice_key)
        if not model_path.exists():
            return None, 0
        clean_text = text.strip()
        vk = (voice_key or "norma").strip().lower()
        static_cues = {
            MIKE_TURN_CUE_TEXT,
            SHIPMUNK_TURN_CUE_TEXT,
            _polish_tts_text(MIKE_TURN_CUE_TEXT),
            _polish_tts_text(SHIPMUNK_TURN_CUE_TEXT),
        }
        if clean_text in static_cues:
            with self._cue_lock:
                cached = self._cue_cache.get((vk, clean_text))
                if cached and os.path.exists(cached[0]) and os.path.getsize(cached[0]) > 0:
                    return cached
                cue_path = f"/tmp/honeybot_cue_{os.getpid()}_{vk}_{len(self._cue_cache) + 1}.raw"
                try:
                    with open(cue_path, "wb") as out_f:
                        res = subprocess.run(
                            ["piper", "--model", str(model_path), "--output_raw"],
                            input=clean_text.encode("utf-8"),
                            stdout=out_f,
                            stderr=subprocess.DEVNULL,
                            timeout=30,
                            check=False,
                        )
                    if res.returncode == 0 and os.path.exists(cue_path) and os.path.getsize(cue_path) > 0:
                        self._cue_cache[(vk, clean_text)] = (cue_path, actual_rate)
                        return cue_path, actual_rate
                except Exception:
                    pass
                if os.path.exists(cue_path):
                    try:
                        os.remove(cue_path)
                    except OSError:
                        pass
                return None, 0
        self._tts_seq += 1
        raw_path = f"/tmp/honeybot_tts_{os.getpid()}_{self._tts_seq}.raw"
        piper_cmd = ["nice", "-n", "10", "piper"] if shutil.which("nice") else ["piper"]
        try:
            with open(raw_path, "wb") as out_f:
                res = subprocess.run(
                    [*piper_cmd, "--model", str(model_path), "--output_raw"],
                    input=clean_text.encode("utf-8"),
                    stdout=out_f,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                    check=False,
                )
            if res.returncode == 0 and os.path.exists(raw_path) and os.path.getsize(raw_path) > 0:
                return raw_path, actual_rate
        except Exception:
            pass
        if os.path.exists(raw_path):
            try:
                os.remove(raw_path)
            except OSError:
                pass
        return None, 0

    def warm_turn_cues(self) -> None:
        """Pre-render both static Norma speaker-introduction cues during the 5s boot grace."""
        if os.environ.get("HONEYBOT_NO_AUDIO") == "1":
            return
        for cue_txt in (_polish_tts_text(MIKE_TURN_CUE_TEXT), _polish_tts_text(SHIPMUNK_TURN_CUE_TEXT)):
            self._synth_raw_with_voice(cue_txt, "norma")

    def prep_raw(self, text, voice_key: str = None):
        """Pre-synthesize card narration into a .raw PCM file before showing a card."""
        vk = voice_key or ("mike" if self.live_operator_mode.is_set() else "norma")
        raw_path, _ = self._synth_raw_with_voice(_polish_tts_text(text), vk)
        return raw_path

    def prep_specs_raw(self, specs: list):
        """Pre-synthesize a planned 1-or-2-utterance turn batch into .raw files, or return None on failure."""
        if not specs:
            return []
        batch = []
        for spec in specs:
            raw_path, actual_rate = self._synth_raw_with_voice(spec.get("text", ""), spec.get("voice", "norma"))
            if not raw_path:
                for prev_raw, _, _ in batch:
                    self._cleanup_item(("RAW", prev_raw))
                return None
            batch.append((raw_path, actual_rate, spec))
        return batch

    def _get_onset_event(self) -> threading.Event:
        ev = getattr(self, "_onset_event", None)
        if ev is None:
            ev = threading.Event()
            self._onset_event = ev
        return ev

    def wait_for_onset(self, timeout: float = 0.15, settle: float = 0.10) -> None:
        """Yield 100ms right after aplay spawns so logs.py repaints stage/tour frames before next piper synthesis."""
        if not self.is_alive() or self.stop_event.is_set() or os.environ.get("HONEYBOT_NO_AUDIO") == "1":
            return
        self._get_onset_event().wait(timeout=timeout)
        if settle > 0 and not self.stop_event.is_set():
            time.sleep(settle)

    def play_specs_raw(self, batch: list) -> None:
        """Enqueue pre-synthesized (raw_path, actual_rate, spec) items and yield briefly at PCM onset."""
        self._get_onset_event().clear()
        for raw_path, actual_rate, spec in (batch or []):
            if raw_path and os.path.exists(raw_path):
                self.queue.put(("RAW", str(raw_path), int(actual_rate), spec))
            elif spec.get("text"):
                self.queue.put(("SPEC", spec))
        self.wait_for_onset()

    def enqueue_specs(self, specs: list) -> None:
        """Enqueue planned utterance specs for live synthesis when pre-rendering is skipped."""
        for spec in (specs or []):
            if spec.get("text"):
                self.queue.put(("SPEC", spec))

    def play_raw(self, raw_path, fallback_text=""):
        """Enqueue a pre-synthesized CARD .raw file with Amiga Half-Brite (or Live Mike) stage metadata."""
        spec = self.plan_card_utterance(fallback_text)
        _, actual_rate = self.resolve_voice_target(spec["voice"])
        if raw_path and os.path.exists(raw_path):
            self.queue.put(("RAW", str(raw_path), int(actual_rate), spec))
        elif fallback_text:
            self.queue.put(("SPEC", spec))

    def say(self, text):
        """Add text to the speech queue."""
        self.queue.put(text)

    def patronus(self, payload):
        """Queue a visual cue so it fires in voice-order, not director-order."""
        self.queue.put(("PATRONUS", payload))

    def window(self, payload):
        """Queue a TUI report window overlay so it fires in voice-order on a daemon thread."""
        self.queue.put(("WINDOW", payload))

    def media(self, payload):
        """Queue an image or video popup overlay so it fires in voice-order on a daemon thread."""
        self.queue.put(("MEDIA", payload))

    def wait(self, seconds):
        """Queue a silent pause in voice-order so report overlays linger after speech completes."""
        self.queue.put(("WAIT", float(seconds)))

    def interrupt(self):
        """Preempt the voice: drop everything queued-but-unspoken and kill the
        audio playing RIGHT NOW, so an urgent line plays immediately instead of
        waiting behind the backlog (which is what caused the talk-over)."""
        self._interrupt_gen += 1
        try:
            while True:
                dropped_item = self.queue.get_nowait()
                self._cleanup_item(dropped_item)
                self.queue.task_done()
        except queue.Empty:
            pass
        acquired = self._proc_lock.acquire(timeout=1.0)
        try:
            for p in list(self._active_procs):
                try:
                    p.kill()
                except Exception:
                    pass
            self._active_procs = []
        finally:
            if acquired:
                self._proc_lock.release()

    def flush_queue(self):
        """Soft sibling of interrupt(): drop the queued-but-unspoken backlog
        but DO NOT kill the audio playing right now. The in-progress line
        finishes cleanly, then the (now-empty) queue takes the next thing to
        say. Used for station breaks, which should never clip a word; the hard
        interrupt() stays reserved for genuinely urgent cuts (deploy/breaking).

        RETURNS THE COUNT DROPPED, because that count is the only available
        measurement of a magic number governing content loss. dispatch_cue
        paces the director with `time.sleep(len(content) / 20)` -- an ESTIMATE
        of Piper's speech rate -- while the Narrator takes however long Piper
        actually takes. Two unsynchronized clocks. If 20 ch/s runs fast the
        director outruns the voice, the queue grows, and everything in it is
        DELETED here rather than deferred: article text the listener never
        hears, once per station break, silently. A nonzero count is that loss,
        in items. A persistent zero retires the question."""
        dropped = 0
        try:
            while True:
                dropped_item = self.queue.get_nowait()
                self._cleanup_item(dropped_item)
                self.queue.task_done()
                dropped += 1
        except queue.Empty:
            pass
        return dropped

    def run(self):
        while not self.stop_event.is_set():
            try:
                item = self.queue.get(timeout=1)
                if isinstance(item, tuple) and item and item[0] == "PATRONUS":
                    payload = item[1]
                    if isinstance(payload, dict):
                        conjure_patronus(payload.get("key", "white_rabbit"), duration=payload.get("duration", 3.5))
                    else:
                        conjure_patronus(str(payload))
                elif isinstance(item, tuple) and item and item[0] == "WINDOW":
                    win_script, win_dur, win_args = item[1]
                    win_ready = threading.Event()
                    threading.Thread(
                        target=conjure_window,
                        args=(win_script,),
                        kwargs={"duration": win_dur, "args": win_args, "ready_event": win_ready},
                        daemon=True,
                    ).start()
                    win_ready.wait(timeout=25.0)
                elif isinstance(item, tuple) and item and item[0] == "MEDIA":
                    is_cut = isinstance(item[1], dict) and bool(item[1].get("cut"))
                    threading.Thread(
                        target=conjure_media,
                        args=(item[1],),
                        kwargs={"_direct": True},
                        daemon=True,
                    ).start()
                    time.sleep(0.12 if is_cut else 0.5)
                elif isinstance(item, tuple) and item and item[0] == "WAIT":
                    try:
                        rem = max(0.0, float(item[1]))
                    except (TypeError, ValueError):
                        rem = 1.0
                    deadline = time.time() + rem
                    while time.time() < deadline and not self.stop_event.is_set() and not _shutting_down.is_set():
                        time.sleep(min(0.2, max(0.0, deadline - time.time())))
                elif isinstance(item, tuple) and item and item[0] == "SPEC":
                    self._speak_spec_now(item[1])
                elif isinstance(item, tuple) and item and item[0] == "RAW":
                    raw_rate = item[2] if len(item) >= 3 else self._speaker_rate
                    raw_meta = item[3] if len(item) >= 4 else ""
                    self._play_raw_now(item[1], sample_rate=raw_rate, meta=raw_meta)
                else:
                    self._speak_now(item)
                self.queue.task_done()
                time.sleep(0.02)
            except queue.Empty:
                continue

    def _speak_spec_now(self, spec: dict):
        """Synthesize one planned utterance spec (hitting 0ms turn-cue cache) and play with exact PCM-onset stage sync."""
        if not isinstance(spec, dict) or self.stop_event.is_set() or _shutting_down.is_set():
            return
        spoken_text = (spec.get("text") or "").strip()
        if not spoken_text:
            return
        gen = self._interrupt_gen
        raw_path, actual_rate = self._synth_raw_with_voice(spoken_text, spec.get("voice", "norma"))
        if not raw_path:
            return
        if self.stop_event.is_set() or _shutting_down.is_set() or gen != self._interrupt_gen:
            self._cleanup_item(("RAW", raw_path))
            return
        self._play_raw_now(raw_path, sample_rate=actual_rate, meta=spec)

    def _speak_now(self, text):
        """Plan and speak raw text across the 3-voice cast."""
        if self.stop_event.is_set():
            return
        for idx, spec in enumerate(self.plan_utterances(text)):
            if self.stop_event.is_set():
                return
            if idx > 0:
                time.sleep(0.08)
            self._speak_spec_now(spec)

    def _play_raw_now(self, raw_path, sample_rate=None, meta=""):
        """Play a pre-synthesized .raw file immediately via aplay and unlink when done."""
        if not raw_path or not os.path.exists(raw_path):
            return
        is_cached_cue = os.path.basename(str(raw_path)).startswith("honeybot_cue_")
        if self.stop_event.is_set():
            if not is_cached_cue:
                try:
                    os.remove(raw_path)
                except OSError:
                    pass
            return
        rate = int(sample_rate or self._speaker_rate or NORMA_TTS_SAMPLE_RATE)
        with self._play_lock:
            p_play = None
            try:
                with self._proc_lock:
                    if isinstance(meta, dict):
                        write_stage_state(
                            meta.get("speaker", "narrator"),
                            meta.get("left", "inactive"),
                            meta.get("right", "inactive"),
                            hud_focus=meta.get("hud_focus", ""),
                        )
                    else:
                        self.sync_stage_for_utterance(str(meta or ""), sample_rate=rate)
                    p_play = subprocess.Popen(
                        ["aplay", "-r", str(rate), "-f", "S16_LE", "-t", "raw", str(raw_path)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    self._active_procs = [p_play]
                self._get_onset_event().set()
                p_play.wait()
            except Exception:
                pass
            finally:
                with self._proc_lock:
                    if p_play and p_play.poll() is None:
                        try:
                            p_play.kill()
                        except Exception:
                            pass
                    self._active_procs = []
                if os.path.exists(raw_path) and not is_cached_cue:
                    try:
                        os.remove(raw_path)
                    except OSError:
                        pass

    def stop(self):
        self.stop_event.set()
        self.interrupt()

# Initialize Global Narrator
narrator = Narrator()

class Heartbeat(threading.Thread):
    """A background thread that queues the time every N seconds."""
    # CHANGED: Default interval to 90 seconds
    def __init__(self, interval=90):
        super().__init__()
        self.interval = interval
        self.stop_event = threading.Event()
        self.daemon = True

    def run(self):
        last_signal = time.monotonic()
        poll_sec = min(10.0, float(self.interval))
        while not self.stop_event.is_set():
            if self.stop_event.wait(poll_sec):
                break
            ensure_storytime_bgm_alive()
            _update_solo_viewer_wave()
            if (time.monotonic() - last_signal) >= self.interval:
                last_signal = time.monotonic()
                if not narrator.exclusive_mode.is_set():
                    now = datetime.datetime.now().strftime("%H:%M:%S")
                    narrator.say(f"Signal check. The time is {now}.")

    def stop(self):
        self.stop_event.set()


def wait_for_availability(url, timeout=60):
    """
    Checks for the PHYSICAL FILE existence first, then confirms via HTTP.
    This prevents the 404 race condition where Nginx serves before the file is flushed.
    """
    # Only check our own domain
    if "mikelev.in" not in url:
        return

    # Derive file path from URL
    # Example: https://mikelev.in/foo/ -> /home/mike/www/mikelev.in/_site/foo/index.html
    base_path = Path("/home/mike/www/mikelev.in/_site")
    slug = url.replace("https://mikelev.in/", "").strip("/")
    target_file = base_path / slug / "index.html"

    start_time = time.time()

    # PHASE 1: The Hard Wait (Give Jekyll a head start)
    # Jekyll takes time to even start writing.
    # If we check too fast, we might see the OLD file before it gets deleted/rebuilt.
    time.sleep(5)

    first_failure = True

    while (time.time() - start_time) < timeout:
        # Check 1: File System (The Source of Truth)
        if target_file.exists():
            # Check 2: HTTP (The Delivery Mechanism) - ensuring Nginx sees it too
            try:
                response = requests.head(url, timeout=2, verify=False)
                if response.status_code == 200:
                    if not first_failure:
                        narrator.say("Content generated. Rendering.")
                    return
            except:
                pass

        # Feedback
        if first_failure:
            narrator.say("New content detected. Waiting for static site generation.")
            first_failure = False

        time.sleep(5) # Reduced polling frequency

    narrator.say("Generation timed out. Proceeding with caution.")


_PATRONUS_ALIASES = {
    "tiktok": "mechanical_man",
    "tik_tok": "mechanical_man",
    "tik-tok": "mechanical_man",
    "oz": "mechanical_man",
    "airlock": "mechanical_man",
    "pachinko": "ai_pachinko",
    "rabbit": "white_rabbit",
    "bunny": "white_rabbit",
    "npvg": "white_rabbit",
    "911_optics": "optics_triptych",
    "triptych": "optics_triptych",
    "alice": "falling_alice",
    "falling_alice": "falling_alice",
    "tittle": "tittle_drop",
    "tittle_drop": "tittle_drop",
    "sunpug": "tittle_drop",
    "rickroll": "rickroll_teapot",
    "teapot": "rickroll_teapot",
    "418": "rickroll_teapot",
    "kilroy": "rickroll_teapot",
}


def resolve_patronus_key(name: str) -> str:
    """Normalize shorthand aliases (e.g. 'tiktok' -> 'mechanical_man', 'pachinko' -> 'ai_pachinko')."""
    raw = "".join(c for c in str(name or "").strip().lower() if c.isalnum() or c in {"_", "-"})
    return _PATRONUS_ALIASES.get(raw, raw or "white_rabbit")


REBOOT_ALICE_STAMP_PATH = "/tmp/honeybot_reboot_alice.ts"
REBOOT_ALICE_MIN_COVER_SEC = float(os.environ.get("HONEYBOT_REBOOT_COVER_SEC", "18.0"))

def _conjure_detached_alice(passes: int = 120, duration: float = 120.0) -> None:
    """Spawn detached opacity=0.0 #ffffff Falling Alice in its own POSIX session on :10.0."""
    site_root = Path(__file__).resolve().parents[1]
    if str(site_root) not in sys.path:
        sys.path.insert(0, str(site_root))
    import importlib
    import imports.ascii_displays as _aa_mod
    _aa_mod = importlib.reload(_aa_mod)
    os.environ.update(_hydrate_honeybot_x11_env())
    _aa_mod.conjure_falling_alice(
        passes=max(1, int(passes)),
        duration=max(1.0, float(duration)),
        display=os.environ.get("DISPLAY") or ":10.0",
        detach=True,
    )

def wait_for_reboot_cover_alice(min_cover_sec: float = REBOOT_ALICE_MIN_COVER_SEC, stamp_path: str = REBOOT_ALICE_STAMP_PATH) -> float:
    """Hold reboot-cover Alice on screen until min_cover_sec has elapsed since reboot start."""
    p = Path(stamp_path)
    if not p.is_file():
        return 0.0
    try:
        stamp_ts = float(p.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0.0
    if (time.time() - stamp_ts) > 300.0 or stamp_ts > (time.time() + 5.0):
        return 0.0
    waited = 0.0
    while not _shutting_down.is_set() and not has_pending_update():
        rem = float(min_cover_sec) - (time.time() - stamp_ts)
        if rem <= 0.0:
            break
        step = min(0.5, rem)
        time.sleep(step)
        waited += step
    return round(waited, 3)

def dismiss_reboot_cover_alice(stamp_path: str = REBOOT_ALICE_STAMP_PATH) -> None:
    """Clear reboot-cover stamp and dismiss any active Falling Alice overlay."""
    Path(stamp_path).unlink(missing_ok=True)
    subprocess.run(
        ["pkill", "-f", "[f]alling_alice_overlay"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )

def conjure_patronus(name, duration=3.5):
    """Launch the shared patronus renderer (or Falling Alice drop) from a sheet-music directive."""
    safe_name = resolve_patronus_key(name)
    duration = max(0.75, min(600.0, float(duration)))
    site_root = Path(__file__).resolve().parents[1]
    if safe_name == "falling_alice":
        _conjure_detached_alice(passes=max(3, int(duration // 1.4)), duration=max(5.5, duration))
        return
    python_code = (
        "import sys; "
        f"sys.path.insert(0, {str(site_root)!r}); "
        "from imports.ascii_displays import patronus; "
        f"patronus(sys.argv[1], duration={duration})"
    )
    env = _hydrate_honeybot_x11_env()

    try:
        subprocess.Popen(
            [sys.executable, "-c", python_code, safe_name],
            cwd=site_root,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(0.5)
    except Exception:
        pass


# --- The UPDATING Standby Sound (Non-copyright clock tick) ---
# Uses the CC0 assets/sounds/tick.wav shipped in the repo and synced via
# nixops.sh, replacing the retired copyright-flagged Jeopardy wav.
_TICK_CANDIDATES = (
    Path(__file__).resolve().parents[1] / "assets/sounds/tick.wav",
    Path(__file__).resolve().parents[3] / "assets/sounds/tick.wav",
)
MUSIC_FILE = next((p for p in _TICK_CANDIDATES if p.exists()), _TICK_CANDIDATES[0])
MUSIC_MARKER = "honeybot-updating-music"


def start_updating_music():
    """Loop tick.wav (4 ticks @ 1.00s spacing, 0.66s built-in seam) with a 0.34s sleep so every tick lands on an even 1.00s grid."""
    try:
        subprocess.run(["pkill", "-f", MUSIC_MARKER], check=False)
    except Exception:
        pass
    if not MUSIC_FILE.exists():
        return None
    try:
        return subprocess.Popen(
            ["sh", "-c", f'while :; do aplay -q -D default "{MUSIC_FILE}"; sleep 0.34; done # {MUSIC_MARKER}'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=os.setsid,
        )
    except Exception:
        return None


def stop_updating_music(proc):
    """Sharp cut: kill the whole process group (shell + in-flight aplay)."""
    if proc is None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        pass


PINBALL_SFX_SLOTS = {
    "plunger": "pinball_plunger.wav", "flipper": "pinball_flipper.wav",
    "bumper": "pinball_bumper.wav", "reel": "pinball_reel.wav", "jackpot": "pinball_jackpot.wav",
}


def resolve_pinball_sfx(slot: str, extra_dirs=()) -> Path | None:
    """Locate an optional CC0 pinball WAV in ~/.local/share/pipulate or assets/sounds/, else None."""
    fname = PINBALL_SFX_SLOTS.get(str(slot or "").strip().lower())
    if not fname:
        return None
    home_share = Path.home() / ".local" / "share" / "pipulate"
    for d in (*tuple(Path(x) for x in (extra_dirs or ())), home_share, home_share / "sounds",
              Path(__file__).resolve().parents[1] / "assets" / "sounds", Path(__file__).resolve().parents[3] / "assets" / "sounds"):
        cand = d / fname
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def play_pinball_sfx(slot: str, extra_dirs=()) -> bool:
    """Fire a non-blocking CC0 pinball foley WAV via aplay if installed on disk; silent no-op otherwise."""
    if _shutting_down.is_set() or os.environ.get("HONEYBOT_NO_AUDIO") == "1":
        return False
    wav_p = resolve_pinball_sfx(slot, extra_dirs=extra_dirs)
    if wav_p is None or not shutil.which("aplay"):
        return False
    cmd = ["timeout", "6", "aplay", "-q", "-D", "default", str(wav_p)] if shutil.which("timeout") else ["aplay", "-q", "-D", "default", str(wav_p)]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


# --- The Storytime Ambient Background Loop (dripulate.wav) ---
_BGM_CANDIDATES = (
    Path(__file__).resolve().parents[1] / "assets/sounds/dripulate.wav",
    Path(__file__).resolve().parents[3] / "assets/sounds/dripulate.wav",
    Path(__file__).resolve().parents[3] / "dripulate.wav",
)
BGM_FILE = next((p for p in _BGM_CANDIDATES if p.exists()), _BGM_CANDIDATES[0])
BGM_MARKER = "honeybot-storytime-bgm"
_bgm_proc = None
_bgm_desired = False


def _bgm_is_alive() -> bool:
    """True when a Storytime BGM shell/aplay loop is alive and not a zombie."""
    if _bgm_proc is not None and _bgm_proc.poll() is None:
        return True
    my_pid = os.getpid()
    for p in sorted(Path("/proc").glob("[0-9]*/cmdline")):
        try:
            pid = int(p.parent.name)
            if pid == my_pid:
                continue
            raw = p.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            if BGM_MARKER in raw or ("aplay" in raw and "dripulate.wav" in raw):
                stat_txt = (p.parent / "stat").read_text(encoding="utf-8", errors="ignore")
                if ") Z " not in stat_txt:
                    return True
        except Exception:
            continue
    return False


def stop_storytime_bgm(proc=None, clear_desired: bool = True):
    """Idempotently kill any running Storytime BGM loop (sparing live BGM across Falling Alice reboot cover)."""
    global _bgm_proc, _bgm_desired
    if clear_desired and proc is None and _is_reboot_alice_cover_active():
        return
    if clear_desired:
        _bgm_desired = False
    for target_p in (proc, _bgm_proc):
        if target_p is not None:
            try:
                os.killpg(os.getpgid(target_p.pid), signal.SIGKILL)
            except Exception:
                try:
                    target_p.kill()
                except Exception:
                    pass
    _bgm_proc = None
    if not _is_singleton_owner and proc is None:
        return
    my_pid = os.getpid()
    for p in sorted(Path("/proc").glob("[0-9]*/cmdline")):
        try:
            pid = int(p.parent.name)
            if pid == my_pid:
                continue
            raw = p.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            if BGM_MARKER in raw or ("aplay" in raw and "dripulate.wav" in raw):
                try:
                    os.killpg(os.getpgid(pid), signal.SIGKILL)
                except Exception:
                    pass
                try:
                    os.kill(pid, signal.SIGKILL)
                except Exception:
                    pass
        except Exception:
            continue


def start_storytime_bgm(force_restart: bool = False):
    """Record _bgm_desired=True, preserve any already-playing BGM loop seamlessly, else start ambient loop."""
    global _bgm_proc, _bgm_desired
    if not force_restart and _bgm_is_alive():
        _bgm_desired = True
        return _bgm_proc
    stop_storytime_bgm(clear_desired=False)
    _bgm_desired = True
    if os.environ.get("HONEYBOT_NO_AUDIO") == "1":
        return None
    bgm_path = next((p for p in _BGM_CANDIDATES if p.exists()), BGM_FILE)
    if not bgm_path.exists():
        return None
    aplay_prefix = ""
    if shutil.which("timeout"):
        try:
            import wave
            with wave.open(str(bgm_path), "rb") as wf:
                dur_s = wf.getnframes() / float(max(1, wf.getframerate()))
            if dur_s > 1.0:
                aplay_prefix = f"timeout {int(dur_s) + 15} "
        except Exception:
            pass
    try:
        _bgm_proc = subprocess.Popen(
            ["sh", "-c", f'while :; do {aplay_prefix}aplay -q -D default "{bgm_path}"; sleep 0.2; done # {BGM_MARKER}'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=os.setsid,
        )
        return _bgm_proc
    except Exception:
        _bgm_proc = None
        return None


def ensure_storytime_bgm_alive() -> bool:
    """Idempotent desired-state reconciler: keep dripulate.wav playing whenever _bgm_desired is True."""
    if (
        not _bgm_desired
        or _shutting_down.is_set()
        or os.environ.get("HONEYBOT_NO_AUDIO") == "1"
        or Path(WEEBO_STAGE_PAUSE_FILE).exists()
    ):
        return False
    if _bgm_is_alive():
        if _bgm_proc is not None and _bgm_proc.poll() is None:
            try:
                os.killpg(os.getpgid(_bgm_proc.pid), signal.SIGCONT)
            except Exception:
                pass
        return True
    return start_storytime_bgm() is not None

MEDIA_OVERLAY_MARKER = "honeybot_media_overlay"
WEEBO_STAGE_PAUSE_FILE = "/tmp/honeybot_weebo_active"
_media_overlay_seq = 0
_media_overlay_seq_lock = threading.Lock()


def _next_media_overlay_marker() -> str:
    """Mint a unique per-invocation X11 title/pause marker across daemon threads sharing os.getpid()."""
    global _media_overlay_seq
    with _media_overlay_seq_lock:
        _media_overlay_seq += 1
        return f"{MEDIA_OVERLAY_MARKER}_{os.getpid()}_{_media_overlay_seq}"


NO_MAX_TOGGLE_FILE = "/tmp/honeybot_no_max"
NO_MAX_BOOT_GRACE_SEC = 180.0
_show_boot_ts = time.time()
_in_no_max_zone = False
POST_WEEBO_BUFFER_SEC = 1.0
_CACHED_SCREEN_GEOM = None


def _read_honeybot_live_viewers(viewers_path: str = "/tmp/honeybot_viewers.json", max_age: float = VIEWERS_CACHE_MAX_AGE_SEC) -> int:
    """Return live concurrent viewer count synced by ytwatch, or 0 when stale/absent."""
    try:
        import json as _vjson
        p = Path(viewers_path)
        if not p.is_file():
            return 0
        d = _vjson.loads(p.read_text(encoding="utf-8", errors="ignore"))
        if not isinstance(d, dict) or not d.get("running"):
            return 0
        ts = float(d.get("updated_at") or 0.0)
        return 0 if (ts > 0 and (time.time() - ts) > max_age) else max(0, int(d.get("viewers") or 0))
    except Exception:
        return 0


SOLO_RELAY_MIN_DWELL_SEC = float(os.environ.get("HONEYBOT_SOLO_RELAY_DWELL_SEC", "1800.0"))
NOTES_RELAY_COOLDOWN_SEC = float(os.environ.get("HONEYBOT_NOTES_RELAY_COOLDOWN_SEC", "2400.0"))
_solo_wave_lock = threading.Lock()
_solo_wave_start_mono = 0.0
_solo_wave_max_viewers = 0
_solo_wave_base_archive_dl = None
_last_notes_relay_mono = 0.0


def _reset_solo_viewer_wave_for_test() -> None:
    """Reset in-memory solo-viewer wave and NOTES FROM THE WIRE relay watermarks."""
    global _solo_wave_start_mono, _solo_wave_max_viewers, _solo_wave_base_archive_dl, _last_notes_relay_mono
    with _solo_wave_lock:
        _solo_wave_start_mono = 0.0
        _solo_wave_max_viewers = 0
        _solo_wave_base_archive_dl = None
        _last_notes_relay_mono = 0.0


def _read_today_archive_dl_count(db_path: str = "") -> int | None:
    """Return today's non-local brain.zip/book.zip download count from honeybot.db, or None if unavailable."""
    import sqlite3 as _sq3
    cand = Path(db_path) if db_path else (Path(__file__).resolve().parents[1] / "honeybot.db")
    if not cand.is_file():
        cand = Path("/home/mike/www/mikelev.in/honeybot.db")
    if not cand.is_file():
        return None
    conn = None
    try:
        conn = _sq3.connect(f"file:{cand}?mode=ro", uri=True, timeout=0.5)
        row = conn.execute(
            "SELECT COALESCE(SUM(count), 0) FROM daily_metrics WHERE metric = 'archive_dl' AND day = ?",
            (datetime.date.today().isoformat(),),
        ).fetchone()
        return int((row or [0])[0] or 0)
    except Exception:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _update_solo_viewer_wave(
    cur_viewers: int | None = None,
    now_mono: float | None = None,
    today_dl: int | None = None,
) -> dict:
    """Track continuous >=2 viewer wave duration, peak ceiling, and wave-start archive_dl baseline."""
    global _solo_wave_start_mono, _solo_wave_max_viewers, _solo_wave_base_archive_dl, _last_notes_relay_mono
    v = _read_honeybot_live_viewers() if cur_viewers is None else max(0, int(cur_viewers))
    now_m = time.monotonic() if now_mono is None else float(now_mono)
    solo_target = int(REBOOT_MAX_SAFE_VIEWERS) + 1
    with _solo_wave_lock:
        if v <= int(REBOOT_MAX_SAFE_VIEWERS):
            _solo_wave_start_mono = 0.0
            _solo_wave_max_viewers = 0
            _solo_wave_base_archive_dl = None
            _last_notes_relay_mono = 0.0
            return {"viewers": v, "dwell_sec": 0.0, "max_viewers": 0, "steady_solo_30m": False, "dl_delta": 0, "dl_now": None}
        dl_now = _read_today_archive_dl_count() if today_dl is None else int(today_dl)
        if _solo_wave_start_mono <= 0.0:
            _solo_wave_start_mono = now_m
            _solo_wave_max_viewers = v
            _solo_wave_base_archive_dl = dl_now
        else:
            _solo_wave_max_viewers = max(_solo_wave_max_viewers, v)
            if _solo_wave_base_archive_dl is None and dl_now is not None:
                _solo_wave_base_archive_dl = dl_now
        dwell_s = max(0.0, now_m - _solo_wave_start_mono)
        dl_delta = max(0, int(dl_now) - int(_solo_wave_base_archive_dl)) if (dl_now is not None and _solo_wave_base_archive_dl is not None) else 0
        steady_solo = (v == solo_target and _solo_wave_max_viewers == solo_target and dwell_s >= SOLO_RELAY_MIN_DWELL_SEC)
        return {"viewers": v, "dwell_sec": round(dwell_s, 1), "max_viewers": _solo_wave_max_viewers, "steady_solo_30m": steady_solo, "dl_delta": dl_delta, "dl_now": dl_now}


def select_notes_from_the_wire_payload(
    cur_viewers: int | None = None,
    now_mono: float | None = None,
    today_dl: int | None = None,
) -> tuple[str, str, str, str]:
    """Return (card, ticker, beat, reason) for NOTES FROM THE WIRE, swapping to pass-it-on relay when earned."""
    global _last_notes_relay_mono, _solo_wave_base_archive_dl
    now_m = time.monotonic() if now_mono is None else float(now_mono)
    snap = _update_solo_viewer_wave(cur_viewers=cur_viewers, now_mono=now_m, today_dl=today_dl)
    def_card = getattr(_forest_mod, "NOTES_FROM_THE_WIRE_CARD", "NOTES FROM\nTHE WIRE")
    def_tk = getattr(_forest_mod, "NOTES_FROM_THE_WIRE_TICKER", "MIKELEV.IN/BRAIN.ZIP")
    def_beat = getattr(_forest_mod, "NOTES_FROM_THE_WIRE_BEAT", "")
    rel_beat = getattr(_forest_mod, "NOTES_FROM_THE_WIRE_RELAY_BEAT", "")
    has_dl, has_solo = int(snap.get("dl_delta") or 0) > 0, bool(snap.get("steady_solo_30m"))
    if not rel_beat or not (has_dl or has_solo):
        return (def_card, def_tk, def_beat, "default")
    with _solo_wave_lock:
        if _last_notes_relay_mono > 0.0 and (now_m - _last_notes_relay_mono) < NOTES_RELAY_COOLDOWN_SEC:
            return (def_card, def_tk, def_beat, "default")
        _last_notes_relay_mono = now_m
        if has_dl and snap.get("dl_now") is not None:
            _solo_wave_base_archive_dl = int(snap["dl_now"])
    rel_card = getattr(_forest_mod, "NOTES_FROM_THE_WIRE_RELAY_CARD", def_card)
    rel_tk = getattr(_forest_mod, "NOTES_FROM_THE_WIRE_RELAY_TICKER", def_tk)
    return (rel_card, rel_tk, rel_beat, "archive_dl" if has_dl else "steady_solo_30m")


def _is_max_popup_suppressed(media_spec, trigger_mode: str = "auto") -> bool:
    """Guard automatic/inline Max Headroom popups (viewers>=2, 180s daemon boot grace, No-Max Zone); honor chat & force."""
    raw = str(media_spec.get("path") or media_spec.get("url") or media_spec.get("key") or "") if isinstance(media_spec, dict) else str(media_spec or "")
    low = Path(raw.split(":", 1)[0]).name.lower() if raw else ""
    if "max" not in low and "headroom" not in low:
        return False
    mode = (trigger_mode or "auto").strip().lower()
    if mode == "force":
        return False
    if Path(NO_MAX_TOGGLE_FILE).exists() or Path(OPTICS_SLOT_PATH).exists():
        return True
    if mode == "chat":
        return False
    if _read_honeybot_live_viewers() < 2:
        return True
    if _is_singleton_owner:
        if _in_no_max_zone or (time.time() - _show_boot_ts) < NO_MAX_BOOT_GRACE_SEC:
            return True
        if narrator._stage_dialogue_role in ("prologue", "narrator") and narrator.exclusive_mode.is_set():
            return True
    else:
        try:
            import json as _sjson
            lp = Path(STREAM_LOCK_PATH).read_text(encoding="utf-8", errors="ignore").strip() if os.path.isfile(STREAM_LOCK_PATH) else ""
            if lp.isdigit() and Path(f"/proc/{lp}").exists() and (time.time() - os.stat(f"/proc/{lp}").st_mtime) < NO_MAX_BOOT_GRACE_SEC:
                return True
            st_p = Path(STAGE_STATE_PATH)
            if st_p.is_file() and (_sjson.loads(st_p.read_text(encoding="utf-8", errors="ignore")).get("hud_focus") or "").strip():
                return True
        except Exception:
            pass
    return False


def _find_x11_lib(lib_name):
    """Locate libX11.so.6 or libXext.so.6 via ldd on wmctrl/xdotool/mpv (NixOS store-safe)."""
    for bin_name in ("wmctrl", "xdotool", "feh", "mpv"):
        bin_path = shutil.which(bin_name)
        if not bin_path:
            continue
        try:
            res = subprocess.run(
                ["ldd", bin_path],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            for line in (res.stdout or "").splitlines():
                if lib_name in line and "=>" in line:
                    rhs = line.split("=>", 1)[1].strip().split()[0]
                    if os.path.isfile(rhs):
                        return rhs
        except Exception:
            pass
    return lib_name


def _build_1bit_alpha_mask_stdlib(img_path, win_w, win_h, threshold=24):
    """Build an X11 XBM 1-bit LSB-first alpha mask using PIL if present or pure stdlib (zlib + struct)."""
    if not img_path or not os.path.isfile(img_path):
        return None
    try:
        from PIL import Image
        with Image.open(img_path) as im:
            rgba = im.convert("RGBA")
            if rgba.size != (win_w, win_h):
                rgba = rgba.resize((win_w, win_h), Image.Resampling.LANCZOS)
            alpha_bytes = rgba.split()[3].tobytes()
        row_bytes = (win_w + 7) // 8
        mask_buf = bytearray(row_bytes * win_h)
        for y in range(win_h):
            row_off = y * win_w
            out_off = y * row_bytes
            for x in range(win_w):
                if alpha_bytes[row_off + x] > threshold:
                    mask_buf[out_off + (x >> 3)] |= 1 << (x & 7)
        return bytes(mask_buf)
    except Exception:
        pass
    try:
        import struct
        import zlib
        with open(img_path, "rb") as f:
            data = f.read()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        pos = 8
        src_w = src_h = bit_depth = color_type = interlace = 0
        trns = b""
        idat_parts = []
        while pos + 8 <= len(data):
            length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
            chunk = data[pos + 8:pos + 8 + length]
            pos += 12 + length
            if ctype == b"IHDR" and len(chunk) >= 13:
                src_w, src_h, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", chunk[:13])
            elif ctype == b"tRNS":
                trns = chunk
            elif ctype == b"IDAT":
                idat_parts.append(chunk)
            elif ctype == b"IEND":
                break
        if bit_depth != 8 or interlace != 0 or color_type not in (6, 4, 3) or src_w <= 0 or src_h <= 0:
            return None
        bpp = 4 if color_type == 6 else (2 if color_type == 4 else 1)
        stride = src_w * bpp
        raw = zlib.decompress(b"".join(idat_parts))
        if len(raw) < src_h * (1 + stride):
            return None
        alpha_grid = bytearray(src_w * src_h)
        prev = bytearray(stride)
        cur = bytearray(stride)
        in_off = 0
        for y in range(src_h):
            flt = raw[in_off]
            in_off += 1
            line = raw[in_off:in_off + stride]
            in_off += stride
            if flt == 0:
                cur[:] = line
            elif flt == 1:
                for i in range(stride):
                    left = cur[i - bpp] if i >= bpp else 0
                    cur[i] = (line[i] + left) & 0xFF
            elif flt == 2:
                for i in range(stride):
                    cur[i] = (line[i] + prev[i]) & 0xFF
            elif flt == 3:
                for i in range(stride):
                    left = cur[i - bpp] if i >= bpp else 0
                    cur[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
            elif flt == 4:
                for i in range(stride):
                    a = cur[i - bpp] if i >= bpp else 0
                    b = prev[i]
                    c = prev[i - bpp] if i >= bpp else 0
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                    cur[i] = (line[i] + pr) & 0xFF
            else:
                return None
            row_base = y * src_w
            if color_type == 6:
                alpha_grid[row_base:row_base + src_w] = cur[3::4]
            elif color_type == 4:
                alpha_grid[row_base:row_base + src_w] = cur[1::2]
            else:
                for x in range(src_w):
                    idx = cur[x]
                    alpha_grid[row_base + x] = trns[idx] if idx < len(trns) else 255
            prev[:] = cur
        row_bytes = (win_w + 7) // 8
        mask_buf = bytearray(row_bytes * win_h)
        for y in range(win_h):
            sy = (y * src_h) // win_h
            s_row = sy * src_w
            out_off = y * row_bytes
            for x in range(win_w):
                sx = (x * src_w) // win_w
                if alpha_grid[s_row + sx] > threshold:
                    mask_buf[out_off + (x >> 3)] |= 1 << (x & 7)
        return bytes(mask_buf)
    except Exception:
        return None


def _hydrate_honeybot_x11_env(env=None):
    """Ensure DISPLAY=:10.0, NixOS PATH, and XAUTHORITY/XDG_RUNTIME_DIR from live :10.0 session."""
    q_env = (env.copy() if env is not None else os.environ.copy())
    py_bin = str(Path(sys.executable).resolve().parent)
    extra_bins = f"{py_bin}:/etc/profiles/per-user/mike/bin:/home/mike/.nix-profile/bin:/run/current-system/sw/bin:/usr/bin:/bin"
    cur_path = q_env.get("PATH") or ""
    q_env["PATH"] = f"{extra_bins}:{cur_path}" if cur_path else extra_bins
    my_pid = str(os.getpid())
    want_keys = (
        "DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
        "PULSE_SERVER", "PIPEWIRE_RUNTIME_DIR", "HOME", "USER",
    )
    for p in sorted(Path("/proc").glob("[0-9]*/cmdline")):
        pid_str = p.parent.name
        if pid_str == my_pid:
            continue
        try:
            raw_cmd = p.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            if not any(tok in raw_cmd for tok in ("stream.py", "logs.py", "obs", "xfce4-session")):
                continue
            if "--conjure-media" in raw_cmd:
                continue
            raw_env = (p.parent / "environ").read_bytes().split(b"\x00")
            proc_env = {}
            for item in raw_env:
                if b"=" in item:
                    k, v = item.split(b"=", 1)
                    ks = k.decode("utf-8", errors="ignore")
                    if ks in want_keys:
                        proc_env[ks] = v.decode("utf-8", errors="ignore")
            if proc_env.get("DISPLAY") == ":10.0" or "stream.py" in raw_cmd:
                for k, v in proc_env.items():
                    if v and (k in ("XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") or not q_env.get(k)):
                        q_env[k] = v
                break
        except Exception:
            continue
    q_env["DISPLAY"] = ":10.0"
    q_env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    xauth = Path.home() / ".Xauthority"
    if not q_env.get("XAUTHORITY") and xauth.is_file():
        q_env["XAUTHORITY"] = str(xauth)
    return q_env


def _get_honeybot_screen_dimensions(env):
    """Query XFCE / X11 desktop size (screen_w, screen_h, origin_x, origin_y) on Honeybot :10.0."""
    global _CACHED_SCREEN_GEOM
    if _CACHED_SCREEN_GEOM is not None:
        return _CACHED_SCREEN_GEOM
    import re
    q_env = _hydrate_honeybot_x11_env(env)
    if shutil.which("xrandr"):
        try:
            res = subprocess.run(
                ["xrandr", "--current"],
                env=q_env,
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            out = res.stdout or ""
            m_prim = re.search(r"\bconnected\s+primary\s+(\d+)x(\d+)\+(\d+)\+(\d+)\b", out)
            if not m_prim:
                m_prim = re.search(r"\bconnected\s+(\d+)x(\d+)\+(\d+)\+(\d+)\b", out)
            if m_prim:
                w, h, ox, oy = (int(m_prim.group(i)) for i in range(1, 5))
                if w > 0 and h > 0:
                    return w, h, ox, oy
        except Exception:
            pass
    if shutil.which("wmctrl"):
        try:
            res = subprocess.run(
                ["wmctrl", "-d"],
                env=q_env,
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            for line in (res.stdout or "").splitlines():
                if "*" in line:
                    m_dg = re.search(r"DG:\s*(\d+)x(\d+)", line)
                    if m_dg:
                        w, h = int(m_dg.group(1)), int(m_dg.group(2))
                        if w > 0 and h > 0:
                            return w, h, 0, 0
        except Exception:
            pass
    if shutil.which("xdotool"):
        try:
            res = subprocess.run(
                ["xdotool", "getdisplaygeometry"],
                env=q_env,
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            parts = (res.stdout or "").strip().split()
            if len(parts) >= 2:
                w, h = int(parts[0]), int(parts[1])
                if w > 0 and h > 0:
                    return w, h, 0, 0
        except Exception:
            pass
    try:
        import ctypes
        libX11 = ctypes.CDLL(_find_x11_lib("libX11.so.6"))
        libX11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        libX11.XOpenDisplay.restype = ctypes.c_void_p
        libX11.XDefaultScreen.argtypes = [ctypes.c_void_p]
        libX11.XDefaultScreen.restype = ctypes.c_int
        libX11.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
        libX11.XDisplayWidth.restype = ctypes.c_int
        libX11.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        libX11.XDisplayHeight.restype = ctypes.c_int
        libX11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        dpy = libX11.XOpenDisplay(q_env["DISPLAY"].encode("utf-8"))
        if dpy:
            try:
                scr = libX11.XDefaultScreen(dpy)
                w = int(libX11.XDisplayWidth(dpy, scr))
                h = int(libX11.XDisplayHeight(dpy, scr))
                if w > 0 and h > 0:
                    return w, h, 0, 0
            finally:
                libX11.XCloseDisplay(dpy)
    except Exception:
        pass
    return 1920, 1080, 0, 0


def _apply_x11_shape_mask_honeybot(win_id, mask_bytes, win_w, win_h, env):
    """Apply a 1-bit cookie-cutter XShapeCombineMask to an X11 window ID on Honeybot."""
    if not win_id or not mask_bytes:
        return False
    try:
        import ctypes
        libX11 = ctypes.CDLL(_find_x11_lib("libX11.so.6"))
        libXext = ctypes.CDLL(_find_x11_lib("libXext.so.6"))
        libX11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        libX11.XOpenDisplay.restype = ctypes.c_void_p
        libX11.XCreateBitmapFromData.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_char_p, ctypes.c_uint, ctypes.c_uint
        ]
        libX11.XCreateBitmapFromData.restype = ctypes.c_ulong
        libX11.XFreePixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        libX11.XFlush.argtypes = [ctypes.c_void_p]
        libX11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        libXext.XShapeCombineMask.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong, ctypes.c_int
        ]
        dpy = libX11.XOpenDisplay((env.get("DISPLAY") or ":10.0").encode("utf-8"))
        if not dpy:
            return False
        try:
            wid = int(str(win_id).strip(), 0)
            bmap = libX11.XCreateBitmapFromData(dpy, wid, mask_bytes, int(win_w), int(win_h))
            if not bmap:
                return False
            libXext.XShapeCombineMask(dpy, wid, 0, 0, 0, bmap, 0)
            libXext.XShapeCombineMask(dpy, wid, 2, 0, 0, bmap, 0)
            libX11.XFreePixmap(dpy, bmap)
            libX11.XFlush(dpy)
            return True
        finally:
            libX11.XCloseDisplay(dpy)
    except Exception:
        return False


def _enforce_overlay_z_order(wid, pos_x, pos_y, win_w, win_h, env, marker=MEDIA_OVERLAY_MARKER):
    """Force the overlay window to the top of xfwm4's X11 stacking order at (pos_x, pos_y)."""
    try:
        subprocess.run(
            ["wmctrl", "-r", "Mozilla Firefox", "-b", "remove,fullscreen,above"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:
        pass
    try:
        import ctypes
        libX11 = ctypes.CDLL(_find_x11_lib("libX11.so.6"))
        libX11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        libX11.XOpenDisplay.restype = ctypes.c_void_p
        libX11.XMoveResizeWindow.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint
        ]
        libX11.XRaiseWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        libX11.XFlush.argtypes = [ctypes.c_void_p]
        libX11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        dpy = libX11.XOpenDisplay((env.get("DISPLAY") or ":10.0").encode("utf-8"))
        if dpy:
            try:
                w_int = int(str(wid).strip(), 0)
                if pos_x is not None and pos_y is not None:
                    libX11.XMoveResizeWindow(dpy, w_int, int(pos_x), int(pos_y), int(win_w), int(win_h))
                libX11.XRaiseWindow(dpy, w_int)
                libX11.XFlush(dpy)
            finally:
                libX11.XCloseDisplay(dpy)
    except Exception:
        pass
    target_flag = ["-i", "-r", str(wid)] if wid else ["-r", marker]
    subprocess.run(["wmctrl", *target_flag, "-b", "remove,below,hidden,shaded"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if pos_x is not None and pos_y is not None:
        subprocess.run(["wmctrl", *target_flag, "-e", f"0,{pos_x},{pos_y},{win_w},{win_h}"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    subprocess.run(["wmctrl", *target_flag, "-b", "add,above,sticky"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if wid:
        subprocess.run(["wmctrl", "-i", "-a", str(wid)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if shutil.which("xdotool"):
            xdo_cmd = ["xdotool"]
            if pos_x is not None and pos_y is not None:
                xdo_cmd.extend(["windowmove", str(wid), str(pos_x), str(pos_y)])
            xdo_cmd.extend(["windowraise", str(wid), "windowactivate", str(wid)])
            subprocess.run(xdo_cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def _reap_other_media_overlays(keep_pids: set[int]) -> None:
    """Terminate prior honeybot_media_overlay windows AFTER a new make-before-break overlay maps on top."""
    for p in sorted(Path("/proc").glob("[0-9]*/cmdline")):
        try:
            pid = int(p.parent.name)
            if pid in keep_pids:
                continue
            raw = p.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            if MEDIA_OVERLAY_MARKER in raw or "--conjure-media" in raw:
                os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def _shape_honeybot_overlay_window(mask_bytes, win_w, win_h, env, pos_x=None, pos_y=None, marker=MEDIA_OVERLAY_MARKER):
    """Find the mapped honeybot_media_overlay window ID via xdotool, apply XShape mask, and raise to top."""
    if not shutil.which("xdotool"):
        return ""
    for attempt in range(45):
        try:
            search_cmd = ["xdotool", "search", "--onlyvisible", "--name", f"^{marker}$"]
            if attempt >= 15:
                search_cmd = ["xdotool", "search", "--name", f"^{marker}$"]
            res = subprocess.run(
                search_cmd,
                env=env,
                capture_output=True,
                text=True,
                timeout=0.8,
                check=False,
            )
            lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
            if lines:
                wid = lines[-1]
                if mask_bytes:
                    _apply_x11_shape_mask_honeybot(wid, mask_bytes, win_w, win_h, env)
                _enforce_overlay_z_order(wid, pos_x, pos_y, win_w, win_h, env, marker=marker)
                return wid
        except Exception:
            pass
        time.sleep(0.025)
    return ""


def _probe_mp4_mov_atoms_stdlib(path):
    """Parse (width, height, duration_sec) from QuickTime .mov / ISO .mp4 moov/mvhd/tkhd atoms using pure stdlib."""
    import struct
    if not path or not os.path.isfile(path):
        return 0, 0, 0.0
    w = h = 0
    dur_sec = 0.0

    def _walk_moov(buf):
        nonlocal w, h, dur_sec
        pos = 0
        n = len(buf)
        while pos + 8 <= n:
            sz, btype = struct.unpack(">I4s", buf[pos:pos + 8])
            hdr = 8
            if sz == 1 and pos + 16 <= n:
                sz = struct.unpack(">Q", buf[pos + 8:pos + 16])[0]
                hdr = 16
            elif sz == 0:
                sz = n - pos
            if sz < hdr or pos + sz > n:
                break
            body = buf[pos + hdr:pos + sz]
            if btype in (b"moov", b"trak", b"mdia", b"minf", b"dinf", b"stbl", b"edts"):
                _walk_moov(body)
            elif btype == b"mvhd" and len(body) >= 20:
                ver = body[0]
                if ver == 0 and len(body) >= 20:
                    ts, d = struct.unpack_from(">II", body, 12)
                    if ts > 0:
                        dur_sec = float(d) / float(ts)
                elif ver == 1 and len(body) >= 32:
                    ts, d = struct.unpack_from(">IQ", body, 20)
                    if ts > 0:
                        dur_sec = float(d) / float(ts)
            elif btype == b"tkhd" and len(body) >= 84:
                ver = body[0]
                off = 88 if (ver == 1 and len(body) >= 96) else 76
                rw, rh = struct.unpack_from(">II", body, off)
                tw, th = rw >> 16, rh >> 16
                if tw > 0 and th > 0 and (tw * th) > (w * h):
                    w, h = int(tw), int(th)
            pos += sz

    try:
        fsize = os.path.getsize(path)
        with open(path, "rb") as f:
            pos = 0
            while pos + 8 <= fsize:
                f.seek(pos)
                head = f.read(16)
                if len(head) < 8:
                    break
                sz, btype = struct.unpack_from(">I4s", head, 0)
                hdr = 8
                if sz == 1 and len(head) >= 16:
                    sz = struct.unpack_from(">Q", head, 8)[0]
                    hdr = 16
                elif sz == 0:
                    sz = fsize - pos
                if sz < hdr or pos + sz > fsize:
                    break
                if btype == b"moov" and (sz - hdr) <= 32 * 1024 * 1024:
                    f.seek(pos + hdr)
                    _walk_moov(f.read(sz - hdr))
                    break
                pos += sz
    except Exception:
        pass
    return w, h, round(dur_sec, 4)


def _probe_video_metadata_honeybot(path):
    """Return (width, height, duration_sec) for a video/media file via ffprobe or stdlib moov atom fallback."""
    if not path or not os.path.isfile(path):
        return 0, 0, 0.0
    if not shutil.which("ffprobe"):
        return _probe_mp4_mov_atoms_stdlib(path)
    try:
        import json as _json
        res = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration",
                "-of", "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        data = _json.loads(res.stdout or "{}")
        streams = data.get("streams") or []
        w = int(streams[0].get("width") or 0) if streams else 0
        h = int(streams[0].get("height") or 0) if streams else 0
        dur = float((data.get("format") or {}).get("duration") or 0.0)
        if w > 0 and h > 0:
            return w, h, dur
    except Exception:
        pass
    return _probe_mp4_mov_atoms_stdlib(path)


def _read_image_dimensions(path):
    """Read (width, height) from PNG/GIF/JPEG header bytes or ffprobe fallback for video."""
    import struct
    try:
        with open(path, "rb") as f:
            head = f.read(32)
            if len(head) >= 24 and head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR":
                w, h = struct.unpack(">II", head[16:24])
                if w > 0 and h > 0:
                    return int(w), int(h)
            if len(head) >= 10 and head[:6] in (b"GIF87a", b"GIF89a"):
                w, h = struct.unpack("<HH", head[6:10])
                if w > 0 and h > 0:
                    return int(w), int(h)
            if head.startswith(b"\xff\xd8"):
                f.seek(2)
                while True:
                    marker = f.read(2)
                    if len(marker) < 2 or marker[0] != 0xFF:
                        break
                    while marker[1] == 0xFF:
                        b = f.read(1)
                        if not b:
                            break
                        marker = bytes([0xFF, b[0]])
                    mtype = marker[1]
                    if mtype in (0xD8, 0xD9):
                        continue
                    len_bytes = f.read(2)
                    if len(len_bytes) < 2:
                        break
                    seg_len = struct.unpack(">H", len_bytes)[0]
                    if mtype in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                        sof = f.read(5)
                        if len(sof) == 5:
                            h, w = struct.unpack(">HH", sof[1:5])
                            if w > 0 and h > 0:
                                return int(w), int(h)
                        break
                    f.seek(max(0, seg_len - 2), 1)
    except Exception:
        pass
    vw, vh, _ = _probe_video_metadata_honeybot(path)
    if vw > 0 and vh > 0:
        return vw, vh
    return 1440, 810


def _resolve_honeybot_media_target(raw_target):
    """Resolve a local path, shorthand key, site-relative '/assets/...' path, or URL on Honeybot."""
    s = str(raw_target or "").strip()
    if not s:
        return ""
    if s.startswith(("http://", "https://", "file://")):
        return s
    site_root = Path(__file__).resolve().parents[1]
    candidates = [
        Path(s).expanduser(),
        site_root / "_site" / s.lstrip("/"),
        site_root / s.lstrip("/"),
        Path("/home/mike/www/mikelev.in/_site") / s.lstrip("/"),
        Path("/home/mike/www/mikelev.in") / s.lstrip("/"),
        Path.home() / "repos" / "trimnoir" / "_site" / s.lstrip("/"),
        Path.home() / "repos" / "trimnoir" / s.lstrip("/"),
    ]
    for c in candidates:
        if c.is_file():
            return str(c.resolve())
    needle = Path(s.lower()).stem
    if needle in ("seal", "wax", "ambigram", "seal-ambigram", "ambigram-209", "default"):
        for seal_cand in (
            Path("/home/mike/www/mikelev.in/assets/weebo/seal-ambigram.png"),
            site_root / "assets" / "weebo" / "seal-ambigram.png",
            site_root / "assets" / "images" / "seal-ambigram.png",
            Path("/home/mike/www/mikelev.in/assets/weebo/ambigram-209.png"),
            site_root / "assets" / "weebo" / "ambigram-209.png",
            site_root / "assets" / "images" / "ambigram-209.png",
        ):
            if seal_cand.is_file():
                return str(seal_cand.resolve())
    search_dirs = [
        Path("/home/mike/www/mikelev.in/assets/weebo"),
        site_root / "assets" / "weebo",
        Path("/tmp/honeybot_media"),
    ]
    for d in search_dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if p.is_file() and (p.stem.lower() == needle or p.stem.lower().startswith(needle)):
                return str(p.resolve())
    return s


def _pause_honeybot_stage_for_weebo(pause_audio=True, owner_token: str = ""):
    """Freeze logs.py via sentinel file (avoiding Textual SIGCONT screen-wipe) and SIGSTOP audio while Weebo holds the stage."""
    paused = []
    try:
        Path(WEEBO_STAGE_PAUSE_FILE).write_text(str(owner_token or os.getpid()), encoding="utf-8")
    except Exception:
        pass
    my_pid = os.getpid()
    parent_pid = os.getppid()
    lock_pid = 0
    try:
        if os.path.isfile(STREAM_LOCK_PATH):
            raw_lp = Path(STREAM_LOCK_PATH).read_text(encoding="utf-8").strip()
            if raw_lp.isdigit():
                lock_pid = int(raw_lp)
    except Exception:
        lock_pid = 0
    if pause_audio and lock_pid and lock_pid not in (my_pid, parent_pid):
        try:
            os.kill(lock_pid, signal.SIGSTOP)
            paused.append(lock_pid)
        except Exception:
            pass
    if pause_audio:
        for p in sorted(Path("/proc").glob("[0-9]*/cmdline")):
            try:
                pid = int(p.parent.name)
                if pid in (my_pid, parent_pid) or pid in paused:
                    continue
                raw = p.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
                if "--conjure-media" in raw:
                    continue
                if (
                    ("aplay" in raw and ("-t raw" in raw or "honeybot_tts" in raw or "tick.wav" in raw or "dripulate.wav" in raw))
                    or ("piper" in raw and "output_raw" in raw)
                ):
                    os.kill(pid, signal.SIGSTOP)
                    paused.append(pid)
            except Exception:
                continue
    for pat in ("conjure_window_overlay", "patronus_visual_shield", "[f]alling_alice_overlay"):
        subprocess.run(["pkill", "-f", pat], check=False)
    return paused


def _resume_honeybot_stage_after_weebo(paused_pids):
    """Clear logs.py pause sentinel and send SIGCONT to any paused TTS/director processes."""
    try:
        Path(WEEBO_STAGE_PAUSE_FILE).unlink(missing_ok=True)
    except Exception:
        pass
    resumed = set()
    for pid in (paused_pids or []):
        try:
            os.kill(int(pid), signal.SIGCONT)
            resumed.add(int(pid))
        except Exception:
            pass
    try:
        if os.path.isfile(STREAM_LOCK_PATH):
            raw_lp = Path(STREAM_LOCK_PATH).read_text(encoding="utf-8").strip()
            if raw_lp.isdigit() and int(raw_lp) not in resumed:
                os.kill(int(raw_lp), signal.SIGCONT)
    except Exception:
        pass
    for p in sorted(Path("/proc").glob("[0-9]*/cmdline")):
        try:
            pid = int(p.parent.name)
            if pid in resumed:
                continue
            raw = p.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            if (
                ("aplay" in raw and ("-t raw" in raw or "honeybot_tts" in raw or "dripulate.wav" in raw))
                or ("piper" in raw and "output_raw" in raw)
            ):
                os.kill(pid, signal.SIGCONT)
        except Exception:
            continue


def _is_nonblocking_media_overlay(media_spec) -> bool:
    """True for silent visual Weebo overlays (images, GIFs, muted clips, or overlay=True) that float over speech."""
    if isinstance(media_spec, dict):
        if media_spec.get("blocking") is True:
            return False
        if media_spec.get("overlay") is True or media_spec.get("mute") is True:
            return True
        raw_s = str(media_spec.get("path") or media_spec.get("url") or media_spec.get("key") or "").strip()
    else:
        raw_s = str(media_spec or "").strip()
        if ":" in raw_s and not raw_s.startswith(("http://", "https://", "file://")):
            head, tail = raw_s.rsplit(":", 1)
            try:
                float(tail.strip())
                raw_s = head.strip()
            except ValueError:
                pass
    resolved = _resolve_honeybot_media_target(raw_s) if raw_s else ""
    ext = os.path.splitext((resolved or raw_s).split("?", 1)[0])[1].lower()
    return ext not in (".mp4", ".webm", ".mkv", ".mov")


def conjure_media(media_spec, duration=None, mute=False, _direct=False, trigger_mode="auto"):
    """Pop up an image or video over the Honeybot :10.0 stream using mpv, feh, or Firefox fallback."""
    if _is_max_popup_suppressed(media_spec, trigger_mode=trigger_mode):
        print(f"WEEBO_SUPPRESSED: max_guard ({trigger_mode})", flush=True)
        return
    explicit_dur = float(duration) if (duration is not None and float(duration) > 0) else None
    if isinstance(media_spec, dict):
        raw_target = str(media_spec.get("path") or media_spec.get("url") or media_spec.get("key") or "").strip()
        if media_spec.get("duration") is not None and float(media_spec["duration"]) > 0:
            explicit_dur = float(media_spec["duration"])
        mute = bool(media_spec.get("mute", mute))
    else:
        raw_str = str(media_spec or "").strip()
        if ":" in raw_str and not raw_str.startswith(("http://", "https://", "file://")):
            head, tail = raw_str.rsplit(":", 1)
            try:
                parsed_d = float(tail.strip())
                if parsed_d > 0:
                    explicit_dur = parsed_d
                raw_target = head.strip()
            except ValueError:
                raw_target = raw_str
        else:
            raw_target = raw_str
    env = _hydrate_honeybot_x11_env()
    os.environ["PATH"] = env["PATH"]
    target = _resolve_honeybot_media_target(raw_target)
    if not target:
        return
    if not target.startswith(("http://", "https://", "file://")) and not os.path.isfile(target):
        return
    ext = os.path.splitext(target.split("?", 1)[0])[1].lower()
    is_video = ext in (".mp4", ".webm", ".mkv", ".mov", ".gif")
    should_pause_audio = not (not is_video or ext == ".gif")
    play_to_eof = bool(is_video and ext != ".gif" and explicit_dur is None)
    if is_video and ext != ".gif":
        _, _, vdur = _probe_video_metadata_honeybot(target) if os.path.isfile(target) else (0, 0, 0.0)
        duration = (max(1.0, min(600.0, vdur)) if vdur > 0 else 45.0) if play_to_eof else max(1.0, min(600.0, float(explicit_dur)))
    else:
        duration = max(1.0, min(600.0, float(explicit_dur if explicit_dur is not None else 8.0)))
    if not _direct:
        try:
            self_path = Path(__file__).resolve()
            if self_path.is_file() and "--conjure-media" in self_path.read_text(encoding="utf-8", errors="ignore"):
                dur_cli = "0" if play_to_eof else f"{duration:.2f}"
                mode_cli = "--force-max" if trigger_mode == "force" else ("--chat-max" if trigger_mode == "chat" else "--auto-max")
                sub_cmd = [sys.executable, str(self_path), "--conjure-media", str(target), dur_cli, mode_cli]
                if mute:
                    sub_cmd.append("--mute")
                subprocess.run(sub_cmd, timeout=duration + 8.0, check=False)
                return
        except Exception:
            pass
    scr_w, scr_h, scr_ox, scr_oy = _get_honeybot_screen_dimensions(env)
    eff_max_w = min(1360, max(256, int(scr_w * 0.85)))
    eff_max_h = min(816, max(256, int(scr_h * 0.85)))
    img_w, img_h = _read_image_dimensions(target) if os.path.isfile(target) else (int(scr_w * 0.75), int(scr_h * 0.75))
    scale = min(1.0, eff_max_w / max(1, img_w), eff_max_h / max(1, img_h))
    win_w = max(16, int(round(img_w * scale)))
    win_h = max(16, int(round(img_h * scale)))
    if is_video:
        win_w = max(16, win_w - (win_w % 2))
        win_h = max(16, win_h - (win_h % 2))
    pos_x = max(0, (scr_ox + (scr_w // 2)) - (win_w // 2))
    pos_y = max(0, (scr_oy + (scr_h // 2)) - (win_h // 2))
    err_path = Path("/tmp/honeybot_weebo.err")
    try:
        err_f = open(err_path, "w", encoding="utf-8")
    except OSError:
        err_f = None
    err_dest = err_f if err_f is not None else subprocess.DEVNULL
    wid = ""

    proc = None
    tmp_profile = None
    paused_pids = []
    win_marker = _next_media_overlay_marker()
    try:
        if is_video and ext != ".gif":
            _reap_other_media_overlays({os.getpid(), os.getppid()})
        if is_video and shutil.which("mpv"):
            base_vcmd = [
                "mpv",
                "--no-config",
                "--force-window=immediate",
                "--x11-netwm=yes",
                f"--title={win_marker}",
                "--no-border",
                "--ontop",
                f"--geometry={win_w}x{win_h}+{pos_x}+{pos_y}",
                "--keep-open=no",
                "--msg-level=all=error",
            ]
            if ext == ".gif":
                base_vcmd.extend(["--loop-file=inf", f"--length={duration:.1f}"])
            else:
                base_vcmd.extend(["--vid=1", "--loop-file=no", "--loop-playlist=no"])
                if not play_to_eof:
                    base_vcmd.append(f"--length={duration:.2f}")
                if mute:
                    base_vcmd.append("--mute=yes")
            scale_arg = [f"--vf=scale={win_w}:{win_h}"] if (win_w, win_h) != (img_w, img_h) else []
            paused_pids = _pause_honeybot_stage_for_weebo(pause_audio=should_pause_audio, owner_token=win_marker)
            t0 = time.time()
            proc = subprocess.Popen(
                [*base_vcmd, "--vo=x11", "--hwdec=no", *scale_arg, target],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=err_dest,
            )
            wid = _shape_honeybot_overlay_window(None, win_w, win_h, env, pos_x=pos_x, pos_y=pos_y, marker=win_marker)
            if proc.poll() is not None and (time.time() - t0) < 0.9:
                proc = subprocess.Popen(
                    [*base_vcmd, "--vo=x11", "--hwdec=no", target],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=err_dest,
                )
                wid = _shape_honeybot_overlay_window(None, win_w, win_h, env, pos_x=pos_x, pos_y=pos_y, marker=win_marker)
            _enforce_overlay_z_order(wid, pos_x, pos_y, win_w, win_h, env, marker=win_marker)
            if ext == ".gif":
                time.sleep(0.04)
                _reap_other_media_overlays({os.getpid(), os.getppid(), proc.pid})
            proc.wait(timeout=duration + 5.0)
        elif shutil.which("mpv"):
            base_cmd = [
                "mpv",
                "--no-config",
                "--force-window=immediate",
                "--x11-netwm=yes",
                f"--title={win_marker}",
                "--no-border",
                "--ontop",
                f"--geometry={win_w}x{win_h}+{pos_x}+{pos_y}",
                f"--image-display-duration={duration:.1f}",
                "--no-audio",
                "--keep-open=no",
                "--msg-level=all=error",
            ]
            mask_bytes = _build_1bit_alpha_mask_stdlib(target, win_w, win_h) if target.lower().endswith(".png") else None
            t0 = time.time()
            proc = subprocess.Popen([*base_cmd, "--vo=x11", target], env=env, stdout=subprocess.DEVNULL, stderr=err_dest)
            wid = _shape_honeybot_overlay_window(mask_bytes, win_w, win_h, env, pos_x=pos_x, pos_y=pos_y, marker=win_marker)
            if proc.poll() is not None and (time.time() - t0) < 0.8:
                proc = subprocess.Popen([*base_cmd, target], env=env, stdout=subprocess.DEVNULL, stderr=err_dest)
                wid = _shape_honeybot_overlay_window(mask_bytes, win_w, win_h, env, pos_x=pos_x, pos_y=pos_y, marker=win_marker)
            paused_pids = _pause_honeybot_stage_for_weebo(pause_audio=should_pause_audio, owner_token=win_marker)
            _enforce_overlay_z_order(wid, pos_x, pos_y, win_w, win_h, env, marker=win_marker)
            time.sleep(0.06)
            if wid and mask_bytes:
                _apply_x11_shape_mask_honeybot(wid, mask_bytes, win_w, win_h, env)
            _reap_other_media_overlays({os.getpid(), os.getppid(), proc.pid})
            proc.wait(timeout=duration + 2.0)
        elif not is_video and shutil.which("feh") and not target.startswith(("http://", "https://")):
            img_w, img_h = _read_image_dimensions(target) if os.path.isfile(target) else (1440, 810)
            max_w, max_h = 1440, 840
            scale = min(max_w / max(1, img_w), max_h / max(1, img_h))
            win_w = max(256, int(round(img_w * scale)))
            win_h = max(256, int(round(img_h * scale)))
            pos_x = max(0, (1920 - win_w) // 2)
            pos_y = max(0, (1080 - win_h) // 2)
            cmd = [
                "feh",
                "--title", win_marker,
                "--borderless",
                "--image-bg", "black",
                "--auto-zoom",
                "--scale-down",
                "--geometry", f"{win_w}x{win_h}+{pos_x}+{pos_y}",
                target,
            ]
            proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            paused_pids = _pause_honeybot_stage_for_weebo(pause_audio=should_pause_audio, owner_token=win_marker)
            subprocess.run(
                ["wmctrl", "-r", win_marker, "-e", f"0,{pos_x},{pos_y},{win_w},{win_h}"],
                env=env,
                check=False,
            )
            subprocess.run(["wmctrl", "-r", win_marker, "-b", "add,above"], env=env, check=False)
            proc.wait(timeout=duration)
        elif shutil.which("firefox"):
            tmp_profile = tempfile.mkdtemp(prefix=f"{MEDIA_OVERLAY_MARKER}_")
            uri = target if target.startswith(("http://", "https://", "file://")) else Path(target).resolve().as_uri()
            proc = subprocess.Popen(
                ["firefox", "--profile", tmp_profile, "--no-remote", "--new-instance", uri],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            paused_pids = _pause_honeybot_stage_for_weebo(pause_audio=should_pause_audio, owner_token=win_marker)
            subprocess.run(["wmctrl", "-r", "Mozilla Firefox", "-b", "add,fullscreen,above"], env=env, check=False)
            proc.wait(timeout=duration)
    except subprocess.TimeoutExpired:
        pass
    except Exception:
        pass
    finally:
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        try:
            pf = Path(WEEBO_STAGE_PAUSE_FILE)
            if pf.is_file() and pf.read_text(encoding="utf-8", errors="ignore").strip() in ("", win_marker):
                pf.unlink(missing_ok=True)
        except Exception:
            pass
        if err_f is not None:
            try:
                err_f.close()
            except OSError:
                pass
        try:
            import json as _mjson
            err_txt = err_path.read_text(encoding="utf-8", errors="replace").strip()[-400:] if err_path.is_file() else ""
            rc_val = proc.returncode if proc is not None else None
            Path("/tmp/honeybot_media_last.json").write_text(
                _mjson.dumps({
                    "ok": bool(wid or rc_val in (0, -15, None)),
                    "target": str(target),
                    "size": [int(win_w), int(win_h)],
                    "pos": [int(pos_x), int(pos_y)],
                    "wid": str(wid or ""),
                    "duration": round(float(duration), 1),
                    "rc": rc_val,
                    "stderr": err_txt,
                    "ts": int(time.time()),
                }) + "\n",
                encoding="utf-8",
            )
        except Exception:
            pass
        if paused_pids:
            if POST_WEEBO_BUFFER_SEC > 0:
                time.sleep(POST_WEEBO_BUFFER_SEC)
            _resume_honeybot_stage_after_weebo(paused_pids)
        if tmp_profile and os.path.isdir(tmp_profile):
            shutil.rmtree(tmp_profile, ignore_errors=True)


def conjure_window(script_name, duration=30.0, columns=100, lines=30, args=None, ready_event=None):
    """Process-flavored sibling to conjure_patronus.

    Keep the sheet-music API ("report.py" or "report.py:seconds") local to the
    Honeybot scripts folder, but delegate the actual overlay mechanics to the
    shared wand actuator in imports.ascii_displays. This keeps patronus and
    arbitrary command windows in parity.
    """
    os.environ.update(_hydrate_honeybot_x11_env())
    safe_script = "".join(c for c in str(script_name).strip() if c.isalnum() or c in {"_", "-", "."})
    if not safe_script:
        if ready_event is not None:
            ready_event.set()
        return
    duration = max(0.75, min(600.0, float(duration)))

    script_dir = Path(__file__).resolve().parent
    script_path = script_dir / safe_script
    if not script_path.exists():
        if ready_event is not None:
            ready_event.set()
        return

    site_root = Path(__file__).resolve().parents[1]
    if str(site_root) not in sys.path:
        sys.path.insert(0, str(site_root))

    import importlib
    import imports.ascii_displays as _aa_mod
    _aa_mod = importlib.reload(_aa_mod)
    shared_conjure_window = _aa_mod.conjure_window
    measure_figlet = _aa_mod.measure_figlet

    # --- 80/20 PULL-TIGHT FOR FIGLET CARDS ---
    # card.py renders a single Figlet banner, and a Figlet footprint is fully
    # deterministic and measurable parent-side -- exactly how patronus() sizes
    # its popup around registered ASCII art. Do the same here: measure the
    # banner BEFORE launch and shrink the Alacritty box around it. The child
    # cannot resize a box whose columns/lines are already baked into the launch
    # command, so the measurement MUST happen out here in the parent.
    #
    # Cushion is intentionally smaller than patronus's +20: a Figlet has no
    # internal line-length ambiguity to guard against, but a few spare cells
    # still keep terminal cell-rounding from wrapping the widest banner row.
    # card.py vertically centers the banner, so matching the box height to the
    # banner (+ a little) is what makes it sit snug instead of floating in dead
    # space.
    #
    # FUTURE (combined card): a card will eventually carry a Figlet banner on
    # top AND figurate ASCII art BELOW it on the same surface -- the framing is
    # "a Figlet banner with an optional ASCII-art body," with card.py as the
    # home that grows a body (rather than the patronus path growing a label).
    # When that lands, render banner + art, measure the UNION of the two
    # footprints (max width, summed heights), and size the box to that. The
    # measure-then-fit pattern generalizes cleanly from one block to two stacked
    # ones.
    if safe_script == "card.py" and args:
        fig_w, fig_h = measure_figlet(str(args[0]))
        columns = max(56, fig_w + 22)
        lines = max(13, fig_h + 8)
        cmd = [sys.executable, "-u", str(script_path)] + [str(a) for a in args]
    elif safe_script == "forest.py":
        columns = 138
        lines = 38
        mode_arg = str(args[0]).strip() if args else "overview"
        ansi_path = None
        try:
            try:
                from db import db as _live_db
                if _live_db and _live_db.conn:
                    _live_db.conn.commit()
            except Exception:
                pass
            _reload_forest_module()
            from forest import (
                REPORT_WINDOW_COLUMNS,
                REPORT_WINDOW_LINES,
                ensure_station_report_prerendered,
            )
            columns = REPORT_WINDOW_COLUMNS
            lines = REPORT_WINDOW_LINES
            ansi_path = ensure_station_report_prerendered(
                mode=mode_arg,
                width=columns,
                height=lines,
            )
        except Exception:
            ansi_path = None
        if ansi_path and os.path.isfile(ansi_path):
            try:
                ansi_lines = len(Path(ansi_path).read_text(encoding="utf-8").splitlines())
                lines = max(lines, ansi_lines)
            except Exception:
                pass
            cmd = [
                "sh",
                "-c",
                f'printf "\\033[?25l"; cat "{ansi_path}"; sleep {max(1.0, float(duration)):.1f}',
            ]
        else:
            cmd = [sys.executable, "-u", str(script_path), mode_arg]
    else:
        cmd = [sys.executable, "-u", str(script_path)]
        if args:
            cmd += [str(a) for a in args]

    try:
        shared_conjure_window(
            cmd,
            duration=duration,
            columns=columns,
            lines=lines,
            cwd=str(script_dir),
            title="ConjureWindow",
            window_class="conjure_window_overlay",
            display=os.environ.get("DISPLAY") or ":10.0",
            ready_event=ready_event,
        )
    finally:
        if ready_event is not None:
            ready_event.set()


_card_seq = 0


class _CardHandle(dict):
    """Dict-compatible card handle with .is_alive() checking the underlying Alacritty thread."""
    def is_alive(self) -> bool:
        th = self.get("thread")
        return bool(th and th.is_alive())


def _media_overlay_active() -> bool:
    """True while an out-of-band media overlay (weeboh / conjure_media) holds the stage."""
    if _in_live_message:
        return True
    try:
        res = subprocess.run(
            ["pgrep", "-f", MEDIA_OVERLAY_MARKER],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


_active_article_meta = {}


TITTLE_BUMPER_LABEL = getattr(_forest_mod, "TITTLE_BUMPER_LABEL", "SUNPUG.IO &\nMIKELEV.IN")
YOUTUBE_LIVE_BUMPER_LABEL = getattr(_forest_mod, "YOUTUBE_LIVE_BUMPER_LABEL", "YouTube.com /\nMikeLevin / live")
YOUTUBE_LIVE_ATTRACT_LINE = getattr(_forest_mod, "YOUTUBE_LIVE_ATTRACT_LINE", "")
MIN_TITTLE_BUMPER_GAP_SEC = 30.0
TITTLE_BUMPER_LINES = getattr(_forest_mod, "TITTLE_BUMPER_LINES", ("AI-Readiness tools at SunPug.io.",))
PODCAST_BRIDGE_LABEL = getattr(_forest_mod, "PODCAST_BRIDGE_LABEL", "MIKELEV.IN\nPODCAST")
PODCAST_BRIDGE_LINE = getattr(_forest_mod, "PODCAST_BRIDGE_LINE", "")


def _build_tittle_bumper_cards() -> tuple:
    lines = tuple(TITTLE_BUMPER_LINES or ("AI-Readiness tools at SunPug.io.",))
    cards = [(YOUTUBE_LIVE_BUMPER_LABEL, YOUTUBE_LIVE_ATTRACT_LINE), (PODCAST_BRIDGE_LABEL, PODCAST_BRIDGE_LINE), (TITTLE_BUMPER_LABEL, lines[0])]
    if len(lines) > 1:
        cards.append((YOUTUBE_LIVE_BUMPER_LABEL, YOUTUBE_LIVE_ATTRACT_LINE))
        cards.extend((TITTLE_BUMPER_LABEL, ln) for ln in lines[1:])
    return tuple(cards)


TITTLE_BUMPER_CARDS = _build_tittle_bumper_cards()
_last_tittle_bumper_mono = 0.0
_cues_since_tittle_bumper = 99
_tittle_bumper_rot = 0
_card_settle_deadlines = {}

def _record_non_bumper_cue(count: int = 1) -> None:
    global _cues_since_tittle_bumper
    _cues_since_tittle_bumper += max(1, int(count))

def can_play_tittle_bumper(now_mono: float = None, min_gap_sec: float = MIN_TITTLE_BUMPER_GAP_SEC, min_cues: int = 2) -> bool:
    if _last_tittle_bumper_mono <= 0.0:
        return True
    now_val = time.monotonic() if now_mono is None else float(now_mono)
    return (now_val - _last_tittle_bumper_mono) >= float(min_gap_sec) and _cues_since_tittle_bumper >= int(min_cues)

def mark_tittle_bumper_played(now_mono: float = None) -> None:
    global _last_tittle_bumper_mono, _cues_since_tittle_bumper
    _last_tittle_bumper_mono = time.monotonic() if now_mono is None else float(now_mono)
    _cues_since_tittle_bumper = 0

def maybe_play_tittle_bumper(env, profile_dir, slot: str = "bumper", say_override: str = None) -> bool:
    global _tittle_bumper_rot
    is_pre_intro = str(slot or "").strip().lower() == "pre_intro"
    if _shutting_down.is_set() or has_pending_update() or has_restart_pending():
        return False
    if not is_pre_intro and not can_play_tittle_bumper():
        return False
    if say_override is not None:
        card_lbl, say_line = TITTLE_BUMPER_LABEL, str(say_override)
    elif is_pre_intro:
        _reload_forest_module()
        card_lbl = YOUTUBE_LIVE_BUMPER_LABEL
        fn_att = getattr(_forest_mod, "build_attract_bumper_speech", None)
        say_line = fn_att() if callable(fn_att) else getattr(_forest_mod, "YOUTUBE_LIVE_ATTRACT_LINE", YOUTUBE_LIVE_ATTRACT_LINE)
        if TITTLE_BUMPER_CARDS[_tittle_bumper_rot % len(TITTLE_BUMPER_CARDS)][0] == YOUTUBE_LIVE_BUMPER_LABEL:
            _tittle_bumper_rot += 1
    else:
        card_lbl, say_line = TITTLE_BUMPER_CARDS[_tittle_bumper_rot % len(TITTLE_BUMPER_CARDS)]
        if card_lbl in (YOUTUBE_LIVE_BUMPER_LABEL, PODCAST_BRIDGE_LABEL):
            _reload_forest_module()
            fn_att = getattr(_forest_mod, "build_attract_bumper_speech", None)
            say_line = (fn_att() if callable(fn_att) else getattr(_forest_mod, "YOUTUBE_LIVE_ATTRACT_LINE", say_line)) if card_lbl == YOUTUBE_LIVE_BUMPER_LABEL else getattr(_forest_mod, "PODCAST_BRIDGE_LINE", say_line)
        _tittle_bumper_rot += 1
    dispatch_cue("CARD", {"label": card_lbl, "pace": "fast", "say": say_line, "duration": 35.0, "linger": 0.45}, env, profile_dir, pace_say=True)
    return True

def show_card(label, max_hold=60.0, subtitle="", pace="standard"):
    """Display a transient Figlet title card (with optional full-headline subtitle) until dismiss_card(handle)."""
    if not label:
        return None
    for pat in (MEDIA_OVERLAY_MARKER, "conjure_window_overlay", "patronus_visual_shield", "[f]alling_alice_overlay"):
        subprocess.run(["pkill", "-f", pat], check=False)
    global _card_seq
    _card_seq += 1
    stop_file = f"/tmp/honeybot_card_{os.getpid()}_{_card_seq}.stop"
    Path(stop_file).unlink(missing_ok=True)
    label_str = str(label).replace("\\n", "\n")
    sub_str = str(subtitle or "").replace("\\n", "\n").strip()
    pace_str = str(pace or "standard").strip().lower() or "standard"
    if not sub_str:
        try:
            site_root = Path(__file__).resolve().parents[1]
            if str(site_root) not in sys.path:
                sys.path.insert(0, str(site_root))
            from imports.ascii_displays import has_tittle_drop, tittle_min_hold_seconds
            if has_tittle_drop(label_str):
                min_join = tittle_min_hold_seconds(pace=pace_str) + 0.65
                _card_settle_deadlines[stop_file] = time.monotonic() + min_join
                max_hold = max(float(max_hold), min_join + 1.0)
        except Exception:
            pass

    def _run():
        try:
            if sub_str:
                os.environ.update(_hydrate_honeybot_x11_env())
                site_root = Path(__file__).resolve().parents[1]
                if str(site_root) not in sys.path:
                    sys.path.insert(0, str(site_root))
                from imports.ascii_displays import conjure_window as shared_cw, measure_titled_card
                geom = measure_titled_card(label_str, sub_str)
                wrapped_sub = geom["wrapped_sub"]
                cols = geom["columns"]
                lns = geom["lines"]
                py_code = (
                    f"import sys; sys.path.insert(0, {str(site_root)!r}); "
                    "from imports.ascii_displays import render_titled_card_hold; "
                    "render_titled_card_hold(sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4])"
                )
                shared_cw(
                    [sys.executable, "-u", "-c", py_code, label_str, wrapped_sub, str(max_hold), stop_file],
                    duration=max_hold,
                    columns=cols,
                    lines=lns,
                    cwd=str(Path(__file__).resolve().parent),
                    title="ConjureWindow",
                    window_class="conjure_window_overlay",
                    display=os.environ.get("DISPLAY") or ":10.0",
                )
            else:
                conjure_window("card.py", duration=max_hold, args=[label_str, str(max_hold), stop_file, pace_str])
        except Exception:
            pass

    th = threading.Thread(target=_run, daemon=True)
    th.start()
    return _CardHandle(stop_file=stop_file, thread=th)


def dismiss_card(handle):
    """Dismiss a running card window cleanly via its stop_file."""
    if not handle:
        return
    stop_file = handle.get("stop_file")
    th = handle.get("thread")
    if stop_file:
        try:
            with open(stop_file, "w", encoding="utf-8") as f:
                f.write("done\n")
        except OSError:
            pass
    settle_until = float(_card_settle_deadlines.pop(stop_file, 0.0)) if stop_file else 0.0
    if th:
        rem_settle = max(0.0, settle_until - time.monotonic())
        th.join(timeout=max(1.2, rem_settle + 1.0))
    if stop_file and os.path.exists(stop_file):
        try:
            os.remove(stop_file)
        except OSError:
            pass


STATION_HERO_IMAGE_DURATION = 14.0


def resolve_current_article_info():
    """Return (spoken_line, image_path) for the article currently being read."""
    title, image_path, jb_idx = "our latest technical journal entry", "", 0
    if isinstance(_active_article_meta, dict) and (_active_article_meta.get("raw_title") or _active_article_meta.get("title")):
        title = str(_active_article_meta.get("raw_title") or _active_article_meta.get("title"))
        image_path = str(_active_article_meta.get("image") or "").strip()
        jb_idx = int(_active_article_meta.get("jukebox_index") or _active_article_meta.get("article_id") or 0)
    else:
        try:
            from content_loader import get_playlist
            articles = get_playlist(recent_n=1, include_archive=False)
            if articles:
                title = str(articles[0].get("title") or title)
                image_path = str(articles[0].get("image") or "").strip()
                jb_idx = int(articles[0].get("jukebox_index") or articles[0].get("article_id") or 0)
        except Exception:
            pass
    if not jb_idx and _active_stage_article.startswith("#"):
        m_aid = re.match(r"^#(\d+)", _active_stage_article)
        jb_idx = int(m_aid.group(1)) if m_aid else 0
    dest = f"Mike L E V dot eye N slash {jb_idx}" if jb_idx > 0 else "Mike L E V dot eye N slash latest"
    tmpl = getattr(_forest_mod, "CURRENT_ARTICLE_SPOKEN_TEMPLATE", "The story currently playing in the fishtank is titled: {title}. To read all three depths or listen on your phone with the screen off like a podcast, visit {dest}.")
    return tmpl.format(title=title, dest=dest), image_path


def resolve_current_article_line(enqueue_media=False):
    """Return the spoken Beat 3 announcement without popping hero art by default."""
    spoken_line, image_path = resolve_current_article_info()
    if enqueue_media and image_path:
        narrator.media({"path": image_path, "duration": STATION_HERO_IMAGE_DURATION})
    return spoken_line


def build_hud_circle_specs(mode: str = "OVERTURE", title: str = "") -> list:
    """Build the clockwise Around-the-HUDs visual + 3-voice cast tour from forest.py."""
    _reload_forest_module()
    clean_mode = (mode or "OVERTURE").strip().upper()
    clean_title = (title or "our latest technical journal entry").strip()
    ov_tmpl = getattr(_forest_mod, "OVERTURE_CLOSING_TEMPLATE", "Pull back the plunger — curtain up on Act One of: {title}.")
    im_tmpl = getattr(_forest_mod, "INTERMISSION_CLOSING_TEMPLATE", "That concludes our midpoint intermission for: {title}.")
    closing_line = (ov_tmpl if clean_mode == "OVERTURE" else im_tmpl).format(title=clean_title)
    stops = getattr(_forest_mod, "HUD_CIRCLE_TOUR_STOPS", ())
    specs = [narrator._make_spec(v, txt, spk, l_st, r_st, hud_focus=foc) for v, txt, spk, l_st, r_st, foc in stops]
    specs.append(narrator._make_spec("norma", closing_line, "narrator", "inactive", "inactive", hud_focus=""))
    return specs


def run_hud_circle_tour(mode: str, content, env, profile_dir) -> None:
    """Execute the Opening Overture or Midpoint Intermission over the live Textual HUD."""
    global _in_no_max_zone, _active_stage_article
    _in_no_max_zone = True
    if isinstance(content, dict) and content.get("article"):
        _active_stage_article = str(content["article"]).strip()
    title = content.get("title", "") if isinstance(content, dict) else str(content or "")
    clean_mode = (mode or "OVERTURE").strip().upper()
    prev_role = narrator._stage_dialogue_role
    wait_for_voice_or_live_interrupt(env, profile_dir)
    if has_pending_update():
        return
    was_exclusive = narrator.exclusive_mode.is_set()
    narrator.exclusive_mode.set()
    tour_tk_tok = ""
    try:
        if clean_mode == "INTERMISSION":
            maybe_play_tittle_bumper(env, profile_dir, slot="pre_intermission")
            dispatch_cue("CARD", {"label": "MIDPOINT\nINTERMISSION", "say": "Midpoint intermission.", "duration": 10.0, "linger": 0.4}, env, profile_dir, pace_say=True)
        else:
            play_pinball_sfx("plunger")
        specs = build_hud_circle_specs(mode=clean_mode, title=title)
        _record_non_bumper_cue(len(specs))
        for spec in specs:
            if has_pending_update() or has_restart_pending():
                break
            raw_batch = narrator.prep_specs_raw([spec])
            if raw_batch is not None:
                wait_for_voice_or_live_interrupt(env, profile_dir)
                if has_pending_update() or has_restart_pending():
                    for r_path, _, _ in raw_batch:
                        narrator._cleanup_item(("RAW", r_path))
                    break
                pop_station_ticker(tour_tk_tok)
                tour_tk_tok = push_station_ticker(spec.get("ticker") or _extract_station_urls(spec.get("text", "")))
                narrator.play_specs_raw(raw_batch)
            else:
                pop_station_ticker(tour_tk_tok)
                tour_tk_tok = push_station_ticker(spec.get("ticker") or _extract_station_urls(spec.get("text", "")))
                narrator.enqueue_specs([spec])
        wait_for_voice_or_live_interrupt(env, profile_dir)
    finally:
        pop_station_ticker(tour_tk_tok)
        _in_no_max_zone = False
        write_stage_state("narrator", "inactive", "inactive", hud_focus="")
        if clean_mode == "INTERMISSION":
            narrator._stage_dialogue_role = prev_role
            if prev_role in ("left", "right"):
                narrator._reannounce_after_break = True
        else:
            narrator.reset_for_article()
        if not was_exclusive:
            narrator.exclusive_mode.clear()


def run_optics_station_slot(content, env, profile_dir) -> None:
    """Offer a DMZ-safe 911 LLM Optics station-break window; fallback gracefully if Prime is unattended."""
    import json as _json
    cfg = content if isinstance(content, dict) else {}
    handshake_wait = float(cfg.get("handshake_wait", 20.0))
    claim_grace = float(cfg.get("claim_grace", 35.0))
    max_hold = float(cfg.get("timeout", 180.0))
    slot_p = Path(OPTICS_SLOT_PATH)
    ensure_storytime_bgm_alive()
    _reload_forest_module()
    _conjure_detached_alice(passes=120, duration=max(90.0, handshake_wait + claim_grace + 20.0))
    narrator.say(getattr(_forest_mod, "OPTICS_SLOT_CHECK_SAY", "Checking self-hosted, vendor-independent Sun Pug instance for a live 911 L L M Optics spectrometer one-page crawl AI-Readiness demonstration."))
    wait_for_voice_or_live_interrupt(env, profile_dir)
    if has_pending_update():
        return
    # Publish "waiting" AFTER Norma finishes speaking so Prime's SIGSTOP never clips her mid-sentence.
    try:
        slot_p.write_text(
            _json.dumps({"state": "waiting", "requested_at": round(time.time(), 3), "pid": os.getpid()}),
            encoding="utf-8",
        )
    except OSError:
        pass
    claimed = False
    deadline = time.time() + handshake_wait
    while time.time() < deadline and not has_pending_update() and not _shutting_down.is_set():
        try:
            if Path(WEEBO_STAGE_PAUSE_FILE).exists():
                claimed = True
                break
            if slot_p.is_file():
                data = _json.loads(slot_p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("state") == "claimed":
                    claimed = True
                    break
        except Exception:
            pass
        time.sleep(0.4)
    try:
        if claimed:
            stage_deadline = time.time() + max_hold
            grace_deadline = time.time() + min(max_hold, claim_grace)
            saw_pause_sentinel = Path(WEEBO_STAGE_PAUSE_FILE).exists()
            while time.time() < stage_deadline and not has_pending_update() and not _shutting_down.is_set():
                if Path(WEEBO_STAGE_PAUSE_FILE).exists():
                    saw_pause_sentinel = True
                    time.sleep(0.5)
                    continue
                if slot_p.is_file():
                    try:
                        sdata = _json.loads(slot_p.read_text(encoding="utf-8"))
                        if isinstance(sdata, dict) and sdata.get("state") in ("done", "finished", "released"):
                            break
                    except Exception:
                        pass
                elif saw_pause_sentinel:
                    break
                if saw_pause_sentinel:
                    time.sleep(0.8)
                    if not Path(WEEBO_STAGE_PAUSE_FILE).exists():
                        break
                elif time.time() >= grace_deadline:
                    break
                else:
                    time.sleep(0.5)
        else:
            dismiss_reboot_cover_alice()
            conjure_patronus("optics_triptych", duration=24.0)
            narrator.say(getattr(_forest_mod, "OPTICS_SLOT_FALLBACK_SAY", "911 L L M Optics stacks sixteen wire-truth lenses on any U R L — sealed in a S H A 256 deed."))
            wait_for_voice_or_live_interrupt(env, profile_dir)
        ensure_storytime_bgm_alive()
    finally:
        dismiss_reboot_cover_alice()
        slot_p.unlink(missing_ok=True)
        had_weebo = Path(WEEBO_STAGE_PAUSE_FILE).exists()
        if had_weebo or claimed:
            _resume_honeybot_stage_after_weebo([])
        if had_weebo or _shutting_down.is_set() or has_pending_update():
            for pat in (MEDIA_OVERLAY_MARKER, "firefox"):
                try:
                    subprocess.run(["pkill", "-f", pat], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
                except Exception:
                    pass


def dispatch_cue(command, content, env, profile_dir, pace_say=True):
    """Play one sheet-music cue through the brush set.

    Shared by the article roll (trees) and the station-break roll (forest), so
    the forest inherits the full SAY/PATRONUS/WINDOW/VISIT/WAIT/CLOSE grammar.
    Deliberately contains NO station-break trigger; that loop-control logic
    stays in perform_show's main loop.

    pace_say=True (trees): after queuing speech, sleep an estimate so the
        director paces roughly with the voice. pace_say=False (forest): do NOT
        sleep here -- run_station_break brackets the bead with interrupt() and
        queue.join() so a report WINDOW can overlap the spiel in real voice-time.
    """
    if command not in ("CARD", "BUMPER", "WAIT", "BGM", "CLOSE"):
        _record_non_bumper_cue()
    if command == "SAY":
        if isinstance(content, str) and "{CURRENT_ARTICLE}" in content:
            content = content.replace("{CURRENT_ARTICLE}", resolve_current_article_line())
        if pace_say and isinstance(content, str) and "{LIVE_REPORT:" in content:
            try:
                _reload_forest_module()
                from forest import resolve_dynamic_report_speech
                content = resolve_dynamic_report_speech(content)
            except Exception:
                pass
        if pace_say:
            # Pipelined 3-voice synthesis: static turn cues hit /tmp cache in 0ms and
            # long turns split on their opening sentence so stage highlights flip immediately
            # while the remainder synthesizes behind active ALSA playback.
            specs = narrator.plan_utterances(content)
            if not specs:
                return
            static_cue_texts = {
                MIKE_TURN_CUE_TEXT,
                SHIPMUNK_TURN_CUE_TEXT,
                _polish_tts_text(MIKE_TURN_CUE_TEXT),
                _polish_tts_text(SHIPMUNK_TURN_CUE_TEXT),
            }
            for idx, spec in enumerate(specs):
                if has_pending_update() or has_restart_pending() or _shutting_down.is_set():
                    return
                raw_batch = narrator.prep_specs_raw([spec])
                if raw_batch is not None:
                    wait_for_voice_or_live_interrupt(env, profile_dir)
                    if has_pending_update() or has_restart_pending() or _shutting_down.is_set():
                        for r_path, _, _ in raw_batch:
                            narrator._cleanup_item(("RAW", r_path))
                        return
                    if (
                        idx == 0
                        and narrator._reannounce_after_break
                        and narrator._stage_dialogue_role in ("left", "right")
                        and spec.get("voice") in ("mike", "shipmunk")
                    ):
                        narrator._reannounce_after_break = False
                        cue_spec = (
                            narrator._make_spec("norma", MIKE_TURN_CUE_TEXT, "left", "active", "inactive")
                            if narrator._stage_dialogue_role == "left"
                            else narrator._make_spec("norma", SHIPMUNK_TURN_CUE_TEXT, "right", "inactive", "active")
                        )
                        cue_batch = narrator.prep_specs_raw([cue_spec])
                        if cue_batch:
                            narrator.play_specs_raw(cue_batch)
                    elif idx == 0 and spec.get("text") in static_cue_texts:
                        narrator._reannounce_after_break = False
                    narrator.play_specs_raw(raw_batch)
                else:
                    narrator.enqueue_specs([spec])
                    time.sleep(len(str(spec.get("text", ""))) / 20)
        else:
            narrator.say(content)

    elif command == "CARD":
        global _active_stage_article, _active_article_meta
        if isinstance(content, dict):
            if content.get("article"):
                _active_stage_article = str(content["article"]).strip()
            if isinstance(content.get("meta"), dict):
                _active_article_meta = dict(content["meta"])
            label = content.get("label", "HONEYBOT")
            subtitle = str(content.get("subtitle") or "")
            say_text = content.get("say", "")
            hold = float(content.get("duration", 60.0))
            linger = float(content.get("linger", 0.0))
            pre_raw = content.get("raw_path")
        else:
            label = str(content)
            subtitle = ""
            say_text = ""
            hold = 60.0
            linger = 0.0
            pre_raw = None
        narrator.queue.join()
        if "STORYTIME" in str(label or "").upper() and not narrator.live_operator_mode.is_set():
            narrator.reset_for_article()
        pace = str(content.get("pace") or "standard") if isinstance(content, dict) else "standard"
        label_up = str(label or "").upper()
        is_tittle_card = ("SUNPUG.IO" in label_up and "MIKELEV.IN" in label_up) or ("YOUTUBE.COM" in label_up and "MIKELEVIN" in label_up) or ("PODCAST" in label_up)
        explicit_tk = str(content.get("ticker") or "").strip() if isinstance(content, dict) else ""
        card_tk = explicit_tk or (_extract_station_urls(f"{label}\n{say_text}") if (is_tittle_card or narrator.exclusive_mode.is_set()) else "")
        raw_path = pre_raw if pre_raw is not None else (narrator.prep_raw(say_text) if say_text else None)
        card_tk_tok = push_station_ticker(card_tk)
        card_handle = show_card(label, max_hold=hold, subtitle=subtitle, pace=pace)
        try:
            time.sleep(0.2)
            if say_text:
                narrator.play_raw(raw_path, fallback_text=say_text)
                if not _in_live_message and not narrator.exclusive_mode.is_set():
                    wait_for_voice_or_live_interrupt(env, profile_dir)
                else:
                    narrator.queue.join()
                if linger > 0 and not has_pending_update() and not has_restart_pending():
                    time.sleep(linger)
            else:
                time.sleep(min(hold, max(2.5, linger)))
        finally:
            dismiss_card(card_handle)
            pop_station_ticker(card_tk_tok)
            if is_tittle_card:
                mark_tittle_bumper_played()
            else:
                _record_non_bumper_cue()

    elif command == "VISIT":
        narrator.reset_for_article()
        write_stage_state("narrator", "inactive", "inactive")
        # Ensure the page actually exists before showing it
        wait_for_availability(content)
        try:
            subprocess.Popen(
                [
                    "firefox",
                    "--profile", profile_dir,
                    "--no-remote",
                    "--new-instance",
                    content
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except Exception:
            pass

    elif command == "BGM":
        if pace_say:
            wait_for_voice_or_live_interrupt(env, profile_dir)
        if str(content).strip().upper() in ("STOP", "OFF", "0"):
            stop_storytime_bgm()
            write_stage_state("narrator", "inactive", "inactive")
        else:
            start_storytime_bgm()

    elif command == "BUMPER":
        slot_lbl = content.get("slot", "bumper") if isinstance(content, dict) else str(content or "bumper")
        say_ov = content.get("say") if isinstance(content, dict) else None
        maybe_play_tittle_bumper(env, profile_dir, slot=slot_lbl, say_override=say_ov)
    elif command == "OVERTURE":
        run_hud_circle_tour(command, content, env, profile_dir)
    elif command == "INTERMISSION":
        run_station_break(env, profile_dir)

    elif command == "OPTICS_SLOT":
        run_optics_station_slot(content, env, profile_dir)

    elif command == "ALICE":
        wait_for_voice_or_live_interrupt(env, profile_dir)
        if not has_pending_update() and not _shutting_down.is_set():
            passes_n = int(content.get("passes", 60)) if isinstance(content, dict) else 60
            dur_s = float(content.get("duration", 90.0)) if isinstance(content, dict) else 90.0
            min_linger = float(content.get("min_linger", 4.5)) if isinstance(content, dict) else 4.5
            _conjure_detached_alice(passes=passes_n, duration=dur_s)
            if min_linger > 0.0:
                time.sleep(min_linger)
    elif command == "PATRONUS":
        narrator.patronus(content)

    elif command in ("MEDIA", "IMAGE", "VIDEO"):
        if (not pace_say) or _is_nonblocking_media_overlay(content):
            narrator.media(content)
        else:
            wait_for_voice_or_live_interrupt(env, profile_dir)
            was_exclusive = narrator.exclusive_mode.is_set()
            narrator.exclusive_mode.set()
            try:
                conjure_media(content, _direct=True)
            finally:
                if not was_exclusive:
                    narrator.exclusive_mode.clear()

    elif command == "WINDOW":
        # Grammar: "script.py" | "script.py:seconds" | "script.py:seconds:arg".
        # Queued via narrator.window() when pace_say=False so station-break
        # report windows pop in voice-order and never block subsequent SAY cues.
        parts = str(content).split(":", 2)
        win_script = parts[0].strip()
        win_dur = 30.0
        win_args = None
        if len(parts) > 1 and parts[1].strip():
            try:
                win_dur = float(parts[1].strip())
            except ValueError:
                win_dur = 30.0
        if len(parts) > 2 and parts[2].strip():
            win_args = [parts[2].strip()]
        if not pace_say:
            narrator.window((win_script, win_dur, win_args))
        else:
            conjure_window(win_script, duration=win_dur, args=win_args)

    elif command == "WAIT":
        if not pace_say:
            try:
                narrator.wait(float(content))
            except Exception:
                narrator.wait(1.0)
        else:
            try:
                time.sleep(float(content))
            except Exception:
                time.sleep(1)

    elif command == "CLOSE":
        try:
            subprocess.run(["pkill", "firefox"], check=False)
        except Exception:
            pass


_in_live_message = False


def run_live_message(msg, env, profile_dir):
    """Preempt article narration for a live operator break-in, blocking audio
    and Z-axis stomping until the operator's card and speech complete.

    When msg is a silent media-only popup (e.g. `weeboh 4`), pop the media
    overlay on a daemon thread without interrupting the active voice narration.
    """
    global _in_live_message
    if not msg or _in_live_message:
        return
    if (
        isinstance(msg, dict)
        and msg.get("media")
        and not str(msg.get("say") or "").strip()
        and not str(msg.get("card") or "").strip()
        and not msg.get("patronus")
        and not msg.get("window")
        and not msg.get("cues")
    ):
        try:
            subprocess.run(["pkill", "-f", MEDIA_OVERLAY_MARKER], check=False)
        except Exception:
            pass
        raw_lng = msg.get("linger")
        threading.Thread(
            target=conjure_media,
            args=(msg.get("media"),),
            kwargs={"duration": float(raw_lng) if raw_lng not in (None, 8.0) else None, "trigger_mode": "force"},
            daemon=True,
        ).start()
        return
    _in_live_message = True
    was_exclusive = narrator.exclusive_mode.is_set()
    prev_dialogue_role = narrator._stage_dialogue_role
    narrator.exclusive_mode.set()
    live_tk_tok = ""
    try:
        t_cut = time.time()
        narrator.interrupt()
        for pat in ("conjure_window_overlay", "patronus_visual_shield", "[f]alling_alice_overlay", MEDIA_OVERLAY_MARKER):
            subprocess.run(["pkill", "-f", pat], check=False)
        pre_pause = float(msg.get("pre_pause", 3.0)) if isinstance(msg, dict) else 3.0
        linger = float(msg.get("linger", 2.5)) if isinstance(msg, dict) else 2.5
        cues = msg.get("cues") if isinstance(msg, dict) else None
        live_tk = _resolve_bead_station_urls(cues) if (isinstance(cues, list) and cues) else _extract_station_urls(f"{msg.get('card', '')}\n{msg.get('say', '')}" if isinstance(msg, dict) else str(msg))
        live_tk_tok = push_station_ticker(live_tk)
        if isinstance(cues, list) and cues:
            rem = pre_pause - (time.time() - t_cut)
            if rem > 0:
                time.sleep(rem)
            for cue_cmd, cue_val in cues:
                dispatch_cue(cue_cmd, cue_val, env, profile_dir, pace_say=True)
            narrator.queue.join()
            return
        card_label = msg.get("card", "") if isinstance(msg, dict) else "LIVE\\nFROM MIKE"
        say_text = msg.get("say", "") if isinstance(msg, dict) else str(msg)
        patronus_key = msg.get("patronus") if isinstance(msg, dict) else None
        media_spec = msg.get("media") if isinstance(msg, dict) else None
        window_spec = msg.get("window") if isinstance(msg, dict) else None
        if "MIKE" in str(card_label or "").upper() and not window_spec and not patronus_key:
            narrator.live_operator_mode.set()
        hold = float(msg.get("duration", 120.0)) if isinstance(msg, dict) else 120.0
        if window_spec and str(window_spec).startswith("forest.py"):
            w_parts = str(window_spec).split(":", 2)
            w_mode = w_parts[2].strip() if len(w_parts) > 2 and w_parts[2].strip() else "overview"
            threading.Thread(
                target=lambda m=w_mode: (_reload_forest_module() and getattr(_forest_mod, "ensure_station_report_prerendered", lambda *_: None)(m)),
                daemon=True,
            ).start()
        # Pre-synthesize during the pre-banner silence so the 3.0s palate cleanser
        # absorbs Piper synthesis time and the banner speaks the instant it pops.
        raw_path = narrator.prep_raw(say_text) if say_text else None
        rem = pre_pause - (time.time() - t_cut)
        if rem > 0:
            time.sleep(rem)
        if patronus_key or media_spec or window_spec:
            if card_label:
                dispatch_cue("CARD", {"label": card_label, "say": "", "duration": 2.5, "linger": 2.5}, env, profile_dir, pace_say=True)
            if patronus_key:
                conjure_patronus(patronus_key, duration=hold)
            elif media_spec:
                threading.Thread(
                    target=conjure_media,
                    args=(media_spec,),
                    kwargs={"duration": hold},
                    daemon=True,
                ).start()
                time.sleep(0.4)
            elif window_spec:
                w_parts = str(window_spec).split(":", 2)
                w_script = w_parts[0].strip()
                w_dur = hold
                if len(w_parts) > 1 and w_parts[1].strip():
                    try:
                        w_dur = float(w_parts[1].strip())
                    except ValueError:
                        w_dur = hold
                w_args = [w_parts[2].strip()] if (len(w_parts) > 2 and w_parts[2].strip()) else None
                win_ready = threading.Event()
                threading.Thread(
                    target=conjure_window,
                    args=(w_script,),
                    kwargs={"duration": w_dur, "args": w_args, "ready_event": win_ready},
                    daemon=True,
                ).start()
                win_ready.wait(timeout=25.0)
            if say_text:
                narrator.play_raw(raw_path, fallback_text=say_text)
                narrator.queue.join()
                if linger > 0:
                    time.sleep(linger)
            else:
                time.sleep(min(hold, max(6.0, linger)))
            for pat in ("patronus_visual_shield", "conjure_window_overlay", MEDIA_OVERLAY_MARKER):
                try:
                    subprocess.run(["pkill", "-f", pat], check=False)
                except Exception:
                    pass
        else:
            dispatch_cue(
                "CARD",
                {
                    "label": card_label or "LIVE\\nFROM MIKE",
                    "say": say_text,
                    "duration": hold,
                    "linger": linger,
                    "raw_path": raw_path,
                },
                env,
                profile_dir,
                pace_say=True,
            )
    finally:
        pop_station_ticker(live_tk_tok)
        narrator.live_operator_mode.clear()
        narrator._stage_dialogue_role = prev_dialogue_role
        if prev_dialogue_role in ("left", "right"):
            narrator._reannounce_after_break = True
        _in_live_message = False
        if not was_exclusive:
            narrator.exclusive_mode.clear()
        ensure_storytime_bgm_alive()


_active_featured_id = None
_in_new_story_wrapup = False


_announced_featured_sig = None
_pending_wrapup_tk = ""


def _current_storytime_signature(feat_id=None):
    """Return (*featured_article_id, 'norma'|'raw') so raw->Norma upgrades and pre-bell checkouts never slip past."""
    fid = get_featured_article_id() if feat_id is None else feat_id
    if not fid:
        return None
    tup = tuple(fid) if isinstance(fid, (tuple, list)) else (str(fid),)
    fname = str(tup[-1]) if tup else ""
    has_norma = bool(fname and (Path(__file__).resolve().parents[1] / "_posts" / "_abstracts" / fname).is_file())
    return (*tup, "norma" if has_norma else "raw")


def _should_hard_interrupt_update() -> bool:
    """True for chat RESTART/JUKEBOX or explicit same-story ytbell; False when a new story should finish sentence + play wrap-up."""
    if has_restart_pending() or Path("/home/mike/www/mikelev.in/.jukebox_request").exists():
        return True
    cur_sig = _current_storytime_signature()
    if _in_new_story_wrapup:
        return cur_sig is None or cur_sig != _announced_featured_sig
    return _announced_featured_sig is None or cur_sig == _announced_featured_sig


SPOTLIGHT_SAY_PATH = "/tmp/honeybot_spotlight_say.json"
SPOTLIGHT_SAY_MAX_AGE_SEC = 24.0
SPOTLIGHT_SAY_MIN_REM_SEC = 6.0
_in_spotlight_say = False


def check_spotlight_say_trigger(trig_path: str = SPOTLIGHT_SAY_PATH, now_ts: float = None):
    """Atomically consume /tmp/honeybot_spotlight_say.json when fresh enough for a breath-boundary callout."""
    import json as _sjson
    p = Path(trig_path)
    if not p.is_file():
        return None
    raw = p.read_text(encoding="utf-8", errors="ignore").strip()
    p.unlink(missing_ok=True)
    try:
        evt = _sjson.loads(raw) if raw else None
        if not isinstance(evt, dict) or not str(evt.get("say") or "").strip():
            return None
        now = time.time() if now_ts is None else float(now_ts)
        ts = float(evt.get("ts") or 0.0)
        if ts > 0.0 and (now - ts) > SPOTLIGHT_SAY_MAX_AGE_SEC:
            return None
        kind, exp = str(evt.get("kind") or "engage").strip().lower(), float(evt.get("expires_at") or 0.0)
        if kind != "resume" and exp > 0.0 and (exp - now) < SPOTLIGHT_SAY_MIN_REM_SEC:
            return None
        rem_sec = max(5, int(round((exp - now) if exp > now else 20.0)))
        return {**evt, "rem_sec": rem_sec, "say": str(evt["say"]).replace("{rem}", str(rem_sec))}
    except Exception:
        return None


def run_spotlight_say(evt: dict, env, profile_dir) -> bool:
    """Speak a short breath-boundary Pinball Spotlight callout synchronized with #ticker_bar."""
    global _in_spotlight_say
    if not isinstance(evt, dict) or _in_spotlight_say or _in_live_message or _shutting_down.is_set():
        return False
    say_txt = str(evt.get("say") or "").strip()
    if not say_txt:
        return False
    _in_spotlight_say = True
    try:
        spec = narrator._make_spec("norma", say_txt, "transient", "inactive", "inactive")
        raw_batch = narrator.prep_specs_raw([spec])
        with station_ticker_override(str(evt.get("ticker") or "")):
            if has_pending_update() or has_restart_pending() or _shutting_down.is_set():
                for r_path, _, _ in (raw_batch or ()):
                    narrator._cleanup_item(("RAW", r_path))
                return False
            if raw_batch is not None:
                narrator.play_specs_raw(raw_batch)
            else:
                narrator.enqueue_specs([spec])
            wait_for_voice_or_live_interrupt(env, profile_dir)
        return True
    finally:
        _in_spotlight_say = False


def wait_for_voice_or_live_interrupt(env, profile_dir):
    """Wait for the active voice queue to drain while polling for a live operator break-in."""
    global _pending_wrapup_tk
    soft_flushed = False
    while True:
        if not _in_live_message:
            live_msg = check_live_message()
            if live_msg:
                run_live_message(live_msg, env, profile_dir)
            if has_pending_update() or has_restart_pending():
                if _in_new_story_wrapup and not has_restart_pending() and _current_storytime_signature() == _announced_featured_sig:
                    check_for_updates()
                elif _should_hard_interrupt_update():
                    narrator.interrupt()
                    return
                elif not soft_flushed:
                    narrator.flush_queue()
                    soft_flushed = True
                    if not _pending_wrapup_tk:
                        _pending_wrapup_tk = push_station_ticker("NEW STORY PUBLISHED! | WRAPPING UP CURRENT LINE | YOUTUBE.COM/MIKELEVIN/LIVE")
        drained = False
        with narrator.queue.all_tasks_done:
            if narrator.queue.unfinished_tasks == 0:
                if _pending_wrapup_tk:
                    pop_station_ticker(_pending_wrapup_tk)
                    _pending_wrapup_tk = ""
                drained = True
            else:
                narrator.queue.all_tasks_done.wait(timeout=0.15)
        if drained:
            if (
                not _in_live_message
                and not _in_spotlight_say
                and not narrator.exclusive_mode.is_set()
                and not has_pending_update()
                and not has_restart_pending()
                and not _shutting_down.is_set()
                and not Path(WEEBO_STAGE_PAUSE_FILE).exists()
            ):
                spot_evt = check_spotlight_say_trigger()
                if spot_evt:
                    run_spotlight_say(spot_evt, env, profile_dir)
                    continue
            return


def _run_new_story_wrapup(env, profile_dir, new_sig=None) -> str:
    """Play the full 'New Story Published / This is The Signal' Figlet card + speech transition once per new featured signature."""
    global _announced_featured_sig, _in_new_story_wrapup, _pending_wrapup_tk
    if _pending_wrapup_tk:
        pop_station_ticker(_pending_wrapup_tk)
        _pending_wrapup_tk = ""
    sig = _current_storytime_signature() if new_sig is None else new_sig
    if sig is not None:
        _announced_featured_sig = sig
    stop_storytime_bgm()
    subprocess.run(["pkill", "firefox"], check=False)
    narrator.flush_queue()
    narrator.queue.join()
    standby_intro_line, standby_loop_lines = load_standby_speech()
    next_headline, card_sub = "", "Rejoin Live: YouTube.com/MikeLevin/live"
    try:
        from content_loader import get_playlist
        arts = get_playlist(recent_n=1, include_archive=False)
        if arts and (arts[0].get("title") or arts[0].get("raw_title")):
            t_sp = arts[0].get("title") or arts[0].get("raw_title")
            jb_n = arts[0].get("jukebox_index") or arts[0].get("article_id")
            next_headline = f" Up next{f', story number {jb_n}' if jb_n else ''}: {t_sp}."
            card_sub = f"Up Next{f' #{jb_n}' if jb_n else ''}: {arts[0].get('raw_title') or t_sp}\nRejoin Live: YouTube.com/MikeLevin/live"
    except Exception:
        pass
    play_pinball_sfx("jackpot")
    was_exclusive = narrator.exclusive_mode.is_set()
    narrator.exclusive_mode.set()
    _in_new_story_wrapup = True
    wrap_card = None
    try:
        tk_urls = _extract_station_urls(" ".join(standby_loop_lines)) or "YOUTUBE.COM/MIKELEVIN/LIVE | MIKELEV.IN/TIP | SUNPUG.IO"
        with station_ticker_override(tk_urls):
            wrap_card = show_card("NEW STORY\nPUBLISHED!", max_hold=150.0, subtitle=card_sub)
            time.sleep(0.25)
            narrator.say(f"{standby_intro_line}{next_headline}")
            for line in standby_loop_lines:
                narrator.say(line)
            wait_for_voice_or_live_interrupt(env, profile_dir)
    finally:
        dismiss_card(wrap_card)
        _in_new_story_wrapup = False
        if not was_exclusive:
            narrator.exclusive_mode.clear()
    return "BREAKING"


def _maybe_handle_breaking_update(env, profile_dir):
    """Consume pending .reading_trigger (or unannounced featured-story change) and run wrap-up whenever featured story changed."""
    triggered = bool(check_for_updates())
    cur_sig = _current_storytime_signature()
    sig_changed = bool(cur_sig is not None and _announced_featured_sig is not None and cur_sig != _announced_featured_sig)
    if not triggered and not sig_changed:
        return None
    if sig_changed or (_announced_featured_sig is None and cur_sig is not None):
        return _run_new_story_wrapup(env, profile_dir, new_sig=cur_sig)
    stop_storytime_bgm()
    subprocess.run(["pkill", "firefox"], check=False)
    narrator.interrupt()
    return "BREAKING"


def run_station_break(env, profile_dir, is_end_of_loop: bool = False) -> bool:
    """Play the next forest bead as an out-of-band station break (returns True if OPTICS_SLOT ran)."""
    global _station_index
    _reload_forest_module()
    if not STATION_SEGMENTS:
        return False
    bead = STATION_SEGMENTS[_station_index % len(STATION_SEGMENTS)]
    _station_index += 1
    used_optics = any(cue_cmd == "OPTICS_SLOT" for cue_cmd, _ in bead)

    # --- Stage 1: The Soft Preemption ---
    # flush_queue (not interrupt) so the article sentence playing RIGHT NOW
    # finishes instead of being clipped mid-word -- only the queued backlog is
    # dropped. The queue.join() below then rides the real voice clock, so the
    # lead-in lands after the current line ends, not on top of it.
    report_modes = []
    for cue_cmd, cue_val in bead:
        if cue_cmd == "WINDOW" and str(cue_val).startswith("forest.py"):
            w_parts = str(cue_val).split(":", 2)
            report_modes.append(w_parts[2].strip() if len(w_parts) > 2 and w_parts[2].strip() else "overview")
    if report_modes:
        def _prewarm_bead_reports(modes=tuple(report_modes)):
            try:
                from forest import ensure_station_report_prerendered
                for m in modes:
                    ensure_station_report_prerendered(mode=m)
            except Exception:
                pass
        threading.Thread(target=_prewarm_bead_reports, daemon=True).start()
    global _in_no_max_zone
    wait_for_voice_or_live_interrupt(env, profile_dir)
    prev_dialogue_role = narrator._stage_dialogue_role
    _in_no_max_zone = True
    narrator.exclusive_mode.set()
    ensure_storytime_bgm_alive()
    try:
        maybe_play_tittle_bumper(env, profile_dir, slot="pre_report")
        with station_ticker_override(_resolve_bead_station_urls(bead)):
            for cue_command, cue_content in bead:
                if has_pending_update() or has_restart_pending() or _shutting_down.is_set():
                    break
                dispatch_cue(cue_command, cue_content, env, profile_dir, pace_say=False)
            wait_for_voice_or_live_interrupt(env, profile_dir)
        for pat in ("patronus_visual_shield", "conjure_window_overlay", MEDIA_OVERLAY_MARKER):
            subprocess.run(["pkill", "-f", pat], check=False)
        notes_card, notes_tk, notes_beat, _ = select_notes_from_the_wire_payload()
        if notes_beat and not has_pending_update() and not has_restart_pending() and not _shutting_down.is_set():
            narrator._stage_dialogue_role = "narrator"
            with station_ticker_override(notes_tk):
                dispatch_cue("CARD", {"label": notes_card, "say": "Notes from the wire.", "duration": 8.0, "linger": 0.2, "ticker": notes_tk}, env, profile_dir, pace_say=True)
                if not has_pending_update() and not has_restart_pending() and not _shutting_down.is_set():
                    dispatch_cue("SAY", notes_beat, env, profile_dir, pace_say=True)
                    wait_for_voice_or_live_interrupt(env, profile_dir)
        if _bgm_desired and not is_end_of_loop and not has_pending_update() and not has_restart_pending() and not _shutting_down.is_set():
            time.sleep(0.5)
            narrator.say("Returning to storytime.")
            wait_for_voice_or_live_interrupt(env, profile_dir)
        time.sleep(0.4)
    finally:
        _in_no_max_zone = False
        narrator._stage_dialogue_role = prev_dialogue_role
        if prev_dialogue_role in ("left", "right"):
            narrator._reannounce_after_break = True
        narrator.exclusive_mode.clear()
        ensure_storytime_bgm_alive()
    return used_optics


REBOOT_ANNOUNCEMENT_TEXT = getattr(
    _forest_mod,
    "REBOOT_ANNOUNCEMENT_TEXT",
    "Scheduled fishtank refresh. Clearing memory now — stay tuned, the live stream stays connected and Story-Time resumes in just a moment.",
)
_process_boot_ts = time.time()
_reboot_warned = False
_reboot_announced = False
_reboot_deferred_since = None
_reboot_guard_lock = threading.Lock()
_reboot_announce_lock = threading.Lock()


def can_scheduled_reboot_proceed(
    viewers_path: str = "/tmp/honeybot_viewers.json",
    max_age: float = VIEWERS_CACHE_MAX_AGE_SEC,
    max_safe_viewers: int = REBOOT_MAX_SAFE_VIEWERS,
) -> tuple[bool, int]:
    """Allow scheduled 12h reboot only at 0 or 1 viewers (deferring whenever >= 2 are watching)."""
    v = _read_honeybot_live_viewers(viewers_path=viewers_path, max_age=max_age)
    return (v <= int(max_safe_viewers), v)


def _note_reboot_deferred(
    viewers: int,
    ticker_path: str = "/tmp/honeybot_ticker.txt",
    status_path: str = REBOOT_DEFERRED_STATUS_PATH,
) -> None:
    """Wipe any premature 2-min reset ticker and record one TQM deferral receipt while viewers >= 2."""
    global _reboot_warned, _reboot_deferred_since
    import json as _djson
    with _reboot_guard_lock:
        if _reboot_warned:
            _reboot_warned = False
            try:
                tp = Path(ticker_path)
                warn_tk = getattr(_forest_mod, "REBOOT_WARN_TICKER", "SCHEDULED RESET IN").strip()
                if tp.is_file() and tp.read_text(encoding="utf-8", errors="ignore").lstrip().startswith(("SCHEDULED RESET IN", warn_tk[:18])):
                    tp.unlink(missing_ok=True)
            except OSError:
                pass
        if _reboot_deferred_since is None:
            _reboot_deferred_since = time.time()
            print(f"🛡️ [REBOOT GUARD] Deferred scheduled {SHOW_DURATION_MINUTES}m refresh ({viewers} watching > max_safe={REBOOT_MAX_SAFE_VIEWERS}).", flush=True)
        try:
            Path(status_path).write_text(_djson.dumps({"deferred_since": round(_reboot_deferred_since, 3), "viewers": int(viewers), "updated_at": round(time.time(), 3)}) + "\n", encoding="utf-8")
        except OSError:
            pass


def _clear_reboot_deferred(viewers: int, status_path: str = REBOOT_DEFERRED_STATUS_PATH) -> None:
    """Log TQM clearance receipt when audience returns to 0 or 1 viewers after a deferred reboot."""
    global _reboot_deferred_since
    with _reboot_guard_lock:
        started = _reboot_deferred_since
        _reboot_deferred_since = None
        Path(status_path).unlink(missing_ok=True)
    if started is not None:
        held_m = max(0.0, (time.time() - started) / 60.0)
        print(f"🟢 [REBOOT GUARD] Ground state ({viewers} watching after {held_m:.1f}m hold) — running scheduled refresh.", flush=True)


def maybe_warn_scheduled_reboot(
    remaining_sec: float,
    ticker_path: str = "/tmp/honeybot_ticker.txt",
    viewers_path: str = "/tmp/honeybot_viewers.json",
) -> bool:
    """Fire a single non-disruptive 2-minute ticker + spoken advance warning when <= 1 viewer is watching."""
    global _reboot_warned
    if remaining_sec > REBOOT_WARN_LEAD_SECONDS:
        return False
    allowed, cur_v = can_scheduled_reboot_proceed(viewers_path=viewers_path)
    if not allowed:
        _note_reboot_deferred(cur_v, ticker_path=ticker_path)
        return False
    if _reboot_warned or remaining_sec <= REBOOT_ANNOUNCE_LEAD_SECONDS:
        return False
    _reboot_warned = True
    try:
        _reload_forest_module()
        p = Path(ticker_path)
        tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
        warn_tk = getattr(_forest_mod, "REBOOT_WARN_TICKER", "SCHEDULED RESET IN 2 MIN | STREAM STAYS CONNECTED | ARCHIVE RESUMES IN 5S").strip()
        tmp.write_text(f"{warn_tk}\n", encoding="utf-8")
        os.replace(tmp, p)
    except Exception:
        pass
    hrs = max(1, round(SHOW_DURATION_MINUTES / 60))
    hrs_word = {4: "four-hour", 8: "eight-hour", 12: "twelve-hour", 24: "twenty-four-hour"}.get(hrs, f"{hrs}-hour")
    narrator.say(
        f"Fishtank notice: scheduled {hrs_word} memory refresh coming up in under two minutes. "
        "Stay tuned — the live stream remains connected."
    )
    return True


def announce_scheduled_reboot():
    """Launch detached transparent #ffffff Falling Alice immediately to cover TTS + process restart."""
    global _reboot_announced
    with _reboot_announce_lock:
        if _reboot_announced:
            return
        _reboot_announced = True
        narrator.exclusive_mode.set()
        try:
            Path(REBOOT_ALICE_STAMP_PATH).write_text(f"{time.time():.3f}\n", encoding="utf-8")
            if not _bgm_is_alive():
                start_storytime_bgm()
            _shutting_down.set()
            narrator.interrupt()
            for sentinel in ("/tmp/honeybot_weebo_active", "/tmp/honeybot_optics_slot.json", "/tmp/honeybot_ytstage_paused.json", REBOOT_DEFERRED_STATUS_PATH):
                Path(sentinel).unlink(missing_ok=True)
            for pat in ("conjure_window_overlay", "patronus_visual_shield", "[f]alling_alice_overlay", MEDIA_OVERLAY_MARKER, "HONEYBOT_LIVE_VIM", "firefox"):
                subprocess.run(["pkill", "-f", pat], check=False)
            _conjure_detached_alice(passes=400, duration=300.0)
            raw_path = narrator.prep_raw(REBOOT_ANNOUNCEMENT_TEXT)
            narrator.play_raw(raw_path, fallback_text=REBOOT_ANNOUNCEMENT_TEXT)
            narrator.queue.join()
        except Exception:
            pass


RICKROLL_TRIGGER_PATH = "/tmp/honeybot_rickroll.json"
RICKROLL_MAX_AGE_SEC = 180.0
_RICKROLL_DOORS = {
    "mikelev.in": "Mike L E V dot eye N", "pipulate.com": "Pipulate dot com", "sunpug.io": "Sun Pug dot eye oh",
    "npvg.org": "N P V G dot org", "qamy.ai": "Q A my dot A I", "levinix.org": "Levinix dot org",
    "guerillatech.com": "Guerilla Tech dot com", "rfc9110.org": "R F C 91 10 dot org", "rfc9111.io": "R F C 91 11 dot eye oh",
}


def _resolve_rickroll_weebo_path() -> str:
    """Return enrolled Weebo asset path (HONEYBOT_RICKROLL_WEEBO or assets/weebo/rickroll*) if present, else ''."""
    ov = os.environ.get("HONEYBOT_RICKROLL_WEEBO", "").strip()
    if ov.lower() in ("none", "0", "off", "ascii"):
        return ""
    if ov and os.path.isfile(_resolve_honeybot_media_target(ov)):
        return _resolve_honeybot_media_target(ov)
    for d in (Path("/home/mike/www/mikelev.in/assets/weebo"), Path(__file__).resolve().parents[1] / "assets" / "weebo"):
        for p in sorted(d.iterdir()) if d.is_dir() else ():
            if p.is_file() and p.stem.lower().startswith("rickroll"):
                return str(p.resolve())
    return ""


def check_rickroll_trigger(trig_path: str = RICKROLL_TRIGGER_PATH, max_age: float = RICKROLL_MAX_AGE_SEC):
    """Atomically consume /tmp/honeybot_rickroll.json when fresh enough that crimson lines remain visible."""
    import json as _rjson
    p = Path(trig_path)
    if not p.is_file():
        return None
    raw = p.read_text(encoding="utf-8", errors="ignore").strip()
    p.unlink(missing_ok=True)
    try:
        evt = _rjson.loads(raw) if raw else None
        ts = float(evt.get("ts") or 0.0) if isinstance(evt, dict) else 0.0
        return evt if isinstance(evt, dict) and (ts <= 0.0 or (time.time() - ts) <= float(max_age)) else None
    except Exception:
        return None


def format_rickroll_roast(evt: dict) -> dict:
    """Format dynamic Figlet card + spoken roast naming the attacker IP, door, exploit path, and odds."""
    ip_s = str((evt or {}).get("ip") or "scanner").strip()
    host_s = str((evt or {}).get("host") or "mikelev.in").strip().lower().removeprefix("www.")
    path_s = str(((evt or {}).get("paths") or ["/wp-admin"])[0]).split("?", 1)[0] or "/wp-admin"
    hits_n, odds_s = max(1, int((evt or {}).get("burst_hits") or 6)), str((evt or {}).get("odds") or "1-in-12").strip()
    p_tts = re.sub(r"\b(?:wp|php\d?|xmlrpc|sql|env)\b", lambda m: " ".join(m.group(0).upper()),
                   path_s.replace("/", " slash ").replace(".", " dot ").replace("-", " ").replace("_", " "), flags=re.I)
    h_tts = _RICKROLL_DOORS.get(host_s, host_s.replace(".", " dot "))
    t_hits = int((evt or {}).get("teapot_hits", 1) if (evt or {}).get("teapot_hits") is not None else 1)
    verdict_s = (
        "Engine X just poisoned their scanner log with R F C 91 10 status 4 18, "
        "I'm a teapot — stamping an ASCII Rickroll and this live YouTube archive link straight into their console!"
        if t_hits > 0
        else "Every exploit probe was caught cold on our live YouTube broadcast and logged for instant Engine X 4 18 filtering!"
    )
    return {
        "label": "418 TEAPOT\nRICKROLLED!",
        "subtitle": f"{ip_s} -> {host_s}{path_s} ({hits_n} probes · {odds_s})",
        "card_say": f"Bonus alert! Script-kiddie Rickroll jackpot at {odds_s.replace('-', ' ')} odds!",
        "roast_say": (
            f"See that wall of crimson in the fishtank? Unmasked proxy {ip_s.replace('.', ' dot ')} just rattled "
            f"{hits_n} exploit doors on {h_tts}, hunting for {' '.join(p_tts.split())} on a declarative Nix O S static server "
            f"with zero P H P and zero WordPress to breach. {verdict_s}"
        ),
    }


def run_rickroll_break(evt: dict, env, profile_dir) -> None:
    """Play the Skinner-box 418 Teapot Rickroll bonus spectacle (Weebo if enrolled, else Kilroy-Teapot ASCII)."""
    global _in_no_max_zone
    wait_for_voice_or_live_interrupt(env, profile_dir)
    if not evt or _shutting_down.is_set() or has_pending_update() or has_restart_pending():
        return
    roast, weebo_p = format_rickroll_roast(evt), _resolve_rickroll_weebo_path()
    vis = ("MEDIA", {"path": weebo_p, "duration": 24.0, "overlay": True}) if weebo_p else ("PATRONUS", {"key": "rickroll_teapot", "duration": 24.0})
    prev_role, was_excl = narrator._stage_dialogue_role, narrator.exclusive_mode.is_set()
    _in_no_max_zone = True
    narrator.exclusive_mode.set()
    ensure_storytime_bgm_alive()
    try:
        play_pinball_sfx("jackpot")
        dispatch_cue("CARD", {"label": roast["label"], "subtitle": roast["subtitle"], "say": roast["card_say"], "duration": 12.0, "linger": 0.35}, env, profile_dir, pace_say=True)
        if not (_shutting_down.is_set() or has_pending_update() or has_restart_pending()):
            for c_cmd, c_val in (vis, ("WAIT", 0.8), ("SAY", roast["roast_say"]), ("WAIT", 3.0)):
                dispatch_cue(c_cmd, c_val, env, profile_dir, pace_say=False)
            wait_for_voice_or_live_interrupt(env, profile_dir)
        for pat in ("patronus_visual_shield", "conjure_window_overlay", MEDIA_OVERLAY_MARKER):
            subprocess.run(["pkill", "-f", pat], check=False)
        if _bgm_desired and not (_shutting_down.is_set() or has_pending_update() or has_restart_pending()):
            time.sleep(0.4)
            narrator.say("Returning to storytime.")
            wait_for_voice_or_live_interrupt(env, profile_dir)
    finally:
        _in_no_max_zone = False
        narrator._stage_dialogue_role = prev_role
        if prev_role in ("left", "right"):
            narrator._reannounce_after_break = True
        if not was_excl:
            narrator.exclusive_mode.clear()
        ensure_storytime_bgm_alive()


def perform_show(script):
    """Reads the sheet music list and executes it."""
    global _station_index
    if _shutting_down.is_set():
        return False
    # Idempotent safety net: whenever we start performing ANY fresh script --
    # normal playlist progression, a breaking-news restart, anything -- make
    # sure no stale "UPDATING" sentinel card is still lingering on screen.
    # This is a no-op the vast majority of the time, since the deploy-standby
    # handshake below already tears the card down deterministically the
    # instant the completion bell rings. It only does real work if that
    # earlier teardown somehow failed to land -- which is exactly the failure
    # case this exists to bound: the card cannot outlive more than one cycle.
    try:
        subprocess.run(["pkill", "-f", "card.py.*UPDATING"], check=False)
    except Exception:
        pass
    # Same idempotent backstop for the standby music loop. The marker is
    # baked into that loop's sh -c command line, so this cannot touch the
    # narrator's own aplay processes -- it only reaps an orphaned jukebox.
    try:
        subprocess.run(["pkill", "-f", MUSIC_MARKER], check=False)
    except Exception:
        pass
    hold_alice_until_cue1 = False
    if _is_reboot_alice_cover_active():
        start_storytime_bgm()
        Path(REBOOT_ALICE_STAMP_PATH).unlink(missing_ok=True)
        hold_alice_until_cue1 = True
    else:
        Path(REBOOT_ALICE_STAMP_PATH).unlink(missing_ok=True)
        stop_storytime_bgm()

    # Define the environment for the browser once
    env = os.environ.copy()
    env["DISPLAY"] = ":10.0"


    # --- NEW: Start the Timer ---
    global _show_boot_ts
    start_time = time.time()
    _show_boot_ts = start_time
    duration_seconds = SHOW_DURATION_MINUTES * 60

    # THE PITCH GRID. Derived from start_time, which is set two lines above and
    # never reset -- the same anchored-once pattern the cycle timer and the
    # standby deadline already use in this file. The first slot is one full
    # PITCH_INTERVAL out, preserving the old behavior of never forcing a break
    # immediately on a fresh restart cycle.
    next_pitch_time = next_slot(start_time, PITCH_INTERVAL, start_time)

    global _active_stage_article, _active_featured_id, _in_new_story_wrapup
    profile_dir = tempfile.mkdtemp(prefix="honeybot_fx_")
    global _announced_featured_sig
    active_article_id = get_featured_article_id()
    _active_featured_id = active_article_id
    if _announced_featured_sig is None:
        _announced_featured_sig = _current_storytime_signature(active_article_id)
    script_art = next(
        (str(val["article"]).strip() for cmd, val in (script or ()) if cmd in ("CARD", "OVERTURE") and isinstance(val, dict) and val.get("article")),
        "",
    )
    if script_art or active_article_id:
        _active_stage_article = script_art or str(active_article_id).strip()
        write_stage_state("narrator", "inactive", "inactive", article=_active_stage_article)

    try:
        for command, content in script:
            if _shutting_down.is_set():
                return False

            # --- The Timer Interrupt (2-min warning + 45s live-HUD announcement; deferred while viewers >= 2) ---
            rem_show = duration_seconds - (time.time() - _process_boot_ts)
            maybe_warn_scheduled_reboot(rem_show)
            if rem_show <= REBOOT_ANNOUNCE_LEAD_SECONDS:
                allowed, cur_v = can_scheduled_reboot_proceed()
                if allowed:
                    _clear_reboot_deferred(cur_v)
                    announce_scheduled_reboot()
                    return False
                _note_reboot_deferred(cur_v)

            # --- Chat Rewind / Jukebox / New-Story Cutover ---
            if check_restart_request():
                return _handle_restart_interrupt()
            pending_dj = peek_jukebox_dj_tag()
            jb_req = check_jukebox_request()
            if jb_req:
                stop_storytime_bgm()
                narrator.interrupt()
                play_pinball_sfx("plunger")
                narrator.say(format_jukebox_takeover_line(jb_req, pending_dj))
                try:
                    subprocess.run(["pkill", "firefox"], check=False)
                except Exception:
                    pass
                return ("JUKEBOX", jb_req)

            brk_res = _maybe_handle_breaking_update(env, profile_dir)
            if brk_res:
                return brk_res

            # One dispatcher, two rolls. Loop-control (timer, standby, breaking
            # news) stays above; the station-break trigger stays here; the brush
            # primitives live in dispatch_cue, shared by the article roll (trees)
            # and the forest roll (STATION_SEGMENTS beads in forest.py).
            live_msg = check_live_message()
            if live_msg:
                run_live_message(live_msg, env, profile_dir)
            if command == "SAY":
                rr_evt = check_rickroll_trigger()
                if rr_evt:
                    run_rickroll_break(rr_evt, env, profile_dir)
                    next_pitch_time = max(next_pitch_time, time.time() + 90.0)
            if command == "SAY" and time.time() >= next_pitch_time:
                # The Pervasive Pitch: play a forest bead as a station break
                # BEFORE the triggering sentence, preserving the article's flow.
                run_station_break(env, profile_dir)
                # RE-DERIVE, NEVER ACCUMULATE. The old line reset the timer to
                # "now" AFTER the break returned, so every cycle silently grew
                # by the break's own duration (~90-120s of real voice time per
                # bead) plus whatever overshoot the SAY-only check added. Over
                # a 240-minute show that is roughly four lost breaks, each at a
                # wandering position. next_slot() reads the grid instead.
                next_pitch_time = next_slot(start_time, PITCH_INTERVAL, time.time())

            if hold_alice_until_cue1 and command not in ("CARD", "BUMPER"):
                dismiss_reboot_cover_alice()
            dispatch_cue(command, content, env, profile_dir, pace_say=True)
            if hold_alice_until_cue1:
                hold_alice_until_cue1 = False
                dismiss_reboot_cover_alice()
            ensure_storytime_bgm_alive()
            if command in ("OVERTURE", "INTERMISSION"):
                next_pitch_time = next_slot(start_time, PITCH_INTERVAL, time.time() + 180.0)
            elif command in ("MEDIA", "IMAGE", "VIDEO"):
                next_pitch_time = max(next_pitch_time, time.time() + 30.0)
        if check_restart_request():
            return _handle_restart_interrupt()
        brk_end = _maybe_handle_breaking_update(env, profile_dir)
        if brk_end:
            return brk_end
        if script and not _shutting_down.is_set() and not has_pending_update() and not has_restart_pending():
            used_optics = run_station_break(env, profile_dir, is_end_of_loop=True)
            if not used_optics and not _shutting_down.is_set() and not has_pending_update():
                _conjure_detached_alice(passes=60, duration=45.0)
                time.sleep(7.5)
        brk_tail = _maybe_handle_breaking_update(env, profile_dir)
        if brk_tail:
            return brk_tail
    finally:
        stop_storytime_bgm()
        # CLEANUP: Destroy the memory of this session
        try:
            shutil.rmtree(profile_dir)
        except:
            pass


AB_SLOT_STATE_PATH = "/tmp/honeybot_ab_state.json"


def _sync_ab_slot_state(save_slot: int | None = None, state_path: str = AB_SLOT_STATE_PATH) -> int:
    """Persist or reload the active A/B Storytime slot (0=latest, 1=pinned), resetting on new featured stories."""
    import json as _ajson
    p, feat = Path(state_path), str(get_featured_article_id() or "")
    if save_slot is not None:
        slot_v = int(save_slot) % 2
        try:
            tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
            tmp.write_text(_ajson.dumps({"slot": slot_v, "featured": feat, "ts": round(time.time(), 3)}), encoding="utf-8")
            os.replace(tmp, p)
        except Exception:
            pass
        return slot_v
    try:
        if p.is_file():
            obj = _ajson.loads(p.read_text(encoding="utf-8"))
            if (time.time() - float(obj.get("ts") or 0.0)) <= max(14400.0, float(SHOW_DURATION_MINUTES * 60) + 900.0) and str(obj.get("featured") or "") == feat:
                return int(obj.get("slot") or 0) % 2
    except Exception:
        pass
    return 0


def start_director_track():
    """The Script for the Show. Runs in parallel to the Log Stream."""
    t_boot = time.time()
    reboot_cover_active = _is_reboot_alice_cover_active()
    if reboot_cover_active:
        start_storytime_bgm()
    ensure_cast_voice_models()
    narrator.warm_turn_cues()
    rem_boot = 5.0 - (time.time() - t_boot)
    if rem_boot > 0 and not _shutting_down.is_set():
        time.sleep(rem_boot)
    if _shutting_down.is_set():
        return
    if not reboot_cover_active:
        dismiss_reboot_cover_alice()

    # A publish-triggered restart (the [4/4] kill in flake.nix) births a fresh
    # process while .reading_trigger is still warm. Lead the very first cycle with
    # the newest article -- the breaking path Probe 2 already validated end to end --
    # instead of the cold "Greetings, entity" preamble. If content_loader failed to
    # import, score is None and the conditional short-circuits to False before
    # trigger_is_fresh is ever looked up; a stale or absent trigger also yields
    # False, leaving a genuine idle cold start completely unchanged.
    global _announced_featured_sig
    _announced_featured_sig = _current_storytime_signature() if score else None
    breaking = trigger_is_fresh() if score else False
    if breaking:
        check_for_updates()
    jukebox_idx = None
    is_jukebox_detour = False
    ab_slot = _sync_ab_slot_state(0) if breaking else _sync_ab_slot_state(None)
    first_cycle = True
    while not _shutting_down.is_set():
        if score:
            try:
                import importlib
                importlib.reload(score)
            except Exception:
                pass
            if jukebox_idx is None:
                _sync_ab_slot_state(ab_slot)
            current_script = score.get_script(breaking=breaking, jukebox_index=jukebox_idx, ab_slot=ab_slot)
            if globals().get("_restart_skip_overture"):
                current_script = _strip_restart_overture(current_script)
                globals()["_restart_skip_overture"] = False
            if first_cycle:
                first_cycle = False
                if reboot_cover_active:
                    wait_for_reboot_cover_alice()
            if _shutting_down.is_set():
                break
            result = perform_show(current_script)
            if isinstance(result, tuple) and len(result) == 2 and result[0] == "JUKEBOX":
                jukebox_idx = int(result[1])
                is_jukebox_detour = True
                breaking = True
            elif isinstance(result, tuple) and len(result) == 2 and result[0] == "RESTART":
                jukebox_idx = int(result[1]) if result[1] is not None else jukebox_idx
                is_jukebox_detour = False
                breaking = True
                globals()["_restart_skip_overture"] = True
            else:
                jukebox_idx = None
                breaking = (result == "BREAKING")
                if breaking:
                    ab_slot = _sync_ab_slot_state(0)
                elif (not is_jukebox_detour) and (result is not False):
                    ab_slot = _sync_ab_slot_state((ab_slot + 1) % 2)
                is_jukebox_detour = False

        else:
            narrator.say("Error. Show module not found.")
            time.sleep(30)


def run_logs():
    """Launch the Logs visualizer."""
    # print("🌊 Launching Log Stream...") # Commented out to save TUI
    script_dir = Path(__file__).parent
    logs_script = script_dir / "logs.py"

    # Start the Heartbeat
    heartbeat = Heartbeat(interval=90)
    heartbeat.start()

    try:
        tail_proc = subprocess.Popen(
            ["tail", "-f", "/var/log/nginx/access.log"],
            stdout=subprocess.PIPE
        )

        subprocess.run(
            [sys.executable, str(logs_script)],
            stdin=tail_proc.stdout,
            check=True
        )
    except KeyboardInterrupt:
        pass
    finally:
        heartbeat.stop()
        tail_proc.terminate()
        heartbeat.join(timeout=1)



def main():
    global _process_boot_ts, _reboot_warned, _reboot_announced, _reboot_deferred_since
    _process_boot_ts = time.time()
    _reboot_warned = False
    _reboot_announced = False
    _reboot_deferred_since = None
    _reap_orphaned_tts_and_overlays()
    write_stage_state("narrator", "inactive", "inactive")
    atexit.register(stop_storytime_bgm)
    atexit.register(_reap_orphaned_tts_and_overlays)
    narrator.start()
    director = threading.Thread(target=start_director_track, daemon=True)
    director.start()

    # --- THE SHOW SEQUENCE ---

    # PARKED: the sequential report prelude below is being re-homed as on-demand
    # station-break overlays, summoned via the WINDOW cue / `window` command and
    # paired with their own narration (the JS-trapdoor story over radar, the
    # AI-ingestion bars over education, etc). Left commented as hooks so the old
    # boot slideshow can be restored or cherry-picked later. The "Amazon and
    # Meta" line lives here with education.py on purpose -- that's the report it
    # was always meant to narrate over.
    #
    # # Scene 1: The Executive Summary
    # narrator.say("Initiating daily traffic analysis. These are the top site-surfer useragents; human, AI or otherwise.")
    # run_tui_app("report.py", duration=0.5)  # 30 seconds
    #
    # # Scene: The Education Monitor
    # narrator.say("Did you know that Amazon and Meta are top content scrapers? ")
    # run_tui_app("education.py", duration=0.5) # 30 seconds
    #
    # # Scene: Semantic Routing
    # # narrator.say("Analyzing ingestion vectors. Who is using the front door, and who found the loading dock?")
    # run_tui_app("routing.py", duration=0.5) # 30 seconds
    #
    # # Scene: The Radar (Intelligence)
    # # narrator.say("A bulletproof JavaScript captcha was just implemented. Check back for updated reports.")
    # run_tui_app("radar.py", duration=0.5)   # 30 seconds

    # Scene 3: The Deep Stream (Logs)
    NARRATOR_SAYS = (
        "Now I read from inside the live A.I. Fishtank Pinball playfield monitoring our origin wire. "
        "Bounce Claude, Chat G P T, Perplexity, or Grok off our bumpers, grab your own Sun Pug at Sun Pug dot eye oh, or connect at Mike L E V dot eye N slash discord. "
        "Now, curtain up on Story-Time! "
    )
    if not score:
        narrator.say(NARRATOR_SAYS)

    # Station ID Logic Update: Reset the pitch timer here so it doesn't fire immediately
    # We rely on last_pitch_time being initialized in perform_show, but for the main loop:
    # (Since perform_show is independent, we just let logs.py run)

    interrupted = False
    try:
        run_tui_app("logs.py", duration=SHOW_DURATION_MINUTES)
    except KeyboardInterrupt:
        interrupted = True
        if not _graceful_reboot_requested:
            _shutting_down.set()
    finally:
        if (not interrupted) or _graceful_reboot_requested:
            announce_scheduled_reboot()
        _shutting_down.set()
        narrator.stop()
        _reap_orphaned_tts_and_overlays()
    if interrupted:
        sys.exit(130)


def trigger_station_bead_live(target_spec="pirates", out_path="/home/mike/www/mikelev.in/.live_message"):
    """Queue a specific station-break bead (Card + Report Window/Patronus + Narration) via .live_message."""
    import json as _json
    _reload_forest_module()
    if not STATION_SEGMENTS:
        return None
    q_raw = str(target_spec or "pirates").strip().lower()
    q = _PATRONUS_ALIASES.get(q_raw, q_raw)
    if q in ("overture", "intermission"):
        spoken_info, _ = resolve_current_article_info()
        m_title = re.search(r"titled:\s*(.+?)\.\s*To read", spoken_info)
        art_title = m_title.group(1).strip() if m_title else "our latest technical journal entry"
        payload = {"cues": [(q.upper(), {"title": art_title})], "pre_pause": 1.2, "card": q.upper()}
        if out_path:
            p = Path(out_path)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(_json.dumps(payload), encoding="utf-8")
            tmp.replace(p)
        return payload
    chosen_bead = None
    if q in ARCHIVED_STATION_BEADS:
        chosen_bead = ARCHIVED_STATION_BEADS[q]
    elif q_raw in ARCHIVED_STATION_BEADS:
        chosen_bead = ARCHIVED_STATION_BEADS[q_raw]
    elif q.isdigit():
        chosen_bead = STATION_SEGMENTS[int(q) % len(STATION_SEGMENTS)]
    else:
        all_beads = (*STATION_SEGMENTS, *ARCHIVED_STATION_BEADS.values())
        for bead in all_beads:
            id_parts = []
            for idx, (cmd, val) in enumerate(bead):
                if idx == 0 and cmd == "CARD" and isinstance(val, dict):
                    id_parts.append(str(val.get("label") or ""))
                elif cmd == "WINDOW":
                    id_parts.append(str(val))
                elif cmd == "PATRONUS":
                    id_parts.append(str(val.get("key") if isinstance(val, dict) else val))
                elif cmd == "OPTICS_SLOT":
                    id_parts.append("optics_slot")
            head_id = " ".join(id_parts).lower()
            if f":{q}" in head_id or q in head_id or q_raw in head_id:
                chosen_bead = bead
                break
        if chosen_bead is None:
            for bead in all_beads:
                bead_str = " ".join(str(x) for x in bead).lower()
                if f":{q}" in bead_str or q in bead_str:
                    chosen_bead = bead
                    break
    if chosen_bead is None:
        chosen_bead = STATION_SEGMENTS[-1]
    if any(cmd == "OPTICS_SLOT" for cmd, _ in chosen_bead):
        payload = {"cues": chosen_bead, "pre_pause": 1.5, "card": "911 LLM\nOPTICS"}
        if out_path:
            p = Path(out_path)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(_json.dumps(payload), encoding="utf-8")
            tmp.replace(p)
        return payload
    card_label = "STATION\nREPORT"
    card_say = ""
    window_spec = None
    patronus_key = None
    media_spec = None
    story_lines = []
    for idx, (cmd, val) in enumerate(chosen_bead):
        if idx == 0 and cmd == "CARD" and isinstance(val, dict):
            card_label = str(val.get("label") or card_label)
            card_say = str(val.get("say") or "")
        elif cmd == "WINDOW":
            window_spec = str(val)
        elif cmd == "PATRONUS":
            patronus_key = val.get("key") if isinstance(val, dict) else str(val)
        elif cmd in ("MEDIA", "IMAGE", "VIDEO"):
            if isinstance(val, dict):
                m_p = str(val.get("path") or val.get("url") or val.get("key") or "").strip()
                m_d = val.get("duration")
                media_spec = f"{m_p}:{float(m_d):g}" if (m_p and m_d is not None) else m_p
            else:
                media_spec = str(val).strip()
        elif idx >= 1 and cmd == "SAY":
            line_str = str(val)
            if "{LIVE_REPORT:" in line_str:
                try:
                    from forest import resolve_dynamic_report_speech
                    line_str = resolve_dynamic_report_speech(line_str)
                except Exception:
                    pass
            story_lines.append(line_str)
    if not window_spec and not patronus_key and not media_spec:
        payload = {"cues": chosen_bead, "pre_pause": 1.2, "card": card_label}
        if out_path:
            p = Path(out_path)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(_json.dumps(payload), encoding="utf-8")
            tmp.replace(p)
        return payload
    full_say = " ".join(s.strip() for s in [card_say, *story_lines] if s and s.strip())
    rep_linger = float(getattr(_forest_mod, "REPORT_POST_LINGER_SECONDS", 2)) if window_spec else 6.0
    payload = {
        "card": card_label,
        "say": full_say,
        "duration": 55.0,
        "linger": rep_linger,
    }
    if patronus_key == "rickroll_teapot":
        w_ov = _resolve_rickroll_weebo_path()
        if w_ov:
            patronus_key, media_spec = None, f"{w_ov}:35"
    if window_spec:
        payload["window"] = window_spec
    elif patronus_key:
        payload["patronus"] = patronus_key
    elif media_spec:
        payload["media"] = media_spec
    if out_path:
        p = Path(out_path)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(_json.dumps(payload), encoding="utf-8")
        tmp.replace(p)
    return payload


if __name__ == "__main__":
    register_signal_handlers()
    if len(sys.argv) >= 3 and sys.argv[1] == "--conjure-media":
        raw_dur = float(sys.argv[3]) if len(sys.argv) >= 4 else 0.0
        dur_arg = raw_dur if raw_dur > 0 else None
        mute_arg = "--mute" in sys.argv[4:]
        trig_arg = "auto" if "--auto-max" in sys.argv[4:] else ("chat" if "--chat-max" in sys.argv[4:] else ("force" if "--force-max" in sys.argv[4:] else "auto"))
        conjure_media(sys.argv[2], duration=dur_arg, mute=mute_arg, _direct=True, trigger_mode=trig_arg)
        sys.exit(0)
    if len(sys.argv) >= 2 and sys.argv[1] in ("--patronus", "--art"):
        art_arg = resolve_patronus_key(sys.argv[2] if len(sys.argv) >= 3 else "mechanical_man")
        dur_arg = float(sys.argv[3]) if len(sys.argv) >= 4 else 20.0
        for pat in ("conjure_window_overlay", "patronus_visual_shield"):
            subprocess.run(["pkill", "-f", pat], check=False)
        conjure_patronus(art_arg, duration=dur_arg)
        sys.exit(0)
    if len(sys.argv) >= 2 and sys.argv[1] == "--report":
        mode_arg = sys.argv[2] if len(sys.argv) >= 3 else "pirates"
        dur_arg = float(sys.argv[3]) if len(sys.argv) >= 4 else 45.0
        for pat in ("conjure_window_overlay", "patronus_visual_shield"):
            subprocess.run(["pkill", "-f", pat], check=False)
        resolved_art = resolve_patronus_key(mode_arg)
        if resolved_art in ("white_rabbit", "optics_triptych", "ai_pachinko", "mechanical_man", "flyball_governor", "canal_lock", "player_piano", "clipboard", "bunny_trail", "ai_stack_combo", "deployment_context", "honeybot_pipeline", "workspace_tree", "forcing_pair", "tittle_drop", "rickroll_teapot"):
            conjure_patronus(resolved_art, duration=dur_arg)
        else:
            conjure_window("forest.py", duration=dur_arg, args=[mode_arg])
        sys.exit(0)
    if len(sys.argv) >= 2 and sys.argv[1] == "--bead":
        spec_arg = sys.argv[2] if len(sys.argv) >= 3 else "pirates"
        res = trigger_station_bead_live(spec_arg)
        print(f"📡 Queued station-break bead '{spec_arg}' -> card={res.get('card')!r} window={res.get('window') or res.get('patronus')!r}")
        sys.exit(0)
    acquire_singleton_lock()
    main()
