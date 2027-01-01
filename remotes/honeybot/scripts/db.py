from collections import Counter
import contextlib
import hashlib
import math
import re
import secrets
import sqlite3
import time
import datetime
import json
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit


INTEL_PATH = Path(__file__).resolve().parent / "bot_intel.json"

with open(INTEL_PATH, "r") as f:
    BOT_INTEL = json.load(f)

# Shared Intelligence automatically generated from JSON
KNOWN_BOTS = list(BOT_INTEL["seen"].keys())

INTERNAL_DOMAINS = frozenset({
    "mikelev.in", "pipulate.com", "pipulate.org", "npvg.org", "lpvg.org", "qamy.ai",
    "levinix.org", "levinix.com", "levinux.com", "sunpug.io", "guerillatech.com",
    "rfc9110.org", "rfc9110.com", "rfc9110.io", "rfc9111.io", "rfc9111.com", "rfc9111.org",
    "mike-levin.com", "mikelevinseo.com",
})
_ALLOWED_REF_QUERY_KEYS = frozenset({"id", "v", "q", "query", "t", "topic", "thread", "item"})
_STATIC_SUBRESOURCE_RE = re.compile(
    r"(?:^/api/telemetry/js_confirm\.gif$|\.(?:css|js|mjs|map|png|jpe?g|gif|svg|webp|ico|woff2?|ttf|eot)(?:$|\?))",
    re.IGNORECASE,
)
_PIRATE_TARGET_RE = re.compile(
    r"(?:/wp-(?:admin|login|content|includes)|/xmlrpc\.php|/\.(?:env|git|aws)|/phpmyadmin|\.(?:php[0-9]?|asp|aspx|jsp|cgi|env|sql|bak)(?:$|\?|/))",
    re.IGNORECASE,
)
DOOR_STAMP_TO_DOMAIN = {"pipulate": "pipulate.com", "npvg": "npvg.org", "qamy": "qamy.ai", "sunpug": "sunpug.io", "levinix": "levinix.org", "guerillatech": "guerillatech.com", "rfc9110": "rfc9110.org", "rfc9111": "rfc9111.io"}
_INSTALLER_UA_RE = re.compile(r"^sunpug-installer/[\d.]+\s*(?:\(([a-z0-9_.-]+)\))?", re.IGNORECASE)
_NON_PAGE_PULSE_RE = re.compile(r"(?:^/(?:feed\.xml|robots\.txt|llms\.txt|manifest\.txt|key\.rot)(?:$|\?)|\.(?:xml|json|txt|md|markdown|zip|sh|rot)(?:$|\?))", re.IGNORECASE)
_MD_SRC_DYE_RE = re.compile(r"(?:^|[?&])src=(?:llms\.txt|link\+rel|link%2Brel|content_neg)(?:&|$)", re.IGNORECASE)
_POST_DIM_SLUG_RE = re.compile(r"(?:^|/)(?:futureproof|briefs)/([a-z0-9][a-z0-9_-]{3,95})(?:/|$)", re.IGNORECASE)
_TIP_PROV_QUERY_RE = re.compile(r"(?:^|[?&])(?:src|tag|utm_source)=[A-Za-z0-9_+-]+", re.IGNORECASE)


def _is_internal_or_invalid_host(host: str) -> bool:
    h = (host or "").strip().lower().rstrip(".").removeprefix("www.")
    if not h or h == "localhost" or h.endswith(".local") or ":" in h or "." not in h or re.match(r"^\d+(?:\.\d+)+$", h):
        return True
    return any(h == d or h.endswith("." + d) for d in INTERNAL_DOMAINS)


_MULTI_PART_SUFFIXES = frozenset({
    "co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au", "org.au", "co.jp",
    "com.br", "com.mx", "co.in", "co.nz", "co.za", "com.sg", "github.io", "gitlab.io",
    "substack.com", "bsky.social",
})


SOCIAL_APEX_ALIASES = {
    "t.co": "x.com", "twitter.com": "x.com", "lnkd.in": "linkedin.com",
    "youtu.be": "youtube.com", "fb.com": "facebook.com", "fb.me": "facebook.com", "redd.it": "reddit.com",
}
SRC_DYE_TO_HOST = {
    "x": "x.com", "twitter": "x.com", "linkedin": "linkedin.com", "li": "linkedin.com",
    "youtube": "youtube.com", "yt": "youtube.com", "fb": "facebook.com", "facebook": "facebook.com",
    "discord": "discord.com", "reddit": "reddit.com", "bsky": "bsky.app", "bluesky": "bsky.app",
    "hn": "news.ycombinator.com", "hackernews": "news.ycombinator.com",
}
SOCIAL_PLATFORMS = frozenset({"x.com", "linkedin.com", "youtube.com", "reddit.com", "facebook.com", "discord.com", "bsky.app", "news.ycombinator.com", "lobste.rs", "threads.net", "instagram.com", "tiktok.com"})


def extract_registered_domain(host: str) -> str:
    """Collapse subdomains, packages, & shorteners to canonical apex (e.g. t.co -> x.com)."""
    h = (host or "").strip().lower().rstrip(".").removeprefix("www.")
    if h == "news.ycombinator.com" or h in SOCIAL_APEX_ALIASES:
        return SOCIAL_APEX_ALIASES.get(h, h)
    parts = [p for p in h.split(".") if p]
    if len(parts) <= 2:
        return SOCIAL_APEX_ALIASES.get(h, h)
    ap = f"{parts[1]}.{parts[0]}" if (parts[0] in ("com", "org", "net") and (len(parts[-1]) > 3 or "android" in parts)) else ".".join(parts[-3:] if f"{parts[-2]}.{parts[-1]}" in _MULTI_PART_SUFFIXES else parts[-2:])
    return SOCIAL_APEX_ALIASES.get(ap, ap)


def normalize_external_referrer(referrer: str | None, raw_path: str = "") -> tuple[str, str] | None:
    """Return (canonical_referrer, ref_host) for external referrals, or None for internal/noise."""
    raw = (referrer or "").replace(r"\x22", "").strip().strip('"').strip()
    if raw.lower().startswith("src:"):
        src = raw[4:].strip().lower()
        return (f"src:{src}", SRC_DYE_TO_HOST[src]) if src in SRC_DYE_TO_HOST else None
    if raw.lower().startswith("utm:"):
        src = raw[4:].strip().lower().rstrip(".").removeprefix("www.")
        if src in SRC_DYE_TO_HOST:
            return f"utm:{src}", SRC_DYE_TO_HOST[src]
        if re.match(r"^[a-z0-9._-]{2,80}$", src) and not ("." in src and _is_internal_or_invalid_host(src)):
            return f"utm:{src}", (extract_registered_domain(src) if "." in src else src)
        return None
    if not raw or raw == "-":
        if "?" in (raw_path or ""):
            for k, v in parse_qsl(raw_path.split("?", 1)[1], keep_blank_values=False):
                kl, vl = k.lower(), v.strip().lower()
                if kl == "utm_source":
                    return normalize_external_referrer(f"utm:{vl}", "")
                if kl == "src" and vl in SRC_DYE_TO_HOST:
                    return f"src:{vl}", SRC_DYE_TO_HOST[vl]
        return None
    if raw.lower().startswith("android-app://"):
        pkg = raw[14:].split("/", 1)[0].strip().lower()
        return (f"android-app://{pkg}", pkg) if re.match(r"^[a-z0-9_]+(?:\.[a-z0-9_]+)+$", pkg) else None
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    host = (parts.hostname or "").strip().lower().rstrip(".").removeprefix("www.")
    if parts.scheme.lower() not in ("http", "https") or _is_internal_or_invalid_host(host):
        return None
    clean_p = re.sub(r"/{2,}", "/", parts.path or "/")
    clean_p = clean_p if clean_p.startswith("/") else "/" + clean_p
    kept_q = [(k.lower(), v.strip()[:80]) for k, v in parse_qsl(parts.query, keep_blank_values=False) if k.lower() in _ALLOWED_REF_QUERY_KEYS and v.strip()]
    if (host.startswith("google.") or ".google." in host) and clean_p in ("/url", "/search") and not kept_q:
        clean_p = "/"
    clean_p = clean_p.rstrip("/") if len(clean_p) > 1 and clean_p.endswith("/") else clean_p
    canon = f"https://{host}{clean_p}" + (f"?{urlencode(kept_q)}" if kept_q else "")
    return canon[:200], host

def cc_to_flag(cc: str | None) -> str:
    """Convert a 2-letter ISO country code to its UTF-8 flag emoji, or 🌐."""
    s = str(cc or "").strip().upper()
    return "".join(chr(127397 + ord(c)) for c in s) if (len(s) == 2 and s.isalpha() and s not in ("ZZ", "EU", "XX")) else "🌐"


def ip_to_prefix3(ip_str: str | None) -> str:
    """Collapse IPv4 to 3-octet /24 key ('A.B.C') or IPv6 to 3-hextet /48 key ('h1:h2:h3')."""
    s = str(ip_str or "").strip()
    if not s:
        return ""
    if s.lower().startswith("::ffff:"):
        s = s[7:]
    base = s.split("/", 1)[0].strip()
    pts = base.split(".")
    if len(pts) in (3, 4) and (len(pts) == 4 or "/" not in s) and all(p.isdigit() and 0 <= int(p) <= 255 for p in pts):
        if pts[0] in ("127", "10") or (pts[0] == "192" and pts[1] == "168") or (pts[0] == "172" and 16 <= int(pts[1]) <= 31):
            return ""
        return f"{int(pts[0])}.{int(pts[1])}.{int(pts[2])}"
    if ":" in base:
        import ipaddress
        try:
            addr = ipaddress.ip_address(base)
            if addr.is_loopback or addr.is_private or addr.is_link_local:
                return ""
            if isinstance(addr, ipaddress.IPv6Address):
                return ":".join(f"{int(g, 16):x}" for g in addr.exploded.split(":")[:3])
        except ValueError:
            gs = base.lower().split(":")
            if len(gs) == 3 and all(1 <= len(g) <= 4 and all(c in "0123456789abcdef" for c in g) for g in gs):
                return ":".join(f"{int(g, 16):x}" for g in gs)
    return ""


# The single file that holds the truth
DB_PATH = Path("/home/mike/www/mikelev.in/honeybot.db")

