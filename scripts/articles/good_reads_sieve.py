#!/usr/bin/env python3
"""Materialize 3-2-1 Progressive Good-Read Editions from _posts/{_abstracts,_briefs}."""

import argparse
import html
import shutil
import json
import re
import subprocess
import sys
from pathlib import Path
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import generate_post_nav

_RAW_TAG_RE = re.compile(r"^\s*\{%\s*(?:raw|endraw)\s*%\}\s*$", re.MULTILINE)
_WEEBO_LINE_RE = re.compile(r"^[ \t]*\[\[\[weebo:([^\]]+)\]\]\][ \t]*$", re.IGNORECASE | re.MULTILINE)
_WEEBO_ANY_RE = re.compile(r"\[\[\[weebo:[^\]]+\]\]\]", re.IGNORECASE)
SIEVE_STAGE_DIR = Path.home() / ".cache" / "pipulate" / "good_reads_www"
AUDIO_CACHE_DIR = Path.home() / ".cache" / "pipulate" / "good_reads_audio"
_SUNPUG_BRAIN_HTML = '<div class="brain-box"><strong>📦 Zero-Install AI Drop-In (<a href="/brain.zip">Download brain.zip</a>):</strong> Drop <code>brain.zip</code> straight into any AI chat for portable context, or inspect the reproducible Nix Flake workbench via <code>curl -fsSL https://sunpug.io | less</code>.</div>'
_SUNPUG_BRAIN_MD = "> **📦 Zero-Install AI Drop-In:** Download [/brain.zip](/brain.zip) and drop it into any AI chat for instant portable context, or inspect the workbench via `curl -fsSL https://sunpug.io | less`."
_UPSTREAM_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(https?://(?:w{3}\.)?mikelev\.in[^)]*\)", re.IGNORECASE)
_UPSTREAM_PAREN_URL_RE = re.compile(r"\s*\(\s*https?://(?:w{3}\.)?mikelev\.in[^)]*\)", re.IGNORECASE)
_UPSTREAM_BARE_URL_RE = re.compile(r"https?://(?:w{3}\.)?mikelev\.in[^\s)>]*", re.IGNORECASE)
_UPSTREAM_DOMAIN_RE = re.compile(r"\bmikelev\.in(?:/[^\s.,;:!?)>'\"]*)?", re.IGNORECASE)


def _scrub_upstream(body: str, fallback_url: str, brand_label: str) -> str:
    s = _RAW_TAG_RE.sub("", body or "").strip()
    s = _WEEBO_ANY_RE.sub("", _WEEBO_LINE_RE.sub("", s))
    s = re.sub(r"(?m)^\*\*(?:Me|MikeLev\.in)\*\*:", "**Mike**:", s)
    s = _UPSTREAM_MD_LINK_RE.sub(lambda m: fallback_url if "mikelev.in" in m.group(1).lower() else m.group(1), s)
    s = _UPSTREAM_PAREN_URL_RE.sub("", s)
    s = _UPSTREAM_BARE_URL_RE.sub(fallback_url, s)
    s = _UPSTREAM_DOMAIN_RE.sub(brand_label, s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def _inline_md(text: str) -> str:
    codes: list[str] = []
    def _stash(m):
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00C{len(codes) - 1}\x00"
    s = re.sub(r"`([^`]+)`", _stash, text)
    s = html.escape(s, quote=False)
    s = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+|/[^)\s]*)\)",
        lambda m: f'<a href="{html.escape(m.group(2), quote=True)}">{m.group(1)}</a>',
        s,
    )
    s = re.sub(r"\*\*\*([^*]+)\*\*\*", r"<strong><em>\1</em></strong>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", s)
    for i, c in enumerate(codes):
        s = s.replace(f"\x00C{i}\x00", c)
    return s


def _md_to_html(md_body: str) -> str:
    out, para, list_tag = [], [], None
    def _flush():
        if para:
            out.append(f"<p>{_inline_md(' '.join(para))}</p>")
            para.clear()
    def _close():
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = None
    for raw_ln in (md_body or "").splitlines():
        ln = raw_ln.strip()
        if not ln or ln.startswith("<!--"):
            _flush()
            _close()
            continue
        if ln in ("---", "***"):
            _flush()
            _close()
            out.append("<hr>")
            continue
        m_h = re.match(r"^(#{1,4})\s+(.*)$", ln)
        if m_h:
            _flush()
            _close()
            lvl = min(4, max(2, len(m_h.group(1))))
            out.append(f"<h{lvl}>{_inline_md(m_h.group(2).strip())}</h{lvl}>")
            continue
        m_ul, m_ol = re.match(r"^[-*]\s+(.*)$", ln), re.match(r"^\d+\.\s+(.*)$", ln)
        if m_ul or m_ol:
            _flush()
            want = "ul" if m_ul else "ol"
            if list_tag != want:
                _close()
                out.append(f"<{want}>")
                list_tag = want
            out.append(f"  <li>{_inline_md((m_ul or m_ol).group(1).strip())}</li>")
            continue
        if ln.startswith(">"):
            _flush()
            _close()
            out.append(f"<blockquote>{_inline_md(ln.lstrip('> ').strip())}</blockquote>")
            continue
        _close()
        para.append(ln)
    _flush()
    _close()
    return "\n".join(out)


