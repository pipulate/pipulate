#!/usr/bin/env bash
# The installer behind pipulate.com, npvg.org, qamy.ai, levinix.org, sunpug.io, guerillatech.com, rfc9110.org and rfc9111.io
# ==========================================================================================================================
#
# WELCOME (IF YOU ARE BRAND NEW TO THE COMMAND LINE):
# Nothing is running yet, and nothing has touched your hard drive.
# Adding `| less` at the end of the command line opened this plain-text file
# inside a read-only viewing window so you can read before anything happens:
#      j / k = move down / up one line (the same keys used in the vim editor)
#      d / u = move half a screen down / up
#      /     = search for any word in this file
#      q     = step right back out to the command line, computer untouched
#
# What happens if you later run this with `| bash` instead of `| less`:
#   - It unpacks one self-contained workshop folder into your home directory
#     (for example `~/sunpug`), needs no admin password when Nix is present,
#     and removes cleanly anytime with one command: `rm -rf ~/sunpug`.
#   - Inside that window, plain words unlock durable skills you own outright:
#       journal = open one private plain-text notebook for life in Neovim
#       optics  = see what AI crawlers actually read on any website in 10s
#       stories = listen to the 3-voice audio story loop from the command line
#
# FOR SECURITY, DEVOPS, & ARCHITECTURE REVIEWERS (50 YEARS OF LINDY BEDROCK):
# Created by Mike Levin (mikelev.in). Free Software under AGPL-3.0-or-later.
# Before dismissing a plain-text bootstrap in favor of opaque container layers
# or rented SaaS wrappers, check the half-century primary-source lineage here:
# 1. Inspectable Source Over Black Boxes (Ken Thompson, 1984, "Reflections on
#    Trusting Trust"; Doug McIlroy's 1973 Unix pipes; Richard Stallman's plain-
#    source freedom): a ~350-line script audited in `less` plus a hash-pinned
#    `flake.lock` (Eelco Dolstra's Nix Flakes across Linux, macOS, and WSL2,
#    chosen over Linux-only GNU Guix for cross-platform parity) exposes every
#    dependency that an uninspected `docker pull` or `sudo` agent hides.
# 2. Digital Longevity (Vint Cerf's "Digital Vellum" warning & the Lindy Effect):
#    UTF-8 text files, 1976 `vi` home-row muscle memory, and local `git` history
#    remain readable decades after proprietary cloud dashboards sunset.
# 3. Ratified Web Semantics Over Pre-Render Tax (Roy Fielding, Mark Nottingham,
#    and Julian Reschke — IETF RFC 9110 Section 12 Content Negotiation
#    `Accept: text/markdown` & RFC 9111 Section 4.1 `Vary: Accept` caching):
#    reference harness for bimodal Edge Markdown, chained-DNS / Cloudflare O2O
#    origin logs, and SHA-256 `qamy.ai` archives—retiring $15k/mo browser farms.
#
# RETAINED ADVISORY & CONTACT:
# Advising infrastructure and search leadership on RFC 9110 edge deployment.
# Briefing inquiries: miklevin@gmail.com
# (Requirement: run a baseline wire audit of your edge before requesting a briefing).
#
# Here is the explicit contract of what happens if you choose to run it:
#
# What it does, in order:
#   1. downloads a zip of the repository from github.com;
#   2. unpacks it into ONE folder under your home, named by the door you
#      came through (or by the argument after bash -s);
#   3. writes .door into that folder: the door's name and its words,
#      copied from the table in door_row below;
#   4. saves a read-only deploy key into that folder as .ssh/rot;
#   5. hands off to nix develop, which builds the environment and turns
#      the folder into a git repository that keeps itself updated.
#
# What it touches: that folder, and outside it /nix/store and ~/.cache/nix
# (Nix's own), ~/.cache/uv (the Python packages) and ~/.config/pipulate
# (answers such as whether the voice may speak); on a Mac, also
# ~/.local/share/pipulate. If there is no ~/.ssh/id_rsa, the flake decodes
# the deploy key into it on first entry and, where none is there, sets ssh
# to use it for github.com in ~/.ssh/config and adds github.com to
# ~/.ssh/known_hosts; a key already there is never replaced. A walk's
# browser adds ~/.local/share/undetected_chromedriver, or on a Mac
# ~/Library/Application Support/undetected_chromedriver. Only if Nix is
# missing: the Determinate Systems Nix installer, a system-level change
# that says so when it runs. rm -rf on the folder removes the folder and
# leaves the rest. mck.sh's install offer says the same.
#
# What it reaches: github.com for the zip, pipulate.com for the key, the
# Nix binary cache for the environment, pypi.org for the Python packages,
# and install.determinate.systems only if Nix is missing.
#
# The deploy key is scoped to one repository and read-only. Its ROT13
# wrapper is packaging, not secrecy.
#
# In the folder it installs: AGENTS.md is the map, AUDIT.md answers a
# reviewer's questions about what runs and what leaves the machine, and
# .agents/skills/journal/references/index.md indexes the journal that
# explains why every piece exists.
# 
# This installer uses a "magic cookie" approach to setup a git-based nix flake without 
# requiring git to be available on the host system initially.
#
# === WHY THIS APPROACH WORKS ===
# We want effectively the same path whether it's macOS or Linux (which might include Windows WSL)
# because the value proposition of nix is deterministic behavior solving the "not on my machine" 
# problem. The nix flake provides a normalized version of Linux that runs things identically 
# across all host OSes. The exceptions are exactly that, tiny edge-case areas where we need 
# to insert special handling logic for radical differences in the host OS or hardware, such 
# as taking advantage of CUDA on non-Windows environments and the `--impure` flag needed on macOS.
# We go out of our way to re-unite the paths in all other locations so there is no special 
# host OS handling on core script functionality.
#
# === THE "MAGIC COOKIE" APPROACH ===
# Nix flakes require a git repository to function properly. However, requiring users to have 
# git pre-installed creates a dependency we want to avoid. So instead:
#
# 1. This assets/installer/install.sh script is distributed via curl (highly reliable across systems)
# 2. We download a zip of the repo (more reliable than git clone on diverse systems)
# 3. We extract the zip and place a ROT13-encoded SSH key in the .ssh folder
# 4. We run `nix develop` which activates the flake
# 5. The flake itself handles converting the directory into a proper git repo
#
# This is called a "magic cookie" approach because we provide the initial "cookie" 
# (SSH key + zip contents) that the nix flake later uses to transform itself into 
# a proper git repository with auto-update capabilities.
#
# === IMPORTANT ===
# DO NOT MOVE GIT FUNCTIONALITY INTO THIS SCRIPT. This approach deliberately avoids
# requiring git during the initial setup phase for maximum compatibility across systems.
# The more robust approach is to let nix ensure git is available before attempting any
# git operations in the controlled nix environment.

