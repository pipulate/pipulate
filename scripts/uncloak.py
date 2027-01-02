#!/usr/bin/env python3
"""uncloak.py — Passive & Active Sonar Netblock Uncloaker for Honeybot (`logs.py`)."""

import argparse
import concurrent.futures
from datetime import datetime, timezone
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
    ("137280", r"ksyun|kingsoft", "Kingsoft"), ("7922", r"comcast", "Comcast"),
    ("3320", r"deutsche telekom|\bdtag\b", "DeutscheTel"), ("55836", r"\bjio\b|reliance", "RelianceJio"),
    ("54113", r"fastly", "Fastly"), ("20940", r"akamai", "Akamai"), ("714", r"\bapple\b", "Apple"),
    ("", r"baidu", "Baidu"), ("", r"turkcell", "Turkcell"), ("", r"pin-homeusers|petersburg", "PIN-SPB"),
)

def _sys_env() -> dict:
    return {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}

CANARY_NAMES = {"grok": "Grok", "xai": "xAI/Grok", "x": "X/Grok", "chatgpt": "ChatGPT", "openai": "OpenAI", "claude": "Claude", "perplexity": "Perplexity", "gemini": "Gemini"}

def cc_to_flag(cc: str) -> str:
    s = str(cc or "").strip().upper()
    return "".join(chr(127397 + ord(c)) for c in s) if (len(s) == 2 and s.isalpha() and s not in ("ZZ", "EU")) else "🌐"

def ip_to_prefix3(ip_str: str) -> str:
    s = str(ip_str or "").strip().removeprefix("::ffff:").split("/", 1)[0].strip()
    pts = s.split(".")
    if len(pts) in (3, 4) and all(p.isdigit() and 0 <= int(p) <= 255 for p in pts):
        if pts[0] in ("127", "10") or (pts[0] == "192" and pts[1] == "168") or (pts[0] == "172" and 16 <= int(pts[1]) <= 31):
            return ""
        return f"{int(pts[0])}.{int(pts[1])}.{int(pts[2])}"
    if ":" in s:
        try:
            addr = ipaddress.ip_address(s)
            return "" if (addr.is_loopback or addr.is_private or addr.is_link_local) else ":".join(f"{int(g, 16):x}" for g in addr.exploded.split(":")[:3])
        except ValueError:
            gs = [g for g in s.lower().split(":") if g][:3]
            return ":".join(f"{int(g, 16):x}" for g in gs) if (len(gs) == 3 and all(all(c in "0123456789abcdef" for c in g) for g in gs)) else ""
    return ""

def prefix3_to_cidr(pfx: str) -> str:
    return f"{pfx}.0/24" if "." in str(pfx) else (f"{pfx}::/48" if ":" in str(pfx) else str(pfx))

def ip_to_subnet(ip_str: str) -> str:
    pfx = ip_to_prefix3(ip_str)
    return prefix3_to_cidr(pfx) if pfx else ""

def mint_canary_url(actor: str) -> int:
    slug = re.sub(r"[^a-z0-9_-]+", "", actor.strip().lower())[:24]
    if len(slug) < 2:
        print("❌ Provide a 2-24 char canary actor name (e.g. `uncloak --mint grok`).")
        return 1
    sys.path.insert(0, str(Path(__file__).resolve().parent / "articles"))
    import common
    post_p, meta = common._latest_post_for_target("1")
    perm = (meta or {}).get("permalink") or (f"/futureproof/{post_p.stem[11:]}/" if post_p else "/")
    print(f"🎯 Active Sonar Canary URL for {slug!r} (feed ONLY to this assistant, then run `uncloak`):\n   " + "https://" + "mikelev" + f".in{perm}?canary={slug}")
    return 0

