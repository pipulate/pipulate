#!/usr/bin/env bash
set -euo pipefail
# Deploy "Brain" to Honeybot
# DEPLOYMENT BOUNDARY (2026-09-13):
# A served body changes when its file is synced; an HTML-only edit does not
# require a NixOS rebuild. Prefer a targeted sync for a body-only change.
# NixOS configuration is merely staged here. Its runtime changes require a
# successful build and activation before an AFTER probe can witness them.
# "Sync Complete" alone proves neither activation nor certificate issuance.

TARGET="mike@192.168.10.100"

# THE INSTALLER LANE (2026-09-29, convicted by release 2.70). Three doors serve
# assets/installer/install.sh: pipulate.com out of the Pipulate.com checkout,
# which release.py's sync_install_sh moves, and npvg.org and qamy.ai out of
# Honeybot's ~/www, which only this file reaches. That release moved one door
# and the Mac read the old header from the other two. One function holds the
# pad list, the full sync calls it below, and `./nixops.sh --installer` runs
# it alone so release.py can move all three doors without staging config or
# sweeping scripts. Body only; no rebuild.
RSYNC_OPTS="-aq"
if [ "${1:-}" = "-v" ] || [ "${1:-}" = "--verbose" ]; then
  RSYNC_OPTS="-av"
  shift
fi

