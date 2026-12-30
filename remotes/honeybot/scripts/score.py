"""
The Sheet Music for the Honeybot Player Piano.
Loops the newest published article with voice-synchronized Figlet title cards
so continuous 24/7 streams slice cleanly into per-article VOD episodes.
"""
import sys
from pathlib import Path

# Add script dir to path to find content_loader
sys.path.append(str(Path(__file__).parent))

# Set True only if you want to walk backward through recent + random archive
# posts after reading the newest article; False (default) loops the newest
# published article continuously for clean VOD episode segmentation.
ARCHIVE_WALK = False


def _extract_article_cues(article):
    """Parse article content into ordered player-piano cues, routing headings to Norma Centroid."""
    cues = []
    for chunk in article['content'].split('\n'):
        chunk = chunk.strip()
        if chunk.startswith("[[PATRONUS:") and chunk.endswith("]]"):
            inner = chunk[len("[[PATRONUS:"):-2].strip()
            parts = inner.rsplit(":", 1)
            key = parts[0].strip()
            try:
                duration = float(parts[1]) if len(parts) > 1 else 3.5
            except ValueError:
                duration = 3.5
            if key:
                cues.append(("PATRONUS", {"key": key, "duration": duration}))
        elif chunk.startswith("[[MEDIA:") and chunk.endswith("]]"):
            inner = chunk[len("[[MEDIA:"):-2].strip()
            parts = inner.rsplit(":", 1)
            key = parts[0].strip()
            try:
                duration = float(parts[1]) if len(parts) > 1 else 8.0
            except ValueError:
                duration = 8.0
            if key:
                cues.append(("MEDIA", {"path": key, "duration": duration}))
        elif chunk.startswith("[[HEADING:") and chunk.endswith("]]"):
            heading_text = chunk[len("[[HEADING:"):-2].strip()
            if heading_text:
                cues.append(("SAY", f"[[HEADING]] {heading_text}"))
        elif chunk and len(chunk) > 2:
            cues.append(("SAY", chunk))
    return cues


def append_article_content(script, article):
    """Append article body chunks, preserving player-piano directives."""
    script.extend(_extract_article_cues(article))