def fetch_honeybot_candidates(host: str, days: int = 30) -> dict:
    sql = (
        "SELECT l.ip_id, i.value, SUBSTR(u.value,1,64), SUM(CASE WHEN p.value LIKE '%.md' OR p.value LIKE '%.md?%' THEN l.count ELSE 0 END) AS md_h, "
        "SUM(CASE WHEN l.status BETWEEN 200 AND 299 AND p.value LIKE '/futureproof/%' AND p.value NOT LIKE '%.md%' THEN l.count ELSE 0 END) AS ht_h "
        f"FROM daily_logs l JOIN ips i ON l.ip_id=i.id JOIN user_agents u ON l.ua_id=u.id JOIN paths p ON l.path_id=p.id WHERE l.date >= date('now', '-{int(days)} days') "
        "AND u.value LIKE 'Mozilla/5.0%' AND lower(u.value) NOT LIKE '%bot%' AND lower(u.value) NOT LIKE '%spider%' AND lower(u.value) NOT LIKE '%crawler%' "
        "GROUP BY l.ip_id HAVING md_h > 0 OR ht_h > 0"
    )
    remote_lines = [
        "import json, re, sqlite3",
        "conn = sqlite3.connect('/home/mike/www/mikelev.in/honeybot.db', timeout=5.0)",
        "js_ips = {r[0] for r in conn.execute(\"SELECT DISTINCT l.ip_id FROM daily_logs l JOIN paths p ON l.path_id=p.id WHERE p.value LIKE '%js_confirm.gif%'\")}",
        "canaries, nets = {}, {}",
        "for pid, pval in conn.execute(\"SELECT id, value FROM paths WHERE lower(value) LIKE '%canary=%'\"):",
        "    m = re.search(r'(?:^|[?&])canary=([a-z0-9_-]{2,24})', pval, re.I)",
        "    if not m: continue",
        "    for ip, h, ua in conn.execute('SELECT i.value, SUM(l.count), SUBSTR(u.value,1,60) FROM daily_logs l JOIN ips i ON l.ip_id=i.id JOIN user_agents u ON l.ua_id=u.id WHERE l.path_id=? GROUP BY l.ip_id', (pid,)):",
        "        s = ip[7:] if ip.lower().startswith('::ffff:') else ip",
        "        net = '.'.join(s.split('.')[:3]) + '.0/24' if s.count('.') == 3 else (':'.join([g for g in s.lower().split(':') if g][:3]) + '::/48')",
        "        cur = canaries.setdefault(net, {'actor': m.group(1).lower(), 'hits': 0, 'sample_ip': s, 'ua': ua})",
        "        cur['hits'] += int(h or 0)",
        f"for ip_id, ip, ua, md_h, ht_h in conn.execute({sql!r}):",
        "    s = ip[7:] if ip.lower().startswith('::ffff:') else ip",
        "    if s.startswith(('127.', '10.', '192.168.')): continue",
        "    net = '.'.join(s.split('.')[:3]) + '.0/24' if s.count('.') == 3 else (':'.join([g for g in s.lower().split(':') if g][:3]) + '::/48')",
        "    b = nets.setdefault(net, {'md': 0, 'ht': 0, 'js_ips': 0, 'sample_ip': s, 'ua': ua, 'top_h': 0})",
        "    if ip_id in js_ips: b['js_ips'] += 1",
        "    else:",
        "        b['md'], b['ht'] = b['md'] + int(md_h or 0), b['ht'] + int(ht_h or 0)",
        "        if (md_h + ht_h) > b['top_h']: b['top_h'], b['sample_ip'], b['ua'] = (md_h + ht_h), s, ua",
        "qual = {k: v for k, v in nets.items() if (v['js_ips'] == 0 or 'compatible;' in v['ua'].lower()) and (v['md'] >= 1 or v['ht'] >= 15)}",
        "top_l = sorted(qual.items(), key=lambda kv: (kv[1]['md'] * 3 + kv[1]['ht']), reverse=True)[:400]",
        "print(json.dumps({'total_qual_nets': len(qual), 'total_qual_md': sum(v['md'] for v in qual.values()), 'canaries': canaries, 'candidates': dict(top_l)}))",
    ]
    res = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", host, "python3", "-"], input="\n".join(remote_lines), text=True, capture_output=True, env=_sys_env(), timeout=25, check=False)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout or "SSH query failed").strip())
    return json.loads(res.stdout.strip())

