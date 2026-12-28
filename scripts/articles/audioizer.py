#!/usr/bin/env python3
"""Headless off-Git 3-Voice (Norma) & Unabridged (Ryan) MP3 + cues studio."""

import argparse
import hashlib
import io
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO_ROOT / "scripts/articles"), str(REPO_ROOT / "remotes/honeybot/scripts")]

import common  # noqa: E402
import content_loader  # noqa: E402
import good_reads_sieve  # noqa: E402
import terms  # noqa: E402

VOICE_DIR = Path.home() / ".local" / "share" / "piper_voices"
AUDIO_CACHE_DIR = Path.home() / ".cache" / "pipulate" / "good_reads_audio"
MP3_SR, MP3_BITRATE = 24000, "64k"
_HF_VOICE_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US"
CAST_SPECS = {"norma": ("en_US-amy-low.onnx", 16000), "mike": ("en_US-ryan-low.onnx", 19200), "shipmunk": ("en_US-amy-low.onnx", 22050), "ryan": ("en_US-ryan-low.onnx", 16000)}
_VOICES: dict[str, object] = {}
_EVENT_RE = re.compile(r"^\[\[(MEDIA|PATRONUS):([^:\]]+):([0-9.]+)\]\]$")
_HEADING_RE = re.compile(r"^\[\[HEADING:(.+?)\]\]$")
_NORMA_PRE_RE = re.compile(r"^(?:Norma|Narrator)\s*:\s*(.+)$", re.IGNORECASE)
_MIKE_PRE_RE = re.compile(r"^(?:Mike(?:\s+Levin|\s*[- ]\s*E)?|Me|Human|Operator)\s*:\s*(.+)$", re.IGNORECASE)
_AI_PRE_RE = re.compile(r"^(?:(?:Gemini|Claude|ChatGPT|OpenAI|Opus|Sonnet|Shipmunk|Chip)\b[^:]{0,45}|A\s*I|AI)\s*:\s*(.+)$", re.IGNORECASE)

def ensure_voice_model(model_name: str, voice_dir: Path = VOICE_DIR) -> Path:
    voice_dir.mkdir(parents=True, exist_ok=True)
    actor = "amy" if "amy" in model_name else "ryan"
    for fname in (model_name, f"{model_name}.json"):
        dest = voice_dir / fname
        if not (dest.is_file() and dest.stat().st_size > 0):
            print(f"📥 Downloading Piper voice artifact: {fname}...")
            tmp = dest.with_suffix(dest.suffix + ".part")
            with urllib.request.urlopen(f"{_HF_VOICE_BASE}/{actor}/low/{fname}?download=true", timeout=60) as resp:
                tmp.write_bytes(resp.read())
            tmp.replace(dest)
    return voice_dir / model_name

def _ensure_clean_piper_phonemizer(voice=None):
    """Strip espeak-ng IPA marks (e.g. U+0329 syllabic diacritic) absent from frozen ONNX phoneme_id_map."""
    logging.getLogger("piper").setLevel(logging.ERROR)
    cls = voice if isinstance(voice, type) else (type(voice) if voice is not None else None)
    if cls is None:
        try:
            from piper.voice import PiperVoice as cls
        except Exception:
            return voice
    orig = getattr(cls, "phonemize", None)
    if callable(orig) and not getattr(orig, "_pipulate_clean", False):
        def _clean_phonemize(self, text: str):
            id_map = getattr(getattr(self, "config", None), "phoneme_id_map", None)
            raw = orig(self, text)
            if not isinstance(id_map, dict):
                return raw
            allowed = frozenset(id_map.keys())
            return [[ph for ph in sent if ph in allowed] for sent in raw]
        _clean_phonemize._pipulate_clean = True
        cls.phonemize = _clean_phonemize
    return voice

