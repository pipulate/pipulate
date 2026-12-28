import json
import os
import re
import argparse
import getpass
from datetime import datetime
from pathlib import Path
import sys

# Standard Config Location
CONFIG_DIR = Path.home() / ".config" / "pipulate"
TARGETS_FILE = Path(os.environ.get("PIPULATE_BLOGS_CONFIG", CONFIG_DIR / "blogs.json")).expanduser()
KEYS_FILE = CONFIG_DIR / "keys.json"
LAST_PUBLISHED_FILE = CONFIG_DIR / "last_published.json"

# YouTube Live Summon Thresholds (ytwatch)
# Minimum simultaneous viewers required to ring the bell + send an ntfy push
# (2 = viewer + their trusted advisor; lone 1-viewer drive-bys stay silent unless they comment)
YT_VIEWER_ALERT_MIN = int(os.environ.get("PIPULATE_YT_VIEWER_MIN", "2"))
YT_VIEWER_CLEAR_MAX = int(os.environ.get("PIPULATE_YT_CLEAR_MAX", "1"))  # Max viewers considered 'quiet studio' (1=self, 0=away, <0=off)
YT_VIEWER_ALERT_DWELL = int(os.environ.get("PIPULATE_YT_VIEWER_DWELL", "60"))  # Seconds viewers must stay >= min before alerting
YT_VIEWER_ALERT_COOLDOWN = int(os.environ.get("PIPULATE_YT_VIEWER_COOLDOWN", "300"))  # Seconds between any two viewer alerts
YT_VIEWER_FAST_POLL = int(os.environ.get("PIPULATE_YT_FAST_POLL", "5"))  # Seconds between lightweight updated_metadata viewer checks
YT_WEEBO_CLOBBER_GUARD = int(os.environ.get("PIPULATE_YT_WEEBO_GUARD", "120"))  # Seconds (2m cooldown) between ytwatch Weebo popups
DISCORD_INVITE_CODE = os.environ.get("PIPULATE_DISCORD_INVITE", "YVsBnxuHBt")
DISCORD_FOUNDING_GOAL = int(os.environ.get("PIPULATE_DISCORD_GOAL", "1000"))
DEFAULT_DISCORD_INVITE_URL = "https\x3a//discord\x2egg/" + DISCORD_INVITE_CODE

DEFAULT_POSTS_DIR = Path(
    os.environ.get("PIPULATE_DEFAULT_POSTS_DIR", Path.home() / "repos" / "trimnoir" / "_posts")
).expanduser()
BRAIN_POSTS_DIR = Path(
    os.environ.get("PIPULATE_BRAIN_DIR", Path.home() / ".local" / "share" / "pipulate" / "brain" / "_posts")
).expanduser()


def resolve_default_posts_dir() -> str:
    """Return primary _posts checkout if present, else hydrated 2nd Brain _posts."""
    if DEFAULT_POSTS_DIR.is_dir():
        return str(DEFAULT_POSTS_DIR)
    if BRAIN_POSTS_DIR.is_dir():
        return str(BRAIN_POSTS_DIR)
    return str(DEFAULT_POSTS_DIR)


DEFAULT_TARGETS = {
    "1": {
        "name": "MikeLev.in (2nd Brain)",
        "path": resolve_default_posts_dir(),
        "base_url": "https://mikelev.in",
        "permalink_prefix": "futureproof"
    }
}

def load_targets():
    """Loads targets from JSON or returns defaults."""
    if TARGETS_FILE.exists():
        try:
            with open(TARGETS_FILE, 'r') as f:
                targets = json.load(f)
            t1 = targets.get("1")
            if isinstance(t1, dict):
                p1 = Path(t1.get("path", "")).expanduser()
                if not p1.is_dir() and BRAIN_POSTS_DIR.is_dir() and "shadow-publishing" not in str(p1):
                    t1["path"] = str(BRAIN_POSTS_DIR)
            return targets
        except json.JSONDecodeError:
            print(f"⚠️ Warning: {TARGETS_FILE} is corrupt. Using defaults.")
    return {
        "1": {
            "name": "MikeLev.in (2nd Brain)",
            "path": resolve_default_posts_dir(),
            "base_url": "https://mikelev.in",
            "permalink_prefix": "futureproof",
        }
    }


def canonical_target(spec):
    """argparse `type=` for -t: one key or alias in, the canonical key out.

    THE NAME IS THE KEY (2026-09-27). Every publishing script reads -t
    through add_standard_arguments below, so this one callable is where
    `-t grim` becomes `-t 2` for all of them at once, before any script
    looks a target up, records a marker under it, or hands it to the next
    script in a pipeline. The resolver is lsa.parse_target_spec, the same
    one `posts` and `rgx` read, so a name means the same thing in every
    lane; a spec naming several blogs is refused here, because a publish
    is one blog at a time and the many-blog spelling belongs to the
    readers. argparse applies a type to a string default too, so the
    default "1" passes through this as well. Raises ArgumentTypeError so
    argparse prints the roster the resolver already spells (2=grim ...).
    """
    import lsa
    targets = load_targets()
    try:
        keys = lsa.parse_target_spec(str(spec), targets)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc))
    if len(keys) != 1:
        raise argparse.ArgumentTypeError(
            f"-t names one blog here (got {spec!r} -> {', '.join(keys)}); "
            "posts and rgx take the many-blog spelling")
    return keys[0]


def record_last_published(target_key, file_path, target_name=None):
    """Record the article articleizer.py just wrote, keyed by target.

    confluenceizer.py --latest reads this to sync ONLY the freshly published
    file instead of sweeping the whole directory. Keying by target means a
    public-side publish (target 1) never shadows a private-side one (target 4).
    """
    target_key = str(target_key)
    data = {}
    if LAST_PUBLISHED_FILE.exists():
        try:
            with open(LAST_PUBLISHED_FILE, 'r') as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            data = {}
    if not isinstance(data, dict):
        data = {}
    data[target_key] = {
        "path": str(Path(file_path).resolve()),
        "name": target_name,
        "recorded_at": datetime.now().isoformat(timespec="seconds"),
    }
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(LAST_PUBLISHED_FILE, 'w') as f:
        json.dump(data, f, indent=2)


def get_last_published(target_key):
    """Return the recorded path for a target, or None if absent/stale/invalid."""
    target_key = str(target_key)
    if not LAST_PUBLISHED_FILE.exists():
        return None
    try:
        with open(LAST_PUBLISHED_FILE, 'r') as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return None
    entry = data.get(target_key) if isinstance(data, dict) else None
    if not entry:
        return None
    path = entry.get("path") if isinstance(entry, dict) else entry
    if path and Path(path).is_file():
        return path
    return None


def load_keys_dict():
    """Loads the entire keys dictionary from keys.json."""
    if KEYS_FILE.exists():
        try:
            with open(KEYS_FILE, 'r') as f:
                return json.load(f)
        except json.JSONDecodeError:
            print(f"❌ Error: {KEYS_FILE} is corrupt.")
            sys.exit(1)
    return {}

def get_api_key(key_name=None):
    """Gets a specific named API key, falling back to 'default' or prompt."""
    key_name = key_name or "default"
    keys_dict = load_keys_dict()

    if key_name in keys_dict:
        return keys_dict[key_name]

    # Interactive fallback
    print(f"⚠️ API Key '{key_name}' not found in {KEYS_FILE}.")
    new_key = getpass.getpass(f"Enter the API key for '{key_name}' (any provider; --model names which): ").strip()

    if new_key:
        save = input(f"Save key '{key_name}' to config? (y/n): ").lower()
        if save == 'y':
            keys_dict[key_name] = new_key
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            with open(KEYS_FILE, 'w') as f:
                json.dump(keys_dict, f, indent=2)
            KEYS_FILE.chmod(0o600)
            print(f"✅ Key '{key_name}' saved.")
        return new_key
    else:
        print("❌ No key provided. Exiting.")
        sys.exit(1)

def add_target_argument(parser):
    """Legacy helper - redirects to add_standard_arguments for backwards compatibility."""
    add_standard_arguments(parser)


def get_target_path(cli_args=None):
    """
    Determines the active project path.
    Priority:
    1. CLI Argument (--target)
    2. Default (Target "1")
    3. Interactive Selection (Fallback)
    """
    targets = load_targets()
    
    # If args provided and key exists, use it
    if cli_args and getattr(cli_args, 'target', None):
        key = str(cli_args.target)
        if key in targets:
            # Polish: Tell the user if it was explicit or defaulted
            if '-t' in sys.argv or '--target' in sys.argv:
                print(f"🎯 Target set via CLI: {targets[key]['name']}")
            else:
                print(f"🎯 Default target auto-selected: {targets[key]['name']}")
            return Path(targets[key]['path']).expanduser()
        else:
            print(f"❌ Invalid target key: {key}")
            sys.exit(1)

    # Interactive Mode (Fallback if cli_args is completely missing)
    print("\nSelect Target Repo:")
    for k, v in targets.items():
        print(f"  [{k}] {v['name']} ({v['path']})")
    
    choice = input("Enter choice (default 1): ").strip() or "1"
    
    if choice in targets:
        path = Path(targets[choice]['path']).expanduser()
        print(f"✅ Active Target: {targets[choice]['name']}")
        return path
    else:
        print("❌ Invalid selection.")
        sys.exit(1)

def add_standard_arguments(parser):
    """Unified API for all scripts."""
    # CRITICAL FIX: Inject default="1" here
    parser.add_argument('-t', '--target', type=canonical_target, default="1",
                        help="Target key or alias from blogs.json: 1 or article, 2 or grim (default: '1')")
    parser.add_argument('-k', '--key', type=str, help="API key alias from keys.json (e.g., 'pipulate')")


# ----------------------------------------------------------------------------
# Frontmatter stamping -- the 1-to-1 ledger (Jekyll post <-> Google Doc & Static Article ID)
# ----------------------------------------------------------------------------
GDOC_URL_KEY = "gdoc_url"
ARTICLE_ID_KEY = "article_id"


def read_frontmatter_int(md_path, key):
    """Read an integer top-level YAML frontmatter key without loading the post body."""
    key_re = re.compile(rf"^{re.escape(key)}\s*:\s*['\"]?(-?\d+)['\"]?\s*(?:#.*)?$")
    try:
        with open(md_path, "r", encoding="utf-8", errors="replace") as f:
            if f.readline().strip() != "---":
                return None
            for line in f:
                if line.strip() == "---":
                    break
                probe_line = line.strip() if key == "sort_order" else line.rstrip("\r\n")
                m = key_re.match(probe_line)
                if m:
                    return int(m.group(1))
    except OSError:
        return None
    return None


def read_article_id(md_path):
    """Return the post's positive integer article_id from frontmatter, or None."""
    val = read_frontmatter_int(md_path, ARTICLE_ID_KEY)
    return val if (val is not None and val > 0) else None


def read_frontmatter_bool(md_path, key):
    """Read a boolean top-level YAML frontmatter key without loading the post body."""
    key_re = re.compile(rf"^{re.escape(key)}\s*:\s*['\"]?(true|false|yes|no|1|0)['\"]?\s*(?:#.*)?$", re.IGNORECASE)
    try:
        with open(md_path, "r", encoding="utf-8", errors="replace") as f:
            if f.readline().strip() != "---":
                return None
            for line in f:
                if line.strip() == "---":
                    break
                m = key_re.match(line.rstrip("\r\n"))
                if m:
                    return m.group(1).lower() in ("true", "yes", "1")
    except OSError:
        return None
    return None


def gdoc_share_url(file_id):
    """Canonical anyone-with-link share URL for a Google Doc file id."""
    return f"https://docs.google.com/document/d/{file_id}/edit?usp=sharing"


def gdoc_id_from_frontmatter(metadata):
    """Extract the Doc file id from a post's gdoc_url, or None if unstamped."""
    url = str((metadata or {}).get(GDOC_URL_KEY) or "").strip()
    match = re.search(r"/document/d/([A-Za-z0-9_-]+)", url)
    return match.group(1) if match else None


def stamp_frontmatter_value(md_path, key, value, preserve_mtime=True):
    """Surgically upsert one single-line `key: value` in a post's YAML block.

    Deliberately NOT a parse->mutate->dump round-trip: pushing 1,200+ posts
    through a YAML dumper would churn quoting, folding, and key order across
    the whole corpus. This touches exactly one line inside the leading
    `--- ... ---` block, leaves every other byte alone, and (by default)
    restores the file's mtime so a bookkeeping stamp never masquerades as a
    content edit to mtime-based freshness logic.

    Returns one of: "ADDED", "UPDATED", "UNCHANGED", "NO_FRONTMATTER".
    """
    path = Path(md_path)
    original = path.read_text(encoding="utf-8")
    lines = original.split("\n")
    if not lines or lines[0].strip() != "---":
        return "NO_FRONTMATTER"
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return "NO_FRONTMATTER"

    new_line = f"{key}: {value}"
    key_re = re.compile(rf"^{re.escape(key)}\s*:")
    for i in range(1, end):
        if key_re.match(lines[i]):
            if lines[i] == new_line:
                return "UNCHANGED"
            lines[i] = new_line
            _write_text_preserving_mtime(path, "\n".join(lines), preserve_mtime)
            return "UPDATED"

    lines.insert(end, new_line)
    _write_text_preserving_mtime(path, "\n".join(lines), preserve_mtime)
    return "ADDED"


def _write_text_preserving_mtime(path, text, preserve_mtime):
    st = path.stat() if preserve_mtime else None
    path.write_text(text, encoding="utf-8")
    if st is not None:
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


# ----------------------------------------------------------------------------
# Go-Go-Gadget Broadcast Kit (X.com Promo Tweet + YouTube Live Cut-and-Roll)
# ----------------------------------------------------------------------------
YT_TITLE_LIMIT = 100
CONTACT_EMAIL = "miklevin@gmail.com"


DISCORD_MSG_LIMIT = 1950
X_TWEET_LIMIT = 280
X_URL_WEIGHT = 23
_HASHTAG_RE = re.compile(r"(?<!\S)(#(?=[A-Za-z0-9_]*[A-Za-z])[A-Za-z0-9_]+)")


def x_tweet_length(text):
    """Compute X.com (twitter-text v3) weighted character count (URLs=23, wide/joiners=2)."""
    import unicodedata
    s = unicodedata.normalize("NFC", text or "")
    s = re.sub(r"https?://\S+", "x" * X_URL_WEIGHT, s)
    total = 0
    for ch in s:
        cp = ord(ch)
        if (
            (0 <= cp <= 0x10FF)
            or (0x2000 <= cp <= 0x200D)
            or (0x2010 <= cp <= 0x201F)
            or (0x2032 <= cp <= 0x2037)
        ):
            total += 1
        else:
            total += 2
    return total


def _enforce_x_tweet_limit(tweet, limit=X_TWEET_LIMIT):
    """Keep X promo copy <= 280 weighted chars while preserving article + live links."""
    if x_tweet_length(tweet) <= limit:
        return tweet
    lines = [ln.rstrip() for ln in (tweet or "").strip().splitlines()]
    prose_lines, link_lines, tag_tokens = [], [], []
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        if s.startswith(("📖", "🔴")) or re.search(r"https?://\S+", s):
            link_lines.append(s)
        elif all(_HASHTAG_RE.fullmatch(tok) for tok in s.split()):
            tag_tokens.extend(s.split())
        else:
            inline_tags = _HASHTAG_RE.findall(s)
            cleaned_s = re.sub(r"(?:^|\s)#(?=[A-Za-z0-9_]*[A-Za-z])[A-Za-z0-9_]+", "", s).strip()
            if cleaned_s:
                prose_lines.append(cleaned_s)
            for t in inline_tags:
                if t not in tag_tokens:
                    tag_tokens.append(t)

    def _assemble(p_text, t_list):
        blocks = []
        if p_text:
            blocks.append(p_text)
        if link_lines:
            blocks.append("\n".join(link_lines))
        if t_list:
            blocks.append(" ".join(t_list))
        return "\n".join(blocks).strip()

    prose = " ".join(prose_lines).strip()
    kept_tags = list(tag_tokens[:3])
    while len(kept_tags) > 1 and x_tweet_length(_assemble(prose, kept_tags)) > limit:
        kept_tags.pop()
    candidate = _assemble(prose, kept_tags)
    if x_tweet_length(candidate) <= limit:
        return candidate
    words = prose.split()
    while words and x_tweet_length(_assemble(" ".join(words).rstrip(".,;:!?-") + "...", kept_tags)) > limit:
        words.pop()
    trimmed_prose = (" ".join(words).rstrip(".,;:!?-") + "...") if words else ""
    candidate = _assemble(trimmed_prose, kept_tags)
    if x_tweet_length(candidate) > limit and kept_tags:
        candidate = _assemble(trimmed_prose, [])
    return candidate


BLUESKY_POST_LIMIT = 300


def bluesky_post_length(text):
    """Compute Bluesky NFC character ceiling (keeps pasted post <= 300 Unicode graphemes)."""
    import unicodedata
    return len(unicodedata.normalize("NFC", text or ""))


def _enforce_bluesky_limit(post, limit=BLUESKY_POST_LIMIT):
    """Keep Bluesky promo copy <= 300 chars/graphemes while preserving ?src=bluesky link."""
    if bluesky_post_length(post) <= limit:
        return post
    prose_lines, link_lines, tag_tokens = [], [], []
    for raw in (post or "").strip().splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith(("📖", "🔴")) or re.search(r"https?://\S+", s):
            link_lines.append(s)
        elif all(_HASHTAG_RE.fullmatch(tok) for tok in s.split()):
            tag_tokens.extend(s.split())
        else:
            prose_lines.append(s)
    def _asm(p_txt, l_lst, t_lst):
        return "\n".join(b for b in (p_txt, "\n".join(l_lst), " ".join(t_lst)) if b).strip()
    prose, kept_tags = " ".join(prose_lines).strip(), list(tag_tokens[:2])
    while kept_tags and bluesky_post_length(_asm(prose, link_lines, kept_tags)) > limit:
        kept_tags.pop()
    if bluesky_post_length(_asm(prose, link_lines, kept_tags)) <= limit:
        return _asm(prose, link_lines, kept_tags)
    words = prose.split()
    while words and bluesky_post_length(_asm(" ".join(words).rstrip(".,;:!?-") + "...", link_lines, kept_tags)) > limit:
        words.pop()
    trimmed = (" ".join(words).rstrip(".,;:!?-") + "...") if words else ""
    cand = _asm(trimmed, link_lines, kept_tags)
    return _asm(trimmed, link_lines[:1], []) if (bluesky_post_length(cand) > limit and len(link_lines) > 1) else cand


def _yt_sanitize(text):
    """YouTube rejects '<' and '>' in both titles and descriptions."""
    return (text or "").replace("<", "[").replace(">", "]")