def sanitize_ptr(ptr_raw: str) -> str:
    s = str(ptr_raw or "").strip().rstrip(".")
    return "" if (not s or s == "no-ptr" or ";" in s or " " in s or "#" in s or "timed" in s.lower()) else s[:28]

def normalize_operator_label(asn: str, org_raw: str, ptr_dom: str, ua_sample: str) -> str:
    a_num = str(asn or "").upper().removeprefix("AS").strip()
    hay = f"{org_raw} {sanitize_ptr(ptr_dom)} {ua_sample}".lower()
    for rule_asn, pat, lbl in OPERATOR_RULES:
        if (rule_asn and a_num == rule_asn) or re.search(pat, hay):
            return lbl
    head = str(org_raw or "").split(",")[0].strip()
    if " - " in head:
        lhs, rhs = [x.strip() for x in head.split(" - ", 1)]
        head = rhs if len(rhs) >= 3 else lhs
    head = re.sub(r"^[A-Z0-9_]+-(?:AS|AP|RIPE|ARIN)(?:-[A-Z]{2})?\s+", "", head)
    head = re.sub(r"^[A-Z]{2}-[A-Z0-9]+-(?=[A-Z])|^[A-Z]{2}-", "", head)
    head = re.sub(r"-(?:AS|AP|RIPE|ARIN)(?:-[A-Z]{2})?\b|-\d+\b", "", head, flags=re.IGNORECASE)
    head = re.sub(r"\b(?:AS|INC|LLC|LTD|CORP|CO|SAS|GMBH|BV|SRO|AG|PLC|COMMUNICATIONS?|TELECOM(?:MUNICATIONS?)?|HOLDINGS?|INTERNET|NETWORKS?|HOSTING|SOLUTIONS|SERVICES)\b", "", head, flags=re.IGNORECASE)
    tok = " ".join(head.replace("_", " ").strip(" -.,").split())
    if tok.isupper() and len(tok.replace(" ", "")) >= 5:
        tok = tok.title()
    return tok[:14].rstrip(" -.") if tok else (f"AS{a_num}" if a_num else "StealthNet")

def lookup_subnet_intel(sample_ip: str, asn_cache: dict, lock: threading.Lock) -> tuple[str, str, str, str]:
    dig = shutil.which("dig")
    cc, asn, org_raw, ptr_tail = "", "", "", ""
    if dig:
        def _dig_lines(d_args: list[str], t_sec: int) -> list[str]:
            out = subprocess.run([dig, "+short", *d_args], capture_output=True, text=True, timeout=t_sec, check=False).stdout
            return [ln.strip().strip('"') for ln in out.splitlines() if ln.strip() and not ln.lstrip().startswith(";")]
        rp = [ln.rstrip(".") for ln in _dig_lines(["+time=1", "+tries=1", "-x", sample_ip], 3) if " " not in ln]
        if rp and rp[0]:
            ptr_tail = sanitize_ptr(re.sub(r"\d{2,}", "N", ".".join(rp[0].lower().rsplit(".", 3)[-3:])))
        try:
            q_host = ipaddress.ip_address(sample_ip).reverse_pointer.replace(".in-addr.arpa", ".origin.asn.cymru.com").replace(".ip6.arpa", ".origin6.asn.cymru.com")
            pts = [x.strip() for x in (_dig_lines(["+time=2", "+tries=2", "TXT", q_host], 5) or [""])[0].split("|")]
            if len(pts) >= 3 and pts[0] and pts[0].split()[0].isdigit():
                asn, cc = pts[0].split()[0], pts[2][:2].upper()
                with lock:
                    cached = asn_cache.get(asn)
                if cached is None:
                    apts = [x.strip() for x in (_dig_lines(["+time=2", "+tries=2", "TXT", f"AS{asn}.asn.cymru.com"], 5) or [""])[0].split("|")]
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