# THE DOOR TABLE (2026-10-02). One row per door: the folder it installs
# into and the words it uses. A stamped copy of this file picks its row by
# the stamp; an unstamped copy (pipulate.com, or a copy saved and run by
# hand) is the pipulate row. A stamp with no row keeps the old behavior:
# the stamp is the folder, and there are no words. The words are written
# into .door in the new folder; nothing in this script says them out loud.
# A new door is a row here plus a vhost that stamps its name.
door_row() {
  DOOR_FOLDER="$1"
  DOOR_WORKSHOP=""
  DOOR_WELCOME1=""
  DOOR_WELCOME2=""
  DOOR_TAGLINE=""
  case "$1" in
    pipulate)
      DOOR_WORKSHOP="This Local-AI Experimental workshop talks you through steps."
      DOOR_WELCOME1="Welcome. Ready to raise Chip O'Theseus, your Local AI Hermit Crab"
      DOOR_WELCOME2="That moves with you from hardware to hardware without the Cloud."
      DOOR_TAGLINE="Assume models guess at homepages and crawl it from there."
      ;;
    npvg)
      DOOR_WORKSHOP="This Future-Proofing workshop talks you through steps."
      DOOR_WELCOME1="Welcome. Ready to teach you battle-hardened timeless tech"
      DOOR_WELCOME2="Helping you stay relevant and a valuable voice at the table."
      DOOR_TAGLINE="Reproduce it with recipes or the system rots; no in-between."
      ;;
    qamy)
      DOOR_FOLDER="qamyai"
      DOOR_WORKSHOP="This LLM Quality Assurance workshop talks you through steps."
      DOOR_WELCOME1="Welcome. We are ready to Q/A your AI with the Flight Data Recorder (FDR)"
      DOOR_WELCOME2='which is different from Cockpit Voice Recorder (CVR), or "what Claude said".'
      DOOR_TAGLINE="Treat claims as confident hallucination until reproduced."
      ;;
    sunpug)
      DOOR_FOLDER="sunpug"
      DOOR_WORKSHOP="This reproducible POSIX + Nix workshop (called Sun Pug) talks you through steps."
      DOOR_WELCOME1="Run AI workflows across Linux, macOS, and WSL free of vendor lock-in."
      DOOR_WELCOME2="Start with one website audit below, or binge the 3-voice stories."
      DOOR_TAGLINE="Inspect with curl | less first; own the source, the wire, and the flight recorder."
      ;;
    levinix)
      DOOR_FOLDER="levinix"
      DOOR_WORKSHOP="This Write-Once-Run-Anywhere Nix Flake workshop talks you through steps."
      DOOR_WELCOME1="Welcome. Ready to replace bloated Electron containers with deterministic"
      DOOR_WELCOME2="Nix flakes that run identically across Linux, macOS, and WSL."
      DOOR_TAGLINE="One flake.nix, every platform; hardware is just a projection."
      ;;
    guerillatech)
      DOOR_FOLDER="guerillatech"
      DOOR_WORKSHOP="This DIY Bare-Metal Home-Hosting workshop talks you through steps."
      DOOR_WELCOME1="Welcome. Ready to trade fragile Docker Compose sprawl and cloud rent"
      DOOR_WELCOME2="for a declarative NixOS home appliance and live AI-bot observatory."
      DOOR_TAGLINE="Own the metal, read the wire, and broadcast from home."
      ;;
    rfc9110)
      DOOR_FOLDER="rfc9110"
      DOOR_WORKSHOP="This RFC 9110 HTTP Content Negotiation workshop talks you through steps."
      DOOR_WELCOME1="Welcome. Ready to serve clean Markdown to AI agents (Accept: text/markdown)"
      DOOR_WELCOME2="and semantic HTML to human browsers from one canonical URI."
      DOOR_TAGLINE="Speak native HTTP semantics; retire the headless browser tax."
      ;;
    rfc9111)
      DOOR_FOLDER="rfc9111"
      DOOR_WORKSHOP="This RFC 9111 Bimodal Edge-Caching workshop talks you through steps."
      DOOR_WELCOME1="Welcome. Ready to partition your CDN cache with Vary: Accept, User-Agent"
      DOOR_WELCOME2="and retire wasteful dynamic pre-rendering clusters for good."
      DOOR_TAGLINE="Cache both representations at the edge; never pre-render what HTTP can negotiate."
      ;;
  esac
}

