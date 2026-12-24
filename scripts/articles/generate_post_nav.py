#!/usr/bin/env python3
"""
generate_post_nav.py

Precomputes previous/next post links as a Jekyll data file so the post layout
does an O(1) `site.data.post_nav[page.url]` lookup instead of walking
`site.posts` once per page (O(n^2) Liquid at 1,400+ posts).

Ordering is the same flat index the old post layout rebuilt in Liquid:
newest first, and within a day highest sort_order first. That ordering comes
from lsa.get_holographic_article_data(), which is also what llms.txt uses, so
the nav and the manifest can never disagree.

Convention (matches the retired design):
  prev = the OLDER post, next = the NEWER post.

Output: <target repo root>/_data/post_nav.json, keyed by page URL.

Usage:
    python scripts/articles/generate_post_nav.py -t 1
"""
import html
import os
import re
import sys
import json
import shutil
import subprocess
import argparse
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lsa
import common

OUTPUT_NAME = "post_nav.json"
AUDIO_CACHE_DIR = Path.home() / ".cache" / "pipulate" / "good_reads_audio"
_BINGE_ENDED_JS = "if(window.__graStep)window.__graStep(this,1,false);"
_STEP_BTN_JS = "var b=this.closest('.good-reads-audio,.sieve-audio'),a=b&&b.querySelector('audio');if(a){if(!window.__graStep&&a.onplay)a.onplay.call(a);if(window.__graStep)window.__graStep(a,Number(this.dataset.step),true);}"
_BTN_JS = "var box=this.closest('.good-reads-audio'),au=box.querySelector('audio');box.querySelectorAll('button[data-src]').forEach(function(b){b.style.background='transparent';b.style.color='inherit';});this.style.background=this.dataset.bg;this.style.color='#0b0f17';if(box.dataset.origTitle){box.dataset.title=box.dataset.origTitle;var nl=box.querySelector('.gra-now');if(nl){nl.textContent=box.dataset.origTitle;nl.setAttribute('href',box.dataset.origUrl||'#');}}if(au.getAttribute('src')!==this.dataset.src){au.setAttribute('src',this.dataset.src);au.load();au.play();}else{au.paused?au.play():au.pause();}"
def build_binge_onplay_js(album: str = "Audio Stories") -> str:
    return (
        "var au=this,box=au.closest('.good-reads-audio,.sieve-audio');if(!box)return;"
        "document.querySelectorAll('audio').forEach(function(o){if(o!==au&&!o.paused)o.pause();});"
        "if(!window.__graStep){"
        "window.__graCue=function(el,txt){if(!txt||document.visibilityState!=='visible'||!window.speechSynthesis||typeof SpeechSynthesisUtterance==='undefined')return;"
        "try{window.speechSynthesis.cancel();el.volume=0.18;var u=new SpeechSynthesisUtterance(txt),done=0,rs=function(){if(!done){done=1;el.volume=1.0;}};"
        "u.rate=1.15;u.onend=rs;u.onerror=rs;setTimeout(rs,1600);window.speechSynthesis.speak(u);}catch(e){el.volume=1.0;}};"
        "window.__graSync=function(el){var bx=el.closest('.good-reads-audio,.sieve-audio'),ms=navigator.mediaSession;if(!ms||!bx)return;"
        "var og=document.querySelector('meta[property=\"og:image\"]'),cur=el.getAttribute('src')||'',art='Norma · Mike · Shipmunk',pos=bx.dataset.pos||'';"
        "bx.querySelectorAll('button[data-src]').forEach(function(b){if(b.dataset.src===cur&&b.dataset.artist)art=b.dataset.artist;});"
        "var mt=(pos?'['+pos+'] ':'')+(bx.dataset.title||document.title);"
        "if(typeof MediaMetadata!=='undefined'){ms.metadata=new MediaMetadata({title:mt,artist:art,album:bx.dataset.album||'" + album + "',artwork:og&&og.content?[{src:og.content}]:[]});}"
        "try{ms.setActionHandler('seekbackward',null);ms.setActionHandler('seekforward',null);}catch(e){}"
        "try{ms.setActionHandler('previoustrack',function(){window.__graStep(el,-1,false);});ms.setActionHandler('nexttrack',function(){window.__graStep(el,1,false);});"
        "ms.setActionHandler('play',function(){el.play();});ms.setActionHandler('pause',function(){el.pause();});}catch(e){}};"
        "window.__graStep=function(el,dir,speak){var bx=el.closest('.good-reads-audio,.sieve-audio');if(!bx)return;var cur=el.getAttribute('src')||'',ls=window.__graList;"
        "var go=function(tr,idx,tot){if(!tr||!tr.src)return;el.setAttribute('src',tr.src);bx.dataset.title=tr.title||bx.dataset.title||'';"
        "var ps=tot?((idx+1)+' of '+tot+(tr.id?' · #'+tr.id:'')):(tr.id?'#'+tr.id:'');if(ps){bx.dataset.pos=ps;var pl=bx.querySelector('.gra-pos');if(pl)pl.textContent=ps;}"
        "var u=bx.classList.contains('sieve-audio')?('/stories/'+tr.slug+'/'):(tr.norma_url||tr.url||'/');bx.dataset.url=u;"
        "var nl=bx.querySelector('.gra-now');if(nl){nl.textContent=tr.title||tr.slug;nl.setAttribute('href',u);}"
        "el.load();var p=el.play();if(p&&p.catch)p.catch(function(){});if(speak&&tot)window.__graCue(el,(idx+1)+' of '+tot+(tr.id?', story '+tr.id:''));window.__graSync(el);};"
        "if(ls&&ls.length){var k=-1;for(var i=0;i<ls.length;i++){if(ls[i].src===cur||cur.indexOf('/'+ls[i].slug+'.mp3')!==-1){k=i;break;}}"
        "var nk=k<0?0:(k+dir+ls.length)%ls.length;go(ls[nk],nk,ls.length);return;}"
        "var fs=dir<0?bx.dataset.prevSrc:bx.dataset.nextSrc,ft=dir<0?bx.dataset.prevTitle:bx.dataset.nextTitle,fu=dir<0?bx.dataset.prevUrl:bx.dataset.nextUrl;"
        "if(fs){var m=fs.match(/\\/([^\\/]+)\\.mp3$/);go({src:fs,title:ft||'',url:fu||'/',slug:m?m[1]:''},0,0);}};}"
        "window.__graSync(au);"
        "if(!window.__graList&&!window.__graFetch&&window.fetch){window.__graFetch=1;"
        "fetch(box.dataset.playlist||'/audio/norma/playlist.json').then(function(r){return r.ok?r.json():null;})"
        ".then(function(d){if(d&&d.tracks&&d.tracks.length)window.__graList=d.tracks;}).catch(function(){});}"
    )
