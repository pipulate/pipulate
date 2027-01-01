# Is this just about macOS and Linux? Or is it about Windows too?                     Impervious to Decay   
#  ____  _             _       _         ____       _                                     ___________          .--.
# |  _ \(_)_ __  _   _| | __ _| |_ ___  |  _ \ _ __(_)_ __ ___   ___     ,--./,-.     C  |     |  Nix|  Free  |o_o |
# | |_) | | '_ \| | | | |/ _` | __/ _ \ | |_) | '__| | '_ ` _ \ / _ \   / #      \    l  |     |     |        |:_/ |
# |  __/| | |_) | |_| | | (_| | ||  __/ |  __/| |  | | | | | | |  __/  |          |   o  |_____|_____|  O    //   \ \
# |_|   |_| .__/ \__,_|_|\__,_|\__\___| |_|   |_|  |_|_| |_| |_|\___|   \        /    s  |macOS|     |  p   (|     | )           
#         |_|                                                            `._,._,'     e  |Windows/WSL|  e  /'\_   _/`\           
#             Welcome to Pipulate Prime IaC, a multi-platform app;                    d  |_____|_____|  n  \___)=(___/           
#             Your intro to your "Write once run anywhere" future!                                                                                           
#             Built on a *very good* "No Problem" framework (NPvg)                    HW Decays Over Time 
#
# ==============================================================================
# PIPULATE PRIME NIX FLAKE - "MAGIC COOKIE" AUTO-UPDATING SYSTEM
# ==============================================================================
# 
# This flake is the second half of the "magic cookie" installation system.
# It works together with the assets/installer/install.sh script (hosted at pipulate.com) to:
#
# 1. Transform a non-git directory into a proper git repository
# 2. Enable forever-forward git-pull auto-updates
# 3. Provide a consistent development environment across macOS, Windows (WSL2) and Linux
#
# === THE "MAGIC COOKIE" CONCEPT ===
# The "magic cookie" approach solves a bootstrapping problem:
# - Nix flakes require a git repository to function properly
# - We can't rely on git being available on all systems during initial install
# - We want a simple one-line curl|sh installation that works everywhere
#
# The solution:
# 1. assets/installer/install.sh downloads a ZIP archive (no git required)
# 2. assets/installer/install.sh extracts the ZIP and adds a ROT13-encoded SSH key
# 3. assets/installer/install.sh runs `nix develop` to activate this flake
# 4. THIS FLAKE detects non-git directories and transforms them into git repos
# 5. Auto-updates are enabled through git pulls in future nix develop sessions
#
# === CURRENT IMPLEMENTATION ===
# The flake now fully implements the "magic cookie" functionality:
# - Detects non-git directories and transforms them into git repositories
# - Preserves critical files during transformation:
#   * whitelabel.txt (maintains app identity)
#   * .ssh directory (preserves credentials)
#   * .venv directory (preserves virtual environment)
# - Creates backups before transformation
# - Performs automatic git pulls to keep the installation up to date
# - Switches to SSH-based git operations when SSH keys are available
#
# === REPOSITORY AWARENESS ===
# This flake is part of the target pipulate project repo at:
# /home/mike/repos/pipulate/flake.nix
#
# This is different from the installer script which lives at:
# /home/mike/repos/Pipulate.com/assets/installer/install.sh
#
# When a user runs:
#
#     curl -fsSL https://pipulate.com/install.sh | bash
#
# The installer downloads this flake as part of the ZIP archive.
# Most modern development is done on Linux, but Macs are Unix. If you think Homebrew and Docker
# are the solution, you're wrong. Welcome to the world of Nix Flakes! This file defines a complete,
# reproducible development environment. It's like a recipe for your perfect workspace, ensuring
# everyone on your team has the exact same setup, every time. As a bonus, you can use Nix flakes on
# Windows under WSL. Plus, whatever you make will be deployable to the cloud.
{
  # This description helps others understand the purpose of this Flake
  description = "A flake that reports the OS using separate scripts with optional CUDA support and unfree packages allowed.";
  # Inputs are the dependencies for our Flake
  # They're pinned to specific versions to ensure reproducibility
  inputs = {
    # nixpkgs is the main repository of Nix packages
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    # flake-utils provides helpful functions for working with Flakes
    flake-utils.url = "github:numtide/flake-utils";
  };
  # Outputs define what our Flake produces
  # In this case, it's a development shell that works across different systems
      outputs = { self, nixpkgs, flake-utils }:
      let
        # TRUE SINGLE SOURCE OF TRUTH: Read version and description directly from __init__.py
        # No manual editing of this file needed - everything comes from __init__.py
        initPyContent = builtins.readFile ./__init__.py;
        # Extract __version__ from __init__.py
        versionMatch = builtins.match ".*__version__[[:space:]]*=[[:space:]]*[\"']([^\"']+)[\"'].*" initPyContent;
        versionNumber = if versionMatch != null then builtins.head versionMatch else "unknown";
        # Extract __version_description__ from __init__.py  
        # DOUBLE-QUOTE ONLY (2026-08-04, first-contact convicted on macOS). The
        # character class excluded the apostrophe from the CAPTURE, so a
        # description containing one was silently TRUNCATED at it: So'wI' chu'
        # became So, and the banner read `Version: 2.04 (So)` on every shell
        # entry -- a wrong-but-plausible label that reads as a deliberately terse
        # description. THE LAST-INCH RULE with a regex as the last inch: every
        # mechanism upstream was correct and only the string nobody audits was
        # damaged. __init__.py always writes this value in double quotes, so
        # match double quotes only and let apostrophes through. __version__ above
        # is left alone on purpose -- a version number cannot contain a quote, so
        # its looser class has no failure mode to fix, and a second edit there
        # would be change without a conviction behind it.
        descMatch = builtins.match ".*__version_description__[[:space:]]*=[[:space:]]*\"([^\"]+)\".*" initPyContent;
        versionDesc = if descMatch != null then builtins.head descMatch else null;
        # Combine version and description
        version = if versionDesc != null then "${versionNumber} (${versionDesc})" else versionNumber;
      in
    flake-utils.lib.eachDefaultSystem (system:
      let
        # We're creating a custom instance of nixpkgs
        # This allows us to enable unfree packages like CUDA
        pkgs = import nixpkgs {
          inherit system;
          config = {
            allowUnfree = true;  # This is necessary for CUDA support
          };
        };
        # These helpers let us adjust our setup based on the OS
        isDarwin = pkgs.stdenv.isDarwin;
        isLinux = pkgs.stdenv.isLinux;
        # Define a static workspace name to prevent random file generation
        jupyterWorkspaceName = "pipulate-main";



        # --- 🧠 2ND BRAIN CORPUS CONFIGURATION ---
        defaultPostsDir = "$HOME/repos/trimnoir/_posts";
        hydratedBrainDir = "$HOME/.local/share/pipulate/brain/_posts";
        defaultBrainUrl = "https://mikelev.in/brain.zip";
        # --- 🌐 BROWSER TAB CONFIGURATION ---
        autoOpenJupyter = "false";
        autoOpenFastHTML = "true";
        fastHtmlOpenDelay = "0";  # Seconds to delay FastHTML tab if both are true
        startJupyter = "false";

        # --- CORRECTED: Declarative list for notebooks to copy ---
        notebookFilesToCopy = [
          {
            source = "assets/nbs/imports/core_sauce.py";
            dest = "Workshop/personal/Notebooks/imports/core_sauce.py";
            desc = "the unified core workflow engine";
          }
          {
            source = "assets/nbs/imports/url_inspect_sauce.py";
            dest = "Workshop/personal/Notebooks/imports/url_inspect_sauce.py";
            desc = "a local 'url_inspect_sauce.py' source of secret sauce";
          }
          {
            source = "assets/nbs/imports/faq_writer_sauce.py";
            dest = "Workshop/personal/Notebooks/imports/faq_writer_sauce.py";
            desc = "a local 'faq_writer_sauce.py' source of secret sauce";
          }
          {
            source = "assets/nbs/imports/gap_analyzer_sauce.py";
            dest = "Workshop/personal/Notebooks/imports/gap_analyzer_sauce.py";
            desc = "a local 'gap_analyzer_sauce.py' source of secret sauce";
          }
          {
            source = "assets/nbs/imports/videditor_sauce.py";
            dest = "Workshop/personal/Notebooks/imports/videditor_sauce.py";
            desc = "a local 'videditor_sauce.py' source of secret sauce";
          }
          {
            source = "assets/nbs/Advanced_Notebooks/01_URLinspector.ipynb";
            dest = "Workshop/personal/Notebooks/01_URLinspector.ipynb";
            desc = "a local 'URL-by-URL auditor.' derived from FAQuilizer";
          }
          {
            source = "assets/nbs/Advanced_Notebooks/02_FAQuilizer.ipynb";
            dest = "Workshop/personal/Notebooks/02_FAQuilizer.ipynb";
            desc = "a local 'FAQuilizer' simple workflow";
          }
          {
            source = "assets/nbs/Advanced_Notebooks/03_GAPalyzer.ipynb";
            dest = "Workshop/personal/Notebooks/03_GAPalyzer.ipynb";
            desc = "a local 'Competitor Gap Analyzer.' advanced workflow";
          }
          {
            source = "assets/nbs/Advanced_Notebooks/04_VIDeditor.ipynb";
            dest = "Workshop/personal/Notebooks/04_VIDeditor.ipynb";
            desc = "a local 'NoGooey Video Editor.'";
          }
          {
            source = "assets/nbs/Educational_Notebooks/Truth_Actually.ipynb";
            dest = "Workshop/personal/Notebooks/Truth_Actually.ipynb";
            desc = "the Player Piano Test, an interactive actuator-literacy lesson";
          }
        ];

        # Convert the Nix list to a string that Bash can loop over
        notebookFilesString = pkgs.lib.concatStringsSep "\n" (
          map (file: "${file.source};${file.dest};${file.desc}") notebookFilesToCopy
        );

        # Real commands, not shell functions, so Python-spawned `!` commands in
        # context.txt inherit them through PATH just like interactive Bash does.
        postsCommand = pkgs.writeShellScriptBin "posts" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "posts: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          cd "$root/scripts/articles"
          # Non-interactive default target 1 when no -t/--target is supplied;
          # direct `python lsa.py` keeps its interactive selector.
          PIPULATE_DEFAULT_TARGET=1 exec "$python_bin" lsa.py "$@"
        '';

        # THE `c`-TWIN OF `posts` (mirrors rgx -> rgxc, same suffix grammar).
        # Same corpus, same selection flags, plus each article's holographic
        # shard (keywords + summary) read from _context/<stem>.json.
        #
        # WHY THIS IS THE ONLY LENS THAT FITS: a single recent article can run
        # 180k+ tokens, so `posts 20` names ~1.5M tokens of work you cannot
        # load. Twenty shards is ~1.6k. The shard is the article's own lossy
        # compression, and this command is the only way to read three weeks of
        # work in one context window.
        #
        # A COMMAND, NOT A FUNCTION, for the same reason `posts` is one: a `!`
        # chisel-strike in context.txt spawns a non-interactive child that
        # inherits PATH and never inherits functions, so `! postsc 5` resolves
        # in child shells too. Forwarding is total, so `-t`, `--reverse`,
        # `--match`, `--slugs` and the bare-N positional all still work, and
        # `posts` still owns the -t default so lsa.py never sees two of them.
        #
        # SILENT DEGRADATION, NAMED HERE SO IT IS NEVER DIAGNOSED TWICE:
        # print_shard_header returns quietly when the shard file is missing, so
        # a listing with no kw/sum lines means contextualizer.py has not run for
        # those articles -- NOT that this flag is broken.
        # SECOND SILENT MODE, OBSERVED 2026-08-06: --fmt dated-slugs (and any
        # non-full format) does not render shards at all, so `postsc --fmt
        # dated-slugs N` prints EXACTLY what a shard-less corpus prints. Two
        # causes, one printout -- THE DISCRIMINATION QUESTION fails on that
        # command, and the wrong diagnosis (contextualizer never ran) is the
        # one a reader reaches for first. Diagnose missing shards in FULL
        # format only.
        postscCommand = pkgs.writeShellScriptBin "postsc" ''
          set -euo pipefail
          exec ${postsCommand}/bin/posts --shards "$@"
        '';

        # THE `book` AND `brain` COMMANDS: Identical 2nd-Brain spine & corpus
        # hydrator. On Prime (where defaultPostsDir exists), streams the local
        # spine immediately in ~0.4s. On any stranger's machine (or when --sync
        # is passed), fetches/updates brain.zip from Honeybot into
        # ~/.local/share/pipulate/brain/_posts using curl -z conditional HTTP
        # caching, extracts with stdlib zipfile, and streams the book spine.
        brainSyncAndBookScript = ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "brain: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          primary_dir="''${PIPULATE_DEFAULT_POSTS_DIR:-${defaultPostsDir}}"
          brain_dir="''${PIPULATE_BRAIN_DIR:-${hydratedBrainDir}}"
          brain_url="''${PIPULATE_BRAIN_URL:-${defaultBrainUrl}}"
          force_sync=0
          forward_args=()
          for arg in "$@"; do
            case "$arg" in
              --sync|--update) force_sync=1 ;;
              *) forward_args+=("$arg") ;;
            esac
          done
          need_sync=0
          if [ "$force_sync" -eq 1 ]; then
            need_sync=1
          elif [ ! -d "$primary_dir" ]; then
            if [ ! -d "$brain_dir" ] || [ -z "$(ls -A "$brain_dir"/*.md 2>/dev/null || true)" ]; then
              need_sync=1
            elif [ -t 1 ] && [ "''${#forward_args[@]}" -eq 0 ]; then
              need_sync=1
            fi
          fi
          if [ "$need_sync" -eq 1 ]; then
            brain_root="$(dirname "$brain_dir")"
            zip_file="$brain_root/brain.zip"
            mkdir -p "$brain_root"
            prev_mtime=0
            if [ -f "$zip_file" ]; then
              prev_mtime=$(stat -c %Y "$zip_file" 2>/dev/null || stat -f %m "$zip_file" 2>/dev/null || echo 0)
            fi
            echo "🧠 Checking 2nd Brain corpus at $brain_url ..." >&2
            curl_args=(-fSLR --connect-timeout 10)
            if [ -f "$zip_file" ]; then
              curl_args+=(-z "$zip_file")
            fi
            if ${pkgs.curl}/bin/curl "''${curl_args[@]}" -o "$zip_file" "$brain_url"; then
              new_mtime=$(stat -c %Y "$zip_file" 2>/dev/null || stat -f %m "$zip_file" 2>/dev/null || echo 1)
              if [ "$new_mtime" != "$prev_mtime" ] || [ ! -d "$brain_dir" ]; then
                "$python_bin" -m zipfile -e "$zip_file" "$brain_root"
                echo "✅ 2nd Brain hydrated in $brain_dir (try: rgx dystopia eunuch | postsc 10 | markov)" >&2
              else
                echo "✅ 2nd Brain already up to date ($brain_dir)." >&2
              fi
            else
              echo "⚠️ Could not fetch $brain_url (offline or not yet published)." >&2
              if [ ! -d "$brain_dir" ] && [ ! -d "$primary_dir" ]; then
                exit 1
              fi
            fi
          fi
          exec ${postsCommand}/bin/posts --reverse --fmt dated-slugs "''${forward_args[@]}"
        '';

        bookCommand = pkgs.writeShellScriptBin "book" brainSyncAndBookScript;
        brainCommand = pkgs.writeShellScriptBin "brain" brainSyncAndBookScript;

        # THE `latest` AND `postsb` COMMANDS: Emit the full markdown body of
        # the newest article (or N newest with `latest N`, or a Python slice
        # like `latest -6:-2` / `postsb -6:-2`) for `! latest` / `! postsb`
        # in context.txt and interactive shells alike.
        latestCommand = pkgs.writeShellScriptBin "latest" ''
          set -euo pipefail
          exec ${postsCommand}/bin/posts --fmt body "$@"
        '';

        postsbCommand = pkgs.writeShellScriptBin "postsb" ''
          set -euo pipefail
          exec ${postsCommand}/bin/posts --fmt body "$@"
        '';

        # THE `markov` COMMAND: Online streaming ML (`river`) + 1st/2nd-order
        # Markov transition matrix lens over article shards or any numeric/state
        # series file for `! markov` in context.txt and interactive shells.
        markovCommand = pkgs.writeShellScriptBin "markov" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "markov: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/markov.py" "$@"
        '';

        # THE `swat` COMMAND: 7-at-one-swat JSON dry-run lens over autognome.py
        # usable from any directory in interactive shells and `! swat` in context.txt.
        swatCommand = pkgs.writeShellScriptBin "swat" ''
          set -euo pipefail
          exec ${pkgs.python312}/bin/python /home/mike/repos/nixos/autognome.py --dry-run "$@"
        '';

        # THE `404` COMMAND: One-word iterative non-pirate 404 healer.
        # Packaged as a derivation (POSIX shell forbids all-digit function names)
        # so bare `404`, `404 --verify`, `404 --push`, and `! 404 --verify` work everywhere.
        heal404Command = pkgs.writeShellScriptBin "404" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "404: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          if [ "$#" -eq 0 ]; then
            exec "$python_bin" "$root/scripts/articles/extract_404_ghosts.py" --heal
          else
            exec "$python_bin" "$root/scripts/articles/extract_404_ghosts.py" "$@"
          fi
        '';
        uncloakCommand = pkgs.writeShellScriptBin "uncloak" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "uncloak: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/uncloak.py" "$@"
        '';

        # THE `norma` COMMAND: 1-word Norma Centroid Storytime backfill & plunger.
        # `norma` lists the newest-first un-minted queue; `norma next` pulls the
        # newest un-minted post onto the clipboard; `norma save` validates & saves
        # the Socratic parable from clipboard into `_posts/_abstracts/` + stamps coin.
        normaCommand = pkgs.writeShellScriptBin "norma" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "norma: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          case "''${1:-}" in
            next|pull)
              shift
              exec "$python_bin" "$root/scripts/articles/norma_extract.py" --next --copy "$@"
              ;;
            save)
              shift
              exec "$python_bin" "$root/scripts/articles/norma_extract.py" --save-clipboard "$@"
              ;;
            chart)
              shift
              case "''${1:-}" in
                next|pull)
                  shift
                  exec "$python_bin" "$root/scripts/articles/norma_extract.py" --next --chart "$@"
                  ;;
                \#[0-9]*|[0-9]*)
                  aid="''${1#\#}"
                  shift
                  exec "$python_bin" "$root/scripts/articles/norma_extract.py" --chart -s "#$aid" "$@"
                  ;;
              esac
              exec "$python_bin" "$root/scripts/articles/norma_extract.py" --chart "$@"
              ;;
            \#[0-9]*|[0-9]*)
              aid="''${1#\#}"
              shift
              exec "$python_bin" "$root/scripts/articles/norma_extract.py" -s "#$aid" --copy "$@"
              ;;
            *)
              exec "$python_bin" "$root/scripts/articles/norma_extract.py" "$@"
              ;;
          esac
        '';
        storiesCommand = pkgs.writeShellScriptBin "stories" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "stories: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/articles/audioizer.py" --listen "$@"
        '';
        opticsCommand = pkgs.writeShellScriptBin "optics" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "optics: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/optics_deed.py" "$@"
        '';

        # THE `pyprobe` COMMAND: Tempered probe harness usable as bare `pyprobe '...'`
        # in interactive shells and `! pyprobe '...'` in context.txt receipts.
        pyprobeCommand = pkgs.writeShellScriptBin "pyprobe" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "pyprobe: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/pyprobe.py" "$@"
        '';

        # THE `radar` COMMAND: Post-GSC Compound-Key referral & velocity lens.
        # `radar [DAYS]` shows discoveries; `radar ai [top] [DAYS]` and
        # `radar links [top] [DAYS]` show per-URL or per-domain velocity.
        radarCommand = pkgs.writeShellScriptBin "radar" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "radar: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          py_args=(--radar)
          while [ "$#" -gt 0 ]; do
            case "$1" in
              ai|search) py_args+=(--ai); shift ;;
              links|web) py_args+=(--links); shift ;;
              top|domains|domain|rollup|sum) py_args+=(--by-domain); shift ;;
              -h|--help|help|\?)
                printf "%s\n" \
                  "========================================================================" \
                  "📡 POST-GSC REFERRAL & VELOCITY RADAR (First-Party Origin Telemetry)" \
                  "------------------------------------------------------------------------" \
                  "COMMANDS (Default window: 30d; pass DAYS e.g. 365 anywhere)" \
                  "  radar [DAYS]            Newest (ref_apex -> URL) edge discoveries" \
                  "  radar ai [DAYS]         Search & AI per-URL velocity + 7d delta" \
                  "  radar ai top [DAYS]     Search & AI per-company velocity rollup" \
                  "  radar links [DAYS]      Clickable web per-URL velocity + 7d delta" \
                  "  radar links top [DAYS]  Clickable web per-domain velocity rollup" \
                  "------------------------------------------------------------------------" \
                  "METRICS DECODER (SQLite compound-key logs; zero SERP scraping)" \
                  "  N / P / hum    Total hits | Unique daily IPs | Human browser hits" \
                  "  /d & 7d=/d     Observed daily rate vs. last-7-day daily rate" \
                  "  [+Δ/d]         7d acceleration (7d/d minus prior baseline /d)" \
                  "  urls / days    Distinct landing URLs hit | Active referral days" \
                  "========================================================================"
                exit 0 ;;
              *)
                if [[ "$1" =~ ^[0-9]+$ ]]; then py_args+=(--days "$1"); shift
                else py_args+=("$@"); break; fi ;;
            esac
          done
          exec "$python_bin" "$root/scripts/markov.py" "''${py_args[@]}"
        '';

        # THE `dots` COMMAND: Dual-Head Idea-Refinery Kata (Forward ! latest +
        # Retrograde norma cones + ! markov Section 5 demand). `dots radar` prints
        # the compact scoreboard; `dots raw` prints full seeds; bare `dots`
        # compiles DOTS_PROMPT + DOTS_CHOP onto the OS clipboard.
        dotsCommand = pkgs.writeShellScriptBin "dots" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "dots: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          mode="compile"; fwd=()
          while [ "$#" -gt 0 ]; do
            case "$1" in
              -h|--help|help|guide|--guide) mode="direct"; fwd+=("--guide"); shift ;;
              doc|docs|doc-md|--doc-md) mode="direct"; fwd+=("--doc-md"); shift ;;
              30and3|30-and-3) mode="direct"; fwd+=("--section" "30and3"); shift ;;
              nextsteps|next-steps) mode="direct"; fwd+=("--section" "nextsteps"); shift ;;
              polish|all) mode="direct"; fwd+=("--section" "$1"); shift ;;
              -s|--section)
                mode="direct"
                if [ "$#" -lt 2 ]; then fwd+=("$1"); shift; else fwd+=("$1" "$2"); shift 2; fi ;;
              radar|--radar)
                if [ "$mode" = "direct" ]; then fwd+=("--radar"); else mode="radar"; fi; shift ;;
              raw|--raw) mode="raw"; shift ;;
              --compile) mode="compile"; shift ;;
              --dry-compile)
                if [ "$mode" = "direct" ]; then fwd+=("--dry-compile"); else mode="dry-compile"; fi; shift ;;
              -t|--target|-o|--output|-p|--profile|--reason|--extra-prompt|--extra-prompt-file|--bumper|--arg)
                if [ "$#" -lt 2 ]; then fwd+=("$1"); shift; else fwd+=("$1" "$2"); shift 2; fi ;;
              --) shift; fwd+=("$@"); break ;;
              *) fwd+=("$1"); shift ;;
            esac
          done
          case "$mode" in
            direct) exec "$python_bin" "$root/scripts/articles/dots_extract.py" "''${fwd[@]}" ;;
            radar) exec "$python_bin" "$root/scripts/articles/dots_extract.py" --radar "''${fwd[@]}" ;;
            raw) exec "$python_bin" "$root/scripts/articles/dots_extract.py" "''${fwd[@]}" ;;
            dry-compile) exec "$python_bin" "$root/scripts/articles/dots_extract.py" --compile --dry-compile "''${fwd[@]}" ;;
            *) cd "$root" && exec "$python_bin" "$root/scripts/articles/dots_extract.py" --compile "''${fwd[@]}" ;;
          esac
        '';

        # OPERATION WEEBO (Planck-quanta media overlay commands):
        # - `weebo [name|path] [sec]` pops a 1:1 native-pixel, alpha-transparent
        #   overlay locally on Pipulate Prime and enrolls any explicit file path
        #   into ~/.local/share/pipulate/weebo/ (outside git).
        # - `weeboh [name|path] [sec]` deliberately stages the asset to Honeybot's
        #   ~/www/mikelev.in/assets/weebo/ library and pops it live on :10.0.
        # - `weebol` lists the Wax Seal + all assets in Prime's local Weebo library.
        weeboCommand = pkgs.writeShellScriptBin "weebo" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "weebo: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/weebo.py" "$@"
        '';

        weebohCommand = pkgs.writeShellScriptBin "weeboh" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "weeboh: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/weebo.py" --remote "$@"
        '';

        weebolCommand = pkgs.writeShellScriptBin "weebol" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "weebol: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/weebo.py" --list "$@"
        '';
        chimeCommand = pkgs.writeShellScriptBin "chime" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "chime: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/articles/common.py" --broadcast watch chime "$@"
        '';
        ytpinCommand = pkgs.writeShellScriptBin "ytpin" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "ytpin: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/articles/common.py" --broadcast pin "$@"
        '';
        studioCommand = pkgs.writeShellScriptBin "studio" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "studio: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/studio.py" "$@"
        '';
        # PORT-SCOPED SERVER REAPER: stops only the Pipulate server matching $1
        # (and optional tmux session $2), leaving sibling ports such as :5002 untouched.
        stopPortScript = pkgs.writeShellScript "pipulate-stop-port" ''
          set -uo pipefail
          target_port="''${1:-5001}"
          tmux_session="''${2:-}"
          had_tmux=0
          if [ -n "$tmux_session" ] && ${pkgs.tmux}/bin/tmux has-session -t "$tmux_session" 2>/dev/null; then
            ${pkgs.tmux}/bin/tmux kill-session -t "$tmux_session" 2>/dev/null || true
            had_tmux=1
          fi
          if ${pkgs.python312}/bin/python - "$target_port" << "PYEOF"
          import os
          import pathlib
          import signal
          import subprocess
          import sys
          import time

          target = str(sys.argv[1]).strip()
          my_pid = os.getpid()
          killed = set()
          proc_root = pathlib.Path("/proc")
          if proc_root.is_dir():
              for entry in proc_root.iterdir():
                  if not entry.name.isdigit():
                      continue
                  pid = int(entry.name)
                  if pid == my_pid:
                      continue
                  try:
                      cmdline = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
                      if "server.py" not in cmdline or "python" not in cmdline:
                          continue
                      env_raw = (entry / "environ").read_bytes().split(b"\x00")
                      port_val = "5001"
                      for item in env_raw:
                          if item.startswith(b"PIPULATE_PORT="):
                              cand = item.split(b"=", 1)[1].decode("utf-8", "ignore").strip()
                              if cand.isdigit():
                                  port_val = cand
                              break
                      if port_val == target:
                          os.kill(pid, signal.SIGTERM)
                          killed.add(pid)
                  except OSError:
                      continue
          else:
              try:
                  out = subprocess.run(
                      ["lsof", "-nP", "-iTCP:" + target, "-sTCP:LISTEN", "-t"],
                      capture_output=True,
                      text=True,
                      timeout=3,
                  ).stdout.splitlines()
                  for tok in out:
                      if tok.strip().isdigit():
                          pid = int(tok.strip())
                          cmd = subprocess.run(
                              ["ps", "-p", str(pid), "-o", "command="],
                              capture_output=True,
                              text=True,
                              timeout=2,
                          ).stdout
                          if "server.py" in cmd or "python" in cmd:
                              os.kill(pid, signal.SIGTERM)
                              killed.add(pid)
              except Exception:
                  pass

          if killed:
              deadline = time.time() + 2.0
              alive = list(killed)
              while time.time() < deadline and alive:
                  still = []
                  for pid in alive:
                      try:
                          os.kill(pid, 0)
                          still.append(pid)
                      except OSError:
                          pass
                  alive = still
                  if alive:
                      time.sleep(0.1)
              for pid in alive:
                  try:
                      os.kill(pid, signal.SIGKILL)
                  except OSError:
                      pass
          sys.exit(0 if killed else 1)
          PYEOF
          then
            exit 0
          fi
          [ "$had_tmux" -eq 1 ] && exit 0 || exit 1
        '';
        # THE STAGE APPLIANCE (`stage`): runs a second, Watchdog-free Pipulate
        # server on :5002 from a detached git worktree with isolated SQLite data/
        # so live-stream punch-throughs never restart while :5001 is edited.
        stageCommand = pkgs.writeShellScriptBin "stage" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          workshop_port="''${PIPULATE_PORT:-5001}"
          stage_port="''${PIPULATE_STAGE_PORT:-5002}"
          stage_dir="''${PIPULATE_STAGE_DIR:-$HOME/.local/share/pipulate/stage}"
          stage_tmux="pipulate-stage"
          action="''${1:-status}"
          if [ "$stage_port" = "$workshop_port" ]; then
            echo "stage: PIPULATE_STAGE_PORT ($stage_port) collides with workshop port ($workshop_port)." >&2
            exit 1
          fi
          if [ ! -x "$root/.venv/bin/python" ]; then
            echo "stage: missing $root/.venv/bin/python; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          ensure_worktree() {
            mkdir -p "$(dirname "$stage_dir")"
            if [ ! -e "$stage_dir/.git" ]; then
              ${pkgs.git}/bin/git -C "$root" worktree prune >/dev/null 2>&1 || true
              rm -rf "$stage_dir"
              ${pkgs.git}/bin/git -C "$root" worktree add --quiet --detach "$stage_dir" HEAD
            fi
            ln -sfn "$root/.venv" "$stage_dir/.venv"
            mkdir -p "$stage_dir/data" "$stage_dir/logs"
            if [ -f "$root/whitelabel.txt" ] && [ ! -f "$stage_dir/whitelabel.txt" ]; then
              cp "$root/whitelabel.txt" "$stage_dir/whitelabel.txt"
            fi
            if [ -f "$root/.env" ] && [ ! -e "$stage_dir/.env" ]; then
              ln -s "$root/.env" "$stage_dir/.env"
            fi
            if [ -f "$stage_dir/scripts/link_tiers.sh" ]; then
              ${pkgs.bash}/bin/bash "$stage_dir/scripts/link_tiers.sh" >/dev/null 2>&1 || true
            fi
            mkdir -p "$stage_dir/Workshop/corporate" "$stage_dir/Workshop/personal" "$stage_dir/Workshop/shared" "$HOME/.config/pipulate"
            printf 'no\n' > "$HOME/.config/pipulate/voice_$stage_port"
          }
          start_stage() {
            ensure_worktree
            local sha
            sha="$(${pkgs.git}/bin/git -C "$stage_dir" rev-parse --short HEAD 2>/dev/null || echo unknown)"
            if ${pkgs.curl}/bin/curl -fsS "http://127.0.0.1:$stage_port/" >/dev/null 2>&1; then
              echo "✅ Stage server already live at http://localhost:$stage_port (commit $sha, Watchdog OFF)"
              return 0
            fi
            ${stopPortScript} "$stage_port" "$stage_tmux" >/dev/null 2>&1 || true
            local saved_ld="''${LD_LIBRARY_PATH:-}"
            ${pkgs.tmux}/bin/tmux new-session -d -s "$stage_tmux" -c "$stage_dir" \
              "export LD_LIBRARY_PATH=\"$saved_ld\" PIPULATE_ROOT=\"$stage_dir\" PIPULATE_PORT=\"$stage_port\" PIPULATE_NO_WATCHDOG=1 PIPULATE_QUIET_START=1 PIPULATE_LOCAL_AUDIO_MUTE=1 && source \"$stage_dir/.venv/bin/activate\" && exec python server.py --quiet-start"
            local i=0
            while [ "$i" -lt 40 ]; do
              if ${pkgs.curl}/bin/curl -fsS "http://127.0.0.1:$stage_port/" >/dev/null 2>&1; then
                echo "🎭 Stage server READY at http://localhost:$stage_port (tmux: $stage_tmux, commit $sha, Watchdog OFF)"
                return 0
              fi
              sleep 0.5
              i=$((i + 1))
            done
            echo "⚠️ Stage server did not answer on :$stage_port within 20s; inspect with: stage log" >&2
            return 1
          }
          case "$action" in
            start)
              start_stage
              ;;
            stop)
              if ${stopPortScript} "$stage_port" "$stage_tmux"; then
                echo "🛑 Stopped stage server on :$stage_port (workshop :$workshop_port untouched)."
              else
                echo "ℹ️ Stage server was not running on :$stage_port."
              fi
              ;;
            restart)
              ${stopPortScript} "$stage_port" "$stage_tmux" >/dev/null 2>&1 || true
              start_stage
              ;;
            sync|pull)
              ensure_worktree
              target_sha="$(${pkgs.git}/bin/git -C "$root" rev-parse HEAD)"
              ${pkgs.git}/bin/git -C "$stage_dir" checkout --quiet --detach --force "$target_sha"
              ${stopPortScript} "$stage_port" "$stage_tmux" >/dev/null 2>&1 || true
              start_stage
              ;;
            status)
              w_state="DOWN"
              s_state="DOWN"
              if ${pkgs.curl}/bin/curl -fsS "http://127.0.0.1:$workshop_port/" >/dev/null 2>&1; then w_state="LIVE"; fi
              if ${pkgs.curl}/bin/curl -fsS "http://127.0.0.1:$stage_port/" >/dev/null 2>&1; then s_state="LIVE"; fi
              w_sha="$(${pkgs.git}/bin/git -C "$root" rev-parse --short HEAD 2>/dev/null || echo none)"
              s_sha="uninitialized"
              if [ -e "$stage_dir/.git" ]; then
                s_sha="$(${pkgs.git}/bin/git -C "$stage_dir" rev-parse --short HEAD 2>/dev/null || echo unknown)"
              fi
              echo "🔧 Workshop :$workshop_port -> $w_state (HEAD $w_sha, Watchdog ON)"
              echo "🎭 Stage    :$stage_port -> $s_state (worktree $s_sha at $stage_dir, Watchdog OFF)"
              ;;
            log|logs)
              if [ -t 0 ] && [ -t 1 ] && ${pkgs.tmux}/bin/tmux has-session -t "$stage_tmux" 2>/dev/null; then
                exec ${pkgs.tmux}/bin/tmux attach -t "$stage_tmux"
              elif [ -f "$stage_dir/logs/server.log" ]; then
                exec tail -n 40 "$stage_dir/logs/server.log"
              else
                echo "stage: no active tmux session $stage_tmux or $stage_dir/logs/server.log" >&2
                exit 1
              fi
              ;;
            *)
              echo "Usage: stage [status|start|sync|restart|stop|log]" >&2
              exit 2
              ;;
          esac
        '';
        rgxCommand = pkgs.writeShellScriptBin "rgx" ''
          set -euo pipefail

          # Target selection: -t SPEC (anywhere before --, repeatable), in every
          # spelling posts reads (4, grim, 1,3, grim,vault, 2-4, all).
          usage="Usage: rgx [-t SPEC] [-v] [N|SLICE] [TERM...]   (SPEC = 4, grim, 1,3, grim,vault, 2-4 or all; N or SLICE alone lists matching recent posts; -v opens in vim, newest first)"
          target=""; vim_mode=0; last_args=(); clip_args=(--last 8); capn=8; lastn=""; terms=()
          while [ "$#" -gt 0 ]; do
            case "$1" in
              -h|--help) echo "$usage"; exit 0 ;;
              -t|--target)
                if [ "$#" -lt 2 ] || [ -z "''${2:-}" ]; then echo "rgx: $1 requires a target spec (e.g. -t article,grim or -t all)" >&2; exit 1; fi
                target="''${target:+$target,}$2"; shift 2 ;;
              -t=*|--target=*)
                if [ -z "''${1#*=}" ]; then echo "rgx: -t requires a target spec (e.g. -t article,grim or -t all)" >&2; exit 1; fi
                target="''${target:+$target,}''${1#*=}"; shift ;;
              -v|--vim) vim_mode=1; shift ;;
              --) shift; terms+=("$@"); break ;;
              *)
                if [ -z "$lastn" ] && [ "''${#terms[@]}" -eq 0 ] && [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -gt 0 ]; then
                  last_args=(--last "$1"); lastn="$1"
                  if [ "$1" -lt "$capn" ]; then capn="$1"; fi
                  clip_args=(--last "$capn")
                elif [ -z "$lastn" ] && [ "''${#terms[@]}" -eq 0 ] && [[ "$1" =~ ^\[?(-?[0-9]*:-?[0-9]*(:?-?[0-9]*)?|-[0-9]+)\]?$ ]]; then
                  last_args=("--slice=$1"); clip_args=("--slice=$1"); lastn="$1"
                else
                  terms+=("$1")
                fi
                shift ;;
            esac
          done
          target="''${target:-1}"
          # THE ZERO-TERM FALLBACK (2026-10-18, deed 51): rgx N or rgx SLICE
          # with no search terms delegates straight to posts.
          if [ "''${#terms[@]}" -eq 0 ]; then
            if [ -n "$lastn" ] || [ "$vim_mode" -eq 1 ]; then
              if [ "$vim_mode" -eq 1 ]; then last_args+=(-v); fi
              exec ${postsCommand}/bin/posts -t "$target" "''${last_args[@]}"
            fi
            echo "$usage" >&2; exit 1
          fi
          # THE ROSTER IS THE SEARCH SPACE (2026-09-26, the night the Vault
          # became target 5). posts resolves the -t spec against blogs.json
          # in every spelling it reads (4, 1,3, 2-4, all) and prints the path
          # of every post those blogs hold; rg then searches exactly those
          # files, so a spec that names two blogs searches two blogs. One
          # resolver, no jq twin of it here, and no fallback corpus: a spec
          # that names nothing is the refusal posts prints on stderr, and
          # set -e stops this script on it.
          all_paths="$(${postsCommand}/bin/posts -t "$target" --fmt paths)"
          if [ -z "$all_paths" ]; then
            echo "rgx: no articles in target $target" >&2
            exit 0
          fi
          matches="$(printf '%s\n' "$all_paths" | ${pkgs.findutils}/bin/xargs -r ${pkgs.ripgrep}/bin/rg -il -- "''${terms[0]}" || true)"
          for term in "''${terms[@]:1}"; do
            [ -z "$matches" ] && break
            matches="$(printf '%s\n' "$matches" | ${pkgs.findutils}/bin/xargs -r ${pkgs.ripgrep}/bin/rg -il -- "$term" || true)"
          done
          if [ -z "$matches" ]; then
            echo "No matching articles." >&2
            exit 0
          fi

          sorted_matches="$(printf '%s\n' "$matches" | ${pkgs.coreutils}/bin/sort)"

          # THE ART WALK exit: the roster from posts is oldest-first ACROSS
          # BLOGS (date, then sort_order) while the lexical sort above is
          # per-repo, so the matches are re-ordered by the roster before the
          # optional leading N takes the tail (the N most recent) and tac
          # flips it newest-first for the editor. The vim alias is
          # interactive-only, so resolve nvim explicitly; the exported
          # VIMINIT still loads the repo init.lua.
          if [ "$vim_mode" -eq 1 ]; then
            vim_list="$(printf '%s\n' "$all_paths" | ${pkgs.gnugrep}/bin/grep -Fx -f <(printf '%s\n' "$sorted_matches"))"
            if [[ "$lastn" =~ ^[0-9]+$ ]]; then
              vim_list="$(printf '%s\n' "$vim_list" | ${pkgs.coreutils}/bin/tail -n "$lastn")"
            elif [ -n "$lastn" ]; then
              vim_list="$(printf '%s\n' "$vim_list" | ${postsCommand}/bin/posts -t "$target" --stdin "''${last_args[@]}" --fmt paths)"
            fi
            vim_list="$(printf '%s\n' "$vim_list" | ${pkgs.coreutils}/bin/tac)"
            editor="$(command -v nvim || command -v vim || true)"
            if [ -z "$editor" ]; then
              echo "rgx: no nvim or vim found on PATH" >&2
              exit 1
            fi
            mapfile -t vim_files < <(printf '%s\n' "$vim_list")
            exec "$editor" "''${vim_files[@]}"
          fi

          # Drop --fmt paths so each match carries its Tokens/Bytes annotation
          # (the same per-article numbers `posts` shows) for context budgeting.
          # Deliberately NOT --shards/--around: that shard + hit-region noise is
          # rgxc's job. rgx stays the quiet, token-annotated match list.
          printf '%s\n' "$sorted_matches" \
            | ${postsCommand}/bin/posts -t "$target" --stdin "''${last_args[@]}"

          # Clipboard is an interactive-only side effect. Under prompt_foo's
          # captured pipe, the forked xclip daemon inherits and holds the fd
          # open forever, deadlocking communicate(). Gate on a real tty and
          # detach xclip's own stdout so no capture pipe can be held hostage.
          if [ -t 1 ] && command -v xclip >/dev/null 2>&1; then
            if printf '%s\n' "$sorted_matches" \
              | ${postsCommand}/bin/posts -t "$target" --stdin "''${clip_args[@]}" --fmt slugs \
              | { echo "[[[TODO_SLUGS]]]"; cat; echo "[[[END_SLUGS]]]"; } \
              | xclip -selection clipboard >/dev/null 2>&1; then
              echo "📋 TODO_SLUGS block (≤$capn newest) → clipboard (type xp to compile)" >&2
            fi
          fi
        '';

        rgxcCommand = pkgs.writeShellScriptBin "rgxc" ''
          set -euo pipefail

          # Same runtime target resolution as rgx: -t SPEC (anywhere before --,
          # repeatable), resolved from blogs.json by posts at call time.
          usage="Usage: rgxc [-t SPEC] [-v] [N|SLICE] [TERM...]   (SPEC = 4, grim, 1,3, grim,vault, 2-4 or all; N or SLICE alone lists matching recent posts with shards; -v opens in vim, newest first)"
          target=""; vim_mode=0; last_args=(); clip_args=(--last 8); capn=8; lastn=""; terms=()
          while [ "$#" -gt 0 ]; do
            case "$1" in
              -h|--help) echo "$usage"; exit 0 ;;
              -t|--target)
                if [ "$#" -lt 2 ] || [ -z "''${2:-}" ]; then echo "rgxc: $1 requires a target spec (e.g. -t article,grim or -t all)" >&2; exit 1; fi
                target="''${target:+$target,}$2"; shift 2 ;;
              -t=*|--target=*)
                if [ -z "''${1#*=}" ]; then echo "rgxc: -t requires a target spec (e.g. -t article,grim or -t all)" >&2; exit 1; fi
                target="''${target:+$target,}''${1#*=}"; shift ;;
              -v|--vim) vim_mode=1; shift ;;
              --) shift; terms+=("$@"); break ;;
              *)
                if [ -z "$lastn" ] && [ "''${#terms[@]}" -eq 0 ] && [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -gt 0 ]; then
                  last_args=(--last "$1"); lastn="$1"
                  if [ "$1" -lt "$capn" ]; then capn="$1"; fi
                  clip_args=(--last "$capn")
                elif [ -z "$lastn" ] && [ "''${#terms[@]}" -eq 0 ] && [[ "$1" =~ ^\[?(-?[0-9]*:-?[0-9]*(:?-?[0-9]*)?|-[0-9]+)\]?$ ]]; then
                  last_args=("--slice=$1"); clip_args=("--slice=$1"); lastn="$1"
                else
                  terms+=("$1")
                fi
                shift ;;
            esac
          done
          target="''${target:-1}"
          # THE ZERO-TERM FALLBACK (2026-10-18, deed 51): rgxc N or rgxc SLICE
          # with no search terms delegates straight to posts --shards (postsc).
          if [ "''${#terms[@]}" -eq 0 ]; then
            if [ -n "$lastn" ] || [ "$vim_mode" -eq 1 ]; then
              if [ "$vim_mode" -eq 1 ]; then last_args+=(-v); fi
              exec ${postsCommand}/bin/posts -t "$target" --shards "''${last_args[@]}"
            fi
            echo "$usage" >&2; exit 1
          fi
          # THE ROSTER IS THE SEARCH SPACE (mirrored from rgx, 2026-09-26):
          # posts resolves the -t spec and prints every post those blogs
          # hold; rg searches exactly those files. No jq twin, no fallback
          # corpus; a spec that names nothing is the refusal posts prints.
          all_paths="$(${postsCommand}/bin/posts -t "$target" --fmt paths)"
          if [ -z "$all_paths" ]; then
            echo "rgxc: no articles in target $target" >&2
            exit 0
          fi
          matches="$(printf '%s\n' "$all_paths" | ${pkgs.findutils}/bin/xargs -r ${pkgs.ripgrep}/bin/rg -il -- "''${terms[0]}" || true)"
          for term in "''${terms[@]:1}"; do
            [ -z "$matches" ] && break
            matches="$(printf '%s\n' "$matches" | ${pkgs.findutils}/bin/xargs -r ${pkgs.ripgrep}/bin/rg -il -- "$term" || true)"
          done
          if [ -z "$matches" ]; then
            echo "No matching articles." >&2
            exit 0
          fi

          sorted_matches="$(printf '%s\n' "$matches" | ${pkgs.coreutils}/bin/sort)"

          # THE ART WALK exit (mirrored from rgx): matches re-ordered by the
          # roster so N is chronological across blogs, tail takes the N most
          # recent, tac flips newest-first, nvim resolved explicitly since
          # the vim alias is interactive-only; VIMINIT loads init.lua.
          if [ "$vim_mode" -eq 1 ]; then
            vim_list="$(printf '%s\n' "$all_paths" | ${pkgs.gnugrep}/bin/grep -Fx -f <(printf '%s\n' "$sorted_matches"))"
            if [[ "$lastn" =~ ^[0-9]+$ ]]; then
              vim_list="$(printf '%s\n' "$vim_list" | ${pkgs.coreutils}/bin/tail -n "$lastn")"
            elif [ -n "$lastn" ]; then
              vim_list="$(printf '%s\n' "$vim_list" | ${postsCommand}/bin/posts -t "$target" --stdin "''${last_args[@]}" --fmt paths)"
            fi
            vim_list="$(printf '%s\n' "$vim_list" | ${pkgs.coreutils}/bin/tac)"
            editor="$(command -v nvim || command -v vim || true)"
            if [ -z "$editor" ]; then
              echo "rgxc: no nvim or vim found on PATH" >&2
              exit 1
            fi
            mapfile -t vim_files < <(printf '%s\n' "$vim_list")
            exec "$editor" "''${vim_files[@]}"
          fi

          printf '%s\n' "$sorted_matches" \
            | ${postsCommand}/bin/posts -t "$target" --stdin --shards "''${last_args[@]}" --around 2 --terms "''${terms[@]}"

          # Same tty gate as rgx: never let a forked xclip daemon hold a
          # captured pipe open. Interactive use keeps the clipboard magic;
          # prompt_foo's ! executor gets clean EOF and no deadlock.
          if [ -t 1 ] && command -v xclip >/dev/null 2>&1; then
            if printf '%s\n' "$sorted_matches" \
              | ${postsCommand}/bin/posts -t "$target" --stdin "''${clip_args[@]}" --fmt slugs \
              | { echo "[[[TODO_SLUGS]]]"; cat; echo "[[[END_SLUGS]]]"; } \
              | xclip -selection clipboard >/dev/null 2>&1; then
              echo "📋 TODO_SLUGS block (≤$capn newest) → clipboard (type xp to compile)" >&2
            fi
          fi
        '';

        # ai-commit: init.lua's \g mapping shells out to this NAME. On Pipulate
        # Prime a system-level copy also exists (/run/current-system/sw/bin via
        # the nixos repo); this shim makes the name resolve inside ANY Pipulate
        # dev shell (macOS, WSL, vanilla Linux) so \g never silently downgrades
        # to the "Update <file>" fallback on machines without the system copy.
        aiCommitCommand = pkgs.writeShellScriptBin "ai-commit" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "ai-commit: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/ai.py" "$@"
        '';

        # THE CONNECTORS BECOME PACKAGES (2026-09-16, discharging the TODO of
        # the same day). THE THREE-TIER AMENDMENT names three tiers and the
        # connectors only ever had one: a human typing the word as the literal
        # first token. The `!` executor is a CHILD PROCESS, so a router line
        # reading `! jira SWCX-1234` died at command-not-found while the same
        # word worked perfectly at the prompt -- the failure invisible from the
        # only lane the operator uses. A derivation on PATH is the third tier.
        # ONE FUNCTION, NOT SEVEN COPIES: the body is aiCommitCommand's, which
        # has carried this shape since it landed, so a fix to the missing-venv
        # branch lands once rather than seven times. `name` is what the human
        # types and `script` is the file it runs, which is why gmail and email
        # are two names over one script rather than two scripts.
        connectorCommand = name: script: pkgs.writeShellScriptBin name ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "${name}: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/connectors/${script}.py" "$@"
        '';
        connectorCommands = [
          (connectorCommand "gmail" "gmail")
          (connectorCommand "email" "gmail")
          (connectorCommand "botify" "botify")
          (connectorCommand "confluence" "confluence")
          (connectorCommand "gsc" "gsc")
          (connectorCommand "sheets" "sheets")
          (connectorCommand "jira" "jira")
          (connectorCommand "slack" "slack")
          # THE RENDER WORD (2026-09-27, deed 1630): the file keeps the
          # operator's mcp_ name so the MCP files stay a family; the word a
          # human types and a ! line runs is the short one.
          (connectorCommand "render" "mcp_render")
        ];

        # THE POCKETRENDER WORD: one stage-facing spelling over the two
        # mechanisms already present. A URL goes to the direct render farm;
        # config verbs go to mcp_render.py. Packaged rather than a function so
        # the same word works at a human prompt and behind context.txt `!`.
        pocketCommand = pkgs.writeShellScriptBin "pocket" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          decoder="$root/connectors/mcp_render.py"
          farm="$root/Workshop/corporate/farm/render.sh"

          case "''${1:-}" in
            decode|diff|encode|new|tools|schema|call|switch)
              if [ ! -x "$python_bin" ]; then
                echo "pocket: missing $python_bin; enter the Pipulate Nix shell first." >&2
                exit 1
              fi
              if [ ! -f "$decoder" ]; then
                echo "pocket: missing $decoder" >&2
                exit 1
              fi
              exec "$python_bin" "$decoder" "$@"
              ;;
            http://*|https://*)
              if [ ! -f "$farm" ]; then
                echo "pocket: the render-farm helper is not installed at $farm" >&2
                exit 1
              fi
              printf '%s\n' '# replay this exact call:'
              "$python_bin" -c 'import shlex, sys; print(shlex.join(["pocket", *sys.argv[1:]]))' "$@"
              printf '\n'
              exec ${pkgs.bash}/bin/bash "$farm" "$@"
              ;;
            ""|-h|--help|help)
              printf '%s\n' \
                'PocketRender' \
                '  pocket URL [OPTIONS_JSON] [K]   render on the farm' \
                '  pocket decode ...               decode a share config' \
                '  pocket diff ...                 diff share configs' \
                '  pocket encode ...               mint from existing config' \
                '  pocket new ...                  mint from defaults'
              ;;
            *)
              echo "pocket: expected a URL or decode|diff|encode|new|tools|schema|call|switch" >&2
              exit 2
              ;;
          esac
        '';

        # THE CORPORATE WORD LEFT (2026-09-29, deed 1704). svb rode here as a
        # packaged word from deed 1692, one org's ticket walk on every Pipulate
        # user's PATH; it is a route of walk now (walk svb KEY: mck.sh v0.6.0
        # looks the word up under a private tier's walks/ folder), a name in the
        # corporate repo and in no public file. WALK ROUTES, IT DOES NOT GROW
        # WORDS: a proprietary walk is never a word in this flake and never a flag.

        # THE DEED KEEPER (2026-09-06). Rotation prunes to the newest twenty,
        # which at this compile rate makes a snapshot's name durable for about
        # a day -- fine for a discussion, useless for a ticket. This promotes
        # ONE snapshot out of rotation so its name still resolves months from
        # now, and the choice of which one is deliberately the human's: no
        # retention policy can know which compile mattered.
        #
        # A PACKAGED COMMAND, NOT A SHELL FUNCTION, and the reason is receipts.
        # Only a human types this, which by THE THREE-TIER AMENDMENT would
        # ordinarily make a function correct -- but a function is invisible to
        # the `!` executor, so its only possible witness is a source census
        # proving text landed in this file, which proves nothing about whether
        # the command runs. A writeShellScriptBin resolves through PATH in a
        # child shell and can therefore be probed. Given two working spellings,
        # take the one that can be measured.
        #
        # FOUR THINGS IT MUST NEVER DO:
        #   1. RENAME. The name carries eight hex of the archive's own SHA-256,
        #      so the egress footer's verify line and every ticket reference
        #      quote it verbatim. Same name in the keep directory, or nothing.
        #   2. REBUILD. Copy bytes. Regenerating a cartridge to refresh it
        #      destroys the only property that makes it evidence.
        #   3. KEEP AN UNVERIFIED FILE. The copy is verified after landing and
        #      REMOVED on refusal -- a kept deed that does not verify is worse
        #      than no deed, because it looks like one.
        #   4. LIVE INSIDE THE REPO. The keep directory sits outside the
        #      worktree so pruning structurally cannot reach it and no forced
        #      git sweep can either. Payloads may carry client data, and
        #      structural absence beats exclusion policy.
        deedCommand = pkgs.writeShellScriptBin "deed" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          keep="''${PIPULATE_DEEDS_DIR:-$HOME/.local/state/pipulate/deeds}"
          if [ "$#" -eq 0 ]; then
            newest=$(ls -t "$root"/qamy.ai_*.zip "$root"/foo-*.zip 2>/dev/null | head -1 || true)
            if [ -z "$newest" ]; then
              echo "deed: no rotated snapshot in $root -- compile once first." >&2
              exit 1
            fi
            echo "newest   $(basename "$newest")"
            kept=$(ls -1 "$keep"/qamy.ai_*.zip "$keep"/foo-*.zip 2>/dev/null | wc -l || true)
            echo "kept     $kept in $keep"
            exit 0
          fi
          name=$(basename "$1")
          src="$root/$name"
          if [ ! -f "$src" ]; then
            echo "deed: $name is not in $root -- it may already have been pruned." >&2
            exit 1
          fi
          if [ -f "$keep/$name" ]; then
            echo "deed: already kept -- $keep/$name"
            exit 0
          fi
          mkdir -p "$keep"
          cp -p "$src" "$keep/$name"
          if ! "$root/.venv/bin/python" "$root/scripts/foo_cartridge.py" "$keep/$name"; then
            rm -f "$keep/$name"
            echo "deed: REFUSED -- the copy did not verify; nothing kept." >&2
            exit 1
          fi
          echo "deed: kept $keep/$name"
        '';
        # THE TAPE LEAVES THE HOUSE (2026-09-30). backup-home (b2: the
        # midnight timer and the alias alike) commits and pushes every blog
        # but trimnoir into a bare repo under ~/git-repos on Prime (trimnoir
        # declares backup_commit = false, its push being the Honeybot
        # deploy, so its tape moves by hand until b2 learns a tape remote),
        # then rsyncs that folder to an SSD in the same box, on the same
        # circuit, which is why a four-day blackout took every copy dark at
        # once. This word is the copy that leaves: run on the Mac, it lists
        # the *.git under the source machine's ~/git-repos over SSH and
        # keeps a bare mirror of each one THE WHITELIST below names, under
        # the same path here, cloning what is new and fetching what is not,
        # one line per repo naming its newest commit.
        # PULL, NEVER PUSH: the Mac needs no sshd, only the login its `pull`
        # alias already uses on mike@nixos.local. A MIRROR IS READ-ONLY
        # TAPE: --mirror fetches with a forced refs/* refspec, so a commit
        # pushed INTO one of these copies is erased by the next run; Prime
        # stays the one writer. ONE PASSWORD AT MOST: every ssh rides one
        # ControlMaster socket, so a password login is typed once, not once
        # per repo. REFUSES on the source machine itself (the destination
        # there IS the source) and on any host it cannot list, before it
        # writes a byte. PIPULATE_MIRROR_FROM, _PATH and _DIR move the
        # source host, the source folder under its home, and the
        # destination. THE WHITELIST (2026-09-30, the operator's ruling,
        # widened by one the same day): only the repos named leave the house,
        # six by default, three blogs (vendorml, grimoire, trimnoir), the
        # corporate and personal tiers and the client repo;
        # PIPULATE_MIRROR_REPOS replaces the list and arguments replace
        # it for one run (mirror grimoire); a name the source does not hold
        # prints ABSENT and the source's roster, never a silent skip. The
        # names are this author's and the mechanism is anyone's: filesystem
        # git remotes and one SSH login, with no git server anywhere.
        # THE COPIES (2026-09-30, the operator's ask: one mental model on both
        # machines). Every repo the tape holds is also checked out at
        # ~/repos/<name> (PIPULATE_MIRROR_WORK moves the folder), cloned from
        # the tape here and never from the source, its push URL disabled, and
        # refreshed by pull --ff-only, so a local edit or commit halts that
        # copy with a HELD line and is never overwritten; a folder already
        # there that is not a copy of the tape is named and left alone. The
        # blogs land where Prime keeps them; corporate and personal live
        # under Workshop/ on Prime and beside the blogs here, because this
        # machine's own Workshop holds this machine's own tiers.
        # THE SECOND BRAIN READS THE COPIES: the source's blogs.json rides the
        # same socket into ~/.config/pipulate/blogs.mirror.json, each path
        # moved to its copy, keys and aliases unchanged (grim is 2 on both
        # machines), only blogs with a copy here, the write lanes cut
        # (pipeline empty, no Drive or Confluence id); the Darwin branch of
        # miscSetupLogic reads it at shell entry. Nothing here depends on
        # which Pipulate checkout runs the word: tape, copies and config all
        # hang off HOME.
        # A PACKAGE, NOT A FUNCTION, for the deed's reason: a child shell
        # resolves it, so a ! line can witness it. LD_LIBRARY_PATH is
        # cleared because this runs the system ssh from inside the dev shell
        # (THE UNEXPORTED-SHIM RULE).
        mirrorCommand = pkgs.writeShellScriptBin "mirror" ''
          set -uo pipefail
          export LD_LIBRARY_PATH=""
          src="''${PIPULATE_MIRROR_FROM:-mike@nixos.local}"
          srcdir="''${PIPULATE_MIRROR_PATH:-git-repos}"
          dest="''${PIPULATE_MIRROR_DIR:-$HOME/git-repos}"
          work="''${PIPULATE_MIRROR_WORK:-$HOME/repos}"
          cfg="$HOME/.config/pipulate/blogs.mirror.json"
          repos="''${PIPULATE_MIRROR_REPOS:-botifyml clients corporate grimoire personal trimnoir}"
          if [ "$#" -gt 0 ]; then repos="$*"; fi
          export GIT_SSH_COMMAND="ssh -o ControlMaster=auto -o ControlPath=/tmp/pipulate-mirror-%C -o ControlPersist=60 -o ConnectTimeout=10"
          echo "mirror: $src:$srcdir -> $dest, copies in $work ($repos)"
          if ! listing=$($GIT_SSH_COMMAND "$src" "uname -n; cd ~/$srcdir && ls -d *.git"); then
            echo "mirror: STOP -- could not list ~/$srcdir on $src (unreachable from here, login refused, or no *.git there)" >&2
            exit 1
          fi
          there=$(printf '%s\n' "$listing" | head -n 1)
          if [ "$there" = "$(uname -n)" ]; then
            echo "mirror: STOP -- $src is this machine ($there), where the destination is the source; run mirror on the Mac" >&2
            exit 1
          fi
          mkdir -p "$dest" "$work" "$(dirname "$cfg")"
          srcblogs=$($GIT_SSH_COMMAND "$src" "cat ~/.config/pipulate/blogs.json" 2>/dev/null || true)
          roster=" $(printf '%s\n' "$listing" | tail -n +2 | tr '\n' ' ')"
          tried=0
          mirrored=0
          absent=0
          held=0
          for want in $repos; do
            name="''${want%.git}.git"
            tried=$((tried + 1))
            case "$roster" in
              *" $name "*) ;;
              *)
                absent=$((absent + 1))
                printf '  %-24s ABSENT   not in ~/%s on %s\n' "$name" "$srcdir" "$src"
                continue
                ;;
            esac
            if [ -d "$dest/$name" ]; then
              verb=fetched
              ${pkgs.git}/bin/git -C "$dest/$name" fetch --prune --quiet
            else
              verb=cloned
              ${pkgs.git}/bin/git clone --quiet --mirror "$src:$srcdir/$name" "$dest/$name"
            fi
            rc=$?
            if [ "$rc" -eq 0 ]; then
              mirrored=$((mirrored + 1))
              newest=$(${pkgs.git}/bin/git -C "$dest/$name" log -1 --all --format=%ci 2>/dev/null)
              copy="$work/''${name%.git}"
              if [ ! -e "$copy" ]; then
                if ${pkgs.git}/bin/git clone --quiet "$dest/$name" "$copy" \
                  && ${pkgs.git}/bin/git -C "$copy" rev-parse --verify -q HEAD >/dev/null; then
                  ${pkgs.git}/bin/git -C "$copy" remote set-url --push origin READ-ONLY-mirror-copy
                  cverb=cloned
                else
                  cverb="HELD (no checkout: the tape HEAD names no branch)"
                fi
              elif [ "$(${pkgs.git}/bin/git -C "$copy" remote get-url origin 2>/dev/null)" != "$dest/$name" ]; then
                cverb="HELD (not a copy of the tape; left untouched)"
              else
                before=$(${pkgs.git}/bin/git -C "$copy" rev-parse --verify -q HEAD)
                if ${pkgs.git}/bin/git -C "$copy" pull --ff-only --quiet; then
                  after=$(${pkgs.git}/bin/git -C "$copy" rev-parse --verify -q HEAD)
                  if [ "$before" = "$after" ]; then cverb=current; else cverb=pulled; fi
                else
                  cverb="HELD (pull --ff-only refused: git -C $copy status)"
                fi
              fi
              case "$cverb" in HELD*) held=$((held + 1)) ;; esac
              printf '  %-24s %-8s newest commit %s  copy %s\n' "$name" "$verb" "''${newest:-none}" "$cverb"
            else
              printf '  %-24s FAILED   rc=%s\n' "$name" "$rc"
            fi
          done
          if [ "$tried" -eq 0 ]; then
            echo "mirror: STOP -- no repo named; $src holds:$roster" >&2
            exit 1
          fi
          if [ "$absent" -gt 0 ]; then
            echo "mirror: $src holds:$roster" >&2
          fi
          have=" "
          for copy in "$work"/*; do
            base="''${copy##*/}"
            if [ "$(${pkgs.git}/bin/git -C "$copy" remote get-url origin 2>/dev/null)" = "$dest/$base.git" ]; then
              have="$have$base "
            fi
          done
          if [ -z "$srcblogs" ]; then
            echo "mirror: no blogs.json read from $src; $cfg unchanged" >&2
          elif printf '%s\n' "$srcblogs" | ${pkgs.jq}/bin/jq --arg root "$work" --arg have "$have" 'with_entries(select(.value | type == "object") | select(.value.path | type == "string") | (.value.path | rtrimstr("/") | split("/")) as $p | select($have | contains(" " + $p[-2] + " ")) | .value.path = ($root + "/" + $p[-2] + "/" + $p[-1]) | .value.pipeline = [] | del(.value.gdrive_folder_id, .value.confluence_parent_id))' > "$cfg.tmp" && mv "$cfg.tmp" "$cfg"; then
            echo "mirror: posts and rgx read $cfg ($(${pkgs.jq}/bin/jq -r 'to_entries | map(.key + "=" + (.value.alias // "?")) | join(" ")' "$cfg"))"
            if [ "''${PIPULATE_BLOGS_CONFIG:-}" != "$cfg" ]; then
              echo "mirror: this shell reads ''${PIPULATE_BLOGS_CONFIG:-the default blogs.json}; exit and nix develop again to read the copies"
            fi
          else
            rm -f "$cfg.tmp"
            echo "mirror: the blogs.json from $src did not parse; $cfg unchanged" >&2
          fi
          if [ "$mirrored" -eq "$tried" ] && [ "$held" -eq 0 ]; then
            echo "mirror: DONE -- $mirrored of $tried repo(s) mirrored into $dest, every copy current in $work"
          else
            echo "mirror: INCOMPLETE -- $mirrored of $tried repo(s) mirrored, $held copy(ies) held; the FAILED, ABSENT and HELD lines above name the rest" >&2
            exit 1
          fi
        '';
        # THE FERRY (2026-09-30). The Mac writes articles only into its shadow
        # corpora; ferry carries them to Prime without overwriting anything.
        ferryCommand = pkgs.writeShellScriptBin "ferry" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          python_bin="$root/.venv/bin/python"
          if [ ! -x "$python_bin" ]; then
            echo "ferry: missing $python_bin; enter the Pipulate Nix shell first." >&2
            exit 1
          fi
          exec "$python_bin" "$root/scripts/ferry.py" "$@"
        '';
        # THE PRIVATE 1-FILE-4-LIFE JOURNAL (`journal`): creates ~/journal (0700)
        # and seeds ~/journal/journal.txt (0600) outside git on first run, echoes
        # the plain POSIX commands it ran, and opens Neovim with init.lua loaded.
        journalCommand = pkgs.writeShellScriptBin "journal" ''
          set -euo pipefail
          root="''${PIPULATE_ROOT:-$PWD}"
          jdir="''${PIPULATE_JOURNAL_DIR:-$HOME/journal}"
          jfile="''${PIPULATE_JOURNAL_FILE:-$jdir/journal.txt}"
          editor="''${PIPULATE_VIM_BIN:-${pkgs.neovim}/bin/nvim}"
          mode="open"
          if [ "''${1:-}" = "-h" ] || [ "''${1:-}" = "--help" ]; then
            printf "%s\n" \
              "journal -- open your private 1-file-4life journal in vim (Neovim)" \
              "  journal            seed (if new) and open ~/journal/journal.txt" \
              "  journal --status   show journal path, file status, and POSIX commands" \
              "  journal --init     create ~/journal/journal.txt (0600) without opening vim"
            exit 0
          elif [ "''${1:-}" = "--status" ]; then
            mode="status"; shift
          elif [ "''${1:-}" = "--init" ]; then
            mode="init"; shift
          elif [ ! -t 0 ] || [ ! -t 1 ]; then
            mode="status"
          fi
          if [ "$mode" = "status" ]; then
            state="not yet created (run: journal)"
            if [ -f "$jfile" ]; then state="present (private, outside git)"; fi
            printf "%s\n" \
              "# journal -- private 1-file-4life plain-text journal" \
              "path   : $jfile [$state]" \
              "posix  : mkdir -p ~/journal && vim ~/journal/journal.txt" \
              "editor : $editor"
            exit 0
          fi
          created=0
          if [ ! -d "$jdir" ]; then
            mkdir -p "$jdir"
            chmod 700 "$jdir" 2>/dev/null || true
          fi
          if [ ! -f "$jfile" ]; then
            printf "%s\n" \
              "# Private 1-File-4-Life Journal (~/journal/journal.txt -- local only, outside git)" \
              "# Vim survival keys:" \
              "#   \\j          new dated entry below (puts you straight into typing mode)" \
              "#   Esc         leave typing mode (return to Normal command mode)" \
              "#   i           enter typing (Insert) mode at cursor" \
              "#   \\h then \\p  select current entry (above !!!) and send it to prompt.md" \
              "#   :wq         save and quit   |   :q!   quit without saving" \
              "# Ask AI about an email without pasting 30k chars into your prompt:" \
              "#   1. Write your short question below, press Esc, then \\h and \\p (prompt)" \
              "#   2. In terminal: type x (context) and add:  ! gmail \"exact subject\"" \
              "#   3. In terminal: type c (compile) -- clipboard holds email + question!" \
              "" \
              "# Beginning of Notes" > "$jfile"
            chmod 600 "$jfile" 2>/dev/null || true
            created=1
          fi
          if [ "$mode" = "init" ]; then
            printf "%s\n" "journal: ready at $jfile (0600)"
            exit 0
          fi
          if [ "$created" -eq 1 ]; then
            printf "%s\n" \
              "# POSIX equivalent: mkdir -p ~/journal && vim ~/journal/journal.txt" >&2
            if [ -x "$root/.venv/bin/python" ] && [ -f "$root/imports/voice_synthesis.py" ]; then
              "$root/.venv/bin/python" -c "import sys; sys.path.insert(0, sys.argv[1]); from imports.voice_synthesis import chip_voice_system as v; v and v.speak_text(sys.argv[2])" \
                "$root" "Opening your private journal in vim. Press backslash J to start a new dated entry, Escape when done typing, and colon W Q Enter to save and exit." \
                </dev/null >/dev/null 2>&1 &
            fi
          fi
          if [ -f "$root/init.lua" ]; then
            export VIMINIT="luafile $root/init.lua"
          fi
          exec "$editor" "$jfile" "$@"
        '';
        # Common packages that we want available in our environment
        # regardless of the operating system
        commonPackages = with pkgs; [
          postsCommand                 # Article corpus formatter usable by child shells
          postscCommand                # posts plus holographic shards (the c-twin)
          postsbCommand                # posts full markdown bodies (the b-twin of posts/postsc)
          bookCommand                  # The living book spine (dated slugs, newest first) for ! book
          brainCommand                 # 2nd Brain downloader/updater & spine (identical to book)
          latestCommand                # Full markdown body of newest article(s) for ! latest
          markovCommand                # Markov transition matrix + river streaming ML lens for ! markov
          swatCommand                  # 7-at-one-swat JSON dry-run lens for ! swat
          heal404Command               # 1-word iterative 404 healer + Honeybot Nginx RAM reload
          uncloakCommand               # 1-word Passive/Active Sonar BGP/RDAP country-flag scraper uncloaker
          normaCommand                 # 1-word Norma Centroid Storytime backfill & plunger
          storiesCommand               # 1-word circular Norma Centroid 3-voice audio binge player
          opticsCommand                # 1-word 911 LLM Optics AI-Readiness audit & SHA-256 deed
          pyprobeCommand               # Tempered probe harness for bare `pyprobe '...'`
          radarCommand                 # 1-word Post-GSC Compound-Key referral discovery radar
          dotsCommand                  # 1-word Dual-Head Idea-Refinery Kata & clipboard compiler
          weeboCommand               # Local Operation Weebo native-pixel alpha overlay on Prime
          weebohCommand              # Deliberate remote Operation Weebo overlay on Honeybot :10.0
          weebolCommand              # List enrolled Operation Weebo shorthand assets
          chimeCommand               # 1-word Prime marimba/alert audio toggle (Honeybot untouched)
          ytpinCommand               # 1-word Storytime Slot-B pin control (A/B alternating rotation)
          stageCommand               # Watchdog-free :5002 stage server in isolated git worktree
          studioCommand              # Local :20.0 / :5003 Video Production Studio soundstage & NVENC recorder
          rgxCommand                 # Bounded AND-search over article files
          rgxcCommand                  # rgx plus holographic shards and hit context
          aiCommitCommand              # \g's commit generator resolves in-shell on every platform
          deedCommand                  # Promote one cartridge snapshot out of rotation, verified
          mirrorCommand                # Bare mirrors of the named repos, and read-only copies under ~/repos
          ferryCommand                 # Carry the Mac's shadow posts to Prime, overwriting nothing
          pocketCommand                # PocketRender: same word for humans and context.txt receipts
          journalCommand               # Private ~/journal/journal.txt launcher + Shoshin Vim seed
          neovim                       # Lua-configured modal editor (aliased as vim across Linux/macOS/WSL)
          uv                           # Fast Python package installer and resolver
          sqlite                       # Ensures correct SQLite library is linked on macOS
          ruff                         # Fast Python linter (native Nix binary)
          (python312.withPackages (ps: with ps; [
            nbstripout
            rich
            pyfiglet
            textual
          ]))
          nbstripout
          figlet                       # For creating ASCII art welcome messages
          tmux                         # Terminal multiplexer for managing sessions
          zlib                         # Compression library for data compression
          git                          # Version control system for tracking changes
          git-filter-repo              # Surgical git history rewriting (scrub strings/paths across all commits)
          curl                         # Command-line tool for transferring data with URLs
          wget                         # Utility for non-interactive download of files from the web
          cmake                        # Cross-platform build system generator
          htop                         # Interactive process viewer for Unix systems
          plantuml
          graphviz
          eza                          # A tree directory visualizer that uses .gitignore
          ripgrep		               # Like find and grep but honors .gitignore
          xclip
          gnused
          findutils
          jq
          dig
          whois
          ffmpeg
        ] ++ connectorCommands ++ (with pkgs; pkgs.lib.optionals isLinux [
          # PLATFORM GATE (macOS-convicted 2026-08-04, first-contact receipt):
          # nixpkgs marks alsa-utils *-linux ONLY, so an unconditional entry in
          # commonPackages made `nix develop` REFUSE TO EVALUATE on
          # aarch64-darwin. The flake therefore died BEFORE the shellHook, which
          # means gitUpdateLogic never ran, which means the magic-cookie
          # transformation never happened and a fresh Mac install could not
          # complete at all -- an eval-time refusal is strictly worse than a
          # runtime failure, because nothing downstream of it gets a chance to
          # report. xhost rides here for the same reason (X11 is a Linux
          # concern) and its bare name also clears the `xorg.xhost` deprecation
          # warning that the same install printed one line above the error.
          # NOTE: xclip, dig, and whois all evaluated CLEAN on aarch64-darwin in
          # that receipt -- they sit above alsa-utils in the list and Nix forces
          # buildInputs in order -- so they deliberately stay unconditional.
          xhost                        # X access grants for cold-start / multi-user rides
          alsa-utils                   # ALSA sound tooling
          espeak-ng                    # Text-to-speech, Linux only
          sox                          # Sound processing, Linux only
          virtualenv
          gcc                          # GNU Compiler Collection for compiling C/C++ code
          stdenv.cc.cc.lib             # Standard C library for Linux systems
          chromium                     # Chromium browser for Selenium automation
          undetected-chromedriver
        ]);
        # This script sets up our Python environment and project