_SIEVE_NAV_CSS = (
    "  .arcade-nav-deck { box-sizing: border-box; margin: 0.45rem 0 1.1rem; padding: 0.5rem 0.65rem; border-radius: 10px; border: 1px solid rgba(56,189,248,0.42); background: linear-gradient(135deg,#0d1117 0%,#161b22 100%); color: #e6edf3; box-shadow: 0 4px 14px rgba(0,0,0,0.34); font-family: system-ui,-apple-system,sans-serif; }\n"
    "  .arcade-row { display: grid; grid-template-columns: 5.5rem 5.5rem minmax(0,1fr) 5.5rem 5.5rem; align-items: center; gap: 0.4rem; height: 2.25rem; }\n"
    "  .arcade-btn { box-sizing: border-box; width: 100%; display: inline-flex; align-items: center; justify-content: center; height: 2.1rem; padding: 0 0.35rem; border-radius: 7px; border: 1px solid rgba(88,166,255,0.48); background: rgba(56,139,253,0.16); color: #79c0ff !important; font-size: 0.78rem; font-weight: 700; text-decoration: none !important; white-space: nowrap; overflow: hidden; }\n"
    "  .arcade-btn:visited { color: #79c0ff !important; } .arcade-btn:hover { background: #1f6feb; border-color: #79c0ff; color: #fff !important; } .arcade-btn.is-disabled { opacity: 0.32; border-color: rgba(255,255,255,0.14); background: rgba(255,255,255,0.03); color: #8b949e !important; pointer-events: none; }\n"
    "  .arcade-center { display: flex; align-items: center; justify-content: center; gap: 0.45rem; min-width: 0; overflow: hidden; } .arcade-home-link { color: #fff !important; font-size: 0.8rem; font-weight: 700; text-decoration: none !important; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; } .arcade-home-link:hover { color: #58a6ff !important; }\n"
    "  .arcade-brain-chip { flex-shrink: 0; padding: 0.18rem 0.5rem; border-radius: 999px; border: 1px solid rgba(16,185,129,0.58); background: rgba(16,185,129,0.18); color: #34d399 !important; font-size: 0.7rem; font-weight: 700; text-decoration: none !important; white-space: nowrap; } .arcade-brain-chip:hover { background: rgba(16,185,129,0.32); color: #fff !important; }\n"
    "  .arcade-keys { margin-top: 0.34rem; padding-top: 0.28rem; border-top: 1px solid rgba(255,255,255,0.08); text-align: center; font-size: 0.68rem; line-height: 1.35; font-family: ui-monospace,monospace; color: #8b949e; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; } .arcade-keys kbd { padding: 0.04rem 0.28rem; border-radius: 4px; border: 1px solid rgba(255,255,255,0.2); background: rgba(255,255,255,0.07); color: #e6edf3; font-size: 0.66rem; }\n"
    "  .post-navigation { display: flex; justify-content: space-between; align-items: stretch; gap: 0.75rem; margin: 1.75rem 0 1rem; font: 14px/1.35 system-ui,sans-serif; } .post-navigation a, .post-navigation .placeholder { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; padding: 0.55rem 0.75rem; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; color: #0f172a; text-decoration: none; }\n"
    "  .post-navigation .nav-next { text-align: right; } .post-navigation a:hover { background: #0f172a; border-color: #0f172a; color: #fff; } .post-navigation .placeholder { background: none; border-color: transparent; } .post-navigation .nav-home { flex: 0 0 auto; align-self: center; font-weight: 700; } .post-navigation .nav-label { font-size: 0.78em; opacity: 0.72; } .post-navigation .nav-title { font-weight: 600; overflow-wrap: anywhere; }\n"
    "  .arcade-binge-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: center; gap: 0.45rem; margin-top: 0.38rem; padding-top: 0.34rem; border-top: 1px solid rgba(255,255,255,0.08); }\n"
    "  .arcade-binge-pill { padding: 0.22rem 0.68rem; border-radius: 999px; border: 1px solid rgba(245,158,11,0.7); background: rgba(245,158,11,0.2); color: #fbbf24 !important; font-size: 0.74rem; font-weight: 700; text-decoration: none !important; cursor: pointer; white-space: nowrap; } .arcade-binge-pill:hover { background: #f59e0b; color: #0b0f17 !important; }\n"
    "  @media (max-width: 640px) { .arcade-row { grid-template-columns: 3.6rem 4.1rem minmax(0,1fr) 4.1rem 3.6rem; gap: 0.25rem; } .arcade-btn { font-size: 0.7rem; padding: 0 0.2rem; } .post-navigation { flex-direction: column; } .post-navigation .nav-next { text-align: left; } }\n"
)
_SIEVE_KEY_JS = (
    "<script>(function(){document.addEventListener('keydown',function(ev){"
    "if(ev.defaultPrevented||ev.ctrlKey||ev.metaKey||ev.altKey)return;"
    "var t=ev.target;if(t&&(t.isContentEditable||/^(INPUT|TEXTAREA|SELECT|AUDIO)$/.test(t.tagName)))return;"
    "var go=function(s){var a=document.querySelector('#arcade-nav-deck a[data-nav=\"'+s+'\"]');if(a&&a.href){ev.preventDefault();window.location.href=a.href;}};"
    "var k=ev.key;if(k==='ArrowLeft'||k==='h')go('prev1');else if(k==='ArrowRight'||k==='l')go('next1');"
    "else if(k==='['||k==='H')go('older10');else if(k===']'||k==='L')go('newer10');else if(k==='0')go('home');"
    "else if(k==='j')window.scrollBy({top:140,behavior:'smooth'});else if(k==='k')window.scrollBy({top:-140,behavior:'smooth'});"
    "else if(k==='d')window.scrollBy({top:Math.round(window.innerHeight*0.55),behavior:'smooth'});else if(k==='u')window.scrollBy({top:-Math.round(window.innerHeight*0.55),behavior:'smooth'});"
    "else if(k==='g')window.scrollTo({top:0,behavior:'smooth'});else if(k==='G')window.scrollTo({top:document.documentElement.scrollHeight,behavior:'smooth'});"
    "});})();</script>"
)
_SIEVE_MEDIA_JS = generate_post_nav.build_binge_onplay_js("SunPug.io Audio Stories")
def _build_arcade_deck_html(status_lbl: str, home_url: str, prev_u: str = "", next_u: str = "", old10_u: str = "", new10_u: str = "", show_brain: bool = False, first_audio_url: str = "/stories/") -> str:
    def _s(slot: str, u: str, lbl: str, tip: str, rel: str = "") -> str:
        r_attr = f' rel="{rel}"' if rel else ""
        return f'<a class="arcade-btn" data-nav="{slot}" href="{html.escape(u, quote=True)}"{r_attr} title="{html.escape(tip, quote=True)}">{lbl}</a>' if u else f'<span class="arcade-btn is-disabled">{lbl}</span>'
    binge_js = "var a=document.querySelector('.sieve-audio audio');if(a){a.paused?a.play():a.pause();a.scrollIntoView({behavior:'smooth',block:'nearest'});return false;}"
    binge_row = (f'<div class="arcade-binge-row"><a class="arcade-binge-pill" href="{html.escape(first_audio_url, quote=True)}" onclick="{html.escape(binge_js, quote=True)}" title="Start lock-screen 3-voice podcast binge">🎧 Phone Binge · 3-Voice Loop</a><a class="arcade-brain-chip" href="/brain.zip" download="brain.zip" title="Download brain.zip — Drop into any AI">📦 brain.zip ("CD-ROM" for AI)</a></div>') if show_brain else ""
    center = f'<div class="arcade-center"><a class="arcade-home-link" data-nav="home" href="{html.escape(home_url, quote=True)}" title="Index / Home (0)">{html.escape(status_lbl)}</a></div>'
    keys = '<div class="arcade-keys"><kbd>h</kbd>/<kbd>←</kbd> Prev · <kbd>l</kbd>/<kbd>→</kbd> Next · <kbd>[</kbd>/<kbd>H</kbd> -10 · <kbd>]</kbd>/<kbd>L</kbd> +10 · <kbd>j</kbd>/<kbd>k</kbd> Scroll · <kbd>d</kbd>/<kbd>u</kbd> Page · <kbd>g</kbd>/<kbd>G</kbd> Top/End · <kbd>0</kbd> Home</div>'
    return f'<nav id="arcade-nav-deck" class="arcade-nav-deck" aria-label="Fixed-position archive controls"><div class="arcade-row">{_s("older10", old10_u, "« -10", "Jump 10 older ([ or Shift+H)")}{_s("prev1", prev_u, "← Prev", "Older dispatch (← or h)", "prev")}{center}{_s("next1", next_u, "Next →", "Newer dispatch (→ or l)", "next")}{_s("newer10", new10_u, "+10 »", "Jump 10 newer (] or Shift+L)")}</div>{binge_row}{keys}</nav>'
