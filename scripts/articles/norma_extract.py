#!/usr/bin/env python3
"""
norma_extract.py — The Pinball Plunger for Norma Centroid Storytime Extractions.

Unties the Jukebox Coin nested-dependency knot in two plain-Python steps:
  1. CANDIDATE RADAR: Scans `_posts/` + `_posts/_context/*.json` shards to rank
     un-minted articles (#1..#N) against the Three Commercial Pillars:
       • RFC_9110 : Section 12 HTTP Content Negotiation (`Accept: text/markdown`)
       • RFC_9111 : Bimodal CDN Edge Caching (`Vary: Accept`, ADNS/O2O, 3-Hop Web)
       • SUNPUG   : `sunpug.io` Self-Replicating Nix/Python/vim/git Workbench
  2. PINBALL PLUNGER: Strips bulky code diffs via `articleizer.strip_fences()`,
     assembles a clipboard-ready 900–1,200 word 3-Voice Socratic Puppet-Theater
     extraction prompt (`Norma Centroid` intro/headings + `**Me**:` / `**Gemini**:`
     parable turns + Kuhnian below-the-fold trapdoor), and saves validated masters
     into `_posts/_abstracts/<YYYY-MM-DD-slug>.md` (the single source projected to
     Honeybot Storytime and `SunPug.io`).
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import articleizer
import common

STORYTIME_MIN_WORDS = 900
STORYTIME_MAX_WORDS = 1200
CSUITE_MIN_WORDS, CSUITE_MAX_WORDS = 250, 655
LINKEDIN_MIN_WORDS, LINKEDIN_MAX_WORDS = 110, 360

PILLAR_TERMS = {
    "RFC_9110": (
        "rfc 9110",
        "content negotiation",
        "text/markdown",
        "accept: text/markdown",
        "markdown feed",
        "section 12",
    ),
    "RFC_9111": (
        "rfc 9111",
        "vary: accept",
        "edge caching",
        "bimodal",
        "cloudflare o2o",
        "authoritative dns",
        "adns",
        "three-hop",
        "3-hop",
    ),
    "SUNPUG": (
        "sunpug",
        "von neumann",
        "magic cookie",
        "nix flake",
        "install.sh",
        "local-first",
        "reproducible",
    ),
}

_KV_RE = re.compile(r"^([A-Za-z0-9_]+)\s*:\s*(.*?)\s*$")
_RAW_LIQUID_RE = re.compile(r"^\s*\{%\s*(?:raw|endraw)\s*%\}\s*$", re.MULTILINE)
_WEEBO_CUE_RE = re.compile(r"\[\[\[weebo:([^\]]+)\]\]\]", re.IGNORECASE)
ABSTRACTS_SUBDIR = "_abstracts"
BRIEFS_SUBDIR = "_briefs"
LINKEDIN_SUBDIR = "_linkedin"
LINKEDIN_CHART_LATEST = Path.home() / "Downloads" / "linkedin_chart_latest.png"
_CSUITE_FORBIDDEN_RE = re.compile(r"(?:\*\*Me\*\*\s*:|\*\*MikeLev\.in\*\*\s*:|\*\*Gemini[^*]*\*\*\s*:|\[\[\[weebo:|shipmunk|norma centroid|foo_files\.py|trimnoir|mikelev\.in)", re.IGNORECASE)
_LINKEDIN_FORBIDDEN_RE = re.compile(r"(?:\*\*Me\*\*\s*:|\*\*MikeLev\.in\*\*\s*:|\*\*Gemini[^*]*\*\*\s*:|\[\[\[weebo:|shipmunk|norma centroid|foo_files\.py|trimnoir|apply\.py)", re.IGNORECASE)
_TICKER_STOPWORDS = frozenset({
    "THE", "A", "AN", "AND", "OR", "BUT", "FOR", "NOR", "ON", "AT", "TO", "FROM",
    "BY", "WITH", "IN", "OF", "INTO", "OVER", "AFTER", "UNDER", "HOW", "WHY", "WHAT",
    "WHEN", "WHERE", "WHO", "YOUR", "OUR", "MY", "THIS", "THAT", "IS", "ARE", "WAS",
    "WERE", "BE", "IT", "ITS", "AS", "VS", "VIA", "KILL", "KILLING", "KILLS", "RETIRE",
    "RETIRING", "AUTOMATED", "BUILDING", "MAKING", "USING", "TURNING",
})
_OPENING_ACRONYM_ALLOWLIST = _TICKER_STOPWORDS | frozenset({
    "AI", "ALL", "ALWAYS", "AM", "ANY", "BIG", "BOTH", "CA", "CEO", "DC", "DO", "DONE",
    "DR", "END", "EU", "EVEN", "EVER", "FAST", "FIRST", "FREE", "FULL", "GO", "GOOD",
    "HERE", "HIGH", "HUGE", "ID", "II", "III", "IV", "JUST", "LAST", "LIVE", "LONG",
    "MENU", "MORE", "MOST", "MR", "MRS", "MS", "MUCH", "MUST", "NEVER", "NEW", "NEXT",
    "NO", "NONE", "NOT", "NOW", "NY", "OFF", "OK", "OLD", "ONE", "ONLY", "OPEN", "OS",
    "OUT", "OWN", "PAGE", "PC", "PM", "PURE", "REAL", "SAME", "SEE", "SO", "STILL",
    "STOP", "SURE", "THEN", "TIME", "TOO", "TOP", "TRUE", "TV", "TWO", "UK", "UN",
    "UP", "US", "USA", "VERY", "VI", "WAIT", "WAY", "WELL", "WORK", "YES", "YET",
    "YOU", "ZERO",
})
_ACRONYM_TOKEN_RE = re.compile(r"\b(?:[A-Z]{2,6}|[A-Z]\d[A-Z0-9]{1,4}|[A-Z]{2,4}\d{1,2})\b")


def _has_nearby_initial_expansion(window: str, acr: str, match_span: tuple[int, int]) -> bool:
    target = [("t" if c == "2" else ("f" if c == "4" else c.lower())) for c in acr if c.isalpha() or c in "24"]
    if len(target) < 2 or len(target) != len(acr):
        return False
    left_w = re.findall(r"[A-Za-z0-9]+", window[: match_span[0]])[-10:]
    right_w = re.findall(r"[A-Za-z0-9]+", window[match_span[1] :])[:10]
    words = [w for w in (left_w + right_w) if w != acr]
    n_t = len(target)
    for i in range(len(words)):
        chunk = words[i : i + n_t + 2]
        if len(chunk) < n_t:
            break
        t_idx, matched = 0, []
        for w in chunk:
            if w[0].lower() == target[t_idx]:
                matched.append(w)
                t_idx += 1
                if t_idx == n_t:
                    break
        if t_idx == n_t and sum(1 for w in matched if w[0].isupper() or len(w) >= 4) >= max(1, n_t - 1):
            return True
    return False


def find_unexplained_opening_acronyms(text: str, max_sentences: int = 5) -> list[str]:
    """Return technical acronyms used in the first N prose sentences without plain-English expansion."""
    raw = (text or "").replace("\r\n", "\n").strip()
    body = raw.split("\n---\n", 1)[1] if raw.startswith("---\n") and "\n---\n" in raw[4:] else raw
    body = re.sub(r"(?ms)^[ \t]*`{3,}[^\n]*\n.*?^[ \t]*`{3,}[ \t]*$", " ", body)
    body = _WEEBO_CUE_RE.sub(" ", body)
    body = re.sub(r"(?m)^[ \t]*#{1,6}[ \t]+.*$", " ", body)
    body = re.sub(r"(?m)^\*\*(?:Me|Gemini[^*]*|Mike[^*]*)\*\*\s*:\s*", "", body)
    body = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body)
    prose = " ".join(body.split())
    if not prose:
        return []
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", prose) if s.strip()]
    window = " ".join(sents[: max(1, int(max_sentences))])
    flagged, seen = [], set()
    for m in _ACRONYM_TOKEN_RE.finditer(window):
        acr = m.group(0)
        if acr in _OPENING_ACRONYM_ALLOWLIST or acr in seen:
            continue
        seen.add(acr)
        esc = re.escape(acr)
        glossed = bool(
            re.search(rf"\b{esc}(?:\s+\d+)?\s*\([^)]{{4,}}\)", window)
            or re.search(rf"\w+\s+\w+\s*\(\s*{esc}(?:\s+\d+)?\s*\)", window)
            or re.search(
                rf"\b{esc}(?:\s+\d+)?\s*(?:—|--|,?\s+(?:meaning|short for|stands for|which stands for|which means|the standard|or\s+a\b|or\s+the\b))",
                window,
                re.IGNORECASE,
            )
            or _has_nearby_initial_expansion(window, acr, m.span())
        )
        if not glossed:
            flagged.append(acr)
    return flagged


def derive_ticker_tag(meta: dict, title: str = "", slug: str = "", max_chars: int = 18) -> str:
    """Resolve a <=18-char 1-2 word uppercase LED ticker topic tag from frontmatter or slug/title."""
    explicit = str((meta or {}).get("ticker_tag") or "").strip().upper()
    explicit = " ".join(re.sub(r"[^A-Z0-9 ./+&:#!?'-]+", " ", explicit).split())
    if explicit:
        return explicit[:max_chars].rstrip()
    src = (slug or "").split("/")[-1].replace("-", " ") or title
    toks = [t.upper() for t in re.findall(r"[A-Za-z0-9]+", src) if t.upper() not in _TICKER_STOPWORDS]
    if not toks:
        return "STORY-TIME"
    if len(toks) >= 2 and len(f"{toks[0]} {toks[1]}") <= max_chars:
        return f"{toks[0]} {toks[1]}"
    return toks[0][:max_chars]


def _enrolled_weebo_stems(limit: int = 16) -> list[str]:
    """Return enrolled local Weebo shorthand stems so the AI Editor can reuse existing assets."""
    scripts_dir = str(Path(__file__).resolve().parents[1])
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    try:
        import weebo
        stems = []
        for lbl, p in weebo.list_shorthand_assets(limit=limit):
            s = "seal" if lbl.startswith("seal ") else p.stem
            if s not in stems:
                stems.append(s)
        return stems or ["seal"]
    except Exception:
        return ["seal"]


def extract_weebo_cues(text: str) -> list[tuple[str, str]]:
    """Extract (stem, duration_s) tuples from inline `[[[weebo:stem[:sec]]]]` cues in Markdown body."""
    body = text.split("\n---\n", 1)[1] if text.startswith("---\n") and "\n---\n" in text[4:] else text
    cues = []
    for raw_spec in _WEEBO_CUE_RE.findall(body):
        spec = raw_spec.strip()
        stem, dur = spec.rsplit(":", 1) if ":" in spec else (spec, "2.5")
        cues.append((stem.strip(), dur.strip() or "2.5"))
    return cues


def extract_weebo_brief(meta: dict, body_text: str = "") -> list[dict]:
    """Combine inline `[[[weebo:...]]]` cues and `weebo_N_*` frontmatter keys with local enrollment status."""
    enrolled_low = {s.lower() for s in _enrolled_weebo_stems(limit=100)}
    cues = extract_weebo_cues(body_text)
    fm_slots = [int(m.group(1)) for k in (meta or {}) if (m := re.match(r"^weebo_(\d+)_(?:cue|search)$", str(k)))]
    n_slots = max([len(cues), *fm_slots, 0])
    rows = []
    for idx in range(n_slots):
        slot = idx + 1
        stem, dur = cues[idx] if idx < len(cues) else ("", "2.5")
        if not stem:
            parsed = extract_weebo_cues(str((meta or {}).get(f"weebo_{slot}_cue") or ""))
            if parsed:
                stem, dur = parsed[0]
        if not stem:
            continue
        rows.append({
            "slot": slot,
            "phase": "PRE-BREAK" if slot == 1 else ("POST-BREAK" if slot == 2 else f"CUE-{slot}"),
            "cue": f"[[[weebo:{stem}:{dur}]]]",
            "stem": stem,
            "duration": dur,
            "kind": str((meta or {}).get(f"weebo_{slot}_kind") or "blip_meme").strip(),
            "search": str((meta or {}).get(f"weebo_{slot}_search") or "").strip(),
            "enrolled": stem.lower() in enrolled_low,
        })
    return rows


def format_weebo_brief_report(brief_rows: list[dict], article_id: int | None = None) -> str:
    """Format operator search queries and `weeboh` staging commands for a parable's Weebo cues."""
    if not brief_rows:
        return ""
    lines = [f"🤖 Operation Weebo Sourcing Brief (#{article_id or '?'})"]
    for r in brief_rows:
        st = "✅ ENROLLED" if r["enrolled"] else f"🔎 STAGE -> weeboh ~/Downloads/{r['stem']}.png {r['duration']}"
        lines.append(f"   • [{r['phase']} | {r['kind']}] {r['cue']} ({st})")
        if r["search"]:
            lines.append(f"     ↳ Search: {r['search']}")
    return "\n".join(lines)


