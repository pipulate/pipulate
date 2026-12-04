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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lsa
import common

OUTPUT_NAME = "post_nav.json"
AUDIO_CACHE_DIR = Path.home() / ".cache" / "pipulate" / "good_reads_audio"
_BTN_JS = "var box=this.closest('.good-reads-audio'),au=box.querySelector('audio');box.querySelectorAll('button[data-src]').forEach(function(b){b.style.background='transparent';b.style.color='inherit';});this.style.background=this.dataset.bg;this.style.color='#0b0f17';if(au.getAttribute('src')!==this.dataset.src){au.setAttribute('src',this.dataset.src);au.load();au.play();}else{au.paused?au.play():au.pause();}"
_MEDIA_SESSION_JS = (
    "var box=this.closest('.good-reads-audio'),au=this,ms=navigator.mediaSession;"
    "if(ms&&box){"
    "var og=document.querySelector('meta[property=\"og:image\"]'),"
    "cur=au.getAttribute('src'),artist='MikeLev.in Good-Reads';"
    "box.querySelectorAll('button[data-src]').forEach(function(b){if(b.dataset.src===cur&&b.dataset.artist)artist=b.dataset.artist;});"
    "if(typeof MediaMetadata!=='undefined'){"
    "ms.metadata=new MediaMetadata({title:box.dataset.title||document.title,artist:artist,album:'MikeLev.in Audio Studio',artwork:og&&og.content?[{src:og.content}]:[]});"
    "}"
    "ms.setActionHandler('previoustrack',box.dataset.prev?function(){location.href=box.dataset.prev;}:null);"
    "ms.setActionHandler('nexttrack',box.dataset.next?function(){location.href=box.dataset.next;}:null);"
    "ms.setActionHandler('seekbackward',function(d){au.currentTime=Math.max(0,au.currentTime-((d&&d.seekOffset)||15));});"
    "ms.setActionHandler('seekforward',function(d){au.currentTime=Math.min(au.duration||1e9,au.currentTime+((d&&d.seekOffset)||15));});"
    "}"
)

def _fmt_dur(sec) -> str:
    if not sec or float(sec) <= 0:
        return ""
    s = int(round(float(sec)))
    return f"{s // 3600}h {(s % 3600) // 60:02d}m" if s >= 3600 else f"{max(1, s // 60)}m {s % 60:02d}s"

def _build_audio_bar_html(norma_url: str, raw_url: str, n_dur: str = "", r_dur: str = "", title: str = "", prev_url: str = "", next_url: str = "") -> str:
    tracks = [(u, lbl, bg, brd, art) for u, lbl, bg, brd, art in (
        (norma_url, f"🎭 Norma 3-Voice ({n_dur})" if n_dur else "🎭 Norma 3-Voice", "#f59e0b", "rgba(245,158,11,0.6)", "Norma · Mike · Shipmunk"),
        (raw_url, f"🎙️ Unabridged Ryan ({r_dur})" if r_dur else "🎙️ Unabridged Ryan", "#06b6d4", "rgba(6,182,212,0.6)", "Unabridged Journal (Ryan)"),
    ) if u]
    if not tracks:
        return ""
    btns = "".join(
        f'<button type="button" data-src="{html.escape(u, quote=True)}" data-bg="{bg}" data-artist="{html.escape(art, quote=True)}" style="cursor:pointer;padding:0.3rem 0.78rem;border-radius:999px;border:1px solid {brd};font-weight:700;font-size:0.85rem;background:{bg if i == 0 else "transparent"};color:{"#0b0f17" if i == 0 else "inherit"};" onclick="{_BTN_JS}">{html.escape(lbl)}</button>'
        for i, (u, lbl, bg, brd, art) in enumerate(tracks)
    )
    box_attrs = f' data-title="{html.escape(title, quote=True)}" data-prev="{html.escape(prev_url, quote=True)}" data-next="{html.escape(next_url, quote=True)}"'
    return f'<div class="good-reads-audio" role="region" aria-label="Article audio player"{box_attrs} style="margin:0.75rem 0 0.5rem;padding:0.75rem 1rem;border:1px solid rgba(56,189,248,0.32);border-radius:10px;background:rgba(13,17,23,0.72);"><div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:0.55rem;font-size:0.9rem;"><span style="font-weight:700;letter-spacing:0.04em;text-transform:uppercase;font-size:0.75rem;opacity:0.78;margin-right:0.2rem;">🎧 Listen:</span>{btns}</div><audio controls preload="metadata" src="{html.escape(tracks[0][0], quote=True)}" onplay="{html.escape(_MEDIA_SESSION_JS, quote=True)}" style="width:100%;height:36px;margin-top:0.55rem;display:block;"></audio></div>'

def _sync_trimnoir_audio_surface(repo_root: Path, audio_root: Path) -> None:
    layout_p, anchor = repo_root / "_layouts" / "post.html", '  <div style="text-align: center; margin-top: 2rem; font-size: 0.85em; opacity: 0.8;">'
    if layout_p.is_file() and anchor in (txt := layout_p.read_text(encoding="utf-8")) and "nav.audio_html" not in txt and "site.data.post_nav" in txt:
        layout_p.write_text(txt.replace(anchor, "  \x7b%- if nav.audio_html -%\x7d\n  \x7b\x7b nav.audio_html \x7d\x7d\n  \x7b%- endif -%\x7d\n\n" + anchor, 1), encoding="utf-8")
        if (repo_root / ".git").exists():
            subprocess.run(["git", "-C", str(repo_root), "add", "--", "_layouts/post.html"], capture_output=True, text=True, check=False)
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


def build_nav(metadata: list, per_page: int = 10, posts_dir: Path | None = None, audio_root: Path | None = AUDIO_CACHE_DIR) -> dict:
    """metadata is newest-first; neighbours are taken from that single ordering."""
    nav = {}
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
        if has_ra:
            entry["raw_audio_url"] = f"/audio/raw/{slug}.mp3"
        if au_bar := _build_audio_bar_html(entry.get("norma_audio_url", ""), entry.get("raw_audio_url", ""), _fmt_dur((audio_mf.get(f"norma/{slug}") or {}).get("duration_s")), _fmt_dur((audio_mf.get(f"raw/{slug}") or {}).get("duration_s")), title=str(item.get("title") or ""), prev_url=(entry.get("prev") or {}).get("url", ""), next_url=(entry.get("next") or {}).get("url", "")):
            entry["audio_html"] = au_bar
        cur_pg = (i // per_page) + 1
        entry["rank"] = i + 1
        entry["archive_page"] = cur_pg
        entry["older10_url"] = f"/page/{cur_pg + 1}/" if cur_pg < total_pages else ""
        entry["newer10_url"] = ("/" if cur_pg <= 2 else f"/page/{cur_pg - 1}/") if i > 0 else ""
        nav[url_key] = entry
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
    nav = build_nav(metadata, posts_dir=posts_dir, audio_root=AUDIO_CACHE_DIR if str(args.target) == "1" else None)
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
        _sync_trimnoir_audio_surface(repo_root, AUDIO_CACHE_DIR)

    newest = article_url(metadata[0])
    print(f"✅ Wrote {output_file} ({len(nav)} entries).")
    print(f"   Newest: {newest} -> prev={nav[newest].get('prev', {}).get('url', '-')}")


if __name__ == "__main__":
    main()
