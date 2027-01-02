#!/usr/bin/env python3
"""
Sonar V2.5: The Dual-Minded HUD.
Tracks both Javascript Execution (Rendering) and Semantic Reading (Source).
"""

import sys
import re
import hashlib
import random
import shutil
from datetime import datetime
from collections import Counter, deque
import os 
import time

from textual.app import App, ComposeResult
from textual.containers import Container, Vertical, Horizontal
from textual.widgets import Header, Footer, Static, Log, RichLog, Label, Markdown, DataTable
from textual import work
from rich.text import Text
from rich.console import Console

from db import (  # Import shared bot/domain/installer gates
    db,
    KNOWN_BOTS,
    INTERNAL_DOMAINS,
    _INSTALLER_UA_RE,
    _STATIC_SUBRESOURCE_RE,
    normalize_external_referrer,
    ip_to_prefix3,
    cc_to_flag,
)

# --- Configuration ---
_IP_TAG_SECRET = os.urandom(16).hex()
STRIP_MOZILLA_PREFIX = False  # Set to True to save space in bottom panels
HUD_TABLE_ROWS = 10           # Visible data rows in both bottom HUD tables (freed 1 row for #arcade_bar)
LEADERBOARD_FILE_PATH = "/tmp/honeybot_leaderboard.json"
HUD_PANEL_HEIGHT = HUD_TABLE_ROWS + 4  # +4 rows for top border, panel title, header rule, and column headers
BOT_IDENTITY_WIDTH = 21        # Emoji (2) + space (1) + 18-char bot name (trims 15 chars for Raw Signature)
TICKER_FILE_PATH = "/tmp/honeybot_ticker.txt"
WEEBO_ACTIVE_PATH = "/tmp/honeybot_weebo_active"
WEEBO_ACTIVE_TTL_SECONDS = 210.0
VIEWERS_FILE_PATH = "/tmp/honeybot_viewers.json"
VIEWERS_TTL_SECONDS = 120.0
import importlib
import forest as _forest

STAGE_STATE_PATH = "/tmp/honeybot_stage.json"
STAGE_STATE_TTL_SECONDS = 900.0
PINBALL_TURN_PATH = "/tmp/honeybot_pinball_turn.json"
PINBALL_SPOTLIGHT_SEC = 28.0
PINBALL_IDLE_RESET_SEC = 600.0
SPOTLIGHT_SAY_PATH = "/tmp/honeybot_spotlight_say.json"
SPOTLIGHT_SAY_COOLDOWN_SEC = 22.0
UNCLOAK_MAP_PATH = os.environ.get("HONEYBOT_UNCLOAK_MAP", "/home/mike/www/mikelev.in/uncloak_map.json")
UNCLOAK_POLL_SEC = 2.0
_SPOTLIGHT_RAG_VOICES = {"OPENAI": "Chat G P T", "ANTHROPIC": "Claude", "PERPLEXITY": "Perplexity"}
_SPOTLIGHT_QUEST_VOICES = {
    "ai_bumper": "Quest two, A I Bumper",
    "loot_or_binge": "Quest three, Brain dot zip",
    "chat_magic": "Quest four, Chat Control",
    "drop_coin": "Quest five, Tip Coin",
}


def build_spotlight_tts_payload(
    kind: str, quest_key: str = "", newly: bool = False, points: int = 100,
    rag_label: str = "", muted_hits: int = 0, expires_at: float = 0.0,
    ticker_card: str = "", now_ts: float = None,
) -> dict:
    """Build a breath-boundary Norma TTS + #ticker_bar Spotlight payload for stream.py."""
    ts = round(time.time() if now_ts is None else float(now_ts), 3)
    if kind == "resume":
        tail = f" after muting {int(muted_hits)} bot hits" if int(muted_hits or 0) > 0 else ""
        return {"kind": "resume", "ts": ts, "expires_at": round(ts + 14.0, 3), "ticker": ticker_card or "FULL WIRE LIVE", "say": f"Full wire live — global fishtank resumed{tail}."}
    rag_v = _SPOTLIGHT_RAG_VOICES.get(str(rag_label or "").upper(), "")
    q_v = f"{rag_v} A I Bumper" if (quest_key == "ai_bumper" and rag_v) else _SPOTLIGHT_QUEST_VOICES.get(quest_key, "")
    say_s = (
        f"Pinball Spotlight! {q_v} unlocked — {int(points)} points! Filtering to your live wire for {{rem}} seconds."
        if (newly and q_v)
        else (f"Pinball Spotlight on! {q_v} hit — filtering the fishtank to your live wire for {{rem}} seconds." if q_v else "Pinball Spotlight on! Filtering the fishtank to your live wire for {rem} seconds.")
    )
    eff_exp = float(expires_at) if float(expires_at or 0.0) > ts else (ts + PINBALL_SPOTLIGHT_SEC)
    return {"kind": "unlock" if (newly and q_v) else "engage", "ts": ts, "expires_at": round(eff_exp, 3), "ticker": ticker_card or "SPOTLIGHT ON | YOUR WIRE LIVE", "say": say_s}


try:
    import pinball_card as _pinball_card
    from pinball_card import classify_pinball_wire_event, should_display_in_spotlight
    _PINBALL_CARD_MTIME = os.stat(_pinball_card.__file__).st_mtime
except Exception:
    _pinball_card = None
    classify_pinball_wire_event = should_display_in_spotlight = None
    _PINBALL_CARD_MTIME = None


def _reload_pinball_card_if_needed() -> bool:
    """Hot-reload pinball_card.py on mtime change so scp updates apply without ytreboot."""
    global _pinball_card, classify_pinball_wire_event, should_display_in_spotlight, _PINBALL_CARD_MTIME
    if not _pinball_card or not getattr(_pinball_card, "__file__", None):
        return False
    try:
        cur_m = os.stat(_pinball_card.__file__).st_mtime
        if cur_m == _PINBALL_CARD_MTIME:
            return False
        _pinball_card = importlib.reload(_pinball_card)
        classify_pinball_wire_event = _pinball_card.classify_pinball_wire_event
        should_display_in_spotlight = _pinball_card.should_display_in_spotlight
        _PINBALL_CARD_MTIME = cur_m
        return True
    except Exception:
        return False
BASE_APP_TITLE = _forest.BASE_APP_TITLE
HUD_SUBTITLE_LEAD = _forest.HUD_SUBTITLE_LEAD
FOUNDING_COHORT_GOAL = _forest.FOUNDING_COHORT_GOAL
SUNPUG_BORDER_LEFT_WING = _forest.SUNPUG_BORDER_LEFT_WING
SUNPUG_BORDER_CORE = _forest.SUNPUG_BORDER_CORE
SUNPUG_BORDER_RIGHT_WING = _forest.SUNPUG_BORDER_RIGHT_WING
RICKROLL_TRIGGER_PATH = "/tmp/honeybot_rickroll.json"
RICKROLL_BURST_WINDOW_SEC = 30.0
RICKROLL_LONG_WINDOW_SEC = 300.0
RICKROLL_MIN_BURST_HITS = 6
RICKROLL_EVAL_DEBOUNCE_SEC = 45.0
RICKROLL_COOLDOWN_SEC = 2700.0
PINBALL_LOGS_SFX_SLOTS = {
    "flipper": ("pinball_flipper.wav",), "bumper": ("pinball_bumper.wav",), "reel": ("pinball_reel.wav",),
    "coin": ("coin.wav", "pinball_reel.wav", "ding.wav"),
    "flipper_l": ("pinball_flipper_l.wav", "pinball_flipper.wav"),
    "flipper_r": ("pinball_flipper_r.wav", "pinball_flipper.wav"),
}
PINBALL_AMBIENT_COOLDOWN_SEC, PINBALL_FLASH_HOLD_SEC, PINBALL_FLASH_DEBOUNCE_SEC = 8.0, 0.45, 2.0


def resolve_logs_pinball_sfx(slot: str, extra_dirs=()):
    """Locate an optional CC0 pinball WAV on Honeybot or local repo, with stereo->mono fallback."""
    hs, sdir = os.path.expanduser("~/.local/share/pipulate"), os.path.dirname(os.path.abspath(__file__))
    dirs = (*tuple(str(d) for d in (extra_dirs or ())), hs, os.path.join(hs, "sounds"),
            "/home/mike/www/mikelev.in/assets/sounds", os.path.expanduser("~/www/mikelev.in/assets/sounds"),
            os.path.join(sdir, "..", "assets", "sounds"), os.path.join(sdir, "..", "..", "..", "assets", "sounds"))
    for fn in PINBALL_LOGS_SFX_SLOTS.get(str(slot or "").strip().lower(), ()):
        for cand in (os.path.join(d, fn) for d in dirs):
            if os.path.isfile(cand) and os.path.getsize(cand) > 0:
                return cand
    return None


class PirateRickrollGate:
    """Schmitt-trigger burst gate + threat-weighted Variable-Ratio (1/12 -> 1/3 -> 1/1) Skinner box."""

    def __init__(self, burst_win=RICKROLL_BURST_WINDOW_SEC, long_win=RICKROLL_LONG_WINDOW_SEC,
                 min_hits=RICKROLL_MIN_BURST_HITS, debounce_sec=RICKROLL_EVAL_DEBOUNCE_SEC,
                 cooldown_sec=RICKROLL_COOLDOWN_SEC):
        self.burst_win, self.long_win, self.min_hits = float(burst_win), float(long_win), int(min_hits)
        self.debounce_sec, self.cooldown_sec = float(debounce_sec), float(cooldown_sec)
        self.events = deque()
        self.last_eval_at, self.last_eval_tier, self.last_triggered_at = None, 0, None

    @staticmethod
    def compute_probability(burst_hits: int, long_hits: int, min_hits: int = RICKROLL_MIN_BURST_HITS) -> float:
        if int(burst_hits) < int(min_hits):
            return 0.0
        intensity = max(float(burst_hits) / 60.0, float(long_hits) / 120.0)
        if intensity <= 0.10:
            return 1.0 / 12.0
        if intensity < 0.40:
            return (1.0 / 12.0) + ((intensity - 0.10) / 0.30) * ((1.0 / 3.0) - (1.0 / 12.0))
        if intensity < 1.00:
            return (1.0 / 3.0) + ((intensity - 0.40) / 0.60) * (1.0 - (1.0 / 3.0))
        return 1.0

    def observe(self, ip: str, host: str, path: str, status: int, now: float = None, rng=None):
        ts = time.time() if now is None else float(now)
        self.events.append((ts, str(ip), str(host or "mikelev.in"), str(path or "/"), int(status or 0)))
        while self.events and (ts - self.events[0][0]) > self.long_win:
            self.events.popleft()
        burst = [e for e in self.events if (ts - e[0]) <= self.burst_win]
        prob = self.compute_probability(len(burst), len(self.events), self.min_hits)
        if prob <= 0.0 or (self.last_triggered_at is not None and (ts - self.last_triggered_at) < self.cooldown_sec):
            return None
        tier = 3 if prob >= 1.0 else (2 if prob >= (1.0 / 3.0) else 1)
        if self.last_eval_at is not None and (ts - self.last_eval_at) < self.debounce_sec and tier <= self.last_eval_tier:
            return None
        self.last_eval_at, self.last_eval_tier = ts, tier
        if (rng or random).random() >= prob:
            return None
        self.last_triggered_at, self.last_eval_tier = ts, 0
        raw_ip = str(Counter(e[1] for e in burst).most_common(1)[0][0] or "").strip()
        if raw_ip.lower().startswith("::ffff:"):
            raw_ip = raw_ip[7:]
        v4_p = raw_ip.split(".")
        top_ip = f"{v4_p[0]}.{v4_p[1]}.*.*" if (len(v4_p) == 4 and all(p.isdigit() for p in v4_p)) else (f"{':'.join([g for g in raw_ip.split(':') if g][:2]) or 'ipv6'}:*:*" if ":" in raw_ip else "unknown-ip")
        top_host = Counter(e[2] for e in burst).most_common(1)[0][0]
        paths = list(dict.fromkeys(e[3].split("?", 1)[0] for e in burst))[:3]
        return {"ts": round(ts, 3), "ip": top_ip, "host": top_host, "paths": paths,
                "burst_hits": len(burst), "long_hits": len(self.events),
                "teapot_hits": sum(1 for e in burst if e[4] == 418),
                "probability": round(prob, 4), "odds": f"1-in-{max(1, round(1.0 / prob))}"}


def _local_playable_jukebox_ids() -> tuple:
    """Return O(1)-cached tuple of playable Norma-abstract Story IDs on disk, or ()."""
    try:
        sdir = str(os.path.dirname(os.path.abspath(__file__)))
        if sdir not in sys.path:
            sys.path.insert(0, sdir)
        import content_loader as _cl
        return tuple(_cl.get_jukebox_playable_ids())
    except Exception:
        return ()


def format_chat_sliver(width: int = 180, spots_left: int = None, jukebox_max: int = None, jukebox_ids: tuple = None) -> Text:
    """Render the 1-row bottom chyron: bare Story IDs + 911 Live Optics, Founding-1,000 scarcity, and LinkedIn CTA."""
    ids = tuple(int(x) for x in (jukebox_ids or ()) if str(x).isdigit() and int(x) > 0 and int(x) != 911)
    scarcity_label = f"{int(spots_left)} Spots Left" if (spots_left is not None and int(spots_left) >= 0) else "Founding-1,000"
    txt = Text(no_wrap=True, overflow="crop")
    if int(width or 180) < 136:
        txt.append(" 💬 Type #: ", style="bold #94a3b8")
        txt.append("911", style="bold #ffd700")
        if ids:
            txt.append(f" · {' · '.join(str(i) for i in ids[:2])}", style="bold #38bdf8")
        txt.append(f" │ 🎟 {scarcity_label}: ", style="bold #ffd700")
        txt.append("mikelev.in/discord", style="bold #7ee787")
        txt.append(" │ in/miklevin ", style="bold #38bdf8")
        return txt
    txt.append(" 💬 Type # in Chat: ", style="bold #94a3b8")
    txt.append("911", style="bold #ffd700")
    if ids:
        sample = " · ".join(str(i) for i in ids[:3])
        more = f" (+{len(ids) - 3})" if len(ids) > 3 else ""
        txt.append(" (Live Optics) · Story #: ", style="#cbd5e1")
        txt.append(f"{sample}{more}", style="bold #38bdf8")
    else:
        txt.append(" (Live Optics) · Story #", style="#cbd5e1")
    txt.append("  │  ", style="dim #475569")
    txt.append(f"🎟 Founding-1,000 Guild: {scarcity_label} ➔ ", style="bold #ffd700")
    txt.append("mikelev.in/discord", style="bold #7ee787")
    txt.append("  │  Connect: ", style="#94a3b8")
    txt.append("linkedin.com/in/miklevin ", style="bold #38bdf8")
    return txt


def format_sunpug_border_banner(width: int = 180) -> str:
    """Span sunpug.io across left wing, center, and right wing so no centered overlay can eclipse all three."""
    core = SUNPUG_BORDER_CORE
    left_wing = SUNPUG_BORDER_LEFT_WING
    right_wing = SUNPUG_BORDER_RIGHT_WING
    target_w = max(len(core), int(width or 180) - 6)
    rem = target_w - len(left_wing) - len(core) - len(right_wing)
    if rem < 4:
        return f"{left_wing}·{core}·{right_wing}"
    half = rem // 2
    return f"{left_wing}{'─' * half}{core}{'─' * (rem - half)}{right_wing}"


SUNPUG_BORDER_BANNER = format_sunpug_border_banner(180)
JS_PANEL_TITLE = _forest.JS_PANEL_TITLE
MD_PANEL_TITLE = _forest.MD_PANEL_TITLE
JS_BUMP_TITLE = _forest.JS_BUMP_TITLE
MD_BUMP_TITLE = _forest.MD_BUMP_TITLE
HUD_RELAX_SECONDS = 30.0      # 30s pause with both HUDs parked at top (0% scroll CPU) between left+right sweeps
HUD_BUMP_HOLD_SECONDS = 2.5   # Equal 2.5s monotonic hold at bottom of both Left and Right HUDs before snapping to top
CARD_HOLD_TICKS = 56  # 56 * 0.08s = ~4.5s still hold per card (0% CPU during hold)
FIRE_TICKS = 12       # 12 * 0.08s = ~0.96s pre-baked PSX DOOM fire sequence
STAGE_PALETTE_THEME = os.environ.get("HONEYBOT_STAGE_PALETTE", "ninja_steel").strip().lower()
CARD_STYLES = (
    ("bold #ffd700", "bold #00ffff", "bold #ffae42")
    if STAGE_PALETTE_THEME == "classic"
    else ("bold #e2e8f0", "bold #38bdf8", "bold #d4af37")
)
DOOM_FIRE_PALETTE = (
    (" ", ""),               # 0: Cooled sky (background #140826)
    ("░", "#570707"),        # 1: Charcoal ash (25% block)
    ("░", "#8f1707"),        # 2: Dying ember (25% block)
    ("▒", "#b71707"),        # 3: Deep DOOM red flame (50% block)
    ("▒", "#df5707"),        # 4: Bright flame orange (50% block)
    ("▓", "#df8707"),        # 5: Molten gold/amber (75% block)
    ("▓", "#ffff00"),        # 6: Yellow-hot core (75% block)
    ("█", "bold #ffffff"),   # 7: White-hot ignition (100% block)
)
TICKER_TOP_PRIORITY = os.environ.get("HONEYBOT_TICKER_PRIORITY", _forest.TICKER_TOP_PRIORITY).strip().upper()
DEFAULT_TICKER_MESSAGE = _forest.DEFAULT_TICKER_MESSAGE
_STAGE_ARTICLE_ID_RE = re.compile(r"^#(\d+)(?:\s*\[([^\]]+)\])?")
_STAGE_FNAME_RE = re.compile(r"(\d{4}-\d{2}-\d{2}-[A-Za-z0-9._-]+\.(?:md|markdown))")


def resolve_active_story_ticker_meta(stage_payload: dict = None) -> tuple:
    """Resolve O(1) (jb_idx, ticker_tag) from /tmp/honeybot_stage.json or newest Norma abstract."""
    jb_idx, tag = 0, ""
    art_str = str((stage_payload or {}).get("article") or "").strip()
    if art_str:
        m_id = _STAGE_ARTICLE_ID_RE.match(art_str)
        if m_id:
            jb_idx = int(m_id.group(1))
            tag = (m_id.group(2) or "").strip().upper()
    try:
        sdir = str(os.path.dirname(os.path.abspath(__file__)))
        if sdir not in sys.path:
            sys.path.insert(0, sdir)
        import content_loader as _cl
        cat = _cl.get_jukebox_catalog()
        meta_map = cat.get("meta_map") or {}
        if jb_idx == 0 and art_str:
            m_fn = _STAGE_FNAME_RE.search(art_str)
            if m_fn:
                jb_idx = int((cat.get("index_map") or {}).get(m_fn.group(1)) or 0)
        if jb_idx == 0 and cat.get("playable_ids"):
            jb_idx = int(cat["playable_ids"][0])
        if jb_idx > 0 and not tag:
            tag = str((meta_map.get(jb_idx) or {}).get("ticker_tag") or "").strip().upper()
    except Exception:
        pass
    clean_tag = re.sub(r"[^A-Z0-9 ./+&:#!?'-]+", " ", tag)
    clean_tag = " ".join(clean_tag.split())[:18].rstrip()
    return jb_idx, clean_tag