def synthesize_s16le(model_name: str, text: str) -> bytes:
    model_p = ensure_voice_model(model_name)
    if model_name not in _VOICES:
        try:
            from piper.voice import PiperVoice
            _VOICES[model_name] = _ensure_clean_piper_phonemizer(
                PiperVoice.load(str(model_p), config_path=f"{model_p}.json")
            )
        except Exception:
            _VOICES[model_name] = None
    voice = _VOICES[model_name]
    if voice is not None:
        try:
            if hasattr(voice, "synthesize_stream_raw"):
                return b"".join(voice.synthesize_stream_raw(text))
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                (voice.synthesize_wav if hasattr(voice, "synthesize_wav") else voice.synthesize)(text, wf)
            with wave.open(io.BytesIO(buf.getvalue()), "rb") as rf:
                return rf.readframes(rf.getnframes())
        except Exception:
            _VOICES[model_name] = None
    piper_bin = str(vp) if (vp := REPO_ROOT / ".venv/bin/piper").is_file() else (shutil.which("piper") or "piper")
    with tempfile.NamedTemporaryFile(suffix=".wav") as tmp:
        subprocess.run([piper_bin, "--model", str(model_p), "--output_file", tmp.name], input=text.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        with wave.open(tmp.name, "rb") as rf:
            return rf.readframes(rf.getnframes())

def _chunk_text(text: str, max_chars: int = 520) -> list[str]:
    clean = " ".join((text or "").split()).strip()
    if len(clean) <= max_chars:
        return [clean] if re.search(r"[A-Za-z0-9]", clean) else []
    out, cur = [], ""
    for sent in re.split(r"(?<=[.!?])\s+", clean):
        if cur and len(cur) + 1 + len(sent) > max_chars:
            out.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip() if cur else sent
    if cur:
        out.append(cur)
    return [c for c in out if re.search(r"[A-Za-z0-9]", c)]

def build_script_plan(md_path: Path, posts_dir: Path, mode: str) -> tuple[str, str, list[tuple]]:
    meta, body = good_reads_sieve._split_frontmatter(md_path.read_text(encoding="utf-8", errors="replace"))
    if md_path.parent != posts_dir and (posts_dir / md_path.name).is_file():
        pm, _ = good_reads_sieve._split_frontmatter((posts_dir / md_path.name).read_text(encoding="utf-8", errors="replace"))
        meta = {**pm, **{k: v for k, v in meta.items() if v not in (None, "")}}
    slug = md_path.stem[11:]
    raw_title = str(meta.get("title") or slug.replace("-", " ")).strip()
    spoken_title = terms.apply_inline_tts_terms(raw_title).strip()
    cur_spk = "norma" if mode == "norma" else "ryan"
    items: list[tuple] = [("UTTER", "TITLE", cur_spk, spoken_title)] if spoken_title else []
    for raw_ln in content_loader.clean_markdown(body, label=md_path.name, census=False).splitlines():
        if not (ln := raw_ln.strip()):
            continue
        if m_ev := _EVENT_RE.match(ln):
            items.append(("EVENT", m_ev.group(1).upper(), m_ev.group(2), float(m_ev.group(3))))
            continue
        if m_hd := _HEADING_RE.match(ln):
            cur_spk = "norma" if mode == "norma" else cur_spk
            items.extend(("UTTER", "HEADING", cur_spk, ch) for ch in _chunk_text(m_hd.group(1)))
            continue
        txt = ln
        if mode == "norma":
            if m_n := _NORMA_PRE_RE.match(ln):
                cur_spk, txt = "norma", m_n.group(1)
            elif m_m := _MIKE_PRE_RE.match(ln):
                cur_spk, txt = "mike", m_m.group(1)
            elif m_a := _AI_PRE_RE.match(ln):
                cur_spk, txt = "shipmunk", m_a.group(1)
        items.extend(("UTTER", "SPEECH", cur_spk, ch) for ch in _chunk_text(txt))
    return raw_title, slug, items

def _resample_s16le(pcm: bytes, in_sr: int, out_sr: int) -> bytes:
    if not pcm or in_sr == out_sr:
        return pcm
    return subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(in_sr), "-ac", "1", "-i", "pipe:0", "-f", "s16le", "-ar", str(out_sr), "-ac", "1", "pipe:1"], input=pcm, capture_output=True, check=True).stdout

def _fmt_clock(sec: float) -> str:
    s = max(0, int(round(sec)))
    return f"{s // 3600:d}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"