def abstract_path_for_post(md_path: Path) -> Path:
    """Return the 1-to-1 `_posts/_abstracts/<YYYY-MM-DD-slug>.md` master path."""
    p = Path(md_path).expanduser().resolve()
    return p.parent / ABSTRACTS_SUBDIR / p.name


def brief_path_for_post(md_path: Path) -> Path:
    """Return the 1-to-1 `_posts/_briefs/<YYYY-MM-DD-slug>.md` executive brief path."""
    p = Path(md_path).expanduser().resolve()
    return p.parent / BRIEFS_SUBDIR / p.name


def linkedin_path_for_post(md_path: Path) -> Path:
    """Return the 1-to-1 `_posts/_linkedin/<YYYY-MM-DD-slug>.md` Trojan-horse LinkedIn post path."""
    p = Path(md_path).expanduser().resolve()
    return p.parent / LINKEDIN_SUBDIR / p.name


def _collect_linkedin_wire_metrics() -> dict:
    """Gather reconciled 28-30d GSC v1 + Honeybot SQLite wire metrics with offline cache fallback."""
    import subprocess
    gsc_p = common.CONFIG_DIR / "gsc_portal_cache.json"
    gsc = json.loads(gsc_p.read_text(encoding="utf-8")) if gsc_p.is_file() else {}
    gsc_impr = int(gsc.get("total_impr") or 20220)
    gsc_clk = int(gsc.get("total_clicks") or 44)
    ai_impr = int(gsc.get("ai_total_impr") or 1067)
    ai_clk = int(gsc.get("ai_total_clicks") or 2)
    span_s = f"{gsc.get('start', '2026-11-30')} .. {gsc.get('end', '2026-12-27')}"
    named_md, stealth_md, kagi_hum, goog_hum = 28206, 55906, 120, 57
    scripts_dir = str(Path(__file__).resolve().parents[1])
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    try:
        import markov as _markov
        ext = _markov._fetch_honeybot_referrals(days=30, limit=120, force_refresh=False)
        wd_txt = "\n".join(_markov._format_wire_demand_lines(ext))
        m_n, m_s = re.search(r"named_ai=(\d+)", wd_txt), re.search(r"stealth_browser=(\d+)", wd_txt)
        if m_n and m_s:
            named_md, stealth_md = int(m_n.group(1)), int(m_s.group(1))
    except Exception:
        pass
    try:
        sql = "SELECT COALESCE(SUM(CASE WHEN ref_apex='kagi.com' THEN human_count ELSE 0 END),0), COALESCE(SUM(CASE WHEN ref_apex LIKE 'google.%' THEN human_count ELSE 0 END),0) FROM referrer_daily_logs WHERE date >= date('now','-28 days');"
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3", common.HONEYBOT_SSH_HOST, f'sqlite3 ~/www/mikelev.in/honeybot.db "{sql}"'], capture_output=True, text=True, timeout=5, check=False)
        pts = (r.stdout or "").strip().split("|")
        if r.returncode == 0 and len(pts) == 2 and pts[0].isdigit() and pts[1].isdigit() and (int(pts[0]) + int(pts[1])) > 0:
            kagi_hum, goog_hum = int(pts[0]), int(pts[1])
    except Exception:
        pass
    return {"gsc_impr": gsc_impr, "gsc_clk": gsc_clk, "ai_impr": ai_impr, "ai_clk": ai_clk, "named_md": named_md, "stealth_md": stealth_md, "kagi_hum": kagi_hum, "goog_hum": goog_hum, "span": span_s}


