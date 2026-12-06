#!/usr/bin/env python3
"""
Sanitizes the Nginx _redirects.map file for O(1) exact-match hash lookup.
Enforces strict literal path syntax (^/[A-Za-z0-9/_.-]+$), deduplicates keys,
enforces semicolons, and aborts non-zero if a contract mismatch would wipe the map.
"""

import argparse
from pathlib import Path
import re
import sys
import common

SAFE_MAP_PATH_RE = re.compile(r"^/[A-Za-z0-9/_.-]+$")
BOGUS_MAP_SOURCE_RE = re.compile(
    r"(?:"
    r"^/_"
    r"|/(?:null|undefined)(?:/|$)"
    r"|(?:^|/)(?:wp-(?:admin|login|content|includes|json|config|blog|themes|cron|signup|trackback)|phpmyadmin|pma|myadmin|mysql|adminer|dbadmin|cgi-bin|vendor/phpunit|boaform|hnap1|actuator|geoserver|solr|evox|autodiscover|owa|ecp|api/session/properties|v2/_catalog|debug/default/view|telescope/requests|server-status|server-info|login\.action|eval-stdin|shell|alfa|_profiler|jmx-console|invoker)(?:$|/|\.)"
    r"|(?:^|/)\.(?:env(?:$|[._/-])|git(?:$|/|modules\b|ignore\b|attributes\b|config\b|-credentials\b)|aws(?:$|/)|ssh(?:$|/)|DS_Store(?:$|/)|htaccess(?:$|[._/-])|htpasswd(?:$|[._/-])|svn(?:$|/)|hg(?:$|/)|bzr(?:$|/)|vscode(?:$|/)|idea(?:$|/)|dockerenv(?:$|/)|npmrc(?:$|/)|pypirc(?:$|/)|netrc(?:$|/)|bash_history(?:$|/)|well-known/(?:alfacgiapi|security\.txt\.bak))"
    r"|(?:^|/)(?:cvs/(?:root|entries|repository)(?:$|/)|(?:env(?:\.[a-z0-9_-]+)?|env-config|runtime-env)\.(?:js|json|yml|yaml|txt|xml)(?:$|/)|app/etc/local\.xml(?:$|/)|config/(?:database|secrets)\.ya?ml(?:$|/)|sftp-config\.json(?:$|/)|web\.config(?:$|/))"
    r"|/xmlrpc\.php"
    r"|\.(?:php[0-9]?|phtml|phar|asp|aspx|ashx|jsp|jspx|cgi|cfm|env|sql|bak|old|orig|ini|swp)(?:$|/)"
    r")",
    re.IGNORECASE,
)


def sanitize_map_file(filepath: Path) -> None:
    if not filepath.exists():
        print(f"⚠️ Warning: Redirect map not found at {filepath}")
        return

    print(f"🧹 Sanitizing Nginx map: {filepath.name}...")
    lines = filepath.read_text(encoding="utf-8").splitlines(keepends=True)

    clean_lines = []
    dropped_count = 0
    fixed_count = 0
    seen_sources = set()

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            clean_lines.append(line)
            continue

        parts = stripped.split()
        if len(parts) != 2:
            print(f"  ❌ Dropped (Spaces/Bad Format): {stripped}")
            dropped_count += 1
            continue

        source, raw_target = parts
        has_semi = raw_target.endswith(";")
        target_path = raw_target[:-1] if has_semi else raw_target

        if source == "/" or not SAFE_MAP_PATH_RE.match(source) or BOGUS_MAP_SOURCE_RE.search(source):
            print(f"  ❌ Dropped (Corrupt/Bogus Source Syntax): {stripped}")
            dropped_count += 1
            continue

        if not SAFE_MAP_PATH_RE.match(target_path):
            print(f"  ❌ Dropped (Dangerous Target Syntax): {stripped}")
            dropped_count += 1
            continue

        if source in seen_sources:
            print(f"  ❌ Dropped (Duplicate Source): {stripped}")
            dropped_count += 1
            continue
        seen_sources.add(source)

        if not has_semi:
            fixed_count += 1

        clean_lines.append(f"    {source} {target_path};\n")

    if dropped_count > 0 and dropped_count >= max(1, len(seen_sources)):
        print(
            f"❌ CRITICAL: Sanitizer dropped {dropped_count} line(s) vs. {len(seen_sources)} kept. "
            "Refusing to overwrite _redirects.map on a generator/sanitizer contract mismatch!"
        )
        sys.exit(1)

    if dropped_count > 0 or fixed_count > 0:
        filepath.write_text("".join(clean_lines), encoding="utf-8")
        print(f"✅ Sanitization complete. Fixed {fixed_count} lines. Dropped {dropped_count} invalid lines.")
    else:
        print("✅ Map file is already pristine.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sanitize Nginx redirect maps.")
    common.add_target_argument(parser)
    args = parser.parse_args()

    target_dir = common.get_target_path(args)
    repo_root = target_dir.parent
    map_file = repo_root / "_redirects.map"
    sanitize_map_file(map_file)


if __name__ == "__main__":
    main()
