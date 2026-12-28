#!/usr/bin/env python3
"""
ytstage.py — LAN-to-DMZ Live Stage Projector for Honeybot (:10.0 OBS Broadcast).

Commands (via flake.nix wrappers `ytapp` and `ytvim`):
  • ytapp [start] [/path|optics] [--say "Intro"]  Project local Pipulate FastHTML app (localhost:5001)
                                                  onto Honeybot :10.0 via SSH reverse tunnel (15001).
  • ytapp say "Commentary..."                     Speak scripted Piper TTS on Honeybot's live audio bus.
  • ytapp status                                  Check reverse tunnel & Honeybot Firefox stage window.
  • ytapp stop                                    Dismiss Firefox stage window, resume Storytime, & close tunnel.
  • ytvim [start]                                 Pop fullscreen Alacritty stage window on Honeybot :10.0
                                                  and stream local terminal/Neovim session live.
  • ytvim status                                  Check Honeybot Alacritty stage window status.
  • ytvim stop                                    Dismiss Alacritty stage window & resume Storytime on Honeybot.
"""

import argparse
import base64
import fcntl
import json
from pathlib import Path
import os
import pty
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
from urllib.parse import quote
import urllib.request

def _parse_port_env(var_name: str, default: int) -> int:
    raw = os.environ.get(var_name, "").strip()
    if raw.isdigit():
        port = int(raw)
        if 1 <= port <= 65535:
            return port
    return default


HONEYBOT_HOST = os.environ.get("PIPULATE_HONEYBOT_HOST", "honeybot")
LOCAL_PORT = _parse_port_env("PIPULATE_PORT", 5001)
STAGE_PORT = _parse_port_env("PIPULATE_STAGE_PORT", 5002)
STAGE_DIR = Path(
    os.path.expanduser(os.environ.get("PIPULATE_STAGE_DIR", "~/.local/share/pipulate/stage"))
)
STUDIO_DIR = Path(
    os.path.expanduser(os.environ.get("PIPULATE_STUDIO_DIR", "~/.local/share/pipulate/studio"))
)


def _prime_x11_env(disp: str) -> dict[str, str]:
    """Clean system X11 env for local Prime/Studio apps (Mesa GLVND on virtual Xvfb displays)."""
    env = {k: v for k, v in os.environ.items() if k not in ("LD_LIBRARY_PATH", "SESSION_MANAGER", "DESKTOP_STARTUP_ID")}
    if Path("/run/opengl-driver/lib").is_dir():
        env["LD_LIBRARY_PATH"] = "/run/opengl-driver/lib"
    p_sock = Path(f"/run/user/{os.getuid()}/pulse/native")
    if p_sock.exists() and "PULSE_SERVER" not in env:
        env["PULSE_SERVER"] = f"unix:{p_sock}"
    env["PATH"] = "/run/current-system/sw/bin:" + env.get("PATH", "")
    env["DISPLAY"] = disp
    if disp.lstrip(":").split(".")[0] not in ("", "0", "1"):
        env.update({"LIBGL_ALWAYS_SOFTWARE": "1", "__GLX_VENDOR_LIBRARY_NAME": "mesa", "MOZ_WEBRENDER": "0"})
    return env
