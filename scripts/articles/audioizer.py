#!/usr/bin/env python3
"""Headless off-Git 3-Voice (Norma) & Unabridged (Ryan) MP3 + cues studio."""

import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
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

def synthesize_s16le(model_name: str, text: str) -> bytes:
    model_p = ensure_voice_model(model_name)
    if model_name not in _VOICES:
        try:
            from piper.voice import PiperVoice
            _VOICES[model_name] = PiperVoice.load(str(model_p), config_path=f"{model_p}.json")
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

def render_item(md_path: Path, posts_dir: Path, mode: str, out_root: Path, manifest: dict, force: bool = False, dry_run: bool = False) -> str:
    raw_title, slug, plan = build_script_plan(md_path, posts_dir, mode)
    digest = hashlib.sha256(json.dumps({"v": 1, "mode": mode, "rates": CAST_SPECS, "plan": plan}, ensure_ascii=False).encode("utf-8")).hexdigest()
    mkey, mp3_p, cues_p = f"{mode}/{slug}", out_root / mode / f"{slug}.mp3", out_root / mode / f"{slug}.cues.json"
    if not force and manifest.get(mkey, {}).get("sha256") == digest and mp3_p.is_file() and mp3_p.stat().st_size > 0 and cues_p.is_file():
        return "skipped"
    if dry_run:
        print(f"🧪 [DRY RUN] {mkey}: {sum(x[0] == 'UTTER' for x in plan)} utterances, {sum(x[0] == 'EVENT' for x in plan)} events")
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
    print(f"🎙️  Rendered {mkey}.mp3 ({dur_s:.1f}s, {mp3_p.stat().st_size // 1024} KB, {len(cues)} cues, {len(events)} events)")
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
    pdir, oroot = Path(posts_dir).expanduser().resolve(), Path(out_root).expanduser().resolve()
    oroot.mkdir(parents=True, exist_ok=True)
    mf_path = oroot / ".manifest.json"
    manifest = json.loads(mf_path.read_text(encoding="utf-8")) if mf_path.is_file() else {}
    stats = {"rendered": 0, "skipped": 0, "dry": 0}
    for m in (("norma", "raw") if mode == "both" else (mode,)):
        eff_lim = limit if (limit is not None or all_posts or slug_q or m == "norma") else 1
        for md_p in _select_sources((pdir / "_abstracts") if m == "norma" else pdir, pdir, eff_lim, slug_q):
            st = render_item(md_p, pdir, m, oroot, manifest, force=force, dry_run=dry_run)
            stats[st] = stats.get(st, 0) + 1
            if st == "rendered":
                mf_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"✅ Audio Studio ({mode}): {stats['rendered']} rendered, {stats['skipped']} cached-skip" + (f", {stats['dry']} dry-run" if stats["dry"] else ""))
    return stats

def main() -> int:
    parser = argparse.ArgumentParser(description="Render headless 3-voice Norma & unabridged Ryan MP3 + cues.")
    common.add_standard_arguments(parser)
    parser.add_argument("--mode", choices=("norma", "raw", "both"), default="norma")
    parser.add_argument("-n", "--limit", type=int, default=None)
    parser.add_argument("-s", "--slug", type=str, default=None)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=AUDIO_CACHE_DIR)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    sync_audio_studio(common.get_target_path(args), mode=args.mode, limit=args.limit, slug_q=args.slug, all_posts=args.all, out_root=args.out_dir, force=args.force, dry_run=args.dry_run)
    return 0

if __name__ == "__main__":
    sys.exit(main())