INSTALLER_DOORS="pipulate.com npvg.org qamy.ai levinix.org sunpug.io guerillatech.com rfc9110.org rfc9111.io"
sync_installer() {
  echo "🚀 Syncing installer to home-hosted doors ($INSTALLER_DOORS)..."
  ssh $TARGET "cd ~/www && mkdir -p $INSTALLER_DOORS" || return 1
  for door in $INSTALLER_DOORS; do
    rsync $RSYNC_OPTS assets/installer/install.sh "$TARGET:~/www/$door/install.sh" || return 1
  done
}
sync_good_reads_audio() {
  AUDIO_CACHE="$HOME/.cache/pipulate/good_reads_audio"
  if [ -d "$AUDIO_CACHE" ]; then
    echo "🎧 Syncing Good-Reads Audio Studio (norma + raw) -> $TARGET:~/www/shared_audio/..."
    ssh -o BatchMode=yes -o ConnectTimeout=5 $TARGET "mkdir -p ~/www/shared_audio/norma ~/www/shared_audio/raw"
    if [ -d "$AUDIO_CACHE/norma" ]; then
      rsync $RSYNC_OPTS "$AUDIO_CACHE/norma/" "$TARGET:~/www/shared_audio/norma/"
    fi
    if [ -d "$AUDIO_CACHE/raw" ]; then
      rsync $RSYNC_OPTS "$AUDIO_CACHE/raw/" "$TARGET:~/www/shared_audio/raw/"
    fi
  fi
}
sync_good_reads_sieve_dirs() {
  SIEVE_WWW="$HOME/.cache/pipulate/good_reads_www"
  if [ -d "$SIEVE_WWW/sunpug.io/stories" ]; then
    echo "📚 Syncing 3-2-1 Good-Reads Sieve (sunpug.io [2], rfc9110.org [1], rfc9111.io [1])..."
    ssh -o BatchMode=yes -o ConnectTimeout=5 $TARGET "mkdir -p ~/www/sunpug.io/stories ~/www/rfc9110.org/briefs ~/www/rfc9111.io/briefs"
    rsync --delete $RSYNC_OPTS "$SIEVE_WWW/sunpug.io/stories/" "$TARGET:~/www/sunpug.io/stories/"
    rsync --delete $RSYNC_OPTS "$SIEVE_WWW/rfc9110.org/briefs/" "$TARGET:~/www/rfc9110.org/briefs/"
    rsync --delete $RSYNC_OPTS "$SIEVE_WWW/rfc9111.io/briefs/" "$TARGET:~/www/rfc9111.io/briefs/"
  fi
}
sync_good_reads_sieve() {
  if [ -x ".venv/bin/python" ]; then
    .venv/bin/python scripts/articles/good_reads_sieve.py -t 1
  fi
  sync_good_reads_sieve_dirs
}
sync_patronage_config() {
  PATRONAGE_CFG="$HOME/.config/pipulate/patronage.json"
  PATRONAGE_BUILD="$HOME/.cache/pipulate/patronage"
  mkdir -p "$HOME/.config/pipulate" "$PATRONAGE_BUILD"
  if [ ! -f "$PATRONAGE_CFG" ]; then
    (umask 077 && cat > "$PATRONAGE_CFG" <<'JSON'
{
  "optics_enabled": false,
  "jukebox_checkout_url": "",
  "optics_checkout_url": "",
  "rails": {
    "stripe": "",
    "kofi": "",
    "square": "",
    "bmc": "",
    "venmo": "",
    "optics": ""
  }
}
JSON
    )
    echo "🪙 Seeded off-git patronage config template: $PATRONAGE_CFG"
  fi
  python3 - "$PATRONAGE_CFG" "$PATRONAGE_BUILD" <<'PY'
import json, pathlib, re, sys
cfg_p, out_d = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
url_re = re.compile(r"^https://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+$")
d = json.loads(cfg_p.read_text(encoding="utf-8"))
def clean_url(val, label):
    s = str(val or "").strip()
    if not s:
        return ""
    if not url_re.match(s) or '"' in s or ";" in s or "\\" in s:
        raise SystemExit(f"❌ Refusing unsafe URL in {cfg_p} ({label}): {s!r}")
    return s
optics_on = bool(d.get("optics_enabled", True))
jb = clean_url(d.get("jukebox_checkout_url"), "jukebox_checkout_url")
op = clean_url(d.get("optics_checkout_url"), "optics_checkout_url") if optics_on else ""
map_lines = ["# Generated from ~/.config/pipulate/patronage.json (off-git)"]
if jb:
    map_lines.append(f'"jukebox" "{jb}";')
if op:
    map_lines.append(f'"optics" "{op}";')
(out_d / "patronage_live.map").write_text("\n".join(map_lines) + "\n", encoding="utf-8")
rails_in = d.get("rails") if isinstance(d.get("rails"), dict) else {}
rail_keys = ("stripe", "kofi", "square", "bmc", "venmo", *(["optics"] if optics_on else []))
rails_out = {k: u for k in rail_keys if (u := clean_url(rails_in.get(k), f"rails.{k}"))}
rails_payload = {
    "optics_enabled": optics_on,
    "jukebox_checkout_url": jb,
    "optics_checkout_url": (op or rails_out.get("optics", "")) if optics_on else "",
    "rails": rails_out,
}
(out_d / "patronage_rails.json").write_text(json.dumps(rails_payload, indent=2) + "\n", encoding="utf-8")
PY
  ssh -o BatchMode=yes -o ConnectTimeout=5 "$TARGET" "mkdir -p ~/www/shared_audio/patronage ~/www/mikelev.in/assets/sounds"
  rsync $RSYNC_OPTS "$PATRONAGE_BUILD/" "$TARGET:~/www/shared_audio/patronage/"
  if [ -f "$HOME/.local/share/pipulate/coin.wav" ]; then
    rsync $RSYNC_OPTS "$HOME/.local/share/pipulate/coin.wav" "$TARGET:~/www/mikelev.in/assets/sounds/coin.wav"
  fi
  ssh -o BatchMode=yes -o ConnectTimeout=5 "$TARGET" "chmod 755 ~/www/shared_audio/patronage && chmod 644 ~/www/shared_audio/patronage/* ~/www/mikelev.in/assets/sounds/*.wav 2>/dev/null || true; sudo -n /run/current-system/sw/bin/systemctl reload nginx 2>/dev/null || true"
}
set_optics_enabled() {
  mkdir -p "$HOME/.config/pipulate"
  python3 - "$1" <<'PY'
import json, os, pathlib, sys
cfg_p = pathlib.Path.home() / ".config" / "pipulate" / "patronage.json"
enable = sys.argv[1] == "on"
d = json.loads(cfg_p.read_text(encoding="utf-8")) if cfg_p.is_file() else {
    "jukebox_checkout_url": "", "optics_checkout_url": "",
    "rails": {"stripe": "", "kofi": "", "square": "", "bmc": "", "venmo": "", "optics": ""},
}
d["optics_enabled"] = enable
tmp_p = cfg_p.with_suffix(".json.tmp")
fd = os.open(str(tmp_p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    json.dump(d, f, indent=2)
    f.write("\n")
tmp_p.replace(cfg_p)
PY
  sync_patronage_config
}
if [ "${1:-}" = "--optics-off" ]; then
  set_optics_enabled off
  echo "⏸️  250-USD 911 LLM Optics checkout PAUSED (saved URL preserved off-git; 5-USD tipping stays LIVE)."
  exit 0
fi
if [ "${1:-}" = "--optics-on" ]; then
  set_optics_enabled on
  echo "🟢 250-USD 911 LLM Optics checkout ENABLED & synced live to Honeybot."
  exit 0
fi
if [ "${1:-}" = "--patronage" ]; then
  sync_patronage_config
  echo "✅ Off-git patronage config synced & Nginx reloaded (zero account URLs in git)."
  exit 0
fi
if [ "${1:-}" = "--audio" ]; then
  ssh -o BatchMode=yes -o ConnectTimeout=5 $TARGET "mkdir -p ~/www/qamy.ai" || exit 1
  sync_good_reads_audio
  sync_good_reads_sieve_dirs
  if [ -f "$HOME/.cache/pipulate/brain.zip" ]; then
    rsync $RSYNC_OPTS "$HOME/.cache/pipulate/brain.zip" "$TARGET:~/www/qamy.ai/brain.zip"
  fi
  echo "✅ Audio studio + Good-Reads sieve synced (stream untouched; no rebuild)."
  exit 0
fi
if [ "${1:-}" = "--installer" ]; then
  if sync_installer; then
    echo "✅ Installer synced to $INSTALLER_DOORS (body only; no rebuild)."
    exit 0
  fi
  echo "❌ Installer sync failed; one or more doors still serve the previous file."
  exit 1
fi
if [ "${1:-}" = "--doors" ]; then
  if [ -x ".venv/bin/python" ]; then
    .venv/bin/python scripts/articles/generate_llms_txt.py --doors
  fi
  ssh $TARGET "cd ~/www && mkdir -p $INSTALLER_DOORS"
  for door in $INSTALLER_DOORS; do
    rsync $RSYNC_OPTS "remotes/honeybot/www/$door/" "$TARGET:~/www/$door/"
  done
  sync_installer
  sync_good_reads_audio
  sync_good_reads_sieve
  echo "✅ Doors + audio + installer synced to $INSTALLER_DOORS (body only; no rebuild)."
  exit 0
fi

echo "🚀 Syncing Hooks & Scripts..."
scp -q remotes/honeybot/hooks/post-receive $TARGET:~/git/mikelev.in.git/hooks/post-receive
ssh $TARGET "chmod +x ~/git/mikelev.in.git/hooks/post-receive && mkdir -p ~/www/mikelev.in/scripts ~/www/mikelev.in/imports ~/www/mikelev.in/assets/sounds"
rsync --delete $RSYNC_OPTS remotes/honeybot/scripts/ $TARGET:~/www/mikelev.in/scripts/
rsync $RSYNC_OPTS imports/ascii_displays.py $TARGET:~/www/mikelev.in/imports/
rsync $RSYNC_OPTS assets/sounds/tick.wav $TARGET:~/www/mikelev.in/assets/sounds/tick.wav
rsync $RSYNC_OPTS assets/sounds/ding.wav $TARGET:~/www/mikelev.in/assets/sounds/ding.wav
if [ -f "assets/sounds/dripulate.wav" ]; then
  rsync $RSYNC_OPTS assets/sounds/dripulate.wav $TARGET:~/www/mikelev.in/assets/sounds/dripulate.wav
fi
for chime_wav in quiet_arrive.wav quiet_clear.wav coin.wav; do
  if [ -f "$HOME/.local/share/pipulate/$chime_wav" ]; then
    rsync $RSYNC_OPTS "$HOME/.local/share/pipulate/$chime_wav" "$TARGET:~/www/mikelev.in/assets/sounds/$chime_wav"
  fi
done

echo "🚀 Syncing 8 Domain Doors & Installer..."
if [ -x ".venv/bin/python" ]; then
  .venv/bin/python scripts/articles/generate_llms_txt.py --doors
fi
ssh $TARGET "cd ~/www && mkdir -p $INSTALLER_DOORS"
for door in $INSTALLER_DOORS; do
  rsync $RSYNC_OPTS "remotes/honeybot/www/$door/" "$TARGET:~/www/$door/"
  if [ ! -f "remotes/honeybot/www/$door/favicon.ico" ] && [ -f "favicon.ico" ]; then
    rsync $RSYNC_OPTS favicon.ico "$TARGET:~/www/$door/favicon.ico"
  fi
done
rsync $RSYNC_OPTS AUDIT.md assets/installer/mck.sh "$TARGET:~/www/pipulate.com/"
if [ -f "$HOME/repos/Pipulate.com/key.rot" ]; then
  rsync $RSYNC_OPTS "$HOME/repos/Pipulate.com/key.rot" "$TARGET:~/www/pipulate.com/key.rot"
fi
if [ -f "$HOME/repos/Pipulate.com/AI_CONTEXT.md" ]; then
  rsync $RSYNC_OPTS "$HOME/repos/Pipulate.com/AI_CONTEXT.md" "$TARGET:~/www/pipulate.com/AI_CONTEXT.md"
fi
sync_installer
sync_good_reads_audio
sync_good_reads_sieve
sync_patronage_config

if [ -x ".venv/bin/python" ]; then
  .venv/bin/python -c "import sys, pathlib; sys.path.insert(0, 'scripts/articles'); import common, publishizer; t = common.load_targets().get('1', {}); p = pathlib.Path(t.get('path', '~/repos/trimnoir/_posts')).expanduser(); publishizer.build_brain_archive('1', p)" || true
fi
if [ -f "$HOME/.cache/pipulate/brain.zip" ]; then
  echo "🧠 Syncing 2nd Brain archive (brain.zip)..."
  rsync $RSYNC_OPTS "$HOME/.cache/pipulate/brain.zip" $TARGET:~/www/qamy.ai/brain.zip
  ssh $TARGET "cp -lf ~/www/qamy.ai/brain.zip ~/www/mikelev.in/_site/brain.zip 2>/dev/null || cp -f ~/www/qamy.ai/brain.zip ~/www/mikelev.in/_site/brain.zip"
fi

echo "🚀 Syncing levinux.com deck & NixOS Config..."
LEVINUX_CACHE="$HOME/.cache/pipulate/levinux-assets"
mkdir -p "$LEVINUX_CACHE"
for asset in levinux.png mike-levin-ambigram.svg; do
  if [ ! -f "$LEVINUX_CACHE/$asset" ]; then
    curl -fsSL "https://levinux.com/$asset" -o "$LEVINUX_CACHE/$asset" 2>/dev/null || true
  fi
done
if [ ! -f "$LEVINUX_CACHE/remark-latest.min.js" ]; then
  curl -fsSL "https://remarkjs.com/downloads/remark-latest.min.js" -o "$LEVINUX_CACHE/remark-latest.min.js" 2>/dev/null || true
fi
ssh $TARGET "mkdir -p ~/www/levinux.com"
rsync $RSYNC_OPTS remotes/honeybot/www/levinux.com/ "$LEVINUX_CACHE/" $TARGET:~/www/levinux.com/
if [ ! -f "remotes/honeybot/www/levinux.com/favicon.ico" ] && [ -f "favicon.ico" ]; then
  rsync $RSYNC_OPTS favicon.ico "$TARGET:~/www/levinux.com/favicon.ico"
fi
rsync --delete $RSYNC_OPTS remotes/honeybot/nixos/ $TARGET:~/nixos-config-staged/
ssh $TARGET "sudo -n /run/current-system/sw/bin/systemctl reload nginx 2>/dev/null || true"

echo "✅ Sync Complete."
echo "   To apply NixOS config: ssh -t $TARGET 'sudo cp ~/nixos-config-staged/* /etc/nixos/ && sudo nixos-rebuild switch'"