_MEDIA_SESSION_JS = build_binge_onplay_js("MikeLev.in Audio Stories")

def _fmt_dur(sec) -> str:
    if not sec or float(sec) <= 0:
        return ""
    s = int(round(float(sec)))
    return f"{s // 3600}h {(s % 3600) // 60:02d}m" if s >= 3600 else f"{max(1, s // 60)}m {s % 60:02d}s"

def _rfc2822_date(date_s: str) -> str:
    try:
        dt = datetime.strptime((date_s or "")[:10], "%Y-%m-%d").replace(hour=12, tzinfo=timezone.utc)
    except ValueError:
        dt = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    return format_datetime(dt)

def _read_post_desc(md_p: Path | None, fallback: str) -> str:
    if md_p and md_p.is_file():
        head = md_p.read_text(encoding="utf-8", errors="replace")[:2500]
        if (m := re.search(r"(?m)^(?:meta_description|excerpt|description):\s*['\"]?(.+?)['\"]?\s*$", head)) and not m.group(1).endswith("\\"):
            return m.group(1).strip()
    return fallback

def build_podcast_rss_xml(tracks: list[dict], origin: str, ch_title: str, ch_link: str, feed_path: str, ch_desc: str, img_path: str = "/apple-touch-icon.png", url_key: str = "norma_url") -> str:
    base, esc, last_pub = origin.rstrip("/"), html.escape, (_rfc2822_date(tracks[0]["date"]) if tracks else _rfc2822_date("2026-01-01"))
    items = [
        f"    <item>\n      <title>{esc(str(tr.get('title') or tr['slug']))}</title>\n      <link>{esc(base + str(tr.get(url_key) or tr.get('url') or '/'))}</link>\n"
        f"      <guid isPermaLink=\"false\">norma-{esc(tr['slug'])}</guid>\n      <pubDate>{_rfc2822_date(tr.get('date', ''))}</pubDate>\n"
        f"      <description>{esc(str(tr.get('description') or tr.get('title') or tr['slug']))}</description>\n"
        f"      <enclosure url=\"{esc(base + tr['src'], quote=True)}\" length=\"{max(1, int(tr.get('bytes') or 0))}\" type=\"audio/mpeg\"/>\n"
        f"      <itunes:duration>{max(1, int(round(float(tr.get('duration_s') or 360))))}</itunes:duration>\n      <itunes:explicit>false</itunes:explicit>\n    </item>"
        for tr in tracks
    ]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:atom="http://www.w3.org/2005/Atom">\n  <channel>\n'
        f"    <title>{esc(ch_title)}</title>\n    <link>{esc(base + ch_link)}</link>\n    <atom:link href=\"{esc(base + feed_path, quote=True)}\" rel=\"self\" type=\"application/rss+xml\"/>\n"
        f"    <description>{esc(ch_desc)}</description>\n    <language>en-us</language>\n    <lastBuildDate>{last_pub}</lastBuildDate>\n"
        f"    <itunes:author>Mike Levin</itunes:author>\n    <itunes:type>episodic</itunes:type>\n    <itunes:explicit>false</itunes:explicit>\n    <itunes:category text=\"Technology\"/>\n"
        f"    <itunes:image href=\"{esc(base + img_path, quote=True)}\"/>\n" + ("\n".join(items) + "\n" if items else "") + "  </channel>\n</rss>\n"
    )