def render_linkedin_chart(out_path: Path | None = None, headline: str = "", metrics: dict | None = None) -> dict:
    """Render a 1200x1350 (4:5) Tremor-style dark-slate Bento Dual-Donut + BarList PNG for LinkedIn."""
    import math
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import FancyBboxPatch
    m = dict(metrics or _collect_linkedin_wire_metrics())
    dest = Path(out_path).expanduser().resolve() if out_path else LINKEDIN_CHART_LATEST
    dest.parent.mkdir(parents=True, exist_ok=True)
    g_imp, g_clk, a_imp, a_clk = max(int(m["gsc_impr"]), 1), int(m["gsc_clk"]), max(int(m["ai_impr"]), 1), int(m["ai_clk"])
    n_md, s_md, k_hum, g_hum = int(m["named_md"]), int(m["stealth_md"]), int(m["kagi_hum"]), int(m["goog_hum"])
    tot_md = max(n_md + s_md, 1)
    z_pct, s_pct, k_rat = 100.0 * (1.0 - min(g_clk / g_imp, 1.0)), 100.0 * (s_md / tot_md), k_hum / max(g_hum, 1)
    fig = Figure(figsize=(8.0, 9.0), dpi=150, facecolor="#090d16")
    canvas = FigureCanvasAgg(fig)
    renderer = canvas.get_renderer()
    bg_ax = fig.add_axes([0, 0, 1, 1], facecolor="#090d16")
    bg_ax.set_axis_off()
    for y0, h0 in ((0.50, 0.355), (0.065, 0.395)):
        bg_ax.add_patch(FancyBboxPatch((0.04, y0), 0.92, h0, boxstyle="round,pad=0.012,rounding_size=0.02", facecolor="#111827", edgecolor="#1f2937", linewidth=1.5, transform=bg_ax.transAxes))
    raw_head = " ".join((headline or "").split()) or f"{z_pct:.1f}% Search Enclosure vs. {tot_md / 1000.0:.1f}K Unseen AI Reads"
    max_head_px = fig.bbox.width * 0.91
    t_kick = bg_ax.text(0.045, 0.958, "FIRST-PARTY ORIGIN WIRE STUDY  •  THE JS-BLIND ANALYTICS GAP", color="#38bdf8", fontsize=9.5, fontweight="bold")
    t_head = bg_ax.text(0.045, 0.918, raw_head, color="#f8fafc", fontsize=14.5, fontweight="bold")
    fs_h = 14.5
    while fs_h > 10.5 and t_head.get_window_extent(renderer=renderer).width > max_head_px:
        fs_h = round(fs_h - 0.5, 2)
        t_head.set_fontsize(fs_h)
    sub_y = 0.886
    if t_head.get_window_extent(renderer=renderer).width > max_head_px and " " in raw_head:
        words = raw_head.split(" ")
        k_best = min(range(1, len(words)), key=lambda k: abs(len(" ".join(words[:k])) - len(" ".join(words[k:]))))
        t_kick.set_position((0.045, 0.966))
        t_head.set_text(" ".join(words[:k_best]) + "\n" + " ".join(words[k_best:]))
        t_head.set_position((0.045, 0.950))
        t_head.set_verticalalignment("top")
        t_head.set_linespacing(1.18)
        fs_h = 12.5
        t_head.set_fontsize(fs_h)
        while fs_h > 8.5 and t_head.get_window_extent(renderer=renderer).width > max_head_px:
            fs_h = round(fs_h - 0.5, 2)
            t_head.set_fontsize(fs_h)
        sub_y = 0.882
    bg_ax.text(0.045, sub_y, f"Raw Nginx/SQLite Origin Logs vs. Google Search Console v1 API  ({m['span']})", color="#94a3b8", fontsize=9.1)
    ring_w = 0.23
    r_in = round(1.0 - ring_w, 4)

    def _populate_donut(ax, vals, cols, top_lbl, big_s, big_col, mid_s, sub_s, edge_kw):
        ax.set(aspect="equal")
        ax.pie(vals, colors=cols, startangle=90, counterclock=False, wedgeprops={"width": ring_w, **edge_kw})
        ax.apply_aspect()
        ax.text(0, 1.18, top_lbl, ha="center", va="center", color="#cbd5e1", fontsize=9.5, fontweight="bold")
        ax.text(0, 0.15, big_s, ha="center", va="center", color=big_col, fontsize=20.5, fontweight="bold")
        ax.text(0, -0.07, mid_s, ha="center", va="center", color="#f1f5f9", fontsize=9.0, fontweight="bold")
        t_sub = ax.text(0, -0.23, sub_s, ha="center", va="center", color="#94a3b8", fontsize=7.4)
        inv = ax.transData.inverted()
        fs_s = 7.4
        while fs_s > 5.2:
            bb = t_sub.get_window_extent(renderer=renderer)
            (x0, y0), (x1, y1) = inv.transform([(bb.x0, bb.y0), (bb.x1, bb.y1)])
            if math.hypot(max(abs(x0), abs(x1)), max(abs(y0), abs(y1))) <= r_in - 0.065:
                break
            fs_s = round(fs_s - 0.25, 2)
            t_sub.set_fontsize(fs_s)
        bb = t_sub.get_window_extent(renderer=renderer)
        (x0, y0), (x1, y1) = inv.transform([(bb.x0, bb.y0), (bb.x1, bb.y1)])
        return round(math.hypot(max(abs(x0), abs(x1)), max(abs(y0), abs(y1))), 4)

    rad_l = _populate_donut(fig.add_axes([0.06, 0.515, 0.42, 0.285]), [max(g_imp - g_clk, 0), max(g_clk, 1)], ["#273449", "#fb7185"], "GOOGLE SEARCH PORTAL", f"{z_pct:.1f}%", "#fb7185", "Zero-Click Wall", f"{g_clk:,} clicks / {g_imp:,} impr", {"linewidth": 0})
    rad_r = _populate_donut(fig.add_axes([0.52, 0.515, 0.42, 0.285]), [max(s_md, 1), max(n_md, 1)], ["#f59e0b", "#06b6d4"], "FIRST-PARTY MARKDOWN WIRE", f"{tot_md / 1000.0:.1f}K", "#38bdf8", "Direct .md Reads", f"{s_pct:.0f}% stealth • {100.0 - s_pct:.0f}% named AI", {"edgecolor": "#111827", "linewidth": 2.0})
    bg_ax.text(0.065, 0.436, "30-DAY CHANNEL REALITY CHECK  (LOG-SCALED REACH & VERIFIED HUMAN YIELD)", color="#cbd5e1", fontsize=9.2, fontweight="bold")
    rows = [
        ("Stealth Browser AI Scrapers  (0% JS • RFC 9110 .md)", s_md, f"{s_md:,} reads", "#f59e0b"),
        ("Named AI Crawlers  (Meta, Claude, Apple, Exa .md)", n_md, f"{n_md:,} reads", "#06b6d4"),
        (f"Google Classic SERP  ({100.0 * g_clk / g_imp:.2f}% CTR Outbound Ration)", g_imp, f"{g_imp:,} -> {g_clk} clicks", "#64748b"),
        (f"Google AI Overviews  ({100.0 * a_clk / a_imp:.2f}% CTR • Rank Omitted)", a_imp, f"{a_imp:,} -> {a_clk} clicks", "#a855f7"),
        ("Paid Search Escape Valve  (Kagi vs. Google Humans)", k_hum, f"{k_hum} Kagi vs. {g_hum} Google ({k_rat:.1f}x)", "#10b981"),
    ]
    ax_b = fig.add_axes([0.065, 0.075, 0.87, 0.34], facecolor="#111827")
    ax_b.set_xlim(0, 1.0)
    ax_b.set_ylim(-0.45, len(rows) - 0.15)
    ax_b.set_axis_off()
    denom = math.log10(max(r[1] for r in rows) + 10.0)
    for idx, (lbl, val, badge, col) in enumerate(reversed(rows)):
        fill = max(0.06, min(1.0, math.log10(max(val, 1) + 10.0) / denom))
        ax_b.barh(idx - 0.12, 1.0, height=0.28, color="#1e293b", edgecolor="none")
        ax_b.barh(idx - 0.12, fill, height=0.28, color=col, edgecolor="none")
        ax_b.text(0.0, idx + 0.18, lbl, va="bottom", ha="left", color="#e2e8f0", fontsize=8.8, fontweight="normal")
        ax_b.text(1.0, idx + 0.18, badge, va="bottom", ha="right", color=col if col != "#64748b" else "#cbd5e1", fontsize=8.8, fontweight="bold")
    foot_s = "Data: RFC9110" + ".org Commerce-Bot Honeypot  •  First-Party Nginx/SQLite Wire + GSC v1 API  •  MikeLev" + ".in"
    bg_ax.text(0.045, 0.022, foot_s, color="#94a3b8", fontsize=8.4)
    head_px = round(t_head.get_window_extent(renderer=renderer).width, 1)
    fig.savefig(str(dest), dpi=150, facecolor=fig.get_facecolor())
    return {**m, "chart_path": str(dest), "bytes": dest.stat().st_size, "headline_rendered": t_head.get_text(), "headline_px": head_px, "donut_inner_r": r_in, "donut_sub_max_r": max(rad_l, rad_r)}


def _read_header_and_preview(md_path: Path) -> dict:
    """Stream YAML frontmatter + a 2 KB body preview without parsing full posts."""
    meta = {}
    body_preview = ""
    has_fm = False
    try:
        with open(md_path, "r", encoding="utf-8", errors="replace") as f:
            if f.readline().strip() == "---":
                for line in f:
                    if line.strip() == "---":
                        has_fm = True
                        break
                    m = _KV_RE.match(line.rstrip("\r\n"))
                    if m and m.group(1) not in meta:
                        meta[m.group(1)] = m.group(2).strip().strip("'\"")
                if has_fm:
                    body_preview = f.read(2048)
    except OSError:
        pass
    return {"has_fm": has_fm, "meta": meta, "body_preview": body_preview}