def _prepare_item(md_path: Path, posts_dir: Path, mode: str, out_root: Path, manifest: dict, force: bool = False) -> tuple:
    raw_title, slug, plan = build_script_plan(md_path, posts_dir, mode)
    digest = hashlib.sha256(json.dumps({"v": 1, "mode": mode, "rates": CAST_SPECS, "plan": plan}, ensure_ascii=False).encode("utf-8")).hexdigest()
    mkey, mp3_p, cues_p = f"{mode}/{slug}", out_root / mode / f"{slug}.mp3", out_root / mode / f"{slug}.cues.json"
    cached = not force and manifest.get(mkey, {}).get("sha256") == digest and mp3_p.is_file() and mp3_p.stat().st_size > 0 and cues_p.is_file()
    return raw_title, slug, plan, digest, cached

def render_item(md_path: Path, posts_dir: Path, mode: str, out_root: Path, manifest: dict, force: bool = False, dry_run: bool = False, batch_progress: tuple[int, int, float] | None = None, prepared: tuple | None = None) -> str:
    ep_t0 = time.monotonic()
    raw_title, slug, plan, digest, cached = prepared if prepared is not None else _prepare_item(md_path, posts_dir, mode, out_root, manifest, force=force)
    mkey, mp3_p, cues_p = f"{mode}/{slug}", out_root / mode / f"{slug}.mp3", out_root / mode / f"{slug}.cues.json"
    if cached:
        return "skipped"
    if dry_run:
        tag = f"[{batch_progress[0]}/{batch_progress[1]}] " if batch_progress else ""
        print(f"🧪 {tag}[DRY RUN] {mkey}: {sum(x[0] == 'UTTER' for x in plan)} utterances, {sum(x[0] == 'EVENT' for x in plan)} events", flush=True)
        return "dry"
    tl_sr = MP3_SR if mode == "norma" else 16000
    pcm_parts, cues, events, total_samples, prev_spk, u_idx = [], [], [], 0, "", 0
    for item in plan:
        if item[0] == "EVENT":
            events.append({"kind": item[1], "asset": item[2], "duration_s": item[3], "at_ms": round(total_samples * 1000 / tl_sr)})
            continue
        _, kind, spk, txt = item
        if u_idx > 0:
            gap_n = int(tl_sr * (420 if (prev_spk != spk or kind in ("TITLE", "HEADING")) else 260) / 1000)
            pcm_parts.append(b"\x00\x00" * gap_n)
            total_samples += gap_n
        m_name, v_sr = CAST_SPECS[spk]
        seg_pcm = _resample_s16le(synthesize_s16le(m_name, txt), v_sr, tl_sr)
        s_ms = round(total_samples * 1000 / tl_sr)
        total_samples += len(seg_pcm) // 2
        pcm_parts.append(seg_pcm)
        cues.append({"idx": u_idx, "kind": kind, "speaker": spk, "start_ms": s_ms, "end_ms": round(total_samples * 1000 / tl_sr), "text": txt})
        prev_spk, u_idx = spk, u_idx + 1
    mp3_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp3 = mp3_p.with_suffix(".tmp.mp3")
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-f", "s16le", "-ar", str(tl_sr), "-ac", "1", "-i", "pipe:0", "-vn", "-ar", str(MP3_SR), "-ac", "1", "-codec:a", "libmp3lame", "-b:a", MP3_BITRATE, "-write_xing", "1", str(tmp_mp3)], input=b"".join(pcm_parts), check=True)
        tmp_mp3.replace(mp3_p)
    finally:
        tmp_mp3.unlink(missing_ok=True)
    dur_s = round(total_samples / tl_sr, 2)
    cues_doc = {"slug": slug, "date": md_path.name[:10], "mode": mode, "title": raw_title, "sample_rate_hz": MP3_SR, "bitrate": MP3_BITRATE, "duration_ms": round(dur_s * 1000), "duration_s": dur_s, "sha256": digest, "events": events, "cues": cues}
    cues_p.write_text(json.dumps(cues_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    manifest[mkey] = {"sha256": digest, "duration_s": dur_s, "bytes": mp3_p.stat().st_size, "updated_at": datetime.now().isoformat(timespec="seconds")}
    now_t = time.monotonic()
    ep_s = now_t - ep_t0
    if batch_progress:
        idx, tot, b_t0 = batch_progress
        eta_s = ((now_t - b_t0) / max(1, idx)) * max(0, tot - idx)
        tag = f"[{idx}/{tot} · {round(idx * 100 / max(1, tot))}% · {ep_s:.1f}s · ETA {_fmt_clock(eta_s)}] "
    else:
        tag = f"({ep_s:.1f}s) "
    print(f"🎙️  {tag}Rendered {mkey}.mp3 ({dur_s:.1f}s, {mp3_p.stat().st_size // 1024} KB, {len(cues)} cues, {len(events)} events)", flush=True)
    return "rendered"

def _select_sources(src_dir: Path, posts_dir: Path, limit: int | None, slug_q: str | None) -> list[Path]:
    rows = []
    for p in (src_dir.glob("*.md") if src_dir.is_dir() else ()):
        if not common._DATED_POST_RE.match(p.name) or (slug_q and slug_q.lower() not in p.name.lower()):
            continue
        s_ord = common.read_frontmatter_int(p, "sort_order")
        if s_ord is None and p.parent != posts_dir and (posts_dir / p.name).is_file():
            s_ord = common.read_frontmatter_int(posts_dir / p.name, "sort_order")
        rows.append(((p.name[:10], int(s_ord or 0), p.name), p))
    paths = [p for _, p in sorted(rows, key=lambda r: r[0], reverse=True)]
    return paths[:limit] if (limit and limit > 0) else paths

def sync_audio_studio(posts_dir: Path, mode: str = "norma", limit: int | None = None, slug_q: str | None = None, all_posts: bool = False, out_root: Path = AUDIO_CACHE_DIR, force: bool = False, dry_run: bool = False) -> dict:
    studio_t0 = time.monotonic()
    pdir, oroot = Path(posts_dir).expanduser().resolve(), Path(out_root).expanduser().resolve()
    oroot.mkdir(parents=True, exist_ok=True)
    mf_path = oroot / ".manifest.json"
    manifest = json.loads(mf_path.read_text(encoding="utf-8")) if mf_path.is_file() else {}
    stats = {"rendered": 0, "skipped": 0, "dry": 0}
    for m in (("norma", "raw") if mode == "both" else (mode,)):
        eff_lim = limit if (limit is not None or all_posts or slug_q or m == "norma") else 1
        sources = _select_sources((pdir / "_abstracts") if m == "norma" else pdir, pdir, eff_lim, slug_q)
        staged = [(md_p, _prepare_item(md_p, pdir, m, oroot, manifest, force=force)) for md_p in sources]
        todo = [(md_p, prep) for md_p, prep in staged if not prep[4]]
        n_skip = len(staged) - len(todo)
        stats["skipped"] += n_skip
        if len(todo) > 1 and not dry_run:
            print(f"☕ Audio Studio ({m}): rendering {len(todo)}/{len(staged)} episode(s) ({n_skip} cached-skip)...", flush=True)
        b_t0 = time.monotonic()
        for idx, (md_p, prep) in enumerate(todo, 1):
            st = render_item(md_p, pdir, m, oroot, manifest, force=force, dry_run=dry_run, batch_progress=(idx, len(todo), b_t0), prepared=prep)
            stats[st] = stats.get(st, 0) + 1
            if st == "rendered":
                mf_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tot_s = time.monotonic() - studio_t0
    dur_lbl = _fmt_clock(tot_s) if tot_s >= 60 else f"{tot_s:.1f}s"
    print(f"✅ Audio Studio ({mode}): {stats['rendered']} rendered, {stats['skipped']} cached-skip" + (f", {stats['dry']} dry-run" if stats["dry"] else "") + f" ({dur_lbl})", flush=True)
    return stats

_REMOTE_AUDIO_ORIGINS = ("https://sunpug" + ".io", "https://mikelev" + ".in")
def _fetch_remote_audio(path_s: str, timeout: int = 20) -> bytes | None:
    for origin in _REMOTE_AUDIO_ORIGINS:
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{origin}{path_s}", headers={"User-Agent": "Pipulate-Stories/1.0"}), timeout=timeout) as r:
                if data := r.read():
                    return data
        except Exception:
            continue
    return None
def _detect_cli_player() -> list[str]:
    if custom := __import__("os").environ.get("PIPULATE_AUDIO_PLAYER", "").strip():
        return custom.split()
    for cmd in (["mpv", "--no-video", "--really-quiet"], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error"], ["afplay"], ["mpg123", "-q"], ["play", "-q"]):
        if shutil.which(cmd[0]):
            return cmd
    return ["ffmpeg-pipe", sink] if (shutil.which("ffmpeg") and (sink := shutil.which("paplay") or shutil.which("aplay"))) else []
def load_story_ring(out_root: Path = AUDIO_CACHE_DIR, refresh: bool = False) -> list[dict]:
    norma_dir = Path(out_root).expanduser().resolve() / "norma"
    pl_p = norma_dir / "playlist.json"
    if (refresh or not pl_p.is_file()) and (raw := _fetch_remote_audio("/audio/norma/playlist.json", timeout=10)):
        try:
            if isinstance((doc := json.loads(raw.decode("utf-8"))).get("tracks"), list) and doc["tracks"]:
                norma_dir.mkdir(parents=True, exist_ok=True)
                pl_p.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        except Exception:
            pass
    if pl_p.is_file():
        try:
            if tracks := (json.loads(pl_p.read_text(encoding="utf-8")).get("tracks") or []):
                return tracks
        except Exception:
            pass
    mf_p = Path(out_root).expanduser().resolve() / ".manifest.json"
    mf = json.loads(mf_p.read_text(encoding="utf-8")) if mf_p.is_file() else {}
    return [{"slug": p.stem, "title": p.stem.replace("-", " "), "src": f"/audio/norma/{p.stem}.mp3", "duration_s": (mf.get(f"norma/{p.stem}") or {}).get("duration_s", 360)} for p in sorted(norma_dir.glob("*.mp3")) if p.stat().st_size > 0] if norma_dir.is_dir() else []
def _ensure_episode_mp3(tr: dict, out_root: Path = AUDIO_CACHE_DIR) -> Path | None:
    slug = str(tr.get("slug") or "").strip()
    mp3_p = Path(out_root).expanduser().resolve() / "norma" / f"{slug}.mp3"
    if slug and mp3_p.is_file() and mp3_p.stat().st_size > 0:
        return mp3_p
    if slug and (data := _fetch_remote_audio(str(tr.get("src") or f"/audio/norma/{slug}.mp3"), timeout=30)):
        mp3_p.parent.mkdir(parents=True, exist_ok=True)
        (tmp := mp3_p.with_suffix(".mp3.part")).write_bytes(data)
        tmp.replace(mp3_p)
        return mp3_p
    return None
def listen_story_ring(out_root: Path = AUDIO_CACHE_DIR, query: str = "", limit: int | None = None, oldest: bool = False, shuffle: bool = False, list_only: bool = False, refresh: bool = False, dry_run: bool = False) -> int:
    raw_t = load_story_ring(out_root=out_root, refresh=refresh)
    tracks = list(reversed(raw_t)) if oldest else list(raw_t)
    if not tracks:
        print("⚠️ No Norma audio stories found locally or on remote audio origin.", file=sys.stderr)
        return 1
    if shuffle:
        __import__("random").shuffle(tracks)
    q = (query or "").strip()
    if list_only or q.lower() in ("list", "ls"):
        print(f"🎧 Norma Centroid Circular Binge Ring ({len(tracks)} 3-voice stories — type: stories [1..{len(tracks)} | #ID | word]):")
        for i, tr in enumerate(tracks, 1):
            dur, aid = f"{max(1, int(round(float(tr.get('duration_s') or 360))) // 60)}m", (f"#{tr['id']} " if tr.get("id") else "")
            mark = "●" if (Path(out_root).expanduser() / "norma" / f"{tr['slug']}.mp3").is_file() else "○"
            print(f"  {i:2d}. {mark} {aid}({tr.get('date', '----')} · {dur}) {tr.get('title') or tr['slug']}")
        return 0
    start_idx = 0
    if q:
        qc, ql = q.lstrip("#"), q.lower()
        hit = next((i for i, t in enumerate(tracks) if (q.startswith("#") or len(qc) >= 3) and qc.isdigit() and int(qc) == t.get("id")), None)
        hit = (int(q) - 1) if (hit is None and q.isdigit() and 1 <= int(q) <= len(tracks)) else hit
        hit = next((i for i, t in enumerate(tracks) if ql in f"{t.get('slug', '')} {t.get('title', '')}".lower()), None) if hit is None else hit
        if hit is None:
            print(f"❌ No audio story matched {q!r} (try: stories list).", file=sys.stderr)
            return 2
        start_idx = hit
    player = _detect_cli_player()
    if not player and not dry_run:
        print("❌ No CLI audio player found (install ffmpeg/ffplay, mpv, sox, or afplay).", file=sys.stderr)
        return 1
    print(f"🔁 Circular Norma Binge Ring ({len(tracks)} stories · player={' '.join(player) or 'dry-run'} · Ctrl+C to stop)")
    played, idx = 0, start_idx
    try:
        while limit is None or played < limit:
            tr, s_tot = tracks[idx], int(round(float(tracks[idx].get("duration_s") or 360)))
            aid_s = f"#{tr['id']} " if tr.get("id") else ""
            print(f"🎧 [{idx + 1}/{len(tracks)}] {aid_s}({tr.get('date', '')} · {s_tot // 60}m {s_tot % 60:02d}s) — {tr.get('title') or tr['slug']}")
            if not dry_run:
                if not (mp3_p := _ensure_episode_mp3(tr, out_root=out_root)):
                    print(f"   ⚠️ Could not fetch {tr.get('slug')}.mp3; advancing...", file=sys.stderr)
                elif player[0] == "ffmpeg-pipe":
                    p1 = subprocess.Popen(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(mp3_p), "-f", "wav", "pipe:1"], stdout=subprocess.PIPE)
                    subprocess.run([player[1]] if "paplay" in player[1] else [player[1], "-q"], stdin=p1.stdout, check=False)
                    p1.stdout and p1.stdout.close()
                    p1.wait()
                else:
                    subprocess.run([*player, str(mp3_p)], check=False)
            played, idx = played + 1, (idx + 1) % len(tracks)
    except KeyboardInterrupt:
        print("\n⏹️  Stopped stories binge player.")
    return 0
def main() -> int:
    parser = argparse.ArgumentParser(description="Render or binge-play 3-voice Norma & unabridged Ryan MP3 stories.")
    common.add_standard_arguments(parser)
    parser.add_argument("--mode", choices=("norma", "raw", "both"), default="norma")
    parser.add_argument("-n", "--limit", type=int, default=None)
    parser.add_argument("-s", "--slug", type=str, default=None)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=AUDIO_CACHE_DIR)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--listen", action="store_true", help="Binge-play Norma 3-voice stories in a circular ring.")
    parser.add_argument("--list", dest="list_stories", action="store_true", help="List Norma stories in the circular ring.")
    parser.add_argument("--oldest", action="store_true", help="Order circular binge ring oldest-first.")
    parser.add_argument("--shuffle", action="store_true", help="Shuffle circular binge ring.")
    parser.add_argument("--refresh", action="store_true", help="Refresh playlist.json from remote audio origin.")
    parser.add_argument("query", nargs="*", help="Optional 'list', ring index, #ID, or keyword for --listen.")
    args = parser.parse_args()
    if args.listen or args.list_stories:
        return listen_story_ring(out_root=args.out_dir, query=(args.slug or " ".join(args.query).strip()), limit=args.limit, oldest=args.oldest, shuffle=args.shuffle, list_only=args.list_stories, refresh=args.refresh, dry_run=args.dry_run)
    sync_audio_studio(common.get_target_path(args), mode=args.mode, limit=args.limit, slug_q=args.slug, all_posts=args.all, out_root=args.out_dir, force=args.force, dry_run=args.dry_run)
    return 0

if __name__ == "__main__":
    sys.exit(main())
