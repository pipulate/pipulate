#!/usr/bin/env python3
"""Alacritty block-letter Pinball Level-Unlock Checklist overlay & turn-state ledger."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

TURN_STATE_PATH = "/tmp/honeybot_pinball_turn.json"
WEEBO_ACTIVE_PATH = "/tmp/honeybot_weebo_active"
OPTICS_SLOT_PATH = "/tmp/honeybot_optics_slot.json"
QUEST_DEFS = (
    ("ball_in_play", "1. SHOW UP", 100, "Showing up is half the battle — your ball is live on the table!"),
    ("ai_bumper", "2. AI BUMPER", 250, "Paste a MikeLev.in link in Claude/ChatGPT — spotlights your hits!"),
    ("loot_or_binge", "3. BRAIN.ZIP", 300, "Download MikeLev.in/brain.zip for your AI or stream /stories/ audio"),
    ("chat_magic", "4. POP MAX", 150, "Type MAX, 911, JOURNAL, 418, or TAG ABC in YouTube Live chat"),
    ("drop_coin", "5. TIP COIN", 1000, "Drop a coin at MikeLev.in/tip to ring the studio bell!"),
)
QUEST_SFX = {
    "ball_in_play": "quest_1_show_up",
    "ai_bumper": "quest_2_ai_bumper",
    "loot_or_binge": "quest_3_brain_zip",
    "chat_magic": "quest_4_pop_max",
    "drop_coin": "quest_5_tip_coin",
}
QUEST_SFX_CANDIDATES = {
    "quest_1_show_up": ("quest_1_show_up.wav", "quiet_arrive.wav", "pinball_flipper.wav"),
    "quest_2_ai_bumper": ("quest_2_ai_bumper.wav", "pinball_bumper.wav", "ding.wav"),
    "quest_3_brain_zip": ("quest_3_brain_zip.wav", "pinball_reel.wav", "pinball_flipper_l.wav", "pinball_flipper.wav"),
    "quest_4_pop_max": ("quest_4_pop_max.wav", "pinball_flipper_r.wav", "pinball_flipper.wav"),
    "quest_5_tip_coin": ("quest_5_tip_coin.wav", "coin.wav", "ding.wav"),
    "coin": ("coin.wav", "ding.wav"),
    "ding": ("ding.wav", "pinball_flipper.wav"),
    "flipper": ("pinball_flipper.wav", "ding.wav"),
}
_CLI_PIPE_UA_RE = re.compile(r"^(?:curl|Wget|fetch\s+libfetch|sunpug-installer)/", re.IGNORECASE)
BOX_OPEN = ("███████", "█     █", "█     █", "█     █", "███████")
BOX_DONE = ("███████", "█ ███ █", "█ ███ █", "█ ███ █", "███████")
FONT_5X5 = {
    "A": (" ████ ", "█    █", "██████", "█    █", "█    █"), "B": ("█████ ", "█    █", "█████ ", "█    █", "█████ "),
    "C": (" █████", "█     ", "█     ", "█     ", " █████"), "D": ("█████ ", "█    █", "█    █", "█    █", "█████ "),
    "E": ("██████", "█     ", "█████ ", "█     ", "██████"), "F": ("██████", "█     ", "█████ ", "█     ", "█     "),
    "G": (" █████", "█     ", "█  ███", "█    █", " ████ "), "H": ("█    █", "█    █", "██████", "█    █", "█    █"),
    "I": ("███", " █ ", " █ ", " █ ", "███"), "J": (" █████", "     █", "     █", "█    █", " ████ "),
    "K": ("█    █", "█  ██ ", "███   ", "█  ██ ", "█    █"), "L": ("█     ", "█     ", "█     ", "█     ", "██████"),
    "M": ("█     █", "██   ██", "█ █ █ █", "█  █  █", "█     █"), "N": ("█    █", "██   █", "█ █  █", "█  █ █", "█   ██"),
    "O": (" ████ ", "█    █", "█    █", "█    █", " ████ "), "P": ("█████ ", "█    █", "█████ ", "█     ", "█     "),
    "Q": (" ████ ", "█    █", "█    █", "█  █ █", " █████"), "R": ("█████ ", "█    █", "█████ ", "█   █ ", "█    █"),
    "S": (" █████", "█     ", " ████ ", "     █", "█████ "), "T": ("█████", "  █  ", "  █  ", "  █  ", "  █  "),
    "U": ("█    █", "█    █", "█    █", "█    █", " ████ "), "V": ("█   █", "█   █", "█   █", " █ █ ", "  █  "),
    "W": ("█     █", "█  █  █", "█ █ █ █", "██   ██", "█     █"), "X": ("█   █", " █ █ ", "  █  ", " █ █ ", "█   █"),
    "Y": ("█   █", " █ █ ", "  █  ", "  █  ", "  █  "), "Z": ("██████", "    █ ", "  ██  ", " █    ", "██████"),
    "0": (" ████ ", "█    █", "█    █", "█    █", " ████ "), "1": (" █ ", "██ ", " █ ", " █ ", "███"),
    "2": ("█████ ", "     █", " ████ ", "█     ", "██████"), "3": ("█████ ", "     █", " ████ ", "     █", "█████ "),
    "4": ("█    █", "█    █", "██████", "     █", "     █"), "5": ("██████", "█     ", "█████ ", "     █", "█████ "),
    "6": (" █████", "█     ", "█████ ", "█    █", " ████ "), "7": ("██████", "     █", "   ██ ", "  █   ", "  █   "),
    "8": (" ████ ", "█    █", " ████ ", "█    █", " ████ "), "9": (" ████ ", "█    █", " █████", "     █", "█████ "),
    " ": ("   ", "   ", "   ", "   ", "   "), ".": ("  ", "  ", "  ", "██", "██"), "!": ("█", "█", "█", " ", "█"),
    "-": ("    ", "    ", "████", "    ", "    "), "+": ("     ", "  █  ", "█████", "  █  ", "     "),
    ":": (" ", "█", " ", "█", " "), "/": ("    █", "   █ ", "  █  ", " █   ", "█    "),
}


def pack_5x5_to_3rows(rows5: tuple[str, ...]) -> tuple[str, str, str]:
    w = max((len(r) for r in rows5), default=0)
    pad = [r.ljust(w) for r in rows5] + [" " * w]
    lut = (" ", "▄", "▀", "█")
    return tuple("".join(lut[((pad[p * 2][x] != " ") << 1) | (pad[p * 2 + 1][x] != " ")] for x in range(w)) for p in range(3))


def render_block_3row(text: str) -> tuple[str, str, str]:
    sp = FONT_5X5[" "]
    return pack_5x5_to_3rows(tuple(" ".join(FONT_5X5.get(c, sp)[i] for c in (text or "").upper()) for i in range(5)))


def compute_quest_points(unlocked: dict) -> int:
    return sum(pts for k, _, pts, _ in QUEST_DEFS if k in (unlocked or {}))


def is_spotlight_active(state: dict | None, now_ts: float | None = None) -> bool:
    ts = time.time() if now_ts is None else float(now_ts)
    return bool(isinstance(state, dict) and float(state.get("spotlight_until") or 0.0) > ts)


def save_turn_state(state: dict, state_path: str = TURN_STATE_PATH) -> dict:
    p = Path(state_path)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return state


def init_or_load_turn(state_path: str = TURN_STATE_PATH, player_tag: str = "YOU", reset: bool = False, spotlight_sec: float = 180.0) -> dict:
    p = Path(state_path)
    now = round(time.time(), 3)
    if not reset and p.is_file():
        try:
            st = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(st, dict):
                unl = dict(st.get("unlocked") or {})
                unl.setdefault("ball_in_play", now)
                st["unlocked"], st["points"] = unl, compute_quest_points(unl)
                return st
        except Exception:
            pass
    unl = {"ball_in_play": now}
    st = {"turn_id": f"turn-{int(now)}", "player_tag": (player_tag or "YOU")[:6].upper(), "started_at": now, "updated_at": now,
          "unlocked": unl, "points": compute_quest_points(unl), "actor_hashes": [], "spotlight_until": round(now + spotlight_sec, 3), "last_quest": "ball_in_play"}
    return save_turn_state(st, state_path=state_path)


def unlock_quest(quest_key: str, actor_hash: str = "", player_tag: str = "", spotlight_sec: float = 180.0, state_path: str = TURN_STATE_PATH) -> tuple[bool, dict]:
    st = init_or_load_turn(state_path=state_path, player_tag=player_tag or "YOU")
    now, valid = round(time.time(), 3), {k for k, _, _, _ in QUEST_DEFS}
    newly = bool(quest_key in valid and quest_key not in st["unlocked"])
    if newly:
        st["unlocked"][quest_key], st["last_quest"] = now, quest_key
    if actor_hash and actor_hash not in st.get("actor_hashes", []):
        st["actor_hashes"] = ([*st.get("actor_hashes", []), str(actor_hash)])[-8:]
    if player_tag:
        st["player_tag"] = player_tag[:6].upper()
    st["points"], st["updated_at"] = compute_quest_points(st["unlocked"]), now
    st["spotlight_until"] = max(float(st.get("spotlight_until") or 0.0), round(now + float(spotlight_sec), 3))
    return newly, save_turn_state(st, state_path=state_path)


def relax_turn_spotlight(state_path: str = TURN_STATE_PATH) -> dict:
    st = init_or_load_turn(state_path=state_path, spotlight_sec=0.0)
    st["spotlight_until"], st["updated_at"] = 0.0, round(time.time(), 3)
    return save_turn_state(st, state_path=state_path)


def classify_pinball_wire_event(
    clean_path: str, status_int: int, ua_str: str = "", is_pirate: bool = False,
    valid_rag: str = None, term_src: str = None, term_badge: str = None,
    valid_tip: str = None, referrer_str: str = "", is_bot: bool = False,
) -> tuple[str | None, bool]:
    st = int(status_int or 0)
    if is_pirate or st < 200 or st >= 400:
        return None, False
    if valid_tip:
        return "drop_coin", True
    p = (clean_path or "").strip()
    base_p = p.split("?", 1)[0]
    is_cli = bool(_CLI_PIPE_UA_RE.search(ua_str or ""))
    if 200 <= st < 300:
        if base_p in ("/brain.zip", "/book.zip") and (not is_bot or is_cli):
            return "loot_or_binge", True
        if not is_bot and (base_p.startswith("/stories") or base_p.endswith("/podcast.xml") or (base_p.startswith("/audio/") and base_p.endswith(".mp3"))):
            return "loot_or_binge", True
        if valid_rag or "exauser" in (ua_str or "").lower():
            return "ai_bumper", False
        if term_src in ("src=rfc9110", "src=install") or term_badge == "🔍 CURL:AIRLOCK":
            return "ai_bumper", True
    ref_l = (referrer_str or "").lower()
    if not is_bot and ("src=youtube" in p or "youtube.com" in ref_l or "youtu.be" in ref_l or base_p.rstrip("/") in ("/live", "/discord", "/patronage")):
        return None, True
    return None, False


def should_display_in_spotlight(
    turn_state: dict | None, actor_hash: str = "", quest_key: str | None = None,
    valid_rag: str | None = None, bell_src: str | None = None, term_badge: str | None = None, now_ts: float | None = None,
) -> tuple[bool, bool]:
    hashes = (turn_state.get("actor_hashes") or ()) if isinstance(turn_state, dict) else ()
    is_player = bool(actor_hash and actor_hash in hashes)
    if not is_spotlight_active(turn_state, now_ts=now_ts):
        return True, is_player
    return bool(is_player or quest_key or valid_rag or bell_src or term_badge), is_player


def render_pinball_card_plain(state: dict) -> str:
    unl = (state or {}).get("unlocked") or {"ball_in_play": 1}
    pts, tag = compute_quest_points(unl), (state or {}).get("player_tag") or "YOU"
    spot = "ON" if is_spotlight_active(state) else "READY"
    out = [f"=== A.I. FISHTANK PINBALL | PLAYER: {tag} | {len(unl)}/{len(QUEST_DEFS)} UNLOCKED | {pts:,} PTS | SPOTLIGHT: {spot} ===", ""]
    for idx, (key, lbl, q_pts, hint) in enumerate(QUEST_DEFS):
        done = key in unl
        b3, t3 = pack_5x5_to_3rows(BOX_DONE if done else BOX_OPEN), render_block_3row(lbl)
        badge = f"  +{q_pts} PTS [{'DONE' if done else 'LOCKED'}]"
        out.extend([f"  {b3[0]}  {t3[0]}", f"  {b3[1]}  {t3[1]}{badge}", f"  {b3[2]}  {t3[2]}", f"           {hint}"])
        if idx < len(QUEST_DEFS) - 1:
            out.append("")
    out.append("  CHAT: MAX · 911 · JOURNAL · 418 · TAG ABC  |  TIPS: MIKELEV.IN/TIP")
    return "\n".join(out)


def render_pinball_card_rich(state: dict, width: int = 102):
    from rich.panel import Panel
    from rich.text import Text
    unl = (state or {}).get("unlocked") or {"ball_in_play": 1}
    pts, tag, spot = compute_quest_points(unl), (state or {}).get("player_tag") or "YOU", ("ON" if is_spotlight_active(state) else "ARMED")
    body = Text()
    body.append(f" 🕹️ PLAYER: {tag}  │  LEVELS: {len(unl)}/{len(QUEST_DEFS)} UNLOCKED  │  SCORE: {pts:,} PTS  │  🎯 LOG SPOTLIGHT: {spot}\n\n", style="bold #38bdf8")
    for idx, (key, lbl, q_pts, hint) in enumerate(QUEST_DEFS):
        done = key in unl
        b3, t3 = pack_5x5_to_3rows(BOX_DONE if done else BOX_OPEN), render_block_3row(lbl)
        b_st, t_st = ("bold #22c55e" if done else "#475569"), ("bold #ffd700" if done else "bold #94a3b8")
        for r_i in range(3):
            body.append(f" {b3[r_i]}  ", style=b_st)
            body.append(t3[r_i], style=t_st)
            if r_i == 1:
                body.append(f"   +{q_pts} {'✓' if done else 'PTS'}", style="bold #7ee787" if done else "dim #64748b")
            body.append("\n")
        body.append(f"          {hint}\n" + ("\n" if idx < len(QUEST_DEFS) - 1 else ""), style="bold #f8fafc" if done else "#94a3b8")
    sub = "[bold #ffd700]💬 Chat:[/bold #ffd700] MAX · 911 · JOURNAL · 418 · TAG ABC  [dim]│[/dim]  [bold #7ee787]🪙 Final Boss Tip:[/bold #7ee787] MikeLev.in/tip"
    return Panel(body, title="[bold #ffd700]🐠🕹️ A.I. FISHTANK PINBALL — BALL IN PLAY[/bold #ffd700]", subtitle=sub, border_style="bright_cyan", width=width, padding=(0, 1))


def resolve_card_sfx(slot: str = "quest_1_show_up") -> str | None:
    key = (slot or "").strip().lower()
    if key in ("", "none", "off", "silent"):
        return None
    here = Path(__file__).resolve().parent
    names = ("quest_1_show_up.wav",) if key == "auto_arrive" else QUEST_SFX_CANDIDATES.get(QUEST_SFX.get(key, key), ("pinball_flipper.wav", "ding.wav"))
    dirs = (Path.home() / ".local" / "share" / "pipulate" / "sounds", Path("/home/mike/www/mikelev.in/assets/sounds"), here.parent / "assets" / "sounds", here.parents[2] / "assets" / "sounds")
    return next((str(d / n) for n in names for d in dirs if (d / n).is_file()), None)


def pop_alacritty_card(state_path: str = TURN_STATE_PATH, duration: float = 10.0, sfx_slot: str = "flipper", cols: int = 104, rows: int = 33, dry_run: bool = False) -> dict:
    st = init_or_load_turn(state_path=state_path)
    env, scr_w, scr_h = dict(os.environ), 1280, 720
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import stream as _st
        env = _st._hydrate_honeybot_x11_env()
        scr_w, scr_h, _, _ = _st._get_honeybot_screen_dimensions(env)
    except Exception:
        env.setdefault("DISPLAY", ":10.0")
    px0, py0, sfx = max(24, (scr_w - cols * 10) // 2), max(16, (scr_h - rows * 20) // 2), resolve_card_sfx(sfx_slot)
    if dry_run:
        return {"ok": True, "dry_run": True, "cols": cols, "rows": rows, "pos": [px0, py0], "sfx": sfx, "points": st["points"]}
    if os.path.exists(WEEBO_ACTIVE_PATH) and (time.time() - os.stat(WEEBO_ACTIVE_PATH).st_mtime) < 45.0:
        return {"ok": False, "deferred": "weebo_active"}
    if os.path.exists(OPTICS_SLOT_PATH) and (time.time() - os.stat(OPTICS_SLOT_PATH).st_mtime) < 180.0:
        return {"ok": False, "deferred": "optics_or_vim_slot"}
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    p_env = env.get("PATH")
    alac = shutil.which("alacritty", path=p_env)
    if not alac:
        return {"ok": False, "error": "no_alacritty"}
    subprocess.run(["pkill", "-f", "alacritty.*honeybot_pinball_card"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if sfx and os.environ.get("HONEYBOT_NO_AUDIO") != "1" and shutil.which("aplay", path=p_env):
        subprocess.Popen(["aplay", "-q", "-D", "default", sfx], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    cmd = [alac, "--title", "honeybot_pinball_card", "--class", "honeybot_pinball_card", "-o", 'window.decorations="None"',
           "-o", "window.opacity=0.96", "-o", 'colors.primary.background="#070d14"', "-o", f"window.dimensions={{columns={cols}, lines={rows}}}",
           "-o", f"window.position={{x={px0}, y={py0}}}", "-o", "font.size=14.0", "-e", sys.executable, str(Path(__file__).resolve()), "--hold", f"{duration:.1f}", "--state", state_path]
    proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    wid, win_w, win_h = "", cols * 9, rows * 19
    if shutil.which("wmctrl", path=p_env):
        for _ in range(25):
            rw = subprocess.run(["wmctrl", "-lG"], env=env, capture_output=True, text=True, check=False)
            hit = next((ln.split() for ln in (rw.stdout or "").splitlines() if "honeybot_pinball_card" in ln), None)
            if hit:
                wid = hit[0]
                if len(hit) >= 6 and hit[4].isdigit() and hit[5].isdigit():
                    win_w, win_h = int(hit[4]), int(hit[5])
                break
            if proc.poll() is not None:
                break
            time.sleep(0.02)
    px, py = max(0, (scr_w - win_w) // 2), max(28, (scr_h - win_h) // 2)
    if wid and shutil.which("wmctrl", path=p_env):
        subprocess.run(["wmctrl", "-i", "-r", wid, "-b", "add,above,skip_taskbar,skip_pager"], env=env, check=False)
        subprocess.run(["wmctrl", "-i", "-r", wid, "-e", f"0,{px},{py},-1,-1"], env=env, check=False)
    if wid and shutil.which("xdotool", path=p_env):
        subprocess.run(["xdotool", "windowraise", wid], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return {"ok": True, "pid": proc.pid, "wid": wid, "pos": [px, py], "sfx": sfx, "points": st["points"]}


def main() -> int:
    ap = argparse.ArgumentParser(description="Honeybot Pinball Level-Unlock Alacritty Checklist.")
    ap.add_argument("--state", default=TURN_STATE_PATH)
    ap.add_argument("--plain", action="store_true")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--relax", action="store_true")
    ap.add_argument("--tag", default="")
    ap.add_argument("--unlock", metavar="QUEST_KEY")
    ap.add_argument("--hold", type=float, default=0.0)
    ap.add_argument("--pop", type=float, nargs="?", const=10.0)
    ap.add_argument("--pop-if-new", action="store_true")
    ap.add_argument("--sfx", default="")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.relax:
        st = relax_turn_spotlight(args.state)
        if not args.dry_run:
            subprocess.run(["pkill", "-f", "alacritty.*honeybot_pinball_card"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        print(json.dumps({"ok": True, "relaxed": True, "points": st["points"]}))
        return 0
    clean_tag = re.sub(r"[^A-Z0-9]", "", (args.tag or "").upper())[:6]
    st = init_or_load_turn(args.state, player_tag=clean_tag or "YOU", reset=args.reset)
    if clean_tag and st.get("player_tag") != clean_tag:
        st["player_tag"], st["updated_at"] = clean_tag, round(time.time(), 3)
        save_turn_state(st, state_path=args.state)
    newly, sfx = bool(args.reset), (args.sfx or "quest_1_show_up")
    if args.unlock:
        newly, st = unlock_quest(args.unlock, player_tag=clean_tag, state_path=args.state)
        sfx = args.sfx or QUEST_SFX.get(args.unlock, "quest_1_show_up")
    if args.pop is not None:
        if args.pop_if_new and not newly:
            print(json.dumps({"ok": True, "popped": False, "points": st["points"]}))
            return 0
        print(json.dumps(pop_alacritty_card(args.state, duration=args.pop, sfx_slot=sfx, dry_run=args.dry_run)))
        return 0
    if args.plain:
        print(render_pinball_card_plain(st))
        return 0
    from rich.align import Align
    from rich.console import Console
    con = Console()
    con.clear()
    con.print(Align.center(render_pinball_card_rich(st), vertical="middle"))
    if args.hold > 0:
        time.sleep(args.hold)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