def score_pillars(title_text: str, meta_text: str) -> tuple[int, list[str]]:
    """Score text against the 3 commercial pillars; return (score, matched_pillars)."""
    t_low = (title_text or "").lower()
    m_low = (meta_text or "").lower()
    matched = []
    score = 0
    for pillar, terms in PILLAR_TERMS.items():
        t_hits = sum(1 for term in terms if term in t_low)
        m_hits = sum(1 for term in terms if term in m_low)
        if t_hits or m_hits:
            matched.append(pillar)
            score += (t_hits * 3) + (m_hits * 2)
    if len(matched) == 2:
        score += 4
    elif len(matched) == 3:
        score += 8
    return score, matched


def _wire_demand_by_slug() -> dict[str, tuple[int, int, int]]:
    """Return {slug_lower: (human_ips_P, reader_hops_and_convs, ai_plus_stealth_md)} from markov cache/SSH."""
    scripts_dir = str(Path(__file__).resolve().parents[1])
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    try:
        import markov as _markov
        ext = _markov._fetch_honeybot_referrals(days=30, limit=120, force_refresh=False)
    except Exception:
        return {}
    p_by_s, h_by_s, m_by_s = {}, {}, {}
    for row in (ext.get("demand") or []):
        if str(row[1] or "").lower().rstrip(".").removeprefix("www.") == "mikelev.in":
            sl = re.sub(r"(?:/index\.md|\.html)$", "", str(row[2] or "").split("?", 1)[0]).strip("/").rsplit("/", 1)[-1].lower()
            if sl:
                p_by_s[sl] = p_by_s.get(sl, 0) + int(row[5] or 0)
    wd = ext.get("wire_demand") or {}
    for pv, n_md, s_md, _ in (wd.get("ai_md_paths") or []):
        sl = re.sub(r"(?:/index\.md|\.html)$", "", str(pv or "").split("?", 1)[0]).strip("/").rsplit("/", 1)[-1].lower()
        if sl:
            m_by_s[sl] = m_by_s.get(sl, 0) + int(n_md or 0) + int(s_md or 0)
    for sa, sb, cnt in (wd.get("post_hops") or []):
        for s_k in (str(sa).lower(), str(sb).lower()):
            if s_k:
                h_by_s[s_k] = h_by_s.get(s_k, 0) + int(cnt or 0)
    for sa, _, cnt in (wd.get("post_convs") or []):
        s_k = str(sa).lower()
        if s_k:
            h_by_s[s_k] = h_by_s.get(s_k, 0) + 2 * int(cnt or 0)
    keys = set(p_by_s) | set(h_by_s) | set(m_by_s)
    return {k: (p_by_s.get(k, 0), h_by_s.get(k, 0), m_by_s.get(k, 0)) for k in keys}


def rank_candidates(posts_dir: Path, limit: int = 10, pillars_only: bool = False, csuite: bool = False, demand: bool = False, linkedin: bool = False) -> list[dict]:
    """Return un-minted Storytime, C-Suite, or LinkedIn candidates (newest-first, wire-demand, or 3-Pillar ranked)."""
    pdir = Path(posts_dir).expanduser().resolve()
    if not pdir.is_dir():
        return []
    ctx_dir = pdir / "_context"
    wire_map = _wire_demand_by_slug() if demand else {}
    candidates = []
    for fname in sorted(os.listdir(pdir)):
        if not common._DATED_POST_RE.match(fname):
            continue
        md_path = pdir / fname
        info = _read_header_and_preview(md_path)
        if not info["has_fm"]:
            continue
        meta = info["meta"]
        if meta.get("aside", "").lower() in ("true", "yes", "1"):
            continue
        if linkedin:
            if meta.get("linkedin_post", "").lower() in ("true", "yes", "1") or linkedin_path_for_post(md_path).is_file():
                continue
        elif csuite:
            if meta.get("csuite_brief", "").lower() in ("true", "yes", "1") or brief_path_for_post(md_path).is_file():
                continue
        else:
            if meta.get("jukebox_coin", "").lower() in ("true", "yes", "1"):
                continue
            if meta.get("storytime", "").lower() in ("false", "no", "0", "off", "aside"):
                continue
            if abstract_path_for_post(md_path).is_file():
                continue
        raw_aid = meta.get(common.ARTICLE_ID_KEY, "").split("#", 1)[0].strip()
        aid = int(raw_aid) if raw_aid.isdigit() and int(raw_aid) > 0 else 0
        if aid == 911:
            continue
        stem = md_path.stem
        slug = stem[11:] if len(stem) > 11 else stem
        title = meta.get("title") or slug
        shard_blob = ""
        shard_path = ctx_dir / f"{stem}.json"
        if shard_path.is_file():
            try:
                sh = json.loads(shard_path.read_text(encoding="utf-8"))
                shard_blob = " ".join([
                    str(sh.get("s") or ""),
                    " ".join(sh.get("kw") or []),
                    " ".join(sh.get("sub") or []),
                ])
            except Exception:
                shard_blob = ""
        meta_blob = " ".join([
            shard_blob,
            meta.get("meta_description", ""),
            meta.get("meta_keywords", ""),
            meta.get("description", ""),
            info["body_preview"] if not shard_blob else "",
        ])
        score, pillars = score_pillars(title, meta_blob)
        if pillars_only and score <= 0:
            continue
        w_p, w_h, w_m = wire_map.get(slug.lower(), (0, 0, 0))
        candidates.append({
            "article_id": aid,
            "score": score,
            "pillars": pillars,
            "wire_p": w_p,
            "wire_hops": w_h,
            "wire_md": w_m,
            "date": fname[:10],
            "slug": slug,
            "title": title,
            "path": str(md_path),
        })
    if demand:
        candidates.sort(key=lambda c: (-c["wire_p"], -c["wire_hops"], -c["wire_md"], -c["score"], -c["article_id"], c["slug"]))
    elif pillars_only:
        candidates.sort(key=lambda c: (-c["score"], -c["article_id"], c["slug"]))
    else:
        candidates.sort(key=lambda c: (c["date"], c["article_id"], c["slug"]), reverse=True)
    return candidates[: max(1, int(limit))]