def _build_post_nav(prev_t: str, prev_u: str, next_t: str, next_u: str, idx_u: str, idx_lbl: str) -> tuple[str, str]:
    p_h = f'<a class="nav-prev" href="{html.escape(prev_u, quote=True)}" rel="prev"><span class="nav-label">← Previous</span><span class="nav-title">{html.escape(prev_t)}</span></a>' if prev_u else '<span class="nav-prev placeholder"></span>'
    n_h = f'<a class="nav-next" href="{html.escape(next_u, quote=True)}" rel="next"><span class="nav-label">Next →</span><span class="nav-title">{html.escape(next_t)}</span></a>' if next_u else '<span class="nav-next placeholder"></span>'
    md_nav = " · ".join(([f"[← {prev_t}]({prev_u})"] if prev_u else []) + [f"[{idx_lbl}]({idx_u})"] + ([f"[{next_t} →]({next_u})"] if next_u else []))
    return f'<nav class="post-navigation" aria-label="Post navigation">{p_h}<a class="nav-home" href="{html.escape(idx_u, quote=True)}">{html.escape(idx_lbl)}</a>{n_h}</nav>', md_nav
def _item_surf(urls: list[str], titles: list[str], i: int, idx_u: str, idx_lbl: str, show_brain: bool) -> tuple[str, str, str, str, str]:
    tot = len(urls)
    prev_u, newer_u = (urls[i + 1] if i + 1 < tot else ""), (urls[i - 1] if i > 0 else "")
    deck_h = _build_arcade_deck_html(f"🏠 #{tot - i} of {tot}", idx_u, prev_u, newer_u or idx_u, urls[min(tot - 1, i + 10)] if i + 1 < tot else "", urls[max(0, i - 10)] if i > 0 else "", show_brain)
    pnav_h, pnav_md = _build_post_nav(titles[i + 1] if i + 1 < tot else "", prev_u, titles[i - 1] if i > 0 else "", newer_u, idx_u, idx_lbl)
    return prev_u, newer_u, deck_h, pnav_h, pnav_md
