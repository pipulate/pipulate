import os
import sys
import json
import time
import re
import argparse
from pathlib import Path
from datetime import datetime
import llm

project_root = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(project_root))
import config as CFG
import frontmatter
import tiktoken  # Requires: pip install tiktoken
import common

# --- CONFIGURATION ---
# MODEL CONFIGURATION
# MODEL_NAME = 'gemini-flash-lite-latest'
MODEL_CASCADE = [
    'gemini-flash-lite-latest',
    'gemini-flash-latest',
    CFG.DEFAULT_PROMPT_MODEL
]

SAFETY_SLEEP_SECONDS = 5

def count_tokens(text: str, model: str = "gpt-4o") -> int:
    """Estimates token count using tiktoken."""
    try:
        encoding = tiktoken.encoding_for_model(model)
        return len(encoding.encode(text))
    except Exception:
        return len(text.split())

def extract_metadata_and_content(file_path):
    """Reads markdown file, extracts YAML frontmatter and body."""
    try:
        post = frontmatter.load(file_path)
        return {
            "frontmatter": post.metadata,
            "content": post.content,
            "filename": file_path.stem
        }
    except Exception as e:
        print(f"❌ Error reading {file_path.name}: {e}")
        return None

def clean_json_string(text):
    """Attempts to fix common JSON syntax errors from LLMs."""
    # Fix: invalid escape sequences (e.g., \t or \n in text that aren't escaped)
    # This is a naive fix; robust fixing is harder, but this handles common Windows path issues
    # or single backslashes.
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Try a raw string load or simple escape fix? 
        # For now, let's just try to grab the JSON block more aggressively if it exists
        pattern = r"\{.*\}"
        match = re.search(pattern, text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except:
                pass
        return None

_INTERNAL_SHARD_FILE_RE = re.compile(
    r"(?:^|/)[A-Za-z0-9_.-]+\.(?:py|md|txt|json|jsonl|nix|sh|lua|yml|yaml|toml|lock)$",
    re.IGNORECASE,
)
_PUBLIC_SHARD_FILES = frozenset({
    "llms.txt", "robots.txt", "sitemap.xml", "feed.xml",
    "agents.md", "skill.md", ".zshrc", ".bashrc",
})
_SHARD_FENCE_RE = re.compile(r"^```([^\n]*)\n(.*?)^```[ \t]*$\n?", re.MULTILINE | re.DOTALL)
_SHARD_RAW_RE = re.compile(r"^\s*\{%\s*(?:raw|endraw)\s*%\}\s*$", re.MULTILINE)
_SHARD_LEDGER_RE = re.compile(r'<div class="commit-ledger"[\s\S]*?</div>\s*', re.IGNORECASE)


def _build_shard_excerpt(raw_content: str, budget: int = 15000) -> str:
    """Strip fences/Liquid wrappers and sample opening thesis + closing Bonus Round / Book Analysis."""
    cleaned = _SHARD_LEDGER_RE.sub("", _SHARD_RAW_RE.sub("", raw_content or ""))
    lean = _SHARD_FENCE_RE.sub(
        lambda m: f"[fenced {(m.group(1).strip() or 'text')} block, {m.group(2).count(chr(10))} lines]\n",
        cleaned,
    ).strip()
    if len(lean) <= budget:
        return lean
    marker = "\n\n[... middle dialogue condensed for shard ...]\n\n"
    head_n = max(1000, int((budget - len(marker)) * 0.62))
    tail_n = max(800, budget - len(marker) - head_n)
    return lean[:head_n].rstrip() + marker + lean[-tail_n:].lstrip()


def _normalize_shard(raw_obj, article_data):
    """Stamp canonical id/date/title and strip internal repo filenames from kw."""
    if not isinstance(raw_obj, dict):
        return raw_obj
    stem = str(article_data.get("filename") or "")
    fm = article_data.get("frontmatter") or {}
    fm_date = str(fm.get("date") or "").strip()[:10]
    stem_date = stem[:10] if re.match(r"^\d{4}-\d{2}-\d{2}$", stem[:10]) else ""
    raw_obj["id"] = stem or raw_obj.get("id", "")
    raw_obj["d"] = stem_date or (fm_date if re.match(r"^\d{4}-\d{2}-\d{2}$", fm_date) else raw_obj.get("d", ""))
    if fm.get("title"):
        raw_obj["t"] = str(fm["title"])
    kws = raw_obj.get("kw")
    if isinstance(kws, list):
        cleaned_kws = []
        for k in kws:
            ks = " ".join(str(k or "").strip().split())
            if not ks:
                continue
            low = ks.lower()
            if low not in _PUBLIC_SHARD_FILES and _INTERNAL_SHARD_FILE_RE.search(low):
                continue
            if ks not in cleaned_kws:
                cleaned_kws.append(ks)
        raw_obj["kw"] = cleaned_kws
    return raw_obj


def generate_context_json(article_data, token_count, api_key=None):
    """
    Calls Gemini to compress the article.
    Returns: (json_object, duration, status_code)
    status_code: 
      0 = Success
      1 = Quota Error (Stop Key)
      2 = Parsing/Other Error (Skip File)
    """
    
    prompt = f"""
    You are a Knowledge Graph Architect. Your goal is to compress the provided technical article into a 'Holographic Shard'--a minimal JSON object.

    **Goal:** Fit maximum semantic meaning into approximately 200 tokens.

    **Input Data:**
    - Title: {article_data['frontmatter'].get('title', 'Unknown')}
    - Date: {article_data['frontmatter'].get('date') or article_data['filename'][:10]}
    - Filename: {article_data['filename']}
    - Meta Description: {article_data['frontmatter'].get('meta_description', '')}
    - Author Keywords: {article_data['frontmatter'].get('meta_keywords', '')}
    - Content: 
    {_build_shard_excerpt(article_data['content'], 15000)} 

    **Instructions:**
    1. **Analyze:** Prioritize the opening macro thesis and reader-facing industry shift, using downstream code diffs as supporting receipts.
    2. **Extract Sub-topics ('sub'):** Identify 3-5 distinct, specific sub-topics.
    3. **Summarize ('s'):** Write a concise 1-2 sentence summary of the outward-facing thesis and proof (never use `manifesto`, `deterministic`, or `determinism`).
    4. **Keywords ('kw'):** Extract 4-5 canonical outward-facing technical/industry keywords (e.g., `RFC 9110`, `Nix Flakes`, `Content Negotiation`, `Edge Workers`, `Python`, `MCP`, `K-Means Clustering`) mixing durable domain anchors with specific concepts. NEVER include internal repo filenames (`GLOSSARY.md`, `foo_files.py`, `apply.py`, `context.txt`).

    **Output Format:**
    Provide ONLY a valid JSON object. Do not include markdown formatting like ```json.
    
    Schema:
    {{
      "id": "{article_data['filename']}",
      "d": "YYYY-MM-DD", 
      "t": "Article Title",
      "s": "Concise Summary",
      "sub": ["Subtopic 1", "Subtopic 2", "Subtopic 3"],
      "kw": ["Keyword1", "Keyword2"]
    }}
    """
    """
    Calls Gemini to compress the article using a fallback cascade.
    """

    for current_model in MODEL_CASCADE:
        # Use the Universal Adapter for the specific model in the cascade
        try:
            model = llm.get_model(current_model)
            model.key = api_key 
        except Exception as e:
            print(f"  ⚠️ Plugin missing for {current_model}: {e}. Skipping...")
            continue

        max_retries = 3
        attempt = 0

        while attempt < max_retries:
            try:
                req_start = time.time()
                response = model.prompt(prompt)
                req_end = time.time()
                duration = req_end - req_start

                text = response.text().strip()
                
                # Basic cleanup if mime_type doesn't catch it
                if text.startswith("```json"): text = text[7:]
                if text.startswith("```"): text = text[3:]
                if text.endswith("```"): text = text[:-3]
                text = text.strip()

                try:
                    json_obj = _normalize_shard(json.loads(text), article_data)
                    # Success! Show which model actually did the work.
                    print(f"  ↳ 🧠 Forged by: {current_model}")
                    return json_obj, duration, 0
                except json.JSONDecodeError as e:
                    print(f"  ⚠️ JSON Parse Error: {e}. Attempting cleanup...")
                    cleaned = clean_json_string(text)
                    if cleaned:
                        cleaned = _normalize_shard(cleaned, article_data)
                        print(f"  ↳ 🧠 Forged by: {current_model} (Cleaned)")
                        return cleaned, duration, 0
                    else:
                        print(f"  ❌ Parse Failed on attempt {attempt+1}")
                        raise Exception("JSON Parsing Failed") 

            except Exception as e:
                error_msg = str(e)
                attempt += 1
                
                # Case A: DAILY QUOTA (RPD) - Hard Stop
                if "ResourceExhausted" in error_msg or "quota" in error_msg.lower():
                    print(f"\n🛑 HARD STOP: Quota Exceeded for this key.")
                    return None, 0, 1 # Signal: STOP KEY

                # Case B: RATE LIMIT / SERVER ERROR / HIGH DEMAND 
                if "429" in error_msg or "500" in error_msg or "503" in error_msg or "high demand" in error_msg.lower():
                    # If it's specifically high demand, we might just want to failover immediately
                    # rather than waiting for the same taxed model. 
                    if "high demand" in error_msg.lower():
                        print(f"  ⚠️ {current_model} experiencing high demand. Failing over...")
                        break # Break the while loop, let the for loop try the next model

                    if attempt < max_retries:
                        wait_time = 10 * attempt
                        print(f"  ⚠️ Transient error on {current_model}. Retrying in {wait_time}s...")
                        time.sleep(wait_time)
                
                # Case C: Parsing/Content Errors
                elif "JSON" in error_msg:
                     if attempt < max_retries:
                        print(f"  ⚠️ Retrying generation due to bad JSON...")
                     else:
                        print(f"  ❌ Consistently bad JSON from {current_model}.")
                        break # Give the next model a try at generating valid JSON
                
                else:
                    print(f"  ⚠️ Non-retriable error on {current_model}: {e}")
                    break # Give the next model a try

    # If we exhaust the entire MODEL_CASCADE
    print("  ❌ All models in cascade exhausted.")
    return None, 0, 2


def sweep_orphan_shards(posts_dir, context_dir, dry_run=False):
    """Delete _context/*.json shards whose source post no longer exists.

    Idempotent and fail-closed: a shard is removed only when BOTH candidate
    source files (.md and .markdown) are confirmed absent; any filesystem
    error skips that shard rather than deleting blind.
    """
    if not context_dir.exists():
        return 0
    removed = 0
    for shard in sorted(context_dir.glob("*.json")):
        # ONE SWEEPER (2026-09-26, deed 1595): a twin of this loop rode
        # publishizer.py ahead of the pipeline the same day, so under
        # preview this one never saw an orphan; the twin is cut and the
        # guard it carried rides here. Only dated stems are shards;
        # anything else that may live in _context is left alone.
        if not (shard.stem[:4].isdigit() and shard.stem[4:5] == "-"):
            continue
        try:
            if (posts_dir / f"{shard.stem}.md").exists() or \
               (posts_dir / f"{shard.stem}.markdown").exists():
                continue
            if dry_run:
                print(f"WOULD DELETE: {shard.name}")
            else:
                shard.unlink()
                print(f"DELETED: {shard.name}")
            removed += 1
        except OSError as e:
            print(f"⚠️ Skipping {shard.name} (fail-closed): {e}")
    return removed


def process_batch(batch_files, key_name, api_key, context_dir, dry_run):
    """Processes a specific list of files with a specific key."""
    
    print(f"\n🔑 Switch-on: '{key_name}' | Batch Size: {len(batch_files)}")
    
    processed_count = 0
    
    for i, post in enumerate(batch_files):
        print(f"   [{i+1}/{len(batch_files)}] Processing: {post.name}...")
        
        if dry_run:
            continue

        data = extract_metadata_and_content(post)
        if not data: continue

        input_tokens = count_tokens(_build_shard_excerpt(data['content'], 15000))
        print(f"     ↳ Input Tokens: {input_tokens} ... ", end='', flush=True)

        # CRITICAL FIX: Pass the api_key to the generator function
        context_json, duration, status = generate_context_json(data, input_tokens, api_key)
        
        if status == 0: # Success
            json_path = context_dir / f"{post.stem}.json"
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(context_json, f, separators=(',', ':'))
            
            print(f"✅ Saved ({duration:.2f}s)")
            processed_count += 1
            if i + 1 < len(batch_files):
                time.sleep(SAFETY_SLEEP_SECONDS)
        
        elif status == 1: # Quota Hit
            print("❌ Quota Exceeded. Stopping batch.")
            batch_files[:] = batch_files[i:]
            break # Stop this key, move to next
        
        elif status == 2: # Skip File
            print("⏭️  Skipping file due to error.")
            continue # Move to next file, SAME key
    else:
        batch_files.clear()

    return processed_count

def main():
    parser = argparse.ArgumentParser(description="Generate AI context JSONs.")
    parser.add_argument('--limit', type=int, default=20)
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('-m', '--keys', type=str)

    # Use Common Argument
    common.add_standard_arguments(parser)

    args = parser.parse_args()

    # Dynamic Path Resolution via Common
    posts_dir = common.get_target_path(args)
    context_dir = posts_dir / "_context"
    
    if not posts_dir.exists():
        print(f"❌ Error: Directory {posts_dir} does not exist.")
        return

    if not args.dry_run:
        context_dir.mkdir(exist_ok=True)

    # ORPHAN SWEEP: prune shards whose source article was renamed or deleted.
    swept = sweep_orphan_shards(posts_dir, context_dir, dry_run=args.dry_run)
    if swept:
        print(f"🧹 Orphan sweep: {swept} shard(s) {'flagged' if args.dry_run else 'deleted'}.")

    # Key Strategy Selection
    keys_queue = []

    if args.keys:
        # Multi-key Mode
        requested_keys = [k.strip() for k in args.keys.split(',') if k.strip()]
        if requested_keys == ['all']:
            requested_keys = list(common.load_keys_dict().keys())
        for k in requested_keys:
            val = common.get_api_key(k)  # Ensures interactive prompt if missing
            keys_queue.append((k, val))
        print(f"🔄 Multi-Key Rotation Enabled: {len(keys_queue)} keys loaded.")
    else:
        # Single Key Mode
        val = common.get_api_key(args.key)
        keys_queue.append((args.key or "default", val))

    # File Discovery
    all_posts = sorted(list(posts_dir.glob("*.md")), reverse=True)
    to_process = []

    print(f"\n🔍 Scanning {posts_dir}...")
    for post in all_posts:
        json_path = context_dir / f"{post.stem}.json"
        if not json_path.exists() or args.force:
            to_process.append(post)

    print(f"📝 {len(to_process)} articles need context.")
    
    total_processed = 0
    
    # --- OUTER LOOP: KEY ROTATION ---
    for key_name, api_key in keys_queue:
        if not to_process:
            break
            
        # Slice off the next batch
        batch_size = args.limit # In multi-mode, limit applies per key
        current_batch = to_process[:batch_size]
        to_process = to_process[batch_size:] # Remove them from the queue
        
        count = process_batch(current_batch, key_name, api_key, context_dir, args.dry_run)
        total_processed += count
        
        if current_batch:
            to_process = current_batch + to_process
            print(f"⚠️ Key '{key_name}' exhausted early ({len(current_batch)} re-queued). Switching...")
    
    print(f"\n✨ Grand Total: {total_processed} articles processed across {len(keys_queue)} keys.")

if __name__ == "__main__":
    main()