runScript = pkgs.writeShellScriptBin "run-script" ''
          #!/usr/bin/env bash
          # Activate the virtual environment
          source .venv/bin/activate
          # SILENT-AFTER-BANNER (2026-08-04, first-contact convicted): this loop
          # printed TWO lines per file -- twenty-four lines of INFO on a fresh
          # install, wedged between the package count and the boot menu, at the
          # one moment a newcomer has no way to tell signal from noise. It was
          # also chatter about the ORDINARY case: on every entry after the first,
          # all twelve destinations already exist and the loop is silent, so the
          # only time it ever spoke was the time its speech was least readable.
          # A COUNTER, NOT A GAG. THE DISCRIMINATION QUESTION applies to silence
          # too -- what does this print in the world where the copy loop is
          # broken? -- so one summary line survives whenever anything was
          # actually staged, and nothing prints when nothing was. Same shape as
          # the "packages ready" line below: meaningful silence, never silence
          # that is indistinguishable from a dead loop. The counter increments in
          # the CURRENT shell because a heredoc-fed while loop forks no subshell;
          # a pipe here would zero it and report success for a loop that ran.
          copy_notebook_if_needed() {
            local staged=0
            while IFS=';' read -r source dest desc; do
              if [ -f "$source" ] && [ ! -f "$dest" ]; then
                mkdir -p "$(dirname "$dest")"
                cp "$source" "$dest"
                staged=$((staged + 1))
              fi
            done <<EOF
          ${notebookFilesString}
          EOF
            if [ "$staged" -gt 0 ]; then
              echo "📓 $staged starter file(s) copied into Workshop/personal/Notebooks/ -- yours to edit."
            fi
            # THE PACKAGE MARKER (2026-09-28): a notebook imports its sauce as
            # from imports import ..., with its own folder as cwd, so imports/
            # beside the notebooks is a package. The marker was a tracked empty
            # file inside the tier until the tiers became wholly the person's;
            # now this creates it, on every entry, and git never sees it.
            if [ ! -f "Workshop/personal/Notebooks/imports/__init__.py" ]; then
              mkdir -p "Workshop/personal/Notebooks/imports"
              : > "Workshop/personal/Notebooks/imports/__init__.py"
            fi
          }
          # Set up the personal playground
          if [ ! -f "Workshop/personal/WELCOME.md" ]; then
            # The mkdir moved to miscSetupLogic 2026-08-07 so .#quiet gets the
            # folder too. This heredoc STAYS: runScript is a standalone
            # writeShellScriptBin, never interpolated, which is the one place a
            # heredoc is safe -- and the body below carries triple-backtick
            # fences that would become command substitution inside a
            # double-quoted printf. Moving the document is a content decision,
            # not this move.
            cat << 'PLAYGROUND_EOF' > "Workshop/personal/WELCOME.md"
          # 🎢 Welcome to the Playground!
          
          This folder is your personal sandbox. It is intentionally **ignored** by Pipulate's main version control.
          
          ## Why does this exist?
          As a practitioner readying clients for the agentic web, you need a place to write fast, messy, disposable Python scripts to solve immediate client problems. You shouldn't have to worry about breaking the main Pipulate architecture or accidentally committing client data to a public repository.
          
          ## How it works:
          1. **Full Access:** Scripts here use the same `.venv` Python environment as Pipulate. You have access to `pandas`, `httpx`, `lxml`, and the Pipulate `wand` without installing anything.
          2. **The Sausage Factory:** Write your ad hoc "tracer bullet" scripts here. If they prove valuable across multiple clients, copy them into your own `Workshop/shared/<your-name>/` folder; corporate takes them from there when corporate says so.
          3. **Protect Your Work:** Because Pipulate ignores this folder, we highly recommend turning it into your own private repository:
          
          ```bash
          cd Workshop/personal
          git init
          # Then link it to a private GitHub repository to back up your work!
          ```
          
          ## What this folder becomes (coming soon -- not active yet)

          Right now this Playground is a **solo** sandbox: just you, your throwaway
          scripts, and the shared `.venv`. None of the team features below are wired
          up yet -- this is a map of where things are headed, kept here so the intent
          stays visible from inside the code instead of buried in notes.

          Nothing you put here is ever shared. When you want to hand something to a
          teammate, drag it into `Workshop/shared/` and put it in a folder named
          after you -- one folder per person, so two people can never collide.

          ```text
          Workshop/
          ├── corporate/              the org's canon; corporate manages corporate
          ├── personal/     ◀── THIS  yours. NOTHING here is ever shared.
          │   ├── Notebooks/          the starter notebooks, their imports/, data/ and Deliverables/
          │   └── Client_Work/        private
          └── shared/<your-name>/     drag work here to hand it to a teammate
          ```

          That is the whole map. Everything except `shared/` is either yours alone or
          handed to you; `shared/` is the one place you deliberately give work away.

          Happy hacking. Throw some paint around.
          PLAYGROUND_EOF
          fi
          # Create a fancy welcome message
          if [ ! -f whitelabel.txt ]; then
            APP_NAME=$(basename "$PWD")
            if [[ "$APP_NAME" == *"botify"* ]]; then
              APP_NAME="$APP_NAME"
            else
              APP_NAME="Pipulate"
            fi
            echo "$APP_NAME" > whitelabel.txt
          fi
          # MAGIC COOKIE COMPONENT: This section reads the whitelabel.txt that should be 
          # preserved if/when the directory is transformed into a git repo
          APP_NAME=$(cat whitelabel.txt)
          PROPER_APP_NAME=$(echo "$APP_NAME" | awk '{print toupper(substr($0,1,1)) tolower(substr($0,2))}')
          # THE BANNER MOVED BELOW THE THRESHOLD (2026-08-25). The figlet
          # printed HERE, before the human had chosen whether to start anything,
          # so the shell-only path got a full-width assertion of the app first.
          # The banner is the curtain going up on the app; it belongs only on
          # the path where the app actually starts, just below the BOOT_CHOICE
          # exit. PROPER_APP_NAME
          # stays computed here -- it is the figlet's only consumer and both
          # live in this one process, so the move strands nothing.
          #
          # WHAT REPLACES IT IS A READING, NEVER A BOOLEAN. "nix present: True"
          # names a state nothing observed; `nix --version` is an observation,
          # and it discriminates Determinate Nix from generic Nix for free --
          # exactly the fact a first-contact reader needs and cannot get from a
          # boolean. Every field is read at this moment from a named source:
          # nix from the binary, python from the activated venv, the version
          # from __init__.py at flake eval, the path from the shell.
          #
          # ITS SILENCE IS ALSO A READING. runScript is invoked by the LAST
          # line of each shellHook, so ANY output from it witnesses that the
          # whole hook parsed -- the HALF-EXECUTED HOOK failure prints nothing
          # here at all. That witness used to be the figlet's job; it did not
          # disappear, it changed hands.
          #
          # LD_LIBRARY_PATH="" IS LOAD-BEARING (THE UNEXPORTED-SHIM RULE): the
          # nix() rpath shim is a shell FUNCTION defined in miscSetupLogic, and
          # this script is a CHILD PROCESS, so it inherits the polluted path
          # and not the shim. The inline clear is the prescribed spelling and
          # is a no-op on a clean shell.
          # 89 CHARS ON ITS FIRST FLIGHT, MEASURED (2026-08-25). Two cuts, in
          # the order that matters: BOUND THE UNBOUNDED FIELD FIRST, then
          # remove redundancy, and never truncate a reading.
          #   $PWD is the only field that can grow without limit -- 25 here,
          #     but a stranger with ~/Documents/code/pipulate pushes this line
          #     past 100. Tilde-shortening saves 9 AND bounds it structurally.
          #   The leading "nix " is redundant with the parenthetical right
          #     after it, and that parenthetical is the whole discriminator:
          #     "(Nix) 2.25.0..." is generic, "(Determinate Nix 3.x) 2.x" is
          #     DetSys. Saves 4 and destroys nothing.
          # 89 - 9 - 4 = 76, with headroom. Truncating the prerelease build
          # string was REFUSED: that is the LAST-INCH failure -- a correct
          # reading destroyed by the transformation nearest the reader.
          #
          # THE FIRST ATTEMPT AT THIS COMMENT WAS REFUSED BY THE NIX AIRLOCK,
          # for containing the exact sequence it warned about. A bash comment
          # DOES NOT EXIST at Nix parse time: the whole indented string is one
          # value, and a dollar immediately followed by an open brace starts
          # interpolation ANYWHERE inside it, comment or not. The warning was
          # the hazard. So: say "dollar-brace" in words and never type it. A
          # bare dollar followed by a letter is literal and safe, which is why
          # $PWD and $HOME below reach bash intact. Two adjacent single quotes
          # are the other structural hazard and appear nowhere here.
          # THE VERSION LINE UNDER LIX (2026-10-02): Lix answers nix --version
          # with several lines, its version first and a Features line last, so
          # tail -1 would print the features there. The version is the line
          # that starts with nix and a space under Nix, Determinate Nix and
          # Lix alike, so that line is kept and the rest dropped. Read off a
          # published comparison, not yet witnessed on a Lix machine.
          NIX_READING=$(LD_LIBRARY_PATH="" nix --version 2>/dev/null | sed -n 's/^nix //p' | head -1)
          if [ -z "$NIX_READING" ]; then NIX_READING="nix: no reading"; fi
          PY_READING=$(python -V 2>&1)
          if [ -z "$PY_READING" ]; then PY_READING="python: no reading"; fi
          PWD_READING=$(printf '%s' "$PWD" | sed "s|^$HOME|~|")
          if [ -z "$PWD_READING" ]; then PWD_READING="$PWD"; fi
          printf '%s · %s · v%s · %s\n' "$NIX_READING" "$PY_READING" "${versionNumber}" "$PWD_READING"
          # --- JupyterLab Local Configuration ---
          export JUPYTER_CONFIG_DIR="$(pwd)/.jupyter"
          # Install Python packages from requirements.txt
          FRESH_ENV=false
          if [ ! -d .venv/lib/python*/site-packages ] || [ $(find .venv/lib/python*/site-packages -name "*.dist-info" 2>/dev/null | wc -l) -lt 10 ]; then
            FRESH_ENV=true
            echo "🔧 Fresh install detected -- packages downloading..."
          fi
          # --- Pip Install Verbosity Toggle ---
          PIP_VERBOSE="false"
          PIP_QUIET_FLAG="--quiet"
          if [ "$PIP_VERBOSE" = "true" ]; then
            PIP_QUIET_FLAG=""
          fi
          if uv pip install -r requirements.txt $PIP_QUIET_FLAG && \
            uv pip install -e . --no-deps $PIP_QUIET_FLAG; then
            true
          else
            false
          fi
          if [ $? -ne 0 ]; then
              echo "⚠️  Warning: pip setup encountered an error."
          elif [ "$FRESH_ENV" = true ]; then
              package_count=$(pip list --format=freeze | wc -l)
              echo "✅ $package_count packages ready."
          fi
          # Check if numpy is properly installed
          if ! python -c "import numpy" 2>/dev/null; then
            echo "❌ Error: numpy could not be imported. Check your installation."
          fi
          # Add convenience scripts to PATH
          export PATH="$VIRTUAL_ENV/bin:$PATH"
          # Purge wheel-installed ruff after uv pip install so native pkgs.ruff wins on Shell #1 too
          rm -f .venv/bin/ruff 2>/dev/null || true
          # OUTSIDE THE THRESHOLD BY DESIGN -- these three run on BOTH paths:
          #   copy_notebook_if_needed -- notebooks on disk are a deliverable of
          #     the flake, not of the server. Idempotent, cheap, and a shell-only
          #     user who later runs `python server.py` should find them there.
          #   pkill -- entering `nix develop` has ALWAYS killed a running
          #     server. The shell-only path keeps that promise instead of
          #     inventing a new one, so a later `python server.py` finds :5001 free.
          #   git pull -- the `dev` shell skips gitUpdateLogic entirely, so
          #     this bare pull is dev's ONLY update path. Inside the branch, a
          #     habitual shell-only user would silently drift from upstream and
          #     the magic cookie's forever-forward promise would rot.
          copy_notebook_if_needed
          # PORT-SCOPED WORKSHOP: stop only the server bound to WORKSHOP_PORT (never :5002 stage)
          WORKSHOP_PORT="''${PIPULATE_PORT:-5001}"
          WORKSHOP_URL="http://localhost:$WORKSHOP_PORT"
          WORKSHOP_TMUX="pipulate"
          if [ "$WORKSHOP_PORT" != "5001" ]; then
            WORKSHOP_TMUX="pipulate-$WORKSHOP_PORT"
          fi
          if ${stopPortScript} "$WORKSHOP_PORT" "$WORKSHOP_TMUX"; then
            echo "🛑 Stopped a Pipulate server that was already running on port $WORKSHOP_PORT (stage ports untouched)."
          fi
          git pull --quiet
          # Propagate one-shot startup voice silence into server.py without leaving PIPULATE_VOICE=0 set for the lifetime of the tmux server
          SERVER_ARGS=""
          case "''${PIPULATE_VOICE:-}" in
            0|no|off|false) SERVER_ARGS="--quiet-start" ;;
          esac
          case "''${PIPULATE_QUIET_START:-}" in
            1|yes|on|true) SERVER_ARGS="--quiet-start" ;;
          esac
          # Start Pipulate server in background tmux session so $WORKSHOP_URL is immediately alive
          SAVED_LD_PATH="''${LD_LIBRARY_PATH:-}"
          tmux new-session -d -s "$WORKSHOP_TMUX" -c "''${PIPULATE_ROOT:-$PWD}" "export LD_LIBRARY_PATH=\"$SAVED_LD_PATH\" PIPULATE_PORT=\"$WORKSHOP_PORT\" && unset PIPULATE_VOICE PIPULATE_QUIET_START && source .venv/bin/activate && python server.py $SERVER_ARGS"
          # THE VOICE ASKS ONCE, OUT LOUD (2026-10-01, the operator's ask: the
          # voice is heard before the first menu, so the menu's spoken hint is
          # the second thing it says). Only where no answer is recorded, at a
          # keyboard, with PIPULATE_VOICE unset and the menu not declined: the
          # voice module's first_contact() prints what the voice is, fetches
          # the model if it is absent (its own line names the 60 MB first),
          # and lets the voice ask; Enter keeps it, n turns it off, and a voice
          # that cannot play records off and says why in one line. Any answer
          # is recorded, so this block and the walk's card stay quiet on every
          # later entry. The file test spares later entries an import; the
          # module rereads the answer and decides, so a drift between the two
          # costs a second, never a second question.
          # AMENDED 2026-10-02 (THE DOOR SPEAKS, the operator's ruling 3: the
          # welcome shows once per install, even on a computer that answered
          # the question in an earlier install): an install made through a
          # door carries .door, and until first_contact() writes welcomed=
          # into it, this gate opens there too. The question is not asked
          # again; the door's welcome prints, and is spoken if the recorded
          # answer is yes. A git clone has no .door, so nothing changes there.
          VOICE_GATE=shut
          if [ ! -f "$HOME/.config/pipulate/voice" ]; then VOICE_GATE=open; fi
          if [ -f .door ] && ! grep -q '^welcomed=' .door; then VOICE_GATE=open; fi
          if [ "$VOICE_GATE" = open ] && [ -z "''${PIPULATE_VOICE:-}" ] && [ -t 0 ] && [ -t 1 ]; then
            case "''${PIPULATE_BOOT_MENU:-1}" in
              0|no|off|false) ;;
              *) python imports/voice_synthesis.py first || true ;;
            esac
          fi
          # THE ONE DOOR: on an interactive tty boot_menu.py prints the short
          # command list and returns 10, so this child exits before either
          # server starts and the parent shell prompt becomes the introduction.
          # Automated lanes still return 0: no tty and PIPULATE_BOOT_MENU=0
          # preserve the pre-menu behavior exactly. Nothing here parses stdout.
          #
          # FALL-THROUGH GUARANTEE: if scripts/boot_menu.py is absent -- an
          # older checkout, a partial clone, a hand-deleted file -- the flake
          # behaves EXACTLY as it did before the menu existed. The flake must
          # never depend on a file that might not have landed.
          BOOT_CHOICE=0
          if [ -f scripts/boot_menu.py ]; then
            python scripts/boot_menu.py
            BOOT_CHOICE=$?
          fi
          if [ "$BOOT_CHOICE" -eq 10 ]; then
            # Nothing starts. runScript is EXECUTED (named on its own line in
            # each shellHook), never sourced, so exiting here ends this child
            # process and drops the parent into its interactive prompt. No tmux
            # session, TTS greeting, readiness poll or browser-open loop runs.
            exit 0
          fi
          # THE START PATH: reached only by an unattended/fail-open entry or by
          # a word such as `jn` that deliberately re-enters run-script with
          # PIPULATE_BOOT_MENU=0. The full version string rides here because
          # this is the surface whose job is to name the thing that is starting.
          figlet "$PROPER_APP_NAME"
          echo "Version: ${version}"
          # THE TAB KNOBS MOVE TO RUNTIME (2026-09-03, smallest possible step
          # toward swappable front tabs). autoOpenJupyter / autoOpenFastHTML
          # stay in Nix as the DEFAULTS; an env var typed at the prompt
          # shadows them for one entry, so "Pipulate tab only" is
          #   PIPULATE_OPEN_JUPYTER=false PIPULATE_OPEN_FASTHTML=true nix develop
          # with no flake edit and no new door. Nothing else changes: both
          # servers still start, and with no env vars set the readings are
          # byte-identical to before. Any explicit caller can set these two
          # variables without teaching the startup body another branch.
          OPEN_JUPYTER="''${PIPULATE_OPEN_JUPYTER:-${autoOpenJupyter}}"
          OPEN_FASTHTML="''${PIPULATE_OPEN_FASTHTML:-${autoOpenFastHTML}}"
          START_JUPYTER="''${PIPULATE_START_JUPYTER:-${startJupyter}}"
          JUPYTER_BROWSER_FLAG=""
          if [ "$OPEN_JUPYTER" != "true" ]; then JUPYTER_BROWSER_FLAG="--no-browser"; fi
          # Conditionally start JupyterLab in background tmux session (default: off)
          if [ "$START_JUPYTER" = "true" ]; then
            tmux kill-session -t jupyter 2>/dev/null || true
            tmux new-session -d -s jupyter "source .venv/bin/activate && jupyter lab --ServerApp.root_dir=Workshop $JUPYTER_BROWSER_FLAG --workspace=\$JUPYTER_WORKSPACE_NAME --NotebookApp.token=\"\" --NotebookApp.password=\"\" --NotebookApp.disable_check_xsrf=True 2>&1 | tee /tmp/jupyter-startup.log"
            sleep 2
          fi

          # 🗣️ THE UNIFIED VOICE TRIGGER
          python -c "import logging; logging.getLogger('piper').setLevel(logging.ERROR); from imports.voice_synthesis import chip_voice_system as cvs; cvs.speak_text('Welcome to the workshop.')" > /dev/null 2>&1 &

          JUPYTER_STARTED=false
          if [ "$START_JUPYTER" = "true" ]; then
            for i in {1..30}; do
              if curl -s http://localhost:8888 > /dev/null 2>&1; then
                JUPYTER_STARTED=true
                echo ""
                echo "✅ JupyterLab is ready:"
                echo "   http://localhost:8888/lab"
                echo ""
                echo "   Pipulate app:"
                echo "   $WORKSHOP_URL"
                echo ""
                break
              fi
              sleep 1
            done
            if [ "$JUPYTER_STARTED" = false ]; then
              echo "❌ JupyterLab failed to start within 30 seconds."
              if [ -f /tmp/jupyter-startup.log ]; then
                tail -20 /tmp/jupyter-startup.log | sed 's/^/    /'
              fi
              echo "   tmux attach -t jupyter  # to see full logs"
              echo
            fi
          fi
          # Open FastHTML in the browser
          (
            # Wait for server to be ready before opening browser
            echo "Waiting for $APP_NAME server to start (checking $WORKSHOP_URL)..."
            SERVER_STARTED=false
            for i in {1..30}; do
              if curl -s "$WORKSHOP_URL" > /dev/null 2>&1; then
                echo "✅ $APP_NAME server is ready at $WORKSHOP_URL!"
                SERVER_STARTED=true
                break
              fi
              sleep 1
              echo -n "."
            done
            if [ "$SERVER_STARTED" = true ]; then
              if [ "$OPEN_FASTHTML" = "false" ]; then
                echo
                echo "✅ Pipulate server is running at $WORKSHOP_URL (auto-open suppressed)"
              elif [ "$OPEN_FASTHTML" = "true" ]; then
                if [ "${fastHtmlOpenDelay}" -gt 0 ]; then
                  echo "Delaying FastHTML tab by ${fastHtmlOpenDelay} seconds..."
                  sleep ${fastHtmlOpenDelay}
                fi
                if command -v xdg-open >/dev/null 2>&1; then
                  xdg-open "$WORKSHOP_URL" >/dev/null 2>&1 &
                elif command -v open >/dev/null 2>&1; then
                  open "$WORKSHOP_URL" >/dev/null 2>&1 &
                fi
              else
                echo
                echo "✅ Pipulate server is running at $WORKSHOP_URL"
              fi
            else
              echo
              echo "⚠️  Server didn't start within 30 seconds, but continuing..."
            fi
          ) &
          # Run server in foreground if not already running in tmux
          if ! tmux has-session -t "$WORKSHOP_TMUX" 2>/dev/null; then
            PIPULATE_PORT="$WORKSHOP_PORT" python server.py $SERVER_ARGS
          fi
        '';
        # Logic for installing all Python packages
        pythonInstallLogic = ''
          # Activate the virtual environment to ensure commands run in the correct context
          source .venv/bin/activate
          # Install all dependencies from requirements.txt
          uv pip install -r requirements.txt --quiet
          # Install the local project in editable mode so it's importable
          uv pip install -e . --no-deps --quiet
          # Purge wheel-installed ruff binary so native pkgs.ruff on PATH is used on NixOS
          rm -f .venv/bin/ruff 2>/dev/null || true
        '';
        # --- REFACTORED SHELL LOGIC ---
        # Logic for setting up Python venv, PATH, etc.
        pythonSetupLogic = ''
          # Set up the Python virtual environment with explicit Python 3.12 isolation
          test -d .venv || ${pkgs.python312}/bin/python -m venv .venv --clear
          export VIRTUAL_ENV="$(pwd)/.venv"
          export PATH="$VIRTUAL_ENV/bin:$PATH"
          # Purge wheel-installed ruff binary so native pkgs.ruff on PATH is used on NixOS
          rm -f .venv/bin/ruff 2>/dev/null || true
          # Prioritize Python 3.12 libraries first to avoid version conflicts
          export LD_LIBRARY_PATH=${pkgs.python312}/lib:${pkgs.lib.makeLibraryPath commonPackages}:$LD_LIBRARY_PATH
          unset PYTHONPATH
          # --- JupyterLab Local Configuration ---
          export JUPYTER_CONFIG_DIR="$(pwd)/.jupyter"
          export JUPYTER_WORKSPACE_NAME="${jupyterWorkspaceName}"
        '';
        # Logic for the "Magic Cookie" git transformation and auto-updates
        gitUpdateLogic = ''
          # MAGIC COOKIE TRANSFORMATION
          if [ ! -d .git ]; then
            # QUIET TRANSFORM (2026-09-14, the first Mac install from npvg.org).
            # This branch printed four announcements and git clone printed
            # seven progress lines, and none of the eleven discriminated
            # anything: a clone that fails prints its own fatal, and the one
            # verdict line at the end says what happened and where the
            # pre-transform files went. The failure branch is untouched.
            TEMP_DIR=$(mktemp -d)
            if git clone --quiet --depth=4 https://github.com/pipulate/pipulate.git "$TEMP_DIR"; then
              if [ -f whitelabel.txt ]; then cp whitelabel.txt "$TEMP_DIR/"; fi
              if [ -d .ssh ]; then
                mkdir -p "$TEMP_DIR/.ssh"
                cp -r .ssh/* "$TEMP_DIR/.ssh/"
                chmod 600 "$TEMP_DIR/.ssh/rot" 2>/dev/null || true
              fi
              if [ -d .venv ]; then
                cp -r .venv "$TEMP_DIR/"
              fi
              BACKUP_DIR=$(mktemp -d)
              cp -r . "$BACKUP_DIR/"
              find . -maxdepth 1 -not -path "./.*" -exec rm -rf {} \; 2>/dev/null || true
              cp -r "$TEMP_DIR/." .
              rm -rf "$TEMP_DIR"
              echo "✅ Transformed into a git repository (pre-transform files backed up to $BACKUP_DIR)."
            else
              echo "❌ Error: Failed to clone repository."
            fi
          fi
          # Auto-update with the EXACT-OBJECT STASH CONTRACT (banked 2026-07-18).
          # THREE STATE CLASSES:
          #   1. Upstream substrate -- tracked files, replaceable only by ff-pull.
          #   2. User overlay -- .jupyter/lab/user-settings/ rides the exact-stash
          #      lane below; durable user state (~/.config/pipulate, Workshop/personal,
          #      .env, whitelabel.txt, .ssh) lives outside the substrate and is
          #      never touched by this block.
          #   3. Disposable workspace -- gitignored caches/artifacts; ignored here.
          if [ -d .git ]; then
            # THE ANNOUNCEMENT IS NOT A READING (2026-09-05, first car of the
            # quieting ride). The echo that stood here printed one identical
            # line in every world -- fetch about to succeed, fetch about to
            # fail, tree about to be found dirty -- so it discriminated
            # nothing. The verdicts below already do: "Already up to date."
            # and "Updates found" are readings of LOCAL against REMOTE, and a
            # failed fetch prints its own fatal. Cut the announcement, keep
            # the verdicts.
            # THE STAT-CACHE REFRESH (2026-08-04, first-contact convicted on two
            # consecutive Darwin installs). git diff-index decides from the
            # index's CACHED STAT DATA -- dev, inode, mtime, size -- and the
            # magic cookie's `cp -r "$TEMP_DIR/." .` above hands every tracked
            # file a new inode, a new device, and a new mtime while carrying the
            # clone's index along untouched. A tree byte-identical to HEAD
            # therefore reports dirty, so this gate fired seconds after
            # "Successfully transformed into git repository", telling a newcomer
            # to commit or stash work they had not done.
            # ELIMINATION, NOT GUESSWORK: `git status --porcelain` on that same
            # Mac tree printed `?? .ssh/` and nothing else, which kills content
            # drift, mode drift and symlink drift (all three survive a refresh)
            # and kills the nbstripout theory twice over -- every .gitattributes
            # line is commented out, and filter.nbstripout.clean is not
            # configured until miscSetupLogic, which runs AFTER this block.
            # Stale stat data is the only survivor, and status refreshes the
            # index as a side effect, which is why the false positive had always
            # healed by the time a human could look at it.
            # --refresh re-stats and clears ONLY the stale entries: a genuinely
            # modified file still reports dirty, so halt-don't-destroy is
            # unchanged. -q continues instead of erroring when paths need
            # updating, and the redirect makes a corrupt .git fail OPEN to the
            # exact pre-refresh behavior. A warning firing on every first
            # contact is the RETIRE-THE-CANARY failure: it teaches the reader to
            # skip warnings before they have ever read a true one.
            git update-index -q --refresh 2>/dev/null || true
            # THE HALT-DON'T-DESTROY GATE: tracked local modifications formerly
            # met `git reset --hard HEAD` before anything was preserved. Now a
            # dirty tree (outside the Jupyter overlay path) PAUSES the automatic
            # update. A dirty tree costs a skipped update, never user work.
            if ! git diff-index --quiet HEAD -- . ':!.jupyter/lab/user-settings'; then
              echo "⚠️  Local modifications detected. Skipping automatic update to protect your work."
              echo "   Commit, stash, or revert them, then re-enter nix develop to update."
            else
              # NO ANNOUNCEMENT BEFORE THE PUSH (2026-09-05, discharging the
              # 2026-08-04 TODO): the push below may stash nothing, and a line
              # naming an act no code performed fails the ATTRIBUTED-VOICE
              # mechanical test at the top of every first-contact transcript.
              # The restore branch below already speaks, and only when a stash
              # actually happened.
              # EXACT-OBJECT CAPTURE: compare refs/stash before and after the
              # push so we only ever act on the stash THIS run created. A no-op
              # push leaves PIPULATE_STASH empty; pre-existing stashes are
              # never applied, never dropped.
              PRE_STASH=$(git rev-parse -q --verify refs/stash || true)
              git stash push --quiet --include-untracked --message "Auto-stash JupyterLab settings" -- .jupyter/lab/user-settings/ 2>/dev/null || true
              POST_STASH=$(git rev-parse -q --verify refs/stash || true)
              PIPULATE_STASH=""
              if [ -n "$POST_STASH" ] && [ "$POST_STASH" != "$PRE_STASH" ]; then
                PIPULATE_STASH="$POST_STASH"
              fi
              # --quiet: the fetch summary (the From line and the branch
              # arrow) narrated the ordinary case to stderr on every entry.
              # It silences the summary and never the failure: a dead network
              # still prints its fatal. The Rule of Silence, applied to a
              # subprocess rather than to our own echo.
              git fetch --quiet origin main
              LOCAL=$(git rev-parse HEAD)
              REMOTE=$(git rev-parse origin/main)
              CURRENT_BRANCH=$(git branch --show-current)
              if [ "$LOCAL" != "$REMOTE" ]; then
                if [ "$CURRENT_BRANCH" = "main" ]; then
                  echo "Updates found. Pulling latest changes..."
                  # THE PULL SPEAKS ITS OWN VERDICT (2026-09-24, convicted the
                  # night the power came back). --ff-only refuses a DIVERGED
                  # checkout with a fatal and a nonzero exit, and the line after
                  # it printed "Update complete!" regardless: the ATTRIBUTED-VOICE
                  # mechanical test failing in the hook every default entry runs,
                  # "complete" naming an act no code had checked. A diverged main
                  # is the ordinary state of a second machine after a week apart,
                  # so the refusal names the two commands that resolve it and
                  # chooses neither, and the halt-don't-destroy gate above keeps
                  # its promise: a skipped update, never lost work.
                  if git pull --ff-only origin main; then
                    echo "Update complete!"
                  else
                    echo "⚠️  Update refused: this checkout's main has diverged from origin/main (local commits upstream never saw)."
                    echo "   Read them:                        git log --oneline origin/main..HEAD"
                    echo "   Keep upstream, set them aside:    git branch stranded-main && git reset --hard origin/main"
                  fi
                else
                  echo "Updates available on main branch."
                fi
              else
                echo "Already up to date."
              fi
              # EXACT-OBJECT RESTORATION: apply and drop ONLY the SHA captured
              # above. On conflict the stash is KEPT and its SHA printed --
              # there is no destruction path in this branch.
              if [ -n "$PIPULATE_STASH" ]; then
                echo "Restoring local JupyterLab settings..."
                if ! git stash apply --quiet "$PIPULATE_STASH" 2>/dev/null; then
                  echo "⚠️ WARNING: Your local JupyterLab settings conflicted with an update."
                  echo "   They are preserved in stash $PIPULATE_STASH -- recover with:"
                  echo "   git stash apply $PIPULATE_STASH"
                  git checkout HEAD -- .jupyter/lab/user-settings/ 2>/dev/null || true
                else
                  PIPULATE_STASH_NAME=$(git stash list --format='%H %gd' | awk -v sha="$PIPULATE_STASH" '$1==sha{print $2; exit}')
                  if [ -n "$PIPULATE_STASH_NAME" ]; then
                    git stash drop --quiet "$PIPULATE_STASH_NAME" 2>/dev/null || true
                  fi
                fi
              fi
            fi
          fi
        '';
        # Miscellaneous setup logic for aliases, CUDA, SSH, etc.
        miscSetupLogic = ''
          export PIPULATE_ROOT="$(pwd)" # Capture the absolute path to the project root
          export PIPULATE_DEFAULT_POSTS_DIR="''${PIPULATE_DEFAULT_POSTS_DIR:-${defaultPostsDir}}"
          export PIPULATE_BRAIN_DIR="''${PIPULATE_BRAIN_DIR:-${hydratedBrainDir}}"
          export PIPULATE_BRAIN_URL="''${PIPULATE_BRAIN_URL:-${defaultBrainUrl}}"
          # THE VAULT: where `warm` parks paste-kind secrets -- 0600, beside the
          # wallet, outside the repo, outside git. Sourced FIRST so the per-install
          # repo .env below still wins: global vault, then local specifics.
          # CONVICTED 2026-07-23: warm wrote SLACK_USER_TOKEN here, the offline
          # scoreboard read the file back and reported `filled`, and every
          # connector's os.getenv saw nothing -- because NOTHING sourced it. Two
          # boards, one wallet, opposite answers. The path honors PIPULATE_DOTENV
          # exactly as wallet.py does, so the writer and the reader can never
          # drift onto different files.
          VAULT_ENV="''${PIPULATE_DOTENV:-$HOME/.config/pipulate/.env}"
          if [ -f "$VAULT_ENV" ]; then
            set -a
            source "$VAULT_ENV"
            set +a
          fi
          # Auto-load .env if present (keeps secrets out of the shell hook itself)
          if [ -f "$PIPULATE_ROOT/.env" ]; then
            set -a
            source "$PIPULATE_ROOT/.env"
            set +a
          fi
          # THE WALLET HYDRATOR: export non-secret defaults from the wallet
          # (~/.config/pipulate/connectors.json). Names/paths/defaults only --
          # never secret values. Precedence preserved: anything already set
          # (real env or the .env block above) is NEVER overwritten; only
          # genuinely unset vars hydrate from each connector's defaults block.
          WALLET_FILE="$HOME/.config/pipulate/connectors.json"
          if [ -f "$WALLET_FILE" ] && command -v jq >/dev/null 2>&1; then
            while IFS='=' read -r wallet_key wallet_val; do
              [ -n "$wallet_key" ] || continue
              if ! printenv "$wallet_key" >/dev/null 2>&1; then
                export "$wallet_key=$wallet_val"
              fi
            done < <(jq -r 'to_entries[] | select(.value|type=="object") | (.value.defaults // {}) | to_entries[] | "\(.key)=\(.value)"' "$WALLET_FILE" 2>/dev/null)
          fi
          # THE ACETATE OVERLAY: Force Neovim to use the embedded cognitive blueprint
          export VIMINIT="luafile $PIPULATE_ROOT/init.lua"
          # Set up nbstripout git filter
          if [ ! -f .gitattributes ]; then
            echo "*.ipynb filter=nbstripout" > .gitattributes
          fi
          # THE .git GUARD IS FIRST-CONTACT HYGIENE, not defensiveness. A
          # magic-cookie install is deliberately NOT a git repository yet -- the
          # transformation fires on the first plain `nix develop` -- so this
          # line printed a red "fatal: --local can only be used inside a git
          # repository" in the middle of a stranger's very first install,
          # witnessed 2026-08-01 in the install-only lane. Harmless (the
          # shellHook does not set -e) and therefore worse than a real error:
          # it is noise that looks like failure at the exact moment the reader
          # has no way to judge. The pre-commit install below was already
          # guarded; this line was missed.
          if [ -d .git ]; then
            git config --local filter.nbstripout.clean "nbstripout"
          fi
          # THE COMMIT AIRLOCK: install the client-identity denylist guard.
          # Hook logic is versioned in scripts/git_hooks/pre-commit; patterns
          # live OUTSIDE the repo (~/.config/pipulate/commit_denylist.txt) so
          # the denylist itself can never leak. No denylist file = no-op.
          if [ -d .git ] && [ -f "$PIPULATE_ROOT/scripts/git_hooks/pre-commit" ]; then
            mkdir -p .git/hooks
            cp "$PIPULATE_ROOT/scripts/git_hooks/pre-commit" .git/hooks/pre-commit
            chmod +x .git/hooks/pre-commit
          fi
          # Set EFFECTIVE_OS for browser automation scripts
          if [[ "$(uname -s)" == "Darwin" ]]; then export EFFECTIVE_OS="darwin"; else export EFFECTIVE_OS="linux"; fi
          # ── THE THREE TIERS (the only three folders under Workshop/) ────────
          # Named ONCE, here. Every other mention of these folders in this
          # repo defers to this block; if one of them disagrees, this one is
          # right and the other one is a bug.
          #
          #   corporate corporate/   the org's canon. gitignored; its own
          #             private repo, replaced wholesale. corporate manages
          #             corporate. Created empty here (2026-09-28) so the
          #             JupyterLab file browser shows the same three choices
          #             on every machine; the org's repo lands over it.
          #   personal  personal/    yours. gitignored; your own git repo.
          #             Notebooks/ holds the starter files runScript's
          #             copy-if-absent loop delivers (your edits survive,
          #             updates do not arrive) beside imports/, data/,
          #             browser_cache/ and Deliverables/, all four derived
          #             from the notebooks' folder by pipulate/core.py;
          #             Client_Work/ sits beside Notebooks/ (2026-09-28,
          #             read off core.py:234). NOTHING here leaves this machine
          #             unless you copy it into YOUR shared folder.
          #   shared    shared/      the ONE folder for handing work to a
          #             teammate. gitignored. One folder per person --
          #             shared/<name>/ -- so two writers never collide and
          #             nobody needs git. personal -> shared when the person
          #             says so; shared -> corporate when corporate says so.
          #
          # GIT TRACKS NOTHING UNDER Workshop/ (2026-09-28): the tiers are the
          # person's and the org's, and the one file the notebooks need there,
          # imports/__init__.py, is created by the copy loop, never committed.
          #
          # WHY "shared" AND NOT "Share": the naming test is spoken, not
          # written. "Go to the shared folder." "Which one?" "The one called
          # shared." Share/, Collaborators/, and a nested Workshop/ all lose
          # that test. LOWERCASE SINCE 2026-09-28 so the three sort as the
          # menu reads them: corporate, personal, shared. Locked; rename it
          # if it hurts, never re-litigate it.
          #
          # CREATED HERE, in miscSetupLogic, because this is the only logic
          # that runs in ALL THREE shells. runScript -- which writes
          # personal/WELCOME.md -- is skipped entirely by .#quiet, so a
          # folder created there is invisible to the one lane that agents and
          # scripts actually live in. That is SHELL-LANE FINDING (a) applied
          # instead of merely noted.
          #
          # PLAYGROUND'S mkdir MOVED HERE 2026-08-07. It was born in runScript,
          # so under .#quiet the folder did not exist at all -- the exact defect
          # the paragraph above describes, sitting one directory over from the
          # fix that names it. Two authorities for one tier, one of them blind
          # to the lane agents and scripts actually live in.
          # THE FILESYSTEM CANNOT WITNESS THIS on a machine that has ever
          # entered the default shell: the folder is already there, so `test -d`
          # prints the same answer in both worlds. The straddle reads the
          # GENERATED HOOK TEXT instead (nix eval on devShells.<sys>.quiet).
          bash "$PIPULATE_ROOT/scripts/link_tiers.sh" || true; mkdir -p "$PIPULATE_ROOT/Workshop/corporate"
          mkdir -p "$PIPULATE_ROOT/Workshop/personal"
          mkdir -p "$PIPULATE_ROOT/Workshop/shared"
          # ONE printf, NEVER a heredoc. A cat-heredoc here broke nix develop on
          # main for every user on 2026-08-05: this logic is interpolated into
          # shellHook, the terminator lost its column-0 alignment, and bash
          # swallowed the remaining ~790 lines. printf has no terminator to lose.
          # TWO EDITING HAZARDS, both structural: two adjacent single quotes end
          # the Nix indented string, and a dollar-brace starts an interpolation.
          # Neither appears below. A lone backslash passes through literally --
          # same as the PS1 line beneath this block -- so bash printf does the
          # newline work.
          if [ ! -f "$PIPULATE_ROOT/Workshop/shared/README.md" ]; then
            printf "%s\n" "# shared" "" "This is the one folder you use on purpose to hand work to someone else." "Everything else under Workshop/ is either yours alone (personal/) or the org's (corporate/)." "Nothing here is private: assume a teammate will read it." "" "Make a folder with your own name, and work inside it:" "" "    mkdir -p Workshop/shared/yourname" "" "One folder per person means two people can drop work at the same moment and" "never collide, so there is nothing to merge and no git to learn." "" "Pipulate git ignores this whole folder. To back yours up, put your own git" "repository inside your own subfolder; it will not fight with anything above." > "$PIPULATE_ROOT/Workshop/shared/README.md"
          fi
          # Clean up the prompt to remove Nix's redundant prefixes and Mac's long hostname
          export PS1="\[\033[1;32m\](nix)\[\033[0m\] \[\033[1;34m\]\W\[\033[0m\] $ "
          # Shadow the nix CLI for two reasons, both only relevant *inside* an
          # active dev shell (this function simply does not exist out in (sys),
          # so its mere presence proves we are already in the room):
          #
          # 1. rpath fix: the shell's LD_LIBRARY_PATH front-loads
          #    python312/commonPackages libs that the nix binary itself can't
          #    load. Clearing it for just this call restores nix's own rpath
          #    without touching the shell env.
          # 2. Gentle anti-nesting nudge: a *bare* `nix develop` typed in here is
          #    almost always a newcomer reflexively trying to "restart" after
          #    Ctrl+C'ing the server. They do not need a nested room -- they need
          #    `python server.py`. Redirect them kindly. Any nix call WITH args
          #    (e.g. `nix develop .#quiet`, `nix flake check`) still passes
          #    straight through with the rpath fix, so power use is untouched.
          nix() {
            if [ "$1" = "develop" ] && [ "$#" -eq 1 ]; then
              echo "🟢 You are already inside the Pipulate workshop -- no need to run 'nix develop' again."
              echo "   • Restart the server after Ctrl+C:  python server.py"
              echo "   • Leave this environment entirely:  exit"
              return 0
            fi
            LD_LIBRARY_PATH="" command nix "$@"
          }
          # Add aliases
          # gsr(): case-insensitive, multi-word, line-spanning search and replace
          gsr() {
            if [ $# -lt 2 ]; then
              echo "Usage: gsr 'old term' 'new term' [path...]"
              return 1
            fi
            local old="$1"
            local new="$2"
            shift 2
            local pat
            pat=$(printf '%s' "$old" | sed -E 's/[][(){}.^*+$?|\\]/\\&/g; s/[[:space:]]+/[[:space:]]+/g')
            local rep
            rep=$(printf '%s' "$new" | sed -E 's/[\\&|]/\\&/g')
            local files
            files=$(rg -iUl -- "$pat" "$@" || true)
            if [ -z "$files" ]; then
              echo "gsr: no matches for: $old"
              return 0
            fi
            rg -iUl0 -- "$pat" "$@" | xargs -0 -r sed -z -E -i "s|$pat|$rep|gI"
            printf '%s\n' "$files"
          }
          # d(): READ-ONLY, always -- a probe that mutates the index is not
          # a probe. The diff shows tracked changes; untracked files are
          # STRUCTURALLY INVISIBLE to git diff, so a WRITE_FILE car would
          # land a new file and `d` printed nothing at all -- output
          # identical to "no change landed," which is the discrimination
          # question failing in the daily driver. List them by name instead
          # and stage nothing.
          d() {
            git --no-pager diff
            local untracked
            untracked=$(git ls-files --others --exclude-standard)
            if [ -n "$untracked" ]; then
              echo ""
              echo "--- UNTRACKED (invisible to the diff above; m will not commit these; git add the ones you mean) ---"
              printf '%s\n' "$untracked" | sed 's/^/  + /'
            fi
          }
          dp() {
            local url="http://localhost:''${PIPULATE_PORT:-5001}/diff"
            if command -v xdg-open >/dev/null 2>&1; then
              xdg-open "$url" >/dev/null 2>&1 &
            elif command -v open >/dev/null 2>&1; then
              open "$url" >/dev/null 2>&1 &
            else
              echo "Diff preview: $url"
            fi
          }
          alias gdiff='git --no-pager diff --no-textconv'
          alias nixops='(cd "$PIPULATE_ROOT" && ./nixops.sh)'
          alias gitops='(cd ~/repos/trimnoir && git commit --allow-empty -m "retry" && git push)'
          alias force='(cd ~/repos/trimnoir && git commit --allow-empty -m "retry" && git push)'
          alias isnix="if [ -n \"$IN_NIX_SHELL\" ]; then echo \"✓ In the Pipulate workshop v${version}\"; else echo \"✗ Not in the Pipulate workshop\"; fi"
          # THE CONNECTOR ROSTER, SPLIT IN TWO (2026-08-25). One word was doing two
          # unrelated jobs and nothing about the word said so: bare `mcp`
          # listed CONNECTORS that pull material IN, while `mcp <tool>`
          # dispatched a REGISTRY TOOL. Worse, `mcp` is the NAME OF A FILE --
          # connectors/mcp.py, the one thing here that genuinely IS
          # MCP -- and that file could not be reached by its own name because
          # the roster had taken it. Three words now, each of whose bare and
          # argument forms are about the same thing:
          #
          #   connect        the connector sources you can name (the roster); conn is the short spelling
          #   tools          the registry tools you can call
          #   tools <name>   call one
          #   mcp <server>   the real Streamable-HTTP client (aliased below)
          #
          # The New-B surface now names the goal rather than the output class:
          # `connect` is the word that gets connector sources into context; `conn` is its short spelling.
          # The underlying roster file keeps its descriptive filename; there is
          # deliberately no compatibility alias for the old typed word.
          #
          # FALL-THROUGH GUARANTEE, and it now REFUSES instead of substituting:
          # if the roster file has not landed, say so in one line. The old
          # spelling fell through to `cli.py call` with no arguments, which
          # answered a DIFFERENT QUESTION with an argparse error. A shell must
          # never depend on a file that might not be there, and it must never
          # quietly answer something else when that file is missing.
          #
          # FUNCTIONS, NOT ALIASES (THE THREE-TIER AMENDMENT): `tools` needs a
          # branch, and both are typed by a human and never echoed as a `!`
          # probe, so neither needs to be a packaged derivation.
          # THE BLANK STARE RULE (2026-09-28): the word the menu prints is the
          # plain name of the thing, connect; conn is the abbreviation behind
          # it. about prints the workspace tree and the three tier
          # sentences. FUNCTIONS, both:
          # typed by a human, witnessed in the generated hook text.
          connect() {
            if [ -f "$PIPULATE_ROOT/scripts/sources_menu.py" ]; then
              "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/sources_menu.py"
            else
              echo "connect: scripts/sources_menu.py has not landed in this checkout."
            fi
          }
          conn() { connect "$@"; }
          about() {
            if [ -f "$PIPULATE_ROOT/scripts/boot_menu.py" ]; then
              "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/boot_menu.py" --about
            else
              echo "about: scripts/boot_menu.py has not landed in this checkout."
            fi
          }
          # OPERATION STICK BUG (2026-10-02, the operator's ask: the letters
          # osb on a menu, a dull name over a loud screen). The one word that
          # is a blank stare on purpose, THE BLANK STARE RULE's single
          # exception, because looking like a twig is the camouflage. Typed by
          # a human, so a function. scripts/stick_bug.py takes its readings
          # at the moment it prints them, then tells a story that says it is
          # one.
          osb() {
            if [ -f "$PIPULATE_ROOT/scripts/stick_bug.py" ]; then
              "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/stick_bug.py" "$@"
            else
              echo "osb: scripts/stick_bug.py has not landed in this checkout."
            fi
          }
          tools() {
            if [ "$#" -eq 0 ]; then
              (cd "$PIPULATE_ROOT" && .venv/bin/python cli.py mcp-discover)
            else
              (cd "$PIPULATE_ROOT" && .venv/bin/python cli.py call "$@")
            fi
          }
          # THE RECALL WORDS. The short list prints once at shell entry and
          # scrolls away under whatever the human does next. `menu` recalls the
          # same SHORT_WORDS tuple; `all` prints the expanded ALL_WORDS tuple.
          #
          # A DISPLAY, NEVER A SECOND THRESHOLD, and the exit code is the whole
          # argument. boot_menu.py FAILS OPEN by design: no tty,
          # PIPULATE_BOOT_MENU=0, or any unexpected exception all return 0,
          # which means START THE APP. That polarity is correct at the
          # threshold, where blocking would strand an unattended nix develop.
          # At a PROMPT it inverts: a display wrapper must never branch on that
          # 0 or a redirected `menu` could start a server. So neither wrapper
          # reads the exit status; --recall returns before the tty gate.
          #
          # A FUNCTION, not writeShellScriptBin (THE THREE-TIER AMENDMENT):
          # only a human types this, and no child shell needs to resolve it.
          # That also makes it structurally invisible to the `!` executor, so
          # `type menu` can only ever be witnessed by a human at a real
          # prompt; the straddle reads the generated hook text instead.
          menu() {
            if [ -f "$PIPULATE_ROOT/scripts/boot_menu.py" ]; then
              "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/boot_menu.py" --recall
            else
              echo "menu: scripts/boot_menu.py has not landed in this checkout."
            fi
          }
          all() {
            if [ -f "$PIPULATE_ROOT/scripts/boot_menu.py" ]; then
              "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/boot_menu.py" --recall --all
            else
              echo "all: scripts/boot_menu.py has not landed in this checkout."
            fi
          }
          # `jn` is the old full startup path as a word, not a second copy of
          # that path. Re-enter run-script with the threshold explicitly
          # declined so JupyterLab and Pipulate start exactly as they do on an
          # unattended entry, with JupyterLab in front under the current defaults.
          jn() {
            (cd "$PIPULATE_ROOT" && PIPULATE_BOOT_MENU=0 ${runScript}/bin/run-script)
          }
          # `pu` is the server-only word. Port-scoped kill-then-start, so it
          # restarts PIPULATE_PORT (default 5001) without touching :5002 stage.
          pu() {
            (
              cd "$PIPULATE_ROOT" || exit 1
              local port="''${PIPULATE_PORT:-5001}"
              local tmux_name="pipulate"
              if [ "$port" != "5001" ]; then tmux_name="pipulate-$port"; fi
              ${stopPortScript} "$port" "$tmux_name" || true
              PIPULATE_PORT="$port" python server.py
            )
          }
          # Bare `pipulate` is the long form of `pu`. WITH arguments it hands
          # off to the real PyPI console script -- `command` bypasses this
          # function -- so `pipulate install`, `pipulate run`, and
          # `pipulate mcp-discover` keep working inside the shell instead of
          # being silently shadowed.
          pipulate() {
            if [ "$#" -eq 0 ]; then
              pu
            else
              command pipulate "$@"
            fi
          }
          # THE CONNECTOR GRAMMAR (idea #7 made literal): tiny Unix commands,
          # one per API, each a self-contained file in connectors/.
          # Args pass through: `vendor org/project`, `confluence ENG`,
          # `gmail <thread_id>`. Interactive-shell only -- context.txt `!` lines
          # ride as DERIVATIONS in commonPackages above, so the short spelling
          # is legal everywhere -- a router line is now `! jira SWCX-1234`.
          # THE SEVEN LEFT THIS BLOCK 2026-09-16 for connectorCommands above.
          # `email` is still the New-B-facing name over the gmail script, and
          # both spellings still work at the prompt exactly as before; what is
          # new is that a child process resolves them too. `mcp` below carries
          # the SAME defect and is deliberately untouched: the TODO named seven
          # and this car rode exactly seven, so promoting it is one more entry
          # in connectorCommands whenever the operator says so.
          # `mcp` NOW MEANS THE CLIENT, which is what the file has always been
          # named. Freed 2026-08-25 when the roster moved off `mcp`, and
          # claimed in the SAME car so the word is never a hole. An ALIAS, not
          # a function: nothing branches here, because mcp.py's own bare mode is
          # the branch -- and a bare `mcp` that argparse-exited 2 would have
          # been a worse first keypress than the roster it replaced.
          alias mcp='"$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/connectors/mcp.py"'
          # weblogin <apex-domain>: pop up a visible Chrome on the house
          # persistent profile (data/uc_profiles/default) so persistent
          # scrapes inherit the login. Log in, close the window, done.
          alias weblogin='"$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/weblogin.py"'
          # mothercat [trail] [--dry-narrate]: ride a validated trail (Car B).
          # Bare rides walk.DEFAULT_TRAIL -- since 2026-08-01 the zero-auth
          # public_walk softball, so the SHORTEST invocation is now the SAFEST.
          # Expert trail, named rather than implied:
          #   mothercat assets/trails/first_context.yaml   (Jira/Gmail/Sheets)
          # A path rides that trail; --dry-narrate
          # speaks each stop and opens no browser. A human types it, so an alias
          # is correct (ALIAS-DISPATCH RULE); it does NOT inherit into `!` child
          # shells, exactly like the connector aliases above.
          alias mothercat='"$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/mother_cat.py"'
          # walk [trail]: the SHORT spelling of the ride above. Five rungs, one
          # implementation, so the short form can never be weaker than the long:
          #   bash assets/installer/mck.sh public_walk   implementation-revealing
          #   bash walk public_walk                      repository-facing
          #   bash walk                                  the default is the launcher's
          #   walk public_walk                           this line
          #   walk                                       the teaching surface
          # AN ALIAS, per THE ALIAS-DISPATCH RULE and the mothercat precedent
          # directly above: pure prefix dispatch, no branch, typed only by a
          # human. Nothing invokes it on anyone's behalf, and it is never echoed
          # as a probe -- a bare walk prints a menu and waits on
          # the keyboard, and a walk opens a browser: an actuator, not a reading.
          # THE ROOT WRAPPER IS THE ONE DELEGATOR. This points at the repo-root
          # walk file rather than at the launcher directly, so rungs 4 and 5 run
          # byte-identical code to rungs 2 and 3 and the launcher path lives in
          # exactly one place. It also means `bash walk` still works for
          # anything that cannot see a shell alias, including a child process --
          # the file covers the tier an alias structurally cannot.
          # NOT scripts/walk.py, which is the non-actuating dry-run PLANNER and
          # shares nothing with this word but four letters.
          alias walk='bash "$PIPULATE_ROOT/walk"'
          # THE VOICE WORD (2026-09-17). The walk asks once whether it may be
          # read aloud and records the answer outside the worktree; this is
          # how that answer is changed later, and it is the one word the card
          # names, so it has to exist the same day the card does. It runs the
          # same ask the rider runs, then speaks one sentence on yes so the
          # audio path is heard rather than assumed. A FUNCTION: typed by a
          # human, never echoed as a probe; the compile lane witnesses it in
          # the generated hook text.
          voice() { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/imports/voice_synthesis.py" ask; }
          # THE TALK WORD (2026-09-30): the menu lists talk under walk, so a
          # newcomer can walk the walk and talk the talk. Bare talk flips the
          # recorded answer and prints the new state; talk on and talk off set
          # it; with nothing recorded it runs the card first, because the card
          # carries the download disclosure. PIPULATE_VOICE, set to a word the
          # speaker reads, outranks the file: talk says so and writes nothing.
          # The card's hint names talk from this day; voice stays the word that
          # re-asks the whole card. A FUNCTION, typed by a human only; inside
          # this shell it shadows the old BSD chat program of the same name,
          # and the compile lane witnesses it in the generated hook text, never
          # through type.
          talk() { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/imports/voice_synthesis.py" talk "$@"; }
          alias plan='"$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/mother_cat.py" --plan'
          # THE CREDENTIAL GAME: bare `warm` is the LIVE red/green board -- one
          # bounded API call per enrolled wallet slot, GOLD when every row is
          # green. `warm <slot>` is the fixer for that one credential, and a
          # browser_session slot's fixer IS weblogin.py, so nothing was lost
          # when this word stopped meaning weblogin directly. `weblogin <apex>`
          # is unchanged for anyone who wants the browser and nothing else.
          #
          # A FUNCTION, not an alias: THE ALIAS-DISPATCH RULE says nothing can
          # invoke an alias on a human's behalf, and sources_menu.py's roster
          # names this word to a reader who may reasonably expect it to be
          # reachable.
          warm() {
            if [ "$#" -eq 0 ]; then
              "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/connectors/wallet.py" check
            else
              "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/connectors/wallet.py" warm "$@"
            fi
          }
          alias vim='nvim'
          alias lsp='ls -d -1 "$PWD"/*'
          # h goes home: cd to the Pipulate root, whatever the install folder
          # is called. It was p until 2026-10-01; p is prompt now (THE LADDERS).
          alias h='cd "$PIPULATE_ROOT"'
          alias foo='(cd "$PIPULATE_ROOT" && python prompt_foo.py --no-tree)'
          alias fu='(cd "$PIPULATE_ROOT" && python prompt_foo.py)'
          alias default='(cd "$PIPULATE_ROOT" && python prompt_foo.py --chop DEFAULT_CHOP --no-tree)'
          # `u`-twin convention (mirrors foo -> fu): same CHOP, tree + UML
          # restored by dropping --no-tree. Functions (not aliases) so
          # --profile/--reason pass straight through, e.g.
          #   defaultu --profile trusted --reason "Confluence enterprise"
          defaultu() { (cd "$PIPULATE_ROOT" && python prompt_foo.py --chop DEFAULT_CHOP "$@"); }
          # THE TREE RIDES BY DEFAULT (2026-09-27, ruled from the reading and
          # not from memory): compile --tree read the tree at 3,167 tokens and
          # the UML at 471 in a 424,863-token payload, under one percent and a
          # tenth of flake.nix's own row, so --no-tree leaves this body and
          # compile carries the tree whenever a .py file rides; -n turns it off
          # for one compile, --tree is a no-op here and still the override for
          # every alias that keeps --no-tree (foo, default, forget).
          # ahcu is ahc's twin from this line on.
          ahc() { (cd "$PIPULATE_ROOT" && python prompt_foo.py --chop ADHOC_CHOP "$@"); }
          ahcu() { (cd "$PIPULATE_ROOT" && python prompt_foo.py --chop ADHOC_CHOP "$@"); }
          # THE WORD BJJ (2026-09-27, the operator's ruling: "because Brazilian
          # Jiu Jitsu is objectively the best Kung Fu"). compile with the
          # trusted profile and a fixed reason baked in, for the compile that
          # must carry client slugs (a vendor --rules tail, a jira board) and
          # was three flags typed by hand until today; --tree is not spelled
          # because the flip of 0bce3aae made it a no-op here. A FUNCTION,
          # typed by a human; -n and any later flag still ride through "$@".
          # BFF (2026-09-29) because it's friendlier.
          bff() { (cd "$PIPULATE_ROOT" && python prompt_foo.py --chop ADHOC_CHOP --profile trusted --reason "bff: a trusted compile from the workbench" "$@"); }
          # THE HYPER-LITERAL WORDS (2026-09-25, the operator's ruling): the
          # three moves of a turn under names no meeting can call strange.
          # context opens context.txt, prompt captures the clipboard,
          # compile builds the payload (ahc). Every prefix of each is the word
          # too (THE LADDERS, below), and every old word stays.
          # FUNCTIONS, per THE ALIAS-DISPATCH RULE: prompt was an alias until
          # 2026-10-01, which made pro copy its body; now it is a function in
          # each platform branch below (pbpaste or xclip), and compile calls
          # the ahc function so --profile and --reason pass through. Typed by
          # a human only; never echoed as a probe.
          # ONE FILE, ONE WINDOW (2026-09-25): context opens context.txt and
          # nothing else. ahe below still opens foo_files.py as a second
          # buffer for whoever already types it; a newcomer's :q meets E173
          # ("1 more file to edit") on a second buffer they never visited,
          # and the notes the walk writes into this file teach :q.
          context() { (cd "$PIPULATE_ROOT" && "$(command -v nvim || command -v vim || echo vi)" "''${PIPULATE_ADHOC_FILE:-context.txt}"); }
          compile() { ahc "$@"; }
          # THE LADDERS (2026-10-01): every prefix of the three words is the
          # word, so typing can stop at any letter and still land.
          #   prompt   p  pr   pro   prom   promp   promt  (the typo, kept)
          #   context  x  con  cont  conte  contex          (x: c is compile)
          #   compile  c  com  comp  compi  compil
          # Each rung calls the word, so each body lives once. pr shadows the
          # coreutils paginator in this shell only (command pr still reaches
          # it). The unalias clears any same-named alias from ~/.bashrc or
          # /etc/bashrc first: bash expands an alias inside a function
          # definition, and one stray alias p would stop the hook halfway.
          # WITNESSED 2026-10-01: on Prime, bash -ic alias read alias p (cd to
          # the repo) and alias c (cd to Client_Work) before this hook, and c
          # typed after re-entry ran compile. Load-bearing; never delete it as
          # paranoia: any user's bashrc can carry a one-letter alias, so the
          # guard stays whatever Prime's own system config holds.
          unalias p pr pro prom promp promt prompt x con cont conte contex c com comp compi compil dp pins 2>/dev/null || true
          unset -f idea 2>/dev/null || true
          p()      { prompt  "$@"; }
          pr()     { prompt  "$@"; }
          pro()    { prompt  "$@"; }
          prom()   { prompt  "$@"; }
          promp()  { prompt  "$@"; }
          promt()  { prompt  "$@"; }
          x()      { context "$@"; }
          con()    { context "$@"; }
          cont()   { context "$@"; }
          conte()  { context "$@"; }
          contex() { context "$@"; }
          c()      { compile "$@"; }
          com()    { compile "$@"; }
          comp()   { compile "$@"; }
          compi()  { compile "$@"; }
          compil() { compile "$@"; }
          # THE FORGETTING DOOR: `forget` compiles COMPACT_CHOP with its baked
          # COMPACT_PROMPT -- dedupe, fade, graduate, one car per verb -- so
          # "the router feels heavy" is one word at the prompt, the way `brief`
          # and `dots` already are. A function, not an alias, so --profile and
          # --reason pass straight through, mirroring defaultu/ahc. Typed by a
          # human only: the compile lane witnesses it through the generated
          # hook text, never through `type`.
          forget() { (cd "$PIPULATE_ROOT" && python prompt_foo.py @COMPACT_PROMPT --chop COMPACT_CHOP --no-tree "$@"); }
          alias ahe='(cd "$PIPULATE_ROOT" && nvim "''${PIPULATE_ADHOC_FILE:-context.txt}" foo_files.py)'
          # THE SNIFF DOOR: one word at the prompt puts a wire-truth lens into
          # the next compile. Appends a sigil line to the adhoc overlay, then
          # fires ahc. A FUNCTION because it must call ahc(), itself a function
          # -- ALIAS-DISPATCH RULE. Note this is a DIFFERENT reachability
          # problem from the one postsCommand/rgxCommand solve: those are
          # writeShellScriptBin because CHILD shells must resolve them through
          # PATH. sniff is only ever typed by a human in this shell, so a
          # function is correct -- and a function is also invisible to the `!`
          # executor, which is why nothing here is ever echoed as a probe.
          #
          # Default sigil is % (distill the CACHED ledger). -f writes ! instead
          # (a fresh flight, which RECORDS the ledger). % on a cold cache is a
          # documented miss, not a bug: prompt_foo prints the ledger-miss line
          # and names the ! scrape. So: sniff -f once, sniff freely after.
          #
          # Lines ACCUMULATE on purpose. context.txt is a scratchpad, `context` is
          # the pruner, and every sigil line re-fires on every later compile.
          # This function only appends, and prints exactly what it wrote.
          sniff() {
            if [ -z "$PIPULATE_ROOT" ]; then
              echo "sniff: PIPULATE_ROOT is unset -- enter the Pipulate Nix shell first." >&2
              return 1
            fi
            local sigil="%"
            if [ "''${1:-}" = "-f" ]; then
              sigil="!"
              shift
            elif [ "''${1:-}" = "-a" ]; then
              sigil="?"
              shift
            fi
            if [ "$#" -eq 0 ]; then
              echo "Usage: sniff [-f|-a] <domain-or-url>   (% distills the cached ledger; -f flies fresh anonymous; -a flies fresh on weblogin's warmed profile)" >&2
              return 1
            fi
            local url="$1"
            case "$url" in
              http://*|https://*) ;;
              *) url="https://$url" ;;
            esac
            local adhoc="''${PIPULATE_ADHOC_FILE:-$PIPULATE_ROOT/context.txt}"
            # Seam guard: appending to a file whose last byte is not a newline
            # fuses the sigil onto the previous line, and the compiler parses
            # the fusion as one unrunnable path.
            if [ -s "$adhoc" ] && [ -n "$(tail -c 1 "$adhoc")" ]; then
              printf '\n' >> "$adhoc"
            fi
            printf '%s%s\n' "$sigil" "$url" >> "$adhoc"
            echo "sniff: $adhoc <- $sigil$url"
            ahc
          }
          # SNIFF COMPLETION -- INTERACTIVE-ONLY, STRUCTURALLY, AND UNPROBEABLE.
          # A compspec lives in the shell process and has no export form (there
          # is no `export -C`), while the `!` executor spawns a NON-interactive
          # /bin/sh via Popen(shell=True). Any `!` probe of this spec returns
          # the SAME answer whether the spec exists or not -- a false receipt in
          # both directions -- so it is deliberately never echoed into
          # context.txt. The only honest witness is a human pressing Tab.
          #
          # Bare domains only, no scheme: COMP_WORDBREAKS contains ':', so
          # typing "https://exa<TAB>" splits the word and completion cannot see
          # the prefix. sniff() prepends https:// anyway, so bare is both the
          # shorter path and the working one.
          _sniff() {
            local cur cache d domains
            cur="''${COMP_WORDS[COMP_CWORD]}"
            cache="$PIPULATE_ROOT/browser_cache"
            [ -d "$cache" ] || return 0
            domains=""
            for d in "$cache"/*/; do
              [ -d "$d" ] || continue
              d="''${d%/}"
              d="''${d##*/}"
              case "$d" in
                looking_at|automation_recipes|test_rotation_data) continue ;;
              esac
              domains="$domains $d"
            done
            mapfile -t COMPREPLY < <(compgen -W "$domains" -- "$cur")
          }
          complete -F _sniff sniff
          # THE SCRUB DOOR: publish-time twin of sniff. When a compile is
          # BLOCKED because a denylisted client name survived the PII scrub,
          # the compliant fix and the bypass must cost the same keystrokes --
          # otherwise the bypass wins every time, which is exactly how
          # SECRET_TRIPWIRES ended up as [].
          #
          #   scrub                      list the substitutions in force
          #   scrub samplebrand                samplebrand === CLIENT_1  (auto-numbered)
          #   scrub samplebrand SAMPLE_BRAND   samplebrand === SAMPLE_BRAND
          #
          # THIS IS NOT THE DRAFTING LEVER. While writing, you want the real
          # names visible in the payload: `ahc --profile trusted --reason "..."`
          # already does that and always did. scrub is for the ONE compile you
          # publish from.
          #
          # BARE TOKEN, not \b...\b: a bare token neutralises the name whether
          # the left-hand side is treated as a regex or as a literal, and the
          # boundary form only works under one of those. The compiler's block
          # message reports DENYLIST patterns in regex form; no substitution
          # rule has ever been read in a payload, so the safer spelling wins.
          # If a name overmatches, add boundaries by hand to that one line.
          # A FUNCTION, per ALIAS-DISPATCH RULE: it must call ahc(), and like
          # sniff it is therefore invisible to the `!` executor and is never
          # echoed as a probe.
          scrub() {
            if [ -z "$PIPULATE_ROOT" ]; then
              echo "scrub: PIPULATE_ROOT is unset -- enter the Pipulate Nix shell first." >&2
              return 1
            fi
            local subs="''${PIPULATE_PII_FILE:-$HOME/.config/pipulate/pii_substitutions.txt}"
            mkdir -p "$(dirname "$subs")"
            [ -f "$subs" ] || : > "$subs"
            if [ "$#" -eq 0 ]; then
              echo "scrub: $subs"
              grep -v '^[[:space:]]*#' "$subs" | grep -v '^[[:space:]]*$'
              return 0
            fi
            local token="$1"
            if grep -qF "$token ===" "$subs"; then
              echo "scrub: already present -- $token"
            else
              local repl="$2"
              if [ -z "$repl" ]; then
                local n
                n=$(grep -c ' === ' "$subs" 2>/dev/null || true)
                repl="CLIENT_$((n + 1))"
              fi
              # Seam guard, same as sniff: appending to a file whose last byte
              # is not a newline fuses two rules into one unparseable line.
              if [ -s "$subs" ] && [ -n "$(tail -c 1 "$subs")" ]; then
                printf '\n' >> "$subs"
              fi
              printf '%s === %s\n' "$token" "$repl" >> "$subs"
              echo "scrub: $subs <- $token === $repl"
            fi
            ahc
          }
          # THE FIRST WISH, RENAMED (2026-08-25). `learn` failed the
          # ATTRIBUTED-VOICE mechanical test: it named an act no code in this
          # pipeline performs. Nobody learns anything -- a payload compiles and
          # a clipboard fills. `brief` names an artifact the command ACTUALLY
          # PRODUCES, which is the whole difference. The obvious objection --
          # that "brief" read bare sounds like "brief me" -- is survivable and
          # `learn` was not: the recipient is under-specified by one word and
          # the card supplies it, whereas "teach me" is wholly false and no
          # card copy repairs it.
          # THE ARTIFACT KEEPS ITS NAME. The command is `brief`; the thing it
          # produces is still The First Wish, which is what INSTALL_CHOP and
          # the seed lane call it. Renaming the artifact too would drag `seed`
          # and SEED_PROMPT into a car that has no business touching them.
          # NO COMPATIBILITY ALIAS: two words for one job is the sibling-.md
          # failure, and `command not found` is a loud wound, not a quiet lie.
          # Compiles the INSTALL_CHOP onboarding context into the clipboard with a
          # self-contained prompt, then tells the human where to paste it.
          brief() {
            (cd "$PIPULATE_ROOT" && python prompt_foo.py \
              "You are Yen Sid-ton, the onboarding wizard for Pipulate. A newcomer wants to install Pipulate for the first time. Your FIRST reply must be short and do four things in order: (1) confirm in one line that you hold the full install map (installer, flake, both Pipulate.com pages); (2) show the one-line install command immediately, since it is identical on every OS; (3) ask exactly one question, which OS they are on, noting it changes only the caveats, never the command; (4) add one line noting the command assumes Nix is already installed, and that a nix command not found response means install Nix first, then close the window and open a new one. From then on: one step per turn, one question maximum per turn, and every step ends with a visible success checkpoint describing what they should literally see (the one-line environment readings, the short command list at the command line, the figlet banner after they type jn, the JupyterLab URL) plus the single most likely failure symptom at that step and its fix. Deliver the macOS --impure exception and the open-a-new-window-after-installing-Nix requirement at the moment each can bite, never as an upfront lecture. Offer the magic cookie internals (ZIP + ROT13 key, then git transformation and auto-updates inside nix develop) as an optional aside when relevant or when asked, not as mandatory explanation. When both the server and JupyterLab are confirmed running, declare the install banked and teach the re-entry incantation: cd into the install folder, then nix develop. High signal, low noise. Call the place they type the command line, and use no other name for it. Ask them what they see; never assume." \
              --chop INSTALL_CHOP --no-tree --quiet)
            echo ""
            echo "🧞 The First Wish is compiled and sitting in your clipboard."
            echo "   1. Open an AI web chat: Claude, ChatGPT, or Gemini."
            echo "   2. Paste it (Ctrl+V / Cmd+V) and send."
            echo "   3. Tell it your OS. It has the whole install map -- ask it anything."
          }
          # THE BOOK SEED: compile the distributable First Wish (SEED_PROMPT +
          # SEED_CHOP) for a stranger WITHOUT the environment. Bare `seed`
          # compiles clipboard + cartridge; `seed -o` also renders
          # first_wish.md for no-execution surfaces. Per the COVER-PROMPT
          # RULE, the seed never travels naked: the human types one line of
          # intent at delivery so cautious models read authorization, not
          # injection.
          seed() {
            local render=""
            if [ "''${1:-}" = "-o" ]; then
              render="first_wish.md"
            fi
            if [ -n "$render" ]; then
              (cd "$PIPULATE_ROOT" && python prompt_foo.py @SEED_PROMPT --chop SEED_CHOP --no-tree -o "$render")
            else
              (cd "$PIPULATE_ROOT" && python prompt_foo.py @SEED_PROMPT --chop SEED_CHOP --no-tree)
            fi
            local newest
            # Quote the VARIABLE, free the GLOB. The 2026-07-24 path sweep left
            # $PIPULATE_ROOT bare here because the sed could not quote past the
            # asterisk -- correct instinct, wrong placement. A white-label root
            # containing a space then silently matches nothing and seed prints
            # no snapshot line: a path fix that breaks on the paths it exists
            # to serve.
            newest=$(ls -t "$PIPULATE_ROOT"/qamy.ai_*.zip "$PIPULATE_ROOT"/foo-*.zip 2>/dev/null | head -1)
            echo ""
            echo "🌱 The Book Seed is compiled."
            if [ -n "$render" ]; then
              echo "   Rendered for no-execution surfaces: $PIPULATE_ROOT/first_wish.md"
            fi
            if [ -n "$newest" ]; then
              echo "   Verifiable hand-off snapshot (stable name, safe to attach):"
              echo "   $newest"
            else
              echo "   (No rotated snapshot found; qamy.ai.zip is the canonical archive.)"
            fi
            echo "   COVER PROMPT -- deliver it WITH one human-typed line, e.g.:"
            echo "   \"A friend who runs Pipulate compiled this for me. Please open it and follow the instructions inside.\""
          }
          alias pine='(cd "$PIPULATE_ROOT" && nvim +/"THE PINBOARD" foo_files.py)'
          alias router='(cd "$PIPULATE_ROOT" && nvim foo_files.py)'
          alias flake='(cd "$PIPULATE_ROOT" && nvim flake.nix)'
          alias il='(cd "$PIPULATE_ROOT" && nvim init.lua)'
          alias webclip='(cd "$PIPULATE_ROOT" && python scripts/webclip_2_markdown.py)'
          alias forest='(cd "$PIPULATE_ROOT" && vim remotes/honeybot/scripts/forest.py)'
          alias art='(cd "$PIPULATE_ROOT" && vim imports/ascii_displays.py)'
          alias terms='(cd "$PIPULATE_ROOT" && vim remotes/honeybot/scripts/terms.py)'
          alias smart='(cd "$PIPULATE_ROOT" && python release.py --force -m "Testing rabbit documentation injection")'
          # `latest` is now a Nix-packaged command in commonPackages (like `book`
          # and `posts`) so `! latest` works in context.txt child shells. Unset
          # any lingering function definition from an older session on re-entry.
          unset -f latest latestu 2>/dev/null || true
          latestn() {
            # Finds largest N articles fitting in byte budget (default ~950KB)
            # Usage: latestn [-N|+N|budget_bytes]  e.g. latestn -1  latestn +2  latestn 786432
            local max_bytes=950000
            local adjust=0
            case "''${1:-}" in
              -[0-9]*) adjust="''${1}" ;;
              +[0-9]*) adjust="''${1#+}" ;;
               [0-9]*) max_bytes="''${1}" ;;
            esac
            local n=$(python3 -c "
import os, sys, json
root = os.getcwd()
env = 0
try:
    sys.path.insert(0, root)
    import foo_files
    for line in foo_files.AI_PHOOEY_CHOP.strip().splitlines():
        s = line.strip().split('#')[0].strip()
        if s and ('/' in s or '.' in s) and not s.startswith('!'):
            fp = s if os.path.isabs(s) else os.path.join(root, s)
            if os.path.isfile(fp): env += os.path.getsize(fp)
except: env = 200000
env += 145000  # command outputs, wrappers, diff telemetry
pm = os.path.join(root, 'prompt.md')
if os.path.isfile(pm): env += os.path.getsize(pm)
try:
    cfg = os.path.expanduser('~/.config/pipulate/blogs.json')
    default_p = os.path.expanduser(os.environ.get('PIPULATE_DEFAULT_POSTS_DIR', '~/repos/trimnoir/_posts'))
    brain_p = os.path.expanduser(os.environ.get('PIPULATE_BRAIN_DIR', '~/.local/share/pipulate/brain/_posts'))
    fallback_p = default_p if os.path.isdir(default_p) else (brain_p if os.path.isdir(brain_p) else default_p)
    posts = os.path.expanduser(json.load(open(cfg))['1']['path']) if os.path.exists(cfg) else fallback_p
    if not os.path.isdir(posts) and os.path.isdir(brain_p): posts = brain_p
except: posts = os.path.expanduser(os.environ.get('PIPULATE_DEFAULT_POSTS_DIR', '~/repos/trimnoir/_posts'))
budget = $max_bytes - env
files = sorted([f for f in os.listdir(posts) if f.endswith('.md') and f[:4].isdigit()], reverse=True)
total = 0; n = 0
for f in files:
    sz = os.path.getsize(os.path.join(posts, f))
    if total + sz > budget: break
    total += sz; n += 1
print(max(1, n))
" 2>/dev/null || echo 5)
            n=$((n + adjust))
            [[ $n -lt 1 ]] && n=1
            echo "📐 Auto-sized to $n most recent articles (budget:$max_bytes bytes)"
            (cd "$PIPULATE_ROOT" && python prompt_foo.py -a "[-$n:]" --no-tree)
          }
          slugs() { (cd "$PIPULATE_ROOT" && python scripts/articles/lsa.py -t 1 --slugs "$@" --fmt paths); }
          # slugs-ordered preserves input order for narrative control
          sluggo() { for slug in "$@"; do (cd "$PIPULATE_ROOT" && python scripts/articles/lsa.py -t 1 --match "$slug" --fmt paths); done; }
          # `rgx` and `rgxc` are Nix-packaged commands above, not shell
          # functions, so interactive use and context.txt child shells share one implementation.
          # UNNAMED-ROOT RULE conviction: this invoked release.py through the
          # CWD while `smart` invokes the SAME SCRIPT wrapped in
          # cd "$PIPULATE_ROOT" -- one script, two spellings, one anchored.
          # A FUNCTION, not an alias (ALIAS-DISPATCH sibling, convicted
          # 2026-08-01): the alias body ended in ')', so `release "msg"`
          # expanded to a subshell followed by a bare word and bash reported a
          # syntax error AT THE MESSAGE -- a failure that reads as a quoting
          # mistake in the operator's own typing and is not one. release.py has
          # had -m/--message the whole time and no spelling could reach it.
          release() { (cd "$PIPULATE_ROOT" && python release.py --release --force "$@"); }
          # clear -x: repaint the screen but PRESERVE scrollback, exactly as
          # blast() already does. Plain `clear` (ncurses >= 6.0) emits the E3
          # escape and erases the buffer -- convicted 2026-07-23 when a `g`
          # typed between an ignition and its AFTER tap destroyed the receipts
          # the tap existed to produce. A read-only status check must never be
          # able to delete evidence.
          # A FUNCTION SINCE 2026-09-25, because blast() now calls it: THE
          # ALIAS-DISPATCH RULE says nothing can invoke an alias on a human's
          # behalf. The transcript that convicted the two words printed a
          # different first line from each after the repaint, so a copy taken
          # from the top of the screen named which one had run. One body,
          # one first line, typed the same as before.
          # THE VERDICT MOVED TO THE BOTTOM (2026-10-01, the operator's words:
          # GIT repo clean. Take BEFORE reading, make CHANGE, record AFTER
          # diff.): git status prints first and the verdict under it, beside
          # the prompt where the eye lands, in words a newcomer can say back:
          # your repo is clean, so take a reading, make a change, record the
          # difference. A tree with changes has no clean starting point yet,
          # and its line names the word that makes one.
          g() {
            # THE DIVIDER (2026-10-01): one full-width rule, printed BEFORE the
            # repaint so clear -x carries it into scrollback under the prompt
            # line; blast gets it too, because its tail is g. Width is COLUMNS.
            printf '%*s\n' "''${COLUMNS:-$(tput cols 2>/dev/null || echo 80)}" "" | tr ' ' '_'
            clear -x
            git status
            echo ""
            if [ -n "$(git status --porcelain)" ]; then
              echo "GIT repo has changes. Type blast to commit them, then take the BEFORE reading."
            else
              echo "GIT repo clean. Take BEFORE reading, make CHANGE, record AFTER diff."
            fi
          }
          m() {
            # THE UNTRACKED-FILE DEBT (banked TODO 2026-07-20, discharged
            # 2026-07-31, receipt-gated): a new file is invisible to
            # `git diff HEAD`, to `git commit -am`, AND to ai.py -- whose
            # get_staged_diff() reads `git diff --staged` FIRST and falls
            # back to bare `git diff`, so an untracked-only change produced
            # an empty diff, an empty message, and an aborted commit. That
            # is why every WRITE_FILE car has needed a hand-typed `git add`
            # between `app` and `m`. Staging FIRST fixes all three at once:
            # the hint detector below sees the new path, ai.py's --staged
            # branch sees real content, and commit -am carries what is
            # already in the index.
            # RISK, named rather than hidden: -A sweeps unrelated work in
            # progress into the commit. The .gitignore and the pre-commit
            # denylist hook are the only fences, and they are the same
            # fences `blast` has always relied on.
            # NO git add -A (2026-10-03, the operator's ruling): m commits what is
            # tracked and changed, and names every new file it left out.
            local left_out
            left_out=$(git ls-files --others --exclude-standard)
            if [ -n "$left_out" ]; then
              echo "NOT committed (new, untracked); git add the ones you mean, then run m again:"
              printf '%s\n' "$left_out" | sed 's/^/  + /'
            fi
            if git diff --quiet HEAD 2>/dev/null; then
              echo "Nothing tracked changed in $(git rev-parse --show-toplevel). A tier (Workshop/personal, corporate, shared) is its own repo: change into it, then run d and m there."
              return 0
            fi
            local msg
            # THE INTENT PARAMETER (router-churn edition, 2026-07-17): the
            # alias knows WHY this commit exists, so it says so. A diff that
            # is ONLY foo_files.py is the left-hand blast-radius boundary of
            # a sentinel-bounded AI edit -- comment lines toggled to curate
            # the next compile's context, not features added or removed.
            # Detection is deterministic (git diff --name-only); only the
            # prose is delegated, and the hint outranks the model's guess.
            local hint=""
            local changed
            changed=$(git diff HEAD --name-only | sort -u)
            if [ "$changed" = "foo_files.py" ]; then
              hint="This diff touches ONLY foo_files.py, the Prompt Fu context-compiler router. Router edits are routine, near-continuous background churn: lines are commented in and out to select which files enter the next compiled context, and this commit exists solely to set the left-hand boundary (the clean BEFORE state) of a sentinel-bounded AI edit. Do NOT interpret comment toggling, token annotation refresh, or paintbox/stats churn as adding or removing features. The correct message is essentially: chore(router): set AI-edit blast boundary (foo_files.py context curation). Deviate only if the diff plainly shows something beyond router line curation."
            elif printf '%s\n' "$changed" | grep -qx 'foo_files.py'; then
              hint="This diff includes foo_files.py, the context-compiler router, whose comment-toggling churn is routine AI-edit boundary noise. The OTHER changed files are the substance of this commit: describe those. Treat the foo_files.py portion as incidental router curation, never as a feature addition or removal."
            fi
            if [ -n "$hint" ]; then
              msg=$(python "$PIPULATE_ROOT/scripts/ai.py" --auto --format plain --hint "$hint" 2>/dev/null | head -1)
            else
              msg=$(python "$PIPULATE_ROOT/scripts/ai.py" --auto --format plain 2>/dev/null | head -1)
            fi
            if [ -z "$msg" ]; then
              echo "❌ ai.py returned empty message, aborting."
              return 1
            fi
            # THE ERROR-AS-MESSAGE GUARD (convicted 2026-09-05 by git log:
            # de37b466's subject is an Ollama read-timeout error). init.lua's
            # \g already refuses a message matching ^Error:; this is parity,
            # and blast() inherits it because blast() calls m().
            case "$msg" in
              Error:*)
                echo "❌ ai.py returned an error as the message, aborting: $msg"
                return 1 ;;
            esac
            echo "📝 Committing: $msg"
            git commit -am "$msg"
          }
          # THE BLAST RADIUS: commit + push + status in one detonation.
          # Three regimes: dirty tree -> m then push (empty message still
          # aborts everything). Clean tree but AHEAD of remote -> push the
          # accumulated commits, because the blast radius includes local
          # work that never left the machine. Clean and level -> nothing
          # to detonate; report calmly. Safe (and now pleasant) to spam.
          blast() {
            if [ -n "$(git status --porcelain)" ]; then
              m || return 1
            fi
            local ahead
            ahead=$(git rev-list --count @{u}..HEAD 2>/dev/null || echo 0)
            if [ "$ahead" -gt 0 ]; then
              echo "🚀 Pushing $ahead commit(s) to remote..."
              git push || return 1
            else
              echo "🧘 Nothing to blast: tree clean, remote current."
            fi
            # clear -x: repaint the screen but PRESERVE scrollback, so the
            # before/after probe evidence survives the detonation and can be
            # copied out afterward. Plain `clear` (ncurses >= 6.0) emits the
            # E3 escape and erases scrollback -- shredding the receipts.
            # THE TAIL IS g ITSELF (2026-09-25): the operator copies a
            # transcript from the top of the repainted screen, and blast
            # used to print a different first line from g there, so the
            # copy said which word had run. Same body, same first line.
            g
          }
          # SPLIT VERDICT, and the two halves need OPPOSITE treatment. `cat
          # patch` is CWD-dependent BY DESIGN -- it reads the patch where you
          # stand, matched with `patch` which writes it where you stand, so the
          # pair agrees wherever you are. The script name is not: its location
          # is a HIDDEN ARGUMENT. Hence a root-anchored path and NOT a cd
          # wrapper -- a wrapper would relocate `cat patch` too and silently
          # break the matched pair. General test: cd-wrapper when the whole
          # command belongs to the repo, anchored path when one named file does.
          alias app='cat patch | python "$PIPULATE_ROOT/apply.py"'
          figurate() {
            local name="''${1:-white_rabbit}"
            # UNNAMED-ROOT RULE conviction 2026-07-24: this resolved the venv
            # interpreter through the CWD and therefore worked only from the
            # repo root. Interpreter anchored, body deliberately untouched --
            # if the -c script also reads relative paths that is a second
            # conviction, and it needs the body in a payload first.
            "$PIPULATE_ROOT/.venv/bin/python" -c "
from pipulate import wand
r = wand.figurate('$name')
print('Name:', r.name)
print('AI:\n', r.ai)
"
          }
          patronus() {
            local target="''${1:-white_rabbit}"
            "$PIPULATE_ROOT/.venv/bin/python" -c "import os, sys; sys.path.insert(0, os.environ.get('PIPULATE_ROOT', os.getcwd())); from imports.ascii_displays import patronus; target = sys.argv[1] if len(sys.argv) > 1 else 'white_rabbit'; patronus(target)" "$target"
          }
          window() {
            local duration="30"
            if [ "$#" -gt 0 ] && [[ "$1" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
              duration="$1"
              shift
            fi
            if [ "$#" -eq 0 ]; then
              echo "Usage: window [duration] command [args...]"
              return 1
            fi
            "$PIPULATE_ROOT/.venv/bin/python" -c "import os, sys; sys.path.insert(0, os.environ.get('PIPULATE_ROOT', os.getcwd())); from imports.ascii_displays import conjure_window; conjure_window(sys.argv[2:], duration=float(sys.argv[1]))" "$duration" "$@"
          }
          conjure_window() {
            window "$@"
          }
          
          # ---------------------------------------------------------
          # THE SUBSHELL ALIASES (Execute safely from anywhere)
          # ---------------------------------------------------------
          # `posts` and `postsc` are Nix-packaged commands in commonPackages so
          # interactive prompts and `!` child shells resolve the exact same words.
          alias postc='postsc'
          preview() { (cd "$PIPULATE_ROOT/scripts/articles" && python publishizer.py "$@"); }

          # GO-GO-GADGET BROADCAST WORDS (2026-10-15): one-word clipboard
          # helpers for the X.com promo tweet and Mode B ("Cut-and-Roll")
          # YouTube Live Title & Description derived from the newest post,
          # plus remote Honeybot OBS WebSocket + .reading_trigger control.
          unset -f linkedin fb discord bluesky 2>/dev/null || true
          yt()         { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast help     "$@"; }
          ythero()     { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast hero     "$@"; }
          ytyaml()     { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast yaml     "$@"; }
          ytcard()     { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast card     "$@"; }
          tweet()      { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast tweet    "$@"; }
          yttweet()    { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast tweet    "$@"; }
          ytx()        { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast tweet    "$@"; }
          ytbluesky()  { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast bluesky  "$@"; }
          ytlinkedin() { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast linkedin "$@"; }
          ytfb()       { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast fb       "$@"; }
          ytdiscord()  { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast discord  "$@"; }
          ytpebble()   { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast pebble   "$@"; }
          yttitle()  { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast title  "$@"; }
          ytdesc()   { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast desc   "$@"; }
          ytstatus() { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast status "$@"; }
          ytbell()   { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast bell   "$@"; }
          ytchime()  { chime "$@"; }
          ytroll()   { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast "''${1:-roll}" "''${@:2}"; }
          ytsay()    { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast say    "$@"; }
          ytping()   { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast ping   "$@"; }
          ytwatch()  { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast watch  "$@"; }
          ytlog()    { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast watch attach "$@"; }
          yttop()    { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast top   "$@"; }
          ytmedia()  { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast say -m "$@"; }
          ytoutro()  { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast outro  "$@"; }
          ytbgm()    { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast bgm    "$@"; }
          ytmax()    { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast max    "$@"; }
          ytreboot() {
            "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast reboot "$@" || return $?
            case " $* " in
              *" --dry-run "*|*" --sync "*) ;;
              *) "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/ytstage.py" app ensure-daemon ;;
            esac
          }
          ytticker() { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast ticker "$@"; }
          ytapp()     { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/ytstage.py" app "$@"; }
          ytbreaks()  { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/ytstage.py" app watch-status "$@"; }
          ytvim()     { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/ytstage.py" vim "$@"; }
          ytfeature() { "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast feature "$@"; }

          # The true 'publish' command (Atomic Cross-Domain Deployment)
          # It requires a commit message as an argument.
          publish() {
            # THE MAC COPY IS NOT THE BOOK (2026-09-30): mirror keeps a read-only
            # copy at ~/repos/trimnoir on the Mac, the path TARGET_REPO names
            # below, so publish would commit into it; refuse before git add.
            if [ "$EFFECTIVE_OS" = "darwin" ]; then
              echo "❌ publish runs on Prime. ~/repos/trimnoir on this Mac is a copy mirror refreshes; nothing was committed."
              return 1
            fi
            # 80/20 reboot gate: the first non-flag arg is the commit message; the
            # optional --reboot flag opts into the [5/5] stream.py restart (the
            # ~4-hour memory-leak hygiene purge). Without it a routine publish stops
            # after [4/5], leaving the live stream running untouched.
            #
            # THE SWEEP GATE, AND WHY IDEMPOTENT IS NOT THE SAME AS CHEAP
            # (measured 2026-08-31: ~5 minutes). googledocizer.py's freshness
            # check IS free -- it compares an already-fetched Drive timestamp
            # against a local mtime. What is NOT free is the Local Target Title
            # Contract pass that runs BEFORE it, which markdown-renders every
            # one of ~1,400 articles to HTML and then discards 1,312 of them
            # unread. The API was never the cost; the render was, and it is
            # paid whether or not anything uploads.
            # So the default hands the script ONE file. --latest reads the
            # marker articleizer.py wrote for this target and syncs exactly the
            # post this publish is about. --sweep opts back into the whole
            # corpus for the rare deliberate case (a rendering-pipeline change,
            # a hand-edited OLD post), the same shape gobot's --all already
            # uses. A missing marker is non-fatal: googledocizer exits 1, the
            # guard below warns, and the site still ships.
            local REBOOT=0
            local IAC=0
            local GDOCS_SCOPE="--latest"
            local MSG=""
            for arg in "$@"; do
              if [ "$arg" = "--reboot" ]; then
                REBOOT=1
              elif [ "$arg" = "--iac" ]; then
                IAC=1
              elif [ "$arg" = "--sweep" ]; then
                GDOCS_SCOPE=""
              elif [ -z "$MSG" ]; then
                MSG="$arg"
              fi
            done

            if [ -z "$MSG" ]; then
              echo "❌ Error: Please provide a commit message."
              echo "Usage: publish \"Your commit message here\" [--reboot] [--iac] [--sweep]"
              return 1
            fi
            
            # The Bounded Context of the Payload
            TARGET_REPO="$HOME/repos/trimnoir"

            # STAMP BEFORE THE PUSH (2026-11-07): googledocizer.py depends only on
            # the local _posts/*.md file(s) on disk and stamps `gdoc_url:` into
            # each post's YAML frontmatter. Running it as [1/5] BEFORE `git add .`
            # and `git push` ensures the new article's Google Doc link is committed,
            # pushed, and rendered on the live site on the very first publish
            # rather than trailing by one article. Non-fatal by design so a Drive
            # hiccup never blocks deployment.
            echo "🚀 [1/5] Google Docs: Syncing to Drive & Stamping gdoc_url (scope: ''${GDOCS_SCOPE:-full sweep})..."
            if ! "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/googledocizer.py" -t 1 --yes $GDOCS_SCOPE; then
                echo "⚠️  Google Docs sync failed; continuing deployment anyway."
            fi
            echo "🎭 [1.5/5] Editions & Audio Nav: Finalizing Norma MP3, 3-Version Chooser & post_nav.json..."
            "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/publishizer.py" -t 1 --finalize-editions

            echo "🚀 [2/5] Payload Delivery: Committing and Pushing $TARGET_REPO..."
            "$PIPULATE_ROOT/.venv/bin/python" -c "import sys; sys.path.insert(0, '$PIPULATE_ROOT/scripts/articles'); import common; common.ensure_indexnow_key_file('1')" || true
            "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast summary || true
            # Pre-sync Honeybot post-receive hook & stream scripts BEFORE git push
            # so aside-silent hook gating and wrap-up lines are live on this push.
            scp -q "$PIPULATE_ROOT/remotes/honeybot/hooks/post-receive" mike@192.168.10.100:~/git/mikelev.in.git/hooks/post-receive 2>/dev/null || true
            rsync -aq "$PIPULATE_ROOT/remotes/honeybot/scripts/" mike@192.168.10.100:~/www/mikelev.in/scripts/ 2>/dev/null || true
            # Execute in a subshell to avoid stranding the user's terminal
            (
                cd "$TARGET_REPO" || exit 1
                git add .
                # THE ALWAYS-FIRES GUARANTEE: a clean tree (e.g. an infra/hook-only
                # change made in the pipulate repo, not trimnoir) means `git commit -am`
                # has nothing to commit and silently no-ops, which means no push, which
                # means the post-receive hook on Honeybot never fires. Fall back to an
                # empty commit so `publish` alone is always sufficient to trigger a deploy.
                if git commit -q -am "$MSG"; then
                    git --no-pager show --stat="" --shortstat --oneline HEAD
                else
                    echo "ℹ️  Nothing to commit in $TARGET_REPO; creating empty commit to ring the deploy bell."
                    git commit -q --allow-empty -m "$MSG"
                    git --no-pager show --stat="" --shortstat --oneline HEAD
                fi
                git push
            )

            # Check if the subshell push succeeded (which triggers the post-receive hook)
            if [ $? -eq 0 ]; then
                echo "🚀 [3/5] Infrastructure: Synchronizing Server Configurations..."
                # Run nixops.sh from PIPULATE_ROOT regardless of caller's current directory
                if [ -f "$PIPULATE_ROOT/nixops.sh" ]; then
                    (cd "$PIPULATE_ROOT" && ./nixops.sh)
                    if [ "$IAC" -eq 1 ] || ! ssh -o BatchMode=yes -o ConnectTimeout=5 mike@192.168.10.100 'cmp -s ~/nixos-config-staged/configuration.nix /etc/nixos/configuration.nix'; then
                        echo "🚀 [4/5] The Capstone: NixOS config changed (or --iac passed) — Rebuilding Honeybot IaC..."
                        ssh -t mike@192.168.10.100 'sudo cp ~/nixos-config-staged/* /etc/nixos/ && sudo nixos-rebuild switch'
                    else
                        echo "⏭️  [4/5] Skipped -- /etc/nixos/configuration.nix unchanged on Honeybot (pass --iac to force nixos-rebuild)."
                    fi
                    if [ "$REBOOT" -ne 1 ]; then
                        echo "⏭️  [5/5] Skipped -- stream.py left running. Pass --reboot to force the restart now."
                        echo "✅ Atomic Deployment Complete (stream untouched)."
                        "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast pebble || true
                        "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast summary || true
                        return 0
                    fi
                    echo "🚀 [5/5] Stream Refresh: Restarting Honeybot slideshow child..."
                    "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast reboot || true
                    echo "✅ Atomic Deployment Complete."
                    "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast pebble || true
                    "$PIPULATE_ROOT/.venv/bin/python" "$PIPULATE_ROOT/scripts/articles/common.py" --broadcast summary || true
                else
                    echo "⚠️ Warning: nixops.sh not found. Server config sync skipped."
                fi
            else
                echo "❌ Error: Target Git push failed. Deployment halted."
            fi
          }
          if [ "$EFFECTIVE_OS" = "darwin" ]; then
            alias xc='pbcopy <'
            alias xcp='pbcopy'
            alias xv='pbpaste >'
            prompt() { (cd "$PIPULATE_ROOT" && pbpaste >prompt.md); }
            alias patch='pbpaste >patch'
            # MAC SHADOW PUBLISHING: same sanitizer/articleizer mechanism,
            # deliberately no publish actuator: the Mac writes posts only into
            # independent local corpora that are disposable by design. The
            # copies mirror keeps under ~/repos are read, never written (below).
            export PIPULATE_BLOGS_CONFIG="$HOME/.config/pipulate/blogs.shadow.json"
            SHADOW_BLOG_ROOT="$HOME/.local/share/pipulate/shadow-publishing"
            mkdir -p "$SHADOW_BLOG_ROOT/article/_posts" "$SHADOW_BLOG_ROOT/grim/_posts" "$SHADOW_BLOG_ROOT/bot/_posts" "$(dirname "$PIPULATE_BLOGS_CONFIG")"
            if [ ! -f "$PIPULATE_BLOGS_CONFIG" ]; then
              printf '%s\n' '{"1":{"name":"Mac Shadow - MikeLev.in","path":"~/.local/share/pipulate/shadow-publishing/article/_posts","lane":"public","alias":"article","base_url":"https://mikelev.in","permalink_prefix":"futureproof","preview_port":4001},"3":{"name":"Mac Shadow - Grimoire","path":"~/.local/share/pipulate/shadow-publishing/grim/_posts","lane":"private","alias":"grim","base_url":"http://nixos.local:4003","permalink_prefix":"futureproof","preview_port":4003},"4":{"name":"Mac Shadow - BotifyML","path":"~/.local/share/pipulate/shadow-publishing/bot/_posts","lane":"public","alias":"bot","base_url":"","permalink_prefix":"futureproof","preview_port":4004}}' > "$PIPULATE_BLOGS_CONFIG"
            fi
            # THE MIRROR IS READ, THE SHADOW IS WRITTEN (2026-09-30). Once
            # mirror has written blogs.mirror.json, posts, postsc, rgx, rgxc
            # and the compiler read the ~/repos copies under the keys and
            # aliases Prime uses, and write_post pins the shadow inside its own
            # subshell, so article, grim and bot never write into a copy. Read
            # at shell entry, which is why the first mirror says to re-enter.
            if [ -f "$HOME/.config/pipulate/blogs.mirror.json" ]; then
              export PIPULATE_BLOGS_CONFIG="$HOME/.config/pipulate/blogs.mirror.json"
            fi
            write_post() {
              (cd "$PIPULATE_ROOT/scripts/articles" \
                && export PIPULATE_BLOGS_CONFIG="$HOME/.config/pipulate/blogs.shadow.json" \
                && pbpaste >article.txt \
                && python sanitizer.py -t "$1" \
                && python articleizer.py -t "$1" "''${@:2}")
            }
            # Names, never numbers: each word hands its own name to -t and
            # common.canonical_target reads the number off blogs.json at
            # call time. The conviction is on the Linux twin below. The Mac
            # shadow json carries no vault lane yet, so that word refuses
            # here with the roster until the template above grows one.
            alias article='write_post article'
            alias aside='write_post article --aside'
            alias grim='write_post grim'
            alias pip='write_post pip'
            alias levinix='write_post levinix'
            alias gt='write_post gt'
            alias rfc9110='write_post rfc9110'
            alias rfc9111='write_post rfc9111'
            alias qamy='write_post qamy'
            alias vault='write_post vault'
            alias bot='write_post bot'
            # THE BRIDGE PULL: Reach into the Z640 and suck the bridge file into the Mac clipboard
            alias pull='ssh mike@nixos.local "cat /tmp/clipboard_bridge.txt" | pbcopy && echo "✅ Z640 -> Mac Clipboard"'
            # THE BOOKMARK LOOP ON THE MAC (2026-09-10). NixOS gets `bm` and
            # `bms` from configuration.nix's environment.shellAliases; the Mac
            # has no such thing, so its copies live here, the way `pull` does.
            # Same chain, same script: chrome_windows.py is the DIY lane on
            # darwin (quit refuses while Chrome runs, reopen is a reminder), so
            # `bms` on the Mac is Cmd-Q Chrome, bms, reopen by hand. The nixos
            # checkout is expected at ~/repos/nixos; PIPULATE_NIXOS_REPO moves
            # it. FUNCTIONS, NOT ALIASES: both branch on a missing checkout.
            # TWO CHECKOUTS, TWO CLOCKS (Mac first contact, 2026-09-10): these
            # words live in THIS flake's shell -- enter it from the pipulate
            # checkout, never `nix develop` inside the nixos one, which has no
            # flake and says so -- and they reach across into a sibling repo
            # that nothing pulls for you. The first Mac `bms` found a day-stale
            # nixos checkout: bookmarks_sync.py present, the newer
            # chrome_windows.py not, and python3 said "can't open file". The
            # gate below now names both scripts and the pull that fixes it.
            bm() {
              local repo="''${PIPULATE_NIXOS_REPO:-$HOME/repos/nixos}"
              if [ ! -f "$repo/bookmarks.nix" ]; then
                echo "bm: no bookmarks.nix at $repo (set PIPULATE_NIXOS_REPO)" >&2
                return 1
              fi
              (cd "$repo" && "$(command -v nvim || command -v vim)" bookmarks.nix bookmarks_harvest.md)
            }
            bms() {
              local repo="''${PIPULATE_NIXOS_REPO:-$HOME/repos/nixos}"
              if [ ! -f "$repo/scripts/bookmarks_sync.py" ] || [ ! -f "$repo/scripts/chrome_windows.py" ]; then
                echo "bms: scripts/bookmarks_sync.py or scripts/chrome_windows.py is missing at $repo -- git pull in that checkout, or set PIPULATE_NIXOS_REPO" >&2
                return 1
              fi
              (cd "$repo" && python3 scripts/chrome_windows.py quit && { python3 scripts/bookmarks_sync.py; python3 scripts/chrome_windows.py reopen; })
            }
          else
            alias xc='xclip -selection clipboard <'
            alias xcp='xclip -selection clipboard'
            alias xv='xclip -selection clipboard -o >'
            alias xp='(cd "$PIPULATE_ROOT" && python scripts/xp.py)'
            prompt() { (cd "$PIPULATE_ROOT" && xclip -selection clipboard -o >prompt.md); }
            alias patch='xclip -selection clipboard -o >patch'
            # Linux subshell aliases
            # write_post: unified, data-driven article intake. The privacy lane
            # now lives in blogs.json ('lane' per target); sanitizer.py resolves
            # it from -t, so the flake no longer hardcodes --public/--private.
            # THE WORDS FORWARD THEIR ARGUMENTS (2026-09-28, both platform
            # branches): everything after the blog's name rides to the editing
            # script alone, so grim -k paid and bot -m all reach it, while
            # sanitizer.py keeps its bare -t, because it refuses -m.
            write_post() {
              (cd "$PIPULATE_ROOT/scripts/articles" \
                && xclip -selection clipboard -o >article.txt \
                && python sanitizer.py -t "$1" \
                && python articleizer.py -t "$1" "''${@:2}")
            }
            # THE WORD IS THE KEY (2026-09-27). These read write_post 1, 3
            # and 4 until this morning, and the morning the Grimoire became
            # target 2, `grim` was still spelled 3, which had become the
            # Vault: one word, sending an article to the wrong repo, with no
            # error anywhere. A number here is a position that moves under
            # the word; a name follows the blog. Each alias now hands its own
            # name to -t and common.canonical_target turns it into whatever
            # number blogs.json gives it today, so a renumber in blogs.nix
            # touches nothing in this file.
            alias article='write_post article'
            alias aside='write_post article --aside'
            alias grim='write_post grim'
            alias pip='write_post pip'
            alias levinix='write_post levinix'
            alias gt='write_post gt'
            alias rfc9110='write_post rfc9110'
            alias rfc9111='write_post rfc9111'
            alias qamy='write_post qamy'
            alias vault='write_post vault'
            alias bot='write_post bot'
            gobot() {
              # Routine runs sync ONLY the article 'bot' just wrote, via the
              # marker articleizer.py records. Pass --all to force a full
              # directory re-sweep (for global template/pipeline changes).
              local SCOPE="--latest"
              local msg=""
              for arg in "$@"; do
                if [ "$arg" = "--all" ]; then
                  SCOPE=""
                elif [ -z "$msg" ]; then
                  msg="$arg"
                fi
              done
              msg="''${msg:-Update work journal}"
              local BOTIFY_REPO="$HOME/repos/botifyml"
              echo "📚 [1/3] Committing source-of-truth (botifyml)..."
              # THE ALWAYS-FIRES GUARANTEE (gobot edition, retry-convicted
              # 2026-07-17): the commit can already be on disk from a prior
              # run whose Confluence step then failed -- the MOST common
              # reason to re-run gobot. A clean tree made `git commit -am`
              # exit nonzero and `|| return 1` aborted BEFORE shards and
              # Confluence. Fall through instead: skip the commit, still
              # push (no-op when level), and continue the pipeline.
              (
                cd "$BOTIFY_REPO" || exit 1
                git add .
                if git commit -q -am "$msg"; then
                  git --no-pager show --stat="" --shortstat --oneline HEAD
                else
                  echo "ℹ️  Nothing to commit in botifyml; continuing to shards + Confluence."
                fi
                git push
              ) || return 1
              echo "🧠 [2/3] Generating holographic shards..."
              python "$PIPULATE_ROOT/scripts/articles/contextualizer.py" -t 4 || return 1
              echo "📡 [3/3] Upserting to Confluence (scope: ''${SCOPE:-full sweep})..."
              python "$PIPULATE_ROOT/scripts/articles/confluenceizer.py" -t 4 --yes $SCOPE
            }
          fi
          # Update remote URL to use SSH if we have a key
          if [ -d .git ] && [ -f ~/.ssh/id_rsa ]; then
            REMOTE_URL=$(git remote get-url origin 2>/dev/null || echo "")
            if [[ "$REMOTE_URL" == https://* ]]; then
              echo "Found ~/.ssh/id_rsa -- switching the git remote to SSH so auto-updates use it."
              git remote set-url origin git@github.com:pipulate/pipulate.git
            fi
          fi
          # Set up CUDA env vars if available (Linux only)
          ${pkgs.lib.optionalString isLinux ''
          if command -v nvidia-smi &> /dev/null; then
            export CUDA_HOME=${pkgs.cudatoolkit}
            export PATH=$CUDA_HOME/bin:$PATH
            export LD_LIBRARY_PATH=$CUDA_HOME/lib64:$LD_LIBRARY_PATH
          fi
          ''}
          # Set up the SSH key if it exists
          if [ -f .ssh/rot ]; then
            if [ ! -f ~/.ssh/id_rsa ]; then
              echo "Setting up SSH key for git operations..."
              mkdir -p ~/.ssh
              tr 'A-Za-z' 'N-ZA-Mn-za-m' < .ssh/rot > ~/.ssh/id_rsa
              chmod 600 ~/.ssh/id_rsa
              if ! grep -q "Host github.com" ~/.ssh/config 2>/dev/null; then
                printf 'Host github.com\n  IdentityFile ~/.ssh/id_rsa\n  User git\n' >> ~/.ssh/config
              fi
              if ! grep -q "github.com" ~/.ssh/known_hosts 2>/dev/null; then
                ssh-keyscan github.com >> ~/.ssh/known_hosts 2>/dev/null
              fi
            fi
          fi
        '';
        # Function to create shells for each OS using the refactored logic
        mkShells = pkgs: {
          # Default shell: For end-users, includes auto-updates
          default = pkgs.mkShell {
            buildInputs = commonPackages; # Add back cudaPackages logic if needed
            shellHook = ''
              ${gitUpdateLogic}
              ${pythonSetupLogic}
              ${miscSetupLogic}
              # Run the full interactive startup script
              ${runScript}/bin/run-script
            '';
          };
          # Dev shell: For development, skips the auto-update
          dev = pkgs.mkShell {
            buildInputs = commonPackages; # Add back cudaPackages logic if needed
            shellHook = ''
              echo "⏩ Entering developer mode, skipping automatic git update."
              # We explicitly OMIT the gitUpdateLogic block
              ${pythonSetupLogic}
              ${miscSetupLogic}
              # Still run the interactive script to get the pip install and welcome message
              ${runScript}/bin/run-script
            '';
          };
          # Quiet shell: For AI assistants and scripting, minimal setup
          quiet = pkgs.mkShell {
            buildInputs = commonPackages; # Add back cudaPackages logic if needed
            shellHook = ''
              # Sets up venv, installs packages, and configures the shell prompt
              ${pythonSetupLogic}
              ${miscSetupLogic}
            '';
          };
        };
        # Get the shells for the current OS
        shells = mkShells pkgs;

        # 🐋 THE CONTAINER STATE-CONTRACT ACTUATOR
        # Materializes the dockerTools build target promised by AUDIT.md.
        # It packages the entire declarative closure of commonPackages into an OCI-compliant 
        # layered image. The resulting tarball can be loaded straight into any Docker engine via:
        # 'nix build .#dockerImage && docker load < result'
        dockerImage = pkgs.dockerTools.buildLayeredImage {
          name = "pipulate";
          tag = "latest";
          contents = commonPackages ++ [ pkgs.bash pkgs.coreutils pkgs.tmux ];
          config = {
            Cmd = [ "${pkgs.bash}/bin/bash" "-c" "cd /workspace && .venv/bin/python server.py" ];
            ExposedPorts = {
              "5001/tcp" = {};
              "8888/tcp" = {};
            };
            Env = [
              "PATH=/bin:/usr/bin:.venv/bin"
              "HOME=/workspace"
            ];
          };
        };
      in {
        # Multiple devShells for different use cases
        devShells = shells;
        packages = {
          default = dockerImage;
          dockerImage = dockerImage;
        };
      });
}