def _find_intermission_split(cues):
    """Locate a clean heading or speaker-turn boundary near the 50% mark of an article."""
    n = len(cues)
    if n < 16:
        return 0
    mid = n // 2
    lo = max(4, n // 3)
    hi = min(n - 4, (2 * n) // 3)
    best_idx = None
    best_dist = n
    turn_prefixes = ("[[heading]]", "mike:", "me:", "gemini", "claude", "chat g p t", "chatgpt", "shipmunk", "a i:")
    for idx in range(lo, hi + 1):
        cmd, val = cues[idx]
        if cmd == "SAY" and isinstance(val, str):
            low = val.strip().lower()
            if any(low.startswith(p) for p in turn_prefixes):
                dist = abs(idx - mid)
                if dist < best_dist:
                    best_dist = dist
                    best_idx = idx
    return best_idx if best_idx is not None else mid


import importlib
import forest as _forest

HERO_IMAGE_DURATION = 8.0
LINEAGE_CODA_STATE_PATH = Path("/tmp/honeybot_lineage_coda_idx")
GLOBAL_WEEBO_STEM = _forest.GLOBAL_WEEBO_STEM
GLOBAL_WEEBO_DURATION = _forest.GLOBAL_WEEBO_DURATION
GLOBAL_WEEBO_HEADING = _forest.GLOBAL_WEEBO_HEADING
GLOBAL_WEEBO_SAY = _forest.GLOBAL_WEEBO_SAY
LINEAGE_WEEBO_CODAS = _forest.LINEAGE_WEEBO_CODAS
END_OF_STORY_CARD_LABEL = _forest.END_OF_STORY_CARD_LABEL
END_OF_STORY_CTA_SAY = _forest.END_OF_STORY_CTA_SAY
END_OF_STORY_SEAL_STEM = getattr(_forest, "END_OF_STORY_SEAL_STEM", "seal-ambigram")
END_OF_STORY_WIZARD_STEM = getattr(_forest, "END_OF_STORY_WIZARD_STEM", "seal-ambigram-wizard")
END_OF_STORY_CTA_INTRO_SAY = getattr(_forest, "END_OF_STORY_CTA_INTRO_SAY", "")
END_OF_STORY_CTA_CARD_SAY = getattr(_forest, "END_OF_STORY_CTA_CARD_SAY", "")
END_OF_STORY_CTA_BODY_SAY = getattr(_forest, "END_OF_STORY_CTA_BODY_SAY", "")
END_OF_STORY_CTA_LEAD_SAY = getattr(_forest, "END_OF_STORY_CTA_LEAD_SAY", "")
END_OF_STORY_CTA_CUT_SAY = getattr(_forest, "END_OF_STORY_CTA_CUT_SAY", "")
LOOP_SIGNOFF_STEM = _forest.LOOP_SIGNOFF_STEM
LOOP_SIGNOFF_DURATION = _forest.LOOP_SIGNOFF_DURATION
LOOP_SIGNOFF_HEADING = _forest.LOOP_SIGNOFF_HEADING
LOOP_SIGNOFF_SAY = _forest.LOOP_SIGNOFF_SAY
SHOW_OPEN_CARD_LABEL = _forest.SHOW_OPEN_CARD_LABEL
SHOW_OPEN_WITH_STORY_TEMPLATE = _forest.SHOW_OPEN_WITH_STORY_TEMPLATE
SHOW_OPEN_FALLBACK_SAY = _forest.SHOW_OPEN_FALLBACK_SAY
_FOREST_SCORE_KEYS = (
    "GLOBAL_WEEBO_STEM", "GLOBAL_WEEBO_DURATION", "GLOBAL_WEEBO_HEADING", "GLOBAL_WEEBO_SAY",
    "LINEAGE_WEEBO_CODAS", "END_OF_STORY_CARD_LABEL", "END_OF_STORY_CTA_SAY",
    "END_OF_STORY_SEAL_STEM", "END_OF_STORY_WIZARD_STEM", "END_OF_STORY_CTA_INTRO_SAY",
    "END_OF_STORY_CTA_CARD_SAY", "END_OF_STORY_CTA_BODY_SAY",
    "END_OF_STORY_CTA_LEAD_SAY", "END_OF_STORY_CTA_CUT_SAY",
    "LOOP_SIGNOFF_STEM", "LOOP_SIGNOFF_DURATION", "LOOP_SIGNOFF_HEADING", "LOOP_SIGNOFF_SAY",
    "SHOW_OPEN_CARD_LABEL", "SHOW_OPEN_WITH_STORY_TEMPLATE", "SHOW_OPEN_FALLBACK_SAY",
)


def _sync_forest_messaging():
    """Hot-reload forest.py messaging constants when score.py compiles a playlist."""
    importlib.reload(_forest)
    globals().update({k: getattr(_forest, k) for k in _FOREST_SCORE_KEYS if hasattr(_forest, k)})


def _next_lineage_coda(coda_index=None, state_path=LINEAGE_CODA_STATE_PATH):
    """Select 1-in-3 intellectual-lineage diptych deterministically across reloads."""
    n = len(LINEAGE_WEEBO_CODAS)
    if coda_index is not None:
        return LINEAGE_WEEBO_CODAS[int(coda_index) % n]
    idx = 0
    p = Path(state_path)
    try:
        if p.is_file():
            idx = int(p.read_text(encoding="utf-8").strip() or "0")
    except Exception:
        idx = 0
    chosen = LINEAGE_WEEBO_CODAS[idx % n]
    try:
        tmp_p = p.with_name(f".{p.name}.tmp")
        tmp_p.write_text(f"{(idx + 1) % n}\n", encoding="utf-8")
        tmp_p.replace(p)
    except Exception:
        pass
    return chosen


def _append_article_performance(
    script, article, is_latest=True, is_pinned=False, next_article=None,
    is_loop_end=False, coda_index=None, coda_state_path=LINEAGE_CODA_STATE_PATH,
):
    """Emit symmetrical Opening Overture + Act I + Midpoint Intermission + Act II."""
    jb_idx = int(article.get("jukebox_index") or 0)
    ticker_tag = str(article.get("ticker_tag") or "").strip()
    raw_title = str(article.get("raw_title") or article.get("title") or "latest entry")
    title_str = str(article.get("title") or raw_title)
    jb_tag = f"story number {jb_idx}, " if jb_idx else ""
    if is_pinned and not is_latest:
        lead, sub_meta = f"Playing featured {jb_tag}published {article['date']}.", f"[FEATURED · {article['date']}]"
    elif is_latest:
        lead = f"Reading the latest entry, {jb_tag}published {article['date']}."
        sub_meta = f"[LATEST · {article['date']}]" if next_article else f"[{article['date']}]"
    else:
        lead, sub_meta = f"Playing {jb_tag}from {article['date']}.", f"[{article['date']}]"
    tag_seg = f" [{ticker_tag}]" if ticker_tag else ""
    art_id = (
        f"#{jb_idx}{tag_seg}: {raw_title} ({article['date']})"
        if jb_idx
        else str(
            article.get("id")
            or article.get("slug")
            or article.get("permalink")
            or f"{article.get('date', '')}:{raw_title}"
        ).strip()
    )
    card_lbl = f"STORYTIME #{jb_idx}" if jb_idx else "STORYTIME"
    script.append((
        "CARD",
        {
            "label": card_lbl,
            "subtitle": f"{raw_title}\n{sub_meta}",
            "say": f"{lead} Headline: {title_str}.",
            "article": art_id,
            "meta": {
                "title": title_str,
                "raw_title": raw_title,
                "image": str(article.get("image") or "").strip(),
                "jukebox_index": jb_idx,
                "ticker_tag": ticker_tag,
            },
        },
    ))
    script.append(("OVERTURE", {"title": title_str, "raw_title": raw_title, "jukebox_index": jb_idx, "ticker_tag": ticker_tag, "article": art_id}))
    script.append(("BGM", "START"))
    script.append(("BUMPER", {"slot": "post_overture"}))
    script.append(("SAY", "Reading entry..."))
    body_cues = _extract_article_cues(article)
    split_idx = _find_intermission_split(body_cues)
    if 0 < split_idx < len(body_cues):
        script.extend(body_cues[:split_idx])
        script.append(("BUMPER", {"slot": "pre_intermission"}))
        script.append(("INTERMISSION", {"title": title_str}))
        script.append(("SAY", "Resuming storytime with Act Two."))
        script.extend(body_cues[split_idx:])
    else:
        script.extend(body_cues)
    coda = _next_lineage_coda(coda_index=coda_index, state_path=coda_state_path)
    if coda and coda.get("say"):
        if coda.get("heading"):
            script.append(("SAY", f"[[HEADING]] {coda['heading']}"))
        if coda.get("stem"):
            script.append(("MEDIA", {"path": coda["stem"], "duration": coda["duration"], "overlay": True}))
        script.append(("SAY", coda["say"]))
    n_jb = int((next_article or {}).get("jukebox_index") or 0)
    n_tt = str((next_article or {}).get("title") or "").strip()
    next_say = f"Up next in our alternating rotation is story number {n_jb}, {n_tt}. " if (n_jb and n_tt) else ""
    use_wiz_cut = bool(END_OF_STORY_CTA_LEAD_SAY and END_OF_STORY_CTA_CUT_SAY)
    if use_wiz_cut and END_OF_STORY_CTA_CARD_SAY:
        intro_parts = [f"That concludes {article['title']}.", next_say.strip(), END_OF_STORY_CTA_INTRO_SAY.strip()]
        script.append(("SAY", "Norma: " + " ".join(p for p in intro_parts if p)))
        script.append((
            "CARD",
            {
                "label": END_OF_STORY_CARD_LABEL,
                "pace": "cta",
                "say": END_OF_STORY_CTA_CARD_SAY,
            },
        ))
    else:
        card_say = f"That concludes {article['title']}. {next_say}".strip() if use_wiz_cut else f"That concludes {article['title']}. {next_say}{END_OF_STORY_CTA_SAY}"
        script.append((
            "CARD",
            {
                "label": END_OF_STORY_CARD_LABEL,
                "pace": "standard",
                "say": card_say,
            },
        ))
        if use_wiz_cut and END_OF_STORY_CTA_BODY_SAY:
            script.append(("SAY", END_OF_STORY_CTA_BODY_SAY))
    if use_wiz_cut:
        script.append(("MEDIA", {"path": END_OF_STORY_SEAL_STEM, "duration": 6.0, "overlay": True}))
        script.append(("SAY", END_OF_STORY_CTA_LEAD_SAY))
        script.append(("MEDIA", {"path": END_OF_STORY_WIZARD_STEM, "duration": 5.5, "overlay": True, "cut": True}))
        script.append(("SAY", END_OF_STORY_CTA_CUT_SAY))
    script.append(("WAIT", 4 if use_wiz_cut else 1))
    if is_loop_end and LOOP_SIGNOFF_SAY:
        if LOOP_SIGNOFF_HEADING:
            script.append(("SAY", f"[[HEADING]] {LOOP_SIGNOFF_HEADING}"))
        if LOOP_SIGNOFF_STEM:
            script.append(("MEDIA", {"path": LOOP_SIGNOFF_STEM, "duration": LOOP_SIGNOFF_DURATION, "overlay": True}))
        script.append(("SAY", LOOP_SIGNOFF_SAY))
        script.append(("WAIT", 1))


def get_script(breaking=False, jukebox_index=None, ab_slot=0, coda_index=None, coda_state_path=LINEAGE_CODA_STATE_PATH):
    """Generate the Honeybot playlist (or a specific 1..N Jukebox selection)."""
    try:
        _sync_forest_messaging()
    except Exception:
        pass
    script = [("BUMPER", {"slot": "pre_intro"})]

    if jukebox_index:
        try:
            import importlib
            import content_loader
            importlib.reload(content_loader)
            jb_art = content_loader.get_article_by_jukebox_index(int(jukebox_index))
            if jb_art:
                _append_article_performance(script, jb_art, is_latest=False)
                return script
        except Exception as e:
            script.append(("SAY", f"Error loading story number {jukebox_index}: {e}"))

    if breaking or not ARCHIVE_WALK:
        articles = []
        try:
            import importlib
            import content_loader
            importlib.reload(content_loader)
            articles = content_loader.get_ab_playlist()
        except Exception as e:
            script.append(("SAY", f"Error compiling latest article: {e}"))
        slot = 0 if (breaking or len(articles) <= 1) else (int(ab_slot or 0) % len(articles))
        a0 = articles[slot] if articles else {}
        other = articles[1 - slot] if len(articles) > 1 else None
        is_pinned = (slot == 1)
        if not breaking:
            jb0 = a0.get("jukebox_index")
            hdr = "Featured" if is_pinned else ("Latest" if other else "Up Next")
            sub0 = f"{hdr} #{jb0}: {a0['raw_title']}" if (a0.get("raw_title") and jb0) else (f"Up Next: {a0['raw_title']}" if a0.get("raw_title") else "")
            role_s = "featured story" if is_pinned else ("our latest story" if other else "story")
            say0 = (
                SHOW_OPEN_WITH_STORY_TEMPLATE.format(role_s=role_s, jb0=jb0, title=a0["title"])
                if a0.get("title") and jb0
                else SHOW_OPEN_FALLBACK_SAY
            )
            script.append(("CARD", {"label": SHOW_OPEN_CARD_LABEL, "subtitle": sub0, "say": say0}))
        if a0:
            loop_done = (not breaking) and bool(articles) and (slot == len(articles) - 1)
            _append_article_performance(
                script,
                a0,
                is_latest=(slot == 0),
                is_pinned=is_pinned,
                next_article=other,
                is_loop_end=loop_done,
                coda_index=coda_index,
                coda_state_path=coda_state_path,
            )
        return script

    # Optional legacy archive walk (only reached when ARCHIVE_WALK = True)
    script.append((
        "CARD",
        {
            "label": "HONEYBOT\nLIVE",
            "say": "Greetings, entity. You are watching the Honeybot.",
        },
    ))
    try:
        import importlib
        import content_loader
        importlib.reload(content_loader)
        articles = content_loader.get_playlist(recent_n=10, include_archive=True)
        for i, article in enumerate(articles):
            if i == 10:
                script.append(("SAY", "Recent logs analysis complete. Engaging Random Access Memory."))
                script.append(("WAIT", 3))
            _append_article_performance(script, article, is_latest=(i == 0))
    except Exception as e:
        script.append(("SAY", f"Error compiling playlist: {e}"))
    return script