def build_extraction_prompt(md_path: Path) -> dict:
    """Strip code fences and build the Norma Centroid Storytime extraction prompt."""
    path = Path(md_path).expanduser().resolve()
    raw = path.read_text(encoding="utf-8", errors="replace")
    fm_block, body = "", raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            fm_block, body = parts[1], parts[2]
    aid = common.read_article_id(path) or 0
    info = _read_header_and_preview(path)
    title = info["meta"].get("title") or path.stem
    permalink = info["meta"].get("permalink") or f"/futureproof/{path.stem[11:]}/"
    clean_body = _RAW_LIQUID_RE.sub("", body).strip()
    lean_body, fences_stripped = articleizer.strip_fences(clean_body)
    _, pillars = score_pillars(title, f"{fm_block}\n{lean_body[:4000]}")
    suggested_tag = derive_ticker_tag(info["meta"], title=title, slug=path.stem[11:])
    enrolled_hint = ", ".join(_enrolled_weebo_stems(limit=12))
    coin_cmd = str(aid) if aid else "<ID>"
    canon_url = "https://" + f"mikelev.in{permalink}"
    sunpug_cmd = "curl -fsSL https://" + "sunpug.io | less"
    prompt = (
        "You are crafting a SEED-GROUNDED 3-VOICE SOCRATIC PUPPET-THEATER ABSTRACT\n"
        "for Honeybot YouTube Storytime and the newcomer-facing SunPug.io blog.\n"
        "Do NOT copy or summarize the author's raw workshop rambling verbatim, and do\n"
        "NOT write a single-voice monologue. Use the primary lab receipt below as your\n"
        "factual seed to write BRAND-NEW, entertaining, plain-English Socratic dialogue\n"
        "with a clear parable/moral for smart newcomers in the middle of the bell curve.\n\n"
        f"SOURCE ARTICLE: #{aid} — {title}\n"
        f"CANONICAL LAB RECEIPT: {canon_url}\n"
        f"OPTIONAL PILLAR HOOKS: {', '.join(pillars) or 'GENERAL_GOOD_READ (philosophy, craft, or systems parable)'}\n\n"
        "NORMA CENTROID 'GOOD READ' FILTER (ARCHAEOLOGIST FROM THE FUTURE — ZERO WASTED SYLLABLES):\n"
        "- An article does NOT need to be about RFC 9110, RFC 9111, or SunPug to earn a Jukebox Coin.\n"
        "  ANY genuine discovery, engineering reversal, craft lesson, or philosophical insight that makes\n"
        "  a compelling, memorable YouTube Storytime episode for a smart newcomer ('Normie') qualifies.\n"
        "- Zero wasted syllables: translate insider jargon, strip internal repo plumbing, and earn every\n"
        "  sentence with curiosity, clarity, and Norma's sawtooth 'And then the surprising thing the\n"
        "  author did...' momentum. When RFC 9110, RFC 9111, or SunPug ARE naturally present in the seed,\n"
        "  connect them plainly; when they are not, let the article's true human story stand on its own.\n"
        "- Previous Leon 5-Sentence Acronym Gate (Anti-Rhett-Caan Rule): In the opening 5 sentences of\n"
        "  the episode (Prologue + first turn), spell out or gloss every technical acronym in plain\n"
        "  English on first mention — never drop cold insider club-isms assuming 'if you know, you know'.\n"
        "- Only if the post is pure housekeeping/changelog noise with zero human parable, reply ONLY:\n"
        f"SKIP_CANDIDATE #{aid}: <one-sentence reason>\n\n"
        "3-VOICE PUPPET-THEATER MARKDOWN CONTRACT (ENCLOSE ENTIRE REPLY IN ONE ```markdown FENCE):\n"
        f"- Total spoken length: strictly {STORYTIME_MIN_WORDS}–{STORYTIME_MAX_WORDS} words (~6–8 min between 20-min breaks).\n"
        "- Zero fenced code blocks and zero unexplained internal repo filenames inside the story.\n"
        "- Start with YAML frontmatter (`title`, `article_id: " + f"{aid}`, `ticker_tag: \"{suggested_tag}\"` [or a sharper 1–2 word uppercase topic <=18 chars], `jukebox_coin: true`, `source_url: {canon_url}`, `layout: post`, plus single-line double-quoted `weebo_N_*` sourcing keys for each Weebo cue below using single quotes inside strings).\n"
        "- OPERATION WEEBO (2+ VISUAL BLIP / DIAGRAM / PORTRAIT CUES — SENSORY BRACKETING):\n"
        "  Honeybot airs a Midpoint Showcase intermission halfway through each episode, and pops frameless\n"
        "  X11 overlays over the HUD without interrupting speech whenever it hits a standalone `[[[weebo:<slug>:<sec>]]]` line.\n"
        "  Place 2 or more standalone `[[[weebo:<slug>:<sec>]]]` lines (default 2: at least 1 BEFORE midpoint and 1 AFTER midpoint;\n"
        "  3–6 welcome on visually or culturally dense episodes), ALWAYS blank-line-isolated immediately ABOVE the `**Me**:` or\n"
        "  `**Gemini**:` speaker turn they illustrate (never inline, and never trailing below the turn after the point has passed):\n"
        "    1. Pre-Intermission Cue(s) (Act 1–2, immediately above the target turn): `[[[weebo:<pre-slug>:<sec>]]]`\n"
        "    2. Post-Intermission Cue(s) (Act 3–4, immediately above the target turn): `[[[weebo:<post-slug>:<sec>]]]`\n"
        "  Choose the sharpest Content-ID-safe visual archetype for each beat (enrolled local stems if fitting: " + f"{enrolled_hint}; else mint lowercase `role-subject` slugs\n"
        "  prefixed with `art-`, `brand-`, `chart-`, `clip-`, `pair-`, `photo-`, or `seal-` so the flat store sorts general-to-specific):\n"
        "    • `blip_meme` (1.8–2.5s silent): 1997 *Flubber* 'Weebo' barely-a-blip visual pun or reaction ('did I just see that?'\n"
        "      transformative fair-use / public-domain / Prelinger / Wikimedia / silent-era gag — zero copyrighted audio).\n"
        "    • `literal_photo` (3.5–5.0s portraits, or 12.0–15.0s data charts/diagrams): Real human builders, charts, or historical\n"
        "      artifacts behind the ideas — e.g. `[[[weebo:art-google-pincer:15.0]]]` for 32-month Search Console proof, or Roy Fielding,\n"
        "      Mark Nottingham, and Julian Reschke (`[[[weebo:pair-rfc-authors:4.5]]]`), Margaret E. Knight, Norbert Wiener, Claude Shannon.\n"
        "  Record your sourcing brief in YAML frontmatter for every cue `N` (`1..k`, single-line double-quoted strings, never spoken aloud):\n"
        "    `weebo_1_cue: \"[[[weebo:<pre-slug>:<sec>]]]\"`, `weebo_1_kind: \"blip_meme|literal_photo\"`, `weebo_1_search: \"<2-3 exact Wikimedia/Prelinger/image search queries + comedic/pedagogical beat>\"`\n"
        "    `weebo_2_cue: \"[[[weebo:<post-slug>:<sec>]]]\"`, `weebo_2_kind: \"literal_photo|blip_meme\"`, `weebo_2_search: \"<2-3 exact search queries (e.g. 'Roy Fielding' 'Mark Nottingham' 'Julian Reschke' IETF HTTP) + beat>\"`\n"
        "- Prologue (`## Setting the Stage: Context for the Curious Book Reader`): 1–2 short paragraphs\n"
        "  spoken by NORMA CENTROID (16,000 Hz narrator) framing the everyday human stakes.\n"
        "- Body (`## Technical Journal Entry Begins` + 3–4 `## ` Act Headings also read by NORMA CENTROID):\n"
        "  Alternate crisp Socratic turns using ONLY these exact speaker prefixes at column 0:\n"
        "    • `**Me**:` (Stage Left — Mike-E the Apprentice @ 19,200 Hz: voices the curious newcomer's\n"
        "      grounded questions, pushback, and practical 'so what does this mean for my work?' stakes).\n"
        "    • `**Gemini**:` (Stage Right — Shipmunk O'Theseus! @ 22,050 Hz: answers with vivid parables,\n"
        "      the real surprise/receipt from the lab session proving Shannon surprisal over zero-bit mush,\n"
        "      and—under a Below-the-Fold heading—the pre-registered Kuhnian Gatekeeper Trapdoor naming\n"
        "      the predictable knee-jerk dismissal and its plain-spoken refutation).\n"
        f"- Final turn: land the parable's takeaway cleanly (weaving `{sunpug_cmd}` or RFC 9110/9111\n"
        f"  only when natural), link Lab Receipt #{aid} ({canon_url}), and invite viewers to type `{coin_cmd}` (or `MENU`) in live chat to play this story.\n\n"
        "--- SOURCE ARTICLE (CODE FENCES CONDENSED) ---\n"
        f"{lean_body}\n"
        "--- END SOURCE ARTICLE ---\n"
    )
    return {
        "article_id": aid,
        "title": title,
        "pillars": pillars,
        "fences_stripped": fences_stripped,
        "abstract_path": str(abstract_path_for_post(path)),
        "prompt": prompt,
    }


def save_abstract_for_post(md_path: Path, raw_text: str) -> dict:
    """Validate 3-voice Socratic puppet-theater structure, write `_posts/_abstracts/<name>`, and stamp coin."""
    path = Path(md_path).expanduser().resolve()
    text = (raw_text or "").replace("\r\n", "\n").strip()
    m_fence = re.match(r"^(`{3,})[a-zA-Z0-9_-]*\n([\s\S]*?)\n\1\s*$", text) or re.search(r"(`{3,})[a-zA-Z0-9_-]*\n(---\n[\s\S]*?)\n\1", text)
    if m_fence:
        text = m_fence.group(2).strip()
    missing = [
        lbl for lbl, ok in (
            ("YAML frontmatter", text.startswith("---\n") and "\n---\n" in text[4:]),
            ("## Setting the Stage heading", "## Setting the Stage" in text),
            ("**Me**: turn", bool(re.search(r"^\*\*Me\*\*:", text, re.MULTILINE))),
            ("**Gemini**: turn", bool(re.search(r"^\*\*Gemini\*\*:", text, re.MULTILINE))),
        )
        if not ok
    ]
    if missing:
        return {"ok": False, "error": f"Missing required 3-voice puppet-theater element(s): {', '.join(missing)}"}
    dest = abstract_path_for_post(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text.rstrip("\n") + "\n", encoding="utf-8")
    aid = common.read_article_id(path)
    if aid:
        common.stamp_frontmatter_value(dest, common.ARTICLE_ID_KEY, str(aid), preserve_mtime=False)
    dest_meta = _read_header_and_preview(dest)["meta"]
    parent_meta = _read_header_and_preview(path)["meta"]
    t_tag = derive_ticker_tag(
        {**parent_meta, **dest_meta},
        title=dest_meta.get("title") or parent_meta.get("title") or "",
        slug=path.stem[11:],
    )
    common.stamp_frontmatter_value(dest, "ticker_tag", f'"{t_tag}"', preserve_mtime=False)
    coin_st = common.stamp_frontmatter_value(path, "jukebox_coin", "true", preserve_mtime=True)
    body_only = text.split("\n---\n", 1)[1] if text.startswith("---\n") and "\n---\n" in text[4:] else text
    spoken_body = _WEEBO_CUE_RE.sub("", body_only)
    words = len(re.findall(r"\b\w+\b", spoken_body))
    w_cues = extract_weebo_cues(text)
    w_brief = extract_weebo_brief(_read_header_and_preview(dest)["meta"], text)
    unexplained_acr = find_unexplained_opening_acronyms(body_only)
    return {"ok": True, "abstract_path": str(dest), "coin_status": coin_st, "words": words, "article_id": aid, "ticker_tag": t_tag, "weebo_cues": w_cues, "weebo_brief": w_brief, "unexplained_opening_acronyms": unexplained_acr}