class HoneyDB:
    def __init__(self, db_path=DB_PATH, read_only=False):
        import os
        if db_path != ":memory:" and not Path(db_path).parent.exists():
            db_path = ":memory:"
        self.db_path = db_path
        self.conn = None
        if not read_only and os.environ.get("HONEYBOT_DB_READONLY") != "1":
            self.init_db()

    def get_conn(self):
        if not self.conn:
            self.conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
            # Enable WAL mode + 30s busy timeout for multi-process startup migrations
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA busy_timeout=30000;")
        return self.conn

    def init_db(self):
        """Creates the schema if it doesn't exist. Idempotent."""
        conn = self.get_conn()
        cur = conn.cursor()

        # 1. The Dimensions (Normalized Tables)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ips (
                id INTEGER PRIMARY KEY,
                value TEXT UNIQUE,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_agents (
                id INTEGER PRIMARY KEY,
                value TEXT UNIQUE,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS paths (
                id INTEGER PRIMARY KEY,
                value TEXT UNIQUE,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS domains (
                id INTEGER PRIMARY KEY,
                value TEXT UNIQUE,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 2. The Fact Table (Daily Aggregation)
        # Composite Key: Date + IP + UA + Path + Status
        cur.execute("""
            CREATE TABLE IF NOT EXISTS daily_logs (
                date TEXT,
                ip_id INTEGER,
                ua_id INTEGER,
                path_id INTEGER,
                status INTEGER,
                count INTEGER DEFAULT 1,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (date, ip_id, ua_id, path_id, status),
                FOREIGN KEY(ip_id) REFERENCES ips(id),
                FOREIGN KEY(ua_id) REFERENCES user_agents(id),
                FOREIGN KEY(path_id) REFERENCES paths(id)
            )
        """)

        # --- NEW: TELEMETRY DIMENSIONS ---
        cur.execute("""
            CREATE TABLE IF NOT EXISTS referrers (
                id INTEGER PRIMARY KEY,
                value TEXT UNIQUE
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS accept_headers (
                id INTEGER PRIMARY KEY,
                value TEXT UNIQUE
            )
        """)
        
        # --- NEW: TELEMETRY FACT TABLE (SIDECAR) ---
        # Maps the daily activity to the new dimensions without breaking the old table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS telemetry (
                date TEXT,
                ip_id INTEGER,
                path_id INTEGER,
                ua_id INTEGER,
                referrer_id INTEGER,
                accept_id INTEGER,
                served_md INTEGER,
                count INTEGER DEFAULT 1,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (date, ip_id, path_id, ua_id, referrer_id, accept_id, served_md)
            )
        """)

        # --- MULTI-TENANT DOMAIN FACT TABLE (SIDECAR) ---
        cur.execute("""
            CREATE TABLE IF NOT EXISTS domain_daily_logs (
                date TEXT,
                domain_id INTEGER,
                path_id INTEGER,
                ua_id INTEGER,
                status INTEGER,
                count INTEGER DEFAULT 1,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (date, domain_id, path_id, ua_id, status),
                FOREIGN KEY(domain_id) REFERENCES domains(id),
                FOREIGN KEY(path_id) REFERENCES paths(id),
                FOREIGN KEY(ua_id) REFERENCES user_agents(id)
            )
        """)

        # --- RFC 9421 WEB BOT AUTH TABLES ---
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sig_agents (
                id INTEGER PRIMARY KEY,
                value TEXT UNIQUE,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS rfc9421_logs (
                date TEXT,
                ip_id INTEGER,
                ua_id INTEGER,
                sig_id INTEGER,
                count INTEGER DEFAULT 1,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (date, ip_id, ua_id, sig_id)
            )
        """)

        # --- REVERSE DNS (FCrDNS) BOT VERIFICATION TABLE ---
        cur.execute("""
            CREATE TABLE IF NOT EXISTS dns_audit (
                ip_id INTEGER PRIMARY KEY,
                ptr_host TEXT,
                fcrdns_ok INTEGER DEFAULT 0,
                checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 3. The Simple KV Store (Persistent Counters)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS kv_store (
                key TEXT PRIMARY KEY,
                value INTEGER DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 3b. Script-Kiddie Pirate & IDS Footprint Table (VPN-safe IP + UA + Path + Domain profiling)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pirate_logs (
                date TEXT,
                ip_id INTEGER,
                ua_id INTEGER,
                path_id INTEGER,
                domain_id INTEGER,
                status INTEGER,
                count INTEGER DEFAULT 1,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (date, ip_id, ua_id, path_id, domain_id, status),
                FOREIGN KEY(ip_id) REFERENCES ips(id),
                FOREIGN KEY(ua_id) REFERENCES user_agents(id),
                FOREIGN KEY(path_id) REFERENCES paths(id),
                FOREIGN KEY(domain_id) REFERENCES domains(id)
            )
        """)
        # 4. Performance Indexes for Sub-Second Station-Break Reports & 5s HUD Refreshes
        cur.execute("CREATE INDEX IF NOT EXISTS idx_daily_logs_path_id ON daily_logs(path_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_daily_logs_ua_id ON daily_logs(ua_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_telemetry_served_md ON telemetry(served_md, accept_id, path_id)")
        rdl_cols = {r[1] for r in cur.execute("PRAGMA table_info(referrer_daily_logs)").fetchall()}
        if rdl_cols and "ref_apex" not in rdl_cols:
            cur.execute("DROP TABLE IF EXISTS referrer_daily_logs")
            cur.execute("DROP TABLE IF EXISTS external_referrers")
        cur.execute("CREATE TABLE IF NOT EXISTS external_referrers (referrer TEXT PRIMARY KEY, ref_host TEXT NOT NULL, ref_apex TEXT NOT NULL DEFAULT '', first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP, last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        cur.execute("CREATE TABLE IF NOT EXISTS referrer_radar (ref_apex TEXT NOT NULL, domain_id INTEGER NOT NULL, path_id INTEGER NOT NULL, first_referrer TEXT NOT NULL, last_referrer TEXT NOT NULL, first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP, last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP, total_count INTEGER DEFAULT 1, human_count INTEGER DEFAULT 0, bot_count INTEGER DEFAULT 0, PRIMARY KEY (ref_apex, domain_id, path_id), FOREIGN KEY(domain_id) REFERENCES domains(id), FOREIGN KEY(path_id) REFERENCES paths(id))")
        cur.execute("CREATE TABLE IF NOT EXISTS referrer_daily_logs (date TEXT NOT NULL, ref_apex TEXT NOT NULL, domain_id INTEGER NOT NULL, path_id INTEGER NOT NULL, sample_referrer TEXT NOT NULL, count INTEGER DEFAULT 1, human_count INTEGER DEFAULT 0, bot_count INTEGER DEFAULT 0, unique_ips INTEGER DEFAULT 1, last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (date, ref_apex, domain_id, path_id), FOREIGN KEY(domain_id) REFERENCES domains(id), FOREIGN KEY(path_id) REFERENCES paths(id))")
        cur.execute("CREATE TABLE IF NOT EXISTS referrer_daily_ip_gate (date TEXT NOT NULL, ref_apex TEXT NOT NULL, domain_id INTEGER NOT NULL, path_id INTEGER NOT NULL, ip_id INTEGER NOT NULL, PRIMARY KEY (date, ref_apex, domain_id, path_id, ip_id)) WITHOUT ROWID")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_rfc9421_logs_ua_id ON rfc9421_logs(ua_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pirate_logs_ip_id ON pirate_logs(ip_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_referrer_radar_seen ON referrer_radar(first_seen DESC)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_referrer_daily_date_path ON referrer_daily_logs(date, path_id)")
        cur.execute("CREATE TABLE IF NOT EXISTS agent_radar (agent_key TEXT NOT NULL, domain_id INTEGER NOT NULL, path_id INTEGER NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, total_count INTEGER NOT NULL DEFAULT 1, md_count INTEGER NOT NULL DEFAULT 0, active_days INTEGER NOT NULL DEFAULT 1, is_rag INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (agent_key, domain_id, path_id))")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_agent_radar_first_seen ON agent_radar(first_seen DESC)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_agent_radar_last_seen ON agent_radar(last_seen DESC)")
        dm_cols = {r[1] for r in cur.execute("PRAGMA table_info(daily_metrics)").fetchall()}
        need_dm_rebackfill = bool(dm_cols and "unique_ips" not in dm_cols)
        if need_dm_rebackfill:
            cur.execute("ALTER TABLE daily_metrics ADD COLUMN unique_ips INTEGER NOT NULL DEFAULT 0")
        cur.execute("CREATE TABLE IF NOT EXISTS daily_metrics (metric TEXT NOT NULL, dim TEXT NOT NULL DEFAULT 'all', day TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0, unique_ips INTEGER NOT NULL DEFAULT 0, last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (metric, dim, day)) WITHOUT ROWID")
        cur.execute("CREATE TABLE IF NOT EXISTS daily_metric_ip_gate (day TEXT NOT NULL, metric TEXT NOT NULL, dim TEXT NOT NULL, ip_id INTEGER NOT NULL, PRIMARY KEY (day, metric, dim, ip_id)) WITHOUT ROWID")
        cur.execute("CREATE TABLE IF NOT EXISTS daily_transitions (day TEXT NOT NULL, from_state TEXT NOT NULL, to_state TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0, last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (day, from_state, to_state)) WITHOUT ROWID")
        cur.execute("CREATE TABLE IF NOT EXISTS pulse_events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, surface TEXT NOT NULL, event TEXT NOT NULL, dim TEXT NOT NULL DEFAULT '', actor_tag TEXT NOT NULL DEFAULT '')")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pulse_events_ts ON pulse_events(ts)")
        cur.execute("CREATE TABLE IF NOT EXISTS daily_quests (day TEXT NOT NULL, actor_tag TEXT NOT NULL, entry_ref TEXT NOT NULL DEFAULT '', first_dim TEXT NOT NULL DEFAULT '', last_dim TEXT NOT NULL DEFAULT '', max_ring INTEGER NOT NULL DEFAULT 1, steps INTEGER NOT NULL DEFAULT 0, pages INTEGER NOT NULL DEFAULT 0, flags TEXT NOT NULL DEFAULT '', first_ts INTEGER NOT NULL DEFAULT 0, last_ts INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day, actor_tag)) WITHOUT ROWID")
        cur.execute("CREATE TABLE IF NOT EXISTS subnet_intel (prefix TEXT PRIMARY KEY, cc TEXT NOT NULL DEFAULT '', asn INTEGER NOT NULL DEFAULT 0, label TEXT NOT NULL DEFAULT '', ptr TEXT NOT NULL DEFAULT '', src INTEGER NOT NULL DEFAULT 0, cloaked INTEGER NOT NULL DEFAULT 0, checked_ts INTEGER NOT NULL DEFAULT 0) WITHOUT ROWID")

        conn.commit()
        self.backfill_rfc9421_from_access_log()
        self.backfill_dns_audit()
        self.backfill_external_referrers()
        self.rollup_daily_metrics(force=need_dm_rebackfill)
        self.migrate_social_referrers()
        self.migrate_quest_and_installer_v1()
        self.backfill_agent_radar()
        self.migrate_wire_demand_v1()
        self.migrate_wire_demand_v2()
        self.migrate_wire_demand_v3()
        self.migrate_www_internal_doors_v1()

    def migrate_quest_and_installer_v1(self) -> None:
        """One-time idempotent P0.61 installer gate cleanup + 7d daily_quests backfill."""
        try:
            if self.get_counter("quest_compound_v1") >= 1:
                return
            conn, cur = self.get_conn(), self.get_conn().cursor()
            for d_row in cur.execute("SELECT DISTINCT day, from_state, to_state FROM daily_transitions WHERE from_state LIKE 'door:%' OR from_state LIKE 'airlock:%' OR to_state LIKE 'exec:%'").fetchall():
                if any(s.split(":", 1)[1] not in INTERNAL_DOMAINS for s in d_row[1:] if ":" in s and s.split(":", 1)[0] in ("door", "airlock", "exec")):
                    cur.execute("DELETE FROM daily_transitions WHERE day = ? AND from_state = ? AND to_state = ?", d_row)
            ph = ",".join("?" for _ in INTERNAL_DOMAINS)
            cur.execute(f"DELETE FROM daily_metrics WHERE metric IN ('curl_airlock', 'curl_exec') AND dim NOT IN ({ph})", tuple(INTERNAL_DOMAINS))
            cur.execute("DELETE FROM daily_metrics WHERE metric = 'curl_exec'")
            cur.execute(f"INSERT OR REPLACE INTO daily_metrics (metric, dim, day, count, unique_ips) SELECT 'curl_exec', d.value, ddl.date, SUM(ddl.count), COUNT(DISTINCT ddl.ua_id) FROM domain_daily_logs ddl JOIN domains d ON ddl.domain_id = d.id JOIN paths p ON ddl.path_id = p.id JOIN user_agents ua ON ddl.ua_id = ua.id WHERE ddl.status BETWEEN 200 AND 299 AND d.value IN ({ph}) AND (ua.value LIKE 'sunpug-installer/%' OR (p.value = '/key.rot' AND (ua.value LIKE 'curl/%' OR ua.value LIKE 'Wget/%'))) GROUP BY d.value, ddl.date", tuple(INTERNAL_DOMAINS))
            bad_ids = [r[0] for r in cur.execute("SELECT id, event, dim FROM pulse_events").fetchall() if (r[1] == "visit:human" and re.search(r"(?:/(?:feed\.xml|robots\.txt|llms\.txt|manifest\.txt|key\.rot)$|\.(?:xml|json|txt|zip|sh|rot)$)", r[2] or "", re.I)) or (r[1] in ("curl:airlock", "curl:exec") and (r[2] or "") not in INTERNAL_DOMAINS)]
            if bad_ids:
                cur.executemany("DELETE FROM pulse_events WHERE id = ?", [(i,) for i in bad_ids])
            seen_pg: set[tuple[str, str, str]] = set()
            for ts_v, ev_v, dm_v, tg_v in cur.execute("SELECT ts, event, dim, actor_tag FROM pulse_events WHERE actor_tag != '' ORDER BY ts ASC, id ASC").fetchall():
                dy_s = datetime.date.fromtimestamp(int(ts_v)).isoformat()
                new_p = 1 if (ev_v == "visit:human" and dm_v and (dy_s, tg_v, dm_v) not in seen_pg) else 0
                if new_p:
                    seen_pg.add((dy_s, tg_v, dm_v))
                self._upsert_daily_quest(dy_s, tg_v, ev_v, dm_v, int(ts_v), new_p)
            conn.commit()
            self.increment_counter("quest_compound_v1", 1)
        except Exception:
            pass

    def migrate_social_referrers(self) -> None:
        """One-time idempotent fold of social shorteners & dark-social ?src= dyes into referrer_daily_logs."""
        try:
            if self.get_counter("social_compound_v1") >= 1:
                self._refresh_social_daily_metrics_v2()
                return
            conn, cur = self.get_conn(), self.get_conn().cursor()
            for old_ap, new_ap in {**SOCIAL_APEX_ALIASES, "ycombinator.com": "news.ycombinator.com"}.items():
                cur.execute("UPDATE external_referrers SET ref_apex = ? WHERE ref_apex = ?", (new_ap, old_ap))
                for _, dm, pid, fr, lr, fs, ls, tot, hum, bot in cur.execute("SELECT ref_apex, domain_id, path_id, first_referrer, last_referrer, first_seen, last_seen, total_count, human_count, bot_count FROM referrer_radar WHERE ref_apex = ?", (old_ap,)).fetchall():
                    cur.execute("INSERT INTO referrer_radar (ref_apex, domain_id, path_id, first_referrer, last_referrer, first_seen, last_seen, total_count, human_count, bot_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(ref_apex, domain_id, path_id) DO UPDATE SET first_seen = MIN(referrer_radar.first_seen, excluded.first_seen), last_seen = MAX(referrer_radar.last_seen, excluded.last_seen), last_referrer = excluded.last_referrer, total_count = referrer_radar.total_count + excluded.total_count, human_count = referrer_radar.human_count + excluded.human_count, bot_count = referrer_radar.bot_count + excluded.bot_count", (new_ap, dm, pid, fr, lr, fs, ls, tot, hum, bot))
                cur.execute("DELETE FROM referrer_radar WHERE ref_apex = ?", (old_ap,))
                for dt, _, dm, pid, sr, cnt, hum, bot, uips in cur.execute("SELECT date, ref_apex, domain_id, path_id, sample_referrer, count, human_count, bot_count, unique_ips FROM referrer_daily_logs WHERE ref_apex = ?", (old_ap,)).fetchall():
                    cur.execute("INSERT INTO referrer_daily_logs (date, ref_apex, domain_id, path_id, sample_referrer, count, human_count, bot_count, unique_ips) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(date, ref_apex, domain_id, path_id) DO UPDATE SET count = referrer_daily_logs.count + excluded.count, human_count = referrer_daily_logs.human_count + excluded.human_count, bot_count = referrer_daily_logs.bot_count + excluded.bot_count, unique_ips = referrer_daily_logs.unique_ips + excluded.unique_ips", (dt, new_ap, dm, pid, sr, cnt, hum, bot, uips))
                cur.execute("DELETE FROM referrer_daily_logs WHERE ref_apex = ?", (old_ap,))
                cur.execute("INSERT INTO daily_transitions (day, from_state, to_state, count) SELECT day, ?, to_state, count FROM daily_transitions WHERE from_state = ? ON CONFLICT(day, from_state, to_state) DO UPDATE SET count = daily_transitions.count + excluded.count", (f"ref:{new_ap}", f"ref:{old_ap}"))
                cur.execute("DELETE FROM daily_transitions WHERE from_state = ?", (f"ref:{old_ap}",))
            cur.execute("INSERT INTO daily_transitions (day, from_state, to_state, count) SELECT day, 'ref:youtube.com', to_state, count FROM daily_transitions WHERE from_state = 'ref:youtube' ON CONFLICT(day, from_state, to_state) DO UPDATE SET count = daily_transitions.count + excluded.count")
            cur.execute("DELETE FROM daily_transitions WHERE from_state = 'ref:youtube'")
            dom_id, agg = self._get_or_create_id("domains", "mikelev.in"), {}
            for d_str, p_val, ua_val, ip_id, cnt in cur.execute("SELECT t.date, p.value, ua.value, t.ip_id, SUM(t.count) FROM telemetry t JOIN paths p ON t.path_id = p.id JOIN user_agents ua ON t.ua_id = ua.id JOIN ips i ON t.ip_id = i.id LEFT JOIN referrers r ON t.referrer_id = r.id WHERE instr(p.value, '?src=') > 0 AND (r.value IS NULL OR r.value = '-' OR r.value = '') AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%' AND t.path_id IN (SELECT DISTINCT path_id FROM daily_logs WHERE status BETWEEN 200 AND 299) GROUP BY t.date, p.value, ua.id, t.ip_id").fetchall():
                norm = normalize_external_referrer("-", p_val or "")
                if norm is None or _STATIC_SUBRESOURCE_RE.search(p_val or "") or _PIRATE_TARGET_RE.search(p_val or ""):
                    continue
                c_ref, r_ap, r_pid = norm[0], extract_registered_domain(norm[1]), self._get_or_create_id("paths", (p_val or "/").split("?", 1)[0] or "/")
                c, hum = int(cnt or 0), (int(cnt or 0) if self.is_likely_human_ua(ua_val) else 0)
                cur.execute("INSERT OR IGNORE INTO external_referrers (referrer, ref_host, ref_apex, first_seen, last_seen) VALUES (?, ?, ?, ?, ?)", (c_ref, r_ap, r_ap, d_str, d_str))
                cur.execute("INSERT INTO referrer_radar (ref_apex, domain_id, path_id, first_referrer, last_referrer, first_seen, last_seen, total_count, human_count, bot_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(ref_apex, domain_id, path_id) DO UPDATE SET total_count = total_count + excluded.total_count, human_count = human_count + excluded.human_count, bot_count = bot_count + excluded.bot_count", (r_ap, dom_id, r_pid, c_ref, c_ref, d_str, d_str, c, hum, c - hum))
                prev = agg.get((d_str, r_ap, dom_id, r_pid))
                agg[(d_str, r_ap, dom_id, r_pid)] = (c_ref, (prev[1] if prev else 0) + c, (prev[2] if prev else 0) + hum, (prev[3] if prev else 0) + (c - hum), (prev[4] if prev else set()) | {int(ip_id)})
            for (d_str, r_ap, dm, pid), (sr, tot, hum, bot, ips) in agg.items():
                cur.execute("INSERT INTO referrer_daily_logs (date, ref_apex, domain_id, path_id, sample_referrer, count, human_count, bot_count, unique_ips) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(date, ref_apex, domain_id, path_id) DO UPDATE SET count = count + excluded.count, human_count = human_count + excluded.human_count, bot_count = bot_count + excluded.bot_count, unique_ips = unique_ips + excluded.unique_ips", (d_str, r_ap, dm, pid, sr, tot, hum, bot, len(ips)))
            conn.commit()
            self.increment_counter("social_compound_v1", 1)
        except Exception:
            return
        self._refresh_social_daily_metrics_v2()

    def _refresh_social_daily_metrics_v2(self) -> None:
        """One-time human-IP-bounded refresh of social_in & yt_referral_human in daily_metrics."""
        try:
            if self.get_counter("social_compound_v2") >= 1:
                return
            conn, cur = self.get_conn(), self.get_conn().cursor()
            cur.execute("DELETE FROM daily_metrics WHERE metric IN ('social_in', 'yt_referral_human')")
            ph = ",".join("?" for _ in SOCIAL_PLATFORMS)
            cur.execute(f"INSERT OR REPLACE INTO daily_metrics (metric, dim, day, count, unique_ips) SELECT CASE WHEN rdl.ref_apex = 'youtube.com' THEN 'yt_referral_human' ELSE 'social_in' END, CASE WHEN rdl.ref_apex = 'youtube.com' THEN d.value ELSE rdl.ref_apex END, rdl.date, SUM(rdl.human_count), SUM(MIN(rdl.human_count, rdl.unique_ips)) FROM referrer_daily_logs rdl JOIN domains d ON rdl.domain_id = d.id WHERE rdl.human_count > 0 AND rdl.ref_apex IN ({ph}) GROUP BY 1, 2, 3", tuple(SOCIAL_PLATFORMS))
            conn.commit()
            self.increment_counter("social_compound_v2", 1)
        except Exception:
            pass

    def backfill_external_referrers(self):
        """One-time idempotent backfill of external_referrers, referrer_radar, & referrer_daily_logs."""
        try:
            conn = self.get_conn()
            cur = conn.cursor()
            if (cur.execute("SELECT COUNT(*) FROM referrer_radar").fetchone() or [0])[0] > 0:
                return
            rows = cur.execute("SELECT id, value FROM referrers WHERE value IS NOT NULL AND value != '-' AND value != ''").fetchall()
            valid_refs = {int(rid): (*norm, extract_registered_domain(norm[1])) for rid, rval in rows if (norm := normalize_external_referrer(rval)) is not None}
            if not valid_refs:
                return
            dom_id, ref_ids, agg_daily, agg_radar, ref_bounds = self._get_or_create_id("domains", "mikelev.in"), list(valid_refs), {}, {}, {}
            for idx in range(0, len(ref_ids), 400):
                chunk = ref_ids[idx : idx + 400]
                sql = f"SELECT t.date, t.referrer_id, t.path_id, t.ip_id, p.value, ua.value, SUM(t.count) FROM telemetry t JOIN paths p ON t.path_id = p.id JOIN user_agents ua ON t.ua_id = ua.id JOIN ips i ON t.ip_id = i.id WHERE t.referrer_id IN ({','.join('?' for _ in chunk)}) AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%' AND t.path_id IN (SELECT DISTINCT path_id FROM daily_logs WHERE status BETWEEN 200 AND 299) GROUP BY t.date, t.referrer_id, t.path_id, t.ip_id, ua.id"
                for d_str, rid, pid, ip_id, p_val, ua_val, cnt in cur.execute(sql, chunk).fetchall():
                    if _STATIC_SUBRESOURCE_RE.search(p_val or "") or _PIRATE_TARGET_RE.search(p_val or ""):
                        continue
                    canon_ref, r_host, r_apex = valid_refs[int(rid)]
                    r_pid = self._get_or_create_id("paths", p_val.split("?", 1)[0]) if "?" in (p_val or "") else int(pid)
                    c, is_hum = int(cnt or 0), self.is_likely_human_ua(ua_val)
                    b_cur = ref_bounds.get(canon_ref)
                    ref_bounds[canon_ref] = (r_host, r_apex, min(b_cur[2], d_str) if b_cur else d_str, max(b_cur[3], d_str) if b_cur else d_str)
                    rk, dk = (r_apex, dom_id, r_pid), (d_str, r_apex, dom_id, r_pid)
                    rc, dc = agg_radar.get(rk), agg_daily.get(dk)
                    agg_radar[rk] = (canon_ref if not rc or d_str < rc[2] else rc[0], canon_ref if not rc or d_str >= rc[3] else rc[1], min(rc[2], d_str) if rc else d_str, max(rc[3], d_str) if rc else d_str, (rc[4] if rc else 0) + c, (rc[5] if rc else 0) + (c if is_hum else 0), (rc[6] if rc else 0) + (0 if is_hum else c))
                    s_ref = canon_ref if (not dc or len(canon_ref) > len(dc[0])) else dc[0]
                    agg_daily[dk] = (s_ref, (dc[1] if dc else 0) + c, (dc[2] if dc else 0) + (c if is_hum else 0), (dc[3] if dc else 0) + (0 if is_hum else c), (dc[4] if dc else set()) | {int(ip_id)})
            conn.executemany("INSERT OR IGNORE INTO external_referrers (referrer, ref_host, ref_apex, first_seen, last_seen) VALUES (?, ?, ?, ?, ?)", [(r, h, ap, f_dt, l_dt) for r, (h, ap, f_dt, l_dt) in ref_bounds.items()])
            conn.executemany("INSERT OR REPLACE INTO referrer_radar (ref_apex, domain_id, path_id, first_referrer, last_referrer, first_seen, last_seen, total_count, human_count, bot_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [(ap, dm, p, fr, lr, fd, ld, tot, hum, bot) for (ap, dm, p), (fr, lr, fd, ld, tot, hum, bot) in agg_radar.items()])
            conn.executemany("INSERT OR REPLACE INTO referrer_daily_logs (date, ref_apex, domain_id, path_id, sample_referrer, count, human_count, bot_count, unique_ips) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [(d, ap, dm, p, sr, tot, hum, bot, len(ips)) for (d, ap, dm, p), (sr, tot, hum, bot, ips) in agg_daily.items()])
            conn.commit()
        except Exception:
            pass

    def verify_fcrdns_ip(self, ip_str, ua_str):
        """Verify Forward-Confirmed Reverse DNS (FCrDNS) for major crawlers (Googlebot, bingbot, Applebot)."""
        import socket
        ua_low = (ua_str or "").lower()
        expected_suffixes = None
        if "googlebot" in ua_low or "googleother" in ua_low:
            expected_suffixes = (".googlebot.com", ".google.com", ".googleusercontent.com")
        elif "bingbot" in ua_low:
            expected_suffixes = (".search.msn.com",)
        elif "applebot" in ua_low:
            expected_suffixes = (".applebot.apple.com",)
        if not expected_suffixes:
            return None
        try:
            ip_id = self._get_or_create_id("ips", ip_str)
            if not ip_id:
                return None
            conn = self.get_conn()
            cur = conn.cursor()
            cur.execute("SELECT fcrdns_ok FROM dns_audit WHERE ip_id = ?", (ip_id,))
            row = cur.fetchone()
            if row is not None:
                return bool(row[0])
            old_to = socket.getdefaulttimeout()
            socket.setdefaulttimeout(1.5)
            try:
                ptr_host = socket.gethostbyaddr(ip_str)[0].rstrip(".").lower()
                fcrdns_ok = 0
                if ptr_host.endswith(expected_suffixes):
                    fwd_ips = {ai[4][0] for ai in socket.getaddrinfo(ptr_host, None)}
                    if ip_str in fwd_ips:
                        fcrdns_ok = 1
            except Exception:
                ptr_host = ""
                fcrdns_ok = 0
            finally:
                socket.setdefaulttimeout(old_to)
            conn.execute(
                "INSERT OR REPLACE INTO dns_audit (ip_id, ptr_host, fcrdns_ok) VALUES (?, ?, ?)",
                (ip_id, ptr_host, fcrdns_ok),
            )
            conn.commit()
            return bool(fcrdns_ok)
        except Exception:
            return None

    def backfill_dns_audit(self):
        """One-time bounded FCrDNS seed; steady-state crawler hits are audited live in log_request."""
        try:
            if self.get_counter("dns_audit_v1") >= 1:
                return
            cur = self.get_conn().cursor()
            rows = cur.execute(
                "SELECT DISTINCT i.id, i.value, ua.value FROM daily_logs l JOIN ips i ON l.ip_id = i.id JOIN user_agents ua ON l.ua_id = ua.id LEFT JOIN dns_audit d ON d.ip_id = i.id WHERE d.ip_id IS NULL AND (ua.value LIKE '%Googlebot%' OR ua.value LIKE '%bingbot%' OR ua.value LIKE '%Applebot%') LIMIT 8"
            ).fetchall()
            for _, ip_val, ua_val in rows:
                self.verify_fcrdns_ip(ip_val, ua_val)
            self.increment_counter("dns_audit_v1", 1)
        except Exception:
            pass

    def backfill_rfc9421_from_access_log(self, log_path="/var/log/nginx/access.log"):
        """One-time backfill of RFC 9421 Signature-Agent hits from access.log when rfc9421_logs is empty."""
        import re
        try:
            conn = self.get_conn()
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM rfc9421_logs")
            if (cur.fetchone() or [0])[0] > 0:
                return
            p = Path(log_path)
            if not p.is_file():
                return
            pat = re.compile(
                r'^(?P<ip>[\d\.]+) - - \[(?P<dt>\d{2}/[A-Za-z]{3}/\d{4}):.*?\] ".*?" \d+ \d+ ".*?" "(?P<ua>.*?)" .*?Sig:"(?P<sig>[^"]+)"'
            )
            date_str = datetime.date.today().isoformat()
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if 'Sig:"' not in line or 'Sig:"-"' in line:
                        continue
                    m = pat.search(line)
                    if not m:
                        continue
                    sig = m.group("sig").replace(r"\x22", '"').strip().strip('"').strip()
                    if not sig or sig == "-":
                        continue
                    ip_id = self._get_or_create_id("ips", m.group("ip"))
                    ua_id = self._get_or_create_id("user_agents", m.group("ua"))
                    sig_id = self._get_or_create_id("sig_agents", sig)
                    conn.execute(
                        """
                        INSERT INTO rfc9421_logs (date, ip_id, ua_id, sig_id, count)
                        VALUES (?, ?, ?, ?, 1)
                        ON CONFLICT(date, ip_id, ua_id, sig_id)
                        DO UPDATE SET count = count + 1, last_updated = CURRENT_TIMESTAMP
                        """,
                        (date_str, ip_id, ua_id, sig_id),
                    )
            conn.commit()
        except Exception:
            pass

    def _get_or_create_id(self, table, value):
        """Helper to manage normalized dimensions."""
        conn = self.get_conn()
        cur = conn.cursor()
        
        # Try to find existing
        cur.execute(f"SELECT id FROM {table} WHERE value = ?", (value,))
        res = cur.fetchone()
        if res:
            return res[0]
            
        # Insert new (Ignore conflicts to be safe against race conditions)
        try:
            cur.execute(f"INSERT OR IGNORE INTO {table} (value) VALUES (?)", (value,))
            conn.commit()
            # Fetch again to get the ID
            cur.execute(f"SELECT id FROM {table} WHERE value = ?", (value,))
            return cur.fetchone()[0]
        except:
            return None

    def log_request(self, ip, ua, path, status, date_str=None, referrer=None, accept=None, served_md=None, host=None, sig_agent=None, is_pirate=False, ts=None):
        """
        The Main Ingestor. 
        Takes raw log data, normalizes it, and updates the daily counter.
        """
        if not date_str:
            date_str = (datetime.date.fromtimestamp(int(ts)) if ts is not None else datetime.date.today()).isoformat()
        if host is not None:
            host = self._canonical_host(host) or None

        # 1. Resolve IDs (The Normalization)
        ip_id = self._get_or_create_id('ips', ip)
        ua_id = self._get_or_create_id('user_agents', ua)
        path_id = self._get_or_create_id('paths', path)

        # 2. Upsert the Daily Record
        sql = """
            INSERT INTO daily_logs (date, ip_id, ua_id, path_id, status, count)
            VALUES (?, ?, ?, ?, ?, 1)
            ON CONFLICT(date, ip_id, ua_id, path_id, status) 
            DO UPDATE SET count = count + 1, last_updated = CURRENT_TIMESTAMP
        """
        
        conn = self.get_conn()
        conn.execute(sql, (date_str, ip_id, ua_id, path_id, status))

        # 3. Handle Telemetry (If provided by the new Nginx format)
        if accept is not None:
            ref_id = self._get_or_create_id('referrers', referrer) if referrer else None
            acc_id = self._get_or_create_id('accept_headers', accept)
            is_md = 1 if served_md == '1' else 0
            
            sql_telemetry = """
                INSERT INTO telemetry (date, ip_id, path_id, ua_id, referrer_id, accept_id, served_md, count)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(date, ip_id, path_id, ua_id, referrer_id, accept_id, served_md) 
                DO UPDATE SET count = count + 1, last_updated = CURRENT_TIMESTAMP
            """
            conn.execute(sql_telemetry, (date_str, ip_id, path_id, ua_id, ref_id, acc_id, is_md))

        # 4. Handle Domain Multi-Tenancy Sidecar
        if host:
            dom_id = self._get_or_create_id('domains', host.lower().strip())
            sql_domain = """
                INSERT INTO domain_daily_logs (date, domain_id, path_id, ua_id, status, count)
                VALUES (?, ?, ?, ?, ?, 1)
                ON CONFLICT(date, domain_id, path_id, ua_id, status)
                DO UPDATE SET count = count + 1, last_updated = CURRENT_TIMESTAMP
            """
            conn.execute(sql_domain, (date_str, dom_id, path_id, ua_id, status))

        # 5. Handle RFC 9421 Web Bot Auth Signature-Agent Sidecar
        if sig_agent and sig_agent != "-":
            sig_id = self._get_or_create_id('sig_agents', sig_agent)
            sql_sig = """
                INSERT INTO rfc9421_logs (date, ip_id, ua_id, sig_id, count)
                VALUES (?, ?, ?, ?, 1)
                ON CONFLICT(date, ip_id, ua_id, sig_id)
                DO UPDATE SET count = count + 1, last_updated = CURRENT_TIMESTAMP
            """
            conn.execute(sql_sig, (date_str, ip_id, ua_id, sig_id))
        # 6. Handle Script-Kiddie Pirate & IDS Footprint Sidecar
        if is_pirate:
            dom_id_p = self._get_or_create_id('domains', (host or 'mikelev.in').lower().strip())
            sql_pirate = """
                INSERT INTO pirate_logs (date, ip_id, ua_id, path_id, domain_id, status, count)
                VALUES (?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(date, ip_id, ua_id, path_id, domain_id, status)
                DO UPDATE SET count = count + 1, last_updated = CURRENT_TIMESTAMP
            """
            conn.execute(sql_pirate, (date_str, ip_id, ua_id, path_id, dom_id_p, int(status)))

        # 7. Handle Normalized External Referrer Sidecar (Compound-Key Radar & Daily N/P Ledger)
        _door_base = (path or "").split("?", 1)[0].rstrip("/")
        if not is_pirate and (200 <= int(status) < 300 or (int(status) in (301, 302, 307, 308) and (_door_base in ("/live", "/discord", "/tip") or _door_base.startswith("/tip/")))) and not _STATIC_SUBRESOURCE_RE.search(path or ""):
            norm_ref = normalize_external_referrer(referrer, path or "")
            if norm_ref is not None:
                canon_ref, ref_host = norm_ref
                ref_apex = extract_registered_domain(ref_host)
                dom_id_r = self._get_or_create_id("domains", (host or "mikelev.in").lower().strip())
                r_pid = self._get_or_create_id("paths", path.split("?", 1)[0]) if "?" in (path or "") else path_id
                is_hum = 1 if (self.is_likely_human_ua(ua) and not self._is_markdown_fetch(path, served_md)) else 0
                if getattr(self, "_ip_gate_date", None) != date_str:
                    conn.execute("DELETE FROM referrer_daily_ip_gate WHERE date < ?", (date_str,))
                    self._ip_gate_date = date_str
                new_ip = 1 if conn.execute("INSERT OR IGNORE INTO referrer_daily_ip_gate VALUES (?, ?, ?, ?, ?)", (date_str, ref_apex, dom_id_r, r_pid, ip_id)).rowcount > 0 else 0
                seen_ts = datetime.datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M:%S") if ts is not None else (f"{date_str} {time.strftime('%H:%M:%S')}" if date_str == datetime.date.today().isoformat() else f"{date_str} 00:00:00")
                conn.execute("INSERT INTO external_referrers (referrer, ref_host, ref_apex, first_seen, last_seen) VALUES (?, ?, ?, ?, ?) ON CONFLICT(referrer) DO UPDATE SET first_seen = MIN(external_referrers.first_seen, excluded.first_seen), last_seen = MAX(external_referrers.last_seen, excluded.last_seen)", (canon_ref, ref_host, ref_apex, seen_ts, seen_ts))
                conn.execute("INSERT INTO referrer_radar (ref_apex, domain_id, path_id, first_referrer, last_referrer, first_seen, last_seen, total_count, human_count, bot_count) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?) ON CONFLICT(ref_apex, domain_id, path_id) DO UPDATE SET first_referrer = CASE WHEN excluded.first_seen < referrer_radar.first_seen THEN excluded.first_referrer ELSE referrer_radar.first_referrer END, last_referrer = CASE WHEN excluded.last_seen >= referrer_radar.last_seen THEN excluded.last_referrer ELSE referrer_radar.last_referrer END, first_seen = MIN(referrer_radar.first_seen, excluded.first_seen), last_seen = MAX(referrer_radar.last_seen, excluded.last_seen), total_count = total_count + 1, human_count = human_count + excluded.human_count, bot_count = bot_count + excluded.bot_count", (ref_apex, dom_id_r, r_pid, canon_ref, canon_ref, seen_ts, seen_ts, is_hum, 1 - is_hum))
                conn.execute("INSERT INTO referrer_daily_logs (date, ref_apex, domain_id, path_id, sample_referrer, count, human_count, bot_count, unique_ips) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?) ON CONFLICT(date, ref_apex, domain_id, path_id) DO UPDATE SET sample_referrer = CASE WHEN length(excluded.sample_referrer) > length(referrer_daily_logs.sample_referrer) THEN excluded.sample_referrer ELSE referrer_daily_logs.sample_referrer END, count = count + 1, human_count = human_count + excluded.human_count, bot_count = bot_count + excluded.bot_count, unique_ips = unique_ips + excluded.unique_ips, last_updated = CURRENT_TIMESTAMP", (date_str, ref_apex, dom_id_r, r_pid, canon_ref, is_hum, 1 - is_hum, new_ip))

        # 8. Handle Orthogonal AI/Bot Agent Compound-Key Radar (Referer-less Ingestion & Live-RAG)
        if not is_pirate and 200 <= int(status) < 300 and not str(ip or "").startswith(("127.", "10.", "192.168.")) and not _STATIC_SUBRESOURCE_RE.search(path or "") and not _PIRATE_TARGET_RE.search(path or ""):
            is_md_req = self._is_markdown_fetch(path, served_md)
            ag_info = self._classify_radar_agent(ua) or (("stealth-browser-md", 0) if (is_md_req and self.is_likely_human_ua(ua)) else None)
            ag_path = self._canonical_radar_path(path or "/")
            if ag_info is not None and ag_path not in ("/robots.txt", "/favicon.ico"):
                ag_key, is_rag = ag_info
                dom_id_a = self._get_or_create_id("domains", (host or "mikelev.in").lower().strip())
                a_pid = self._get_or_create_id("paths", ag_path)
                md_inc = 1 if is_md_req else 0
                conn.execute(
                    "INSERT INTO agent_radar (agent_key, domain_id, path_id, first_seen, last_seen, total_count, md_count, active_days, is_rag) VALUES (?, ?, ?, ?, ?, 1, ?, 1, ?) "
                    "ON CONFLICT(agent_key, domain_id, path_id) DO UPDATE SET total_count = agent_radar.total_count + 1, md_count = agent_radar.md_count + excluded.md_count, "
                    "active_days = agent_radar.active_days + CASE WHEN substr(agent_radar.last_seen, 1, 10) < substr(excluded.last_seen, 1, 10) THEN 1 ELSE 0 END, "
                    "is_rag = MAX(agent_radar.is_rag, excluded.is_rag), first_seen = MIN(agent_radar.first_seen, excluded.first_seen), last_seen = MAX(agent_radar.last_seen, excluded.last_seen)",
                    (ag_key, dom_id_a, a_pid, date_str, date_str, md_inc, is_rag),
                )

        self._record_request_funnel_metrics(date_str, ip, ua, path, status, referrer, served_md, host, is_pirate, ip_id=ip_id, ts=ts, accept=accept)
        conn.commit()
        if ua and any(k in ua.lower() for k in ("googlebot", "googleother", "bingbot", "applebot")):
            self.verify_fcrdns_ip(ip, ua)

    def is_likely_human_ua(self, ua_str: str | None) -> bool:
        """True when User-Agent matches a standard interactive browser rather than a bot or CLI client."""
        s = (ua_str or "").strip()
        if not s or "HeadlessChrome" in s or "Google-InspectionTool" in s or "Nexus 5X" in s or self._detect_rollup_key(s) is not None:
            return False
        return s.startswith("Mozilla/5.0 ") and any(k in s for k in ("AppleWebKit", "Gecko", "Windows NT", "Macintosh", "X11", "Android", "iPhone", "iPad"))

    def get_external_referrals(self, days: int = 30, limit: int = 50, humans_only: bool = False):
        """Return (sample_referrer, ref_apex, domain, path, hits, human_hits, bot_hits, first_seen, last_seen, unique_ips)."""
        cutoff = (datetime.date.today() - datetime.timedelta(days=max(1, int(days)))).isoformat()
        hum_clause = "AND rdl.human_count > 0" if humans_only else ""
        sql = f"SELECT MAX(rdl.sample_referrer), rdl.ref_apex, d.value, p.value, SUM(rdl.count) as hits, SUM(rdl.human_count), SUM(rdl.bot_count), rr.first_seen, rr.last_seen, SUM(rdl.unique_ips) FROM referrer_daily_logs rdl JOIN referrer_radar rr ON (rdl.ref_apex = rr.ref_apex AND rdl.domain_id = rr.domain_id AND rdl.path_id = rr.path_id) JOIN domains d ON rdl.domain_id = d.id JOIN paths p ON rdl.path_id = p.id WHERE rdl.date >= ? {hum_clause} GROUP BY rdl.ref_apex, rdl.domain_id, rdl.path_id ORDER BY hits DESC, SUM(rdl.unique_ips) DESC LIMIT ?"
        return self.get_conn().execute(sql, (cutoff, int(limit))).fetchall()

    def get_referrer_radar(self, days: int = 30, limit: int = 30, humans_only: bool = False):
        """Return newest (ref_apex, domain, path, hits, human_hits, bot_hits, unique_ips, first_seen, last_seen, first_referrer)."""
        cutoff = (datetime.date.today() - datetime.timedelta(days=max(1, int(days)))).isoformat()
        hum_clause = "AND rr.human_count > 0" if humans_only else ""
        sql = f"SELECT rr.ref_apex, d.value, p.value, COALESCE(SUM(rdl.count), rr.total_count), COALESCE(SUM(rdl.human_count), rr.human_count), COALESCE(SUM(rdl.bot_count), rr.bot_count), COALESCE(SUM(rdl.unique_ips), 1), rr.first_seen, rr.last_seen, rr.first_referrer FROM referrer_radar rr JOIN domains d ON rr.domain_id = d.id JOIN paths p ON rr.path_id = p.id LEFT JOIN referrer_daily_logs rdl ON (rdl.ref_apex = rr.ref_apex AND rdl.domain_id = rr.domain_id AND rdl.path_id = rr.path_id AND rdl.date >= ?) WHERE substr(rr.first_seen, 1, 10) >= ? {hum_clause} GROUP BY rr.ref_apex, rr.domain_id, rr.path_id ORDER BY rr.first_seen DESC, rr.rowid DESC LIMIT ?"
        return self.get_conn().execute(sql, (cutoff, cutoff, int(limit))).fetchall()

    _GENERIC_RADAR_SKIP_KEYS = frozenset({
        "axios", "curl", "wget", "python-requests", "python-httpx", "python",
        "go-http-client", "aiohttp", "urllib", "headlesschrome", "censys",
        "zgrab", "nuclei", "masscan", "google-safety", "google-inspectiontool",
    })
    _LIVE_RAG_AGENT_KEYS = frozenset({
        "chatgpt-user", "claude-user", "claude-web", "claude-code",
        "perplexity-user", "exauser", "duckassistbot", "youbot",
    })

    @staticmethod
    def _canonical_radar_path(raw_path: str) -> str:
        """Normalize query strings & negotiated /index.md suffixes so agent_radar joins referrer_radar on path_id."""
        p = (raw_path or "/").split("?", 1)[0].split("#", 1)[0].strip()
        p = re.sub(r"/{2,}", "/", p if p.startswith("/") else f"/{p}")
        p = re.sub(r"/index\.(?:md|html)$", "/", p, flags=re.IGNORECASE)
        return p or "/"

    def _classify_radar_agent(self, ua_str: str | None) -> tuple[str, int] | None:
        """Return (agent_key, is_rag) for named Search/AI crawlers & Live-RAG user agents, else None."""
        if not ua_str or self.is_likely_human_ua(ua_str):
            return None
        key = self._detect_rollup_key(ua_str)
        if not key or key in self._GENERIC_RADAR_SKIP_KEYS or any(b in key for b in ("zgrab", "nuclei", "masscan", "censys")):
            return None
        is_rag = 1 if (key in self._LIVE_RAG_AGENT_KEYS or key.endswith("-user")) else 0
        return key, is_rag

    def backfill_agent_radar(self) -> None:
        """One-time indexed backfill of agent_radar from daily_logs & telemetry so steady-state inserts act as a radar."""
        try:
            conn = self.get_conn()
            cur = conn.cursor()
            if (cur.execute("SELECT COUNT(*) FROM agent_radar").fetchone() or [0])[0] > 0:
                return
            ua_map = {int(uid): info for uid, uval in cur.execute("SELECT id, value FROM user_agents").fetchall() if (info := self._classify_radar_agent(uval)) is not None}
            if not ua_map:
                return
            agg, md_agg, ua_ids = {}, {}, list(ua_map)
            for idx in range(0, len(ua_ids), 300):
                chunk = ua_ids[idx : idx + 300]
                ph = ",".join("?" for _ in chunk)
                for d_s, uid, p_v, cnt in cur.execute(f"SELECT l.date, l.ua_id, p.value, SUM(l.count) FROM daily_logs l JOIN paths p ON l.path_id = p.id JOIN ips i ON l.ip_id = i.id WHERE l.ua_id IN ({ph}) AND l.status BETWEEN 200 AND 299 AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%' GROUP BY l.date, l.ua_id, p.value", chunk).fetchall():
                    if _STATIC_SUBRESOURCE_RE.search(p_v or "") or _PIRATE_TARGET_RE.search(p_v or ""):
                        continue
                    cp = self._canonical_radar_path(p_v or "/")
                    if cp in ("/robots.txt", "/favicon.ico"):
                        continue
                    ag_k, is_r = ua_map[int(uid)]
                    rec = agg.setdefault((ag_k, "mikelev.in", cp), [d_s, d_s, 0, set(), is_r, 0])
                    rec[0], rec[1], rec[2], rec[4], rec[5] = min(rec[0], d_s), max(rec[1], d_s), rec[2] + int(cnt or 0), max(rec[4], is_r), rec[5] + (int(cnt or 0) if self._is_markdown_fetch(p_v) else 0)
                    rec[3].add(d_s)
                for d_s, dm_v, uid, p_v, cnt in cur.execute(f"SELECT ddl.date, d.value, ddl.ua_id, p.value, SUM(ddl.count) FROM domain_daily_logs ddl JOIN domains d ON ddl.domain_id = d.id JOIN paths p ON ddl.path_id = p.id WHERE ddl.ua_id IN ({ph}) AND ddl.status BETWEEN 200 AND 299 AND d.value != 'mikelev.in' GROUP BY ddl.date, d.value, ddl.ua_id, p.value", chunk).fetchall():
                    dm_clean = (dm_v or "").strip().lower()
                    if dm_clean not in INTERNAL_DOMAINS or _STATIC_SUBRESOURCE_RE.search(p_v or "") or _PIRATE_TARGET_RE.search(p_v or ""):
                        continue
                    cp = self._canonical_radar_path(p_v or "/")
                    if cp in ("/robots.txt", "/favicon.ico"):
                        continue
                    ag_k, is_r = ua_map[int(uid)]
                    rec = agg.setdefault((ag_k, dm_clean, cp), [d_s, d_s, 0, set(), is_r, 0])
                    rec[0], rec[1], rec[2], rec[4], rec[5] = min(rec[0], d_s), max(rec[1], d_s), rec[2] + int(cnt or 0), max(rec[4], is_r), rec[5] + (int(cnt or 0) if self._is_markdown_fetch(p_v) else 0)
                    rec[3].add(d_s)
                for d_s, uid, p_v, cnt in cur.execute(f"SELECT t.date, t.ua_id, p.value, SUM(t.count) FROM telemetry t JOIN paths p ON t.path_id = p.id JOIN ips i ON t.ip_id = i.id WHERE t.served_md = 1 AND t.ua_id IN ({ph}) AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%' GROUP BY t.date, t.ua_id, p.value", chunk).fetchall():
                    cp = self._canonical_radar_path(p_v or "/")
                    if cp not in ("/robots.txt", "/favicon.ico") and not _STATIC_SUBRESOURCE_RE.search(p_v or ""):
                        md_agg[(ua_map[int(uid)][0], cp)] = md_agg.get((ua_map[int(uid)][0], cp), 0) + int(cnt or 0)
            dom_ids = {dm: self._get_or_create_id("domains", dm) for dm in {k[1] for k in agg}}
            rows_out = []
            for (ag_k, dm_s, cp), (f_s, l_s, tot, days_set, is_r, path_md_c) in agg.items():
                pid = self._get_or_create_id("paths", cp)
                md_c = max(md_agg.get((ag_k, cp), 0) if dm_s == "mikelev.in" else 0, int(path_md_c))
                rows_out.append((ag_k, dom_ids[dm_s], pid, f_s, l_s, tot, min(tot, md_c), len(days_set), is_r))
            conn.executemany("INSERT OR REPLACE INTO agent_radar (agent_key, domain_id, path_id, first_seen, last_seen, total_count, md_count, active_days, is_rag) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows_out)
            conn.commit()
        except Exception:
            pass

    def get_compound_radar_cracks(self, days: int = 14, limit: int = 10) -> dict:
        """Query post-catch-up compound-key B-trees across orthogonal Referrer, Live-RAG/Agent, & Convergence axes."""
        conn = self.get_conn()
        ref_d_row = conn.execute("SELECT MAX(MAX(substr(last_seen, 1, 10)), (SELECT COALESCE(MAX(last_seen), '') FROM agent_radar)) FROM referrer_radar").fetchone()
        anchor_s = (ref_d_row[0] or "")[:10]
        anchor_d = datetime.date.fromisoformat(anchor_s) if re.match(r"^\d{4}-\d{2}-\d{2}$", anchor_s) else datetime.date.today()
        cut = (anchor_d - datetime.timedelta(days=max(1, int(days)))).isoformat()
        rec_cut = (anchor_d - datetime.timedelta(days=min(6, max(1, int(days))))).isoformat()
        lim = max(1, int(limit))
        new_src = conn.execute("SELECT rr.ref_apex, MIN(substr(rr.first_seen, 1, 10)) as f0, MAX(substr(rr.last_seen, 1, 10)) as l0, SUM(rr.human_count) as hum, COUNT(DISTINCT rr.path_id) as paths FROM referrer_radar rr WHERE rr.human_count > 0 GROUP BY rr.ref_apex HAVING f0 >= ? AND hum >= 2 ORDER BY hum DESC, f0 DESC LIMIT ?", (cut, lim)).fetchall()
        multi_ref = conn.execute("SELECT rr.ref_apex, d.value, p.value, substr(rr.first_seen, 1, 10), substr(rr.last_seen, 1, 10), rr.human_count FROM referrer_radar rr JOIN domains d ON rr.domain_id = d.id JOIN paths p ON rr.path_id = p.id WHERE rr.human_count >= 2 AND substr(rr.last_seen, 1, 10) >= ? AND substr(rr.last_seen, 1, 10) > substr(rr.first_seen, 1, 10) ORDER BY substr(rr.first_seen, 1, 10) DESC, rr.human_count DESC LIMIT ?", (rec_cut, lim)).fetchall()
        ag_cracks = conn.execute("SELECT ar.agent_key, d.value, p.value, substr(ar.first_seen, 1, 10), substr(ar.last_seen, 1, 10), ar.total_count, ar.md_count, ar.active_days, ar.is_rag FROM agent_radar ar JOIN domains d ON ar.domain_id = d.id JOIN paths p ON ar.path_id = p.id WHERE substr(ar.last_seen, 1, 10) >= ? AND (ar.is_rag = 1 OR ar.active_days >= 2 OR substr(ar.first_seen, 1, 10) >= ?) ORDER BY ar.is_rag DESC, (substr(ar.first_seen, 1, 10) >= ?) DESC, ar.active_days DESC, ar.md_count DESC LIMIT ?", (rec_cut, cut, cut, lim)).fetchall()
        conv = conn.execute("SELECT d.value, p.value, COUNT(DISTINCT rr.ref_apex) as ref_n, SUM(rr.human_count) as hum_n, COALESCE((SELECT COUNT(DISTINCT ar.agent_key) FROM agent_radar ar WHERE ar.domain_id = rr.domain_id AND ar.path_id = rr.path_id), 0) as ag_n, COALESCE((SELECT SUM(ar.md_count) FROM agent_radar ar WHERE ar.domain_id = rr.domain_id AND ar.path_id = rr.path_id), 0) as md_n FROM referrer_radar rr JOIN domains d ON rr.domain_id = d.id JOIN paths p ON rr.path_id = p.id WHERE rr.human_count > 0 AND p.value NOT IN ('/', '/live', '/live/', '/discord', '/discord/') GROUP BY rr.domain_id, rr.path_id HAVING (ref_n >= 2 OR (ref_n >= 1 AND ag_n >= 1)) ORDER BY (ref_n + ag_n) DESC, hum_n DESC LIMIT ?", (lim,)).fetchall()
        return {"new_sources": [list(r) for r in new_src], "multi_day_referrals": [list(r) for r in multi_ref], "agent_cracks": [list(r) for r in ag_cracks], "convergent_paths": [list(r) for r in conv]}

    def get_rfc9421_summary(self):
        """Return (distinct_sig_agents, total_signed_events) from rfc9421_logs."""
        conn = self.get_conn()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(DISTINCT sig_id), COALESCE(SUM(count), 0) FROM rfc9421_logs")
        row = cur.fetchone()
        return (int(row[0] or 0), int(row[1] or 0)) if row else (0, 0)

    def get_new_user_agents_since(self, min_ua_id=0, limit=10):
        """Return (ua_id, ua_value, first_seen, total_hits) for bots discovered after min_ua_id."""
        conn = self.get_conn()
        cur = conn.cursor()
        sql = f"""
            SELECT ua.id, ua.value, ua.first_seen, COALESCE(SUM(l.count), 0) as hits
            FROM user_agents ua
            LEFT JOIN daily_logs l ON l.ua_id = ua.id
            WHERE ua.id > ?
              {self._BROWSER_FILTER}
            GROUP BY ua.id
            ORDER BY ua.id DESC
            LIMIT ?
        """
        cur.execute(sql, (int(min_ua_id), int(limit)))
        return cur.fetchall()

    def increment_counter(self, key, amount=1):
        """Updates a simple persistent counter."""
        sql = """
            INSERT INTO kv_store (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = value + ?, updated_at = CURRENT_TIMESTAMP
        """
        conn = self.get_conn()
        conn.execute(sql, (key, amount, amount))
        conn.commit()

    def get_counter(self, key):
        """Reads a counter."""
        conn = self.get_conn()
        cur = conn.cursor()
        cur.execute("SELECT value FROM kv_store WHERE key = ?", (key,))
        res = cur.fetchone()
        return res[0] if res else 0

    def get_top_user_agents(self, limit=5):
        """Fetches the top user agents by total hit count."""
        conn = self.get_conn()
        cur = conn.cursor()
        sql = """
            SELECT ua.value, SUM(logs.count) as total
            FROM daily_logs logs
            JOIN user_agents ua ON logs.ua_id = ua.id
            GROUP BY ua.id
            ORDER BY total DESC
            LIMIT ?
        """
        cur.execute(sql, (limit,))
        return cur.fetchall()

    # Helper to construct the exclusion clause
    # We filter out UAs that are "Mozilla" but NOT "compatible" (which bots often use)
    # AND contain typical platform strings.
    # UPDATE: Added exclusion for Googlebot Smartphone/Inspection (Nexus 5X)
    # UPDATE: Added exclusion for generic HTTP clients (python-httpx, Go-http-client)
    # UPDATE: Added exclusion for Google Inspection Tool and ancient Ubuntu 10.04 bots
    _BROWSER_FILTER = """
        AND ua.value NOT LIKE '%Nexus 5X%'
        AND ua.value NOT LIKE '%Google-InspectionTool%'
        AND ua.value NOT LIKE '%Ubuntu/10.04%'
        AND ua.value NOT LIKE '%Ubuntu%'  /* Admin Scrub: Catches your local dev boxes */
        AND ua.value NOT LIKE '%iPad%'    /* Admin Scrub: Catches the iPad OS leak */
        AND ua.value NOT LIKE 'python-httpx%'
        AND ua.value NOT LIKE 'Go-http-client%'
        AND NOT (
            ua.value LIKE 'Mozilla%' 
            AND ua.value NOT LIKE '%compatible%' 
            AND ua.value NOT LIKE '%HeadlessChrome%'
            AND (
                ua.value LIKE '%Windows NT%' OR 
                ua.value LIKE '%Macintosh%' OR 
                ua.value LIKE '%X11%' OR      /* Broadened to catch all X11 variants */
                ua.value LIKE '%iPhone%' OR
                ua.value LIKE '%iPad%' OR     /* Added iPad to standard OS checks */
                ua.value LIKE '%Android%'
            )
        )
    """

    # NEW: The AIE Aggregation Query
    def get_ai_education_status(self):
        """
        Groups traffic by AI Family to visualize Education Rate.
        Who is actually learning from us?
        """
        conn = self.get_conn()
        cur = conn.cursor()
        
        # We categorize the Known Bots into Families
        case_lines = []
        for bot, family in BOT_INTEL["seen"].items():
            if family not in ("Other", "Script", "Search", "SEO Tool"):
                case_lines.append(f"WHEN ua.value LIKE '%{bot}%' THEN '{family}'")
        
        case_sql = "\n                    ".join(case_lines)

        sql = f"""
            SELECT 
                CASE 
                    {case_sql}
                    ELSE 'Other Agents'
                END as family,
                SUM(logs.count) as total
            FROM daily_logs logs
            JOIN user_agents ua ON logs.ua_id = ua.id
            WHERE family != 'Other Agents' 
            {self._BROWSER_FILTER}
            GROUP BY family
            ORDER BY total DESC
        """
        cur.execute(sql)
        return cur.fetchall()

    _GOOGLEBOT_SPOOF_COND = """
        (
            (
                ua.value LIKE '%Googlebot%'
                AND i.value NOT LIKE '66.249.%'
                AND i.value NOT LIKE '64.233.%'
                AND i.value NOT LIKE '72.14.%'
                AND i.value NOT LIKE '74.125.%'
                AND i.value NOT LIKE '108.177.%'
                AND i.value NOT LIKE '142.250.%'
                AND i.value NOT LIKE '142.251.%'
                AND i.value NOT LIKE '172.217.%'
                AND i.value NOT LIKE '173.194.%'
                AND i.value NOT LIKE '192.178.%'
                AND i.value NOT LIKE '207.126.%'
                AND i.value NOT LIKE '209.85.%'
                AND i.value NOT LIKE '216.58.%'
                AND i.value NOT LIKE '216.239.%'
            )
            OR (
                (ua.value LIKE '%Googlebot%' OR ua.value LIKE '%bingbot%' OR ua.value LIKE '%Applebot%')
                AND i.id IN (SELECT ip_id FROM dns_audit WHERE fcrdns_ok = 0)
            )
        )
    """

    # Selective User-Agent rollup tokens: bots that rotate OS platform strings,
    # minor versions, or URL suffixes across many UA strings and would otherwise
    # crowd out other distinct bots in the HUD tables.
    _ROLLUP_BOT_TOKENS = (
        "meta-externalagent",
        "GPTBot",
        "meta-webindexer",
        "OAI-SearchBot",
        "ChatGPT-User",
        "Claude-User",
        "ClaudeBot",
        "claude-code",
        "Claude-Web",
        "GoogleOther",
        "Google-InspectionTool",
        "Storebot-Google",
        "Google-Extended",
        "Googlebot",
        "ShapBot",
        "KeenableBot",
        "ExaSearchBot",
        "ExaUser",
        "PerplexityBot",
        "Perplexity-User",
        "Amazonbot",
        "Applebot",
        "bingbot",
        "YandexBot",
        "PetalBot",
        "AhrefsBot",
        "SemrushBot",
        "DotBot",
        "MJ12bot",
        "DataForSeoBot",
        "Barkrowler",
        "DuckAssistBot",
        "facebookexternalhit",
        "FacebookBot",
        "Twitterbot",
        "LinkedInBot",
        "Discordbot",
        "TelegramBot",
        "Slackbot",
        "HeadlessChrome",
        "Bytespider",
        "axios",
        "curl/",
        "wget/",
        "python-requests",
    )
    _COMPAT_BOT_RE = re.compile(r"compatible;\s*([A-Za-z0-9._-]+)", re.IGNORECASE)
    _KEYWORD_BOT_RE = re.compile(
        r"\b([A-Za-z0-9._-]*(?:bot|spider|crawler|agent|radar|worker|mcp|research|scraper|fetcher|inspector|archiver|httpx|requests|axios|curl|wget|aiohttp|urllib|go-http-client|python)[A-Za-z0-9._-]*)",
        re.IGNORECASE,
    )
    _LEADING_AGENT_RE = re.compile(r"^([A-Za-z0-9._-]+?)(?:/[\d.]+|\s+\(|\s*$)")

    def _detect_rollup_key(self, clean_ua: str):
        """Return a canonical lowercase bot identity key so recurring bots roll up into one HUD row."""
        s = (clean_ua or "").strip()
        if not s or s == "-":
            return None
        s_lower = s.lower()
        for tok in self._ROLLUP_BOT_TOKENS:
            if tok.lower() in s_lower:
                return tok.lower().rstrip("/")
        for bot_name in sorted(KNOWN_BOTS, key=len, reverse=True):
            if bot_name in s:
                m_ext = re.search(rf"({re.escape(bot_name)}[A-Za-z0-9._-]*)", s)
                raw_tok = m_ext.group(1).strip(";/() ") if m_ext else bot_name
                return re.sub(r"[-_]+v?\d+(?:\.\d+)+$", "", raw_tok).lower()
        for m in self._COMPAT_BOT_RE.finditer(s):
            tok = m.group(1).strip(";/() ")
            if tok and tok.upper() not in ("MSIE", "MOZILLA"):
                return re.sub(r"[-_]+v?\d+(?:\.\d+)+$", "", tok).lower()
        if not s.startswith(("Mozilla/", "AppleWebKit/", "(")):
            m_lead = self._LEADING_AGENT_RE.match(s)
            if m_lead:
                return re.sub(r"[-_]+v?\d+(?:\.\d+)+$", "", m_lead.group(1).strip()).lower()
        m_kw = self._KEYWORD_BOT_RE.search(s)
        if m_kw:
            tok = m_kw.group(1).strip(";/() ")
            if tok.lower() not in ("mozilla", "applewebkit", "safari", "chrome", "gecko", "khtml", "mobile"):
                return re.sub(r"[-_]+v?\d+(?:\.\d+)+$", "", tok).lower()
        return None

    def _rollup_bot_rows(self, rows, limit=20):
        """Selectively roll up noisy multi-UA bots into their top UA with a [+N] prefix."""
        buckets = {}
        results = []
        for raw_agent, raw_total in rows:
            agent_str = str(raw_agent or "")
            count = int(raw_total or 0)
            is_spoof = agent_str.startswith("[SPOOFED-IP] ")
            is_verified = agent_str.startswith("[VERIFIED] ")
            clean_ua = agent_str
            for pfx in ("[SPOOFED-IP] ", "[VERIFIED] "):
                if clean_ua.startswith(pfx):
                    clean_ua = clean_ua[len(pfx):]
            matched_token = self._detect_rollup_key(clean_ua)
            if matched_token is None:
                results.append([agent_str, count, 0, is_spoof, is_verified, clean_ua])
                continue
            bkey = (is_spoof, matched_token)
            if bkey not in buckets:
                entry = [agent_str, count, 0, is_spoof, is_verified, clean_ua]
                buckets[bkey] = entry
                results.append(entry)
            else:
                entry = buckets[bkey]
                entry[1] += count
                entry[2] += 1
                if is_verified and not entry[3]:
                    entry[4] = True

        formatted = []
        for _, total, extra, is_spoof, is_verified, clean_ua in results:
            prefix = "[SPOOFED-IP] " if is_spoof else ("[VERIFIED] " if is_verified else "")
            rollup_tag = f"[+{extra}] " if extra > 0 else ""
            formatted.append((f"{prefix}{rollup_tag}{clean_ua}", total))
        formatted.sort(key=lambda item: item[1], reverse=True)
        return formatted[: int(limit)]

    def get_js_executors(self, limit=20): 
        conn = self.get_conn()
        cur = conn.cursor()
        # We explicitly look for the js_confirm.gif trapdoor.
        # Applies non-local IP filtering, [SPOOFED-IP] tagging, and selective bot rollup.
        sql = f"""
            SELECT
                CASE
                    WHEN {self._GOOGLEBOT_SPOOF_COND}
                    THEN '[SPOOFED-IP] ' || ua.value
                    WHEN ua.id IN (SELECT ua_id FROM rfc9421_logs)
                    THEN '[VERIFIED] ' || ua.value
                    ELSE ua.value
                END as agent,
                SUM(logs.count) as total
            FROM daily_logs logs
            JOIN ips i ON logs.ip_id = i.id
            JOIN user_agents ua ON logs.ua_id = ua.id
            JOIN paths p ON logs.path_id = p.id
            WHERE p.value LIKE '%js_confirm.gif%'
              AND i.value NOT LIKE '127.%'
              AND i.value NOT LIKE '10.%'
              AND i.value NOT LIKE '192.168.%'
              {self._BROWSER_FILTER}  /* Apply Noise Filter */
            GROUP BY agent
            ORDER BY total DESC
            LIMIT 500
        """
        cur.execute(sql)
        return self._rollup_bot_rows(cur.fetchall(), limit=limit)


    def get_markdown_readers(self, limit=20):
        conn = self.get_conn()
        cur = conn.cursor()
        # Filtered: Drop the noise (like local Ubuntu testing) so the orange Known Bots bubble to the top.
        sql = f"""
            SELECT ua.value, SUM(logs.count) as total
            FROM daily_logs logs
            JOIN user_agents ua ON logs.ua_id = ua.id
            JOIN paths p ON logs.path_id = p.id
            WHERE p.value LIKE '%.md?src=%'
              {self._BROWSER_FILTER}  /* Apply Noise Filter */
            GROUP BY ua.id
            ORDER BY total DESC
            LIMIT ?
        """
        cur.execute(sql, (limit,))
        return cur.fetchall()

    def get_md_routing_agents(self, limit=30):
        """Fetches the AI Vanguard using specific routing parameters."""
        conn = self.get_conn()
        cur = conn.cursor()
        sql = f"""
            SELECT 
                CASE 
                    WHEN p.value LIKE '%src=a+href%' THEN 'Hyperlink'
                    WHEN p.value LIKE '%src=link+rel%' THEN 'Head Tag'
                    WHEN p.value LIKE '%src=llms.txt%' THEN 'Manifest'
                    ELSE 'Unknown'
                END as ingestion_method,
                ua.value as agent,
                SUM(l.count) as total_reads
            FROM daily_logs l
            JOIN paths p ON l.path_id = p.id
            JOIN user_agents ua ON l.ua_id = ua.id
            WHERE p.value LIKE '%.md?src=%'
              AND p.value NOT LIKE '%src=content_neg%'
              {self._BROWSER_FILTER}
            GROUP BY ingestion_method, ua.id
            ORDER BY ingestion_method ASC, total_reads DESC
            LIMIT ?
        """
        cur.execute(sql, (limit,))
        return cur.fetchall()

    def get_content_neg_agents(self, limit=30):
        """Fetches the bleeding-edge bots using HTTP Accept headers."""
        conn = self.get_conn()
        cur = conn.cursor()
        # Note: Strictly requires served_md=1, Accept: text/markdown, and non-local IPs
        sql = f"""
            SELECT
                CASE
                    WHEN {self._GOOGLEBOT_SPOOF_COND}
                    THEN '[SPOOFED-IP] ' || ua.value
                    WHEN ua.id IN (SELECT ua_id FROM rfc9421_logs)
                    THEN '[VERIFIED] ' || ua.value
                    ELSE ua.value
                END as agent,
                SUM(t.count) as total_reads
            FROM telemetry t
            JOIN ips i ON t.ip_id = i.id
            JOIN paths p ON t.path_id = p.id
            JOIN user_agents ua ON t.ua_id = ua.id
            JOIN accept_headers ah ON t.accept_id = ah.id
            WHERE t.served_md = 1
              AND ah.value LIKE '%text/markdown%'
              AND p.value LIKE '%src=content_neg%'
              AND i.value NOT LIKE '127.%'
              AND i.value NOT LIKE '10.%'
              AND i.value NOT LIKE '192.168.%'
              {self._BROWSER_FILTER}
            GROUP BY agent
            ORDER BY total_reads DESC
            LIMIT 500
        """
        cur.execute(sql)
        return self._rollup_bot_rows(cur.fetchall(), limit=limit)

    _CLI_PIPE_UA_RE = re.compile(r"^(?:curl|Wget|fetch\s+libfetch|sunpug-installer)/", re.IGNORECASE)
    _SOCIAL_IN_APEX = SOCIAL_PLATFORMS

    def record_daily_metric(self, metric: str, dim: str = "all", amount: int = 1, day: str | None = None, ip_id: int | None = None, commit: bool = True) -> None:
        """Increment a compact daily directional counter (N hits + P self-erasing 24h unique IPs)."""
        d_str = day or datetime.date.today().isoformat()
        m_s, dm_s = str(metric), str(dim or "all")
        conn = self.get_conn()
        new_ip = 0
        if ip_id is not None:
            if getattr(self, "_metric_ip_gate_date", None) != d_str:
                conn.execute("DELETE FROM daily_metric_ip_gate WHERE day < ?", (d_str,))
                self._metric_ip_gate_date = d_str
            new_ip = 1 if conn.execute("INSERT OR IGNORE INTO daily_metric_ip_gate VALUES (?, ?, ?, ?)", (d_str, m_s, dm_s, int(ip_id))).rowcount > 0 else 0
        conn.execute("INSERT INTO daily_metrics (metric, dim, day, count, unique_ips) VALUES (?, ?, ?, ?, ?) ON CONFLICT(metric, dim, day) DO UPDATE SET count = count + excluded.count, unique_ips = unique_ips + excluded.unique_ips, last_updated = CURRENT_TIMESTAMP", (m_s, dm_s, d_str, int(amount), new_ip))
        if commit:
            conn.commit()

    def record_daily_transition(self, from_state: str, to_state: str, amount: int = 1, day: str | None = None, commit: bool = True) -> None:
        """Increment a daily Markov funnel transition edge (from_state -> to_state)."""
        d_str = day or datetime.date.today().isoformat()
        conn = self.get_conn()
        conn.execute("INSERT INTO daily_transitions (day, from_state, to_state, count) VALUES (?, ?, ?, ?) ON CONFLICT(day, from_state, to_state) DO UPDATE SET count = count + excluded.count, last_updated = CURRENT_TIMESTAMP", (d_str, str(from_state), str(to_state), int(amount)))
        if commit:
            conn.commit()

    def _load_or_mint_actor_salt(self, d_str: str) -> bytes:
        """Load or atomically mint today's 16-byte BLAKE2s salt in volatile /dev/shm (0600, max 2 days)."""
        cache = getattr(self, "_actor_salts", None)
        if cache is None:
            cache = self._actor_salts = {}
        if d_str in cache:
            return cache[d_str]
        import os
        shm_dir = Path(os.environ.get("HONEYBOT_SALT_DIR", "/dev/shm"))
        salt_p = shm_dir / f"honeybot_actor_salt_{os.getuid()}.json"
        salts: dict[str, str] = {}
        if shm_dir.is_dir():
            try:
                raw = json.loads(salt_p.read_text(encoding="utf-8")) if salt_p.is_file() else {}
                if isinstance(raw, dict):
                    salts = {str(k): str(v).lower() for k, v in raw.items() if isinstance(v, str) and re.fullmatch(r"[0-9a-fA-F]{32}", v)}
            except Exception:
                salts = {}
            if d_str in salts:
                sb = bytes.fromhex(salts[d_str])
                cache[d_str] = sb
                return sb
        sb = secrets.token_bytes(16)
        salts[d_str] = sb.hex()
        kept = dict(sorted(salts.items())[-2:])
        if shm_dir.is_dir():
            tmp_p = shm_dir / f".honeybot_actor_salt_{os.getuid()}.{os.getpid()}.tmp"
            try:
                fd = os.open(str(tmp_p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(kept, fh)
                os.replace(str(tmp_p), str(salt_p))
            except OSError:
                tmp_p.unlink(missing_ok=True)
        self._actor_salts = {k: (sb if k == d_str else bytes.fromhex(v)) for k, v in kept.items()}
        return sb

    def _ephemeral_actor_tag(self, ip_str: str, date_str: str | None = None) -> str:
        """Return an 8-hex RAM-salted BLAKE2s tag that rotates at midnight (zero stored PII)."""
        s, d_str = str(ip_str or "").strip(), date_str or datetime.date.today().isoformat()
        if not s or s.startswith(("127.", "10.", "192.168.")):
            return ""
        return hashlib.blake2s(f"{d_str}:{s}".encode("utf-8"), key=self._load_or_mint_actor_salt(d_str), digest_size=4).hexdigest()

    def _upsert_daily_quest(self, d_str: str, atag: str, event: str, dim: str, eff_ts: int, new_page: int) -> None:
        conn, is_ref = self.get_conn(), event.startswith("ref:")
        ref_ap = event[4:] if is_ref else ""
        ring = 3 if (event == "curl:exec" or event.startswith(("social:", "tip:"))) else (2 if (event in ("curl:airlock", "md:rfc9110") or event.startswith(("dl:", "yt_cmd:"))) else 1)
        badge = "tip" if event.startswith("tip:") else ("exec" if event == "curl:exec" else ("discord" if event == "social:discord" else ("live" if event == "social:live" else ("out" if event.startswith("social:") else ("zip" if event.startswith("dl:") else ("airlock" if event == "curl:airlock" else ("md" if event == "md:rfc9110" else ("steer" if event.startswith("yt_cmd:") else ("chat" if event == "yt_chat" else "")))))))))
        row = conn.execute("SELECT entry_ref, first_dim, max_ring, steps, pages, flags FROM daily_quests WHERE day = ? AND actor_tag = ?", (d_str, atag)).fetchone()
        if row is None:
            conn.execute("INSERT INTO daily_quests (day, actor_tag, entry_ref, first_dim, last_dim, max_ring, steps, pages, flags, first_ts, last_ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (d_str, atag, ref_ap, dim, dim, ring, 0 if is_ref else 1, new_page, badge, eff_ts, eff_ts))
            return
        e_ref, f_dim, m_ring, stp, pgs, flg_s = row
        n_pgs, n_stp, f_list = int(pgs) + int(new_page), int(stp) + (0 if is_ref else 1), [x for x in (flg_s or "").split(",") if x]
        if n_pgs >= 2 and "deep" not in f_list:
            f_list.append("deep")
        if badge and badge not in f_list:
            f_list.append(badge)
        conn.execute("UPDATE daily_quests SET entry_ref = ?, first_dim = ?, last_dim = ?, max_ring = ?, steps = ?, pages = ?, flags = ?, first_ts = MIN(first_ts, ?), last_ts = MAX(last_ts, ?) WHERE day = ? AND actor_tag = ?", (e_ref or ref_ap, f_dim or dim, dim or f_dim, max(int(m_ring), ring, 2 if n_pgs >= 2 else 1), n_stp, n_pgs, ",".join(f_list), eff_ts, eff_ts, d_str, atag))

    def record_external_pulse(self, surface: str, event: str, dim: str = "", ts: int | None = None, actor_tag: str = "", bump_metric: bool = True, day: str | None = None, commit: bool = True) -> int:
        """Record a timestamped pulse event, prune >7d rows, update daily_quests, & optionally bump daily_metrics."""
        eff_ts, dim_s = int(ts if ts is not None else time.time()), str(dim or "")[:120]
        d_str, atag, conn = day or datetime.date.fromtimestamp(eff_ts).isoformat(), str(actor_tag or "").strip()[:24], self.get_conn()
        if surface == "yt" and atag.startswith(":"):
            atag = f"yt{atag}"
        if getattr(self, "_pulse_prune_date", None) != d_str:
            conn.execute("DELETE FROM pulse_events WHERE ts < ?", (eff_ts - 7 * 86400,))
            self._pulse_prune_date = d_str
        new_pg = 0
        if atag:
            if event == "visit:human" and dim_s:
                new_pg = 0 if conn.execute("SELECT 1 FROM pulse_events WHERE actor_tag = ? AND ts BETWEEN ? AND ? AND event = 'visit:human' AND dim = ? LIMIT 1", (atag, eff_ts - 86400, eff_ts, dim_s)).fetchone() else 1
            prev = conn.execute("SELECT event, dim FROM pulse_events WHERE actor_tag = ? AND ts BETWEEN ? AND ? ORDER BY ts DESC, id DESC LIMIT 1", (atag, eff_ts - 86400, eff_ts)).fetchone()
            if prev and prev[0] != event and not (prev[0].startswith("ref:") and event == "visit:human"):
                self.record_daily_transition(prev[0], event, 1, d_str, commit=False)
            elif prev and event == "visit:human" and new_pg:
                self.record_daily_transition("visit:human", "quest:deep_read", 1, d_str, commit=False)
            q_pgs = int((conn.execute("SELECT pages FROM daily_quests WHERE day = ? AND actor_tag = ?", (d_str, atag)).fetchone() or [0])[0] or 0)
            if q_pgs < 12:
                pv = conn.execute("SELECT dim FROM pulse_events WHERE actor_tag = ? AND ts BETWEEN ? AND ? AND event = 'visit:human' ORDER BY ts DESC, id DESC LIMIT 1", (atag, eff_ts - 86400, eff_ts)).fetchone()
                p_slug, c_slug = (self._extract_post_slug(pv[0]) if pv else ""), (self._extract_post_slug(dim_s) if (event == "visit:human" and new_pg) else "")
                if p_slug and c_slug and p_slug != c_slug:
                    self.record_daily_transition(f"post:{p_slug}", f"post:{c_slug}", 1, d_str, commit=False)
                elif p_slug and (event in ("curl:airlock", "curl:exec") or event.startswith(("dl:", "social:", "tip:"))):
                    if not conn.execute("SELECT 1 FROM pulse_events WHERE actor_tag = ? AND ts BETWEEN ? AND ? AND event = ? LIMIT 1", (atag, eff_ts - 86400, eff_ts, event)).fetchone():
                        self.record_daily_transition(f"post:{p_slug}", event, 1, d_str, commit=False)
        cur = conn.execute("INSERT INTO pulse_events (ts, surface, event, dim, actor_tag) VALUES (?, ?, ?, ?, ?)", (eff_ts, str(surface), str(event), dim_s, atag))
        if atag:
            self._upsert_daily_quest(d_str, atag, str(event), dim_s, eff_ts, new_pg)
        if bump_metric:
            m_key, m_dim = ("yt_chat_cmd", event.split(":", 1)[1]) if event.startswith("yt_cmd:") else (event.replace(":", "_"), ("live" if surface == "yt" else (dim_s or "all")))
            m_amt = int(str(dim_s).lstrip("+-")) if event in ("yt_arrive", "yt_depart") and str(dim_s).lstrip("+-").isdigit() else 1
            p_ip = -(int(hashlib.blake2s(atag.encode("utf-8"), digest_size=4).hexdigest(), 16) or 1) if atag else None
            self.record_daily_metric(m_key, m_dim, m_amt, day=d_str, ip_id=p_ip, commit=False)
        if commit:
            conn.commit()
        return int(cur.lastrowid or 0)

    def _record_request_funnel_metrics(self, date_str, ip, ua, path, status, referrer, served_md, host, is_pirate, ip_id=None, ts=None, accept=None) -> None:
        """Update daily_metrics (N + P), pulse_events, and daily_transitions inside log_request."""
        ip_s = str(ip or "")
        if ip_s.startswith(("127.", "10.", "192.168.")):
            return
        eff_ip, atag = (ip_id if ip_id is not None else self._get_or_create_id("ips", ip_s)), self._ephemeral_actor_tag(ip_s, date_str)
        def _rm(m: str, d: str) -> None:
            self.record_daily_metric(m, d, 1, date_str, ip_id=eff_ip, commit=False)
        def _pulse(surf: str, ev: str, dm: str) -> None:
            self.record_external_pulse(surf, ev, dm, ts=ts, actor_tag=atag, bump_metric=False, day=date_str, commit=False)
        dom = (host or "mikelev.in").strip().lower().rstrip(".").removeprefix("www.") or "mikelev.in"
        raw_p, st, ua_s = str(path or "/"), int(status or 0), str(ua or "")
        clean_p, ua_low = raw_p.split("?", 1)[0], ua_s.lower()
        door_p = clean_p.rstrip("/") or "/"
        if is_pirate or _PIRATE_TARGET_RE.search(clean_p):
            _rm("ids_pirate", "418" if st == 418 else f"{max(0, st) // 100}xx")
            return
        if 200 <= st < 400 and (door_p in ("/discord", "/live") or clean_p.startswith("/go/")):
            if not self.is_likely_human_ua(ua_s):
                return
            slug = door_p.lstrip("/") if door_p in ("/discord", "/live") else (clean_p[4:].strip("/") or "root")[:40]
            norm_ref = normalize_external_referrer(referrer, raw_p)
            ap = extract_registered_domain(norm_ref[1]) if norm_ref is not None else ""
            if ap:
                _pulse("social" if ap in SOCIAL_PLATFORMS else "ref", f"ref:{ap}", f"{dom}{door_p}"[:110])
            if ap in SOCIAL_PLATFORMS:
                _rm("yt_referral_human" if ap == "youtube.com" else "social_in", dom if ap == "youtube.com" else ap)
                self.record_daily_transition(f"ref:{ap}", f"social:{slug}", 1, date_str, commit=False)
            else:
                self.record_daily_transition(f"visit:{dom}", f"social:{slug}", 1, date_str, commit=False)
            _rm("social_out", slug)
            if "paid=1" in raw_p:
                _rm("paid_click", f"{ap or 'direct'}:{slug}"[:40])
            _pulse("web", f"social:{slug}", dom)
            return
        if 200 <= st < 400 and (door_p == "/tip" or clean_p.startswith("/tip/")):
            sku = self._verified_tip_sku(date_str, ip_s, ua_s, raw_p, clean_p, referrer, accept, atag, ip_id=eff_ip)
            if not sku:
                return
            norm_ref = normalize_external_referrer(referrer, raw_p)
            ap = extract_registered_domain(norm_ref[1]) if norm_ref is not None else ""
            if ap:
                _pulse("social" if ap in SOCIAL_PLATFORMS else "ref", f"ref:{ap}", f"{dom}{door_p}"[:110])
            self.record_daily_transition(f"ref:{ap}" if ap in SOCIAL_PLATFORMS else f"visit:{dom}", f"tip:{sku}", 1, date_str, commit=False)
            _rm("tip_click", sku)
            _pulse("web", f"tip:{sku}", dom)
            return
        if not (200 <= st < 300):
            return
        dom, is_scanner = dom.split(":", 1)[0], any(b in ua_low for b in ("qlyzebot", "oszironman", "google-safety", "censys", "zgrab", "nuclei", "masscan", "bot", "spider", "crawler"))
        if clean_p in ("/brain.zip", "/book.zip"):
            arch = clean_p.lstrip("/")
            _rm("archive_dl", arch)
            if self.is_likely_human_ua(ua_s):
                self.record_daily_transition(f"visit:{dom}", f"dl:{arch}", 1, date_str, commit=False)
            if not is_scanner:
                _pulse("cli" if self._CLI_PIPE_UA_RE.search(ua_s) else "web", f"dl:{arch}", dom)
            return
        m_inst = _INSTALLER_UA_RE.match(ua_s)
        if not is_scanner and dom in INTERNAL_DOMAINS and (m_inst or (clean_p == "/key.rot" and self._CLI_PIPE_UA_RE.search(ua_s))):
            i_dom = DOOR_STAMP_TO_DOMAIN.get((m_inst.group(1) or "").lower(), dom) if m_inst else dom
            _rm("curl_exec", i_dom)
            self.record_daily_transition(f"airlock:{i_dom}", f"exec:{i_dom}", 1, date_str, commit=False)
            _pulse("cli", "curl:exec", i_dom)
            return
        if not is_scanner and dom in INTERNAL_DOMAINS and str(served_md) != "1" and not m_inst and self._CLI_PIPE_UA_RE.search(ua_s) and clean_p in ("/", "/install.sh"):
            _rm("curl_airlock", dom)
            self.record_daily_transition(f"door:{dom}", f"airlock:{dom}", 1, date_str, commit=False)
            _pulse("cli", "curl:airlock", dom)
            return
        if _STATIC_SUBRESOURCE_RE.search(raw_p):
            return
        is_md_req = self._is_markdown_fetch(raw_p, served_md)
        if str(served_md) == "1":
            _rm("md_negotiated", dom)
            if not is_scanner and not self.is_likely_human_ua(ua_s):
                _pulse("rag" if "user" in ua_low else ("cli" if self._CLI_PIPE_UA_RE.search(ua_s) else "web"), "md:rfc9110", f"{dom}{clean_p}"[:110])
        if self.is_likely_human_ua(ua_s):
            if is_md_req:
                _rm("stealth_md", dom)
                return
            _rm("human_visit", dom)
            norm_ref = normalize_external_referrer(referrer, raw_p)
            ap = extract_registered_domain(norm_ref[1]) if norm_ref is not None else ""
            is_page = not _NON_PAGE_PULSE_RE.search(raw_p)
            if ap and is_page:
                _pulse("social" if ap in SOCIAL_PLATFORMS else "ref", f"ref:{ap}", f"{dom}{clean_p}"[:110])
            if is_page:
                _pulse("web", "visit:human", f"{dom}{clean_p}"[:110])
            if "paid=1" in raw_p:
                _rm("paid_click", f"{ap or 'direct'}:page"[:40])
            if ap in SOCIAL_PLATFORMS:
                _rm("yt_referral_human" if ap == "youtube.com" else "social_in", dom if ap == "youtube.com" else ap)
                self.record_daily_transition(f"ref:{ap}", f"visit:{dom}", 1, date_str, commit=False)

    def rollup_daily_metrics(self, force: bool = False) -> int:
        """Idempotently backfill daily_metrics from existing normalized Honeybot tables when empty."""
        try:
            conn = self.get_conn()
            cur = conn.cursor()
            if not force and (cur.execute("SELECT COUNT(*) FROM daily_metrics").fetchone() or [0])[0] > 0:
                return 0
            queries = (
                "INSERT OR REPLACE INTO daily_metrics (metric, dim, day, count, unique_ips) SELECT 'ids_pirate', CASE WHEN status = 418 THEN '418' ELSE CAST(status / 100 AS TEXT) || 'xx' END, date, SUM(count), COUNT(DISTINCT ip_id) FROM pirate_logs GROUP BY 1, 2, 3",
                "INSERT OR REPLACE INTO daily_metrics (metric, dim, day, count, unique_ips) SELECT 'md_negotiated', 'mikelev.in', t.date, SUM(t.count), COUNT(DISTINCT t.ip_id) FROM telemetry t JOIN ips i ON t.ip_id = i.id WHERE t.served_md = 1 AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%' GROUP BY t.date",
                f"INSERT OR REPLACE INTO daily_metrics (metric, dim, day, count, unique_ips) SELECT 'md_negotiated', d.value, ddl.date, SUM(ddl.count), COUNT(DISTINCT ddl.ua_id) FROM domain_daily_logs ddl JOIN domains d ON ddl.domain_id = d.id JOIN paths p ON ddl.path_id = p.id WHERE ddl.status BETWEEN 200 AND 299 AND d.value != 'mikelev.in' AND d.value IN ({','.join(repr(s) for s in sorted(INTERNAL_DOMAINS))}) AND (lower(p.value) LIKE '%.md%' OR lower(p.value) LIKE '%src=content_neg%' OR lower(p.value) LIKE '%src=llms.txt%' OR lower(p.value) LIKE '%src=link+rel%') GROUP BY d.value, ddl.date",
                "INSERT OR REPLACE INTO daily_metrics (metric, dim, day, count, unique_ips) SELECT CASE WHEN p.value IN ('/brain.zip', '/book.zip') THEN 'archive_dl' ELSE 'social_out' END, CASE WHEN p.value IN ('/brain.zip', '/book.zip') THEN ltrim(p.value, '/') WHEN p.value IN ('/discord', '/discord/') OR p.value LIKE '/discord?%' THEN 'discord' WHEN p.value IN ('/live', '/live/') OR p.value LIKE '/live?%' THEN 'live' ELSE substr(p.value, 5) END, l.date, SUM(l.count), COUNT(DISTINCT l.ip_id) FROM daily_logs l JOIN paths p ON l.path_id = p.id JOIN ips i ON l.ip_id = i.id WHERE ((p.value IN ('/brain.zip', '/book.zip') AND l.status BETWEEN 200 AND 299) OR ((p.value IN ('/discord', '/discord/', '/live', '/live/') OR p.value LIKE '/discord?%' OR p.value LIKE '/live?%' OR p.value LIKE '/go/%') AND l.status BETWEEN 200 AND 399)) AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%' GROUP BY 1, 2, 3",
                f"INSERT OR REPLACE INTO daily_metrics (metric, dim, day, count, unique_ips) SELECT 'curl_airlock', d.value, ddl.date, SUM(ddl.count), COUNT(DISTINCT ddl.ua_id) FROM domain_daily_logs ddl JOIN domains d ON ddl.domain_id = d.id JOIN paths p ON ddl.path_id = p.id JOIN user_agents ua ON ddl.ua_id = ua.id WHERE ddl.status BETWEEN 200 AND 299 AND d.value IN ({','.join(repr(s) for s in sorted(INTERNAL_DOMAINS))}) AND p.value IN ('/', '/install.sh') AND (ua.value LIKE 'curl/%' OR ua.value LIKE 'Wget/%') GROUP BY d.value, ddl.date",
                f"INSERT OR REPLACE INTO daily_metrics (metric, dim, day, count, unique_ips) SELECT 'curl_exec', d.value, ddl.date, SUM(ddl.count), COUNT(DISTINCT ddl.ua_id) FROM domain_daily_logs ddl JOIN domains d ON ddl.domain_id = d.id JOIN paths p ON ddl.path_id = p.id JOIN user_agents ua ON ddl.ua_id = ua.id WHERE ddl.status BETWEEN 200 AND 299 AND d.value IN ({','.join(repr(s) for s in sorted(INTERNAL_DOMAINS))}) AND (ua.value LIKE 'sunpug-installer/%' OR (p.value = '/key.rot' AND (ua.value LIKE 'curl/%' OR ua.value LIKE 'Wget/%'))) GROUP BY d.value, ddl.date",
                f"INSERT OR REPLACE INTO daily_metrics (metric, dim, day, count, unique_ips) SELECT CASE WHEN rdl.ref_apex = 'youtube.com' THEN 'yt_referral_human' ELSE 'social_in' END, CASE WHEN rdl.ref_apex = 'youtube.com' THEN d.value ELSE rdl.ref_apex END, rdl.date, SUM(rdl.human_count), SUM(MIN(rdl.human_count, rdl.unique_ips)) FROM referrer_daily_logs rdl JOIN domains d ON rdl.domain_id = d.id WHERE rdl.human_count > 0 AND rdl.ref_apex IN ({','.join(repr(s) for s in sorted(SOCIAL_PLATFORMS))}) GROUP BY 1, 2, 3",
            )
            for q in queries:
                cur.execute(q)
            conn.commit()
            return int((cur.execute("SELECT COUNT(*) FROM daily_metrics").fetchone() or [0])[0])
        except Exception:
            return 0

    def get_daily_series(self, metric: str, dim: str = "all", days: int = 14, end_date: str | None = None, unique_ips: bool = False) -> list[tuple[str, int]]:
        """Return a zero-filled contiguous [(YYYY-MM-DD, value), ...] daily series for N hits or P unique_ips."""
        end_d = datetime.date.fromisoformat(end_date) if end_date else datetime.date.today()
        n_days = max(1, int(days))
        start_d = end_d - datetime.timedelta(days=n_days - 1)
        span = [(start_d + datetime.timedelta(days=i)).isoformat() for i in range(n_days)]
        col = "unique_ips" if unique_ips else "count"
        rows = self.get_conn().execute(f"SELECT day, COALESCE(SUM({col}), 0) FROM daily_metrics WHERE metric = ? AND (? = '*' OR dim = ?) AND day BETWEEN ? AND ? GROUP BY day", (str(metric), str(dim), str(dim), span[0], span[-1])).fetchall()
        by_day = {str(d): int(c or 0) for d, c in rows}
        return [(d, by_day.get(d, 0)) for d in span]

    def get_curl_airlock_split(self, door: str = "sunpug.io", days: int = 14, end_date: str | None = None) -> dict:
        """Separate Stage-1 curl|less inspection from Stage-2 curl|bash execution for a Sun Pug door (or '*')."""
        s1, s2 = self.get_daily_series("curl_airlock", dim=door, days=days, end_date=end_date), self.get_daily_series("curl_exec", dim=door, days=days, end_date=end_date)
        p1, p2 = self.get_daily_series("curl_airlock", dim=door, days=days, end_date=end_date, unique_ips=True), self.get_daily_series("curl_exec", dim=door, days=days, end_date=end_date, unique_ips=True)
        return {"door": door, "airlock": s1, "exec": s2, "inspect_only": [(d, max(0, a - e)) for (d, a), (_, e) in zip(s1, s2)], "airlock_ips": p1, "exec_ips": p2}

    def get_hot_bundles(self, window_sec: int = 120, days: int = 7, limit: int = 15) -> list[dict]:
        """Detect cross-surface (YouTube <-> Honeybot) and multi-step actor bundles scored by Shannon surprisal."""
        win, horizon = max(5, int(window_sec)), max(1, int(days)) * 86400
        rows = self.get_conn().execute("SELECT id, ts, surface, event, dim, actor_tag FROM pulse_events WHERE ts >= COALESCE((SELECT MAX(ts) FROM pulse_events), 0) - ? ORDER BY ts ASC, id ASC", (horizon,)).fetchall()
        ev_cnt = Counter(r[3] for r in rows)
        def _ring(ev: str) -> int:
            return 3 if (ev == "curl:exec" or ev.startswith(("social:", "tip:"))) else (2 if (ev in ("curl:airlock", "md:rfc9110") or ev.startswith(("dl:", "yt_cmd:"))) else 1)
        def _pack(kind: str, grp: list, tag: str, bonus: float, scored_evs) -> dict:
            t0 = grp[0][1]
            rings = sorted({_ring(r[3]) for r in grp})
            v_dims = list(dict.fromkeys(r[4] for r in grp if r[3] == "visit:human" and r[4]))
            quests = max(0, len(v_dims) - 1) + sum(1 for r in grp if r[3].startswith("yt_cmd:"))
            bits = sum(-math.log2(min(0.5, max(1e-6, ((ev_cnt.get(e, 0) + 0.5) * win) / max(win * 2, horizon)))) for e in scored_evs) + bonus + 0.8 * quests
            return {"kind": kind, "ts": t0, "iso": datetime.datetime.fromtimestamp(t0).strftime("%Y-%m-%d %H:%M:%S"), "span_s": grp[-1][1] - t0, "bits": round(bits, 1), "actor_tag": tag, "rings": rings, "quests": quests, "steps": [{"dt": r[1] - t0, "surface": r[2], "event": r[3], "dim": r[4]} for r in grp]}
        bundles, used, n_r, i = [], set(), len(rows), 0
        while i < n_r:
            if rows[i][2] == "yt":
                t0 = rows[i][1]
                grp = [r for r in rows[max(0, i - 8):i] if r[1] >= t0 - 10 and r[2] != "yt" and r[0] not in used] + [rows[i]]
                k = i + 1
                while k < n_r and rows[k][1] <= t0 + win:
                    grp.append(rows[k])
                    k += 1
                if any(r[2] != "yt" for r in grp):
                    used.update(r[0] for r in grp)
                    tags = [r[5] for r in grp if r[5] and not r[5].startswith("yt:")]
                    bundles.append(_pack("cross_surface", grp, tags[0] if tags else "", 2.0 if len(tags) > len(set(tags)) else 0.0, {r[3] for r in grp if r[2] != "yt"}))
                    i = k
                    continue
            i += 1
        for tg in dict.fromkeys(r[5] for r in rows if r[5] and r[0] not in used):
            seg: list = []
            for r in [x for x in rows if x[5] == tg and x[0] not in used] + [None]:
                if r is not None and (not seg or (r[1] - seg[-1][1]) <= 600):
                    seg.append(r)
                else:
                    act_seg = [x for x in seg if not x[3].startswith("ref:")]
                    evs = list(dict.fromkeys(x[3] for x in act_seg))
                    pairs = list(dict.fromkeys((x[3], x[4]) for x in act_seg))
                    if len(evs) >= 2:
                        bundles.append(_pack("actor_chain", seg, tg, 2.0, evs[1:]))
                    elif len(pairs) >= 2:
                        bundles.append(_pack("side_quest", seg, tg, 1.5, [act_seg[-1][3]]))
                    seg = [r] if r is not None else []
        return sorted(bundles, key=lambda b: (b["bits"], b["ts"]), reverse=True)[: max(1, int(limit))]

    @staticmethod
    def _is_markdown_fetch(raw_path: str | None, served_md=None) -> bool:
        p_str = str(raw_path or "")
        return str(served_md) == "1" or p_str.split("?", 1)[0].lower().endswith((".md", ".markdown")) or bool(_MD_SRC_DYE_RE.search(p_str))

    @staticmethod
    def _extract_post_slug(dim_str: str | None) -> str:
        clean = str(dim_str or "").split("?", 1)[0].split("#", 1)[0].strip()
        if not clean or clean.lower().endswith((".md", ".markdown")):
            return ""
        m = _POST_DIM_SLUG_RE.search(clean)
        return m.group(1).lower() if m else ""

    def _verified_tip_sku(self, date_str: str, ip_s: str, ua_s: str, raw_p: str, clean_p: str, referrer, accept, atag: str, ip_id: int | None = None) -> str:
        if not self.is_likely_human_ua(ua_s) or "text/markdown" in str(accept or "").lower() or self._is_markdown_fetch(raw_p, "0"):
            return ""
        conn = self.get_conn()
        if ip_id is not None and conn.execute("SELECT 1 FROM daily_metric_ip_gate WHERE day = ? AND metric = 'stealth_md' AND ip_id = ? LIMIT 1", (date_str, int(ip_id))).fetchone():
            return ""
        q_row = conn.execute("SELECT entry_ref, pages, flags FROM daily_quests WHERE day = ? AND actor_tag = ?", (date_str, atag)).fetchone() if atag else None
        q_pgs, q_flags = (int(q_row[1] or 0) if q_row else 0), (str(q_row[2] or "") if q_row else "")
        if q_pgs > 12 or "md" in q_flags.split(","):
            return ""
        door_p = clean_p.rstrip("/") or "/"
        sku = "coin" if door_p == "/tip" else (clean_p[5:].strip("/").split("/", 1)[0] or "coin").lower()[:40]
        m_ref = re.search(r"(?:^|[?&])ref=([A-Za-z0-9_+-]+)", raw_p or "")
        ref_v = m_ref.group(1).lower() if m_ref else ""
        art_tok = sku if sku.isdigit() else (ref_v if ref_v.isdigit() else "")
        if getattr(self, "_tip_subnet_day", None) != date_str:
            self._tip_subnet_day, self._tip_subnet_skus = date_str, {}
        if art_tok:
            net_k = ".".join(ip_s.split(".")[:2]) if ip_s.count(".") == 3 else ip_s[:19]
            seen_s = self._tip_subnet_skus.setdefault(net_k, set())
            seen_s.add(art_tok)
            if len(seen_s) >= 2:
                return ""
        ref_s = str(referrer or "").replace(r"\x22", "").strip().strip('"').strip()
        has_http_ref = ref_s.lower().startswith(("http://", "https://")) or normalize_external_referrer(referrer, raw_p) is not None
        has_named_q = bool(_TIP_PROV_QUERY_RE.search(raw_p) or (ref_v and not ref_v.isdigit()))
        has_prov = has_http_ref or has_named_q or (1 <= q_pgs <= 12)
        if not has_prov and art_tok and Path("/tmp/honeybot_stage.json").is_file():
            try:
                st_id = str((json.loads(Path("/tmp/honeybot_stage.json").read_text("utf-8")) or {}).get("article_id") or "")
                has_prov = st_id.lstrip("#").split()[0] == art_tok
            except Exception:
                pass
        return sku if has_prov else ""

    def migrate_wire_demand_v1(self) -> None:
        """One-time idempotent backfill of stealth_md metrics/radar & <=12-page human post->post Markov hops."""
        try:
            if self.get_counter("wire_demand_v1") >= 1:
                return
            conn, cur = self.get_conn(), self.get_conn().cursor()
            cur.execute("DELETE FROM pulse_events WHERE event = 'visit:human' AND (lower(dim) LIKE '%.md' OR lower(dim) LIKE '%.markdown')")
            hum_uas = {int(uid) for uid, uval in cur.execute("SELECT id, value FROM user_agents").fetchall() if self.is_likely_human_ua(uval)}
            if hum_uas:
                dom_id, st_day_n, st_day_ips, st_agg = self._get_or_create_id("domains", "mikelev.in"), Counter(), {}, {}
                q_md = (
                    "SELECT l.date, l.ua_id, l.ip_id, p.value, l.count FROM daily_logs l JOIN paths p ON l.path_id = p.id JOIN ips i ON l.ip_id = i.id "
                    "WHERE l.status BETWEEN 200 AND 299 AND (lower(p.value) LIKE '%.md%' OR lower(p.value) LIKE '%src=llms.txt%' OR lower(p.value) LIKE '%src=link+rel%') "
                    "AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%' "
                    "UNION ALL "
                    "SELECT t.date, t.ua_id, t.ip_id, p.value, t.count FROM telemetry t JOIN paths p ON t.path_id = p.id JOIN ips i ON t.ip_id = i.id "
                    "WHERE t.served_md = 1 AND lower(p.value) NOT LIKE '%.md%' AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%'"
                )
                for d_s, uid, ip_i, p_v, cnt in cur.execute(q_md).fetchall():
                    if int(uid) not in hum_uas or _STATIC_SUBRESOURCE_RE.search(p_v or "") or _PIRATE_TARGET_RE.search(p_v or ""):
                        continue
                    c_i = int(cnt or 0)
                    st_day_n[d_s] += c_i
                    st_day_ips.setdefault(d_s, set()).add(int(ip_i))
                    cp = self._canonical_radar_path(p_v or "/")
                    if cp not in ("/robots.txt", "/favicon.ico"):
                        rec = st_agg.setdefault(cp, [d_s, d_s, 0, set()])
                        rec[0], rec[1], rec[2] = min(rec[0], d_s), max(rec[1], d_s), rec[2] + c_i
                        rec[3].add(d_s)
                for d_s, tot_n in st_day_n.items():
                    cur.execute("INSERT INTO daily_metrics (metric, dim, day, count, unique_ips) VALUES ('stealth_md', 'mikelev.in', ?, ?, ?) ON CONFLICT(metric, dim, day) DO UPDATE SET count = MAX(daily_metrics.count, excluded.count), unique_ips = MAX(daily_metrics.unique_ips, excluded.unique_ips)", (d_s, int(tot_n), len(st_day_ips.get(d_s, ()))))
                for cp, (f_s, l_s, tot, dset) in st_agg.items():
                    pid = self._get_or_create_id("paths", cp)
                    cur.execute("INSERT OR REPLACE INTO agent_radar (agent_key, domain_id, path_id, first_seen, last_seen, total_count, md_count, active_days, is_rag) VALUES ('stealth-browser-md', ?, ?, ?, ?, ?, ?, ?, 0)", (dom_id, pid, f_s, l_s, tot, tot, len(dset)))
            by_act: dict[tuple[str, str], list[tuple[str, str]]] = {}
            for ts_v, ev_v, dm_v, tg_v in cur.execute("SELECT ts, event, dim, actor_tag FROM pulse_events WHERE actor_tag != '' ORDER BY ts ASC, id ASC").fetchall():
                by_act.setdefault((datetime.date.fromtimestamp(int(ts_v)).isoformat(), tg_v), []).append((str(ev_v), str(dm_v or "")))
            edges: Counter = Counter()
            for (dy_s, _), evs in by_act.items():
                v_pages = {dm for ev, dm in evs if ev == "visit:human" and dm}
                if not (1 <= len(v_pages) <= 12):
                    continue
                seen_d, seen_c, last_sl = set(), set(), ""
                for ev, dm in evs:
                    if ev == "visit:human" and dm and dm not in seen_d:
                        seen_d.add(dm)
                        sl = self._extract_post_slug(dm)
                        if last_sl and sl and sl != last_sl:
                            edges[(dy_s, f"post:{last_sl}", f"post:{sl}")] += 1
                        if sl:
                            last_sl = sl
                    elif last_sl and ev not in seen_c and (ev in ("curl:airlock", "curl:exec") or ev.startswith(("dl:", "social:", "tip:"))):
                        seen_c.add(ev)
                        edges[(dy_s, f"post:{last_sl}", ev)] += 1
            for (dy_s, f_st, t_st), c_n in edges.items():
                cur.execute("INSERT INTO daily_transitions (day, from_state, to_state, count) VALUES (?, ?, ?, ?) ON CONFLICT(day, from_state, to_state) DO UPDATE SET count = daily_transitions.count + excluded.count", (dy_s, f_st, t_st, int(c_n)))
            conn.commit()
            self.increment_counter("wire_demand_v1", 1)
        except Exception:
            pass

    def migrate_wire_demand_v2(self) -> None:
        """One-time purge of unreferred pre-clamp /tip/optics prefetch rows written before wire_demand_v2."""
        try:
            if self.get_counter("wire_demand_v2") >= 1:
                return
            conn = self.get_conn()
            conn.execute("DELETE FROM daily_metrics WHERE metric = 'tip_click'")
            conn.execute("DELETE FROM pulse_events WHERE event LIKE 'tip:%'")
            conn.execute("DELETE FROM daily_transitions WHERE to_state LIKE 'tip:%'")
            conn.commit()
            self.increment_counter("wire_demand_v2", 1)
        except Exception:
            pass

    def migrate_wire_demand_v3(self) -> None:
        """One-time idempotent backfill of non-mikelev.in INTERNAL_DOMAINS Markdown metrics & agent_radar rows."""
        try:
            if self.get_counter("wire_demand_v3") >= 1:
                return
            conn, cur = self.get_conn(), self.get_conn().cursor()
            ua_rows = {int(uid): str(uval or "") for uid, uval in cur.execute("SELECT id, value FROM user_agents").fetchall()}
            md_day: dict[tuple[str, str, str], list] = {}
            ar_agg: dict[tuple[str, str, str], list] = {}
            q_ddl = "SELECT ddl.date, d.value, ddl.ua_id, p.value, SUM(ddl.count) FROM domain_daily_logs ddl JOIN domains d ON ddl.domain_id = d.id JOIN paths p ON ddl.path_id = p.id WHERE ddl.status BETWEEN 200 AND 299 AND lower(d.value) != 'mikelev.in' GROUP BY ddl.date, d.value, ddl.ua_id, p.value"
            for d_s, dm_v, uid, p_v, cnt in cur.execute(q_ddl).fetchall():
                dm_c = (dm_v or "").strip().lower().rstrip(".").removeprefix("www.")
                if dm_c not in INTERNAL_DOMAINS or dm_c == "mikelev.in" or not self._is_markdown_fetch(p_v) or _STATIC_SUBRESOURCE_RE.search(p_v or "") or _PIRATE_TARGET_RE.search(p_v or ""):
                    continue
                u_s, c_i = ua_rows.get(int(uid), ""), int(cnt or 0)
                if c_i <= 0:
                    continue
                is_hum = self.is_likely_human_ua(u_s)
                slot = md_day.setdefault(("stealth_md" if is_hum else "md_negotiated", dm_c, str(d_s)), [0, set()])
                slot[0] += c_i
                slot[1].add(int(uid))
                cp = self._canonical_radar_path(p_v or "/")
                ag_info = ("stealth-browser-md", 0) if is_hum else self._classify_radar_agent(u_s)
                if ag_info is not None and cp not in ("/robots.txt", "/favicon.ico"):
                    rec = ar_agg.setdefault((ag_info[0], dm_c, cp), [str(d_s), str(d_s), 0, set(), int(ag_info[1])])
                    rec[0], rec[1], rec[2], rec[4] = min(rec[0], str(d_s)), max(rec[1], str(d_s)), rec[2] + c_i, max(rec[4], int(ag_info[1]))
                    rec[3].add(str(d_s))
            for (m_name, dm_c, d_s), (tot_n, u_set) in md_day.items():
                cur.execute("INSERT INTO daily_metrics (metric, dim, day, count, unique_ips) VALUES (?, ?, ?, ?, ?) ON CONFLICT(metric, dim, day) DO UPDATE SET count = MAX(daily_metrics.count, excluded.count), unique_ips = MAX(daily_metrics.unique_ips, excluded.unique_ips)", (m_name, dm_c, d_s, int(tot_n), len(u_set)))
            for (ag_k, dm_c, cp), (f_s, l_s, tot_n, d_set, is_r) in ar_agg.items():
                dom_i, pid_i = self._get_or_create_id("domains", dm_c), self._get_or_create_id("paths", cp)
                cur.execute("INSERT INTO agent_radar (agent_key, domain_id, path_id, first_seen, last_seen, total_count, md_count, active_days, is_rag) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(agent_key, domain_id, path_id) DO UPDATE SET first_seen = MIN(agent_radar.first_seen, excluded.first_seen), last_seen = MAX(agent_radar.last_seen, excluded.last_seen), total_count = MAX(agent_radar.total_count, excluded.total_count), md_count = MAX(agent_radar.md_count, excluded.md_count), active_days = MAX(agent_radar.active_days, excluded.active_days), is_rag = MAX(agent_radar.is_rag, excluded.is_rag)", (ag_k, dom_i, pid_i, f_s, l_s, int(tot_n), int(tot_n), len(d_set), int(is_r)))
            conn.commit()
            self.increment_counter("wire_demand_v3", 1)
        except Exception:
            pass

    @staticmethod
    def _canonical_host(host: str | None) -> str:
        """Normalize Nginx $host by stripping port, trailing dot, and leading www."""
        return (host or "").strip().lower().split(":", 1)[0].rstrip(".").removeprefix("www.")

    def migrate_www_internal_doors_v1(self) -> None:
        """One-time idempotent fold of www.<internal_door> rows into their canonical apex across sidecars."""
        try:
            if self.get_counter("www_doors_v1") >= 1:
                return
            conn, cur = self.get_conn(), self.get_conn().cursor()
            aliases = [(int(did), canon) for did, val in cur.execute("SELECT id, value FROM domains").fetchall() for canon in (self._canonical_host(val),) if canon in INTERNAL_DOMAINS and str(val) != canon]
            for src_id, canon in aliases:
                dst_id = self._get_or_create_id("domains", canon)
                if not dst_id or int(dst_id) == src_id:
                    continue
                cur.execute("INSERT INTO domain_daily_logs (date, domain_id, path_id, ua_id, status, count, last_updated) SELECT date, ?, path_id, ua_id, status, count, last_updated FROM domain_daily_logs WHERE domain_id = ? ON CONFLICT(date, domain_id, path_id, ua_id, status) DO UPDATE SET count = domain_daily_logs.count + excluded.count", (dst_id, src_id))
                cur.execute("DELETE FROM domain_daily_logs WHERE domain_id = ?", (src_id,))
                cur.execute("INSERT INTO pirate_logs (date, ip_id, ua_id, path_id, domain_id, status, count, last_updated) SELECT date, ip_id, ua_id, path_id, ?, status, count, last_updated FROM pirate_logs WHERE domain_id = ? ON CONFLICT(date, ip_id, ua_id, path_id, domain_id, status) DO UPDATE SET count = pirate_logs.count + excluded.count", (dst_id, src_id))
                cur.execute("DELETE FROM pirate_logs WHERE domain_id = ?", (src_id,))
                cur.execute("INSERT INTO referrer_radar (ref_apex, domain_id, path_id, first_referrer, last_referrer, first_seen, last_seen, total_count, human_count, bot_count) SELECT ref_apex, ?, path_id, first_referrer, last_referrer, first_seen, last_seen, total_count, human_count, bot_count FROM referrer_radar WHERE domain_id = ? ON CONFLICT(ref_apex, domain_id, path_id) DO UPDATE SET first_seen = MIN(referrer_radar.first_seen, excluded.first_seen), last_seen = MAX(referrer_radar.last_seen, excluded.last_seen), total_count = referrer_radar.total_count + excluded.total_count, human_count = referrer_radar.human_count + excluded.human_count, bot_count = referrer_radar.bot_count + excluded.bot_count", (dst_id, src_id))
                cur.execute("DELETE FROM referrer_radar WHERE domain_id = ?", (src_id,))
                cur.execute("INSERT INTO referrer_daily_logs (date, ref_apex, domain_id, path_id, sample_referrer, count, human_count, bot_count, unique_ips, last_updated) SELECT date, ref_apex, ?, path_id, sample_referrer, count, human_count, bot_count, unique_ips, last_updated FROM referrer_daily_logs WHERE domain_id = ? ON CONFLICT(date, ref_apex, domain_id, path_id) DO UPDATE SET count = referrer_daily_logs.count + excluded.count, human_count = referrer_daily_logs.human_count + excluded.human_count, bot_count = referrer_daily_logs.bot_count + excluded.bot_count, unique_ips = referrer_daily_logs.unique_ips + excluded.unique_ips", (dst_id, src_id))
                cur.execute("DELETE FROM referrer_daily_logs WHERE domain_id = ?", (src_id,))
                cur.execute("INSERT OR IGNORE INTO referrer_daily_ip_gate (date, ref_apex, domain_id, path_id, ip_id) SELECT date, ref_apex, ?, path_id, ip_id FROM referrer_daily_ip_gate WHERE domain_id = ?", (dst_id, src_id))
                cur.execute("DELETE FROM referrer_daily_ip_gate WHERE domain_id = ?", (src_id,))
                cur.execute("INSERT INTO agent_radar (agent_key, domain_id, path_id, first_seen, last_seen, total_count, md_count, active_days, is_rag) SELECT agent_key, ?, path_id, first_seen, last_seen, total_count, md_count, active_days, is_rag FROM agent_radar WHERE domain_id = ? ON CONFLICT(agent_key, domain_id, path_id) DO UPDATE SET first_seen = MIN(agent_radar.first_seen, excluded.first_seen), last_seen = MAX(agent_radar.last_seen, excluded.last_seen), total_count = agent_radar.total_count + excluded.total_count, md_count = agent_radar.md_count + excluded.md_count, active_days = MAX(agent_radar.active_days, excluded.active_days), is_rag = MAX(agent_radar.is_rag, excluded.is_rag)", (dst_id, src_id))
                cur.execute("DELETE FROM agent_radar WHERE domain_id = ?", (src_id,))
                cur.execute("DELETE FROM domains WHERE id = ?", (src_id,))
            for m_v, dm_v, dy_v, c_v, u_v in cur.execute("SELECT metric, dim, day, count, unique_ips FROM daily_metrics WHERE lower(dim) LIKE 'www.%'").fetchall():
                cn = self._canonical_host(dm_v)
                if cn in INTERNAL_DOMAINS and cn != dm_v:
                    cur.execute("INSERT INTO daily_metrics (metric, dim, day, count, unique_ips) VALUES (?, ?, ?, ?, ?) ON CONFLICT(metric, dim, day) DO UPDATE SET count = daily_metrics.count + excluded.count, unique_ips = daily_metrics.unique_ips + excluded.unique_ips", (m_v, cn, dy_v, int(c_v or 0), int(u_v or 0)))
                    cur.execute("DELETE FROM daily_metrics WHERE metric = ? AND dim = ? AND day = ?", (m_v, dm_v, dy_v))
            conn.commit()
            self.increment_counter("www_doors_v1", 1)
        except Exception:
            pass

    @contextlib.contextmanager
    def _ro_cursor(self):
        """Yield a thread-isolated read-only cursor on disk WAL DBs, or self.get_conn().cursor() for :memory:."""
        if str(self.db_path) != ":memory:" and Path(self.db_path).is_file():
            c = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=5.0)
            try:
                yield c.cursor()
            finally:
                c.close()
        else:
            yield self.get_conn().cursor()

    def upsert_subnet_intel_batch(self, rows) -> int:
        """Upsert 3-octet /24 (or IPv6 /48) intelligence rows and bump kv_store['subnet_intel_rev']."""
        src_map = {"bgp": 0, "canary": 1, "none": 2, 0: 0, 1: 1, 2: 2}
        now_i = int(time.time())
        batch = []
        for r in rows or ():
            p_raw = (r.get("prefix") or r.get("cidr") or r.get("ip") or "") if isinstance(r, dict) else r[0]
            pfx = ip_to_prefix3(p_raw)
            if not pfx:
                continue
            if isinstance(r, dict):
                cc = str(r.get("cc") or "").strip().upper()[:2]
                a_s = str(r.get("asn") or "").upper().removeprefix("AS").strip()
                asn_i = int(a_s) if a_s.isdigit() else 0
                lbl = str(r.get("label") or "").strip()[:16]
                ptr = str(r.get("ptr") or "").strip()[:28]
                if ptr == "no-ptr" or ";" in ptr or "timed out" in ptr.lower():
                    ptr = ""
                src_i = int(src_map.get(r.get("source", r.get("src", 0)), 0))
                clk_i = 1 if r.get("cloaked", True) else 0
                ts_i = int(r.get("checked_ts") or now_i)
            else:
                cc, asn_i, lbl, ptr, src_i, clk_i, ts_i = str(r[1] or "")[:2].upper(), int(r[2] or 0), str(r[3] or "")[:16], str(r[4] or "")[:28], int(r[5] or 0), int(bool(r[6])), int(r[7] or now_i)
            batch.append((pfx, cc, asn_i, lbl, ptr, src_i, clk_i, ts_i))
        if not batch:
            return 0
        conn = self.get_conn()
        conn.executemany(
            "INSERT INTO subnet_intel (prefix, cc, asn, label, ptr, src, cloaked, checked_ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(prefix) DO UPDATE SET "
            "cc = CASE WHEN excluded.cc != '' THEN excluded.cc ELSE subnet_intel.cc END, "
            "asn = CASE WHEN excluded.asn > 0 THEN excluded.asn ELSE subnet_intel.asn END, "
            "label = CASE WHEN subnet_intel.src = 1 AND excluded.src != 1 THEN subnet_intel.label ELSE excluded.label END, "
            "ptr = CASE WHEN excluded.ptr != '' THEN excluded.ptr ELSE subnet_intel.ptr END, "
            "src = CASE WHEN subnet_intel.src = 1 AND excluded.src != 1 THEN 1 ELSE excluded.src END, "
            "cloaked = CASE WHEN subnet_intel.src = 1 AND excluded.src != 1 THEN 1 ELSE excluded.cloaked END, "
            "checked_ts = excluded.checked_ts",
            batch,
        )
        conn.execute("INSERT INTO kv_store (key, value) VALUES ('subnet_intel_rev', 1) ON CONFLICT(key) DO UPDATE SET value = value + 1, updated_at = CURRENT_TIMESTAMP")
        conn.commit()
        return len(batch)

    def get_subnet_intel_snapshot(self, since_rev: int = -1) -> tuple[int, dict[str, dict] | None]:
        """Return (rev, {prefix3: info_dict}) when kv_store['subnet_intel_rev'] != since_rev, else (rev, None)."""
        with self._ro_cursor() as cur:
            row = cur.execute("SELECT value FROM kv_store WHERE key = 'subnet_intel_rev'").fetchone()
            rev = int(row[0] or 0) if row else 0
            if rev == int(since_rev) and since_rev >= 0:
                return rev, None
            out: dict[str, dict] = {}
            for pfx, cc, asn, lbl, src_i, clk in cur.execute("SELECT prefix, cc, asn, label, src, cloaked FROM subnet_intel WHERE src IN (0, 1) AND (label != '' OR asn > 0)").fetchall():
                asn_s = f"AS{int(asn)}" if int(asn or 0) > 0 else ""
                out[str(pfx)] = {"cc": str(cc or ""), "flag": cc_to_flag(cc), "asn": asn_s, "label": str(lbl or asn_s or "Net"), "source": "canary" if int(src_i or 0) == 1 else "bgp", "cloaked": bool(clk)}
            return rev, out

    def get_js_confirmed_ips(self, days: int = 1) -> list[str]:
        """Return distinct IP strings that triggered js_confirm.gif within the last N days."""
        cut = (datetime.date.today() - datetime.timedelta(days=max(0, int(days)))).isoformat()
        with self._ro_cursor() as cur:
            rows = cur.execute("SELECT DISTINCT i.value FROM daily_logs l JOIN ips i ON l.ip_id = i.id WHERE l.path_id IN (SELECT id FROM paths WHERE value LIKE '%js_confirm.gif%') AND l.date >= ?", (cut,)).fetchall()
            return [str(r[0]) for r in rows if r and r[0]]

# Global Instance
db = HoneyDB()