STAGE_MAX_AGE_SEC = int(os.environ.get("PIPULATE_STAGE_MAX_AGE", "43200"))
STAGE_FD_RATIO_MAX = 0.65
STAGE_FD_ABS_MAX = int(os.environ.get("PIPULATE_STAGE_FD_MAX", "1536"))
STAGE_HEAL_MARKER = "=== YTSTAGE STAGE SYNC"
REMOTE_TUNNEL_PORT = 15001
STAGE_PROFILE_DIR = "/tmp/honeybot_ytapp_profile"
STAGE_PROFILE_PGREP = "[/]tmp/honeybot_ytapp_profile"
DARK_FIREFOX_PREFS = (
    'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);\n'
    'user_pref("ui.systemUsesDarkTheme", 1);\n'
    'user_pref("layout.css.prefers-color-scheme.content-override", 0);\n'
    'user_pref("browser.theme.content-theme", 0);\n'
    'user_pref("browser.theme.toolbar-theme", 0);\n'
    'user_pref("browser.display.background_color", "#0b0f19");\n'
    'user_pref("browser.display.background_color.dark", "#0b0f19");\n'
    'user_pref("browser.startup.blankWindow", false);\n'
    'user_pref("browser.sessionstore.resume_from_crash", false);\n'
    'user_pref("browser.shell.checkDefaultBrowser", false);\n'
    'user_pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);\n'
    'user_pref("trailhead.firstrun.didSeeAboutWelcome", true);\n'
    'user_pref("browser.startup.homepage_override.mstone", "ignore");\n'
    'user_pref("media.autoplay.default", 0);\n'
    'user_pref("media.autoplay.blocking_policy", 0);\n'
    'user_pref("browser.download.folderList", 2);\n'
    'user_pref("browser.download.dir", "/tmp/honeybot_ytapp_profile/downloads");\n'
    'user_pref("browser.download.useDownloadDir", true);\n'
    'user_pref("browser.startup.page", 0);\n'
    'user_pref("browser.startup.homepage", "about:blank");\n'
    'user_pref("toolkit.cosmeticAnimations.enabled", false);\n'
)
DARK_USERCHROME_CSS = (
    ":root, window, #main-window, #navigator-toolbox, #tabbrowser-tabpanels, "
    "tabpanels, browser, #appcontent, #browser { "
    "background: #0b0f19 !important; background-color: #0b0f19 !important; }\n"
)
DARK_USERCONTENT_CSS = (
    '@-moz-document url("about:blank"), url("about:newtab"), url("about:home") { '
    "html, body { background: #0b0f19 !important; background-color: #0b0f19 !important; } }\n"
)
KIOSK_HIDE_TOOLBAR_CSS = (
    "#navigator-toolbox, #TabsToolbar, #nav-bar, #PersonalToolbar, #titlebar "
    "{ visibility: collapse !important; min-height: 0 !important; max-height: 0 !important; opacity: 0 !important; }\n"
)
def _ensure_foley_wavs() -> tuple[Path, Path]:
    import math
    import wave
    key_w, ret_w = Path("/tmp/pipulate_foley_key.wav"), Path("/tmp/pipulate_foley_ret.wav")
    for wp, f1, f2, dec, amp in ((key_w, 1450.0, 2700.0, 260.0, 4200), (ret_w, 820.0, 1350.0, 190.0, 5600)):
        if not wp.is_file():
            pcm = b"".join(struct.pack("<h", int(amp * math.exp(-t * dec) * (math.sin(6.28318 * f1 * t) + 0.5 * math.sin(6.28318 * f2 * t)) / 1.5)) for i in range(336) for t in (i / 24000.0,))
            with wave.open(str(wp), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(24000)
                wf.writeframes(pcm)
    return key_w, ret_w
def _make_studio_foley(enabled: bool, x_env: dict[str, str]):
    sink = os.environ.get("PIPULATE_AUDIO_SINK", "").strip()
    paplay = shutil.which("paplay", path=x_env.get("PATH", "")) if (enabled and sink) else None
    if not paplay:
        return lambda _ch: None
    key_w, ret_w, last_t = *_ensure_foley_wavs(), [0.0]
    def _click(ch: str) -> None:
        now = time.monotonic()
        if ch == "\r" or (now - last_t[0]) >= 0.045:
            last_t[0] = now
            subprocess.Popen([paplay, f"--device={sink}", str(ret_w if ch == "\r" else key_w)], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return _click
def _promote_kiosk_firefox(x_env: dict[str, str], cover_title: str = "") -> str:
    if not shutil.which("wmctrl", path=x_env.get("PATH", "")):
        return ""
    ready_toks, first_seen, ff_wid = ("Pipulate", "Home", "Hello", "Optics", "911", "Introduction", "127.0.0.1"), 0.0, ""
    for _ in range(36):
        time.sleep(0.12)
        lines = (subprocess.run(["wmctrl", "-l"], env=x_env, capture_output=True, text=True, check=False).stdout or "").splitlines()
        cand = [ln for ln in lines if (not cover_title or cover_title not in ln) and ("Firefox" in ln or any(k in ln for k in ready_toks))]
        if cand:
            ff_wid, first_seen = cand[-1].split()[0], (first_seen or time.monotonic())
            if any(k in cand[-1] for k in ready_toks) or (time.monotonic() - first_seen) >= 0.85:
                break
    if ff_wid:
        time.sleep(0.28)
        subprocess.run(["wmctrl", "-i", "-r", ff_wid, "-b", "add,fullscreen,above,skip_taskbar,skip_pager"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if cover_title:
            subprocess.run(["wmctrl", "-r", cover_title, "-b", "remove,above"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        subprocess.run(["wmctrl", "-i", "-a", ff_wid], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return ff_wid
VIM_ANSI_FIFO = "/tmp/ytvim.ansi"
WEEBO_STAGE_PAUSE_FILE = "/tmp/honeybot_weebo_active"
STREAM_LOCK_PATH = "/tmp/honeybot-stream.py.lock"
STAGE_PAUSED_PIDS_FILE = "/tmp/honeybot_ytstage_paused.json"
STAGE_AUDIO_BRIDGE_FILE = "/tmp/pipulate_ytstage_audio.json"
OPTICS_SLOT_FILE = "/tmp/honeybot_optics_slot.json"
YTBREAKS_TMUX_SESSION = "ytbreaks"
YTBREAKS_LOG_FILE = "/tmp/ytbreaks.log"
YTBREAKS_MANUAL_STOP_FILE = "/tmp/ytbreaks.manual_stop"
PAID_DEED_WINDOW_SEC = int(os.environ.get("PIPULATE_PAID_DEED_WINDOW_SEC", "86400"))
STAGE_ROTATION_FILE = Path.home() / ".config" / "pipulate" / "stage_rotation.json"
STAGE_DEMO_ROTATION = ("optics", "vim")
STAGE_RECEIPTS_FILE = Path("/tmp/pipulate_stage_receipts.json")
_ANSI_QUERY_RE = re.compile(
    rb"\x1b(?:\[[>=]?0?c|\[\??[56]n|\[>0?q|\[\?u|\[1[468]t|\[\??\d+\$p"
    rb"|\](?:4;\d+|1[012]);\?(?:\x07|\x1b\\)|P[+$]q[\s\S]*?\x1b\\)"
)
_INCOMPLETE_ESC_RE = re.compile(
    rb"(?:\x1b\][^\x07\x1b]{0,48}\x1b?|\x1bP[^\x1b]{0,48}\x1b?|\x1b(?:\[[0-?]*[ -/]*)?)$"
)


def _record_stage_receipt(kind: str, surface: str, ok: bool, detail: str = "") -> None:
    try:
        data = json.loads(STAGE_RECEIPTS_FILE.read_text(encoding="utf-8")) if STAGE_RECEIPTS_FILE.is_file() else {}
    except Exception:
        data = {}
    data[f"{kind}:{surface}"] = {"ok": bool(ok), "ts": round(time.time(), 3), "iso": time.strftime("%Y-%m-%d %H:%M:%S"), "detail": detail}
    try:
        STAGE_RECEIPTS_FILE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def _next_stage_break_demo(rotation_path: Path = STAGE_ROTATION_FILE) -> str:
    """Return the next ambient station-break demo ('optics' or 'vim') and advance 0600 rotation state."""
    rp = Path(rotation_path).expanduser()
    idx = 0
    try:
        if rp.is_file():
            idx = int(json.loads(rp.read_text(encoding="utf-8")).get("next_idx", 0))
    except Exception:
        idx = 0
    choice = STAGE_DEMO_ROTATION[idx % len(STAGE_DEMO_ROTATION)]
    try:
        rp.parent.mkdir(parents=True, exist_ok=True)
        tmp = rp.with_suffix(".json.tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"next_idx": (idx + 1) % len(STAGE_DEMO_ROTATION), "last_demo": choice}, fh)
            fh.write("\n")
        tmp.replace(rp)
    except OSError:
        pass
    return choice


def _finalize_stage_deed_zip(
    deed_path: Path | None,
    watch_roots: list[Path] | tuple[Path, ...] | None = None,
    paid_exempt: bool = False,
    window_sec: int = PAID_DEED_WINDOW_SEC,
    now_ts: float | None = None,
    target_port: int = STAGE_PORT,
) -> dict:
    """Delete throwaway free-show optics_deed.zip immediately; exempt paid $250 deeds for window_sec."""
    now = time.time() if now_ts is None else float(now_ts)
    if watch_roots is None:
        repo_root = Path(__file__).resolve().parents[1]
        bases = [STAGE_DIR, repo_root] if target_port == STAGE_PORT else [repo_root, STAGE_DIR]
        watch_roots = [b / "browser_cache" for b in bases]
    deleted, exempted = [], None
    if deed_path is not None:
        dp = Path(deed_path)
        stamp = dp.with_name(dp.name + ".paid_until")
        if paid_exempt and window_sec > 0:
            try:
                stamp.write_text(f"{now + window_sec:.3f}\n", encoding="utf-8")
                exempted = str(dp)
            except OSError:
                pass
        else:
            dp.unlink(missing_ok=True)
            stamp.unlink(missing_ok=True)
            deleted.append(str(dp))
    for root in watch_roots:
        for zp in (Path(root).rglob("optics_deed*.zip") if Path(root).is_dir() else ()):
            if exempted and str(zp) == exempted:
                continue
            st_p = zp.with_name(zp.name + ".paid_until")
            if st_p.is_file():
                try:
                    if float(st_p.read_text(encoding="utf-8").strip() or "0") > now:
                        continue
                except (OSError, ValueError):
                    pass
                st_p.unlink(missing_ok=True)
            try:
                if (now - zp.stat().st_mtime) >= 60.0:
                    zp.unlink(missing_ok=True)
                    deleted.append(str(zp))
            except OSError:
                continue
    return {"deleted": deleted, "exempted": exempted}
DEFAULT_OPTICS_SIFT_TEXT = (
    "Capturing live wire headers, raw HTML source, hydrated DOM, and RFC 9110 Markdown right now. "
    "This tool can be yours — you can just go get it at SunPug.io and join the army of AI-Readiness Consultants, "
    "and step inside our Founding 1,000 practitioner chat at mikelev.in/discord."
)
DEFAULT_OPTICS_OUTRO_TEXT = (
    # "Every tool you just watched can be yours right now, in this single sitting. "
    # "Go get your own Sun Pug at Sun Pug dot I O "
    # "and join us on Discord at Mike Lev dot I N slash discord. "
    "Returning now to the AI Fishtank Pinball Machine with Storytime."
)


def _manage_ytbreaks_daemon(action: str, dry_run: bool = False) -> int:
    """Start, ensure, stop, or inspect the background tmux 'ytbreaks' (ytapp watch-breaks) session on Prime."""
    repo_root = Path(__file__).resolve().parents[1]
    log_path = Path(YTBREAKS_LOG_FILE)
    if dry_run:
        print(f"🔭 [DRY RUN] ytbreaks daemon action={action} (session={YTBREAKS_TMUX_SESSION}, log={log_path})")
        return 0
    is_running = (
        subprocess.run(
            ["tmux", "has-session", "-t", YTBREAKS_TMUX_SESSION],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        == 0
    )
    if action == "watch-status":
        print(f"📡 ytbreaks daemon: {'RUNNING (tmux session: ' + YTBREAKS_TMUX_SESSION + ')' if is_running else 'STOPPED'}")
        if log_path.is_file():
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]
            if lines:
                print(f"--- Last {len(lines)} line(s) of {log_path} ---")
                for ln in lines:
                    print(f"   {ln}")
        return 0
    if action == "watch-stop":
        Path(YTBREAKS_MANUAL_STOP_FILE).write_text(f"{time.time():.0f}\n", encoding="utf-8")
        if is_running:
            subprocess.run(["tmux", "kill-session", "-t", YTBREAKS_TMUX_SESSION], check=False)
            print(f"🛑 Stopped background tmux session '{YTBREAKS_TMUX_SESSION}'.")
        else:
            print(f"ℹ️  No background '{YTBREAKS_TMUX_SESSION}' tmux session was running.")
        return 0
    if action == "watch-log":
        if not is_running:
            rc = _manage_ytbreaks_daemon("daemon", dry_run=False)
            if rc != 0:
                return rc
        if not sys.stdout.isatty():
            return _manage_ytbreaks_daemon("watch-status", dry_run=False)
        subprocess.run(["tmux", "bind-key", "-n", "q", "detach-client"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        try:
            subprocess.run(["tmux", "attach-session", "-r", "-t", YTBREAKS_TMUX_SESSION], check=False)
        finally:
            subprocess.run(["tmux", "unbind-key", "-n", "q"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return 0
    stop_latch = Path(YTBREAKS_MANUAL_STOP_FILE)
    if action == "ensure-daemon":
        if is_running or stop_latch.is_file():
            return 0
    else:
        stop_latch.unlink(missing_ok=True)
    if is_running:
        subprocess.run(["tmux", "kill-session", "-t", YTBREAKS_TMUX_SESSION], check=False)
    py_bin = repo_root / ".venv" / "bin" / "python"
    if not py_bin.is_file():
        py_bin = Path(sys.executable)
    script_path = Path(__file__).resolve()
    cmd_str = f"while :; do PYTHONUNBUFFERED=1 {py_bin} {script_path} app watch-breaks 2>&1 | tee -a {log_path}; sleep 3; done"
    res = subprocess.run(
        ["tmux", "new-session", "-d", "-s", YTBREAKS_TMUX_SESSION, "-c", str(repo_root), cmd_str],
        check=False,
    )
    if res.returncode == 0:
        target_port = _resolve_target_port()
        for opt, val in (
            ("status", "on"),
            ("status-style", "bg=colour235,fg=colour46,bold"),
            ("status-left-length", "48"),
            ("status-left", f" 🎬 YTBREAKS OPTICS WATCHER ({REMOTE_TUNNEL_PORT}->{target_port}) "),
            ("status-right-length", "64"),
            ("status-right", " EXIT (KEEP RUNNING): Press q OR Ctrl+b then d "),
        ):
            subprocess.run(
                ["tmux", "set-option", "-t", YTBREAKS_TMUX_SESSION, opt, val],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        print(f"🎬 Started background '{YTBREAKS_TMUX_SESSION}' (`ytapp watch-breaks`) daemon in tmux.")
        print("   • Check Optics watcher: ytbreaks   (or `ytapp watch-log` — press `q` to detach)")
        print("   • Stop Optics watcher : ytapp watch-stop")
        return 0
    print(f"❌ Failed to start tmux session '{YTBREAKS_TMUX_SESSION}'.")
    return 1

REMOTE_PAUSE_SNIPPET = """
def _pause_honeybot_stage(pause_audio=True):
    import json, os, pathlib, signal, time
    paused = []
    try:
        pathlib.Path("/tmp/honeybot_weebo_active").write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass
    my_pid, parent_pid = os.getpid(), os.getppid()
    lock_p = pathlib.Path("/tmp/honeybot-stream.py.lock")
    raw_lp = lock_p.read_text(encoding="utf-8", errors="ignore").strip() if lock_p.is_file() else ""
    if raw_lp.isdigit() and int(raw_lp) not in (my_pid, parent_pid):
        try:
            os.kill(int(raw_lp), signal.SIGSTOP)
            paused.append(int(raw_lp))
        except Exception:
            pass
    ppid_map, cmd_map, comm_map = dict(), dict(), dict()
    for p in sorted(pathlib.Path("/proc").glob("[0-9]*/cmdline")):
        try:
            pid = int(p.parent.name)
            cmd_map[pid] = p.read_bytes().replace(b"\\x00", b" ").decode("utf-8", errors="ignore")
            comm_map[pid] = (p.parent / "comm").read_text(encoding="utf-8", errors="ignore").strip().lower()
            st = (p.parent / "stat").read_text(encoding="utf-8", errors="ignore")
            ppid_map[pid] = int(st.rsplit(")", 1)[1].split()[1])
        except Exception:
            continue
    protected = set((1, my_pid, parent_pid))
    if raw_lp.isdigit():
        protected.add(int(raw_lp))
    for pid, cmd in list(cmd_map.items()):
        is_core = (
            ("scripts/stream.py" in cmd and "--bead" not in cmd)
            or any(k in cmd for k in ("scripts/logs.py", "access.log", "xfce4-session", "xfwm4"))
            or comm_map.get(pid) in ("obs", ".obs-wrapped")
        )
        if is_core or pid in paused:
            cur = pid
            while cur and cur not in protected:
                protected.add(cur)
                cur = ppid_map.get(cur, 0)
    overlay_pids = [
        pid for pid, cmd in cmd_map.items()
        if pid not in protected and (
            "alacritty" in comm_map.get(pid, "")
            or any(k in cmd for k in ("alacritty", "ascii_displays", "patronus_visual_shield", "conjure_window", "honeybot_ull_greet", "falling_alice_overlay", "honeybot_report_"))
        )
    ]
    for pid in overlay_pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
    if overlay_pids:
        time.sleep(0.15)
        for pid in overlay_pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
    bgm_running = False
    for p in sorted(pathlib.Path("/proc").glob("[0-9]*/cmdline")):
        try:
            pid = int(p.parent.name)
            if pid in (my_pid, parent_pid) or pid in paused:
                continue
            raw = p.read_bytes().replace(b"\\x00", b" ").decode("utf-8", errors="ignore")
            if "honeybot-storytime-bgm" in raw or ("aplay" in raw and "dripulate.wav" in raw):
                bgm_running = True
                try:
                    os.kill(pid, signal.SIGCONT)
                except Exception:
                    pass
                continue
            if pause_audio and (
                ("aplay" in raw and ("-t raw" in raw or "honeybot_tts" in raw or "tick.wav" in raw))
                or ("piper" in raw and "output_raw" in raw)
            ):
                os.kill(pid, signal.SIGSTOP)
                paused.append(pid)
        except Exception:
            continue
    bgm_wav = pathlib.Path("/home/mike/www/mikelev.in/assets/sounds/dripulate.wav")
    if not bgm_running and bgm_wav.is_file() and os.environ.get("HONEYBOT_NO_AUDIO") != "1":
        try:
            import subprocess as _sp
            bgm_env = os.environ.copy()
            bgm_env["PATH"] = "/etc/profiles/per-user/mike/bin:/home/mike/.nix-profile/bin:/run/current-system/sw/bin:/usr/bin:/bin:" + bgm_env.get("PATH", "")
            _sp.Popen(
                ["sh", "-c", 'while :; do aplay -q -D default "/home/mike/www/mikelev.in/assets/sounds/dripulate.wav"; sleep 0.2; done # honeybot-storytime-bgm'],
                env=bgm_env,
                stdout=_sp.DEVNULL,
                stderr=_sp.DEVNULL,
                preexec_fn=os.setsid,
            )
        except Exception:
            pass
    try:
        pathlib.Path("/tmp/honeybot_ytstage_paused.json").write_text(json.dumps(paused), encoding="utf-8")
    except Exception:
        pass
"""

REMOTE_RESUME_SNIPPET = """
import json, os, pathlib, signal
pathlib.Path("/tmp/honeybot_weebo_active").unlink(missing_ok=True)
paused = []
state_p = pathlib.Path("/tmp/honeybot_ytstage_paused.json")
if state_p.is_file():
    try:
        paused = json.loads(state_p.read_text(encoding="utf-8"))
    except Exception:
        paused = []
    state_p.unlink(missing_ok=True)
lock_p = pathlib.Path("/tmp/honeybot-stream.py.lock")
if lock_p.is_file():
    raw_lp = lock_p.read_text(encoding="utf-8", errors="ignore").strip()
    if raw_lp.isdigit() and int(raw_lp) not in paused:
        paused.append(int(raw_lp))
resumed = set()
for pid in paused:
    try:
        os.kill(int(pid), signal.SIGCONT)
        resumed.add(int(pid))
    except Exception:
        pass
for p in sorted(pathlib.Path("/proc").glob("[0-9]*/cmdline")):
    try:
        pid = int(p.parent.name)
        if pid in resumed:
            continue
        raw = p.read_bytes().replace(b"\\x00", b" ").decode("utf-8", errors="ignore")
        if (
            ("aplay" in raw and ("-t raw" in raw or "honeybot_tts" in raw or "dripulate.wav" in raw))
            or ("piper" in raw and "output_raw" in raw)
        ):
            os.kill(pid, signal.SIGCONT)
        elif "logs.py" in raw:
            stat_txt = (p.parent / "stat").read_text(encoding="utf-8", errors="ignore")
            if ") T " in stat_txt:
                os.kill(pid, signal.SIGCONT)
    except Exception:
        continue
"""

REMOTE_SPEAK_SNIPPET = """
import fcntl, os, pathlib, shutil, subprocess, sys, time
text = base64.b64decode(TEXT_B64).decode("utf-8").strip()
try:
    sys.path.insert(0, "/home/mike/www/mikelev.in/scripts")
    import terms as _terms
    text = _terms.apply_inline_tts_terms(text).strip()
except Exception:
    pass
if text:
    extra = "/etc/profiles/per-user/mike/bin:/home/mike/.nix-profile/bin:/run/current-system/sw/bin:/usr/bin:/bin"
    env = os.environ.copy()
    env["PATH"] = extra + ":" + env.get("PATH", "")
    vdir = pathlib.Path.home() / ".local/share/piper_voices"
    ryan = vdir / "en_US-ryan-low.onnx"
    amy = vdir / "en_US-amy-low.onnx"
    model, rate = (ryan, "19200") if (ryan.is_file() and (vdir / "en_US-ryan-low.onnx.json").is_file()) else (amy, "16000")
    piper_bin = shutil.which("piper", path=env["PATH"])
    aplay_bin = shutil.which("aplay", path=env["PATH"])
    if piper_bin and aplay_bin and model.is_file():
        lf = open("/tmp/honeybot_stage_aplay.lock", "w")
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            try:
                fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.1)
        try:
            p1 = subprocess.Popen([piper_bin, "--model", str(model), "--output_raw"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
            p2 = subprocess.Popen([aplay_bin, "-q", "-D", "default", "-r", rate, "-f", "S16_LE", "-t", "raw"], stdin=p1.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
            if p1.stdin:
                p1.stdin.write(text.encode("utf-8"))
                p1.stdin.close()
            if p1.stdout:
                p1.stdout.close()
            p2.wait(timeout=90)
        finally:
            try:
                fcntl.flock(lf, fcntl.LOCK_UN)
                lf.close()
            except OSError:
                pass
"""


def _local_server_alive(port: int = LOCAL_PORT, timeout: float = 6.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}", timeout=timeout) as resp:
            return resp.status < 500
    except Exception:
        return False


def _find_port_server_pids(port: int) -> list[int]:
    proc_root, target, my_pid, found = Path("/proc"), str(port), os.getpid(), []
    for entry in (proc_root.iterdir() if proc_root.is_dir() else ()):
        if not entry.name.isdigit() or int(entry.name) == my_pid:
            continue
        try:
            cmd = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
            if "server.py" not in cmd or "python" not in cmd:
                continue
            env_map = dict(
                it.decode("utf-8", "ignore").split("=", 1)
                for it in (entry / "environ").read_bytes().split(b"\x00")
                if b"=" in it
            )
            p_val = env_map.get("PIPULATE_PORT", "5001").strip()
            if (p_val if p_val.isdigit() else "5001") == target:
                found.append(int(entry.name))
        except OSError:
            continue
    return sorted(found)


def _stage_server_health(port: int = STAGE_PORT, max_age_sec: int | None = None) -> tuple[bool, str]:
    pids = _find_port_server_pids(port)
    if not _local_server_alive(port, timeout=6.0):
        if not (pids and _local_server_alive(port, timeout=8.0)):
            return False, "http_down"
    if not pids:
        return True, "http_ok"
    soft_limit, max_fds, oldest_boot = 1024, 0, time.time()
    for pid in pids:
        try:
            oldest_boot = min(oldest_boot, Path(f"/proc/{pid}").stat().st_mtime)
            max_fds = max(max_fds, len(os.listdir(f"/proc/{pid}/fd")))
            for ln in Path(f"/proc/{pid}/limits").read_text(encoding="utf-8", errors="ignore").splitlines():
                if ln.startswith("Max open files") and ln[14:].split()[:1] and ln[14:].split()[0].isdigit():
                    soft_limit = int(ln[14:].split()[0])
                    break
        except OSError:
            continue
    fd_cap = min(max(256, int(soft_limit * STAGE_FD_RATIO_MAX)), STAGE_FD_ABS_MAX)
    if max_fds >= fd_cap:
        return False, f"fd_pressure:{max_fds}/{fd_cap}(soft={soft_limit})"
    stage_log = STAGE_DIR / "logs" / "server.log"
    if port == STAGE_PORT and stage_log.is_file():
        try:
            with open(stage_log, "rb") as lf:
                lf.seek(max(0, stage_log.stat().st_size - 65536))
                tail = lf.read().decode("utf-8", errors="replace")
            for marker in (STAGE_HEAL_MARKER, "Application startup complete", "Starting Pipulate"):
                if marker in tail:
                    tail = tail.rsplit(marker, 1)[-1]
            if "Too many open files" in tail:
                return False, "errno24_in_stage_log"
        except OSError:
            pass
    dg = STAGE_DIR / ".git"
    if port == STAGE_PORT and dg.is_file():
        try:
            raw_gd = dg.read_text(encoding="utf-8", errors="ignore").strip()
            if raw_gd.startswith("gitdir:"):
                gd_p = Path(raw_gd.split("gitdir:", 1)[1].strip())
                if not (gd_p if gd_p.is_absolute() else (STAGE_DIR / gd_p)).is_dir():
                    return False, "orphaned_worktree_gitdir"
        except OSError:
            pass
    age = time.time() - oldest_boot
    if max_age_sec is not None and age >= max_age_sec:
        return False, f"max_age:{int(age)}s"
    return True, f"ok (pid={pids[0]}, fds={max_fds}/{soft_limit}, age={int(age)}s)"


_STAGE_PRESERVE_NAMES = (
    ".venv", "data", "logs", "temp", "downloads", "browser_cache",
    ".sesskey", "whitelabel.txt", ".door", "piper_models",
)


def _ensure_stage_worktree_valid(
    repo_root: Path | None = None, stage_dir: Path = STAGE_DIR
) -> tuple[bool, str]:
    """Re-link an orphaned Stage :5002 git worktree (e.g. post-reinstall) while preserving runtime state."""
    repo_r = (Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[1]).resolve()
    stg_d = Path(stage_dir).expanduser()
    if not stg_d.exists():
        return True, "stage_absent"
    if stg_d.resolve() == repo_r:
        return False, "stage_equals_repo_root"
    rc_chk = subprocess.run(
        ["git", "-C", str(repo_r), "rev-parse", "--git-common-dir"],
        capture_output=True, text=True, check=False,
    )
    if rc_chk.returncode != 0:
        return False, "repo_root_not_git"
    rc_raw = (rc_chk.stdout or "").strip()
    repo_common = (Path(rc_raw) if Path(rc_raw).is_absolute() else (repo_r / rc_raw)).resolve()
    chk = subprocess.run(
        ["git", "-C", str(stg_d), "rev-parse", "--is-inside-work-tree", "--git-common-dir"],
        capture_output=True, text=True, check=False,
    )
    if chk.returncode == 0:
        lines = [ln.strip() for ln in (chk.stdout or "").splitlines() if ln.strip()]
        if len(lines) >= 2 and lines[0] == "true":
            stg_common = Path(lines[1]) if Path(lines[1]).is_absolute() else (stg_d / lines[1])
            if stg_common.exists() and stg_common.resolve() == repo_common:
                return True, "healthy"
    print(f"🩹 Re-linking orphaned Stage worktree at {stg_d} -> {repo_r}...", flush=True)
    subprocess.run(["git", "-C", str(repo_r), "worktree", "prune"], capture_output=True, text=True, check=False)
    bak_dir = stg_d.with_name(f"{stg_d.name}.orphan_{os.getpid()}")

    def _chmod_rm(func, p, _exc):
        if not os.path.islink(p):
            try:
                os.chmod(p, 0o700)
                func(p)
            except OSError:
                pass

    if bak_dir.exists():
        shutil.rmtree(bak_dir, onerror=_chmod_rm)
    stg_d.rename(bak_dir)
    add_res = subprocess.run(
        ["git", "-C", str(repo_r), "worktree", "add", "--force", "--detach", str(stg_d), "HEAD"],
        capture_output=True, text=True, check=False,
    )
    if add_res.returncode != 0:
        if not stg_d.exists() and bak_dir.exists():
            bak_dir.rename(stg_d)
        err_s = (add_res.stderr or add_res.stdout or "git worktree add failed").strip().splitlines()[-1][:120]
        return False, f"worktree_add_failed:{err_s}"
    for name in _STAGE_PRESERVE_NAMES:
        src = bak_dir / name
        if not src.exists():
            continue
        dst = stg_d / name
        if not dst.exists():
            shutil.move(str(src), str(dst))
        elif src.is_dir() and dst.is_dir():
            for child in src.iterdir():
                if child.exists() and not (dst / child.name).exists():
                    shutil.move(str(child), str(dst / child.name))
    shutil.rmtree(bak_dir, onerror=_chmod_rm)
    return True, "relinked"


def _refresh_stage_server(reason: str = "self-heal", sync_head: bool = True) -> bool:
    repo_root, stage_bin, ok = Path(__file__).resolve().parents[1], shutil.which("stage"), False
    print(f"🩹 Self-healing Stage :{STAGE_PORT} ({reason})...", flush=True)
    wt_ok, wt_msg = _ensure_stage_worktree_valid(repo_root=repo_root, stage_dir=STAGE_DIR)
    if not wt_ok:
        print(f"⚠️ Stage worktree check failed ({wt_msg})", flush=True)
    for verb in (("sync", "restart") if sync_head else ("restart", "start")):
        if stage_bin and subprocess.run([stage_bin, verb], cwd=str(repo_root), check=False).returncode == 0 and _local_server_alive(STAGE_PORT):
            ok = True
            break
    if ok:
        try:
            stage_log = STAGE_DIR / "logs" / "server.log"
            stage_log.parent.mkdir(parents=True, exist_ok=True)
            with open(stage_log, "a", encoding="utf-8") as lf:
                lf.write(f"{STAGE_HEAL_MARKER} ({reason}) at {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
        except OSError:
            pass
    return ok


def _resolve_target_port() -> int:
    """Prefer STAGE_PORT (default 5002) whenever Stage is live or provisioned; fall back to LOCAL_PORT (5001)."""
    if STAGE_PORT != LOCAL_PORT and (_local_server_alive(STAGE_PORT) or (STAGE_DIR / ".git").exists() or bool(shutil.which("stage"))):
        return STAGE_PORT
    return LOCAL_PORT


def _ensure_local_server(
    port: int = LOCAL_PORT, auto_start: bool = True, wait_sec: float = 30.0, max_age_sec: int | None = None
) -> bool:
    """Ensure Pipulate FastHTML server is healthy on 127.0.0.1:port; self-heal Stage :5002 via `stage sync`."""
    if port == STAGE_PORT and STAGE_PORT != LOCAL_PORT:
        healthy, reason = _stage_server_health(port, max_age_sec=max_age_sec)
        if healthy:
            return True
        return _refresh_stage_server(reason=reason, sync_head=True) if auto_start else False
    if _local_server_alive(port):
        return True
    if not auto_start:
        return False
    repo_root = Path(__file__).resolve().parents[1]
    venv_py = repo_root / ".venv" / "bin" / "python"
    srv_py = repo_root / "server.py"
    if not (venv_py.is_file() and srv_py.is_file()):
        return False
    print(f"🚀 Local Pipulate server asleep on :{port}; auto-starting {srv_py.name}...")
    log_f = open("/tmp/pipulate_ytstage_server.log", "a", encoding="utf-8")
    sub_env = os.environ.copy()
    sub_env["PIPULATE_PORT"] = str(port)
    subprocess.Popen(
        [str(venv_py), str(srv_py)],
        cwd=str(repo_root),
        env=sub_env,
        stdout=log_f,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        if _local_server_alive(port):
            print(f"✅ Local Pipulate server ready on http://127.0.0.1:{port}")
            return True
        time.sleep(0.5)
    return False


def _tunnel_entries() -> list[tuple[str, int]]:
    pattern = f"{REMOTE_TUNNEL_PORT}:127[.]0[.]0[.]1:[0-9]+"
    res = subprocess.run(
        ["pgrep", "-af", pattern], capture_output=True, text=True, check=False
    )
    entries: list[tuple[str, int]] = []
    marker = f"{REMOTE_TUNNEL_PORT}:127.0.0.1:"
    for raw in (res.stdout or "").splitlines():
        parts = raw.strip().split(None, 1)
        if len(parts) < 2 or not parts[0].isdigit() or marker not in parts[1]:
            continue
        tok = parts[1].split(marker, 1)[1].split()[0]
        if tok.isdigit():
            entries.append((parts[0], int(tok)))
    return entries


def _tunnel_pids(target_port: int | None = None) -> list[str]:
    return [
        pid
        for pid, port in _tunnel_entries()
        if target_port is None or port == target_port
    ]


def _remote_tunnel_healthy() -> bool:
    """Verify from Honeybot itself that 127.0.0.1:REMOTE_TUNNEL_PORT reaches Prime's FastHTML server."""
    probe = (
        "import urllib.request, sys\n"
        f"r = urllib.request.urlopen('http://127.0.0.1:{REMOTE_TUNNEL_PORT}/', timeout=3)\n"
        "sys.exit(0 if r.status < 500 else 1)\n"
    )
    res = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", HONEYBOT_HOST, "python3", "-"],
        input=probe,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode == 0


def _ensure_reverse_tunnel(target_port: int | None = None) -> bool:
    """Guarantee a working end-to-end SSH reverse tunnel (reaping stale local/remote sockets if dead)."""
    port = target_port if target_port is not None else _resolve_target_port()
    entries = _tunnel_entries()
    if entries and all(p == port for _, p in entries) and _remote_tunnel_healthy():
        return True
    for pid, _ in entries:
        subprocess.run(["kill", pid], check=False)
    subprocess.run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            HONEYBOT_HOST,
            f"fuser -k {REMOTE_TUNNEL_PORT}/tcp >/dev/null 2>&1 || true",
        ],
        check=False,
    )
    tun = subprocess.run(
        [
            "ssh",
            "-f",
            "-N",
            "-o",
            "BatchMode=yes",
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            "ServerAliveInterval=15",
            "-o",
            "ServerAliveCountMax=2",
            "-R",
            f"{REMOTE_TUNNEL_PORT}:127.0.0.1:{port}",
            HONEYBOT_HOST,
        ],
        check=False,
    )
    if tun.returncode != 0:
        return False
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if _remote_tunnel_healthy():
            return True
        time.sleep(0.4)
    return False


def build_remote_speak_script(say_text: str) -> str:
    b64 = base64.b64encode((say_text or "").strip().encode("utf-8")).decode("ascii")
    return f"import base64\nTEXT_B64 = {b64!r}\n" + REMOTE_SPEAK_SNIPPET


def _write_stage_audio_bridge(mute_stage: bool = False, local_port: int | None = None) -> None:
    payload = {
        "host": HONEYBOT_HOST,
        "remote_port": REMOTE_TUNNEL_PORT,
        "local_port": local_port if local_port is not None else _resolve_target_port(),
        "mute": bool(mute_stage),
        "updated_at": round(time.time(), 3),
    }
    try:
        p = Path(STAGE_AUDIO_BRIDGE_FILE)
        tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def _clear_stage_audio_bridge() -> None:
    try:
        Path(STAGE_AUDIO_BRIDGE_FILE).unlink(missing_ok=True)
    except OSError:
        pass


def _speak_local_studio(say_text: str, dry_run: bool = False) -> int:
    clean = (say_text or "").strip()
    if not clean or dry_run:
        return 0
    repo_r = str(Path(__file__).resolve().parents[1])
    if repo_r not in sys.path:
        sys.path.insert(0, repo_r)
    from imports.voice_synthesis import chip_voice_system as cvs
    return 0 if (cvs is not None and cvs.synthesize_and_play(clean, ceremony=True)) else 1


def _wait_for_local_voice_idle(max_wait: float = 20.0) -> None:
    """Wait until any in-flight ChipVoiceSystem speech releases pipulate_voice.lock."""
    sink = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.environ.get("PIPULATE_AUDIO_SINK", "").strip())
    lock_path = f"/tmp/pipulate_voice.{sink}.lock.{os.getuid()}" if sink else f"/tmp/pipulate_voice.lock.{os.getuid()}"
    try:
        lf = open(lock_path, "w")
    except OSError:
        return
    try:
        deadline = time.monotonic() + max_wait
        while time.monotonic() < deadline:
            try:
                fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(lf, fcntl.LOCK_UN)
                break
            except BlockingIOError:
                time.sleep(0.15)
    finally:
        try:
            lf.close()
        except OSError:
            pass


def speak_on_honeybot(say_text: str, dry_run: bool = False) -> int:
    clean = (say_text or "").strip()
    if not clean:
        return 0
    if dry_run:
        print(f"🎤 [DRY RUN] Honeybot stage speech: {clean!r}")
        return 0
    lock_path = f"/tmp/pipulate_voice.lock.{os.getuid()}"
    lock_file = None
    try:
        lock_file = open(lock_path, "w")
        deadline = time.monotonic() + 45.0
        while True:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    break
                time.sleep(0.1)
    except OSError:
        lock_file = None
    try:
        res = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", HONEYBOT_HOST, "python3", "-"],
            input=build_remote_speak_script(clean),
            text=True,
            check=False,
        )
        return res.returncode
    finally:
        if lock_file is not None:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
                lock_file.close()
            except OSError:
                pass


def build_remote_firefox_launch(stage_url: str, freeze_hud: bool, pause_audio: bool) -> str:
    return f"""
import os, pathlib, shutil, subprocess, time
{REMOTE_PAUSE_SNIPPET}
env = os.environ.copy()
extra = "/etc/profiles/per-user/mike/bin:/home/mike/.nix-profile/bin:/run/current-system/sw/bin:/usr/bin:/bin"
env["PATH"] = extra + ":" + env.get("PATH", "")
for p in sorted(pathlib.Path("/proc").glob("[0-9]*/cmdline")):
    try:
        raw_cmd = p.read_bytes().replace(b"\\x00", b" ").decode("utf-8", errors="ignore")
        if not any(tok in raw_cmd for tok in ("stream.py", "logs.py", "obs", "xfce4-session")):
            continue
        for item in (p.parent / "environ").read_bytes().split(b"\\x00"):
            if b"=" in item:
                k, v = item.split(b"=", 1)
                ks = k.decode("utf-8", errors="ignore")
                vs = v.decode("utf-8", errors="ignore")
                if ks in ("XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "PULSE_SERVER", "PIPEWIRE_RUNTIME_DIR") and vs:
                    env[ks] = vs
        if env.get("XAUTHORITY"):
            break
    except Exception:
        continue
env["DISPLAY"] = ":10.0"
env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{{os.getuid()}}")
xauth = pathlib.Path.home() / ".Xauthority"
if not env.get("XAUTHORITY") and xauth.is_file():
    env["XAUTHORITY"] = str(xauth)
if {freeze_hud!r}:
    _pause_honeybot_stage(pause_audio={pause_audio!r})
if shutil.which("xdotool", path=env["PATH"]):
    subprocess.run(["xdotool", "mousemove", "1916", "540"], env=env, check=False)
subprocess.run(["pkill", "-f", {STAGE_PROFILE_PGREP!r}], check=False)
time.sleep(0.2)
prof = pathlib.Path({STAGE_PROFILE_DIR!r})
prof.mkdir(parents=True, exist_ok=True)
for stale_name in (".parentlock", "lock", "sessionstore.jsonlz4"):
    (prof / stale_name).unlink(missing_ok=True)
for stale_dir in ("sessionstore-backups", "cache2", "startupCache", "downloads"):
    shutil.rmtree(prof / stale_dir, ignore_errors=True)
chrome_dir = prof / "chrome"
chrome_dir.mkdir(parents=True, exist_ok=True)
(prof / "user.js").write_text({DARK_FIREFOX_PREFS!r}, encoding="utf-8")
(chrome_dir / "userChrome.css").write_text({DARK_USERCHROME_CSS!r}, encoding="utf-8")
(chrome_dir / "userContent.css").write_text({DARK_USERCONTENT_CSS!r}, encoding="utf-8")
before_res = subprocess.run(["wmctrl", "-l"], env=env, capture_output=True, text=True, check=False)
before_wids = {{ln.split()[0] for ln in (before_res.stdout or "").splitlines() if ln.strip()}}
proc = subprocess.Popen(
    ["firefox", "--kiosk", "--profile", {STAGE_PROFILE_DIR!r}, "--no-remote", "--new-instance", {stage_url!r}],
    env=env,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=True,
)
if {freeze_hud!r}:
    pathlib.Path("/tmp/honeybot_weebo_active").write_text(str(proc.pid), encoding="utf-8")
for _ in range(90):
    time.sleep(0.2)
    res = subprocess.run(["wmctrl", "-l"], env=env, capture_output=True, text=True, check=False)
    for line in (res.stdout or "").splitlines():
        parts = line.split()
        if not parts:
            continue
        wid = parts[0]
        if wid not in before_wids and ("Firefox" in line or "Pipulate" in line or "Optics" in line):
            subprocess.run(["wmctrl", "-i", "-r", wid, "-b", "add,fullscreen,above,skip_taskbar,skip_pager"], env=env, check=False)
            subprocess.run(["wmctrl", "-i", "-a", wid], env=env, check=False)
            time.sleep(0.45)
            subprocess.run(["pkill", "-f", "[f]alling_alice_overlay"], check=False)
            print("STAGE_WINDOW_PINNED=" + wid)
            raise SystemExit(0)
subprocess.run(["pkill", "-f", "[f]alling_alice_overlay"], check=False)
print("STAGE_WINDOW_LAUNCHED")
"""


def run_ytapp(
    action: str,
    subpath: str = "/",
    say_text: str = "",
    outro_text: str = "",
    dry_run: bool = False,
    freeze_hud: bool = True,
    pause_audio: bool = True,
    wait_for_deed: bool = False,
    wait_timeout: int = 180,
    mute_stage: bool = False,
    watch_once: bool = False,
    keep_tunnel: bool = False,
    prime_local: bool = False,
    port_override: int | None = None,
    display_override: str = "",
) -> int:
    if action == "say":
        return speak_on_honeybot(say_text, dry_run=dry_run)
    if action == "heal-worktree":
        if dry_run:
            print(f"🩹 [DRY RUN] Validate/re-link Stage worktree at {STAGE_DIR}")
            return 0
        ok, msg = _ensure_stage_worktree_valid()
        print(f"{'✅' if ok else '❌'} Stage worktree ({STAGE_DIR}): {msg}")
        return 0 if ok else 1
    if action == "sync":
        if dry_run:
            print(f"🔄 [DRY RUN] Heal & sync Stage :{STAGE_PORT} at {STAGE_DIR}")
            return 0
        ok = _refresh_stage_server(reason="manual_sync", sync_head=True)
        print(f"{'✅' if ok else '❌'} Stage :{STAGE_PORT} sync {'complete' if ok else 'failed'}.")
        return 0 if ok else 1
    if action in ("daemon", "watch-daemon", "watch-start", "restart-daemon", "ensure-daemon", "watch-stop", "watch-status", "watch-log"):
        return _manage_ytbreaks_daemon(action, dry_run=dry_run)
    if action in ("watch-breaks", "watch"):
        if dry_run:
            print(f"🔭 [DRY RUN] Watching {HONEYBOT_HOST}:{OPTICS_SLOT_FILE} from LAN -> DMZ (once={watch_once}).")
            return 0
        print(f"🔭 Watching {HONEYBOT_HOST}:{OPTICS_SLOT_FILE} for DMZ-safe 911 LLM Optics station breaks...", flush=True)
        if not watch_once:
            warm_port = _resolve_target_port()
            if _ensure_local_server(warm_port, auto_start=True):
                _ensure_reverse_tunnel(warm_port)
        script_mtime = Path(__file__).stat().st_mtime
        claim_script = (
            "import json, pathlib, time\n"
            f"lp = pathlib.Path({STREAM_LOCK_PATH!r})\n"
            "spid = lp.read_text(encoding='utf-8', errors='ignore').strip() if lp.is_file() else ''\n"
            "if spid.isdigit() and pathlib.Path(f'/proc/{spid}').exists():\n"
            "    print(f'STREAM_PID={spid}')\n"
            f"p = pathlib.Path({OPTICS_SLOT_FILE!r})\n"
            f"wb = pathlib.Path({WEEBO_STAGE_PAUSE_FILE!r})\n"
            "if wb.is_file():\n"
            "    wp = wb.read_text(encoding='utf-8', errors='ignore').strip()\n"
            "    if not wp.isdigit() or not pathlib.Path(f'/proc/{wp}').exists():\n"
            "        wb.unlink(missing_ok=True)\n"
            "if p.is_file() and not wb.is_file():\n"
            "    try:\n"
            "        d = json.loads(p.read_text(encoding='utf-8'))\n"
            "    except Exception:\n"
            "        d = {}\n"
            "    ttl = 180 if d.get('source') == 'chat' else 45\n"
            "    if d.get('state') == 'waiting' and (time.time() - float(d.get('requested_at', 0))) < ttl:\n"
            "        d['state'] = 'claimed'\n"
            "        p.write_text(json.dumps(d), encoding='utf-8')\n"
            "        if d.get('paid') or str(d.get('tier', '')).lower() == 'paid' or float(d.get('amount_usd') or 0) >= 250:\n"
            "            print('PAID_SLOT=1')\n"
            "        if str(d.get('demo', '')).lower() in ('vim', 'optics'):\n"
            "            print('DEMO_MODE=' + str(d.get('demo', '')).lower())\n"
            "        print('CLAIMED')\n"
        )
        idle_polls = 0
        last_stream_pid = ""
        try:
            while True:
                if not watch_once and Path(__file__).stat().st_mtime != script_mtime:
                    print("🔄 [HOT-RELOAD] ytstage.py updated on disk — re-execing ytbreaks watcher...", flush=True)
                    os.execv(sys.executable, [sys.executable, *sys.argv])
                idle_polls += 1
                if not watch_once and idle_polls % 30 == 0 and not Path(STAGE_AUDIO_BRIDGE_FILE).is_file():
                    wp = _resolve_target_port()
                    if _ensure_local_server(wp, auto_start=True, max_age_sec=STAGE_MAX_AGE_SEC) and not _tunnel_pids(wp):
                        _ensure_reverse_tunnel(wp)
                try:
                    chk = subprocess.run(
                        [
                            "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                            "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=1",
                            HONEYBOT_HOST, "python3", "-",
                        ],
                        input=claim_script,
                        capture_output=True,
                        text=True,
                        timeout=8,
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    continue
                chk_out = chk.stdout or ""
                for ln in chk_out.splitlines():
                    if ln.startswith("STREAM_PID="):
                        cur_spid = ln.split("=", 1)[1].strip()
                        if last_stream_pid and cur_spid and cur_spid != last_stream_pid and "CLAIMED" not in chk_out:
                            wp = _resolve_target_port()
                            if wp == STAGE_PORT and STAGE_PORT != LOCAL_PORT:
                                _refresh_stage_server(reason=f"honeybot_stream_refresh:{last_stream_pid}->{cur_spid}", sync_head=True)
                            _ensure_reverse_tunnel(wp)
                        if cur_spid:
                            last_stream_pid = cur_spid
                if "CLAIMED" in chk_out:
                    if "DEMO_MODE=vim" in chk_out:
                        print("🎹 [STAGE TRIGGER] Claimed 'journal' / Vim slot -> launching 1-file-4-life demo on Honeybot :10.0...", flush=True)
                        vres = run_ytvim_demo(dry_run=False, local_only=False, fast=False, pause_audio=pause_audio)
                        if watch_once:
                            return 0 if vres.get("ok") else 1
                        continue
                    target_port = _resolve_target_port()
                    subprocess.run(
                        [
                            "tmux",
                            "set-option",
                            "-t",
                            YTBREAKS_TMUX_SESSION,
                            "status-left",
                            f" 🎬 YTBREAKS OPTICS WATCHER ({REMOTE_TUNNEL_PORT}->{target_port}) ",
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    )
                    print(
                        f"🎬 Claimed Honeybot OPTICS_SLOT! Ensuring FastHTML server on :{target_port} & launching stage..."
                    )
                    if _ensure_local_server(target_port, auto_start=True):
                        repo_r = str(Path(__file__).resolve().parents[1])
                        if repo_r not in sys.path:
                            sys.path.insert(0, repo_r)
                        from scripts.optics_deed import OPTICS_QUEUE_FILE, pop_next_optics_request
                        try:
                            had_q = bool(OPTICS_QUEUE_FILE.is_file() and json.loads(OPTICS_QUEUE_FILE.read_text(encoding="utf-8")))
                        except Exception:
                            had_q = False
                        q_item = pop_next_optics_request(preflight=True)
                        if had_q and q_item is None:
                            print("🛡️ [OPTICS PREFLIGHT] Vetoed unsafe/unreachable queued target(s); releasing slot.", flush=True)
                            done_py = f"import json, pathlib\npathlib.Path({OPTICS_SLOT_FILE!r}).write_text(json.dumps({{'state': 'done'}}), encoding='utf-8')\n"
                            subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", HONEYBOT_HOST, "python3", "-"], input=done_py, text=True, check=False)
                            if watch_once:
                                return 0
                            continue
                        q_qs = f"&url={quote(str(q_item['url']), safe='')}" if (q_item and q_item.get("url")) else ""
                        is_paid_slot = ("PAID_SLOT=1" in chk_out) or (str((q_item or {}).get("tier", "")).lower() == "paid")
                        if q_item is None and not is_paid_slot:
                            demo_pick = "vim" if "DEMO_MODE=vim" in chk_out else ("optics" if "DEMO_MODE=optics" in chk_out else _next_stage_break_demo())
                            if demo_pick == "vim":
                                print("🎹 [STAGE ROTATION] Ambient break -> 'It's Time to Vim!' 1-file-4-life demo on Honeybot :10.0...", flush=True)
                                vres = run_ytvim_demo(dry_run=False, local_only=False, fast=False, pause_audio=pause_audio)
                                if watch_once:
                                    return 0 if vres.get("ok") else 1
                                continue
                        sub_u = f"/optics_workflow?demo=1{'&paid=1' if is_paid_slot else ''}{q_qs}"
                        if q_item and q_item.get("domain"):
                            pf_t = (q_item.get("preflight_title") or "")[:60]
                            print(f"🌐 Dequeued 911 Optics target: {q_item['domain']} (tier={q_item.get('tier', 'free')}, title={pf_t!r})", flush=True)
                        rc = run_ytapp(
                            action="start",
                            subpath=sub_u,
                            say_text=say_text,
                            outro_text=outro_text or DEFAULT_OPTICS_OUTRO_TEXT,
                            dry_run=False,
                            freeze_hud=freeze_hud,
                            pause_audio=pause_audio,
                            wait_for_deed=True,
                            wait_timeout=wait_timeout,
                            mute_stage=mute_stage,
                            keep_tunnel=not watch_once,
                        )
                        if watch_once:
                            return rc
                if watch_once:
                    return 0
                time.sleep(2.0)
        except KeyboardInterrupt:
            print("\n🛑 Stopped watching Honeybot station breaks.")
            return 0

    clean_path = "/" + (subpath or "").lstrip("/")
    if prime_local:
        t_port = port_override if port_override is not None else LOCAL_PORT
        disp = display_override or os.environ.get("DISPLAY", ":0")
        return _run_prime_local_app(clean_path, t_port, disp, wait_for_deed, wait_timeout, dry_run, say_text=say_text, outro_text=outro_text)
    stage_url = f"http://127.0.0.1:{REMOTE_TUNNEL_PORT}{clean_path}"

    if dry_run:
        target_port = _resolve_target_port()
        print(
            f"🎬 [DRY RUN] ytapp action={action} | local=127.0.0.1:{target_port} -> "
            f"{HONEYBOT_HOST}:{stage_url} | sentinel_pause={freeze_hud} | "
            f"pause_audio={pause_audio} | wait={wait_for_deed} | say={bool(say_text)}"
        )
        return 0

    if action == "status":
        entries = _tunnel_entries()
        pids = [pid for pid, _ in entries]
        tun_port = entries[0][1] if entries else _resolve_target_port()
        rem = subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=5",
                HONEYBOT_HOST,
                (
                    f"pgrep -af '{STAGE_PROFILE_PGREP}' || echo 'NO_STAGE_BROWSER'; "
                    f"test -f {WEEBO_STAGE_PAUSE_FILE} && echo 'SENTINEL=ACTIVE' || echo 'SENTINEL=CLEAR'"
                ),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        watcher_on = (
            subprocess.run(
                ["tmux", "has-session", "-t", YTBREAKS_TMUX_SESSION],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            ).returncode
            == 0
        )
        print(
            f"📡 ytbreaks watcher (tmux)   : {'RUNNING (session: ' + YTBREAKS_TMUX_SESSION + ')' if watcher_on else 'STOPPED (start with `ytapp daemon` or `ytreboot`)'}"
        )
        print(
            f"📡 ytapp tunnel ({REMOTE_TUNNEL_PORT}->{tun_port}): {'RUNNING pid=' + ','.join(pids) if pids else 'STOPPED'}"
        )
        if STAGE_PORT != LOCAL_PORT:
            s_ok, s_msg = _stage_server_health(STAGE_PORT)
            print(f"🎭 Stage :{STAGE_PORT} health       : {'HEALTHY' if s_ok else 'UNHEALTHY'} ({s_msg})")
        print(f"📺 Honeybot :10.0 stage      : {(rem.stdout or '').strip()}")
        return 0

    if action == "stop":
        stop_script = (
            "import json, pathlib, subprocess\n"
            f"sp = pathlib.Path({OPTICS_SLOT_FILE!r})\n"
            "if sp.is_file():\n"
            "    try:\n"
            "        if json.loads(sp.read_text(encoding='utf-8')).get('state') != 'waiting':\n"
            "            sp.write_text(json.dumps({'state': 'done'}), encoding='utf-8')\n"
            "    except Exception:\n"
            "        pass\n"
            f"subprocess.run(['pkill', '-f', {STAGE_PROFILE_PGREP!r}], check=False)\n"
            + REMOTE_RESUME_SNIPPET
        )
        subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", HONEYBOT_HOST, "python3", "-"],
            input=stop_script,
            text=True,
            check=False,
        )
        _clear_stage_audio_bridge()
        watcher_on = (
            subprocess.run(
                ["tmux", "has-session", "-t", YTBREAKS_TMUX_SESSION],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            ).returncode
            == 0
        )
        hold_tun = bool(keep_tunnel or watcher_on)
        if not hold_tun:
            for pid in _tunnel_pids():
                subprocess.run(["kill", pid], check=False)
        tun_note = "kept warm SSH tunnel" if hold_tun else "closed SSH tunnel"
        print(f"🛑 Dismissed Honeybot FastHTML stage window, cleared sentinel pause, resumed Storytime, & {tun_note}.")
        return 0

    # action == "start"
    target_port = _resolve_target_port()
    if not _ensure_local_server(target_port, auto_start=True):
        print(
            f"⚠️ Local Pipulate server is not answering on http://127.0.0.1:{target_port}. "
            "Start it with `stage start`, `pu`, or `nix develop` first."
        )
        return 1

    if not _ensure_reverse_tunnel(target_port):
        print(
            f"❌ Failed to establish verified SSH reverse tunnel ({REMOTE_TUNNEL_PORT}->{target_port}) to {HONEYBOT_HOST}."
        )
        return 1

    start_ts = time.time()
    _write_stage_audio_bridge(mute_stage=mute_stage, local_port=target_port)
    remote_launch = build_remote_firefox_launch(
        stage_url=stage_url, freeze_hud=freeze_hud, pause_audio=pause_audio
    )
    res = subprocess.run(
        ["ssh", HONEYBOT_HOST, "python3", "-"],
        input=remote_launch,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        _clear_stage_audio_bridge()
    if res.returncode == 0:
        print(f"🎬 Pipulate FastHTML Live Stage ON-AIR at {stage_url}")
        if say_text:
            speak_on_honeybot(say_text, dry_run=False)
        if wait_for_deed:
            deed_sealed = None
            try:
                print(f"⏳ Waiting up to {wait_timeout}s for Ghost Driver to seal optics_deed.zip...")
                deadline = time.time() + wait_timeout
                deed_sealed = None
                demo_owns_voice = ("demo=1" in clean_path) and (not mute_stage)
                sift_spoken = bool(say_text) or demo_owns_voice
                repo_root = Path(__file__).resolve().parents[1]
                candidate_roots = [STAGE_DIR, repo_root] if target_port == STAGE_PORT else [repo_root, STAGE_DIR]
                watch_roots = [base / "browser_cache" for base in candidate_roots]
                while time.time() < deadline:
                    if not sift_spoken and (time.time() - start_ts) >= 5.0:
                        sift_spoken = True
                        speak_on_honeybot(DEFAULT_OPTICS_SIFT_TEXT, dry_run=False)
                    for root in watch_roots:
                        if root.is_dir():
                            for zp in root.rglob("optics_deed.zip"):
                                try:
                                    if zp.stat().st_mtime > start_ts and zp.stat().st_size > 0:
                                        deed_sealed = zp
                                        break
                                except OSError:
                                    continue
                        if deed_sealed:
                            break
                    if deed_sealed:
                        break
                    time.sleep(1.0)
                if deed_sealed:
                    print(f"✅ Fresh Optics Deed sealed ({deed_sealed.stat().st_size:,} B). Holding 4s for Download + Share flashes...")
                    time.sleep(4.0)
                    _wait_for_local_voice_idle(max_wait=25.0)
                    if outro_text:
                        speak_on_honeybot(outro_text, dry_run=False)
                else:
                    print("⚠️ Timed out waiting for fresh optics_deed.zip; releasing stage cleanly.")
            finally:
                run_ytapp("stop", dry_run=False, keep_tunnel=keep_tunnel)
                _record_stage_receipt("optics", "honeybot", bool(deed_sealed), f"port={target_port}")
                sw = _finalize_stage_deed_zip(
                    deed_sealed, paid_exempt=("paid=1" in clean_path), target_port=target_port
                )
                if sw["exempted"]:
                    print(f"🛡️ Paid Optics Deed retained ({PAID_DEED_WINDOW_SEC}s window): {sw['exempted']}")
                elif sw["deleted"]:
                    print(f"🧹 Swept {len(sw['deleted'])} throwaway free-show optics_deed zip(s).")
            if not deed_sealed and target_port == STAGE_PORT and STAGE_PORT != LOCAL_PORT:
                _refresh_stage_server(reason="optics_deed_timeout", sync_head=True)
        else:
            print("   • Speak live stage commentary : ytapp say \"Watch Ghost Driver audit RFC 9110!\"")
            print("   • Return stream to Observatory: ytapp stop")
    return res.returncode


def _run_prime_local_app(clean_path: str, port: int, disp: str, wait_for_deed: bool, wait_timeout: int, dry_run: bool, say_text: str = "", outro_text: str = "") -> int:
    url = f"http://127.0.0.1:{port}{clean_path}"
    is_studio = disp.lstrip(":").split(".")[0] not in ("", "0", "1")
    studio_audio = bool(is_studio and os.environ.get("PIPULATE_AUDIO_SINK", "").strip())
    if dry_run:
        print(f"🎬 [DRY RUN] ytapp prime-local | url={url} | display={disp} | kiosk={is_studio} | studio_audio={studio_audio} | wait={wait_for_deed}")
        return 0
    if not _ensure_local_server(port, auto_start=True):
        print(f"⚠️ Local Pipulate server unavailable on http://127.0.0.1:{port}.")
        return 1
    x_env = _prime_x11_env(disp)
    prof = Path(f"/tmp/pipulate_prime_stage_profile_{port}")
    subprocess.run(["pkill", "-f", str(prof)], check=False)
    shutil.rmtree(prof, ignore_errors=True)
    dl_dir = prof / "downloads"
    (prof / "chrome").mkdir(parents=True, exist_ok=True)
    dl_dir.mkdir(parents=True, exist_ok=True)
    (prof / "user.js").write_text(DARK_FIREFOX_PREFS.replace("/tmp/honeybot_ytapp_profile/downloads", str(dl_dir)), encoding="utf-8")
    (prof / "chrome" / "userChrome.css").write_text(DARK_USERCHROME_CSS + (KIOSK_HIDE_TOOLBAR_CSS if is_studio else ""), encoding="utf-8")
    (prof / "chrome" / "userContent.css").write_text(DARK_USERCONTENT_CSS, encoding="utf-8")
    ff_exe, alac_exe = shutil.which("firefox", path=x_env["PATH"]), shutil.which("alacritty", path=x_env["PATH"])
    win_args = ["--kiosk"] if is_studio else ["--width", "1280", "--height", "860"]
    b_cmd = [ff_exe, "--profile", str(prof), "--no-remote", "--new-instance", *win_args, url] if ff_exe else ["chromium", f"--user-data-dir={prof}", f"--app={url}"]
    if is_studio and shutil.which("xdotool", path=x_env["PATH"]):
        subprocess.run(["xdotool", "mousemove", "1916", "540"], env=x_env, check=False)
    curtain = subprocess.Popen([alac_exe, "--title", "PIPULATE_STUDIO_CURTAIN", "-o", 'window.startup_mode="Fullscreen"', "-o", 'colors.primary.background="#0b0f19"', "-e", "sleep", "10"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True) if (is_studio and alac_exe) else None
    if curtain and shutil.which("wmctrl", path=x_env["PATH"]):
        time.sleep(0.25)
        subprocess.run(["wmctrl", "-r", "PIPULATE_STUDIO_CURTAIN", "-b", "add,fullscreen,above,skip_taskbar,skip_pager"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    start_ts, deed_sealed = time.time(), None
    proc = subprocess.Popen(b_cmd, env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    if is_studio:
        _promote_kiosk_firefox(x_env, cover_title="PIPULATE_STUDIO_CURTAIN" if curtain else "")
        if curtain:
            curtain.terminate()
    print(f"🎬 Pipulate Prime Local Viewport ON ({disp}) -> {url}")
    if studio_audio and say_text:
        _speak_local_studio(say_text)
    if not wait_for_deed:
        return 0
    watch_roots = [STUDIO_DIR / "browser_cache", STAGE_DIR / "browser_cache", Path(__file__).resolve().parents[1] / "browser_cache"]
    try:
        while time.time() < start_ts + wait_timeout and not deed_sealed:
            for root in watch_roots:
                for zp in (root.rglob("optics_deed.zip") if root.is_dir() else ()):
                    if zp.stat().st_mtime > start_ts and zp.stat().st_size > 0:
                        deed_sealed = zp
                        break
            if not deed_sealed:
                time.sleep(1.0)
        if deed_sealed:
            if is_studio:
                takes_d = Path(os.environ.get("PIPULATE_STUDIO_VIDEOS", "~/Videos/pipulate_studio")).expanduser()
                takes_d.mkdir(parents=True, exist_ok=True)
                shutil.copy2(deed_sealed, takes_d / "optics_deed_sample.zip")
                print(f"📦 Saved Studio sample deed -> {takes_d / 'optics_deed_sample.zip'}")
            time.sleep(3.5)
            if studio_audio:
                _wait_for_local_voice_idle(max_wait=25.0)
                _speak_local_studio(outro_text) if outro_text else time.sleep(1.0)
    finally:
        proc.terminate()
        subprocess.run(["pkill", "-f", str(prof)], check=False)
        _finalize_stage_deed_zip(deed_sealed, watch_roots=watch_roots, paid_exempt=False, target_port=port)
    _record_stage_receipt("optics", "studio" if is_studio else "prime", bool(deed_sealed), f"port={port},disp={disp}")
    return 0 if deed_sealed else 1


def _pty_child_setup() -> None:
    os.setsid()
    try:
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    except OSError:
        pass


_FAST_BIGRAMS = frozenset({
    "th", "he", "in", "er", "an", "re", "on", "en", "at", "ou", "it", "is",
    "or", "ti", "te", "st", "le", "rl", "sh", "ls", "rm", "wq", "//", "--",
})


def _human_key_delay(ch: str, prev_ch: str = "", rng: random.Random | None = None) -> float:
    """Return a natural, non-metronomic inter-keystroke delay (seconds) for terminal demos."""
    r = rng if rng is not None else random
    if ch == "\r":
        return r.uniform(0.24, 0.38)
    pair = (prev_ch + ch).lower()
    if ch in ".!?":
        return r.uniform(0.18, 0.29)
    if ch in ",;" or (ch == ":" and prev_ch.isalnum()):
        return r.uniform(0.13, 0.22)
    if pair in _FAST_BIGRAMS:
        return r.uniform(0.026, 0.052)
    if ch == " ":
        return r.uniform(0.072, 0.140)
    if ch in "|~/-:'\"\\" or ch.isupper() or (ch.isdigit() and not prev_ch.isdigit()):
        return r.uniform(0.072, 0.135)
    d = r.uniform(0.040, 0.094)
    if r.random() < 0.08:
        d += r.uniform(0.065, 0.125)
    return d


def run_ytvim_demo(
    dry_run: bool = False,
    local_only: bool = False,
    fast: bool = False,
    pause_audio: bool = True,
    cast_out: Path | None = None,
    demo_home: Path | None = None,
    prime_window: bool = False,
    display_override: str = "",
) -> dict:
    """Run the idempotent 2-delete 'It's Time to Vim!' pty demo (Prime local, headless, or Honeybot :10.0)."""
    repo_root = Path(__file__).resolve().parents[1]
    init_lua, install_sh = repo_root / "init.lua", repo_root / "assets" / "installer" / "install.sh"
    surface = "prime" if prime_window else ("local" if local_only else "honeybot")
    if dry_run:
        print(f"🎬 [DRY RUN] ytvim demo | surface={surface} | local_only={local_only} | fast={fast} | cast_out={cast_out}")
        return {"ok": True, "dry_run": True, "journal_text": "", "reinstalled": False, "deleted_on_air": False, "ansi_bytes": 0, "cast_file": ""}
    rows, cols, ssh_pipe, prime_proc, prime_fh, p_fifo = (32, 104, None, None, None, Path("/tmp/ytvim_prime.ansi")) if prime_window else (30, 100, None, None, None, None)
    is_studio_vim = False
    if prime_window and p_fifo is not None:
        local_only = True
        disp = display_override or os.environ.get("DISPLAY", ":0")
        is_studio_vim = disp.lstrip(":").split(".")[0] not in ("", "0", "1")
        x_env = _prime_x11_env(disp)
        sz_p = Path("/tmp/ytvim_prime.size")
        for fp in (p_fifo, sz_p):
            fp.unlink(missing_ok=True)
        p_fifo.write_text("\033[2J\033[H", encoding="utf-8")
        prime_fh = open(p_fifo, "ab", buffering=0)
        alac_exe = shutil.which("alacritty", path=x_env["PATH"])
        if alac_exe and disp:
            if is_studio_vim and shutil.which("xdotool", path=x_env["PATH"]):
                subprocess.run(["xdotool", "mousemove", "1916", "540"], env=x_env, check=False)
            w_opts = ["-o", 'window.startup_mode="Fullscreen"', "-o", "font.size=18.0"] if is_studio_vim else ["-o", "window.dimensions={columns=104, lines=32}", "-o", "font.size=16.0"]
            prime_proc = subprocess.Popen([alac_exe, "--title", "PIPULATE_PRIME_VIM_STAGE", *w_opts, "-e", "bash", "-c", f"stty -echo -echoctl -icanon </dev/tty 2>/dev/null || true; cat </dev/tty >/dev/null 2>&1 & sleep 0.35; stty size </dev/tty > {sz_p}.tmp 2>/dev/null && mv {sz_p}.tmp {sz_p} || true; exec tail -f -c +1 {p_fifo}"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            if is_studio_vim:
                for _ in range(20):
                    time.sleep(0.12)
                    if shutil.which("wmctrl", path=x_env["PATH"]):
                        subprocess.run(["wmctrl", "-r", "PIPULATE_PRIME_VIM_STAGE", "-b", "add,fullscreen,above,skip_taskbar,skip_pager"], env=x_env, check=False)
                    if sz_p.is_file() and sz_p.read_text(encoding="utf-8").strip():
                        pts = sz_p.read_text(encoding="utf-8").strip().split()
                        if len(pts) == 2 and all(x.isdigit() for x in pts):
                            rows, cols = max(16, int(pts[0])), max(60, int(pts[1]))
                        sz_p.unlink(missing_ok=True)
                        break
    if not local_only:
        sz_f = "/tmp/ytvim.size"
        r_prep = (
            f"import os, pathlib, shutil, subprocess, time\n{REMOTE_PAUSE_SNIPPET}\nenv = os.environ.copy()\n"
            'env["PATH"] = "/etc/profiles/per-user/mike/bin:/home/mike/.nix-profile/bin:/run/current-system/sw/bin:/usr/bin:/bin:" + env.get("PATH", "")\n'
            'for p in sorted(pathlib.Path("/proc").glob("[0-9]*/cmdline")):\n'
            '    try:\n'
            '        rcmd = p.read_bytes().replace(b"\\x00", b" ").decode("utf-8", "ignore")\n'
            '        if any(t in rcmd for t in ("stream.py", "logs.py", "obs", "xfce4-session")):\n'
            '            for it in (p.parent / "environ").read_bytes().split(b"\\x00"):\n'
            '                if b"=" in it:\n'
            '                    k, v = it.decode("utf-8", "ignore").split("=", 1)\n'
            '                    if k in ("XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "PULSE_SERVER", "PIPEWIRE_RUNTIME_DIR") and v:\n'
            '                        env[k] = v\n'
            '            if env.get("XAUTHORITY"):\n'
            '                break\n'
            '    except Exception:\n'
            '        continue\n'
            'env["DISPLAY"] = ":10.0"\n'
            'env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")\n'
            'xa = pathlib.Path.home() / ".Xauthority"\n'
            'if not env.get("XAUTHORITY") and xa.is_file():\n'
            '    env["XAUTHORITY"] = str(xa)\n'
            f'_pause_honeybot_stage(pause_audio={pause_audio!r})\n'
            'if shutil.which("xdotool", path=env["PATH"]):\n'
            '    subprocess.run(["xdotool", "mousemove", "1916", "540"], env=env, check=False)\n'
            'subprocess.run(["pkill", "-f", "HONEYBOT_LIVE_VIM"], check=False)\n'
            f'for fp in ({VIM_ANSI_FIFO!r}, {sz_f!r}, "{sz_f}.tmp"):\n'
            '    pathlib.Path(fp).unlink(missing_ok=True)\n'
            f"pathlib.Path({VIM_ANSI_FIFO!r}).write_text('\\033[2J\\033[H', encoding='utf-8')\n"
            f"proc = subprocess.Popen(['alacritty', '--title', 'HONEYBOT_LIVE_VIM', '-o', 'window.startup_mode=\"Fullscreen\"', '-o', 'font.size=18.0', '-e', 'bash', '-c', 'stty -echo -echoctl -icanon </dev/tty 2>/dev/null || true; cat </dev/tty >/dev/null 2>&1 & sleep 0.45; stty size </dev/tty > {sz_f}.tmp 2>/dev/null && mv {sz_f}.tmp {sz_f} || true; exec tail -f -c +1 {VIM_ANSI_FIFO}'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)\n"
            'pathlib.Path("/tmp/honeybot_weebo_active").write_text(str(proc.pid), encoding="utf-8")\n'
            'for _ in range(30):\n'
            '    time.sleep(0.15)\n'
            '    wres = subprocess.run(["wmctrl", "-l"], env=env, capture_output=True, text=True, check=False)\n'
            '    wids = [ln.split()[0] for ln in (wres.stdout or "").splitlines() if "HONEYBOT_LIVE_VIM" in ln]\n'
            '    if wids:\n'
            '        subprocess.run(["wmctrl", "-i", "-r", wids[-1], "-b", "add,fullscreen,above,skip_taskbar,skip_pager"], env=env, check=False)\n'
            '        subprocess.run(["wmctrl", "-i", "-a", wids[-1]], env=env, check=False)\n'
            '        break\n'
            'subprocess.run(["pkill", "-f", "[f]alling_alice_overlay"], check=False)\n'
            'for _ in range(20):\n'
            f'    if pathlib.Path({sz_f!r}).is_file() and pathlib.Path({sz_f!r}).read_text(encoding="utf-8").strip():\n'
            '        break\n'
            '    time.sleep(0.1)\n'
            f"print(pathlib.Path({sz_f!r}).read_text(encoding='utf-8').strip() if pathlib.Path({sz_f!r}).is_file() else '25 105')\n"
        )
        prep = subprocess.run(["ssh", "-o", "BatchMode=yes", HONEYBOT_HOST, "python3", "-"], input=r_prep, capture_output=True, text=True, check=False)
        if prep.returncode != 0:
            return {"ok": False, "error": "honeybot_stage_failed", "journal_text": "", "ansi_bytes": 0, "cast_file": ""}
        sp_sz = (prep.stdout or "").strip().splitlines()[-1].split() if (prep.stdout or "").strip() else []
        if len(sp_sz) == 2 and all(x.isdigit() for x in sp_sz):
            rows, cols = max(16, int(sp_sz[0])), max(60, int(sp_sz[1]))
        ssh_pipe = subprocess.Popen(["ssh", "-o", "BatchMode=yes", HONEYBOT_HOST, f"cat >> {VIM_ANSI_FIFO}"], stdin=subprocess.PIPE)
        print(f"🎬 Honeybot Live Vim Demo ON-AIR (:10.0, {rows}x{cols})...", flush=True)
    scale, own_tmp = (0.04 if fast else 1.0), (demo_home is None)
    home_d = (Path(tempfile.mkdtemp(prefix="sunpug_vim_home_")) if own_tmp else Path(demo_home).expanduser()).resolve()
    shutil.rmtree(home_d, ignore_errors=True)
    home_d.mkdir(mode=0o700, parents=True, exist_ok=True)
    j_path, sp_dir, rc_path = home_d / "journal" / "journal.txt", home_d / "sunpug", home_d / ".demo_bashrc"
    rc_path.write_text(
        "bind 'set enable-bracketed-paste off' 2>/dev/null || true\n"
        "export PS1='\\033[1;32m(nix) \\w $\\033[0m ' LESS='-R'\n"
        f"curl() {{ cat {str(install_sh)!r}; }}\n"
        "bash() {\n"
        "  if [ $# -eq 0 ] && [ ! -t 0 ]; then\n"
        "    cat >/dev/null\n"
        '    mkdir -p "$HOME/sunpug/.git" && printf "door=sunpug\\n" > "$HOME/sunpug/.door"\n'
        '    echo "Sunpug -> ~/sunpug   (to remove it later: rm -rf ~/sunpug)"\n'
        '    echo "==> Workshop ready at ~/sunpug (disposable cache; journal lives outside)."\n'
        "    return 0\n"
        "  fi\n"
        '  command bash "$@"\n'
        "}\n"
        "journal() {\n"
        '  mkdir -p "$HOME/journal" && chmod 700 "$HOME/journal"\n'
        '  touch "$HOME/journal/journal.txt" && chmod 600 "$HOME/journal/journal.txt"\n'
        f'  nvim -i NONE -n --cmd "set cmdheight=2 shortmess+=IF" -u {str(init_lua)!r} "$HOME/journal/journal.txt"\n'
        "}\n"
        "clear\n",
        encoding="utf-8",
    )
    master_fd, slave_fd = pty.openpty()
    fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    c_env = {k: v for k, v in os.environ.items() if k not in ("PROMPT_COMMAND", "BASH_ENV", "ENV", "LESSOPEN", "LESSCLOSE")}
    c_env.update({"HOME": str(home_d), "TERM": "xterm-256color", "LESS": "-R", "PIPULATE_ROOT": str(repo_root), "XDG_STATE_HOME": str(home_d / ".state"), "XDG_DATA_HOME": str(home_d / ".data")})
    proc = subprocess.Popen(["bash", "--noprofile", "--rcfile", str(rc_path), "-i"], cwd=str(home_d), env=c_env, stdin=slave_fd, stdout=slave_fd, stderr=slave_fd, preexec_fn=_pty_child_setup, close_fds=True)
    os.close(slave_fd)
    ansi_buf, cast_events, t0, prompt_tok = bytearray(), [], time.monotonic(), b"(nix) ~ $"
    def _emit_clean(raw_b: bytes) -> None:
        clean_b = _ANSI_QUERY_RE.sub(b"", raw_b)
        if not clean_b:
            return
        if cast_out is not None:
            cast_events.append([round(time.monotonic() - t0, 4), "o", clean_b.decode("utf-8", errors="replace")])
        if prime_fh is not None:
            prime_fh.write(clean_b)
        if ssh_pipe and ssh_pipe.stdin:
            ssh_pipe.stdin.write(clean_b)
            ssh_pipe.stdin.flush()

    def _drain() -> None:
        pend = bytearray()
        while True:
            try:
                chunk = os.read(master_fd, 4096)
                if not chunk:
                    break
                ansi_buf.extend(chunk)
                pend.extend(chunk)
                m_inc = _INCOMPLETE_ESC_RE.search(pend)
                if m_inc and (len(pend) - m_inc.start()) <= 56:
                    ready = bytes(pend[: m_inc.start()])
                    del pend[: m_inc.start()]
                else:
                    ready = bytes(pend)
                    pend.clear()
                if ready:
                    _emit_clean(ready)
            except OSError:
                break
        if pend:
            try:
                _emit_clean(bytes(pend))
            except OSError:
                pass
    rd_th = threading.Thread(target=_drain, daemon=True)
    rd_th.start()
    def _wait_out(needle: bytes, offset: int, limit_s: float = 4.0) -> bool:
        end_t = time.monotonic() + limit_s
        while time.monotonic() < end_t:
            if needle in ansi_buf[offset:]:
                return True
            time.sleep(0.02)
        return False
    j_txt, sp_reborn, rm_logged = "", False, False
    studio_audio = bool(is_studio_vim and os.environ.get("PIPULATE_AUDIO_SINK", "").strip() and not fast)
    foley = _make_studio_foley(studio_audio, _prime_x11_env(display_override or ":20.0"))
    rng = random.Random()
    def _type_keys(s: str, delay: float | None = None) -> None:
        prev_ch = ""
        for ch in s:
            dt = (delay if delay is not None else _human_key_delay(ch, prev_ch, rng)) * scale
            time.sleep(max(0.002, dt)) if ch == "\r" else None
            os.write(master_fd, b"\r" if ch == "\r" else ch.encode("utf-8"))
            foley(ch)
            time.sleep(max(0.002, 0.025 * scale if ch == "\r" else dt))
            prev_ch = ch
    def _say_vim(line: str, studio_alt: str = "") -> None:
        if not local_only:
            speak_on_honeybot(line, dry_run=False)
        elif studio_audio:
            _speak_local_studio(studio_alt or line, dry_run=False)
    try:
        _wait_out(prompt_tok, 0, 4.0)
        _say_vim("It's time to Vim. Inspect Sun Pug dot I O in less with J and K, then install into tilde slash sunpug.")
        mk = len(ansi_buf)
        _type_keys("curl -fsSL https://" + "sunpug.io | less\r")
        _wait_out(b"WELCOME", mk, 4.0)
        for k_ch, k_wait in (("j", 0.36), ("j", 0.28), ("j", 0.48), ("k", 0.55)):
            os.write(master_fd, k_ch.encode("ascii"))
            time.sleep(max(0.04, k_wait * scale))
        time.sleep(max(0.04, 0.35 * scale))
        mk = len(ansi_buf)
        os.write(master_fd, b"q")
        _wait_out(prompt_tok, mk, 4.0)
        mk = len(ansi_buf)
        _type_keys("curl -fsSL https://" + "sunpug.io | bash\r")
        _wait_out(prompt_tok, mk, 4.0)
        _say_vim("Now type journal, press backslash J, and save your first private one-file-for-life note in Neovim.")
        mk = len(ansi_buf)
        _type_keys("journal\r")
        _wait_out(b"init.lua loaded", mk, 5.0)
        time.sleep(max(0.1, 0.4 * scale))
        mk = len(ansi_buf)
        os.write(master_fd, b"\\j")
        _wait_out(b"BEGIN NEW ARTICLE", mk, 4.0)
        _type_keys("First 1-file-4-life entry: plain text I own, zero cloud lock-in. It's time to Vim!")
        time.sleep(max(0.08, 0.5 * scale))
        os.write(master_fd, b"\x1b")
        time.sleep(max(0.08, 0.4 * scale))
        mk = len(ansi_buf)
        _type_keys(":wq\r")
        _wait_out(prompt_tok, mk, 5.0)
        _say_vim("Now watch: delete the sunpug folder and reinstall anytime. Only disposable caches vanish; your journal stays safe.")
        mk = len(ansi_buf)
        _type_keys("rm -rf ~/sunpug\r")
        _wait_out(prompt_tok, mk, 4.0)
        rm_logged = (not sp_dir.exists()) and j_path.is_file()
        mk = len(ansi_buf)
        _type_keys("ls ~\r")
        _wait_out(prompt_tok, mk, 4.0)
        mk = len(ansi_buf)
        _type_keys("curl -fsSL https://" + "sunpug.io | bash\r")
        _wait_out(prompt_tok, mk, 4.0)
        mk = len(ansi_buf)
        _type_keys("head -n 12 ~/journal/journal.txt\r")
        _wait_out(prompt_tok, mk, 4.0)
        _say_vim("Every word survived in tilde slash journal. Returning now to Storytime.", "Every word survived in tilde slash journal. Plain text you own, for life.")
        hold_s = 3.5 if (prime_window and not fast) else (2.0 * scale)
        time.sleep(max(0.1, hold_s))
        _type_keys("exit\r")
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.terminate()
    finally:
        if proc.poll() is None:
            proc.kill()
        try:
            os.close(master_fd)
        except OSError:
            pass
        rd_th.join(timeout=2.0)
        if ssh_pipe:
            try:
                if ssh_pipe.stdin:
                    ssh_pipe.stdin.close()
                ssh_pipe.wait(timeout=4)
            except Exception:
                ssh_pipe.kill()
        if prime_fh is not None:
            prime_fh.close()
        if prime_proc is not None:
            prime_proc.terminate()
        if p_fifo is not None:
            p_fifo.unlink(missing_ok=True)
        if not local_only:
            run_ytvim("stop", dry_run=False)
        j_txt = j_path.read_text(encoding="utf-8", errors="replace") if j_path.is_file() else ""
        sp_reborn = (sp_dir / ".door").is_file()
        if own_tmp:
            shutil.rmtree(home_d, ignore_errors=True)
    cast_str = ""
    if cast_out is not None:
        cp = Path(cast_out).expanduser()
        cp.parent.mkdir(parents=True, exist_ok=True)
        hdr = json.dumps({"version": 2, "width": cols, "height": rows, "timestamp": int(time.time()), "title": "Sun Pug: It's Time to Vim"})
        cp.write_text("\n".join([hdr, *(json.dumps(ev) for ev in cast_events)]) + "\n", encoding="utf-8")
        cast_str = str(cp)
    j_flat = " ".join(j_txt.split())
    ok_val = ("It's time to Vim!" in j_flat) and rm_logged and sp_reborn
    _record_stage_receipt("vim", surface, ok_val, f"size={rows}x{cols},ansi={len(ansi_buf)}")
    if not local_only and not dry_run:
        print(f"✅ Honeybot Live Vim Demo complete (ok={ok_val}, ansi_bytes={len(ansi_buf):,}).", flush=True)
    return {"ok": ok_val, "journal_text": j_txt, "reinstalled": sp_reborn, "deleted_on_air": rm_logged, "ansi_bytes": len(ansi_buf), "cast_file": cast_str}


def run_sandwich_demo(app_slug: str = "hello_workflow", port: int = 5003, display_override: str = "", fast: bool = False, dry_run: bool = False) -> int:
    """Run the 3-Act Sandwich Video Template on an X11 studio display (CLI install -> Browser Ghost Driver -> rm -rf)."""
    if app_slug == "hello":
        app_slug = "hello_workflow"
    repo_root = Path(__file__).resolve().parents[1]
    install_sh, disp = repo_root / "assets" / "installer" / "install.sh", (display_override or os.environ.get("DISPLAY", ":20.0"))
    is_studio = disp.lstrip(":").split(".")[0] not in ("", "0", "1")
    url = f"http://127.0.0.1:{port}/redirect/introduction#handoff={app_slug}&handoff_ms={1500 if fast else 6500}{'&fast=1' if fast else ''}"
    if dry_run:
        print(f"🥪 [DRY RUN] sandwich demo | display={disp} | url={url} | fast={fast}")
        return 0
    if not _ensure_local_server(port, auto_start=True):
        print(f"⚠️ Local Pipulate server unavailable on http://127.0.0.1:{port}.")
        return 1
    for d_root in (STUDIO_DIR / "data", STAGE_DIR / "data", repo_root / "data"):
        if d_root.is_dir():
            (d_root / ".has_greeted").touch(exist_ok=True)
    x_env, scale = _prime_x11_env(disp), (0.04 if fast else 1.0)
    studio_audio = bool(is_studio and os.environ.get("PIPULATE_AUDIO_SINK", "").strip() and not fast)
    p_fifo, sz_p, prof = Path(f"/tmp/ytvim_sw_{port}.ansi"), Path(f"/tmp/ytvim_sw_{port}.size"), Path(f"/tmp/pipulate_sw_prof_{port}")
    for fp in (p_fifo, sz_p):
        fp.unlink(missing_ok=True)
    p_fifo.write_text("\033[2J\033[H", encoding="utf-8")
    prime_fh = open(p_fifo, "ab", buffering=0)
    if is_studio and shutil.which("xdotool", path=x_env["PATH"]):
        subprocess.run(["xdotool", "mousemove", "1916", "540"], env=x_env, check=False)
    rows, cols, alac_proc, ff_proc = 32, 104, None, None
    alac_exe = shutil.which("alacritty", path=x_env["PATH"])
    if alac_exe:
        alac_proc = subprocess.Popen([alac_exe, "--title", "PIPULATE_SANDWICH_CLI", "-o", 'window.startup_mode="Fullscreen"', "-o", "font.size=18.0", "-e", "bash", "-c", f"stty -echo -echoctl -icanon </dev/tty 2>/dev/null || true; cat </dev/tty >/dev/null 2>&1 & sleep 0.35; stty size </dev/tty > {sz_p}.tmp 2>/dev/null && mv {sz_p}.tmp {sz_p} || true; exec tail -f -c +1 {p_fifo}"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        for _ in range(20):
            time.sleep(0.12)
            if shutil.which("wmctrl", path=x_env["PATH"]):
                subprocess.run(["wmctrl", "-r", "PIPULATE_SANDWICH_CLI", "-b", "add,fullscreen,above,skip_taskbar,skip_pager"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            if sz_p.is_file() and sz_p.read_text(encoding="utf-8").strip():
                pts = sz_p.read_text(encoding="utf-8").strip().split()
                if len(pts) == 2 and all(x.isdigit() for x in pts):
                    rows, cols = max(16, int(pts[0])), max(60, int(pts[1]))
                break
    home_d = Path(tempfile.mkdtemp(prefix="sunpug_sandwich_home_")).resolve()
    (home_d / "journal").mkdir(mode=0o700, parents=True, exist_ok=True)
    j_path, sp_dir, gate_p, rc_path = home_d / "journal" / "journal.txt", home_d / "sunpug", home_d / ".browser_open", home_d / ".demo_bashrc"
    j_path.write_text("# My 1-File-4-Life Journal\nPlain text I own, protected by 3-2-1 backup.\n", encoding="utf-8")
    rc_path.write_text("bind 'set enable-bracketed-paste off' 2>/dev/null || true\nexport PS1='\\033[1;32m(nix) \\w $\\033[0m '\n" + f"curl() {{ cat {str(install_sh)!r}; }}\n" + 'bash() { if [ $# -eq 0 ] && [ ! -t 0 ]; then cat >/dev/null; mkdir -p "$HOME/sunpug/.git" && printf "door=sunpug\\n" > "$HOME/sunpug/.door"; echo "Sunpug -> ~/sunpug   (to remove it later: rm -rf ~/sunpug)"; echo "==> Workshop ready at ~/sunpug (disposable cache; journal lives outside)."; return 0; fi; command bash "$@"; }\nsunpug() { echo "==> Launching local Pipulate FastHTML Web App..."; touch "$HOME/.browser_open"; while [ -f "$HOME/.browser_open" ]; do sleep 0.1; done; echo "==> Browser closed. Back on the command line."; }\nclear\n', encoding="utf-8")
    master_fd, slave_fd = pty.openpty()
    fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    c_env = {**{k: v for k, v in os.environ.items() if k not in ("PROMPT_COMMAND", "BASH_ENV", "ENV")}, "HOME": str(home_d), "TERM": "xterm-256color", "PIPULATE_ROOT": str(repo_root)}
    proc = subprocess.Popen(["bash", "--noprofile", "--rcfile", str(rc_path), "-i"], cwd=str(home_d), env=c_env, stdin=slave_fd, stdout=slave_fd, stderr=slave_fd, preexec_fn=_pty_child_setup, close_fds=True)
    os.close(slave_fd)
    ansi_buf, prompt_tok, rng = bytearray(), b"(nix) ~ $", random.Random()
    def _drain() -> None:
        while True:
            try:
                chunk = os.read(master_fd, 4096)
                if not chunk:
                    break
                ansi_buf.extend(chunk)
                clean_b = _ANSI_QUERY_RE.sub(b"", chunk)
                if clean_b:
                    prime_fh.write(clean_b)
            except OSError:
                break
    rd_th = threading.Thread(target=_drain, daemon=True)
    rd_th.start()
    def _wait_out(needle: bytes, offset: int, limit_s: float = 5.0) -> bool:
        end_t = time.monotonic() + limit_s
        while time.monotonic() < end_t:
            if needle in ansi_buf[offset:]:
                return True
            time.sleep(0.03)
        return False
    foley = _make_studio_foley(studio_audio, x_env)
    def _type_keys(s: str) -> None:
        prev = ""
        for ch in s:
            dt = _human_key_delay(ch, prev, rng) * scale
            os.write(master_fd, b"\r" if ch == "\r" else ch.encode("utf-8"))
            foley(ch)
            time.sleep(max(0.003, dt))
            prev = ch
    def _run_cli(cmd_str: str, limit_s: float = 4.0) -> bool:
        mark = len(ansi_buf)
        _type_keys(cmd_str + "\r")
        return _wait_out(prompt_tok, mark, limit_s)

    installed_ok = deed_ok = swept_ok = False
    try:
        _wait_out(prompt_tok, 0, 5.0)
        if studio_audio:
            _speak_local_studio("Every single time, we start from scratch on the command line. Install Sun Pug into a disposable folder while your journal stays safe outside.")
        _run_cli("curl -fsSL https://" + "sunpug.io | bash", 5.0)
        installed_ok = (sp_dir / ".door").is_file()
        _run_cli("ls ~", 4.0)
        _type_keys("sunpug\r")
        any(gate_p.is_file() or time.sleep(0.05) for _ in range(80))
        time.sleep(0.35 if fast else 0.9)
        subprocess.run(["pkill", "-f", str(prof)], check=False)
        shutil.rmtree(prof, ignore_errors=True)
        (prof / "chrome").mkdir(parents=True, exist_ok=True)
        (prof / "downloads").mkdir(parents=True, exist_ok=True)
        (prof / "user.js").write_text(DARK_FIREFOX_PREFS.replace("/tmp/honeybot_ytapp_profile/downloads", str(prof / "downloads")), encoding="utf-8")
        (prof / "chrome" / "userChrome.css").write_text(DARK_USERCHROME_CSS + KIOSK_HIDE_TOOLBAR_CSS, encoding="utf-8")
        (prof / "chrome" / "userContent.css").write_text(DARK_USERCONTENT_CSS, encoding="utf-8")
        ff_exe, app_t0 = shutil.which("firefox", path=x_env["PATH"]), time.time()
        b_cmd = [ff_exe, "--profile", str(prof), "--no-remote", "--new-instance", "--kiosk", url] if ff_exe else ["chromium", f"--user-data-dir={prof}", f"--app={url}"]
        ff_proc = subprocess.Popen(b_cmd, env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        _promote_kiosk_firefox(x_env, cover_title="PIPULATE_SANDWICH_CLI")
        if studio_audio:
            _speak_local_studio("First-time launch: your local web app opens in the browser, then Ghost Driver runs Hello Workflow step by step.")
        slug_keys = dict.fromkeys((app_slug, app_slug.split("_", 1)[0]))
        rcpts = [
            d / "data" / f"{sk}_demo_receipt.json"
            for d in (STUDIO_DIR, STAGE_DIR, repo_root)
            for sk in slug_keys
        ]
        while time.time() < app_t0 + 95.0 and not deed_ok:
            deed_ok = any(rp.is_file() and rp.stat().st_mtime > app_t0 for rp in rcpts)
            if not deed_ok:
                time.sleep(0.5)
        if deed_ok:
            time.sleep(1.8 if fast else 3.5)
            _wait_for_local_voice_idle(max_wait=30.0)
            time.sleep(0.6 if fast else 1.4)
        if ff_proc is not None:
            ff_proc.terminate()
        subprocess.run(["pkill", "-f", str(prof)], check=False)
        ff_proc = None
        time.sleep(0.35)
        mk = len(ansi_buf)
        gate_p.unlink(missing_ok=True)
        if shutil.which("wmctrl", path=x_env["PATH"]):
            subprocess.run(["wmctrl", "-r", "PIPULATE_SANDWICH_CLI", "-b", "add,fullscreen,above,skip_taskbar,skip_pager"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            subprocess.run(["wmctrl", "-a", "PIPULATE_SANDWICH_CLI"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        _wait_out(prompt_tok, mk, 5.0)
        if studio_audio:
            _speak_local_studio("Done. Quit the browser and delete the sunpug folder. Your journal survives untouched, with zero lock-in.")
        _run_cli("rm -rf ~/sunpug && ls ~", 4.0)
        swept_ok = (not sp_dir.exists()) and j_path.is_file()
        _run_cli("cat ~/journal/journal.txt", 4.0)
        time.sleep(0.9 if fast else 2.8)
        _type_keys("exit\r")
    finally:
        if ff_proc is not None:
            ff_proc.terminate()
        subprocess.run(["pkill", "-f", str(prof)], check=False)
        if proc.poll() is None:
            proc.kill()
        try:
            os.close(master_fd)
        except OSError:
            pass
        rd_th.join(timeout=2.0)
        prime_fh.close()
        if alac_proc is not None:
            alac_proc.terminate()
        for fp in (p_fifo, sz_p):
            fp.unlink(missing_ok=True)
        shutil.rmtree(prof, ignore_errors=True)
        shutil.rmtree(home_d, ignore_errors=True)
    ok_all = bool(installed_ok and deed_ok and swept_ok)
    _record_stage_receipt("sandwich", "studio" if is_studio else "prime", ok_all, f"app={app_slug},port={port},disp={disp},fast={fast}")
    return 0 if ok_all else 1


def run_ytvim(
    action: str,
    say_text: str = "",
    dry_run: bool = False,
    pause_audio: bool = True,
    local_only: bool = False,
    fast: bool = False,
    cast_out: Path | None = None,
    prime_window: bool = False,
    display_override: str = "",
) -> int:
    if action == "say":
        return speak_on_honeybot(say_text, dry_run=dry_run)
    if action == "demo":
        res = run_ytvim_demo(dry_run=dry_run, local_only=local_only, fast=fast, pause_audio=pause_audio, cast_out=cast_out, prime_window=prime_window, display_override=display_override)
        return 0 if res.get("ok") else 1

    if dry_run:
        print(
            f"🎬 [DRY RUN] ytvim action={action} | stream=Prime(script -q -f) -> "
            f"{HONEYBOT_HOST}:{VIM_ANSI_FIFO} (Alacritty Fullscreen :10.0, sentinel_pause=True)"
        )
        return 0

    if action == "status":
        rem = subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=5",
                HONEYBOT_HOST,
                "pgrep -af '[H]ONEYBOT_LIVE_VIM' || echo 'NO_VIM_STAGE'",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        print(f"📺 Honeybot :10.0 ytvim stage: {(rem.stdout or '').strip()}")
        return 0

    if action == "stop":
        stop_script = (
            "import json, pathlib, subprocess\n"
            f"sp = pathlib.Path({OPTICS_SLOT_FILE!r})\n"
            "if sp.is_file():\n"
            "    try:\n"
            "        if json.loads(sp.read_text(encoding='utf-8')).get('state') != 'waiting':\n"
            "            sp.write_text(json.dumps({'state': 'done'}), encoding='utf-8')\n"
            "    except Exception:\n"
            "        pass\n"
            "subprocess.run(['pkill', '-f', 'HONEYBOT_LIVE_VIM'], check=False)\n"
            f"pathlib.Path({VIM_ANSI_FIFO!r}).unlink(missing_ok=True)\n"
            + REMOTE_RESUME_SNIPPET
        )
        subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", HONEYBOT_HOST, "python3", "-"],
            input=stop_script,
            text=True,
            check=False,
        )
        print("🛑 Dismissed Honeybot Live Neovim stage window, cleared sentinel pause, & resumed Storytime.")
        return 0

    # action == "start"
    remote_prep = f"""
import os, pathlib, subprocess, time
{REMOTE_PAUSE_SNIPPET}
env = os.environ.copy()
extra = "/etc/profiles/per-user/mike/bin:/home/mike/.nix-profile/bin:/run/current-system/sw/bin:/usr/bin:/bin"
env["PATH"] = extra + ":" + env.get("PATH", "")
env["DISPLAY"] = ":10.0"
_pause_honeybot_stage(pause_audio={pause_audio!r})
subprocess.run(["pkill", "-f", "HONEYBOT_LIVE_VIM"], check=False)
p = pathlib.Path({VIM_ANSI_FIFO!r})
p.unlink(missing_ok=True)
p.write_text("\\033[2J\\033[H🔴 LIVE TERMINAL / NEOVIM STREAM FROM PIPULATE PRIME...\\r\\n", encoding="utf-8")
proc = subprocess.Popen(
    [
        "alacritty",
        "--title", "HONEYBOT_LIVE_VIM",
        "-o", "window.startup_mode=\\"Fullscreen\\"",
        "-o", "font.size=16.0",
        "-e", "bash", "-c", "stty -echo -echoctl -icanon </dev/tty 2>/dev/null || true; cat </dev/tty >/dev/null 2>&1 & tput civis 2>/dev/null || true; exec tail -f -c +1 {VIM_ANSI_FIFO}"
    ],
    env=env,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=True,
)
pathlib.Path("/tmp/honeybot_weebo_active").write_text(str(proc.pid), encoding="utf-8")
time.sleep(0.6)
subprocess.run(["wmctrl", "-r", "HONEYBOT_LIVE_VIM", "-b", "add,fullscreen,above"], env=env, check=False)
print("YTVIM_STAGE_READY")
"""
    prep = subprocess.run(
        ["ssh", HONEYBOT_HOST, "python3", "-"],
        input=remote_prep,
        text=True,
        check=False,
    )
    if prep.returncode != 0:
        print(f"❌ Failed to open Alacritty stage window on {HONEYBOT_HOST}.")
        return 1

    if say_text:
        speak_on_honeybot(say_text, dry_run=False)

    print("╔══════════════════════════════════════════════════════════════════════╗")
    print("║ 🔴 LIVE ON YOUTUBE: Your terminal is now mirrored on Honeybot :10.0! ║")
    print("║ • Open Neovim (`vim ...`) or run commands normally.                  ║")
    print("║ • Type `exit` (or Ctrl+D) at the shell prompt to leave the stage!    ║")
    print("╚══════════════════════════════════════════════════════════════════════╝")
    try:
        ssh_consumer = subprocess.Popen(
            ["ssh", HONEYBOT_HOST, f"cat >> {VIM_ANSI_FIFO}"],
            stdin=subprocess.PIPE,
        )
        subprocess.run(["script", "-q", "-f", "/dev/stdout"], stdout=ssh_consumer.stdin, check=False)
        if ssh_consumer.stdin:
            ssh_consumer.stdin.close()
        ssh_consumer.wait(timeout=5)
    except KeyboardInterrupt:
        pass
    finally:
        run_ytvim("stop", dry_run=False)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Project Pipulate FastHTML App or Neovim onto Honeybot :10.0.")
    parser.add_argument("mode", choices=("app", "vim"), help="Stage mode: 'app' (FastHTML browser) or 'vim' (terminal/Neovim).")
    parser.add_argument("args", nargs="*", help="Action (start|stop|status|say) and optional URL path or 'optics' preset.")
    parser.add_argument("--optics-demo", action="store_true", help="Launch 911 LLM Optics with hands-free Ghost Driver (?demo=1).")
    parser.add_argument("--no-freeze", action="store_true", help="Do not set /tmp/honeybot_weebo_active sentinel while stage is active.")
    parser.add_argument("--keep-audio", action="store_true", help="Keep Honeybot Storytime background narration playing during stage overlay.")
    parser.add_argument("--mute-stage", action="store_true", help="Do not route Pipulate Prime voice_synthesis audio over SSH to Honeybot.")
    parser.add_argument("--say", type=str, default="", help="Optional scripted Piper TTS line spoken directly on Honeybot's audio bus.")
    parser.add_argument("--outro", type=str, default="", help="Optional closing Piper TTS line spoken after --wait detects deed seal.")
    parser.add_argument("--wait", action="store_true", help="Wait for Ghost Driver to seal a fresh optics_deed.zip, then auto-stop and release port 15001.")
    parser.add_argument("--wait-timeout", type=int, default=180, help="Max seconds to wait for Ghost Driver completion under --wait (default: 180).")
    parser.add_argument("--once", action="store_true", help="Check once and exit when running watch-breaks.")
    parser.add_argument("--local-only", action="store_true", help="Run ytvim demo locally in pty without opening Honeybot :10.0.")
    parser.add_argument("--fast", action="store_true", help="Accelerate ytvim demo typing cadence for preflight tests.")
    parser.add_argument("--prime", action="store_true", help="Open demo in a local Pipulate Prime X11 window (zero Honeybot/DMZ impact).")
    parser.add_argument("--port", type=int, default=None, help="Override local Pipulate port for --prime (default 5001; e.g. 5003).")
    parser.add_argument("--display", type=str, default="", help="Override local X11 DISPLAY for --prime (e.g. :99 Xephyr/Xvfb).")
    parser.add_argument("--cast-out", type=Path, default=None, help="Optional asciinema v2 .cast output file for Video Factory.")
    parser.add_argument("--dry-run", action="store_true", help="Verify stage command routing without side effects.")
    parsed = parser.parse_args()

    action = "start"
    subpath = "/"
    say_parts: list[str] = []
    prime_flag = bool(parsed.prime)
    vim_demo_alias = False
    one_shot_optics = False
    if parsed.args and parsed.args[0].strip().lower() == "say":
        action = "say"
        say_parts = list(parsed.args[1:])
    else:
        for token in parsed.args:
            low = token.strip().lower()
            if low in ("local", "prime"):
                prime_flag = True
            elif low == "vim-demo":
                vim_demo_alias = True
                action = "demo"
            elif low == "optics-demo":
                one_shot_optics = True
                subpath = "/optics_workflow?demo=1"
            elif low in (
                "start", "stop", "status", "demo", "sandwich", "kill", "heal-worktree", "sync",
                "watch-breaks", "watch", "daemon", "watch-daemon", "watch-start",
                "restart-daemon", "ensure-daemon", "watch-stop", "watch-status", "watch-log",
            ):
                action = "stop" if low == "kill" else ("watch-breaks" if low == "watch" else low)
            elif low in ("optics", "911"):
                subpath = "/optics_workflow?demo=1"
            elif token.startswith("/"):
                subpath = token.strip()

    say_text = parsed.say or (" ".join(say_parts).strip() if say_parts else "")
    if parsed.optics_demo:
        subpath = "/optics_workflow?demo=1"
    if parsed.mode == "app" and not vim_demo_alias and (action == "demo" or one_shot_optics):
        action = "start"
        subpath = "/optics_workflow?demo=1"
        one_shot_optics = True

    if parsed.mode == "app" and not vim_demo_alias:
        do_wait = bool(parsed.wait or one_shot_optics)
        return run_ytapp(
            action=action,
            subpath=subpath,
            say_text=say_text,
            outro_text=parsed.outro or (DEFAULT_OPTICS_OUTRO_TEXT if one_shot_optics else ""),
            dry_run=parsed.dry_run,
            freeze_hud=not parsed.no_freeze,
            pause_audio=not parsed.keep_audio,
            wait_for_deed=do_wait,
            wait_timeout=parsed.wait_timeout,
            mute_stage=parsed.mute_stage,
            watch_once=parsed.once,
            prime_local=prime_flag,
            port_override=parsed.port,
            display_override=parsed.display,
        )
    if action == "sandwich":
        return run_sandwich_demo(port=parsed.port or LOCAL_PORT, display_override=parsed.display, fast=parsed.fast, dry_run=parsed.dry_run)
    return run_ytvim(
        action=action,
        say_text=say_text,
        dry_run=parsed.dry_run,
        pause_audio=not parsed.keep_audio,
        local_only=parsed.local_only,
        fast=parsed.fast,
        cast_out=parsed.cast_out,
        prime_window=prime_flag,
        display_override=parsed.display,
    )


if __name__ == "__main__":
    sys.exit(main())