def resolve_arcade_leader_card(lb_payload: dict = None, today_s: str = "") -> str:
    """Return 5-row LED '#1 TAG PTS' crown card when today's arcade leader has points, else ''."""
    day = today_s or datetime.now().strftime("%Y-%m-%d")
    ldr = ((lb_payload or {}).get("leader") or ((lb_payload or {}).get("daily_top") or [None])[0]) if (isinstance(lb_payload, dict) and lb_payload.get("day") == day) else None
    if not isinstance(ldr, dict) or int(ldr.get("pts") or 0) <= 0:
        return ""
    tag = re.sub(r"[^A-Z0-9]", "", str(ldr.get("tag") or "PLY").upper())[:3] or "PLY"
    return f"#1 {tag} {int(ldr['pts'])} PTS"

def format_arcade_bar(lb_payload: dict = None, width: int = 180, today_s: str = "", sticky_note: str = "", sticky_live: bool = False) -> Text:
    """Render the 1-row scoreboard strip beneath #ticker_bar (or live/sticky Pinball Spotlight cue)."""
    if sticky_note:
        parts = ([(" 🎯 SPOTLIGHT LIVE ", "bold black on #ffd700"), (f" {sticky_note} ", "bold #ffd700")] if sticky_live
                 else [(" 📌 PINBALL ", "bold black on #38bdf8"), (f" {sticky_note} ", "bold #e2e8f0")])
        if int(width or 180) >= 128:
            parts.extend([("│ ", "dim #475569"), ("🕹️ Play: " if sticky_live else "🕹️ Next Ball: ", "bold #ffd700"), ("MikeLev.in/brain.zip · Chat: PINBALL · MAX · 911 ", "bold #7ee787")])
        txt = Text.assemble(*parts)
        txt.no_wrap, txt.overflow = True, "crop"
        return txt
    day = today_s or datetime.now().strftime("%Y-%m-%d")
    d_top = [r for r in ((lb_payload or {}).get("daily_top") or []) if isinstance(r, dict) and int(r.get("pts") or 0) > 0] if (isinstance(lb_payload, dict) and lb_payload.get("day") == day) else []
    mult = max(1, int((lb_payload or {}).get("sawtooth_mult") or 1)) if isinstance(lb_payload, dict) else 1
    parts = [(" 🕹️ ARCADE TOP SCORES ", "bold #ffd700")]
    for i, row in enumerate(d_top[:3]):
        tag = re.sub(r"[^A-Z0-9]", "", str(row.get("tag") or "PLY").upper())[:3] or "PLY"
        parts.extend([("│ " if i == 0 else " · ", "dim #475569"), (f"{'👑 #1' if i == 0 else f'#{i + 1}'} {tag} ", "bold #ffd700" if i == 0 else ("bold #38bdf8" if i == 1 else "bold #cbd5e1")), (f"{int(row.get('pts') or 0):,}", "bold #7ee787" if i == 0 else "#e2e8f0")])
    if not d_top:
        parts.extend([("│ ", "dim #475569"), ("CABINET OPEN — Claim #1!", "bold #38bdf8")])
    if int(width or 180) >= 120:
        parts.extend([(" │ ", "dim #475569"), (f"🪚 SAW x{mult}", "bold #ffae42" if mult > 1 else "#94a3b8"), (" │ Chat: ", "#94a3b8"), ("PINBALL · Story # · 911 · 418 · TAG ABC ", "bold #7ee787")])
    txt = Text.assemble(*parts)
    txt.no_wrap, txt.overflow = True, "crop"
    return txt

def build_jukebox_ticker_message(jb_idx: int = 0, ticker_tag: str = "", top_priority: str = None, leader_card: str = "") -> str:
    """Build the 5-row LED Story-Control billboard sequence."""
    url_card = f"MIKELEV.IN/{int(jb_idx)}" if int(jb_idx or 0) > 0 else "MIKELEV.IN/LATEST"
    clean_tag = " ".join(re.sub(r"[^A-Z0-9 ./+&:#!?'-]+", " ", str(ticker_tag or "").upper()).split())[:18].rstrip()
    prio = TICKER_TOP_PRIORITY if top_priority is None else str(top_priority).strip().upper()
    cards = ["CURRENTLY PLAYING", url_card, *([clean_tag] if clean_tag else []), *([leader_card.strip().upper()] if leader_card else []), "TAKE CONTROL!"]
    if prio:
        cards.append(prio)
    return " | ".join(cards)
STAGE_BOX_WIDTH = 14
STAGE_LEFT_CURTAIN_LINES = _forest.STAGE_LEFT_CURTAIN_LINES
STAGE_RIGHT_CURTAIN_LINES = _forest.STAGE_RIGHT_CURTAIN_LINES


def render_stage_curtain(side: str, width: int = STAGE_BOX_WIDTH) -> Text:
    """Render the 5-row x 14-col theatrical curtain label for #left_stage or #right_stage."""
    is_left = (side or "").strip().lower() != "right"
    lines = STAGE_LEFT_CURTAIN_LINES if is_left else STAGE_RIGHT_CURTAIN_LINES
    if STAGE_PALETTE_THEME == "classic":
        primary_style = "bold #ffd700 on #0d061a" if is_left else "bold #00ffff on #0d061a"
        mid_style = "italic #ffae42 on #0d061a" if is_left else "bold #ff79c6 on #0d061a"
    else:
        primary_style = "bold #e2e8f0 on #070d12" if is_left else "bold #38bdf8 on #070d12"
        mid_style = "italic #d4af37 on #070d12" if is_left else "italic #94a3b8 on #070d12"
    txt = Text()
    for idx, raw_line in enumerate(lines):
        if idx > 0:
            txt.append("\n")
        padded = raw_line.center(width)[:width]
        row_style = mid_style if idx == 2 else primary_style
        txt.append(padded, style=row_style)
    return txt

# 5-Row Full-Block (█) LED Matrix Font (6-col round bowls + 7-col M/W wide basis strokes)
LED_FONT_3X3 = {
    "A": (" ████ ", "█    █", "██████", "█    █", "█    █"),
    "B": ("█████ ", "█    █", "█████ ", "█    █", "█████ "),
    "C": (" █████", "█     ", "█     ", "█     ", " █████"),
    "D": ("█████ ", "█    █", "█    █", "█    █", "█████ "),
    "E": ("██████", "█     ", "█████ ", "█     ", "██████"),
    "F": ("██████", "█     ", "█████ ", "█     ", "█     "),
    "G": (" █████", "█     ", "█  ███", "█    █", " ████ "),
    "H": ("█    █", "█    █", "██████", "█    █", "█    █"),
    "I": ("███", " █ ", " █ ", " █ ", "███"),
    "J": (" █████", "     █", "     █", "█    █", " ████ "),
    "K": ("█    █", "█  ██ ", "███   ", "█  ██ ", "█    █"),
    "L": ("█     ", "█     ", "█     ", "█     ", "██████"),
    "M": ("█     █", "██   ██", "█ █ █ █", "█  █  █", "█     █"),
    "N": ("█    █", "██   █", "█ █  █", "█  █ █", "█   ██"),
    "O": (" ████ ", "█    █", "█    █", "█    █", " ████ "),
    "P": ("█████ ", "█    █", "█████ ", "█     ", "█     "),
    "Q": (" ████ ", "█    █", "█    █", "█  █ █", " █████"),
    "R": ("█████ ", "█    █", "█████ ", "█   █ ", "█    █"),
    "S": (" █████", "█     ", " ████ ", "     █", "█████ "),
    "T": ("█████", "  █  ", "  █  ", "  █  ", "  █  "),
    "U": ("█    █", "█    █", "█    █", "█    █", " ████ "),
    "V": ("█   █", "█   █", "█   █", " █ █ ", "  █  "),
    "W": ("█     █", "█  █  █", "█ █ █ █", "██   ██", "█     █"),
    "X": ("█   █", " █ █ ", "  █  ", " █ █ ", "█   █"),
    "Y": ("█   █", " █ █ ", "  █  ", "  █  ", "  █  "),
    "Z": ("██████", "    █ ", "  ██  ", " █    ", "██████"),
    "0": (" ████ ", "█    █", "█    █", "█    █", " ████ "),
    "1": (" █ ", "██ ", " █ ", " █ ", "███"),
    "2": ("█████ ", "     █", " ████ ", "█     ", "██████"),
    "3": ("█████ ", "     █", " ████ ", "     █", "█████ "),
    "4": ("█    █", "█    █", "██████", "     █", "     █"),
    "5": ("██████", "█     ", "█████ ", "     █", "█████ "),
    "6": (" █████", "█     ", "█████ ", "█    █", " ████ "),
    "7": ("██████", "     █", "   ██ ", "  █   ", "  █   "),
    "8": (" ████ ", "█    █", " ████ ", "█    █", " ████ "),
    "9": (" ████ ", "█    █", " █████", "     █", "█████ "),
    " ": ("   ", "   ", "   ", "   ", "   "),
    "!": ("█", "█", "█", " ", "█"),
    "?": (" ████ ", "█    █", "   ██ ", "      ", "  █   "),
    ".": ("  ", "  ", "  ", "██", "██"),
    ",": ("   ", "   ", " ██", " ██", "██ "),
    "-": ("    ", "    ", "████", "    ", "    "),
    "+": ("     ", "  █  ", "█████", "  █  ", "     "),
    ":": (" ", "█", " ", "█", " "),
    "/": ("    █", "   █ ", "  █  ", " █   ", "█    "),
    "*": ("     ", " █ █ ", "  █  ", " █ █ ", "     "),
    "'": (" ██", " ██", "██ ", "   ", "   "),
    '"': ("█ █", "█ █", "   ", "   ", "   "),
    "$": (" █████", "█  █  ", " ████ ", "  █  █", "█████ "),
    "%": ("██   █", "    █ ", "  ██  ", " █    ", "█   ██"),
    "&": (" ███  ", "█   █ ", " ███  ", "█   █ ", " ███ █"),
    "(": ("  █", " █ ", " █ ", " █ ", "  █"),
    ")": ("█  ", " █ ", " █ ", " █ ", "█  "),
    "@": (" █████ ", "█     █", "█ ███ █", "█ █ ███", " ████  "),
    "#": (" █  █ ", "██████", " █  █ ", "██████", " █  █ "),
    "=": ("    ", "████", "    ", "████", "    "),
    "<": ("   █", "  █ ", " █  ", "  █ ", "   █"),
    ">": ("█   ", " █  ", "  █ ", " █  ", "█   "),
}


def render_led_3x3(text: str):
    """Render an uppercase string into five equal-length rows of 5-row full-block (█) glyphs."""
    clean = (text or "").upper()
    rows = [[], [], [], [], []]
    fallback = ("   ", "   ", "   ", "   ", "   ")
    for ch in clean:
        glyph = LED_FONT_3X3.get(ch, fallback)
        for i in range(5):
            rows[i].append(glyph[i] + " ")
    return tuple("".join(r) for r in rows)


def _led_rendered_width(text: str) -> int:
    """Return the exact rendered column width of text in the 5-row LED font."""
    if not text:
        return 0
    return max(0, len(render_led_3x3(text)[0]) - 1)


def _split_into_fitting_cards(raw_text: str, max_width_cols: int):
    """Split '|' delimited text into uppercase cards whose rendered LED width fits within max_width_cols."""
    avail_cols = max(48, int(max_width_cols))
    segments = [seg.strip() for seg in re.split(r"\|", raw_text or "") if seg.strip()]
    if len(segments) == 1 and " * " in segments[0] and _led_rendered_width(segments[0]) > avail_cols:
        segments = [seg.strip() for seg in segments[0].split(" * ") if seg.strip()]
    cards = []
    for seg in segments:
        words = seg.upper().split()
        cur = ""
        for w in words:
            if not cur:
                cur = w
            elif _led_rendered_width(f"{cur} {w}") <= avail_cols:
                cur = f"{cur} {w}"
            else:
                cards.append(cur)
                cur = w
        if cur:
            cards.append(cur)
    return cards or ["VISIT SUNPUG.IO"]