def _build_audio_bar_html(norma_url: str, raw_url: str, n_dur: str = "", r_dur: str = "", title: str = "", cur_url: str = "", prev_tr: dict | None = None, next_tr: dict | None = None, ring_pos: int = 0, ring_total: int = 0, article_id: int = 0) -> str:
    tracks = [(u, lbl, bg, brd, art) for u, lbl, bg, brd, art in (
        (norma_url, f"🎭 Norma Story ({n_dur})" if n_dur else "🎭 Norma Story", "#f59e0b", "rgba(245,158,11,0.6)", "Norma · Mike · Shipmunk"),
        (raw_url, f"🎙️ Long Version ({r_dur})" if r_dur else "🎙️ Long Version", "#06b6d4", "rgba(6,182,212,0.6)", "Full Draft (Ryan)"),
    ) if u]
    if not tracks:
        return ""
    def _q(val) -> str:
        return html.escape(str(val or ""), quote=True)
    pos_s = (f"{ring_pos} of {ring_total}" + (f" · #{article_id}" if article_id else "")) if (ring_pos > 0 and ring_total > 0) else (f"#{article_id}" if article_id else "Loop")
    btns = "".join(f'<button type="button" data-src="{_q(u)}" data-bg="{bg}" data-artist="{_q(art)}" style="cursor:pointer;padding:0.3rem 0.78rem;border-radius:999px;border:1px solid {brd};font-weight:700;font-size:0.85rem;background:{bg if i == 0 else "transparent"};color:{"#0b0f17" if i == 0 else "inherit"};" onclick="{_q(_BTN_JS)}">{html.escape(lbl)}</button>' for i, (u, lbl, bg, brd, art) in enumerate(tracks))
    st_b = "cursor:pointer;padding:0.28rem 0.62rem;border-radius:999px;border:1px solid rgba(255,255,255,0.25);background:transparent;color:inherit;font-weight:600;font-size:0.8rem;"
    nav_b = f'<button type="button" data-step="-1" style="{st_b}" title="Previous audio story (speaks loop index)" onclick="{_q(_STEP_BTN_JS)}">⏮ Prev</button><button type="button" data-step="1" style="{st_b}" title="Next audio story (speaks loop index)" onclick="{_q(_STEP_BTN_JS)}">Next ⏭</button><a href="/podcast.xml" type="application/rss+xml" style="padding:0.28rem 0.62rem;border-radius:999px;border:1px solid rgba(56,189,248,0.45);font-size:0.78rem;font-weight:600;text-decoration:none;">📡 Podcast RSS</a>'
    pt, nt = prev_tr or {}, next_tr or {}
    attrs = f' data-pos="{_q(pos_s)}" data-title="{_q(title)}" data-orig-title="{_q(title)}" data-url="{_q(cur_url)}" data-orig-url="{_q(cur_url)}" data-playlist="/audio/norma/playlist.json" data-prev-src="{_q(pt.get("src"))}" data-prev-title="{_q(pt.get("title"))}" data-prev-url="{_q(pt.get("norma_url") or pt.get("url"))}" data-next-src="{_q(nt.get("src"))}" data-next-title="{_q(nt.get("title"))}" data-next-url="{_q(nt.get("norma_url") or nt.get("url"))}"'
    ring = f'<div style="margin-top:0.42rem;text-align:center;font-size:0.78rem;opacity:0.9;">📱 Lock-Screen Binge Ring (<strong class="gra-pos" style="color:#fbbf24;">{html.escape(pos_s)}</strong>): <a class="gra-now" href="{_q(cur_url)}" style="text-decoration:underline;">{html.escape(title)}</a></div>'
    return f'<div class="good-reads-audio" role="region" aria-label="Article audio player"{attrs} style="margin:0.75rem 0 0.5rem;padding:0.75rem 1rem;border:1px solid rgba(56,189,248,0.32);border-radius:10px;background:rgba(13,17,23,0.72);"><div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:0.5rem;font-size:0.9rem;"><span style="font-weight:700;letter-spacing:0.04em;text-transform:uppercase;font-size:0.75rem;opacity:0.88;color:#fbbf24;margin-right:0.15rem;">📱 Phone Binge:</span>{btns}{nav_b}</div><audio controls preload="metadata" src="{_q(tracks[0][0])}" onplay="{_q(_MEDIA_SESSION_JS)}" onended="{_q(_BINGE_ENDED_JS)}" style="width:100%;height:36px;margin-top:0.55rem;display:block;"></audio>{ring}</div>'

