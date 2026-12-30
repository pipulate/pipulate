#!/usr/bin/env python3
"""
markov.py — Composable Markov Transition Matrix & Online Streaming ML (river) Lens.

Modes:
  1. Default (`markov` or `markov -t 1`):
     Reads the target blog's `_posts/_context/*.json` holographic shards in
     chronological order, builds 1st- and 2nd-order Markov transition matrices
     over topic/keyword states, runs `river` EWMA + online linear regression on
     topic momentum and token velocity, and prints a compact <45-line compass
     for `! markov` in `context.txt`.
  2. Generic Series (`markov path/to/series.txt` or `cat file | markov --stdin`):
     Auto-detects numeric time-series (prices, ticks, metrics) vs. discrete state
     sequences (paths, bots, words) and outputs Markov transition probabilities,
     entropy, `river.drift.ADWIN` regime-change alerts, and next-step forecasts.
  3. Demo (`markov --demo-series`):
     Runs a self-contained numeric + categorical verification pass.
"""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from river import drift, linear_model, optim, preprocessing, stats

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
from imports.ascii_displays import compute_ols_velocity, render_sparkline

CONFIG_DIR = Path.home() / ".config" / "pipulate"
GSC_PORTAL_CACHE_FILE = Path(os.environ.get("PIPULATE_GSC_PORTAL_CACHE", CONFIG_DIR / "gsc_portal_cache.json")).expanduser()
MARKOV_COMPASS_CACHE_FILE = Path(os.environ.get("PIPULATE_MARKOV_COMPASS_CACHE", CONFIG_DIR / "markov_compass_cache.json")).expanduser()
TARGETS_FILE = Path(
    os.environ.get("PIPULATE_BLOGS_CONFIG", CONFIG_DIR / "blogs.json")
).expanduser()
DEFAULT_POSTS_DIR = Path(
    os.environ.get("PIPULATE_DEFAULT_POSTS_DIR", Path.home() / "repos" / "trimnoir" / "_posts")
).expanduser()
BRAIN_POSTS_DIR = Path(
    os.environ.get("PIPULATE_BRAIN_DIR", Path.home() / ".local" / "share" / "pipulate" / "brain" / "_posts")
).expanduser()
_DATED_STEM_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)$")
_FLOAT_TOKEN_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?$")


def _resolve_targets(target_spec: str) -> list[dict]:
    art_dir = str(_REPO_ROOT / "scripts" / "articles")
    if art_dir not in sys.path:
        sys.path.append(art_dir)
    import common as _common
    import lsa as _lsa
    targets = json.loads(TARGETS_FILE.read_text(encoding="utf-8")) if TARGETS_FILE.is_file() else _common.load_targets()
    keys = _lsa.parse_target_spec(str(target_spec or "1").strip() or "1", targets)
    out = []
    for k in keys:
        cfg = targets[k]
        p, name = Path(cfg["path"]).expanduser(), str(cfg.get("name") or k)
        if k == "1" and (not (p / "_context").is_dir()) and (BRAIN_POSTS_DIR / "_context").is_dir():
            name, p = "MikeLev.in (2nd Brain)", BRAIN_POSTS_DIR
        bu = str(cfg.get("base_url") or "").strip()
        lane = str(cfg.get("lane") or ("public" if bu.lower().startswith("https://") else "private")).strip().lower()
        out.append({"key": k, "alias": str(cfg.get("alias") or k), "name": name, "posts_dir": p, "base_url": bu, "lane": lane})
    return out


def _resolve_posts_dir(target_spec: str) -> tuple[str, Path]:
    first = _resolve_targets(target_spec)[0]
    return first["name"], first["posts_dir"]


def _target_public_domains(targets_list: list[dict]) -> list[str]:
    import urllib.parse
    doms = []
    for t in targets_list:
        bu = str(t.get("base_url") or "").strip()
        if bu.lower().startswith("https://"):
            h = urllib.parse.urlparse(bu).netloc.split(":", 1)[0].lower().rstrip(".").removeprefix("www.")
            if h and not h.endswith(".local") and h not in ("localhost", "127.0.0.1") and h not in doms:
                doms.append(h)
    return doms


def _read_md_fallback_topics(md_file: Path) -> tuple[list[str], int]:
    import yaml
    try:
        with open(md_file, "r", encoding="utf-8", errors="replace") as fh:
            parts = fh.read(6144).split("---", 2)
        fm = (yaml.safe_load(parts[1]) or {}) if len(parts) >= 3 and parts[0] == "" else {}
    except Exception:
        return [], 0
    raw_kw = (fm.get("meta_keywords") or fm.get("keywords") or fm.get("tags") or []) if isinstance(fm, dict) else []
    items = raw_kw.split(",") if isinstance(raw_kw, str) else (raw_kw if isinstance(raw_kw, (list, tuple)) else [])
    kws = [_norm_topic(k) for k in items if _norm_topic(k)]
    so_raw = fm.get("sort_order") if isinstance(fm, dict) else 0
    return kws, (int(so_raw) if str(so_raw or "").lstrip("-").isdigit() else 0)


def _shannon_entropy(counter: Counter) -> float:
    total = sum(counter.values())
    if total <= 0:
        return 0.0
    ent = 0.0
    for c in counter.values():
        if c > 0:
            p = c / total
            ent -= p * math.log2(p)
    return ent


def _norm_topic(raw: str) -> str:
    return " ".join(str(raw or "").strip().split())


_PUBLIC_FILE_TOPICS = frozenset({
    "llms.txt", "robots.txt", "sitemap.xml", "feed.xml",
    "agents.md", "skill.md", ".zshrc", ".bashrc",
})
_INTERNAL_FILE_RE = re.compile(
    r"(?:^|/)[A-Za-z0-9_.-]+\.(?:py|md|txt|json|jsonl|nix|sh|lua|yml|yaml|toml|lock)$",
    re.IGNORECASE,
)


def _is_internal_artifact(topic: str) -> bool:
    low = (topic or "").strip().lower()
    if not low or low in _PUBLIC_FILE_TOPICS:
        return False
    return bool(_INTERNAL_FILE_RE.search(low))


def _stem_state_tokens(text: str) -> set[str]:
    return {w[:-1] if (len(w) >= 4 and w.endswith("s") and not w.endswith("ss")) else w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) >= 2}


def _is_state_echo(candidate: str, active_pool) -> bool:
    c_low = _norm_topic(candidate).lower()
    c_toks = _stem_state_tokens(c_low)
    for act in active_pool:
        a_low = _norm_topic(act).lower()
        if a_low and (c_low == a_low or c_low.startswith(a_low + " ") or a_low.startswith(c_low + " ") or (c_toks and c_toks == _stem_state_tokens(a_low))):
            return True
    return False


_REMOTE_REF_PY = r"""
import datetime, json, sqlite3, sys
days, lim = int(sys.argv[1]), int(sys.argv[2])
bkt_req = sys.argv[3] if len(sys.argv) > 3 else "all"
db_p = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] else "/home/mike/www/mikelev.in/honeybot.db"
conn = sqlite3.connect(f"file:{db_p}?mode=ro", uri=True)
if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='referrer_radar'").fetchone():
    print(json.dumps({"status": "sync_pending", "obs_days": max(1, days), "total_edges": 0, "bucket_edges": 0, "bucket_domains": 0, "bucket_hits": 0, "demand": [], "radar": [], "edges": [], "domains": []}))
    raise SystemExit(0)
_AI_APEX = {"bing.com", "duckduckgo.com", "ddg.gg", "kagi.com", "baidu.com", "yahoo.com", "brave.com", "ecosia.org", "qwant.com", "sogou.com", "so.com", "naver.com", "seznam.cz", "mojeek.com", "startpage.com", "yep.com", "marginalia-search.com", "chatgpt.com", "openai.com", "claude.ai", "anthropic.com", "perplexity.ai", "you.com", "phind.com", "poe.com", "grok.com", "x.ai", "mistral.ai", "deepseek.com", "meta.ai", "genspark.ai", "exa.ai", "copilot.microsoft.com"}
_SOCIAL_APEX = {"t.co", "x.com", "twitter.com", "lnkd.in", "linkedin.com", "facebook.com", "fb.com", "fb.me", "reddit.com", "redd.it", "bsky.app", "news.ycombinator.com", "ycombinator.com", "lobste.rs", "discord.com", "discord.gg", "instagram.com", "threads.net", "youtube.com", "youtu.be", "pinterest.com", "tiktok.com", "msn.com", "live.com"}
_NOISE_APEX = {"nip.io", "sslip.io", "verizon.net", "netcraft.com"}
_BAD_REF_SUB = ("/wp-admin", "/wp-login", "xmlrpc.php", "/.env")
today = datetime.date.today()
cut = (today - datetime.timedelta(days=max(1, days))).isoformat()
cut_7d = (today - datetime.timedelta(days=6)).isoformat()
tot = conn.execute("SELECT COUNT(*) FROM referrer_radar").fetchone()[0]
dem = conn.execute("SELECT rdl.ref_apex, d.value, p.value, SUM(rdl.count) as hits, SUM(rdl.human_count) as hum, SUM(rdl.unique_ips) as ips, MAX(rdl.sample_referrer) FROM referrer_daily_logs rdl JOIN domains d ON rdl.domain_id = d.id JOIN paths p ON rdl.path_id = p.id WHERE rdl.date >= ? AND rdl.human_count > 0 GROUP BY rdl.ref_apex, rdl.domain_id, rdl.path_id ORDER BY hum DESC, ips DESC, hits DESC LIMIT ?", (cut, lim)).fetchall()
rad = conn.execute("SELECT rr.ref_apex, d.value, p.value, COALESCE(SUM(rdl.count), rr.total_count), COALESCE(SUM(rdl.human_count), rr.human_count), COALESCE(SUM(rdl.unique_ips), 1), substr(rr.first_seen, 1, 16), rr.first_referrer FROM referrer_radar rr JOIN domains d ON rr.domain_id = d.id JOIN paths p ON rr.path_id = p.id LEFT JOIN referrer_daily_logs rdl ON (rdl.ref_apex = rr.ref_apex AND rdl.domain_id = rr.domain_id AND rdl.path_id = rr.path_id AND rdl.date >= ?) WHERE substr(rr.first_seen, 1, 10) >= ? GROUP BY rr.ref_apex, rr.domain_id, rr.path_id ORDER BY rr.first_seen DESC, rr.rowid DESC LIMIT ?", (cut, cut, lim)).fetchall()
min_d = (conn.execute("SELECT MIN(date) FROM referrer_daily_logs WHERE date >= ?", (cut,)).fetchone() or [None])[0]
obs_days = max(1, min(max(1, days), (today - datetime.date.fromisoformat(min_d)).days + 1)) if min_d else max(1, days)
dom_days = dict(conn.execute("SELECT ref_apex, COUNT(DISTINCT date) FROM referrer_daily_logs WHERE date >= ? GROUP BY ref_apex", (cut,)).fetchall())
d_rows = conn.execute("SELECT rdl.ref_apex, d.value, p.value, SUM(rdl.count), SUM(rdl.human_count), SUM(rdl.unique_ips), SUM(CASE WHEN rdl.date >= ? THEN rdl.count ELSE 0 END), COUNT(DISTINCT rdl.date), COALESCE(substr(rr.first_seen, 1, 16), MIN(rdl.date)), COALESCE(rr.first_referrer, ''), COALESCE(rr.last_referrer, ''), MAX(rdl.sample_referrer) FROM referrer_daily_logs rdl JOIN domains d ON rdl.domain_id = d.id JOIN paths p ON rdl.path_id = p.id LEFT JOIN referrer_radar rr ON (rr.ref_apex = rdl.ref_apex AND rr.domain_id = rdl.domain_id AND rr.path_id = rdl.path_id) WHERE rdl.date >= ? GROUP BY rdl.ref_apex, rdl.domain_id, rdl.path_id", (cut_7d, cut)).fetchall()
def _vel(hits, h7):
    r_all, r_7 = round(hits / obs_days, 2), round(h7 / min(7, obs_days), 2)
    r_pre = ((hits - h7) / (obs_days - 7)) if obs_days > 7 else r_7
    return r_all, r_7, round(r_7 - r_pre, 2)
edges, by_dom = [], {}
for ap, dom, p_s, hits, hum, ips, h7, p_days, f_seen, f_ref, l_ref, s_ref in d_rows:
    a = (ap or "").lower()
    refs = [r for r in (f_ref, l_ref, s_ref) if r]
    https_u = [u for u in refs if "://" in u and u.split(":", 1)[0].lower() in ("http", "https") and not any(b in u.lower() for b in _BAD_REF_SUB)]
    if not a:
        continue
    if a in _AI_APEX or a.startswith(("google.", "yandex.", "yahoo.", "baidu.")) or any(x in a for x in (".google.", ".yandex.", ".yahoo.", ".baidu.", "googlequicksearchbox")):
        bkt = "ai"
    elif a in _SOCIAL_APEX or (a.startswith(("com.", "org.", "net.")) and a.count(".") >= 2):
        bkt = "social"
    elif https_u and a not in _NOISE_APEX:
        bkt = "links"
    else:
        bkt = "other"
    if bkt_req in ("ai", "links", "social") and bkt != bkt_req:
        continue
    best_u = max(https_u, key=len) if https_u else (refs[0] if refs else a)
    src = best_u if bkt_req == "links" else a
    h_i, hm_i, ip_i, h7_i = int(hits), int(hum), int(ips), int(h7)
    edges.append([src, a, dom, p_s, h_i, hm_i, ip_i, h7_i, int(p_days), f_seen, *_vel(h_i, h7_i)])
    cur, cand = by_dom.get(a), (h_i, hm_i, f"{dom}{p_s}", best_u)
    by_dom[a] = [h_i, hm_i, ip_i, h7_i, 1, f_seen, cand] if cur is None else [cur[0] + h_i, cur[1] + hm_i, cur[2] + ip_i, cur[3] + h7_i, cur[4] + 1, max(cur[5], f_seen), max(cur[6], cand)]
edges.sort(key=lambda x: (x[4], x[5], x[6], x[7], x[9]), reverse=True)
doms = [[a, c[0], c[1], c[2], c[4], int(dom_days.get(a, 1)), c[5], c[6][2], c[6][3], *_vel(c[0], c[3])] for a, c in by_dom.items()]
doms.sort(key=lambda x: (x[1], x[2], x[3], x[4], x[6]), reverse=True)
span14 = [(today - datetime.timedelta(days=13 - i)).isoformat() for i in range(14)]
idx14, s14_map = {d: i for i, d in enumerate(span14)}, {}
for dy, ap, dom, p_s, hum in conn.execute("SELECT rdl.date, rdl.ref_apex, d.value, p.value, SUM(rdl.human_count) FROM referrer_daily_logs rdl JOIN domains d ON rdl.domain_id = d.id JOIN paths p ON rdl.path_id = p.id WHERE rdl.date >= ? AND rdl.human_count > 0 GROUP BY rdl.date, rdl.ref_apex, rdl.domain_id, rdl.path_id", (span14[0],)):
    a14 = (ap or "").lower()
    if str(dy) in idx14 and a14 and a14 not in _NOISE_APEX:
        s14_map.setdefault((a14, (dom or "").lower(), p_s), [0] * 14)[idx14[str(dy)]] += int(hum or 0)
daily14 = sorted(([ap, dom, p_s, arr] for (ap, dom, p_s), arr in s14_map.items() if sum(arr) >= 2), key=lambda x: (sum(x[3][-7:]), sum(x[3])), reverse=True)[:120]
cut_14 = span14[0]
has_ar = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_radar'").fetchone())
ar_tot = int(conn.execute("SELECT COUNT(*) FROM agent_radar").fetchone()[0]) if has_ar else 0
new_src = [list(r) for r in conn.execute("SELECT rr.ref_apex, MIN(substr(rr.first_seen, 1, 10)) as f0, MAX(substr(rr.last_seen, 1, 10)) as l0, SUM(rr.human_count) as hum, COUNT(DISTINCT rr.path_id) FROM referrer_radar rr WHERE rr.human_count > 0 AND rr.ref_apex NOT IN ('nip.io', 'sslip.io', 'verizon.net', 'netcraft.com') GROUP BY rr.ref_apex HAVING f0 >= ? AND hum >= 2 ORDER BY hum DESC, f0 DESC LIMIT 8", (cut_14,)).fetchall()]
multi_ref = [list(r) for r in conn.execute("SELECT rr.ref_apex, d.value, p.value, substr(rr.first_seen, 1, 10), substr(rr.last_seen, 1, 10), rr.human_count FROM referrer_radar rr JOIN domains d ON rr.domain_id = d.id JOIN paths p ON rr.path_id = p.id WHERE rr.human_count >= 2 AND substr(rr.last_seen, 1, 10) >= ? AND substr(rr.last_seen, 1, 10) > substr(rr.first_seen, 1, 10) AND p.value NOT IN ('/', '/live', '/live/', '/discord', '/discord/') ORDER BY substr(rr.first_seen, 1, 10) DESC, rr.human_count DESC LIMIT 12", (cut_7d,)).fetchall()]
ag_cracks = [list(r) for r in conn.execute("SELECT ar.agent_key, d.value, p.value, substr(ar.first_seen, 1, 10), substr(ar.last_seen, 1, 10), ar.total_count, ar.md_count, ar.active_days, ar.is_rag FROM agent_radar ar JOIN domains d ON ar.domain_id = d.id JOIN paths p ON ar.path_id = p.id WHERE substr(ar.last_seen, 1, 10) >= ? AND p.value NOT IN ('/', '/llms.txt', '/feed.xml', '/sitemap.xml') AND (ar.is_rag = 1 OR (ar.md_count >= 2 AND ar.active_days >= 2)) ORDER BY ar.is_rag DESC, (substr(ar.first_seen, 1, 10) >= ?) DESC, ar.active_days DESC, ar.md_count DESC LIMIT 12", (cut_7d, cut_14)).fetchall()] if has_ar else []
conv = []
if has_ar:
    rr_c = conn.execute("SELECT rr.domain_id, rr.path_id, d.value, p.value, COUNT(DISTINCT rr.ref_apex), SUM(rr.human_count) FROM referrer_radar rr JOIN domains d ON rr.domain_id = d.id JOIN paths p ON rr.path_id = p.id WHERE rr.human_count > 0 AND substr(rr.last_seen, 1, 10) >= ? AND p.value NOT IN ('/', '/live', '/live/', '/discord', '/discord/') GROUP BY rr.domain_id, rr.path_id", (cut_14,)).fetchall()
    if rr_c:
        pids = sorted({int(r[1]) for r in rr_c})
        ar_q = f"SELECT domain_id, path_id, COUNT(DISTINCT agent_key), COALESCE(SUM(md_count), 0) FROM agent_radar WHERE path_id IN ({','.join('?' * len(pids))}) GROUP BY domain_id, path_id" if len(pids) <= 900 else "SELECT domain_id, path_id, COUNT(DISTINCT agent_key), COALESCE(SUM(md_count), 0) FROM agent_radar GROUP BY domain_id, path_id"
        ar_m = {(int(d_i), int(p_i)): (int(a_n), int(m_n)) for d_i, p_i, a_n, m_n in conn.execute(ar_q, pids if len(pids) <= 900 else ())}
        c_all = [(d_i, p_i, [dv, pv, int(rn), int(hn), ag_n, md_n]) for d_i, p_i, dv, pv, rn, hn in rr_c for ag_n, md_n in (ar_m.get((int(d_i), int(p_i)), (0, 0)),) if int(rn) >= 2 or (int(rn) >= 1 and ag_n >= 1)]
        conv = [row for _, _, row in sorted(c_all, key=lambda x: (-(x[2][2] * 2 + x[2][4]), -x[2][3], x[0], x[1]))[:10]]
arch_n14, arch_p14, arch_30n, arch_30p = [0] * 14, [0] * 14, 0, 0
try:
    tbls_r = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "daily_metrics" in tbls_r and (conn.execute("SELECT COUNT(*) FROM daily_metrics WHERE metric='archive_dl'").fetchone() or [0])[0] > 0:
        dm_c = {r[1] for r in conn.execute("PRAGMA table_info(daily_metrics)").fetchall()}
        p_c = "unique_ips" if "unique_ips" in dm_c else "count"
        for dy, c_v, p_v in conn.execute(f"SELECT day, SUM(count), SUM({p_c}) FROM daily_metrics WHERE metric='archive_dl' AND day >= ? GROUP BY day", (cut,)):
            arch_30n += int(c_v or 0); arch_30p += int(p_v or 0)
            if str(dy) in idx14:
                arch_n14[idx14[str(dy)]] += int(c_v or 0); arch_p14[idx14[str(dy)]] += int(p_v or 0)
    elif {"daily_logs", "paths", "ips"} <= tbls_r:
        z_pids = [int(r[0]) for r in conn.execute("SELECT id FROM paths WHERE value IN ('/brain.zip', '/book.zip')").fetchall()]
        if z_pids:
            q_z = f"SELECT l.date, SUM(l.count), COUNT(DISTINCT l.ip_id) FROM daily_logs l JOIN ips i ON l.ip_id = i.id WHERE l.date >= ? AND l.path_id IN ({','.join('?' * len(z_pids))}) AND l.status BETWEEN 200 AND 299 AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%' GROUP BY l.date"
            for dy, c_v, p_v in conn.execute(q_z, (cut, *z_pids)):
                arch_30n += int(c_v or 0); arch_30p += int(p_v or 0)
                if str(dy) in idx14:
                    arch_n14[idx14[str(dy)]] += int(c_v or 0); arch_p14[idx14[str(dy)]] += int(p_v or 0)
except Exception:
    pass
archive_dl = {"n14": arch_n14, "p14": arch_p14, "n30": arch_30n, "p30": arch_30p}
compound_cracks = {"agent_rows": ar_tot, "new_sources": new_src, "multi_day_referrals": multi_ref, "agent_cracks": ag_cracks, "convergent_paths": conv}
ai_md_p, door_md, ag_y, dp_tot, top_md_dp, named_md_n, stealth_md_n, rag_md_n, post_hops, post_convs, tip_skus, tip_n, tip_p = {}, {}, {}, {}, ["mikelev.in/", 0, 0], 0, 0, 0, [], [], [], 0, 0
_DOORS_19 = {"mikelev.in", "pipulate.com", "pipulate.org", "npvg.org", "lpvg.org", "qamy.ai", "levinix.org", "levinix.com", "levinux.com", "sunpug.io", "guerillatech.com", "rfc9110.org", "rfc9110.com", "rfc9110.io", "rfc9111.io", "rfc9111.com", "rfc9111.org", "mike-levin.com", "mikelevinseo.com"}
try:
    tbls_w = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if has_ar:
        hum_dp = {(str(r[0] or "").strip().lower().rstrip(".").removeprefix("www."), str(r[1] or "").rstrip("/")): (str(r[2] or ""), int(r[3] or 0)) for r in conn.execute("SELECT d.value, p.value, MAX(rdl.date), SUM(rdl.human_count) FROM referrer_daily_logs rdl JOIN domains d ON rdl.domain_id = d.id JOIN paths p ON rdl.path_id = p.id WHERE rdl.date >= ? AND rdl.human_count > 0 GROUP BY 1, 2", (cut,))} if "referrer_daily_logs" in tbls_w else {}
        for agk, dv, pv, mdc, isr, fs_s in conn.execute("SELECT ar.agent_key, d.value, p.value, ar.md_count, ar.is_rag, substr(ar.first_seen, 1, 10) FROM agent_radar ar JOIN domains d ON ar.domain_id = d.id JOIN paths p ON ar.path_id = p.id WHERE substr(ar.last_seen, 1, 10) >= ? AND ar.md_count > 0", (cut,)):
            dm_c = (dv or "").strip().lower().rstrip(".").removeprefix("www.")
            if dm_c not in _DOORS_19:
                continue
            mc, sl, dpc = int(mdc or 0), ai_md_p.setdefault(pv, [0, 0, 0]), dp_tot.setdefault(f"{dm_c}{pv}", [0, 0])
            door_md[dm_c] = door_md.get(dm_c, 0) + mc
            if agk == "stealth-browser-md":
                stealth_md_n, sl[1], dpc[1] = stealth_md_n + mc, sl[1] + mc, dpc[1] + mc
            else:
                named_md_n, sl[0], dpc[0] = named_md_n + mc, sl[0] + mc, dpc[0] + mc
                rag_md_n, sl[2] = (rag_md_n + mc, sl[2] + mc) if int(isr or 0) else (rag_md_n, sl[2])
            if pv not in ("/", "/llms.txt", "/feed.xml", "/sitemap.xml", "/robots.txt"):
                ay, hl = ag_y.setdefault(agk, [0, 0, 0, 0, 0]), hum_dp.get((dm_c, str(pv or "").rstrip("/")))
                ay[0], ay[1], ay[4] = ay[0] + mc, ay[1] + 1, max(ay[4], int(isr or 0))
                if hl and str(fs_s or "") <= hl[0]:
                    ay[2], ay[3] = ay[2] + 1, ay[3] + hl[1]
        if dp_tot:
            bk, bv = max(dp_tot.items(), key=lambda kv: (kv[1][0] + kv[1][1], kv[1][0]))
            top_md_dp = [bk, bv[0], bv[1]]
    if "daily_transitions" in tbls_w:
        for fs, ts_v, cnt in conn.execute("SELECT from_state, to_state, SUM(count) FROM daily_transitions WHERE day >= ? AND from_state LIKE 'post:%' GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 40", (cut,)):
            (post_hops if str(ts_v).startswith("post:") else post_convs).append([fs[5:], ts_v[5:] if str(ts_v).startswith("post:") else ts_v, int(cnt or 0)])
    dm_tip_days, sku_np = set(), {}
    if "daily_metrics" in tbls_w:
        for dy, dm_s, cv, uv in conn.execute("SELECT day, dim, count, unique_ips FROM daily_metrics WHERE metric = 'tip_click' AND day >= ?", (cut,)):
            dm_tip_days.add(str(dy))
            prev_s = sku_np.get(dm_s, [0, 0])
            sku_np[dm_s] = [prev_s[0] + int(cv or 0), prev_s[1] + int(uv or 0)]
    if {"daily_logs", "paths", "ips", "user_agents"} <= tbls_w:
        import re as _re
        ip_prof = {
            f"{r[0]}:{r[1]}": (int(r[2] or 0), int(r[3] or 0), int(r[4] or 0))
            for r in conn.execute(
                "SELECT l.date, l.ip_id, COUNT(DISTINCT l.path_id), "
                "COUNT(DISTINCT CASE WHEN l.status BETWEEN 200 AND 299 AND p.value NOT LIKE '/tip%' AND p.value NOT LIKE '/patronage%' AND lower(p.value) NOT LIKE '%.md%' AND lower(p.value) NOT LIKE '%src=llms.txt%' AND lower(p.value) NOT LIKE '%src=link+rel%' AND p.value NOT LIKE '/assets/%' AND p.value NOT IN ('/robots.txt', '/llms.txt', '/feed.xml', '/favicon.ico') AND p.value NOT LIKE '%.xml%' AND p.value NOT LIKE '%.json%' AND p.value NOT LIKE '%.txt%' THEN l.path_id END), "
                "SUM(CASE WHEN lower(p.value) LIKE '%.md%' OR lower(p.value) LIKE '%src=llms.txt%' OR lower(p.value) LIKE '%src=link+rel%' THEN 1 ELSE 0 END) "
                "FROM daily_logs l JOIN paths p ON l.path_id = p.id WHERE l.date >= ? AND l.ip_id IN (SELECT DISTINCT l2.ip_id FROM daily_logs l2 JOIN paths p2 ON l2.path_id = p2.id WHERE l2.date >= ? AND (p2.value = '/tip' OR p2.value = '/tip/' OR p2.value LIKE '/tip?%' OR p2.value LIKE '/tip/%')) GROUP BY l.date, l.ip_id",
                (cut, cut),
            )
        }
        ref_ok = {f"{r[0]}:{r[1]}:{r[2]}" for r in conn.execute("SELECT t.date, t.ip_id, t.path_id FROM telemetry t JOIN paths p ON t.path_id = p.id JOIN referrers r ON t.referrer_id = r.id WHERE t.date >= ? AND (p.value = '/tip' OR p.value = '/tip/' OR p.value LIKE '/tip?%' OR p.value LIKE '/tip/%') AND (lower(r.value) LIKE 'http://%' OR lower(r.value) LIKE 'https://%')", (cut,))} if {"telemetry", "referrers"} <= tbls_w else set()
        t_rows = conn.execute("SELECT l.date, i.value, ua.value, p.value, l.count, l.ip_id, l.path_id FROM daily_logs l JOIN paths p ON l.path_id = p.id JOIN ips i ON l.ip_id = i.id JOIN user_agents ua ON l.ua_id = ua.id WHERE l.date >= ? AND l.status BETWEEN 301 AND 308 AND (p.value = '/tip' OR p.value = '/tip/' OR p.value LIKE '/tip?%' OR p.value LIKE '/tip/%') AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%'", (cut,)).fetchall()
        net_skus, ok_t, sku_ips = {}, [], {}
        for dy, ipv, uav, pv, cv, ipi, pid in t_rows:
            dip, pvs = f"{dy}:{ipi}", str(pv or "")
            tot_p, html_p, md_p = ip_prof.get(dip, (0, 0, 0))
            cp = pvs.split("?", 1)[0].rstrip("/") or "/"
            sk = "coin" if cp == "/tip" else (cp[5:].strip("/").split("/", 1)[0] or "coin").lower()[:40]
            m_rf = _re.search(r"(?:^|[?&])ref=([A-Za-z0-9_+-]+)", pvs)
            rf_v = m_rf.group(1).lower() if m_rf else ""
            art_k = sk if sk.isdigit() else (rf_v if rf_v.isdigit() else "")
            has_prov = (f"{dy}:{ipi}:{pid}" in ref_ok) or bool(_re.search(r"(?:^|[?&])(?:src|tag|utm_source)=[A-Za-z0-9_+-]+", pvs) or (rf_v and not rf_v.isdigit())) or (1 <= html_p <= 12)
            if str(dy) in dm_tip_days or tot_p > 15 or md_p > 0 or not has_prov or not str(uav or "").startswith("Mozilla/5.0 ") or "HeadlessChrome" in str(uav) or any(b in str(uav).lower() for b in ("bot", "spider", "crawler", "scraper", "inspectiontool", "nexus 5x")):
                continue
            n16 = ".".join(str(ipv).split(".")[:2]) if str(ipv).count(".") == 3 else str(ipv)[:19]
            if art_k:
                net_skus.setdefault(n16, set()).add(art_k)
            ok_t.append((sk, art_k, n16, int(cv or 0), dip))
        for sk, art_k, n16, cv, dip in ok_t:
            if not art_k or len(net_skus.get(n16, ())) <= 1:
                prev_s = sku_np.get(sk, [0, 0])
                sku_np[sk] = [prev_s[0] + cv, prev_s[1]]
                sku_ips.setdefault(sk, set()).add(dip)
        for sk, ips_s in sku_ips.items():
            sku_np[sk][1] += len(ips_s)
    tip_skus = sorted(([k, v[0], max(1, v[1])] for k, v in sku_np.items() if v[0] > 0), key=lambda x: (x[1], x[2]), reverse=True)[:8]
    tip_n, tip_p = sum(x[1] for x in tip_skus), sum(x[2] for x in tip_skus)
except Exception:
    pass
rag_fds = sorted(([a, v[0], v[2], v[3], 1] for a, v in ag_y.items() if a != "stealth-browser-md" and v[4] == 1), key=lambda x: (x[3], x[2], x[1]), reverse=True)
bot_fds = sorted(([a, v[0], v[2], v[3], 0] for a, v in ag_y.items() if a != "stealth-browser-md" and v[4] == 0 and v[2] >= 1 and (v[3] >= 5 or v[1] < 25 or v[2] / max(1, v[1]) >= 0.01)), key=lambda x: (x[3], x[2], x[1]), reverse=True)
feeders = [*rag_fds[:2], *bot_fds[:2], *rag_fds[2:3], *bot_fds[2:3]][:6]
vacuums = sorted(([a, v[0], v[1], v[2]] for a, v in ag_y.items() if v[4] == 0 and v[0] >= 5 and (a == "stealth-browser-md" or v[2] == 0 or (v[1] >= 25 and v[2] / max(1, v[1]) < 0.01 and v[3] < 5))), key=lambda x: x[1], reverse=True)[:5]
wire_demand = {"tip_filter": 4, "named_md": named_md_n, "stealth_md": stealth_md_n, "rag_md": rag_md_n, "top_md_target": top_md_dp, "door_md": sorted(door_md.items(), key=lambda x: x[1], reverse=True), "feeders": feeders, "vacuums": vacuums, "ai_md_paths": sorted(([p, v[0], v[1], v[2]] for p, v in ai_md_p.items()), key=lambda x: (x[1] + x[2], x[3]), reverse=True)[:60], "post_hops": post_hops[:15], "post_convs": post_convs[:15], "tips": {"n": tip_n, "p": tip_p, "skus": tip_skus}}
print(json.dumps({"status": "live", "obs_days": obs_days, "total_edges": tot, "bucket_edges": len(edges), "bucket_domains": len(doms), "bucket_hits": sum(x[4] for x in edges), "demand": dem, "radar": rad, "edges": edges[:lim], "domains": doms[:lim], "span14": span14, "daily14": daily14, "archive_dl": archive_dl, "compound_cracks": compound_cracks, "wire_demand": wire_demand}))
"""