# Wait for the complete function body before starting installation.
# A stream cut inside this body cannot execute a partial install.
# Leave the body indentation unchanged, including the embedded ./run heredoc.
main() {
# Detect shell compatibility - pipefail is bash-specific
if [ -z "${BASH_VERSION:-}" ]; then
    echo "❌ Error: This script needs bash, and something other than bash is running it."
    echo "   On Windows WSL and some Linux systems, 'sh' points to dash instead of bash."
    echo ""
    # THE MESSAGE NAMES NO DOOR (2026-09-29): three doors serve this file, and
    # a printed pipulate.com line was wrong at two of them. The line the
    # stranger ran is the only one that is right everywhere.
    echo "   Run the same install line again with bash, not sh, at the end of the pipe:"
    echo "   curl -fsSL <the address you used> | bash${1:+ -s $1}"
    echo ""
    exit 1
fi

# Strict mode (bash-specific features)
set -euo pipefail

# At the beginning, add argument handling
# THE DOOR NAMES THE FOLDER (2026-09-14). One installer file, three addresses
# (qamy.ai joined 2026-09-29): pipulate.com serves this file as-is, and the
# nginx at npvg.org and qamy.ai stamps the placeholder below to "npvg" or
# "qamy" at the door, the way mck.sh's header already
# describes for its trail name. The split spelling of _ph_name is the one
# occurrence a stamp can never touch, so stamped and unstamped copies stay
# distinguishable after substitution. An explicit argument still wins, and
# an unstamped copy falls back to the folder name this script has always
# used, so publishing this before the door exists changes nothing.
# THE DOOR NAMES THE ROW (2026-10-02). The stamp now picks a row in
# door_row, above, and the row names the folder, so a door's folder no
# longer has to be its stamp: qamy.ai still stamps qamy, the word nginx
# writes, and its row installs into qamyai, which said aloud is "QA my
# AI". The two lines below are unchanged.
_tpl_name='__INSTALL_DEFAULT_NAME__'
_ph_name='__INSTALL_DEFAULT_''NAME__'
if [ "$_tpl_name" != "$_ph_name" ]; then
  DOOR="$_tpl_name"
else
  DOOR="pipulate"
fi
door_row "$DOOR"
DEFAULT_NAME="$DOOR_FOLDER"
CUSTOM_NAME="${1:-$DEFAULT_NAME}"  # An argument names the folder; the door names the default

# --- Configuration ---
REPO_USER="miklevin"
REPO_NAME="pipulate"
# Stable URL for the main branch ZIP
ZIP_URL="https://github.com/${REPO_USER}/${REPO_NAME}/archive/refs/heads/main.zip"
# Target directory name - use absolute path to avoid any confusion
TARGET_DIR="${HOME}/${CUSTOM_NAME}"
# Temporary directory for ZIP extraction
TMP_EXTRACT_DIR="${REPO_NAME}-main"
# URL for the ROT13 deploy key
KEY_URL="https://pipulate.com/key.rot"

# --- Helper Functions ---
check_command() {
  if ! command -v "$1" &> /dev/null; then
    echo "Error: Required command '$1' not found. Please install it."
    exit 1
  fi
}

print_separator() {
  echo "--------------------------------------------------------------"
}

# --- Setup Nix Develop Command ---
# Function to get the appropriate nix develop command based on OS
# This is one of the few OS-specific adaptations we need to make
get_nix_develop_cmd() {
  # Add -L to force build logs so the user sees the download progress
  echo "nix develop -L"
}
NIX_DEVELOP_CMD=$(get_nix_develop_cmd)

# --- Display Banner ---
# ONE LINE, NOT A BOX (2026-09-14, the first Mac install from npvg.org). The
# seven-line box printed the same in every world. A stranger needs two
# readings here: which door they came through (BANNER_NAME follows the folder
# the door named) and where the folder lands. The uninstall rides on the same
# line so "yours to delete" is a command rather than a promise. The 2026-08-04
# rulings still hold: the name is CUSTOM_NAME, never a hardcoded product, and
# the retired ancestor identity is never printed.
BANNER_NAME=$(printf '%s' "${CUSTOM_NAME}" | awk '{print toupper(substr($0,1,1)) substr($0,2)}')
echo "${BANNER_NAME} -> ~/${CUSTOM_NAME}   (to remove it later: rm -rf ~/${CUSTOM_NAME})"

# --- Dependency Checks ---
# Note: We check for minimal dependencies that are needed for this phase
# Git is NOT required at this stage - the flake will handle git operations later
check_command "curl"
check_command "unzip"

# The Universe Builder (Nix Foundation Check)
if ! command -v nix &> /dev/null; then
  echo "Nix is not installed. Installing it now with the Determinate Systems installer..."
  curl --proto '=https' --tlsv1.2 -sSf -L https://install.determinate.systems/nix | sh -s -- install
  echo "=================================================================="
  echo "Nix is installed, but this window was opened before it was."
  echo "Close this window, open a new one, and run the install line again:"
  
  # THE MESSAGE NAMES NO DOOR (2026-09-29): see the bash check above.
  echo "(the same curl line you ran, ending in | bash${1:+ -s $1})"
  
  echo "=================================================================="
  exit 0
fi



# --- Target Directory Handling ---
# Check if target directory already exists and gracefully fail
if [ -d "${TARGET_DIR}" ]; then
  echo "❌ Error: Directory '${TARGET_DIR}' already exists."
  echo "   The installer cannot proceed when the target directory already exists."
  echo "   This prevents accidental overwrites of existing data."
  echo
  echo "   To resolve this, you can:"
  echo "   1. Choose a different name: run the same install line ending in | bash -s your-custom-name"
  echo "   2. Remove the existing directory: rm -rf ${TARGET_DIR}"
  echo "   3. Rename the existing directory: mv ${TARGET_DIR} ${TARGET_DIR}.backup"
  echo
  if [ -f "${TARGET_DIR}/flake.nix" ]; then
    echo "   Note: The existing directory appears to be a Pipulate installation."
    echo "   You can start it directly with: cd ${TARGET_DIR} && ${NIX_DEVELOP_CMD}"
  fi
  echo
  exit 1
else
  mkdir -p "${TARGET_DIR}"
fi

# --- Download and Extract ---
# The "magic cookie" approach begins here - downloading the ZIP archive
# This is more reliable across systems than using git directly
# Download to a temporary file
TMP_ZIP_FILE=$(mktemp)
# Ensure temp file is removed on exit
trap 'rm -f "$TMP_ZIP_FILE"' EXIT
curl -L --fail -sS -o "${TMP_ZIP_FILE}" "${ZIP_URL}"

# Create a temporary directory for extraction
TMP_EXTRACT_PATH=$(mktemp -d)
trap 'rm -rf "$TMP_EXTRACT_PATH"; rm -f "$TMP_ZIP_FILE"' EXIT

# Extract into the temporary directory
unzip -q "${TMP_ZIP_FILE}" -d "${TMP_EXTRACT_PATH}"

# Check if extraction created the expected directory
FULL_EXTRACT_DIR="${TMP_EXTRACT_PATH}/${TMP_EXTRACT_DIR}"
if [ ! -d "${FULL_EXTRACT_DIR}" ]; then
  echo "❌ Error: Extraction did not produce the expected directory '${TMP_EXTRACT_DIR}'."
  exit 1
fi

# Move extracted contents into TARGET_DIR
# Using cp first to ensure all files are copied correctly
cp -R "${FULL_EXTRACT_DIR}/." "${TARGET_DIR}/"
rm -f "$TMP_ZIP_FILE"

# --- Navigate Into Project ---
cd "${TARGET_DIR}"

# --- The Door's Row ---
# A dotfile, so the flake's first-entry sweep, which deletes top-level
# names that do not start with a dot, leaves it in place; .gitignore keeps
# it out of git status. Every field is written, empty or not, so a reader
# never has to guess whether a line was skipped.
printf '%s\n' \
  "# Written by the installer: the door this folder came through, and its words. Safe to delete." \
  "door=${DOOR}" \
  "workshop=${DOOR_WORKSHOP}" \
  "welcome=${DOOR_WELCOME1}" \
  "welcome=${DOOR_WELCOME2}" \
  "tagline=${DOOR_TAGLINE}" > .door

# --- Deploy Key Setup ("Magic Cookie") ---
# Part of the "magic cookie" is the SSH key that will allow the flake
# to perform git operations without password prompts
mkdir -p .ssh
# Use curl to fetch the key from the URL and save it to .ssh/rot
SAFE_DOOR="${DOOR//[^a-z0-9_-]/}"
if ! curl -A "sunpug-installer/1.0 (${SAFE_DOOR:-pipulate})" -L -sS --fail -o .ssh/rot "${KEY_URL}"; then
  echo "❌ Error: Failed to download deployment key from ${KEY_URL}."
  # Optional: remove potentially incomplete key file
  rm -f .ssh/rot
  exit 1
fi

# Verify that the downloaded file is not empty
if [ ! -s .ssh/rot ]; then
    echo "❌ Error: Downloaded deployment key file (.ssh/rot) is empty."
    rm -f .ssh/rot # Clean up empty file
    exit 1
fi

chmod 600 .ssh/rot # Important: Set permissions for the raw key file
# THE ONE DISCLOSURE THAT STAYS (2026-09-14). A key landing on a stranger's
# disk is an act worth one plain sentence, and the flake decodes it into
# ~/.ssh/id_rsa on first entry if no key is there. Four lines of mechanism
# became one line of fact; the failure branch above keeps its full message.
echo "Deploy key saved to .ssh/rot (read-only, scoped to this one repository: it lets this folder fetch updates without a GitHub account)."

# --- Trigger Initial Nix Build & Git Conversion ---
# Now we hand over to nix develop, which will activate the flake
# The flake will handle converting this to a proper git repository
echo "To come back later:  cd ~/${CUSTOM_NAME} && nix develop"

# Before the exec command, add:
# THE ARGUMENT NAMES THE LABEL; THE DOOR NAMES THE FOLDER (2026-09-14).
# whitelabel.txt is the app's identity: the banner the flake prints on
# entry, the server's own name, and the database filenames config.py
# derives from it. It used to be written from CUSTOM_NAME unconditionally,
# so a default install from a door that stamps the folder "npvg" would
# have renamed the app Npvg and its databases with it. Now only an
# explicit argument writes it. A default install leaves the file absent,
# and the flake's own first-entry fallback names the app, "Pipulate" for
# any folder without vendor in its name. mck.sh always passes its
# whitelabel as the argument, so the launcher's lane is unchanged. The
# explicit path still announces itself; the default path prints nothing
# here because it did nothing here.
if [ -n "${1:-}" ]; then
  echo "Setting up app identity as '$CUSTOM_NAME'..."
  echo "$CUSTOM_NAME" > "${TARGET_DIR}/whitelabel.txt"
  chmod 644 "${TARGET_DIR}/whitelabel.txt"
  echo "✅ Application identity set."
fi

# Creating the 'Double-Click' Actuator
cat > "${TARGET_DIR}/run" << 'EOL'
#!/usr/bin/env bash
cd "$(dirname "$0")" 
if [[ "$(uname)" == "Darwin" ]]; then
  exec nix develop --impure
else
  exec nix develop
fi
EOL
chmod +x "${TARGET_DIR}/run"

# VERSION LINE REMOVED 2026-08-01, receipt-convicted: this variable was
# assigned here and dereferenced by nothing in this script, while version_sync
# stamped the DOWNSTREAM Pipulate.com copy and release.py's sync then copied
# this file over that copy on the same run -- so the number served to strangers
# stayed frozen at 1.0.2 through a 2.02 release. A label no behavior consumes
# cannot go usefully stale; it can only be wrong. The cure is deletion, not a
# second stamping target: __init__.py holds the single version, and flake.nix
# reads it at eval time. Do not re-add a duplicate here.

# The nix flake will take over from here, handling the git repository setup
# This is the final step of the "magic cookie" approach - letting the controlled
# nix environment handle the git operations
# ONE LINE, BOTH LANES (2026-09-14). The default lane printed four lines here
# that the walk lane printed as one, and the first Mac install from npvg.org
# read all four as narration. Both lanes now get the same true sentence, and
# it names the one thing a stranger cannot see: that the silence about to
# follow is a download, not a hang. The magic-cookie step keeps its own
# verdict line in flake.nix, printed only when the transformation fires.
echo "Hydrating the Nix environment (the first time can take a few minutes)..."

# The Terminal Hand-off:
# We spawn a fresh shell attached directly to the physical terminal. 
# This prevents the macOS SIGTTIN suspension caused by the curl pipe,
# and permanently eliminates the need for the user to type 'cd'.
# INSTALL-ONLY MODE (added 2026-08-01 for the MCK launcher). When a caller
# exports PIPULATE_INSTALL_ONLY=1, do the setup AND the environment hydration
# and then RETURN, instead of opening an interactive workshop the caller
# cannot resume from.
#
# GRACEFUL BY CONSTRUCTION: an older served copy of this script ignores an
# unknown environment variable and behaves exactly as it always has, so a
# launcher may set this unconditionally with no version detection.
#
# WHY .#quiet AND NOT THE DEFAULT SHELL: the default shellHook ends in
# `python server.py` in the foreground, so `nix develop --command` would start
# the server rather than return. .#quiet has no server, no JupyterLab and no
# boot menu -- but it also deliberately sets the venv up WITHOUT populating it
# (the uv lines live in runScript), so the install step is run explicitly here.
#
# NAMED LIMITATION, stated rather than discovered: .#quiet also skips the
# flake's gitUpdateLogic, so a workshop hydrated only through this path is not
# yet a git repository and does not auto-update. The magic-cookie
# transformation fires on the first plain `nix develop` in that folder. Riding
# a trail does not need it.
if [ "${PIPULATE_INSTALL_ONLY:-0}" = "1" ]; then
  IMPURE_FLAG=""
  if [ "$(uname -s)" = "Darwin" ]; then
    IMPURE_FLAG="--impure"
  fi
  # LD_LIBRARY_PATH="" IS LOAD-BEARING, and its absence is INVISIBLE to the
  # audience this script ships to. The Pipulate dev shell front-loads its own
  # python, openssl and glibc into LD_LIBRARY_PATH, and the interactive nix
  # wrapper that neutralizes it is a shell FUNCTION -- functions do not export,
  # so no child process inherits the protection while every child inherits the
  # pollution. Convicted 2026-08-01: this branch printed three "version not
  # found" lines from the nix binary and exited 1, inside a workshop, while the
  # identical branch would have succeeded for a stranger on a clean shell.
  # Clearing the variable is a no-op on a clean shell, so the defensive
  # spelling costs nothing and the undefended spelling costs an entire lane.
  ( cd "${TARGET_DIR}" && LD_LIBRARY_PATH="" ${NIX_DEVELOP_CMD} ${IMPURE_FLAG} .#quiet --command bash -c 'uv pip install -r requirements.txt --quiet && uv pip install -e . --no-deps --quiet' )
  echo "Environment hydrated at ${TARGET_DIR}."
  echo "It becomes a git repository that keeps itself updated the first time you run nix develop in it."
  exit 0
fi

# THE SHIM ON THIS LANE TOO (convicted 2026-09-14, operator's lane). The
# install-only branch above got its inline LD_LIBRARY_PATH clear on
# 2026-08-01; this hand-off never did, and the first curl|bash run from
# INSIDE a workshop shell died the moment it reached nix develop, with
# libssl and glibc version errors from the shell's own library path. THE
# UNEXPORTED-SHIM RULE, same disease, other lane: the interactive nix()
# wrapper is a function no child inherits, every child inherits the
# pollution, and a stranger on a clean shell never sees any of it -- which
# is why it survived six weeks and two witnessed installs. The empty
# assignment is a no-op on a clean shell, so it costs a stranger nothing.
if [ -c /dev/tty ]; then
    bash -c "cd '${TARGET_DIR}' && LD_LIBRARY_PATH='' ${NIX_DEVELOP_CMD}" < /dev/tty
else
    # Fallback for highly restricted environments
    cd "${TARGET_DIR}" && LD_LIBRARY_PATH="" ${NIX_DEVELOP_CMD}
fi
}

# THE CALL LINE IS INSIDE A FENCE TOO (2026-09-13). A stream that ends on
# exactly the word main, its arguments cut off, would run a complete install
# under the DEFAULT name. A brace group turns any cut before the closing
# brace into a syntax error, the same guard nvm's installer wraps around its
# whole file. main is still called unconditionally, so -e is preserved
# inside it, and exit carries main's status out of the group unchanged.
{ main "$@"; exit; }