def format_youtube_title(title):
    """Build a <=100-char YouTube Live title from the article title."""
    clean = " ".join(_yt_sanitize(title).split())
    if not clean:
        return "LIVE: A.I. Fishtank Pinball & Story-Time"
    prefixed = f"LIVE: {clean}"
    if len(prefixed) <= YT_TITLE_LIMIT:
        return prefixed
    if len(clean) <= YT_TITLE_LIMIT:
        return clean
    cut = clean[: YT_TITLE_LIMIT - 3]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + "..."


_DATED_POST_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-.+\.md$")


def _post_sort_key(md_path):
    """Sort dated posts by (YYYY-MM-DD, frontmatter sort_order, mtime)."""
    date_part = md_path.name[:10]
    sort_order = 0
    try:
        head = md_path.read_text(encoding="utf-8", errors="ignore")[:4096]
        if head.startswith("---"):
            parts = head.split("---", 2)
            fm_block = parts[1] if len(parts) >= 3 else head
            m = re.search(r"^\s*sort_order:\s*['\"]?(-?\d+)['\"]?", fm_block, re.MULTILINE)
            if m:
                sort_order = int(m.group(1))
    except Exception:
        pass
    return (date_part, sort_order, md_path.name)


def _latest_post_for_target(target_key="1", slug_match=None):
    """Resolve the newest dated markdown post for target_key (or matching slug_match)."""
    targets = load_targets()
    tcfg = targets.get(str(target_key), targets.get("1", DEFAULT_TARGETS["1"]))
    posts_dir = Path(tcfg["path"]).expanduser()
    dated = [
        p for p in (posts_dir.glob("*.md") if posts_dir.is_dir() else [])
        if _DATED_POST_RE.match(p.name)
    ]
    if slug_match:
        raw_s = str(slug_match).strip()
        m_id = re.fullmatch(r"#?([1-9]\d*)", raw_s)
        if m_id:
            wanted_id = int(m_id.group(1))
            for p in dated:
                if read_article_id(p) == wanted_id:
                    return p, tcfg
            if raw_s.startswith("#"):
                return None, tcfg
        needle = raw_s.lower()
        dated = [p for p in dated if needle in p.name.lower()]
        if not dated:
            return None, tcfg
        dated.sort(key=_post_sort_key)
        return dated[-1], tcfg
    if not dated:
        return None, tcfg
    max_date = max(p.name[:10] for p in dated)
    recorded = get_last_published(target_key)
    if recorded and Path(recorded).is_file():
        rec_path = Path(recorded)
        if _DATED_POST_RE.match(rec_path.name):
            eff_rec_date = rec_path.name[:10]
            try:
                head = rec_path.read_text(encoding="utf-8")[:2048]
                m_feat = re.search(r"^storytime_featured:\s*['\"]?(\d{4}-\d{2}-\d{2})", head, re.MULTILINE)
                if m_feat and m_feat.group(1) > eff_rec_date:
                    eff_rec_date = m_feat.group(1)
            except Exception:
                pass
            if eff_rec_date >= max_date:
                return rec_path, tcfg
    same_day = [p for p in dated if p.name[:10] == max_date]
    same_day.sort(key=_post_sort_key)
    return same_day[-1], tcfg