def _fetch_honeybot_referrals(days: int = 30, limit: int = 20, force_refresh: bool = False, bucket: str = "all") -> dict:
    db_override = os.environ.get("PIPULATE_HONEYBOT_DB", "").strip()
    if db_override and Path(db_override).is_file():
        res = subprocess.run([sys.executable, "-", str(int(days)), str(int(limit)), bucket, db_override], input=_REMOTE_REF_PY, capture_output=True, text=True, timeout=4, check=False)
        return json.loads(res.stdout.strip()) if res.returncode == 0 and (res.stdout or "").strip() else {"status": "error", "total_edges": 0, "demand": [], "radar": []}
    cache_p = CONFIG_DIR / "honeybot_referrals_cache.json"
    if not force_refresh and bucket == "all" and cache_p.is_file() and (time.time() - cache_p.stat().st_mtime) < 300:
        try:
            cached = json.loads(cache_p.read_text(encoding="utf-8"))
            if "daily14" in cached and "compound_cracks" in cached and "archive_dl" in cached and (cached.get("wire_demand") or {}).get("tip_filter") == 4:
                return cached
        except Exception:
            pass
    host = os.environ.get("PIPULATE_HONEYBOT_HOST", "honeybot")
    try:
        res = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3", host, "python3", "-", str(int(days)), str(int(limit)), bucket], input=_REMOTE_REF_PY, capture_output=True, text=True, timeout=4, check=False)
        if res.returncode == 0 and (res.stdout or "").strip():
            data = json.loads(res.stdout.strip())
            if data.get("status") == "live" and int(days) == 30 and bucket == "all":
                CONFIG_DIR.mkdir(parents=True, exist_ok=True)
                cache_p.write_text(json.dumps(data), encoding="utf-8")
            return data
    except Exception:
        pass
    if cache_p.is_file():
        try:
            return {**json.loads(cache_p.read_text(encoding="utf-8")), "status": "cached"}
        except Exception:
            pass
    return {"status": "offline", "total_edges": 0, "demand": [], "radar": []}


def _match_path_keywords(path_str: str, slug_map: dict) -> list[str]:
    clean = re.sub(r"(?:/index\.md|\.html)$", "", (path_str or "").split("?", 1)[0]).strip("/")
    if not clean:
        return ["Home Observatory", "SunPug.io", "RFC 9110"]
    rec = slug_map.get(clean.rsplit("/", 1)[-1].lower())
    return rec["kws"][:4] if rec else []


def _norm_site_path(raw_url_or_path: str) -> str:
    s = re.sub(r"^https?://[^/]+", "", str(raw_url_or_path or "").strip(), flags=re.IGNORECASE)
    s = re.sub(r"(?:/index\.md|\.html)$", "/", s.split("?", 1)[0].split("#", 1)[0])
    return "/" if s.strip("/") == "" else f"/{s.strip('/')}/"


