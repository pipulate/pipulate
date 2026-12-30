#!/usr/bin/env python3
"""YouTube Live watcher, allowlisted chat airlock, chimes, and presence loop for Pipulate Prime."""

import hashlib
import json
import math
import os
import secrets
import shlex
import subprocess
import time
import re
import sys
from datetime import datetime
from pathlib import Path

sys.modules.setdefault("yt_watch", sys.modules[__name__])
sys.modules.setdefault("scripts.articles.yt_watch", sys.modules[__name__])
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

CONFIG_DIR = Path.home() / ".config" / "pipulate"
HONEYBOT_SSH_HOST = os.environ.get("PIPULATE_HONEYBOT_HOST", "honeybot")
YT_VIEWER_ALERT_MIN = int(os.environ.get("PIPULATE_YT_VIEWER_MIN", "2"))
YT_VIEWER_CLEAR_MAX = int(os.environ.get("PIPULATE_YT_CLEAR_MAX", "1"))
YT_VIEWER_ALERT_DWELL = int(os.environ.get("PIPULATE_YT_VIEWER_DWELL", "60"))
YT_VIEWER_ALERT_COOLDOWN = int(os.environ.get("PIPULATE_YT_VIEWER_COOLDOWN", "300"))
YT_VIEWER_FAST_POLL = int(os.environ.get("PIPULATE_YT_FAST_POLL", "5"))
YT_WEEBO_CLOBBER_GUARD = int(os.environ.get("PIPULATE_YT_WEEBO_GUARD", "240"))
YT_PINBALL_ARRIVE_DELAY_SEC = int(os.environ.get("PIPULATE_YT_PINBALL_DELAY", "75"))
YT_MAX_ARRIVE_DELAY_SEC = int(os.environ.get("PIPULATE_YT_MAX_DELAY", "240"))
DISCORD_INVITE_CODE = os.environ.get("PIPULATE_DISCORD_INVITE", "YVsBnxuHBt")
DISCORD_FOUNDING_GOAL = int(os.environ.get("PIPULATE_DISCORD_GOAL", "1000"))
DEFAULT_TARGETS = {"1": {"path": str(Path.home() / "repos" / "trimnoir" / "_posts")}}


def _common_mod():
    for name in ("common", "scripts.articles.common", "__main__"):
        mod = sys.modules.get(name)
        if mod is not None and hasattr(mod, "load_targets") and hasattr(mod, "read_article_id"):
            return mod
    import common as mod
    return mod


def load_targets():
    return _common_mod().load_targets()


def load_keys_dict():
    return _common_mod().load_keys_dict()


def read_article_id(md_path):
    return _common_mod().read_article_id(md_path)


VAULT_ENV_FILE = CONFIG_DIR / ".env"
YTWATCH_STATE_FILE = CONFIG_DIR / "ytwatch_state.json"
HONEYBOT_VIEWERS_FILE = "/tmp/honeybot_viewers.json"
DEFAULT_YT_LIVE_URL = "https://www.youtube.com/@MikeLevin/live"
HONEYBOT_SSH_MUX_SOCK = f"/tmp/pipulate-hb-mux-{getattr(os, 'getuid', lambda: 0)()}"


def _hb_ssh_args(connect_timeout: int = 4) -> list[str]:
    """Return SSH argv with persistent ControlMaster multiplexing (~20ms warm vs ~180ms cold)."""
    return [
        "ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={int(connect_timeout)}",
        "-o", "ControlMaster=auto", "-o", f"ControlPath={HONEYBOT_SSH_MUX_SOCK}",
        "-o", "ControlPersist=300", HONEYBOT_SSH_HOST,
    ]


def _count_jukebox_posts(target_key="1") -> int:
    """Return total count N of dated Jukebox-addressable posts (1..N) in target 1."""
    try:
        targets = load_targets()
        tcfg = targets.get(str(target_key), targets.get("1", DEFAULT_TARGETS["1"]))
        pdir = Path(tcfg["path"]).expanduser()
        if not pdir.is_dir():
            return 0
        dated = sorted(fn for fn in os.listdir(pdir) if re.match(r"^\d{4}-\d{2}-\d{2}-.+\.(?:md|markdown)$", fn))
        if not dated:
            return 0
        sig = (str(pdir), pdir.stat().st_mtime_ns, len(dated), (pdir / dated[-1]).stat().st_size)
        memo = getattr(_count_jukebox_posts, "_memo", None)
        if memo and memo[0] == sig:
            return memo[1]
        high = max([len(dated), *(read_article_id(pdir / fn) or 0 for fn in dated)])
        _count_jukebox_posts._memo = (sig, high)
        return high
    except Exception:
        return 0


def _get_playable_story_ids(target_key="1") -> list[int]:
    """Return newest-first list of playable Norma-converted `_posts/_abstracts` Story IDs (excluding 911)."""
    try:
        targets = load_targets()
        tcfg = targets.get(str(target_key), targets.get("1", DEFAULT_TARGETS["1"]))
        pdir = Path(tcfg["path"]).expanduser()
        hb_dir = str(Path(__file__).resolve().parents[2] / "remotes" / "honeybot" / "scripts")
        if hb_dir not in sys.path:
            sys.path.insert(0, hb_dir)
        import content_loader as _cl
        return [int(x) for x in _cl.get_jukebox_playable_ids(posts_dir=pdir) if int(x) > 0 and int(x) != 911]
    except Exception:
        return []


def _build_viewer_payload(viewers, video_id="", peak=0, discord_members=None) -> dict:
    """Build /tmp/honeybot_viewers.json payload carrying viewers, Founding-1,000 spots_left, and playable jukebox_ids."""
    import time
    v_cnt = max(0, int(viewers or 0))
    p_cnt = max(v_cnt, int(peak or 0))
    dm = discord_members if discord_members is not None else _load_ytwatch_state().get("discord_members")
    dm_int = int(dm) if dm is not None else None
    spots = max(0, DISCORD_FOUNDING_GOAL - dm_int) if dm_int is not None else None
    jb_ids = _get_playable_story_ids()
    jb_max = max(jb_ids) if jb_ids else _count_jukebox_posts()
    return {
        "viewers": v_cnt,
        "peak": p_cnt,
        "running": True,
        "video_id": str(video_id or ""),
        "discord_members": dm_int,
        "spots_left": spots,
        "jukebox_ids": jb_ids,
        "jukebox_max": jb_max if jb_max > 0 else None,
        "updated_at": int(time.time()),
    }


def _viewer_payload_shell_cmd(viewers, video_id="", peak=0, discord_members=None):
    """Return a shell snippet that atomically writes /tmp/honeybot_viewers.json on Honeybot."""
    payload_str = json.dumps(_build_viewer_payload(viewers, video_id=video_id, peak=peak, discord_members=discord_members))
    return f"printf '%s\\n' {payload_str!r} > {HONEYBOT_VIEWERS_FILE}.tmp && mv {HONEYBOT_VIEWERS_FILE}.tmp {HONEYBOT_VIEWERS_FILE}"