def get_broadcast_kit(target_key="1", slug_match=None):
    """Extract {path, title, canonical_url, tweet, yt_title, yt_description} from the latest post."""
    import yaml
    post_path, tcfg = _latest_post_for_target(target_key, slug_match=slug_match)
    if not post_path or not post_path.is_file():
        return None
    raw = post_path.read_text(encoding="utf-8")
    fm = {}
    body = raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            try:
                fm = yaml.safe_load(parts[1]) or {}
            except Exception:
                fm = {}
            body = parts[2]
    title = str(fm.get("title") or post_path.stem)
    base_url = (tcfg.get("base_url") or "https://mikelev.in").rstrip("/")
    permalink = str(fm.get("permalink") or "")
    canonical_url = str(fm.get("canonical_url") or (f"{base_url}{permalink}" if permalink else base_url))
    gdoc_url = str(fm.get("gdoc_url") or "").strip()
    meta_desc = str(fm.get("meta_description") or fm.get("excerpt") or "").strip()
    imprint = str(fm.get("description") or "").strip()
    editorial_match = re.search(
        r"###\s*Ai Editorial Take\s*\n(.*?)(?=\n#{2,3}\s|\Z)",
        body,
        re.DOTALL | re.IGNORECASE,
    )
    ai_take = editorial_match.group(1).strip() if editorial_match else ""
    tweet_match = re.search(
        r"###\s*🐦\s*X\.com Promo Tweet\s*\n```[a-zA-Z0-9]*\n(.*?)\n```",
        body,
        re.DOTALL,
    )
    def _strip_inline_markdown(text):
        s = re.sub(r"^#{1,6}\s+", "", text or "", flags=re.MULTILINE)
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        s = re.sub(r"__([^_]+)__", r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", s)
        return s.strip()

    def _defang_prose_domains(text):
        cleaned = re.sub(r"https?://", "", text or "")
        cleaned = re.sub(r"\b[Xx]\.com\b", "X (Twitter)", cleaned)
        return re.sub(
            r"(?<!/)\b([A-Za-z0-9_-]+)\.(com|org|net|io|ai|eu|dev|sh|py|md|nix|in)\b",
            "\\1.\u2060\\2",
            cleaned,
        )
    art_id = read_article_id(post_path)
    playable_ids = _get_playable_story_ids(target_key) if art_id else []
    live_door_base = f"{base_url}/live"
    live_x_cue = f"chat {art_id}, MENU, or 911" if (art_id and art_id in playable_ids) else "chat MENU or 911"
    raw_tweet = tweet_match.group(1).strip() if tweet_match else (meta_desc or imprint or title)
    raw_tweet_tags = " ".join(dict.fromkeys(_HASHTAG_RE.findall(raw_tweet)))
    hook_lines = []
    for raw_ln in raw_tweet.splitlines():
        s_ln = raw_ln.strip()
        if not s_ln or s_ln.startswith(("📖", "🔴", "Article:", "Live 24/7:")):
            continue
        no_tags = re.sub(r"(?:^|\s)#(?=[A-Za-z0-9_]*[A-Za-z])[A-Za-z0-9_]+", "", s_ln)
        no_urls = re.sub(r"https?://\S+", "", no_tags).strip()
        cleaned_ln = re.sub(
            r"\s*(?:📖\s*)?(?:Full\s+)?(?:Article|Post|Read\s+more)\s*:?\s*$",
            "",
            no_urls,
            flags=re.IGNORECASE,
        ).strip()
        if cleaned_ln:
            hook_lines.append(cleaned_ln)
    tweet_hook = _defang_prose_domains(_strip_inline_markdown(" ".join(hook_lines).strip() or title))
    yt_live_text = "YouTube\x2e\u2060com/MikeLevin/live"
    tweet_parts = [
        tweet_hook,
        f"📖 Read: {canonical_url}?src=x",
        f"🔴 24/7 ({live_x_cue}): {yt_live_text}",
    ]
    if raw_tweet_tags:
        tweet_parts.append(raw_tweet_tags)
    tweet = "\n".join(tweet_parts)
    slug = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", post_path.stem)
    hero_match = re.search(
        r"###\s*🎨\s*Hero Banner Image Prompt\s*\n```[a-zA-Z0-9]*\n(.*?)\n```",
        body,
        re.DOTALL,
    )
    if hero_match:
        hero_prompt = hero_match.group(1).strip()
    else:
        hero_prompt = (
            f"Wide 16:9 Open Graph hero image full-bleed widescreen cinematic illustration for '{title}', "
            "vertically centered focal metaphor, dark obsidian-slate (#111111) environment "
            "extending continuously to all four edges, high-contrast cyan and warm brass lighting, "
            "graphic-novel ink-and-wash precision. Full-bleed edge-to-edge composition filling "
            "100% of the canvas with no borders, no frames, no matting, no margins, and no text overlays."
        )
    yaml_match = re.search(
        r"###\s*🖼️\s*YAML Frontmatter Image Override\s*\n```[a-zA-Z0-9]*\n(.*?)\n```",
        body,
        re.DOTALL,
    )
    if yaml_match:
        hero_yaml = yaml_match.group(1).strip()
    else:
        safe_alt = title.replace('"', '\\"')
        hero_yaml = f'image:\n  path: /assets/images/{slug}.jpeg\n  alt: "{safe_alt}"'
    repo_root = post_path.parent.parent
    fm_img = fm.get("image")
    fm_img_rel = ""
    if isinstance(fm_img, dict):
        fm_img_rel = str(fm_img.get("path") or "").strip()
    elif isinstance(fm_img, str):
        fm_img_rel = fm_img.strip()
    if fm_img_rel:
        hero_img_dest = str(repo_root / fm_img_rel.lstrip("/"))
    else:
        hero_img_dest = str(repo_root / "assets" / "images" / f"{slug}.jpeg")
    tags = " ".join(dict.fromkeys(_HASHTAG_RE.findall(tweet)))
    tweet = _enforce_x_tweet_limit(tweet)
    tweet_x_len = x_tweet_length(tweet)
    bsky_parts = [tweet_hook, f"📖 Read: {canonical_url}?src=bluesky", f"🔴 24/7 ({live_x_cue}): {yt_live_text}"]
    if raw_tweet_tags:
        bsky_parts.append(raw_tweet_tags)
    bluesky_post = _enforce_bluesky_limit("\n".join(bsky_parts))
    bluesky_len = bluesky_post_length(bluesky_post)
    clean_title = _strip_inline_markdown(title)
    yt_meta = _strip_inline_markdown(meta_desc)
    yt_take = _strip_inline_markdown(ai_take)
    yt_imprint = _strip_inline_markdown(imprint)
    yt_title = format_youtube_title(clean_title)
    tip_ref_id = str(art_id) if art_id else slug
    tip_label_s = f"#{art_id}" if art_id else slug
    desc_parts = [
        f"📖 Read the full article: {canonical_url}?src=youtube",
        f"🪙 Tip Dispatch {tip_label_s} ($5 Coin): {base_url}/tip/{tip_ref_id} | 🔬 Private 1-Page 911 LLM Optics Audit ($250): {base_url}/tip/optics?ref={tip_ref_id}",
        "📦 Drop the 2nd Brain into your AI (zero-install archive): https://mikelev.in/brain.zip",
        f"🔭 Enterprise AI-Readiness & Edge Telemetry (RFC 9110 / ADNS / O2O): {base_url}/?src=youtube#consulting | Inspect workshop: curl -fsSL https://sunpug.io | less (Email: {CONTACT_EMAIL})",
        f"🧪 Test RFC 9110 in your terminal: curl -sI -H \"Accept: text/markdown\" {canonical_url}?src=rfc9110",
        "",
        f"🐠🕹️ Now playing on A.I. Fishtank Pinball & Story-Time: \"{clean_title}\" — Bounce Claude, ChatGPT, Perplexity (or cloaked Grok!) off live web-log bumpers, or type TAG ABC, RESTART, MENU, JOURNAL, MAX, any Story #, 418, or 911 in live chat!",
    ]
    if yt_meta:
        desc_parts.extend(["", yt_meta])
    if yt_take:
        desc_parts.extend(["", "🤖 AI Editorial Take:", yt_take])
    elif yt_imprint and yt_imprint != yt_meta:
        desc_parts.extend(["", yt_imprint])
    desc_parts.extend([
        "",
        "---",
        "🐠🕹️ About A.I. Fishtank Pinball & Story-Time (24/7 Interactive NixOS Broadcast):",
        "You are watching live Nginx origin wire traffic and AI crawler behavior while 3-voice Story-Time plays.",
        "• Pull Back the Plunger (AI Bumpers): Prompt Claude, ChatGPT, or Perplexity with any mikelev.in URL to ring live RFC 9110 Markdown bumpers on screen, or fire Grok to spot a cloaked stealth fetch in the raw log tail.",
        "• Take Control from Chat: Type TAG ABC (3-letter arcade initials), RESTART to rewind, MENU for playable episodes, JOURNAL for the live 1-file-4-life Vim demo, MAX for Max Headroom, any Story # to switch stories, 418 for the Teapot trap, or 911 for a live 16-lens Optics check.",
        "• Defeat the Final Boss (Own the Pinball Machine): Snap two Raspberry Pis inline between your fiber ONT and home WiFi router via https://sunpug.io to run your own private DMZ + NixOS AI Observatory.",
        "• Agents sending 'Accept: text/markdown' (RFC 9110) receive clean raw Markdown; agents executing JavaScript trigger the DOM trapdoor sensor.",
        "• Zero-Agent Airlock: Reproducible NixOS + Piper TTS player piano (chat reaches a human, never an LLM shell).",
        f"• Ephemeral Broadcast: Continuous streams over 12h are not archived by YouTube. Permanent text & code: {base_url}/latest",
        f"• AI Context Manifest: {base_url}/llms.txt",
        f"• Founding 1,000 Community: {base_url}/discord",
        "• Doors: https://sunpug.io | https://qamy.ai | https://npvg.org | https://levinix.org | https://guerillatech.com | https://rfc9110.org | https://rfc9111.io | https://pipulate.com",
    ])
    if tags:
        desc_parts.extend(["", tags])
    yt_description = _yt_sanitize("\n".join(desc_parts).strip())
    li_imprint = _defang_prose_domains(_strip_inline_markdown(imprint))
    li_meta = _defang_prose_domains(_strip_inline_markdown(meta_desc))
    li_lead = li_meta or li_imprint
    li_parts = [f"🚀 {clean_title}"]
    if li_lead:
        li_parts.append(li_lead)
    li_parts.append(f"📖 Read full article & receipts: {canonical_url}?src=linkedin")
    if li_imprint and li_meta and li_imprint != li_meta:
        li_parts.extend(["", li_imprint])
    li_chat_cue = f"type {art_id}, MENU, JOURNAL, RESTART, or 911 in chat" if (art_id and art_id in playable_ids) else "type MENU, JOURNAL, RESTART, or 911 in chat"
    li_parts.extend([
        "",
        f"🔴 Play/Listen 24/7 on A.I. Fishtank Pinball & Storytime ({li_chat_cue}): {live_door_base}?src=linkedin",
        "🚲 Inspect the self-replicating Nix Flake workbench: curl -fsSL https://sunpug.io | less",
        f"🟣 Join the Founding 1,000 on Discord: {DEFAULT_DISCORD_INVITE_URL}",
        f"🔭 Enterprise AI-Readiness & Edge Telemetry (RFC 9110 / ADNS / O2O): {base_url}/?src=linkedin#consulting",
    ])
    if tags:
        li_parts.extend(["", tags])
    linkedin_post = "\n".join(li_parts).strip()
    fb_title = clean_title
    fb_imprint = li_imprint
    fb_meta = li_meta
    fb_lead = fb_meta or fb_imprint
    discord_fb = f"discord\x2e\u2060gg/{DISCORD_INVITE_CODE}"
    fb_parts = [f"{fb_title}"]
    if fb_lead:
        fb_parts.append(fb_lead)
    fb_parts.append(f"📖 Full article & code receipts: {canonical_url}?src=fb")
    if fb_imprint and fb_meta and fb_imprint != fb_meta:
        fb_parts.extend(["", fb_imprint])
    fb_parts.extend([
        "",
        f"🔴 Watch/Listen 24/7 on Honeybot Storytime: {live_door_base}?src=fb",
        "🚲 Inspect the 60-second Nix Flake workbench: curl -fsSL https://sunpug.io | less",
        f"🟣 Join the Founding 1,000 on Discord: {discord_fb}",
    ])
    if tags:
        fb_parts.extend(["", tags])
    fb_post = "\n".join(fb_parts).strip()
    jb_cue = f"`{art_id}`, `RESTART`, `MENU`, `JOURNAL`, or `911`" if (art_id and art_id in playable_ids) else "`RESTART`, `MENU`, `JOURNAL`, any `Story #`, or `911`"
    disc_head = f"## 📖 {clean_title}" + (f" (`#{art_id}`)" if art_id else "")
    disc_lead = yt_meta or yt_imprint
    disc_tail_lines = [
        f"🔗 **Read full article & receipts:** {canonical_url}?src=discord",
        f"🔴 **24/7 Live Fishtank (type {jb_cue} in chat):** <{live_door_base}?src=discord>",
        "📦 **2nd Brain AI Archive:** <https://mikelev.in/brain.zip>",
        "🚲 **60s Nix Flake Workbench (`curl -fsSL https://sunpug.io | less`):** <https://sunpug.io>",
        f"🧪 **Test RFC 9110 Markdown:** `curl -sI -H \"Accept: text/markdown\" {canonical_url}?src=rfc9110`",
    ]
    if tags:
        disc_tail_lines.append(tags)
    disc_tail = "\n".join(disc_tail_lines)
    disc_quote_raw = f"**Notes from the Wire:** {yt_take}" if yt_take else (yt_imprint if (yt_imprint and yt_imprint != disc_lead) else "")
    def _assemble_discord(q_txt):
        chunks = [disc_head]
        if disc_lead:
            chunks.append(disc_lead)
        if q_txt:
            chunks.append("> " + q_txt.replace("\n", "\n> "))
        chunks.append(disc_tail)
        return "\n\n".join(chunks).strip()
    discord_post = _assemble_discord(disc_quote_raw)
    if len(discord_post) > DISCORD_MSG_LIMIT and disc_quote_raw:
        budget_q = max(120, DISCORD_MSG_LIMIT - len(_assemble_discord("")) - 16)
        trimmed_q = disc_quote_raw[:budget_q].rsplit(" ", 1)[0].rstrip(".,;:!?-") + "..."
        discord_post = _assemble_discord(trimmed_q)
    if len(discord_post) > DISCORD_MSG_LIMIT:
        discord_post = discord_post[: DISCORD_MSG_LIMIT - 3].rsplit(" ", 1)[0] + "..."
    preview_port = tcfg.get("preview_port", 4001)
    preview_url = f"http://localhost:{preview_port}{permalink}"
    return {
        "path": str(post_path),
        "article_id": art_id,
        "slug": slug,
        "title": title,
        "base_url": base_url,
        "canonical_url": canonical_url,
        "gdoc_url": gdoc_url,
        "preview_url": preview_url,
        "tweet": tweet,
        "tweet_x_len": tweet_x_len,
        "bluesky": bluesky_post,
        "bluesky_len": bluesky_len,
        "linkedin": linkedin_post,
        "fb": fb_post,
        "discord": discord_post,
        "has_fm_image": bool(fm_img_rel),
        "has_hero_file": Path(hero_img_dest).is_file(),
        "hero_prompt": hero_prompt,
        "hero_yaml": hero_yaml,
        "hero_img_dest": hero_img_dest,
        "yt_title": yt_title,
        "yt_description": yt_description,
    }


def _copy_to_clipboard(text):
    """Copy text to OS clipboard when interactive; detach xclip so pipes never hang."""
    if not sys.stdout.isatty():
        return False
    import subprocess
    cmd = ["pbcopy"] if sys.platform == "darwin" else ["xclip", "-selection", "clipboard"]
    try:
        subprocess.run(
            cmd,
            input=text.encode("utf-8"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        return True
    except Exception:
        return False


def ensure_indexnow_key_file(target_key="1"):
    """Ensure a 32-hex IndexNow key is in ~/.config/pipulate/.env and materialized in the target site root."""
    import secrets
    targets = load_targets()
    tcfg = targets.get(str(target_key), targets.get("1", DEFAULT_TARGETS["1"]))
    base_url = str(tcfg.get("base_url") or "").strip().rstrip("/")
    if not base_url.startswith("https://"):
        return "", None
    key = _get_vault_var("PIPULATE_INDEXNOW_KEY").strip()
    if not re.match(r"^[a-fA-F0-9]{16,64}$", key):
        key = secrets.token_hex(16)
        _save_vault_var("PIPULATE_INDEXNOW_KEY", key)
    posts_dir = Path(tcfg["path"]).expanduser()
    repo_root = posts_dir.parent
    key_file = repo_root / f"{key}.txt"
    if repo_root.is_dir():
        existing = key_file.read_text(encoding="utf-8").strip() if key_file.is_file() else ""
        if existing != key:
            key_file.write_text(key + "\n", encoding="utf-8")
            print(f"🔑 Materialized IndexNow verification file: {repo_root}/{key[:8]}....txt")
        if (repo_root / ".git").exists():
            import subprocess
            subprocess.run(
                ["git", "-C", str(repo_root), "add", "--", key_file.name],
                capture_output=True,
                text=True,
                check=False,
            )
    return key, key_file


def drop_pebble_pings(target_key="1", slug_match=None, dry_run=False):
    """Fire non-blocking Wayback Machine + IndexNow pebble-drop pings for the latest post."""
    import threading
    import urllib.error
    import urllib.parse
    import urllib.request
    kit = get_broadcast_kit(target_key, slug_match=slug_match)
    if not kit:
        print("⚠️ No published post found for pebble-drop pings.")
        return 1
    canonical_url = kit["canonical_url"]
    base_url = kit.get("base_url") or "https://mikelev.in"
    parsed_host = urllib.parse.urlparse(canonical_url).netloc or "mikelev.in"
    key, key_file = ensure_indexnow_key_file(target_key)
    key_loc = f"{base_url}/{key}.txt" if key else ""
    url_list = [
        canonical_url,
        f"{canonical_url.rstrip('/')}/index.md",
        f"{base_url}/llms.txt",
        f"{base_url}/sitemap.xml",
    ]
    wb_save_url = f"https://web.archive.org/save/{canonical_url}"
    feed_url = f"{base_url}/feed.xml"
    websub_hub = "https://pubsubhubbub.appspot.com/"
    if dry_run:
        masked_key = f"{key[:8]}..." if key else "NONE"
        masked_file = f"{key_file.parent}/{key[:8]}....txt" if key_file and key else str(key_file)
        print(f"🪨 [DRY RUN] Pebble-Drop Wire Pings ({Path(kit['path']).name}):")
        print(f"   • Wayback Save : GET {wb_save_url}")
        print(f"   • IndexNow POST: https://api.indexnow.org/indexnow (host={parsed_host}, key={masked_key}, urls={len(url_list)})")
        print(f"   • WebSub Hub   : POST {websub_hub} (hub.mode=publish, hub.url={feed_url})")
        print(f"   • Key File     : {masked_file} (exists={bool(key_file and key_file.is_file())})")
        return 0
    results = {}

    def _ping_wayback():
        req = urllib.request.Request(
            wb_save_url,
            headers={"User-Agent": f"pipulate-pebble/1.0 (+{base_url})"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=6) as resp:
                status = getattr(resp, "status", 200)
                results["wayback"] = f"✅ HTTP {status} (snapshot recorded -> https://web.archive.org/web/*/{canonical_url})"
        except urllib.error.HTTPError as exc:
            if exc.code in (200, 201, 202, 301, 302):
                results["wayback"] = f"✅ HTTP {exc.code} (snapshot recorded -> https://web.archive.org/web/*/{canonical_url})"
            else:
                results["wayback"] = f"ℹ️  HTTP {exc.code} ({exc.reason})"
        except Exception:
            results["wayback"] = f"⏳ Dispatched (archiving in background -> https://web.archive.org/web/*/{canonical_url})"

    def _ping_indexnow():
        if not key:
            results["indexnow"] = "⏭️  Skipped (non-HTTPS target)"
            return
        payload = {
            "host": parsed_host,
            "key": key,
            "keyLocation": key_loc,
            "urlList": url_list,
        }
        req = urllib.request.Request(
            "https://api.indexnow.org/indexnow",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "User-Agent": f"pipulate-pebble/1.0 (+{base_url})",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=6) as resp:
                status = getattr(resp, "status", 200)
                results["indexnow"] = f"✅ HTTP {status} ({len(url_list)} URLs -> Bing / IndexNow)"
        except urllib.error.HTTPError as exc:
            if exc.code in (200, 202):
                results["indexnow"] = f"✅ HTTP {exc.code} ({len(url_list)} URLs -> Bing / IndexNow)"
            else:
                results["indexnow"] = f"ℹ️  HTTP {exc.code} ({exc.reason})"
        except Exception as exc:
            results["indexnow"] = f"⚠️ {exc}"

    def _ping_websub():
        if not base_url.startswith("https://"):
            results["websub"] = "⏭️  Skipped (non-HTTPS target)"
            return
        form_body = urllib.parse.urlencode({
            "hub.mode": "publish",
            "hub.url": feed_url,
        }).encode("utf-8")
        req = urllib.request.Request(
            websub_hub,
            data=form_body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": f"pipulate-pebble/1.0 (+{base_url})",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=6) as resp:
                status = getattr(resp, "status", 204)
                results["websub"] = f"✅ HTTP {status} (published {feed_url} -> WebSub / PubSubHubbub)"
        except urllib.error.HTTPError as exc:
            if exc.code in (200, 202, 204):
                results["websub"] = f"✅ HTTP {exc.code} (published {feed_url} -> WebSub / PubSubHubbub)"
            else:
                results["websub"] = f"ℹ️  HTTP {exc.code} ({exc.reason})"
        except Exception as exc:
            results["websub"] = f"⚠️ {exc}"

    t_wb = threading.Thread(target=_ping_wayback, daemon=True)
    t_in = threading.Thread(target=_ping_indexnow, daemon=True)
    t_ws = threading.Thread(target=_ping_websub, daemon=True)
    t_wb.start()
    t_in.start()
    t_ws.start()
    t_in.join(timeout=6.5)
    t_ws.join(timeout=6.5)
    t_wb.join(timeout=6.5)
    print(f"🪨 Pebble-Drop Wire Pings ({canonical_url}):")
    print(f"   • IndexNow (Bing/Yandex/Yep): {results.get('indexnow', '⏳ Dispatched')}")
    print(f"   • WebSub (PubSubHubbub Hub) : {results.get('websub', '⏳ Dispatched')}")
    print(f"   • Wayback Machine (Archive) : {results.get('wayback', f'⏳ Dispatched -> https://web.archive.org/web/*/{canonical_url}')}")
    print(f"   • GSC URL Inspection        : https://search.google.com/search-console/inspect?resource_id=sc-domain:{parsed_host}")
    print("   • Verify Reciprocal Receipts: ytpebble verify")
    return 0


def verify_pebble_receipts(target_key="1", slug_match=None):
    """Verify reciprocal wire receipts on Honeybot and Archive.org for the latest post."""
    import subprocess
    import urllib.parse
    import urllib.request
    kit = get_broadcast_kit(target_key, slug_match=slug_match)
    if not kit:
        print("⚠️ No published post found to verify.")
        return 1
    canonical_url = kit["canonical_url"]
    base_url = kit.get("base_url") or "https://mikelev.in"
    slug = kit["slug"]
    key, key_file = ensure_indexnow_key_file(target_key)
    print(f"🔎 Verifying Reciprocal Pebble-Drop Receipts for: {canonical_url}")

    # 1. Verify IndexNow Key File on Live Origin
    if key:
        key_url = f"{base_url}/{key}.txt"
        masked_url = f"{base_url}/{key[:8]}....txt"
        try:
            req = urllib.request.Request(key_url, headers={"User-Agent": "pipulate-verify/1.0"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                body = resp.read().decode("utf-8", errors="replace").strip()
                if resp.status == 200 and body == key:
                    print(f"   1. IndexNow Key File : ✅ LIVE on origin ({masked_url} -> HTTP 200, key match)")
                else:
                    print(f"   1. IndexNow Key File : ⚠️ HTTP {resp.status} at {masked_url} (body match={body == key})")
        except Exception as exc:
            print(f"   1. IndexNow Key File : ⚠️ Not yet reachable at {masked_url} ({exc}) — run `publish` to deploy")
    else:
        print("   1. IndexNow Key File : ⏭️  No key configured")

    # 2. Verify Wayback Machine Snapshot via CDX API (avoids /save/ 429 rate limits)
    cdx_url = (
        "https://web.archive.org/cdx/search/cdx?"
        + urllib.parse.urlencode({"url": canonical_url, "output": "json", "limit": "5"})
    )
    try:
        req = urllib.request.Request(cdx_url, headers={"User-Agent": f"pipulate-verify/1.0 (+{base_url})"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            rows = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(rows, list) and len(rows) > 1:
            last = rows[-1]
            ts = str(last[1]) if len(last) > 1 else ""
            status = str(last[4]) if len(last) > 4 else "200"
            snap_url = f"https://web.archive.org/web/{ts}/{canonical_url}"
            print(f"   2. Wayback CDX Ledger: ✅ ARCHIVED ({len(rows) - 1} snapshot(s), newest={ts}, status={status})")
            print(f"      ↳ Snapshot URL    : {snap_url}")
        else:
            print(f"   2. Wayback CDX Ledger: ⏳ Pending indexing (queue active -> https://web.archive.org/web/*/{canonical_url})")
    except Exception as exc:
        print(f"   2. Wayback CDX Ledger: ℹ️  CDX query deferred ({exc})")

    # 3. Verify Reciprocal Wire Hits in Honeybot /var/log/nginx/access.log
    remote_py = f"""
import re, pathlib
slug = {slug!r}
key_prefix = {(key[:16] if key else '')!r}
log_p = pathlib.Path("/var/log/nginx/access.log")
total = 0
md_served = 0
dyes = {{"a+href": 0, "link+rel": 0, "llms.txt": 0, "youtube": 0, "linkedin": 0, "fb": 0, "x": 0, "rfc9110": 0}}
bots = set()
key_hits = 0
feed_hits = 0
yt_refs = 0
if log_p.is_file():
    sz = log_p.stat().st_size
    with open(log_p, "r", encoding="utf-8", errors="replace") as f:
        if sz > 25_000_000:
            f.seek(sz - 25_000_000)
            f.readline()
        for line in f:
            if key_prefix and key_prefix in line:
                key_hits += 1
            if "/feed.xml" in line:
                feed_hits += 1
                if "feedfetcher-google" in line.lower():
                    bots.add("FeedFetcher-Google")
            if slug not in line:
                continue
            total += 1
            if "MarkdownServed:1" in line:
                md_served += 1
            for d in dyes:
                if f"src={{d}}" in line:
                    dyes[d] += 1
            if "youtube.com" in line:
                yt_refs += 1
            for tok in ("Applebot", "bingbot", "IndexNow", "archive.org", "wayback", "CorpusBot", "AHC", "OAI-SearchBot", "GPTBot", "Claude", "ExaSearchBot", "ExaUser", "DuckAssistBot", "Googlebot", "FeedFetcher-Google"):
                if tok.lower() in line.lower():
                    bots.add(tok)
print(f"TOTAL={{total}}|MD={{md_served}}|KEY_HITS={{key_hits}}|FEED_HITS={{feed_hits}}|YT_REFS={{yt_refs}}|A_HREF={{dyes['a+href']}}|LINK_REL={{dyes['link+rel']}}|LLMS={{dyes['llms.txt']}}|S_YT={{dyes['youtube']}}|S_LI={{dyes['linkedin']}}|S_FB={{dyes['fb']}}|S_X={{dyes['x']}}|S_RFC={{dyes['rfc9110']}}|BOTS={{','.join(sorted(bots)) or 'none'}}")
"""
    try:
        res = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", HONEYBOT_SSH_HOST, "python3", "-"],
            input=remote_py,
            capture_output=True,
            text=True,
            timeout=15,
        )
        out = (res.stdout or "").strip()
        if res.returncode == 0 and "TOTAL=" in out:
            kv = dict(item.split("=", 1) for item in out.split("|") if "=" in item)
            print(
                f"   3. Honeybot Wire Log : ✅ {kv.get('TOTAL', 0)} total hits on slug | "
                f"RFC 9110 MarkdownServed={kv.get('MD', 0)} | YouTube referrals={kv.get('YT_REFS', 0)} | "
                f"IndexNow key fetches={kv.get('KEY_HITS', 0)} | WebSub /feed.xml fetches={kv.get('FEED_HITS', 0)}"
            )
            print(
                f"      ↳ Tracer-Dye Doors: ?src=a+href ({kv.get('A_HREF', 0)}) · "
                f"?src=link+rel ({kv.get('LINK_REL', 0)}) · ?src=llms.txt ({kv.get('LLMS', 0)})"
            )
            print(
                f"      ↳ Social & Canary : ?src=youtube ({kv.get('S_YT', 0)}) · "
                f"?src=linkedin ({kv.get('S_LI', 0)}) · ?src=fb ({kv.get('S_FB', 0)}) · "
                f"?src=x ({kv.get('S_X', 0)}) · ?src=rfc9110 ({kv.get('S_RFC', 0)})"
            )
            print(f"      ↳ Crawlers Seen   : {kv.get('BOTS', 'none')}")
        else:
            print("   3. Honeybot Wire Log : ⚠️ Could not read remote access.log")
    except Exception as exc:
        print(f"   3. Honeybot Wire Log : ⚠️ SSH check failed ({exc})")
    return 0


YT_STUDIO_THUMB_PATH = Path.home() / "Downloads" / "yt_thumb_latest.jpg"


def _ensure_yt_studio_thumbnail(hero_img_path):
    """If hero_img_path exists on disk, generate a 1280x720 (16:9) YouTube Studio thumbnail at ~/Downloads/yt_thumb_latest.jpg."""
    src = Path(hero_img_path) if hero_img_path else None
    if not src or not src.is_file():
        return None
    try:
        from PIL import Image
        YT_STUDIO_THUMB_PATH.parent.mkdir(parents=True, exist_ok=True)
        im = Image.open(src).convert("RGBA")
        bg = Image.new("RGB", im.size, (17, 17, 17))
        bg.paste(im, mask=im.split()[3])
        target_w, target_h = 1280, 720
        src_w, src_h = bg.size
        scale = max(target_w / max(1, src_w), target_h / max(1, src_h))
        new_w = max(target_w, int(round(src_w * scale)))
        new_h = max(target_h, int(round(src_h * scale)))
        resized = bg.resize((new_w, new_h), Image.Resampling.LANCZOS)
        left = (new_w - target_w) // 2
        top = (new_h - target_h) // 2
        canvas = resized.crop((left, top, left + target_w, top + target_h))
        canvas.save(YT_STUDIO_THUMB_PATH, "JPEG", quality=88, optimize=True, progressive=True)
        return str(YT_STUDIO_THUMB_PATH)
    except Exception:
        return None


def ensure_latest_yt_studio_thumbnail(target_key="1", slug_match=None):
    """Resolve the latest post for target_key and build ~/Downloads/yt_thumb_latest.jpg if its hero image exists."""
    if str(target_key) != "1":
        return None
    kit = get_broadcast_kit(target_key, slug_match=slug_match)
    if not kit:
        return None
    return _ensure_yt_studio_thumbnail(kit.get("hero_img_dest"))


def print_broadcast_kit(target_key="1", mode="card", slug_match=None):
    """Print or copy the broadcast kit (mode: help | card | hero | yaml | tweet | linkedin | title | desc)."""
    bar = "=" * 72
    thin = "-" * 72
    kit = get_broadcast_kit(target_key, slug_match=slug_match)
    if mode == "help":
        print(f"\n{bar}")
        print("🚲 GO-GO-GADGET BROADCAST BICYCLE (Step-by-Step Muscle Memory)")
        print(thin)
        print("PHASE 1: ARTICLEIZE & HERO BANNER TLC (Before `publish`)")
        print("  1. article / aside  Generate Jekyll post (`aside` stamps storytime: false)")
        print("  2. ythero           📋 Copy AI Hero Banner Prompt -> generate 16:9 image")
        print("  3. ytyaml           📋 Copy YAML `image:` override -> paste into post")
        print("                      frontmatter while moving **TL;DR**: to top in vim")
        print(thin)
        print("PHASE 2: NORMA STORYTIME PARABLE, PUBLISH & SOCIAL PROMO (Ship to Honeybot)")
        print("  4. preview           Run knowledge graph, hubs, llms.txt & post_nav (+ yt_thumb)")
        print("  5. norma next        🎭 Copy 3-Voice Storytime prompt -> web chat -> `norma save`")
        print("  6. publish \"msg\"     Commit + push trimnoir (+ _abstracts), GDocs & wire pings")
        print("  7. ytx / ytbluesky   📋 Copy X (`ytx`/`tweet`/`yttweet`), Bluesky (`ytbluesky`), LinkedIn (`ytlinkedin`), FB (`ytfb`), & Discord (`ytdiscord`)")
        print("  8. ytpebble          🪨 Re-run Wayback + IndexNow wire pings (`ytpebble verify`)")
        print(thin)
        print("PHASE 3: YOUTUBE LIVE CUT-AND-ROLL (Slice VOD Episode on Honeybot)")
        print("  9. ytroll stop       ⏹️  Stop OBS first if already live (`ytstatus` to check OBS)")
        print(" 10. yttitle / ytdesc  📋 Copy Title & Desc -> YT Studio (+ upload yt_thumb_latest.jpg)")
        print(" 11. ytroll start      ▶️  Start OBS stream + ring .reading_trigger (`ytbell` bell-only; `enable-ws` if off)")
        print(thin)
        print("PHASE 4: LIVE OBSERVATORY, CYBERNETIC CHIMES & STAGE (While Streaming)")
        print(" 12. ytstatus          📡 Check Honeybot OBS PID, port 4455 & timecode")
        print(" 13. ytwatch           👀 Viewer/chat daemon (`ytwatch start|status|reset|clear 1|dwell 60|stop`)")
        print("     ytwatch greet     ⚡ WOPR Typewriter + ba-BING on :10.0 (`greet [on|off|status|\"msg\"]`)")
        print("     chime             🎶 Flip Prime marimba/alert audio on<->off (`chime [on|off|status|test|stream]`)")
        print("     ytwatch quiet     🔇 Master ALL-OFF circuit breaker (`ytwatch unmute` restores all)")
        print("     ytlog             📺 Attach read-only to live ytwatch monitor (`q` or `Ctrl+b d` to detach)")
        print("     ytmax             🎰 Toggle Max Headroom (`off` [default] | `on` | `12` Skinner VR-12)")
        print(" 14. ytsay \"text\"      🎙️ Break in LIVE (`-c \"CARD\"` `-p white_rabbit` `-m IMG` `-w forest.py:35:funnel`)")
        print("     ytticker \"text\"   📟 Update 5-row LED side-band (`|` cards, `--scroll`, `--small`, `--reset`)")
        print(" 15. ytapp / ytvim     🖥️ Project FastHTML (`stage start` :5002 / `ytapp optics`) or Vim onto :10.0")
        print("     ytbreaks          🔭 Check background `ytapp watch-breaks` Optics station-break daemon")
        print("     ytmedia / weeboh  🖼️ Pop overlay on :10.0 (`weebo` local, `weeboh <key> [s]` remote, `weebol` list)")
        print(" 16. ytping \"text\"     📲 Send ntfy.sh push notification (`--init` to mint phone topic)")
        print(" 17. yttop [N]          📊 Keyless YouTube top videos/streams (`markov` sparklines | `radar` | `404` | `dots`)")
        print(" 18. ytoutro           🔊 Voice Lab & standby outro locally (`ytoutro [preset] [say \"...\"]|edit|sync`)")
        print("     ytbgm [VOL]       🎵 Tune Storytime BGM volume live (`ytbgm 0.35`, `off`, `on`, `status`)")
        print("     ytreboot          🔄 Sync Honeybot scripts + graceful reboot (+ restarts ytwatch & ytbreaks)")
        print(" 19. ytfeature [slug]   📌 List `storytime: false` backfill queue, promote post, or `--vod URL|live`")
        print("     ytpin [ID|off]     🔁 Pin a Norma Story # as Slot B in A/B Storytime rotation (`ytpin 1677` | `off`)")
        print(" 20. ytcard            📇 Reprint the full Broadcast Kit for the latest post")
        if kit:
            print(thin)
            print(f"📄 Latest Post:   {Path(kit['path']).name}")
            print(f"🖼️  Target Image:  {kit['hero_img_dest']}")
            print(f"✏️  Edit Command:  vim {kit['path']}")
        print(bar)
        return 0
    if not kit:
        print("⚠️ No published post found for broadcast kit.")
        return 1
    yt_thumb = _ensure_yt_studio_thumbnail(kit["hero_img_dest"])
    if mode == "hero":
        copied = _copy_to_clipboard(kit["hero_prompt"])
        print(kit["hero_prompt"])
        print(f"\n{'📋 Copied Hero Banner Image Prompt to clipboard!' if copied else 'ℹ️  (Non-TTY: printed only)'}")
        print(f"🖼️  Save/resize 1200x630 (<500 KB) to: {kit['hero_img_dest']}")
        if yt_thumb:
            print(f"📺 Ready 1280x720 (16:9) YouTube Studio Thumbnail: {yt_thumb}")
        print("👉 Next step: type `ytyaml` to copy the YAML frontmatter block.")
        return 0
    if mode == "yaml":
        copied = _copy_to_clipboard(kit["hero_yaml"])
        print(kit["hero_yaml"])
        print(f"\n{'📋 Copied YAML Frontmatter Image Override to clipboard!' if copied else 'ℹ️  (Non-TTY: printed only)'}")
        if yt_thumb:
            print(f"📺 Ready 1280x720 (16:9) YouTube Studio Thumbnail: {yt_thumb}")
        print(f"✏️  Paste into frontmatter: vim {kit['path']}")
        return 0
    def _warn_missing_hero(platform_lbl):
        if not kit.get("has_fm_image") or not kit.get("has_hero_file"):
            print(
                f"⚠️  OG Hero Banner Notice: frontmatter image={kit.get('has_fm_image')} | "
                f"file_exists={kit.get('has_hero_file')} ({kit.get('hero_img_dest')}). "
                f"Run `ythero` -> save JPEG -> `ytyaml` -> `publish` so {platform_lbl} scrapes the article hero card!"
            )
    if mode in ("tweet", "x"):
        copied = _copy_to_clipboard(kit["tweet"])
        print(kit["tweet"])
        x_len = kit.get("tweet_x_len", x_tweet_length(kit["tweet"]))
        print(f"\n{'📋 Copied X.com Promo Tweet to clipboard!' if copied else 'ℹ️  (Non-TTY: printed only)'} ({x_len}/{X_TWEET_LIMIT} X chars)")
        _warn_missing_hero("X")
        return 0
    if mode in ("bluesky", "bsky"):
        copied = _copy_to_clipboard(kit["bluesky"])
        print(kit["bluesky"])
        b_len = kit.get("bluesky_len", bluesky_post_length(kit["bluesky"]))
        print(f"\n{'📋 Copied Bluesky Promo Post to clipboard!' if copied else 'ℹ️  (Non-TTY: printed only)'} ({b_len}/{BLUESKY_POST_LIMIT} chars)")
        _warn_missing_hero("Bluesky")
        return 0
    if mode == "linkedin":
        copied = _copy_to_clipboard(kit["linkedin"])
        print(kit["linkedin"])
        print(f"\n{'📋 Copied LinkedIn Promo Post to clipboard!' if copied else 'ℹ️  (Non-TTY: printed only)'}")
        _warn_missing_hero("LinkedIn")
        return 0
    if mode in ("fb", "facebook"):
        copied = _copy_to_clipboard(kit["fb"])
        print(kit["fb"])
        print(f"\n{'📋 Copied Facebook (MikeLevinux) Promo Post to clipboard!' if copied else 'ℹ️  (Non-TTY: printed only)'}")
        _warn_missing_hero("Facebook")
        return 0
    if mode == "discord":
        copied = _copy_to_clipboard(kit["discord"])
        print(kit["discord"])
        print(f"\n{'📋 Copied Discord Promo Post to clipboard!' if copied else 'ℹ️  (Non-TTY: printed only)'} ({len(kit['discord'])}/{DISCORD_MSG_LIMIT} chars)")
        return 0
    if mode == "title":
        copied = _copy_to_clipboard(kit["yt_title"])
        print(kit["yt_title"])
        print(f"\n{'📋 Copied YouTube Live Title' if copied else 'ℹ️  YouTube Live Title'} ({len(kit['yt_title'])}/{YT_TITLE_LIMIT} chars)")
        if yt_thumb:
            print(f"📺 Ready 1280x720 (16:9) YouTube Studio Thumbnail: {yt_thumb}")
        return 0
    if mode == "desc":
        copied = _copy_to_clipboard(kit["yt_description"])
        print(kit["yt_description"])
        print(f"\n{'📋 Copied YouTube Live Description to clipboard!' if copied else 'ℹ️  (Non-TTY: printed only)'}")
        return 0
    if mode == "summary":
        print(f"📡 Broadcast Kit Ready ({Path(kit['path']).name}):")
        print(f"   • Live URL   : {kit['canonical_url']}")
        if kit.get("gdoc_url"):
            print(f"   • Google Doc : {kit['gdoc_url']}")
        if yt_thumb:
            print(f"   • YT Thumb   : {yt_thumb} (1280x720 16:9)")
        print("   • Quick Copy : ytx (tweet/yttweet) | ytbluesky | ytlinkedin | ytfb | ytdiscord | yttitle | ytdesc | ytcard (full kit)")
        return 0
    print(f"\n{bar}")
    print(f"📡 GO-GO-GADGET BROADCAST KIT ({Path(kit['path']).name})")
    print(thin)
    print("🎨 HERO BANNER PROMPT (type `ythero` to copy):")
    print(kit["hero_prompt"])
    print(thin)
    print("🖼️  YAML FRONTMATTER OVERRIDE (type `ytyaml` to copy):")
    print(kit["hero_yaml"])
    print(thin)
    x_len = kit.get("tweet_x_len", x_tweet_length(kit["tweet"]))
    print(f"🐦 X.COM PROMO TWEET [{x_len}/{X_TWEET_LIMIT} X chars] (type `ytx`, `tweet`, or `yttweet` to copy):")
    print(kit["tweet"])
    print(thin)
    b_len = kit.get("bluesky_len", bluesky_post_length(kit["bluesky"]))
    print(f"🦋 BLUESKY PROMO POST [{b_len}/{BLUESKY_POST_LIMIT} chars] (type `ytbluesky` to copy):")
    print(kit["bluesky"])
    print(thin)
    print("💼 LINKEDIN PROMO POST (type `ytlinkedin` to copy):")
    print(kit["linkedin"])
    print(thin)
    print("📘 FACEBOOK MIKELEVINUX POST (type `ytfb` to copy):")
    print(kit["fb"])
    print(thin)
    print(f"🟣 DISCORD FOUNDING 1,000 POST [{len(kit['discord'])}/{DISCORD_MSG_LIMIT} chars] (type `ytdiscord` to copy):")
    print(kit["discord"])
    print(thin)
    print(f"📺 YOUTUBE LIVE TITLE [{len(kit['yt_title'])}/{YT_TITLE_LIMIT} chars] (type `yttitle` to copy):")
    print(kit["yt_title"])
    print(thin)
    print("📝 YOUTUBE LIVE DESCRIPTION (type `ytdesc` to copy):")
    print(kit["yt_description"])
    print(thin)
    if yt_thumb:
        print(f"📺 YT STUDIO THUMBNAIL (1280x720 16:9): {yt_thumb} (Checklist: Upload thumb + Enable DVR)")
        print(thin)
    print("🎛️  Quick Words:  yt (help) | norma | ythero | ytyaml | ytx | tweet | yttweet | ytbluesky | ytlinkedin | ytfb | ytdiscord | ytpebble | yttitle | ytdesc | ytpin | ytfeature | ytcard | yttop | markov | radar | ytoutro | ytbgm | ytreboot | ytsay | ytticker | ytapp | ytvim | ytbreaks | weeboh | stage | ytwatch | ytlog | chime | ytmax | ytping | ytroll | ytbell | ytstatus")
    print(thin)
    print(f"🔗 Preview URL:   {kit['preview_url']}")
    print(f"✏️  Edit Command:  vim {kit['path']}")
    print(bar)
    return 0


HONEYBOT_SSH_HOST = os.environ.get("PIPULATE_HONEYBOT_HOST", "honeybot")

_HONEYBOT_OBS_HELPER = r'''
import base64, hashlib, json, os, pathlib, socket, struct, subprocess, sys, time

mode = sys.argv[1] if len(sys.argv) > 1 else "status"
cfg_path = pathlib.Path.home() / ".config/obs-studio/plugin_config/obs-websocket/config.json"
trig_path = pathlib.Path.home() / "www/mikelev.in/.reading_trigger"

def load_ws_cfg():
    if cfg_path.is_file():
        try:
            return json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

def ws_recv_json(sock):
    hdr = sock.recv(2)
    if len(hdr) < 2:
        raise RuntimeError("EOF reading WS header")
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack(">H", sock.recv(2))[0]
    elif length == 127:
        length = struct.unpack(">Q", sock.recv(8))[0]
    masked = bool(hdr[1] & 0x80)
    mask_key = sock.recv(4) if masked else b""
    payload = bytearray()
    while len(payload) < length:
        chunk = sock.recv(length - len(payload))
        if not chunk:
            break
        payload.extend(chunk)
    if masked:
        payload = bytearray(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return json.loads(payload.decode("utf-8", errors="replace"))

def ws_send_json(sock, obj):
    raw = json.dumps(obj).encode("utf-8")
    mask_key = os.urandom(4)
    header = bytearray([0x81])
    n = len(raw)
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack(">H", n))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack(">Q", n))
    header.extend(mask_key)
    masked = bytearray(b ^ mask_key[i % 4] for i, b in enumerate(raw))
    sock.sendall(header + masked)

def obs_ws_request(req_type):
    cfg = load_ws_cfg()
    port = int(cfg.get("server_port") or 4455)
    password = str(cfg.get("server_password") or "")
    sock = socket.create_connection(("127.0.0.1", port), timeout=5.0)
    try:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET / HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = sock.recv(1024)
            if not chunk:
                raise RuntimeError("WS handshake failed")
            resp += chunk
        hello = ws_recv_json(sock)
        auth_info = (hello.get("d") or {}).get("authentication")
        ident = {"rpcVersion": 1}
        if auth_info:
            salt = auth_info.get("salt", "")
            challenge = auth_info.get("challenge", "")
            sec_hash = hashlib.sha256((password + salt).encode("utf-8")).digest()
            sec_b64 = base64.b64encode(sec_hash).decode("ascii")
            auth_hash = hashlib.sha256((sec_b64 + challenge).encode("utf-8")).digest()
            ident["authentication"] = base64.b64encode(auth_hash).decode("ascii")
        ws_send_json(sock, {"op": 1, "d": ident})
        identified = ws_recv_json(sock)
        if identified.get("op") != 2:
            raise RuntimeError(f"WS auth/identify rejected: {identified}")
        ws_send_json(sock, {"op": 6, "d": {"requestType": req_type, "requestId": "pip-1"}})
        while True:
            msg = ws_recv_json(sock)
            if msg.get("op") == 7 and (msg.get("d") or {}).get("requestId") == "pip-1":
                return msg.get("d") or {}
    finally:
        sock.close()

def lower_obs_window():
    env = os.environ.copy()
    env.setdefault("DISPLAY", ":10.0")
    subprocess.run(
        ["wmctrl", "-x", "-r", "obs.obs", "-b", "add,below"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )

def ring_bell():
    ts = str(int(time.time()))
    trig_path.parent.mkdir(parents=True, exist_ok=True)
    trig_path.write_text(ts + "\n", encoding="utf-8")
    print(f"🔔 Rang Honeybot .reading_trigger={ts} ({trig_path})")

def get_obs_pid():
    for p in sorted(pathlib.Path("/proc").glob("[0-9]*/cmdline")):
        try:
            raw = p.read_bytes()
            if not raw:
                continue
            arg0 = raw.split(b"\x00", 1)[0].decode("utf-8", errors="ignore")
            if os.path.basename(arg0) in ("obs", ".obs-wrapped"):
                return p.parent.name
        except Exception:
            continue
    return ""

if mode == "bell":
    ring_bell()
    sys.exit(0)

if mode == "enable-ws":
    pid = get_obs_pid()
    saved_env = {}
    if pid and pathlib.Path(f"/proc/{pid}/environ").is_file():
        raw_env = pathlib.Path(f"/proc/{pid}/environ").read_bytes().split(b"\x00")
        for item in raw_env:
            if b"=" in item:
                k, v = item.split(b"=", 1)
                ks = k.decode("utf-8", errors="ignore")
                if ks in ("DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "PULSE_SERVER", "PIPEWIRE_RUNTIME_DIR", "HOME", "USER", "PATH", "XAUTHORITY"):
                    saved_env[ks] = v.decode("utf-8", errors="ignore")
    if pid:
        print(f"🛑 Closing OBS (pid={pid}) cleanly to persist server_enabled=True...")
        subprocess.run(["kill", "-TERM", pid], check=False)
        for _ in range(30):
            if not get_obs_pid():
                break
            time.sleep(0.5)
        if get_obs_pid():
            subprocess.run(["kill", "-KILL", pid], check=False)
            for _ in range(10):
                if not get_obs_pid():
                    break
                time.sleep(0.5)
    sentinel_dir = pathlib.Path.home() / ".config/obs-studio/.sentinel"
    if sentinel_dir.is_dir():
        for sf in sentinel_dir.glob("*"):
            try:
                sf.unlink()
            except Exception:
                pass
    elif sentinel_dir.is_file():
        try:
            sentinel_dir.unlink()
        except Exception:
            pass
    cfg = load_ws_cfg()
    cfg["server_enabled"] = True
    cfg.setdefault("server_port", 4455)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    print(f"✅ Enabled obs-websocket in {cfg_path} (port={cfg['server_port']})")
    launch_env = os.environ.copy()
    launch_env.update(saved_env)
    launch_env.setdefault("DISPLAY", ":10.0")
    launch_env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    subprocess.Popen(
        ["obs", "--startstreaming", "--disable-shutdown-check"],
        env=launch_env,
        cwd=str(pathlib.Path.home()),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(20):
        time.sleep(1.0)
        try:
            st = obs_ws_request("GetStreamStatus")
            if not (st.get("requestStatus") or {}).get("result"):
                continue
            resp = st.get("responseData") or {}
            lower_obs_window()
            print(f"✅ OBS relaunched, lowered behind stream & WebSocket 4455 LIVE: outputActive={resp.get('outputActive')}")
            sys.exit(0)
        except Exception:
            pass
    print("⚠️ OBS launched, but port 4455 did not answer within 20s.")
    sys.exit(1)

if mode == "status":
    pid = get_obs_pid()
    cfg = load_ws_cfg()
    trig = trig_path.read_text(encoding="utf-8").strip() if trig_path.is_file() else "absent"
    print(f"📡 Honeybot OBS: pid={pid or 'NONE'} | ws_enabled={cfg.get('server_enabled')} | port={cfg.get('server_port', 4455)} | trigger={trig}")
    if cfg.get("server_enabled"):
        try:
            st = obs_ws_request("GetStreamStatus")
            resp = st.get("responseData") or {}
            print(f"🎥 Stream Status: outputActive={resp.get('outputActive')} | timecode={resp.get('outputTimecode')}")
        except Exception as e:
            print(f"⚠️ WebSocket 4455 unreachable: {e}")
    else:
        print("ℹ️  obs-websocket is currently disabled. Run `ytroll enable-ws` once to activate remote control.")
    sys.exit(0)

cfg = load_ws_cfg()
if not cfg.get("server_enabled"):
    print("⚠️ obs-websocket is disabled on Honeybot. Run `ytroll enable-ws` once to enable port 4455.")
    sys.exit(1)

if mode in ("stop", "roll"):
    res = obs_ws_request("StopStream")
    print(f"⏹️  OBS StopStream sent (status={res.get('requestStatus', {}).get('code')})")
    for _ in range(15):
        time.sleep(0.5)
        st = (obs_ws_request("GetStreamStatus").get("responseData") or {})
        if not st.get("outputActive"):
            print("✅ OBS stream stopped cleanly.")
            break

if mode == "roll":
    print("⏳ Waiting 4s for YouTube RTMP session boundary...")
    time.sleep(4.0)

if mode in ("start", "roll"):
    lower_obs_window()
    res = obs_ws_request("StartStream")
    print(f"▶️  OBS StartStream sent (status={res.get('requestStatus', {}).get('code')})")
    for _ in range(15):
        time.sleep(0.5)
        st = (obs_ws_request("GetStreamStatus").get("responseData") or {})
        if st.get("outputActive"):
            print(f"✅ OBS stream LIVE (timecode={st.get('outputTimecode')}).")
            break
    ring_bell()
'''


def run_honeybot_obs(mode="status"):
    """Execute remote OBS WebSocket / bell control on Honeybot over SSH."""
    import subprocess
    res = subprocess.run(
        ["ssh", HONEYBOT_SSH_HOST, "python3", "-", mode],
        input=_HONEYBOT_OBS_HELPER,
        text=True,
    )
    if res.returncode == 0 and mode in ("start", "roll", "bell"):
        vid = sync_live_video_id(push_remote=True, reset_peak=True)
        if vid:
            print(f"📺 Synced live_video.json -> {vid} (local + Honeybot)")
    return res.returncode


def _read_from_clipboard():
    """Read text from the OS clipboard for `ytsay --clip`."""
    import subprocess
    cmd = ["pbpaste"] if sys.platform == "darwin" else ["xclip", "-selection", "clipboard", "-o"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return res.stdout.strip()
    except Exception:
        return ""


_HONEYBOT_LIVE_MSG_HELPER = r'''
import base64, pathlib, sys

raw = base64.b64decode(sys.argv[1].encode("ascii")).decode("utf-8")
p = pathlib.Path.home() / "www/mikelev.in/.live_message"
p.parent.mkdir(parents=True, exist_ok=True)
tmp = p.with_suffix(".tmp")
tmp.write_text(raw, encoding="utf-8")
tmp.replace(p)
print(f"📡 Live break-in queued on Honeybot: {p}")
'''

_HONEYBOT_TICKER_HELPER = r'''
import base64, pathlib, sys

action = sys.argv[1] if len(sys.argv) > 1 else "status"
p = pathlib.Path("/tmp/honeybot_ticker.txt")
if action == "reset":
    p.unlink(missing_ok=True)
    print("📟 Cleared /tmp/honeybot_ticker.txt (reverted to default LED marquee).")
elif action == "set":
    raw = base64.b64decode(sys.argv[2].encode("ascii")).decode("utf-8")
    tmp = p.with_suffix(".tmp")
    tmp.write_text(raw + "\n", encoding="utf-8")
    tmp.replace(p)
    print(f"📟 Updated Honeybot #ticker_bar ({p}): {raw}")
else:
    if p.is_file():
        print(f"📟 Active Honeybot ticker ({p}): {p.read_text(encoding='utf-8').strip()}")
    else:
        print("📟 Honeybot ticker: DEFAULT_TICKER_MESSAGE active (/tmp/honeybot_ticker.txt absent).")
'''


def send_honeybot_ticker(message="", small=False, scroll=False, reset=False, dry_run=False):
    """Update, inspect, or reset the live /tmp/honeybot_ticker.txt marquee on Honeybot over SSH."""
    import base64
    import subprocess
    clean = " ".join((message or "").split()).strip()
    low = clean.lower()
    if reset or low in ("reset", "clear", "default", "off"):
        if dry_run:
            print("📟 [DRY RUN] Would remove /tmp/honeybot_ticker.txt on Honeybot (reset to default).")
            return 0
        res = subprocess.run(
            ["ssh", HONEYBOT_SSH_HOST, "python3", "-", "reset"],
            input=_HONEYBOT_TICKER_HELPER,
            text=True,
        )
        return res.returncode
    if not clean or low == "status":
        if dry_run:
            print("📟 [DRY RUN] Would query /tmp/honeybot_ticker.txt status on Honeybot.")
            return 0
        res = subprocess.run(
            ["ssh", HONEYBOT_SSH_HOST, "python3", "-", "status"],
            input=_HONEYBOT_TICKER_HELPER,
            text=True,
        )
        return res.returncode
    if small and not clean.upper().startswith(("SMALL:", "1ROW:")):
        clean = f"SMALL: {clean}"
    elif scroll and not clean.upper().startswith(("SCROLL:", "MARQUEE:")):
        clean = f"SCROLL: {clean}"
    if dry_run:
        print(f"📟 [DRY RUN] Honeybot ticker payload -> /tmp/honeybot_ticker.txt: {clean!r}")
        return 0
    b64 = base64.b64encode(clean.encode("utf-8")).decode("ascii")
    res = subprocess.run(
        ["ssh", HONEYBOT_SSH_HOST, "python3", "-", "set", b64],
        input=_HONEYBOT_TICKER_HELPER,
        text=True,
    )
    return res.returncode


def send_honeybot_live_message(
    say_text,
    card_label=None,
    patronus_key=None,
    media_path=None,
    window_spec=None,
    pre_pause=3.0,
    linger=2.5,
    dry_run=False,
):
    """Send a one-shot live operator break-in (.live_message) to Honeybot over SSH."""
    import base64
    import subprocess
    import time
    raw_lines = [ln.strip() for ln in (say_text or "").splitlines() if ln.strip()]
    cli_card = card_label is not None
    cli_patronus = patronus_key is not None
    cli_media = media_path is not None
    cli_window = window_spec is not None
    while raw_lines:
        head_upper = raw_lines[0].upper()
        if head_upper.startswith("CARD:") and not cli_card:
            val = raw_lines.pop(0)[5:].strip()
            if val:
                card_label = f"{card_label}\n{val}" if card_label else val
        elif head_upper.startswith("PATRONUS:") and not cli_patronus:
            patronus_key = raw_lines.pop(0)[9:].strip()
        elif head_upper.startswith(("MEDIA:", "IMAGE:", "VIDEO:")) and not cli_media:
            media_path = raw_lines.pop(0).split(":", 1)[1].strip()
        elif head_upper.startswith("WINDOW:") and not cli_window:
            window_spec = raw_lines.pop(0)[7:].strip()
        else:
            break
    clean_say = " ".join(" ".join(raw_lines).split())
    if not any((clean_say, card_label, patronus_key, media_path, window_spec)):
        print("Usage: ytsay [-c 'CARD\\nTEXT'] [-p patronus_key] [-m image_or_video] [-w window_spec] [--pre 3.0] [--linger 2.5] [--clip] [--dry-run] 'Message to speak live'")
        return 1
    has_visual_override = bool(patronus_key or media_path or window_spec)
    if card_label is None:
        resolved_card = "" if has_visual_override else "LIVE\nFROM MIKE"
    else:
        resolved_card = str(card_label).replace("\\n", "\n")
    resolved_media = str(media_path).strip() if media_path else ""
    media_dur = None
    if resolved_media and ":" in resolved_media and not resolved_media.startswith(("http://", "https://", "file://")):
        m_head, m_tail = resolved_media.rsplit(":", 1)
        try:
            media_dur = float(m_tail.strip())
            resolved_media = m_head.strip()
        except ValueError:
            pass
    local_media_file = None
    composited_tmp_file = None
    if resolved_media and not resolved_media.startswith(("http://", "https://", "file://")):
        cand = Path(resolved_media).expanduser()
        if not cand.is_file():
            try:
                sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
                import weebo
                w_target, w_dur, _ = weebo.resolve_media_target(
                    resolved_media, default_duration=media_dur, enroll=(not dry_run)
                )
                if w_target and os.path.isfile(w_target):
                    cand = Path(w_target)
                    if media_dur is None:
                        media_dur = w_dur
            except Exception:
                pass
        if cand.is_file():
            local_media_file = enroll_cand = cand.resolve()
            try:
                sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
                import weebo
                if not dry_run:
                    weebo.enroll_in_local_library(enroll_cand)
                buf_path, was_comp, _, _, _, _ = weebo.prepare_backbuffer(str(local_media_file), matte=False)
                if was_comp and buf_path and os.path.isfile(buf_path):
                    composited_tmp_file = Path(buf_path)
            except Exception:
                pass
            safe_fname = re.sub(r"[^A-Za-z0-9._-]", "_", local_media_file.name)
            resolved_media = f"/home/mike/www/mikelev.in/assets/weebo/{safe_fname}"
    if resolved_media and media_dur is not None:
        resolved_media = f"{resolved_media}:{media_dur:g}"
    eff_pre_pause = float(pre_pause)
    eff_linger = float(linger)
    if not clean_say and has_visual_override:
        if eff_pre_pause == 3.0:
            eff_pre_pause = 0.05
        if media_dur is not None:
            eff_linger = max(eff_linger, float(media_dur))
        elif eff_linger == 2.5:
            eff_linger = 8.0
    payload = {
        "card": resolved_card,
        "say": clean_say,
        "pre_pause": eff_pre_pause,
        "linger": eff_linger,
        "sent_at": int(time.time()),
    }
    if patronus_key:
        payload["patronus"] = str(patronus_key).strip()
    if resolved_media:
        payload["media"] = resolved_media
    if local_media_file is not None:
        payload["staged_from"] = str(local_media_file)
    if window_spec:
        payload["window"] = str(window_spec).strip()
    payload_json = json.dumps(payload, indent=2)
    if dry_run:
        if composited_tmp_file is not None and composited_tmp_file.is_file():
            composited_tmp_file.unlink(missing_ok=True)
        print("📡 [DRY RUN] Live break-in payload for Honeybot:")
        print(payload_json)
        return 0
    if local_media_file is not None:
        remote_dest = resolved_media.rsplit(":", 1)[0] if media_dur is not None else resolved_media
        src_to_scp = composited_tmp_file if (composited_tmp_file is not None and composited_tmp_file.is_file()) else local_media_file
        subprocess.run(
            ["ssh", HONEYBOT_SSH_HOST, "mkdir", "-p", "/home/mike/www/mikelev.in/assets/weebo", "/tmp/honeybot_media"],
            check=False,
        )
        scp_res = subprocess.run(
            ["scp", "-q", str(src_to_scp), f"{HONEYBOT_SSH_HOST}:{remote_dest}"],
            check=False,
        )
        if composited_tmp_file is not None and composited_tmp_file.is_file():
            composited_tmp_file.unlink(missing_ok=True)
        if scp_res.returncode == 0:
            print(f"🖼️  Staged local media to Honeybot: {local_media_file.name} -> {remote_dest}")
        else:
            print(f"⚠️ Failed to stage local media {local_media_file} to Honeybot (exit {scp_res.returncode})")
            return scp_res.returncode
    payload_b64 = base64.b64encode(payload_json.encode("utf-8")).decode("ascii")
    res = subprocess.run(
        ["ssh", HONEYBOT_SSH_HOST, "python3", "-", payload_b64],
        input=_HONEYBOT_LIVE_MSG_HELPER,
        text=True,
    )
    if res.returncode == 0:
        if resolved_card:
            preview_card = resolved_card.replace("\n", " | ")
        elif media_path:
            preview_card = f"MEDIA:{media_path}"
        elif window_spec:
            preview_card = f"WINDOW:{window_spec}"
        else:
            preview_card = f"PATRONUS:{patronus_key}"
        print(f"🎙️  Card: [{preview_card}] | Say: {clean_say!r}")
    return res.returncode


sys.modules.setdefault("common", sys.modules[__name__])
sys.modules.setdefault("scripts.articles.common", sys.modules[__name__])
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import yt_watch as _yt_watch  # noqa: E402
from yt_watch import (  # noqa: E402
    HONEYBOT_VIEWERS_FILE as HONEYBOT_VIEWERS_FILE,
    SPOKEN_ALERT_TABLE,
    VAULT_ENV_FILE as VAULT_ENV_FILE,
    ViewerPresenceMachine as ViewerPresenceMachine,
    YTWATCH_STATE_FILE as YTWATCH_STATE_FILE,
    _ensure_honeybot_chime_wavs,
    _ensure_local_piper_model,
    _extract_yt_json,
    _get_playable_story_ids,
    _get_vault_var,
    _load_ytwatch_state,
    _manage_ytwatch_daemon,
    _play_local_ding,
    _save_vault_var,
    _sync_honeybot_no_max_sentinel,
    _walk_dicts,
    compute_adaptive_poll_delay as compute_adaptive_poll_delay,
    fetch_discord_invite_state as fetch_discord_invite_state,
    fetch_youtube_live_state as fetch_youtube_live_state,
    format_referral_alert as format_referral_alert,
    manage_ytmax_toggle,
    manage_ytpin,
    parse_allowlisted_chat_command as parse_allowlisted_chat_command,
    parse_ytmax_mode,
    process_referral_jsonl_lines as process_referral_jsonl_lines,
    run_youtube_watch,
    send_ntfy_notification,
    should_ring_quiet_arrive as should_ring_quiet_arrive,
    should_ring_quiet_clear as should_ring_quiet_clear,
    should_trigger_ull_arrive as should_trigger_ull_arrive,
    sync_live_video_id,
    trigger_ull_greeting as trigger_ull_greeting,
)


def __getattr__(name: str):
    if hasattr(_yt_watch, name):
        return getattr(_yt_watch, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _parse_yt_view_count(raw_str):
    """Parse view count strings like '1,420 views', '678', or '1.2K views' into an integer."""
    s = (raw_str or "").strip().upper().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([KMB])?", s)
    if not m:
        return 0
    val = float(m.group(1))
    mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(m.group(2) or "", 1)
    return int(round(val * mult))


def fetch_youtube_top_videos(channel_or_url=None, limit=12, dry_run=False):
    """Keyless HitTail-style leaderboard of top-performing YouTube videos & live streams."""
    import urllib.request
    raw_ch = (channel_or_url or _get_vault_var("PIPULATE_YT_CHANNEL") or "@MikeLevin").strip()
    if raw_ch.startswith(("http://", "https://")):
        base_ch = raw_ch.rstrip("/")
        for suffix in ("/live", "/streams", "/videos"):
            if base_ch.endswith(suffix):
                base_ch = base_ch[: -len(suffix)]
    elif raw_ch.startswith("@"):
        base_ch = f"https://www.youtube.com/{raw_ch}"
    else:
        base_ch = f"https://www.youtube.com/@{raw_ch}"
    if dry_run:
        sample = 'var ytInitialData = {"contents":{"videoRenderer":{"videoId":"abc12345678","title":{"runs":[{"text":"Max Headroom Test"}]},"viewCountText":{"simpleText":"1,420 views"}}}};'
        parsed = _extract_yt_json(sample, "ytInitialData =")
        found = [d for d in _walk_dicts(parsed) if "videoRenderer" in d]
        ok = len(found) == 1
        print(f"📊 [DRY RUN] YouTube Top Videos Radar: base={base_ch} | parser_ok={ok}")
        return 0 if ok else 1
    seen = {}
    for tab in ("streams", "videos"):
        tab_url = f"{base_ch}/{tab}"
        req = urllib.request.Request(
            tab_url,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                html_text = resp.read().decode("utf-8", errors="replace")
        except Exception as exc:
            print(f"⚠️ Could not fetch {tab_url}: {exc}")
            continue
        initial = _extract_yt_json(html_text, "ytInitialData =")
        for d in _walk_dicts(initial):
            vr = d.get("videoRenderer")
            if isinstance(vr, dict):
                vid = str(vr.get("videoId") or "")
                if not vid or vid in seen:
                    continue
                t_obj = vr.get("title") or {}
                title = str(t_obj.get("simpleText") or "")
                if not title and isinstance(t_obj.get("runs"), list):
                    title = "".join(str(r.get("text") or "") for r in t_obj["runs"] if isinstance(r, dict))
                vc_obj = vr.get("viewCountText") or {}
                vc_raw = str(vc_obj.get("simpleText") or "")
                if not vc_raw and isinstance(vc_obj.get("runs"), list):
                    vc_raw = "".join(str(r.get("text") or "") for r in vc_obj["runs"] if isinstance(r, dict))
                digits = re.sub(r"[^\d]", "", vc_raw)
                views = int(digits) if digits else 0
                pub_raw = str((vr.get("publishedTimeText") or {}).get("simpleText") or "LIVE/Recent")
                len_raw = str((vr.get("lengthText") or {}).get("simpleText") or "LIVE")
                seen[vid] = {
                    "video_id": vid,
                    "kind": "STREAM" if tab == "streams" else "VIDEO",
                    "views": views,
                    "views_raw": vc_raw or "0 views",
                    "age": pub_raw,
                    "length": len_raw,
                    "title": title.strip(),
                    "url": f"https://www.youtube.com/watch?v={vid}",
                }
                continue
            lvm = d.get("lockupViewModel")
            if isinstance(lvm, dict):
                vid = str(lvm.get("contentId") or "")
                if not vid or not re.match(r"^[A-Za-z0-9_-]{11}$", vid) or vid in seen:
                    continue
                meta = ((lvm.get("metadata") or {}).get("lockupMetadataViewModel")) or {}
                title = str((meta.get("title") or {}).get("content") or "").strip()
                if not title:
                    continue
                rows = (((meta.get("metadata") or {}).get("contentMetadataViewModel")) or {}).get("metadataRows") or []
                parts_text = []
                for row in rows:
                    if isinstance(row, dict):
                        for part in row.get("metadataParts") or []:
                            if isinstance(part, dict):
                                txt = str((part.get("text") or {}).get("content") or "").strip()
                                if txt:
                                    parts_text.append(txt)
                vc_raw = next(
                    (
                        p for p in parts_text
                        if "view" in p.lower()
                        or "watching" in p.lower()
                        or re.match(r"^\d[\d,\.]*\s*[KMBkmb]?$", p)
                    ),
                    "",
                )
                pub_raw = next((p for p in parts_text if p != vc_raw), "VOD")
                views = _parse_yt_view_count(vc_raw)
                len_raw = "LIVE"
                for sub in _walk_dicts(lvm.get("contentImage") or {}):
                    tb = sub.get("thumbnailBadgeViewModel")
                    if isinstance(tb, dict) and tb.get("text"):
                        len_raw = str(tb.get("text")).strip()
                        break
                seen[vid] = {
                    "video_id": vid,
                    "kind": "STREAM" if tab == "streams" else "VIDEO",
                    "views": views,
                    "views_raw": vc_raw or "0 views",
                    "age": pub_raw,
                    "length": len_raw,
                    "title": title,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                }
    ranked = sorted(seen.values(), key=lambda x: x["views"], reverse=True)[: max(1, int(limit))]
    print(f"📊 YouTube Title & Topic Radar ({base_ch} — Top {len(ranked)} of {len(seen)} sampled):")
    for idx, item in enumerate(ranked, 1):
        print(
            f"  {idx:2d}. [{item['views']:5d} views] ({item['kind']:6s} | {item['length']:>8s} | {item['age']}) "
            f"{item['title']} -> {item['url']}"
        )
    return 0


def _load_standby_speech_from_stream():
    """Extract (STANDBY_INTRO_LINE, STANDBY_LOOP_LINES, stream_path) from remotes/honeybot/scripts/stream.py."""
    import ast
    repo_root = Path(__file__).resolve().parents[2]
    stream_path = repo_root / "remotes" / "honeybot" / "scripts" / "stream.py"
    intro = "Receiving updates. A new broadcast is coming up."
    loop_lines = ()
    if stream_path.is_file():
        try:
            tree = ast.parse(stream_path.read_text(encoding="utf-8"))
            for node in tree.body:
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id == "STANDBY_INTRO_LINE":
                            val = ast.literal_eval(node.value)
                            if isinstance(val, str) and val.strip():
                                intro = val.strip()
                        elif isinstance(t, ast.Name) and t.id == "STANDBY_LOOP_LINES":
                            val = ast.literal_eval(node.value)
                            if isinstance(val, (tuple, list)) and val:
                                loop_lines = tuple(str(x) for x in val if str(x).strip())
        except Exception:
            pass
    return intro, loop_lines, stream_path


def collect_pinball_sfx_sources(repo_root=None, home_share=None) -> dict:
    """Return {filename: Path} for optional pinball_*.wav files (~/.local/share/pipulate overrides assets/sounds)."""
    r_root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[2]
    h_root = Path(home_share) if home_share is not None else (Path.home() / ".local" / "share" / "pipulate")
    return {
        p.name: p
        for d in (r_root / "assets" / "sounds", h_root / "sounds", h_root) if d.is_dir()
        for p in sorted(d.glob("pinball_*.wav")) if p.is_file() and p.stat().st_size > 0
    }


def reboot_honeybot_stream(sync_only=False, dry_run=False, force=False, aud_override=None):
    """Sync remotes/honeybot/scripts/ to Honeybot and optionally restart stream.py (guarded unless force=True)."""
    import subprocess
    repo_root = Path(__file__).resolve().parents[2]
    scripts_src = f"{repo_root}/remotes/honeybot/scripts/"
    if not sync_only:
        aud = _yt_watch.inspect_ytreboot_audience(dry_run=dry_run) if aud_override is None else dict(aud_override)
        if aud["external_knocked_off"] > 0:
            if not force:
                print("╔══════════════════════════════════════════════════════════════════════╗")
                print(f"║ 🛑 YTREBOOT SAFETY LOCK: {aud['external_knocked_off']} EXTERNAL LISTENER(S) ON STREAM — ABORTED! ║")
                print(f"║ • Viewers  : {aud['viewers']} watching (clear_max={aud['clear_max']} -> {aud['external_knocked_off']} external)")
                print(f"║ • Wave     : {aud['presence']} | Beat: {aud['beat']} (up {aud['uptime']})")
                print("║ • Hot-sync : `ytreboot --sync` (updates scripts/WAVs with 0 drop-off)")
                print("║ • Override : `ytreboot --force` (restarts stream anyway)")
                print("╚══════════════════════════════════════════════════════════════════════╝")
                return 1
            print("╔══════════════════════════════════════════════════════════════════════╗")
            print(f"║ ⚠️  YTREBOOT --FORCE: INTERRUPTING {aud['external_knocked_off']} EXTERNAL LISTENER(S)!       ║")
            print(f"║ • Viewers : {aud['viewers']} watching (clear_max={aud['clear_max']} -> {aud['external_knocked_off']} external)")
            print(f"║ • Wave    : {aud['presence']} | Beat: {aud['beat']} (up {aud['uptime']})")
            print("╚══════════════════════════════════════════════════════════════════════╝")
            if not dry_run:
                with open("/tmp/ytwatch.log", "a", encoding="utf-8") as yf:
                    yf.write(f"[{_yt_watch._ytlog_ts()}] 🔄 [YTREBOOT] Forced interrupt of {aud['external_knocked_off']} external listener(s) ({aud['viewers']} watching; {aud['presence']} | phase={aud['beat']})\n")
        else:
            print(f"🟢 Audience check: CLEAR — 0 external listeners interrupted ({aud['viewers']} watching <= clear_max={aud['clear_max']} · {aud['presence']} · beat={aud['beat']} · up={aud['uptime']}).")
    if dry_run:
        mode_lbl = "sync-only" if sync_only else "sync + restart stream.py"
        print(f"🔄 [DRY RUN] Honeybot Stream Reboot ({mode_lbl}): rsync {scripts_src} -> {HONEYBOT_SSH_HOST}:~/www/mikelev.in/scripts/")
        return 0
    print(f"🚀 Syncing Honeybot scripts to {HONEYBOT_SSH_HOST}:~/www/mikelev.in/scripts/...")
    sync_res = subprocess.run(
        ["rsync", "--delete", "-aq", scripts_src, f"{HONEYBOT_SSH_HOST}:~/www/mikelev.in/scripts/"],
        check=False,
    )
    if sync_res.returncode != 0:
        print(f"❌ rsync failed (exit {sync_res.returncode}).")
        return sync_res.returncode
    subprocess.run(
        ["rsync", "-aq", f"{repo_root}/imports/ascii_displays.py", f"{HONEYBOT_SSH_HOST}:~/www/mikelev.in/imports/"],
        check=False,
    )
    subprocess.run(
        ["rsync", "-aq", f"{repo_root}/assets/sounds/tick.wav", f"{HONEYBOT_SSH_HOST}:~/www/mikelev.in/assets/sounds/tick.wav"],
        check=False,
    )
    subprocess.run(
        ["rsync", "-aq", f"{repo_root}/assets/sounds/ding.wav", f"{HONEYBOT_SSH_HOST}:~/www/mikelev.in/assets/sounds/ding.wav"],
        check=False,
    )
    bgm_asset = repo_root / "assets" / "sounds" / "dripulate.wav"
    if bgm_asset.is_file():
        subprocess.run(["rsync", "-aq", str(bgm_asset), f"{HONEYBOT_SSH_HOST}:~/www/mikelev.in/assets/sounds/dripulate.wav"], check=False)
    sfx_sources = collect_pinball_sfx_sources(repo_root=repo_root)
    if sfx_sources:
        subprocess.run(["rsync", "-aq", *(str(p) for p in sfx_sources.values()), f"{HONEYBOT_SSH_HOST}:~/www/mikelev.in/assets/sounds/"], check=False)
    _ensure_honeybot_chime_wavs(force=True)
    if sync_only:
        print("✅ Honeybot scripts synced (stream.py left running; new standby text will load on next .deploy_standby).")
        return 0
    subprocess.run(
        ["tmux", "kill-session", "-t", "ytbreaks"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    subprocess.run(
        ["pkill", "-f", "15001:127[.]0[.]0[.]1:[0-9]+"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    Path("/tmp/pipulate_ytstage_audio.json").unlink(missing_ok=True)
    print(f"🔄 Signaling Honeybot stream.py on {HONEYBOT_SSH_HOST} for graceful SCHEDULED REBOOT announcement...")
    remote_sh = r"""
pattern="/home/mike/www/mikelev[.]in/scripts/stream[.]py"
rm -f /tmp/honeybot_weebo_active /tmp/honeybot_optics_slot.json /tmp/honeybot_ytstage_paused.json 2>/dev/null || true
pkill -f "[/]tmp/honeybot_ytapp_profile|HONEYBOT_LIVE_VIM|honeybot_media_overlay|honeybot_ull_greet|conjure_window_overlay|patronus_visual_shield" 2>/dev/null || true
pkill -CONT -f "/home/mike/www/mikelev[.]in/scripts/logs[.]py|aplay|piper" 2>/dev/null || true
old_pids=$(pgrep -f -- "$pattern" || true)
for old in $old_pids; do
    echo "   signaling stream.py pid=$old for graceful reboot announcement..."
    kill -CONT "$old" 2>/dev/null || true
    kill -TERM "$old" 2>/dev/null || true
done
for wait_s in $(seq 1 25); do
    still_alive=0
    for old in $old_pids; do
        if kill -0 "$old" 2>/dev/null; then
            still_alive=1
            break
        fi
    done
    if [ "$still_alive" -eq 0 ]; then
        break
    fi
    sleep 1
done
for old in $old_pids; do
    if kill -0 "$old" 2>/dev/null; then
        echo "   force-killing stubborn stream.py pid=$old"
        kill -KILL "$old" 2>/dev/null || true
    fi
done
pkill -9 -f "aplay.*-t raw|honeybot_tts|honeybot_cue|piper.*output_raw" 2>/dev/null || true
rm -f /tmp/honeybot_tts_*.raw /tmp/honeybot_cue_*.raw /tmp/honeybot_weebo_active /tmp/honeybot_optics_slot.json /tmp/honeybot_ytstage_paused.json 2>/dev/null || true
pkill -f "[/]tmp/honeybot_ytapp_profile|HONEYBOT_LIVE_VIM|honeybot_media_overlay|conjure_window_overlay|patronus_visual_shield" 2>/dev/null || true
pkill -P 1 -f "/home/mike/www/mikelev[.]in/scripts/logs[.]py" 2>/dev/null || true
pkill -P 1 -f "tail -f /var/log/nginx/access[.]log" 2>/dev/null || true
for i in $(seq 1 14); do
    sleep 1
    cand_pids=$(pgrep -f -- "$pattern" || true)
    fresh_pids=""
    for cp in $cand_pids; do
        is_old=0
        for op in $old_pids; do
            if [ "$cp" = "$op" ]; then
                is_old=1
                break
            fi
        done
        if [ "$is_old" -eq 0 ]; then
            fresh_pids="$fresh_pids $cp"
        fi
    done
    fresh_pids=$(echo "$fresh_pids" | sed 's/^ *//;s/ *$//')
    if [ -n "$fresh_pids" ]; then
        alice_st="OFF"; pgrep -f "[f]alling_alice_overlay" >/dev/null 2>&1 && alice_st="ON"
        bgm_st="OFF"; pgrep -f "honeybot-storytime-bgm|aplay.*dripulate[.]wav" >/dev/null 2>&1 && bgm_st="ON"
        echo "✅ Stream watchdog relaunched fresh stream.py (pid=${fresh_pids} after ${i}s; alice_cover=${alice_st}, bgm=${bgm_st})."
        exit 0
    fi
done
echo "⚠️ No new stream.py PID seen within 14s; verify the stream watchdog on Honeybot."
exit 1
"""
    res = subprocess.run(["ssh", HONEYBOT_SSH_HOST, "sh", "-s"], input=remote_sh, text=True)
    cur_max_mode, _, _ = parse_ytmax_mode()
    _sync_honeybot_no_max_sentinel(is_off=(cur_max_mode == "off"))
    _manage_ytwatch_daemon("restart")
    import shutil as _shutil
    stage_bin = _shutil.which("stage")
    if stage_bin and (Path.home() / ".local" / "share" / "pipulate" / "stage" / ".git").exists():
        subprocess.run([stage_bin, "sync"], cwd=str(repo_root), check=False)
    ytstage_script = repo_root / "scripts" / "ytstage.py"
    if ytstage_script.is_file():
        subprocess.run(
            [sys.executable, str(ytstage_script), "app", "restart-daemon"],
            check=False,
        )
    return res.returncode


def tune_storytime_bgm(arg="status", lpf=8000, dry_run=False):
    """Rapidly re-bake dripulate.wav volume, rsync to Honeybot, and hot-swap live playback."""
    import math
    import subprocess
    repo_root = Path(__file__).resolve().parents[2]
    src_wav = repo_root / "dripulate.wav"
    dest_wav = repo_root / "assets" / "sounds" / "dripulate.wav"
    token = str(arg or "status").strip().lower()
    if token in ("off", "stop", "mute", "kill"):
        if dry_run:
            print("🔇 [DRY RUN] Would stop honeybot-storytime-bgm loop on Honeybot.")
            return 0
        subprocess.run(
            ["ssh", HONEYBOT_SSH_HOST, "pkill -f 'honeybot-storytime-bgm|aplay.*dripulate.wav' || true"],
            check=False,
        )
        print("🔇 Stopped Storytime BGM on Honeybot.")
        return 0
    if token in ("on", "start", "play"):
        if dry_run:
            print("🎵 [DRY RUN] Would start/restart honeybot-storytime-bgm loop on Honeybot.")
            return 0
        remote_cmd = (
            "pkill -f 'honeybot-storytime-bgm|aplay.*dripulate.wav' 2>/dev/null || true; "
            "nohup sh -c 'while :; do aplay -q -D default \"$HOME/www/mikelev.in/assets/sounds/dripulate.wav\"; sleep 0.2; done # honeybot-storytime-bgm' "
            ">/dev/null 2>&1 &"
        )
        subprocess.run(["ssh", HONEYBOT_SSH_HOST, remote_cmd], check=False)
        print("🎵 Started Storytime BGM loop on Honeybot.")
        return 0
    if token == "status":
        if dry_run:
            print(f"🎵 [DRY RUN] Would check BGM status (src={src_wav.is_file()}, asset={dest_wav.is_file()}).")
            return 0
        res = subprocess.run(
            ["ssh", HONEYBOT_SSH_HOST, "pgrep -af 'dripulate.wav' || true"],
            capture_output=True,
            text=True,
            check=False,
        )
        playing = bool((res.stdout or "").strip())
        print(f"🎵 Honeybot BGM: {'PLAYING' if playing else 'IDLE'} | asset={dest_wav} (exists={dest_wav.is_file()})")
        return 0
    try:
        vol = float(token)
    except ValueError:
        print("Usage: ytbgm [VOL_FLOAT | status | on | off]  (e.g. `ytbgm 0.35`, `ytbgm 0.25`, `ytbgm off`)")
        return 1
    vol = max(0.01, min(3.0, vol))
    gain_db = 20.0 * math.log10(vol)
    af_chain = f"lowpass=f={int(lpf)},volume={vol:g},afade=t=in:st=0:d=0.15"
    if dry_run:
        print(f"🎵 [DRY RUN] ffmpeg -i {src_wav} -af '{af_chain}' ({gain_db:+.1f} dB) -> {dest_wav} + rsync + hot-swap")
        return 0
    if not src_wav.is_file():
        print(f"❌ Source file not found: {src_wav}")
        return 1
    dest_wav.parent.mkdir(parents=True, exist_ok=True)
    ff_res = subprocess.run(
        [
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(src_wav), "-vn", "-af", af_chain,
            "-acodec", "pcm_s16le", "-ar", "22050", "-ac", "2", str(dest_wav),
        ],
        check=False,
    )
    if ff_res.returncode != 0:
        print(f"❌ ffmpeg failed with exit code {ff_res.returncode}")
        return ff_res.returncode
    rs_res = subprocess.run(
        ["rsync", "-aq", str(dest_wav), f"{HONEYBOT_SSH_HOST}:~/www/mikelev.in/assets/sounds/dripulate.wav"],
        check=False,
    )
    if rs_res.returncode != 0:
        print(f"❌ rsync to {HONEYBOT_SSH_HOST} failed (exit {rs_res.returncode})")
        return rs_res.returncode
    subprocess.run(
        ["ssh", HONEYBOT_SSH_HOST, "pkill -f 'aplay.*dripulate.wav' || true"],
        check=False,
    )
    print(f"✅ BGM volume set to {vol:g} ({gain_db:+.1f} dB, LPF={int(lpf)}Hz) & hot-swapped live on Honeybot!")
    return 0


FLIPPER_BASELINE_COMMIT = "7956390"
FLIPPER_WAV_NAMES = ("pinball_flipper.wav", "pinball_flipper_l.wav", "pinball_flipper_r.wav")


def tune_pinball_flippers(arg="status", dry_run=False, sync_remote=True, audition=True):
    """Master CC0 pinball_flipper*.wav punch from 7956390 baseline, hot-sync to Honeybot, and audition live."""
    import io
    import math
    import shutil
    import subprocess
    import wave
    import numpy as np
    repo_root = Path(__file__).resolve().parents[2]
    sdir, stage_sdir = repo_root / "assets" / "sounds", Path.home() / ".local/share/pipulate/stage/assets/sounds"
    tok = str(arg or "status").strip().lower()
    if tok in ("status", "check", "info"):
        for fn in FLIPPER_WAV_NAMES:
            if (sdir / fn).is_file():
                with wave.open(str(sdir / fn), "rb") as wf:
                    a = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(np.float64) / 32768.0
                print(f"🕹️  {fn:<22s}: peak={20.0 * math.log10(max(1e-7, float(np.max(np.abs(a))))):+5.1f} dBFS | rms={20.0 * math.log10(max(1e-7, float(np.sqrt(np.mean(a * a))))):+5.1f} dBFS")
        return 0
    if tok not in ("test", "audition", "play"):
        try:
            gain_db = max(6.0, min(36.0, 24.0 if tok in ("boost", "4x", "loud", "default") else float(tok.rstrip("dbx+"))))
        except ValueError:
            print("Usage: common.py --broadcast flippers [24 | status | test]  (24 = +24 dB ~4x perceived punch)")
            return 1
        drive, lin_s = 10.0 ** (max(0.0, gain_db - 14.0) / 20.0), (10.0 ** ((gain_db - 14.0) / 20.0) if gain_db < 14.0 else 1.0)
        if dry_run:
            print(f"🕹️  [DRY RUN] Master {FLIPPER_WAV_NAMES} at +{gain_db:g} dB (drive={drive:.2f}x, ceil=-0.2 dBFS) -> {HONEYBOT_SSH_HOST}")
            return 0
        written = []
        for fn in FLIPPER_WAV_NAMES:
            dest = sdir / fn
            gr = subprocess.run(["git", "-C", str(repo_root), "show", f"{FLIPPER_BASELINE_COMMIT}:assets/sounds/{fn}"], capture_output=True, check=False)
            raw_b = gr.stdout if (gr.returncode == 0 and gr.stdout.startswith(b"RIFF")) else (dest.read_bytes() if dest.is_file() else b"")
            if not raw_b:
                continue
            with wave.open(io.BytesIO(raw_b), "rb") as wf:
                nch, sw, sr, nfr = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
                arr = np.frombuffer(wf.readframes(nfr), dtype="<i2").reshape(-1, nch).astype(np.float64) / 32768.0
            norm, dur_s = (arr / max(1e-7, float(np.max(np.abs(arr))))) * lin_s, len(arr) / float(max(1, sr))
            t = np.arange(len(norm), dtype=np.float64) / float(max(1, sr))
            norm = norm * np.where(t <= 0.26, 1.0, 0.5 * (1.0 + np.cos(np.pi * np.clip((t - 0.26) / max(0.02, dur_s - 0.26), 0.0, 1.0))))[:, None]
            env = np.max(np.abs(norm), axis=1, keepdims=True)
            s_env = np.where(env > 1e-7, env, 1.0)
            g_c = np.where(env > 1e-7, 0.98 * np.tanh(drive * s_env) / (s_env * np.tanh(drive)), 0.98 * drive / np.tanh(drive)) if drive > 1.001 else 0.98
            pcm = np.clip(np.round(norm * g_c * 32767.0), -32767, 32767).astype("<i2")
            tmp = dest.with_suffix(".tmp.wav")
            with wave.open(str(tmp), "wb") as wf:
                wf.setnchannels(nch)
                wf.setsampwidth(sw)
                wf.setframerate(sr)
                wf.writeframes(pcm.tobytes())
            tmp.replace(dest)
            if stage_sdir.is_dir():
                shutil.copy2(dest, stage_sdir / fn)
            af = pcm.astype(np.float64) / 32768.0
            print(f"✅ Mastered {fn:<22s} -> peak={20.0 * math.log10(max(1e-7, float(np.max(np.abs(af))))):+5.1f} dBFS | rms={20.0 * math.log10(max(1e-7, float(np.sqrt(np.mean(af * af))))):+5.1f} dBFS")
            written.append(str(dest))
        if sync_remote and written:
            subprocess.run(["rsync", "-aq", *written, f"{HONEYBOT_SSH_HOST}:~/www/mikelev.in/assets/sounds/"], check=False)
            print(f"🚀 Hot-synced {len(written)} flipper WAV(s) to {HONEYBOT_SSH_HOST} (zero stream interruption).")
    if (audition or tok in ("test", "audition", "play")) and not dry_run and sync_remote:
        rmt_p = "export PATH=\"$PATH:/run/current-system/sw/bin\" XDG_RUNTIME_DIR=\"${XDG_RUNTIME_DIR:-/run/user/$(id -u)}\"; aplay -q -D default ~/www/mikelev.in/assets/sounds/pinball_flipper_l.wav; sleep 0.55; aplay -q -D default ~/www/mikelev.in/assets/sounds/pinball_flipper_r.wav"
        subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", HONEYBOT_SSH_HOST, rmt_p], check=False)
        print("🔊 Fired live Left -> Right stereo flipper audition on Honeybot!")
    return 0


VOICE_LAB_PRESETS = {
    "chipmunk": {"rate": 22050, "length_scale": 1.0, "noise_scale": 0.667, "noise_w": 0.8},
    "natural": {"rate": 16000, "length_scale": 1.0, "noise_scale": 0.667, "noise_w": 0.8},
    "calm-sprite": {"rate": 22050, "length_scale": 1.378, "noise_scale": 0.667, "noise_w": 0.8},
    "brisk-human": {"rate": 16000, "length_scale": 0.725, "noise_scale": 0.667, "noise_w": 0.8},
}


def _synthesize_piper_lab_wav(
    piper_bin,
    model_path,
    text,
    wav_path,
    rate=22050,
    length_scale=1.0,
    noise_scale=0.667,
    noise_w=0.8,
):
    """Synthesize text with custom VITS parameters and stamp target sample rate into WAV header."""
    import subprocess
    import wave
    cfg_src = Path(f"{model_path}.json")
    tmp_cfg = Path(f"/tmp/pipulate_piper_cfg_{os.getpid()}.json")
    cmd = [piper_bin, "--model", str(model_path), "--output_file", str(wav_path)]
    try:
        if cfg_src.is_file():
            cfg_data = json.loads(cfg_src.read_text(encoding="utf-8"))
            inf = dict(cfg_data.get("inference") or {})
            inf["length_scale"] = float(length_scale)
            inf["noise_scale"] = float(noise_scale)
            inf["noise_w"] = float(noise_w)
            cfg_data["inference"] = inf
            tmp_cfg.write_text(json.dumps(cfg_data), encoding="utf-8")
            cmd.extend(["--config", str(tmp_cfg)])
        subprocess.run(
            cmd,
            input=str(text).encode("utf-8"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if Path(wav_path).is_file() and int(rate) > 0:
            with wave.open(str(wav_path), "rb") as rf:
                nch = rf.getnchannels()
                sw = rf.getsampwidth()
                frames = rf.readframes(rf.getnframes())
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(nch)
                wf.setsampwidth(sw)
                wf.setframerate(int(rate))
                wf.writeframes(frames)
        return Path(wav_path).is_file()
    finally:
        try:
            tmp_cfg.unlink(missing_ok=True)
        except Exception:
            pass


def run_honeybot_outro(
    action="play",
    tick=True,
    dry_run=False,
    rate=None,
    length_scale=None,
    noise_scale=None,
    noise_w=None,
    preset=None,
    custom_text=None,
):
    """Audition, edit, sync, or reboot the Honeybot deploy-standby outro & Piper Voice Lab on Pipulate Prime."""
    import math
    import os
    import shutil
    import signal
    import subprocess
    act = (action or "play").strip().lower()
    if act in VOICE_LAB_PRESETS:
        preset = preset or act
        act = "play"
    base_p = VOICE_LAB_PRESETS.get(preset or "chipmunk", VOICE_LAB_PRESETS["chipmunk"])
    eff_rate = int(rate if rate is not None else base_p["rate"])
    eff_length = float(length_scale if length_scale is not None else base_p["length_scale"])
    eff_noise = float(noise_scale if noise_scale is not None else base_p["noise_scale"])
    eff_noise_w = float(noise_w if noise_w is not None else base_p["noise_w"])
    preset_lbl = preset if preset in VOICE_LAB_PRESETS else ("natural" if eff_rate == 16000 and eff_length == 1.0 else "chipmunk" if eff_rate == 22050 and eff_length == 1.0 else "custom")
    intro, loop_lines, stream_path = _load_standby_speech_from_stream()
    if act in ("edit", "vim", "nvim"):
        editor = shutil.which("nvim") or shutil.which("vim") or "vi"
        if dry_run:
            print(f"✏️  [DRY RUN] {editor} +/STANDBY_LOOP_LINES {stream_path}")
            return 0
        subprocess.run([editor, "+/STANDBY_LOOP_LINES", str(stream_path)])
        print("💡 Audition locally: ytoutro  |  Sync without restart: ytoutro sync  |  Sync + restart stream: ytreboot")
        return 0
    if act in ("sync", "push"):
        return reboot_honeybot_stream(sync_only=True, dry_run=dry_run)
    if act in ("reboot", "restart"):
        return reboot_honeybot_stream(sync_only=False, dry_run=dry_run)
    repo_root = Path(__file__).resolve().parents[2]
    hb_scripts_dir = str(repo_root / "remotes" / "honeybot" / "scripts")
    if hb_scripts_dir not in sys.path:
        sys.path.insert(0, hb_scripts_dir)
    try:
        import content_loader as _cl
    except Exception:
        _cl = None
    if act in ("article", "preview"):
        if _cl is not None:
            arts = _cl.get_playlist(recent_n=1, include_archive=False)
            if arts:
                art = arts[0]
                chunks = [
                    c.strip()
                    for c in art.get("content", "").splitlines()
                    if len(c.strip()) > 2 and not c.strip().startswith("[[")
                ]
                all_lines = [f"Title: {art.get('title', '')}.", *chunks[:6]]
                custom_text = " ".join(all_lines)
            else:
                all_lines = ["No article found for local preview."]
        else:
            all_lines = ["content_loader unavailable."]
    elif custom_text and str(custom_text).strip():
        cleaned = (
            _cl.clean_markdown(str(custom_text).strip(), label="ytoutro", census=False)
            if _cl is not None
            else str(custom_text).strip()
        )
        all_lines = [c.strip() for c in cleaned.splitlines() if c.strip()] or [str(custom_text).strip()]
    else:
        all_lines = [intro, *loop_lines]
    native_rate = 16000
    speed_ratio = eff_rate / native_rate
    semitones = 12.0 * math.log2(max(0.1, speed_ratio))
    net_tempo = speed_ratio / max(0.1, eff_length)
    bar = "=" * 72
    print(
        f"🎚️  Voice Lab Telemetry [{preset_lbl}]: rate={eff_rate}Hz "
        f"(native={native_rate}Hz, pitch={semitones:+.2f}st, raw_speed={speed_ratio:.4f}x) | "
        f"length_scale={eff_length:g} (net_tempo={net_tempo:.3f}x) | "
        f"noise_scale={eff_noise:g} | noise_w={eff_noise_w:g}"
    )
    has_custom = bool(custom_text and str(custom_text).strip())
    if has_custom:
        print(f"🎙️  PIPER VOICE LAB SAY [{preset_lbl}]: {all_lines[0]!r}")
    else:
        print(f"\n{bar}")
        print(f"🎙️  HONEYBOT DEPLOY-STANDBY OUTRO ({stream_path})")
        print("-" * 72)
        print(f"  [Intro] {intro}")
        for idx, ln in enumerate(loop_lines, 1):
            print(f"  [{idx}/{len(loop_lines)}]   {ln}")
        print("-" * 72)
        print("🎛️  Subcommands: ytoutro [chipmunk|natural|calm-sprite|brisk-human] [say \"...\"] | ytoutro edit | ytoutro sync | ytreboot")
        print(bar)
    if dry_run or act in ("show", "text", "print"):
        if dry_run:
            print(f"🗣️  [DRY RUN] Outro audition ready ({len(all_lines)} spoken segments, tick={tick}).")
        return 0
    repo_root = Path(__file__).resolve().parents[2]
    piper_bin = str(repo_root / ".venv/bin/piper")
    if not Path(piper_bin).is_file():
        piper_bin = shutil.which("piper") or ""
    model_path = _ensure_local_piper_model()
    if not piper_bin or not model_path:
        print("⚠️ Local Piper TTS model or binary not found; printed text only.")
        return 1
    play_cmds = (["pw-play"], ["paplay"], ["aplay", "-q"], ["afplay"])
    player_base = next((c for c in play_cmds if shutil.which(c[0])), None)
    if not player_base:
        print("⚠️ No local audio player (pw-play/paplay/aplay/afplay) found.")
        return 1
    tick_proc = None
    active_proc = None
    wav_path = Path(f"/tmp/pipulate_outro_{os.getpid()}.wav")
    tick_file = repo_root / "assets" / "sounds" / "tick.wav"
    print("🔊 Playing standby outro locally on Pipulate Prime (press Ctrl+C to stop)...")
    try:
        if tick and tick_file.is_file():
            tick_cmd_str = " ".join([*player_base, f'"{tick_file}"'])
            tick_proc = subprocess.Popen(
                ["sh", "-c", f"while :; do {tick_cmd_str} >/dev/null 2>&1; sleep 1; done"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        for seg in all_lines:
            _synthesize_piper_lab_wav(
                piper_bin,
                model_path,
                seg,
                wav_path,
                rate=eff_rate,
                length_scale=eff_length,
                noise_scale=eff_noise,
                noise_w=eff_noise_w,
            )
            if wav_path.is_file():
                active_proc = subprocess.Popen(
                    [*player_base, str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                active_proc.wait()
                active_proc = None
        print("✅ Outro audition complete.")
        return 0
    except KeyboardInterrupt:
        print("\n🛑 Stopped local outro playback.")
        return 0
    finally:
        if active_proc and active_proc.poll() is None:
            try:
                active_proc.kill()
            except Exception:
                pass
        if tick_proc is not None:
            try:
                os.killpg(os.getpgid(tick_proc.pid), signal.SIGKILL)
            except Exception:
                pass
        try:
            wav_path.unlink(missing_ok=True)
        except Exception:
            pass


def _normalize_vod_url(raw_vod):
    """Normalize a YouTube URL, 11-char video ID, or 'live' keyword into a canonical watch URL."""
    s = (raw_vod or "").strip()
    if not s:
        return ""
    if s.lower() == "live":
        st = _load_ytwatch_state()
        vid = str(st.get("video_id") or "").strip()
        if not vid:
            vid = sync_live_video_id(push_remote=False)
        return f"https://www.youtube.com/watch?v={vid}" if vid else ""
    if re.match(r"^[A-Za-z0-9_-]{11}$", s):
        return f"https://www.youtube.com/watch?v={s}"
    m = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/)([A-Za-z0-9_-]{11})", s)
    if m:
        return f"https://www.youtube.com/watch?v={m.group(1)}"
    return s


def manage_storytime_feature(
    target_key="1",
    slug_match=None,
    vod_url=None,
    set_aside=False,
    dry_run=False,
):
    """List Storytime backfill queue (`storytime: false`), promote a post to active Storytime, or stamp `vod_url`."""
    import subprocess
    import yaml
    targets = load_targets()
    tcfg = targets.get(str(target_key), targets.get("1", DEFAULT_TARGETS["1"]))
    posts_dir = Path(tcfg["path"]).expanduser()
    repo_root = posts_dir.parent
    if not posts_dir.is_dir():
        print(f"⚠️ Posts directory not found: {posts_dir}")
        return 1
    dated = sorted(
        [p for p in posts_dir.glob("*.md") if _DATED_POST_RE.match(p.name)],
        key=lambda p: p.name,
        reverse=True,
    )
    if not slug_match and not vod_url and not set_aside:
        backfill = []
        vod_posts = []
        best_active = None
        for p in dated[:120]:
            try:
                head = p.read_text(encoding="utf-8")[:4096]
            except OSError:
                continue
            fm = {}
            if head.startswith("---"):
                parts = head.split("---", 2)
                if len(parts) >= 3:
                    try:
                        fm = yaml.safe_load(parts[1]) or {}
                    except Exception:
                        fm = {}
            title = str(fm.get("title") or p.stem[11:])
            st_val = fm.get("storytime", True)
            is_aside = (fm.get("aside") is True) or (st_val is False) or (str(st_val).strip().lower() in ("false", "0", "no", "off", "aside"))
            date_s = p.name[:10]
            try:
                s_ord = int(fm.get("sort_order", 0))
            except (ValueError, TypeError):
                s_ord = 0
            eff_date_s = str(fm.get("storytime_featured") or date_s)[:10]
            try:
                eff_ord = int(fm.get("storytime_order", s_ord))
            except (ValueError, TypeError):
                eff_ord = s_ord
            if is_aside:
                backfill.append((date_s, s_ord, p.name, title))
            else:
                cand = (eff_date_s, eff_ord, p.name, title, date_s)
                if best_active is None or cand > best_active:
                    best_active = cand
            if fm.get("vod_url"):
                vod_posts.append((date_s, p.name, title, str(fm.get("vod_url"))))
        print("=" * 72)
        print("🎙️  HONEYBOT STORYTIME QUEUE & BACKFILL RADAR")
        print("-" * 72)
        if best_active:
            print(f"🔴 ACTIVE ON STORYTIME : {best_active[2]} (broadcast slot: {best_active[0]} #{best_active[1]})")
            print(f"   Title               : {best_active[3]}")
        else:
            print("🔴 ACTIVE ON STORYTIME : (none found)")
        print("-" * 72)
        print(f"⏳ COMING SOON / ASIDE BACKFILL QUEUE (`storytime: false` — {len(backfill)} post(s)):")
        if backfill:
            for idx, (d_s, s_o, fname, t_s) in enumerate(backfill[:20], 1):
                slug_s = fname[11:].removesuffix(".md")
                print(f"  {idx:2d}. [{d_s} #{s_o}] {t_s}")
                print(f"      ↳ Promote to Storytime: ytfeature {slug_s}")
        else:
            print("  (No `storytime: false` aside posts waiting in queue. Publish one with `aside` or `article --aside`!)")
        if vod_posts:
            print("-" * 72)
            print(f"🎬 ARCHIVED YOUTUBE VOD EPISODES ({len(vod_posts)} stamped):")
            for d_s, fname, t_s, v_u in vod_posts[:8]:
                print(f"  • [{d_s}] {t_s} -> {v_u}")
        print("=" * 72)
        return 0

    post_path, _ = _latest_post_for_target(target_key, slug_match=slug_match)
    if not post_path or not post_path.is_file():
        print(f"❌ No post matched slug: {slug_match!r}")
        return 1

    if vod_url:
        norm_vod = _normalize_vod_url(vod_url)
        if not norm_vod:
            print(f"❌ Could not resolve a valid YouTube VOD URL from: {vod_url!r}")
            return 1
        if dry_run:
            print(f"🎬 [DRY RUN] Would stamp vod_url: {norm_vod} into {post_path.name}")
            return 0
        status = stamp_frontmatter_value(post_path, "vod_url", norm_vod, preserve_mtime=True)
        if (repo_root / ".git").exists():
            subprocess.run(["git", "-C", str(repo_root), "add", "--", str(post_path)], check=False)
        print(f"🎬 [{status}] Stamped vod_url in {post_path.name} -> {norm_vod}")
        if not set_aside and not slug_match:
            return 0

    if set_aside:
        if dry_run:
            print(f"📌 [DRY RUN] Would stamp storytime: false (aside) on {post_path.name}")
            return 0
        st_res = stamp_frontmatter_value(post_path, "storytime", "false", preserve_mtime=True)
        st_json = repo_root / "_data" / "storytime.json"
        if st_json.is_file():
            try:
                cur_st = json.loads(st_json.read_text(encoding="utf-8"))
                if cur_st.get("filename") == post_path.name and not cur_st.get("pinned_id"):
                    st_json.unlink()
            except Exception:
                pass
        if (repo_root / ".git").exists():
            subprocess.run(["git", "-C", str(repo_root), "add", "--", str(post_path)], check=False)
        print(f"📌 [{st_res}] Marked {post_path.name} as an Aside (`storytime: false` — queued for future Storytime).")
        return 0

    if slug_match:
        current_date = datetime.now().strftime("%Y-%m-%d")
        max_order = 0
        for p in posts_dir.glob("*.md"):
            if not _DATED_POST_RE.match(p.name):
                continue
            try:
                head = p.read_text(encoding="utf-8")[:4096]
            except OSError:
                continue
            if not head.startswith("---"):
                continue
            parts = head.split("---", 2)
            if len(parts) < 3:
                continue
            try:
                fm = yaml.safe_load(parts[1]) or {}
            except Exception:
                fm = {}
            if p.name[:10] == current_date:
                try:
                    max_order = max(max_order, int(fm.get("sort_order", 0)))
                except (ValueError, TypeError):
                    pass
            if str(fm.get("storytime_featured") or "")[:10] == current_date:
                try:
                    max_order = max(max_order, int(fm.get("storytime_order", 0)))
                except (ValueError, TypeError):
                    pass
        next_order = max_order + 1
        slug_clean = post_path.stem[11:]
        if dry_run:
            print(
                f"🎙️ [DRY RUN] Would promote {post_path.name} -> storytime: true | "
                f"storytime_featured: {current_date} | storytime_order: {next_order}"
            )
            return 0
        stamp_frontmatter_value(post_path, "storytime", "true", preserve_mtime=False)
        stamp_frontmatter_value(post_path, "storytime_featured", current_date, preserve_mtime=False)
        stamp_frontmatter_value(post_path, "storytime_order", str(next_order), preserve_mtime=False)
        data_dir = repo_root / "_data"
        data_dir.mkdir(parents=True, exist_ok=True)
        st_json = data_dir / "storytime.json"
        prev_st = {}
        if st_json.is_file():
            try:
                prev_st = json.loads(st_json.read_text(encoding="utf-8")) or {}
            except Exception:
                prev_st = {}
        st_payload = {
            **{k: prev_st[k] for k in ("pinned_id", "pinned_filename", "pinned_slug", "pinned_title", "pinned_at") if k in prev_st},
            "ab_pin": bool(prev_st.get("pinned_id")),
            "filename": post_path.name,
            "slug": slug_clean,
            "featured_date": current_date,
            "featured_order": next_order,
            "promoted_at": datetime.now().isoformat(timespec="seconds"),
        }
        st_json.write_text(json.dumps(st_payload, indent=2) + "\n", encoding="utf-8")
        if (repo_root / ".git").exists():
            subprocess.run(
                ["git", "-C", str(repo_root), "add", "--", str(post_path), str(st_json)],
                check=False,
            )
        record_last_published(target_key, post_path, tcfg.get("name"))
        print(
            f"🚀 Promoted {post_path.name} to Active Storytime! "
            f"(storytime_featured: {current_date}, storytime_order: {next_order})"
        )
        print_broadcast_kit(target_key, mode="summary", slug_match=slug_clean)
        print(f"👉 Next step: run `preview && publish \"Feature {slug_clean} on Honeybot Storytime\"`")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Pipulate article common utilities & broadcast kit.")
    add_standard_arguments(parser)
    parser.add_argument(
        "--broadcast",
        choices=("help", "card", "summary", "hero", "yaml", "x", "tweet", "bluesky", "bsky", "linkedin", "fb", "facebook", "discord", "pebble", "title", "desc", "top", "outro", "bgm", "flippers", "max", "pin", "reboot", "feature", "status", "bell", "stop", "start", "roll", "enable-ws", "say", "ticker", "ping", "watch"),
        default="card",
        help="Print/copy broadcast kit or control Honeybot (help|card|summary|hero|yaml|x|tweet|bluesky|bsky|linkedin|fb|facebook|discord|pebble|title|desc|top|outro|bgm|flippers|max|pin|reboot|feature|status|bell|stop|start|roll|enable-ws|say|ticker|ping|watch).",
    )
    parser.add_argument(
        "--vod",
        type=str,
        default=None,
        help="Stamp a YouTube VOD URL, 11-char video ID, or 'live' into a post's frontmatter via --broadcast feature.",
    )
    parser.add_argument(
        "--aside",
        action="store_true",
        help="Mark a post as `storytime: false` (aside backfill queue) via --broadcast feature.",
    )
    parser.add_argument(
        "--small",
        action="store_true",
        help="Render #ticker_bar in 1-row small text mode instead of the 5-row full-block LED matrix.",
    )
    parser.add_argument(
        "--scroll",
        action="store_true",
        help="Render #ticker_bar in continuous horizontal scrolling marquee mode instead of centered flip-cards.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Reset /tmp/honeybot_ticker.txt on Honeybot back to DEFAULT_TICKER_MESSAGE.",
    )
    parser.add_argument(
        "--no-tick",
        action="store_true",
        help="Disable background tick.wav clock loop during local `ytoutro` audition.",
    )
    parser.add_argument(
        "-s", "--slug",
        type=str,
        default=None,
        help="Optional substring to match a specific dated post filename.",
    )
    parser.add_argument(
        "-c", "--card",
        type=str,
        default=None,
        help="Figlet card label for --broadcast say (use \\n for multiple lines; default: LIVE\\nFROM MIKE).",
    )
    parser.add_argument(
        "-p", "--patronus",
        type=str,
        default=None,
        help="Optional figurate ASCII art key (e.g. white_rabbit) for --broadcast say.",
    )
    parser.add_argument(
        "-m", "--media",
        type=str,
        default=None,
        help="Optional image/video path or URL (e.g. /assets/images/slug.jpeg) for --broadcast say.",
    )
    parser.add_argument(
        "-w", "--window",
        type=str,
        default=None,
        help="Optional TUI window spec (e.g. forest.py:30:bimodal) for --broadcast say.",
    )
    parser.add_argument(
        "--clip",
        action="store_true",
        help="Read the spoken message from the OS clipboard for --broadcast say.",
    )
    parser.add_argument(
        "--pre",
        type=float,
        default=3.0,
        help="Seconds of pre-banner silence after cutting article audio (default: 3.0).",
    )
    parser.add_argument(
        "--linger",
        type=float,
        default=2.5,
        help="Seconds the banner hovers silently after speech before POOF (default: 2.5).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print payload / verify parser without network side effects.",
    )
    parser.add_argument(
        "-f", "--force",
        action="store_true",
        help="Override ytreboot safety lock when external listeners (> clear_max) are watching.",
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Hot-sync Honeybot scripts and audio assets without restarting stream.py.",
    )
    parser.add_argument(
        "--init",
        action="store_true",
        help="Mint and save a random PIPULATE_NTFY_TOPIC in ~/.config/pipulate/.env if unset.",
    )
    parser.add_argument(
        "--topic",
        type=str,
        default=None,
        help="Override PIPULATE_NTFY_TOPIC for --broadcast ping/watch.",
    )
    parser.add_argument(
        "--title",
        type=str,
        default="Honeybot Live",
        help="Notification title for --broadcast ping (default: 'Honeybot Live').",
    )
    parser.add_argument(
        "--priority",
        type=str,
        default="default",
        help="ntfy priority (min|low|default|high|urgent) for --broadcast ping.",
    )
    parser.add_argument(
        "--channel",
        type=str,
        default=None,
        help="YouTube channel URL/handle or video ID for --broadcast watch (saves PIPULATE_YT_CHANNEL).",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="Continuously poll YouTube Live in --broadcast watch and push ntfy alerts.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=30,
        help="Poll interval in seconds when --loop is active (default: 30).",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="Send ntfy push on one-shot ytwatch if new chat messages arrived since last check.",
    )
    parser.add_argument(
        "--no-ding",
        action="store_true",
        help="Disable local ding.wav audio chime on new viewer/chat events.",
    )
    parser.add_argument(
        "--clear-max",
        type=int,
        default=None,
        help="Max concurrent viewers for 'studio clear' down-chime (default: PIPULATE_YT_CLEAR_MAX or 1; 0 when away; -1 disables).",
    )
    parser.add_argument(
        "--dwell",
        type=int,
        default=None,
        help="Seconds concurrent viewers must sustain before Piper TTS speaks (default: PIPULATE_YT_VIEWER_DWELL or 60).",
    )
    parser.add_argument(
        "--daemon",
        action="store_true",
        help="Start ytwatch --loop in a detached background tmux session ('ytwatch').",
    )
    parser.add_argument(
        "--stop",
        action="store_true",
        help="Stop the background 'ytwatch' tmux session.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify reciprocal Honeybot access.log and Wayback CDX receipts for --broadcast pebble.",
    )
    parser.add_argument(
        "-r", "--rate",
        type=int,
        default=None,
        help="Playback sample rate in Hz for ytoutro Voice Lab (22050=chipmunk 1.378x, 16000=natural 1.0x).",
    )
    parser.add_argument(
        "--natural",
        action="store_true",
        help="Play ytoutro at native 16000 Hz (1.0x human pitch/speed).",
    )
    parser.add_argument(
        "--chipmunk",
        action="store_true",
        help="Play ytoutro at Honeybot 22050 Hz (1.378x speed, +5.56 semitones).",
    )
    parser.add_argument(
        "-l", "--length-scale",
        type=float,
        default=None,
        help="VITS phoneme length_scale (<1.0 faster without pitch shift, >1.0 slower; default 1.0).",
    )
    parser.add_argument(
        "-n", "--noise-scale",
        type=float,
        default=None,
        help="VITS generator noise_scale for vocal expressiveness (default 0.667).",
    )
    parser.add_argument(
        "--noise-w",
        type=float,
        default=None,
        help="VITS duration predictor noise_w for cadence variability (default 0.8).",
    )
    parser.add_argument(
        "--preset",
        choices=tuple(VOICE_LAB_PRESETS.keys()),
        default=None,
        help="Named Voice Lab preset (chipmunk|natural|calm-sprite|brisk-human).",
    )
    parser.add_argument(
        "message",
        nargs="*",
        help="Spoken message words for say, push body for ping, or optional interval/channel for watch.",
    )
    cli_args = parser.parse_args()
    if cli_args.broadcast == "ticker":
        msg_text = _read_from_clipboard() if cli_args.clip else " ".join(cli_args.message)
        sys.exit(
            send_honeybot_ticker(
                msg_text,
                small=cli_args.small,
                scroll=cli_args.scroll,
                reset=cli_args.reset,
                dry_run=cli_args.dry_run,
            )
        )
    if cli_args.broadcast == "say":
        msg_text = _read_from_clipboard() if cli_args.clip else " ".join(cli_args.message)
        sys.exit(
            send_honeybot_live_message(
                msg_text,
                card_label=cli_args.card,
                patronus_key=cli_args.patronus,
                media_path=cli_args.media,
                window_spec=cli_args.window,
                pre_pause=cli_args.pre,
                linger=cli_args.linger,
                dry_run=cli_args.dry_run,
            )
        )
    if cli_args.broadcast == "ping":
        msg_text = _read_from_clipboard() if cli_args.clip else " ".join(cli_args.message)
        spoken_key = next((k for k in SPOKEN_ALERT_TABLE if k in (msg_text or "").lower()), "default")
        spoken_line = (
            SPOKEN_ALERT_TABLE[spoken_key].format(
                count=YT_VIEWER_ALERT_MIN,
                min_viewers=YT_VIEWER_ALERT_MIN,
                dwell_secs=YT_VIEWER_ALERT_DWELL,
                goal=DISCORD_FOUNDING_GOAL,
                author="viewer",
                message=msg_text or "Ping from Pipulate Prime",
            )
        )
        if not cli_args.dry_run:
            _play_local_ding(not cli_args.no_ding, spoken_text=spoken_line)
        else:
            print(f"🗣️  [DRY RUN] Spoken Piper TTS: {spoken_line!r}")
        sys.exit(
            send_ntfy_notification(
                msg_text,
                title=cli_args.title,
                priority=cli_args.priority,
                topic=cli_args.topic,
                init_topic=cli_args.init,
                dry_run=cli_args.dry_run,
            )
        )
    if cli_args.broadcast == "watch":
        watch_channel = cli_args.channel
        watch_loop = cli_args.loop
        watch_interval = cli_args.interval
        watch_clear_max = cli_args.clear_max
        watch_dwell = cli_args.dwell
        watch_chime_dir = None
        persist_channel = bool(watch_channel)
        if watch_channel and not _yt_watch._normalize_channel_setting(watch_channel):
            print(f"❌ Invalid --channel target: {watch_channel!r} (use @Handle, YouTube URL, or 11-char video ID).", file=sys.stderr)
            sys.exit(2)
        daemon_act = "stop" if cli_args.stop else ("daemon" if cli_args.daemon else None)
        if cli_args.message:
            raw_first = cli_args.message[0].strip()
            first_arg = raw_first.lower()
            if first_arg in ("daemon", "start", "restart", "reset", "reset-peak"):
                daemon_act = "reset" if first_arg in ("reset", "reset-peak") else "daemon"
                if len(cli_args.message) > 1:
                    arg2 = cli_args.message[1].strip()
                    if arg2.isdigit() and daemon_act == "daemon":
                        watch_interval = int(arg2)
                    elif not watch_channel and _yt_watch.is_explicit_yt_target(arg2):
                        watch_channel, persist_channel = arg2, True
                    else:
                        print(f"❌ Invalid argument after '{raw_first}': {arg2!r} (pass @Handle or --channel @Handle).", file=sys.stderr)
                        sys.exit(2)
            elif first_arg in ("chime", "greet", "quiet", "mute", "unmute", "party"):
                daemon_act = first_arg
                if len(cli_args.message) > 1:
                    watch_chime_dir = " ".join(cli_args.message[1:]).strip() if first_arg == "greet" else " ".join(cli_args.message[1:]).strip().lower()
            elif first_arg == "dwell":
                daemon_act = "dwell"
                if len(cli_args.message) > 1 and watch_dwell is None:
                    arg2 = cli_args.message[1].strip()
                    if arg2.lstrip("-").isdigit():
                        watch_dwell = max(0, int(arg2))
            elif first_arg in ("clear", "clear-max"):
                daemon_act = "clear"
                if len(cli_args.message) > 1 and watch_clear_max is None:
                    arg2 = cli_args.message[1].strip().lower()
                    if arg2 in ("off", "disable", "disabled", "none"):
                        watch_clear_max = -1
                    elif arg2.lstrip("-").isdigit():
                        watch_clear_max = int(arg2)
            elif first_arg in ("stop", "kill"):
                daemon_act = "stop"
            elif first_arg in ("status", "help"):
                daemon_act = first_arg
            elif first_arg in ("attach", "log", "logs", "tail", "tmux"):
                daemon_act = "attach"
            elif first_arg.isdigit():
                watch_interval = int(first_arg)
                watch_loop = True
            elif not watch_channel and _yt_watch.is_explicit_yt_target(raw_first):
                watch_channel = raw_first
            else:
                import difflib
                near = difflib.get_close_matches(first_arg, sorted(_yt_watch._YTWATCH_RESERVED_ACTIONS), n=2, cutoff=0.5)
                hint = f" (did you mean: {', '.join(near)}?)" if near else ""
                print(f"❌ Unknown ytwatch subcommand: {raw_first!r}{hint}.", file=sys.stderr)
                print("   Usage: ytwatch [status|start|stop|restart|reset|log|clear|dwell|chime|greet|quiet|unmute|help] [--channel @Handle]", file=sys.stderr)
                sys.exit(2)
        sys.exit(
            run_youtube_watch(
                channel=watch_channel,
                loop=watch_loop,
                interval=watch_interval,
                topic=cli_args.topic,
                init_topic=cli_args.init,
                notify_once=cli_args.notify,
                ding=not cli_args.no_ding,
                daemon_action=daemon_act,
                dry_run=cli_args.dry_run,
                clear_max=watch_clear_max,
                dwell=watch_dwell,
                chime_dir=watch_chime_dir,
                persist_channel=persist_channel,
            )
        )
    if cli_args.broadcast == "top":
        top_limit = int(cli_args.message[0]) if (cli_args.message and cli_args.message[0].isdigit()) else 12
        sys.exit(fetch_youtube_top_videos(channel_or_url=cli_args.channel, limit=top_limit, dry_run=cli_args.dry_run))
    if cli_args.broadcast == "pebble":
        first_pebble_arg = cli_args.message[0].strip().lower() if cli_args.message else ""
        if cli_args.verify or first_pebble_arg in ("verify", "check", "status"):
            sys.exit(verify_pebble_receipts(cli_args.target, slug_match=cli_args.slug))
        sys.exit(drop_pebble_pings(cli_args.target, slug_match=cli_args.slug, dry_run=cli_args.dry_run))
    if cli_args.broadcast == "max":
        max_arg = cli_args.message[0] if cli_args.message else "status"
        sys.exit(manage_ytmax_toggle(arg=max_arg, dry_run=cli_args.dry_run))
    if cli_args.broadcast == "pin":
        pin_arg = cli_args.message[0] if cli_args.message else (cli_args.slug or "status")
        sys.exit(manage_ytpin(arg=pin_arg, target_key=cli_args.target, dry_run=cli_args.dry_run))
    if cli_args.broadcast == "bgm":
        bgm_arg = cli_args.message[0] if cli_args.message else "status"
        sys.exit(tune_storytime_bgm(arg=bgm_arg, dry_run=cli_args.dry_run))
    if cli_args.broadcast == "flippers":
        fl_arg = cli_args.message[0] if cli_args.message else "status"
        no_aud = any(t.lower() in ("no-audition", "quiet", "silent") for t in cli_args.message[1:])
        sys.exit(tune_pinball_flippers(arg=fl_arg, dry_run=cli_args.dry_run, audition=(not no_aud)))
    if cli_args.broadcast == "reboot":
        rb_toks = {t.strip().lower() for t in (cli_args.message or ())}
        sys.exit(reboot_honeybot_stream(sync_only=bool(cli_args.sync or ("sync" in rb_toks)), dry_run=cli_args.dry_run, force=bool(cli_args.force or ("force" in rb_toks))))
    if cli_args.broadcast == "feature":
        feat_slug = cli_args.slug
        feat_vod = cli_args.vod
        feat_aside = cli_args.aside
        tokens = list(cli_args.message or [])
        if tokens and tokens[0].lower() in ("list", "status", "queue"):
            tokens.pop(0)
        if tokens and not feat_slug:
            feat_slug = tokens.pop(0)
        if tokens and not feat_vod:
            feat_vod = tokens.pop(0)
        sys.exit(
            manage_storytime_feature(
                target_key=cli_args.target,
                slug_match=feat_slug,
                vod_url=feat_vod,
                set_aside=feat_aside,
                dry_run=cli_args.dry_run,
            )
        )
    if cli_args.broadcast == "outro":
        tokens = list(cli_args.message or [])
        outro_act = tokens[0].strip().lower() if tokens else "play"
        chosen_preset = cli_args.preset
        if cli_args.natural:
            chosen_preset = chosen_preset or "natural"
        elif cli_args.chipmunk:
            chosen_preset = chosen_preset or "chipmunk"
        if outro_act in VOICE_LAB_PRESETS:
            chosen_preset = chosen_preset or outro_act
            tokens.pop(0)
            outro_act = tokens[0].strip().lower() if tokens else "play"
        custom_say = None
        if outro_act == "say":
            tokens.pop(0)
            custom_say = " ".join(tokens).strip() or "Listen my friends and you shall notice, this article read by a chipmunk voice."
            outro_act = "play"
        use_tick = not (cli_args.no_tick or cli_args.no_ding or outro_act in ("voice", "notick", "article", "preview") or bool(custom_say))
        if outro_act in ("voice", "notick"):
            outro_act = "play"
        sys.exit(
            run_honeybot_outro(
                action=outro_act,
                tick=use_tick,
                dry_run=cli_args.dry_run,
                rate=cli_args.rate,
                length_scale=cli_args.length_scale,
                noise_scale=cli_args.noise_scale,
                noise_w=cli_args.noise_w,
                preset=chosen_preset,
                custom_text=custom_say,
            )
        )
    if cli_args.broadcast in ("status", "bell", "stop", "start", "roll", "enable-ws"):
        sys.exit(run_honeybot_obs(cli_args.broadcast))
    sys.exit(print_broadcast_kit(cli_args.target, cli_args.broadcast, slug_match=cli_args.slug))