def _center_led_rows(card_str: str, width: int):
    """Render card_str in 5-row LED blocks and center-pad each row to exact terminal width."""
    raw_rows = [r[:-1] if r.endswith(" ") else r for r in render_led_3x3(card_str)]
    glyph_w = len(raw_rows[0]) if raw_rows else 0
    if glyph_w >= width:
        return tuple(r[:width] for r in raw_rows)
    left_pad = " " * ((width - glyph_w) // 2)
    right_pad = " " * (width - glyph_w - len(left_pad))
    return tuple(left_pad + r + right_pad for r in raw_rows)


def _classify_card_fire(card_text: str) -> str:
    """Return 'dramatic', 'subtle', or 'none' for a 5-row LED billboard card."""
    up = (card_text or "").upper()
    if up.startswith("#1 ") or any(k in up for k in ("BURN", "FIRE", "ASH", "HIGH SCORE", "SPOTLIGHT", "UNLOCKED")):
        return "dramatic"
    if any(k in up for k in ("TAKE CONTROL", "SUMMON", "CHAT SUMMONS", "FULL WIRE", "MIKE")):
        if "MIKELEV" not in up:
            return "subtle"
    return "none"


def _cells_to_rich_text(grid_rows, fallback_style: str) -> Text:
    """Pack a 5-row grid of (char, style) pairs into a run-length-grouped Rich.Text."""
    txt = Text()
    for r_idx, row in enumerate(grid_rows):
        if r_idx > 0:
            txt.append("\n")
        if not row:
            continue
        cur_chars = [row[0][0]]
        cur_style = row[0][1]
        for ch, st in row[1:]:
            if st == cur_style:
                cur_chars.append(ch)
            else:
                txt.append("".join(cur_chars), style=cur_style or fallback_style)
                cur_chars = [ch]
                cur_style = st
        txt.append("".join(cur_chars), style=cur_style or fallback_style)
    return txt


# 14x10 pixel-art grids (packed 2 vertical pixels per terminal row via Unicode half-blocks ▀/▄/█)
MIKE_E_PIXELS = (
    "......GL......",
    ".....BGLB.....",
    "....BBLLBB....",
    "...GGGGGGGG...",
    "..EESSSSSSEE..",
    "..ESWKSSKWSE..",
    "..E.CSSSSC.E..",
    "....SSMMSS....",
    "...RRRRRRRR...",
    "..RRRRGGRRRR..",
)
MIKE_E_PALETTES = {
    "ninja_steel": {
        "B": "#334155",  # Anodized blued-steel hat shadow
        "L": "#94a3b8",  # Brushed stainless hat bevel highlight
        "G": "#d4af37",  # Brushed watchmaker-brass star, brim & clasp
        "E": "#1e293b",  # Dark gunmetal silhouette & apprentice ears
        "S": "#cbd5e1",  # Machined 316L brushed stainless face
        "C": "#94a3b8",  # Milled pewter cheek contour
        "W": "#f8fafc",  # Crisp ice-platinum specular eye glint
        "K": "#020617",  # Deep obsidian pupil
        "M": "#475569",  # Etched gunmetal smile seam
        "R": "#1e3a5f",  # Stealth midnight Prussian-steel cloak
    },
    "classic": {
        "B": "#1e40af",  # Sorcerer's Apprentice royal blue hat
        "L": "#3b82f6",  # Wizard hat highlight blue
        "G": "#ffd700",  # Star / hatband / clasp gold
        "E": "#3b2314",  # Round apprentice ears / hair
        "S": "#ffcc99",  # Warm skin
        "C": "#f59e7a",  # Rosy cheek
        "W": "#ffffff",  # Eye sparkle
        "K": "#111827",  # Pupil
        "M": "#991b1b",  # Warm smile
        "R": "#dc2626",  # Apprentice crimson robe
    },
}
MIKE_E_PALETTE = MIKE_E_PALETTES.get(STAGE_PALETTE_THEME, MIKE_E_PALETTES["ninja_steel"])

SHIPMUNK_PIXELS = (
    "..DD......DD..",
    ".DPFD.DD.DFPD.",
    "..FFDAAAADFF..",
    "..FFKWAAWKFF..",
    ".FFFTTNNTTFFF.",
    ".FFFFTTTTFFFF.",
    "..FFFTWWTFFF..",
    "...FFFFFFFF...",
    "..CCCGGGGCCC..",
    "...FFTTTTFF...",
)
SHIPMUNK_PALETTES = {
    "ninja_steel": {
        "D": "#1e293b",  # Carbon-gunmetal ear rim & head stripe
        "F": "#64748b",  # Smoked titanium-steel chassis
        "A": "#94a3b8",  # Brushed stainless brow highlight
        "P": "#38bdf8",  # Ice-cyan acoustic inner-ear sensor
        "T": "#cbd5e1",  # Satin 316L stainless muzzle & chest
        "W": "#ffffff",  # White-hot platinum buck teeth & eye glint
        "K": "#020617",  # Deep obsidian pupil
        "N": "#0ea5e9",  # Anodized cobalt-cyan nose stud
        "C": "#00d8ff",  # Precision RFC 9110 laser-cyan collar
        "G": "#d4af37",  # Brushed watchmaker-brass collar rivets
    },
    "classic": {
        "D": "#5c2d0c",  # Dark walnut ear rim & head stripe
        "F": "#d97706",  # Russet chipmunk fur
        "A": "#f59e0b",  # Amber highlight fur
        "P": "#f472b6",  # Inner ear pink
        "T": "#fde68a",  # Cream muzzle & belly
        "W": "#ffffff",  # Eye shine & signature buck teeth
        "K": "#090d16",  # Pupil
        "N": "#ef4444",  # Chipmunk nose
        "C": "#00ffff",  # Ship of Theseus cyber collar cyan
        "G": "#ffd700",  # Collar rivet gold
    },
}
SHIPMUNK_PALETTE = SHIPMUNK_PALETTES.get(STAGE_PALETTE_THEME, SHIPMUNK_PALETTES["ninja_steel"])


def _scale_hex_color(hex_str: str, factor: float) -> str:
    """Scale an #rrggbb hex string by factor (1.0 = active full-bright, 0.38 = inactive dimmed)."""
    h = (hex_str or "#000000").lstrip("#")
    if len(h) != 6:
        return "#0d061a"
    r = max(0, min(255, int(int(h[0:2], 16) * factor)))
    g = max(0, min(255, int(int(h[2:4], 16) * factor)))
    b = max(0, min(255, int(int(h[4:6], 16) * factor)))
    return f"#{r:02x}{g:02x}{b:02x}"


def render_stage_portrait(side: str, active: bool = True, width: int = STAGE_BOX_WIDTH) -> Text:
    """Pre-bake a 5-row x 14-col 24-bit Truecolor portrait from a 14x10 pixel grid (requires _cells_to_rich_text above)."""
    is_left = (side or "").strip().lower() != "right"
    pixels = MIKE_E_PIXELS if is_left else SHIPMUNK_PIXELS
    raw_pal = MIKE_E_PALETTE if is_left else SHIPMUNK_PALETTE
    factor = 1.0 if active else 0.38
    if STAGE_PALETTE_THEME == "classic":
        bg_hex = "#0d061a" if active else "#080411"
    else:
        bg_hex = "#070d12" if active else "#04080b"
    pal = {k: _scale_hex_color(v, factor) for k, v in raw_pal.items()}
    grid_rows = []
    for row_idx in range(5):
        top_line = pixels[row_idx * 2].ljust(width, ".")[:width]
        bot_line = pixels[row_idx * 2 + 1].ljust(width, ".")[:width]
        row_cells = []
        for col_idx in range(width):
            t_ch = top_line[col_idx]
            b_ch = bot_line[col_idx]
            t_col = pal.get(t_ch)
            b_col = pal.get(b_ch)
            if t_col is None and b_col is None:
                row_cells.append((" ", f"on {bg_hex}"))
            elif t_col is not None and b_col is None:
                row_cells.append(("▀", f"{t_col} on {bg_hex}"))
            elif t_col is None and b_col is not None:
                row_cells.append(("▄", f"{b_col} on {bg_hex}"))
            elif t_col == b_col:
                row_cells.append(("█", f"{t_col} on {bg_hex}"))
            else:
                row_cells.append(("▀", f"{t_col} on {b_col}"))
        grid_rows.append(row_cells)
    return _cells_to_rich_text(grid_rows, f"on {bg_hex}")


STAGE_FRAMES = {
    "left": {
        "curtain": render_stage_curtain("left"),
        "active": render_stage_portrait("left", active=True),
        "inactive": render_stage_portrait("left", active=False),
    },
    "right": {
        "curtain": render_stage_curtain("right"),
        "active": render_stage_portrait("right", active=True),
        "inactive": render_stage_portrait("right", active=False),
    },
}
_FOREST_LOGS_KEYS = (
    "BASE_APP_TITLE", "HUD_SUBTITLE_LEAD", "FOUNDING_COHORT_GOAL",
    "SUNPUG_BORDER_LEFT_WING", "SUNPUG_BORDER_CORE", "SUNPUG_BORDER_RIGHT_WING",
    "JS_PANEL_TITLE", "MD_PANEL_TITLE", "JS_BUMP_TITLE", "MD_BUMP_TITLE",
    "STAGE_LEFT_CURTAIN_LINES", "STAGE_RIGHT_CURTAIN_LINES", "DEFAULT_TICKER_MESSAGE",
)


def _sync_forest_hud_constants() -> bool:
    """Hot-reload forest.py HUD chrome constants into logs.py globals; return True if any changed."""
    importlib.reload(_forest)
    changed, g = False, globals()
    for k in _FOREST_LOGS_KEYS:
        if hasattr(_forest, k) and g.get(k) != getattr(_forest, k):
            g[k] = getattr(_forest, k)
            changed = True
    if not os.environ.get("HONEYBOT_TICKER_PRIORITY") and hasattr(_forest, "TICKER_TOP_PRIORITY"):
        nv = str(_forest.TICKER_TOP_PRIORITY).strip().upper()
        if g.get("TICKER_TOP_PRIORITY") != nv:
            g["TICKER_TOP_PRIORITY"] = nv
            changed = True
    if changed:
        g["SUNPUG_BORDER_BANNER"] = format_sunpug_border_banner(180)
        STAGE_FRAMES["left"]["curtain"] = render_stage_curtain("left")
        STAGE_FRAMES["right"]["curtain"] = render_stage_curtain("right")
    return changed


def get_stage_frame(side: str, state: str = "curtain") -> Text:
    """Return the pre-baked 5x14 Rich.Text frame ('curtain', 'active', or 'inactive') in O(1)."""
    s_key = "right" if (side or "").strip().lower() == "right" else "left"
    st_key = (state or "curtain").strip().lower()
    if st_key not in ("curtain", "active", "inactive"):
        st_key = "curtain"
    return STAGE_FRAMES[s_key][st_key]


def is_weebo_stage_active(
    path: str = WEEBO_ACTIVE_PATH,
    ttl: float = WEEBO_ACTIVE_TTL_SECONDS,
    now: float = None,
) -> bool:
    """True when /tmp/honeybot_weebo_active exists and is fresher than `ttl`; auto-reaps stale sentinels."""
    try:
        if not os.path.exists(path):
            return False
        st = os.stat(path)
        ts_now = time.time() if now is None else float(now)
        if (ts_now - st.st_mtime) > ttl:
            try:
                os.unlink(path)
            except OSError:
                pass
            return False
        return True
    except OSError:
        return False


def compute_stage_states_from_payload(payload: dict, now: float = None):
    """Resolve (left_state, right_state) from a /tmp/honeybot_stage.json payload at timestamp `now`."""
    if not isinstance(payload, dict):
        return None
    ts_now = time.time() if now is None else float(now)
    updated_at = float(payload.get("updated_at") or 0.0)
    if updated_at <= 0.0 or (ts_now - updated_at) > STAGE_STATE_TTL_SECONDS:
        return None
    valid = ("curtain", "active", "inactive")
    left_st = str(payload.get("left") or "curtain").strip().lower()
    right_st = str(payload.get("right") or "curtain").strip().lower()
    if left_st not in valid:
        left_st = "curtain"
    if right_st not in valid:
        right_st = "curtain"
    c_side = str(payload.get("curtain_side") or "").strip().lower()
    c_until = float(payload.get("curtain_until") or 0.0)
    if c_until > ts_now:
        if c_side == "left":
            left_st = "curtain"
        elif c_side == "right":
            right_st = "curtain"
    return left_st, right_st


def extract_hud_focus_from_payload(payload: dict, now: float = None) -> str:
    """Return 'logs', 'js', 'md', 'cast', or '' from a fresh /tmp/honeybot_stage.json payload."""
    if not isinstance(payload, dict):
        return ""
    ts_now = time.time() if now is None else float(now)
    updated_at = float(payload.get("updated_at") or 0.0)
    if updated_at <= 0.0 or (ts_now - updated_at) > STAGE_STATE_TTL_SECONDS:
        return ""
    focus = str(payload.get("hud_focus") or "").strip().lower()
    return focus if focus in ("logs", "js", "md", "cast") else ""


def _bake_doom_fire_timeline(led_rows, width: int, base_style: str, effect: str, still_txt: Text, seed: int = 0):
    """Pre-bake a 56-tick timeline with bilateral PSX DOOM fire (12 entry ticks + 32 still ticks + 12 exit ticks)."""
    if effect not in ("subtle", "dramatic") or width <= 0 or len(led_rows) != 5:
        return (still_txt,) * CARD_HOLD_TICKS
    active_xs = [x for r in led_rows for x, ch in enumerate(r[:width]) if ch == "█"]
    if not active_xs:
        return (still_txt,) * CARD_HOLD_TICKS
    fire_min_x = max(0, min(active_xs) - 2)
    fire_max_x = min(width - 1, max(active_xs) + 2)
    rng = random.Random(1337 + seed)

    # 1. ENTRY FIRE (12 ticks): Flames rise from the ember bed and forge/summon the LED card IN
    fire_in = [0] * (5 * width)
    entry_frames = []
    for step in range(FIRE_TICKS):
        cooling_phase = step >= (FIRE_TICKS - 4)
        reveal_top_y = max(0, 4 - step) if effect == "subtle" else (max(0, 4 - (step // 2)) if step < 8 else 0)
        for x in range(fire_min_x, fire_max_x + 1):
            if cooling_phase:
                fire_in[4 * width + x] = max(0, fire_in[4 * width + x] - rng.randint(1, 3))
            elif led_rows[4][x] == "█" or led_rows[3][x] == "█":
                fire_in[4 * width + x] = rng.choice((5, 6, 7)) if effect == "dramatic" else rng.choice((4, 5, 6, 7))
            else:
                fire_in[4 * width + x] = rng.choice((2, 4, 5, 6)) if effect == "dramatic" else rng.choice((0, 2, 3, 4, 5))
        prop_rows = range(4) if effect == "dramatic" else (1, 2, 3)
        for y in prop_rows:
            for x in range(fire_min_x, fire_max_x + 1):
                i = y * width + x
                below = fire_in[i + width]
                decay = int(rng.random() * 3)
                dst = max(y * width, i - decay)
                cool = decay + (1 if (effect == "subtle" and y <= 2) else 0)
                fire_in[dst] = max(0, below - cool)
        grid = []
        for y in range(5):
            row_cells = []
            for x in range(width):
                if y >= reveal_top_y and led_rows[y][x] == "█":
                    heat = fire_in[y * width + x]
                    if y == reveal_top_y and step < 6:
                        row_cells.append(("█", "bold #ffffff"))
                    elif y >= 3 and heat >= 6:
                        row_cells.append(("█", "bold #ffffff"))
                    elif y >= 3 and heat >= 4:
                        row_cells.append(("█", "bold #ffff00"))
                    else:
                        row_cells.append(("█", base_style))
                else:
                    heat = fire_in[y * width + x] if (effect == "dramatic" or y >= 1) else 0
                    if heat > 0:
                        row_cells.append(DOOM_FIRE_PALETTE[min(7, heat)])
                    else:
                        row_cells.append((" ", base_style))
            grid.append(row_cells)
        entry_frames.append(_cells_to_rich_text(grid, base_style))

    # 2. EXIT FIRE (12 ticks): Card catches fire and burns down to rising embers as it goes away
    fire_out = [0] * (5 * width)
    exit_frames = []
    for y in range(5):
        for x in range(width):
            if led_rows[y][x] == "█":
                fire_out[y * width + x] = 7
    for step in range(FIRE_TICKS):
        solid_cutoff = 3 - step
        if step < 9:
            for x in range(fire_min_x, fire_max_x + 1):
                if led_rows[4][x] == "█" or led_rows[3][x] == "█" or rng.random() < 0.35:
                    fire_out[4 * width + x] = rng.randint(5, 7) if step < 4 else rng.randint(2, 5)
        else:
            for x in range(fire_min_x, fire_max_x + 1):
                fire_out[4 * width + x] = max(0, fire_out[4 * width + x] - rng.randint(1, 2))
        for y in range(4):
            for x in range(fire_min_x, fire_max_x + 1):
                i = y * width + x
                below = fire_out[i + width]
                decay = int(rng.random() * 3)
                dst = max(y * width, i - decay)
                step_cool = decay if step < 7 else max(1, decay)
                fire_out[dst] = max(0, below - step_cool)
        grid = []
        for y in range(5):
            row_cells = []
            for x in range(width):
                if y <= solid_cutoff and led_rows[y][x] == "█":
                    st = "bold #ffffff" if y == solid_cutoff else base_style
                    row_cells.append(("█", st))
                else:
                    heat = fire_out[y * width + x]
                    if heat > 0:
                        row_cells.append(DOOM_FIRE_PALETTE[min(7, heat)])
                    else:
                        row_cells.append((" ", base_style))
            grid.append(row_cells)
        exit_frames.append(_cells_to_rich_text(grid, base_style))

    still_hold = max(1, CARD_HOLD_TICKS - len(entry_frames) - len(exit_frames))
    return tuple(entry_frames) + (still_txt,) * still_hold + tuple(exit_frames)

# A hidden console to render styles into ANSI codes for the Log widget
# We set a massive width to prevent the console from hard-wrapping the text before the Log widget gets it
OFFSCREEN_CONSOLE = Console(force_terminal=True, color_system="truecolor", file=open(os.devnull, "w"), width=100000)

BOT_STYLE = "bold orange1"             # 🟠 Self-asserted Bot / Agent UA
VERIFIED_STYLE = "bold deep_sky_blue1" # 🔷 RFC 9421 / Web Bot Auth Verified Agent
SPOOF_STYLE = "bold red"               # 🛑 Cloaked / IP-spoofed Bot Identity
SPOOF_PREFIX = "[SPOOFED-IP] "
VERIFIED_PREFIX = "[VERIFIED] "
GOOGLE_IP_PREFIXES = (
    "66.249.", "64.233.", "72.14.", "74.125.", "108.177.",
    "142.250.", "142.251.", "172.217.", "173.194.", "192.178.",
    "207.126.", "209.85.", "216.58.", "216.239.",
)
_COMPAT_BOT_RE = re.compile(r"compatible;\s*([A-Za-z0-9._-]+)", re.IGNORECASE)
_KEYWORD_BOT_RE = re.compile(
    r"\b([A-Za-z0-9._-]*(?:bot|spider|crawler|agent|radar|worker|mcp|research|scraper|fetcher|inspector|archiver|keenable|headlesschrome|playwright|puppeteer|phantomjs|httpx|requests|axios|curl|wget|aiohttp|urllib|go-http-client|python)[A-Za-z0-9._-]*)",
    re.IGNORECASE,
)
_LEADING_AGENT_RE = re.compile(r"^([A-Za-z0-9._-]+?)(?:/[\d.]+|\s+\(|\s*$)")
_ROLLUP_PREFIX_RE = re.compile(r"^\[(\+\d+)\]\s*")
_PIRATE_PATH_RE = re.compile(
    r"(?:"
    r"(?:^|/)(?:wp-(?:admin|login|content|includes|json|config|blog|themes|cron|signup|trackback)|phpmyadmin|pma|myadmin|mysql|adminer|dbadmin|cgi-bin|vendor/phpunit|boaform|hnap1|actuator|geoserver|solr|evox|autodiscover|owa|ecp|api/session/properties|v2/_catalog|debug/default/view|telescope/requests|server-status|server-info|login\.action|eval-stdin|shell|alfa|_profiler|jmx-console|invoker)(?:$|\?|/|\.)"
    r"|(?:^|/)\.(?:env(?:$|\?|[._/-])|git(?:$|\?|/|modules\b|ignore\b|attributes\b|config\b|-credentials\b)|aws(?:$|\?|/)|ssh(?:$|\?|/)|DS_Store(?:$|\?|/)|htaccess(?:$|\?|[._/-])|htpasswd(?:$|\?|[._/-])|svn(?:$|\?|/)|hg(?:$|\?|/)|bzr(?:$|\?|/)|vscode(?:$|\?|/)|idea(?:$|\?|/)|dockerenv(?:$|\?|/)|npmrc(?:$|\?|/)|pypirc(?:$|\?|/)|netrc(?:$|\?|/)|bash_history(?:$|\?|/)|well-known/(?:alfacgiapi|security\.txt\.bak))"
    r"|(?:^|/)(?:_darcs(?:$|\?|/)|cvs/(?:root|entries|repository)(?:$|\?|/)|(?:env(?:\.[a-z0-9_-]+)?|env-config|runtime-env)\.(?:js|json|yml|yaml|txt|xml)(?:$|\?|/)|app/etc/local\.xml(?:$|\?|/)|config/(?:database|secrets)\.ya?ml(?:$|\?|/)|sftp-config\.json(?:$|\?|/)|web\.config(?:$|\?|/))"
    r"|/xmlrpc\.php|\.\./|%2e%2e"
    r"|\.(?:php[0-9]?|phtml|phar|asp|aspx|ashx|jsp|jspx|cgi|cfm|env|sql|bak|old|orig|ini|swp)(?:$|\?|/)"
    r")",
    re.IGNORECASE,
)
_PIRATE_UA_RE = re.compile(
    r"\b(?:sqlmap|nikto|nmap|masscan|zgrab|nuclei|gobuster|dirbuster|feroxbuster|wpscan|acunetix|nessus)\b",
    re.IGNORECASE,
)
_INSTALL_DOOR_HOSTS = (
    "sunpug", "npvg", "qamy", "levinix", "pipulate", "guerillatech", "rfc9110", "rfc9111",
)
_CLI_PIPE_UA_RE = re.compile(r"^(?:curl|Wget|fetch\s+libfetch|sunpug-installer)/", re.IGNORECASE)
_SOCIAL_REF_DYES = frozenset({
    "src=youtube", "src=linkedin", "src=fb", "src=facebook",
    "src=x", "src=twitter", "src=discord",
})
_ALLOWED_TRACKING_DYES = _SOCIAL_REF_DYES | frozenset({"src=a+href", "src=llms.txt", "src=link+rel", "src=rfc9110"})
_PAID_PARAM_KEYS = frozenset({"paid", "boost", "boosted", "ad", "ads", "promoted"})
_PAID_SRC_SUFFIXES = ("_paid", "-paid", "_boost", "-boost", "_ad", "-ad", "_ads", "-ads", "_promoted", "-promoted")
_SRC_DYE_ALIASES = {"li": "linkedin", "yt": "youtube"}


def parse_tracking_dyes(raw_path: str) -> tuple[str, str, bool]:
    """Return (clean_path, src_dye, is_paid) preserving allowlisted ?src= & paid=1 while stripping ad click IDs."""
    p = str(raw_path or "")
    if "?" not in p:
        return p, "", False
    base_path, qs = p.split("?", 1)
    src_dye, tip_ref, tip_tag, canary_dye, is_paid = "", "", "", "", False
    for part in qs.split("&"):
        if not part:
            continue
        k, eq, v = part.partition("=")
        kl, vl = k.strip().lower(), v.strip().lower()
        if kl == "src" and vl:
            for sfx in _PAID_SRC_SUFFIXES:
                if vl.endswith(sfx) and len(vl) > len(sfx):
                    vl, is_paid = vl[: -len(sfx)], True
                    break
            cand = f"src={_SRC_DYE_ALIASES.get(vl, vl)}"
            if cand in _ALLOWED_TRACKING_DYES:
                src_dye = cand
        elif kl in _PAID_PARAM_KEYS and (not eq or vl not in ("0", "false", "no", "off")):
            is_paid = True
        elif kl == "utm_medium" and vl in ("paid", "cpc", "ppc", "paid_social", "paidsocial", "boost", "ad", "ads"):
            is_paid = True
        elif kl == "utm_source" and vl and not src_dye:
            cand = f"src={_SRC_DYE_ALIASES.get(vl, vl)}"
            if cand in _ALLOWED_TRACKING_DYES:
                src_dye = cand
        elif kl == "ref" and base_path.startswith("/tip") and re.match(r"^[a-z0-9_-]{1,32}$", vl):
            tip_ref = f"ref={vl}"
        elif kl == "tag" and base_path.startswith("/tip") and re.match(r"^[a-z0-9]{1,6}$", vl):
            tip_tag = f"tag={vl.upper()}"
        elif kl == "canary" and re.match(r"^[a-z0-9_-]{2,24}$", vl):
            canary_dye = f"canary={vl}"
    kept = ([src_dye] if src_dye else []) + ([tip_ref] if tip_ref else []) + ([tip_tag] if tip_tag else []) + ([canary_dye] if canary_dye else []) + (["paid=1"] if is_paid and (src_dye or base_path.rstrip("/") in ("/live", "/discord") or base_path.startswith("/tip")) else [])
    return (f"{base_path}?{'&'.join(kept)}" if kept else base_path), src_dye, is_paid

try:
    from db import db  # Import our new database singleton
except ImportError:
    db = None

# --- Configuration ---
ANSI_ESCAPE = re.compile(r'(?:\x1B[@-_]|[\x80-\x9F])[0-?]*[ -/]*[@-~]')
# Updated to optionally capture the new custom fields at the end of the line
LOG_PATTERN = re.compile(
    r'(?P<ip>[0-9a-fA-F:\.]+) - - \[(?P<time>.*?)\] "(?P<request>.*?)" (?P<status>\d+) (?P<bytes>\d+) '
    r'"(?P<referrer>.*?)" "(?P<ua>.*?)"(?: Accept:"(?P<accept>.*?)" MarkdownServed:(?P<md>\d))?'
    r'(?: Host:"(?P<host>.*?)")?(?: Sig:"(?P<sig>.*?)")?'
)
_NGINX_HEX_RUN_RE = re.compile(r"(?:\\x[0-9a-fA-F]{2})+")
_HTTP_PROTO_TAIL_RE = re.compile(r"\s+HTTP/\d(?:\.\d)?$", re.IGNORECASE)
_HTTP_VERB_HEAD_RE = re.compile(r"^([A-Z]{2,16})\s+(.*)$")


def unescape_nginx_hex(text_s: str) -> str:
    """Decode printable UTF-8 Nginx \\xHH runs while keeping control/invalid bytes escaped."""
    s = str(text_s or "")
    if "\\x" not in s and "\\X" not in s:
        return s
    def _dec(m):
        raw_b = bytes.fromhex(m.group(0).replace("\\x", "").replace("\\X", ""))
        try:
            dec = raw_b.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return m.group(0)
        return "".join("%20" if ch == " " else (ch if ch.isprintable() else "".join(f"\\x{b:02X}" for b in ch.encode("utf-8"))) for ch in dec)
    return _NGINX_HEX_RUN_RE.sub(_dec, s)


def normalize_nginx_request(request_str: str, status_code: int = 0) -> tuple[str, str, str]:
    """Return (method, clean_target, anomaly_badge) collapsing TLS-on-80/binary dumps & decoding UTF-8 paths."""
    req = str(request_str or "").strip()
    if not req:
        return "???", "/", ""
    if req.startswith(("\\x16\\x03", "\\x80")) or "\\x16\\x03" in req[:24]:
        return "TLS", "/[tls-clienthello-on-http-port-80]", "🔒 TLS-ON-HTTP:80"
    body = _HTTP_PROTO_TAIL_RE.sub("", req)
    m_verb = _HTTP_VERB_HEAD_RE.match(body)
    if not m_verb:
        if "\\x" in req or int(status_code or 0) == 400:
            return "BIN", "/[malformed-binary-probe]", "🧱 BINARY-PROBE:400"
        parts = body.split(None, 1)
        return ("???", unescape_nginx_hex(parts[0]), "") if len(parts) == 1 else (parts[0][:12], unescape_nginx_hex(parts[1]), "")
    method, raw_target = m_verb.group(1), m_verb.group(2).strip()
    if "\\x16\\x03" in raw_target[:24]:
        return "TLS", "/[tls-clienthello-on-http-port-80]", "🔒 TLS-ON-HTTP:80"
    return method, (unescape_nginx_hex(raw_target).replace(" ", "%20") or "/"), ""

class SonarApp(App):
    """The Cybernetic HUD (Dual-Panel Edition)."""

    CSS = """
    Screen {
        layout: vertical;
        background: #0f1f27;
    }

    /* TOP SECTION: Full Width Log Stream (auto-fills height above HUD) */
    #log_stream {
        height: 1fr;
        background: #000000;
        color: #00ff00;
        overflow-y: auto;   /* <-- RESTORES VERTICAL SCROLL & AUTO-SCROLLING */
        overflow-x: hidden; /* <-- KEEPS THE BOTTOM FLUSH */
        width: 100%;
        min-width: 100%;
    }

    /* MIDDLE SECTION: 5-Row Theatrical Triptych (#left_stage + #ticker_bar + #right_stage) */
    #middle_stage {
        height: 5;
        width: 100%;
        background: #0b1319;
        layout: horizontal;
        overflow: hidden;
    }

    .stage_box {
        width: 14;
        height: 5;
        background: #070d12;
        color: #cbd5e1;
        text-style: bold;
        padding: 0;
        overflow: hidden;
    }

    #left_stage {
        color: #e2e8f0;
    }

    #right_stage {
        color: #38bdf8;
    }

    #ticker_bar {
        height: 5;
        width: 1fr;
        background: #0b1319;
        color: #e2e8f0;
        text-style: bold;
        padding: 0 1;
        overflow: hidden;
    }

    /* BOTTOM SECTION: The Intelligence Panel (sized in unison by HUD_TABLE_ROWS) */
    #intelligence_panel {
        height: __HUD_PANEL_HEIGHT__;
        border-top: solid cyan;
        border-title-align: center;
        border-title-color: #ffd700;
        border-title-background: #0b1319;
        border-title-style: bold;
        background: #051515;
        padding: 0;
        layout: horizontal; /* Split Left/Right */
        overflow: hidden;
    }
    
    .half_panel {
        width: 50%;
        height: 100%;
        border-right: solid #004400;
    }

    .panel_header {
        text-align: center;
        background: #002200;
        color: #00ff00;
        text-style: bold;
        border-bottom: solid green;
        width: 100%;
    }

    .panel_header.hit_bottom {
        background: #0a3622;
        color: #7ee787;
        text-style: bold;
        border-bottom: solid #2ea043;
    }

    #log_stream.tour_focus {
        border: solid #ffd700;
    }

    .stage_box.tour_focus {
        background: #1e293b;
    }

    .half_panel.tour_focus {
        border: solid #ffd700;
    }

    .panel_header.tour_focus {
        background: #3b2f00;
        color: #ffd700;
        text-style: bold;
        border-bottom: solid #ffd700;
    }
    .half_panel.flipper_flash_js { border: solid #38bdf8; }
    .panel_header.flipper_flash_js { background: #0c2d48; color: #38bdf8; text-style: bold; border-bottom: solid #38bdf8; }
    .half_panel.flipper_flash_md { border: solid #ffd700; }
    .panel_header.flipper_flash_md { background: #3b2f00; color: #ffd700; text-style: bold; border-bottom: solid #ffd700; }

    #arcade_bar {
        height: 1;
        width: 100%;
        background: #091520;
        color: #e2e8f0;
        content-align: center middle;
        overflow: hidden;
    }
    #chat_sliver {
        height: 1;
        width: 100%;
        background: #071118;
        color: #e2e8f0;
        content-align: center middle;
        overflow: hidden;
    }

    DataTable {
        height: 1fr;
        width: 100%;
        overflow-x: hidden;
        overflow-y: auto;
        scrollbar-size: 0 0;
    }

    DataTable.hit_bottom {
        background: #071e1e;
    }
    
    /* Countdown moves to the footer area style override if needed, 
       but standard Footer widget handles it well. */
    """.replace("__HUD_PANEL_HEIGHT__", str(HUD_PANEL_HEIGHT))

    TITLE = BASE_APP_TITLE
    countdown_str = "--:--"
    viewers_mtime = None
    live_viewers = None
    peak_viewers = 0
    stage_mtime_ns = None
    stage_payload = None

    # --- NEW: Banish the interactive Command Palette ---
    ENABLE_COMMAND_PALETTE = False
    
    def _read_live_viewers(self):
        """Return the live viewer count pushed by ytwatch if /tmp/honeybot_viewers.json is fresh, else None."""
        try:
            if not os.path.exists(VIEWERS_FILE_PATH):
                self.viewers_mtime = None
                self.live_viewers = None
                self.peak_viewers = 0
                return None
            st_stat = os.stat(VIEWERS_FILE_PATH)
            now = time.time()
            if (now - st_stat.st_mtime) > VIEWERS_TTL_SECONDS:
                self.live_viewers = None
                self.peak_viewers = 0
                return None
            if st_stat.st_mtime_ns != getattr(self, "viewers_mtime", None):
                self.viewers_mtime = st_stat.st_mtime_ns
                import json as _json
                with open(VIEWERS_FILE_PATH, "r", encoding="utf-8") as vf:
                    data = _json.load(vf)
                if isinstance(data, dict):
                    if data.get("spots_left") is not None:
                        self.spots_left = max(0, int(data["spots_left"]))
                    elif data.get("discord_members") is not None:
                        self.spots_left = max(0, FOUNDING_COHORT_GOAL - int(data["discord_members"]))
                    if isinstance(data.get("jukebox_ids"), list):
                        self.jukebox_ids = tuple(int(x) for x in data["jukebox_ids"] if str(x).isdigit() and int(x) != 911)
                    if data.get("jukebox_max") is not None:
                        self.jukebox_max = max(0, int(data["jukebox_max"]))
                if not isinstance(data, dict) or not data.get("running", True):
                    self.live_viewers = None
                    self.peak_viewers = 0
                else:
                    updated_at = float(data.get("updated_at") or st_stat.st_mtime)
                    if (now - updated_at) > VIEWERS_TTL_SECONDS:
                        self.live_viewers = None
                        self.peak_viewers = 0
                    else:
                        self.live_viewers = max(0, int(data.get("viewers") or 0))
                        self.peak_viewers = max(self.live_viewers, int(data.get("peak") or 0))
            return self.live_viewers
        except Exception:
            self.live_viewers = None
            return None

    def get_app_title(self):
        """Lead with single live viewer/peak readout (when ytwatch runs) alongside always-on mikelev.in & sunpug.io."""
        v = self._read_live_viewers()
        if v is None:
            return BASE_APP_TITLE
        v_word = "Viewer" if v == 1 else "Viewers"
        pk = getattr(self, "peak_viewers", 0) or 0
        pk_seg = f" (Peak: {pk})" if pk > 0 else ""
        return f"{v} {v_word}{pk_seg} 👀 — {BASE_APP_TITLE}"

    def _get_pinball_turn_state(self) -> dict:
        if not _pinball_card or not os.path.exists(PINBALL_TURN_PATH):
            return {}
        try:
            st_ns = os.stat(PINBALL_TURN_PATH).st_mtime_ns
            if st_ns != getattr(self, "_pinball_turn_mtime_ns", None):
                import json as _pjson
                with open(PINBALL_TURN_PATH, "r", encoding="utf-8") as pf:
                    self._pinball_turn_cache, self._pinball_turn_mtime_ns = _pjson.load(pf), st_ns
        except Exception:
            return {}
        return getattr(self, "_pinball_turn_cache", None) or {}

    def get_sub_title(self):
        countdown = getattr(self, "countdown_str", "--:--")
        st = self._get_pinball_turn_state() if (getattr(self, "live_viewers", None) or 0) >= 2 else {}
        spot = f"🎯 SPOTLIGHT ({int(st.get('points') or 100)} PTS) · " if (_pinball_card and _pinball_card.is_spotlight_active(st)) else ""
        return f"{spot}{HUD_SUBTITLE_LEAD} | Reset: {countdown}"

    def compose(self) -> ComposeResult:
        yield Header()
        # RichLog handles wrapping and styling natively. 
        # wrap=True ensures lines don't get cut off.
        yield RichLog(id="log_stream", highlight=False, wrap=True)
        with Horizontal(id="middle_stage"):
            yield Static(render_stage_curtain("left"), id="left_stage", classes="stage_box")
            yield Static("", id="ticker_bar")
            yield Static(render_stage_curtain("right"), id="right_stage", classes="stage_box")
        yield Static(format_arcade_bar(None, 180), id="arcade_bar")
        
        # --- NEW: The Dual Intelligence Panel ---
        with Container(id="intelligence_panel") as intel_panel:
            intel_panel.border_title = format_sunpug_border_banner(180)
            
            # LEFT: Javascript Executors
            with Vertical(id="js_panel", classes="half_panel"):
                yield Label(JS_PANEL_TITLE, id="js_header", classes="panel_header")
                yield DataTable(id="js_table")
            
            # RIGHT: Markdown Seekers
            with Vertical(id="md_panel", classes="half_panel"):
                yield Label(MD_PANEL_TITLE, id="md_header", classes="panel_header")
                yield DataTable(id="md_table")
        yield Static(format_chat_sliver(180), id="chat_sliver")

    def refresh_chat_sliver(self, width: int = None) -> None:
        """Update #chat_sliver in O(1) only when width, spots_left, or playable jukebox_ids changes."""
        try:
            w = int(width or self.size.width or shutil.get_terminal_size((180, 48)).columns)
        except Exception:
            w = 180
        jb_ids = getattr(self, "jukebox_ids", None) or _local_playable_jukebox_ids()
        sig = (w, getattr(self, "spots_left", None), getattr(self, "jukebox_max", None), jb_ids)
        if sig == getattr(self, "_chat_sliver_sig", None):
            return
        self._chat_sliver_sig = sig
        try:
            self.query_one("#chat_sliver", Static).update(
                format_chat_sliver(w, spots_left=sig[1], jukebox_max=sig[2], jukebox_ids=jb_ids)
            )
        except Exception:
            pass

    def on_mount(self) -> None:
        self.ua_counter = Counter()
        self.countdown_str = "--:--"
        self.viewers_mtime = None
        self.live_viewers = None
        self.spots_left = None
        self.jukebox_max = None
        self.jukebox_ids = None
        self._chat_sliver_sig = None
        self.title = self.get_app_title()
        self.sub_title = self.get_sub_title()
        self.refresh_chat_sliver()
        self.spoof_flip = False
        self.verified_tokens = {"ExaSearchBot", "AhrefsBot", "DesearchBot"}
        self.rickroll_gate = PirateRickrollGate()
        self.stream_logs()
        
        # Setup Tables (Now with 3 columns!)
        js_table = self.query_one("#js_table", DataTable)
        js_table.add_column("Hits")
        js_table.add_column("Bot Identity", width=BOT_IDENTITY_WIDTH)
        js_table.add_column("Raw Signature")
        
        md_table = self.query_one("#md_table", DataTable)
        md_table.add_column("Hits")
        md_table.add_column("Bot Identity", width=BOT_IDENTITY_WIDTH)
        md_table.add_column("Raw Signature")

        self.refresh_tables() # Initial load

        # Timers
        try:
            self.start_time = float(os.environ.get("SONAR_START_TIME", time.time()))
            self.duration_mins = float(os.environ.get("SONAR_DURATION", 15))
        except:
            self.start_time = time.time()
            self.duration_mins = 15
            
        self.ticker_offset = 0
        self.ticker_mtime = None
        self.ticker_mtime_ns = -1
        self.ticker_story_sig = None
        self.ticker_tick_count = 0
        self.ticker_mode = "billboard"  # "billboard" (default still+flip) | "scroll" | "small"
        self.ticker_raw_text = ""
        self.ticker_led_rows = ("", "", "", "", "")
        self.ticker_cards = []
        self.ticker_card_idx = 0
        self.ticker_hold_ticks = 0
        self.ticker_cached_width = 0
        self.ticker_last_frame = None
        self.is_fire_burning = False
        self.left_stage_state = "curtain"
        self.right_stage_state = "curtain"
        self.hud_tour_focus = ""
        self.stage_mtime_ns = None
        self.stage_payload = None
        self.pending_log_buffer = deque(maxlen=64)
        self.pending_table_refresh = False
        
        # HUD Scrolling State ("relax" for 30s -> protected "js" sweep -> protected "md" sweep -> "relax")
        self.hud_scroll_phase = "relax"
        self.hud_scroll_target = "js"
        self.hud_scroll_y = 0
        self.hud_scroll_pause = 0
        self.hud_bump_active = False
        self.hud_bump_until = 0.0
        self.hud_relax_until = time.monotonic() + 8.0
        
        try:
            self.script_mtime = os.stat(__file__).st_mtime
            self.forest_mtime = os.stat(_forest.__file__).st_mtime
        except OSError:
            self.script_mtime = None
            self.forest_mtime = None
        self._sync_stage_from_file()
        self._reload_ticker_source(force=True)
        self.set_interval(0.02, self._poll_stage_sentinel_fast)
        self.set_interval(0.08, self.tick_marquee)
        self.set_interval(1, self.update_countdown)
        self.set_interval(5, self.refresh_tables)
        self.set_interval(0.10, self.scroll_hud_tables)

    def _get_ticker_width(self) -> int:
        """Return usable inner column width of #ticker_bar, falling back to OS terminal size minus stage boxes before layout."""
        stage_deduction = (2 * STAGE_BOX_WIDTH) + 2
        try:
            bar = self.query_one("#ticker_bar", Static)
            if bar.size.width and bar.size.width > 0:
                return max(40, bar.size.width - 2)
        except Exception:
            pass
        try:
            if self.size.width and self.size.width > 80:
                return max(40, self.size.width - stage_deduction)
        except Exception:
            pass
        try:
            term_cols = shutil.get_terminal_size((190, 48)).columns
            return max(40, term_cols - stage_deduction)
        except Exception:
            return 188 - (2 * STAGE_BOX_WIDTH)

    def refresh_arcade_bar(self, width: int = None) -> None:
        w = int(width or getattr(self.size, "width", 0) or shutil.get_terminal_size((180, 48)).columns)
        try:
            self.query_one("#arcade_bar", Static).update(format_arcade_bar(
                getattr(self, "lb_payload", None), w,
                sticky_note=getattr(self, "_arcade_sticky_note", ""),
                sticky_live=bool(getattr(self, "_arcade_sticky_live", False)),
            ))
        except Exception:
            pass

    def _set_pinball_ticker_flash(self, cards_raw: str, hold_sec: float = 9.0) -> None:
        self._pinball_ticker_override = (time.time() + float(hold_sec), str(cards_raw or "").strip())
        self._reload_ticker_source(force=True)

    def _sync_leaderboard_from_file(self, init_only: bool = False) -> bool:
        """Poll /tmp/honeybot_leaderboard.json in O(1) by st_mtime_ns; snap #ticker_bar to crown on leader change."""
        st_ns = os.stat(LEADERBOARD_FILE_PATH).st_mtime_ns if os.path.exists(LEADERBOARD_FILE_PATH) else -1
        cur_day = datetime.now().strftime("%Y-%m-%d")
        if st_ns == getattr(self, "lb_mtime_ns", None) and cur_day == getattr(self, "lb_day", ""):
            return False
        self.lb_mtime_ns, self.lb_day, self.lb_payload = st_ns, cur_day, {}
        if st_ns > 0:
            import json as _json
            try:
                with open(LEADERBOARD_FILE_PATH, "r", encoding="utf-8") as lf:
                    self.lb_payload = _json.load(lf)
            except Exception:
                pass
        self.refresh_arcade_bar()
        cur_pts = sum(int(r.get("pts") or 0) for r in ((self.lb_payload or {}).get("daily_top") or []) if isinstance(r, dict)) if (isinstance(self.lb_payload, dict) and self.lb_payload.get("day") == cur_day) else 0
        if not init_only and cur_pts > getattr(self, "lb_total_pts", 0):
            self.play_pinball_sfx("reel")
        self.lb_total_pts = cur_pts
        prev_crown, crown = getattr(self, "lb_leader_card", ""), resolve_arcade_leader_card(self.lb_payload, today_s=cur_day)
        self.lb_leader_card = crown
        if init_only or crown == prev_crown:
            return False
        self._reload_ticker_source(force=True)
        c_idx = next((i for i, c in enumerate(self.ticker_cards) if c["text"] == crown), -1) if (crown and self.ticker_mode == "billboard") else -1
        if c_idx < 0:
            return False
        self.ticker_card_idx, self.ticker_hold_ticks = c_idx, 0
        f0 = self.ticker_cards[c_idx]["timeline"][0]
        self.is_fire_burning, self.ticker_last_frame = (f0 is not self.ticker_cards[c_idx]["still"]), f0
        try:
            self.query_one("#ticker_bar", Static).update(f0)
        except Exception:
            pass
        return True

    def on_resize(self, event) -> None:
        """Re-center #ticker_bar billboard cards and span #intelligence_panel wing banner when geometry settles."""
        self.refresh_arcade_bar(self.size.width)
        try:
            self.query_one("#intelligence_panel", Container).border_title = format_sunpug_border_banner(self.size.width)
        except Exception:
            pass
        if getattr(self, "ticker_mode", "billboard") == "billboard" and getattr(self, "ticker_raw_text", ""):
            new_w = self._get_ticker_width()
            if new_w != getattr(self, "ticker_cached_width", 0):
                self._rebuild_billboard_cache(new_w)

    def update_stage_boxes(self, left_state: str, right_state: str) -> None:
        """Flip #left_stage and #right_stage between pre-baked 'curtain', 'active', and 'inactive' frames."""
        if left_state != getattr(self, "left_stage_state", None):
            self.left_stage_state = left_state
            try:
                self.query_one("#left_stage", Static).update(get_stage_frame("left", left_state))
            except Exception:
                pass
        if right_state != getattr(self, "right_stage_state", None):
            self.right_stage_state = right_state
            try:
                self.query_one("#right_stage", Static).update(get_stage_frame("right", right_state))
            except Exception:
                pass

    def update_hud_tour_focus(self, focus_key: str) -> None:
        """Highlight the active Observatory HUD zone during Overture / Intermission tours in O(1)."""
        clean_focus = (focus_key or "").strip().lower()
        if clean_focus == getattr(self, "hud_tour_focus", ""):
            return
        self.hud_tour_focus = clean_focus
        if clean_focus in ("js", "md"):
            self.play_pinball_sfx("flipper_l" if clean_focus == "js" else "flipper_r")
        zone_map = {
            "logs": ("#log_stream",),
            "js": ("#js_panel", "#js_header"),
            "md": ("#md_panel", "#md_header"),
            "cast": ("#left_stage", "#right_stage"),
        }
        for zone, selectors in zone_map.items():
            active = zone == clean_focus
            for sel in selectors:
                try:
                    w = self.query_one(sel)
                    if active:
                        w.add_class("tour_focus")
                    else:
                        w.remove_class("tour_focus")
                except Exception:
                    pass

    def _sync_stage_from_file(self) -> bool:
        """Sync #left_stage, #right_stage, and HUD tour focus from /tmp/honeybot_stage.json in O(1)."""
        try:
            if not os.path.exists(STAGE_STATE_PATH):
                self.stage_mtime_ns = None
                self.stage_payload = None
                self.update_hud_tour_focus("")
                return False
            st = os.stat(STAGE_STATE_PATH)
            now = time.time()
            if (now - st.st_mtime) > STAGE_STATE_TTL_SECONDS:
                self.stage_payload = None
                self.update_hud_tour_focus("")
                return False
            if st.st_mtime_ns != getattr(self, "stage_mtime_ns", None):
                import json as _json
                with open(STAGE_STATE_PATH, "r", encoding="utf-8") as sf:
                    data = _json.load(sf)
                self.stage_payload = data
                self.stage_mtime_ns = st.st_mtime_ns
                if not os.path.exists(TICKER_FILE_PATH):
                    if resolve_active_story_ticker_meta(data) != getattr(self, "ticker_story_sig", None):
                        self._reload_ticker_source(force=True)
            pair = compute_stage_states_from_payload(self.stage_payload, now=now)
            if pair is None:
                self.update_hud_tour_focus("")
                return False
            prev_visual = (
                getattr(self, "left_stage_state", None),
                getattr(self, "right_stage_state", None),
                getattr(self, "hud_tour_focus", ""),
            )
            focus_val = extract_hud_focus_from_payload(self.stage_payload, now=now)
            self.update_stage_boxes(pair[0], pair[1])
            self.update_hud_tour_focus(focus_val)
            if focus_val != prev_visual[2]:
                self.refresh(repaint=True, layout=True)
            elif (pair[0], pair[1]) != prev_visual[:2]:
                self.refresh(repaint=True, layout=False)
            return True
        except Exception:
            return False

    def _rebuild_billboard_cache(self, width: int):
        """Pre-render 5-row Rich.Text still cards and pre-baked PSX DOOM fire timelines."""
        self.ticker_cached_width = width
        card_strings = _split_into_fitting_cards(self.ticker_raw_text, width)
        raw_rows = [_center_led_rows(cs, width) for cs in card_strings]
        built = []
        for idx, cs in enumerate(card_strings):
            led_rows = raw_rows[idx]
            c_r0, c_r1, c_r2, c_r3, c_r4 = led_rows
            style_cur = CARD_STYLES[idx % len(CARD_STYLES)]
            still_txt = Text(f"{c_r0}\n{c_r1}\n{c_r2}\n{c_r3}\n{c_r4}", style=style_cur)
            effect = _classify_card_fire(cs)
            timeline = _bake_doom_fire_timeline(
                led_rows, width, style_cur, effect, still_txt, seed=idx
            )
            built.append({
                "text": cs,
                "still": still_txt,
                "effect": effect,
                "timeline": timeline,
            })
        self.ticker_cards = built
        self.ticker_card_idx = 0
        self.ticker_hold_ticks = 0
        self.ticker_last_frame = None
        self.is_fire_burning = bool(built and built[0]["timeline"][0] is not built[0]["still"])
        try:
            bar = self.query_one("#ticker_bar", Static)
            if built:
                first_frame = built[0]["timeline"][0]
                self.ticker_last_frame = first_frame
                bar.update(first_frame)
        except Exception:
            pass



    def _reload_ticker_source(self, force=False):
        """Check /tmp/honeybot_ticker.txt, forest.py, and logs.py mtimes and rebuild HUD/billboard frames when changed."""
        if not force and getattr(self, "script_mtime", None) is not None:
            try:
                cur_script_mtime = os.stat(__file__).st_mtime
                if cur_script_mtime != self.script_mtime:
                    self.script_mtime = cur_script_mtime
                    if os.environ.get("SONAR_HOT_RELOAD") == "1":
                        self.exit()
                        return
                    force = True
            except Exception:
                pass
        try:
            cur_forest_mtime = os.stat(_forest.__file__).st_mtime
            if cur_forest_mtime != getattr(self, "forest_mtime", None):
                self.forest_mtime = cur_forest_mtime
                if _sync_forest_hud_constants():
                    self.title = self.get_app_title()
                    self.sub_title = self.get_sub_title()
                    self.query_one("#intelligence_panel", Container).border_title = format_sunpug_border_banner(self.size.width)
                    if not getattr(self, "hud_bump_active", False):
                        self.query_one("#js_header", Label).update(JS_PANEL_TITLE)
                        self.query_one("#md_header", Label).update(MD_PANEL_TITLE)
                    force = True
        except Exception:
            pass
        try:
            st_stat = os.stat(TICKER_FILE_PATH) if os.path.exists(TICKER_FILE_PATH) else None
            st_mtime, st_ns = (st_stat.st_mtime, st_stat.st_mtime_ns) if st_stat else (-1.0, -1)
        except OSError:
            st_mtime, st_ns = -1.0, -1
        ov_until, ov_raw = getattr(self, "_pinball_ticker_override", (0.0, ""))
        ov_active = ov_raw if (st_ns <= 0 and ov_until > time.time()) else ""
        base_story = resolve_active_story_ticker_meta(getattr(self, "stage_payload", None)) if st_ns <= 0 else None
        story_sig = (base_story, ov_active) if st_ns <= 0 else None
        if not force and st_ns == getattr(self, "ticker_mtime_ns", -1) and (st_ns > 0 or story_sig == getattr(self, "ticker_story_sig", None)):
            return
        self.ticker_mtime, self.ticker_mtime_ns, self.ticker_story_sig = st_mtime, st_ns, story_sig
        raw = ""
        if st_ns > 0:
            try:
                with open(TICKER_FILE_PATH, "r", encoding="utf-8", errors="replace") as tf:
                    lines = [ln.strip() for ln in tf.read().splitlines() if ln.strip() and not ln.strip().startswith("#")]
                raw = " | ".join(lines)
            except OSError:
                raw = ""
        if getattr(self, "lb_mtime_ns", None) is None:
            self._sync_leaderboard_from_file(init_only=True)
        crown = getattr(self, "lb_leader_card", "")
        if not raw:
            if ov_active:
                raw = ov_active
            else:
                jb_i, jb_tag = base_story or resolve_active_story_ticker_meta(getattr(self, "stage_payload", None))
                raw = build_jukebox_ticker_message(jb_idx=jb_i, ticker_tag=jb_tag, leader_card=crown)
        mode = "billboard"
        up = raw.upper()
        if up.startswith(("SMALL:", "1ROW:")):
            mode = "small"
            raw = raw.split(":", 1)[1].strip() or DEFAULT_TICKER_MESSAGE
        elif up.startswith(("SCROLL:", "MARQUEE:")):
            mode = "scroll"
            raw = raw.split(":", 1)[1].strip() or DEFAULT_TICKER_MESSAGE
        elif up.startswith(("BILLBOARD:", "CARDS:", "BIG:", "STILL:")):
            mode = "billboard"
            raw = raw.split(":", 1)[1].strip() or DEFAULT_TICKER_MESSAGE
        self.ticker_mode = mode
        if mode in ("scroll", "small"):
            scroll_raw = raw.replace(" | ", " * ")
            if not scroll_raw.endswith("* "):
                scroll_raw = scroll_raw.rstrip() + " * "
            self.ticker_raw_text = scroll_raw
            self.ticker_led_rows = render_led_3x3(scroll_raw)
            try:
                bar = self.query_one("#ticker_bar", Static)
                preview = scroll_raw.replace(" * ", " · ").strip(" ·")
                if len(preview) > 110:
                    preview = preview[:107] + "..."
                bar.border_title = f"📡 LIVE SIDE-BAND TICKER — {preview}"
            except Exception:
                pass
        else:
            self.ticker_raw_text = raw
            width = self._get_ticker_width()
            self._rebuild_billboard_cache(width)

    def _flush_fire_hold_queues(self, max_lines: int = 12):
        """Flush deferred log lines in bounded chunks and run deferred table refresh after card paint."""
        if getattr(self, "pending_log_buffer", None):
            try:
                log = self.query_one(RichLog)
                flushed = 0
                while self.pending_log_buffer and flushed < max_lines:
                    log.write(self.pending_log_buffer.popleft())
                    flushed += 1
            except Exception:
                pass
        if not getattr(self, "pending_log_buffer", None) and getattr(self, "pending_table_refresh", False):
            self.refresh_tables()

    def _is_stage_frozen(self) -> bool:
        """True when DOOM fire is burning or Weebo/Max holds a fresh broadcast stage lock."""
        return bool(getattr(self, "is_fire_burning", False) or is_weebo_stage_active())

    def _is_hud_scrolling(self) -> bool:
        """True during the protected left-then-right HUD scroll sweep."""
        return getattr(self, "hud_scroll_phase", "relax") in ("js", "md")

    def _sync_ticker_override_fast(self) -> bool:
        """Snap #ticker_bar within 80ms whenever /tmp/honeybot_ticker.txt appears, changes, or clears."""
        try:
            st_ns = os.stat(TICKER_FILE_PATH).st_mtime_ns if os.path.exists(TICKER_FILE_PATH) else -1
        except OSError:
            st_ns = -1
        if st_ns == getattr(self, "ticker_mtime_ns", -1):
            return False
        self._reload_ticker_source(force=True)
        return True

    def _poll_stage_sentinel_fast(self) -> bool:
        """Poll /tmp/honeybot_stage.json at 50Hz (20ms O(1) stat) so speaker focus flips on syllable one."""
        try:
            st_ns = os.stat(STAGE_STATE_PATH).st_mtime_ns if os.path.exists(STAGE_STATE_PATH) else -1
        except OSError:
            st_ns = -1
        c_until = float((getattr(self, "stage_payload", None) or {}).get("curtain_until") or 0.0)
        curtain_due = c_until > 0.0 and ("curtain" in (getattr(self, "left_stage_state", ""), getattr(self, "right_stage_state", ""))) and time.time() >= c_until
        if st_ns == getattr(self, "stage_mtime_ns", None) and not curtain_due:
            return False
        return self._sync_stage_from_file()

    def tick_marquee(self):
        """Drive #ticker_bar: fast-pathed 4.5s still-card hold with pre-baked DOOM fire frames."""
        stage_synced = self._sync_stage_from_file()
        if is_weebo_stage_active():
            self._was_weebo_active = True
            return
        if self._sync_ticker_override_fast():
            return
        self._lb_poll_ticks = (getattr(self, "_lb_poll_ticks", 0) + 1) % 10
        if self._lb_poll_ticks == 0 and self._sync_leaderboard_from_file():
            return
        if self._is_hud_scrolling() and self.ticker_mode == "billboard" and not getattr(self, "is_fire_burning", False):
            return
        if getattr(self, "_was_weebo_active", False):
            self._was_weebo_active = False
            if self.ticker_mode == "billboard" and self.ticker_cards:
                cur_card = self.ticker_cards[self.ticker_card_idx % len(self.ticker_cards)]
                still_frame = cur_card.get("still")
                if still_frame is not None:
                    self.ticker_last_frame = still_frame
                    try:
                        self.query_one("#ticker_bar", Static).update(still_frame)
                    except Exception:
                        pass
            self._flush_fire_hold_queues()
            self.refresh(repaint=True, layout=False)
        if self.ticker_mode == "billboard" and self.ticker_cards:
            cur_w = self._get_ticker_width()
            if cur_w != self.ticker_cached_width:
                self._rebuild_billboard_cache(cur_w)
            self.ticker_hold_ticks += 1
            if self.ticker_hold_ticks < CARD_HOLD_TICKS:
                cur_card = self.ticker_cards[self.ticker_card_idx % len(self.ticker_cards)]
                timeline = cur_card.get("timeline")
                if timeline:
                    still_frame = cur_card.get("still")
                    next_frame = timeline[self.ticker_hold_ticks % len(timeline)]
                    frame_changed = next_frame is not self.ticker_last_frame
                    self.is_fire_burning = (next_frame is not still_frame) or frame_changed
                    if frame_changed:
                        self.ticker_last_frame = next_frame
                        try:
                            self.query_one("#ticker_bar", Static).update(next_frame)
                        except Exception:
                            pass
                    elif not self.is_fire_burning and (self.pending_log_buffer or self.pending_table_refresh):
                        self._flush_fire_hold_queues()
                return
            self.ticker_hold_ticks = 0
            self._reload_ticker_source(force=False)

        self.ticker_tick_count += 1
        if self.ticker_mode != "billboard" and self.ticker_tick_count % 10 == 0:
            self._reload_ticker_source(force=False)
        try:
            bar = self.query_one("#ticker_bar", Static)
            width = self._get_ticker_width()
        except Exception:
            return

        if self.ticker_mode == "billboard":
            if width != self.ticker_cached_width or not self.ticker_cards:
                self._rebuild_billboard_cache(width)
            cards = self.ticker_cards
            if not cards:
                return
            self.ticker_card_idx = (self.ticker_card_idx + 1) % len(cards)
            if not stage_synced:
                if self.ticker_card_idx == 0:
                    self.update_stage_boxes("curtain", "curtain")
                elif self.ticker_card_idx % 2 == 1:
                    self.update_stage_boxes("active", "inactive")
                else:
                    self.update_stage_boxes("inactive", "active")
            next_card = cards[self.ticker_card_idx]
            first_frame = next_card["timeline"][0] if next_card.get("timeline") else next_card["still"]
            self.is_fire_burning = first_frame is not next_card.get("still")
            self.ticker_last_frame = first_frame
            bar.update(first_frame)
            return
        self.is_fire_burning = False

        if self.ticker_mode == "small":
            base = self.ticker_raw_text or DEFAULT_TICKER_MESSAGE
            n = max(1, len(base))
            off = self.ticker_offset % n
            repeats = (width // n) + 3
            doubled = base * repeats
            win = doubled[off : off + width]
            bar.update(Text("\n\n" + win + "\n\n", style="bold bright_yellow"))
            self.ticker_offset = (off + 1) % n
            return

        r0, r1, r2, r3, r4 = self.ticker_led_rows
        if not r0:
            return
        n = len(r0)
        off = self.ticker_offset % n
        repeats = (width // n) + 3
        w0 = (r0 * repeats)[off : off + width]
        w1 = (r1 * repeats)[off : off + width]
        w2 = (r2 * repeats)[off : off + width]
        w3 = (r3 * repeats)[off : off + width]
        w4 = (r4 * repeats)[off : off + width]
        bar.update(Text(f"{w0}\n{w1}\n{w2}\n{w3}\n{w4}", style="bold #ffd700"))
        self.ticker_offset = (off + 1) % n

    def is_spoofed_bot(self, ip_str, ua_str):
        """True when a request claims Googlebot from outside Google's crawler IP blocks."""
        return "Googlebot" in (ua_str or "") and not str(ip_str or "").startswith(GOOGLE_IP_PREFIXES)

    def clean_sig_agent(self, sig_str):
        """Unescape Nginx \\x22 quotes from RFC 9421 Signature-Agent header values."""
        s = (sig_str or "").replace(r"\x22", '"').strip().strip('"').strip()
        return "" if s == "-" else s

    def is_verified_bot(self, sig_str):
        """True when RFC 9421 / IETF Web Bot Auth Signature-Agent header is present."""
        return bool(self.clean_sig_agent(sig_str))

    def detect_live_rag_agent(self, ua_str):
        """Return ('rag=openai', 'OPENAI') or ('rag=anthropic', 'ANTHROPIC') for real-time user-triggered RAG fetches."""
        s = (ua_str or "").lower()
        if "chatgpt-user" in s:
            return "rag=openai", "OPENAI"
        if "claude-user" in s or "claude-web" in s:
            return "rag=anthropic", "ANTHROPIC"
        if "perplexity-user" in s:
            return "rag=perplexity", "PERPLEXITY"
        return None, None

    def detect_pirate_probe(self, path_str, status_code=0, ua_str="", method_str="GET"):
        """True when a request probes exploit paths, uses a non-static HTTP method, hits 418, or runs a scanner."""
        if int(status_code or 0) == 418:
            return True
        m = str(method_str or "GET").strip().upper()
        if m and m not in ("GET", "HEAD", "OPTIONS", "???"):
            return True
        p = (path_str or "").strip()
        u = (ua_str or "").strip()
        if _PIRATE_PATH_RE.search(p) or _PIRATE_UA_RE.search(u):
            return True
        return False

    def _write_rickroll_trigger(self, payload: dict) -> None:
        """Atomically drop /tmp/honeybot_rickroll.json for stream.py unless a fresh trigger is pending."""
        import json as _json
        if os.path.exists(RICKROLL_TRIGGER_PATH) and (time.time() - os.stat(RICKROLL_TRIGGER_PATH).st_mtime) < 180.0:
            return
        tmp = f"{RICKROLL_TRIGGER_PATH}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(_json.dumps(payload) + "\n")
        os.replace(tmp, RICKROLL_TRIGGER_PATH)

    def detect_terminal_action(self, path_str, ua_str="", host_str="", md_flag="", status_code=200, is_pirate=False):
        """Return (ref_src, badge_label) for Stage-2 installs, Stage-1 airlock curls, or verified RFC 9110 MD tests."""
        if is_pirate or not (200 <= int(status_code or 0) < 300):
            return None, None
        p = (path_str or "").strip()
        ua_raw = (ua_str or "").strip()
        ua_low = ua_raw.lower()
        dom = (host_str or "mikelev.in").strip().lower().split(":", 1)[0].rstrip(".").removeprefix("www.") or "mikelev.in"
        if dom not in INTERNAL_DOMAINS:
            return None, None
        if any(b in ua_low for b in ("qlyzebot", "oszironman", "google-safety", "censys", "zgrab", "nuclei", "masscan", "bot", "spider", "crawler")):
            return None, None
        base_p = p.split("?", 1)[0]
        m_inst = _INSTALLER_UA_RE.match(ua_raw)
        is_cli = bool(_CLI_PIPE_UA_RE.search(ua_raw))
        if m_inst or (base_p == "/key.rot" and is_cli):
            return "src=install", "🚲 DOOR:INSTALL"
        if not m_inst and str(md_flag) != "1" and is_cli and (
            base_p in ("/install.sh", "/mck.sh")
            or (base_p == "/" and any(d in dom for d in _INSTALL_DOOR_HOSTS))
        ):
            return None, "🔍 CURL:AIRLOCK"
        if str(md_flag) == "1":
            if is_cli and "src=rfc9110" in p:
                return "src=rfc9110", "🧪 VERIFY:RFC9110"
            if is_cli:
                return "src=rfc9110", "🧪 CURL:MARKDOWN"
            if "src=rfc9110" in p and db and db.is_likely_human_ua(ua_raw):
                return "src=rfc9110", "🧪 VERIFY:RFC9110"
        return None, None

    def detect_tip_action(self, path_str, status_code=302, accept_str="", is_pirate=False):
        """Return (tip_src, badge_label) for /tip/<id> Jukebox Coin & $250 Optics checkout handoffs."""
        if is_pirate or int(status_code or 0) not in (200, 301, 302, 303, 307, 308):
            return None, None
        raw_p = (path_str or "").strip()
        m = re.match(r"^/tip(?:/([A-Za-z0-9_-]+))?/?$", raw_p.split("?", 1)[0])
        if not m:
            return None, None
        sku = (m.group(1) or "general").strip()
        kind = "AGENT-TIP" if (int(status_code or 0) == 200 or "application/json" in (accept_str or "").lower()) else "TIP"
        if sku.lower() == "optics":
            rm = re.search(r"(?:^|[?&])ref=([A-Za-z0-9_-]+)", raw_p)
            rs = (f"#{rm.group(1)}" if rm.group(1).isdigit() else f":{rm.group(1).upper()[:12]}") if rm else ""
            return "tip_optics", f"🪙 {kind}:OPTICS-$250{rs}"
        lbl = f"#{sku}" if sku.isdigit() else sku.upper()[:16]
        return f"tip:{sku.lower()}", f"🪙 {kind}:{lbl}"

    def _is_tip_subnet_sweep(self, ip_str: str, sku_key: str, record: bool = True) -> bool:
        v4 = str(ip_str or "").strip().removeprefix("::ffff:").split(".")
        if len(v4) != 4 or not all(p.isdigit() for p in v4):
            return False
        net16, now_ts = f"{v4[0]}.{v4[1]}", time.time()
        ring = getattr(self, "_tip_subnet_ring", None)
        if ring is None:
            ring = {}
            self._tip_subnet_ring = ring
        bucket = {k: t for k, t in (ring.get(net16) or {}).items() if (now_ts - t) <= 300.0}
        if record and sku_key:
            bucket[sku_key] = now_ts
        if bucket:
            ring[net16] = bucket
        elif net16 in ring:
            ring.pop(net16, None)
        return len(bucket) >= 2

    def is_verified_tip_intent(self, clean_path, status_code=302, ua_str="", referrer_str="", accept_str="", ip_str="", record_sweep=True):
        """True for live human tips (bare /tip, ?src=/YouTube/?tag=, or active Story-Time SKU); False for archive crawlers."""
        wants_json = "application/json" in (accept_str or "").lower()
        rag_src, _ = self.detect_live_rag_agent(ua_str)
        if rag_src:
            return wants_json
        raw_p = (clean_path or "").strip()
        has_tag = bool(re.search(r"(?:^|[?&])tag=[A-Za-z0-9]{1,6}(?:$|[&])", raw_p))
        if _CLI_PIPE_UA_RE.search(ua_str or ""):
            return bool(wants_json or has_tag)
        if self.detect_bot_token(ua_str) or (db and hasattr(db, "is_likely_human_ua") and not db.is_likely_human_ua(ua_str)):
            return False
        base_p = raw_p.split("?", 1)[0].rstrip("/") or "/"
        if ip_str and self._is_tip_subnet_sweep(ip_str, raw_p[:48], record=record_sweep):
            return False
        if wants_json or has_tag:
            return True
        _, src_dye, is_paid = parse_tracking_dyes(raw_p)
        ref_l = (referrer_str or "").strip().lower()
        if src_dye in _SOCIAL_REF_DYES or is_paid or "youtube.com" in ref_l or "youtu.be" in ref_l:
            return True
        if "/tip" in ref_l:
            return False
        if base_p == "/tip":
            return True
        if not ref_l.startswith(("https://", "http://")):
            return False
        m_id = re.search(r"^/tip/(\d+)/?$|(?:^|[?&])ref=(\d+)", raw_p)
        if not m_id:
            return True
        aid = int(m_id.group(1) or m_id.group(2))
        cur_jb, _ = resolve_active_story_ticker_meta(getattr(self, "stage_payload", None))
        live_ids = set((getattr(self, "jukebox_ids", None) or _local_playable_jukebox_ids())[:5])
        if cur_jb > 0:
            live_ids.add(cur_jb)
        return (not live_ids) or (aid in live_ids)

    def evaluate_live_alert(self, clean_path, status_int, ua_str="", host_str="mikelev.in", md_flag="0", is_pirate=False, referrer_str="", accept_str="", ip_str=""):
        """Return (ref_src, bell_src) for verified human social clicks, live RAG fetches, and Stage-2 CLI actions."""
        if is_pirate or _STATIC_SUBRESOURCE_RE.search(clean_path or ""):
            return None, None
        st = int(status_int or 0)
        _, src_dye, is_paid = parse_tracking_dyes(clean_path or "")
        base_p = (clean_path or "").split("?", 1)[0]
        door_p = base_p.rstrip("/") or "/"
        ref_src = None
        if db and db.is_likely_human_ua(ua_str):
            if door_p == "/live" and (st == 302 or 200 <= st < 400):
                ref_src = src_dye if src_dye in _SOCIAL_REF_DYES else "live_invite"
            elif door_p == "/discord" and (st == 302 or 200 <= st < 400):
                ref_src = src_dye if src_dye in _SOCIAL_REF_DYES else "discord_invite"
            elif 200 <= st < 300 and str(md_flag) != "1":
                if src_dye in _SOCIAL_REF_DYES:
                    ref_src = src_dye
                elif is_paid:
                    ref_src = "paid_visit"
        rag_src, _ = self.detect_live_rag_agent(ua_str)
        valid_rag = rag_src if (rag_src and 200 <= st < 300 and base_p not in ("/robots.txt", "/favicon.ico")) else None
        term_src, _ = self.detect_terminal_action(
            clean_path, ua_str, host_str, md_flag, status_code=st, is_pirate=is_pirate
        )
        tip_src, _ = self.detect_tip_action(clean_path, status_code=st, accept_str=accept_str, is_pirate=is_pirate)
        valid_tip = tip_src if (tip_src and self.is_verified_tip_intent(
            clean_path, status_code=st, ua_str=ua_str, referrer_str=referrer_str, accept_str=accept_str, ip_str=ip_str
        )) else None
        bell_src = valid_tip or valid_rag or term_src
        if bell_src and not ref_src:
            ref_src = bell_src
        return ref_src, bell_src

    def play_pinball_sfx(self, slot: str, extra_dirs=()) -> bool:
        """Fire an optional CC0 pinball WAV via aplay if installed; 0ms silent no-op otherwise."""
        wav_p = None if (os.environ.get("HONEYBOT_NO_AUDIO") == "1" or not shutil.which("aplay")) else resolve_logs_pinball_sfx(slot, extra_dirs=extra_dirs)
        if not wav_p:
            return False
        cmd = ["timeout", "6", "aplay", "-q", "-D", "default", wav_p] if shutil.which("timeout") else ["aplay", "-q", "-D", "default", wav_p]
        try:
            import subprocess
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False

    def _set_hud_flipper_class(self, side: str, add: bool) -> None:
        cls = "flipper_flash_js" if side == "js" else "flipper_flash_md"
        for sel in (("#js_panel", "#js_header") if side == "js" else ("#md_panel", "#md_header")):
            try:
                getattr(self.query_one(sel), "add_class" if add else "remove_class")(cls)
            except Exception:
                pass

    def flash_hud_flipper(self, side: str) -> bool:
        """Briefly flash Left (#js_panel) or Right (#md_panel) HUD like a pinball flipper."""
        if side not in ("js", "md") or self._is_stage_frozen() or getattr(self, "hud_tour_focus", ""):
            return False
        now_m, ts_map = time.monotonic(), (getattr(self, "_flipper_flash_ts", None) or {})
        if (now_m - ts_map.get(side, 0.0)) < PINBALL_FLASH_DEBOUNCE_SEC:
            return False
        self._flipper_flash_ts = {**ts_map, side: now_m}
        self._set_hud_flipper_class(side, True)
        try:
            self.set_timer(PINBALL_FLASH_HOLD_SEC, lambda s=side: self._set_hud_flipper_class(s, False))
        except Exception:
            pass
        return True

    def ring_rag_bell(self):
        """Play pinball_bumper.wav (if installed) or ding.wav non-blockingly on Honeybot's default ALSA bus."""
        if self.play_pinball_sfx("bumper"):
            return
        for cand in (
            "/home/mike/www/mikelev.in/assets/sounds/ding.wav",
            os.path.expanduser("~/www/mikelev.in/assets/sounds/ding.wav"),
        ):
            if os.path.isfile(cand):
                try:
                    import subprocess
                    subprocess.Popen(
                        ["aplay", "-q", "-D", "default", cand],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                except Exception:
                    pass
                break

    def detect_bot_token(self, ua_str):
        """Extract the self-identifying bot/agent token from a User-Agent string, or None for standard browsers."""
        s = (ua_str or "").strip()
        if not s or s == "-":
            return None
        for bot_name in sorted(KNOWN_BOTS, key=len, reverse=True):
            if bot_name in s:
                m_ext = re.search(rf"({re.escape(bot_name)}[A-Za-z0-9._-]*)", s)
                return m_ext.group(1).strip(";/() ") if m_ext else bot_name
        for m in _COMPAT_BOT_RE.finditer(s):
            tok = m.group(1).strip(";/() ")
            if tok and tok.upper() not in ("MSIE", "MOZILLA"):
                return tok
        if not s.startswith(("Mozilla/", "AppleWebKit/", "(")):
            m_lead = _LEADING_AGENT_RE.match(s)
            if m_lead:
                return m_lead.group(1).strip()
        m_kw = _KEYWORD_BOT_RE.search(s)
        if m_kw:
            tok = m_kw.group(1).strip(";/() ")
            if tok.lower() not in ("mozilla", "applewebkit", "safari", "chrome", "gecko", "khtml", "mobile"):
                return tok
        m_url = re.search(r"\+https?://(?:www\.|bot\.|crawler\.)?([A-Za-z0-9-]+)\.[A-Za-z]{2,}", s, re.IGNORECASE)
        return m_url.group(1) if m_url else None

    def stylize_agent(self, agent_str, is_spoof=False, is_verified=False, bot_token=None):
        """Converts a raw UA string into a Rich Text object with highlights."""
        agent_str = agent_str.strip()
        text = Text(agent_str)
        if ("Mozilla" in agent_str or "AppleWebKit" in agent_str) and "compatible" not in agent_str and not bot_token:
            text.stylize("dim white")
        hl_style = SPOOF_STYLE if is_spoof else (VERIFIED_STYLE if is_verified else BOT_STYLE)
        matched_any = False
        for bot_name in KNOWN_BOTS:
            if bot_name in agent_str:
                text.highlight_regex(re.escape(bot_name), hl_style)
                matched_any = True
        if not matched_any and bot_token and bot_token in agent_str:
            text.highlight_regex(re.escape(bot_token), hl_style)
        return text

    def extract_and_stylize(self, agent_str):
        """Returns a tuple: (Styled Identity with 🛑/🔷/🟠 shape badge, Styled Full String)"""
        raw = agent_str.strip()
        is_spoof = raw.startswith(SPOOF_PREFIX)
        if is_spoof:
            raw = raw[len(SPOOF_PREFIX):].strip()
        is_verified = raw.startswith(VERIFIED_PREFIX)
        if is_verified:
            raw = raw[len(VERIFIED_PREFIX):].strip()
        rollup_badge = ""
        m_rollup = _ROLLUP_PREFIX_RE.match(raw)
        if m_rollup:
            rollup_badge = m_rollup.group(1)
            raw = raw[m_rollup.end():].strip()
        bot_token = self.detect_bot_token(raw)
        clean_ua = raw.replace("Mozilla/5.0 ", "")
        if not is_spoof and not is_verified and bot_token in getattr(self, "verified_tokens", set()):
            is_verified = True
        short_bot = (bot_token or "")[:18]
        if is_spoof:
            label = "Cloaking" if getattr(self, "spoof_flip", False) else (short_bot or "Googlebot")
            identity = f"🛑 {label}"
            identity_style = SPOOF_STYLE
            sig_style = "red"
        elif is_verified:
            identity = f"🔷 {short_bot or 'Verified'}"
            identity_style = VERIFIED_STYLE
            sig_style = "deep_sky_blue1"
        elif short_bot:
            identity = f"🟠 {short_bot}"
            identity_style = BOT_STYLE
            sig_style = "dim green"
        else:
            identity = "👤 Browser/Other"
            identity_style = "dim white"
            sig_style = "dim white"
        body_text = Text(clean_ua, style=sig_style)
        hl_style = SPOOF_STYLE if is_spoof else (VERIFIED_STYLE if is_verified else BOT_STYLE)
        if bot_token and bot_token in clean_ua:
            body_text.highlight_regex(re.escape(bot_token), hl_style)
        if rollup_badge:
            sig_text = Text.assemble((f"{rollup_badge} ", "bold bright_yellow"), body_text)
        else:
            sig_text = body_text
        return Text(identity, style=identity_style), sig_text

    def _populate_hud_table(self, table, data):
        """Populate a HUD DataTable with explicit column widths so Textual never clips to header length before Idle."""
        has_cols = len(table.columns) == 3
        table.clear(columns=not has_cols)
        panel_w = table.size.width or max(80, (self.size.width // 2) - 1)
        if not data:
            hits_w = len("Hits")
            id_w = len("Bot Identity")
            sig_w = max(len("Raw Signature"), len("Waiting for data..."), panel_w - hits_w - id_w - 6)
            if not has_cols:
                table.add_column("Hits", width=hits_w)
                table.add_column("Bot Identity", width=id_w)
                table.add_column("Raw Signature", width=sig_w)
            else:
                for col_obj, w in zip(table.columns.values(), (hits_w, id_w, sig_w)):
                    col_obj.width = w
                    col_obj.auto_width = False
            table.add_row("-", "None", "Waiting for data...")
            return
        styled_rows = []
        for ua, count in data:
            display_ua = ua.replace("Mozilla/5.0 ", "") if STRIP_MOZILLA_PREFIX else ua
            identity, signature = self.extract_and_stylize(display_ua)
            styled_rows.append((str(count), identity, signature))
        hits_width = max(
            len("Hits"),
            max((len(cnt) for cnt, _, _ in styled_rows), default=0),
        )
        id_width = min(
            BOT_IDENTITY_WIDTH,
            max(
                len("Bot Identity"),
                max((ident.cell_len for _, ident, _ in styled_rows), default=0),
            ),
        )
        avail_sig_width = max(len("Raw Signature"), panel_w - hits_width - id_width - 6)
        sig_width = max(
            avail_sig_width,
            max((sig.cell_len for _, _, sig in styled_rows), default=0),
        )
        if not has_cols:
            table.add_column("Hits", width=hits_width)
            table.add_column("Bot Identity", width=id_width)
            table.add_column("Raw Signature", width=sig_width)
        else:
            for col_obj, w in zip(table.columns.values(), (hits_width, id_width, sig_width)):
                col_obj.width = w
                col_obj.auto_width = False
        for count_str, identity, signature in styled_rows:
            table.add_row(count_str, identity, signature)

    def _restore_hud_scroll(self):
        """Restore HUD table scroll positions after DataTable dimension updates."""
        if self._is_stage_frozen() or self._is_hud_scrolling():
            return
        try:
            js_table = self.query_one("#js_table", DataTable)
            md_table = self.query_one("#md_table", DataTable)
            js_table.scroll_to(y=0, animate=False)
            md_table.scroll_to(y=0, animate=False)
        except Exception:
            pass

    def refresh_tables(self):
        """Updates both Intelligence tables from DB (deferred while DOOM fire, Weebo, or HUD sweep is active)."""
        if not db: return
        if self._is_stage_frozen() or self._is_hud_scrolling():
            self.pending_table_refresh = True
            return
        self.pending_table_refresh = False
        self.spoof_flip = not getattr(self, "spoof_flip", False)
        
        # 1. Update JS Executors (Left)
        try:
            table = self.query_one("#js_table", DataTable)
            data = db.get_js_executors(limit=100)
            self._populate_hud_table(table, data)
            if getattr(self, "hud_scroll_target", "") == "js":
                table.scroll_to(y=getattr(self, "hud_scroll_y", 0), animate=False)
            else:
                table.scroll_to(y=0, animate=False)
        except Exception as e:
            table.clear()
            table.add_row("ERROR", "None", str(e)[:40])

        # 2. Update Markdown Negotiators (Right - strict RFC 9110 Accept: text/markdown)
        try:
            table = self.query_one("#md_table", DataTable)
            data = db.get_content_neg_agents(limit=100)
            self._populate_hud_table(table, data)
            if getattr(self, "hud_scroll_target", "") == "md":
                table.scroll_to(y=getattr(self, "hud_scroll_y", 0), animate=False)
            else:
                table.scroll_to(y=0, animate=False)
        except Exception as e:
            table.clear()
            table.add_row("ERROR", "None", str(e)[:40])
        self.call_after_refresh(self._restore_hud_scroll)

    def update_countdown(self):
        """Ticks the clock and updates the Sub-Title (paused while DOOM fire or Weebo is active)."""
        if self._is_stage_frozen():
            return
        elapsed = time.time() - self.start_time
        total_seconds = self.duration_mins * 60
        remaining = total_seconds - elapsed
        
        if remaining < 0: remaining = 0
        mins, secs = divmod(int(remaining), 60)
        
        self.countdown_str = f"{mins // 60}:{mins % 60:02d}:{secs:02d}" if mins >= 60 else f"{mins:02d}:{secs:02d}"
        new_title = self.get_app_title()
        if self.title != new_title:
            self.title = new_title
        self.sub_title = self.get_sub_title() # Trigger header update
        self.refresh_chat_sliver()
        _reload_pinball_card_if_needed()
        self._get_uncloak_nets()
        self._sync_spotlight_hud()

    def _trigger_hud_bottom_bump(self, target: str, active_table: DataTable, max_y: int):
        """Highlight the active HUD header/table, flash its flipper border, and thwack its stereo flipper WAV."""
        self.hud_bump_active = True
        header_id = "#js_header" if target == "js" else "#md_header"
        bump_title = JS_BUMP_TITLE if target == "js" else MD_BUMP_TITLE
        try:
            hdr = self.query_one(header_id, Label)
            hdr.update(bump_title)
            hdr.add_class("hit_bottom")
            active_table.add_class("hit_bottom")
        except Exception:
            pass
        if target in ("js", "md"):
            self._set_hud_flipper_class(target, True)
            try:
                self.set_timer(PINBALL_FLASH_HOLD_SEC, lambda s=target: self._set_hud_flipper_class(s, False))
            except Exception:
                pass
            if not self._is_stage_frozen() and not os.path.exists("/tmp/honeybot_reboot_alice.ts"):
                if self.play_pinball_sfx("flipper_l" if target == "js" else "flipper_r"):
                    self._last_ambient_sfx_ts = time.time()

    def _clear_hud_bottom_bump(self):
        """Clear bottom-hit flash classes and restore standard HUD headers before baton handoff."""
        self.hud_bump_active = False
        for hdr_id, title_txt in (("#js_header", JS_PANEL_TITLE), ("#md_header", MD_PANEL_TITLE)):
            try:
                hdr = self.query_one(hdr_id, Label)
                hdr.remove_class("hit_bottom")
                hdr.update(title_txt)
            except Exception:
                pass
        for tbl_id in ("#js_table", "#md_table"):
            try:
                self.query_one(tbl_id, DataTable).remove_class("hit_bottom")
            except Exception:
                pass

    def _enter_hud_relax(self):
        """Park both HUD tables at row 0 and relax for HUD_RELAX_SECONDS (0% scroll CPU)."""
        self._clear_hud_bottom_bump()
        self.hud_scroll_phase = "relax"
        self.hud_scroll_target = "js"
        self.hud_scroll_y = 0
        self.hud_bump_until = 0.0
        self.hud_relax_until = time.monotonic() + HUD_RELAX_SECONDS
        for tbl_id in ("#js_table", "#md_table"):
            try:
                self.query_one(tbl_id, DataTable).scroll_to(y=0, animate=False)
            except Exception:
                pass
        self.set_timer(0.15, self._flush_fire_hold_queues)

    def scroll_hud_tables(self):
        """Protected 3-phase HUD cadence: scroll left ('js'), hold 2.5s, scroll right ('md'), hold 2.5s, relax 30s."""
        if self._is_stage_frozen() or getattr(self, "hud_tour_focus", ""):
            return

        now_mono = time.monotonic()
        phase = getattr(self, "hud_scroll_phase", "relax")
        if phase == "relax":
            if now_mono < getattr(self, "hud_relax_until", 0.0):
                return
            self.hud_scroll_phase = "js"
            self.hud_scroll_target = "js"
            self.hud_scroll_y = 0
            self.hud_bump_until = 0.0
            phase = "js"

        active_id = "#js_table" if phase == "js" else "#md_table"
        inactive_id = "#md_table" if phase == "js" else "#js_table"
        try:
            active_table = self.query_one(active_id, DataTable)
            inactive_table = self.query_one(inactive_id, DataTable)
        except Exception:
            self._enter_hud_relax()
            return

        if inactive_table.scroll_y != 0:
            inactive_table.scroll_to(y=0, animate=False)

        max_y = int(active_table.max_scroll_y) or max(0, active_table.row_count - HUD_TABLE_ROWS)
        if max_y <= 0:
            if phase == "js":
                self.hud_scroll_phase = "md"
                self.hud_scroll_target = "md"
                self.hud_scroll_y = 0
                self.hud_bump_until = 0.0
            else:
                self._enter_hud_relax()
            return

        if getattr(self, "hud_bump_active", False):
            if now_mono >= getattr(self, "hud_bump_until", 0.0):
                self._clear_hud_bottom_bump()
                active_table.scroll_to(y=0, animate=False)
                self.hud_scroll_y = 0
                self.hud_bump_until = 0.0
                if phase == "js":
                    self.hud_scroll_phase = "md"
                    self.hud_scroll_target = "md"
                else:
                    self._enter_hud_relax()
            return

        step = 1 if max_y <= 18 else max(1, round(max_y / 16))
        self.hud_scroll_y = min(max_y, self.hud_scroll_y + step)
        active_table.scroll_to(y=self.hud_scroll_y, animate=False)
        if self.hud_scroll_y >= max_y:
            self.hud_bump_until = now_mono + HUD_BUMP_HOLD_SECONDS
            self._trigger_hud_bottom_bump(phase, active_table, max_y)

    # -------------------------------------------------------------------------
    # Core Logic: IP Anonymization & Stream Parsing
    # -------------------------------------------------------------------------
    def compute_ip_actor_hash(self, ip_str) -> str:
        s = str(ip_str or "").strip()
        s = s[7:] if s.lower().startswith("::ffff:") else s
        ok = (len(s.split(".")) == 4 and all(p.isdigit() for p in s.split("."))) or ":" in s
        return hashlib.md5(f"{s}-{datetime.now().strftime('%Y-%m-%d')}-{_IP_TAG_SECRET}".encode()).hexdigest()[:4] if ok else ""

    def _get_uncloak_nets(self) -> dict:
        now_m = time.monotonic()
        if (now_m - getattr(self, "_uncloak_poll_mono", -99.0)) >= UNCLOAK_POLL_SEC:
            self._uncloak_poll_mono = now_m
            dirty = False
            try:
                if os.path.isfile(UNCLOAK_MAP_PATH):
                    st_ns = os.stat(UNCLOAK_MAP_PATH).st_mtime_ns
                    if st_ns != getattr(self, "_uncloak_mtime_ns", None):
                        import json as _ujson
                        with open(UNCLOAK_MAP_PATH, "r", encoding="utf-8") as uf:
                            raw_j = (_ujson.load(uf) or {}).get("nets") or {}
                        self._uncloak_json_nets = {p: {**v, "flag": v.get("flag") or cc_to_flag(v.get("cc"))} for k, v in raw_j.items() if (p := ip_to_prefix3(k))}
                        self._uncloak_mtime_ns, dirty = st_ns, True
                elif getattr(self, "_uncloak_json_nets", None):
                    self._uncloak_json_nets, self._uncloak_mtime_ns, dirty = {}, None, True
            except Exception:
                pass
            try:
                if db and hasattr(db, "get_subnet_intel_snapshot"):
                    rev, db_map = db.get_subnet_intel_snapshot(getattr(self, "_uncloak_db_rev", -1))
                    if db_map is not None:
                        self._uncloak_db_nets, self._uncloak_db_rev, dirty = db_map, rev, True
                    if not getattr(self, "_js_seeded", False) and hasattr(db, "get_js_confirmed_ips"):
                        self._js_seeded = True
                        self._js_actors = {h for ip in db.get_js_confirmed_ips(days=1) if (h := self.compute_ip_actor_hash(ip))}
            except Exception:
                pass
            if dirty:
                self._uncloak_nets = {**getattr(self, "_uncloak_json_nets", {}), **getattr(self, "_uncloak_db_nets", {})}
        return getattr(self, "_uncloak_nets", None) or {}

    def note_js_confirmed_ip(self, ip_str) -> None:
        h = self.compute_ip_actor_hash(ip_str)
        if h:
            js_set = getattr(self, "_js_actors", None)
            if js_set is None or len(js_set) > 4096:
                js_set = set()
                self._js_actors = js_set
            js_set.add(h)

    def is_js_confirmed_ip(self, ip_str) -> bool:
        h = self.compute_ip_actor_hash(ip_str)
        return bool(h and h in (getattr(self, "_js_actors", None) or ()))

    def lookup_uncloak_net(self, ip_str) -> dict | None:
        pfx = ip_to_prefix3(ip_str)
        return self._get_uncloak_nets().get(pfx) if pfx else None

    def anonymize_ip(self, ip_str, highlight_player: bool = False, net_info: dict = None):
        try:
            s = str(ip_str or "").strip()
            s = s[7:] if s.lower().startswith("::ffff:") else s
            parts = s.split('.')
            masked = f"{parts[0]}.{parts[1]}.*.*" if (len(parts) == 4 and all(p.isdigit() for p in parts)) else (f"{':'.join([g for g in s.split(':') if g][:2]) or 'ipv6'}:*:*" if ":" in s else "")
            h_dig = self.compute_ip_actor_hash(s) if masked else ""
            if not h_dig:
                return Text("unknown-ip", style="dim cyan")
            info = net_info if net_info is not None else self.lookup_uncloak_net(s)
            ip_st = "bold #ffd700" if highlight_player else "cyan"
            b_st = "bold black on #ffd700" if highlight_player else "cyan"
            if info and (info.get("label") or info.get("asn")):
                cc_s = str(info.get("cc") or "").strip().upper()
                fl_s = str(info.get("flag") or cc_to_flag(cc_s)).strip()
                if not cc_s and len(fl_s) == 2 and all(0x1F1E6 <= ord(c) <= 0x1F1FF for c in fl_s):
                    cc_s = "".join(chr(ord(c) - 127397) for c in fl_s)
                geo_s = f"{cc_s} {fl_s}" if (len(cc_s) == 2 and cc_s.isalpha() and cc_s not in ("ZZ", "XX")) else fl_s
                lb_s = str(info.get("label") or info.get("asn") or "Net").strip()[:14]
                is_can = str(info.get("source") or "") == "canary"
                b_txt = f"[{geo_s} 🎯{lb_s} · {h_dig}]" if is_can else f"[{geo_s} {lb_s} · {h_dig}]"
                return Text.assemble((masked, ip_st), " ", (b_txt, b_st))
            return Text.assemble((masked, ip_st), " ", (f"[{h_dig}]", b_st))
        except Exception:
            return Text("unknown-ip", style="dim cyan")

    def parse_request(self, request_str, status_code=0):
        method, clean_target, _ = normalize_nginx_request(request_str, status_code=status_code)
        return method, clean_target

    def format_host_domain(self, raw_host):
        """Normalize Nginx $host into a Proper-Noun display domain with trailing slash without leaking raw IP headers."""
        h = (raw_host or "").strip().lower().split(":", 1)[0].rstrip(".")
        if h.startswith("www."):
            h = h[4:]
        if not h or h == "-" or h == "localhost" or h.endswith(".local"):
            return "MikeLev.in/"
        if re.match(r"^\d+(\.\d+)+$", h) or ":" in h:
            return "MikeLev.in/"
        host_display_map = {
            "mikelev.in": "MikeLev.in/",
            "qamy.ai": "QAmy.ai/",
            "npvg.org": "NPvg.org/",
            "sunpug.io": "SunPug.io/",
            "levinix.org": "Levinix.org/",
            "levinix.com": "Levinix.com/",
            "levinux.com": "Levinux.com/",
            "pipulate.com": "Pipulate.com/",
            "pipulate.org": "Pipulate.org/",
            "lpvg.org": "LPvg.org/",
            "guerillatech.com": "GuerillaTech.com/",
            "rfc9110.org": "RFC9110.org/",
            "rfc9110.com": "RFC9110.com/",
            "rfc9110.io": "RFC9110.io/",
            "rfc9111.io": "RFC9111.io/",
            "rfc9111.com": "RFC9111.com/",
            "rfc9111.org": "RFC9111.org/",
            "mike-levin.com": "Mike-Levin.com/",
            "mikelevinseo.com": "MikeLevinSEO.com/",
        }
        for known, label in host_display_map.items():
            if h == known or h.endswith("." + known):
                return label
        if "qamy" in h:
            return "QAmy.ai/"
        if "npvg" in h:
            return "NPvg.org/"
        if "sunpug" in h:
            return "SunPug.io/"
        if "levinix" in h:
            return "Levinix.org/"
        if "levinux" in h:
            return "Levinux.com/"
        if re.match(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$", h):
            return f"{h[:1].upper()}{h[1:]}/"
        return "MikeLev.in/"

    @work(thread=True)
    def stream_logs(self) -> None:
        hits = 0
        for line in sys.stdin:
            clean_line = ANSI_ESCAPE.sub('', line).strip()
            if not clean_line or " - - [" not in clean_line: continue

            match = LOG_PATTERN.search(clean_line)
            if match:
                data = match.groupdict()
                if "porn" in data['request'].lower(): continue

                hits += 1

                # Persist to DB
                if db:
                    try:
                        # Normalize method/path (collapsing TLS-on-80 dumps & decoding printable UTF-8 \xHH runs)
                        req_method, raw_path, _ = normalize_nginx_request(data['request'], int(data['status']))
                        
                        # SELECTIVE QUERY STRING PRESERVATION
                        # We keep the ?src= tracking dyes (including social campaign referrals) for attribution
                        clean_path, _, req_is_paid = parse_tracking_dyes(raw_path)

                        # THE PATH GOVERNOR (Dimension Hygiene)
                        # Vitals showed a 6,513-char probe URL embalmed forever in
                        # `paths`. Cap at ingest so hostile payloads can't mint
                        # bloated immortal dimension rows. 200 chars preserves all
                        # legitimate paths AND the <=150 window the 404-remap
                        # queries already filter on.
                        if len(clean_path) > 200:
                            clean_path = clean_path[:200]

                        # THE ALCHEMICAL NORMALIZATION (Purging Ambiguity)
                        # If Nginx served markdown via Content-Negotiation, explicitly tag it
                        if data.get('md') == '1':
                            if clean_path.endswith('/'):
                                clean_path += "index.md?src=content_neg"
                            elif 'src=' not in clean_path:
                                clean_path += "?src=content_neg"

                        clean_sig = self.clean_sig_agent(data.get('sig'))
                        is_pirate_req = self.detect_pirate_probe(clean_path, int(data['status']), data.get('ua'), method_str=req_method)
                        raw_ref = data.get('referrer')
                        norm_ext = normalize_external_referrer(raw_ref, raw_path) if (not raw_ref or raw_ref == '-') else None
                        eff_referrer = norm_ext[0] if norm_ext else raw_ref
                        db.log_request(
                            ip=data['ip'],
                            ua=data['ua'],
                            path=clean_path,
                            status=int(data['status']),
                            referrer=eff_referrer,
                            accept=data.get('accept'),
                            served_md=data.get('md'),
                            host=data.get('host') or 'mikelev.in',
                            sig_agent=clean_sig,
                            is_pirate=is_pirate_req,
                        )
                        db.increment_counter("global_hits")
                        if "js_confirm.gif" in clean_path:
                            self.note_js_confirmed_ip(data.get('ip'))
                        if not str(data['ip']).startswith(('127.', '10.', '192.168.')):
                            now_ts = time.time()
                            if is_pirate_req and hasattr(self, "rickroll_gate"):
                                rr_evt = self.rickroll_gate.observe(
                                    data['ip'], data.get('host') or 'mikelev.in', clean_path, int(data['status']), now=now_ts
                                )
                                if rr_evt:
                                    self._write_rickroll_trigger(rr_evt)
                            ref_src, bell_src = self.evaluate_live_alert(
                                clean_path=clean_path,
                                status_int=int(data['status']),
                                ua_str=data.get('ua'),
                                host_str=data.get('host') or 'mikelev.in',
                                md_flag=data.get('md'),
                                is_pirate=is_pirate_req,
                                referrer_str=raw_ref or '',
                                accept_str=data.get('accept') or '',
                                ip_str=data.get('ip') or '',
                            )
                            if bell_src:
                                last_ding = getattr(self, '_last_rag_ding_ts', 0.0)
                                if (now_ts - last_ding) >= 15.0:
                                    self._last_rag_ding_ts = now_ts
                                    if str(bell_src).startswith(("tip:", "tip_")):
                                        if not self.play_pinball_sfx("coin"):
                                            self.ring_rag_bell()
                                    else:
                                        self.ring_rag_bell()
                            if 200 <= int(data['status']) < 300 and not is_pirate_req:
                                flip_side = "js" if "js_confirm.gif" in clean_path else ("md" if (data.get('md') == '1' or bell_src) else "")
                                if flip_side:
                                    self.call_from_thread(self.flash_hud_flipper, flip_side)
                                    if not (flip_side == "md" and bell_src) and (now_ts - getattr(self, '_last_ambient_sfx_ts', 0.0)) >= PINBALL_AMBIENT_COOLDOWN_SEC:
                                        if self.play_pinball_sfx("flipper_l" if flip_side == "js" else "bumper") or (flip_side == "md" and self.play_pinball_sfx("flipper_r")):
                                            self._last_ambient_sfx_ts = now_ts
                            if ref_src:
                                dedupe_cache = getattr(self, '_ref_alert_dedupe', None)
                                if dedupe_cache is None:
                                    dedupe_cache = {}
                                    self._ref_alert_dedupe = dedupe_cache
                                base_alert_p = clean_path.split('?', 1)[0]
                                dkey = (str(data['ip']), ref_src, base_alert_p, bool(req_is_paid))
                                if (now_ts - dedupe_cache.get(dkey, 0.0)) >= 60.0:
                                    if len(dedupe_cache) > 256:
                                        cutoff_d = now_ts - 120.0
                                        self._ref_alert_dedupe = {k: v for k, v in dedupe_cache.items() if v >= cutoff_d}
                                        dedupe_cache = self._ref_alert_dedupe
                                    dedupe_cache[dkey] = now_ts
                                    import json as _json
                                    with open('/tmp/honeybot_referrals.jsonl', 'a', encoding='utf-8') as rf:
                                        rf.write(_json.dumps({
                                            'ts': round(now_ts, 3),
                                            'src': ref_src,
                                            'path': clean_path,
                                            'paid': bool(req_is_paid),
                                            'live_door': (base_alert_p.rstrip('/') == '/live'),
                                        }) + '\n')
                                        rf.flush()
                    except: pass

                show_line, is_player_hit = self._handle_pinball_turn_hit(data)
                if not show_line:
                    continue
                # Update Logs UI (defer TUI formatting during DOOM fire/scroll after DB + JSONL flush)
                wait_ticks = 0
                while (self._is_stage_frozen() or self._is_hud_scrolling()) and wait_ticks < 120:
                    time.sleep(0.08)
                    wait_ticks += 1
                self.ua_counter[data['ua'].split('/')[0]] += 1
                rich_text = self.format_log_line(data, is_player_hit=is_player_hit)
                if hits > 1: rich_text = Text("\n") + rich_text
                self.call_from_thread(self.write_log, rich_text)

    def _queue_spotlight_tts(self, payload: dict, trig_path: str = SPOTLIGHT_SAY_PATH) -> bool:
        """Atomically drop /tmp/honeybot_spotlight_say.json with anti-spam & orphan-resume guards."""
        import json as _sjson
        if not isinstance(payload, dict) or not payload.get("say"):
            return False
        now_ts, kind = float(payload.get("ts") or time.time()), str(payload.get("kind") or "engage")
        if kind == "resume":
            if os.path.exists(trig_path):
                try:
                    os.unlink(trig_path)
                except OSError:
                    pass
                self._spotlight_tts_engaged = False
                return False
            if not getattr(self, "_spotlight_tts_engaged", False):
                return False
            self._spotlight_tts_engaged = False
        else:
            min_gap = 6.0 if kind == "unlock" else SPOTLIGHT_SAY_COOLDOWN_SEC
            last_ts = float(getattr(self, "_last_spotlight_tts_ts", 0.0))
            if last_ts > 0.0 and (now_ts - last_ts) < min_gap:
                return False
            self._last_spotlight_tts_ts, self._spotlight_tts_engaged = now_ts, True
        try:
            tmp = f"{trig_path}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(_sjson.dumps(payload) + "\n")
            os.replace(tmp, trig_path)
            return True
        except OSError:
            return False

    def _sync_spotlight_hud(self, turn_st: dict = None, trigger_lbl: str = "", flash_card: str = "", tts_evt: dict = None) -> None:
        now_ts = time.time()
        viewers_ok = (getattr(self, "live_viewers", None) or 0) >= 2
        st = turn_st if isinstance(turn_st, dict) else (self._get_pinball_turn_state() if viewers_ok else {})
        spot_on = bool(viewers_ok and _pinball_card and _pinball_card.is_spotlight_active(st, now_ts=now_ts))
        if trigger_lbl:
            self._last_spotlight_event = trigger_lbl
        if spot_on:
            rem_s = max(1, int(round(float(st.get("spotlight_until") or 0.0) - now_ts)))
            muted = int(getattr(self, "_spotlight_muted_hits", 0))
            ev_s = getattr(self, "_last_spotlight_event", "") or f"Player {st.get('player_tag') or 'YOU'} active"
            self._arcade_sticky_live = True
            self._arcade_sticky_note = f"({rem_s}s) {ev_s}" + (f" · {muted} bot hits muted" if muted > 0 else "")
            self.refresh_arcade_bar()
            if not getattr(self, "_spotlight_banner_shown", False):
                self._spotlight_banner_shown = True
                tk_c = flash_card or "SPOTLIGHT ON | YOUR WIRE LIVE"
                self._set_pinball_ticker_flash(tk_c, hold_sec=9.2)
                self._queue_spotlight_tts(tts_evt or build_spotlight_tts_payload("engage", quest_key=str(st.get("last_quest") or ""), points=int(st.get("points") or 100), expires_at=float(st.get("spotlight_until") or 0.0), ticker_card=tk_c, now_ts=now_ts))
                self.write_log(Text(f"\n🎯 [PINBALL SPOTLIGHT · {int(PINBALL_SPOTLIGHT_SEC)}s] Filtering stream to YOUR hits & correlated AI bumpers...", style="bold #ffd700"))
            elif flash_card:
                self._set_pinball_ticker_flash(flash_card, hold_sec=9.0)
                if tts_evt:
                    self._queue_spotlight_tts(tts_evt)
        elif getattr(self, "_spotlight_banner_shown", False):
            self._spotlight_banner_shown = False
            muted = int(getattr(self, "_spotlight_muted_hits", 0))
            self._spotlight_muted_hits = 0
            ev_s = getattr(self, "_last_spotlight_event", "") or "Pinball burst"
            self._arcade_sticky_live = False
            self._arcade_sticky_note = f"LAST PLAY: {ev_s}" + (f" · hid {muted} bot hits" if muted > 0 else "")
            self.refresh_arcade_bar()
            self._set_pinball_ticker_flash("FULL WIRE LIVE", hold_sec=4.6)
            if viewers_ok:
                self._queue_spotlight_tts(build_spotlight_tts_payload("resume", muted_hits=muted, ticker_card="FULL WIRE LIVE", now_ts=now_ts))
            else:
                self._spotlight_tts_engaged = False
                if os.path.exists(SPOTLIGHT_SAY_PATH):
                    try:
                        os.unlink(SPOTLIGHT_SAY_PATH)
                    except OSError:
                        pass
            self.write_log(Text(f"\n🌊 [FISHTANK FULL STREAM] Spotlight burst complete ({f'hid {muted} background hits' if muted else '0 background hits muted'}) — global wire resumed.", style="dim #38bdf8"))

    def _handle_pinball_turn_hit(self, data: dict) -> tuple:
        """Update Pinball Turn unlocks and evaluate Player Spotlight filter when >=2 viewers are live."""
        _reload_pinball_card_if_needed()
        ip_s = str(data.get("ip") or "")
        if not _pinball_card or ip_s.startswith(("127.", "10.", "192.168.")) or (getattr(self, "live_viewers", None) or 0) < 2:
            return True, False
        ts, st_code, ua_s = time.time(), int(data.get("status") or 0), data.get("ua") or ""
        req_m, raw_p, _ = normalize_nginx_request(data.get("request") or "", st_code)
        clean_p, _, _ = parse_tracking_dyes(raw_p)
        is_pir = self.detect_pirate_probe(clean_p, st_code, ua_s, method_str=req_m)
        rag_s, rag_lbl = self.detect_live_rag_agent(ua_s)
        v_rag = rag_s if (rag_s and 200 <= st_code < 300 and clean_p.split("?", 1)[0] not in ("/robots.txt", "/favicon.ico")) else None
        term_s, term_b = self.detect_terminal_action(clean_p, ua_s, data.get("host"), data.get("md"), status_code=st_code, is_pirate=is_pir)
        tip_s, _ = self.detect_tip_action(clean_p, status_code=st_code, accept_str=data.get("accept") or "", is_pirate=is_pir)
        v_tip = tip_s if (tip_s and self.is_verified_tip_intent(clean_p, status_code=st_code, ua_str=ua_s, referrer_str=data.get("referrer") or "", accept_str=data.get("accept") or "", ip_str=ip_s)) else None
        q_key, enroll = classify_pinball_wire_event(
            clean_p, st_code, ua_str=ua_s, is_pirate=is_pir, valid_rag=v_rag, term_src=term_s,
            term_badge=term_b, valid_tip=v_tip, referrer_str=data.get("referrer") or "", is_bot=bool(self.detect_bot_token(ua_s)),
        )
        actor_h, turn_st = self.compute_ip_actor_hash(ip_s), self._get_pinball_turn_state()
        if turn_st and (ts - float(turn_st.get("updated_at") or 0.0)) > PINBALL_IDLE_RESET_SEC:
            turn_st = _pinball_card.init_or_load_turn(reset=True, spotlight_sec=0.0)
        trig_lbl, flash_c, tts_evt = "", "", None
        if q_key or enroll:
            m_t = re.search(r"(?:^|[?&])tag=([A-Za-z0-9]{2,6})", clean_p)
            newly, turn_st = _pinball_card.unlock_quest(
                q_key or "ball_in_play", actor_hash=(actor_h if enroll else ""),
                player_tag=(m_t.group(1).upper() if m_t else ""), spotlight_sec=PINBALL_SPOTLIGHT_SEC,
            )
            self._pinball_turn_cache, pts = turn_st, int(turn_st.get("points") or 100)
            q_titles = {"ai_bumper": "2. AI BUMPER", "loot_or_binge": "3. BRAIN.ZIP", "chat_magic": "4. POP MAX", "drop_coin": "5. TIP COIN"}
            who = f"{rag_lbl} RAG" if (v_rag and not enroll) else f"[{actor_h}]"
            trig_lbl = f"{who} {'unlocked' if newly else 'hit'} {q_titles.get(q_key, '1. SHOW UP')} ({pts} PTS)"
            if newly and q_key in q_titles:
                flash_c = f"QUEST UNLOCKED | {q_titles[q_key]}"
            if newly or not getattr(self, "_spotlight_banner_shown", False):
                tts_evt = build_spotlight_tts_payload(
                    "unlock" if (newly and q_key in q_titles) else "engage",
                    quest_key=(q_key or ""), newly=bool(newly), points=pts, rag_label=(rag_lbl or ""),
                    expires_at=float(turn_st.get("spotlight_until") or 0.0),
                    ticker_card=(f"{flash_c} | SPOTLIGHT ON" if flash_c else "SPOTLIGHT ON | YOUR WIRE LIVE"),
                    now_ts=ts,
                )
            if newly and (ts - getattr(self, "_last_pinball_pop_ts", 0.0)) >= 8.0:
                self._last_pinball_pop_ts = ts
                sfx_arg = "none" if (v_tip or v_rag or term_s) else q_key
                import subprocess as _sp
                _sp.Popen([sys.executable, os.path.abspath(_pinball_card.__file__), "--pop", "9.0", "--wait-clear", "16", "--sfx", sfx_arg], stdin=_sp.DEVNULL, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL, start_new_session=True)
        show_line, is_player_hit = should_display_in_spotlight(turn_st, actor_hash=actor_h, quest_key=q_key, valid_rag=v_rag, bell_src=(v_tip or v_rag or term_s), term_badge=term_b, now_ts=ts)
        if not show_line:
            self._spotlight_muted_hits = int(getattr(self, "_spotlight_muted_hits", 0)) + 1
        if trig_lbl or getattr(self, "_spotlight_banner_shown", False) or _pinball_card.is_spotlight_active(turn_st, now_ts=ts):
            self.call_from_thread(self._sync_spotlight_hud, turn_st, trig_lbl, flash_c, tts_evt)
        return show_line, is_player_hit

    def write_log(self, text):
        """Write the Rich Text object directly to the RichLog widget (buffered during fire, Weebo, or HUD sweep)."""
        if self._is_stage_frozen() or self._is_hud_scrolling():
            self.pending_log_buffer.append(text)
            return
        if getattr(self, "pending_log_buffer", None):
            self.pending_log_buffer.append(text)
            self._flush_fire_hold_queues()
            return
        log = self.query_one(RichLog)
        log.write(text)

    def format_log_line(self, data, is_player_hit: bool = False):
        status = int(data['status'])
        if 200 <= status < 300: status_style = "bold green"
        elif 300 <= status < 400: status_style = "bold white"
        elif 400 <= status < 500: status_style = "bold #ffae42"
        else: status_style = "white on red"

        method, path, proto_badge = normalize_nginx_request(data['request'], status_code=status)
        ua = data['ua']
        is_pirate = self.detect_pirate_probe(path, status, ua, method_str=method)
        _, term_badge = self.detect_terminal_action(
            path, ua, data.get('host'), data.get('md'), status_code=status, is_pirate=is_pirate
        )
        if is_pirate:
            ip_display = Text(f"🏴‍☠️ {self.anonymize_ip(data['ip']).plain}", style="bold bright_white on #8b0000")
        else:
            ip_display = self.anonymize_ip(data['ip'], highlight_player=is_player_hit)

        is_spoof = self.is_spoofed_bot(data.get('ip'), ua)
        is_verified = self.is_verified_bot(data.get('sig'))
        bot_token = self.detect_bot_token(ua)
        if is_verified and bot_token and hasattr(self, "verified_tokens"):
            self.verified_tokens.add(bot_token)
        if is_pirate:
            ua_text = Text(ua.strip(), style="bold red")
            prefix = "🏴‍☠️ "
        else:
            ua_text = self.stylize_agent(ua, is_spoof=is_spoof, is_verified=is_verified, bot_token=bot_token)
            net_info = self.lookup_uncloak_net(data.get('ip'))
            if is_spoof:
                prefix = "🛑 "
            elif is_verified:
                prefix = "🔷 "
            elif bot_token:
                prefix = "🟠 "
            elif "js_confirm.gif" in path or self.is_js_confirmed_ip(data.get('ip')):
                prefix = "👤 "
            elif net_info and net_info.get("cloaked", True):
                prefix = "🎭 "
            else:
                prefix = "👤 "

        # Dynamic styling for the requested path
        if is_pirate:
            path_style = "bold bright_white on #5a0000"
            status_style = "bold bright_yellow on #8b0000"
        else:
            path_style = "blue"
            if "js_confirm.gif" in path:
                prefix = "🪤 " + prefix
                path_style = "black on blue"

        text = Text()
        try:
            time_str = data['time'].split(':')[1:]
            time_str = ":".join(time_str).split(' ')[0]
            text.append(f"[{time_str}] ", style="dim")
        except: text.append("[TIME] ", style="dim")

        domain_label = self.format_host_domain(data.get('host'))
        text.append(f"{domain_label} ", style="bold bright_white")

        text.append(ip_display)
        text.append("  ") # Just space
        if is_pirate:
            text.append("[🏴‍☠️ PIRATE] ", style="bold bright_white on #b00020")
        if proto_badge:
            text.append(f"[{proto_badge}] ", style="bold black on #ffae42")
        if status == 418:
            text.append("[🫖 418:RICKROLLED] ", style="bold black on #ffb300")
        elif is_pirate and status in (301, 302, 307, 308):
            text.append("[↪ HTTP->418] ", style="bold #ffd700 on #5a0000")
        if is_player_hit:
            text.append("[🎯 YOU] ", style="bold black on #ffd700")
        base_clean_p = path.split("?", 1)[0]
        if not is_pirate and 200 <= status < 300:
            if base_clean_p in ("/brain.zip", "/book.zip"):
                text.append("[📦 BRAIN.ZIP] ", style="bold black on #34d399")
            elif not bot_token and (base_clean_p.startswith("/stories") or base_clean_p.endswith("/podcast.xml") or (base_clean_p.startswith("/audio/") and base_clean_p.endswith(".mp3"))):
                text.append("[🎧 AUDIO:BINGE] ", style="bold black on #38bdf8")
        if data.get('md') == '1':
            text.append("[RFC9110:MD] ", style="bold black on green")
        if term_badge:
            text.append(f"[{term_badge}] ", style="bold black on bright_green")
        _, tip_badge = self.detect_tip_action(
            path, status_code=status, accept_str=data.get('accept') or '', is_pirate=is_pirate
        )
        if tip_badge:
            if self.is_verified_tip_intent(
                path, status_code=status, ua_str=ua, referrer_str=data.get('referrer') or '', accept_str=data.get('accept') or '', ip_str=data.get('ip') or '', record_sweep=False
            ):
                text.append(f"[{tip_badge}] ", style="bold black on #ffd700")
            else:
                prefetch_lbl = tip_badge.replace("🪙 AGENT-TIP:", "🔎 TIP-PREFETCH:").replace("🪙 TIP:", "🔎 TIP-PREFETCH:")
                text.append(f"[{prefetch_lbl}] ", style="dim #94a3b8")
        _, rag_label = self.detect_live_rag_agent(ua)
        if rag_label:
            text.append(f"[🔔 RAG:{rag_label}] ", style="bold black on bright_yellow")
        _, norm_dye, path_is_paid = parse_tracking_dyes(path)
        if not is_pirate and path.split("?", 1)[0].rstrip("/") == "/live":
            text.append("[🔴 LIVE] ", style="bold bright_white on #b91c1c")
        if not is_pirate and path_is_paid:
            text.append("[💰 PAID] ", style="bold black on #fbbf24")
        m_can = re.search(r"(?:^|[?&])canary=([a-z0-9_-]{2,24})", path, re.IGNORECASE)
        if m_can:
            text.append(f"[🎯 CANARY:{m_can.group(1).upper()}] ", style="bold bright_white on #be123c")
        probe_ref_path = f"{path} {norm_dye}" if norm_dye else path
        for ref_tag, ref_label in (
            ("src=youtube", "YOUTUBE"),
            ("src=linkedin", "LINKEDIN"),
            ("src=fb", "FACEBOOK"),
            ("src=facebook", "FACEBOOK"),
            ("src=x", "X.COM"),
            ("src=twitter", "X.COM"),
            ("src=discord", "DISCORD"),
            ("/discord", "DISCORD"),
            ("src=rfc9110", "RFC9110"),
        ):
            if ref_tag in probe_ref_path:
                text.append(f"[REF:{ref_label}] ", style="bold white on magenta")
                break
        if not is_pirate:
            ext_ref = normalize_external_referrer(data.get('referrer'), path)
            if ext_ref and not ext_ref[0].startswith("src:"):
                text.append(f"[EXT:{ext_ref[1]}] ", style="bold black on bright_cyan")
        text.append(f"{method:4} ", style="bold")
        text.append(f"{parse_tracking_dyes(path)[0]} ", style=path_style)
        text.append(f"[{status}] ", style=status_style)
        text.append("  ") # Just space
        
        # 3. Append the prefix
        text.append(prefix)
        
        # 4. Append the already-styled UA text
        text.append(ua_text)
        
        return text


if __name__ == "__main__":
    app = SonarApp()
    app.run()