def _idx_surf(urls: list[str], label: str, show_brain: bool) -> str:
    tot = len(urls)
    return _build_arcade_deck_html(f"🏠 {label} ({tot})", "/", urls[0] if tot else "", "/", urls[min(tot - 1, 10)] if tot > 1 else "", "", show_brain)
def _wrap_door_html(title: str, desc: str, canon_url: str, crumb_html: str, switcher_html: str, body_html: str, nav_deck_html: str = "") -> str:
    esc_t, esc_d = html.escape(title), html.escape(desc, quote=True)
    return (
        f"<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>{esc_t}</title>\n"
        + (f"<meta name=\"description\" content=\"{esc_d}\">\n" if desc else "")
        + f"<link rel=\"canonical\" href=\"{html.escape(canon_url, quote=True)}\">\n"
        f"<link rel=\"alternate\" type=\"text/markdown\" href=\"index.md\">\n"
        "<style>\n  body { max-width: 42rem; margin: 3rem auto; padding: 0 1rem; font: 18px/1.55 Georgia, serif; color: #111; }\n"
        "  pre, code { background: #f4f4f4; border-radius: 4px; font-family: ui-monospace, monospace; font-size: 0.9em; }\n"
        "  code { padding: 0.12rem 0.32rem; }\n  blockquote { margin: 1.5rem 0; padding: 0.2rem 1rem; border-left: 3px solid #ccc; color: #444; }\n"
        "  .sieve-bar { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; margin: 1rem 0 1.5rem; padding: 0.65rem 0.85rem; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; font: 14px/1.3 system-ui, sans-serif; }\n"
        "  .sieve-audio { margin: 0.85rem 0 1.5rem; padding: 0.7rem 0.9rem; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; font: 14px/1.35 system-ui, sans-serif; }\n"
        "  .sieve-audio audio { width: 100%; height: 36px; margin-top: 0.45rem; display: block; }\n"
        "  .brain-box { margin: 2rem 0 1rem; padding: 0.8rem 1rem; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; font: 15px/1.45 system-ui, sans-serif; }\n"
        "  .pill-on { padding: 0.28rem 0.7rem; border-radius: 999px; background: #0f172a; color: #fff; font-weight: 700; }\n"
        "  .pill-off { padding: 0.28rem 0.7rem; border-radius: 999px; border: 1px solid #94a3b8; color: #0f172a; text-decoration: none; font-weight: 600; }\n"
        "  .crumb { font: 14px/1.4 system-ui, sans-serif; color: #475569; margin-bottom: 0.55rem; }\n  .crumb a { color: #0f172a; }\n"
        + _SIEVE_NAV_CSS + "</style>\n"
        f"</head>\n<body>\n<div class=\"crumb\">{crumb_html}</div>\n{nav_deck_html}\n<h1>{esc_t}</h1>\n"
        f"{switcher_html}\n{body_html}\n{_SIEVE_KEY_JS}\n</body>\n</html>\n"
    )


def _split_frontmatter(raw_text: str) -> tuple[dict, str]:
    text = (raw_text or "").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text.strip()
    end_idx = text.find("\n---\n", 4)
    if end_idx == -1:
        return {}, text.strip()
    fm_raw, body = text[4:end_idx], text[end_idx + 5 :].strip()
    try:
        loaded = yaml.safe_load(fm_raw)
        meta = loaded if isinstance(loaded, dict) else {}
    except Exception:
        meta = {}
    return meta, body


def _clean_edition_body(body: str, edition: str) -> str:
    cleaned = _RAW_TAG_RE.sub("", body or "").strip()
    cleaned = _WEEBO_LINE_RE.sub(r"<!-- weebo:\1 -->", cleaned)
    if edition == "norma":
        cleaned = re.sub(r"(?m)^\*\*Me\*\*:", "**Mike**:", cleaned)
    return "{% raw %}\n" + cleaned + "\n{% endraw %}\n"