def build_csuite_prompt(md_path: Path) -> dict:
    """Strip code fences and build the Buttoned-Up C-Suite / IETF Specification prompt."""
    path = Path(md_path).expanduser().resolve()
    raw = path.read_text(encoding="utf-8", errors="replace")
    parts = raw.split("---", 2) if raw.startswith("---") else []
    fm_block, body = (parts[1], parts[2]) if len(parts) >= 3 else ("", raw)
    aid = common.read_article_id(path) or 0
    title = _read_header_and_preview(path)["meta"].get("title") or path.stem
    lean_body, fences_stripped = articleizer.strip_fences(_RAW_LIQUID_RE.sub("", body).strip())
    _, pillars = score_pillars(title, f"{fm_block}\n{lean_body[:4000]}")
    pillar_csv = ", ".join(pillars) if pillars else "GENERAL"
    prompt = (
        "You are writing a BUTTONED-UP EXECUTIVE & ARCHITECTURAL BRIEF ('Just the facts, ma'am')\n"
        "for C-Suite decision-makers, staff engineers, and standards-focused domain projections\n"
        "(MikeLev.in [View 3], SunPug.io [View 2], and RFC9110.org / RFC9111.io [View 1]).\n\n"
        f"SOURCE ARTICLE: #{aid} — {title}\nDETECTED PILLARS: {pillar_csv}\n\n"
        "STRICT C-SUITE SPECIFICATION CONTRACT (ENCLOSE ENTIRE REPLY IN ONE ```markdown FENCE):\n"
        f"- Length: strictly {CSUITE_MIN_WORDS}–{CSUITE_MAX_WORDS} words of crisp prose and compact bullets.\n"
        "- ZERO persona theater or insider leakage: NO Socratic dialogue (`**Me**:`, `**Gemini**:`),\n"
        "  NO `Norma Centroid` or `Shipmunk`, NO `[[[weebo:...]]]` cues, NO internal filenames\n"
        "  (`foo_files.py`, `trimnoir`, `apply.py`), and ZERO `mikelev.in` links in body prose\n"
        "  (this brief projects standalone onto RFC9110.org, RFC9111.io, and SunPug.io).\n"
        f"- Start with YAML frontmatter: `title: \"<Sharp Executive Title>\"`, `article_id: {aid}`,\n"
        f"  `edition: csuite`, `pillars: [{pillar_csv}]`, `summary: \"<1-sentence stake & proof>\"`, `layout: post`.\n"
        "- Use ONLY these four `## ` sections in order:\n"
        "  1. `## Executive Summary` (market/protocol stakes and cost or risk delta in 2–3 sentences)\n"
        "  2. `## Architecture & Protocol Mechanics` (how the HTTP/CDN/Nix/SQLite mechanism works)\n"
        "  3. `## Verifiable Wire Audit` (concrete `curl` header check or empirical measurement from the seed)\n"
        "  4. `## Decision Criteria` (3–4 bullet action items for engineering and budget leaders)\n\n"
        f"--- SOURCE ARTICLE (CODE FENCES CONDENSED) ---\n{lean_body}\n--- END SOURCE ARTICLE ---\n"
    )
    return {"article_id": aid, "title": title, "edition": "csuite", "pillars": pillars, "fences_stripped": fences_stripped, "brief_path": str(brief_path_for_post(path)), "prompt": prompt}


def save_brief_for_post(md_path: Path, raw_text: str) -> dict:
    """Validate Buttoned-Up C-Suite brief, write `_posts/_briefs/<name>`, and stamp `csuite_brief: true`."""
    path = Path(md_path).expanduser().resolve()
    text = (raw_text or "").replace("\r\n", "\n").strip()
    m_fence = re.match(r"^(`{3,})[a-zA-Z0-9_-]*\n([\s\S]*?)\n\1\s*$", text) or re.search(r"(`{3,})[a-zA-Z0-9_-]*\n(---\n[\s\S]*?)\n\1", text)
    if m_fence:
        text = m_fence.group(2).strip()
    has_fm = text.startswith("---\n") and "\n---\n" in text[4:]
    body_only = text.split("\n---\n", 1)[1] if has_fm else text
    words = len(re.findall(r"\b\w+\b", body_only))
    leak = _CSUITE_FORBIDDEN_RE.search(body_only)
    errs = [m for m, bad in (("missing YAML frontmatter", not has_fm), ("missing `## Executive Summary`", "## Executive Summary" not in body_only), (f"word count {words} outside {CSUITE_MIN_WORDS}–{CSUITE_MAX_WORDS}", not (CSUITE_MIN_WORDS <= words <= CSUITE_MAX_WORDS)), (f"forbidden persona/upstream token {leak.group(0)!r}" if leak else "", leak is not None)) if bad]
    if errs:
        return {"ok": False, "error": "; ".join(errs)}
    dest = brief_path_for_post(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text.rstrip("\n") + "\n", encoding="utf-8")
    aid = common.read_article_id(path)
    if aid:
        common.stamp_frontmatter_value(dest, common.ARTICLE_ID_KEY, str(aid), preserve_mtime=False)
    common.stamp_frontmatter_value(dest, "edition", "csuite", preserve_mtime=False)
    st = common.stamp_frontmatter_value(path, "csuite_brief", "true", preserve_mtime=True)
    return {"ok": True, "brief_path": str(dest), "brief_status": st, "words": words, "article_id": aid}


def build_linkedin_prompt(md_path: Path, metrics: dict | None = None) -> dict:
    """Build the Trojan-Horse LinkedIn empirical research post prompt paired with the 4:5 Bento chart."""
    path = Path(md_path).expanduser().resolve()
    raw = path.read_text(encoding="utf-8", errors="replace")
    parts = raw.split("---", 2) if raw.startswith("---") else []
    fm_block, body = (parts[1], parts[2]) if len(parts) >= 3 else ("", raw)
    aid = common.read_article_id(path) or 0
    info = _read_header_and_preview(path)
    title = info["meta"].get("title") or path.stem
    permalink = info["meta"].get("permalink") or f"/futureproof/{path.stem[11:]}/"
    canon_url = "https://" + "mikelev" + f".in{permalink}"
    lean_body, fences_stripped = articleizer.strip_fences(_RAW_LIQUID_RE.sub("", body).strip())
    _, pillars = score_pillars(title, f"{fm_block}\n{lean_body[:4000]}")
    pillar_csv = ", ".join(pillars) if pillars else "WIRE_RESEARCH"
    m = dict(metrics or _collect_linkedin_wire_metrics())
    tot_md = int(m["named_md"]) + int(m["stealth_md"])
    z_pct = 100.0 * (1.0 - (int(m["gsc_clk"]) / max(int(m["gsc_impr"]), 1)))
    k_rat = int(m["kagi_hum"]) / max(int(m["goog_hum"]), 1)
    prompt = (
        "You are writing a HIGH-CREDIBILITY LINKEDIN EMPIRICAL RESEARCH POST (the 'Trojan Horse')\n"
        "designed to accompany our 1200x1350 (4:5) dark-slate Bento Donut + BarList chart.\n"
        f"SOURCE ARTICLE: #{aid} — {title}\nLOCAL PROVENANCE (YAML ONLY, NEVER IN BODY): {canon_url}\n"
        f"LIVE 28-30D WIRE BASELINE: {z_pct:.1f}% Google zero-click wall ({m['gsc_clk']} clicks / {m['gsc_impr']:,} impr; AI Overviews {m['ai_clk']}/{m['ai_impr']:,}), "
        f"{tot_md:,} direct RFC 9110 Markdown reads ({m['stealth_md']:,} Zero-JS stealth scrapers + {m['named_md']:,} named AI crawlers), "
        f"and Kagi delivering {k_rat:.1f}x Google's verified human referrals ({m['kagi_hum']} vs. {m['goog_hum']}).\n\n"
        "LINKEDIN RESEARCH POST CONTRACT (ENCLOSE ENTIRE REPLY IN ONE ```markdown FENCE):\n"
        f"- Length: strictly {LINKEDIN_MIN_WORDS}–{LINKEDIN_MAX_WORDS} words (zero code fences inside body, zero internal repo filenames/personas).\n"
        f"- Start with YAML frontmatter: `title: \"<Scroll-Stopping Headline Research>\"`, `article_id: {aid}`, `edition: linkedin`, `pillars: [{pillar_csv}]`, `chart: \"linkedin_chart_latest.png\"`, `source_url: \"{canon_url}\"`, `layout: post`.\n"
        "- ZERO URLs or bare dot-domains anywhere in the post body (LinkedIn's feed ranker throttles external links; 'Data: RFC9110" + ".org Commerce-Bot Honeypot • MikeLev" + ".in' is already baked into the 4:5 PNG footer).\n"
        "- Lines 1–2 (<=190 chars before LinkedIn's '...see more' fold): Lead with an emotional, Intel-Pentium-style dashboard trust gap from the seed article (never 'I wrote a post').\n"
        "- Middle: 3–4 short empirical bullets uniting this article's specific finding with the attached 4:5 Donut Bento chart, glossing every acronym on first mention.\n"
        "- Close: 1 sharp executive question inviting peers to compare raw server logs against JS dashboards (pointing curious readers to the RFC 9110 Commerce-Bot Honeypot source in the chart footer) + 3–4 hashtags.\n\n"
        f"--- SOURCE ARTICLE (CODE FENCES CONDENSED) ---\n{lean_body}\n--- END SOURCE ARTICLE ---\n"
    )
    return {"article_id": aid, "title": title, "edition": "linkedin", "pillars": pillars, "fences_stripped": fences_stripped, "linkedin_path": str(linkedin_path_for_post(path)), "prompt": prompt}