def format_scoreboard(data: dict, added: int = 0, synced: bool = False, newly_keys: list[str] | None = None, show_top: bool = False) -> str:
    nets = data.get("nets") or {}
    can_n = sum(1 for v in nets.values() if v.get("source") == "canary")
    cov_md = sum(int(v.get("md_hits") or 0) for v in nets.values())
    tot_md = max(int(data.get("total_qual_md") or cov_md or 1), 1)
    q_rem = max(0, int(data.get("unmapped_after", max(0, int(data.get("total_qual_nets") or 0) - len(nets)))))
    sync_s = "synced -> Honeybot :10.0" if synced else "local cache"
    lines = [
        "\n🕵️  UNCLOAK SONAR SCOREBOARD (3-Octet /24 Map -> Honeybot O(1) RAM)",
        "─" * 74,
        f"  • Unmapped Queue (30d)  : {q_rem + int(added or 0):,} -> {q_rem:,} subnet(s) remaining",
        f"  • Active /24 Rules      : {max(0, len(nets) - int(added or 0)):,} -> {len(nets):,} (+{added} new, {can_n} 🎯 canary | {sync_s})",
        f"  • Zero-JS .md Coverage  : {cov_md:,}/{tot_md:,} ({min(100.0, 100.0 * cov_md / tot_md):.1f}%)",
        "─" * 74,
    ]
    if newly_keys is not None and not show_top:
        if not newly_keys:
            return "\n".join([*lines, f"  ✨ Queue is clean: 0 new unmapped subnets in this window ({len(nets):,} /24 rules active NOW)."])
        rows = [(k, nets[k]) for k in newly_keys if k in nets]
        lines.append(f"  🎭 Newly Uncloaked Subnets (+{len(rows)} shaken this run):")
    else:
        rows = sorted(nets.items(), key=lambda kv: (kv[1].get("source") == "canary", int(kv[1].get("md_hits") or 0) + int(kv[1].get("html_hits") or 0)), reverse=True)[:12]
        lines.append(f"  🏆 Top All-Time Uncloaked Subnets (showing {len(rows)} of {len(nets):,}):")
    for idx, (cidr, v) in enumerate(rows[:32], 1):
        disp_c = cidr if "/" in str(cidr) else prefix3_to_cidr(cidr)
        tag = f"{v.get('flag', '🌐')} {'🎯' if v.get('source') == 'canary' else ''}{v.get('label', 'Net')}"
        lines.append(f"  {idx:2d}. {disp_c:<18} | {tag:<16} | {str(v.get('asn') or '-'):<9} | md={int(v.get('md_hits') or 0):5d} html={int(v.get('html_hits') or 0):4d} | ptr={(sanitize_ptr(v.get('ptr', '')) or '-'):<22}")
    return "\n".join(lines)

