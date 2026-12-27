#!/usr/bin/env python3
"""studio.py — Project Pipulate Local Video Production Studio (:20.0 / :5003)."""

import argparse
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

STUDIO_DISPLAY = os.environ.get("PIPULATE_STUDIO_DISPLAY", ":20")
STUDIO_DISP_NUM = STUDIO_DISPLAY.lstrip(":").split(".")[0]
STUDIO_GEOM = os.environ.get("PIPULATE_STUDIO_GEOM", "1920x1080x24")
STUDIO_RES = "x".join(STUDIO_GEOM.split("x")[:2])
STUDIO_PORT = int(os.environ.get("PIPULATE_STUDIO_PORT", "5003"))
STUDIO_VNC_PORT = int(os.environ.get("PIPULATE_STUDIO_VNC_PORT", "5920"))
STUDIO_SINK = os.environ.get("PIPULATE_STUDIO_SINK", "pipulate_studio")
STUDIO_TMUX = "pipulate-studio"
STUDIO_DIR = Path(os.environ.get("PIPULATE_STUDIO_DIR", "~/.local/share/pipulate/studio")).expanduser()

def _sys_env(**extra: str) -> dict[str, str]:
    drop = ("LD_LIBRARY_PATH", "SESSION_MANAGER", "DESKTOP_STARTUP_ID")
    env = {k: v for k, v in os.environ.items() if k not in drop}
    if Path("/run/opengl-driver/lib").is_dir():
        env["LD_LIBRARY_PATH"] = "/run/opengl-driver/lib"
    env["PATH"] = "/run/current-system/sw/bin:" + env.get("PATH", "")
    return {**env, **extra}

def _http_alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2.5) as r:
            return r.status < 500
    except Exception:
        return False

def _scan_studio_procs() -> dict[str, list[int]]:
    found: dict[str, list[int]] = {"xvfb": [], "wm": [], "vnc": [], "server": [], "clients": []}
    me, disp_vals = os.getpid(), {f":{STUDIO_DISP_NUM}", f":{STUDIO_DISP_NUM}.0"}
    for entry in (Path("/proc").iterdir() if Path("/proc").is_dir() else ()):
        if not entry.name.isdigit() or int(entry.name) == me:
            continue
        try:
            argv = [x.decode("utf-8", "ignore") for x in (entry / "cmdline").read_bytes().split(b"\x00") if x]
            if not argv:
                continue
            pid, exe, cmd = int(entry.name), os.path.basename(argv[0]), " ".join(argv)
            env_m = dict(i.decode("utf-8", "ignore").split("=", 1) for i in (entry / "environ").read_bytes().split(b"\x00") if b"=" in i)
            if "Xvfb" in exe and f":{STUDIO_DISP_NUM}" in argv:
                found["xvfb"].append(pid)
            elif "x11vnc" in exe and (str(STUDIO_VNC_PORT) in argv or f":{STUDIO_DISP_NUM}" in argv):
                found["vnc"].append(pid)
            elif "server.py" in cmd and "python" in cmd and env_m.get("PIPULATE_PORT", "").strip() == str(STUDIO_PORT):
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
    print(f"   • Control Glass  : {'LIVE (127.0.0.1:' + str(STUDIO_VNC_PORT) + ')' if procs['vnc'] else 'STANDBY (`studio peek`)'}")
    print(f"   • Lane Isolation : Desk :5001={'LIVE' if _http_alive(5001) else 'DOWN'} | Broadcast Stage :5002={'LIVE' if _http_alive(5002) else 'DOWN'}")
    return 0

def cmd_up() -> int:
    env, xsock = _sys_env(), Path(f"/tmp/.X11-unix/X{STUDIO_DISP_NUM}")
    if not _scan_studio_procs()["xvfb"]:
        subprocess.Popen(["Xvfb", STUDIO_DISPLAY, "-screen", "0", STUDIO_GEOM, "+extension", "GLX", "+extension", "RENDER", "+extension", "COMPOSITE", "-nolisten", "tcp"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        any(xsock.exists() or time.sleep(0.1) for _ in range(30))
    if xsock.exists() and not _scan_studio_procs()["wm"] and shutil.which("xfwm4", path=env["PATH"]):
        subprocess.Popen(["xfwm4", "--compositor=on"], env=_sys_env(DISPLAY=f"{STUDIO_DISPLAY}.0"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(0.3)
    if not _sink_module_ids() and shutil.which("pactl", path=env["PATH"]):
        prev = (subprocess.run(["pactl", "get-default-sink"], env=env, capture_output=True, text=True, check=False).stdout or "").strip()
        subprocess.run(["pactl", "load-module", "module-null-sink", f"sink_name={STUDIO_SINK}", "sink_properties=device.description=Pipulate_Studio"], env=env, capture_output=True, check=False)
        if prev and prev != STUDIO_SINK:
            subprocess.run(["pactl", "set-default-sink", prev], env=env, capture_output=True, check=False)
    return cmd_status()

def cmd_down() -> int:
    subprocess.run(["tmux", "kill-session", "-t", STUDIO_TMUX], capture_output=True, check=False)
    procs = _scan_studio_procs()
    for grp in ("vnc", "clients", "server", "wm", "xvfb"):
        for pid in procs[grp]:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
    for mid in _sink_module_ids():
        subprocess.run(["pactl", "unload-module", mid], env=_sys_env(), capture_output=True, check=False)
    print(f"🛑 Studio {STUDIO_DISPLAY} / :{STUDIO_PORT} stopped cleanly (Desk :1/:5001 & Honeybot :10.0/:5002 untouched).")
    return 0

def main() -> int:
    p = argparse.ArgumentParser(description="Pipulate Local Video Production Studio (:20.0 / :5003).")
    p.add_argument("action", nargs="?", default="status", choices=("status", "up", "down"))
    args = p.parse_args()
    return {"up": cmd_up, "down": cmd_down, "status": cmd_status}[args.action]()

if __name__ == "__main__":
    sys.exit(main())
