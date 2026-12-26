#!/usr/bin/env python3
"""Alacritty block-letter Pinball Level-Unlock Checklist overlay & turn-state ledger."""

import argparse
import array
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

TURN_STATE_PATH = "/tmp/honeybot_pinball_turn.json"
WEEBO_ACTIVE_PATH = "/tmp/honeybot_weebo_active"
OPTICS_SLOT_PATH = "/tmp/honeybot_optics_slot.json"
DEFAULT_SPOTLIGHT_BURST_SEC = 28.0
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
SPARK_CHARS = "·▁▂▃▄▅▆▇█"
FREESOUND_INGEST_SPECS = (
    ("quest_1_show_up.wav", "33308__", 3.20, -17.5, "1. SHOW UP: ascending sawtooth sweep"),
    ("quest_2_ai_bumper.wav", "171052__", 2.10, -16.5, "2. AI BUMPER: Cyclone double grind-bell"),
    ("quest_3_brain_zip.wav", "72571__", 3.10, -17.0, "3. BRAIN.ZIP: Aztec steady point-rack bell"),
    ("quest_4_pop_max.wav", "172265__", 2.75, -16.5, "4. POP MAX: Nip-It low clunks & bells"),
    ("quest_5_tip_coin.wav", "840401__", 8.90, -16.0, "5. TIP COIN: two bells -> jackpot cascade"),
    ("pinball_bumper.wav", "171054__", 1.75, -17.5, "HUD ambient: Bordertown fast bumper chunk"),
    ("pinball_reel.wav", "171053__", 1.00, -17.5, "HUD ambient: Bordertown 1s score-reel zip"),
)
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


def init_or_load_turn(state_path: str = TURN_STATE_PATH, player_tag: str = "YOU", reset: bool = False, spotlight_sec: float = 0.0) -> dict:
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
    spot_until = round(now + float(spotlight_sec), 3) if float(spotlight_sec or 0.0) > 0 else 0.0
    st = {"turn_id": f"turn-{int(now)}", "player_tag": (player_tag or "YOU")[:6].upper(), "started_at": now, "updated_at": now,
          "unlocked": unl, "points": compute_quest_points(unl), "actor_hashes": [], "spotlight_until": spot_until, "relaxed": False, "last_quest": "ball_in_play"}
    return save_turn_state(st, state_path=state_path)


def unlock_quest(quest_key: str, actor_hash: str = "", player_tag: str = "", spotlight_sec: float | None = None, state_path: str = TURN_STATE_PATH) -> tuple[bool, dict]:
    st = init_or_load_turn(state_path=state_path, player_tag=player_tag or "YOU")
    now, valid = round(time.time(), 3), {k for k, _, _, _ in QUEST_DEFS}
    newly = bool(quest_key in valid and quest_key not in st["unlocked"])
    if newly:
        st["unlocked"][quest_key], st["last_quest"] = now, quest_key
    if actor_hash and actor_hash not in st.get("actor_hashes", []):
        st["actor_hashes"] = ([*st.get("actor_hashes", []), str(actor_hash)])[-8:]
    if player_tag:
        st["player_tag"] = player_tag[:6].upper()
    eff_spot = (DEFAULT_SPOTLIGHT_BURST_SEC if (actor_hash or quest_key in ("ai_bumper", "loot_or_binge", "drop_coin")) else 0.0) if spotlight_sec is None else float(spotlight_sec)
    st["points"], st["updated_at"], st["relaxed"] = compute_quest_points(st["unlocked"]), now, False
    if eff_spot > 0:
        st["spotlight_until"] = max(float(st.get("spotlight_until") or 0.0), round(now + eff_spot, 3))
    return newly, save_turn_state(st, state_path=state_path)


def relax_turn_spotlight(state_path: str = TURN_STATE_PATH, reset: bool = False) -> dict:
    st = init_or_load_turn(state_path=state_path, reset=reset, spotlight_sec=0.0)
    st["spotlight_until"], st["relaxed"], st["updated_at"] = 0.0, True, round(time.time(), 3)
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
    ref_l, p_l = (referrer_str or "").strip().lower(), p.lower()
    is_yt_prov = ("src=youtube" in p_l) or ("youtube.com" in ref_l) or ("youtu.be" in ref_l)
    has_tag = bool(re.search(r"(?:^|[?&])tag=[a-z0-9]{2,6}(?:$|[&#])", p_l))
    if not is_bot and (is_yt_prov or has_tag):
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


