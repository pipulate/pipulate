#!/usr/bin/env python3
"""
🤖 weebo.py -- Native-Resolution, Alpha-Transparent X11 Media Overlay Engine.

- Default asset is the Book of Proof Wax Seal (`assets/images/seal-ambigram.png`).
- Preserves 1:1 native pixel resolution (never upscales small icons/seals; only
  downscales images that exceed max_w x max_h).
- Preserves PNG/WebP/GIF alpha transparency via mpv `--alpha=yes --background=none`
  (with optional `--matte` if a #111111 obsidian backing is ever desired).
- Enrolls explicit local file paths into `~/.local/share/pipulate/weebo/` (outside
  the Pipulate git repo) for instant shorthand recall on Pipulate Prime, while
  requiring `weeboh` (`--remote`) to deliberately push an asset out to Honeybot.
"""

import argparse
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

MEDIA_OVERLAY_MARKER = "honeybot_media_overlay"
OBSIDIAN_RGB = (17, 17, 17)
SUPPORTED_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".webm", ".mkv", ".mov")
VIDEO_EXTS = (".mp4", ".webm", ".mkv", ".mov")
DEFAULT_SEAL_ALIASES = frozenset({"", "seal", "wax", "ambigram", "seal-ambigram", "ambigram-209", "default"})
WEEBO_ROLE_PREFIXES = ("art", "brand", "card", "chart", "clip", "pair", "photo", "seal")
_VALID_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

STUDIO_MAX_W = 1360
STUDIO_MAX_H = 816
LOCAL_WEEBO_DIR = Path(
    os.environ.get("PIPULATE_WEEBO_DIR", Path.home() / ".local" / "share" / "pipulate" / "weebo")
).expanduser()
LOCAL_WEEBO_MASTERS_DIR = LOCAL_WEEBO_DIR / "masters"
HONEYBOT_WEEBO_DIR = Path("/home/mike/www/mikelev.in/assets/weebo")


def default_wax_seal_path():
    """Return the tracked Book of Proof Wax Seal path in the Pipulate repo."""
    repo_root = Path(__file__).resolve().parents[1]
    for cand in (
        repo_root / "assets" / "images" / "seal-ambigram.png",
        LOCAL_WEEBO_DIR / "seal-ambigram.png",
        repo_root / "assets" / "images" / "ambigram-209.png",
        repo_root / "ambigram-209.png",
    ):
        if cand.is_file():
            return cand.resolve()
    return None


def probe_video_metadata(path):
    """Return (width, height, duration_sec) for a video file via ffprobe."""
    if not path or not os.path.isfile(path) or not shutil.which("ffprobe"):
        return 0, 0, 0.0
    try:
        import json as _json
        res = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration",
                "-of", "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        data = _json.loads(res.stdout or "{}")
        streams = data.get("streams") or []
        w = int(streams[0].get("width") or 0) if streams else 0
        h = int(streams[0].get("height") or 0) if streams else 0
        dur = float((data.get("format") or {}).get("duration") or 0.0)
        return w, h, dur
    except Exception:
        return 0, 0, 0.0


def read_image_dimensions(path):
    """Read (width, height) from PNG/GIF/JPEG header bytes, PIL, or ffprobe fallback."""
    try:
        with open(path, "rb") as f:
            head = f.read(32)
            if len(head) >= 24 and head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR":
                w, h = struct.unpack(">II", head[16:24])
                if w > 0 and h > 0:
                    return int(w), int(h)
            if len(head) >= 10 and head[:6] in (b"GIF87a", b"GIF89a"):
                w, h = struct.unpack("<HH", head[6:10])
                if w > 0 and h > 0:
                    return int(w), int(h)
            if head.startswith(b"\xff\xd8"):
                f.seek(2)
                while True:
                    marker = f.read(2)
                    if len(marker) < 2 or marker[0] != 0xFF:
                        break
                    while marker[1] == 0xFF:
                        b = f.read(1)
                        if not b:
                            break
                        marker = bytes([0xFF, b[0]])
                    mtype = marker[1]
                    if mtype in (0xD8, 0xD9):
                        continue
                    len_bytes = f.read(2)
                    if len(len_bytes) < 2:
                        break
                    seg_len = struct.unpack(">H", len_bytes)[0]
                    if mtype in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                        sof = f.read(5)
                        if len(sof) == 5:
                            h, w = struct.unpack(">HH", sof[1:5])
                            if w > 0 and h > 0:
                                return int(w), int(h)
                        break
                    f.seek(max(0, seg_len - 2), 1)
    except Exception:
        pass
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        pass
    vw, vh, _ = probe_video_metadata(path)
    if vw > 0 and vh > 0:
        return vw, vh
    return 512, 512


def has_alpha_channel(path):
    """Return True when path is an image containing an alpha/transparency channel."""
    if not path or not os.path.isfile(path):
        return False
    try:
        from PIL import Image
        with Image.open(path) as im:
            return ("A" in im.getbands()) or ("transparency" in im.info)
    except Exception:
        return str(path).lower().endswith((".png", ".webp", ".gif"))


def candidate_search_dirs():
    """Return dedicated Weebo library directories (never blog post hero folders)."""
    repo_root = Path(__file__).resolve().parents[1]
    candidates = [
        LOCAL_WEEBO_DIR,
        repo_root / "assets" / "weebo",
        HONEYBOT_WEEBO_DIR,
        Path("/tmp/honeybot_media"),
    ]
    seen = set()
    dirs = []
    for d in candidates:
        if d.is_dir():
            real = str(d.resolve())
            if real not in seen:
                seen.add(real)
                dirs.append(d)
    return dirs


def compute_studio_fit(img_w, img_h, max_w=STUDIO_MAX_W, max_h=STUDIO_MAX_H):
    """Return aspect-preserving (fit_w, fit_h) capped at max_w x max_h without upscaling."""
    w, h = max(1, int(img_w)), max(1, int(img_h))
    scale = min(1.0, max_w / w, max_h / h)
    return max(16, int(round(w * scale))), max(16, int(round(h * scale)))


def normalize_weebo_slug(raw: str) -> str:
    """Normalize a raw name or filename into a lowercase hyphenated flat-store slug."""
    s = str(raw or "").strip()
    s = os.path.splitext(s)[0] if os.path.splitext(s)[1].lower() in SUPPORTED_EXTS else s
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def is_valid_weebo_slug(raw: str) -> bool:
    """True when raw (minus optional media extension) is a canonical lowercase hyphenated slug."""
    s = str(raw or "").strip()
    s = os.path.splitext(s)[0] if os.path.splitext(s)[1].lower() in SUPPORTED_EXTS else s
    return bool(_VALID_SLUG_RE.fullmatch(s))