def print_scoreboard(data: dict, added: int = 0, synced: bool = False, newly_keys: list[str] | None = None, show_top: bool = False) -> None:
    print(format_scoreboard(data, added=added, synced=synced, newly_keys=newly_keys, show_top=show_top))

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Passive & Active Sonar BGP/RDAP country-flag scraper uncloaker.")
    ap.add_argument("--status", action="store_true", help="Print local uncloak_map.json scoreboard.")
    ap.add_argument("--top", action="store_true", help="Show all-time top 12 subnets instead of newly uncloaked rows.")
    ap.add_argument("--batch", type=int, default=32, help="Max unmapped /24 subnets to enrich per run (default: 32).")
    ap.add_argument("--days", type=int, default=30, help="Lookback window in honeybot.db (default: 30 days).")
    ap.add_argument("--refresh", action="store_true", help="Re-query BGP/RDAP for top subnets even if cached.")
    ap.add_argument("--no-sync", action="store_true", help="Update local map without SCP syncing to Honeybot.")
    ap.add_argument("--mint", type=str, default="", help="Mint an Active Sonar `?canary=<actor>` URL on newest post.")
    ap.add_argument("--pin", nargs=2, metavar=("ACTOR", "IP_OR_NET"), help="Pin an Active Sonar actor to a /24 subnet.")
    ap.add_argument("--cc", type=str, default="US", help="2-letter country code for `--pin` (default: US).")
    args = ap.parse_args(argv)
    if args.mint:
        return mint_canary_url(args.mint)
    state = json.loads(LOCAL_MAP_PATH.read_text(encoding="utf-8")) if LOCAL_MAP_PATH.is_file() else {"nets": {}}
    nets = dict(state.get("nets") or {})
    if args.status:
        if not nets:
            print("UNCLOAK_MAP: EMPTY (run `uncloak` to enrich top Zero-JS subnets)")
            return 1
        print_scoreboard(state)
        return 0
    if args.pin:
        act, cidr = args.pin[0].strip().lower(), (args.pin[1].strip() if "/" in args.pin[1] else ip_to_subnet(args.pin[1]))
        if not cidr:
            print(f"❌ Invalid IP or CIDR: {args.pin[1]!r}")
            return 1
        cc_u = args.cc.strip().upper()[:2]
        nets[cidr] = {**(nets.get(cidr) or {}), "cc": cc_u, "flag": cc_to_flag(cc_u), "label": CANARY_NAMES.get(act, act.capitalize()[:12]), "source": "canary", "cloaked": True}
        state.update({"nets": nets, "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
        print_scoreboard(state, added=1, synced=save_and_sync_map(state, args.no_sync))
        return 0
    hb = fetch_honeybot_candidates(REMOTE_HOST, days=args.days)
    cands, canaries = hb.get("candidates") or {}, hb.get("canaries") or {}
    raw_q = [n for n in [*canaries, *cands] if (n in canaries and (args.refresh or nets.get(n, {}).get("source") != "canary")) or (n not in canaries and (args.refresh or n not in nets))]
    todo = list(dict.fromkeys(raw_q))[: max(1, args.batch)]
    asn_cache, lock, added_keys = {}, threading.Lock(), []
    if todo:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            jobs = [(n, (canaries.get(n) or cands.get(n) or {}).get("sample_ip", n.split("/")[0])) for n in todo]
            for net_k, (cc, asn, org_raw, ptr_t) in zip((j[0] for j in jobs), pool.map(lambda j: lookup_subnet_intel(j[1], asn_cache, lock), jobs)):
                cm, zm = canaries.get(net_k), cands.get(net_k) or {}
                lbl = CANARY_NAMES.get(cm["actor"], cm["actor"].capitalize()[:12]) if cm else normalize_operator_label(asn, org_raw, ptr_t, zm.get("ua", ""))
                nets[net_k] = {"cc": cc, "flag": cc_to_flag(cc), "asn": asn, "label": lbl, "org": org_raw, "ptr": ptr_t, "source": "canary" if cm else "bgp", "cloaked": True, "md_hits": int(zm.get("md") or 0), "html_hits": int(zm.get("ht") or (cm or {}).get("hits") or 0)}
                added_keys.append(net_k)
    for net_k, zm in cands.items():
        if net_k in nets:
            nets[net_k]["md_hits"], nets[net_k]["html_hits"] = int(zm.get("md") or 0), max(int(zm.get("ht") or 0), int(nets[net_k].get("html_hits") or 0))
    state.update({"updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "total_qual_nets": hb.get("total_qual_nets", 0), "total_qual_md": hb.get("total_qual_md", 0), "nets": nets})
    print_scoreboard(state, added=len(added_keys), synced=save_and_sync_map(state, args.no_sync), newly_keys=added_keys, show_top=args.top)
    return 0

if __name__ == "__main__":
    sys.exit(main())
