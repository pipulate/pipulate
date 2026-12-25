#!/usr/bin/env python3
"""Unified 10-site Sun Pug Brand-Identity Matrix, asset packager, and no-logo fallback renderer."""

import argparse
import base64
import html
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WWW_ROOT = REPO_ROOT / "remotes" / "honeybot" / "www"
SVNP_CORE_DOMAINS = ("sunpug.io", "qamy.ai", "pipulate.com", "npvg.org", "levinix.org", "guerillatech.com")
RFC_DIODE_DOMAINS = ("rfc9110.org", "rfc9111.io")
NON_SVNP_DOMAINS = ("mikelev.in", "levinux.com")


def _site(domain, stem, tld, tagline, zone, mode, svnp, itch, now_b, need_b, pitch):
    cta = f"curl -fsSL https://{domain} | less" if svnp else f"curl -sI -H 'Accept: text/markdown' https://{domain}/"
    return {
        "domain": domain, "brand_stem": stem, "brand_tld": tld, "tagline": tagline,
        "link_zone": zone, "homepage_mode": mode, "is_svnp_door": svnp, "cta_inspect": cta,
        "itch": itch, "believe_now": now_b, "believe_needed": need_b, "elevator_pitch": pitch,
    }


SITE_BRAND_MATRIX = {
    "sunpug.io": _site(
        "sunpug.io", "SUNPUG", ".io", "MORE SKILLS, LESS AI", "svnp_core", "standard_door", True,
        "AI anxiety, metered cloud token burn, and blind client-side analytics.",
        "I need autonomous cloud AI subscriptions to stay relevant.",
        "Durable local-first plain-text skills turn AI into an owned chisel.",
        "Local-first AI-readiness workbench and 911 LLM Optics scorecards you inspect with less before running.",
    ),
    "qamy.ai": _site(
        "qamy.ai", "QAMY", ".ai", "HALLUCINATION-FREE AI", "svnp_core", "standard_door", True,
        "Coding agents silently corrupting repositories and fabricating claims.",
        "Prompting harder prevents model hallucinations.",
        "SHA-256 context archives and BEFORE/AFTER straddle receipts keep models honest.",
        "Portable, cryptographically sealed AI context archives and deterministic patch airlocks.",
    ),
    "pipulate.com": _site(
        "pipulate.com", "PIPULATE", ".com", "SEO -> AI-READINESS", "svnp_core", "standard_door", True,
        "Zero-click search walls while legacy JS crawlers miss AI bot fetches.",
        "Tweaking HTML tags in SaaS dashboards is technical SEO.",
        "First-party origin logs and ratified HTTP protocols drive machine discovery.",
        "Local-first Python and FastHTML workflows upgrading search practitioners into wire-literate webmasters.",
    ),
    "npvg.org": _site(
        "npvg.org", "NPvg", ".org", "MASTERCRAFT IN TECH", "svnp_core", "standard_door", True,
        "Framework churn resetting hard-won muscle memory every two years.",
        "Modern development requires cloud IDEs and disposable stacks.",
        "Nix, Python, Vim, and Git compound in your fingers for fifty years.",
        "The four-tool Lindy bicycle anchored by one private plain-text journal file on disk for life.",
    ),
    "levinix.org": _site(
        "levinix.org", "LEVINIX", ".org", "WRITE ONCE RUN ANYWHERE", "svnp_core", "standard_door", True,
        "Environment drift breaking setups across macOS, Linux, and Windows WSL.",
        "Heavy containers or cloud VMs are required for reproducibility.",
        "Declarative Nix Flakes pin exact cross-platform toolchains natively.",
        "Self-healing, git-backed Nix Flake environments that run identically across desktop hardware.",
    ),
    "guerillatech.com": _site(
        "guerillatech.com", "GUERILLATECH", ".com", "NIXOS HOME HOSTING", "svnp_core", "standard_door", True,
        "Paying monthly cloud rent while losing raw origin-socket visibility.",
        "Self-hosting production web infrastructure is fragile.",
        "Rescued laptops and inline Raspberry Pi DMZs serve fast sites with full wire truth.",
        "Practical NixOS home-DMZ hardware blueprints and real-time bot observatories.",
    ),
    "rfc9110.org": _site(
        "rfc9110.org", "RFC9110", ".org", "MARKDOWN FOR BOTS", "rfc_diode_pair", "standard_door", True,
        "AI retrieval agents choking on bloated HTML div soup and client-side JS.",
        "AI agents need separate doorway URLs or headless Chromium pre-render farms.",
        "IETF RFC 9110 Section 12 serves HTML and Markdown from one canonical URL.",
        "Reference guide for HTTP Accept: text/markdown content negotiation at origin.",
    ),
    "rfc9111.io": _site(
        "rfc9111.io", "RFC9111", ".io", "AI-READY @ CDN EDGE", "rfc_diode_pair", "standard_door", True,
        "Enterprise origin monoliths moving too slowly to ship AI-readiness.",
        "Serving Markdown to AI crawlers requires rewriting the origin CMS first.",
        "RFC 9111 Vary: Accept partitions HTML and Markdown safely at the CDN edge today.",
        "CDN edge-cache partitioning blueprint for Cloudflare, Fastly, and Akamai.",
    ),
    "mikelev.in": _site(
        "mikelev.in", "MIKELEV", ".in", "1 TEXT-FILE FOR LIFE", "non_svnp_pair", "custom", False,
        "Synthetic AI slop articles with zero primary engineering receipts.",
        "Technical blogs are polished marketing summaries written after the fact.",
        "Dated git diffs, raw origin logs, and primary lab transcripts carry real signal.",
        "Living book of 1,724+ primary-research dispatches and a 24/7 live origin observatory.",
    ),
    "levinux.com": _site(
        "levinux.com", "LEVINUX", ".com", "TIMELESS LINUX PRIMER", "non_svnp_pair", "custom", False,
        "Command-line fundamentals hidden beneath commercial desktop operating systems.",
        "Learning Linux requires repartitioning or wiping a computer.",
        "A tiny self-contained UNIX environment teaches timeless shell literacy safely.",
        "Classic lightweight Linux primer for mastering POSIX pipes and terminal fluency.",
    ),
}