def _load_gsc_portal_cache() -> dict:
    try:
        d = json.loads(GSC_PORTAL_CACHE_FILE.read_text(encoding="utf-8")) if GSC_PORTAL_CACHE_FILE.is_file() else {}
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def sync_gsc_portal_cache(site: str = "sc-domain:mikelev.in", days: int = 28, max_rows: int = 250) -> dict:
    import datetime as _dt
    import socket
    try:
        from connectors import gsc as _gsc
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
    except Exception as exc:
        return {"status": "import_error", "reason": str(exc)[:180]}
    creds, reason = _gsc._load_creds()
    if creds is None:
        return {"status": "no_token", "reason": reason}
    eff_days, end_d = max(7, int(days or 28)), (_dt.date.today() - _dt.timedelta(days=3))
    start_d = end_d - _dt.timedelta(days=eff_days - 1)
    span = [(start_d + _dt.timedelta(days=i)).isoformat() for i in range(eff_days)]
    idx_m = {d: i for i, d in enumerate(span)}
    socket.setdefaulttimeout(15)
    service = build("searchconsole", "v1", credentials=creds, cache_discovery=False)
    half = max(1, eff_days // 2)
    used_site, d_rows, p_rows, q0_rows, q1_rows, qp_rows, last_err = site, None, None, [], [], [], ""
    ai_d_rows, ai_p_rows, mm_p_rows, br_rows, fleet_doors, creator_profiles = [], [], [], [], [], []
    own_keys = ("mikelev", "pipulate", "sunpug", "levinix", "levinux", "npvg", "lpvg", "qamy", "rfc911", "guerillatech")
    try:
        for se in service.sites().list().execute().get("siteEntry") or []:
            su = str(se.get("siteUrl") or "")
            if any(k in su.lower() for k in own_keys):
                if su.startswith("sc-creator-profile:"):
                    creator_profiles.append([su, se.get("platformProperty")])
                else:
                    fleet_doors.append(su)
    except Exception:
        pass
    def _q_opt(c_u: str, b_d: dict) -> list:
        try:
            return service.searchanalytics().query(siteUrl=c_u, body={"startDate": span[0], "endDate": span[-1], **b_d}).execute().get("rows") or []
        except Exception:
            return []
    for cand in ([site, "https://mikelev.in/"] if site == "sc-domain:mikelev.in" else [site]):
        try:
            r_d = service.searchanalytics().query(siteUrl=cand, body={"startDate": span[0], "endDate": span[-1], "dimensions": ["date"], "rowLimit": eff_days + 5}).execute()
            r_p = service.searchanalytics().query(siteUrl=cand, body={"startDate": span[0], "endDate": span[-1], "dimensions": ["page"], "rowLimit": int(max_rows)}).execute()
            try:
                q0_rows = service.searchanalytics().query(siteUrl=cand, body={"startDate": span[0], "endDate": span[half - 1], "dimensions": ["query"], "rowLimit": int(max_rows) * 2}).execute().get("rows") or []
                q1_rows = service.searchanalytics().query(siteUrl=cand, body={"startDate": span[half], "endDate": span[-1], "dimensions": ["query"], "rowLimit": int(max_rows) * 2}).execute().get("rows") or []
                qp_rows = service.searchanalytics().query(siteUrl=cand, body={"startDate": span[0], "endDate": span[-1], "dimensions": ["query", "page"], "rowLimit": int(max_rows) * 2}).execute().get("rows") or []
            except Exception:
                q0_rows, q1_rows, qp_rows = [], [], []
            ai_d_rows = _q_opt(cand, {"dimensions": ["date"], "scope": "generativeAi", "rowLimit": eff_days + 5})
            ai_p_rows = _q_opt(cand, {"dimensions": ["page"], "scope": "generativeAi", "rowLimit": int(max_rows)})
            mm_p_rows = _q_opt(cand, {"dimensions": ["page"], "type": "webMultimodal", "rowLimit": min(50, int(max_rows))})
            br_rows = _q_opt(cand, {"dimensions": ["brandedClassification"]})
            used_site, d_rows, p_rows = cand, (r_d.get("rows") or []), (r_p.get("rows") or [])
            break
        except HttpError as exc:
            last_err = str(exc)[:220]
        except Exception as exc:
            return {"status": "transport_error", "reason": str(exc)[:220]}
    if d_rows is None:
        return {"status": "api_error", "reason": last_err or "GSC query rejected"}
    impr_d, clk_d, by_p, q_best_p, by_q = [0] * eff_days, [0] * eff_days, {}, {}, {}
    for r in d_rows:
        dy = str((r.get("keys") or [""])[0])
        if dy in idx_m:
            impr_d[idx_m[dy]], clk_d[idx_m[dy]] = int(round(float(r.get("impressions") or 0))), int(round(float(r.get("clicks") or 0)))
    for r in p_rows:
        np = _norm_site_path((r.get("keys") or ["/"])[0])
        im_i, cl_i, pos_f = int(round(float(r.get("impressions") or 0))), int(round(float(r.get("clicks") or 0))), float(r.get("position") or 0.0)
        cur = by_p.get(np)
        by_p[np] = [im_i, cl_i, pos_f * max(1, im_i)] if cur is None else [cur[0] + im_i, cur[1] + cl_i, cur[2] + pos_f * max(1, im_i)]
    for r in qp_rows:
        ks = r.get("keys") or ["", "/"]
        qk, im_q = " ".join(str(ks[0]).strip().split()).lower(), int(round(float(r.get("impressions") or 0)))
        if qk and (qk not in q_best_p or im_q > q_best_p[qk][0]):
            q_best_p[qk] = (im_q, _norm_site_path(ks[1] if len(ks) > 1 else "/"))
    for w_idx, q_list in ((0, q0_rows), (3, q1_rows)):
        for r in q_list:
            q_raw = " ".join(str((r.get("keys") or [""])[0]).strip().split())
            qk = q_raw.lower()
            if not qk or "@" in qk or len(q_raw) > 100:
                continue
            im_q, cl_q, pos_q = int(round(float(r.get("impressions") or 0))), int(round(float(r.get("clicks") or 0))), float(r.get("position") or 0.0)
            rec_q = by_q.setdefault(qk, [0, 0, 0.0, 0, 0, 0.0, q_raw])
            rec_q[w_idx], rec_q[w_idx + 1], rec_q[w_idx + 2] = rec_q[w_idx] + im_q, rec_q[w_idx + 1] + cl_q, rec_q[w_idx + 2] + pos_q * max(1, im_q)
    ai_impr_d, ai_clk_d, ai_by_p, mm_by_p = [0] * eff_days, [0] * eff_days, {}, {}
    for r in ai_d_rows:
        dy = str((r.get("keys") or [""])[0])
        if dy in idx_m:
            ai_impr_d[idx_m[dy]], ai_clk_d[idx_m[dy]] = int(round(float(r.get("impressions") or 0))), int(round(float(r.get("clicks") or 0)))
    for r in ai_p_rows:
        np, im_i, cl_i = _norm_site_path((r.get("keys") or ["/"])[0]), int(round(float(r.get("impressions") or 0))), int(round(float(r.get("clicks") or 0)))
        cur_a = ai_by_p.get(np, [0, 0])
        ai_by_p[np] = [cur_a[0] + im_i, cur_a[1] + cl_i]
    for r in mm_p_rows:
        np, im_i, cl_i, pos_m = _norm_site_path((r.get("keys") or ["/"])[0]), int(round(float(r.get("impressions") or 0))), int(round(float(r.get("clicks") or 0))), float(r.get("position") or 0.0)
        cur_m = mm_by_p.get(np, [0, 0, 0.0])
        mm_by_p[np] = [cur_m[0] + im_i, cur_m[1] + cl_i, cur_m[2] + pos_m * max(1, im_i)]
    ai_pages = sorted(([p_k, int(v[0]), int(v[1]), round(100.0 * v[1] / max(1, v[0]), 2)] for p_k, v in ai_by_p.items()), key=lambda x: (x[1] - x[2], x[1], x[2]), reverse=True)
    mm_pages = sorted(([p_k, int(v[0]), int(v[1]), round(v[2] / max(1, v[0]), 1)] for p_k, v in mm_by_p.items()), key=lambda x: (x[1], x[2]), reverse=True)
    branded = {str((r.get("keys") or [""])[0]): [int(round(float(r.get("impressions") or 0))), int(round(float(r.get("clicks") or 0)))] for r in br_rows if (r.get("keys") or [""])[0]}
    queries = sorted(([v[6], v[0] + v[3], v[1] + v[4], round((v[5] / v[3]) if v[3] > 0 else (v[2] / max(1, v[0])), 1), v[0], v[3], v[1], v[4], q_best_p.get(qk, (0, "/"))[1]] for qk, v in by_q.items()), key=lambda x: (1 if (3.0 <= x[3] <= 30.0 and (x[5] > x[4] or x[7] > x[6])) else 0, 1 if 3.0 <= x[3] <= 30.0 else 0, x[5] - x[4], x[1] - x[2], x[1]), reverse=True)
    pages = sorted(([p_k, int(v[0]), int(v[1]), round(100.0 * v[1] / max(1, v[0]), 2), round(v[2] / max(1, v[0]), 1)] for p_k, v in by_p.items()), key=lambda x: (x[1] - x[2], x[1], x[2]), reverse=True)
    payload = {"status": "ok", "api_version": "searchconsole_v1", "site": used_site, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "start": span[0], "end": span[-1], "span": span, "total_impr": sum(impr_d), "total_clicks": sum(clk_d), "impr_daily": impr_d, "clicks_daily": clk_d, "pages": pages[:max_rows], "queries": queries[:max_rows], "ai_total_impr": sum(ai_impr_d), "ai_total_clicks": sum(ai_clk_d), "ai_impr_daily": ai_impr_d, "ai_clicks_daily": ai_clk_d, "ai_pages": ai_pages[:max_rows], "mm_total_impr": sum(x[1] for x in mm_pages), "mm_total_clicks": sum(x[2] for x in mm_pages), "multimodal_pages": mm_pages[:50], "branded": branded, "fleet_doors": sorted(fleet_doors), "creator_profiles": creator_profiles}
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp_p = GSC_PORTAL_CACHE_FILE.with_suffix(".tmp")
    tmp_p.write_text(json.dumps(payload), encoding="utf-8")
    os.chmod(tmp_p, 0o600)
    tmp_p.replace(GSC_PORTAL_CACHE_FILE)
    return payload


def _wire_human_by_path(ext: dict) -> Counter:
    wh: Counter = Counter()
    dom_i, path_i, hum_i = (2, 3, 5) if ext.get("edges") else (1, 2, 4)
    for row in (ext.get("edges") or ext.get("demand") or []):
        if str(row[dom_i] or "").lower().rstrip(".").removeprefix("www.") == "mikelev.in":
            wh[_norm_site_path(row[path_i])] += int(row[hum_i] or 0)
    return wh


def _print_gsc_portal_subblock(ext: dict, slug_map: dict, top_k: int = 3) -> None:
    gsc_c = _load_gsc_portal_cache()
    if not gsc_c.get("pages") and not gsc_c.get("impr_daily"):
        print("  • [gsc-portal      | cache=unseeded] Run 'markov.py --gsc' after 'warm gsc' to cache 28d unclicked impressions")
        return
    im_14 = (gsc_c.get("impr_daily") or [0, 0])[-14:]
    st_i, tot_i, tot_c = compute_ols_velocity(im_14), int(gsc_c.get("total_impr") or 0), int(gsc_c.get("total_clicks") or 0)
    wh = _wire_human_by_path(ext)
    print(f"  • [gsc-portal 28d  | impr={tot_i:,}, clk={tot_c:,} ({100.0 * max(0, tot_i - tot_c) / max(1, tot_i):.1f}% zero-click)] 14d {(render_sparkline(im_14, width=14) or '—')} {st_i['arrow']} {st_i['slope']:+.1f}/d ({gsc_c.get('start', '')}..{gsc_c.get('end', '')})")
    if "ai_total_impr" in gsc_c:
        ai_i, ai_c, mm_i = int(gsc_c.get("ai_total_impr") or 0), int(gsc_c.get("ai_total_clicks") or 0), int(gsc_c.get("mm_total_impr") or 0)
        ai_14 = (gsc_c.get("ai_impr_daily") or [0, 0])[-14:]
        st_ai, top_ai = compute_ols_velocity(ai_14), ((gsc_c.get("ai_pages") or [[None, 0, 0]])[0])
        top_s = f" | top: mikelev.in{top_ai[0]} (ai={int(top_ai[1])},clk={int(top_ai[2])})" if top_ai[0] else ""
        print(f"  • [gsc-genai 28d   | ai_impr={ai_i:,}, clk={ai_c} ({100.0 * ai_c / max(1, ai_i):.2f}% ctr, no-pos), serp={max(0, tot_i - ai_i):,}, mm={mm_i}] 14d {(render_sparkline(ai_14, width=14) or '—')} {st_ai['arrow']} {st_ai['slope']:+.1f}/d{top_s}")
    for p_s, im_n, cl_n, _, pos_f in (gsc_c.get("pages") or [])[:top_k]:
        kws = ", ".join(_match_path_keywords(p_s, slug_map)) or "non-post surface"
        print(f"  • [gsc-unclicked   | impr={int(im_n):4d}, clk={int(cl_n):2d}, pos={float(pos_f):4.1f}, wire={wh[_norm_site_path(p_s)]:2d}] mikelev.in{p_s} -> ({kws})")


def format_archive_dl_line(ext: dict) -> str:
    adl = (ext or {}).get("archive_dl")
    if not isinstance(adl, dict):
        return ""
    n14 = [int(x or 0) for x in (adl.get("n14") or [0] * 14)]
    p14 = sum(int(x or 0) for x in (adl.get("p14") or []))
    st_z = compute_ols_velocity(n14)
    return (
        f"  • [brain.zip 14d   | N={int(st_z['total']):3d}, P={p14:2d} IPs (30d N={int(adl.get('n30') or 0):3d})] "
        f"{(render_sparkline(n14, width=14) or '—'):<14s} {st_z['arrow']} {st_z['slope']:+.2f}/d | river_t+1={_river_next_day(n14):.1f}/d"
    )


_ART_ID_FM_RE = re.compile(r"(?m)^article_id:\s*['\"]?(\d+)['\"]?\s*$")


def _resolve_story_id_slugs(records: list[dict], story_ids) -> dict[str, str]:
    wanted, found = {str(x).lstrip("#") for x in (story_ids or ()) if str(x).lstrip("#").isdigit()}, {}
    for rec in (reversed(records) if wanted else ()):
        mp = rec.get("md_path")
        if isinstance(mp, Path):
            for cp in (mp, mp.parent / "_abstracts" / mp.name):
                if cp.is_file():
                    with cp.open("r", encoding="utf-8", errors="ignore") as fh:
                        m = _ART_ID_FM_RE.search(fh.read(8192))
                    if m and m.group(1) in wanted:
                        found[m.group(1)] = str(rec["slug"]).lower()
                        break
            if len(found) >= len(wanted):
                break
    for aid in wanted - set(found):
        idx = int(aid) - 1
        if 0 <= idx < len(records) and records[idx].get("slug"):
            found[aid] = str(records[idx]["slug"]).lower()
    return found


def _topic_demand_boosts(slug_map: dict, ext: dict, gsc_c: dict, yt: dict | None = None, id_slugs: dict[str, str] | None = None) -> dict[str, float]:
    pull: Counter = Counter()
    for row in (ext or {}).get("demand") or []:
        for k in _match_path_keywords(row[2], slug_map)[:3]:
            pull[k] += float(row[4] or 0)
    wd = (ext or {}).get("wire_demand") or {}
    for pv, n_md, s_md, r_md in wd.get("ai_md_paths") or []:
        for k in _match_path_keywords(pv, slug_map)[:3]:
            pull[k] += 0.6 * float(n_md or 0) + 0.25 * float(s_md or 0) + 1.5 * float(r_md or 0)
    for sl_a, sl_b, cnt in wd.get("post_hops") or []:
        for sl in (sl_a, sl_b):
            for k in (slug_map.get(str(sl).lower()) or {}).get("kws", [])[:3]:
                pull[k] += 1.5 * float(cnt or 0)
    for sl_a, _, cnt in wd.get("post_convs") or []:
        for k in (slug_map.get(str(sl_a).lower()) or {}).get("kws", [])[:3]:
            pull[k] += 3.0 * float(cnt or 0)
    ai_p_map = {_norm_site_path(r[0]): (int(r[1] or 0), int(r[2] or 0)) for r in ((gsc_c or {}).get("ai_pages") or []) if r}
    for p_s, im_n, cl_n, _, pos_f in (gsc_c or {}).get("pages") or []:
        if 1.0 <= float(pos_f or 99.0) <= 25.0:
            ai_im, ai_cl = ai_p_map.get(_norm_site_path(p_s), (0, 0))
            serp_gap = max(0, max(0, int(im_n or 0) - ai_im) - max(0, int(cl_n or 0) - ai_cl))
            for k in _match_path_keywords(p_s, slug_map)[:3]:
                pull[k] += serp_gap / 40.0
    for p_s, ai_im, ai_cl, *_ in (gsc_c or {}).get("ai_pages") or []:
        for k in _match_path_keywords(p_s, slug_map)[:3]:
            pull[k] += max(0, int(ai_im or 0) - int(ai_cl or 0)) / 12.0 + 1.5 * float(ai_cl or 0)
    for p_s, mm_im, *_ in (gsc_c or {}).get("multimodal_pages") or []:
        for k in _match_path_keywords(p_s, slug_map)[:3]:
            pull[k] += 0.75 * float(mm_im or 0)
    for aid, mins in ((yt or {}).get("story_ear_min") or {}).items():
        sl_y = (id_slugs or {}).get(str(aid).lstrip("#"), "")
        for k in (slug_map.get(sl_y) or {}).get("kws", [])[:3]:
            pull[k] += 0.5 * float(mins or 0.0)
    return {k: round(1.0 + 0.35 * math.log2(1.0 + v), 2) for k, v in pull.items() if v > 0 and not _is_internal_artifact(k)}


def _format_wire_demand_lines(ext: dict) -> list[str]:
    wd = (ext or {}).get("wire_demand")
    if not isinstance(wd, dict):
        return []
    lines = []
    n_md, s_md, r_md = int(wd.get("named_md") or 0), int(wd.get("stealth_md") or 0), int(wd.get("rag_md") or 0)
    if n_md or s_md:
        top_p = (wd.get("ai_md_paths") or [["/", 0, 0, 0]])[0]
        top_t, d_md = (wd.get("top_md_target") or [f"mikelev.in{top_p[0]}", top_p[1], top_p[2]]), (wd.get("door_md") or [])
        oth_s = ", ".join(f"{d}={c}" for d, c in d_md if d != "mikelev.in")[:48]
        d_tag = (f", doors={len(d_md)}" + (f" ({oth_s})" if oth_s else "")) if d_md else ""
        lines.append(f"  • [md-appetite 30d | named_ai={n_md}, stealth_browser={s_md}, live_rag={r_md}{d_tag}] top: {top_t[0]} (ai={top_t[1]}, stealth={top_t[2]})")
    fds, vcs = wd.get("feeders") or [], wd.get("vacuums") or []
    if fds or vcs:
        f_s = ", ".join(f"{a}(md={m},{'rag' if ir else f'hum={h}'})" for a, m, _, h, ir in fds[:4]) or "none"
        v_s = ", ".join(f"{a}(md={m},hum={fp}p)" for a, m, _, fp in vcs[:2]) or "none"
        lines.append(f"  • [md-yield 30d    | feeders: {f_s} | vacuums: {v_s}]")
    hops, convs = wd.get("post_hops") or [], wd.get("post_convs") or []
    if hops or convs:
        h_s = ", ".join(f"{a[:22]}->{b[:22]}({c})" for a, b, c in hops[:2])
        c_s = ", ".join(f"{a[:22]}->{e}({c})" for a, e, c in convs[:2])
        lines.append(f"  • [reader-hops 7d  | post_edges={sum(x[2] for x in hops)}, conv_edges={sum(x[2] for x in convs)}] " + " | ".join(x for x in (h_s, c_s) if x))
    tips = wd.get("tips") or {}
    if int(tips.get("n") or 0) > 0:
        sk_s = ", ".join(f"/tip/{k}(N={n},P={p})" for k, n, p in (tips.get("skus") or [])[:3])
        lines.append(f"  • [tip-jar 30d     | N={int(tips['n']):3d}, P={int(tips.get('p') or 0):2d} IPs] {sk_s}")
    return lines


def run_gsc_portal_radar(target_spec: str = "1", days: int = 28, top_k: int = 12, offline: bool = False) -> int:
    slug_map = {}
    for t_cfg in _resolve_targets(target_spec):
        c_dir = t_cfg["posts_dir"] / "_context"
        for jf in (c_dir.glob("*.json") if c_dir.is_dir() else ()):
            if m := _DATED_STEM_RE.match(jf.stem):
                try:
                    d = json.loads(jf.read_text(encoding="utf-8"))
                    slug_map[m.group(2).lower()] = {"kws": [_norm_topic(k) for k in (d.get("kw") or []) if _norm_topic(k) and not _is_internal_artifact(k)]}
                except Exception:
                    pass
    sync_res = {"status": "offline_flag"} if offline else sync_gsc_portal_cache(days=days)
    snap = sync_res if sync_res.get("status") == "ok" else _load_gsc_portal_cache()
    st_lbl = "live_synced" if sync_res.get("status") == "ok" else (f"cached ({sync_res.get('status')})" if snap else f"unseeded ({sync_res.get('status')}: {sync_res.get('reason', '')})")
    print(f"# 🔭 GSC UNCLICKED DEMAND vs. HONEYBOT WIRE PORTAL-TAX RADAR ({days}d | status={st_lbl})")
    if not snap:
        print("  • (Finish Desktop OAuth setup -> 'warm gsc' -> re-run '.venv/bin/python scripts/markov.py --gsc')")
        return 0
    im_d, cl_d = snap.get("impr_daily") or [0, 0], snap.get("clicks_daily") or [0, 0]
    st_i, st_c, tot_i, tot_c = compute_ols_velocity(im_d[-14:]), compute_ols_velocity(cl_d[-14:]), int(snap.get("total_impr") or 0), int(snap.get("total_clicks") or 0)
    print(f"# Window: {snap.get('start')}..{snap.get('end')} | site={snap.get('site')} | total_impr={tot_i:,} | total_clicks={tot_c:,} | zero_click_tax={100.0 * max(0, tot_i - tot_c) / max(1, tot_i):.1f}%")
    print(f"  • gsc_impr_14d     {(render_sparkline(im_d[-14:], width=14) or '—'):<14s} {st_i['arrow']} {st_i['slope']:+6.1f}/d | river_t+1={_river_next_day(im_d[-14:]):6.1f}")
    print(f"  • gsc_clicks_14d   {(render_sparkline(cl_d[-14:], width=14) or '—'):<14s} {st_c['arrow']} {st_c['slope']:+6.2f}/d | river_t+1={_river_next_day(cl_d[-14:]):6.2f}")
    wh, kw_impr = _wire_human_by_path(_fetch_honeybot_referrals(days=max(28, days), limit=80, force_refresh=False)), Counter()
    print("\n## 1. Top Portal-Intercepted Pages (High GSC Impressions vs. GSC Clicks & First-Party Wire Referrals)")
    for idx, (p_s, im_n, cl_n, ctr_p, pos_f) in enumerate((snap.get("pages") or [])[:top_k], 1):
        kws = _match_path_keywords(p_s, slug_map)
        for k in (x for x in kws if not _is_internal_artifact(x)):
            kw_impr[k] += max(0, int(im_n) - int(cl_n))
        print(f"  {idx:2d}. impr={int(im_n):5d} | gsc_clk={int(cl_n):3d} ({float(ctr_p):4.1f}%) | pos={float(pos_f):4.1f} | wire_hum={wh[_norm_site_path(p_s)]:3d} | mikelev.in{p_s} -> ({', '.join(kws[:3]) or 'surface'})")
    if kw_impr:
        print("\n## 2. Unclicked Shard-Topic Demand (Markov Priority Boost Candidates)")
        for k, gap_n in kw_impr.most_common(min(6, top_k)):
            print(f"  • [unclicked_impr={gap_n:5d}] {k}")
    if snap.get("queries"):
        print("\n## 3. Striking-Distance & Rising GSC Queries (Prior 14d -> Recent 14d)")
        for q_s, im_t, cl_t, pos_f, im0, im1, cl0, cl1, bp in (snap.get("queries") or [])[:top_k]:
            print(f"  • [pos={float(pos_f):4.1f} | impr {int(im0):3d}->{int(im1):3d} (Σ{int(im_t):4d}), clk {int(cl0)}->{int(cl1)}] \"{q_s}\" => mikelev.in{bp}")
    if "ai_total_impr" in snap:
        ai_i, ai_c, mm_i = int(snap.get("ai_total_impr") or 0), int(snap.get("ai_total_clicks") or 0), int(snap.get("mm_total_impr") or 0)
        cr_n, fd_n = len(snap.get("creator_profiles") or []), len(snap.get("fleet_doors") or [])
        print(f"\n## 4. Positionless Google AI Overviews (scope=generativeAi: {ai_i:,} impr, {ai_c} clk | serp={max(0, tot_i - ai_i):,} | mm={mm_i} | doors={fd_n}, creators={cr_n})")
        for p_s, a_im, a_cl, a_ctr in (snap.get("ai_pages") or [])[:min(8, top_k)]:
            kws = ", ".join(_match_path_keywords(p_s, slug_map)[:3]) or "surface"
            print(f"  • [ai_impr={int(a_im):4d}, clk={int(a_cl):2d} ({float(a_ctr):4.1f}%), pos= n/a, wire_hum={wh[_norm_site_path(p_s)]:3d}] mikelev.in{p_s} -> ({kws})")
    return 0


def _print_cross_lane_diff(records: list[dict], targets_list: list[dict], top_k: int = 5) -> None:
    lanes = {t["alias"]: t.get("lane", "public") for t in targets_list}
    if len(set(lanes.values())) < 2:
        return
    pub_c, priv_c, labels = Counter(), Counter(), {}
    for r in records:
        bucket = priv_c if lanes.get(r["alias"]) == "private" else pub_c
        for k in dict.fromkeys(r["kws"]):
            if not _is_internal_artifact(k):
                low = k.lower()
                labels.setdefault(low, k)
                bucket[low] += 1
    shared = sorted(
        ((min(priv_c[k], pub_c[k]), priv_c[k] + pub_c[k], priv_c[k], pub_c[k], labels[k]) for k in priv_c if pub_c[k] > 0),
        reverse=True,
    )
    priv_only = sorted(((cnt, labels[k]) for k, cnt in priv_c.items() if cnt >= 2 and pub_c[k] == 0), reverse=True)
    print("\n## 6. Cross-Lane Topic Differential (Private <-> Public)")
    for _, _, pr_n, pu_n, lbl in shared[:top_k]:
        print(f"  • [bridge     | priv={pr_n:3d}, pub={pu_n:4d}] {lbl}")
    for pr_n, lbl in priv_only[:top_k]:
        print(f"  • [air-gapped | priv={pr_n:3d}, pub=   0] {lbl}")


def analyze_corpus_shards(target_spec: str = "1", top_k: int = 5) -> int:
    try:
        targets_list = _resolve_targets(target_spec)
    except ValueError as exc:
        print(f"❌ markov: {exc}", file=sys.stderr)
        return 1
    multi = len(targets_list) > 1
    target_name = targets_list[0]["name"] if not multi else f"{', '.join(t['alias'] for t in targets_list)} ({len(targets_list)} blogs)"
    context_dir = ", ".join(str(t["posts_dir"]) for t in targets_list)

    fm_cache = {}
    fm_cache_file = CONFIG_DIR / "fm_cache.json"
    if fm_cache_file.is_file():
        try:
            fm_cache = json.loads(fm_cache_file.read_text(encoding="utf-8"))
        except Exception:
            fm_cache = {}

    token_cache = {}
    token_cache_file = CONFIG_DIR / "token_cache.json"
    if token_cache_file.is_file():
        try:
            token_cache = json.loads(token_cache_file.read_text(encoding="utf-8"))
        except Exception:
            token_cache = {}

    records = []
    def _push_rec(m_obj, mf: Path, alias: str, kws: list[str], subs: list[str], fb_ord: int = 0) -> None:
        if not kws and not subs:
            return
        mp = str(mf)
        so = int(fm_cache[mp][1] or 0) if (mp in fm_cache and len(fm_cache[mp]) >= 2) else fb_ord
        tok = int(token_cache[mp][1] or 0) if (mp in token_cache and len(token_cache[mp]) >= 2) else (max(1, mf.stat().st_size // 4) if mf.is_file() else 0)
        records.append({"stem": mf.stem, "date": m_obj.group(1), "slug": m_obj.group(2), "md_path": mf, "alias": alias, "sort_order": so, "tokens": tok, "kws": kws, "subs": subs, "lead": kws[0] if kws else subs[0]})
    for t_cfg in targets_list:
        p_dir, c_dir, seen = t_cfg["posts_dir"], t_cfg["posts_dir"] / "_context", set()
        for jf in (c_dir.glob("*.json") if c_dir.is_dir() else ()):
            m = _DATED_STEM_RE.match(jf.stem)
            if m:
                seen.add(jf.stem)
                try:
                    data = json.loads(jf.read_text(encoding="utf-8"))
                    _push_rec(m, p_dir / f"{jf.stem}.md", t_cfg["alias"], [_norm_topic(k) for k in (data.get("kw") or []) if _norm_topic(k)], [_norm_topic(s) for s in (data.get("sub") or []) if _norm_topic(s)])
                except Exception:
                    continue
        for mf in (p_dir.glob("*.md") if p_dir.is_dir() else ()):
            m = _DATED_STEM_RE.match(mf.stem)
            if m and mf.stem not in seen:
                kws, fm_ord = _read_md_fallback_topics(mf)
                _push_rec(m, mf, t_cfg["alias"], kws, [], fm_ord)

    outlines = [str(t["posts_dir"].parent / "OUTLINE.md") for t in targets_list if (t["posts_dir"].parent / "OUTLINE.md").is_file()]
    if not records:
        if outlines:
            print(f"# 🎲 MARKOV & RIVER ONLINE COMPASS — {target_name} (0 shards — outline seeded)")
            print(f"# 🗺️  Track Outline: {', '.join(outlines)}")
            print("  • (Seeded creative track — publish post #1 to activate Markov transitions)")
            return 0
        print(f"⚠️ markov: 0 valid shards in {context_dir}", file=sys.stderr)
        return 1

    records.sort(key=lambda r: (r["date"], r["sort_order"], r["stem"]))

    trans_1: dict[str, Counter] = defaultdict(Counter)
    trans_2: dict[tuple[str, str], Counter] = defaultdict(Counter)
    topic_counts: Counter = Counter()
    last_seen_idx: dict[str, int] = {}

    ewma_tokens = stats.EWMean(fading_factor=0.2)
    token_drift = drift.ADWIN()
    drift_events = 0

    for idx, rec in enumerate(records):
        if rec["tokens"] > 0:
            ewma_tokens.update(rec["tokens"])
            token_drift.update(rec["tokens"])
            if token_drift.drift_detected:
                drift_events += 1
        for k in rec["kws"]:
            topic_counts[k] += 1
            last_seen_idx[k] = idx
        # Intra-article keyword chain
        for i in range(len(rec["kws"]) - 1):
            a, b = rec["kws"][i], rec["kws"][i + 1]
            if a.lower() != b.lower():
                trans_1[a][b] += 1
        # Inter-article lead transition
        if idx > 0:
            prev_kws = records[idx - 1]["kws"]
            cur_kws = rec["kws"]
            for a in prev_kws[:2]:
                for b in cur_kws[:2]:
                    if a.lower() != b.lower():
                        trans_1[a][b] += 2
            if idx > 1:
                p2 = records[idx - 2]["lead"]
                p1 = records[idx - 1]["lead"]
                c0 = rec["lead"]
                if len({p2.lower(), p1.lower(), c0.lower()}) == 3:
                    trans_2[(p2, p1)][c0] += 1

    if len(records) > 30:
        recent_window, prior_window, min_rcnt = records[-30:], records[-120:-30], 2
    elif len(records) >= 4:
        half = len(records) // 2
        recent_window, prior_window, min_rcnt = records[half:], records[:half], (2 if len(records) - half >= 6 else 1)
    else:
        recent_window, prior_window, min_rcnt = records, [], 1
    recent_counts = Counter(k for r in recent_window for k in r["kws"])
    prior_counts = Counter(k for r in prior_window for k in r["kws"])
    r_len = max(1, len(recent_window))
    p_len = max(1, len(prior_window))

    momentum = []
    for topic, r_cnt in recent_counts.items():
        if r_cnt < min_rcnt or _is_internal_artifact(topic):
            continue
        r_rate = r_cnt / r_len
        p_rate = prior_counts.get(topic, 0) / p_len
        lift = (r_rate - p_rate) / max(0.01, p_rate)
        momentum.append((lift, r_cnt, topic))
    momentum.sort(reverse=True)

    total_recs = len(records)
    last_3 = records[-3:]
    cur_rec = records[-1]
    prev_rec = records[-2] if total_recs >= 2 else cur_rec
    raw_pool = list(dict.fromkeys([*cur_rec["kws"], *cur_rec["subs"]]))
    connected = [k for k in raw_pool if topic_counts[k] >= 2 and len(trans_1.get(k, ())) > 0]
    cur_states = (connected + [k for k in raw_pool if k not in connected])[:4]

    echo_pool = raw_pool[:6]
    # Aggregate 1st-order predictions with Dirichlet prior smoothing + recurrent-state floor
    min_topic_hits = 2 if total_recs >= 6 else 1
    raw_next: Counter = Counter()
    for st in cur_states:
        row = trans_1.get(st, Counter())
        row_total = sum(row.values())
        if row_total > 0:
            denom = row_total + 8.0
            for target_st, cnt in row.items():
                if topic_counts[target_st] >= min_topic_hits and not _is_state_echo(target_st, echo_pool) and not _is_internal_artifact(target_st):
                    raw_next[target_st] += cnt / denom

    pub_doms = _target_public_domains(targets_list)
    slug_map = {r["slug"].lower(): r for r in records}
    ext = _fetch_honeybot_referrals(days=30, limit=max(25, top_k * 5), force_refresh=False) if pub_doms else {}
    gsc_c = _load_gsc_portal_cache() if "mikelev.in" in pub_doms else {}
    yt_snap = summarize_ytlog_cybernetics(max_events=top_k)
    demand_mults = _topic_demand_boosts(slug_map, ext, gsc_c, yt=yt_snap, id_slugs=_resolve_story_id_slugs(records, (yt_snap.get("story_ear_min") or {}).keys())) if pub_doms else {}
    n_docs = max(4.0, float(total_recs))
    idf_denom = math.log(2.0 + n_docs)
    next_candidates: Counter = Counter({
        t_st: r_sc * (math.log(1.0 + n_docs / (1.0 + topic_counts[t_st])) / idf_denom) * math.sqrt(demand_mults.get(t_st, 1.0))
        for t_st, r_sc in raw_next.items()
    })
    # HitTail "Step Into Traffic" Bridges: connected to current state, demand-weighted,
    # not visited in the last 8 articles
    bridges = []
    for target_st, score in raw_next.items():
        age = (total_recs - 1) - last_seen_idx.get(target_st, 0)
        if age >= 8 and topic_counts[target_st] >= 3:
            d_mult = demand_mults.get(target_st, 1.0)
            bridge_score = score * math.log2(1 + topic_counts[target_st]) * min(3.0, age / 10.0) * d_mult
            bridges.append((bridge_score, d_mult, age, topic_counts[target_st], target_st))
    bridges.sort(reverse=True)

    print(f"# 🎲 MARKOV & RIVER ONLINE COMPASS — {target_name} ({total_recs:,} shards)")
    print(
        f"# 🌊 River Token EWMA: {int(ewma_tokens.get() or 0):,} tok/post | "
        f"ADWIN Regime Shifts: {drift_events} | Unique States: {len(topic_counts):,}"
    )
    outlines = [str(t["posts_dir"].parent / "OUTLINE.md") for t in targets_list if (t["posts_dir"].parent / "OUTLINE.md").is_file()]
    if outlines:
        print(f"# 🗺️  Track Outline: {', '.join(outlines)}")
    print("\n## 1. Current Trajectory (Last 3 Balls Thrown)")
    for r in last_3:
        kw_preview = ", ".join(r["kws"][:4])
        tag_s = f" | {r['alias']}" if multi else ""
        print(f"  • [{r['date']} #{r['sort_order']}{tag_s}] {r['slug']} -> ({kw_preview})")

    print(f"\n## 2. Markov Next-State Predictions P(S_t+1 | S_t in {{{', '.join(cur_states)}}})")
    top_next = next_candidates.most_common(top_k)
    norm_sum = sum(v for _, v in top_next) or 1.0
    for st, raw_p in top_next:
        pct = (raw_p / norm_sum) * 100.0
        ent = _shannon_entropy(trans_1[st])
        p_s = f", pull={demand_mults[st]:.2f}x" if demand_mults.get(st, 1.0) > 1.05 else ""
        print(f"  • {pct:5.1f}% -> {st:<28s} (corpus_hits={topic_counts[st]}, H={ent:.2f} bits{p_s})")

    pair_key = (prev_rec["lead"], cur_rec["lead"])
    if pair_key in trans_2:
        p2_top = trans_2[pair_key].most_common(3)
        p2_str = ", ".join(f"{k} ({v})" for k, v in p2_top)
        print(f"  • 2nd-Order Chain [{pair_key[0]} -> {pair_key[1]}] => {p2_str}")

    print("\n## 3. HitTail 'Step Into Traffic' Bridges (Connected + Unvisited >= 8 Turns, Demand-Weighted)")
    if bridges:
        for b_score, d_mult, age, hits, st in bridges[:top_k]:
            d_tag = f" | pull={d_mult:4.2f}x" if d_mult > 1.0 else ""
            print(f"  • [lift={b_score:4.2f}{d_tag} | idle={age:3d} turns | hits={hits:3d}] {st}")
    else:
        print("  • (All immediate neighbor states visited within last 8 turns)")

    win_n = len(recent_window)
    print(f"\n## 4. River Streaming Momentum Surge (Last {30 if len(records) > 30 else win_n} vs. Baseline)")
    for lift, r_cnt, topic in momentum[:top_k]:
        print(f"  • [+{lift:5.1f}x surge | {r_cnt:2d}/{win_n} recent posts] {topic}")

    if not pub_doms:
        print("\n## 5. Post-GSC HitTail External Demand & Shard Intent (local/air-gapped)")
        print("  • (Local-only target — external Honeybot wire referrals omitted by design)")
    else:
        dem_rows = [row for row in (ext.get("demand") or []) if str(row[1] or "").lower().rstrip(".").removeprefix("www.") in pub_doms]
        print(f"\n## 5. Post-GSC HitTail External Demand & Shard Intent (30d | {ext.get('status', 'offline')})")
        if dem_rows:
            for apex, dom, path_s, hits, hum, ips, _ in dem_rows[:top_k]:
                kws = ", ".join(_match_path_keywords(path_s, slug_map)) or "non-post surface"
                print(f"  • [{apex:<16s} | N={hits:3d}, P={ips:2d} IPs] {dom}{path_s} -> ({kws})")
        elif ext.get("status") == "sync_pending":
            print("  • (Honeybot referrer_radar sync pending — run ytreboot to backfill honeybot.db)")
        else:
            print(f"  • (No external human referrals in window; source={ext.get('status', 'offline')})")
        if "mikelev.in" in pub_doms:
            _print_gsc_portal_subblock(ext, slug_map, top_k=min(3, top_k))
        if z_line := format_archive_dl_line(ext):
            print(z_line)
        for wd_line in _format_wire_demand_lines(ext):
            print(wd_line)
    if not multi and str(targets_list[0].get("key") or "") == "1":
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            c_tmp = MARKOV_COMPASS_CACHE_FILE.with_suffix(".tmp")
            c_tmp.write_text(json.dumps({
                "updated_at": round(time.time(), 1),
                "shards": total_recs,
                "next_top": [[st, round((rp / norm_sum) * 100.0, 1), round(demand_mults.get(st, 1.0), 2)] for st, rp in top_next[:3]],
                "bridges_top": [[st, round(bs, 2), round(dm, 2), int(ag)] for bs, dm, ag, _, st in bridges[:3]],
                "surges_top": [[tp, round(lf, 1), int(rc), int(win_n)] for lf, rc, tp in momentum[:3]],
                "ear_min": round(float(yt_snap.get("ear_min") or 0.0), 1),
            }), encoding="utf-8")
            c_tmp.replace(MARKOV_COMPASS_CACHE_FILE)
        except Exception:
            pass
    _print_cross_lane_diff(records, targets_list, top_k=top_k)
    yt_sec = 7 if len({t.get("lane", "public") for t in targets_list}) >= 2 else 6
    _print_ytlog_section(sec_num=yt_sec, top_k=top_k, yt_snap=yt_snap)
    return 0


def run_referral_radar(target_spec: str = "1", days: int = 30, top_k: int = 15, links_only: bool = False, ai_only: bool = False, social_only: bool = False, by_domain: bool = False) -> int:
    try:
        targets_list = _resolve_targets(target_spec)
    except ValueError as exc:
        print(f"❌ markov: {exc}", file=sys.stderr)
        return 1
    if not _target_public_domains(targets_list):
        print(f"# 📡 HONEYBOT POST-GSC REFERRAL RADAR ({targets_list[0]['name']} — local/air-gapped target)")
        return 0
    posts_dir, slug_map = targets_list[0]["posts_dir"], {}
    ctx_dir = posts_dir / "_context"
    if ctx_dir.is_dir():
        for jf in ctx_dir.glob("*.json"):
            m = _DATED_STEM_RE.match(jf.stem)
            if m:
                try:
                    d = json.loads(jf.read_text(encoding="utf-8"))
                    slug_map[m.group(2).lower()] = {"kws": [_norm_topic(k) for k in (d.get("kw") or []) if _norm_topic(k)]}
                except Exception:
                    pass
    bkt = "ai" if ai_only else ("social" if social_only else ("links" if links_only else "all"))
    snap = _fetch_honeybot_referrals(days=days, limit=top_k, force_refresh=True, bucket=bkt)
    obs = snap.get("obs_days", days)
    if bkt in ("ai", "links", "social") or by_domain:
        tag = "🤖 HONEYBOT SEARCH & AI" if bkt == "ai" else ("📱 HONEYBOT SOCIAL PLATFORMS" if bkt == "social" else ("🔗 HONEYBOT CLICKABLE WEB" if bkt == "links" else "📡 HONEYBOT EXTERNAL"))
        if by_domain:
            doms = snap.get("domains") or []
            print(f"# {tag} DOMAIN ROLLUP ({days}d, obs={obs}d | status={snap.get('status')} | domains={snap.get('bucket_domains', 0)} | edges={snap.get('bucket_edges', 0)} | hits={snap.get('bucket_hits', 0)})")
            for idx, (ap, hits, hum, ips, urls, a_days, _, top_t, top_u, r_all, r_7, dv) in enumerate(doms, 1):
                lead = f"{top_u} => {top_t}" if bkt == "links" and top_u != ap else top_t
                dv_s = f"[{dv:+.2f}/d]"
                print(f"  {idx:2d}. {ap:<18s} | N={hits:4d}, P={ips:3d} IPs, hum={hum:4d} | urls={urls:3d}, days={a_days:2d} | {r_all:5.2f}/d, 7d={r_7:5.2f}/d {dv_s:>10s} | top: {lead}")
            if not doms:
                print(f"  • (No {bkt} domain referrals in window)")
            return 0
        edges = snap.get("edges") or []
        print(f"# {tag} REFERRAL VELOCITY ({days}d, obs={obs}d | status={snap.get('status')} | edges={snap.get('bucket_edges', 0)} | hits={snap.get('bucket_hits', 0)})")
        for idx, (src, _, dom, path_s, hits, hum, ips, _, _, f_seen, r_all, r_7, dv) in enumerate(edges, 1):
            kws = _match_path_keywords(path_s, slug_map)
            kw_str = f" -> ({', '.join(kws)})" if kws else ""
            dv_s = f"[{dv:+.2f}/d]"
            print(f"  {idx:2d}. [{f_seen[:10]}] | N={hits:4d}, P={ips:3d} IPs, hum={hum:4d} | {r_all:5.2f}/d, 7d={r_7:5.2f}/d {dv_s:>10s} | {src:<18s} => {dom}{path_s}{kw_str}")
        if not edges:
            print(f"  • (No {bkt} referrals in window)")
        return 0
    print(f"# 📡 HONEYBOT POST-GSC REFERRAL RADAR ({days}d | status={snap.get('status')} | unique_edges={snap.get('total_edges', 0)})")
    for idx, (apex, dom, path_s, hits, hum, ips, f_seen, f_ref) in enumerate(snap.get("radar") or [], 1):
        kws = _match_path_keywords(path_s, slug_map)
        kw_str = f" -> ({', '.join(kws)})" if kws else ""
        print(f"  {idx:2d}. [{f_seen}] {apex:<16s} => {dom}{path_s} (N={hits}, P={ips} IPs, hum={hum}) via {f_ref}{kw_str}")
    if not snap.get("radar"):
        print("  • (Run ytreboot to deploy remotes/honeybot/scripts/db.py and backfill live Honeybot radar)")
    return 0


def _parse_series_lines(lines: list[str]) -> tuple[bool, list]:
    """Detect whether input lines represent a numeric series or categorical states."""
    numeric_vals = []
    categorical_vals = []
    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        parts = [p.strip() for p in re.split(r"[,\t ]+", s) if p.strip()]
        if not parts:
            continue
        last_tok = parts[-1]
        if _FLOAT_TOKEN_RE.match(last_tok):
            numeric_vals.append((parts[0] if len(parts) > 1 else str(len(numeric_vals) + 1), float(last_tok)))
        categorical_vals.append(s if len(parts) == 1 else parts[-1])
    if len(numeric_vals) >= max(4, int(0.75 * len(categorical_vals))) and len(numeric_vals) >= 4:
        return True, numeric_vals
    return False, categorical_vals


def analyze_generic_series(lines: list[str], label: str = "stdin", top_k: int = 5) -> int:
    is_num, items = _parse_series_lines(lines)
    if len(items) < 3:
        print(f"⚠️ markov: need at least 3 observations in {label} (got {len(items)})", file=sys.stderr)
        return 1

    if is_num:
        model = preprocessing.StandardScaler() | linear_model.LinearRegression(
            optimizer=optim.SGD(0.01)
        )
        ewma = stats.EWMean(fading_factor=0.3)
        delta_var = stats.Var()
        adwin = drift.ADWIN()

        regimes = []
        drifts = []
        preds = []
        for idx, (ts_label, val) in enumerate(items):
            if idx > 0:
                prev_val = items[idx - 1][1]
                delta = val - prev_val
                delta_var.update(delta)
                std = math.sqrt(max(1e-9, delta_var.get() or 1.0))
                if delta > 0.75 * std:
                    reg = "SURGE_UP"
                elif delta > 0.15 * std:
                    reg = "UP"
                elif delta < -0.75 * std:
                    reg = "DROP_DOWN"
                elif delta < -0.15 * std:
                    reg = "DOWN"
                else:
                    reg = "FLAT"
                regimes.append(reg)
                x_feat = {"t": float(idx), "prev": prev_val, "ewma": float(ewma.get() or prev_val)}
                preds.append(model.predict_one(x_feat))
                model.learn_one(x_feat, val)
            ewma.update(val)
            adwin.update(val)
            if adwin.drift_detected:
                drifts.append(ts_label)

        trans_1: dict[str, Counter] = defaultdict(Counter)
        trans_2: dict[tuple[str, str], Counter] = defaultdict(Counter)
        for i in range(len(regimes) - 1):
            trans_1[regimes[i]][regimes[i + 1]] += 1
            if i > 0:
                trans_2[(regimes[i - 1], regimes[i])][regimes[i + 1]] += 1

        last_label, last_val = items[-1]
        cur_reg = regimes[-1]
        prev_reg = regimes[-2] if len(regimes) >= 2 else cur_reg
        next_x = {"t": float(len(items)), "prev": last_val, "ewma": float(ewma.get() or last_val)}
        next_pred = model.predict_one(next_x)

        print(f"# 📈 MARKOV & RIVER NUMERIC SERIES LENS — {label} ({len(items)} steps)")
        print(
            f"# Latest: {last_val:.4g} (@{last_label}) | Regime: {prev_reg} -> {cur_reg} | "
            f"EWMA: {(ewma.get() or last_val):.4g} | River Next Forecast: {next_pred:.4g} | "
            f"ADWIN Drifts: {len(drifts)}"
        )
        row = trans_1.get(cur_reg, Counter())
        tot = sum(row.values()) or 1
        print(f"\n## 1. 1st-Order Regime Transition P(R_t+1 | R_t = {cur_reg})")
        for r_state, cnt in row.most_common(top_k):
            print(f"  • {(cnt / tot) * 100:5.1f}% -> {r_state:<12s} (n={cnt})")
        pair = (prev_reg, cur_reg)
        if pair in trans_2:
            r2 = trans_2[pair]
            t2 = sum(r2.values()) or 1
            dist_str = ", ".join(f"{k}: {(v / t2) * 100:.0f}%" for k, v in r2.most_common(3))
            print(f"  • 2nd-Order [{pair[0]} -> {pair[1]}] => {dist_str}")
        return 0

    # Categorical / Discrete State Sequence
    trans_1 = defaultdict(Counter)
    trans_2 = defaultdict(Counter)
    for i in range(len(items) - 1):
        trans_1[items[i]][items[i + 1]] += 1
        if i > 0:
            trans_2[(items[i - 1], items[i])][items[i + 1]] += 1

    cur_st = items[-1]
    prev_st = items[-2]
    row = trans_1.get(cur_st, Counter())
    tot = sum(row.values()) or 1
    print(f"# 🔗 MARKOV DISCRETE STATE LENS — {label} ({len(items)} events, {len(set(items))} unique)")
    print(f"# Current Tail: {prev_st} -> {cur_st} | Transition Entropy H={_shannon_entropy(row):.2f} bits")
    for st, cnt in row.most_common(top_k):
        print(f"  • {(cnt / tot) * 100:5.1f}% -> {st} (n={cnt})")
    return 0


_REMOTE_FUNNEL_PY = r"""
import datetime, json, sqlite3, sys
days = max(2, int(sys.argv[1]))
db_p = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else "/home/mike/www/mikelev.in/honeybot.db"
conn = sqlite3.connect(f"file:{db_p}?mode=ro", uri=True)
end_d = datetime.date.today()
span = [(end_d - datetime.timedelta(days=days - 1 - i)).isoformat() for i in range(days)]
d0, d1, idx_m = span[0], span[-1], {d: i for i, d in enumerate(span)}
tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
_VALID_DOORS = {"mikelev.in", "pipulate.com", "pipulate.org", "npvg.org", "lpvg.org", "qamy.ai", "levinix.org", "levinix.com", "levinux.com", "sunpug.io", "guerillatech.com", "rfc9110.org", "rfc9110.com", "rfc9110.io", "rfc9111.io", "rfc9111.com", "rfc9111.org", "mike-levin.com", "mikelevinseo.com"}
metrics, doors, trans, post_trans = {}, {}, [], []
def _clean_door(dom):
    h = str(dom or "").strip().lower().split(":", 1)[0].rstrip(".").removeprefix("www.")
    return h if h in _VALID_DOORS else ""
def _bump(k, dy, n_v, p_v):
    if str(dy) in idx_m:
        a = metrics.setdefault(k, [[0, 0] for _ in range(days)])[idx_m[str(dy)]]
        a[0], a[1] = a[0] + int(n_v or 0), a[1] + int(p_v or 0)
def _door(dom, kind, dy, n_v, p_v):
    if dom and str(dy) in idx_m:
        r = doors.setdefault(dom, {x: [0] * days for x in ("air_n", "air_p", "exe_n", "exe_p")})
        r[f"{kind}_n"][idx_m[str(dy)]] += int(n_v or 0)
        r[f"{kind}_p"][idx_m[str(dy)]] += int(p_v or 0)
has_dm = "daily_metrics" in tbls and (conn.execute("SELECT COUNT(*) FROM daily_metrics").fetchone() or [0])[0] > 0
if has_dm:
    dm_cols = {r[1] for r in conn.execute("PRAGMA table_info(daily_metrics)").fetchall()}
    p_col = "unique_ips" if "unique_ips" in dm_cols else "count"
    for m, dm, dy, c, u in conn.execute(f"SELECT metric, dim, day, count, {p_col} FROM daily_metrics WHERE day BETWEEN ? AND ?", (d0, d1)):
        if m in ("curl_airlock", "curl_exec"):
            cd = _clean_door(dm)
            if cd:
                _bump(m, dy, c, u)
                _door(cd, "air" if m == "curl_airlock" else "exe", dy, c, u)
        else:
            _bump(m, dy, c, u)
    if "daily_transitions" in tbls:
        trans = [[f, t, int(c)] for f, t, c in conn.execute("SELECT from_state, to_state, SUM(count) FROM daily_transitions WHERE day BETWEEN ? AND ? AND from_state NOT LIKE 'post:%' GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 20", (d0, d1))]
        post_trans = [[f, t, int(c)] for f, t, c in conn.execute("SELECT from_state, to_state, SUM(count) FROM daily_transitions WHERE day BETWEEN ? AND ? AND from_state LIKE 'post:%' GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 10", (d0, d1))]
    dm_td = {r[0] for r in conn.execute("SELECT DISTINCT day FROM daily_metrics WHERE metric = 'tip_click' AND day BETWEEN ? AND ?", (d0, d1))}
    if {"daily_logs", "paths", "ips", "user_agents"} <= tbls:
        import re as _re
        ip_p = {
            f"{r[0]}:{r[1]}": (int(r[2] or 0), int(r[3] or 0), int(r[4] or 0))
            for r in conn.execute(
                "SELECT l.date, l.ip_id, COUNT(DISTINCT l.path_id), "
                "COUNT(DISTINCT CASE WHEN l.status BETWEEN 200 AND 299 AND p.value NOT LIKE '/tip%' AND p.value NOT LIKE '/patronage%' AND lower(p.value) NOT LIKE '%.md%' AND lower(p.value) NOT LIKE '%src=llms.txt%' AND lower(p.value) NOT LIKE '%src=link+rel%' AND p.value NOT LIKE '/assets/%' AND p.value NOT IN ('/robots.txt', '/llms.txt', '/feed.xml', '/favicon.ico') AND p.value NOT LIKE '%.xml%' AND p.value NOT LIKE '%.json%' AND p.value NOT LIKE '%.txt%' THEN l.path_id END), "
                "SUM(CASE WHEN lower(p.value) LIKE '%.md%' OR lower(p.value) LIKE '%src=llms.txt%' OR lower(p.value) LIKE '%src=link+rel%' THEN 1 ELSE 0 END) "
                "FROM daily_logs l JOIN paths p ON l.path_id = p.id WHERE l.date BETWEEN ? AND ? AND l.ip_id IN (SELECT DISTINCT l2.ip_id FROM daily_logs l2 JOIN paths p2 ON l2.path_id = p2.id WHERE l2.date BETWEEN ? AND ? AND (p2.value = '/tip' OR p2.value = '/tip/' OR p2.value LIKE '/tip?%' OR p2.value LIKE '/tip/%')) GROUP BY l.date, l.ip_id",
                (d0, d1, d0, d1),
            )
        }
        rf_ok = {f"{r[0]}:{r[1]}:{r[2]}" for r in conn.execute("SELECT t.date, t.ip_id, t.path_id FROM telemetry t JOIN paths p ON t.path_id = p.id JOIN referrers r ON t.referrer_id = r.id WHERE t.date BETWEEN ? AND ? AND (p.value = '/tip' OR p.value = '/tip/' OR p.value LIKE '/tip?%' OR p.value LIKE '/tip/%') AND (lower(r.value) LIKE 'http://%' OR lower(r.value) LIKE 'https://%')", (d0, d1))} if {"telemetry", "referrers"} <= tbls else set()
        trw = conn.execute("SELECT l.date, i.value, ua.value, p.value, l.count, l.ip_id, l.path_id FROM daily_logs l JOIN paths p ON l.path_id = p.id JOIN ips i ON l.ip_id = i.id JOIN user_agents ua ON l.ua_id = ua.id WHERE l.date BETWEEN ? AND ? AND l.status BETWEEN 301 AND 308 AND (p.value = '/tip' OR p.value = '/tip/' OR p.value LIKE '/tip?%' OR p.value LIKE '/tip/%') AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%'", (d0, d1)).fetchall()
        ns_m, okt, dy_n, dy_ip = {}, [], {}, {}
        for dy, ipv, uav, pv, cv, ipi, pid in trw:
            dip, pvs = f"{dy}:{ipi}", str(pv or "")
            tot_p, html_p, md_p = ip_p.get(dip, (0, 0, 0))
            cp = pvs.split("?", 1)[0].rstrip("/") or "/"
            sk = "coin" if cp == "/tip" else (cp[5:].strip("/").split("/", 1)[0] or "coin").lower()[:40]
            m_rf = _re.search(r"(?:^|[?&])ref=([A-Za-z0-9_+-]+)", pvs)
            rf_v = m_rf.group(1).lower() if m_rf else ""
            art_k = sk if sk.isdigit() else (rf_v if rf_v.isdigit() else "")
            has_prov = (f"{dy}:{ipi}:{pid}" in rf_ok) or bool(_re.search(r"(?:^|[?&])(?:src|tag|utm_source)=[A-Za-z0-9_+-]+", pvs) or (rf_v and not rf_v.isdigit())) or (1 <= html_p <= 12)
            if str(dy) in dm_td or tot_p > 15 or md_p > 0 or not has_prov or not str(uav or "").startswith("Mozilla/5.0 ") or "HeadlessChrome" in str(uav) or any(b in str(uav).lower() for b in ("bot", "spider", "crawler", "scraper", "inspectiontool", "nexus 5x")):
                continue
            n16 = ".".join(str(ipv).split(".")[:2]) if str(ipv).count(".") == 3 else str(ipv)[:19]
            if art_k:
                ns_m.setdefault(n16, set()).add(art_k)
            okt.append((str(dy), art_k, n16, int(cv or 0), int(ipi)))
        for dy, art_k, n16, cv, ipi in okt:
            if not art_k or len(ns_m.get(n16, ())) <= 1:
                dy_n[dy] = dy_n.get(dy, 0) + cv
                dy_ip.setdefault(dy, set()).add(ipi)
        for dy, cnt_t in dy_n.items():
            _bump("tip_click", dy, cnt_t, len(dy_ip.get(dy, ())))
    mode = "live_metrics"
else:
    if "pirate_logs" in tbls:
        [_bump("ids_pirate", dy, c, u) for dy, c, u in conn.execute("SELECT date, SUM(count), COUNT(DISTINCT ip_id) FROM pirate_logs WHERE date BETWEEN ? AND ? GROUP BY date", (d0, d1))]
    if "telemetry" in tbls:
        [_bump("md_negotiated", dy, c, u) for dy, c, u in conn.execute("SELECT t.date, SUM(t.count), COUNT(DISTINCT t.ip_id) FROM telemetry t JOIN ips i ON t.ip_id = i.id WHERE t.served_md = 1 AND t.date BETWEEN ? AND ? AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%' GROUP BY t.date", (d0, d1))]
    if "daily_logs" in tbls:
        [_bump(m, dy, c, u) for m, dy, c, u in conn.execute("SELECT CASE WHEN p.value IN ('/brain.zip', '/book.zip') THEN 'archive_dl' ELSE 'social_out' END, l.date, SUM(l.count), COUNT(DISTINCT l.ip_id) FROM daily_logs l JOIN paths p ON l.path_id = p.id JOIN ips i ON l.ip_id = i.id WHERE l.date BETWEEN ? AND ? AND ((p.value IN ('/brain.zip', '/book.zip') AND l.status BETWEEN 200 AND 299) OR ((p.value IN ('/discord', '/discord/', '/live', '/live/') OR p.value LIKE '/discord?%' OR p.value LIKE '/live?%' OR p.value LIKE '/go/%') AND l.status BETWEEN 200 AND 399)) AND i.value NOT LIKE '127.%' AND i.value NOT LIKE '10.%' AND i.value NOT LIKE '192.168.%' GROUP BY 1, 2", (d0, d1))]
    if "domain_daily_logs" in tbls:
        for knd, dom, dy, c, u in conn.execute("SELECT CASE WHEN p.value IN ('/', '/install.sh') THEN 'air' ELSE 'exe' END, d.value, ddl.date, SUM(ddl.count), COUNT(DISTINCT ddl.ua_id) FROM domain_daily_logs ddl JOIN domains d ON ddl.domain_id = d.id JOIN paths p ON ddl.path_id = p.id JOIN user_agents ua ON ddl.ua_id = ua.id WHERE ddl.date BETWEEN ? AND ? AND ddl.status BETWEEN 200 AND 299 AND ((p.value IN ('/', '/install.sh') AND (ua.value LIKE 'curl/%' OR ua.value LIKE 'Wget/%')) OR ((p.value IN ('/manifest.txt', '/key.rot') OR p.value LIKE '%src=install%') AND lower(ua.value) NOT LIKE '%bot%')) GROUP BY 1, 2, 3", (d0, d1)):
            cd = _clean_door(dom)
            if cd:
                _bump("curl_airlock" if knd == "air" else "curl_exec", dy, c, u)
                _door(cd, knd, dy, c, u)
    if "referrer_daily_logs" in tbls:
        [_bump(m, dy, c, u) for m, dy, c, u in conn.execute("SELECT CASE WHEN ref_apex IN ('youtube.com', 'youtu.be') THEN 'yt_referral_human' ELSE 'social_in' END, date, SUM(human_count), SUM(unique_ips) FROM referrer_daily_logs WHERE date BETWEEN ? AND ? AND human_count > 0 AND ref_apex IN ('youtube.com', 'youtu.be', 't.co', 'x.com', 'twitter.com', 'linkedin.com', 'lnkd.in', 'reddit.com', 'facebook.com', 'bsky.app', 'news.ycombinator.com', 'lobste.rs') GROUP BY 1, 2", (d0, d1))]
    mode = "live_derived"
bundles = []
if "pulse_events" in tbls:
    try:
        import os, pathlib
        os.environ["HONEYBOT_DB_READONLY"] = "1"
        for cand in (str(pathlib.Path(db_p).resolve().parent / "scripts"), "/home/mike/www/mikelev.in/scripts", "remotes/honeybot/scripts"):
            if pathlib.Path(cand, "db.py").is_file() and cand not in sys.path:
                sys.path.insert(0, cand)
        from db import HoneyDB
        h_ro = HoneyDB(db_p, read_only=True)
        if hasattr(h_ro, "get_hot_bundles"):
            bundles = h_ro.get_hot_bundles(window_sec=120, days=min(7, days), limit=8)
    except Exception:
        bundles = []
print(json.dumps({"status": mode, "span": span, "metrics": metrics, "doors": doors, "transitions": trans, "post_transitions": post_trans, "bundles": bundles}))
"""


def _river_next_day(vals: list[int]) -> float:
    model = preprocessing.StandardScaler() | linear_model.LinearRegression(optimizer=optim.SGD(0.02))
    ew = stats.EWMean(fading_factor=0.35)
    for i, v in enumerate(vals):
        if i > 0:
            model.learn_one({"t": float(i), "prev": float(vals[i - 1]), "ewma": float(ew.get() or v)}, float(v))
        ew.update(float(v))
    return max(0.0, float(model.predict_one({"t": float(len(vals)), "prev": float(vals[-1]), "ewma": float(ew.get() or vals[-1])}))) if len(vals) >= 2 else float(vals[-1] if vals else 0.0)


def run_funnel_compass(days: int = 14, top_k: int = 5) -> int:
    db_ov, host = os.environ.get("PIPULATE_HONEYBOT_DB", "").strip(), os.environ.get("PIPULATE_HONEYBOT_HOST", "honeybot")
    cmd = [sys.executable, "-", str(int(days)), db_ov] if (db_ov and Path(db_ov).is_file()) else ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3", host, "python3", "-", str(int(days))]
    res = subprocess.run(cmd, input=_REMOTE_FUNNEL_PY, capture_output=True, text=True, timeout=6, check=False)
    snap = json.loads(res.stdout.strip()) if res.returncode == 0 and (res.stdout or "").strip() else {"status": "offline", "span": [], "metrics": {}, "doors": {}, "transitions": []}
    span = snap.get("span") or []
    n_d, m_map = len(span) or max(2, int(days)), snap.get("metrics") or {}
    def _np(key: str) -> tuple[list[int], list[int]]:
        arr = m_map.get(key) or [[0, 0] for _ in range(n_d)]
        return [int(x[0]) for x in arr], [int(x[1]) for x in arr]
    air_n, air_p = _np("curl_airlock")
    exe_n, exe_p = _np("curl_exec")
    less_n, less_p = [max(0, a - e) for a, e in zip(air_n, exe_n)], [max(0, a - e) for a, e in zip(air_p, exe_p)]
    cmd_np, paid_np, tip_np, stealth_np = _np("yt_chat_cmd"), _np("paid_click"), _np("tip_click"), _np("stealth_md")
    tracks = [("yt_arrive", *_np("yt_arrive")), ("yt_chat", *_np("yt_chat")), *([("yt_chat_cmd", *cmd_np)] if sum(cmd_np[0]) > 0 else []), ("yt_referral_human", *_np("yt_referral_human")), ("archive_dl", *_np("archive_dl")), *([("tip_click", *tip_np)] if sum(tip_np[0]) > 0 else []), ("curl_less_inspect", less_n, less_p), ("curl_bash_exec", exe_n, exe_p), ("social_in", *_np("social_in")), ("social_out", *_np("social_out")), *([("paid_click", *paid_np)] if sum(paid_np[0]) > 0 else []), ("md_negotiated", *_np("md_negotiated")), *([("stealth_md", *stealth_np)] if sum(stealth_np[0]) > 0 else []), ("ids_pirate", *_np("ids_pirate"))]
    print(f"# 🧭 PIPULATE DIRECTIONAL VELOCITY & RIVER FUNNEL ({n_d}d: {span[0] + '..' + span[-1] if span else n_d} | status={snap.get('status')})")
    print("\n## 1. Daily Directional Counters (Sparkline, OLS Slope, N Hits / P Daily IPs, River t+1)")
    slopes = {}
    for name, nv, pv in tracks:
        st = slopes[name] = compute_ols_velocity(nv)
        print(f"  • {name:<18s} {(render_sparkline(nv, width=14) or '—'):<14s} {st['arrow']} {st['slope']:+6.2f}/d | N={int(st['total']):5d}, P={sum(pv):4d} IPs | river_t+1={_river_next_day(nv):5.1f}")
    print("\n## 2. Sun Pug Per-Door Airlock Split (curl | less vs. curl | bash)")
    doors = snap.get("doors") or {}
    for dk in sorted(doors, key=lambda k: sum(doors[k]["air_n"]) + sum(doors[k]["exe_n"]), reverse=True)[: max(4, top_k)]:
        dn, dp, en = doors[dk]["air_n"], doors[dk]["air_p"], doors[dk]["exe_n"]
        st, tot_a, tot_e = compute_ols_velocity(dn), sum(dn), sum(en)
        print(f"  • {dk:<18s} {render_sparkline(dn, width=14):<14s} {st['arrow']} {st['slope']:+6.2f}/d | less={sum(max(0, a - e) for a, e in zip(dn, en)):4d}, bash={tot_e:4d} ({(100.0 * tot_e / tot_a if tot_a else 0.0):3.0f}% exec, P={sum(dp):3d} IPs)")
    if not doors:
        print("  • (No curl/Wget door hits recorded in window yet)")
    print("\n## 3. Markov Transition Odds & What To Do Next")
    f_tot = Counter()
    for f_s, _, cnt in (snap.get("transitions") or []):
        f_tot[f_s] += int(cnt)
    for f_s, t_s, cnt in (snap.get("transitions") or [])[:top_k]:
        print(f"  • P({t_s} | {f_s}) = {(100.0 * int(cnt) / max(1, f_tot[f_s])):5.1f}% (n={cnt})")
    for f_s, t_s, cnt in (snap.get("post_transitions") or [])[: min(4, top_k)]:
        print(f"  • [reader-hop] {f_s} -> {t_s} (n={cnt})")
    acts = []
    if sum(less_n) > sum(exe_n) and sum(less_n) >= 1:
        acts.append(f"Inspect-only `curl | less` leads `curl | bash` ({sum(less_n)} vs {sum(exe_n)}) -> run `markov --quests` to inspect door -> L3 trails.")
    acts.append(f"`brain.zip` slope is {slopes['archive_dl']['slope']:+.2f}/d -> {'keep `/book.zip` synced on publish (P0.67).' if slopes['archive_dl']['slope'] > 0 else 'spotlight `brain.zip` + WOPR hook in next Norma cone.'}")
    if slopes["ids_pirate"]["total"] > 0:
        acts.append(f"Pirate 4xx/418 scanner pressure active (N={int(slopes['ids_pirate']['total'])}) -> prime HTTP 418 Rickroll Weebo show (P0.80).")
    for idx, act in enumerate(acts[:3], 1):
        print(f"  {idx}. NEXT: {act}")
    print("\n## 4. 🔥 Hot Bundles (Cross-Surface & Multi-Step Coincidences, 7d)")
    bundles = snap.get("bundles") or []
    for b in bundles[:top_k]:
        r_lbl = "->".join(f"L{r}" for r in (b.get("rings") or [1]))
        q_lbl = f" +{b['quests']}q" if b.get("quests") else ""
        chain = " -> ".join(f"{s['surface']}:{s['event']}" + (f"({s['dim']})" if s.get("dim") else "") + (f"@+{s['dt']}s" if s.get("dt") else "") for s in (b.get("steps") or [])[:6])
        print(f"  • [{b.get('iso', '')} | {b.get('bits', 0):.1f}b | {r_lbl}{q_lbl}] {chain}")
    if not bundles:
        print("  • (0 multi-step bundles in 7d window yet — pulse_events armed for live YT + wire coincidences)")
    return 0


_SOCIAL_SHORT_ALIASES = {
    "x": "x.com", "twitter": "x.com", "t.co": "x.com", "li": "linkedin.com", "linkedin": "linkedin.com", "lnkd.in": "linkedin.com",
    "yt": "youtube.com", "youtube": "youtube.com", "youtu.be": "youtube.com", "fb": "facebook.com", "facebook": "facebook.com",
    "hn": "news.ycombinator.com", "hackernews": "news.ycombinator.com", "bsky": "bsky.app", "bluesky": "bsky.app",
    "reddit": "reddit.com", "discord": "discord.com", "lobsters": "lobste.rs",
}

_REMOTE_SOCIAL_PY = r"""
import datetime, json, sqlite3, sys
days, lim = max(2, int(sys.argv[1])), max(10, int(sys.argv[4]))
plat_f = "" if sys.argv[2].strip().lower() in ("", "all", "-") else sys.argv[2].strip().lower()
dom_csv = "" if sys.argv[3].strip().lower() in ("", "all", "-") else sys.argv[3].strip().lower()
db_p = sys.argv[5] if len(sys.argv) > 5 and sys.argv[5] else "/home/mike/www/mikelev.in/honeybot.db"
conn = sqlite3.connect(f"file:{db_p}?mode=ro", uri=True)
end_d = datetime.date.today()
span = [(end_d - datetime.timedelta(days=days - 1 - i)).isoformat() for i in range(days)]
d0, d1, idx_m = span[0], span[-1], {d: i for i, d in enumerate(span)}
if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='referrer_daily_logs'").fetchone():
    print(json.dumps({"status": "sync_pending", "span": span, "platforms": {}, "edges": []}))
    raise SystemExit(0)
_FOLD = {"t.co": "x.com", "twitter.com": "x.com", "lnkd.in": "linkedin.com", "youtu.be": "youtube.com", "fb.com": "facebook.com", "fb.me": "facebook.com", "redd.it": "reddit.com", "ycombinator.com": "news.ycombinator.com"}
_SOC = {"x.com", "linkedin.com", "youtube.com", "reddit.com", "facebook.com", "discord.com", "bsky.app", "news.ycombinator.com", "lobste.rs", "threads.net", "instagram.com", "tiktok.com"}
dom_set = {x for x in dom_csv.split(",") if x}
plats, edges = {}, {}
sql = "SELECT rdl.date, rdl.ref_apex, d.value, p.value, rdl.human_count, rdl.unique_ips, rdl.sample_referrer FROM referrer_daily_logs rdl JOIN domains d ON rdl.domain_id = d.id JOIN paths p ON rdl.path_id = p.id WHERE rdl.date BETWEEN ? AND ? AND rdl.human_count > 0"
for dy, raw_ap, dom, p_s, hum, ips, s_ref in conn.execute(sql, (d0, d1)):
    ap, d_clean = _FOLD.get((raw_ap or "").lower(), (raw_ap or "").lower()), (dom or "").lower().rstrip(".").removeprefix("www.")
    if ap not in _SOC or (plat_f and ap != plat_f) or (dom_set and d_clean not in dom_set) or str(dy) not in idx_m:
        continue
    h_i = int(hum or 0)
    i, ip_i = idx_m[str(dy)], min(h_i, int(ips or 0))
    pr = plats.setdefault(ap, {"n": [0] * days, "p": [0] * days, "paths": set()})
    pr["n"][i] += h_i; pr["p"][i] += ip_i; pr["paths"].add((d_clean, p_s))
    er = edges.setdefault((ap, d_clean, p_s), {"n": [0] * days, "p": [0] * days, "ref": s_ref or ap})
    er["n"][i] += h_i; er["p"][i] += ip_i
    if s_ref and len(s_ref) > len(er["ref"]):
        er["ref"] = s_ref
p_out = {k: {"n": v["n"], "p": v["p"], "paths": len(v["paths"])} for k, v in plats.items()}
e_out = [[ap, dm, p_s, v["n"], v["p"], v["ref"]] for (ap, dm, p_s), v in edges.items()]
e_out.sort(key=lambda x: (sum(x[3]), sum(x[4]), x[3][-1]), reverse=True)
print(json.dumps({"status": "live", "span": span, "platforms": p_out, "edges": e_out[:lim]}))
"""


def run_social_article_velocity(target_spec: str = "1", days: int = 14, top_k: int = 12, platform: str = "", target_explicit: bool = False) -> int:
    try:
        targets_list = _resolve_targets(target_spec)
    except ValueError as exc:
        print(f"❌ markov: {exc}", file=sys.stderr)
        return 1
    pub_doms = _target_public_domains(targets_list)
    if not pub_doms:
        print(f"# 📱 SOCIAL -> ARTICLE COMPOUND-KEY VELOCITY ({targets_list[0]['name']} — local/air-gapped target)")
        return 0
    slug_map = {}
    for t_cfg in targets_list:
        c_dir = t_cfg["posts_dir"] / "_context"
        for jf in (c_dir.glob("*.json") if c_dir.is_dir() else ()):
            m = _DATED_STEM_RE.match(jf.stem)
            if m:
                try:
                    d = json.loads(jf.read_text(encoding="utf-8"))
                    slug_map[m.group(2).lower()] = {"kws": [_norm_topic(k) for k in (d.get("kw") or []) if _norm_topic(k)]}
                except Exception:
                    pass
    raw_p = (platform or "").strip().lower().removeprefix("www.")
    plat_f, dom_csv, lim = _SOCIAL_SHORT_ALIASES.get(raw_p, raw_p), (",".join(pub_doms) if target_explicit else ""), max(60, int(top_k) * 4)
    plat_arg, dom_arg = re.sub(r"[^a-z0-9._-]", "", plat_f) or "all", re.sub(r"[^a-z0-9.,_-]", "", dom_csv) or "all"
    db_ov, host = os.environ.get("PIPULATE_HONEYBOT_DB", "").strip(), os.environ.get("PIPULATE_HONEYBOT_HOST", "honeybot")
    cmd = [sys.executable, "-", str(int(days)), plat_arg, dom_arg, str(lim), db_ov] if (db_ov and Path(db_ov).is_file()) else ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3", host, "python3", "-", str(int(days)), plat_arg, dom_arg, str(lim)]
    res = subprocess.run(cmd, input=_REMOTE_SOCIAL_PY, capture_output=True, text=True, timeout=6, check=False)
    snap = json.loads(res.stdout.strip()) if res.returncode == 0 and (res.stdout or "").strip() else {"status": "offline", "span": [], "platforms": {}, "edges": []}
    span, plats, edges = snap.get("span") or [], snap.get("platforms") or {}, snap.get("edges") or []
    n_d, p_lbl = len(span) or max(2, int(days)), (f" | platform={plat_f}" if plat_f else "")
    print(f"# 📱 SOCIAL -> ARTICLE COMPOUND-KEY VELOCITY ({n_d}d: {span[0] + '..' + span[-1] if span else n_d}{p_lbl} | status={snap.get('status')})")
    print("\n## 1. Platform Cohort Sparklines (OLS Slope, N Human Clicks / P Daily IPs, Articles, River t+1)")
    for ap in sorted(plats, key=lambda k: (sum(plats[k]["n"]), sum(plats[k]["p"])), reverse=True):
        nv, pv, st = plats[ap]["n"], plats[ap]["p"], compute_ols_velocity(plats[ap]["n"])
        print(f"  • {ap:<20s} {(render_sparkline(nv, width=14) or '—'):<14s} {st['arrow']} {st['slope']:+6.2f}/d | N={int(st['total']):4d}, P={sum(pv):4d} IPs, arts={plats[ap]['paths']:3d} | river_t+1={_river_next_day(nv):5.1f}")
    if not plats:
        print("  • (No human social referrals recorded in window)")
    print(f"\n## 2. Top (Platform, Article) Compound-Key Trajectories (Top {top_k})")
    kw_daily: dict[str, list[int]] = {}
    for _, _, path_s, nv, _, _ in edges:
        for k in (kw for kw in _match_path_keywords(path_s, slug_map) if not _is_internal_artifact(kw)):
            arr = kw_daily.setdefault(k, [0] * len(nv))
            for i, val in enumerate(nv):
                arr[i] += int(val)
    for ap, dom, path_s, nv, pv, _ in edges[:top_k]:
        st, kws = compute_ols_velocity(nv), (", ".join(_match_path_keywords(path_s, slug_map)[:3]) or "surface")
        short_t = f"{dom}{path_s}" if len(f"{dom}{path_s}") <= 54 else f"{dom}{path_s[:51]}..."
        print(f"  • {ap:<14s} {(render_sparkline(nv, width=14) or '—'):<14s} {st['arrow']} {st['slope']:+5.2f}/d | N={int(st['total']):3d}, P={sum(pv):3d} | t+1={_river_next_day(nv):4.1f} | {short_t} -> ({kws})")
    if not edges:
        print("  • (No per-article social trajectories in window)")
    print("\n## 3. Social-Weighted Shard Topic Velocity (River Forecast)")
    kw_ranked = sorted(kw_daily.items(), key=lambda kv: (sum(kv[1]), compute_ols_velocity(kv[1])["slope"]), reverse=True)[: min(8, top_k)]
    for k, kv in kw_ranked:
        st = compute_ols_velocity(kv)
        print(f"  • {k:<24s} {(render_sparkline(kv, width=14) or '—'):<14s} {st['arrow']} {st['slope']:+5.2f}/d | social_N={int(st['total']):4d} | river_t+1={_river_next_day(kv):4.1f}")
    if not kw_ranked:
        print("  • (No shard-matched social topics in window)")
    return 0


_REMOTE_QUESTS_PY = r"""
import datetime, json, sqlite3, sys
days, lim = max(2, int(sys.argv[1])), max(5, int(sys.argv[2]))
db_p = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] not in ("", "all", "-") else "/home/mike/www/mikelev.in/honeybot.db"
conn = sqlite3.connect(f"file:{db_p}?mode=ro", uri=True)
end_d = datetime.date.today()
span = [(end_d - datetime.timedelta(days=days - 1 - i)).isoformat() for i in range(days)]
d0, d1, idx_m = span[0], span[-1], {d: i for i, d in enumerate(span)}
tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
if "daily_quests" not in tbls:
    print(json.dumps({"status": "sync_pending", "span": span, "series": {}, "doors": [], "party": []}))
    raise SystemExit(0)
ser = {k: [0] * days for k in ("l1_all", "deep_2p", "l2_plus", "l3_unlock")}
doors = {}
rows = conn.execute("SELECT day, actor_tag, entry_ref, first_dim, last_dim, max_ring, steps, pages, flags, first_ts, last_ts FROM daily_quests WHERE day BETWEEN ? AND ?", (d0, d1)).fetchall()
for dy, tg, eref, f_dm, l_dm, mr, stp, pgs, flg, f_ts, l_ts in rows:
    if str(dy) not in idx_m:
        continue
    i, mr_i, pg_i = idx_m[str(dy)], int(mr or 1), int(pgs or 0)
    ser["l1_all"][i] += 1
    ser["deep_2p"][i] += 1 if pg_i >= 2 else 0
    ser["l2_plus"][i] += 1 if mr_i >= 2 else 0
    ser["l3_unlock"][i] += 1 if mr_i >= 3 else 0
    dk = eref or "(direct/internal)"
    dr = doors.setdefault(dk, [0, 0, 0, 0, 0])
    dr[0] += 1; dr[1] += (1 if pg_i >= 2 else 0); dr[2] += (1 if mr_i >= 2 else 0); dr[3] += (1 if mr_i >= 3 else 0); dr[4] += pg_i
d_out = [[k, *v] for k, v in sorted(doors.items(), key=lambda kv: (kv[1][2], kv[1][3], kv[1][0]), reverse=True)[:10]]
cand = [r for r in rows if int(r[5] or 1) >= 2 or int(r[7] or 0) >= 2 or int(r[6] or 0) >= 2] or list(rows)
cand.sort(key=lambda r: (str(r[0]), int(r[5] or 1), int(r[7] or 0), int(r[6] or 0), int(r[10] or 0)), reverse=True)
party, has_pe = [], "pulse_events" in tbls
for dy, tg, eref, f_dm, l_dm, mr, stp, pgs, flg, f_ts, l_ts in cand[:lim]:
    trail = []
    if has_pe and int(f_ts or 0) > 0:
        for _, sf, ev, dm in conn.execute("SELECT ts, surface, event, dim FROM pulse_events WHERE actor_tag = ? AND ts BETWEEN ? AND ? ORDER BY ts ASC, id ASC", (tg, int(f_ts) - 5, int(l_ts) + 5)):
            if ev.startswith("ref:"):
                continue
            tok = (dm.removeprefix("mikelev.in") or "/") if ev == "visit:human" else (f"{ev}({dm})" if dm else ev)
            if not trail or trail[-1] != tok:
                trail.append(tok)
    if not trail:
        trail = list(dict.fromkeys((x.removeprefix("mikelev.in") or "/") for x in (f_dm, l_dm) if x))
    party.append([dy, tg, eref or "direct", int(mr or 1), int(pgs or 0), int(stp or 0), max(0, int(l_ts or 0) - int(f_ts or 0)), flg or "visit", trail[:5], len(trail)])
print(json.dumps({"status": "live", "span": span, "series": ser, "doors": d_out, "party": party}))
"""


def _fmt_dwell(sec: int) -> str:
    return f"{sec / 3600:.1f}h" if sec >= 3600 else (f"{sec // 60}m" if sec >= 60 else f"{sec}s")


def run_quest_party_roster(target_spec: str = "1", days: int = 14, top_k: int = 10) -> int:
    try:
        targets_list = _resolve_targets(target_spec)
    except ValueError as exc:
        print(f"❌ markov: {exc}", file=sys.stderr)
        return 1
    slug_map = {}
    for t_cfg in targets_list:
        c_dir = t_cfg["posts_dir"] / "_context"
        for jf in (c_dir.glob("*.json") if c_dir.is_dir() else ()):
            m = _DATED_STEM_RE.match(jf.stem)
            if m:
                try:
                    d = json.loads(jf.read_text(encoding="utf-8"))
                    slug_map[m.group(2).lower()] = [_norm_topic(k) for k in (d.get("kw") or []) if _norm_topic(k) and not _is_internal_artifact(k)]
                except Exception:
                    pass
    db_ov, host = os.environ.get("PIPULATE_HONEYBOT_DB", "").strip(), os.environ.get("PIPULATE_HONEYBOT_HOST", "honeybot")
    cmd = [sys.executable, "-", str(int(days)), str(max(5, int(top_k))), db_ov] if (db_ov and Path(db_ov).is_file()) else ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3", host, "python3", "-", str(int(days)), str(max(5, int(top_k))), "all"]
    res = subprocess.run(cmd, input=_REMOTE_QUESTS_PY, capture_output=True, text=True, timeout=6, check=False)
    snap = json.loads(res.stdout.strip()) if res.returncode == 0 and (res.stdout or "").strip() else {"status": "offline", "span": [], "series": {}, "doors": [], "party": []}
    span, ser, doors, party = snap.get("span") or [], snap.get("series") or {}, snap.get("doors") or [], snap.get("party") or []
    n_d = len(span) or max(2, int(days))
    print(f"# 🗡️ DAILY ADVENTURER QUEST LOG & COHORT SURFER ({n_d}d: {span[0] + '..' + span[-1] if span else n_d} | status={snap.get('status')})")
    print("\n## 1. Daily Quest Ring Velocity (Sparkline, OLS Slope, Adventurers, River t+1)")
    for key, lbl in (("l1_all", "L1_all_visitors"), ("deep_2p", "L2_deep_readers"), ("l2_plus", "L2_quest_explorers"), ("l3_unlock", "L3_sanctum_unlocks")):
        vals = ser.get(key) or [0] * n_d
        st = compute_ols_velocity(vals)
        print(f"  • {lbl:<20s} {(render_sparkline(vals, width=14) or '—'):<14s} {st['arrow']} {st['slope']:+6.2f}/d | P={int(st['total']):5d} actors | river_t+1={_river_next_day(vals):5.1f}")
    print("\n## 2. Entry-Door -> Quest Conversion Odds (L2+ Explorer & 2+ Page Rates)")
    for dk, tot_a, deep_a, l2_a, l3_a, tot_pg in doors:
        print(f"  • {dk:<20s} | P={int(tot_a):4d} | L2+={int(l2_a):3d} ({100.0 * int(l2_a) / max(1, int(tot_a)):4.1f}%) | 2+pg={int(deep_a):3d} ({100.0 * int(deep_a) / max(1, int(tot_a)):4.1f}%) | L3={int(l3_a):2d} | avg_pg={int(tot_pg) / max(1, int(tot_a)):.2f}")
    if not doors:
        print("  • (No daily_quests rows recorded in window yet)")
    print(f"\n## 3. Recent Adventurer Party Roster (Top {top_k} Zero-PII (day, actor_tag) Trails)")
    for dy, tg, eref, mr, pgs, stp, dw_s, flg, trail, t_len in party[:top_k]:
        kws = []
        for step_s in trail:
            leaf = step_s.strip("/").rsplit("/", 1)[-1].lower()
            hit = slug_map.get(leaf) or next((v for sl, v in slug_map.items() if len(leaf) >= 12 and sl.startswith(leaf)), [])
            for k in hit[:2]:
                if k not in kws:
                    kws.append(k)
        short_steps = [s if len(s) <= 34 else (s[:31] + "...") for s in trail]
        more_s = f" (+{int(t_len) - len(short_steps)} more)" if int(t_len) > len(short_steps) else ""
        kw_s = f" | topics=({', '.join(kws[:3])})" if kws else ""
        print(f"  • [{dy} | {tg:<9s} | L{mr} {flg:<12s} | {pgs:2d}p/{_fmt_dwell(int(dw_s)):>5s} | in:{eref}] {' -> '.join(short_steps)}{more_s}{kw_s}")
    if not party:
        print("  • (No adventurer trails recorded in window yet)")
    return 0


def run_demo_series() -> int:
    synth_num = [
        f"t{i} {100.0 + 0.8 * i + (3.5 if i % 4 in (0, 1) else -2.0):.2f}"
        for i in range(1, 25)
    ]
    return analyze_generic_series(synth_num, label="demo-quant-series", top_k=4)


_YTLOG_LINE_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]\s+(.+)$")
_YTLOG_SKIP_SUBSTR = (
    "🔭 Watching ", "💡 [HOW TO EXIT", "[STREAM CHIME]", "🎲 [SKINNER VR-",
    "🛡️ [WEEBO GUARD]", "🛡️ [POLL BACKOFF]", "🛡️ [CHAT TRIGGER COOLDOWN]",
    "🔄 [PEAK RESET]", "🔄 [HOT-RELOAD]",
)


def _resolve_ghost_light_floor() -> int:
    raw = os.environ.get("PIPULATE_YT_CLEAR_MAX", "").strip()
    if not raw and (CONFIG_DIR / ".env").is_file():
        for ln in (CONFIG_DIR / ".env").read_text(encoding="utf-8", errors="ignore").splitlines():
            if ln.strip().startswith("PIPULATE_YT_CLEAR_MAX="):
                raw = ln.split("=", 1)[1].strip().strip("'\"")
                break
    return int(raw) if (raw and raw.lstrip("-").isdigit() and int(raw) >= 0) else 1


def _annotate_ghost_light_heartbeat(hb_line: str, house_floor: int | None = None) -> str:
    if not hb_line or "ghost light" in hb_line:
        return hb_line
    floor = _resolve_ghost_light_floor() if house_floor is None else int(house_floor)
    if floor != 1:
        return hb_line

    def _tag(v: int) -> str:
        if v <= 0:
            return "[🕯️ ghost light unlit: 0 house, 0 external guests]"
        if v == 1:
            return "[🕯️ theater ghost light: house stage lamp, 0 external guests]"
        g = v - 1
        return f"[{g} external guest{'s' if g != 1 else ''} + 🕯️ 1 house ghost light]"

    if m := re.search(r"💓\s+(\d+)\s+watching", hb_line):
        return hb_line[:m.end()] + " " + _tag(int(m.group(1))) + hb_line[m.end():]
    if m2 := re.search(r"\bviewers=(\d+)", hb_line):
        return hb_line[:m2.end()] + " " + _tag(int(m2.group(1))) + hb_line[m2.end():]
    return hb_line


def _parse_yt_dur_sec(raw_s: str) -> float:
    s = str(raw_s or "").lower()
    h = sum(float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*h(?:our)?s?\b", s))
    m = sum(float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*m(?:in(?:ute)?s?)?\b", s))
    return h * 3600.0 + m * 60.0 + sum(float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*s(?:ec(?:ond)?s?)?\b", s))


def summarize_ytlog_cybernetics(log_path: str | Path | None = None, max_events: int = 8) -> dict:
    p = Path(log_path or os.environ.get("PIPULATE_YTLOG_FILE", "/tmp/ytwatch.log")).expanduser()
    if not p.is_file():
        return {"status": "missing", "path": str(p)}
    try:
        sz = p.stat().st_size
        with p.open("rb") as fh:
            if sz > 524288:
                fh.seek(sz - 524288)
                fh.readline()
            raw_lines = fh.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return {"status": "missing", "path": str(p)}
    first_ts = last_ts = hb = ground_tick = cur_art = last_drop_ph = ""
    ba_bing = bing_ba = max_saw = wire_n = chat_n = arcade_n = rot_n = 0
    last_ground_dt: datetime | None = None
    last_arrive_dt: datetime | None = None
    pend_drop: tuple | None = None
    waves, drops, bounces, events, reentry_gaps, story_ear, ear_min_tot = [], [], [], [], [], Counter(), 0.0
    for ln in raw_lines:
        m = _YTLOG_LINE_RE.match(ln.strip())
        if not m:
            continue
        ts, body = m.group(1), m.group(2).strip()
        cur_dt = datetime.fromisoformat(ts)
        if pend_drop and "🟢 [GROUND STATE]" not in body and (cur_dt - pend_drop[0]).total_seconds() > 2:
            if pend_drop[3] or (last_arrive_dt and 0 <= (pend_drop[0] - last_arrive_dt).total_seconds() <= 45):
                bounces.append(f"{pend_drop[1]}->{pend_drop[2]}")
            pend_drop = None
        first_ts = first_ts or ts
        last_ts = ts
        hm = ts[11:]
        if body.startswith("💓 "):
            hb = f"[{hm}] {body}"
        elif body.startswith("📡 YouTube Watch:"):
            hb = hb or f"[{hm}] {body}"
        elif "🧘 [GROUND #" in body:
            ground_tick = f"[{hm}] {body.split(' (', 1)[0]}"
        elif any(sk in body for sk in _YTLOG_SKIP_SUBSTR):
            continue
        elif "📖 [NEW ARTICLE]" in body:
            rot_n += 1
            m_a = re.search(r"article=(#\d+(?:\s*\[[^\]]+\])?)", body)
            if m_a:
                cur_art = m_a.group(1)
            clean_b = re.sub(r"\s*—\s*reset session peak.*$", "", body.replace("Honeybot article=", ""))
            events.append(f"[{hm}] {clean_b[:108]}")
        else:
            if "🔵 [VIEWER ARRIVE]" in body:
                if pend_drop and (pend_drop[3] or (last_arrive_dt and 0 <= (pend_drop[0] - last_arrive_dt).total_seconds() <= 45)):
                    bounces.append(f"{pend_drop[1]}->{pend_drop[2]}")
                pend_drop, last_arrive_dt, ba_bing = None, cur_dt, ba_bing + 1
                if last_ground_dt is not None:
                    gap_s = int((cur_dt - last_ground_dt).total_seconds())
                    if 0 <= gap_s <= 180:
                        reentry_gaps.append(gap_s)
                    last_ground_dt = None
            elif any(k in body for k in ("📉 [FAST VIEWER -", "📉 [VIEWER -", "🔄 [YTREBOOT]")):
                if pend_drop and (pend_drop[3] or (last_arrive_dt and 0 <= (pend_drop[0] - last_arrive_dt).total_seconds() <= 45)):
                    bounces.append(f"{pend_drop[1]}->{pend_drop[2]}")
                pend_drop = None
                if m_dp := re.search(r"\bphase=([^\s()\[\]]+(?:\([^\s()\[\]]*\))?)", body):
                    last_drop_ph = m_dp.group(1)
                    drops.append(f"{hm[:5]}->{last_drop_ph}")
                    if "🔄 [YTREBOOT]" not in body:
                        pend_drop = (cur_dt, hm[:5], last_drop_ph, "FAST VIEWER" in body)
            elif "🟢 [GROUND STATE]" in body:
                bing_ba, last_ground_dt, pend_drop = bing_ba + 1, cur_dt, None
                m_gp = re.search(r"\[phase=([^\]]+)\]", body)
                g_ph = m_gp.group(1).strip() if m_gp else last_drop_ph
                if m_w := re.search(r"Solo after ([^.(\[]+?)\.", body):
                    w_raw = m_w.group(1).strip()
                    w_lbl, dur_s = (f"{w_raw}@{g_ph}" if g_ph else w_raw), _parse_yt_dur_sec(w_raw)
                    if 0 < dur_s <= 45:
                        bounces.append(w_lbl)
                    else:
                        waves.append(w_lbl)
                        ear_min_tot += dur_s / 60.0
                        if m_id := re.search(r"#(\d+)", f"{g_ph} {cur_art}"):
                            story_ear[m_id.group(1)] += dur_s / 60.0
                last_drop_ph = ""
            elif "🪚 [SAWTOOTH #" in body:
                m_s = re.search(r"\[SAWTOOTH #(\d+)\]", body)
                max_saw = max(max_saw, int(m_s.group(1)) if m_s else 0)
            elif "🎛️ [CHAT TRIGGER]" in body:
                chat_n += 1
            elif "🕹️ [ARCADE]" in body:
                arcade_n += 1
            elif any(k in body for k in ("[REFERRAL]", "[LIVE-DOOR]", "[PAID-LIVE]", "[ARCHIVE]", "[AIRLOCK]", "[INSTALL]", "[RAG]")):
                wire_n += 1
            clean_b = re.sub(r"\s*\((?:WAVE|GROUND|ACTIVE)\s*\(.*\);\s*prime_audio=[^)]+\)\s*$", "", body)
            events.append(f"[{hm}] {clean_b[:132]}")
    if not last_ts:
        return {"status": "empty", "path": str(p)}
    if pend_drop and (pend_drop[3] or (last_arrive_dt and 0 <= (pend_drop[0] - last_arrive_dt).total_seconds() <= 45)):
        bounces.append(f"{pend_drop[1]}->{pend_drop[2]}")
    if m_act := re.search(r"\bwave=([^,)]+)", hb):
        act_s = _parse_yt_dur_sec(m_act.group(1))
        if act_s > 45:
            ear_min_tot += act_s / 60.0
            if m_aid := re.search(r"#(\d+)", cur_art):
                story_ear[m_aid.group(1)] += act_s / 60.0
    ear_sorted = {k: round(v, 1) for k, v in sorted(story_ear.items(), key=lambda kv: kv[1], reverse=True)}
    span_s = f"{first_ts}..{last_ts[11:]}" if first_ts[:10] == last_ts[:10] else f"{first_ts}..{last_ts}"
    tail_ev = events[-max(1, int(max_events)):] or ([ground_tick] if ground_tick else [])
    return {
        "status": "ok", "path": str(p), "span": span_s, "heartbeat": _annotate_ghost_light_heartbeat(hb), "article": cur_art,
        "ba_bing": ba_bing, "bing_ba": bing_ba, "double_takes": len(reentry_gaps), "reentry_gaps": reentry_gaps[-5:],
        "max_sawtooth": max_saw, "waves": waves[-6:], "drops": drops[-6:], "bounces": bounces[-6:], "bounce_count": len(bounces),
        "ear_min": round(ear_min_tot, 1), "story_ear_min": ear_sorted,
        "wire_clicks": wire_n, "chat_cmds": chat_n, "arcade_hits": arcade_n, "rotations": rot_n, "events": tail_ev,
    }


def format_arcade_leaderboard_line(ledger_path: str | Path | None = None, today_s: str = "") -> str:
    lp = Path(ledger_path or os.environ.get("PIPULATE_ARCADE_LEDGER", CONFIG_DIR / "arcade_leaderboard.json")).expanduser()
    try:
        ld = json.loads(lp.read_text(encoding="utf-8")) if lp.is_file() else {}
    except Exception:
        ld = {}
    day, pls = (today_s or time.strftime("%Y-%m-%d")), [p for p in (ld.get("players") or {}).values() if isinstance(p, dict)]
    d_rows = sorted([p for p in pls if p.get("daily_day") == day and int(p.get("daily_pts") or 0) > 0], key=lambda r: (-int(r.get("daily_pts") or 0), -int(r.get("total_pts") or 0)))
    rows, key, scope = (d_rows, "daily_pts", day) if d_rows else (sorted([p for p in pls if int(p.get("total_pts") or 0) > 0], key=lambda r: -int(r.get("total_pts") or 0)), "total_pts", "all-time")
    return f"🕹️ Arcade Top Scores ({scope}): " + " · ".join(f"#{i + 1} {r.get('tag', 'PLY')} {int(r.get(key) or 0):,} pts" + (f" [{r['last_cmd']}]" if d_rows and r.get("last_cmd") else "") for i, r in enumerate(rows[:3])) if rows else ""

def _print_ytlog_section(sec_num: int, top_k: int = 5, yt_snap: dict | None = None) -> None:
    yt = yt_snap or summarize_ytlog_cybernetics(max_events=top_k)
    if yt.get("status") != "ok":
        return
    print(f"\n## {sec_num}. Live Broadcast Cybernetics (ytlog ba-BING / BING-ba | {yt['span']})")
    art_s = f" | story={yt['article']}" if yt.get("article") else ""
    if yt.get("heartbeat"):
        print(f"  • {yt['heartbeat']}{art_s}")
    top_e = ", ".join(f"#{k}:{v:.0f}m" for k, v in list((yt.get("story_ear_min") or {}).items())[:3])
    ear_s = f", ear={yt.get('ear_min', 0.0):.0f}m" + (f"({top_e})" if top_e else "") + f", bounces<=45s={yt.get('bounce_count', 0)}"
    wv_s = (f" | waves=[{', '.join(yt['waves'])}]" if yt.get("waves") else "") + (f" | bounces=[{', '.join(yt.get('bounces') or [])}]" if yt.get("bounces") else "")
    arc_s = f", arcade={yt['arcade_hits']}" if yt.get("arcade_hits") else ""
    dt_s = f", double_takes={yt['double_takes']}" if yt.get("double_takes") else ""
    print(f"  • [ba-BING={yt['ba_bing']}, BING-ba={yt['bing_ba']}{dt_s}{ear_s}, max_saw=#{yt['max_sawtooth']}, wire={yt['wire_clicks']}, chat={yt['chat_cmds']}{arc_s}, rot={yt['rotations']}]{wv_s}")
    if arc_ln := format_arcade_leaderboard_line():
        print(f"  • {arc_ln}")
    for ev in yt.get("events") or []:
        print(f"  • {ev}")


def run_ytlog_compass(log_path: str | None = None, top_k: int = 15) -> int:
    yt = summarize_ytlog_cybernetics(log_path=log_path, max_events=top_k)
    if yt.get("status") != "ok":
        print(f"# 🔔 HONEYBOT LIVE BROADCAST CYBERNETICS — ytlog ({yt.get('status')}: {yt.get('path')})")
        return 0
    art_s = f" | story={yt['article']}" if yt.get("article") else ""
    print(f"# 🔔 HONEYBOT LIVE BROADCAST CYBERNETICS — ytlog ({yt['span']}{art_s})")
    if yt.get("heartbeat"):
        print(f"# {yt['heartbeat']}")
    top_e = ", ".join(f"#{k}:{v:.0f}m" for k, v in list((yt.get("story_ear_min") or {}).items())[:4])
    ear_s = f" | ear_min={yt.get('ear_min', 0.0):.1f}m" + (f"({top_e})" if top_e else "") + f" | cold_bounces<=45s={yt.get('bounce_count', 0)}"
    wv_s = (f" | completed_waves=[{', '.join(yt['waves'])}]" if yt.get("waves") else "") + (f" | bounces=[{', '.join(yt.get('bounces') or [])}]" if yt.get("bounces") else "")
    dt_s = f" | double_takes={yt['double_takes']}(gaps_s={yt.get('reentry_gaps', [])})" if yt.get("double_takes") else ""
    print(f"# Summary: ba-BING={yt['ba_bing']} | BING-ba={yt['bing_ba']}{dt_s}{ear_s} | max_sawtooth=#{yt['max_sawtooth']} | wire_clicks={yt['wire_clicks']} | chat_cmds={yt['chat_cmds']} | story_rotations={yt['rotations']}{wv_s}")
    for ev in yt.get("events") or []:
        print(f"  • {ev}")
    return 0


def run_outlines_overview(target_spec: str = "all") -> int:
    try:
        targets_list = _resolve_targets("all" if target_spec == "1" else target_spec)
    except ValueError as exc:
        print(f"❌ markov: {exc}", file=sys.stderr)
        return 1
    print(f"# 📚 JEKYLL CREATIVE TRACKS & OUTLINE MATRIX ({len(targets_list)} declared)")
    for t in targets_list:
        p_dir, root = t["posts_dir"], t["posts_dir"].parent
        md_n = sum(1 for mf in (p_dir.glob("*.md") if p_dir.is_dir() else ()) if _DATED_STEM_RE.match(mf.stem))
        ctx_n = sum(1 for jf in ((p_dir / "_context").glob("*.json") if (p_dir / "_context").is_dir() else ()) if _DATED_STEM_RE.match(jf.stem))
        out_p = root / "OUTLINE.md"
        out_hdr = next((ln.lstrip("# ").strip() for ln in out_p.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip().startswith("#")), "OUTLINE.md") if out_p.is_file() else ""
        git_lbl = "git" if (root / ".git").exists() else ("dir-only" if root.is_dir() else "unseeded")
        out_lbl = f"🗺️ {out_hdr}" if out_hdr else "⚠️ no OUTLINE.md"
        print(f"  • [{t['key']:>2s}={t['alias']:<8s}] posts={md_n:4d} (shards={ctx_n:4d}) | {git_lbl:<8s} | {out_lbl}")
    return 0


def build_editorial_demand_brief(target_spec: str = "1", top_k: int = 5) -> str:
    """Build a compact, fail-open HitTail + 1->2 Sparkline Crack + GSC + Markov demand brief for editing_prompt.txt."""
    try:
        targets_list = _resolve_targets(target_spec)
        fm_c = json.loads((CONFIG_DIR / "fm_cache.json").read_text("utf-8")) if (CONFIG_DIR / "fm_cache.json").is_file() else {}
    except Exception:
        return "(Target config unavailable; optimize strictly for reader stake and technical clarity.)"
    records = []
    for t_cfg in targets_list:
        p_dir, c_dir = t_cfg["posts_dir"], t_cfg["posts_dir"] / "_context"
        for jf in (c_dir.glob("*.json") if c_dir.is_dir() else ()):
            if m := _DATED_STEM_RE.match(jf.stem):
                try:
                    d = json.loads(jf.read_text("utf-8"))
                    kws = [_norm_topic(k) for k in (d.get("kw") or []) if _norm_topic(k) and not _is_internal_artifact(k)]
                    subs = [_norm_topic(s) for s in (d.get("sub") or []) if _norm_topic(s) and not _is_internal_artifact(s)]
                    mp = str(p_dir / f"{jf.stem}.md")
                    so = int(fm_c[mp][1] or 0) if (mp in fm_c and len(fm_c[mp]) >= 2) else 0
                    if kws or subs:
                        records.append({"date": m.group(1), "sort_order": so, "stem": jf.stem, "slug": m.group(2), "md_path": Path(mp), "kws": kws, "subs": subs})
                except Exception:
                    continue
    if not records:
        return "(No corpus shards hydrated yet; optimize strictly for reader stake and technical clarity.)"
    records.sort(key=lambda r: (r["date"], r["sort_order"], r["stem"]))
    slug_map, trans_1, topic_counts, last_idx = {r["slug"].lower(): r for r in records}, defaultdict(Counter), Counter(), {}
    for idx, rec in enumerate(records):
        for k in rec["kws"]:
            topic_counts[k], last_idx[k] = topic_counts[k] + 1, idx
        for i in range(len(rec["kws"]) - 1):
            if rec["kws"][i].lower() != rec["kws"][i + 1].lower():
                trans_1[rec["kws"][i]][rec["kws"][i + 1]] += 1
        for a in (records[idx - 1]["kws"][:2] if idx > 0 else ()):
            for b in rec["kws"][:2]:
                if a.lower() != b.lower():
                    trans_1[a][b] += 2
    cur_rec, total_n = records[-1], len(records)
    raw_pool = list(dict.fromkeys([*cur_rec["kws"], *cur_rec["subs"]]))
    min_th = 2 if total_n >= 6 else 1
    cur_states, next_c = ([k for k in raw_pool if topic_counts[k] >= 2 and trans_1.get(k)] + raw_pool)[:4], Counter()
    for st in cur_states:
        rt = sum(trans_1[st].values())
        for tgt, cnt in (trans_1[st].items() if rt > 0 else ()):
            if topic_counts[tgt] >= min_th and not _is_state_echo(tgt, raw_pool[:6]) and not _is_internal_artifact(tgt):
                next_c[tgt] += cnt / (rt + 8.0)
    out, pub_doms = [], _target_public_domains(targets_list)
    ext = _fetch_honeybot_referrals(days=30, limit=max(30, top_k * 6), force_refresh=False) if pub_doms else {}
    yt_b = summarize_ytlog_cybernetics(max_events=top_k)
    d_mults = _topic_demand_boosts(slug_map, ext, _load_gsc_portal_cache() if "mikelev.in" in pub_doms else {}, yt=yt_b, id_slugs=_resolve_story_id_slugs(records, (yt_b.get("story_ear_min") or {}).keys())) if pub_doms else {}
    bridges = sorted(((sc * math.log2(1 + topic_counts[t]) * min(3.0, ((total_n - 1) - last_idx.get(t, 0)) / 10.0) * d_mults.get(t, 1.0), (total_n - 1) - last_idx.get(t, 0), topic_counts[t], t) for t, sc in next_c.items() if ((total_n - 1) - last_idx.get(t, 0)) >= 8 and topic_counts[t] >= 3), reverse=True)[:top_k]
    rec_w, pri_w = (records[-30:], records[-120:-30]) if total_n > 30 else (records, [])
    rc_c, pr_c = Counter(k for r in rec_w for k in r["kws"]), Counter(k for r in pri_w for k in r["kws"])
    surges = sorted((((rc / max(1, len(rec_w)) - pr_c.get(t, 0) / max(1, len(pri_w))) / max(0.01, pr_c.get(t, 0) / max(1, len(pri_w)))), rc, t) for t, rc in rc_c.items() if rc >= 2)[::-1][:top_k]
    if pub_doms:
        cracks, kw_14 = [], {}
        cc, span14 = (ext.get("compound_cracks") or {}), (ext.get("span14") or [])
        s14_0, s14_7 = (span14[0] if len(span14) >= 14 else ""), (span14[7] if len(span14) >= 14 else "")
        new_src_rows = cc.get("new_sources") or []
        new_src_set = {str(r[0]).lower() for r in new_src_rows}
        for ap, dom, p_s, arr in (ext.get("daily14") or []):
            if str(dom or "").lower().rstrip(".").removeprefix("www.") not in pub_doms or p_s in ("/live", "/live/", "/discord", "/discord/"):
                continue
            kws = _match_path_keywords(p_s, slug_map)
            for k in kws[:3]:
                kw_14[k] = [a + b for a, b in zip(kw_14.get(k, [0] * len(arr)), arr)]
            if sum(arr[-3:]) <= 0:
                continue
            sl_k = re.sub(r"(?:/index\.md|\.html)$", "", (p_s or "").split("?", 1)[0]).strip("/").rsplit("/", 1)[-1].lower()
            art_dt = (slug_map.get(sl_k) or {}).get("date", "")
            is_fresh, is_sleeper = bool(s14_7 and art_dt >= s14_7), bool(s14_0 and art_dt and art_dt < s14_0)
            st, nz, p7, r7 = compute_ols_velocity(arr), [v for v in arr if v > 0], sum(arr[:7]), sum(arr[7:])
            dbl_b = len(nz) >= 2 and nz[-1] >= 2 * nz[-2] and arr[-1] >= arr[-2]
            dbl_w = p7 >= 1 and r7 >= 2 * p7
            new_m = p7 == 0 and r7 >= 2 and len(nz) >= 2 and (ap in new_src_set or not is_fresh)
            if st["slope"] > 0 and (dbl_b or dbl_w or new_m):
                tag = f"SLEEPER 0->{r7}" if (new_m and is_sleeper) else (f"NEW-SRC 0->{r7}" if (new_m and ap in new_src_set) else (f"burst {nz[-2]}->{nz[-1]}" if dbl_b else (f"7d {p7}->{r7}" if dbl_w else f"multi-day 0->{r7}")))
                cracks.append((is_sleeper or (ap in new_src_set), dbl_b, r7 - p7, st["slope"], f"  - [CRACK {tag} | {ap}] {render_sparkline(arr, width=14)} {st['arrow']} {st['slope']:+.2f}/d (t+1={_river_next_day(arr):.1f}) -> {p_s} ({', '.join(kws[:3]) or 'surface'})"))
        ns_lines = [f"  - [NEW-REFERER RADAR | first={f0}..{l0}] {ap} -> {int(hm)} human clicks across {int(pc)} path(s)" for ap, f0, l0, hm, pc in new_src_rows[:min(3, top_k)]]
        ag_lines = [f"  - [{'LIVE-RAG' if int(isr) else 'AI-MD RADAR'} {agk} | {int(ad)}d, md={int(mdc)}/{int(tot)}] {ps} -> ({', '.join(_match_path_keywords(ps, slug_map)[:3]) or 'surface'})" for agk, dm, ps, _, _, tot, mdc, ad, isr in (cc.get("agent_cracks") or []) if str(dm or "").lower().rstrip(".").removeprefix("www.") in pub_doms][:min(4, top_k)]
        cv_lines = [f"  - [CONVERGENT B-TREE | {int(rn)} ref ({int(hn)} hum) x {int(an)} AI ({int(mn)} md)] {ps} -> ({', '.join(_match_path_keywords(ps, slug_map)[:3]) or 'surface'})" for dm, ps, rn, hn, an, mn in (cc.get("convergent_paths") or []) if str(dm or "").lower().rstrip(".").removeprefix("www.") in pub_doms][:min(3, top_k)]
        kw_vel = sorted(((compute_ols_velocity(v)["slope"], sum(v[7:]), k, v) for k, v in kw_14.items() if sum(v[-3:]) > 0 and compute_ols_velocity(v)["slope"] > 0 and sum(v) >= 2), reverse=True)[:min(4, top_k)]
        wd_lines = [f"  -{ln[3:]}" for ln in _format_wire_demand_lines(ext)]
        if ns_lines or cracks or ag_lines or cv_lines or kw_vel or wd_lines:
            out.append("1. ORTHOGONAL COMPOUND-KEY RADAR & RIGHT-EDGE DIRECTIONAL CRACKS (72h Active):")
            out.extend(ns_lines)
            out.extend(c[4] for c in sorted(cracks, reverse=True)[:min(4, top_k)])
            out.extend(ag_lines)
            out.extend(cv_lines)
            out.extend(wd_lines)
            out.extend(f"  - [RISING WIRE TOPIC] {k_nm}: {render_sparkline(v_arr, width=14)} ↗ {slp:+.2f}/d (7d {sum(v_arr[:7])}->{r7_k}, t+1={_river_next_day(v_arr):.1f})" for slp, r7_k, k_nm, v_arr in kw_vel)
        if "mikelev.in" in pub_doms:
            gsc_c = _load_gsc_portal_cache()
            q_rows, p_rows, ai_rows = (gsc_c.get("queries") or []), [r for r in (gsc_c.get("pages") or []) if 1.0 <= float(r[4]) <= 28.0 and int(r[1]) >= 15], (gsc_c.get("ai_pages") or [])
            if q_rows or p_rows or ai_rows:
                out.append("2. GSC STRIKING-DISTANCE QUERIES, AI OVERVIEWS (NO-POS), & PAGE-1/PAGE-2 DEMAND (28d Offline Cache):")
                out.extend(f"  - [GSC GEN-AI | pos=n/a | ai_impr={int(a_im)}, clk={int(a_cl)}] {p_s} -> ({', '.join(_match_path_keywords(p_s, slug_map)[:3]) or 'surface'})" for p_s, a_im, a_cl, *_ in ai_rows[:min(3, top_k)])
                out.extend(f"  - [GSC QUERY | pos={float(pos_f):.1f} | 14d {im0}->{im1} impr, {cl0}->{cl1} clk] \"{q_s}\" -> {bp}" for q_s, _, _, pos_f, im0, im1, cl0, cl1, bp in q_rows[:top_k])
                out.extend(f"  - [GSC PAGE | pos={float(pos_f):.1f} | impr={int(im_n)}, clk={int(cl_n)}] {p_s} -> ({', '.join(_match_path_keywords(p_s, slug_map)[:3]) or 'surface'})" for p_s, im_n, cl_n, _, pos_f in p_rows[:min(4, top_k)])
        dem_posts = [r for r in (ext.get("demand") or []) if str(r[1] or "").lower().rstrip(".").removeprefix("www.") in pub_doms and r[2] not in ("/live", "/live/", "/discord", "/discord/")]
        if dem_posts:
            out.append("3. VERIFIED MULTI-ENGINE HUMAN REFERRAL WINNERS (30d First-Party Wire):")
            out.extend(f"  - [{ap} | N={int(hits)}, P={int(ips)} IPs] {p_s} -> ({', '.join(_match_path_keywords(p_s, slug_map)[:3]) or 'surface'})" for ap, _, p_s, hits, _, ips, _ in dem_posts[:top_k])
    if bridges or surges:
        out.append("4. CORPUS MARKOV 'STEP INTO TRAFFIC' BRIDGES & RIVER SURGES:")
        out.extend(f"  - [BRIDGE lift={b_sc:.2f} | idle={age} turns | hits={hits}] {st_nm}" for b_sc, age, hits, st_nm in bridges)
        out.extend(f"  - [RIVER +{lft:.1f}x surge | {rc}/{len(rec_w)} recent posts] {top_nm}" for lft, rc, top_nm in surges[:min(3, top_k)])
    return "\n".join(out) if out else "(No active external demand signals in window; optimize strictly for reader stake and technical clarity.)"


_MARKOV_KATA_ROWS = (
    ("markov help", "Print this numbered Markov compass cheat sheet."),
    ("markov [-t BLOG]", "Topic transitions, HitTail bridges & ytlog."),
    ("markov brief", "72h directional cracks + GSC editorial brief."),
    ("markov funnel", "14d N/P sparklines, door airlocks & bundles."),
    ("markov gsc", "28d GSC zero-click tax vs. Honeybot wire hits."),
    ("markov radar [--ai]", "Compound-key referral radar (--links/--social)."),
    ("markov social", "Per-(platform, post) sparklines (--platform x)."),
    ("markov quests", "Zero-PII (day, actor_tag) L1->L3 party trails."),
    ("markov ytlog", "Live ba-BING waves, drops & double-take bursts."),
    ("markov outlines", "80/20 OUTLINE.md & shard matrix across blogs."),
    ("markov doc", "Emit standalone /katas/markov/ Markdown manual."),
)


def print_markov_guide() -> int:
    print("🎲 MARKOV & RIVER COMPASS (Operation Commitment & Consistency)")
    print("=" * 72)
    for idx, (cmd, desc) in enumerate(_MARKOV_KATA_ROWS, 1):
        print(f" {idx:2d}. {cmd:<20} {desc}")
    print("-" * 72)
    print("Series: markov <file.txt> | cat data | markov --stdin | --days N -k K")
    return 0


def build_markov_doc_md() -> str:
    rows_md = "\n".join(f"| `{cmd}` | {desc} |" for cmd, desc in _MARKOV_KATA_ROWS)
    return (
        "---\nlayout: page\ntitle: \"Prompt Fu Katas: The MARKOV & River Telemetry Compass\"\n"
        "permalink: /katas/markov/\ndescription: \"Self-generated CLI & web manual for the Markov transition, GSC portal-tax, and live broadcast compass (Operation Commitment & Consistency).\"\n---\n\n"
        "# The `markov` Kata: Corpus Transitions, Wire Velocity, & Broadcast Cybernetics\n\n"
        "Generated directly from `scripts/markov.py` (`markov doc`) under **Operation Commitment & Consistency**.\n\n"
        "## Quick-Reference Commands\n\n| Command | What It Does |\n| --- | --- |\n"
        f"{rows_md}\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Markov Transition Matrix & River Online Streaming ML CLI for context.txt."
    )
    parser.add_argument("source", nargs="?", default=None, help="Optional file path of series data.")
    parser.add_argument(
        "-t", "--target", action="append", default=None, metavar="SPEC",
        help="Target spec from blogs.json: key/alias, comma list, range, or all (repeatable; default: 1).",
    )
    parser.add_argument("-k", "--top", type=int, default=5, help="Top K transitions to show (default: 5).")
    parser.add_argument("--radar", action="store_true", help="Show newest Compound-Key (ref_apex, domain, path) discoveries.")
    parser.add_argument("--ai", action="store_true", help="Filter --radar to Search & AI referral velocity.")
    parser.add_argument("--links", action="store_true", help="Filter --radar to clickable non-search/non-AI referring web URLs.")
    parser.add_argument("--social", action="store_true", help="Show per-(platform, article) social sparklines, OLS slopes, & River velocity (or filter --radar).")
    parser.add_argument("--platform", type=str, default="", help="Filter --social to one platform (e.g. x, linkedin, youtube, reddit, hn, fb).")
    parser.add_argument("--by-domain", action="store_true", help="Aggregate --radar velocity by referring domain.")
    parser.add_argument("--days", type=int, default=30, help="Lookback window in days for --radar / --funnel (default: 30).")
    parser.add_argument("--funnel", action="store_true", help="Show daily directional sparklines (N/P), OLS slopes, & River/Markov funnel.")
    parser.add_argument("--quests", action="store_true", help="Show daily (day, actor_tag) Adventurer cohorts, door conversions, & party trails.")
    parser.add_argument("--ytlog", action="store_true", help="Show live /tmp/ytwatch.log ba-BING / BING-ba join-drop & wire-click cybernetics.")
    parser.add_argument("--ytlog-file", type=str, default="", help="Override ytwatch.log path for --ytlog testing.")
    parser.add_argument("--stdin", action="store_true", help="Read series observations from stdin.")
    parser.add_argument("--outlines", action="store_true", help="Show 80/20 OUTLINE.md & shard matrix across Jekyll tracks.")
    parser.add_argument("--gsc", action="store_true", help="Sync (when warm) & cross-join 28d GSC unclicked impressions vs. Honeybot wire demand.")
    parser.add_argument("--gsc-offline", action="store_true", help="Read cached GSC portal data without attempting headless OAuth refresh.")
    parser.add_argument("--brief", action="store_true", help="Print compact HitTail + 1->2 Sparkline Crack + GSC + Markov editorial demand brief.")
    parser.add_argument("--guide", action="store_true", help="Print numbered yt-style Markov compass cheat sheet.")
    parser.add_argument("--doc-md", action="store_true", help="Emit standalone /katas/markov/ Markdown manual.")
    parser.add_argument("--demo-series", action="store_true", help="Run built-in numeric time-series verification.")
    args = parser.parse_args(argv)
    target_spec = ",".join(args.target) if args.target else "1"
    src_cmd = (args.source or "").strip().lower()
    if args.guide or (src_cmd in ("help", "guide") and not Path(args.source).is_file()):
        return print_markov_guide()
    if args.doc_md or (src_cmd in ("doc", "docs", "doc-md") and not Path(args.source).is_file()):
        print(build_markov_doc_md(), end="")
        return 0
    if args.brief or (src_cmd == "brief" and not Path(args.source).is_file()):
        print(build_editorial_demand_brief(target_spec=target_spec, top_k=args.top))
        return 0
    if args.gsc or args.gsc_offline or (src_cmd == "gsc" and not Path(args.source).is_file()):
        gsc_days = 28 if "--days" not in sys.argv else args.days
        return run_gsc_portal_radar(target_spec=target_spec, days=gsc_days, top_k=max(10, args.top), offline=args.gsc_offline)
    if args.ytlog or (src_cmd == "ytlog" and not Path(args.source).is_file()):
        yt_top = 15 if ("-k" not in sys.argv and "--top" not in sys.argv) else args.top
        return run_ytlog_compass(log_path=args.ytlog_file or None, top_k=yt_top)
    if args.outlines or (src_cmd in ("outlines", "outline") and not Path(args.source).is_file()):
        return run_outlines_overview(target_spec=target_spec)
    if args.quests or (src_cmd in ("quests", "quest") and not Path(args.source).is_file()):
        q_days = 14 if "--days" not in sys.argv else args.days
        q_top = 10 if ("-k" not in sys.argv and "--top" not in sys.argv) else args.top
        return run_quest_party_roster(target_spec=target_spec, days=q_days, top_k=q_top)
    if args.funnel or (src_cmd in ("funnel", "sparklines") and not Path(args.source).is_file()):
        return run_funnel_compass(days=14 if "--days" not in sys.argv else args.days, top_k=args.top)
    if (args.social or args.platform or (src_cmd == "social" and not Path(args.source).is_file())) and not (args.radar or args.by_domain):
        soc_days = 14 if "--days" not in sys.argv else args.days
        soc_top = 12 if ("-k" not in sys.argv and "--top" not in sys.argv) else args.top
        return run_social_article_velocity(target_spec=target_spec, days=soc_days, top_k=soc_top, platform=args.platform, target_explicit=bool(args.target))
    if args.radar or args.ai or args.links or args.social or args.by_domain or (src_cmd == "radar" and not Path(args.source).is_file()):
        return run_referral_radar(target_spec=target_spec, days=args.days, top_k=max(15, args.top), links_only=args.links, ai_only=args.ai, social_only=args.social, by_domain=args.by_domain)

    if args.demo_series:
        return run_demo_series()
    if args.stdin:
        return analyze_generic_series(sys.stdin.read().splitlines(), label="stdin", top_k=args.top)
    if args.source:
        p = Path(args.source).expanduser()
        if not p.is_file():
            print(f"❌ markov: file not found: {p}", file=sys.stderr)
            return 1
        return analyze_generic_series(p.read_text(encoding="utf-8").splitlines(), label=p.name, top_k=args.top)
    return analyze_corpus_shards(target_spec=target_spec, top_k=args.top)


if __name__ == "__main__":
    sys.exit(main())
