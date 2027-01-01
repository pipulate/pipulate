#!/usr/bin/env python3
"""studio.py — Project Pipulate Local Video Production Studio (:20.0 / :5003)."""

import argparse
import hashlib
import json
import os
import wave
from pathlib import Path
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.parse

REPO_ROOT = Path(__file__).resolve().parents[1]
STUDIO_DISPLAY = os.environ.get("PIPULATE_STUDIO_DISPLAY", ":20")
STUDIO_DISP_NUM = STUDIO_DISPLAY.lstrip(":").split(".")[0]
STUDIO_GEOM = os.environ.get("PIPULATE_STUDIO_GEOM", "1920x1080x24")
STUDIO_RES = "x".join(STUDIO_GEOM.split("x")[:2])
STUDIO_PORT = int(os.environ.get("PIPULATE_STUDIO_PORT", "5003"))
STUDIO_VNC_PORT = int(os.environ.get("PIPULATE_STUDIO_VNC_PORT", "5920"))
STUDIO_SINK = os.environ.get("PIPULATE_STUDIO_SINK", "pipulate_studio")
STUDIO_TMUX = "pipulate-studio"
STUDIO_DIR = Path(os.environ.get("PIPULATE_STUDIO_DIR", "~/.local/share/pipulate/studio")).expanduser()
TAKES_DIR = Path(os.environ.get("PIPULATE_STUDIO_VIDEOS", "~/Videos/pipulate_studio")).expanduser()
OBS_CFG_DIR = Path(os.environ.get("PIPULATE_STUDIO_OBS_DIR", "~/.config/pipulate/studio_obs")).expanduser()
REC_STATE_FILE = Path(f"/tmp/pipulate_studio_rec_{os.getuid()}.json")
FFCAPS_CACHE_FILE = Path(f"/tmp/pipulate_studio_ffcaps_{os.getuid()}.json")
FFMPEG_LOG_FILE = Path(f"/tmp/pipulate_studio_ffmpeg_{os.getuid()}.log")

def _sys_env(**extra: str) -> dict[str, str]:
    drop = ("LD_LIBRARY_PATH", "SESSION_MANAGER", "DESKTOP_STARTUP_ID")
    env = {k: v for k, v in os.environ.items() if k not in drop}
    if Path("/run/opengl-driver/lib").is_dir():
        env["LD_LIBRARY_PATH"] = "/run/opengl-driver/lib"
    p_sock = Path(f"/run/user/{os.getuid()}/pulse/native")
    if p_sock.exists() and "PULSE_SERVER" not in env:
        env["PULSE_SERVER"] = f"unix:{p_sock}"
    env["PATH"] = "/run/current-system/sw/bin:" + env.get("PATH", "")
    return {**env, **extra}