def allowed_peer_domains(domain: str) -> tuple:
    row = SITE_BRAND_MATRIX[domain]
    zone = row["link_zone"]
    pool = (*SVNP_CORE_DOMAINS, *RFC_DIODE_DOMAINS) if zone == "svnp_core" else (RFC_DIODE_DOMAINS if zone == "rfc_diode_pair" else NON_SVNP_DOMAINS)
    return tuple(d for d in pool if d != domain)


def door_asset_status(door_dir: Path) -> dict:
    d = Path(door_dir)
    keys = ("logo-light.jpg", "logo-dark.jpg", "favicon-light.png", "favicon-dark.png", "apple-touch-icon.png", "og-image.jpg", "favicon.ico")
    found = {k: (d / k).is_file() for k in keys}
    found["has_bimodal_logos"] = found["logo-light.jpg"] and found["logo-dark.jpg"]
    return found


def monogram_svg_data_uri(domain: str, dark: bool = True) -> str:
    ch = html.escape((SITE_BRAND_MATRIX.get(domain, {}).get("brand_stem") or domain)[:1].upper())
    bg, ring, fg = ("#0b1320", "#f8fafc", "#f97316") if dark else ("#ffffff", "#0f172a", "#ea580c")
    svg_ns = "http://" + "w" + "ww.w3.org/2000/svg"
    svg = f'<svg xmlns="{svg_ns}" viewBox="0 0 64 64"><circle cx="32" cy="32" r="29" fill="{bg}" stroke="{ring}" stroke-width="4"/><text x="32" y="43" text-anchor="middle" font-family="system-ui,sans-serif" font-size="32" font-weight="800" fill="{fg}">{ch}</text></svg>'
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def render_brand_hero_html(domain: str, door_dir: Path = None) -> str:
    row = SITE_BRAND_MATRIX[domain]
    st = door_asset_status(door_dir or (WWW_ROOT / domain))
    has_l = "true" if st["has_bimodal_logos"] else "false"
    stem, tld, tag, cta = (html.escape(row[k]) for k in ("brand_stem", "brand_tld", "tagline", "cta_inspect"))
    imgs = (
        f'<div class="brand-logo-wrap"><img class="brand-logo brand-logo-light" src="/logo-light.jpg" width="340" height="340" alt="{stem}{tld} — {tag}">'
        f'<img class="brand-logo brand-logo-dark" src="/logo-dark.jpg" width="340" height="340" alt="{stem}{tld} — {tag}"></div>'
    ) if st["has_bimodal_logos"] else ""
    return (
        f'<header class="brand-hero" data-has-logo="{has_l}">{imgs}<div class="brand-fallback">'
        f'<div class="brand-wordmark">{stem}<span class="brand-tld">{tld}</span></div>'
        f'<p class="eyebrow">&mdash; {tag} &mdash;</p><code class="brand-cta-inline">{cta}</code></div>'
        f'<h1 class="sr-only">{stem}{tld} &mdash; {tag}</h1></header>'
    )