def _build_edition_doc(edition: str, parent_meta: dict, ed_meta: dict, slug: str, date_str: str, base_url: str, body: str) -> tuple[str, str]:
    parent_url = str(parent_meta.get("permalink") or f"/futureproof/{slug}/").strip()
    if not parent_url.startswith("/"):
        parent_url = "/" + parent_url
    if not parent_url.endswith("/"):
        parent_url += "/"
    sub = "norma" if edition == "norma" else "brief"
    permalink = f"{parent_url}{sub}/"
    title = str(ed_meta.get("title") or parent_meta.get("title") or slug).strip()
    desc = str(ed_meta.get("summary") or parent_meta.get("meta_description") or parent_meta.get("description") or "").strip()
    aid = ed_meta.get("article_id") or parent_meta.get("article_id")
    img = parent_meta.get("image")
    img_path = img.get("path", "") if isinstance(img, dict) else (img if isinstance(img, str) else "")
    img_alt = img.get("alt", "") if isinstance(img, dict) else ""
    fm = [
        "---",
        "layout: post",
        f"edition: {edition}",
        f"title: {json.dumps(title, ensure_ascii=False)}",
        f"date: {date_str}",
        f"permalink: {permalink}",
        f"canonical_url: {base_url.rstrip('/')}{parent_url}",
        f"canonical_raw_url: {parent_url}",
        "sitemap: false",
    ]
    if desc:
        fm.extend([f"description: {json.dumps(desc, ensure_ascii=False)}", f"excerpt: {json.dumps(desc, ensure_ascii=False)}"])
    if str(aid or "").isdigit():
        fm.append(f"article_id: {int(aid)}")
    for k in ("gdoc_url", "vod_url"):
        if parent_meta.get(k):
            fm.append(f"{k}: {json.dumps(str(parent_meta[k]), ensure_ascii=False)}")
    if img_path:
        fm.extend(["image:", f"  path: {json.dumps(str(img_path), ensure_ascii=False)}", f"  alt: {json.dumps(str(img_alt or title), ensure_ascii=False)}"])
    fm.append("---")
    return permalink, "\n".join(fm) + "\n\n" + _clean_edition_body(body, edition)


def sync_good_read_editions(target_key: str, target_path: Path, verbose: bool = False) -> dict:
    if str(target_key) != "1" or not Path(target_path).is_dir():
        return {"norma": 0, "csuite": 0, "written": 0, "removed": 0}
    posts_dir = Path(target_path).expanduser().resolve()
    repo_root = posts_dir.parent
    targets = common.load_targets()
    base_url = str((targets.get(str(target_key)) or {}).get("base_url") or "https://" + "mikelev.in")
    specs = (("norma", posts_dir / "_abstracts", repo_root / "editions" / "norma"), ("csuite", posts_dir / "_briefs", repo_root / "editions" / "brief"))
    counts = {"norma": 0, "csuite": 0, "written": 0, "removed": 0}
    keep = {"norma": set(), "csuite": set()}
    for md_path in sorted(posts_dir.glob("*.md")):
        if not common._DATED_POST_RE.match(md_path.name):
            continue
        slug, date_str = md_path.stem[11:], md_path.name[:10]
        p_meta = None
        for ed_key, src_dir, out_dir in specs:
            src_file = src_dir / md_path.name
            if not src_file.is_file():
                continue
            if p_meta is None:
                p_meta, _ = _split_frontmatter(md_path.read_text(encoding="utf-8", errors="replace"))
            e_meta, e_body = _split_frontmatter(src_file.read_text(encoding="utf-8", errors="replace"))
            _, rendered = _build_edition_doc(ed_key, p_meta, e_meta, slug, date_str, base_url, e_body)
            out_file = out_dir / f"{slug}.md"
            keep[ed_key].add(out_file.name)
            counts[ed_key] += 1
            old = out_file.read_text(encoding="utf-8") if out_file.is_file() else None
            if old != rendered:
                out_dir.mkdir(parents=True, exist_ok=True)
                out_file.write_text(rendered, encoding="utf-8")
                counts["written"] += 1
    for ed_key, _, out_dir in specs:
        if out_dir.is_dir():
            for stale in sorted(out_dir.glob("*.md")):
                if stale.name not in keep[ed_key]:
                    stale.unlink()
                    counts["removed"] += 1
    if (counts["written"] or counts["removed"]) and (repo_root / ".git").exists() and (repo_root / "editions").exists():
        subprocess.run(["git", "-C", str(repo_root), "add", "--", "editions"], capture_output=True, text=True, check=False)
    if verbose or counts["written"] or counts["removed"]:
        print(f"📚 Good-Read Editions synced ({repo_root.name}): {counts['norma']} Norma, {counts['csuite']} C-Suite ({counts['written']} written, {counts['removed']} pruned).")
    counts["downstream"] = project_downstream_doors(posts_dir, verbose=verbose)
    return counts


