#!/usr/bin/env python3
"""uncloak.py — Passive & Active Sonar Netblock Uncloaker for Honeybot (`logs.py`)."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import urllib.request

LOCAL_MAP_PATH = Path(os.environ.get("PIPULATE_UNCLOAK_MAP", Path.home() / ".config/pipulate/uncloak_map.json"))
REMOTE_HOST = os.environ.get("PIPULATE_HONEYBOT_HOST", "honeybot")
REMOTE_MAP_PATH = "/home/mike/www/mikelev.in/uncloak_map.json"
OPERATOR_RULES = (
    ("394354", r"x\.ai|\bxai\b|grok", "xAI/Grok"), ("13414", r"twitter", "X/Twitter"),
    ("210743", r"babbar|barkrowler", "Babbar"), ("32934", r"facebook|\bmeta\b", "Meta"),
    ("", r"openai", "OpenAI"), ("", r"anthropic", "Anthropic"), ("", r"perplexity", "Perplexity"),
    ("", r"bytedance|tiktok", "ByteDance"), ("", r"semrush", "Semrush"), ("", r"ahrefs", "Ahrefs"),
    ("16276", r"\bovh\b", "OVH"), ("24940", r"hetzner", "Hetzner"), ("31898", r"oracle", "Oracle"),
    ("132203", r"tencent|aceville", "Tencent"), ("45090", r"tencent", "Tencent"),
    ("45102", r"alibaba|aliyun", "Alibaba"), ("37963", r"alibaba|aliyun", "Alibaba"),
    ("16509", r"amazon|\baws\b", "AWS"), ("14618", r"amazon|\baws\b", "AWS"),
    ("8075", r"microsoft|azure", "Azure/MS"), ("15169", r"google", "GoogleCloud"),
    ("396982", r"google", "GoogleCloud"), ("13335", r"cloudflare", "Cloudflare"),
    ("14061", r"digitalocean", "DigitalOcean"), ("51167", r"contabo", "Contabo"),
    ("12876", r"scaleway|online s\.a\.s", "Scaleway"), ("63949", r"linode|akamai", "Akamai"),
    ("20473", r"choopa|vultr", "Vultr"), ("9009", r"\bm247\b", "M247"),
    ("", r"turkcell", "Turkcell"), ("", r"pin-homeusers|petersburg", "PIN-SPB"),
)

def _sys_env() -> dict:
    return {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}

def cc_to_flag(cc: str) -> str:
    s = str(cc or "").strip().upper()
    return "".join(chr(127397 + ord(c)) for c in s) if (len(s) == 2 and s.isalpha() and s not in ("ZZ", "EU")) else "🌐"

def normalize_operator_label(asn: str, org_raw: str, ptr_dom: str, ua_sample: str) -> str:
    a_num = str(asn or "").upper().removeprefix("AS").strip()
    hay = f"{org_raw} {ptr_dom} {ua_sample}".lower()
    for rule_asn, pat, lbl in OPERATOR_RULES:
        if (rule_asn and a_num == rule_asn) or re.search(pat, hay):
            return lbl
    cleaned = re.sub(r"^[A-Z]{2}-[A-Z0-9]+-(?=[A-Z])|^[A-Z]{2}-", "", str(org_raw or "").split(",")[0].strip())
    cleaned = re.sub(r"-\d{6,}$|\b(?:AS|INC|LLC|LTD|CORP|SAS|GMBH|BV|TELECOM|INTERNET|NETWORKS?)\b", "", cleaned, flags=re.IGNORECASE)
    tok = " ".join(cleaned.replace("_", " ").strip(" -.").split())
    return tok[:12].rstrip() if tok else (f"AS{a_num}" if a_num else "StealthNet")

def lookup_subnet_intel(sample_ip: str, asn_cache: dict, lock: threading.Lock) -> tuple[str, str, str, str]:
    dig = shutil.which("dig")
    cc, asn, org_raw, ptr_tail = "", "", "", "no-ptr"
    if dig:
        rp = subprocess.run([dig, "+short", "+time=1", "+tries=1", "-x", sample_ip], capture_output=True, text=True, timeout=3, check=False).stdout.strip().splitlines()
        if rp and rp[0].strip("."):
            ptr_tail = re.sub(r"\d{2,}", "N", ".".join(rp[0].strip(".").lower().rsplit(".", 3)[-3:]))
        try:
            q_host = ipaddress.ip_address(sample_ip).reverse_pointer.replace(".in-addr.arpa", ".origin.asn.cymru.com").replace(".ip6.arpa", ".origin6.asn.cymru.com")
            pts = [x.strip() for x in subprocess.run([dig, "+short", "+time=2", "+tries=2", "TXT", q_host], capture_output=True, text=True, timeout=5, check=False).stdout.strip().strip('"').split("|")]
            if len(pts) >= 3 and pts[0]:
                asn, cc = pts[0].split()[0], pts[2][:2].upper()
                with lock:
                    cached = asn_cache.get(asn)
                if cached is None:
                    apts = [x.strip() for x in subprocess.run([dig, "+short", "+time=2", "+tries=2", "TXT", f"AS{asn}.asn.cymru.com"], capture_output=True, text=True, timeout=5, check=False).stdout.strip().strip('"').split("|")]
                    cached = (apts[-1] if len(apts) >= 2 else "", apts[1][:2].upper() if len(apts) >= 3 else "")
                    with lock:
                        asn_cache[asn] = cached
                org_raw, cc = cached[0], (cc or cached[1])
        except Exception:
            pass
    if not org_raw:
        try:
            rd = json.loads(urllib.request.urlopen("https://" + f"rdap.arin.net/registry/ip/{sample_ip}", timeout=2.5).read().decode("utf-8", "ignore"))
            cc, org_raw = str(rd.get("country") or cc).upper()[:2], str(rd.get("name") or rd.get("handle") or "")[:36]
        except Exception:
            pass
    return cc, (f"AS{asn}" if asn and not asn.startswith("AS") else asn), org_raw[:36], ptr_tail[:28]

def save_and_sync_map(state: dict, no_sync: bool = False) -> bool:
    LOCAL_MAP_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_MAP_PATH.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if no_sync:
        return False
    r1 = subprocess.run(["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", str(LOCAL_MAP_PATH), f"{REMOTE_HOST}:{REMOTE_MAP_PATH}.tmp"], env=_sys_env(), timeout=10, check=False)
    r2 = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", REMOTE_HOST, f"mv -f {REMOTE_MAP_PATH}.tmp {REMOTE_MAP_PATH}"], env=_sys_env(), timeout=8, check=False) if r1.returncode == 0 else r1
    return r2.returncode == 0

def print_scoreboard(data: dict, added: int = 0, synced: bool = False) -> None:
    nets = data.get("nets") or {}
    can_n = sum(1 for v in nets.values() if v.get("source") == "canary")
    cov_md = sum(int(v.get("md_hits") or 0) for v in nets.values())
    tot_md = max(int(data.get("total_qual_md") or cov_md or 1), 1)
    sync_s = " · synced -> Honeybot :10.0" if synced else ""
    print(f"🕵️  Uncloak Sonar Map: {len(nets)} subnet(s) (+{added} new, {can_n} 🎯 canary) | Zero-JS .md coverage: {cov_md:,}/{tot_md:,} ({min(100.0, 100.0 * cov_md / tot_md):.1f}%){sync_s}")
    top = sorted(nets.items(), key=lambda kv: (kv[1].get("source") == "canary", int(kv[1].get("md_hits") or 0) + int(kv[1].get("html_hits") or 0)), reverse=True)[:12]
    for idx, (cidr, v) in enumerate(top, 1):
        tag = f"{v.get('flag', '🌐')} {'🎯' if v.get('source') == 'canary' else ''}{v.get('label', 'Net')}"
        print(f"  {idx:2d}. {cidr:<18} | {tag:<15} | {str(v.get('asn') or '-'):<9} | md={int(v.get('md_hits') or 0):5d} html={int(v.get('html_hits') or 0):4d} | ptr={str(v.get('ptr') or 'no-ptr'):<22}")

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Passive & Active Sonar BGP/RDAP country-flag scraper uncloaker.")
    ap.add_argument("--status", action="store_true", help="Print local uncloak_map.json scoreboard.")
    _ = ap.parse_args(argv)
    state = json.loads(LOCAL_MAP_PATH.read_text(encoding="utf-8")) if LOCAL_MAP_PATH.is_file() else {"nets": {}}
    if not state.get("nets"):
        print("UNCLOAK_MAP: EMPTY (run `uncloak` to enrich top Zero-JS subnets)")
        return 1
    print_scoreboard(state)
    return 0

if __name__ == "__main__":
    sys.exit(main())