def _sync_honeybot_viewers(viewers, running=True, video_id="", peak=0, push_remote=True, discord_members=None):
    """Sync ytwatch viewer count + scarcity/Jukebox metadata to local /tmp/honeybot_viewers.json, tmux, and Honeybot."""
    import subprocess
    v_cnt = max(0, int(viewers or 0))
    p_cnt = max(v_cnt, int(peak or 0))
    v_word = "Viewer" if v_cnt == 1 else "Viewers"
    peak_tag = f" (Peak: {p_cnt})" if p_cnt > 0 else ""
    local_p = Path(HONEYBOT_VIEWERS_FILE)
    try:
        if running:
            payload = _build_viewer_payload(v_cnt, video_id=video_id, peak=p_cnt, discord_members=discord_members)
            tmp_p = local_p.with_suffix(".tmp")
            tmp_p.write_text(json.dumps(payload) + "\n", encoding="utf-8")
            tmp_p.replace(local_p)
        else:
            local_p.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        has_tmux = subprocess.run(
            ["tmux", "has-session", "-t", "ytwatch"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode == 0
        if has_tmux and running:
            for opt, val in (
                ("status-left-length", "44"),
                ("status-left", f" 🔭 YTWATCH LIVE (👀 {v_cnt}{peak_tag}) "),
                ("set-titles", "on"),
                ("set-titles-string", f"👀 {v_cnt} {v_word}{peak_tag} — A.I. Fishtank Story-Time"),
            ):
                subprocess.run(
                    ["tmux", "set-option", "-t", "ytwatch", opt, val],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
    except Exception:
        pass
    if not push_remote:
        return
    try:
        remote_cmd = (
            _viewer_payload_shell_cmd(v_cnt, video_id=video_id, peak=p_cnt)
            if running
            else f"rm -f {HONEYBOT_VIEWERS_FILE} {HONEYBOT_VIEWERS_FILE}.tmp"
        )
        subprocess.run(
            [*_hb_ssh_args(4), remote_cmd],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=6,
            check=False,
        )
    except Exception:
        pass


def _load_vault_env():
    """Read key=value pairs from ~/.config/pipulate/.env without exposing values."""
    pairs = {}
    env_file = Path(os.environ["PIPULATE_DOTENV"]).expanduser() if os.environ.get("PIPULATE_DOTENV", "").strip() else VAULT_ENV_FILE
    if not env_file.is_file():
        return pairs
    try:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            if k.lower().startswith("export "):
                k = k[7:].strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            if k:
                pairs[k] = v
    except OSError:
        pass
    return pairs


def _get_vault_var(name, default=""):
    """Read live ~/.config/pipulate/.env first (beating stale shell/tmux exports), then os.environ."""
    vault_val = _load_vault_env().get(name)
    if vault_val is not None and str(vault_val).strip() != "":
        return str(vault_val).strip()
    env_val = os.environ.get(name)
    return str(env_val).strip() if (env_val is not None and str(env_val).strip() != "") else default


def _save_vault_var(name, value):
    """Upsert name=value into ~/.config/pipulate/.env (mode 0600)."""
    env_file = Path(os.environ["PIPULATE_DOTENV"]).expanduser() if os.environ.get("PIPULATE_DOTENV", "").strip() else VAULT_ENV_FILE
    env_file.parent.mkdir(parents=True, exist_ok=True)
    if not env_file.exists():
        env_file.touch(mode=0o600)
    os.chmod(env_file, 0o600)
    raw_lines = env_file.read_text(encoding="utf-8").splitlines() if env_file.is_file() else []
    escaped = str(value).replace("'", "'\\''")
    rendered = f"{name}='{escaped}'"
    lines, replaced = [], False
    for line in raw_lines:
        lhs = line.split("=", 1)[0].strip()
        if lhs.lower().startswith("export "):
            lhs = lhs[7:].strip()
        if lhs == name:
            if not replaced:
                lines.append(rendered)
                replaced = True
            continue
        lines.append(line)
    if not replaced:
        lines.append(rendered)
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[name] = str(value)


def send_ntfy_notification(
    message,
    title="Honeybot Live",
    priority="default",
    tags="tv",
    topic=None,
    init_topic=False,
    dry_run=False,
):
    """Send a push notification via ntfy.sh (LAN outbound HTTPS POST, zero deps)."""
    import secrets
    import urllib.error
    import urllib.request
    resolved_topic = (topic or _get_vault_var("PIPULATE_NTFY_TOPIC")).strip()
    if init_topic and not resolved_topic:
        resolved_topic = f"pipulate-hb-{secrets.token_hex(8)}"
        _save_vault_var("PIPULATE_NTFY_TOPIC", resolved_topic)
        print(f"🔑 Minted PIPULATE_NTFY_TOPIC in {VAULT_ENV_FILE} (0600)")
        print(f"📲 Subscribe in the ntfy phone app to topic: {resolved_topic}")
        print(f"   (or open https://ntfy.sh/{resolved_topic})")
    body = (message or "").strip() or "Ping from Pipulate Prime"
    if dry_run:
        topic_state = "configured" if resolved_topic else "unconfigured (pass --init to mint)"
        print(f"📡 [DRY RUN] ntfy push: topic={topic_state} | title={title!r} | priority={priority} | body={body!r}")
        return 0
    if not resolved_topic:
        print("⚠️ No PIPULATE_NTFY_TOPIC configured in ~/.config/pipulate/.env.")
        print("   Mint one and send a test push with:  ytping --init 'Hello from Pipulate Prime'")
        return 1
    url = f"https://ntfy.sh/{resolved_topic}"
    safe_title = title.encode("ascii", errors="ignore").decode("ascii").strip() or "Honeybot Live"
    req = urllib.request.Request(
        url,
        data=body.encode("utf-8"),
        headers={
            "Title": safe_title,
            "Priority": str(priority or "default"),
            "Tags": str(tags or "tv"),
            "User-Agent": "pipulate-ytping/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            status = getattr(resp, "status", 200)
        masked = resolved_topic[:15] + "..." if len(resolved_topic) > 18 else resolved_topic
        print(f"🔔 Sent ntfy push (HTTP {status} -> {masked}): [{title}] {body}")
        return 0
    except urllib.error.URLError as exc:
        print(f"❌ ntfy push failed: {exc}")
        return 1


def _extract_yt_json(html_text, marker):
    """Extract balanced JSON object following marker using JSONDecoder.raw_decode."""
    idx = html_text.find(marker)
    if idx < 0:
        return {}
    brace = html_text.find("{", idx + len(marker))
    if brace < 0:
        return {}
    try:
        obj, _ = json.JSONDecoder().raw_decode(html_text, brace)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _walk_dicts(node):
    """Iterative depth-first walk yielding every dict inside a parsed JSON tree."""
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            for val in cur.values():
                if isinstance(val, (dict, list)):
                    stack.append(val)
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append(item)


_YTWATCH_RESERVED_ACTIONS = {
    "start", "stop", "status", "restart", "daemon", "kill",
    "attach", "log", "logs", "tail", "tmux", "reset", "reset-peak",
    "chime", "clear", "clear-max", "dwell", "greet",
    "quiet", "mute", "unmute", "party", "help",
}


YT_CHAT_CMD_COOLDOWN = int(os.environ.get("PIPULATE_YT_CHAT_COOLDOWN", "45"))
YT_CHAT_OPTICS_ASK_COOLDOWN = int(os.environ.get("PIPULATE_YT_OPTICS_ASK_COOLDOWN", "8"))
YT_CHAT_OPTICS_PENDING_TTL = 180.0
YT_CHAT_RESTART_COOLDOWN = int(os.environ.get("PIPULATE_YT_RESTART_COOLDOWN", "90"))
_CHAT_OPTICS_RE = re.compile(r"^[!/]?#?911[!?.\s]*$", re.IGNORECASE)
_CHAT_OPTICS_ARG_RE = re.compile(r"^[!/]?#?911(?:\s*[:=]\s*|\s+)(\S+)[!?.\s]*$", re.IGNORECASE)
_CHAT_BARE_DOMAIN_RE = re.compile(
    r"^(?:https?://)?([A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+)(?:/\S*)?[!?.\s]*$"
)
_pending_optics_prompts: dict[str, float] = {}
_CHAT_JOURNAL_RE = re.compile(r"^[!/]?(?:type\s*:?\s*)?journal[!?.\s]*$", re.IGNORECASE)
_CHAT_MAX_RE = re.compile(r"^[!/]?(?:type\s*:?\s*)?max(?:\s+headroom)?[!?.\s]*$", re.IGNORECASE)
_CHAT_PINBALL_RE = re.compile(r"^[!/]?(?:type\s*:?\s*)?(?:pinball|quests?|score|card|checklist)[!?.\s]*$", re.IGNORECASE)
_CHAT_MENU_RE = re.compile(r"^[!/]?(?:type\s*:?\s*)?menu[!?.\s]*$", re.IGNORECASE)
_CHAT_RESTART_RE = re.compile(r"^[!/]?(?:type\s*:?\s*)?(?:restart|rewind|replay|beginning)[!?.\s]*$", re.IGNORECASE)
_CHAT_STORY_NUM_RE = re.compile(r"^[!/]?(?:(?:story|play|jukebox)\s+)?#?([1-9]\d{0,4})$", re.IGNORECASE)
_CHAT_TEAPOT_RE = re.compile(r"^[!/]?#?418[!?.\s]*$", re.IGNORECASE)
_CHAT_TAG_RE = re.compile(r"^[!/]?tag(?:\s*[:=]?\s*|\s+)([A-Za-z0-9]{2,3})[!?.\s]*$", re.IGNORECASE)
ARCADE_LEDGER_FILE = CONFIG_DIR / "arcade_leaderboard.json"
HONEYBOT_LEADERBOARD_FILE = "/tmp/honeybot_leaderboard.json"
ARCADE_BLOCKED_TAGS = frozenset({"ASS", "CUM", "DIK", "FAG", "FCK", "FUC", "FUK", "KKK", "NIG", "PIS", "SEX", "SHT", "TIT", "WTF"})
ARCADE_BASE_POINTS = {"jukebox": 100, "optics": 150, "journal": 150, "max": 150, "pinball": 25, "menu": 25, "restart": 25, "teapot": 418}
_last_chat_cmd_ts = 0.0
_last_chat_cmd_by_kind: dict[str, float] = {}

def _read_json_dict(path_obj: Path) -> dict:
    try:
        return json.loads(path_obj.read_text(encoding="utf-8")) if path_obj.is_file() else {}
    except Exception:
        return {}

def sanitize_arcade_tag(raw_text: str, fallback: str = "PLY") -> str:
    clean = re.sub(r"[^A-Z0-9]", "", str(raw_text or "").lstrip("@").upper())
    tag = clean[:3].ljust(3, "X") if (clean and clean not in ("VIEWER", "ANONYMOUS", "UNKNOWN")) else fallback
    return "ACE" if tag in ARCADE_BLOCKED_TAGS else tag

def _arcade_player_id(author_cid: str = "", author: str = "", persist_salt: bool = True) -> str:
    ident = str(author_cid or "").strip() or re.sub(r"\s+", "", str(author or "").strip().lower())
    if not ident:
        return ""
    salt = _get_vault_var("PIPULATE_ARCADE_SALT")
    if not salt:
        salt = secrets.token_hex(16) if persist_salt else "pipulate-arcade-probe"
        if persist_salt:
            _save_vault_var("PIPULATE_ARCADE_SALT", salt)
    return hashlib.blake2s(ident.encode("utf-8"), key=salt.encode("utf-8"), digest_size=6).hexdigest()

def get_active_sawtooth_multiplier(presence=None) -> int:
    pm = _active_presence_machine if presence is None else presence
    if pm is None or getattr(pm, "in_ground", True) is not False:
        return 1
    d = pm.to_dict() if hasattr(pm, "to_dict") else {}
    el, bw = float(d.get("elapsed_sec") or 0.0), max(1.0, float(d.get("base_dwell_sec") or 60.0))
    return int(d["step"]) if int(d.get("step") or 0) > 0 else ((int(math.log2(el / bw)) + 1) if el >= bw else 1)

def build_arcade_leaderboard_snapshot(ledger: dict | None = None, today_s: str = "", saw_mult: int | None = None) -> dict:
    day, ld = (today_s or datetime.now().strftime("%Y-%m-%d")), (_read_json_dict(ARCADE_LEDGER_FILE) if ledger is None else ledger)
    pls = list((ld.get("players") or {}).values())
    d_rows = sorted([p for p in pls if p.get("daily_day") == day], key=lambda r: (-int(r.get("daily_pts") or 0), -int(r.get("total_pts") or 0), -int(r.get("updated_at") or 0)))
    a_rows = sorted([p for p in pls if int(p.get("total_pts") or 0) > 0], key=lambda r: (-int(r.get("total_pts") or 0), -int(r.get("updated_at") or 0)))
    d_top = [{"rank": i + 1, "tag": r["tag"], "pts": int(r.get("daily_pts") or 0), "total_pts": int(r.get("total_pts") or 0), "last_cmd": r.get("last_cmd", "")} for i, r in enumerate(d_rows[:5])]
    return {"day": day, "sawtooth_mult": int(saw_mult or get_active_sawtooth_multiplier()), "leader": d_top[0] if d_top else None, "daily_top": d_top, "all_time_top": [{"rank": i + 1, "tag": r["tag"], "pts": int(r.get("total_pts") or 0)} for i, r in enumerate(a_rows[:5])], "total_coins": sum(int(p.get("coins") or 0) for p in pls), "updated_at": int(time.time())}

def _sync_honeybot_leaderboard(snap: dict | None = None, dry_run: bool = False) -> dict:
    payload = snap or build_arcade_leaderboard_snapshot()
    raw = json.dumps(payload, separators=(",", ":"))
    try:
        Path(f"{HONEYBOT_LEADERBOARD_FILE}.tmp").write_text(raw + "\n", encoding="utf-8")
        Path(f"{HONEYBOT_LEADERBOARD_FILE}.tmp").replace(HONEYBOT_LEADERBOARD_FILE)
    except OSError:
        pass
    if not dry_run:
        rmt = f"printf '%s\\n' {shlex.quote(raw)} > {HONEYBOT_LEADERBOARD_FILE}.tmp && mv {HONEYBOT_LEADERBOARD_FILE}.tmp {HONEYBOT_LEADERBOARD_FILE}"
        subprocess.Popen([*_hb_ssh_args(4), rmt], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return payload

def record_arcade_chat_action(msg: dict, parsed_cmd, saw_mult: int | None = None, now_ts: float | None = None, push_remote: bool = True, ledger_path: Path | None = None) -> dict | None:
    pid = _arcade_player_id((msg or {}).get("author_channel_id", ""), (msg or {}).get("author", ""), persist_salt=(ledger_path is None)) if parsed_cmd else ""
    if not pid:
        return None
    eff_ts, lp = int(now_ts if now_ts is not None else time.time()), Path(ledger_path or ARCADE_LEDGER_FILE)
    day, ld = datetime.fromtimestamp(eff_ts).strftime("%Y-%m-%d"), _read_json_dict(lp)
    rec = ld.setdefault("players", {}).setdefault(pid, {"tag": sanitize_arcade_tag(msg.get("author", "")), "daily_pts": 0, "total_pts": 0, "daily_day": day, "teapot_day": "", "coins": 0, "last_cmd": "", "updated_at": eff_ts})
    if rec.get("daily_day") != day:
        rec["daily_pts"], rec["daily_day"] = 0, day
    mult, (kind, arg) = max(1, int(saw_mult if saw_mult is not None else get_active_sawtooth_multiplier())), parsed_cmd
    if kind == "tag":
        rec["tag"], pts, lbl = sanitize_arcade_tag(str(arg or ""), fallback=rec["tag"]), 0, f"TAG:{sanitize_arcade_tag(str(arg or ''), fallback=rec['tag'])}"
    else:
        raw_base = 25 if (kind == "optics" and not arg) else ARCADE_BASE_POINTS.get(kind, 0)
        base = 0 if (kind == "teapot" and rec.get("teapot_day") == day) else raw_base
        rec["teapot_day"] = day if kind == "teapot" else rec.get("teapot_day", "")
        pts = base * mult
        rec["daily_pts"], rec["total_pts"] = int(rec.get("daily_pts") or 0) + pts, int(rec.get("total_pts") or 0) + pts
        rec["coins"] = int(rec.get("coins") or 0) + (1 if kind == "jukebox" else 0)
        lbl = f"#{int(arg)}" if kind == "jukebox" else ("911" if kind == "optics" else ("418" if kind == "teapot" else kind.upper()))
    rec["last_cmd"], rec["updated_at"], ld["day"] = lbl, eff_ts, day
    lp.parent.mkdir(parents=True, exist_ok=True)
    lp.with_suffix(".tmp").write_text(json.dumps(ld, indent=2) + "\n", encoding="utf-8")
    lp.with_suffix(".tmp").replace(lp)
    snap = build_arcade_leaderboard_snapshot(ld, today_s=day, saw_mult=mult)
    if push_remote:
        _sync_honeybot_leaderboard(snap)
    if ledger_path is None:
        print(f"[{_ytlog_ts()}] 🕹️ [ARCADE] {rec['tag']} +{pts} pts (x{mult}) -> {rec['daily_pts']} pts [{lbl}]", flush=True)
    return {"tag": rec["tag"], "pts_added": pts, "daily_pts": rec["daily_pts"], "mult": mult, "snapshot": snap}


def parse_allowlisted_chat_command(raw_text: str, playable_ids=None, pending_optics: bool = False):
    """Strict LAN allowlist parser for YouTube chat (# § SENSE FROM THE LAN, NEVER THE DMZ)."""
    s = (raw_text or "").strip()
    if not s or len(s) > 96:
        return None
    if _CHAT_OPTICS_RE.match(s):
        return ("optics", None)
    if m_opt := _CHAT_OPTICS_ARG_RE.match(s):
        return ("optics", m_opt.group(1))
    if pending_optics and len(s) <= 80 and (m_dom := _CHAT_BARE_DOMAIN_RE.match(s)):
        return ("optics", m_dom.group(1))
    if len(s) > 24:
        return None
    if _CHAT_JOURNAL_RE.match(s):
        return ("journal", None)
    if _CHAT_MAX_RE.match(s):
        return ("max", None)
    if _CHAT_PINBALL_RE.match(s):
        return ("pinball", None)
    if _CHAT_MENU_RE.match(s):
        return ("menu", None)
    if _CHAT_RESTART_RE.match(s):
        return ("restart", None)
    if _CHAT_TEAPOT_RE.match(s):
        return ("teapot", 418)
    if m_tag := _CHAT_TAG_RE.match(s):
        return ("tag", sanitize_arcade_tag(m_tag.group(1)))
    m_num = _CHAT_STORY_NUM_RE.match(s)
    if m_num:
        story_id = int(m_num.group(1))
        if story_id == 911:
            return ("optics", None)
        if story_id == 418:
            return ("teapot", 418)
        allowed = set(_get_playable_story_ids() if playable_ids is None else playable_ids)
        if story_id in allowed:
            return ("jukebox", story_id)
    return None


def sync_honeybot_pinball_turn(
    event: str, player_tag: str = "", chat_kind: str = "", pop_card: bool = True,
    greet_fired: bool = False, dry_run: bool = False,
) -> dict:
    """Sync Pinball Turn arrival, ground-state Spotlight relax, or chat quest/tag unlocks to Honeybot."""
    ev = (event or "").strip().lower()
    pc_rmt = "python3 ~/www/mikelev.in/scripts/pinball_card.py"
    tag_clean = re.sub(r"[^A-Z0-9]", "", (player_tag or "").upper())[:6]
    tag_flag = f" --tag {shlex.quote(tag_clean)}" if tag_clean else ""
    delayed_sec = 0.0
    if ev == "ground":
        rmt_cmd = f"{pc_rmt} --relax >/dev/null 2>&1"
    elif ev == "reset":
        rmt_cmd = f"{pc_rmt} --reset{tag_flag} >/dev/null 2>&1"
    elif ev == "arrive_pop":
        fresh_chk = 'python3 -c \'import json; d=json.load(open("/tmp/honeybot_pinball_turn.json")); raise SystemExit(0 if len(d.get("unlocked") or {})<=1 and not d.get("relaxed") else 1)\' 2>/dev/null'
        delayed_sec = 0.8 if greet_fired else 0.0
        wait_cap = 22 if greet_fired else 16
        rmt_cmd = (
            f"({fresh_chk} && sleep {delayed_sec:g} && {pc_rmt} --pop 9.5 --wait-clear {wait_cap} --sfx quest_1_show_up) >/dev/null 2>&1 &"
            if greet_fired
            else f"{fresh_chk} && {pc_rmt} --pop 9.5 --wait-clear {wait_cap} --sfx quest_1_show_up >/dev/null 2>&1"
        )
    elif ev == "arrive":
        wait_stage = bool(greet_fired or (not pop_card))
        delayed_sec = 2.0 if not pop_card else (0.8 if greet_fired else 0.0)
        wait_cap = 30 if not pop_card else 22
        rmt_cmd = (
            f"{pc_rmt} --reset{tag_flag} >/dev/null 2>&1; (sleep {delayed_sec:g} && {pc_rmt} --pop 9.5 --wait-clear {wait_cap} --sfx quest_1_show_up) >/dev/null 2>&1 &"
            if wait_stage
            else f"{pc_rmt} --reset{tag_flag} --pop 9.5 --wait-clear 16 --sfx auto_arrive >/dev/null 2>&1"
        )
    elif ev == "chat":
        ck = (chat_kind or "").strip().lower()
        if ck in ("pinball", "tag"):
            rmt_cmd = f"{pc_rmt} --unlock chat_magic{tag_flag} --pop 9.5 --wait-clear 16 --sfx {'flipper' if ck == 'pinball' else 'quest_4_pop_max'} >/dev/null 2>&1"
        elif ck == "max":
            delayed_sec = 2.5
            rmt_cmd = f"{pc_rmt}{tag_flag} >/dev/null 2>&1; (sleep 2.5 && {pc_rmt} --unlock chat_magic{tag_flag} --pop 9.5 --pop-if-new --wait-clear 25 --sfx quest_4_pop_max) >/dev/null 2>&1 &"
        elif ck in ("jukebox", "restart"):
            rmt_cmd = f"{pc_rmt} --unlock chat_magic{tag_flag} --pop 8.5 --pop-if-new --wait-clear 16 >/dev/null 2>&1"
        else:
            rmt_cmd = f"{pc_rmt} --unlock chat_magic{tag_flag} >/dev/null 2>&1"
    else:
        return {"ok": False, "error": f"unknown_event:{ev}"}
    if dry_run:
        return {"ok": True, "dry_run": True, "event": ev, "cmd": rmt_cmd, "delayed_sec": delayed_sec}
    subprocess.Popen([*_hb_ssh_args(4), rmt_cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "event": ev, "cmd": rmt_cmd, "delayed_sec": delayed_sec}


def _actuate_allowlisted_chat_command(parsed_cmd, dry_run: bool = False, dj_tag: str = "") -> bool:
    """Dispatch a validated ('optics'|'journal'|'max'|'pinball'|'menu'|'jukebox', arg) tuple to Honeybot."""
    global _last_chat_cmd_ts, _last_weebo_trigger_ts, _armed_pinball_due_ts, _armed_weebo_due_ts
    import subprocess
    import time
    if not parsed_cmd:
        return False
    kind, arg = parsed_cmd
    if kind == "jukebox":
        playable = set(_get_playable_story_ids())
        if int(arg) == 911 or int(arg) not in playable:
            print(f"[{_ytlog_ts()}] ⚠️ [CHAT STORY] Story #{int(arg)} is not in playable _abstracts ({sorted(playable, reverse=True)[:8]})", flush=True)
            return False
    od_mod = None
    if kind == "optics" and arg:
        repo_r = str(Path(__file__).resolve().parents[2])
        if repo_r not in sys.path:
            sys.path.insert(0, repo_r)
        import scripts.optics_deed as od_mod
        clean_dom, dom_err = od_mod.validate_public_optics_domain(str(arg))
        if dom_err or not clean_dom:
            print(f"[{_ytlog_ts()}] 🛡️ [CHAT OPTICS FILTER] Ignored invalid/blocked 911 target ({dom_err})", flush=True)
            return False
        arg = clean_dom
    now_ts = time.time()
    cd_key = "optics_ask" if (kind == "optics" and not arg) else kind
    cooldown_s = (
        5 if kind == "tag"
        else 8 if kind == "pinball"
        else YT_CHAT_OPTICS_ASK_COOLDOWN if cd_key == "optics_ask"
        else YT_CHAT_RESTART_COOLDOWN if kind == "restart"
        else YT_CHAT_CMD_COOLDOWN
    )
    last_kind_ts = float(_last_chat_cmd_by_kind.get(cd_key) or 0.0)
    if not dry_run and last_kind_ts > 0 and (now_ts - last_kind_ts) < cooldown_s:
        rem = int(cooldown_s - (now_ts - last_kind_ts))
        print(f"[{_ytlog_ts()}] 🛡️ [CHAT TRIGGER COOLDOWN] Holding {cd_key} ({rem}s remaining)", flush=True)
        return False
    if kind == "optics":
        remote_cmd = "python3 ~/www/mikelev.in/scripts/stream.py --bead optics >/dev/null 2>&1" if arg else ""
    elif kind == "journal":
        slot_json = json.dumps({"state": "waiting", "demo": "vim", "source": "chat", "dj_tag": str(dj_tag or ""), "requested_at": round(now_ts, 3)})
        remote_cmd = (
            f"printf '%s\\n' {shlex.quote(slot_json)} > /tmp/honeybot_optics_slot.json.tmp && "
            "mv /tmp/honeybot_optics_slot.json.tmp /tmp/honeybot_optics_slot.json"
        )
    elif kind == "menu":
        remote_cmd = "python3 ~/www/mikelev.in/scripts/stream.py --bead menu >/dev/null 2>&1"
    elif kind == "restart":
        rs_json = json.dumps({"action": "restart", "ts": int(now_ts)})
        remote_cmd = (
            f"printf '%s\\n' {rs_json!r} > ~/www/mikelev.in/.restart_request.tmp && "
            "mv ~/www/mikelev.in/.restart_request.tmp ~/www/mikelev.in/.restart_request"
        )
    elif kind == "jukebox":
        jb_json = json.dumps({"index": int(arg), "ts": int(now_ts), **({"dj_tag": dj_tag} if dj_tag else {})})
        remote_cmd = f"printf '%s\\n' {jb_json!r} > ~/www/mikelev.in/.jukebox_request.tmp && mv ~/www/mikelev.in/.jukebox_request.tmp ~/www/mikelev.in/.jukebox_request"
    elif kind == "teapot":
        remote_cmd = "python3 ~/www/mikelev.in/scripts/stream.py --bead rickroll >/dev/null 2>&1"
    elif kind in ("tag", "max", "pinball"):
        remote_cmd = ""
    else:
        return False
    if dry_run:
        return True
    _armed_pinball_due_ts = 0.0
    if kind == "optics" and not arg:
        _last_chat_cmd_ts = now_ts
        _last_chat_cmd_by_kind[cd_key] = now_ts
        trigger_ull_greeting(
            message=(
                "> 911 LLM OPTICS — WHICH DOMAIN?\n"
                "Reply in chat:  911 example.com  (free on-air audit)\n"
                "► Private $250 ZIP deed: mikelev.in/tip  |  DIY: sunpug.io"
            ),
            duration=10.0,
            trigger="chat_911_ask",
            force=True,
        )
        print(f"[{_ytlog_ts()}] 🎛️ [CHAT TRIGGER] Prompted viewer for 911 Optics domain", flush=True)
        return True
    if kind == "optics" and arg and od_mod is not None:
        q_res = od_mod.enqueue_optics_request(arg, requested_by=dj_tag, tier="free")
        if not q_res.get("ok"):
            print(f"[{_ytlog_ts()}] 🛡️ [CHAT OPTICS QUEUE] Held {arg} ({q_res.get('reason')})", flush=True)
            return False
        trigger_ull_greeting(
            message=(
                f"> 911 OPTICS QUEUED: {arg}\n"
                f"Launching live RFC 9110 + DOM spectrometer (#{q_res.get('position', 1)} in queue)...\n"
                "► DIY tool: sunpug.io  |  Private $250 deed: mikelev.in/tip"
            ),
            duration=7.0,
            trigger="chat_911_queued",
            force=True,
        )
    _last_chat_cmd_ts = now_ts
    _last_chat_cmd_by_kind[cd_key] = now_ts
    if kind in ("optics", "journal"):
        ytstage_p = Path(__file__).resolve().parents[1] / "ytstage.py"
        if ytstage_p.is_file():
            subprocess.Popen(
                [sys.executable, str(ytstage_p), "app", "ensure-daemon"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    if kind == "max":
        weebo_p = Path(__file__).resolve().parents[1] / "weebo.py"
        if not weebo_p.is_file():
            return False
        _last_weebo_trigger_ts, _armed_weebo_due_ts = now_ts, 0.0
        st_m = _load_ytwatch_state()
        st_m["last_weebo_trigger"], st_m["armed_pinball_due_ts"], st_m["armed_weebo_due_ts"] = now_ts, 0.0, 0.0
        _save_ytwatch_state(st_m)
        subprocess.Popen(
            [sys.executable, str(weebo_p), "--remote", "--chat-max", "clip-mike-headroom"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    if kind in ("teapot", "journal"):
        _play_honeybot_stream_chime("up", enabled=True)
    sync_honeybot_pinball_turn("chat", player_tag=(str(arg) if (kind == "tag" and arg) else str(dj_tag or "")), chat_kind=kind)
    if remote_cmd:
        subprocess.Popen([*_hb_ssh_args(4), remote_cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    print(f"[{_ytlog_ts()}] 🎛️ [CHAT TRIGGER] Actuated allowlisted command: {kind} {arg or ''}".rstrip(), flush=True)
    return True


def _ensure_ytbreaks_daemon(dry_run: bool = False) -> bool:
    """Self-heal the companion 'ytbreaks' tmux station-break daemon unless manually stopped."""
    if Path("/tmp/ytbreaks.manual_stop").is_file():
        return False
    ytstage_p = Path(__file__).resolve().parents[1] / "ytstage.py"
    if not ytstage_p.is_file():
        return False
    if dry_run:
        return True
    has_yb = subprocess.run(["tmux", "has-session", "-t", "ytbreaks"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0
    if has_yb:
        return False
    rc = subprocess.run([sys.executable, str(ytstage_p), "app", "ensure-daemon"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode
    if rc == 0:
        print(f"[{_ytlog_ts()}] 🩹 [SELF-HEAL] Re-spawned missing 'ytbreaks' station-break daemon.", flush=True)
    return rc == 0


def _is_self_chat_author(msg_author, channel_author=""):
    """True when a YouTube chat author is the broadcaster (@MikeLevin / Mike Levin)."""
    def _norm(s):
        return re.sub(r"[\s@_-]+", "", (s or "").strip().lower())
    norm_msg = _norm(msg_author)
    if not norm_msg:
        return False
    self_norms = {"mikelevin"}
    if channel_author:
        self_norms.add(_norm(channel_author))
    cfg_ch = _get_vault_var("PIPULATE_YT_CHANNEL")
    if cfg_ch and not cfg_ch.startswith(("http://", "https://")):
        self_norms.add(_norm(cfg_ch))
    return norm_msg in self_norms


def is_explicit_yt_target(raw: str) -> bool:
    """True only for explicit @handles, YouTube URLs, or UC... channel IDs (never bare subcommand typos)."""
    s = (raw or "").strip()
    if not s or s.lower().lstrip("@") in _YTWATCH_RESERVED_ACTIONS:
        return False
    if s.startswith("@"):
        return bool(re.match(r"^@[A-Za-z0-9_.-]{2,50}$", s))
    if re.match(r"^UC[A-Za-z0-9_-]{22}$", s):
        return True
    return bool(re.match(r"^https?://(?:www\.|m\.)?(?:youtube\.com|youtu\.be)/\S+$", s, re.IGNORECASE))


def _normalize_channel_setting(raw: str) -> str:
    """Validate and normalize an explicit --channel target before saving PIPULATE_YT_CHANNEL."""
    s = (raw or "").strip()
    if not s or s.lower().lstrip("@") in _YTWATCH_RESERVED_ACTIONS:
        return ""
    if is_explicit_yt_target(s) or re.match(r"^[A-Za-z0-9_-]{11}$", s):
        return s
    return f"@{s}" if re.match(r"^[A-Za-z0-9_.-]{2,50}$", s) else ""


def _normalize_yt_url(channel_or_url):
    """Normalize @handle, UC channel ID, video ID, or URL into a fetchable YouTube watch/live URL."""
    raw = (channel_or_url or "").strip()
    if not raw or raw.lower().lstrip("@") in _YTWATCH_RESERVED_ACTIONS:
        return DEFAULT_YT_LIVE_URL
    if raw.startswith(("http://", "https://")):
        return raw
    if raw.startswith("@"):
        return f"https://www.youtube.com/{raw}/live"
    if re.match(r"^UC[A-Za-z0-9_-]{22}$", raw):
        return f"https://www.youtube.com/channel/{raw}/live"
    if re.match(r"^[A-Za-z0-9_-]{11}$", raw):
        return f"https://www.youtube.com/watch?v={raw}"
    return f"https://www.youtube.com/@{raw}/live"


def _fetch_yt_chat_messages(continuation):
    """Fetch current live chat messages from youtubei/v1/live_chat/get_live_chat."""
    import urllib.request
    if not continuation:
        return []
    url = "https://www.youtube.com/youtubei/v1/live_chat/get_live_chat?prettyPrint=false"
    payload = {
        "context": {
            "client": {
                "clientName": "WEB",
                "clientVersion": "2.20250101.00.00",
                "hl": "en",
                "gl": "US",
            }
        },
        "continuation": continuation,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return []
    messages = []
    for d in _walk_dicts(data):
        renderer = d.get("liveChatTextMessageRenderer")
        if not isinstance(renderer, dict):
            continue
        msg_id = str(renderer.get("id") or "")
        author = str((renderer.get("authorName") or {}).get("simpleText") or "viewer")
        runs = (renderer.get("message") or {}).get("runs") or []
        parts = []
        for r in runs:
            if not isinstance(r, dict):
                continue
            if "text" in r:
                parts.append(str(r["text"]))
            elif "emoji" in r and isinstance(r["emoji"], dict):
                shortcuts = r["emoji"].get("shortcuts") or []
                parts.append(str(shortcuts[0]) if shortcuts else str(r["emoji"].get("emojiId") or ""))
        text = "".join(parts).strip()
        if msg_id and text:
            messages.append({
                "id": msg_id,
                "author": author,
                "author_channel_id": str(renderer.get("authorExternalChannelId") or ""),
                "text": text,
                "timestamp_usec": str(renderer.get("timestampUsec") or ""),
            })
    messages.sort(key=lambda m: m["timestamp_usec"])
    return messages


def _extract_live_watching_count(vvc):
    """Extract concurrent live viewer integer from videoViewCountRenderer without parsing '12 minutes ago'."""
    if not isinstance(vvc, dict):
        return None
    vc = vvc.get("viewCount") or {}
    raw_vc = str(vc.get("simpleText") or "")
    if not raw_vc and isinstance(vc.get("runs"), list):
        raw_vc = "".join(str(r.get("text") or "") for r in vc["runs"] if isinstance(r, dict))
    raw_low = raw_vc.strip().lower()
    m_watch = re.search(r"(\d[\d,]*)\s+watching\b", raw_vc, re.IGNORECASE)
    orig = str(vvc.get("originalViewCount") or "").strip()
    if m_watch:
        if orig.isdigit():
            return int(orig)
        return int(m_watch.group(1).replace(",", ""))
    if not (vvc.get("isLive") or "watching" in raw_low):
        return None
    if not raw_low and orig.isdigit():
        return int(orig)
    if raw_low.isdigit():
        return int(raw_low)
    return 0


_yt_keepalive_conn = None
_YT_API_HOST = "www\x2eyoutube\x2ecom"
_YT_KEEPALIVE_HDRS = {
    "Content-Type": "application/json",
    "Connection": "keep-alive",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}


def _fetch_yt_concurrent_viewers_keepalive(video_id):
    """Persistent HTTPS keep-alive InnerTube poll returning (viewers, poll_ms, status, timeout_ms)."""
    global _yt_keepalive_conn
    import http.client
    import time
    if not video_id:
        return (None, 0.0, 0, 0)
    body = json.dumps({
        "context": {"client": {"clientName": "WEB", "clientVersion": "2.20250101.00.00", "hl": "en", "gl": "US"}},
        "videoId": str(video_id).strip(),
    }).encode("utf-8")
    for attempt in range(2):
        t0 = time.perf_counter()
        try:
            if _yt_keepalive_conn is None:
                _yt_keepalive_conn = http.client.HTTPSConnection(_YT_API_HOST, timeout=5)
            _yt_keepalive_conn.request("POST", "/youtubei/v1/updated_metadata?prettyPrint=false", body=body, headers=_YT_KEEPALIVE_HDRS)
            resp = _yt_keepalive_conn.getresponse()
            raw = resp.read()
            poll_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            status = int(resp.status)
            if resp.will_close or status >= 400:
                _yt_keepalive_conn.close()
                _yt_keepalive_conn = None
            if status != 200:
                return (None, poll_ms, status, 0)
            data = json.loads(raw.decode("utf-8", errors="replace"))
            vc_val, t_ms = None, 0
            for d in _walk_dicts(data):
                if vc_val is None:
                    vc_val = _extract_live_watching_count(d.get("videoViewCountRenderer"))
                tcd = d.get("timedContinuationData")
                if not t_ms and isinstance(tcd, dict) and str(tcd.get("timeoutMs") or "").isdigit():
                    t_ms = int(tcd["timeoutMs"])
            return (vc_val, poll_ms, 200, t_ms)
        except Exception:
            if _yt_keepalive_conn is not None:
                try:
                    _yt_keepalive_conn.close()
                except Exception:
                    pass
                _yt_keepalive_conn = None
            if attempt == 1:
                return (None, round((time.perf_counter() - t0) * 1000.0, 1), 0, 0)
    return (None, 0.0, 0, 0)


def _fetch_yt_concurrent_viewers_fast(video_id):
    """Compatibility wrapper returning concurrent live viewer count via persistent keep-alive."""
    return _fetch_yt_concurrent_viewers_keepalive(video_id)[0]


def compute_adaptive_poll_delay(
    is_live: bool,
    cur_viewers: int,
    clear_max: int = YT_VIEWER_CLEAR_MAX,
    since_activity_s: float = 999.0,
    rtt_ewma_ms: float = 40.0,
    error_streak: int = 0,
    server_timeout_ms: int = 0,
) -> tuple[float, str]:
    """Compute (delay_secs, gear_name) across HOT/STEADY/PATROL/BACKOFF/OFF_AIR with AIMD quota armor."""
    pinned = _get_vault_var("PIPULATE_YT_FAST_POLL").strip()
    if pinned.replace(".", "", 1).isdigit() and error_streak <= 0 and is_live:
        return (max(0.8, float(pinned)), "PINNED")
    if not is_live:
        return (15.0, "OFF_AIR")
    if error_streak > 0:
        return (round(min(30.0, 2.5 * (2 ** min(int(error_streak), 4))), 2), "BACKOFF")
    eff_base = max(0, int(clear_max))
    if since_activity_s < 120.0:
        base_s, gear = 1.0, "HOT"
    elif int(cur_viewers) > eff_base:
        base_s, gear = 1.5, "STEADY"
    else:
        base_s, gear = 2.0, "PATROL"
    rtt_floor = max(0.8, (max(1.0, float(rtt_ewma_ms)) / 1000.0) * 4.0)
    srv_floor = (float(server_timeout_ms) / 1000.0) if int(server_timeout_ms or 0) > 5000 else 0.0
    return (round(max(base_s, rtt_floor, srv_floor), 2), gear)


def fetch_discord_invite_state(invite_code=None):
    """Fetch keyless Discord invite metadata (member_count, online_count, guild_name) via API v10."""
    import urllib.request
    raw_code = (invite_code or _get_vault_var("PIPULATE_DISCORD_INVITE") or DISCORD_INVITE_CODE).strip()
    if "/" in raw_code:
        raw_code = raw_code.rstrip("/").rsplit("/", 1)[-1]
    if not raw_code:
        return None
    api_url = f"https\x3a//discord\x2ecom/api/v10/invites/{raw_code}?with_counts=true"
    req = urllib.request.Request(
        api_url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if not isinstance(data, dict):
            return None
        guild = data.get("guild") if isinstance(data.get("guild"), dict) else {}
        members = int(data.get("approximate_member_count") or 0)
        online = int(data.get("approximate_presence_count") or 0)
        return {
            "code": str(data.get("code") or raw_code),
            "url": f"https\x3a//discord\x2egg/{raw_code}",
            "guild_name": str(guild.get("name") or "Founding 1,000"),
            "member_count": members,
            "online_count": online,
            "goal": DISCORD_FOUNDING_GOAL,
        }
    except Exception:
        return None


def fetch_youtube_live_state(channel_or_url=None):
    """Fetch keyless YouTube Live state (is_live, video_id, viewers, chat_messages)."""
    import urllib.request
    url = _normalize_yt_url(channel_or_url or _get_vault_var("PIPULATE_YT_CHANNEL"))
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        html_text = resp.read().decode("utf-8", errors="replace")
    player = _extract_yt_json(html_text, "ytInitialPlayerResponse =")
    initial = _extract_yt_json(html_text, "ytInitialData =")
    vd = player.get("videoDetails") if isinstance(player.get("videoDetails"), dict) else {}
    video_id = str(vd.get("videoId") or "")
    title = str(vd.get("title") or "")
    author = str(vd.get("author") or "")
    is_live = bool(vd.get("isLive"))
    concurrent_viewers = 0
    chat_continuation = ""
    for d in _walk_dicts(initial):
        vvc = d.get("videoViewCountRenderer")
        if isinstance(vvc, dict) and vvc.get("isLive"):
            is_live = True
            parsed_vc = _extract_live_watching_count(vvc)
            if parsed_vc is not None:
                concurrent_viewers = parsed_vc
        lcr = d.get("liveChatRenderer")
        if isinstance(lcr, dict) and not chat_continuation:
            for cont in lcr.get("continuations") or []:
                if not isinstance(cont, dict):
                    continue
                for k in ("timedContinuationData", "invalidationContinuationData", "reloadContinuationData"):
                    if isinstance(cont.get(k), dict) and cont[k].get("continuation"):
                        chat_continuation = str(cont[k]["continuation"])
                        break
    html_viewers = concurrent_viewers
    api_viewers = None
    if is_live and video_id:
        fast_vc = _fetch_yt_concurrent_viewers_fast(video_id)
        if fast_vc is not None:
            api_viewers = fast_vc
            concurrent_viewers = fast_vc
    chat_messages = _fetch_yt_chat_messages(chat_continuation) if (is_live and chat_continuation) else []
    comment_count = None
    yt_api_key = _get_vault_var("YOUTUBE_API_KEY") or load_keys_dict().get("youtube")
    if yt_api_key and video_id:
        try:
            api_url = (
                f"https://www.googleapis.com/youtube/v3/videos"
                f"?part=statistics&id={video_id}&key={yt_api_key}"
            )
            with urllib.request.urlopen(api_url, timeout=10) as aresp:
                adata = json.loads(aresp.read().decode("utf-8", errors="replace"))
            items = adata.get("items") or []
            if items:
                c_str = ((items[0].get("statistics") or {}).get("commentCount"))
                if c_str is not None:
                    comment_count = int(c_str)
        except Exception:
            comment_count = None
    return {
        "url": url,
        "is_live": is_live,
        "video_id": video_id,
        "title": title,
        "author": author,
        "concurrent_viewers": concurrent_viewers,
        "html_viewers": html_viewers,
        "api_viewers": api_viewers,
        "chat_messages": chat_messages,
        "comment_count": comment_count,
        "discord": fetch_discord_invite_state(),
    }


def _load_ytwatch_state():
    """Load persisted ytwatch state from ~/.config/pipulate/ytwatch_state.json."""
    if YTWATCH_STATE_FILE.is_file():
        try:
            data = json.loads(YTWATCH_STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _save_ytwatch_state(state_obj):
    """Persist ytwatch state to ~/.config/pipulate/ytwatch_state.json, preserving daemon watermarks."""
    try:
        merged = _load_ytwatch_state()
        merged.update(state_obj or {})
        last_w = globals().get("_last_weebo_trigger_ts", 0.0)
        if last_w > 0 and "last_weebo_trigger" not in (state_obj or {}):
            merged["last_weebo_trigger"] = last_w
        for k_arm, g_arm in (("armed_pinball_due_ts", "_armed_pinball_due_ts"), ("armed_weebo_due_ts", "_armed_weebo_due_ts")):
            v_arm = globals().get(g_arm, None)
            if v_arm is not None and k_arm not in (state_obj or {}):
                merged[k_arm] = round(float(v_arm), 3)
        active_pm = globals().get("_active_presence_machine")
        if active_pm is not None and "presence" not in (state_obj or {}):
            import time as _t
            merged["presence"] = active_pm.to_dict()
            merged["presence_saved_at"] = round(_t.time(), 3)
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        YTWATCH_STATE_FILE.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


YT_CHANNEL_ID = "UCd26IHBHcbtxD7pUdnIgiCw"


def sync_live_video_id(state=None, push_remote=False, reset_peak=False):
    """Resolve current YouTube Live video_id and sync to ytwatch_state.json, trimnoir, and optionally Honeybot."""
    import subprocess
    import time
    persisted = _load_ytwatch_state()
    if state is None:
        try:
            state = fetch_youtube_live_state()
        except Exception:
            state = {}
    vid = str((state or {}).get("video_id") or persisted.get("video_id") or "").strip()
    now_int = int(time.time())
    if not vid:
        if reset_peak:
            cur_v = int((state or {}).get("concurrent_viewers") or 0)
            persisted["concurrent_viewers"] = cur_v
            persisted["peak_viewers"] = cur_v
            persisted["peak_reset_at"] = now_int
            persisted["alerted_in_run"] = False
            persisted["updated_at"] = now_int
            _save_ytwatch_state(persisted)
            _sync_honeybot_viewers(cur_v, running=True, video_id="", peak=cur_v, push_remote=push_remote)
        return ""
    new_vid = bool((state or {}).get("video_id") and state.get("video_id") != persisted.get("video_id"))
    new_title = bool((state or {}).get("title") and persisted.get("title") and state.get("title") != persisted.get("title"))
    if new_vid or new_title or reset_peak:
        cur_v = int((state or {}).get("concurrent_viewers") or 0)
        persisted["video_id"] = vid
        if (state or {}).get("title"):
            persisted["title"] = str(state["title"])
        persisted["concurrent_viewers"] = cur_v
        persisted["peak_viewers"] = cur_v
        persisted["peak_reset_at"] = now_int
        persisted["alerted_in_run"] = False
        persisted["seen_ids"] = []
        persisted["updated_at"] = now_int
        _save_ytwatch_state(persisted)
        _sync_honeybot_viewers(cur_v, running=True, video_id=vid, peak=cur_v, push_remote=push_remote)
    live_payload = (
        json.dumps(
            {
                "video_id": vid,
                "channel_id": YT_CHANNEL_ID,
                "is_live": bool((state or {}).get("is_live", True)),
                "title": str((state or {}).get("title") or ""),
                "updated_at": int(time.time()),
            },
            indent=2,
        )
        + "\n"
    )
    try:
        t1 = load_targets().get("1", {})
        posts_p = Path(t1.get("path", "")).expanduser()
        repo_root = posts_p.parent
        if repo_root.is_dir():
            live_file = repo_root / "live_video.json"
            old_live = live_file.read_text(encoding="utf-8") if live_file.is_file() else ""
            if old_live != live_payload:
                live_file.write_text(live_payload, encoding="utf-8")
            site_dir = repo_root / "_site"
            if site_dir.is_dir():
                (site_dir / "live_video.json").write_text(live_payload, encoding="utf-8")
            obs_file = repo_root / "_data" / "observatory.json"
            if obs_file.is_file():
                try:
                    obs_data = json.loads(obs_file.read_text(encoding="utf-8"))
                    if obs_data.get("yt_live_video_id") != vid:
                        obs_data["yt_live_video_id"] = vid
                        obs_file.write_text(json.dumps(obs_data, indent=2) + "\n", encoding="utf-8")
                except Exception:
                    pass
    except Exception:
        pass
    if push_remote:
        try:
            subprocess.run(
                [
                    "ssh",
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "ConnectTimeout=5",
                    HONEYBOT_SSH_HOST,
                    "cat > /home/mike/www/mikelev.in/_site/live_video.json",
                ],
                input=live_payload,
                text=True,
                timeout=8,
                check=False,
            )
        except Exception:
            pass
    return vid


def _sustained_viewer_count(dwell_window, now_ts, dwell_secs):
    """Return the viewer count continuously sustained for at least dwell_secs, or 0."""
    if not dwell_window:
        return 0
    if dwell_secs <= 0:
        return int(dwell_window[-1][1])
    run_min = int(dwell_window[-1][1])
    for ts, v in reversed(dwell_window):
        run_min = min(run_min, int(v))
        if (now_ts - float(ts)) >= dwell_secs:
            return run_min
    return 0


SPOKEN_ALERT_TABLE = {
    "viewers_threshold": "Web Bot Observatory alert. YouTube concurrent viewers reached {count}, meeting the summon threshold of {min_viewers}.",
    "viewers_dwell": "YouTube viewer sustained for {dwell_secs} seconds, {count} watching now.",
    "viewers_above_2": "Web Bot Observatory alert. YouTube concurrent viewers climbed above two, now at {count}.",
    "live_comment": "Web Bot Observatory alert. A new comment was posted on the live stream by {author}.",
    "discord_member": "Web Bot Observatory alert. A new founding member joined the Discord server, now at {count} of {goal}.",
    "discord_invite": "Web Bot Observatory alert. A visitor just clicked the Discord invite link.",
    "live_invite": "Web Bot Observatory alert. A visitor just clicked the YouTube live stream link.",
    "paid_visit": "Web Bot Observatory alert. A visitor just arrived from a paid campaign link.",
    "src=discord": "Web Bot Observatory alert. A link was followed from Discord.",
    "src=youtube": "Web Bot Observatory alert. A link was followed from YouTube.",
    "src=linkedin": "Web Bot Observatory alert. A link was followed from LinkedIn.",
    "src=fb": "Web Bot Observatory alert. A link was followed from the Mike Levinux Facebook community.",
    "src=facebook": "Web Bot Observatory alert. A link was followed from the Mike Levinux Facebook community.",
    "src=x": "Web Bot Observatory alert. A link was followed from X dot com.",
    "src=twitter": "Web Bot Observatory alert. A link was followed from X dot com.",
    "src=rfc9110": "Web Bot Observatory alert. An engineer just ran the R F C 9110 terminal verification test.",
    "src=install": "Web Bot Observatory alert. An engineer just ran the Sun Pug Nix Flake installer.",
    "rag=openai": "Web Bot Observatory alert. A live Chat G P T user search just fetched a page from your site.",
    "rag=anthropic": "Web Bot Observatory alert. A live Claude user session just fetched a page from your site.",
    "default": "Web Bot Observatory notification. {message}",
}
_REFERRAL_SPOKEN_SOURCES = {
    "src=discord": "Discord",
    "src=youtube": "YouTube",
    "src=linkedin": "LinkedIn",
    "src=fb": "the Mike Levinux Facebook community",
    "src=facebook": "the Mike Levinux Facebook community",
    "src=x": "X dot com",
    "src=twitter": "X dot com",
}


def format_referral_alert(robj: dict) -> dict:
    """Format spoken Piper TTS copy and ntfy metadata for a Honeybot referral JSONL event."""
    rsrc = str((robj or {}).get("src") or "")
    rpath = str((robj or {}).get("path") or "/")
    base_p = rpath.split("?", 1)[0].rstrip("/")
    is_paid = bool((robj or {}).get("paid")) or ("paid=1" in rpath) or (rsrc == "paid_visit")
    is_live = bool((robj or {}).get("live_door")) or (base_p == "/live") or (rsrc == "live_invite")
    if rsrc.startswith("rag="):
        return {
            "spoken": SPOKEN_ALERT_TABLE[rsrc],
            "msg": f"Live AI RAG fetch ({rsrc}) -> {rpath}",
            "badge": "🔔 [LIVE-RAG]",
            "title": "🔔 Live AI User RAG Fetch",
            "tags": "bell",
        }
    src_voice = _REFERRAL_SPOKEN_SOURCES.get(rsrc)
    if src_voice:
        kind_voice = f"{'paid ' if is_paid else ''}{'live stream ' if is_live else ''}link"
        spoken = f"Web Bot Observatory alert. A {kind_voice} was followed from {src_voice}."
    elif rsrc == "live_invite":
        spoken = "Web Bot Observatory alert. A visitor just clicked a paid YouTube live stream link." if is_paid else SPOKEN_ALERT_TABLE["live_invite"]
    elif rsrc == "discord_invite" and is_paid:
        spoken = "Web Bot Observatory alert. A visitor just clicked a paid Discord invite link."
    else:
        spoken = SPOKEN_ALERT_TABLE.get(rsrc, SPOKEN_ALERT_TABLE["paid_visit"])
    paid_pfx = "[PAID] " if is_paid else ""
    target_lbl = "Live-stream click" if is_live else "Inbound click"
    badge = "💰 [PAID-LIVE]" if (is_paid and is_live) else ("💰 [PAID-REF]" if is_paid else ("🔴 [LIVE-DOOR]" if is_live else "🔗 [REFERRAL]"))
    title = "💰 Paid Live-Stream Click" if (is_paid and is_live) else ("💰 Paid Social Referral" if is_paid else ("🔴 Inbound Live-Stream Click" if is_live else "🔗 Inbound Social Referral"))
    ntfy_tags = "moneybag,tv" if (is_paid and is_live) else ("moneybag,link" if is_paid else ("tv,link" if is_live else "link"))
    return {"spoken": spoken, "msg": f"{paid_pfx}{target_lbl} ({rsrc}) -> {rpath}", "badge": badge, "title": title, "tags": ntfy_tags}


def process_referral_jsonl_lines(lines, last_ref_ts: float, ding: bool = True, resolved_topic: str = "") -> float:
    """Emit Piper TTS + ntfy alerts for referral JSONL lines newer than last_ref_ts; return max ts."""
    max_ts, seen_batch = float(last_ref_ts or 0.0), set()
    audio_on = bool(ding and _resolve_yt_prime_chime())
    for rline in (lines or ()):
        if not rline or not rline.lstrip().startswith("{"):
            continue
        try:
            robj = json.loads(rline)
        except Exception:
            continue
        rts, rsrc, rpath = float(robj.get("ts") or 0.0), str(robj.get("src") or ""), str(robj.get("path") or "/")
        rpaid = bool(robj.get("paid")) or ("paid=1" in rpath)
        if rts > float(last_ref_ts or 0.0) and rsrc in SPOKEN_ALERT_TABLE and (rsrc, rpath, rpaid) not in seen_batch:
            seen_batch.add((rsrc, rpath, rpaid))
            max_ts = max(max_ts, rts)
            spec = format_referral_alert(robj)
            print(f"[{_ytlog_ts()}] {spec['badge']} {spec['msg']}", flush=True)
            _play_local_ding(audio_on, spoken_text=spec["spoken"])
            if resolved_topic:
                send_ntfy_notification(spec["msg"], title=spec["title"], priority="high", tags=spec["tags"], topic=resolved_topic)
    return max_ts


def _ensure_local_piper_model():
    """Locate or pull en_US-amy-low.onnx across Pipulate Prime's voice caches."""
    import subprocess
    repo_root = Path(__file__).resolve().parents[2]
    voice_dir = Path.home() / ".local/share/piper_voices"
    model_name = "en_US-amy-low.onnx"
    candidates = [
        CONFIG_DIR / "piper_models" / model_name,
        repo_root / "assets" / "piper_models" / model_name,
        voice_dir / model_name,
        repo_root / "piper_models" / model_name,
    ]
    for c in candidates:
        if c.is_file() and Path(f"{c}.json").is_file():
            return c
    voice_dir.mkdir(parents=True, exist_ok=True)
    target_model = voice_dir / model_name
    target_json = voice_dir / f"{model_name}.json"
    for suffix, dest in (("", target_model), (".json", target_json)):
        if not dest.is_file():
            try:
                subprocess.run(
                    ["scp", "-q", f"{HONEYBOT_SSH_HOST}:.local/share/piper_voices/{model_name}{suffix}", str(dest)],
                    timeout=8,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass
    if target_model.is_file() and target_json.is_file():
        return target_model
    return None


def _speak_local_alert(text, enabled=True, delay=0.45):
    """Speak an alert out loud on Pipulate Prime using native 16 kHz Piper TTS."""
    if not enabled or not text:
        return
    import shutil
    import subprocess
    repo_root = Path(__file__).resolve().parents[2]
    piper_bin = str(repo_root / ".venv/bin/piper")
    if not Path(piper_bin).is_file():
        piper_bin = shutil.which("piper") or ""
    model_path = _ensure_local_piper_model()
    if not piper_bin or not model_path:
        return
    clean_text = re.sub(r"[^\w\s.,?!:-]", " ", str(text))
    clean_text = " ".join(clean_text.split())[:220]
    if not clean_text:
        return
    delay_s = max(0.0, float(delay))
    worker_code = (
        "import os, shutil, subprocess, sys, time; "
        "os.environ.setdefault('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}'); "
        f"time.sleep({delay_s:.2f}); "
        "wav = f'/tmp/pipulate_alert_{os.getpid()}.wav'; "
        "subprocess.run([sys.argv[2], '--model', sys.argv[3], '--output_file', wav], "
        "input=sys.argv[1].encode('utf-8'), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
        "cmds = (['pw-play', wav], ['paplay', wav], ['aplay', '-q', wav], ['afplay', wav]); "
        "play = next((c for c in cmds if shutil.which(c[0])), None); "
        "subprocess.run(play, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) if (play and os.path.isfile(wav)) else None; "
        "os.remove(wav) if os.path.isfile(wav) else None"
    )
    try:
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                worker_code,
                clean_text,
                piper_bin,
                str(model_path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        pass


def _play_local_ding(enabled=True, spoken_text=None, force_local=False):
    """Play assets/sounds/ding.wav locally on Prime and optionally speak an alert via Piper TTS."""
    if not enabled or (not force_local and not _resolve_yt_prime_chime()):
        return
    import shutil
    import subprocess
    repo_root = Path(__file__).resolve().parents[2]
    ding_candidates = [
        Path.home() / ".local/share/pipulate/ding.wav",
        repo_root / "assets/sounds/ding.wav",
    ]
    sound_path = next((p for p in ding_candidates if p.is_file()), None)
    if sound_path:
        for player_cmd in (["pw-play"], ["paplay"], ["aplay", "-q"], ["afplay"]):
            if shutil.which(player_cmd[0]):
                try:
                    subprocess.Popen(
                        [*player_cmd, str(sound_path)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                except Exception:
                    pass
                break
    if spoken_text:
        _speak_local_alert(spoken_text, enabled=enabled)


def _resolve_yt_clear_max(override=None) -> int:
    """Resolve max viewers considered a 'quiet studio' (default 1 self-monitoring, 0 away, <0 off)."""
    if override is not None:
        return int(override)
    for raw in (
        _load_vault_env().get("PIPULATE_YT_CLEAR_MAX", ""),
        os.environ.get("PIPULATE_YT_CLEAR_MAX", ""),
    ):
        s = str(raw).strip()
        if s and s.lstrip("-").isdigit():
            return int(s)
    return YT_VIEWER_CLEAR_MAX


def _resolve_yt_dwell_secs(override=None) -> int:
    """Resolve N-second sustained dwell required before Piper TTS announces a viewer."""
    if override is not None:
        return max(0, int(override))
    for raw in (
        _load_vault_env().get("PIPULATE_YT_VIEWER_DWELL", ""),
        os.environ.get("PIPULATE_YT_VIEWER_DWELL", ""),
    ):
        s = str(raw).strip()
        if s and s.lstrip("-").isdigit():
            return max(0, int(s))
    return max(0, int(YT_VIEWER_ALERT_DWELL))


def _resolve_yt_alert_min(clear_max_val=None) -> int:
    """Resolve viewer count required for dwell speech (explicit PIPULATE_YT_VIEWER_MIN or clear_max + 1)."""
    for raw in (
        _load_vault_env().get("PIPULATE_YT_VIEWER_MIN", ""),
        os.environ.get("PIPULATE_YT_VIEWER_MIN", ""),
    ):
        s = str(raw).strip()
        if s and s.isdigit():
            return max(1, int(s))
    if clear_max_val is not None and int(clear_max_val) >= 0:
        return max(1, int(clear_max_val) + 1)
    return max(1, int(YT_VIEWER_ALERT_MIN))


def should_ring_quiet_arrive(prev_viewers: int, cur_viewers: int, clear_max: int = YT_VIEWER_CLEAR_MAX) -> bool:
    """True when concurrent viewers climb from <= clear_max into > clear_max (inverse of clear)."""
    if int(clear_max) < 0:
        return False
    return int(prev_viewers) <= int(clear_max) < int(cur_viewers)


def should_ring_quiet_clear(prev_viewers: int, cur_viewers: int, clear_max: int = YT_VIEWER_CLEAR_MAX) -> bool:
    """True when concurrent viewers drop from above clear_max into <= clear_max (edge-triggered)."""
    if int(clear_max) < 0:
        return False
    return int(prev_viewers) > int(clear_max) >= int(cur_viewers)


def _synthesize_two_note_marimba_wav(out_path: Path, notes: tuple):
    """Synthesize a 16-bit 22,050 Hz two-note marimba WAV atomically via stdlib wave."""
    import array
    import math
    import wave
    if out_path.is_file() and out_path.stat().st_size > 1000:
        return out_path
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        sample_rate = 22050
        duration = 0.52
        n_samples = int(sample_rate * duration)
        samples = array.array("h", [0] * n_samples)
        two_pi = 2.0 * math.pi
        for i in range(n_samples):
            t = i / sample_rate
            val = 0.0
            for start_s, end_s, freq, decay, amp in notes:
                if start_s <= t <= end_s:
                    dt = t - start_s
                    rel_end = end_s - t
                    attack = min(1.0, dt / 0.006)
                    release = min(1.0, rel_end / 0.012)
                    env = attack * release * math.exp(-dt * decay)
                    tone = 0.85 * math.sin(two_pi * freq * dt) + 0.15 * math.sin(two_pi * (freq * 2.0) * dt)
                    val += amp * env * tone
            samples[i] = int(max(-0.95, min(0.95, val)) * 32767.0)
        if sys.byteorder != "little":
            samples.byteswap()
        tmp_path = out_path.with_suffix(".tmp.wav")
        with wave.open(str(tmp_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(samples.tobytes())
        tmp_path.replace(out_path)
        return out_path
    except Exception:
        return None


def _ensure_quiet_clear_wav():
    """Ensure a gentle descending G5->C5 'studio all-clear' WAV exists in ~/.local/share/pipulate/."""
    repo_root = Path(__file__).resolve().parents[2]
    for custom in (
        Path.home() / ".local/share/pipulate/clear.wav",
        repo_root / "assets/sounds/clear.wav",
    ):
        if custom.is_file() and custom.stat().st_size > 44:
            return custom
    return _synthesize_two_note_marimba_wav(
        Path.home() / ".local/share/pipulate/quiet_clear.wav",
        (
            (0.00, 0.20, 783.99, 13.0, 0.34),
            (0.17, 0.52, 523.25, 8.0, 0.38),
        ),
    )


def _ensure_quiet_arrive_wav():
    """Ensure a gentle ascending C5->G5 'viewer arrival' WAV exists in ~/.local/share/pipulate/."""
    repo_root = Path(__file__).resolve().parents[2]
    for custom in (
        Path.home() / ".local/share/pipulate/arrive.wav",
        repo_root / "assets/sounds/arrive.wav",
    ):
        if custom.is_file() and custom.stat().st_size > 44:
            return custom
    return _synthesize_two_note_marimba_wav(
        Path.home() / ".local/share/pipulate/quiet_arrive.wav",
        (
            (0.00, 0.20, 523.25, 13.0, 0.32),
            (0.17, 0.52, 783.99, 8.0, 0.36),
        ),
    )


def _play_local_wav_nonblocking(sound_path, enabled=True, spoken_text=None):
    """Play a local WAV file non-blockingly on Prime via PipeWire/PulseAudio/ALSA/macOS."""
    if not enabled:
        return None
    import shutil
    import subprocess
    if sound_path:
        for player_cmd in (["pw-play"], ["paplay"], ["aplay", "-q"], ["afplay"]):
            if shutil.which(player_cmd[0]):
                try:
                    subprocess.Popen(
                        [*player_cmd, str(sound_path)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                except Exception:
                    pass
                break
    if spoken_text:
        _speak_local_alert(spoken_text, enabled=enabled)
    return sound_path


def _play_local_clear_chime(enabled=True, spoken_text=None):
    """Play the descending G5->C5 quiet-studio chime locally on Prime when viewers clear."""
    return _play_local_wav_nonblocking(_ensure_quiet_clear_wav(), enabled=enabled, spoken_text=spoken_text)


def _play_local_arrive_chime(enabled=True, spoken_text=None):
    """Play the ascending C5->G5 soft arrival chime locally on Prime when a viewer arrives."""
    return _play_local_wav_nonblocking(_ensure_quiet_arrive_wav(), enabled=enabled, spoken_text=spoken_text)


try:
    from yt_presence import ViewerPresenceMachine
except ImportError:
    from scripts.articles.yt_presence import ViewerPresenceMachine

_active_presence_machine = None


def _restore_presence_machine(persisted: dict, now_mono: float, clear_max=None, dwell=None, max_age: float = 180.0) -> ViewerPresenceMachine:
    """Rehydrate ViewerPresenceMachine from ytwatch_state.json when fresh, else return a clean machine."""
    import time
    eff_cm = max(0, _resolve_yt_clear_max(clear_max))
    eff_dw = _resolve_yt_dwell_secs(dwell)
    base_dw = float(eff_dw if eff_dw > 0 else 60)
    p_raw = (persisted or {}).get("presence")
    saved_at = float((persisted or {}).get("presence_saved_at") or 0.0)
    age = max(0.0, time.time() - saved_at) if saved_at > 0 else 999999.0
    if isinstance(p_raw, dict) and p_raw.get("in_ground") in (True, False) and age <= max_age:
        shifted = {**p_raw, "ground_floor": eff_cm, "base_dwell_sec": base_dw, "elapsed_sec": float(p_raw.get("elapsed_sec") or 0.0) + age}
        return ViewerPresenceMachine.from_dict(shifted, now=now_mono)
    return ViewerPresenceMachine(ground_floor=eff_cm, base_dwell_sec=base_dw)


def _manage_ytwatch_daemon(action, interval=30, channel=None, clear_max=None):
    """Start, stop, or inspect the background tmux 'ytwatch' session on Prime."""
    import subprocess
    repo_root = Path(__file__).resolve().parents[2]
    log_path = Path("/tmp/ytwatch.log")
    has_res = subprocess.run(
        ["tmux", "has-session", "-t", "ytwatch"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    is_running = (has_res.returncode == 0)
    if action == "status":
        import time
        st_cur = _load_ytwatch_state()
        target_u = _normalize_yt_url(channel or _get_vault_var("PIPULATE_YT_CHANNEL"))
        vid_s = str(st_cur.get("video_id") or "").strip() or "NONE"
        eff_cm = _resolve_yt_clear_max(clear_max)
        cm_lbl = "off" if eff_cm < 0 else str(eff_cm)
        pres_s = _restore_presence_machine(st_cur, time.monotonic(), clear_max=clear_max, max_age=3600.0).status_summary() if is_running else "IDLE"
        print(f"📡 ytwatch daemon: {'RUNNING (tmux session: ytwatch)' if is_running else 'STOPPED'} | target={target_u} | video={vid_s} | presence={pres_s} | clear_max={cm_lbl} | {_format_ytwatch_fx_summary()}")
        if log_path.is_file():
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]
            if lines:
                print(f"--- Last {len(lines)} line(s) of {log_path} ---")
                for ln in lines:
                    print(f"   {ln}")
        return 0
    if action == "stop":
        _sync_honeybot_viewers(0, running=False, push_remote=True)
        if is_running:
            subprocess.run(["tmux", "kill-session", "-t", "ytwatch"], check=False)
            print("🛑 Stopped background tmux session 'ytwatch'.")
        else:
            print("ℹ️  No background 'ytwatch' tmux session was running.")
        return 0
    def _style_ytwatch_tmux():
        left_label = " 🔭 YTWATCH LIVE "
        try:
            vf = Path(HONEYBOT_VIEWERS_FILE)
            if vf.is_file():
                vdata = json.loads(vf.read_text(encoding="utf-8"))
                if isinstance(vdata, dict) and vdata.get("running"):
                    vc = int(vdata.get("viewers") or 0)
                    pk = int(vdata.get("peak") or 0)
                    pk_s = f" (Peak: {pk})" if pk > 0 else ""
                    left_label = f" 🔭 YTWATCH LIVE (👀 {vc}{pk_s}) "
        except Exception:
            pass
        for opt, val in (
            ("status", "on"),
            ("status-style", "bg=colour235,fg=colour51,bold"),
            ("status-left-length", "44"),
            ("status-left", left_label),
            ("status-right-length", "68"),
            ("status-right", " EXIT (KEEP RUNNING): Press q OR Ctrl+b then d "),
        ):
            subprocess.run(
                ["tmux", "set-option", "-t", "ytwatch", opt, val],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )

    if action in ("daemon", "start", "restart"):
        norm_ch = _normalize_channel_setting(channel) if channel else ""
        if norm_ch:
            _save_vault_var("PIPULATE_YT_CHANNEL", norm_ch)
        eff_ch = _get_vault_var("PIPULATE_YT_CHANNEL")
        if eff_ch:
            subprocess.run(["tmux", "set-environment", "-g", "PIPULATE_YT_CHANNEL", eff_ch], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if clear_max is not None:
            _save_vault_var("PIPULATE_YT_CLEAR_MAX", str(int(clear_max)))
        if is_running:
            subprocess.run(["tmux", "kill-session", "-t", "ytwatch"], check=False)
        if log_path.is_file() and log_path.stat().st_size > 2_097_152:
            log_path.write_bytes(log_path.read_bytes()[-1_048_576:])
        py_bin = repo_root / ".venv/bin/python"
        script_path = Path(__file__).resolve().with_name("common.py")
        cmd_str = (
            f"PYTHONUNBUFFERED=1 {py_bin} {script_path} --broadcast watch "
            f"--loop --interval {max(5, int(interval))} 2>&1 | tee -a {log_path}"
        )
        res = subprocess.run(
            ["tmux", "new-session", "-d", "-s", "ytwatch", "-c", str(repo_root), cmd_str],
            check=False,
        )
        if res.returncode == 0:
            _style_ytwatch_tmux()
            print(f"🔭 Started background 'ytwatch' daemon in tmux (polling every {max(5, int(interval))}s).")
            print("   • Watch live stream: ytwatch log   (or `ytlog` — press `q` or `Ctrl+b d` to exit)")
            print("   • Check status:      ytwatch status")
            print("   • Stop daemon:       ytwatch stop")
            return 0
        print("❌ Failed to start tmux session 'ytwatch'.")
        return 1
    if action == "attach":
        vf = Path(HONEYBOT_VIEWERS_FILE)
        if not is_running:
            print("🔭 'ytwatch' daemon was not running — starting it now...")
            rc = _manage_ytwatch_daemon("start", interval=interval, channel=channel)
            if rc != 0:
                return rc
        elif not vf.is_file():
            print("🔄 Upgrading running 'ytwatch' daemon to sync live viewer count to Honeybot...")
            rc = _manage_ytwatch_daemon("restart", interval=interval, channel=channel)
            if rc != 0:
                return rc
        _style_ytwatch_tmux()
        if not sys.stdout.isatty():
            print("📡 [NON-TTY] ytwatch attach ready (tmux session: ytwatch)")
            return _manage_ytwatch_daemon("status", interval=interval, channel=channel)
        print("╔══════════════════════════════════════════════════════════════════════╗")
        print("║ 🔭 ENTERING YTWATCH LIVE TMUX MONITOR (Read-Only Safe Mode)          ║")
        print("║ • Muscle-Memory Detach : Press Ctrl+b, release both, then press d    ║")
        print("║ • Quick Escape Hatch   : Press q (detaches & keeps daemon running!)  ║")
        print("╚══════════════════════════════════════════════════════════════════════╝")
        subprocess.run(["tmux", "bind-key", "-n", "q", "detach-client"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        try:
            subprocess.run(["tmux", "attach-session", "-r", "-t", "ytwatch"], check=False)
        finally:
            subprocess.run(["tmux", "unbind-key", "-n", "q"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        print("✅ Detached from 'ytwatch' monitor (daemon is STILL RUNNING in background).")
        return 0
    return 0


_last_weebo_trigger_ts = 0.0


def _ytlog_ts():
    """Return local YYYY-MM-DD HH:MM:SS timestamp for ytlog telemetry lines."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_ytmax_mode(raw_spec=None) -> tuple:
    """Return (mode, odds, asset_spec) for Max Headroom popups; defaults to ('skinner', 12, 'clip-mike-headroom') when unset."""
    if raw_spec is not None:
        raw = str(raw_spec).strip()
    else:
        vault_val = _load_vault_env().get("PIPULATE_YTWATCH_WEEBO", "").strip()
        raw = vault_val if vault_val else os.environ.get("PIPULATE_YTWATCH_WEEBO", "").strip()
    low = raw.lower()
    if not low:
        return ("skinner", 12, "clip-mike-headroom")
    if low in ("0", "off", "false", "none", "no", "stop", "mute", "disable", "disabled"):
        return ("off", 0, "")
    if low in ("1", "on", "true", "yes", "auto", "always", "enable", "enabled"):
        return ("on", 1, "clip-mike-headroom")
    if low in ("skinner", "random", "slot", "vegas"):
        return ("skinner", 12, "clip-mike-headroom")
    m = re.match(r"^(?:1[:/]|vr-?)?(\d+)$", low)
    if m:
        n = int(m.group(1))
        if n <= 0:
            return ("off", 0, "")
        if n == 1:
            return ("on", 1, "clip-mike-headroom")
        return ("skinner", n, "clip-mike-headroom")
    if low == "mike-headroom":
        return ("asset", 1, "clip-mike-headroom")
    return ("asset", 1, raw)


def should_roll_skinner_headroom(prev_viewers: int, cur_viewers: int, clear_max: int = YT_VIEWER_CLEAR_MAX, is_live: bool = True) -> bool:
    """True strictly when live viewers cross upward from baseline (<= max(1, clear_max)) into >= 2."""
    if not is_live or int(clear_max) < 0:
        return False
    baseline = max(1, int(clear_max))
    return int(prev_viewers) <= baseline < int(cur_viewers)


def _sync_honeybot_no_max_sentinel(is_off: bool) -> bool:
    """Keep Honeybot /tmp/honeybot_no_max aligned with Prime's ytmax mode."""
    import subprocess
    remote_cmd = (
        "touch /tmp/honeybot_no_max && pkill -f '[h]oneybot_media_overlay' 2>/dev/null || true"
        if is_off
        else "rm -f /tmp/honeybot_no_max"
    )
    res = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", HONEYBOT_SSH_HOST, remote_cmd],
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode == 0


def manage_ytmax_toggle(arg="status", dry_run=False) -> int:
    """Inspect or set Max Headroom popup mode: `ytmax [status | off | on | 12]`."""
    import subprocess
    token = str(arg or "status").strip()
    if token.lower() in ("", "status", "show", "check"):
        mode, odds, asset = parse_ytmax_mode()
        label = (
            "OFF (viewer telemetry active, Max popups suppressed)"
            if mode == "off"
            else (
                f"SKINNER BOX VR-{odds} (1-in-{odds} random payout on <=1 -> >=2 baseline ascent)"
                if mode == "skinner"
                else (f"ON (1:1 on <=1 -> >=2 baseline ascent, asset={asset})"))
        )
        hb_sentinel = "UNKNOWN (dry-run)"
        if not dry_run:
            chk = subprocess.run(
                ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", HONEYBOT_SSH_HOST, "test -f /tmp/honeybot_no_max && echo PRESENT || echo CLEAR"],
                capture_output=True,
                text=True,
                check=False,
            )
            hb_sentinel = (chk.stdout or "").strip() or "UNREACHABLE"
        print(f"🎰 Max Headroom (`ytmax`): {label}")
        print(f"   • Honeybot /tmp/honeybot_no_max : {hb_sentinel} (180s boot & Overture No-Max Zone always active)")
        print("   • Toggle commands               : ytmax off  |  ytmax 12  |  ytmax on")
        return 0
    mode, odds, asset = parse_ytmax_mode(token)
    canonical = "off" if mode == "off" else ("on" if mode == "on" else (f"1:{odds}" if mode == "skinner" else asset))
    if dry_run:
        print(f"🎰 [DRY RUN] Would set PIPULATE_YTWATCH_WEEBO={canonical!r} (mode={mode}, odds={odds}) & sync Honeybot sentinel.")
        return 0
    _save_vault_var("PIPULATE_YTWATCH_WEEBO", canonical)
    synced = _sync_honeybot_no_max_sentinel(is_off=(mode == "off"))
    sync_lbl = "synced" if synced else "SSH skipped"
    if mode == "off":
        print(f"🛑 Max Headroom OFF (PIPULATE_YTWATCH_WEEBO='off', Honeybot /tmp/honeybot_no_max {sync_lbl}).")
    elif mode == "skinner":
        print(f"🎰 Max Headroom set to B.F. SKINNER VR-{odds} (1-in-{odds} payout on viewer +1; Honeybot sentinel {sync_lbl}).")
    else:
        print(f"🎭 Max Headroom ON ({canonical!r}; Honeybot sentinel {sync_lbl}, 180s boot/Overture No-Max Zone active).")
    return 0


def _sync_honeybot_pinned_storytime(payload: dict) -> bool:
    """Atomically write ~/www/mikelev.in/.pinned_storytime on Honeybot over warm SSH."""
    import shlex
    import subprocess
    raw_json = json.dumps(payload)
    rmt = f"printf '%s\\n' {shlex.quote(raw_json)} > ~/www/mikelev.in/.pinned_storytime.tmp && mv ~/www/mikelev.in/.pinned_storytime.tmp ~/www/mikelev.in/.pinned_storytime"
    return subprocess.run([*_hb_ssh_args(4), rmt], capture_output=True, text=True, timeout=6, check=False).returncode == 0


def manage_ytpin(arg="status", target_key="1", dry_run=False, posts_dir=None) -> int:
    """Inspect, pin, or clear Slot B in Honeybot's A/B Storytime rotation: `ytpin [status | <ID> | off]`."""
    import subprocess
    if posts_dir is not None:
        pdir = Path(posts_dir).expanduser()
    else:
        targets = load_targets()
        tcfg = targets.get(str(target_key), targets.get("1", DEFAULT_TARGETS["1"]))
        pdir = Path(tcfg["path"]).expanduser()
    repo_root = pdir.parent
    hb_dir = str(Path(__file__).resolve().parents[2] / "remotes" / "honeybot" / "scripts")
    if hb_dir not in sys.path:
        sys.path.insert(0, hb_dir)
    import content_loader as _cl
    cat = _cl.get_jukebox_catalog(posts_dir=pdir)
    id_map, meta_map = cat.get("id_map") or {}, cat.get("meta_map") or {}
    playable_ids = list(cat.get("playable_ids") or [])
    latest_list = _cl.get_playlist(recent_n=1, include_archive=False, posts_dir=pdir)
    slot_a = latest_list[0] if latest_list else None
    token = str("status" if arg is None else arg).strip()
    low = token.lower()
    st_json = repo_root / "_data" / "storytime.json"
    if low in ("", "status", "show", "check", "list"):
        cur_pid = _cl.get_pinned_storytime_id(posts_dir=pdir)
        a_jb = slot_a.get("jukebox_index") if slot_a else None
        a_lbl = f"#{a_jb} [{slot_a.get('ticker_tag', '')}] — {slot_a.get('raw_title', '')} ({slot_a.get('date', '')})" if slot_a else "(none)"
        if cur_pid and cur_pid in meta_map:
            mb = meta_map[cur_pid]
            b_lbl = f"#{cur_pid} [{mb.get('ticker_tag', '')}] — {mb.get('raw_title', '')} ({mb.get('date', '')})"
            rot_lbl = f"DEDUPED TO SINGLE-STORY (Slot B #{cur_pid} == Slot A)" if a_jb == cur_pid else f"ACTIVE A/B ROTATION (#{a_jb} <-> #{cur_pid})"
        else:
            b_lbl, rot_lbl = "OFF (looping Slot A only)", "SINGLE-STORY (Slot B unpinned)"
        hb_lbl = "SKIPPED (dry-run / sandbox)"
        if not dry_run and posts_dir is None:
            q_cmd = "printf 'PIN:%s\\nAB:%s\\n' \"$(tr -d '\\n' < ~/www/mikelev.in/.pinned_storytime 2>/dev/null)\" \"$(tr -d '\\n' < /tmp/honeybot_ab_state.json 2>/dev/null)\""
            chk = subprocess.run([*_hb_ssh_args(4), q_cmd], capture_output=True, text=True, timeout=5, check=False)
            if chk.returncode == 0:
                pin_s, ab_s = "", ""
                for ln in (chk.stdout or "").splitlines():
                    if ln.startswith("PIN:") and ln[4:].strip().startswith("{"):
                        try:
                            pin_s = str(json.loads(ln[4:].strip()).get("pinned_id") or 0)
                        except Exception:
                            pin_s = ln[4:].strip()
                    elif ln.startswith("AB:") and ln[3:].strip().startswith("{"):
                        try:
                            ab_s = "B (pinned)" if int(json.loads(ln[3:].strip()).get("slot") or 0) == 1 else "A (latest)"
                        except Exception:
                            pass
                hb_lbl = f".pinned_storytime={'#' + pin_s if (pin_s and pin_s != '0') else ('off' if pin_s == '0' else 'unset')} | active_slot={ab_s or 'A (default)'}"
            else:
                hb_lbl = "UNREACHABLE"
        print(f"🔁 Storytime A/B Wheel (`ytpin`): {rot_lbl}")
        print(f"   • Slot A (Latest inferred) : {a_lbl}")
        print(f"   • Slot B (Pinned explicit) : {b_lbl}")
        print(f"   • Honeybot live state      : {hb_lbl}")
        print(f"   • Playable Norma IDs       : {', '.join(str(x) for x in playable_ids[:10]) or 'none'}")
        print("   • Commands                 : ytpin <ID>  |  ytpin off  |  ytpin status")
        return 0
    now_iso = datetime.now().isoformat(timespec="seconds")
    prev_st = {}
    if st_json.is_file():
        try:
            prev_st = json.loads(st_json.read_text(encoding="utf-8")) or {}
        except Exception:
            prev_st = {}
    if low in ("0", "off", "none", "false", "no", "clear", "unpin", "reset"):
        if dry_run:
            print("📌 [DRY RUN] Would clear Storytime Slot-B pin (pinned_id=0 in _data/storytime.json & Honeybot .pinned_storytime).")
            return 0
        st_json.parent.mkdir(parents=True, exist_ok=True)
        for k in ("pinned_filename", "pinned_slug", "pinned_title", "pinned_at", "article_id", "jukebox_index"):
            prev_st.pop(k, None)
        prev_st.update({"pinned_id": 0, "ab_pin": False, "updated_at": now_iso})
        st_json.write_text(json.dumps(prev_st, indent=2) + "\n", encoding="utf-8")
        (repo_root / ".pinned_storytime").unlink(missing_ok=True)
        if posts_dir is None and (repo_root / ".git").exists():
            subprocess.run(["git", "-C", str(repo_root), "add", "--", str(st_json)], check=False)
        synced = _sync_honeybot_pinned_storytime({"pinned_id": 0, "ab_pin": False, "updated_at": now_iso}) if posts_dir is None else True
        print(f"🛑 Cleared Storytime Slot-B pin (looping Latest Slot A only; Honeybot {'synced' if synced else 'SSH skipped'}).")
        return 0
    wanted_id = int(low.lstrip("#")) if low.lstrip("#").isdigit() else next(
        (aid for aid in playable_ids if low in meta_map[aid]["filename"].lower() or low in meta_map[aid]["slug"].lower()),
        0,
    )
    if not wanted_id or wanted_id in _cl.JUKEBOX_RESERVED_IDS or wanted_id not in id_map:
        print(f"❌ Story {token!r} is not in playable _posts/_abstracts/ (run `norma {low.lstrip('#')}` -> `norma save` first if needed).")
        print(f"   Playable Norma IDs (newest first): {', '.join(str(x) for x in playable_ids[:12]) or 'none'}")
        return 1
    mb = meta_map[wanted_id]
    if dry_run:
        print(f"📌 [DRY RUN] Would pin Story #{wanted_id} [{mb['ticker_tag']}] ({mb['filename']}) as Slot B in _data/storytime.json & Honeybot .pinned_storytime.")
        return 0
    st_json.parent.mkdir(parents=True, exist_ok=True)
    prev_st.update({
        "pinned_id": int(wanted_id),
        "ab_pin": True,
        "pinned_filename": mb["filename"],
        "pinned_slug": mb["slug"],
        "pinned_title": mb["raw_title"],
        "pinned_at": now_iso,
    })
    st_json.write_text(json.dumps(prev_st, indent=2) + "\n", encoding="utf-8")
    (repo_root / ".pinned_storytime").unlink(missing_ok=True)
    if posts_dir is None and (repo_root / ".git").exists():
        subprocess.run(["git", "-C", str(repo_root), "add", "--", str(st_json)], check=False)
    synced = _sync_honeybot_pinned_storytime({
        "pinned_id": int(wanted_id),
        "ab_pin": True,
        "filename": mb["filename"],
        "title": mb["raw_title"],
        "updated_at": now_iso,
    }) if posts_dir is None else True
    a_jb = slot_a.get("jukebox_index") if slot_a else None
    print(f"📌 Pinned Story #{wanted_id} [{mb['ticker_tag']}] as Slot B ({mb['raw_title']!r})!")
    if slot_a:
        note = "Slot B == Slot A right now; A/B alternation starts automatically on your next new Norma publish" if a_jb == wanted_id else f"Alternating Slot A #{a_jb} <-> Slot B #{wanted_id}"
        print(f"   • Rotation : {note}")
    print(f"   • Honeybot : {'synced .pinned_storytime live (takes effect on next loop boundary)' if synced else 'local _data/storytime.json updated (SSH skipped)'}")
    return 0


YT_ULL_GREET_COOLDOWN = int(os.environ.get("PIPULATE_YT_GREET_COOLDOWN", "25"))
DEFAULT_ULL_GREET_MESSAGE = (
    "> BY THE WAY... SHALL WE PLAY A GAME?\n"
    "Grab mikelev.in/brain.zip -> drop it into your AI,\n"
    "► or type PINBALL, MENU, or 911 in chat anytime."
)
_last_ull_greet_ts = 0.0

_HONEYBOT_ULL_GREET_HELPER = r'''
import base64, json, os, pathlib, re, shutil, subprocess, sys, time
t0 = time.perf_counter()
dur = max(1.2, min(25.0, float(sys.argv[1])))
b64_arg = sys.argv[2] if len(sys.argv) > 2 else ""
chime_on = (sys.argv[3] == "1") if len(sys.argv) > 3 else False
wb_p = pathlib.Path("/tmp/honeybot_weebo_active")
if (len(sys.argv) <= 4 or sys.argv[4] != "0") and wb_p.is_file():
    wp = wb_p.read_text(encoding="utf-8", errors="ignore").strip()
    if wp.isdigit() and pathlib.Path(f"/proc/{wp}").exists():
        print(f"ULL_GREET_DEFERRED stage_pid={wp}")
        sys.exit(0)
msg = base64.b64decode(b64_arg.encode("ascii")).decode("utf-8") if b64_arg else "SHALL WE PLAY A GAME?"
env, py_exe = os.environ.copy(), ""
for needle in (b"stream.py", b"obs"):
    for p in sorted(pathlib.Path("/proc").glob("[0-9]*/cmdline")):
        try:
            raw = p.read_bytes()
            if needle not in raw:
                continue
            for kv in (p.parent / "environ").read_bytes().split(b"\x00"):
                if b"=" in kv:
                    k, v = kv.split(b"=", 1)
                    ks, vs = k.decode("utf-8", "ignore"), v.decode("utf-8", "ignore")
                    if ks in ("DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "PULSE_SERVER", "PIPEWIRE_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
                        env[ks] = (env.get(ks) or vs) if needle == b"obs" else vs
                    elif needle == b"stream.py" and ks in ("PATH", "PYTHONPATH", "NIX_PYTHONPATH", "PYTHONHOME"):
                        env[ks] = vs
            if needle == b"stream.py" and not py_exe:
                pts = [x.decode("utf-8", "ignore") for x in raw.split(b"\x00") if x]
                py_exe = next((x for x in pts if "python" in os.path.basename(x)), pts[0] if pts else "")
            if env.get("DISPLAY") and (py_exe or needle == b"obs"):
                break
        except Exception:
            continue
    if py_exe and env.get("DISPLAY"):
        break
env.setdefault("DISPLAY", ":10.0")
env.pop("COLUMNS", None)
env.pop("LINES", None)
p_env = env["PATH"] = f"{env.get('PATH', '/usr/bin:/bin')}:/run/current-system/sw/bin"
py_exe = (shutil.which(py_exe, path=p_env) if (py_exe and not os.path.isabs(py_exe)) else py_exe) or shutil.which("python3", path=p_env) or sys.executable
subprocess.run(["pkill", "-f", "[h]oneybot_ull_greet"], env=env, check=False)
for _ in range(5):
    if subprocess.run(["pgrep", "-f", "[h]oneybot_ull_greet"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode != 0:
        break
    time.sleep(0.015)
scr_w, scr_h = 1920, 1080
if shutil.which("wmctrl", path=p_env):
    rd = subprocess.run(["wmctrl", "-d"], env=env, capture_output=True, text=True, check=False)
    m = next((re.search(r"DG:\s*(\d+)x(\d+)", ln) for ln in (rd.stdout or "").splitlines() if "*" in ln), None)
    if m:
        scr_w, scr_h = int(m.group(1)), int(m.group(2))
if shutil.which("xdotool", path=p_env):
    subprocess.run(["xdotool", "mousemove", str(max(0, scr_w - 4)), str(scr_h // 2)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
lines = [ln.strip() for ln in msg.splitlines() if ln.strip()][:8] or ["SHALL WE PLAY A GAME?"]
max_ln = max(sum(2 if ord(ch) > 0x1F000 else 1 for ch in ln) for ln in lines)
cols, rows = max(58, min(86, max_ln + 10)), len(lines) + 4
est_w, est_h, upper_h = round(cols * 15.4), rows * 31, int(scr_h * 0.56)
px0, py0 = max(0, (scr_w - est_w) // 2), ((36 + max(0, (upper_h - 36 - est_h) // 2)) if (est_h + 44 <= upper_h) else max(32, (scr_h - est_h) // 2))
hb_root, err_p = "/home/mike/www/mikelev.in", pathlib.Path("/tmp/honeybot_ull_greet.err")
use_tw = os.path.isfile(f"{hb_root}/imports/ascii_displays.py")
if use_tw:
    tw_code = f"import base64, sys; sys.path.insert(0, {hb_root!r}); from imports.ascii_displays import run_typewriter_card; run_typewriter_card(base64.b64decode(sys.argv[1]).decode('utf-8'), hold=float(sys.argv[2]))"
    exec_argv = [py_exe, "-u", "-c", tw_code, b64_arg, f"{dur:.2f}"]
else:
    env["ULL_BANNER"] = "\033[?25l\n" + "".join(f"  \033[1;{92 if i == 0 else 97}m{ln}\033[0m\n" for i, ln in enumerate(lines))
    exec_argv = ["sh", "-c", f'printf "%s" "$ULL_BANNER"; sleep {dur:.2f}']
with open(err_p, "w", encoding="utf-8") as ef:
    cmd = ["alacritty", "--title", "honeybot_ull_greet", "--class", "honeybot_ull_greet", "-o", 'window.decorations="None"', "-o", "window.opacity=0.96", "-o", 'colors.primary.background="#070d14"', "-o", f"window.dimensions={{columns={cols}, lines={rows}}}", "-o", f"window.position={{x={px0}, y={py0}}}", "-o", "font.size=19.0", "-e", *exec_argv]
    proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=ef, start_new_session=True, close_fds=True)
wid, win_w, win_h = "", est_w, est_h
for _ in range(30):
    if shutil.which("wmctrl", path=p_env):
        rw = subprocess.run(["wmctrl", "-lG"], env=env, capture_output=True, text=True, check=False)
        for ln in (rw.stdout or "").splitlines():
            if "honeybot_ull_greet" in ln:
                pts = ln.split()
                wid = pts[0]
                if len(pts) >= 6 and pts[4].isdigit() and pts[5].isdigit():
                    win_w, win_h = int(pts[4]), int(pts[5])
                break
    if wid or proc.poll() is not None:
        break
    time.sleep(0.02)
px, py = px0, py0
if wid and shutil.which("wmctrl", path=p_env):
    px, py = max(0, (scr_w - win_w) // 2), ((36 + max(0, (upper_h - 36 - win_h) // 2)) if (win_h + 44 <= upper_h) else max(32, (scr_h - win_h) // 2))
    subprocess.run(["wmctrl", "-i", "-r", wid, "-b", "add,above,skip_taskbar,skip_pager"], env=env, check=False)
    subprocess.run(["wmctrl", "-i", "-r", wid, "-e", f"0,{px},{py},-1,-1"], env=env, check=False)
    subprocess.run(["wmctrl", "-i", "-a", wid], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
if wid and shutil.which("xdotool", path=p_env):
    subprocess.run(["xdotool", "windowraise", wid], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
chime_wav, aplay_exe, chime_ok = f"{hb_root}/assets/sounds/quiet_arrive.wav", shutil.which("aplay", path=p_env), False
if chime_on and wid and proc.poll() is None and aplay_exe and os.path.isfile(chime_wav):
    subprocess.Popen([aplay_exe, "-q", "-D", "default", chime_wav], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    chime_ok = True
time.sleep(0.08)
alive = (proc.poll() is None) and bool(wid)
above_ok = bool(alive and shutil.which("xprop", path=p_env) and "_NET_WM_STATE_ABOVE" in (subprocess.run(["xprop", "-id", wid, "_NET_WM_STATE"], env=env, capture_output=True, text=True, check=False).stdout or ""))
x11_ms = round((time.perf_counter() - t0) * 1000, 1)
err_txt = (err_p.read_text(encoding="utf-8", errors="ignore").strip().splitlines() or [""])[-1] if err_p.is_file() else ""
pathlib.Path("/tmp/honeybot_ull_greet_last.json").write_text(json.dumps({"ok": alive, "wid": wid, "pos": [px, py], "spawn_pos": [px0, py0], "size": [win_w, win_h], "above": above_ok, "tw": use_tw, "chime": chime_ok, "py": py_exe, "x11_ms": x11_ms, "err": err_txt, "ts": int(time.time())}) + "\n", encoding="utf-8")
if not alive:
    print(f"ULL_GREET_FAIL wid={wid or 'none'} rc={proc.poll()} x11_ms={x11_ms} err={err_txt!r}")
    sys.exit(1)
print(f"ULL_GREET_OK wid={wid} pos={px},{py} above={above_ok} tw={use_tw} chime={chime_ok} x11_ms={x11_ms}")
'''


def _parse_yt_bool(raw: str, default: bool) -> bool:
    s = (raw or "").strip().lower()
    if s in ("1", "true", "yes", "on", "enable", "enabled"):
        return True
    if s in ("0", "false", "no", "off", "mute", "quiet", "disable", "disabled"):
        return False
    return default


def _vault_or_env_yt_var(name: str) -> str:
    """Read live ~/.config/pipulate/.env value first so CLI toggles apply immediately in running tmux daemons."""
    vault_val = _load_vault_env().get(name)
    if vault_val is not None and str(vault_val).strip() != "":
        return str(vault_val).strip()
    return str(os.environ.get(name) or "").strip()


def _resolve_yt_prime_chime(override=None) -> bool:
    """Return True when Pipulate Prime local speaker chimes are enabled (default True)."""
    if override is not None:
        return bool(override)
    return _parse_yt_bool(_vault_or_env_yt_var("PIPULATE_YT_PRIME_CHIME"), default=True)


def _resolve_yt_stream_chime(override=None) -> bool:
    """Return True when Honeybot broadcast ba-BING / BING-ba chimes are enabled (default True)."""
    if override is not None:
        return bool(override)
    return _parse_yt_bool(_vault_or_env_yt_var("PIPULATE_YT_STREAM_CHIME"), default=True)


def _resolve_yt_ull_greet(override=None) -> bool:
    """Return True when automatic ULL arrival greeting is enabled (PIPULATE_YT_ULL_GREET=1)."""
    if override is not None:
        return bool(override)
    return _parse_yt_bool(_get_vault_var("PIPULATE_YT_ULL_GREET"), default=False)


def _format_ytwatch_fx_summary() -> str:
    return (
        f"prime_chime={'on' if _resolve_yt_prime_chime() else 'off'}, "
        f"stream_chime={'on' if _resolve_yt_stream_chime() else 'off'}, "
        f"ull_greet={'on' if _resolve_yt_ull_greet() else 'off'}"
    )


def should_trigger_ull_arrive(prev_viewers: int, cur_viewers: int, is_live: bool = True) -> bool:
    """True on any positive live concurrent viewer increment, including a solo 0 -> 1 arrival."""
    return bool(is_live) and int(cur_viewers) > max(0, int(prev_viewers)) and int(cur_viewers) >= 1


HONEYBOT_SOUNDS_DIR = "/home/mike/www/mikelev.in/assets/sounds"
_hb_chimes_staged = False


def _ensure_honeybot_chime_wavs(force: bool = False) -> bool:
    """Lazily synthesize and stage quiet_arrive.wav (ba-BING) + quiet_clear.wav (BING-ba) to Honeybot."""
    global _hb_chimes_staged
    import subprocess
    up_p, dn_p = _ensure_quiet_arrive_wav(), _ensure_quiet_clear_wav()
    if not (up_p and dn_p and Path(up_p).is_file() and Path(dn_p).is_file()):
        return False
    if _hb_chimes_staged and not force:
        return True
    if not force:
        chk = f"test -s {HONEYBOT_SOUNDS_DIR}/quiet_arrive.wav && test -s {HONEYBOT_SOUNDS_DIR}/quiet_clear.wav"
        if subprocess.run([*_hb_ssh_args(4), chk], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False).returncode == 0:
            _hb_chimes_staged = True
            return True
    subprocess.run([*_hb_ssh_args(4), f"mkdir -p {HONEYBOT_SOUNDS_DIR}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
    scp_base = ["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o", "ControlMaster=auto", "-o", f"ControlPath={HONEYBOT_SSH_MUX_SOCK}"]
    r1 = subprocess.run([*scp_base, str(up_p), f"{HONEYBOT_SSH_HOST}:{HONEYBOT_SOUNDS_DIR}/quiet_arrive.wav"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8, check=False)
    r2 = subprocess.run([*scp_base, str(dn_p), f"{HONEYBOT_SSH_HOST}:{HONEYBOT_SOUNDS_DIR}/quiet_clear.wav"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8, check=False)
    ok = (r1.returncode == 0) and (r2.returncode == 0)
    _hb_chimes_staged = _hb_chimes_staged or ok
    return ok


def _play_honeybot_stream_chime(direction: str = "up", enabled: bool = True, force: bool = False, dry_run: bool = False, wait: bool = False) -> bool:
    """Play ba-BING (quiet_arrive.wav) or BING-ba (quiet_clear.wav) on Honeybot's audio bus over warm SSH."""
    import subprocess
    is_up = str(direction).strip().lower() in ("up", "arrive", "+")
    fname = "quiet_arrive.wav" if is_up else "quiet_clear.wav"
    if not force and (not enabled or not _resolve_yt_stream_chime()):
        return False
    if dry_run:
        return True
    if not _ensure_honeybot_chime_wavs():
        return False
    rmt = (
        "export PATH=\"$PATH:/run/current-system/sw/bin\"; "
        "export XDG_RUNTIME_DIR=\"${XDG_RUNTIME_DIR:-/run/user/$(id -u)}\"; "
        f"nohup aplay -q -D default {HONEYBOT_SOUNDS_DIR}/{fname} </dev/null >/dev/null 2>&1 &"
    )
    if wait:
        ok = subprocess.run([*_hb_ssh_args(4), rmt], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False).returncode == 0
    else:
        subprocess.Popen([*_hb_ssh_args(4), rmt], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        ok = True
    if ok:
        print(f"[{_ytlog_ts()}] {'🔵' if is_up else '🟢'} [STREAM CHIME] Fired {'ba-BING' if is_up else 'BING-ba'} ({fname}) on Honeybot", flush=True)
    return ok


_yt_actor_salt = b""
_yt_actor_salt_date = ""


def _yt_chat_actor_tag(author: str, ts: int | None = None) -> str:
    """Return a midnight-rotating RAM-salted 'yt:<6hex>' BLAKE2s tag (raw handles never leave RAM)."""
    global _yt_actor_salt, _yt_actor_salt_date
    import hashlib
    import secrets
    import time
    norm = re.sub(r"\s+", " ", str(author or "").strip().lower())
    if not norm:
        return ""
    eff_ts = int(ts if ts is not None else time.time())
    d_str = datetime.fromtimestamp(eff_ts).strftime("%Y-%m-%d")
    if _yt_actor_salt_date != d_str or not _yt_actor_salt:
        _yt_actor_salt, _yt_actor_salt_date = secrets.token_bytes(16), d_str
    return "yt:" + hashlib.blake2s(f"{d_str}:{norm}".encode("utf-8"), key=_yt_actor_salt, digest_size=3).hexdigest()


def _build_yt_chat_pulses(msg: dict, channel_author: str = "", parsed_cmd=None, now_ts: float | None = None) -> list[tuple[str, str, int, str]]:
    """Build sanitized ('yt_chat', ...) and ('yt_cmd:<kind>', ...) pulse tuples for a non-self live chat item."""
    import time
    if not isinstance(msg, dict) or not (msg.get("text") or "").strip():
        return []
    author = str(msg.get("author") or "")
    if _is_self_chat_author(author, channel_author):
        return []
    eff_now = int(now_ts if now_ts is not None else time.time())
    raw_usec = str(msg.get("timestamp_usec") or "").strip()
    msg_ts = (int(raw_usec) // 1_000_000) if raw_usec.isdigit() else eff_now
    if msg_ts <= 0 or abs(eff_now - msg_ts) > 600:
        msg_ts = eff_now
    atag = _yt_chat_actor_tag(author, ts=msg_ts)
    pulses = [("yt_chat", "", msg_ts, atag)]
    if parsed_cmd:
        kind, arg = parsed_cmd
        cmd_dim = f"#{int(arg)}" if (kind == "jukebox" and arg is not None) else ("911" if kind == "optics" else ("418" if kind == "teapot" else ("vim" if kind == "journal" else ("headroom" if kind == "max" else ("card" if kind == "pinball" else ("rewind" if kind == "restart" else ""))))))
        pulses.append((f"yt_cmd:{kind}", cmd_dim, msg_ts, atag))
    return pulses


def _ship_honeybot_yt_pulses(events, dry_run: bool = False) -> list[dict]:
    """Non-blockingly ship sanitized YouTube impulses over warm SSH into Honeybot's pulse_events."""
    import base64
    import shlex
    import subprocess
    import time
    batch = []
    for item in (events or ()):
        ev, dm, ts_v, atag = item if len(item) == 4 else (item[1], item[2], item[3], item[4])
        ev_s = re.sub(r"[^A-Za-z0-9_:.-]", "", str(ev or ""))[:40]
        dm_s = re.sub(r"[^A-Za-z0-9_:+.#-]", "", str(dm or ""))[:40]
        tg_s = re.sub(r"[^a-z0-9:]", "", str(atag or "").lower())[:16]
        if ev_s:
            batch.append({"surface": "yt", "event": ev_s, "dim": dm_s, "ts": int(ts_v or time.time()), "actor_tag": tg_s})
    if not batch or dry_run:
        return batch
    b64 = base64.b64encode(json.dumps(batch).encode("utf-8")).decode("ascii")
    rmt_py = (
        "import base64, json, os, sys; os.environ['HONEYBOT_DB_READONLY'] = '1'; "
        "sys.path.insert(0, '/home/mike/www/mikelev.in/scripts'); from db import db; "
        "os.environ.pop('HONEYBOT_DB_READONLY', None); "
        "evs = json.loads(base64.b64decode(sys.argv[1]).decode('utf-8')) if hasattr(db, 'record_external_pulse') else []; "
        "has_tbl = bool(db.get_conn().execute(\"SELECT 1 FROM sqlite_master WHERE type='table' AND name='pulse_events'\").fetchone()) if evs else True; "
        "db.init_db() if not has_tbl else None; "
        "[db.record_external_pulse(e['surface'], e['event'], e['dim'], ts=e['ts'], actor_tag=e['actor_tag'], commit=False) for e in evs]; "
        "db.get_conn().commit() if evs else None"
    )
    try:
        subprocess.Popen([*_hb_ssh_args(4), f"python3 -c {shlex.quote(rmt_py)} {shlex.quote(b64)}"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass
    return batch


def trigger_ull_greeting(message=None, duration=9.5, poll_ms=0.0, trigger="manual", force=False, dry_run=False, chime=None) -> dict:
    """Pop a bare-minimum frameless greeting on Honeybot :10.0 over warm SSH without cutting audio."""
    global _last_ull_greet_ts
    import base64
    import subprocess
    import time
    auto_on = _resolve_yt_ull_greet()
    stream_chime = _resolve_yt_stream_chime() if chime is None else bool(chime)
    if not force and not auto_on:
        return {"fired": False, "chime": False, "reason": "disabled", "auto_greet": auto_on}
    now_ts = time.time()
    if not force and _last_ull_greet_ts > 0 and (now_ts - _last_ull_greet_ts) < YT_ULL_GREET_COOLDOWN:
        return {"fired": False, "chime": False, "reason": "cooldown", "auto_greet": auto_on}
    msg = (message or DEFAULT_ULL_GREET_MESSAGE).strip()
    if dry_run:
        print(f"⚡ [DRY RUN] ULL Greeting -> {HONEYBOT_SSH_HOST} ({duration:.1f}s, auto_greet={auto_on}, stream_chime={stream_chime}): {msg.replace(chr(10), ' | ')}")
        return {"fired": False, "chime": False, "dry_run": True, "auto_greet": auto_on, "stream_chime": stream_chime}
    if stream_chime:
        _ensure_honeybot_chime_wavs()
    msg_b64 = base64.b64encode(msg.encode("utf-8")).decode("ascii")
    t0 = time.perf_counter()
    guard_stage = "0" if (force and trigger == "manual") else "1"
    res = subprocess.run([*_hb_ssh_args(4), "python3", "-", f"{float(duration):.2f}", msg_b64, "1" if stream_chime else "0", guard_stage], input=_HONEYBOT_ULL_GREET_HELPER, capture_output=True, text=True, timeout=6, check=False)
    prime_x11_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    out_s = (res.stdout or "").strip()
    fired_ok = (res.returncode == 0) and ("ULL_GREET_OK" in out_s)
    chime_ok = fired_ok and ("chime=True" in out_s)
    if fired_ok:
        _last_ull_greet_ts = now_ts
    m_x11, m_wid, m_pos = re.search(r"x11_ms=([\d.]+)", out_s), re.search(r"wid=(\S+)", out_s), re.search(r"pos=(\S+)", out_s)
    x11_ms, wid_s, pos_s = (float(m_x11.group(1)) if m_x11 else 0.0), (m_wid.group(1) if m_wid else "none"), (m_pos.group(1) if m_pos else "?")
    ssh_ms, chain_ms = round(max(0.0, prime_x11_ms - x11_ms), 1), round(float(poll_ms or 0.0) + prime_x11_ms, 1)
    diag_s = "" if fired_ok else f" out={out_s!r} stderr={(res.stderr or '').strip()!r}"
    print(f"[{_ytlog_ts()}] {'⚡' if fired_ok else '❌'} [ULL GREET] ({trigger}) wid={wid_s} pos={pos_s} chime={chime_ok} poll_ms={float(poll_ms or 0.0):.1f} ssh_ms={ssh_ms:.1f} x11_ms={x11_ms:.1f} total_ms={chain_ms:.1f} rc={res.returncode}{diag_s}", flush=True)
    return {"fired": fired_ok, "chime": chime_ok, "wid": wid_s, "pos": pos_s, "poll_ms": float(poll_ms or 0.0), "ssh_ms": ssh_ms, "x11_ms": x11_ms, "total_ms": chain_ms, "rc": res.returncode}


_armed_pinball_due_ts: float | None = None
_armed_weebo_due_ts: float | None = None


def arm_pinball_welcome_timer(cur_viewers: int, delay_sec: float = YT_PINBALL_ARRIVE_DELAY_SEC, now_ts: float | None = None) -> float:
    """Hold the WOPR -> Pinball Goal Board welcome for 75s so newcomers settle in un-ambushed."""
    global _armed_pinball_due_ts
    if int(cur_viewers or 0) < 2:
        return 0.0
    _armed_pinball_due_ts = float(time.time() if now_ts is None else now_ts) + max(1.0, float(delay_sec))
    print(f"[{_ytlog_ts()}] 🕹️ [PINBALL ARMED] Holding welcome board for {int(round(delay_sec))}s (fires if >=2 viewers stay)...", flush=True)
    return _armed_pinball_due_ts


def poll_armed_pinball_welcome(cur_viewers: int, clear_max: int = YT_VIEWER_CLEAR_MAX, is_live: bool = True, now_ts: float | None = None, greet_fn=None, pop_fn=None) -> str:
    """Disarm pending 75s Pinball welcome if viewers drop <2; fire WOPR -> WOMP board once invested."""
    global _armed_pinball_due_ts
    if _armed_pinball_due_ts is None or _armed_pinball_due_ts <= 0.0:
        return "idle"
    min_v = max(2, int(clear_max) + 1) if int(clear_max) >= 0 else 2
    if (not is_live) or int(cur_viewers or 0) < min_v:
        _armed_pinball_due_ts = 0.0
        print(f"[{_ytlog_ts()}] 🛑 [PINBALL DISARMED] Viewers dropped to {int(cur_viewers or 0)} (<{min_v}) before {YT_PINBALL_ARRIVE_DELAY_SEC}s welcome.", flush=True)
        return "disarmed"
    if float(time.time() if now_ts is None else now_ts) < _armed_pinball_due_ts:
        return "armed"
    _armed_pinball_due_ts = 0.0
    greet_res = (greet_fn or trigger_ull_greeting)(trigger="invested_75s", chime=False)
    (pop_fn or sync_honeybot_pinball_turn)("arrive_pop", pop_card=True, greet_fired=bool((greet_res or {}).get("fired")))
    print(f"[{_ytlog_ts()}] 🕹️ [PINBALL 75S WELCOME] >={min_v} viewers invested ({int(cur_viewers)} watching) — inviting to Pinball!", flush=True)
    return "fired"


def arm_skinner_headroom_timer(cur_viewers: int, delay_sec: float = YT_MAX_ARRIVE_DELAY_SEC, weebo_spec=None, now_ts: float | None = None, roll_override: int | None = None) -> float:
    """Roll VR-12 on <=1 -> >=2 arrival and arm a 4-minute sustained->=2 timer instead of ambushing at 0s."""
    global _armed_weebo_due_ts
    if int(cur_viewers or 0) < 2:
        return 0.0
    mode, odds, _ = parse_ytmax_mode(weebo_spec)
    if mode == "off":
        return 0.0
    eff_now = float(time.time() if now_ts is None else now_ts)
    if mode == "skinner" and odds > 1:
        roll = int(roll_override) if roll_override is not None else (secrets.randbelow(odds) + 1)
        if roll != 1:
            print(f"[{_ytlog_ts()}] 🎲 [SKINNER VR-{odds}] Roll {roll}/{odds} — holding Max Headroom in reserve.", flush=True)
            return 0.0
        _armed_weebo_due_ts = eff_now + max(1.0, float(delay_sec))
        print(f"[{_ytlog_ts()}] 🎰 [SKINNER JACKPOT 1/{odds} ARMED] Holding Max Headroom for {int(round(delay_sec))}s (fires if >=2 viewers stay)...", flush=True)
        return _armed_weebo_due_ts
    _armed_weebo_due_ts = eff_now + max(1.0, float(delay_sec))
    print(f"[{_ytlog_ts()}] 🎭 [MAX ARMED] Holding Max Headroom for {int(round(delay_sec))}s (fires if >=2 viewers stay)...", flush=True)
    return _armed_weebo_due_ts


def poll_armed_skinner_headroom(cur_viewers: int, clear_max: int = YT_VIEWER_CLEAR_MAX, is_live: bool = True, now_ts: float | None = None, fire_fn=None) -> str:
    """Disarm pending Max timer if viewers drop <2; fire once the 4-minute >=2 dwell completes."""
    global _armed_weebo_due_ts
    if _armed_weebo_due_ts is None or _armed_weebo_due_ts <= 0.0:
        return "idle"
    min_v = max(2, int(clear_max) + 1) if int(clear_max) >= 0 else 2
    if (not is_live) or int(cur_viewers or 0) < min_v:
        _armed_weebo_due_ts = 0.0
        print(f"[{_ytlog_ts()}] 🛑 [SKINNER DISARMED] Viewers dropped to {int(cur_viewers or 0)} (<{min_v}) before 4m Max timer.", flush=True)
        return "disarmed"
    if float(time.time() if now_ts is None else now_ts) < _armed_weebo_due_ts:
        return "armed"
    _armed_weebo_due_ts = 0.0
    print(f"[{_ytlog_ts()}] 🎰 [SKINNER 4M PAYOUT] >={min_v} viewers sustained ({int(cur_viewers)} watching) — summoning Max Headroom!", flush=True)
    return "fired" if bool((fire_fn or _trigger_ytwatch_weebo)(cur_viewers=cur_viewers, skip_roll=True)) else "cooldown"


def _trigger_ytwatch_weebo(weebo_spec=None, duration=None, cur_viewers=None, skip_roll: bool = False):
    """Fire an undampened non-blocking centered Weebo popup on Honeybot :10.0 when >=2 viewers are watching."""
    global _last_weebo_trigger_ts
    import subprocess
    import time
    eff_v = int(_load_ytwatch_state().get("concurrent_viewers") or 0) if cur_viewers is None else int(cur_viewers)
    if eff_v < 2:
        return False
    mode, odds, cfg_spec = parse_ytmax_mode(weebo_spec)
    if mode == "off":
        return False
    if not skip_roll and mode == "skinner" and odds > 1:
        roll = secrets.randbelow(odds) + 1
        if roll != 1:
            print(f"[{_ytlog_ts()}] 🎲 [SKINNER VR-{odds}] Roll {roll}/{odds} — holding Max Headroom in reserve.", flush=True)
            return
        print(f"[{_ytlog_ts()}] 🎰 [SKINNER JACKPOT 1/{odds}] Variable-ratio payout hit — summoning Max Headroom!", flush=True)
    now_ts = time.time()
    if _last_weebo_trigger_ts == 0.0:
        _last_weebo_trigger_ts = float(_load_ytwatch_state().get("last_weebo_trigger") or 0.0)
    elapsed = now_ts - _last_weebo_trigger_ts
    if _last_weebo_trigger_ts > 0 and elapsed < YT_WEEBO_CLOBBER_GUARD:
        print(
            f"[{_ytlog_ts()}] 🛡️ [WEEBO GUARD] Cooldown active ({elapsed:.0f}s < {YT_WEEBO_CLOBBER_GUARD}s) — skipping overlapping trigger.",
            flush=True,
        )
        return
    repo_root = Path(__file__).resolve().parents[2]
    weebo_script = repo_root / "scripts" / "weebo.py"
    if not weebo_script.is_file():
        return
    chosen = cfg_spec
    if chosen.lower() == "auto":
        chosen = "clip-mike-headroom"
        local_lib = Path.home() / ".local" / "share" / "pipulate" / "weebo"
        if local_lib.is_dir():
            files = [p for p in local_lib.iterdir() if p.is_file()]
            files.sort(
                key=lambda x: (
                    x.suffix.lower() in (".mov", ".mp4", ".webm", ".mkv"),
                    x.stat().st_mtime,
                ),
                reverse=True,
            )
            for p in files:
                stem_l = p.stem.lower()
                if any(k in stem_l for k in ("clip-mike-headroom", "mike-headroom", "headroom", "max", "halloween")):
                    chosen = p.stem
                    break
    try:
        _last_weebo_trigger_ts = now_ts
        st = _load_ytwatch_state()
        st["last_weebo_trigger"] = now_ts
        _save_ytwatch_state(st)
        cmd = [sys.executable, str(weebo_script), "--remote", "--auto-max", str(chosen)]
        if duration is not None:
            cmd.append(str(duration))
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        dur_lbl = f"{duration:g}s" if duration is not None else "full-clip"
        print(f"[{_ytlog_ts()}] 🎭 [WEEBO] Auto-popped '{chosen}' ({dur_lbl}) on Honeybot :10.0 for viewer arrival!", flush=True)
        return True
    except Exception:
        return False


def canonical_stage_article_key(raw_art: str) -> str:
    """Normalize Honeybot stage article strings (#ID cards vs legacy rank tuples) to one canonical identity."""
    s = str(raw_art or "").strip()
    if not s:
        return ""
    m_id = re.match(r"^#([1-9]\d*)\b", s)
    if m_id:
        return f"#{m_id.group(1)}"
    m_fn = re.search(r"(\d{4}-\d{2}-\d{2}-[A-Za-z0-9_.-]+\.(?:md|markdown))", s)
    if m_fn:
        fname = m_fn.group(1)
        try:
            hb_dir = str(Path(__file__).resolve().parents[2] / "remotes" / "honeybot" / "scripts")
            if hb_dir not in sys.path:
                sys.path.insert(0, hb_dir)
            import content_loader as _cl
            tcfg = load_targets().get("1", DEFAULT_TARGETS["1"])
            aid = (_cl.get_jukebox_catalog(posts_dir=Path(tcfg["path"]).expanduser()).get("index_map") or {}).get(fname)
            if aid:
                return f"#{int(aid)}"
        except Exception:
            pass
        return fname
    return " ".join(s.lower().split())


_hb_last_phase = ""
_HONEYBOT_PHASE_PY = r"""
import json, pathlib, re, time
now, phase, up_s, cmds = time.time(), "story", 0, []
try:
    sp = pathlib.Path("/tmp/honeybot-stream.py.lock").read_text("utf-8", "ignore").strip()
    up_s = max(0, int(now - pathlib.Path(f"/proc/{sp}").stat().st_mtime)) if sp.isdigit() else 0
except OSError: pass
try: st = json.loads(pathlib.Path("/tmp/honeybot_stage.json").read_text("utf-8", "ignore"))
except Exception: st = {}
art, focus, s_raw = str(st.get("article") or "").strip(), str(st.get("hud_focus") or "").strip().lower(), str(st.get("speaker") or "").strip().lower()
ap, tk, op = pathlib.Path("/tmp/honeybot_reboot_alice.ts"), pathlib.Path("/tmp/honeybot_ticker.txt"), pathlib.Path("/tmp/honeybot_optics_slot.json")
try: alice_on = ap.is_file() and -5.0 <= (now - float(ap.read_text("utf-8", "ignore").strip() or 0)) <= 300.0
except Exception: alice_on = False
for p in (() if (alice_on or op.is_file()) else pathlib.Path("/proc").glob("[0-9]*/cmdline")):
    try: cmds.append(p.read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore"))
    except OSError: pass
blob = "\n".join(cmds)
if alice_on: phase = "reboot_alice"
elif tk.is_file() and tk.read_text("utf-8", "ignore").strip().startswith("SCHEDULED RESET IN"): phase = "reboot_warn"
elif op.is_file() or "/tmp/honeybot_ytapp_profile" in blob or "optics_triptych" in blob: phase = "911_optics"
elif "HONEYBOT_LIVE_VIM" in blob: phase = "live_vim"
elif m_r := re.search(r"(?:honeybot_report_([a-z0-9_-]+)\.ansi|forest\.py\s+([a-z0-9_-]+))", blob): phase = f"report:{m_r.group(1) or m_r.group(2)}"
elif m_p := re.search(r"from imports\.ascii_displays import patronus.*?\s([a-z0-9_-]+)\s*$", blob, re.M): phase = f"patronus:{m_p.group(1)}"
elif "honeybot_media_overlay" in blob: phase = "weebo_media"
elif focus in ("logs", "js", "md", "cast"): phase = f"overture/intermission:{focus}"
print(json.dumps({"phase": phase, "article": art, "speaker": s_raw, "uptime_s": up_s}))
"""


def format_honeybot_phase_tag(info: dict | None) -> str:
    if not isinstance(info, dict) or not info:
        return ""
    ph = re.sub(r"\s+", "_", str(info.get("phase") or "story").strip())
    art_k = (canonical_stage_article_key(str(info.get("article") or "")).split() or [""])[0]
    s_raw = str(info.get("speaker") or "").strip().lower()
    spk = {"left": "mike", "right": "shipmunk", "narrator": "norma", "transient": "signal"}.get(s_raw, s_raw)
    return (f"{'story:' + art_k if art_k else 'story'}({spk})" if spk else (f"story:{art_k}" if art_k else "story")) if ph in ("", "story") else (f"{ph}@{art_k}" if art_k else ph)


def probe_honeybot_live_phase(dry_run: bool = False, timeout: int = 3) -> dict:
    if dry_run:
        return {"phase": "story", "article": "", "speaker": "norma", "uptime_s": 0}
    try:
        res = subprocess.run([*_hb_ssh_args(3), "python3", "-"], input=_HONEYBOT_PHASE_PY, capture_output=True, text=True, timeout=timeout, check=False)
        out = (res.stdout or "").strip()
        return json.loads(out) if res.returncode == 0 and out.startswith("{") else {}
    except Exception:
        return {}


def _resolve_drop_phase(fallback_art: str = "", st_obj: dict | None = None, dry_run: bool = False) -> str:
    global _hb_last_phase
    if isinstance(st_obj, dict):
        foc = str(st_obj.get("hud_focus") or "").strip().lower()
        cand = format_honeybot_phase_tag({"phase": f"overture/intermission:{foc}" if foc else "story", "article": st_obj.get("article") or fallback_art, "speaker": st_obj.get("speaker", "")})
    else:
        cand = format_honeybot_phase_tag(probe_honeybot_live_phase(dry_run=dry_run))
    if cand:
        _hb_last_phase = cand
    elif not _hb_last_phase and fallback_art:
        _hb_last_phase = format_honeybot_phase_tag({"phase": "story", "article": fallback_art})
    return _hb_last_phase


def inspect_ytreboot_audience(dry_run: bool = False, state_override: dict | None = None, phase_override: dict | None = None) -> dict:
    st = dict(_load_ytwatch_state() if state_override is None else state_override)
    cm, vid, cur_v = max(0, _resolve_yt_clear_max()), str(st.get("video_id") or "").strip(), int(st.get("concurrent_viewers") or 0)
    if not dry_run and state_override is None and vid:
        fv = _fetch_yt_concurrent_viewers_keepalive(vid)[0]
        cur_v = int(fv) if fv is not None else cur_v
    pm = _restore_presence_machine(st, time.monotonic(), clear_max=cm, max_age=43200.0)
    if pm.in_ground is None:
        pm.observe(cur_v, time.monotonic())
    ph_info = probe_honeybot_live_phase(dry_run=dry_run) if phase_override is None else phase_override
    beat = format_honeybot_phase_tag(ph_info) or canonical_stage_article_key(str(st.get("hb_stage_article") or "")) or "unknown"
    up_s = int((ph_info or {}).get("uptime_s") or 0)
    up_lbl = f"{up_s // 3600}h {(up_s % 3600) // 60}m" if up_s >= 3600 else (f"{up_s // 60}m {up_s % 60}s" if up_s >= 60 else f"{up_s}s")
    return {"viewers": cur_v, "clear_max": cm, "external_knocked_off": max(0, cur_v - cm), "presence": pm.status_summary(), "beat": beat, "uptime": up_lbl}


def run_youtube_watch(
    channel=None,
    loop=False,
    interval=30,
    topic=None,
    init_topic=False,
    notify_once=False,
    ding=True,
    daemon_action=None,
    dry_run=False,
    clear_max=None,
    dwell=None,
    chime_dir=None,
    persist_channel=False,
):
    """Check or continuously monitor YouTube Live viewers + chat/comments on Prime."""
    import subprocess
    import time
    saved_ch = _get_vault_var("PIPULATE_YT_CHANNEL").strip()
    if saved_ch.lower().lstrip("@") in _YTWATCH_RESERVED_ACTIONS:
        _save_vault_var("PIPULATE_YT_CHANNEL", "@MikeLevin")
    if persist_channel and channel and not dry_run:
        norm_ch = _normalize_channel_setting(channel)
        if norm_ch:
            _save_vault_var("PIPULATE_YT_CHANNEL", norm_ch)
    if daemon_action == "help":
        print("🔭 ytwatch [status|start|stop|restart|reset|log|clear|dwell|chime|greet|quiet|unmute|help] [--channel @Handle]")
        return 0
    if daemon_action in ("reset", "reset-peak"):
        if dry_run:
            print("📡 [DRY RUN] Would reset ytwatch session peak_viewers to current concurrent viewers.")
            return 0
        try:
            st_now = fetch_youtube_live_state(_normalize_yt_url(channel or _get_vault_var("PIPULATE_YT_CHANNEL")))
            cur_v = int(st_now.get("concurrent_viewers") or 0)
            cur_vid = str(st_now.get("video_id") or "")
            cur_t = str(st_now.get("title") or "")
        except Exception:
            st_p = _load_ytwatch_state()
            cur_v = int(st_p.get("concurrent_viewers") or 0)
            cur_vid = str(st_p.get("video_id") or "")
            cur_t = str(st_p.get("title") or "")
        now_int = int(time.time())
        st_p = _load_ytwatch_state()
        st_p["video_id"] = cur_vid
        st_p["title"] = cur_t
        st_p["concurrent_viewers"] = cur_v
        st_p["peak_viewers"] = cur_v
        st_p["peak_reset_at"] = now_int
        st_p["alerted_in_run"] = False
        st_p["updated_at"] = now_int
        if cur_vid:
            pm_r = ViewerPresenceMachine(ground_floor=max(0, _resolve_yt_clear_max(clear_max)), base_dwell_sec=float(_resolve_yt_dwell_secs(dwell) or 60))
            pm_r.observe(cur_v, time.monotonic())
            st_p["presence"], st_p["presence_saved_at"] = pm_r.to_dict(), round(time.time(), 3)
        _save_ytwatch_state(st_p)
        if cur_vid:
            sync_live_video_id(state={"video_id": cur_vid, "title": cur_t, "concurrent_viewers": cur_v, "is_live": True}, push_remote=True, reset_peak=True)
        else:
            _sync_honeybot_viewers(cur_v, running=True, video_id=cur_vid, peak=cur_v, push_remote=True)
        print(f"🔄 Reset ytwatch session peak -> {cur_v} (video={cur_vid or 'NONE'}).")
        return _manage_ytwatch_daemon("restart", interval=interval, channel=(channel if persist_channel else None))
    if daemon_action in ("quiet", "mute", "unmute", "party"):
        turn_on = (chime_dir not in ("0", "off", "false")) if daemon_action in ("unmute", "party") else (chime_dir in ("0", "off", "false", "unmute"))
        val = "1" if turn_on else "0"
        if not dry_run:
            _save_vault_var("PIPULATE_YT_PRIME_CHIME", val)
            _save_vault_var("PIPULATE_YT_STREAM_CHIME", val)
            _save_vault_var("PIPULATE_YT_ULL_GREET", val)
        verb = "[DRY RUN] Would set" if dry_run else "Saved"
        icon = "🎉" if turn_on else "🔇"
        state_lbl = "ON" if turn_on else "OFF"
        print(
            f"{icon} {verb} ALL crowd triggers {state_lbl} -> prime_chime={state_lbl.lower()}, "
            f"stream_chime={state_lbl.lower()}, ull_greet={state_lbl.lower()} (ytwatch telemetry stays live)."
        )
        return 0
    if daemon_action == "chime":
        eff_cm = _resolve_yt_clear_max(clear_max)
        up_p = _ensure_quiet_arrive_wav()
        dn_p = _ensure_quiet_clear_wav()
        toks_c = (chime_dir or "").strip().lower().split()
        mode_c = toks_c[0] if toks_c else "toggle"
        arg_c = toks_c[1] if len(toks_c) > 1 else ""
        prefix_c = "[DRY RUN] " if dry_run else ""
        cm_s = "off" if eff_cm < 0 else str(eff_cm)
        force_local = False
        if mode_c == "status":
            print(
                f"🎶 Chime & Greet Routing: {_format_ytwatch_fx_summary()} | clear_max={cm_s} "
                "(Usage: `chime` flip Prime | `chime [on|off|status|test|up|down]` | `chime stream [on|off|test]`)"
            )
            return 0
        if mode_c in ("stream", "hb", "honeybot") and arg_c in ("test", "both", "up", "arrive", "+", "down", "clear", "-"):
            steps = [("up", "ba-BING (C5->G5)")] if arg_c in ("up", "arrive", "+") else ([("down", "BING-ba (G5->C5)")] if arg_c in ("down", "clear", "-") else [("up", "ba-BING (C5->G5)"), ("down", "BING-ba (G5->C5)")])
            ok_all = True
            for idx_s, (d_key, _) in enumerate(steps):
                if idx_s > 0 and not dry_run:
                    time.sleep(0.65)
                ok_all = _play_honeybot_stream_chime(d_key, force=True, dry_run=dry_run, wait=True) and ok_all
            lbl_s = " -> ".join(lbl for _, lbl in steps)
            print(f"🎶 {prefix_c}Honeybot stream chime: {lbl_s} -> {HONEYBOT_SSH_HOST}:{HONEYBOT_SOUNDS_DIR} ({_format_ytwatch_fx_summary()})")
            return 0 if ok_all else 1
        if mode_c in ("prime", "local") and arg_c in ("test", "both", "up", "arrive", "+", "down", "clear", "-"):
            force_local, mode_c = True, ("test" if arg_c in ("test", "both") else arg_c)
        elif mode_c in ("toggle", "flip", "on", "1", "unmute", "off", "0", "mute", "quiet", "prime", "local"):
            cur_p, cur_s = _resolve_yt_prime_chime(), _resolve_yt_stream_chime()
            if mode_c in ("toggle", "flip") or (mode_c in ("prime", "local") and not arg_c):
                new_p = not cur_p
            elif mode_c in ("prime", "local"):
                new_p = _parse_yt_bool(arg_c, not cur_p)
            else:
                new_p = mode_c in ("on", "1", "unmute")
            if not dry_run:
                _save_vault_var("PIPULATE_YT_PRIME_CHIME", "1" if new_p else "0")
                if new_p and not cur_p and ding:
                    _play_local_arrive_chime(True)
            verb = "[DRY RUN] Would set" if dry_run else "Saved"
            print(
                f"{'🔊' if new_p else '🔇'} {verb} Pipulate Prime local audio -> {'ON' if new_p else 'OFF'} "
                f"(stream_chime={'on' if cur_s else 'off'} & ntfy untouched; type `chime` to flip)."
            )
            return 0
        elif mode_c in ("stream", "hb", "honeybot", "both", "all", "none"):
            cur_p, cur_s = _resolve_yt_prime_chime(), _resolve_yt_stream_chime()
            if mode_c in ("stream", "hb", "honeybot"):
                new_p, new_s = cur_p, ((not cur_s) if not arg_c else _parse_yt_bool(arg_c, True))
            elif mode_c in ("both", "all"):
                new_p, new_s = True, True
            else:
                new_p, new_s = False, False
            if not dry_run:
                _save_vault_var("PIPULATE_YT_PRIME_CHIME", "1" if new_p else "0")
                _save_vault_var("PIPULATE_YT_STREAM_CHIME", "1" if new_s else "0")
                if new_s:
                    _ensure_honeybot_chime_wavs()
            verb = "[DRY RUN] Would set" if dry_run else "Saved"
            print(
                f"🎶 {verb} chime routing -> prime={'on' if new_p else 'off'}, stream={'on' if new_s else 'off'} "
                f"(ull_greet={'on' if _resolve_yt_ull_greet() else 'off'}; live daemon adopts automatically)."
            )
            return 0
        play_p = ding and (force_local or mode_c in ("test", "up", "arrive", "+", "down", "clear", "-") or _resolve_yt_prime_chime())
        play_s = ding and (not force_local) and _resolve_yt_stream_chime()
        if mode_c in ("up", "arrive", "+"):
            if not dry_run:
                _play_local_arrive_chime(play_p)
                _play_honeybot_stream_chime("up", enabled=play_s, wait=True)
            print(f"🔵 {prefix_c}Quiet-studio up-chime (C5->G5): {up_p} ({_format_ytwatch_fx_summary()})")
            return 0 if up_p else 1
        if mode_c in ("down", "clear", "-"):
            if not dry_run:
                _play_local_clear_chime(play_p)
                _play_honeybot_stream_chime("down", enabled=play_s, wait=True)
            print(f"🟢 {prefix_c}Quiet-studio down-chime (G5->C5): {dn_p} ({_format_ytwatch_fx_summary()})")
            return 0 if dn_p else 1
        if not dry_run:
            _play_local_arrive_chime(play_p)
            _play_honeybot_stream_chime("up", enabled=play_s, wait=True)
            time.sleep(0.65)
            _play_local_clear_chime(play_p)
            _play_honeybot_stream_chime("down", enabled=play_s, wait=True)
        print(
            f"🎶 {prefix_c}Calm-studio bounce pair: up={up_p} (C5->G5) -> down={dn_p} (G5->C5) "
            f"({_format_ytwatch_fx_summary()}, clear_max={cm_s}, dwell={_resolve_yt_dwell_secs(dwell)}s)"
        )
        return 0 if (up_p and dn_p) else 1
    if daemon_action == "greet":
        sub_g = (chime_dir or "").strip().lower()
        if sub_g in ("on", "1", "true", "enable", "enabled", "off", "0", "false", "disable", "disabled"):
            turn_on = sub_g in ("on", "1", "true", "enable", "enabled")
            if not dry_run:
                _save_vault_var("PIPULATE_YT_ULL_GREET", "1" if turn_on else "0")
            print(f"⚡ {'[DRY RUN] Would set' if dry_run else 'Saved'} PIPULATE_YT_ULL_GREET={'1' if turn_on else '0'} (auto arrival greeting={'ON' if turn_on else 'OFF'}; dry-fire anytime with `ytwatch greet`).")
            return 0
        if sub_g == "status":
            print(f"⚡ ULL Greeting: auto_greet={'ON' if _resolve_yt_ull_greet() else 'OFF'} | mux_sock={HONEYBOT_SSH_MUX_SOCK} (Usage: `ytwatch greet` dry-fire | `ytwatch greet on|off`)")
            return 0
        custom_g = chime_dir if (chime_dir and sub_g not in ("on", "1", "true", "enable", "enabled", "off", "0", "false", "disable", "disabled", "status")) else None
        res_g = trigger_ull_greeting(message=custom_g, trigger="manual", force=True, dry_run=dry_run)
        return 0 if (dry_run or res_g.get("fired")) else 1
    if daemon_action == "dwell":
        if dwell is not None:
            eff_dw = max(0, int(dwell))
            if not dry_run:
                _save_vault_var("PIPULATE_YT_VIEWER_DWELL", str(eff_dw))
            print(
                f"⏳ {'[DRY RUN] Would set' if dry_run else 'Saved'} PIPULATE_YT_VIEWER_DWELL={eff_dw}s "
                "(Piper TTS speaks only after sustained dwell; viewer_ntfy=off; live daemon adopts automatically)."
            )
            return 0
        print(
            f"⏳ Calm-studio Piper TTS dwell threshold: dwell={_resolve_yt_dwell_secs()}s | viewer_ntfy=off "
            "(Usage: `ytwatch dwell 60` | `ytwatch dwell 30` | `ytwatch chime [up|down]`)"
        )
        return 0
    if daemon_action == "clear":
        if clear_max is not None:
            if not dry_run:
                _save_vault_var("PIPULATE_YT_CLEAR_MAX", str(int(clear_max)))
            eff_cm = int(clear_max)
            mode_note = "disabled" if eff_cm < 0 else ("away / 0 viewers" if eff_cm == 0 else f"self-monitoring <= {eff_cm}")
            print(
                f"🟢 {'[DRY RUN] Would set' if dry_run else 'Saved'} PIPULATE_YT_CLEAR_MAX={eff_cm} "
                f"({mode_note}; live ytwatch daemon adopts automatically)."
            )
            return 0
        eff_cm = _resolve_yt_clear_max()
        print(
            f"🟢 Quiet-studio chime threshold: clear_max={'off' if eff_cm < 0 else eff_cm} "
            "(Usage: `ytwatch clear 1` self-monitoring | `ytwatch clear 0` away | `ytwatch clear off` | `ytwatch chime [up|down]`)"
        )
        return 0
    if daemon_action in ("daemon", "start", "restart", "stop", "status", "attach"):
        if dwell is not None and not dry_run and daemon_action in ("daemon", "start", "restart"):
            _save_vault_var("PIPULATE_YT_VIEWER_DWELL", str(max(0, int(dwell))))
        if dry_run:
            print(
                f"📡 [DRY RUN] ytwatch daemon_action={daemon_action} | interval={interval} | "
                f"clear_max={_resolve_yt_clear_max(clear_max)} | dwell={_resolve_yt_dwell_secs(dwell)}s | viewer_ntfy=off"
            )
            return 0
        return _manage_ytwatch_daemon(daemon_action, interval=interval, channel=channel, clear_max=clear_max)
    resolved_channel = _normalize_yt_url(channel or _get_vault_var("PIPULATE_YT_CHANNEL"))
    resolved_topic = (topic or _get_vault_var("PIPULATE_NTFY_TOPIC")).strip()
    if init_topic and not resolved_topic:
        send_ntfy_notification("YouTube Live monitor initialized", init_topic=True, dry_run=dry_run)
        resolved_topic = _get_vault_var("PIPULATE_NTFY_TOPIC")
    if dry_run:
        sample = 'var ytInitialPlayerResponse = {"videoDetails":{"videoId":"test1234567","isLive":true}};'
        parsed = _extract_yt_json(sample, "ytInitialPlayerResponse =")
        ok = (parsed.get("videoDetails") or {}).get("videoId") == "test1234567"
        t_label = "configured" if resolved_topic else "unconfigured"
        eff_cm_dry = _resolve_yt_clear_max(clear_max)
        eff_dw_dry = _resolve_yt_dwell_secs(dwell)
        eff_min_dry = _resolve_yt_alert_min(eff_cm_dry)
        print(
            f"📡 [DRY RUN] YouTube Watch: channel={resolved_channel} | min_viewers={eff_min_dry} | "
            f"clear_max={eff_cm_dry} | dwell={eff_dw_dry}s | viewer_ntfy=off | "
            f"discord={DISCORD_INVITE_CODE} (goal={DISCORD_FOUNDING_GOAL}) | ntfy={t_label} | parser_ok={ok}"
        )
        return 0 if ok else 1
    try:
        state = fetch_youtube_live_state(resolved_channel)
    except Exception as exc:
        print(f"❌ YouTube Watch fetch failed for {resolved_channel}: {exc}")
        return 1
    persisted = _load_ytwatch_state()
    same_title = (not persisted.get("title") or not state.get("title") or persisted.get("title") == state.get("title"))
    same_video = (persisted.get("video_id") == state["video_id"] and bool(state["video_id"]) and same_title)
    if state.get("video_id") and not same_video:
        sync_live_video_id(state=state, push_remote=True, reset_peak=True)
    seen_ids = set(persisted.get("seen_ids") or []) if same_video else set()
    had_prior_snapshot = bool(same_video and persisted.get("seen_ids") is not None)
    peak_viewers = int(persisted.get("peak_viewers") or 0) if same_video else 0
    prev_comments = persisted.get("comment_count") if same_video else state["comment_count"]
    last_viewer_alert = float(persisted.get("last_viewer_alert") or 0.0) if same_video else 0.0
    cooldown_active = (time.time() - last_viewer_alert) <= YT_VIEWER_ALERT_COOLDOWN
    alerted_in_run = bool(persisted.get("alerted_in_run")) if (same_video and state["concurrent_viewers"] >= YT_VIEWER_ALERT_MIN and cooldown_active) else False
    prev_viewers = (
        int(persisted.get("concurrent_viewers"))
        if (same_video and persisted.get("concurrent_viewers") is not None)
        else state["concurrent_viewers"]
    )
    daemon_running = (
        subprocess.run(
            ["tmux", "has-session", "-t", "ytwatch"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode == 0
    )
    disc_init = state.get("discord") or {}
    cur_discord_members = disc_init.get("member_count")
    prev_discord_members = (
        int(persisted.get("discord_members"))
        if persisted.get("discord_members") is not None
        else cur_discord_members
    )
    disc_str = (
        f" | discord={cur_discord_members}/{disc_init.get('goal', DISCORD_FOUNDING_GOAL)} (online={disc_init.get('online_count', 0)})"
        if cur_discord_members is not None
        else ""
    )
    c_str = f" | comments={state['comment_count']}" if state["comment_count"] is not None else ""
    d_str = " | daemon=RUNNING" if daemon_running else ""
    v_src = f"api={state.get('api_viewers')}, html={state.get('html_viewers')}"
    eff_cm_banner = _resolve_yt_clear_max(clear_max)
    eff_dw_banner = _resolve_yt_dwell_secs(dwell)
    eff_min_banner = _resolve_yt_alert_min(eff_cm_banner)
    cm_banner_s = "off" if eff_cm_banner < 0 else f"<={eff_cm_banner}"
    print(
        f"[{_ytlog_ts()}] 📡 YouTube Watch: LIVE={'yes' if state['is_live'] else 'no'} | "
        f"video={state['video_id'] or 'NONE'} | viewers={state['concurrent_viewers']} ({v_src}; tts>={eff_min_banner} for {eff_dw_banner}s, clear{cm_banner_s}, viewer_ntfy=off) | "
        f"chat_items={len(state['chat_messages'])}{c_str}{disc_str}{d_str} | title={state['title']!r}"
    )
    if not loop:
        recent = state["chat_messages"][-5:]
        for msg in recent:
            is_new = had_prior_snapshot and (msg["id"] not in seen_ids)
            badge = "🆕 [NEW] " if is_new else ""
            print(f"   💬 {badge}{msg['author']}: {msg['text']}")
            if is_new and not _is_self_chat_author(msg["author"], state.get("author")):
                print(f"      ↳ Reply on-air: ytsay \"Hey {msg['author']}, thanks for tuning in!\"")
                if notify_once and resolved_topic:
                    _play_local_ding(
                        ding,
                        spoken_text=SPOKEN_ALERT_TABLE["live_comment"].format(author=msg["author"]),
                    )
                    send_ntfy_notification(
                        f"{msg['author']}: {msg['text']}",
                        title="💬 Honeybot Live Chat",
                        priority="high",
                        tags="speech_balloon",
                        topic=resolved_topic,
                    )
        peak_viewers = max(peak_viewers, int(state["concurrent_viewers"] or 0))
        if daemon_running:
            _sync_honeybot_viewers(state["concurrent_viewers"], running=True, video_id=state["video_id"], peak=peak_viewers, push_remote=True)
        all_ids = list(dict.fromkeys([*(persisted.get("seen_ids") or []), *(m["id"] for m in state["chat_messages"])]))[-500:]
        _save_ytwatch_state({
            "video_id": state["video_id"],
            "title": state.get("title") or "",
            "concurrent_viewers": state["concurrent_viewers"],
            "peak_viewers": peak_viewers,
            "alerted_in_run": alerted_in_run,
            "comment_count": state["comment_count"],
            "last_viewer_alert": last_viewer_alert,
            "seen_ids": all_ids,
            "updated_at": int(time.time()),
        })
        return 0
    peak_viewers = max(peak_viewers, int(state["concurrent_viewers"] or 0))
    _sync_honeybot_viewers(state["concurrent_viewers"], running=True, video_id=state["video_id"], peak=peak_viewers, push_remote=True)
    _sync_honeybot_leaderboard()
    _ensure_ytbreaks_daemon()
    for m in state["chat_messages"]:
        seen_ids.add(m["id"])
    global _active_presence_machine, _armed_pinball_due_ts, _armed_weebo_due_ts
    presence = _restore_presence_machine(persisted if same_video else {}, time.monotonic(), clear_max=clear_max, dwell=dwell)
    _active_presence_machine = presence
    _armed_pinball_due_ts = float(persisted.get("armed_pinball_due_ts") or 0.0) if same_video else 0.0
    _armed_weebo_due_ts = float(persisted.get("armed_weebo_due_ts") or 0.0) if same_video else 0.0

    def _step_presence(cur_v: int, is_live_now: bool = True) -> bool:
        if not is_live_now:
            presence.reset()
            return False
        eff_cm = _resolve_yt_clear_max(clear_max)
        if eff_cm < 0:
            return False
        eff_dw = _resolve_yt_dwell_secs(dwell)
        presence.ground_floor, presence.base_dwell_sec = eff_cm, float(eff_dw if eff_dw > 0 else 60)
        now_m = time.monotonic()
        evs = presence.observe(cur_v, now_m)
        if not evs:
            return False
        p_on, summ = bool(ding and _resolve_yt_prime_chime()), presence.status_summary(now_m)
        for ev in evs:
            tag = {"ascent": "🔵 [VIEWER ARRIVE]", "ground_drop": "🟢 [GROUND STATE]", "milestone": f"🪚 [SAWTOOTH #{ev.step}]", "ground_tick": f"🧘 [GROUND #{ev.step}]"}[ev.kind]
            ph_s = f" [phase={_hb_last_phase}]" if (ev.kind == "ground_drop" and _hb_last_phase) else ""
            print(f"[{_ytlog_ts()}] {tag} {ev.spoken}{ph_s} ({summ}; prime_audio={'on' if p_on else 'off'})", flush=True)
            if ev.kind == "ascent":
                _play_local_arrive_chime(p_on, spoken_text=ev.spoken)
            elif ev.kind == "ground_drop":
                _play_local_clear_chime(p_on, spoken_text=ev.spoken)
            else:
                _speak_local_alert(ev.spoken, enabled=p_on, delay=0.0)
        return True

    if _resolve_yt_stream_chime():
        _ensure_honeybot_chime_wavs()
    if state["is_live"] and state["concurrent_viewers"] > prev_viewers:
        _ship_honeybot_yt_pulses([("yt_arrive", f"+{state['concurrent_viewers'] - prev_viewers}", int(time.time()), "")])
        _play_honeybot_stream_chime("up", enabled=ding)
        print(f"[{_ytlog_ts()}] 📈 [VIEWER +{state['concurrent_viewers'] - prev_viewers}] {prev_viewers} -> {state['concurrent_viewers']} watching", flush=True)
        if should_roll_skinner_headroom(prev_viewers, state["concurrent_viewers"], _resolve_yt_clear_max(clear_max), state["is_live"]):
            sync_honeybot_pinball_turn("reset")
            arm_pinball_welcome_timer(state["concurrent_viewers"])
            arm_skinner_headroom_timer(state["concurrent_viewers"])
    elif state["is_live"] and state["concurrent_viewers"] < prev_viewers:
        drop_ph0 = _resolve_drop_phase(str(persisted.get("hb_stage_article") or ""))
        _play_honeybot_stream_chime("down", enabled=ding)
        if should_ring_quiet_clear(prev_viewers, state["concurrent_viewers"], _resolve_yt_clear_max(clear_max)):
            sync_honeybot_pinball_turn("ground")
        print(f"[{_ytlog_ts()}] 📉 [VIEWER -{prev_viewers - state['concurrent_viewers']}] {prev_viewers} -> {state['concurrent_viewers']} watching" + (f" (phase={drop_ph0})" if drop_ph0 else ""), flush=True)
    _step_presence(state["concurrent_viewers"], state["is_live"])
    poll_armed_pinball_welcome(state["concurrent_viewers"], _resolve_yt_clear_max(clear_max), state["is_live"])
    poll_armed_skinner_headroom(state["concurrent_viewers"], _resolve_yt_clear_max(clear_max), state["is_live"])
    prev_viewers = state["concurrent_viewers"]
    init_ts = time.time()
    last_ref_mono = 0.0
    persisted["last_referral_ts"] = float(persisted.get("last_referral_ts") or round(init_ts - 5.0, 3))
    init_min_v = _resolve_yt_alert_min(_resolve_yt_clear_max(clear_max))
    dwell_window = [(init_ts, state["concurrent_viewers"])] if state["concurrent_viewers"] >= init_min_v else []
    _save_ytwatch_state({
        "video_id": state["video_id"],
        "title": state.get("title") or "",
        "concurrent_viewers": state["concurrent_viewers"],
        "peak_viewers": peak_viewers,
        "last_referral_ts": persisted["last_referral_ts"],
        "alerted_in_run": alerted_in_run,
        "comment_count": state["comment_count"],
        "last_viewer_alert": last_viewer_alert,
        "seen_ids": list(seen_ids)[-500:],
        "updated_at": int(init_ts),
    })
    full_interval = max(10, int(interval))
    last_activity_ts = init_ts if state["concurrent_viewers"] > max(0, _resolve_yt_clear_max(clear_max)) else 0.0
    rtt_ewma_ms, err_streak, srv_timeout_ms = 40.0, 0, 0
    cur_delay, cur_gear = compute_adaptive_poll_delay(state["is_live"], state["concurrent_viewers"], _resolve_yt_clear_max(clear_max), init_ts - last_activity_ts, rtt_ewma_ms, err_streak, srv_timeout_ms)
    print(
        f"[{_ytlog_ts()}] 🔭 Watching {resolved_channel} (adaptive pulse {cur_delay:g}s [{cur_gear}], "
        f"full HTML+chat sync every {full_interval}s, dwell={_resolve_yt_dwell_secs(dwell)}s, "
        f"clear_max={_resolve_yt_clear_max(clear_max)}, {_format_ytwatch_fx_summary()})..."
    )
    print(f"[{_ytlog_ts()}] 💡 [HOW TO EXIT TMUX WITHOUT STOPPING]: Press 'q' OR press Ctrl+b, release, then press d")



    def _ytwatch_code_mtimes() -> tuple:
        here = Path(__file__).resolve().parent
        return tuple((here / fn).stat().st_mtime for fn in ("yt_watch.py", "yt_presence.py", "common.py") if (here / fn).is_file())

    script_mtimes = _ytwatch_code_mtimes()
    active_peak_reset_at = int(persisted.get("peak_reset_at") or 0)
    state_file_mtime = YTWATCH_STATE_FILE.stat().st_mtime if YTWATCH_STATE_FILE.is_file() else 0.0
    last_live_vid = str(state.get("video_id") or persisted.get("video_id") or "").strip()
    last_live_title = str(state.get("title") or persisted.get("title") or "").strip()
    hb_reading_trigger = str(persisted.get("hb_reading_trigger") or "").strip()
    hb_stage_article = str(persisted.get("hb_stage_article") or "").strip()

    def _sync_external_peak_reset(cur_v_now, vid_now=""):
        nonlocal active_peak_reset_at, state_file_mtime, peak_viewers, alerted_in_run
        try:
            cur_mtime = YTWATCH_STATE_FILE.stat().st_mtime if YTWATCH_STATE_FILE.is_file() else 0.0
        except OSError:
            return False
        if cur_mtime == state_file_mtime:
            return False
        state_file_mtime = cur_mtime
        disk_st = _load_ytwatch_state()
        disk_reset_at = int(disk_st.get("peak_reset_at") or 0)
        if disk_reset_at > active_peak_reset_at:
            active_peak_reset_at = disk_reset_at
            peak_viewers = max(0, int(cur_v_now or 0))
            alerted_in_run = False
            dwell_window.clear()
            _sync_honeybot_viewers(peak_viewers, running=True, video_id=vid_now, peak=peak_viewers, push_remote=True)
            print(
                f"[{_ytlog_ts()}] 🔄 [PEAK RESET] Synced external reset -> session peak={peak_viewers}",
                flush=True,
            )
            return True
        return False

    try:
        while True:
            if _ytwatch_code_mtimes() != script_mtimes:
                print(f"[{_ytlog_ts()}] 🔄 [HOT-RELOAD] ytwatch code updated on disk — re-execing ytwatch daemon...", flush=True)
                os.execv(sys.executable, [sys.executable, *sys.argv])
            poll_vid = state.get("video_id") if state.get("is_live") else ""
            next_full_mono = time.monotonic() + full_interval
            while True:
                cur_delay, cur_gear = compute_adaptive_poll_delay(
                    bool(poll_vid), prev_viewers, _resolve_yt_clear_max(clear_max),
                    time.time() - last_activity_ts, rtt_ewma_ms, err_streak, srv_timeout_ms,
                )
                rem_s = next_full_mono - time.monotonic()
                if rem_s <= 0.05:
                    break
                time.sleep(min(cur_delay, rem_s))
                if _ytwatch_code_mtimes() != script_mtimes:
                    print(f"[{_ytlog_ts()}] 🔄 [HOT-RELOAD] ytwatch code updated on disk — re-execing ytwatch daemon...", flush=True)
                    os.execv(sys.executable, [sys.executable, *sys.argv])
                if time.monotonic() >= next_full_mono:
                    break
                if not poll_vid:
                    _sync_external_peak_reset(prev_viewers, "")
                    break
                fast_v, poll_ms, p_status, s_tms = _fetch_yt_concurrent_viewers_keepalive(poll_vid)
                if poll_ms > 0:
                    rtt_ewma_ms = round(0.7 * rtt_ewma_ms + 0.3 * poll_ms, 1)
                if s_tms > 0:
                    srv_timeout_ms = s_tms
                if fast_v is None:
                    if p_status in (429, 503) or p_status == 0:
                        err_streak += 1
                        bk_s, _ = compute_adaptive_poll_delay(True, prev_viewers, error_streak=err_streak)
                        print(f"[{_ytlog_ts()}] 🛡️ [POLL BACKOFF] status={p_status} rtt={poll_ms:.1f}ms streak={err_streak} -> next={bk_s:g}s", flush=True)
                    continue
                err_streak = 0
                fast_ts = time.time()
                reset_fired = _sync_external_peak_reset(fast_v, poll_vid)
                peak_viewers = max(peak_viewers, int(fast_v))
                changed_fast = (fast_v != prev_viewers)
                if fast_v > prev_viewers:
                    last_activity_ts = fast_ts
                    _ship_honeybot_yt_pulses([("yt_arrive", f"+{fast_v - prev_viewers}", int(fast_ts), "")])
                    _play_honeybot_stream_chime("up", enabled=ding)
                    print(f"[{_ytlog_ts()}] ⚡ [FAST VIEWER +{fast_v - prev_viewers}] {prev_viewers} -> {fast_v} watching ({cur_delay:g}s {cur_gear}, {poll_ms:.1f}ms keep-alive)", flush=True)
                    if should_roll_skinner_headroom(prev_viewers, fast_v, _resolve_yt_clear_max(clear_max), True):
                        sync_honeybot_pinball_turn("reset")
                        arm_pinball_welcome_timer(fast_v)
                        arm_skinner_headroom_timer(fast_v)
                elif fast_v < prev_viewers:
                    last_activity_ts = fast_ts
                    drop_ph = _resolve_drop_phase(hb_stage_article)
                    _play_honeybot_stream_chime("down", enabled=ding)
                    if should_ring_quiet_clear(prev_viewers, fast_v, _resolve_yt_clear_max(clear_max)):
                        sync_honeybot_pinball_turn("ground")
                    ph_s = f" | phase={drop_ph}" if drop_ph else ""
                    print(f"[{_ytlog_ts()}] 📉 [FAST VIEWER -{prev_viewers - fast_v}] {prev_viewers} -> {fast_v} watching ({cur_delay:g}s {cur_gear}, {poll_ms:.1f}ms keep-alive{ph_s})", flush=True)
                if changed_fast or reset_fired:
                    _sync_honeybot_viewers(fast_v, running=True, video_id=poll_vid, peak=peak_viewers, push_remote=True)
                prev_viewers = fast_v
                pb_ev_f = poll_armed_pinball_welcome(fast_v, _resolve_yt_clear_max(clear_max), True)
                max_ev_f = poll_armed_skinner_headroom(fast_v, _resolve_yt_clear_max(clear_max), True)
                pres_fired = _step_presence(fast_v, True) or (pb_ev_f in ("disarmed", "fired")) or (max_ev_f in ("disarmed", "fired", "cooldown"))
                ref_advanced = False
                if changed_fast or (time.monotonic() - last_ref_mono) >= 3.0:
                    last_ref_mono = time.monotonic()
                    try:
                        f_ref = subprocess.run([*_hb_ssh_args(3), "tail -n 12 /tmp/honeybot_referrals.jsonl 2>/dev/null"], capture_output=True, text=True, timeout=4)
                        cur_rts = float(persisted.get("last_referral_ts") or 0.0)
                        new_rts = process_referral_jsonl_lines((f_ref.stdout or "").splitlines(), cur_rts, ding=ding, resolved_topic=resolved_topic)
                        if new_rts > cur_rts:
                            persisted["last_referral_ts"] = new_rts
                            ref_advanced = True
                    except Exception:
                        pass
                if changed_fast or ref_advanced or pres_fired:
                    _save_ytwatch_state({
                        "video_id": state.get("video_id") or last_live_vid,
                        "title": state.get("title") or last_live_title,
                        "concurrent_viewers": fast_v,
                        "peak_viewers": peak_viewers,
                        "peak_reset_at": active_peak_reset_at,
                        "hb_reading_trigger": hb_reading_trigger,
                        "hb_stage_article": hb_stage_article,
                        "last_referral_ts": persisted.get("last_referral_ts", round(fast_ts, 3)),
                        "alerted_in_run": alerted_in_run,
                        "comment_count": prev_comments,
                        "discord_members": prev_discord_members,
                        "last_viewer_alert": last_viewer_alert,
                        "seen_ids": list(seen_ids)[-500:],
                        "updated_at": int(fast_ts),
                    })
                    state_file_mtime = YTWATCH_STATE_FILE.stat().st_mtime if YTWATCH_STATE_FILE.is_file() else 0.0
            poll_ts = time.time()
            _ensure_ytbreaks_daemon()
            try:
                if not channel:
                    resolved_channel = _normalize_yt_url(_get_vault_var("PIPULATE_YT_CHANNEL"))
                state = fetch_youtube_live_state(resolved_channel)
            except Exception as exc:
                print(f"[{_ytlog_ts()}] ⚠️ Poll error: {exc}", flush=True)
                continue
            viewers = state["concurrent_viewers"]
            now = time.time()
            _sync_external_peak_reset(viewers, state.get("video_id") or "")
            new_ep_vid = bool(state.get("video_id") and last_live_vid and state["video_id"] != last_live_vid)
            new_ep_title = bool(state.get("title") and last_live_title and state["title"] != last_live_title)
            if new_ep_vid or new_ep_title:
                peak_viewers = int(viewers or 0)
                active_peak_reset_at = int(now)
                alerted_in_run = False
                dwell_window.clear()
                seen_ids.clear()
                sync_live_video_id(state=state, push_remote=True, reset_peak=True)
                state_file_mtime = YTWATCH_STATE_FILE.stat().st_mtime if YTWATCH_STATE_FILE.is_file() else 0.0
                print(
                    f"[{_ytlog_ts()}] 🎬 [NEW EPISODE] Reset session peak -> {peak_viewers} for {state.get('title')!r} ({state.get('video_id')})",
                    flush=True,
                )
            if state.get("video_id"):
                last_live_vid = str(state["video_id"]).strip()
            if state.get("title"):
                last_live_title = str(state["title"]).strip()
            src_cmp = f"api={state.get('api_viewers')}, html={state.get('html_viewers')}"
            yt_pulses = []
            if viewers > prev_viewers:
                last_activity_ts = now
                if state["is_live"]:
                    yt_pulses.append(("yt_arrive", f"+{viewers - prev_viewers}", int(now), ""))
                    _play_honeybot_stream_chime("up", enabled=ding)
                print(f"[{_ytlog_ts()}] 📈 [VIEWER +{viewers - prev_viewers}] {prev_viewers} -> {viewers} watching ({src_cmp})", flush=True)
                if should_roll_skinner_headroom(prev_viewers, viewers, _resolve_yt_clear_max(clear_max), state["is_live"]):
                    sync_honeybot_pinball_turn("reset")
                    arm_pinball_welcome_timer(viewers)
                    arm_skinner_headroom_timer(viewers)
            elif viewers < prev_viewers:
                last_activity_ts = now
                drop_ph = _resolve_drop_phase(hb_stage_article) if state["is_live"] else ""
                if state["is_live"]:
                    _play_honeybot_stream_chime("down", enabled=ding)
                    if should_ring_quiet_clear(prev_viewers, viewers, _resolve_yt_clear_max(clear_max)):
                        sync_honeybot_pinball_turn("ground")
                ph_s = f" | phase={drop_ph}" if drop_ph else ""
                print(f"[{_ytlog_ts()}] 📉 [VIEWER -{prev_viewers - viewers}] {prev_viewers} -> {viewers} watching ({src_cmp}{ph_s})", flush=True)
            else:
                pres_tag = f" · 🧭 {presence.status_summary()}" if state["is_live"] and presence.in_ground is not None else ""
                api_v = state.get("api_viewers")
                html_v = state.get("html_viewers")
                src_note = f" · html={html_v}" if (api_v is not None and html_v is not None and api_v != html_v) else ""
                disc_now = state.get("discord") or {}
                disc_pulse = f" · 🟣 {disc_now['member_count']}/{disc_now.get('goal', DISCORD_FOUNDING_GOAL)}" if disc_now.get("member_count") is not None else ""
                print(
                    f"[{_ytlog_ts()}] 💓 {viewers} watching (peak {peak_viewers}{src_note}){pres_tag} · ⚙️ {cur_gear} {cur_delay:g}s ({rtt_ewma_ms:.0f}ms) · 💬 {len(state['chat_messages'])}{disc_pulse}",
                    flush=True,
                )
            prev_viewers = viewers
            _step_presence(viewers, state["is_live"])
            poll_armed_pinball_welcome(viewers, _resolve_yt_clear_max(clear_max), state["is_live"])
            poll_armed_skinner_headroom(viewers, _resolve_yt_clear_max(clear_max), state["is_live"])
            for msg in state["chat_messages"]:
                if msg["id"] in seen_ids:
                    continue
                seen_ids.add(msg["id"])
                last_activity_ts = now
                actor_k = (msg.get("author_channel_id") or msg.get("author") or "").strip().lower()
                pend_911 = bool(actor_k and (now - float(_pending_optics_prompts.get(actor_k) or 0.0)) <= YT_CHAT_OPTICS_PENDING_TTL)
                parsed_cmd = parse_allowlisted_chat_command(msg["text"], pending_optics=pend_911)
                is_self = _is_self_chat_author(msg["author"], state.get("author"))
                pid = _arcade_player_id(msg.get("author_channel_id", ""), msg["author"], persist_salt=False) if parsed_cmd else ""
                dj_t = (((_read_json_dict(ARCADE_LEDGER_FILE).get("players") or {}).get(pid)) or {}).get("tag") or sanitize_arcade_tag(msg["author"])
                cmd_fired = _actuate_allowlisted_chat_command(parsed_cmd, dj_tag=dj_t) if parsed_cmd is not None else False
                if cmd_fired and actor_k and parsed_cmd and parsed_cmd[0] == "optics":
                    if parsed_cmd[1]:
                        _pending_optics_prompts.pop(actor_k, None)
                    else:
                        _pending_optics_prompts[actor_k] = now
                if cmd_fired and (not is_self or _parse_yt_bool(os.environ.get("PIPULATE_ARCADE_ALLOW_SELF", ""), False)):
                    record_arcade_chat_action(msg, parsed_cmd, now_ts=now)
                if is_self:
                    continue
                yt_pulses.extend(
                    _build_yt_chat_pulses(
                        msg,
                        channel_author=state.get("author") or "",
                        parsed_cmd=parsed_cmd if cmd_fired else None,
                        now_ts=now,
                    )
                )
                chat_line = f"{msg['author']}: {msg['text']}"
                print(f"[{_ytlog_ts()}] 💬 [CHAT] {chat_line}", flush=True)
                print(f"   ↳ Reply on-air: ytsay \"Hey {msg['author']}, thanks for tuning in!\"", flush=True)
                _play_local_ding(
                    ding,
                    spoken_text=SPOKEN_ALERT_TABLE["live_comment"].format(author=msg["author"]),
                )
                if resolved_topic:
                    send_ntfy_notification(
                        chat_line,
                        title="💬 Honeybot Live Chat",
                        priority="high",
                        tags="speech_balloon",
                        topic=resolved_topic,
                    )
            if yt_pulses:
                _ship_honeybot_yt_pulses(yt_pulses)
            cur_comments = state["comment_count"]
            if prev_comments is not None and cur_comments is not None and cur_comments > prev_comments:
                diff = cur_comments - prev_comments
                c_msg = f"+{diff} new comment(s) on {state['title']} (total: {cur_comments})"
                print(f"[{_ytlog_ts()}] 📝 [COMMENT] {c_msg}", flush=True)
                _play_local_ding(
                    ding,
                    spoken_text=SPOKEN_ALERT_TABLE["live_comment"].format(author="a viewer"),
                )
                if resolved_topic:
                    send_ntfy_notification(
                        c_msg,
                        title="📝 Honeybot Video Comment",
                        priority="high",
                        tags="memo",
                        topic=resolved_topic,
                    )
            prev_comments = cur_comments
            disc_info = state.get("discord") or {}
            cur_disc = disc_info.get("member_count")
            if cur_disc is not None:
                if prev_discord_members is not None and cur_disc > prev_discord_members:
                    d_diff = cur_disc - prev_discord_members
                    d_goal = disc_info.get("goal", DISCORD_FOUNDING_GOAL)
                    d_msg = (
                        f"+{d_diff} new Founding Member(s) -> {cur_disc}/{d_goal} "
                        f"(online={disc_info.get('online_count', 0)})"
                    )
                    print(f"[{_ytlog_ts()}] 🟣 [DISCORD +{d_diff}] {d_msg}", flush=True)
                    _trigger_ytwatch_weebo()
                    _play_local_ding(
                        ding,
                        spoken_text=SPOKEN_ALERT_TABLE["discord_member"].format(
                            count=cur_disc, goal=d_goal
                        ),
                    )
                    if resolved_topic:
                        send_ntfy_notification(
                            d_msg,
                            title="🟣 Honeybot Discord Founding 1,000",
                            priority="high",
                            tags="tada",
                            topic=resolved_topic,
                        )
                elif prev_discord_members is not None and cur_disc < prev_discord_members:
                    print(
                        f"[{_ytlog_ts()}] 📉 [DISCORD -{prev_discord_members - cur_disc}] {prev_discord_members} -> {cur_disc}/{disc_info.get('goal', DISCORD_FOUNDING_GOAL)}",
                        flush=True,
                    )
                prev_discord_members = cur_disc
            peak_viewers = max(peak_viewers, int(viewers or 0))
            _sync_honeybot_viewers(viewers, running=True, video_id=state["video_id"], peak=peak_viewers, push_remote=False)
            try:
                last_ref_ts = float(persisted.get("last_referral_ts") or round(now - 5.0, 3))
                hb_sync_and_tail = (
                    f"{_viewer_payload_shell_cmd(viewers, video_id=state['video_id'], peak=peak_viewers)}; "
                    "printf 'HB_TRIG:%s\\n' \"$(cat ~/www/mikelev.in/.reading_trigger 2>/dev/null)\"; "
                    "printf 'HB_STAGE:%s\\n' \"$(tr -d '\\n' < /tmp/honeybot_stage.json 2>/dev/null)\"; "
                    "tail -n 20 /tmp/honeybot_referrals.jsonl 2>/dev/null"
                )
                ref_res = subprocess.run(
                    [*_hb_ssh_args(4), hb_sync_and_tail],
                    capture_output=True,
                    text=True,
                    timeout=6,
                )
                hb_reset_reason = ""
                for rline in (ref_res.stdout or "").splitlines():
                    if rline.startswith("HB_TRIG:"):
                        new_trig = rline[8:].strip()
                        if new_trig:
                            if hb_reading_trigger and new_trig != hb_reading_trigger:
                                hb_reset_reason = f".reading_trigger={new_trig}"
                            hb_reading_trigger = new_trig
                        continue
                    if rline.startswith("HB_STAGE:"):
                        raw_st = rline[9:].strip()
                        if raw_st.startswith("{"):
                            try:
                                st_obj = json.loads(raw_st)
                                new_art = str(st_obj.get("article") or "").strip()
                                _resolve_drop_phase(new_art or hb_stage_article, st_obj=st_obj)
                                if new_art:
                                    if hb_stage_article and canonical_stage_article_key(new_art) != canonical_stage_article_key(hb_stage_article):
                                        hb_reset_reason = f"article={new_art}"
                                    hb_stage_article = new_art
                            except Exception:
                                pass
                        continue
                max_ref_ts = process_referral_jsonl_lines((ref_res.stdout or "").splitlines(), last_ref_ts, ding=ding, resolved_topic=resolved_topic)
                if hb_reset_reason:
                    peak_viewers = int(viewers or 0)
                    active_peak_reset_at = int(now)
                    alerted_in_run = False
                    dwell_window.clear()
                    _sync_honeybot_viewers(viewers, running=True, video_id=state["video_id"], peak=peak_viewers, push_remote=True)
                    print(
                        f"[{_ytlog_ts()}] 📖 [NEW ARTICLE] Honeybot {hb_reset_reason} — reset session peak -> {peak_viewers}",
                        flush=True,
                    )
                persisted["last_referral_ts"] = max_ref_ts
            except Exception:
                pass
            _save_ytwatch_state({
                "video_id": state["video_id"] or last_live_vid,
                "title": state.get("title") or last_live_title,
                "concurrent_viewers": viewers,
                "peak_viewers": peak_viewers,
                "peak_reset_at": active_peak_reset_at,
                "hb_reading_trigger": hb_reading_trigger,
                "hb_stage_article": hb_stage_article,
                "last_referral_ts": persisted.get("last_referral_ts", int(now)),
                "alerted_in_run": alerted_in_run,
                "comment_count": cur_comments,
                "discord_members": prev_discord_members,
                "last_viewer_alert": last_viewer_alert,
                "seen_ids": list(seen_ids)[-500:],
                "updated_at": int(now),
            })
            state_file_mtime = YTWATCH_STATE_FILE.stat().st_mtime if YTWATCH_STATE_FILE.is_file() else 0.0
    except KeyboardInterrupt:
        _active_presence_machine = None
        _sync_honeybot_viewers(0, running=False, push_remote=True)
        print("\n🛑 Stopped YouTube Watch.")
        return 0