def _write_bimodal(out_dir: Path, title: str, desc: str, date_s: str, canon: str, crumb: str, sw_html: str, sw_md: str, md_body: str, foot_html: str = "", foot_md: str = "", nav_deck_html: str = "") -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    md_doc = f"# {title}\n\n*{date_s}*" + (f" · {sw_md}" if sw_md else "") + f"\n\n{md_body}" + (f"\n\n---\n\n{foot_md}" if foot_md else "") + "\n"
    (out_dir / "index.md").write_text(md_doc, encoding="utf-8")
    body_h = f"<p style=\"color:#475569;font-size:0.9em;\">{html.escape(date_s)}</p>\n" + _md_to_html(md_body) + (f"\n{foot_html}" if foot_html else "")
    (out_dir / "index.html").write_text(_wrap_door_html(title, desc, canon, crumb, sw_html, body_h, nav_deck_html), encoding="utf-8")


def _resolve_brief_pillars(p_meta: dict, e_meta: dict, title: str, body: str) -> set[str]:
    import norma_extract
    raw_p = e_meta.get("pillars") if "pillars" in (e_meta or {}) else (p_meta or {}).get("pillars")
    if raw_p is not None:
        items = raw_p if isinstance(raw_p, list) else re.split(r"[,|\s]+", str(raw_p).strip("[]"))
        return {str(x).strip().upper() for x in items if str(x).strip()} & {"RFC_9110", "RFC_9111", "SUNPUG"}
    _, matched = norma_extract.score_pillars(title, body)
    return set(matched)