def _sync_trimnoir_audio_surface(repo_root: Path, audio_root: Path, norma_tracks: list[dict] | None = None) -> None:
    if norma_tracks is not None and audio_root.is_dir():
        pl_p = audio_root / "norma" / "playlist.json"
        pl_p.parent.mkdir(parents=True, exist_ok=True)
        pl_txt = json.dumps({"schema": 1, "count": len(norma_tracks), "tracks": [{k: t[k] for k in ("slug", "id", "ring_pos", "ring_total", "date", "title", "src", "url", "norma_url", "duration_s", "bytes") if k in t} for t in norma_tracks]}, indent=1, ensure_ascii=False) + "\n"
        if not pl_p.is_file() or pl_p.read_text(encoding="utf-8") != pl_txt:
            pl_p.write_text(pl_txt, encoding="utf-8")
        rss_txt = build_podcast_rss_xml(norma_tracks, "https://" + "mikelev.in", "MikeLev.in — Norma Centroid Audio Stories", "/", "/podcast.xml", "Plain-English 3-voice Socratic audio stories on future-proof local-first AI, Linux, Python, Vim, and Git.")
        rss_p = repo_root / "podcast.xml"
        if not rss_p.is_file() or rss_p.read_text(encoding="utf-8") != rss_txt:
            rss_p.write_text(rss_txt, encoding="utf-8")
        if (repo_root / "_site").is_dir():
            (repo_root / "_site" / "podcast.xml").write_text(rss_txt, encoding="utf-8")
        if (repo_root / ".git").exists():
            subprocess.run(["git", "-C", str(repo_root), "add", "--", "podcast.xml", "_layouts/post.html", "_layouts/default.html"], capture_output=True, text=True, check=False)
    layout_p, anchor = repo_root / "_layouts" / "post.html", '  <div style="text-align: center; margin-top: 2rem; font-size: 0.85em; opacity: 0.8;">'
    if layout_p.is_file() and anchor in (txt := layout_p.read_text(encoding="utf-8")) and "nav.audio_html" not in txt and "site.data.post_nav" in txt:
        layout_p.write_text(txt.replace(anchor, "  \x7b%- if nav.audio_html -%\x7d\n  \x7b\x7b nav.audio_html \x7d\x7d\n  \x7b%- endif -%\x7d\n\n" + anchor, 1), encoding="utf-8")
    if (site_dir := repo_root / "_site").is_dir() and audio_root.is_dir():
        for sub in ("norma", "raw"):
            for f in ((audio_root / sub).iterdir() if (audio_root / sub).is_dir() else ()):
                if f.is_file() and f.suffix in (".mp3", ".json") and not ((dst_f := site_dir / "audio" / sub / f.name).is_file() and dst_f.stat().st_size == f.stat().st_size):
                    dst_f.parent.mkdir(parents=True, exist_ok=True)
                    dst_f.unlink(missing_ok=True)
                    try:
                        os.link(f, dst_f)
                    except OSError:
                        shutil.copy2(f, dst_f)