def enroll_in_local_library(src_path, max_w=STUDIO_MAX_W, max_h=STUDIO_MAX_H, slug=None, lib_dir=None, scale=None):
    """Enroll asset into ~/.local/share/pipulate/weebo/, archiving oversized IMAGE masters in masters/."""
    src = Path(src_path).resolve()
    if not src.is_file() or src.suffix.lower() not in SUPPORTED_EXTS:
        return src
    base_dir = Path(lib_dir or LOCAL_WEEBO_DIR).expanduser()
    t_stem = normalize_weebo_slug(slug) if slug else src.stem
    repo_root = Path(__file__).resolve().parents[1].resolve()
    seal = default_wax_seal_path()
    if not slug and ((seal and src == seal) or str(src).startswith(str(repo_root / "assets"))):
        return src
    masters_dir = base_dir / "masters"
    src_is_master = src.parent.resolve() == masters_dir.resolve()
    try:
        base_dir.mkdir(parents=True, exist_ok=True)
        if _classify_ext(str(src)) == "IMAGE":
            img_w, img_h = read_image_dimensions(src)
            if scale is not None and 0.0 < float(scale) < 1.0:
                fit_w, fit_h = max(16, int(round(img_w * float(scale)))), max(16, int(round(img_h * float(scale))))
            else:
                fit_w, fit_h = compute_studio_fit(img_w, img_h, max_w=max_w, max_h=max_h)
            if (fit_w, fit_h) != (img_w, img_h):
                masters_dir.mkdir(parents=True, exist_ok=True)
                master_dest = masters_dir / f"{t_stem}{src.suffix.lower()}"
                alpha = has_alpha_channel(src)
                out_ext = ".png" if (alpha or src.suffix.lower() == ".png") else src.suffix.lower()
                dest = base_dir / f"{t_stem}{out_ext}"
                st = src.stat()
                if not src_is_master and dest.is_file() and master_dest.is_file() and master_dest.stat().st_size == st.st_size and int(master_dest.stat().st_mtime) == int(st.st_mtime) and read_image_dimensions(dest) == (fit_w, fit_h):
                    return dest.resolve()
                if master_dest.resolve() != src:
                    shutil.copy2(src, master_dest)
                from PIL import Image
                with Image.open(master_dest) as raw_im:
                    mode = "RGBA" if (out_ext == ".png" or alpha) else "RGB"
                    tmp_dest = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
                    fmt = "PNG" if mode == "RGBA" else ("WEBP" if out_ext == ".webp" else "JPEG")
                    raw_im.convert(mode).resize((fit_w, fit_h), Image.Resampling.LANCZOS).save(tmp_dest, fmt, **({} if fmt == "PNG" else {"quality": 93}))
                    os.replace(tmp_dest, dest)
                if dest.resolve() != src and src.parent.resolve() == base_dir.resolve():
                    src.unlink(missing_ok=True)
                print(f"📦 Archived master [{img_w}x{img_h}] -> {master_dest} & studio-fitted [{fit_w}x{fit_h}] -> {dest} (shorthand: `weebo {dest.stem}`)", file=sys.stderr)
                return dest.resolve()
        dest = base_dir / f"{t_stem}{src.suffix.lower()}"
        if dest.resolve() != src and (not dest.is_file() or src.stat().st_mtime > dest.stat().st_mtime):
            shutil.copy2(src, dest)
            print(f"📦 Rolled into local Weebo library: {dest} (shorthand: `weebo {dest.stem}`)", file=sys.stderr)
        return dest.resolve()
    except Exception:
        return src


def list_shorthand_assets(limit=250, prefix="", lib_dir=None):
    """Return (label, Path) tuples sorted general-to-specific (alphabetical flat-store keys)."""
    pfx = str(prefix or "").strip().lower()
    seen_stems, lib_items = set(), []
    seal = default_wax_seal_path() if not lib_dir else None
    seal_stem = seal.stem.lower() if seal else "seal-ambigram"
    dirs = [Path(lib_dir).expanduser()] if lib_dir else candidate_search_dirs()
    for d in dirs:
        for p in (sorted(d.iterdir(), key=lambda x: x.name.lower()) if d.is_dir() else ()):
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                key = p.stem.lower()
                is_def = bool(seal and key == seal_stem)
                if key not in seen_stems and (not pfx or key.startswith(pfx) or (is_def and any(t.startswith(pfx) for t in ("seal", "wax", "ambigram")))):
                    seen_stems.add(key)
                    lib_items.append((f"{p.stem} (default)" if is_def else p.stem, p))
    if seal and seal_stem not in seen_stems and (not pfx or any(t.startswith(pfx) for t in ("seal", "wax", "ambigram", seal_stem))):
        lib_items.append((f"{seal.stem} (default)", seal))
    lib_items.sort(key=lambda pair: pair[0].lower())
    return lib_items[:limit]


def _classify_ext(path_or_url):
    ext = os.path.splitext(str(path_or_url).split("?", 1)[0])[1].lower()
    if ext in VIDEO_EXTS:
        return "VIDEO"
    if ext == ".gif":
        return "GIF"
    return "IMAGE"


def _finalize_media_duration(path_str, kind, explicit_dur):
    """Use explicit_dur if provided; otherwise use full natural duration for VIDEO or 8.0s for IMAGE/GIF."""
    if explicit_dur is not None:
        return max(0.5, min(600.0, float(explicit_dur)))
    if kind == "VIDEO" and path_str and os.path.isfile(path_str):
        _, _, vdur = probe_video_metadata(path_str)
        if vdur > 0:
            return max(1.0, min(600.0, float(vdur)))
        return 20.0
    return 8.0


def resolve_media_target(raw_spec, default_duration=None, enroll=False):
    """Resolve 'shorthand[:seconds]' or '/path/to/file[:seconds]' into (path_str, duration, kind).

    Never falls back to unrelated blog hero images; returns '' if a named asset does not exist.
    """
    explicit_dur = default_duration
    if isinstance(raw_spec, dict):
        raw_str = str(raw_spec.get("path") or raw_spec.get("url") or "").strip()
        if raw_spec.get("duration") is not None:
            explicit_dur = float(raw_spec["duration"])
    else:
        raw_str = str(raw_spec or "").strip()
        if ":" in raw_str and not raw_str.startswith(("http://", "https://", "file://")):
            head, tail = raw_str.rsplit(":", 1)
            try:
                explicit_dur = float(tail.strip())
                raw_str = head.strip()
            except ValueError:
                pass

    if raw_str.startswith(("http://", "https://", "file://")):
        kind = _classify_ext(raw_str)
        return raw_str, _finalize_media_duration(raw_str, kind, explicit_dur), kind

    # 1. Explicit file path on disk (absolute, ~/..., or repo-relative)
    if raw_str:
        direct = Path(raw_str).expanduser()
        if direct.is_file():
            resolved_p = enroll_in_local_library(direct) if enroll else direct.resolve()
            s_path = str(resolved_p)
            kind = _classify_ext(s_path)
            return s_path, _finalize_media_duration(s_path, kind, explicit_dur), kind

        repo_root = Path(__file__).resolve().parents[1]
        rel_cand = repo_root / raw_str.lstrip("/")
        if rel_cand.is_file():
            resolved = str(rel_cand.resolve())
            kind = _classify_ext(resolved)
            return resolved, _finalize_media_duration(resolved, kind, explicit_dur), kind

    needle = raw_str.lower()
    needle_stem = Path(needle).stem if needle else ""

    # 2. Dedicated Weebo library lookup (exact filename or exact stem match first, then prefix)
    if needle:
        for d in candidate_search_dirs():
            for p in d.iterdir():
                if not p.is_file() or p.suffix.lower() not in SUPPORTED_EXTS:
                    continue
                if p.name.lower() == needle or p.stem.lower() == needle_stem:
                    resolved = str(enroll_in_local_library(p) if enroll else p.resolve())
                    kind = _classify_ext(resolved)
                    return resolved, _finalize_media_duration(resolved, kind, explicit_dur), kind

        if needle in DEFAULT_SEAL_ALIASES or needle_stem in DEFAULT_SEAL_ALIASES:
            seal = (LOCAL_WEEBO_DIR / "seal-ambigram.png") if (LOCAL_WEEBO_DIR / "seal-ambigram.png").is_file() else default_wax_seal_path()
            if seal:
                s_path = str(seal.resolve())
                kind = _classify_ext(s_path)
                return s_path, _finalize_media_duration(s_path, kind, explicit_dur), kind
        prefix_matches = []
        for d in candidate_search_dirs():
            for p in d.iterdir():
                if not p.is_file() or p.suffix.lower() not in SUPPORTED_EXTS:
                    continue
                if p.stem.lower().startswith(needle_stem):
                    prefix_matches.append((len(p.stem), p.stem.lower(), p))
        if prefix_matches:
            prefix_matches.sort(key=lambda item: (item[0], item[1]))
            best = str(enroll_in_local_library(prefix_matches[0][2]) if enroll else prefix_matches[0][2].resolve())
            kind = _classify_ext(best)
            return best, _finalize_media_duration(best, kind, explicit_dur), kind

    # 3. Default Book of Proof Wax Seal (only when bare/default alias is used)
    if needle in DEFAULT_SEAL_ALIASES:
        seal = default_wax_seal_path()
        if seal:
            s_path = str(seal)
            kind = _classify_ext(s_path)
            return s_path, _finalize_media_duration(s_path, kind, explicit_dur), kind

    return "", _finalize_media_duration("", "IMAGE", explicit_dur), "IMAGE"