def project_downstream_doors(posts_dir: Path, stage_root: Path = SIEVE_STAGE_DIR, verbose: bool = False) -> dict:
    pdir, sroot = Path(posts_dir).expanduser().resolve(), Path(stage_root).expanduser().resolve()
    for sub in (sroot / "sunpug.io" / "stories", sroot / "rfc9110.org" / "briefs", sroot / "rfc9111.io" / "briefs"):
        if sub.exists():
            shutil.rmtree(sub)
    sp_origin = "https://" + "sunpug.io"
    sp_items, sp_rows, rfc_items, rfc_rows = [], [], {"rfc9110.org": [], "rfc9111.io": []}, {"rfc9110.org": [], "rfc9111.io": []}
    candidates = []
    for md_p in pdir.glob("*.md"):
        if common._DATED_POST_RE.match(md_p.name) and ((pdir / "_abstracts" / md_p.name).is_file() or (pdir / "_briefs" / md_p.name).is_file()):
            pm, _ = _split_frontmatter(md_p.read_text(encoding="utf-8", errors="replace"))
            candidates.append(((md_p.name[:10], int(pm.get("sort_order") or 0), md_p.stem), md_p, pm))
    for _, md_p, p_meta in sorted(candidates, key=lambda r: r[0], reverse=True):
        slug, date_s = md_p.stem[11:], md_p.name[:10]
        abs_p, brf_p = pdir / "_abstracts" / md_p.name, pdir / "_briefs" / md_p.name
        has_n, has_b = abs_p.is_file(), brf_p.is_file()
        n_meta, n_raw = _split_frontmatter(abs_p.read_text(encoding="utf-8", errors="replace")) if has_n else ({}, "")
        b_meta, b_raw = _split_frontmatter(brf_p.read_text(encoding="utf-8", errors="replace")) if has_b else ({}, "")
        if str(p_meta.get("sunpug", "true")).lower() not in ("false", "0", "no"):
            sp_base = f"{sp_origin}/stories/{slug}/"
            has_na = bool((na_p := AUDIO_CACHE_DIR / "norma" / f"{slug}.mp3").is_file() and na_p.stat().st_size > 0)
            nt = _scrub_upstream(str(n_meta.get("title") or p_meta.get("title") or slug), sp_base, "SunPug.io") if has_n else ""
            nd = _scrub_upstream(str(p_meta.get("meta_description") or p_meta.get("description") or ""), sp_base, "SunPug.io") if has_n else ""
            bt = _scrub_upstream(str(b_meta.get("title") or p_meta.get("title") or slug), sp_base, "SunPug.io") if has_b else ""
            bd = _scrub_upstream(str(b_meta.get("summary") or p_meta.get("meta_description") or ""), sp_base, "SunPug.io") if has_b else ""
            lead_t = nt if has_n else bt
            aid = int(n_meta.get("article_id") or p_meta.get("article_id") or 0)
            badges = " · ".join(x for x, ok in (("🎭 Socratic", has_n), ("🎧 Audio", has_na), ("💼 Brief", has_b)) if ok)
            sp_rows.append(f"- **{date_s}**" + (f" (`#{aid}`)" if aid else "") + f" — [{lead_t}](/stories/{slug}/) ({badges})")
            sp_items.append((slug, date_s, sp_base, has_n, has_b, has_na, lead_t, nt, nd, _scrub_upstream(n_raw, sp_base, "SunPug.io") if has_n else "", bt, bd, _scrub_upstream(b_raw, sp_base, "SunPug.io") if has_b else "", aid))
        if has_b:
            bt_raw, bd_raw = str(b_meta.get("title") or p_meta.get("title") or slug).strip(), str(b_meta.get("summary") or p_meta.get("meta_description") or "").strip()
            pillars = _resolve_brief_pillars(p_meta, b_meta, bt_raw, b_raw)
            for pk, dom, lbl in (("RFC_9110", "rfc9110.org", "RFC 9110"), ("RFC_9111", "rfc9111.io", "RFC 9111")):
                if pk in pillars:
                    rc_url = f"https://{dom}/briefs/{slug}/"
                    bt_d, bd_d = _scrub_upstream(bt_raw, rc_url, lbl), _scrub_upstream(bd_raw, rc_url, lbl)
                    rfc_rows[dom].append(f"- **{date_s}** — [{bt_d}](/briefs/{slug}/)" + (f" — {bd_d}" if bd_d else ""))
                    rfc_items[dom].append((slug, date_s, rc_url, lbl, bt_d, bd_d, _scrub_upstream(b_raw, rc_url, lbl)))
    sp_crumb = '<a href="/">← Sun Pug</a> &middot; <a href="/stories/">Good-Reads</a> &middot; <a href="index.md">Raw Markdown (RFC 9110)</a>'
    mf_p = AUDIO_CACHE_DIR / ".manifest.json"
    audio_mf = json.loads(mf_p.read_text(encoding="utf-8")) if mf_p.is_file() else {}
    sp_tracks = [{"slug": x[0], "id": x[13], "date": x[1], "title": x[7] or x[10], "description": x[8] or x[11] or x[7] or x[10], "src": f"/audio/norma/{x[0]}.mp3", "sp_url": f"/stories/{x[0]}/", "bytes": int((audio_mf.get(f"norma/{x[0]}") or {}).get("bytes") or (AUDIO_CACHE_DIR / "norma" / f"{x[0]}.mp3").stat().st_size), "duration_s": float((audio_mf.get(f"norma/{x[0]}") or {}).get("duration_s") or 360)} for x in sp_items if x[5]]
    sp_ring = {t["slug"]: k for k, t in enumerate(sp_tracks)}
    first_au_u = sp_tracks[0]["sp_url"] if sp_tracks else "/stories/"
    sp_u_n, sp_u_b, sp_t = [f"/stories/{x[0]}/" for x in sp_items], [f"/stories/{x[0]}/brief/" if (x[3] and x[4]) else f"/stories/{x[0]}/" for x in sp_items], [x[6] for x in sp_items]
    step_q, end_q, play_q = html.escape(generate_post_nav._STEP_BTN_JS, quote=True), html.escape(generate_post_nav._BINGE_ENDED_JS, quote=True), html.escape(_SIEVE_MEDIA_JS, quote=True)
    for i, (slug, date_s, sp_base, has_n, has_b, has_na, _, nt, nd, n_body, bt, bd, b_body, aid) in enumerate(sp_items):
        for ed, ok_ed, urls_ed, t_c, d_c, b_c in (("norma", has_n, sp_u_n, nt, nd, n_body), ("brief", has_b, sp_u_b, bt, bd, b_body)):
            if not ok_ed:
                continue
            prev_u, newer_u, deck_h, pnav_h, pnav_md = _item_surf(urls_ed, sp_t, i, "/stories/", "All Good-Reads", True)
            deck_h = deck_h.replace('href="/stories/" onclick=', f'href="{html.escape(first_au_u, quote=True)}" onclick=')
            au_h = ""
            if has_na and sp_tracks:
                rk = sp_ring[slug]
                pos_s = f"{rk + 1} of {len(sp_tracks)}" + (f" · #{aid}" if aid else "")
                pt, nt_r = sp_tracks[(rk - 1) % len(sp_tracks)], sp_tracks[(rk + 1) % len(sp_tracks)]
                au_h = f'<div class="sieve-audio" data-pos="{html.escape(pos_s, quote=True)}" data-title="{html.escape(t_c, quote=True)}" data-album="SunPug.io Audio Stories" data-playlist="/audio/norma/playlist.json" data-prev-src="{html.escape(pt["src"], quote=True)}" data-prev-title="{html.escape(pt["title"], quote=True)}" data-prev-url="{html.escape(pt["sp_url"], quote=True)}" data-next-src="{html.escape(nt_r["src"], quote=True)}" data-next-title="{html.escape(nt_r["title"], quote=True)}" data-next-url="{html.escape(nt_r["sp_url"], quote=True)}"><div style="display:flex;flex-wrap:wrap;gap:0.45rem;align-items:center;"><span>📱 <strong>Phone Binge (3-Voice Story):</strong></span><button type="button" data-step="-1" onclick="{step_q}">⏮ Prev</button><button type="button" data-step="1" onclick="{step_q}">Next ⏭</button><a href="/stories/podcast.xml" type="application/rss+xml">📡 Podcast RSS</a></div><audio controls preload="metadata" src="/audio/norma/{html.escape(slug, quote=True)}.mp3" onplay="{play_q}" onended="{end_q}"></audio><div style="margin-top:0.35rem;font-size:0.82em;color:#475569;">📱 Lock-Screen Binge Ring (<strong class="gra-pos">{html.escape(pos_s)}</strong>): <a class="gra-now" href="/stories/{html.escape(slug, quote=True)}/">{html.escape(t_c)}</a></div></div>'
            sw_bar = (f'<div class="sieve-bar"><span>Choose Depth:</span><span class="pill-on">🎭 Socratic Good-Read</span><a class="pill-off" href="/stories/{slug}/brief/">💼 Executive Brief</a></div>' if ed == "norma" else f'<div class="sieve-bar"><span>Choose Depth:</span><a class="pill-off" href="/stories/{slug}/">🎭 Socratic Good-Read</a><span class="pill-on">💼 Executive Brief</a></div>') if (has_n and has_b) else ""
            sw_md = " · ".join(x for x in ((f"[Executive Brief](/stories/{slug}/brief/)" if has_b else "") if ed == "norma" else (f"[Socratic Good-Read](/stories/{slug}/)" if has_n else ""), f"[Listen MP3](/audio/norma/{slug}.mp3)" if has_na else "") if x)
            dest = (sroot / "sunpug.io" / "stories" / slug / "brief") if (ed == "brief" and has_n) else (sroot / "sunpug.io" / "stories" / slug)
            _write_bimodal(dest, t_c, d_c, date_s, f"{sp_base}brief/" if (ed == "brief" and has_n) else sp_base, sp_crumb, sw_bar + au_h, sw_md, b_c, f"{_SUNPUG_BRAIN_HTML}\n{pnav_h}", f"{_SUNPUG_BRAIN_MD}\n\n{pnav_md}", deck_h)
    sp_idx = "\n".join(sp_rows) or "- *Good-Read episodes populate automatically from `_posts/_abstracts/`.*"
    _write_bimodal(sroot / "sunpug.io" / "stories", "Sun Pug Good-Reads: Socratic & Executive Editions", "Plain-English Socratic parables and architectural briefs on reproducible AI workflows.", "Updated Live", f"{sp_origin}/stories/", '<a href="/">← Sun Pug Home</a> &middot; <a href="index.md">Raw Markdown (RFC 9110)</a>', "", "", sp_idx, _SUNPUG_BRAIN_HTML, _SUNPUG_BRAIN_MD, _idx_surf(sp_u_n, "Good-Reads", True))
    (sroot / "sunpug.io" / "stories" / "podcast.xml").write_text(generate_post_nav.build_podcast_rss_xml(sp_tracks, sp_origin, "Sun Pug — Norma Centroid Audio Stories", "/stories/", "/stories/podcast.xml", "Plain-English 3-voice Socratic audio stories on reproducible local-first AI workflows.", url_key="sp_url"), encoding="utf-8")
    for dom, lbl in (("rfc9110.org", "RFC 9110 Executive Briefs"), ("rfc9111.io", "RFC 9111 Executive Briefs")):
        d_items = rfc_items[dom]
        d_urls, d_titles = [f"/briefs/{x[0]}/" for x in d_items], [x[4] for x in d_items]
        for i, (slug, date_s, rc_url, p_lbl, bt_d, bd_d, body_d) in enumerate(d_items):
            _, _, deck_h, pnav_h, pnav_md = _item_surf(d_urls, d_titles, i, "/briefs/", "All Briefs", False)
            rc_crumb = f'<a href="/">← {p_lbl}</a> &middot; <a href="/briefs/">Executive Briefs</a> &middot; <a href="index.md">Raw Markdown (RFC 9110)</a>'
            _write_bimodal(sroot / dom / "briefs" / slug, bt_d, bd_d, date_s, rc_url, rc_crumb, "", "", body_d, pnav_h, pnav_md, deck_h)
        r_idx = "\n".join(rfc_rows[dom]) or "- *Executive briefs populate automatically when `_posts/_briefs/` entries match this RFC pillar.*"
        _write_bimodal(sroot / dom / "briefs", lbl, f"Buttoned-up architectural specifications and wire audits for {dom}.", "Updated Live", f"https://{dom}/briefs/", f'<a href="/">← {dom} Home</a> &middot; <a href="index.md">Raw Markdown (RFC 9110)</a>', "", "", r_idx, "", "", _idx_surf(d_urls, "Briefs", False))
    leaks = sum(1 for f in sroot.rglob("*") if f.is_file() and re.search(r"mikelev\.in", f.read_text(encoding="utf-8"), re.IGNORECASE))
    res = {"sunpug": len(sp_rows), "rfc9110": len(rfc_rows["rfc9110.org"]), "rfc9111": len(rfc_rows["rfc9111.io"]), "upstream_leaks": leaks, "stage_root": str(sroot)}
    if verbose:
        print(f"🌐 Downstream Sieve staged ({sroot}): SunPug={res['sunpug']} [2], RFC9110={res['rfc9110']} [1], RFC9111={res['rfc9111']} [1], upstream_leaks={leaks}.")
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync 3-2-1 Progressive Good-Read Editions.")
    common.add_standard_arguments(parser)
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    sync_good_read_editions(args.target, common.get_target_path(args), verbose=args.verbose)
    return 0


if __name__ == "__main__":
    sys.exit(main())