def article_url(item: dict) -> str:
    """Mirror the site's URL contract: honor an explicit permalink, else /:slug/."""
    permalink = str(item.get("permalink") or "").strip()
    if permalink:
        if not permalink.startswith("/"):
            permalink = "/" + permalink
        if not permalink.endswith("/"):
            permalink += "/"
        return permalink
    stem = Path(item["filename"]).stem
    slug = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", stem)
    return f"/{slug}/"


def build_nav(metadata: list, per_page: int = 10, posts_dir: Path | None = None, audio_root: Path | None = AUDIO_CACHE_DIR, norma_tracks_out: list | None = None) -> dict:
    """metadata is newest-first; neighbours are taken from that single ordering."""
    nav, norma_tracks, audio_rows = {}, [], []
    total = len(metadata)
    total_pages = max(1, (total + per_page - 1) // per_page)
    mf_p = (audio_root / ".manifest.json") if audio_root else None
    audio_mf = json.loads(mf_p.read_text(encoding="utf-8")) if (mf_p and mf_p.is_file()) else {}
    for i, item in enumerate(metadata):
        entry = {}
        if i + 1 < total:                     # older neighbour
            older = metadata[i + 1]
            entry["prev"] = {"url": article_url(older), "title": older.get("title", "")}
        if i > 0:                             # newer neighbour
            newer = metadata[i - 1]
            entry["next"] = {"url": article_url(newer), "title": newer.get("title", "")}
        aid = item.get("article_id")
        entry["position"] = aid if isinstance(aid, int) and aid > 0 else (total - i)
        if isinstance(aid, int) and aid > 0:
            entry["article_id"] = aid
        jb_coin = item.get("jukebox_coin")
        if jb_coin is None and item.get("path"):
            jb_coin = common.read_frontmatter_bool(item["path"], "jukebox_coin")
        entry["jukebox_coin"] = bool(jb_coin)
        url_key = article_url(item)
        fname = Path(item["filename"]).name if item.get("filename") else ""
        slug = fname[11:-3] if len(fname) > 14 and fname.endswith(".md") else Path(fname).stem
        base_posts = Path(posts_dir) if posts_dir else (Path(item["path"]).parent if item.get("path") else None)
        ed_root = base_posts.parent / "editions" if base_posts else None
        has_norma = bool(fname and base_posts and (base_posts / "_abstracts" / fname).is_file())
        has_csuite = bool(fname and base_posts and (base_posts / "_briefs" / fname).is_file())
        norma_ready = bool(has_norma and slug and ed_root and (ed_root / "norma" / f"{slug}.md").is_file())
        csuite_ready = bool(has_csuite and slug and ed_root and (ed_root / "brief" / f"{slug}.md").is_file())
        entry["has_norma"] = has_norma
        entry["has_csuite"] = has_csuite
        entry["norma_ready"] = norma_ready
        entry["csuite_ready"] = csuite_ready
        if has_norma:
            entry["norma_url"] = f"{url_key}norma/"
        if has_csuite:
            entry["csuite_url"] = f"{url_key}brief/"
        has_na = bool(audio_root and slug and (na_p := audio_root / "norma" / f"{slug}.mp3").is_file() and na_p.stat().st_size > 0)
        has_ra = bool(audio_root and slug and (ra_p := audio_root / "raw" / f"{slug}.mp3").is_file() and ra_p.stat().st_size > 0)
        entry["has_norma_audio"], entry["has_raw_audio"] = has_na, has_ra
        if has_na:
            entry["norma_audio_url"] = f"/audio/norma/{slug}.mp3"
            m_ent = audio_mf.get(f"norma/{slug}") or {}
            norma_tracks.append({"slug": slug, "id": entry.get("article_id") or entry["position"], "date": fname[:10], "title": str(item.get("title") or slug), "description": _read_post_desc((base_posts / fname) if (base_posts and fname) else None, str(item.get("title") or slug)), "src": entry["norma_audio_url"], "url": url_key, "norma_url": entry.get("norma_url") or url_key, "duration_s": round(float(m_ent.get("duration_s") or 360), 2), "bytes": int(m_ent.get("bytes") or (audio_root / "norma" / f"{slug}.mp3").stat().st_size)})
        if has_ra:
            entry["raw_audio_url"] = f"/audio/raw/{slug}.mp3"
        if has_na or has_ra:
            audio_rows.append((url_key, slug, str(item.get("title") or ""), len(norma_tracks) - 1 if has_na else -1))
        cur_pg = (i // per_page) + 1
        entry["rank"] = i + 1
        entry["archive_page"] = cur_pg
        entry["older10_url"] = f"/page/{cur_pg + 1}/" if cur_pg < total_pages else ""
        entry["newer10_url"] = ("/" if cur_pg <= 2 else f"/page/{cur_pg - 1}/") if i > 0 else ""
        nav[url_key] = entry
    n_tot = len(norma_tracks)
    for idx_t, tr_d in enumerate(norma_tracks):
        tr_d["ring_pos"], tr_d["ring_total"] = idx_t + 1, n_tot
    for u_k, sl, tit, r_i in audio_rows:
        en = nav[u_k]
        p_t = norma_tracks[(r_i - 1) % n_tot] if (norma_tracks and r_i >= 0) else (norma_tracks[-1] if norma_tracks else None)
        n_t = norma_tracks[(r_i + 1) % n_tot] if (norma_tracks and r_i >= 0) else (norma_tracks[0] if norma_tracks else None)
        en["audio_html"] = _build_audio_bar_html(en.get("norma_audio_url", ""), en.get("raw_audio_url", ""), _fmt_dur((audio_mf.get(f"norma/{sl}") or {}).get("duration_s")), _fmt_dur((audio_mf.get(f"raw/{sl}") or {}).get("duration_s")), title=tit, cur_url=en.get("norma_url") or u_k, prev_tr=p_t, next_tr=n_t, ring_pos=(r_i + 1 if r_i >= 0 else 0), ring_total=(n_tot if r_i >= 0 else 0), article_id=int(en.get("article_id") or en.get("position") or 0))
    if norma_tracks_out is not None:
        norma_tracks_out[:] = norma_tracks
    return nav


def main():
    parser = argparse.ArgumentParser(description="Generate _data/post_nav.json (prev/next links).")
    common.add_standard_arguments(parser)
    args = parser.parse_args()

    posts_dir = common.get_target_path(args)
    repo_root = posts_dir.parent
    data_dir = repo_root / "_data"
    output_file = data_dir / OUTPUT_NAME

    metadata = lsa.get_holographic_article_data(str(posts_dir))  # newest-first
    if not metadata:
        data_dir.mkdir(parents=True, exist_ok=True)
        output_file.write_text(json.dumps({"_meta": {"total": 0}}, indent=1) + "\n", encoding="utf-8")
        print(f"ℹ️  0 articles under {posts_dir}; wrote empty {output_file}.")
        return

    # THE FALLBACK'S REACHABILITY, SELF-REPORTING (2026-09-04). article_url
    # above invents "/<slug>/" for a post with no frontmatter permalink, while
    # lsa.default_permalink invents "/<prefix>/<slug>" for that same post.
    # They disagree, and NEITHER is authoritative: what Jekyll serves comes
    # from _config.yml's permalink: setting -- "/:slug/" for trimnoir, and the
    # unset `date` default for grimoire, which is neither of the two guesses.
    # permalink_prefix cannot settle it, because that value answers a
    # different question (where articleizer WRITES new posts), and it lives in
    # a file that does not own Jekyll's routing.
    # So: do not pick a winner blind. Make the branch speak. Silence means
    # every post carried its own permalink and the disagreement never fired,
    # which is the reading that decides whether a fix is owed at all.
    unlinked = [i["filename"] for i in metadata if not str(i.get("permalink") or "").strip()]
    if unlinked:
        print(f"⚠️ {len(unlinked)} post(s) have no frontmatter permalink; their nav keys are GUESSED as /<slug>/.")
        for name in unlinked[:5]:
            print(f"   - {name}")
        if len(unlinked) > 5:
            print(f"   ... and {len(unlinked) - 5} more")
    norma_tracks: list[dict] = []
    nav = build_nav(metadata, posts_dir=posts_dir, audio_root=AUDIO_CACHE_DIR if str(args.target) == "1" else None, norma_tracks_out=norma_tracks)
    if len(nav) != len(metadata):
        print(f"⚠️ URL collision: {len(metadata)} posts collapsed to {len(nav)} nav keys.")

    per_page = 10
    total_pages = max(1, (len(metadata) + per_page - 1) // per_page)
    meta_info = {
        "total": len(metadata),
        "per_page": per_page,
        "total_pages": total_pages,
        "norma_count": sum(1 for v in nav.values() if v.get("has_norma")),
        "csuite_count": sum(1 for v in nav.values() if v.get("has_csuite")),
        "norma_ready_count": sum(1 for v in nav.values() if v.get("norma_ready")),
        "csuite_ready_count": sum(1 for v in nav.values() if v.get("csuite_ready")),
        "norma_audio_count": sum(1 for v in nav.values() if v.get("has_norma_audio")),
        "raw_audio_count": sum(1 for v in nav.values() if v.get("has_raw_audio")),
        "newest_url": article_url(metadata[0]),
        "newest_title": metadata[0].get("title", ""),
        "newest_id": metadata[0].get("article_id") or len(metadata),
        "page2_url": "/page/2/" if total_pages > 1 else "",
    }
    payload = {"_meta": meta_info, **nav}
    data_dir.mkdir(parents=True, exist_ok=True)
    rendered_nav = json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    if not output_file.is_file() or output_file.read_text(encoding="utf-8") != rendered_nav:
        output_file.write_text(rendered_nav, encoding="utf-8")
    if str(args.target) == "1":
        _sync_trimnoir_audio_surface(repo_root, AUDIO_CACHE_DIR, norma_tracks)

    newest = article_url(metadata[0])
    print(f"✅ Wrote {output_file} ({len(nav)} entries).")
    print(f"   Newest: {newest} -> prev={nav[newest].get('prev', {}).get('url', '-')}")


if __name__ == "__main__":
    main()