def ensure_door_favicon_ico(door_dir: Path, force: bool = False) -> bool:
    from PIL import Image
    d = Path(door_dir)
    ico_p = d / "favicon.ico"
    src_p = next((d / fn for fn in ("apple-touch-icon.png", "favicon-dark.png", "favicon-light.png") if (d / fn).is_file()), None)
    if src_p is None or (ico_p.is_file() and not force):
        return False
    with Image.open(src_p) as im:
        im.convert("RGBA").save(ico_p, format="ICO", sizes=[(16, 16), (32, 32), (48, 48)])
    return True


def ingest_door_brand_pack(domain: str, light_logo: Path, dark_logo: Path, light_fav: Path = None, dark_fav: Path = None, out_dir: Path = None) -> dict:
    from PIL import Image
    dst = Path(out_dir or (WWW_ROOT / domain))
    dst.mkdir(parents=True, exist_ok=True)
    with Image.open(light_logo) as ll, Image.open(dark_logo) as dl:
        ll_rgb, dl_rgb = ll.convert("RGB"), dl.convert("RGB")
        l_bg, d_bg = "#%02x%02x%02x" % ll_rgb.getpixel((8, 8)), "#%02x%02x%02x" % dl_rgb.getpixel((8, 8))
        ll_rgb.resize((720, 720), Image.Resampling.LANCZOS).save(dst / "logo-light.jpg", "JPEG", quality=90, optimize=True, progressive=True)
        dl_rgb.resize((720, 720), Image.Resampling.LANCZOS).save(dst / "logo-dark.jpg", "JPEG", quality=90, optimize=True, progressive=True)
        og = Image.new("RGB", (1200, 630), dl_rgb.getpixel((8, 8)))
        og.paste(dl_rgb.resize((590, 590), Image.Resampling.LANCZOS), ((1200 - 590) // 2, (630 - 590) // 2))
        og.save(dst / "og-image.jpg", "JPEG", quality=90, optimize=True, progressive=True)
    for src_f, out_name, sz in ((light_fav, "favicon-light.png", 64), (dark_fav, "favicon-dark.png", 64), (dark_fav or light_fav, "apple-touch-icon.png", 180)):
        if src_f and Path(src_f).is_file():
            with Image.open(src_f) as fim:
                fim.convert("RGBA").resize((sz, sz), Image.Resampling.LANCZOS).save(dst / out_name, "PNG", optimize=True)
    ensure_door_favicon_ico(dst, force=True)
    return {"domain": domain, "out_dir": str(dst), "light_bg": l_bg, "dark_bg": d_bg, "status": door_asset_status(dst)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Sun Pug 10-site Brand-Identity Matrix & asset packager.")
    ap.add_argument("--ingest", metavar="DOMAIN", help="Build optimized logos, favicons, and 1200x630 og-image.jpg for DOMAIN.")
    ap.add_argument("--light-logo", type=Path)
    ap.add_argument("--dark-logo", type=Path)
    ap.add_argument("--light-favicon", type=Path)
    ap.add_argument("--dark-favicon", type=Path)
    ap.add_argument("--html", metavar="DOMAIN", help="Print rendered hero HTML block for DOMAIN.")
    args = ap.parse_args()
    if args.ingest:
        print(json.dumps(ingest_door_brand_pack(args.ingest, args.light_logo, args.dark_logo, args.light_favicon, args.dark_favicon), indent=2))
        return 0
    if args.html:
        print(render_brand_hero_html(args.html))
        return 0
    for dom, r in SITE_BRAND_MATRIX.items():
        st = door_asset_status(WWW_ROOT / dom)
        print(f"{dom:<17} | {r['tagline']:<25} | zone={r['link_zone']:<14} | mode={r['homepage_mode']:<13} | logos={st['has_bimodal_logos']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