def save_linkedin_for_post(md_path: Path, raw_text: str) -> dict:
    """Validate Trojan-Horse LinkedIn research post, write `_posts/_linkedin/<name>`, and stamp `linkedin_post: true`."""
    path = Path(md_path).expanduser().resolve()
    text = (raw_text or "").replace("\r\n", "\n").strip()
    m_fence = re.match(r"^(`{3,})[a-zA-Z0-9_-]*\n([\s\S]*?)\n\1\s*$", text) or re.search(r"(`{3,})[a-zA-Z0-9_-]*\n(---\n[\s\S]*?)\n\1", text)
    if m_fence:
        text = m_fence.group(2).strip()
    has_fm = text.startswith("---\n") and "\n---\n" in text[4:]
    body_only = text.split("\n---\n", 1)[1] if has_fm else text
    words = len(re.findall(r"\b\w+\b", body_only))
    leak = _LINKEDIN_FORBIDDEN_RE.search(body_only)
    url_hit = re.search(r"(?:https?://|www\.|(?:mikelev|sunpug|rfc9110|rfc9111|pipulate)\.(?:in|io|org|com))\b", body_only, re.IGNORECASE)
    errs = [e for e, bad in (("missing YAML frontmatter", not has_fm), (f"outbound link/domain {url_hit.group(0)!r} in body triggers LinkedIn reach throttle" if url_hit else "", url_hit is not None), (f"word count {words} outside {LINKEDIN_MIN_WORDS}–{LINKEDIN_MAX_WORDS}", not (LINKEDIN_MIN_WORDS <= words <= LINKEDIN_MAX_WORDS)), (f"forbidden internal token {leak.group(0)!r}" if leak else "", leak is not None)) if bad]
    if errs:
        return {"ok": False, "error": "; ".join(errs)}
    dest = linkedin_path_for_post(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text.rstrip("\n") + "\n", encoding="utf-8")
    aid = common.read_article_id(path)
    if aid:
        common.stamp_frontmatter_value(dest, common.ARTICLE_ID_KEY, str(aid), preserve_mtime=False)
    common.stamp_frontmatter_value(dest, "edition", "linkedin", preserve_mtime=False)
    st = common.stamp_frontmatter_value(path, "linkedin_post", "true", preserve_mtime=True)
    return {"ok": True, "linkedin_path": str(dest), "linkedin_status": st, "words": words, "article_id": aid, "clean_body": body_only.strip()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Norma Centroid Newest-First Storytime Backfill & Plunger.")
    common.add_standard_arguments(parser)
    parser.add_argument("-s", "--slug", type=str, default=None, help="Post #ID (e.g. #1652) or slug substring.")
    parser.add_argument("-n", "--next", "--best", dest="best", action="store_true", help="Pull the plunger on the newest un-minted post (or #1 with --pillars).")
    parser.add_argument("--pillars", action="store_true", help="Filter and rank strictly by 3-Pillar commercial score instead of newest-first backfill.")
    parser.add_argument("--demand", action="store_true", help="Rank un-minted candidates by live Honeybot human IP breadth (P), reader hops, & AI Markdown pulls.")
    parser.add_argument("--limit", type=int, default=10, help="Number of backfill candidates to display (default: 10).")
    parser.add_argument("--copy", action="store_true", help="Copy the assembled extraction prompt to the clipboard.")
    parser.add_argument("--save-clipboard", action="store_true", help="Validate & save Socratic abstract from clipboard into `_posts/_abstracts/` + stamp coin.")
    parser.add_argument("--weebo", action="store_true", help="Inspect Weebo cues, search brief, & local enrollment for a saved Storytime abstract.")
    parser.add_argument("--lint", action="store_true", help="Run Previous Leon 5-sentence unexplained-acronym check on a saved Storytime abstract.")
    parser.add_argument("--csuite", action="store_true", help="Build or list Buttoned-Up C-Suite Executive Briefs (`_posts/_briefs/`).")
    parser.add_argument("--linkedin", action="store_true", help="Build or list Trojan-Horse LinkedIn Research Posts (`_posts/_linkedin/`) + 4:5 Bento chart.")
    parser.add_argument("--chart", action="store_true", help="Render 1200x1350 (4:5) dark-bento LinkedIn Donut + BarList PNG (`~/Downloads/linkedin_chart_latest.png`).")
    parser.add_argument("--chart-out", type=str, default="", help="Optional output PNG path for `--chart`.")
    parser.add_argument("--stamp-coin", action="store_true", help="Stamp `jukebox_coin: true` on -s <post>.")
    parser.add_argument("extra", nargs="*", help="Optional subcommand (`weebo [#ID]`, `lint [#ID]`, `csuite [#ID|next]`, or `linkedin [#ID|next]`).")
    args = parser.parse_args(argv)
    if args.extra and args.extra[0].lower() in ("weebo", "brief"):
        args.weebo = True
        if len(args.extra) > 1 and not args.slug:
            args.slug = args.extra[1]
    elif args.extra and args.extra[0].lower() == "lint":
        args.lint = True
        if len(args.extra) > 1 and not args.slug:
            args.slug = args.extra[1]
    elif args.extra and args.extra[0].lower() == "demand":
        args.demand = True
        if len(args.extra) > 1 and args.extra[1].lower() in ("next", "best"):
            args.best = True
        elif len(args.extra) > 1 and not args.slug:
            args.slug = args.extra[1]
    elif args.extra and args.extra[0].lower() == "csuite":
        args.csuite = True
        if len(args.extra) > 1 and args.extra[1].lower() in ("next", "best"):
            args.best = True
        elif len(args.extra) > 1 and not args.slug:
            args.slug = args.extra[1]
    elif args.extra and args.extra[0].lower() in ("linkedin", "li"):
        args.linkedin = True
        if len(args.extra) > 1 and args.extra[1].lower() in ("next", "best"):
            args.best = True
        elif len(args.extra) > 1 and not args.slug:
            args.slug = args.extra[1]

    posts_dir = common.get_target_path(args)
    if args.chart and (args.best or args.save_clipboard or (args.slug and args.copy)):
        args.linkedin = True
    if args.chart and not (args.linkedin and (args.slug or args.best)):
        chart_head = ""
        if args.slug:
            p_hit, _ = common._latest_post_for_target(args.target, slug_match=args.slug)
            if not p_hit or not p_hit.is_file():
                print(f"❌ No post matched {args.slug!r}.")
                return 1
            chart_head = _read_header_and_preview(p_hit)["meta"].get("title") or ""
        ch = render_linkedin_chart(out_path=Path(args.chart_out) if args.chart_out else None, headline=chart_head)
        print(f"📊 Rendered 1200x1350 (4:5) LinkedIn Bento Chart ({ch['bytes']:,} B) -> {ch['chart_path']}")
        if not args.linkedin:
            return 0
    if args.lint:
        abs_dir = posts_dir / ABSTRACTS_SUBDIR
        if args.slug:
            post_p, _ = common._latest_post_for_target(args.target, slug_match=args.slug)
            abs_p = abstract_path_for_post(post_p) if post_p else None
        else:
            abs_files = sorted(abs_dir.glob("*.md")) if abs_dir.is_dir() else []
            abs_p = abs_files[-1] if abs_files else None
        if not abs_p or not abs_p.is_file():
            print("⚠️ No saved `_posts/_abstracts/` file matched for 5-sentence acronym lint.")
            return 1
        flagged = find_unexplained_opening_acronyms(abs_p.read_text(encoding="utf-8", errors="replace"))
        if flagged:
            print(f"⚠️  [Previous Leon 5-Sentence Acronym Lint] {abs_p.name}: unexplained opening acronym(s): {', '.join(flagged)}")
        else:
            print(f"✅ [Previous Leon 5-Sentence Acronym Lint] {abs_p.name}: clean (all opening acronyms expanded or glossed).")
        return 0
    if args.weebo:
        abs_dir = posts_dir / ABSTRACTS_SUBDIR
        if args.slug:
            post_p, _ = common._latest_post_for_target(args.target, slug_match=args.slug)
            abs_p = abstract_path_for_post(post_p) if post_p else None
        else:
            abs_files = sorted(abs_dir.glob("*.md")) if abs_dir.is_dir() else []
            abs_p = abs_files[-1] if abs_files else None
        if not abs_p or not abs_p.is_file():
            print("⚠️ No saved `_posts/_abstracts/` file matched for Weebo inspection.")
            return 1
        raw_abs = abs_p.read_text(encoding="utf-8", errors="replace")
        meta_abs = _read_header_and_preview(abs_p)["meta"]
        brief = extract_weebo_brief(meta_abs, raw_abs)
        print(format_weebo_brief_report(brief, common.read_article_id(abs_p)) or f"ℹ️  No `[[[weebo:...]]]` cues found in {abs_p.name}.")
        return 0
    if args.stamp_coin:
        if not args.slug:
            print("❌ Pass `-s #<article_id>` (or slug) with `--stamp-coin`.")
            return 1
        post_p, _ = common._latest_post_for_target(args.target, slug_match=args.slug)
        if not post_p:
            print(f"❌ No post matched {args.slug!r}.")
            return 1
        st = common.stamp_frontmatter_value(post_p, "jukebox_coin", "true", preserve_mtime=True)
        print(f"🪙 [{st}] Stamped jukebox_coin: true on {post_p.name} (#{common.read_article_id(post_p)}).")
        return 0

    if args.save_clipboard:
        clip_raw = articleizer.clipboard_paste()
        slug_q = args.slug
        if not slug_q:
            m_aid = re.search(r"(?m)^article_id\s*:\s*['\"]?([1-9]\d*)['\"]?\s*$", clip_raw or "")
            if m_aid:
                slug_q = f"#{m_aid.group(1)}"
        if not slug_q:
            print("❌ Pass `-s #<article_id>` (or include `article_id:` in clipboard YAML) with `--save-clipboard`.")
            return 1
        post_p, _ = common._latest_post_for_target(args.target, slug_match=slug_q)
        if not post_p or not post_p.is_file():
            print(f"❌ No post matched {slug_q!r}.")
            return 1
        is_li = args.linkedin or bool(re.search(r"(?m)^edition\s*:\s*['\"]?linkedin['\"]?\s*$", clip_raw or ""))
        is_cs = (not is_li) and (args.csuite or bool(re.search(r"(?m)^edition\s*:\s*['\"]?csuite['\"]?\s*$", clip_raw or "")))
        res = save_linkedin_for_post(post_p, clip_raw) if is_li else (save_brief_for_post(post_p, clip_raw) if is_cs else save_abstract_for_post(post_p, clip_raw))
        if not res["ok"]:
            print(f"❌ Refused {'LinkedIn post' if is_li else ('C-Suite brief' if is_cs else 'abstract')} for {post_p.name}: {res['error']}")
            return 1
        if is_li:
            articleizer.clipboard_copy(res["clean_body"])
            print(f"📊 Saved LinkedIn Research Post ({res['words']} words) -> {res['linkedin_path']} & [{res['linkedin_status']}] linkedin_post on #{res['article_id']}!")
            print(f"📋 Clean zero-URL LinkedIn post copied to clipboard! Attach {LINKEDIN_CHART_LATEST} on LinkedIn.")
        elif is_cs:
            print(f"💼 Saved C-Suite Executive Brief ({res['words']} words) -> {res['brief_path']} & [{res['brief_status']}] csuite_brief on #{res['article_id']}!")
        else:
            print(f"🎭 Saved 3-voice Socratic abstract ({res['words']} words, ticker_tag={res.get('ticker_tag')!r}, weebo_cues={len(res.get('weebo_cues', []))}) -> {res['abstract_path']} & [{res['coin_status']}] jukebox_coin on #{res['article_id']}!")
            if res.get("unexplained_opening_acronyms"):
                print(f"⚠️  [Previous Leon 5-Sentence Acronym Lint] Unexplained opening acronym(s): {', '.join(res['unexplained_opening_acronyms'])} — consider glossing on first mention.")
            if res.get("weebo_brief"):
                print(format_weebo_brief_report(res["weebo_brief"], res["article_id"]))
        nxt = rank_candidates(posts_dir, limit=1, pillars_only=args.pillars, csuite=is_cs, linkedin=is_li)
        if nxt:
            print(f"⏭️  Next un-minted in queue: #{nxt[0]['article_id']} ({nxt[0]['date']}) — {nxt[0]['title']}")
        return 0

    if not args.slug and not args.best:
        rows = rank_candidates(posts_dir, limit=args.limit, pillars_only=args.pillars, csuite=args.csuite, demand=args.demand, linkedin=args.linkedin)
        mode_lbl = "Wire-Demand Radar" if args.demand else ("3-Pillar Radar" if args.pillars else "Newest-First Backfill Queue")
        ed_lbl, cs_flag = ("LinkedIn Research Post", " --chart") if args.linkedin else (("C-Suite Executive Brief", " --csuite") if args.csuite else ("Norma Centroid", ""))
        print(f"🎯 {ed_lbl} {mode_lbl} (Top {len(rows)} un-minted in {posts_dir}):")
        for idx, r in enumerate(rows, 1):
            p_tag = "+".join(r["pillars"]) or "GOOD_READ"
            w_tag = f" | P={r.get('wire_p', 0):2d} IPs, md={r.get('wire_md', 0):3d}, hops={r.get('wire_hops', 0)}" if args.demand else ""
            print(f"  {idx:2d}. #{r['article_id']:<4d} [{r['date']}{w_tag} | {p_tag:<24s}] {r['title']}")
            print(f"       ↳ Plunger: norma #{r['article_id']}{cs_flag}   (or: norma next{cs_flag})")
        return 0

    if args.best and not args.slug:
        top = rank_candidates(posts_dir, limit=1, pillars_only=args.pillars, csuite=args.csuite, demand=args.demand, linkedin=args.linkedin)
        if not top:
            print("⚠️ No un-minted Storytime candidates found.")
            return 1
        post_p = Path(top[0]["path"])
    else:
        post_p, _ = common._latest_post_for_target(args.target, slug_match=args.slug)
    if not post_p or not post_p.is_file():
        print(f"❌ No post matched {args.slug!r}.")
        return 1

    li_metrics = None
    if args.linkedin or args.chart:
        li_metrics = render_linkedin_chart(out_path=Path(args.chart_out) if args.chart_out else None, headline=(_read_header_and_preview(post_p)["meta"].get("title") or ""))
        print(f"📊 Rendered 1200x1350 (4:5) LinkedIn Bento Chart ({li_metrics['bytes']:,} B) -> {li_metrics['chart_path']}")
    pkt = build_linkedin_prompt(post_p, metrics=li_metrics) if args.linkedin else (build_csuite_prompt(post_p) if args.csuite else build_extraction_prompt(post_p))
    est_tok = int(len(pkt["prompt"]) / 3.5)
    ed_name = "LinkedIn Research Post" if args.linkedin else ("C-Suite Executive Brief" if args.csuite else "Norma Centroid")
    print(
        f"🎰 Pinball Plunger Pulled ({ed_name}): #{pkt['article_id']} {pkt['title']!r} | "
        f"pillars={pkt['pillars']} | fences_stripped={pkt['fences_stripped']} | "
        f"prompt={len(pkt['prompt']):,} chars (~{est_tok:,} tok)"
    )
    if args.copy:
        articleizer.clipboard_copy(pkt["prompt"])
        print(f"📋 {ed_name} extraction prompt copied to clipboard! Paste into Gemini in your browser.")
    else:
        print("💡 Add `--copy` to put this extraction prompt straight onto your clipboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