def _http_alive(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.35) as s:
            s.settimeout(0.35)
            s.sendall(b"GET /favicon.ico HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            toks = s.recv(64).decode("latin1", "ignore").splitlines()[0].split()
            return len(toks) >= 2 and toks[1].isdigit() and int(toks[1]) < 500
    except Exception:
        return False

def _scan_studio_procs(include_clients: bool = False) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {"xvfb": [], "wm": [], "vnc": [], "server": [], "clients": []}
    me, uid, disp_vals = os.getpid(), os.getuid(), {f":{STUDIO_DISP_NUM}", f":{STUDIO_DISP_NUM}.0"}
    for entry in (Path("/proc").iterdir() if Path("/proc").is_dir() else ()):
        if not entry.name.isdigit() or int(entry.name) == me:
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            argv = [x.decode("utf-8", "ignore") for x in (entry / "cmdline").read_bytes().split(b"\x00") if x]
            if not argv:
                continue
            pid, exe, cmd = int(entry.name), os.path.basename(argv[0]), " ".join(argv)
            if "Xvfb" in exe and f":{STUDIO_DISP_NUM}" in argv:
                found["xvfb"].append(pid)
                continue
            if "x11vnc" in exe and (str(STUDIO_VNC_PORT) in argv or f":{STUDIO_DISP_NUM}" in argv):
                found["vnc"].append(pid)
                continue
            if not include_clients and "xfwm4" not in exe and not ("server.py" in cmd and "python" in cmd):
                continue
            env_m = dict(i.decode("utf-8", "ignore").split("=", 1) for i in (entry / "environ").read_bytes().split(b"\x00") if b"=" in i)
            if "server.py" in cmd and "python" in cmd and env_m.get("PIPULATE_PORT", "").strip() == str(STUDIO_PORT):
                found["server"].append(pid)
            elif env_m.get("DISPLAY", "").strip() in disp_vals:
                found["wm" if "xfwm4" in exe else "clients"].append(pid)
        except OSError:
            continue
    return found

def _sink_module_ids() -> list[str]:
    env = _sys_env()
    if not shutil.which("pactl", path=env["PATH"]):
        return []
    out = subprocess.run(["pactl", "list", "short", "modules"], env=env, capture_output=True, text=True, check=False).stdout or ""
    return [ln.split()[0] for ln in out.splitlines() if "module-null-sink" in ln and f"sink_name={STUDIO_SINK}" in ln and ln.split()[:1]]

def cmd_status() -> int:
    procs, xsock, m_ids = _scan_studio_procs(), Path(f"/tmp/.X11-unix/X{STUDIO_DISP_NUM}").exists(), _sink_module_ids()
    print(f"🎬 Pipulate Video Production Studio ({STUDIO_DISPLAY} · {STUDIO_RES} · :{STUDIO_PORT})")
    print(f"   • Display {STUDIO_DISPLAY:<6} : {'LIVE (pid=' + ','.join(map(str, procs['xvfb'])) + ')' if (procs['xvfb'] and xsock) else 'DOWN'}")
    print(f"   • Compositor     : {'LIVE (xfwm4 pid=' + ','.join(map(str, procs['wm'])) + ')' if procs['wm'] else 'DOWN'}")
    print(f"   • Audio Booth    : {'LIVE (sink=' + STUDIO_SINK + ', mod=' + ','.join(m_ids) + ')' if m_ids else 'DOWN'}")
    print(f"   • Studio :{STUDIO_PORT}   : {'LIVE' if _http_alive(STUDIO_PORT) else 'DOWN'} ({STUDIO_DIR}, Watchdog OFF)")
    ff_bin, has_x11, has_nv = _resolve_ffmpeg()
    obs_ok = bool(shutil.which("obs", path=_sys_env()["PATH"]))
    rec_s = "IDLE"
    if REC_STATE_FILE.is_file():
        try:
            rd = json.loads(REC_STATE_FILE.read_text(encoding="utf-8"))
            if Path(f"/proc/{rd.get('pid', 0)}").exists():
                rec_s = f"RECORDING pid={rd['pid']} -> {rd.get('out')}"
        except Exception:
            pass
    l_ids, v_pids = _loopback_module_ids(), _viewer_pids()
    print(f"   • Control Glass  : {'LIVE (127.0.0.1:' + str(STUDIO_VNC_PORT) + (', viewer=' + ','.join(map(str, v_pids)) if v_pids else '') + ')' if procs['vnc'] else 'STANDBY (`studio monitor`)'}")
    print(f"   • Speaker Monitor: {'LIVE (1-way -> ' + (_default_desk_sink() or 'desk') + ', mod=' + ','.join(l_ids) + ')' if l_ids else 'MUTED (`studio monitor`)'}")
    print(f"   • Recorder Gear  : {rec_s} | ffmpeg={'READY' if (ff_bin and has_x11) else 'MISSING_X11GRAB'} nvenc={has_nv} | obs={'READY' if obs_ok else 'ABSENT'}")
    print(f"   • Lane Isolation : Desk :5001={'LIVE' if _http_alive(5001) else 'DOWN'} | Broadcast Stage :5002={'LIVE' if _http_alive(5002) else 'DOWN'}")
    return 0

def _resolve_ffmpeg() -> tuple[str, bool, bool]:
    env = _sys_env()
    try:
        cache = json.loads(FFCAPS_CACHE_FILE.read_text(encoding="utf-8")) if FFCAPS_CACHE_FILE.is_file() else {}
    except Exception:
        cache = {}
    best, best_x11, best_nv, dirty = "", False, False, False
    for c in dict.fromkeys(x for x in ("/run/current-system/sw/bin/ffmpeg", shutil.which("ffmpeg") or "") if x and os.path.isfile(x)):
        rp = os.path.realpath(c)
        if rp in cache and isinstance(cache[rp], list) and len(cache[rp]) == 2:
            has_x11, has_nv = bool(cache[rp][0]), bool(cache[rp][1])
        else:
            c_env = env if c.startswith("/run/current-system/") else {**os.environ, "LD_LIBRARY_PATH": f"/run/opengl-driver/lib:{os.environ.get('LD_LIBRARY_PATH', '')}"}
            dev = subprocess.run([c, "-hide_banner", "-devices"], env=c_env, capture_output=True, text=True, check=False).stdout or ""
            enc = subprocess.run([c, "-hide_banner", "-encoders"], env=c_env, capture_output=True, text=True, check=False).stdout or ""
            has_x11, has_nv = ("x11grab" in dev or "xcbgrab" in dev), ("h264_nvenc" in enc)
            cache[rp], dirty = [has_x11, has_nv], True
        if not best or (has_x11 and not best_x11):
            best, best_x11, best_nv = c, has_x11, has_nv
        if best_x11 and best_nv:
            break
    if dirty:
        try:
            FFCAPS_CACHE_FILE.write_text(json.dumps(cache), encoding="utf-8")
        except OSError:
            pass
    return best, best_x11, best_nv

def cmd_up(quiet: bool = False) -> int:
    env, xsock = _sys_env(), Path(f"/tmp/.X11-unix/X{STUDIO_DISP_NUM}")
    if not _scan_studio_procs()["xvfb"]:
        subprocess.Popen(["Xvfb", STUDIO_DISPLAY, "-screen", "0", STUDIO_GEOM, "+extension", "GLX", "+extension", "RENDER", "+extension", "COMPOSITE", "-nolisten", "tcp"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        any(xsock.exists() or time.sleep(0.1) for _ in range(30))
    if xsock.exists() and not _scan_studio_procs()["wm"] and shutil.which("xfwm4", path=env["PATH"]):
        subprocess.Popen(["xfwm4", "--compositor=on"], env=_sys_env(DISPLAY=f"{STUDIO_DISPLAY}.0"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(0.3)
        if shutil.which("xsetroot", path=env["PATH"]):
            subprocess.run(["xsetroot", "-solid", "#0b0f19"], env=_sys_env(DISPLAY=f"{STUDIO_DISPLAY}.0"), check=False)
    if not _sink_module_ids() and shutil.which("pactl", path=env["PATH"]):
        prev = (subprocess.run(["pactl", "get-default-sink"], env=env, capture_output=True, text=True, check=False).stdout or "").strip()
        subprocess.run(["pactl", "load-module", "module-null-sink", f"sink_name={STUDIO_SINK}", "sink_properties=device.description=Pipulate_Studio"], env=env, capture_output=True, check=False)
        if prev and prev != STUDIO_SINK:
            subprocess.run(["pactl", "set-default-sink", prev], env=env, capture_output=True, check=False)
    _ensure_studio_server()
    return 0 if quiet else cmd_status()

def _ensure_studio_server(sync_head: bool = False, mute_voice: bool | None = None) -> bool:
    v_cfg = Path.home() / ".config" / "pipulate" / f"voice_{STUDIO_PORT}"
    want_v = None if mute_voice is None else ("no" if mute_voice else "yes")
    cur_v = v_cfg.read_text(encoding="utf-8").strip().lower() if v_cfg.is_file() else ""
    if not sync_head and _http_alive(STUDIO_PORT) and (want_v is None or cur_v == want_v):
        return True
    STUDIO_DIR.parent.mkdir(parents=True, exist_ok=True)
    if not (STUDIO_DIR / ".git").exists():
        subprocess.run(["git", "-C", str(REPO_ROOT), "worktree", "prune"], capture_output=True, check=False)
        shutil.rmtree(STUDIO_DIR, ignore_errors=True)
        subprocess.run(["git", "-C", str(REPO_ROOT), "worktree", "add", "--quiet", "--detach", str(STUDIO_DIR), "HEAD"], check=True)
    v_lnk = STUDIO_DIR / ".venv"
    if v_lnk.is_symlink() or not v_lnk.exists():
        v_lnk.unlink(missing_ok=True)
        v_lnk.symlink_to(REPO_ROOT / ".venv")
    for sub in ("data", "logs", "Workshop/corporate", "Workshop/personal", "Workshop/shared"):
        (STUDIO_DIR / sub).mkdir(parents=True, exist_ok=True)
    if (REPO_ROOT / "whitelabel.txt").is_file() and not (STUDIO_DIR / "whitelabel.txt").is_file():
        shutil.copy2(REPO_ROOT / "whitelabel.txt", STUDIO_DIR / "whitelabel.txt")
    if (REPO_ROOT / ".env").is_file() and not (STUDIO_DIR / ".env").exists():
        (STUDIO_DIR / ".env").symlink_to(REPO_ROOT / ".env")
    if (STUDIO_DIR / "scripts" / "link_tiers.sh").is_file():
        subprocess.run(["bash", str(STUDIO_DIR / "scripts" / "link_tiers.sh")], cwd=str(STUDIO_DIR), capture_output=True, check=False)
    if sync_head and (STUDIO_DIR / ".git").exists():
        sha = (subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout or "").strip()
        if sha:
            subprocess.run(["git", "-C", str(STUDIO_DIR), "checkout", "--quiet", "--detach", "--force", sha], check=False)
    (Path.home() / ".config" / "pipulate").mkdir(parents=True, exist_ok=True)
    eff_v = want_v or (cur_v if cur_v in ("yes", "no") else "yes")
    v_cfg.write_text(f"{eff_v}\n", encoding="utf-8")
    subprocess.run(["tmux", "kill-session", "-t", STUDIO_TMUX], capture_output=True, check=False)
    boot = f'export DISPLAY="{STUDIO_DISPLAY}.0" LD_LIBRARY_PATH="{os.environ.get("LD_LIBRARY_PATH", "")}" PIPULATE_ROOT="{STUDIO_DIR}" PIPULATE_PORT="{STUDIO_PORT}" PIPULATE_NO_WATCHDOG=1 PIPULATE_QUIET_START=1 PIPULATE_VOICE="{eff_v}" PIPULATE_AUDIO_SINK="{STUDIO_SINK}" PULSE_SINK="{STUDIO_SINK}" && source "{STUDIO_DIR}/.venv/bin/activate" && exec python server.py --quiet-start'
    subprocess.run(["tmux", "new-session", "-d", "-s", STUDIO_TMUX, "-c", str(STUDIO_DIR), boot], check=True)
    return any(_http_alive(STUDIO_PORT) or time.sleep(0.5) for _ in range(40))

def cmd_peek(interactive: bool = False) -> int:
    cmd_up(quiet=True)
    env = _sys_env()
    if not _scan_studio_procs()["vnc"]:
        if not shutil.which("x11vnc", path=env["PATH"]):
            print("❌ x11vnc not installed yet; run `nr` first.", file=sys.stderr)
            return 1
        subprocess.Popen(["x11vnc", "-display", STUDIO_DISPLAY, "-localhost", "-rfbport", str(STUDIO_VNC_PORT), "-forever", "-shared", "-nopw", "-quiet"], env=_sys_env(DISPLAY=STUDIO_DISPLAY), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(0.4)
    viewer, existing = shutil.which("vncviewer", path=env["PATH"]), _viewer_pids()
    if not viewer:
        print(f"📡 VNC listening on 127.0.0.1:{STUDIO_VNC_PORT}")
        return 0
    if existing and not interactive:
        print(f"🪟 VIEW-ONLY Studio Control Glass already open (pid={','.join(map(str, existing))}) -> 127.0.0.1:{STUDIO_VNC_PORT}")
        return 0
    desk = ":1" if os.environ.get("DISPLAY", ":1").startswith(STUDIO_DISPLAY) else os.environ.get("DISPLAY", ":1")
    subprocess.Popen([viewer, *([] if interactive else ["-ViewOnly"]), f"127.0.0.1::{STUDIO_VNC_PORT}"], env=_sys_env(DISPLAY=desk), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    print(f"🪟 Opened {'INTERACTIVE' if interactive else 'VIEW-ONLY'} Studio Control Glass on {desk} -> 127.0.0.1:{STUDIO_VNC_PORT}")
    return 0

def _viewer_pids() -> list[int]:
    uid, out = os.getuid(), []
    for e in (Path("/proc").iterdir() if Path("/proc").is_dir() else ()):
        if e.name.isdigit():
            try:
                cmd = (e / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore") if e.stat().st_uid == uid else ""
                if "vncviewer" in cmd and str(STUDIO_VNC_PORT) in cmd:
                    out.append(int(e.name))
            except OSError:
                pass
    return out

def _default_desk_sink() -> str:
    env = _sys_env()
    pa = shutil.which("pactl", path=env["PATH"])
    s = (subprocess.run(["pactl", "get-default-sink"], env=env, capture_output=True, text=True, check=False).stdout or "").strip() if pa else ""
    if s and s != STUDIO_SINK:
        return s
    rows = [ln.split()[1] for ln in (subprocess.run(["pactl", "list", "short", "sinks"], env=env, capture_output=True, text=True, check=False).stdout or "").splitlines() if len(ln.split()) > 1 and ln.split()[1] != STUDIO_SINK] if pa else []
    return next((r for r in rows if "analog" in r), rows[0] if rows else "")

def _loopback_module_ids() -> list[str]:
    env = _sys_env()
    out = (subprocess.run(["pactl", "list", "short", "modules"], env=env, capture_output=True, text=True, check=False).stdout or "") if shutil.which("pactl", path=env["PATH"]) else ""
    return [ln.split()[0] for ln in out.splitlines() if "module-loopback" in ln and f"source={STUDIO_SINK}.monitor" in ln and ln.split()[:1]]

def cmd_monitor(enable: bool = True, dry_run: bool = False) -> int:
    desk_sink, env = _default_desk_sink(), _sys_env()
    if dry_run:
        print(f"🎛️  [DRY RUN] studio {'monitor' if enable else 'unmonitor'} | glass=127.0.0.1:{STUDIO_VNC_PORT} (-ViewOnly) | audio={STUDIO_SINK}.monitor -> {desk_sink or 'NONE'}")
        return 0
    if not enable:
        for mid in _loopback_module_ids():
            subprocess.run(["pactl", "unload-module", mid], env=env, capture_output=True, check=False)
        print("🔇 Studio Speaker Monitor OFF (booth isolated; Control Glass untouched).")
        return 0
    cmd_peek(interactive=False)
    if not _loopback_module_ids() and desk_sink and shutil.which("pactl", path=env["PATH"]):
        subprocess.run(["pactl", "load-module", "module-loopback", f"source={STUDIO_SINK}.monitor", f"sink={desk_sink}", "latency_msec=40", "source_dont_move=true", "sink_dont_move=true"], env=env, capture_output=True, check=False)
    print(f"🔊 Studio Speaker Monitor LIVE (1-way: {STUDIO_SINK}.monitor -> {desk_sink or 'NONE'}, mod={','.join(_loopback_module_ids()) or 'none'})")
    return 0

def cmd_stop_record() -> int:
    if not REC_STATE_FILE.is_file():
        print("ℹ️  No active studio recording.")
        return 0
    try:
        rd = json.loads(REC_STATE_FILE.read_text(encoding="utf-8"))
        pid, out_p = int(rd.get("pid", 0)), Path(rd.get("out", ""))
    except Exception:
        REC_STATE_FILE.unlink(missing_ok=True)
        return 0
    if pid > 0 and Path(f"/proc/{pid}").exists():
        os.kill(pid, signal.SIGINT)
        any((not Path(f"/proc/{pid}").exists()) or time.sleep(0.2) for _ in range(40))
    REC_STATE_FILE.unlink(missing_ok=True)
    print(f"🎞️  Saved studio take: {out_p} ({out_p.stat().st_size if out_p.is_file() else 0:,} bytes)")
    return 0

def cmd_record(seconds: int = 0, name: str = "take", ensure_up: bool = True) -> int:
    if ensure_up:
        cmd_up(quiet=True)
    if REC_STATE_FILE.is_file():
        cmd_stop_record()
    ff_bin, has_x11, has_nv = _resolve_ffmpeg()
    if not ff_bin or not has_x11:
        print("❌ System ffmpeg with x11grab not found. Rebuild NixOS packages (`nr`) first.", file=sys.stderr)
        return 1
    TAKES_DIR.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "take"
    out_p = TAKES_DIR / f"{time.strftime('%Y%m%d_%H%M%S')}_{slug}.mkv"
    v_enc = ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "20"] if has_nv else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
    a_in = ["-thread_queue_size", "1024", "-f", "pulse", "-i", f"{STUDIO_SINK}.monitor", "-c:a", "aac", "-b:a", "192k"] if _sink_module_ids() else []
    dur_a = ["-t", str(seconds)] if seconds > 0 else []
    argv = [ff_bin, "-hide_banner", "-loglevel", "warning", "-y", "-thread_queue_size", "1024", "-f", "x11grab", "-framerate", "30", "-video_size", STUDIO_RES, "-draw_mouse", "0", "-i", f"{STUDIO_DISPLAY}.0", *a_in, *dur_a, *v_enc, "-pix_fmt", "yuv420p", str(out_p)]
    f_env = _sys_env() if ff_bin.startswith("/run/current-system/") else {**os.environ, "LD_LIBRARY_PATH": f"/run/opengl-driver/lib:{os.environ.get('LD_LIBRARY_PATH', '')}"}
    if seconds > 0:
        print(f"🔴 Recording {seconds}s take on {STUDIO_DISPLAY}.0 -> {out_p} ...")
        rc = subprocess.run(argv, env=f_env, check=False).returncode
        print(f"🎞️  Take complete (rc={rc}, size={out_p.stat().st_size if out_p.is_file() else 0:,} B): {out_p}")
        return rc
    with open(FFMPEG_LOG_FILE, "wb") as log_fh:
        proc = subprocess.Popen(argv, env=f_env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log_fh, start_new_session=True)
    for _ in range(12):
        time.sleep(0.1)
        if proc.poll() is not None:
            err_t = FFMPEG_LOG_FILE.read_text(encoding="utf-8", errors="replace").strip() if FFMPEG_LOG_FILE.is_file() else ""
            print(f"❌ ffmpeg exited early (rc={proc.returncode}): {err_t[-300:]}", file=sys.stderr)
            return 1
        if out_p.is_file() and out_p.stat().st_size > 0:
            break
    REC_STATE_FILE.write_text(json.dumps({"pid": proc.pid, "out": str(out_p), "ts": time.time()}), encoding="utf-8")
    print(f"🔴 Studio recording LIVE (pid={proc.pid}) -> {out_p}\n   Stop & finalize anytime with: studio stop-record")
    return 0

def cmd_obs() -> int:
    cmd_up(quiet=True)
    if not shutil.which("obs", path=_sys_env()["PATH"]):
        print("❌ obs not installed yet; run `nr` first.", file=sys.stderr)
        return 1
    OBS_CFG_DIR.mkdir(parents=True, exist_ok=True)
    desk = ":1" if os.environ.get("DISPLAY", ":1").startswith(STUDIO_DISPLAY) else os.environ.get("DISPLAY", ":1")
    subprocess.Popen(["obs"], env=_sys_env(DISPLAY=desk, XDG_CONFIG_HOME=str(OBS_CFG_DIR)), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    print(f"🎛️  Launched Studio OBS on {desk} (isolated config: {OBS_CFG_DIR}; capture {STUDIO_DISPLAY}.0)")
    return 0

def cmd_down() -> int:
    cmd_stop_record()
    subprocess.run(["tmux", "kill-session", "-t", STUDIO_TMUX], capture_output=True, check=False)
    procs = _scan_studio_procs(include_clients=True)
    for grp in ("vnc", "clients", "server", "wm", "xvfb"):
        for pid in procs[grp]:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
    for mid in [*_loopback_module_ids(), *_sink_module_ids()]:
        subprocess.run(["pactl", "unload-module", mid], env=_sys_env(), capture_output=True, check=False)
    for pid in _viewer_pids():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    print(f"🛑 Studio {STUDIO_DISPLAY} / :{STUDIO_PORT} stopped cleanly (Desk :1/:5001 & Honeybot :10.0/:5002 untouched).")
    return 0

def cmd_sync() -> int:
    ok = _ensure_studio_server(sync_head=True)
    print(f"{'✅' if ok else '❌'} Studio :{STUDIO_PORT} worktree synced to HEAD ({STUDIO_DIR}).")
    return 0 if ok else 1

TTS_CACHE_DIR = Path(f"/tmp/pipulate_studio_tts_{os.getuid()}")
_BEAD_VERBS = frozenset({"desktop", "terminal", "type", "ascii", "clear", "weebo", "browser"})
_ANSI_COLORS = {
    "cyan": "\x1b[36m", "bold_cyan": "\x1b[1;36m", "green": "\x1b[32m", "bold_green": "\x1b[1;32m",
    "amber": "\x1b[33m", "bold_amber": "\x1b[1;33m", "yellow": "\x1b[1;33m", "magenta": "\x1b[1;35m",
    "red": "\x1b[1;31m", "blue": "\x1b[1;34m", "white": "\x1b[1;37m", "dim": "\x1b[2m",
}

def _unescape_ansi(text: str) -> str:
    return re.sub(r"\\(?:e|033|x1[bB])\[", "\x1b[", str(text or ""))

def _resolve_repo_file(rel: str | None) -> Path | None:
    s = str(rel or "").strip()
    if not s:
        return None
    for cand in (Path(s).expanduser(), REPO_ROOT / s.lstrip("/")):
        if cand.is_file():
            return cand.resolve()
    return None

def _load_beats_doc(target: str) -> tuple[dict, list[dict], str]:
    if (target or "kittyhawk").strip().lower() == "kittyhawk":
        return {}, list(KITTYHAWK_BEATS), ""
    import yaml
    raw_t = target.strip()
    yp = next((c for c in (Path(raw_t).expanduser(), REPO_ROOT / raw_t, REPO_ROOT / "assets" / "trails" / raw_t, REPO_ROOT / "assets" / "trails" / f"{raw_t}.yaml") if c.is_file()), None)
    if yp is None:
        return {}, [], f"Cue sheet not found: {target}"
    doc = yaml.safe_load(yp.read_text(encoding="utf-8")) or {}
    beats = [b for b in (doc.get("beats") or []) if isinstance(b, dict)]
    return (doc.get("defaults") or {}), beats, ("" if beats else f"No beats found in {yp}")

def _validate_studio_beats(beats: list[dict]) -> list[str]:
    if str(REPO_ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import weebo as wb
    errs: list[str] = []
    for i, b in enumerate(beats, 1):
        op = str(b.get("beat") or "").strip().lower()
        if op not in _BEAD_VERBS:
            errs.append(f"beat #{i}: unknown verb {op!r} (expected {sorted(_BEAD_VERBS)})")
        if b.get("sound") and _resolve_repo_file(b.get("sound")) is None:
            errs.append(f"beat #{i} ({op}): sound not found: {b.get('sound')!r}")
        if b.get("file") and _resolve_repo_file(b.get("file")) is None:
            errs.append(f"beat #{i} ({op}): ascii file not found: {b.get('file')!r}")
        w_specs = [b] if op == "weebo" else ([b["weebo"]] if b.get("weebo") else [])
        for ws in w_specs:
            wd = ws if isinstance(ws, dict) else {"asset": str(ws)}
            w_asset = str(wd.get("asset") or "seal")
            if not wb.resolve_media_target(w_asset, enroll=False)[0]:
                errs.append(f"beat #{i} ({op}): weebo asset not found: {w_asset!r}")
            if wd.get("sound") and _resolve_repo_file(wd.get("sound")) is None:
                errs.append(f"beat #{i} ({op}): weebo sound not found: {wd.get('sound')!r}")
    return errs

def _precache_beat_tts(beats: list[dict]) -> dict[str, tuple[Path, float]]:
    phrases = list(dict.fromkeys(str(b.get("say") or "").strip() for b in beats if str(b.get("say") or "").strip()))
    if not phrases:
        return {}
    TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for p_dir in (REPO_ROOT, REPO_ROOT / "scripts" / "articles", REPO_ROOT / "remotes" / "honeybot" / "scripts"):
        if str(p_dir) not in sys.path:
            sys.path.insert(0, str(p_dir))
    try:
        import terms as _terms
        norm_fn = _terms.apply_inline_tts_terms
    except Exception:
        def norm_fn(s: str) -> str:
            return s
    out: dict[str, tuple[Path, float]] = {}
    voice = None
    for raw_s in phrases:
        norm_s = str(norm_fn(raw_s)).strip() or raw_s
        wav_p = TTS_CACHE_DIR / f"{hashlib.sha256(norm_s.encode('utf-8')).hexdigest()[:12]}.wav"
        if not wav_p.is_file() or wav_p.stat().st_size <= 44:
            if voice is None:
                import audioizer as _az
                from imports.voice_synthesis import ensure_clean_piper_phonemizer
                from piper.voice import PiperVoice
                local_m = [m for m in sorted((REPO_ROOT / "piper_models").glob("*.onnx")) if Path(f"{m}.json").is_file()]
                mp = next((m for m in local_m if "amy" in m.name.lower()), local_m[0] if local_m else _az.ensure_voice_model("en_US-amy-low.onnx"))
                voice = ensure_clean_piper_phonemizer(PiperVoice.load(str(mp), config_path=f"{mp}.json"))
            tmp_w = wav_p.with_suffix(".tmp.wav")
            with wave.open(str(tmp_w), "wb") as wf:
                voice.synthesize_wav(norm_s, wf)
            tmp_w.replace(wav_p)
        with wave.open(str(wav_p), "rb") as rf:
            dur_s = rf.getnframes() / float(max(1, rf.getframerate()))
        out[raw_s] = (wav_p, dur_s)
    return out

def _render_ascii_bead(b: dict) -> list[bytes]:
    parts: list[str] = []
    if b.get("figlet"):
        import pyfiglet
        parts.append(pyfiglet.figlet_format(str(b["figlet"]), font=str(b.get("font") or "standard")).rstrip("\n"))
    if fp := _resolve_repo_file(b.get("file")):
        parts.append(fp.read_text(encoding="utf-8", errors="replace").rstrip("\n"))
    if b.get("text"):
        parts.append(str(b["text"]).rstrip("\n"))
    body = _unescape_ansi("\n".join(p for p in parts if p))
    if not body:
        return []
    c_pfx = _ANSI_COLORS.get(str(b.get("color") or "").strip().lower(), "")
    c_sfx = "\x1b[0m" if c_pfx else ""
    pad = "  " if b.get("indent", True) else ""
    return [f"{pad}{c_pfx}{ln}{c_sfx}\n".encode("utf-8") for ln in body.splitlines()]

KITTYHAWK_BEATS = [
    {"beat": "desktop", "bg": "#162238", "hold": 1.1},
    {"beat": "terminal", "title": "Pipulate Kitty Hawk (:20.0)", "sound": "assets/sounds/pinball_flipper.wav", "hold": 0.7},
    {"beat": "type", "text": 'echo "Hello World"', "output": "Hello World", "say": "Hello World.", "sound": "assets/sounds/ding.wav", "hold": 0.4},
    {"beat": "weebo", "asset": "seal", "sound": "assets/sounds/pinball_flipper_l.wav", "duration": 2.2, "hold": 0.25},
    {"beat": "weebo", "asset": "assets/images/ai-seo-software.png", "sound": "assets/sounds/ding.wav", "duration": 2.4, "hold": 0.7},
]

def run_studio_beats(target: str = "kittyhawk", dry_run: bool = False, stop_rec_before_teardown: bool = False, on_stage_ready=None) -> int:
    defaults, beats, err = _load_beats_doc(target)
    v_errs = [err] if err else _validate_studio_beats(beats)
    if v_errs:
        for ve in v_errs:
            print(f"❌ [BEAD PREFLIGHT] {ve}", file=sys.stderr)
        return 2
    if dry_run:
        print(f"   ✅ Preflight OK: {len(beats)} bead(s) validated.")
        for i, b in enumerate(beats, 1):
            print(f"   [{i}/{len(beats)}] {b.get('beat')}: {json.dumps({k: v for k, v in b.items() if k != 'beat'})}")
        return 0
    tts_map = _precache_beat_tts(beats)
    if str(REPO_ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import ytstage
    x_env = _sys_env(DISPLAY=f"{STUDIO_DISPLAY}.0", LIBGL_ALWAYS_SOFTWARE="1", __GLX_VENDOR_LIBRARY_NAME="mesa", PIPULATE_AUDIO_SINK=STUDIO_SINK, PULSE_SINK=STUDIO_SINK, PIPULATE_VOICE="yes")
    pa, py_bin = shutil.which("paplay", path=x_env["PATH"]), str(REPO_ROOT / ".venv" / "bin" / "python")
    bg_procs: list[subprocess.Popen] = []
    rng, foley_on = random.Random(42), bool(defaults.get("foley", True))
    prompt_b = _unescape_ansi(defaults.get("prompt", "\n  \x1b[1;32m(nix) pipulate $\x1b[0m ")).encode("utf-8")
    def _play_wav(wp: Path | None) -> None:
        if pa and wp and wp.is_file():
            bg_procs.append(subprocess.Popen([pa, f"--device={STUDIO_SINK}", str(wp)], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    def _fire_say(bd: dict) -> tuple[float, float]:
        entry = tts_map.get(str(bd.get("say") or "").strip())
        if not entry:
            return time.monotonic(), 0.0
        _play_wav(entry[0])
        return time.monotonic(), (float(entry[1]) + 0.12 if bd.get("wait_say", True) else 0.0)
    def _fire_weebo(w_spec, cue_wav: str = "", default_wait: bool = True) -> None:
        wd = w_spec if isinstance(w_spec, dict) else {"asset": str(w_spec)}
        cue_s = str(wd.get("sound") or cue_wav or "")
        extra_w = [*(["--cue-sound", cue_s] if cue_s else []), *(["--cut"] if wd.get("cut") else []), *(["--matte"] if wd.get("matte") else [])]
        argv = [py_bin, str(REPO_ROOT / "scripts" / "weebo.py"), str(wd.get("asset", "seal")), "-d", str(wd.get("duration", 2.2)), "--display", f"{STUDIO_DISPLAY}.0", "--sink", STUDIO_SINK, "--pos", str(wd.get("pos", "center")), *extra_w]
        wp = subprocess.Popen(argv, env=x_env)
        wp.wait() if bool(wd.get("wait", default_wait)) else bg_procs.append(wp)
    defer_to_stage = bool(on_stage_ready and len(beats) >= 2 and str(beats[0].get("beat", "")).lower() == "desktop" and not any(beats[0].get(k) for k in ("say", "sound", "weebo")) and str(beats[1].get("beat", "")).lower() in ("terminal", "browser"))
    stage_armed = False
    if on_stage_ready and not defer_to_stage:
        if not on_stage_ready():
            return 1
        stage_armed = True
    fifo_p, alac_proc, fifo_fd, ff_prof = Path(f"/tmp/pipulate_kh_{os.getpid()}.fifo"), None, None, None
    try:
        for b in beats:
            op, say_t0, say_dur = str(b.get("beat", "")).lower(), time.monotonic(), 0.0
            if op == "desktop":
                if shutil.which("xsetroot", path=x_env["PATH"]):
                    subprocess.run(["xsetroot", "-solid", str(b.get("bg", defaults.get("bg", "#162238")))], env=x_env, check=False)
                if on_stage_ready and not stage_armed:
                    continue
                _play_wav(_resolve_repo_file(b.get("sound")))
                say_t0, say_dur = _fire_say(b)
                if b.get("weebo"):
                    _fire_weebo(b["weebo"], default_wait=False)
            elif op == "terminal":
                ttl, alac = str(b.get("title", "Command Line")), shutil.which("alacritty", path=x_env["PATH"])
                raw_g = str(b.get("geom") or "").strip()
                is_xywh = len(raw_g.split(",")) == 4 and all(p.strip().lstrip("-").isdigit() for p in raw_g.split(","))
                cols_n, lines_n = int(b.get("cols", 84)), int(b.get("lines", 21))
                fs_opt = ["-o", 'window.startup_mode="Fullscreen"'] if raw_g == "fullscreen" else ["-o", f"window.dimensions.columns={cols_n}", "-o", f"window.dimensions.lines={lines_n}"]
                dec_opt = [*(["-o", 'window.decorations="None"', "-o", "window.padding.x=18", "-o", "window.padding.y=14"] if not b.get("decorations", True) else []), *(["-o", f"window.position.x={raw_g.split(',')[0].strip()}", "-o", f"window.position.y={raw_g.split(',')[1].strip()}"] if is_xywh else [])]
                fifo_p.unlink(missing_ok=True)
                os.mkfifo(fifo_p)
                alac_proc = subprocess.Popen([alac, "--title", ttl, *fs_opt, *dec_opt, "-o", f"font.size={float(b.get('font_size', 21.0))}", "-o", 'colors.primary.background="#0b0f19"', "-e", "sh", "-c", f'cat "{fifo_p}"'], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                for _ in range(35):
                    try:
                        fifo_fd = os.open(str(fifo_p), os.O_WRONLY | os.O_NONBLOCK)
                        break
                    except OSError:
                        time.sleep(0.08)
                if shutil.which("wmctrl", path=x_env["PATH"]):
                    any((ttl in (subprocess.run(["wmctrl", "-l"], env=x_env, capture_output=True, text=True, check=False).stdout or "")) or time.sleep(0.05) for _ in range(12))
                    wm_args = ["-b", "add,fullscreen"] if raw_g == "fullscreen" else ["-e", f"0,{raw_g}" if is_xywh else "0,210,130,1500,820"]
                    subprocess.run(["wmctrl", "-r", ttl, *wm_args], env=x_env, check=False)
                    subprocess.run(["wmctrl", "-a", ttl], env=x_env, check=False)
                if fifo_fd is not None:
                    os.write(fifo_fd, prompt_b)
                if b.get("weebo"):
                    _fire_weebo(b["weebo"], default_wait=False)
                    if on_stage_ready and not stage_armed and shutil.which("xdotool", path=x_env["PATH"]):
                        any(("" != (subprocess.run(["xdotool", "search", "--name", "honeybot_media_overlay"], env=x_env, capture_output=True, text=True, check=False).stdout or "").strip()) or time.sleep(0.05) for _ in range(24))
                if on_stage_ready and not stage_armed:
                    time.sleep(0.15)
                    if not on_stage_ready():
                        return 1
                    stage_armed = True
                _play_wav(_resolve_repo_file(b.get("sound")))
                say_t0, say_dur = _fire_say(b)
            elif op in ("clear", "ascii") and fifo_fd is not None:
                if op == "clear" or b.get("clear"):
                    os.write(fifo_fd, b"\x1b[2J\x1b[H")
                a_lines, l_dt = (_render_ascii_bead(b) if op == "ascii" else []), float(b.get("line_delay_ms", 0.0)) / 1000.0
                if b.get("weebo"):
                    _fire_weebo(b["weebo"], default_wait=False)
                _play_wav(_resolve_repo_file(b.get("sound")))
                say_t0, say_dur = _fire_say(b)
                for ln_b in a_lines:
                    os.write(fifo_fd, ln_b)
                    if l_dt > 0:
                        time.sleep(l_dt)
                if b.get("show_prompt", op == "clear"):
                    os.write(fifo_fd, prompt_b)
            elif op == "type" and fifo_fd is not None:
                b_foley = ytstage._make_studio_foley(bool(b.get("foley", foley_on)), x_env)
                scale, prev_c, cmd_s = (0.25 if b.get("fast", defaults.get("fast", False)) else 0.72), "", str(b.get("text", ""))
                for ch in cmd_s:
                    os.write(fifo_fd, ch.encode("utf-8"))
                    b_foley(ch)
                    time.sleep(max(0.004, ytstage._human_key_delay(ch, prev_c, rng) * scale))
                    prev_c = ch
                time.sleep(0.14)
                b_foley("\r")
                raw_out = ((subprocess.run(cmd_s, shell=True, cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=float(b.get("timeout", 15.0)), check=False).stdout or "") if b.get("exec") else str(b.get("output", ""))).rstrip("\n")
                fmt_out = "\n".join(f"  {ln}" for ln in _unescape_ansi(raw_out).splitlines())
                os.write(fifo_fd, (f"\n{fmt_out}" if fmt_out else "").encode("utf-8") + prompt_b)
                if b.get("weebo"):
                    _fire_weebo(b["weebo"], default_wait=False)
                _play_wav(_resolve_repo_file(b.get("sound")))
                say_t0, say_dur = _fire_say(b)
            elif op == "weebo":
                say_e = tts_map.get(str(b.get("say") or "").strip())
                use_say_cue = bool(say_e and not b.get("sound"))
                _fire_weebo(b, cue_wav=(str(say_e[0]) if use_say_cue else ""), default_wait=True)
                if use_say_cue and not bool(b.get("wait", True)) and b.get("wait_say", True):
                    say_t0, say_dur = time.monotonic(), float(say_e[1])
                elif not use_say_cue:
                    say_t0, say_dur = _fire_say(b)
            elif op == "browser":
                sub_p = "/" + str(b.get("url") or b.get("app") or "/").lstrip("/")
                raw_g = str(b.get("geom") or "").strip()
                g_pts = [p.strip() for p in raw_g.split(",")]
                is_xywh = len(g_pts) == 4 and all(p.lstrip("-").isdigit() for p in g_pts)
                b_mute = b.get("mute_app", defaults.get("mute_app"))
                if is_xywh or b.get("wait_demo") or b.get("weebo"):
                    _ensure_studio_server(mute_voice=(bool(b_mute) if b_mute is not None else None))
                    (STUDIO_DIR / "data").mkdir(parents=True, exist_ok=True)
                    (STUDIO_DIR / "data" / ".has_greeted").touch(exist_ok=True)
                    ff_prof = Path(f"/tmp/pipulate_studio_ff_{STUDIO_PORT}")
                    subprocess.run(["pkill", "-f", str(ff_prof)], check=False)
                    shutil.rmtree(ff_prof, ignore_errors=True)
                    (ff_prof / "chrome").mkdir(parents=True, exist_ok=True)
                    (ff_prof / "downloads").mkdir(parents=True, exist_ok=True)
                    u_js = ytstage.DARK_FIREFOX_PREFS.replace("/tmp/honeybot_ytapp_profile/downloads", str(ff_prof / "downloads")) + 'user_pref("browser.tabs.inTitlebar", 1);\n'
                    (ff_prof / "user.js").write_text(u_js, encoding="utf-8")
                    (ff_prof / "chrome" / "userChrome.css").write_text(ytstage.DARK_USERCHROME_CSS + ytstage.KIOSK_HIDE_TOOLBAR_CSS, encoding="utf-8")
                    (ff_prof / "chrome" / "userContent.css").write_text(ytstage.DARK_USERCONTENT_CSS, encoding="utf-8")
                    if shutil.which("xdotool", path=x_env["PATH"]):
                        subprocess.run(["xdotool", "mousemove", "1916", "540"], env=x_env, check=False)
                    w_m = shutil.which("wmctrl", path=x_env["PATH"])
                    before_w = {ln.split()[0] for ln in ((subprocess.run(["wmctrl", "-l"], env=x_env, capture_output=True, text=True, check=False).stdout or "").splitlines() if w_m else ()) if ln.strip()}
                    ff_exe = shutil.which("firefox", path=x_env["PATH"])
                    w_arg = ["--width", g_pts[2], "--height", g_pts[3]] if is_xywh else ["--kiosk"]
                    ff_p = subprocess.Popen([ff_exe, "--profile", str(ff_prof), "--no-remote", "--new-instance", *w_arg, f"http://127.0.0.1:{STUDIO_PORT}{sub_p}"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                    bg_procs.append(ff_p)
                    ff_wid, map_t0 = "", 0.0
                    for _ in range(70):
                        time.sleep(0.1)
                        rows_w = (subprocess.run(["wmctrl", "-l"], env=x_env, capture_output=True, text=True, check=False).stdout or "").splitlines() if w_m else []
                        hit = next((ln for ln in rows_w if ln.split()[:1] and ln.split()[0] not in before_w and ("Firefox" in ln or "[DEMO_" in ln or "Pipulate" in ln)), "")
                        if hit:
                            if not ff_wid:
                                ff_wid, map_t0 = hit.split()[0], time.monotonic()
                                if is_xywh and shutil.which("xprop", path=x_env["PATH"]):
                                    subprocess.run(["xprop", "-id", ff_wid, "-f", "_MOTIF_WM_HINTS", "32c", "-set", "_MOTIF_WM_HINTS", "0x2, 0x0, 0x0, 0x0, 0x0"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
                                if w_m and is_xywh:
                                    subprocess.run(["wmctrl", "-i", "-r", ff_wid, "-b", "remove,fullscreen,maximized_vert,maximized_horz"], env=x_env, check=False)
                                    subprocess.run(["wmctrl", "-i", "-r", ff_wid, "-e", f"0,{raw_g}"], env=x_env, check=False)
                            if "[DEMO_" in hit or (time.monotonic() - map_t0) >= 1.1:
                                break
                    if w_m and ff_wid and is_xywh:
                        subprocess.run(["wmctrl", "-i", "-r", ff_wid, "-e", f"0,{raw_g}"], env=x_env, check=False)
                        subprocess.run(["wmctrl", "-i", "-a", ff_wid], env=x_env, check=False)
                    if b.get("close_terminal", True) and alac_proc is not None:
                        if fifo_fd is not None:
                            os.close(fifo_fd)
                            fifo_fd = None
                        if alac_proc.poll() is None:
                            alac_proc.terminate()
                        alac_proc = None
                    if b.get("weebo"):
                        _fire_weebo(b["weebo"], default_wait=False)
                        if on_stage_ready and not stage_armed and shutil.which("xdotool", path=x_env["PATH"]):
                            any(("" != (subprocess.run(["xdotool", "search", "--name", "honeybot_media_overlay"], env=x_env, capture_output=True, text=True, check=False).stdout or "").strip()) or time.sleep(0.05) for _ in range(24))
                    if on_stage_ready and not stage_armed:
                        time.sleep(0.18)
                        if not on_stage_ready():
                            return 1
                        stage_armed = True
                    _play_wav(_resolve_repo_file(b.get("sound")))
                    say_t0, say_dur = _fire_say(b)
                    if b.get("wait_demo", "demo=1" in sub_p):
                        end_t = time.monotonic() + float(b.get("timeout", 60.0))
                        while time.monotonic() < end_t and ff_p.poll() is None:
                            w_txt = (subprocess.run(["wmctrl", "-l"], env=x_env, capture_output=True, text=True, check=False).stdout or "") if w_m else ""
                            if "[DEMO_DONE]" in w_txt or "[DEMO_FAILED]" in w_txt:
                                break
                            time.sleep(0.12)
                    if not b.get("keep_open", True):
                        ff_p.terminate()
                        subprocess.run(["pkill", "-f", str(ff_prof)], check=False)
                else:
                    _play_wav(_resolve_repo_file(b.get("sound")))
                    say_t0, say_dur = _fire_say(b)
                    ytstage._run_prime_local_app(sub_p, STUDIO_PORT, f"{STUDIO_DISPLAY}.0", bool(b.get("wait_deed", False)), int(b.get("timeout", 90)), False)
            rem_voice = max(0.0, say_dur - (time.monotonic() - say_t0))
            time.sleep(max(float(b.get("hold", 0.3)), rem_voice))
        if stop_rec_before_teardown and REC_STATE_FILE.is_file():
            cmd_stop_record()
    finally:
        for bp in bg_procs:
            if bp.poll() is None:
                bp.terminate()
        if ff_prof is not None:
            subprocess.run(["pkill", "-f", str(ff_prof)], check=False)
        if fifo_fd is not None:
            os.close(fifo_fd)
        if alac_proc and alac_proc.poll() is None:
            alac_proc.terminate()
        fifo_p.unlink(missing_ok=True)
        if shutil.which("xsetroot", path=x_env["PATH"]):
            subprocess.run(["xsetroot", "-solid", "#0b0f19"], env=x_env, check=False)
    return 0

def cmd_shoot(demo: str = "vim", url: str = "", fast: bool = False, name: str = "take", watch: bool = False, cut_preset: str = "", dry_run: bool = False) -> int:
    raw_demo = (demo or "vim").strip()
    kind = raw_demo.lower()
    is_beats = kind == "kittyhawk" or kind.endswith((".yaml", ".yml")) or (REPO_ROOT / "assets" / "trails" / f"{raw_demo}.yaml").is_file()
    if not is_beats and kind not in ("vim", "optics", "hello", "sandwich"):
        print("❌ Expected `studio shoot kittyhawk` (or `.yaml`), `vim`, `optics`, or `hello` (`sandwich`).", file=sys.stderr)
        return 2
    default_slugs = {"vim": "its_time_to_vim", "optics": "911_llm_optics", "hello": "hello_sandwich", "sandwich": "hello_sandwich", "kittyhawk": "kittyhawk_maiden_flight"}
    slug = name if (name and name != "take") else default_slugs.get(kind, Path(raw_demo).stem or "beats_take")
    py_bin, yt_py = str(REPO_ROOT / ".venv" / "bin" / "python"), str(REPO_ROOT / "scripts" / "ytstage.py")
    if is_beats:
        d_argv = [py_bin, str(Path(__file__).resolve()), "beats", raw_demo]
    elif kind == "vim":
        d_argv = [py_bin, yt_py, "vim", "demo", "--prime", "--display", f"{STUDIO_DISPLAY}.0", *(["--fast"] if fast else [])]
    elif kind in ("hello", "sandwich"):
        d_argv = [py_bin, yt_py, "vim", "sandwich", "--prime", "--display", f"{STUDIO_DISPLAY}.0", "--port", str(STUDIO_PORT), *(["--fast"] if fast else [])]
    else:
        q_u = f"&url={urllib.parse.quote(url, safe='')}" if url else ""
        d_argv = [py_bin, yt_py, "app", f"/optics_workflow?demo=1{q_u}", "--prime", "--display", f"{STUDIO_DISPLAY}.0", "--port", str(STUDIO_PORT), "--wait"]
    if dry_run:
        print(f"🎬 [DRY RUN] studio shoot {raw_demo} | display={STUDIO_DISPLAY}.0 | sink={STUDIO_SINK} | watch={watch} | slug={slug}")
        print(f"   • Choreography: {' '.join(d_argv)}")
        return run_studio_beats(raw_demo, dry_run=True) if is_beats else 0
    pre_def, pre_b = {}, []
    if is_beats:
        pre_def, pre_b, pre_e = _load_beats_doc(raw_demo)
        v_errs = [pre_e] if pre_e else _validate_studio_beats(pre_b)
        if v_errs:
            for ve in v_errs:
                print(f"❌ [BEAD PREFLIGHT] {ve}", file=sys.stderr)
            return 2
        _precache_beat_tts(pre_b)
    cmd_up(quiet=True)
    if is_beats and shutil.which("xsetroot", path=_sys_env()["PATH"]):
        init_bg = str((pre_b[0].get("bg") if (pre_b and pre_b[0].get("beat") == "desktop" and pre_b[0].get("bg")) else None) or pre_def.get("bg") or "#162238")
        subprocess.run(["xsetroot", "-solid", init_bg], env=_sys_env(DISPLAY=f"{STUDIO_DISPLAY}.0"), check=False)
    if watch:
        cmd_monitor(enable=True)
        time.sleep(0.5)
    has_br = any(str(b.get("beat", "")).lower() == "browser" for b in pre_b)
    mute_app = bool(pre_def.get("mute_app") or any(b.get("mute_app") for b in pre_b if str(b.get("beat", "")).lower() == "browser")) if is_beats else False
    if (not is_beats) or has_br:
        r_sha = (subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout or "").strip()
        s_sha = (subprocess.run(["git", "-C", str(STUDIO_DIR), "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout or "").strip()
        _ensure_studio_server(sync_head=bool(r_sha and r_sha != s_sha), mute_voice=mute_app)
    rec_holder: list[Path] = []
    def _arm_rec() -> bool:
        if cmd_record(seconds=0, name=slug, ensure_up=False) != 0:
            return False
        rec_holder.append(Path(json.loads(REC_STATE_FILE.read_text(encoding="utf-8"))["out"]))
        return True
    if not is_beats and not _arm_rec():
        return 1
    d_env = {**os.environ, "PIPULATE_PORT": str(STUDIO_PORT), "PIPULATE_AUDIO_SINK": STUDIO_SINK, "PULSE_SINK": STUDIO_SINK, "PIPULATE_VOICE": "yes"}
    ding, paplay = REPO_ROOT / "assets" / "sounds" / "ding.wav", shutil.which("paplay", path=_sys_env()["PATH"])
    if not is_beats and fast and ding.is_file() and paplay:
        subprocess.Popen([paplay, f"--device={STUDIO_SINK}", str(ding)], env=_sys_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rc = 1
    try:
        if is_beats:
            rc = run_studio_beats(raw_demo, stop_rec_before_teardown=True, on_stage_ready=_arm_rec)
        else:
            time.sleep(0.25)
            rc = subprocess.run(d_argv, env=d_env, check=False).returncode
            time.sleep(0.6)
    finally:
        if REC_STATE_FILE.is_file():
            cmd_stop_record()
    rec_out = rec_holder[0] if rec_holder else Path("")
    ok = rc == 0 and rec_out.is_file() and rec_out.stat().st_size > 1024
    print(f"{'✅' if ok else '⚠️'} Studio shoot '{kind}' finished (rc={rc}) -> {rec_out}")
    print(f"   • Cut deliverables: studio cut {rec_out.name} --preset all  (yt | short | 2ds | gif)")
    if ok and cut_preset:
        return cmd_cut(source=str(rec_out), preset=cut_preset)
    return 0 if ok else (rc or 1)

_TAKE_EXTS = frozenset({".mkv", ".mp4", ".gif", ".webm", ".mov"})

def cmd_takes() -> int:
    files = sorted((p for p in (TAKES_DIR.iterdir() if TAKES_DIR.is_dir() else ()) if p.is_file() and p.suffix.lower() in _TAKE_EXTS), key=lambda p: p.stat().st_mtime, reverse=True)[:12]
    if not files:
        print(f"📭 No takes in {TAKES_DIR} yet — try: studio shoot vim")
        return 0
    print(f"🎞️  Newest Studio Takes ({TAKES_DIR}):")
    for p in files:
        mb = p.stat().st_size / (1024 * 1024)
        ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime))
        print(f"   • {p.name:<44} {mb:6.2f} MB  ({ts})")
    return 0

def cmd_cut(source: str = "", preset: str = "yt", ss: str = "", to: str = "", loudnorm: bool = True, out: str = "", dry_run: bool = False) -> int:
    if preset == "all":
        return 0 if all(cmd_cut(source=source, preset=p, ss=ss, to=to, loudnorm=loudnorm, dry_run=dry_run) == 0 for p in ("yt", "short", "2ds", "gif")) else 1
    ff_bin, _, has_nv = _resolve_ffmpeg()
    if not ff_bin:
        print("❌ ffmpeg not found.", file=sys.stderr)
        return 1
    f_env = _sys_env() if ff_bin.startswith("/run/current-system/") else {**os.environ, "LD_LIBRARY_PATH": f"/run/opengl-driver/lib:{os.environ.get('LD_LIBRARY_PATH', '')}"}
    src = Path(source).expanduser() if (source and source != "latest") else None
    if src is not None and not src.is_file() and (TAKES_DIR / source).is_file():
        src = TAKES_DIR / source
    if src is None:
        mkvs = sorted((TAKES_DIR.glob("*.mkv") if TAKES_DIR.is_dir() else ()), key=lambda p: p.stat().st_mtime, reverse=True)
        src = mkvs[0] if mkvs else (TAKES_DIR / "latest_take.mkv" if dry_run else None)
    if src is None or (not dry_run and not src.is_file()):
        print(f"❌ No source .mkv found in {TAKES_DIR} — run `studio shoot vim` first.", file=sys.stderr)
        return 1
    custom_out = Path(out).expanduser() if out else None
    if custom_out and not dry_run:
        custom_out.parent.mkdir(parents=True, exist_ok=True)
    trim = [*([ "-ss", ss] if ss else []), *(["-to", to] if to else [])]
    v_enc = ["-c:v", "h264_nvenc", "-preset", "p6", "-cq", "19"] if has_nv else ["-c:v", "libx264", "-preset", "medium", "-crf", "19"]
    a_enc = ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"] if loudnorm else ["-c:a", "aac", "-b:a", "192k"]
    if preset == "gif":
        out_p = custom_out or src.with_name(f"{src.stem}_loop.gif")
        vf = "fps=12,scale=960:-2:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128:stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle"
        argv = [ff_bin, "-hide_banner", "-loglevel", "warning", "-y", *trim, "-i", str(src), "-vf", vf, str(out_p)]
    elif preset == "2ds":
        out_p = custom_out or src.with_name(f"{src.stem}_2ds.mp4")
        ffp = shutil.which("ffprobe", path=f_env["PATH"])
        has_aud = True if dry_run else bool(ffp and (subprocess.run([ffp, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(src)], env=f_env, capture_output=True, text=True, check=False).stdout or "").strip())
        a_flt = "loudnorm=I=-16:TP=-1.5:LRA=11" if loudnorm else "anull"
        bot_f = f"[0:v]crop=1080:640:0:0,drawbox=x=0:y=0:w=1080:h=640:color=0x0b0f19@1:t=fill,drawbox=x=0:y=0:w=1080:h=2:color=0x1e293b@1:t=fill[base];[0:a]asplit=2[aw][aa];[aw]showwaves=s=1080x360:mode=cline:rate=30:colors=0x38bdf8[sw];[base][sw]overlay=0:(H-h)/2:eof_action=pass[bot];[aa]{a_flt}[aout]" if has_aud else "[0:v]crop=1080:640:0:0,drawbox=x=0:y=0:w=1080:h=640:color=0x0b0f19@1:t=fill,drawbox=x=0:y=0:w=1080:h=2:color=0x1e293b@1:t=fill[bot]"
        vf = f"[0:v]crop=760:640:1140:220,pad=1080:640:(ow-iw)/2:(oh-ih)/2:black[top];[0:v]crop=1080:640:40:220,drawbox=x=0:y=0:w=1080:h=2:color=0x1e293b@1:t=fill[mid];{bot_f};[top][mid][bot]vstack=inputs=3[vout]"
        a_map = ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"] if has_aud else []
        argv = [ff_bin, "-hide_banner", "-loglevel", "warning", "-y", *trim, "-i", str(src), "-filter_complex", vf, "-map", "[vout]", *a_map, *v_enc, "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_p)]
    elif preset == "short":
        out_p = custom_out or src.with_name(f"{src.stem}_short.mp4")
        vf = "split[bg][fg];[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:4,eq=brightness=-0.28:saturation=0.75[b];[fg]scale=1080:-2[f];[b][f]overlay=0:(H-h)/2"
        argv = [ff_bin, "-hide_banner", "-loglevel", "warning", "-y", *trim, "-i", str(src), "-filter_complex", vf, *v_enc, "-pix_fmt", "yuv420p", *a_enc, "-movflags", "+faststart", str(out_p)]
    else:
        out_p = custom_out or src.with_name(f"{src.stem}_yt.mp4")
        argv = [ff_bin, "-hide_banner", "-loglevel", "warning", "-y", *trim, "-i", str(src), *v_enc, "-pix_fmt", "yuv420p", *a_enc, "-movflags", "+faststart", str(out_p)]
    if dry_run:
        print(f"✂️  [DRY RUN] studio cut ({preset}) | {src} -> {out_p}\n   • Command: {' '.join(argv)}")
        return 0
    print(f"✂️  Cutting {preset} deliverable -> {out_p} ...")
    rc = subprocess.run(argv, env=f_env, check=False).returncode
    print(f"{'✅' if rc == 0 else '❌'} Finished {preset} cut (rc={rc}, size={out_p.stat().st_size if out_p.is_file() else 0:,} B): {out_p}")
    return rc

def main() -> int:
    p = argparse.ArgumentParser(description="Pipulate Local Video Production Studio (:20.0 / :5003).")
    p.add_argument("action", nargs="?", default="status", choices=("status", "up", "down", "sync", "peek", "monitor", "unmonitor", "beats", "record", "stop-record", "obs", "shoot", "cut", "takes", "list"))
    p.add_argument("target", nargs="?", default="", help="Seconds for `record`, `kittyhawk`|`.yaml`|`vim`|`optics`|`hello` for `shoot`, or `.mkv` path for `cut`.")
    p.add_argument("--watch", action="store_true", help="Open view-only Control Glass + 1-way speaker monitor during `studio shoot`.")
    p.add_argument("--name", default="take", help="Filename slug for `record` or `shoot`.")
    p.add_argument("--url", default="", help="Target URL for `studio shoot optics --url ...`.")
    p.add_argument("--fast", action="store_true", help="Fast typing cadence for `studio shoot vim --fast`.")
    p.add_argument("--preset", default="yt", choices=("yt", "short", "2ds", "gif", "all"), help="Deliverable format for `studio cut`.")
    p.add_argument("--cut", dest="cut_preset", default="", choices=("", "yt", "short", "2ds", "gif", "all"), help="Auto-cut deliverable preset immediately after `studio shoot`.")
    p.add_argument("--out", default="", help="Explicit output path for single-preset `studio cut` (e.g. article GIF).")
    p.add_argument("--ss", default="", help="Optional start timestamp (e.g. 00:00:01.5) for `studio cut`.")
    p.add_argument("--to", default="", help="Optional end timestamp for `studio cut`.")
    p.add_argument("--no-loudnorm", action="store_true", help="Skip EBU R128 loudness normalization in `studio cut`.")
    p.add_argument("--interactive", action="store_true", help="Open `studio peek` with mouse/keyboard enabled.")
    p.add_argument("--dry-run", action="store_true", help="Print plan without side effects.")
    args = p.parse_args()
    if args.action == "peek":
        return cmd_peek(interactive=args.interactive)
    if args.action == "record":
        return cmd_record(seconds=int(args.target) if str(args.target).isdigit() else 0, name=args.name)
    if args.action in ("monitor", "unmonitor"):
        return cmd_monitor(enable=(args.action == "monitor" and str(args.target).lower() != "off"), dry_run=args.dry_run)
    if args.action == "beats":
        return run_studio_beats(target=args.target or "kittyhawk", dry_run=args.dry_run)
    if args.action == "shoot":
        return cmd_shoot(demo=args.target or "vim", url=args.url, fast=args.fast, name=args.name, watch=args.watch, cut_preset=args.cut_preset, dry_run=args.dry_run)
    if args.action == "cut":
        return cmd_cut(source=args.target, preset=args.preset, ss=args.ss, to=args.to, loudnorm=not args.no_loudnorm, out=args.out, dry_run=args.dry_run)
    if args.action in ("takes", "list"):
        return cmd_takes()
    return {"up": cmd_up, "down": cmd_down, "sync": cmd_sync, "status": cmd_status, "stop-record": cmd_stop_record, "obs": cmd_obs}[args.action]()

if __name__ == "__main__":
    sys.exit(main())