def decode_audio_pcm(src_path: Path, rate: int = 22050, channels: int = 2):
    res = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src_path), "-vn", "-ac", str(channels), "-ar", str(rate), "-f", "s16le", "-"], capture_output=True, check=False)
    buf = res.stdout[: len(res.stdout) - (len(res.stdout) % (2 * channels))] if res.returncode == 0 else b""
    arr = array.array("h")
    arr.frombytes(buf)
    if sys.byteorder != "little":
        arr.byteswap()
    return arr


def audio_sparkline_metrics(arr, rate: int = 22050, channels: int = 2, bins: int = 32) -> dict:
    nf = len(arr) // max(1, channels)
    if nf <= 0:
        return {"dur": 0.0, "peak_db": -96.0, "rms_db": -96.0, "onset_ms": 0, "spark": "·" * bins}
    win, thr, onset_ms = max(1, int(rate * 0.01) * channels), int(32768 * (10.0 ** (-38.0 / 20.0))), 0
    for off in range(0, len(arr), win):
        if max((abs(x) for x in arr[off : off + win : channels]), default=0) >= thr:
            onset_ms = round((off // channels) * 1000.0 / rate)
            break
    samp = arr[:: max(1, len(arr) // 24000)]
    pk = max((abs(x) for x in samp), default=1) / 32768.0
    act = [float(x) * float(x) for x in samp if abs(x) >= thr // 2] or [1.0]
    rms = math.sqrt(sum(act) / len(act)) / 32768.0
    spark = []
    for b_i in range(bins):
        s0, s1 = (b_i * len(arr)) // bins, ((b_i + 1) * len(arr)) // bins
        sl = arr[s0 : s1 : max(1, (s1 - s0) // 512)]
        db = 20.0 * math.log10(max(1e-5, (math.sqrt(sum(float(x) * float(x) for x in sl) / len(sl)) / 32768.0) if sl else 1e-5))
        spark.append(SPARK_CHARS[max(0, min(len(SPARK_CHARS) - 1, int(((db + 48.0) / 44.0) * (len(SPARK_CHARS) - 1))))])
    return {"dur": round(nf / float(rate), 2), "peak_db": round(20.0 * math.log10(max(1e-5, pk)), 1), "rms_db": round(20.0 * math.log10(max(1e-5, rms)), 1), "onset_ms": onset_ms, "spark": "".join(spark)}


def ingest_freesound_downloads(downloads_dir: Path, out_dir: Path | None = None) -> list[dict]:
    dl, dst = Path(downloads_dir).expanduser(), Path(out_dir or (Path.home() / ".local" / "share" / "pipulate" / "sounds")).expanduser()
    dst.mkdir(parents=True, exist_ok=True)
    rate, ch, thr, win, pad_f, results = 22050, 2, int(32768 * (10.0 ** (-42.0 / 20.0))), int(22050 * 0.01) * 2, int(22050 * 0.015) * 2, []
    for out_name, prefix, max_dur, target_rms_db, role in FREESOUND_INGEST_SPECS:
        src = next((p for p in sorted(dl.iterdir()) if p.is_file() and p.name.startswith(prefix)), None) if dl.is_dir() else None
        arr = decode_audio_pcm(src, rate=rate, channels=ch) if src else []
        if not arr:
            continue
        i0, i1 = 0, len(arr)
        while i0 + win < i1 and max(abs(x) for x in arr[i0 : i0 + win : ch]) < thr:
            i0 += win
        while i1 - win > i0 and max(abs(x) for x in arr[i1 - win : i1 : ch]) < thr:
            i1 -= win
        i0, i1, cap = max(0, i0 - pad_f), min(len(arr), i1 + pad_f * 2), int(max_dur * rate) * ch
        truncated = (i1 - i0) > cap
        trimmed = arr[i0 : i0 + cap] if truncated else arr[i0:i1]
        gain = max(0.15, min(5.0, 10.0 ** ((target_rms_db - audio_sparkline_metrics(trimmed, rate=rate, channels=ch)["rms_db"]) / 20.0)))
        lim, knee, lut = 0.84, 0.62, [0] * 65536
        for raw_i in range(-32768, 32768):
            v, av = (raw_i / 32768.0) * gain, abs((raw_i / 32768.0) * gain)
            yv = av if av <= knee else (knee + (lim - knee) * math.tanh((av - knee) / (lim - knee)))
            lut[raw_i + 32768] = max(-32767, min(32767, int(math.copysign(yv, v) * 32767.0)))
        out_arr = array.array("h", (lut[x + 32768] for x in trimmed))
        if truncated and len(out_arr) >= ch * 64:
            fade_f = min(len(out_arr) // (ch * 4), int(0.24 * rate))
            base_idx = len(out_arr) - (fade_f * ch)
            for f_i in range(fade_f):
                mul, idx = (fade_f - f_i) / float(fade_f), base_idx + f_i * ch
                out_arr[idx], out_arr[idx + 1] = int(out_arr[idx] * mul), int(out_arr[idx + 1] * mul)
        if sys.byteorder != "little":
            out_arr.byteswap()
        out_p, tmp_p = dst / out_name, (dst / out_name).with_suffix(".tmp.wav")
        with wave.open(str(tmp_p), "wb") as wf:
            wf.setnchannels(ch)
            wf.setsampwidth(2)
            wf.setframerate(rate)
            wf.writeframes(out_arr.tobytes())
        os.replace(tmp_p, out_p)
        if sys.byteorder != "little":
            out_arr.byteswap()
        results.append({"slot": out_name, "source": src.name, "role": role, **audio_sparkline_metrics(out_arr, rate=rate, channels=ch)})
    return results


def summarize_sound_bank(sounds_dir: Path | None = None) -> list[str]:
    d = Path(sounds_dir or (Path.home() / ".local" / "share" / "pipulate" / "sounds")).expanduser()
    return [f"{n:<22} {m['dur']:>4.2f}s pk={m['peak_db']:>5.1f}dB rms={m['rms_db']:>5.1f}dB on={m['onset_ms']:>3d}ms |{m['spark']}| {r}"
            for n, _, _, _, r in FREESOUND_INGEST_SPECS if (d / n).is_file() for m in (audio_sparkline_metrics(decode_audio_pcm(d / n)),)]


def summarize_raw_audio_dir(raw_dir: Path) -> list[str]:
    d, exts = Path(raw_dir).expanduser(), {".wav", ".m4a", ".mp3", ".ogg", ".flac", ".aiff", ".aif"}
    files = sorted((p for p in d.iterdir() if p.is_file() and p.suffix.lower() in exts), key=lambda x: x.name) if d.is_dir() else []
    return [f"{p.name[:38]:<38} {m['dur']:>4.2f}s pk={m['peak_db']:>5.1f}dB rms={m['rms_db']:>5.1f}dB on={m['onset_ms']:>3d}ms |{m['spark']}|"
            for p in files for m in (audio_sparkline_metrics(decode_audio_pcm(p)),)]


def _active_stage_blocker(env: dict | None = None) -> str:
    run_env = dict(os.environ if env is None else env)
    if os.path.exists(WEEBO_ACTIVE_PATH):
        wp = Path(WEEBO_ACTIVE_PATH).read_text(encoding="utf-8", errors="ignore").strip()
        if (wp.isdigit() and Path(f"/proc/{wp}").exists()) or (not wp.isdigit() and (time.time() - os.stat(WEEBO_ACTIVE_PATH).st_mtime) < 20.0):
            return "weebo_active"
    if os.path.exists(OPTICS_SLOT_PATH) and (time.time() - os.stat(OPTICS_SLOT_PATH).st_mtime) < 180.0:
        try:
            sl_st = str((json.loads(Path(OPTICS_SLOT_PATH).read_text(encoding="utf-8")) or {}).get("state") or "").lower()
            if sl_st not in ("", "done", "idle", "error"):
                return "optics_or_vim_slot"
        except Exception:
            pass
    if subprocess.run(["pgrep", "-f", "[h]oneybot_ull_greet"], env=run_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0:
        return "ull_greet_active"
    return ""


def pop_alacritty_card(state_path: str = TURN_STATE_PATH, duration: float = 10.0, sfx_slot: str = "flipper", cols: int = 104, rows: int = 30, wait_clear: float = 16.0, dry_run: bool = False) -> dict:
    st = init_or_load_turn(state_path=state_path)
    env, scr_w, scr_h = dict(os.environ), 1280, 720
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import stream as _st
        env = _st._hydrate_honeybot_x11_env()
        scr_w, scr_h, _, _ = _st._get_honeybot_screen_dimensions(env)
    except Exception:
        env.setdefault("DISPLAY", ":10.0")
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    p_env = env.get("PATH")
    px0, py0, sfx = max(24, (scr_w - cols * 10) // 2), max(16, (scr_h - rows * 20) // 2), resolve_card_sfx(sfx_slot)
    if dry_run:
        return {"ok": True, "dry_run": True, "cols": cols, "rows": rows, "pos": [px0, py0], "sfx": sfx, "points": st["points"], "wait_clear": wait_clear}
    t_w0, deadline, had_blk = time.monotonic(), time.monotonic() + max(0.0, float(wait_clear)), False
    while True:
        blk = _active_stage_blocker(env)
        if not blk:
            break
        if blk == "optics_or_vim_slot" or time.monotonic() >= deadline:
            return {"ok": False, "deferred": blk, "waited_sec": round(time.monotonic() - t_w0, 2)}
        had_blk = True
        time.sleep(0.25)
    if had_blk:
        time.sleep(0.45)
        st = init_or_load_turn(state_path=state_path)
        if st.get("relaxed"):
            return {"ok": False, "deferred": "turn_relaxed_during_wait", "waited_sec": round(time.monotonic() - t_w0, 2)}
    alac = shutil.which("alacritty", path=p_env)
    if not alac:
        return {"ok": False, "error": "no_alacritty"}
    subprocess.run(["pkill", "-f", "alacritty.*honeybot_pinball_card"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if sfx and os.environ.get("HONEYBOT_NO_AUDIO") != "1" and shutil.which("aplay", path=p_env):
        subprocess.Popen(["aplay", "-q", "-D", "default", sfx], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    cmd = [alac, "--title", "honeybot_pinball_card", "--class", "honeybot_pinball_card", "-o", 'window.decorations="None"',
           "-o", "window.opacity=0.96", "-o", 'colors.primary.background="#070d14"', "-o", f"window.dimensions={{columns={cols}, lines={rows}}}",
           "-o", f"window.position={{x={px0}, y={py0}}}", "-o", "font.size=11.5", "-e", sys.executable, str(Path(__file__).resolve()), "--hold", f"{duration:.1f}", "--state", state_path]
    proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    wid, win_w, win_h = "", cols * 9, rows * 19
    if shutil.which("wmctrl", path=p_env):
        for _ in range(60):
            rw = subprocess.run(["wmctrl", "-lG"], env=env, capture_output=True, text=True, check=False)
            hit = next((ln.split() for ln in (rw.stdout or "").splitlines() if "honeybot_pinball_card" in ln), None)
            if hit:
                wid = hit[0]
                if len(hit) >= 6 and hit[4].isdigit() and hit[5].isdigit():
                    win_w, win_h = int(hit[4]), int(hit[5])
                break
            if proc.poll() is not None:
                break
            time.sleep(0.03)
    px, py = max(0, (scr_w - win_w) // 2), max(12, (scr_h - win_h) // 2)
    if wid and shutil.which("wmctrl", path=p_env):
        subprocess.run(["wmctrl", "-i", "-r", wid, "-b", "add,above,skip_taskbar,skip_pager"], env=env, check=False)
        subprocess.run(["wmctrl", "-i", "-r", wid, "-e", f"0,{px},{py},-1,-1"], env=env, check=False)
    if wid and shutil.which("xdotool", path=p_env):
        subprocess.run(["xdotool", "windowraise", wid], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    above_ok = bool(wid and shutil.which("xprop", path=p_env) and "_NET_WM_STATE_ABOVE" in (subprocess.run(["xprop", "-id", wid, "_NET_WM_STATE"], env=env, capture_output=True, text=True, check=False).stdout or ""))
    fits_720p = bool((px + win_w) <= scr_w and (py + win_h) <= scr_h)
    rec = {"ok": bool(wid and proc.poll() is None), "pid": proc.pid, "wid": wid, "above": above_ok, "fits_screen": fits_720p, "pos": [px, py], "size": [win_w, win_h], "sfx": sfx, "points": st["points"], "ts": int(time.time())}
    Path("/tmp/honeybot_pinball_card_last.json").write_text(json.dumps(rec) + "\n", encoding="utf-8")
    return rec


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
    ap.add_argument("--wait-clear", type=float, default=16.0)
    ap.add_argument("--sfx", default="")
    ap.add_argument("--ingest-downloads", metavar="DIR", default="")
    ap.add_argument("--sparklines", action="store_true")
    ap.add_argument("--sparklines-raw", metavar="DIR", default="")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.ingest_downloads:
        ingest_freesound_downloads(Path(args.ingest_downloads))
        print("\n".join(summarize_sound_bank()))
        return 0
    if args.sparklines_raw:
        print("\n".join(summarize_raw_audio_dir(Path(args.sparklines_raw))))
        return 0
    if args.sparklines:
        print("\n".join(summarize_sound_bank()))
        return 0
    if args.relax:
        st = relax_turn_spotlight(args.state, reset=args.reset)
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
        print(json.dumps(pop_alacritty_card(args.state, duration=args.pop, sfx_slot=sfx, wait_clear=args.wait_clear, dry_run=args.dry_run)))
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