def get_screen_dimensions(env=None):
    """Query live XFCE/X11 desktop geometry (screen_w, screen_h, origin_x, origin_y)."""
    q_env = env if env is not None else os.environ.copy()
    if not q_env.get("DISPLAY"):
        q_env["DISPLAY"] = ":0"
    if shutil.which("xrandr"):
        try:
            res = subprocess.run(
                ["xrandr", "--current"],
                env=q_env,
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            out = res.stdout or ""
            m_prim = re.search(r"\bconnected\s+primary\s+(\d+)x(\d+)\+(\d+)\+(\d+)\b", out)
            if not m_prim:
                m_prim = re.search(r"\bconnected\s+(\d+)x(\d+)\+(\d+)\+(\d+)\b", out)
            if m_prim:
                w, h, ox, oy = (int(m_prim.group(i)) for i in range(1, 5))
                if w > 0 and h > 0:
                    return w, h, ox, oy
        except Exception:
            pass
    if shutil.which("wmctrl"):
        try:
            res = subprocess.run(
                ["wmctrl", "-d"],
                env=q_env,
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            for line in (res.stdout or "").splitlines():
                if "*" in line:
                    m_dg = re.search(r"DG:\s*(\d+)x(\d+)", line)
                    if m_dg:
                        w, h = int(m_dg.group(1)), int(m_dg.group(2))
                        if w > 0 and h > 0:
                            return w, h, 0, 0
        except Exception:
            pass
    if shutil.which("xdotool"):
        try:
            res = subprocess.run(
                ["xdotool", "getdisplaygeometry"],
                env=q_env,
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            parts = (res.stdout or "").strip().split()
            if len(parts) >= 2:
                w, h = int(parts[0]), int(parts[1])
                if w > 0 and h > 0:
                    return w, h, 0, 0
        except Exception:
            pass
    try:
        import ctypes
        libX11 = ctypes.CDLL(_find_x11_lib("libX11.so.6"))
        libX11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        libX11.XOpenDisplay.restype = ctypes.c_void_p
        libX11.XDefaultScreen.argtypes = [ctypes.c_void_p]
        libX11.XDefaultScreen.restype = ctypes.c_int
        libX11.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
        libX11.XDisplayWidth.restype = ctypes.c_int
        libX11.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        libX11.XDisplayHeight.restype = ctypes.c_int
        libX11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        dpy = libX11.XOpenDisplay(q_env["DISPLAY"].encode("utf-8"))
        if dpy:
            try:
                scr = libX11.XDefaultScreen(dpy)
                w = int(libX11.XDisplayWidth(dpy, scr))
                h = int(libX11.XDisplayHeight(dpy, scr))
                if w > 0 and h > 0:
                    return w, h, 0, 0
            finally:
                libX11.XCloseDisplay(dpy)
    except Exception:
        pass
    return 1920, 1080, 0, 0


_POS_ALIASES = {"c": "center", "tr": "top-right", "br": "bottom-right", "tl": "top-left", "bl": "bottom-left"}


def compute_overlay_geometry(img_w, img_h, pos="center", margin=36, max_w=STUDIO_MAX_W, max_h=STUDIO_MAX_H, screen_w=None, screen_h=None, env=None):
    """Compute aspect-preserving (win_w, win_h, pos_x, pos_y) for center, corner, or X,Y placement."""
    ox, oy = 0, 0
    if screen_w is None or screen_h is None:
        screen_w, screen_h, ox, oy = get_screen_dimensions(env=env)
    raw_p = str(pos or "center").strip().lower().replace("_", "-")
    p_key = _POS_ALIASES.get(raw_p, raw_p)
    r_lim = 0.44 if p_key in ("top-right", "bottom-right", "top-left", "bottom-left") else 0.85
    eff_max_w, eff_max_h = min(max_w, max(160, int(screen_w * r_lim))), min(max_h, max(160, int(screen_h * r_lim)))
    scale = min(1.0, eff_max_w / max(1, img_w), eff_max_h / max(1, img_h))
    win_w, win_h = max(16, int(round(img_w * scale))), max(16, int(round(img_h * scale)))
    max_x, max_y = ox + max(0, screen_w - win_w), oy + max(0, screen_h - win_h)
    pos_x, pos_y = max(0, (ox + (screen_w // 2)) - (win_w // 2)), max(0, (oy + (screen_h // 2)) - (win_h // 2))
    if "," in p_key:
        try:
            px_s, py_s = p_key.split(",", 1)
            pos_x = min(max_x, max(ox, ox + int(float(px_s.strip()))))
            pos_y = min(max_y, max(oy, oy + int(float(py_s.strip()))))
        except ValueError:
            pass
    elif p_key == "top-left":
        pos_x, pos_y = min(max_x, ox + margin), min(max_y, oy + margin)
    elif p_key == "top-right":
        pos_x, pos_y = max(ox, max_x - margin), min(max_y, oy + margin)
    elif p_key == "bottom-left":
        pos_x, pos_y = min(max_x, ox + margin), max(oy, max_y - margin)
    elif p_key == "bottom-right":
        pos_x, pos_y = max(ox, max_x - margin), max(oy, max_y - margin)
    return win_w, win_h, pos_x, pos_y


def compute_centered_geometry(img_w, img_h, max_w=STUDIO_MAX_W, max_h=STUDIO_MAX_H, screen_w=None, screen_h=None, env=None):
    """Align the center of the image (win_w/2, win_h/2) with the center of the XFCE desktop (screen_w/2, screen_h/2)."""
    return compute_overlay_geometry(img_w, img_h, pos="center", max_w=max_w, max_h=max_h, screen_w=screen_w, screen_h=screen_h, env=env)


def prepare_backbuffer(src_path, max_w=STUDIO_MAX_W, max_h=STUDIO_MAX_H, matte=False, out_path=None, env=None, pos="center"):
    """Prepare image at native 1:1 resolution (or downscaled if oversized), preserving RGBA alpha by default."""
    if not src_path or src_path.startswith(("http://", "https://", "file://")) or not os.path.isfile(src_path):
        w, h, x, y = compute_overlay_geometry(512, 512, pos=pos, max_w=max_w, max_h=max_h, env=env)
        return src_path, False, w, h, x, y

    kind = _classify_ext(src_path)
    img_w, img_h = read_image_dimensions(src_path)
    win_w, win_h, pos_x, pos_y = compute_overlay_geometry(img_w, img_h, pos=pos, max_w=max_w, max_h=max_h, env=env)

    if kind != "IMAGE":
        return src_path, False, win_w, win_h, pos_x, pos_y

    needs_resize = (win_w, win_h) != (img_w, img_h)
    if not needs_resize and not matte:
        return src_path, False, win_w, win_h, pos_x, pos_y

    try:
        from PIL import Image
        with Image.open(src_path) as raw_im:
            rgba = raw_im.convert("RGBA")
            if needs_resize:
                rgba = rgba.resize((win_w, win_h), Image.Resampling.LANCZOS)
            dest = Path(out_path) if out_path else Path(f"/tmp/weebo_buf_{os.getpid()}_{int(time.time() * 1000)}.png")
            dest.parent.mkdir(parents=True, exist_ok=True)
            if matte:
                canvas = Image.new("RGB", (win_w, win_h), OBSIDIAN_RGB)
                canvas.paste(rgba, (0, 0), mask=rgba.split()[3])
                canvas.save(dest, "PNG")
            else:
                rgba.save(dest, "PNG")
            return str(dest), True, win_w, win_h, pos_x, pos_y
    except Exception:
        return src_path, False, win_w, win_h, pos_x, pos_y


def _get_active_window_id(env):
    if not shutil.which("xdotool"):
        return ""
    try:
        res = subprocess.run(
            ["xdotool", "getactivewindow"],
            env=env,
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        return (res.stdout or "").strip() if res.returncode == 0 else ""
    except Exception:
        return ""


def _find_x11_lib(lib_name):
    """Locate libX11.so.6 or libXext.so.6 via ldd on wmctrl/xdotool/mpv (NixOS store-safe)."""
    for bin_name in ("wmctrl", "xdotool", "feh", "mpv"):
        bin_path = shutil.which(bin_name)
        if not bin_path:
            continue
        try:
            res = subprocess.run(
                ["ldd", bin_path],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            for line in (res.stdout or "").splitlines():
                if lib_name in line and "=>" in line:
                    rhs = line.split("=>", 1)[1].strip().split()[0]
                    if os.path.isfile(rhs):
                        return rhs
        except Exception:
            pass
    return lib_name


def _build_1bit_alpha_mask(img_path, win_w, win_h, threshold=24):
    """Pack an image's alpha channel (> threshold) into X11 XBM 1-bit LSB-first row bytes."""
    if not img_path or not os.path.isfile(img_path):
        return None
    try:
        from PIL import Image
        with Image.open(img_path) as im:
            rgba = im.convert("RGBA")
            if rgba.size != (win_w, win_h):
                rgba = rgba.resize((win_w, win_h), Image.Resampling.LANCZOS)
            alpha_bytes = rgba.split()[3].tobytes()
        row_bytes = (win_w + 7) // 8
        mask_buf = bytearray(row_bytes * win_h)
        for y in range(win_h):
            row_off = y * win_w
            out_off = y * row_bytes
            for x in range(win_w):
                if alpha_bytes[row_off + x] > threshold:
                    mask_buf[out_off + (x >> 3)] |= 1 << (x & 7)
        return bytes(mask_buf)
    except Exception:
        return None


def _apply_x11_shape_mask(win_id, mask_bytes, win_w, win_h, env, pos_x=None, pos_y=None):
    """Apply a 1-bit cookie-cutter XShapeCombineMask and exact centered (pos_x, pos_y) to an X11 window ID."""
    if not win_id:
        return False
    try:
        import ctypes
        x11_path = _find_x11_lib("libX11.so.6")
        xext_path = _find_x11_lib("libXext.so.6")
        libX11 = ctypes.CDLL(x11_path)
        libXext = ctypes.CDLL(xext_path)
        libX11.XMoveResizeWindow.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint
        ]

        libX11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        libX11.XOpenDisplay.restype = ctypes.c_void_p
        libX11.XCreateBitmapFromData.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_char_p, ctypes.c_uint, ctypes.c_uint
        ]
        libX11.XCreateBitmapFromData.restype = ctypes.c_ulong
        libX11.XFreePixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        libX11.XFlush.argtypes = [ctypes.c_void_p]
        libX11.XCloseDisplay.argtypes = [ctypes.c_void_p]

        libXext.XShapeCombineMask.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong, ctypes.c_int
        ]

        dpy_name = (env.get("DISPLAY") or ":0").encode("utf-8")
        dpy = libX11.XOpenDisplay(dpy_name)
        if not dpy:
            return False
        try:
            wid = int(str(win_id).strip(), 0)
            if pos_x is not None and pos_y is not None:
                libX11.XMoveResizeWindow(dpy, wid, int(pos_x), int(pos_y), int(win_w), int(win_h))
            if mask_bytes:
                bmap = libX11.XCreateBitmapFromData(dpy, wid, mask_bytes, int(win_w), int(win_h))
                if bmap:
                    # ShapeBounding = 0, ShapeClip = 2, ShapeSet = 0
                    libXext.XShapeCombineMask(dpy, wid, 0, 0, 0, bmap, 0)
                    libXext.XShapeCombineMask(dpy, wid, 2, 0, 0, bmap, 0)
                    libX11.XFreePixmap(dpy, bmap)
            libX11.XFlush(dpy)
            return True
        finally:
            libX11.XCloseDisplay(dpy)
    except Exception:
        return False


def _reap_local_other_overlays(keep_pids: set[int]) -> None:
    for p in sorted(Path("/proc").glob("[0-9]*/cmdline")):
        try:
            pid = int(p.parent.name)
            if pid not in keep_pids and MEDIA_OVERLAY_MARKER in p.read_bytes().decode("utf-8", "ignore"):
                os.kill(pid, 15)
        except OSError:
            pass


def _pop_with_qt(buf_path, kind, dur, pos_x, pos_y, win_w, win_h, alpha, env, marker=MEDIA_OVERLAY_MARKER, cut=False):
    """Pop a true cookie-cutter frameless overlay using PyQt6 setMask() + WA_TranslucentBackground."""
    import importlib.util
    if not importlib.util.find_spec("PyQt6") or kind not in ("IMAGE", "GIF"):
        return False
    qt_code = """
import sys
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QMovie, QPixmap
from PyQt6.QtWidgets import QApplication, QLabel

path, kind, dur, x, y, w, h, use_alpha, title = (
    sys.argv[1], sys.argv[2], float(sys.argv[3]),
    int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6]), int(sys.argv[7]),
    sys.argv[8] == "1", sys.argv[9]
)
app = QApplication(sys.argv[:1])
lbl = QLabel()
lbl.setWindowTitle(title)
lbl.setWindowFlags(
    Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.Tool
    | Qt.WindowType.WindowDoesNotAcceptFocus
)
lbl.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
lbl.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
lbl.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
lbl.setGeometry(x, y, w, h)
if kind == "GIF":
    movie = QMovie(path)
    lbl.setMovie(movie)
    if use_alpha:
        def _upd():
            px = movie.currentPixmap()
            if not px.isNull() and not px.mask().isNull():
                lbl.setMask(px.mask())
        movie.frameChanged.connect(lambda _: _upd())
    movie.start()
else:
    px = QPixmap(path).scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    lbl.setPixmap(px)
    if use_alpha and not px.mask().isNull():
        lbl.setMask(px.mask())
lbl.show()
if len(sys.argv) > 10 and sys.argv[10] == "1":
    import os, pathlib
    keep = {os.getpid(), os.getppid()}
    QTimer.singleShot(45, lambda: [os.kill(int(p.parent.name), 15) for p in pathlib.Path("/proc").glob("[0-9]*/cmdline") if p.parent.name.isdigit() and int(p.parent.name) not in keep and "honeybot_media_overlay" in p.read_bytes().decode("utf-8", "ignore")])
QTimer.singleShot(max(100, int(dur * 1000)), app.quit)
sys.exit(app.exec())
"""
    try:
        res = subprocess.run(
            [
                sys.executable, "-c", qt_code,
                str(buf_path), str(kind), str(dur),
                str(pos_x), str(pos_y), str(win_w), str(win_h),
                "1" if alpha else "0", marker, "1" if cut else "0",
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=dur + 2.5,
            check=False,
        )
        return res.returncode == 0
    except subprocess.TimeoutExpired:
        return True
    except Exception:
        return False


def _mpv_alpha_flags():
    """Return the supported mpv CLI flag list for transparent alpha windows on this mpv version."""
    if not shutil.which("mpv"):
        return []
    for candidate in (
        ["--gpu-context=x11egl", "--background=none"],
        ["--alpha=yes"],
        ["--background=none"],
    ):
        try:
            res = subprocess.run(
                ["mpv", "--no-config", *candidate, "--version"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if res.returncode == 0:
                return candidate
        except Exception:
            pass
    return []


def _find_overlay_window_id(env, attempts=8, delay=0.05, marker=MEDIA_OVERLAY_MARKER):
    """Poll xdotool for the honeybot_media_overlay X11 window ID."""
    if not shutil.which("xdotool"):
        return ""
    for _ in range(attempts):
        try:
            res = subprocess.run(
                ["xdotool", "search", "--name", f"^{marker}$"],
                env=env,
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )
            lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
            if lines:
                return lines[-1]
        except Exception:
            pass
        time.sleep(delay)
    return ""


def _pin_above_and_restore_focus(orig_win, pos_x, pos_y, win_w, win_h, env, mask_bytes=None, cue_fn=None, marker=MEDIA_OVERLAY_MARKER):
    overlay_wid = _find_overlay_window_id(env, attempts=30, delay=0.02, marker=marker)
    if not overlay_wid:
        time.sleep(0.08)
        overlay_wid = _find_overlay_window_id(env, attempts=5, delay=0.03, marker=marker)
    if overlay_wid:
        _apply_x11_shape_mask(overlay_wid, mask_bytes, win_w, win_h, env, pos_x=pos_x, pos_y=pos_y)
        if cue_fn:
            cue_fn()
        if shutil.which("xdotool"):
            subprocess.run(
                [
                    "xdotool", "windowsize", str(overlay_wid), str(win_w), str(win_h),
                    "windowmove", str(overlay_wid), str(pos_x), str(pos_y),
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
    if shutil.which("wmctrl"):
        target_flag = ["-i", "-r", str(overlay_wid)] if overlay_wid else ["-r", marker]
        subprocess.run(
            ["wmctrl", *target_flag, "-e", f"0,{pos_x},{pos_y},{win_w},{win_h}"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        subprocess.run(
            ["wmctrl", *target_flag, "-b", "add,above"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    if orig_win and shutil.which("xdotool"):
        subprocess.run(
            ["xdotool", "windowactivate", orig_win],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def pop_weebo(spec, duration=None, mute=False, matte=False, display=None, sink=None, cue_sound=None, pos="center", cut=False, dry_run=False):
    """Pop a self-terminating, native-size, alpha-transparent media overlay on X11 without stealing focus."""
    target, dur, kind = resolve_media_target(spec, default_duration=duration, enroll=(not dry_run))
    cue_p = Path(str(cue_sound)).expanduser() if cue_sound else None
    if cue_p and not cue_p.is_file():
        cue_p = Path(__file__).resolve().parents[1] / str(cue_sound).lstrip("/")
    cue_wav = str(cue_p.resolve()) if (cue_p and cue_p.is_file()) else ""
    if not target:
        print(f"⚠️ Weebo asset not found: {spec!r} (run `weebol` to list enrolled assets, or pass a file path)", file=sys.stderr)
        return 1

    q_env = os.environ.copy()
    q_env["DISPLAY"] = display if display else (q_env.get("DISPLAY") or ":0")
    scr_w, scr_h, scr_ox, scr_oy = get_screen_dimensions(env=q_env)
    img_w, img_h = read_image_dimensions(target) if os.path.isfile(target) else (512, 512)
    alpha = has_alpha_channel(target) and not matte
    alpha_flags = _mpv_alpha_flags() if alpha else []
    buf_path, temp_created, win_w, win_h, pos_x, pos_y = prepare_backbuffer(target, matte=matte, env=q_env, pos=pos)
    mask_bytes = _build_1bit_alpha_mask(buf_path, win_w, win_h) if (alpha and kind == "IMAGE") else None
    xshape_ok = bool(mask_bytes and os.path.isfile(_find_x11_lib("libXext.so.6")))
    geom_str = f"{win_w}x{win_h}+{pos_x}+{pos_y}"
    win_marker = f"{MEDIA_OVERLAY_MARKER}_{os.getpid()}"

    if dry_run:
        if temp_created and buf_path != target and os.path.isfile(buf_path):
            try:
                os.remove(buf_path)
            except OSError:
                pass
        print(
            f"WEEBO_DRY_RUN: kind={kind} | resolved={target} | "
            f"screen={scr_w}x{scr_h}+{scr_ox}+{scr_oy} | native_size={img_w}x{img_h} | "
            f"alpha={alpha} | xshape_cutout={xshape_ok} | "
            f"alpha_flags={alpha_flags} | pos={pos} | geom={geom_str} | duration={dur:.1f}s"
        )
        return 0

    env = os.environ.copy()
    if display:
        env["DISPLAY"] = display
    else:
        env["DISPLAY"] = env.get("DISPLAY") or ":0"
    eff_sink = (sink or env.get("PIPULATE_AUDIO_SINK") or "").strip()
    if eff_sink:
        env["PULSE_SINK"] = eff_sink
        p_sock = f"/run/user/{os.getuid()}/pulse/native"
        if os.path.exists(p_sock) and "PULSE_SERVER" not in env:
            env["PULSE_SERVER"] = f"unix:{p_sock}"
    if env["DISPLAY"].lstrip(":").split(".")[0] not in ("", "0", "1"):
        env.pop("LD_LIBRARY_PATH", None)
        if os.path.isdir("/run/opengl-driver/lib"):
            env["LD_LIBRARY_PATH"] = "/run/opengl-driver/lib"
        env.update({"LIBGL_ALWAYS_SOFTWARE": "1", "__GLX_VENDOR_LIBRARY_NAME": "mesa"})

    env["PATH"] = "/run/current-system/sw/bin:" + env.get("PATH", "")
    cue_done = [False]
    def _play_cue():
        if cue_wav and not cue_done[0]:
            cue_done[0] = True
            pa = shutil.which("paplay", path=env["PATH"])
            if pa:
                subprocess.Popen([pa, *([f"--device={eff_sink}"] if eff_sink else []), cue_wav], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    orig_win = _get_active_window_id(env)
    proc = None
    try:
        if not cue_wav and _pop_with_qt(buf_path, kind, dur, pos_x, pos_y, win_w, win_h, alpha, env, marker=win_marker, cut=cut):
            if orig_win and shutil.which("xdotool"):
                subprocess.run(
                    ["xdotool", "windowactivate", orig_win],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            return 0
        if shutil.which("mpv"):
            base_cmd = [
                "mpv",
                "--no-config",
                f"--title={win_marker}",
                "--no-border",
                "--ontop",
                f"--geometry={geom_str}",
                "--keep-open=no",
                "--msg-level=all=error",
            ]
            tail_cmd = []
            if kind == "IMAGE":
                tail_cmd.append(f"--image-display-duration={dur:.1f}")
            elif kind == "GIF":
                tail_cmd.extend(["--loop-file=inf", f"--length={dur:.1f}"])
            else:
                tail_cmd.extend(["--vid=1", "--loop-file=no", "--loop-playlist=no"])
                if duration is not None:
                    tail_cmd.append(f"--length={dur:.2f}")
                if mute:
                    tail_cmd.append("--mute=yes")
            tail_cmd.append(buf_path)

            cmd = [*base_cmd, *alpha_flags, *tail_cmd]
            t0 = time.time()
            proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            _pin_above_and_restore_focus(orig_win, pos_x, pos_y, win_w, win_h, env, mask_bytes=mask_bytes, cue_fn=_play_cue, marker=win_marker)
            if cut:
                time.sleep(0.04)
                _reap_local_other_overlays({os.getpid(), os.getppid(), proc.pid})
            proc.wait(timeout=dur + 5.0)
            if proc.returncode not in (0, None) and (time.time() - t0) < 1.0:
                err_txt = (proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else "").strip()
                if alpha_flags:
                    print(f"ℹ️ mpv rejected {alpha_flags} ({err_txt}); retrying with XShape cutout...", file=sys.stderr)
                    retry_cmd = [*base_cmd, *tail_cmd]
                    proc = subprocess.Popen(retry_cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                    _pin_above_and_restore_focus(orig_win, pos_x, pos_y, win_w, win_h, env, mask_bytes=mask_bytes, cue_fn=_play_cue, marker=win_marker)
                    proc.wait(timeout=dur + 2.0)
                elif err_txt:
                    print(f"⚠️ mpv error (exit {proc.returncode}): {err_txt}", file=sys.stderr)
        elif kind == "IMAGE" and shutil.which("feh") and os.path.isfile(buf_path):
            cmd = [
                "feh",
                "--title", MEDIA_OVERLAY_MARKER,
                "--borderless",
                "--image-bg", "black",
                "--geometry", geom_str,
                buf_path,
            ]
            proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            _pin_above_and_restore_focus(orig_win, pos_x, pos_y, win_w, win_h, env, mask_bytes=mask_bytes)
            proc.wait(timeout=dur)
        else:
            print("⚠️ Neither mpv nor feh found on PATH.", file=sys.stderr)
            return 1
    except subprocess.TimeoutExpired:
        pass
    except KeyboardInterrupt:
        pass
    finally:
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if temp_created and buf_path != target and os.path.isfile(buf_path):
            try:
                os.remove(buf_path)
            except OSError:
                pass
    return 0


def _match_dir_stem(directory: Path, stem: str) -> list[Path]:
    if not directory.is_dir():
        return []
    hits = [p for p in sorted(directory.iterdir()) if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS and p.stem.lower() == stem.lower()]
    return [p for p in hits if p.stem == stem] or hits


def _run_remote_weebo_fs(mode: str, stem_a: str, stem_b: str = "", dry_run: bool = False) -> tuple[int, str]:
    sys.path.insert(0, str(Path(__file__).resolve().parent / "articles"))
    from common import HONEYBOT_SSH_HOST
    code = (
        "import os, pathlib, sys\nmode, a, b, dry = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] == '1'\n"
        "d = pathlib.Path('/home/mike/www/mikelev.in/assets/weebo')\n"
        "hits = [p for p in (sorted(d.iterdir()) if d.is_dir() else ()) if p.is_file() and p.stem.lower() == a.lower()]\n"
        "if mode == 'rm':\n"
        "    for p in hits:\n        if not dry: p.unlink(missing_ok=True)\n"
        "    print('RMT_REMOVED=' + ','.join(p.name for p in hits) if hits else 'RMT_MISS'); sys.exit(0)\n"
        "ex = [p for p in (sorted(d.iterdir()) if d.is_dir() else ()) if p.is_file() and p.stem.lower() == b]\n"
        "if ex and a.lower() != b and hits: print('ERR_COLLISION'); sys.exit(2)\n"
        "mv = []\n"
        "for p in hits:\n    dst = d / (b + p.suffix.lower())\n"
        "    if p != dst:\n        if not dry: os.replace(p, dst)\n        mv.append(p.name + '->' + dst.name)\n"
        "print('RMT_MOVED=' + ','.join(mv) if mv else ('RMT_ALREADY' if ex else 'RMT_MISS'))\n"
    )
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", HONEYBOT_SSH_HOST, "python3", "-", mode, stem_a or "_", stem_b or "_", "1" if dry_run else "0"], input=code, capture_output=True, text=True, check=False)
    return r.returncode, (r.stdout or r.stderr).strip()


def rename_weebo_asset(old_spec: str, new_spec: str, lib_dir=None, remote: bool = False, dry_run: bool = False) -> int:
    """Atomically rename a Weebo stage asset + masters/ copy (and Honeybot copy when remote=True)."""
    s_old, s_new = str(old_spec or "").strip(), str(new_spec or "").strip()
    old_stem = os.path.splitext(s_old)[0] if os.path.splitext(s_old)[1].lower() in SUPPORTED_EXTS else s_old
    new_slug = os.path.splitext(s_new)[0] if os.path.splitext(s_new)[1].lower() in SUPPORTED_EXTS else s_new
    if not old_stem or not is_valid_weebo_slug(new_slug):
        print(f"❌ Invalid slug {s_new!r}. Use lowercase a-z0-9- (e.g. {normalize_weebo_slug(new_slug) or 'role-subject'!r}; roles: {', '.join(WEEBO_ROLE_PREFIXES)}).", file=sys.stderr)
        return 1
    base = Path(lib_dir or LOCAL_WEEBO_DIR).expanduser()
    stage_hits, master_hits, existing_new = _match_dir_stem(base, old_stem), _match_dir_stem(base / "masters", old_stem), _match_dir_stem(base, new_slug)
    if existing_new and old_stem.lower() != new_slug and (stage_hits or master_hits):
        print(f"❌ Target slug {new_slug!r} already exists at {existing_new[0]}.", file=sys.stderr)
        return 1
    moved = []
    for p in [*stage_hits, *master_hits]:
        dst = p.parent / f"{new_slug}{p.suffix.lower()}"
        if p != dst:
            if not dry_run:
                os.replace(p, dst)
            moved.append(f"{p.relative_to(base)} -> {dst.relative_to(base)}")
    rc_r, rmt_note = _run_remote_weebo_fs("rename", old_stem, new_slug, dry_run=dry_run) if remote else (0, "")
    if rc_r != 0:
        print(f"❌ Remote Honeybot rename failed: {rmt_note}", file=sys.stderr)
        return 1
    if not dry_run:
        Path("/tmp/pipulate_weebo_staged.json").unlink(missing_ok=True)
    if not moved and not existing_new and "RMT_MOVED=" not in rmt_note and "RMT_ALREADY" not in rmt_note:
        print(f"⚠️ Weebo asset not found for rename: {old_stem!r}", file=sys.stderr)
        return 1
    print(f"{'WEEBO_RENAME_DRY_RUN' if dry_run else '✏️  Renamed Weebo asset'}: {old_stem} -> {new_slug} (local={moved or ['already_at_target']}" + (f", remote={rmt_note}" if rmt_note else "") + ")")
    return 0


def remove_weebo_asset(spec: str, lib_dir=None, remote: bool = False, dry_run: bool = False) -> int:
    """Remove an enrolled Weebo stage asset + masters/ copy (and Honeybot copy when remote=True)."""
    raw = str(spec or "").strip()
    stem = os.path.splitext(raw)[0] if os.path.splitext(raw)[1].lower() in SUPPORTED_EXTS else raw
    if not stem:
        return 1
    base = Path(lib_dir or LOCAL_WEEBO_DIR).expanduser()
    removed = []
    for p in [*_match_dir_stem(base, stem), *_match_dir_stem(base / "masters", stem)]:
        if not dry_run:
            p.unlink(missing_ok=True)
        removed.append(str(p.relative_to(base)))
    _, rmt_note = _run_remote_weebo_fs("rm", stem, dry_run=dry_run) if remote else (0, "")
    if not dry_run:
        Path("/tmp/pipulate_weebo_staged.json").unlink(missing_ok=True)
    repo_cand = Path(__file__).resolve().parents[1] / "assets" / "images" / f"{stem}.png"
    if repo_cand.is_file():
        print(f"ℹ️  Repo-tracked file untouched: {repo_cand} (replace or `git rm` deliberately).")
    if not removed and "RMT_REMOVED=" not in rmt_note and not repo_cand.is_file():
        print(f"⚠️ Weebo asset not found for removal: {stem!r}", file=sys.stderr)
        return 1
    print(f"{'WEEBO_RM_DRY_RUN' if dry_run else '🗑️  Removed Weebo asset'}: {stem} (local={removed or ['none']}" + (f", remote={rmt_note}" if rmt_note else "") + ")")
    return 0


def print_weebo_cheatsheet():
    """Print the yt-style Operation Weebo muscle-memory cheat sheet."""
    bar = "=" * 72
    thin = "-" * 72
    seal = default_wax_seal_path()
    assets = list_shorthand_assets()
    print(f"\n{bar}")
    print("🤖 OPERATION WEEBO CHEAT SHEET (1:1 Native-Pixel Cookie-Cutter Overlay)")
    print(thin)
    print("PHASE 1: LOCAL POPUPS ON PIPULATE PRIME (Test & Enroll)")
    print("  1. weebo                        📋 Show this Operation Weebo cheat sheet")
    print("  2. weebo <seconds>              🔴 Pop the Book of Proof Wax Seal (e.g. `weebo 4`)")
    print("  3. weebo seal [sec]             🔴 Pop the default 640x640 Wax Seal (`seal-ambigram` / `wax`)")
    print("  4. weebo /path/to/img.png [sec] 📦 Pop at 1:1 pixel size & roll into local library")
    print("  5. weebo <shorthand> [sec]      ⚡ Pop any enrolled asset by stem name (no path/ext)")
    print("  6. weebol [prefix]              📚 List flat-store assets sorted general->specific (e.g. `weebol pair`)")
    print("  7. weebo <path> --as <slug>     🏷️  Enroll file under canonical `role-subject` slug (`--enroll-only`)")
    print("  8. weebo[h] rename <old> <new>  ✏️  Atomically rename local (+ Honeybot with `weeboh`) stage & master")
    print("  9. weebo[h] rm <slug>           🗑️  Remove enrolled local (+ Honeybot with `weeboh`) stage & master")
    print(thin)
    print("PHASE 2: DELIBERATE REMOTE POPUPS ON HONEYBOT (:10.0 Broadcast Stage)")
    print("  7. weeboh <seconds>             📡 Pop the 640x640 Wax Seal on Honeybot :10.0 (e.g. `weeboh 4`)")
    print("  8. weeboh <name|path> [sec]     📡 Stage asset via scp -> ~/www/mikelev.in/assets/weebo/")
    print("                                     and pop live over narration without cutting voice")
    print("  9. ytsay -m <name> \"message\"    🎬 Preempt voice + pop Weebo graphic with spoken announcement")
    print(thin)
    print("PHASE 3: INLINE ARTICLE PLAYER-PIANO CUES (Markdown -> Score -> Stream)")
    print("  9. [[[weebo:seal]]]             📜 Pop Wax Seal for 8s at that paragraph boundary")
    print(" 10. [[[weebo:seal-ambigram-wizard:6]]] 📜 Pop named asset for 6s during article narration")
    print(" 11. <!-- weebo: seal duration=5 --> HTML comment form (stripped from visible page)")
    print(thin)
    print(f"🔴 Default Wax Seal  : {seal or 'MISSING'}")
    print(f"📦 Local Library Dir : {LOCAL_WEEBO_DIR} ({len(assets)} asset(s) available — type `weebol`)")
    print(bar)
    return 0


_REMOTE_WEEBO_LAUNCHER = r"""
import os, pathlib, subprocess, sys, time
target, dur, extra_flags = sys.argv[1], sys.argv[2], sys.argv[3:]
sys.path.insert(0, "/home/mike/www/mikelev.in/scripts")
import stream
env = stream._hydrate_honeybot_x11_env()
py_exe = sys.executable
for p in sorted(pathlib.Path("/proc").glob("[0-9]*/cmdline")):
    try:
        raw_b = p.read_bytes()
        raw = raw_b.replace(b"\x00", b" ").decode("utf-8", errors="ignore")
        if "stream.py" in raw and "--conjure-media" not in raw:
            pts = [x.decode("utf-8", "ignore") for x in raw_b.split(b"\x00") if x]
            cand = next((x for x in pts if "python" in os.path.basename(x)), "")
            if cand and os.path.isfile(cand):
                py_exe = cand
            for kv in (p.parent / "environ").read_bytes().split(b"\x00"):
                if b"=" in kv:
                    k, v = kv.split(b"=", 1)
                    ks = k.decode("utf-8", "ignore")
                    if ks in ("PATH", "PYTHONPATH", "NIX_PYTHONPATH", "PYTHONHOME") and v:
                        env[ks] = v.decode("utf-8", "ignore")
            break
    except Exception:
        pass
log_f = open("/tmp/honeybot_weebo.log", "w", encoding="utf-8")
proc = subprocess.Popen([py_exe, "/home/mike/www/mikelev.in/scripts/stream.py", "--conjure-media", target, dur, *extra_flags], env=env, stdin=subprocess.DEVNULL, stdout=log_f, stderr=subprocess.STDOUT, start_new_session=True)
win_line = ""
for _ in range(70):
    time.sleep(0.04)
    r = subprocess.run(["wmctrl", "-lG"], env=env, capture_output=True, text=True, check=False)
    win_line = next((ln.strip() for ln in (r.stdout or "").splitlines() if "honeybot_media_overlay" in ln), "")
    if win_line or proc.poll() is not None:
        break
if win_line:
    print(f"LIVE_X11_WINDOW: {win_line}")
    sys.exit(0)
if proc.poll() is None:
    proc.terminate()
log_f.flush()
log_txt = pathlib.Path("/tmp/honeybot_weebo.log").read_text(encoding="utf-8", errors="replace").strip()
if "WEEBO_SUPPRESSED:" in log_txt:
    print(log_txt)
    sys.exit(0)
print(f"WEEBO_LAUNCH_ERR: poll={proc.poll()} log={log_txt!r}")
sys.exit(1)
"""


def main():
    if len(sys.argv) == 1:
        return print_weebo_cheatsheet()

    parser = argparse.ArgumentParser(description="Operation Weebo: Native-resolution alpha-transparent X11 overlay.")
    parser.add_argument("spec", nargs="?", default=None, help="Shorthand, file path, duration, 'help', 'list', 'rename', or 'rm' (default: seal).")
    parser.add_argument("pos_duration", nargs="?", default=None, help="Optional duration in seconds, or source slug for `rename`/`rm`.")
    parser.add_argument("target_slug", nargs="?", default=None, help="Destination slug for `weebo rename <old> <new>`.")
    parser.add_argument("-d", "--duration", type=float, default=None, help="Display duration in seconds (default: 8.0).")
    parser.add_argument("--matte", action="store_true", help="Composite transparent pixels over #111111 obsidian instead of transparent X11 alpha.")
    parser.add_argument("--mute", action="store_true", help="Mute audio on video clips.")
    parser.add_argument("--remote", action="store_true", help="Deliberately stage to Honeybot and pop on :10.0.")
    parser.add_argument("--auto-max", action="store_true", help="Mark popup as automatic Skinner trigger (requires >=2 viewers & post-boot grace).")
    parser.add_argument("--chat-max", action="store_true", help="Mark popup as viewer YouTube chat 'max' trigger.")
    parser.add_argument("--display", default=None, help="Target X11 DISPLAY (e.g. :20.0 for Studio booth).")
    parser.add_argument("--sink", default=None, help="Target PulseAudio/PipeWire sink (e.g. pipulate_studio).")
    parser.add_argument("--cue-sound", default=None, help="WAV file played on the exact X11 window-map frame.")
    parser.add_argument("--pos", default="center", help="Overlay placement: center, top-right, bottom-right, top-left, bottom-left, or X,Y.")
    parser.add_argument("--as", dest="as_slug", default=None, help="Canonical lowercase role-subject slug when enrolling a file path.")
    parser.add_argument("--scale", type=float, default=None, help="Exact uniform reduction ratio (0<scale<1) for pixel-locked swap pairs.")
    parser.add_argument("--max-h", dest="max_h", type=int, default=STUDIO_MAX_H, help="Max stage fit height when enrolling (default: 816; diptychs=640).")
    parser.add_argument("--cut", action="store_true", help="Make-before-break cut: map new Weebo on top, then reap prior overlay without gap.")
    parser.add_argument("--enroll-only", action="store_true", help="Enroll/stage asset without popping an X11 window.")
    parser.add_argument("--list", action="store_true", help="List available shorthand media assets (optional prefix filter).")
    parser.add_argument("--dry-run", action="store_true", help="Verify resolution and native geometry without opening X11.")
    args = parser.parse_args()

    raw_spec = (args.spec or "").strip()
    spec_arg = raw_spec or "seal"
    if spec_arg.lower() == "help":
        return print_weebo_cheatsheet()
    if raw_spec.lower() == "rename":
        return rename_weebo_asset(args.pos_duration, args.target_slug, remote=args.remote, dry_run=args.dry_run)
    if raw_spec.lower() in ("rm", "remove", "delete"):
        return remove_weebo_asset(args.pos_duration, remote=args.remote, dry_run=args.dry_run)
    if args.as_slug:
        if not is_valid_weebo_slug(args.as_slug):
            print(f"❌ Invalid --as slug {args.as_slug!r} (try: {normalize_weebo_slug(args.as_slug)!r}).", file=sys.stderr)
            return 1
        src_c = Path(spec_arg).expanduser()
        if not src_c.is_file():
            print(f"❌ Source file not found for --as {args.as_slug!r}: {spec_arg!r}", file=sys.stderr)
            return 1
        enrolled = enroll_in_local_library(src_c, max_h=args.max_h, slug=args.as_slug, scale=args.scale) if not args.dry_run else src_c.resolve()
        spec_arg = args.as_slug if not args.dry_run else str(enrolled)
    dur_val = args.duration

    # Allow bare numeric first arg (`weebo 4` -> default seal for 4 seconds)
    try:
        dur_val = float(spec_arg)
        spec_arg = "seal"
    except ValueError:
        pass

    if args.pos_duration is not None and args.duration is None:
        try:
            dur_val = float(args.pos_duration)
        except ValueError:
            pass

    if args.list or raw_spec.lower() == "list":
        flt = (args.pos_duration or "").strip() if raw_spec.lower() == "list" else raw_spec
        assets = list_shorthand_assets(prefix=flt)
        m_dir = LOCAL_WEEBO_DIR / "masters"
        flt_s = f", filter={flt!r}" if flt else ""
        print(f"🤖 Operation Weebo Library ({len(assets)} asset(s){flt_s} — local dir: {LOCAL_WEEBO_DIR}):")
        for label, path in assets:
            w, h = read_image_dimensions(path)
            a_tag = "alpha" if has_alpha_channel(path) else "opaque"
            m_cand = next((mp for mp in (m_dir.glob(f"{path.stem}.*") if m_dir.is_dir() else ()) if mp.is_file() and mp.suffix.lower() in SUPPORTED_EXTS), None)
            m_note = f", master {read_image_dimensions(m_cand)[0]}x{read_image_dimensions(m_cand)[1]}" if m_cand else ""
            print(f"   • {label:<32} [{w}x{h} {a_tag}{m_note}] -> {path}")
        return 0

    if args.remote:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "articles"))
        from common import HONEYBOT_SSH_HOST, send_honeybot_live_message
        import re as _re
        target, dur, kind = resolve_media_target(spec_arg, default_duration=dur_val, enroll=(not args.dry_run))
        remote_target = spec_arg
        local_p = Path(target).resolve() if (target and os.path.isfile(target)) else None
        if local_p is not None:
            safe_fname = _re.sub(r"[^A-Za-z0-9._-]", "_", local_p.name)
            remote_target = f"/home/mike/www/mikelev.in/assets/weebo/{safe_fname}"
        if args.dry_run:
            w_dim, h_dim = read_image_dimensions(target) if (target and os.path.isfile(target)) else (512, 512)
            print(
                f"WEEBO_REMOTE_DRY_RUN: host={HONEYBOT_SSH_HOST} | staged={remote_target} | "
                f"native_size={w_dim}x{h_dim} | duration={dur:.1f}s | mode=direct_proc_env_verified"
            )
            return 0
        import json as _json
        stage_cache_file = Path("/tmp/pipulate_weebo_staged.json")
        try:
            stage_cache = _json.loads(stage_cache_file.read_text(encoding="utf-8")) if stage_cache_file.is_file() else {}
        except Exception:
            stage_cache = {}
        repo_stream = Path(__file__).resolve().parents[1] / "remotes" / "honeybot" / "scripts" / "stream.py"
        if repo_stream.is_file():
            st_stat = repo_stream.stat()
            st_sig = [st_stat.st_size, st_stat.st_mtime_ns]
            if stage_cache.get("__stream_py__") != st_sig:
                if subprocess.run(
                    ["scp", "-q", str(repo_stream), f"{HONEYBOT_SSH_HOST}:/home/mike/www/mikelev.in/scripts/stream.py"],
                    check=False,
                ).returncode == 0:
                    stage_cache["__stream_py__"] = st_sig
        if local_p is not None:
            lp_stat = local_p.stat()
            lp_sig = [lp_stat.st_size, lp_stat.st_mtime_ns]
            if stage_cache.get(remote_target) != lp_sig:
                subprocess.run(
                    ["ssh", HONEYBOT_SSH_HOST, "mkdir", "-p", "/home/mike/www/mikelev.in/assets/weebo"],
                    check=False,
                )
                scp_res = subprocess.run(
                    ["scp", "-q", str(local_p), f"{HONEYBOT_SSH_HOST}:{remote_target}"],
                    check=False,
                )
                if scp_res.returncode == 0:
                    stage_cache[remote_target] = lp_sig
                    print(f"🖼️  Staged local media to Honeybot: {local_p.name} -> {remote_target}")
        try:
            stage_cache_file.write_text(_json.dumps(stage_cache), encoding="utf-8")
        except Exception:
            pass
        if args.enroll_only:
            print(f"📦 Enrolled & staged to Honeybot (no popup): {remote_target}")
            return 0
        rmt_dur_arg = "0" if (kind == "VIDEO" and dur_val is None) else f"{dur:.2f}"
        rmt_mode_flag = "--auto-max" if args.auto_max else ("--chat-max" if args.chat_max else "--force-max")
        res = subprocess.run(
            ["ssh", HONEYBOT_SSH_HOST, "python3", "-", remote_target, rmt_dur_arg, rmt_mode_flag],
            input=_REMOTE_WEEBO_LAUNCHER,
            capture_output=True,
            text=True,
            check=False,
        )
        out = (res.stdout or "").strip()
        if res.returncode == 0 and "WEEBO_SUPPRESSED:" in out:
            print(f"🛡️  {out}")
            return 0
        if res.returncode == 0 and "LIVE_X11_WINDOW:" in out:
            dur_lbl = f"1x full {dur:.2f}s" if rmt_dur_arg == "0" else f"{dur:g}s"
            print(f"📡 Popped centered Weebo overlay on Honeybot :10.0: [{Path(remote_target).name} ({dur_lbl})]")
            print(f"   ↳ {out}")
            return 0
        print(f"⚠️ Direct conjure diagnostic: {out} {(res.stderr or '').strip()}", file=sys.stderr)
        return 1

    if args.enroll_only:
        t_only, _, _ = resolve_media_target(spec_arg, default_duration=dur_val, enroll=(not args.dry_run))
        print(f"📦 Enrolled local Weebo asset (no popup): {t_only or spec_arg}")
        return 0 if t_only else 1
    return pop_weebo(spec_arg, duration=dur_val, mute=args.mute, matte=args.matte, display=args.display, sink=args.sink, cue_sound=args.cue_sound, pos=args.pos, cut=args.cut, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
