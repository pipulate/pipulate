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


HERO_IMAGE_DURATION = 8.0
GLOBAL_WEEBO_STEM = "shannon-wiener"
GLOBAL_WEEBO_DURATION = 32.0
GLOBAL_WEEBO_HEADING = "The 1948 Cybernetic Coda"
GLOBAL_WEEBO_SAY = (
    "Gemini: In 1948, James Gleick's odd couple — Claude Shannon juggling on a unicycle at Bell Labs, "
    "and Norbert Wiener pacing in a three-piece suit at MIT — mapped both halves of that puzzle. "
    "Building wartime anti-aircraft predictors, Wiener proved that yanking controls on delayed signals "
    "causes wild overshoot; steady steering requires damped, full-day feedback rather than twitchy triggers. "
    "Meanwhile, Shannon proved digital bits copy forever with zero generation loss. "
    "Terrified by free infinite copies, corporate middlemen dragged computing back to 1965 mainframe "
    "time-sharing and called it the Cloud: scrape the public commons for free, freeze it into locked "
    "weights, and charge rent per click."
)


def _append_article_performance(script, article, is_latest=True, is_pinned=False, next_article=None):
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
    if GLOBAL_WEEBO_SAY:
        if GLOBAL_WEEBO_HEADING:
            script.append(("SAY", f"[[HEADING]] {GLOBAL_WEEBO_HEADING}"))
        if GLOBAL_WEEBO_STEM:
            script.append(("MEDIA", {"path": GLOBAL_WEEBO_STEM, "duration": GLOBAL_WEEBO_DURATION, "overlay": True}))
        script.append(("SAY", GLOBAL_WEEBO_SAY))
    n_jb = int((next_article or {}).get("jukebox_index") or 0)
    n_tt = str((next_article or {}).get("title") or "").strip()
    next_say = f"Up next in our alternating rotation is story number {n_jb}, {n_tt}. " if (n_jb and n_tt) else ""
    script.append((
        "CARD",
        {
            "label": "SUNPUG.IO &\nMIKELEV.IN",
            "pace": "standard",
            "say": (
                f"That concludes {article['title']}. {next_say}"
                "Remember the two addresses: local-first A I-Readiness tools at SunPug.io, "
                "and experience the long-form version of this story at MikeLev.in. "
                "Type any story number or menu in live chat to take control, or join the Founding 1,000 at MikeLev.in/discord — "
                "a human operator monitors this fishtank and can break in live."
            ),
        },
    ))
    script.append(("WAIT", 1))


def get_script(breaking=False, jukebox_index=None, ab_slot=0):
    """Generate the Honeybot playlist (or a specific 1..N Jukebox selection)."""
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
                f"Greetings, entity. You are watching A.I. Fishtank Story-Time on Honeybot. "
                f"Up next is {role_s} number {jb0}, titled: {a0['title']}. "
                "Type any available story number or nine eleven in live chat to take control."
                if a0.get("title") and jb0
                else (
                    "Greetings, entity. You are watching A.I. Fishtank Story-Time on Honeybot. "
                    "We are monitoring a home-hosted Nix O S web server and reading the latest Storytime entry."
                )
            )
            script.append(("CARD", {"label": "A.I. FISHTANK\nSTORY-TIME", "subtitle": sub0, "say": say0}))
        if a0:
            _append_article_performance(script, a0, is_latest=(slot == 0), is_pinned=is_pinned, next_article=other)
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
