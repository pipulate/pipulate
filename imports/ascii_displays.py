# ============================================================================
# HONEYBOT-STANDALONE VISUAL ACTUATORS
# Do not import from pipulate here. This file is rsynced alone to Honeybot.
# ============================================================================

# ASCII Art and Visual Display Functions
# Externalized from server.py to reduce token count while preserving functionality
# IMPORTANT: These are EXACT transcriptions of the original ASCII art - not generated substitutes!

import logging

from rich.align import Align
from rich.box import DOUBLE, HEAVY, ROUNDED
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from collections import namedtuple
from typing import Callable, Optional

logger = logging.getLogger(__name__)
figurate_logger = logger

# Initialize console for display functions
console = Console()

# ============================================================================
# FIGURATE: The Dual-Output ASCII Art System
# ============================================================================
# The wand grows a new verb. figurate() always produces two versions:
#   .human  → Rich-formatted, colorized, ready for the terminal
#   .ai     → Plain text, no markup, no ANSI, safe for logs and LLM context
#
# Usage:
#   art = figurate("white_rabbit")
#   safe_console_print(art.human)   # for humans
#   logger.info(art.ai)             # for AI assistants
# ============================================================================

# FigurateResult: The immutable bag of attributes returned by wand.figurate().
# patronus = wand.figurate("white_rabbit")
# patronus.human → Rich Panel for the terminal
# patronus.ai    → plain text for logs and LLM context

FigurateResult = namedtuple('FigurateResult', ['name', 'human', 'ai'])


def figurate(name: str, context: Optional[str] = None) -> FigurateResult:
    """🎨 FIGURATE: Centralized dual-output ASCII art renderer.
    
    Looks up `name` in the FIGURATE_REGISTRY and returns a FigurateResult
    with both a Rich-formatted human version and a plain-text AI version.
    
    Falls back gracefully if the name is not yet registered.
    
    Args:
        name: Registry key for the art piece (e.g., "white_rabbit")
        context: Optional contextual note logged alongside the AI version
        
    Returns:
        FigurateResult with .human (Rich) and .ai (plain) attributes
    """
    entry = FIGURATE_REGISTRY.get(name)
    if entry is None:
        fallback = f"[figurate: '{name}' not yet registered]"
        return FigurateResult(name=name, human=fallback, ai=fallback)
    
    render_fn: Callable = entry.get("render")
    if render_fn is None:
        fallback = f"[figurate: '{name}' has no render function]"
        return FigurateResult(name=name, human=fallback, ai=fallback)
    
    # render_fn must return (human_renderable, ai_plain_str)
    human_out, ai_out = render_fn()
    
    if context:
        logger.info(f"🎨 FIGURATE: {name} | {context}")
    
    # Guaranteed AI visibility through the unified logging pipeline when active
    figurate_logger.info(f"🎨 FINDER_TOKEN: ASCII_ART_FIGURATE - {name}\n{ai_out}")
    
    # Also use the existing share function for full AI transparency
    share_ascii_with_ai(ai_out, f"figurate('{name}') called", "🎨")
    
    return FigurateResult(name=name, human=human_out, ai=ai_out)


def _x11_screen_geometry(env):
    """Return (width, height) in pixels for the active X display, or None.

    Tries xrandr (the mode flagged active with '*'), then xdotool. Returns None
    when no X tooling is available so callers keep their existing fallback
    behavior instead of guessing wrong. (Known simplification: on a multi-head
    display the first '*' mode wins; the stream is single-head :10.0.)
    """
    import re
    import shutil
    import subprocess

    if shutil.which("xrandr"):
        try:
            res = subprocess.run(["xrandr"], capture_output=True, text=True, env=env)
            for line in res.stdout.splitlines():
                if "*" in line:
                    m = re.search(r"(\d+)x(\d+)", line)
                    if m:
                        return int(m.group(1)), int(m.group(2))
        except Exception:
            pass

    if shutil.which("xdotool"):
        try:
            res = subprocess.run(["xdotool", "getdisplaygeometry"], capture_output=True, text=True, env=env)
            parts = res.stdout.split()
            if len(parts) == 2:
                return int(parts[0]), int(parts[1])
        except Exception:
            pass

    return None


def _wmctrl_window_size(window_class, env):
    """Return (w, h) in pixels of the named window via `wmctrl -l -x -G`, or None."""
    import shutil
    import subprocess

    if not shutil.which("wmctrl"):
        return None
    try:
        res = subprocess.run(["wmctrl", "-l", "-x", "-G"], capture_output=True, text=True, env=env)
        for line in res.stdout.splitlines():
            # Columns: ID DESKTOP X Y W H WM_CLASS HOST TITLE
            parts = line.split(None, 8)
            if len(parts) >= 7 and window_class in parts[6]:
                return int(parts[4]), int(parts[5])
    except Exception:
        pass
    return None


def compute_overlay_xy(sw: int, sh: int, w: int, h: int, stage_band: bool = False) -> tuple:
    """Compute (x, y) for an overlay window; when stage_band=True (:10.0), keep compact cards above #middle_stage."""
    x = max(0, (int(sw) - int(w)) // 2)
    if stage_band:
        top_pad = 36
        upper_h = int(int(sh) * 0.54)
        if int(h) + top_pad + 8 <= upper_h:
            y = top_pad + max(0, (upper_h - top_pad - int(h)) // 2)
            return x, y
        return x, max(32, (int(sh) - int(h)) // 2)
    return x, max(0, (int(sh) - int(h)) // 2)


def _estimate_initial_xy(columns: int, lines: int, env=None, fill: bool = False, margin: int = 40, cell_px: tuple = (9, 20)) -> tuple:
    """Pre-compute spawn (x, y) before Alacritty maps so overlays never flash at top-left first."""
    import os
    eff_env = env.copy() if env is not None else os.environ.copy()
    eff_env.setdefault("DISPLAY", ":10.0")
    if fill:
        return max(0, int(margin)), max(0, int(margin))
    sw, sh = _x11_screen_geometry(eff_env) or (1920, 1080)
    est_w, est_h = max(120, int(columns) * int(cell_px[0])), max(80, int(lines) * int(cell_px[1]))
    is_stage = str(eff_env.get("DISPLAY", "")).startswith(":10") or os.path.exists("/tmp/honeybot_stage.json")
    return compute_overlay_xy(sw, sh, est_w, est_h, stage_band=is_stage)


def _center_and_raise(window_class, env=None, fill=False, margin=40, retries=20):
    """Raise the overlay above the F11/maximized terminal, then center it using
    the ACTUAL display resolution (xrandr) instead of a hardcoded offset.

    fill=False -> keep the window's own size, move it to screen-center (the
                  small art-sized patronus popup).
    fill=True  -> resize to nearly full screen (leaving `margin` px on every
                  side) so the live stream behind it barely peeks through (the
                  report overlay).

    Degrades gracefully: with no wmctrl/xrandr the window just stays where the
    WM placed it, identical to the pre-xrandr behavior.
    """
    import os
    import shutil
    import subprocess
    import time

    if env is None:
        env = os.environ.copy()
        if not env.get("DISPLAY"):
            env["DISPLAY"] = ":10.0"

    if not shutil.which("wmctrl"):
        return

    # Raise above the maximized log stream and omit transient popups from XFCE's panel taskbar.
    for _ in range(retries):
        res = subprocess.run(
            ["wmctrl", "-x", "-r", window_class, "-b", "add,above,skip_taskbar,skip_pager"],
            capture_output=True,
            env=env,
        )
        if res.returncode == 0:
            break
        time.sleep(0.025)

    screen = _x11_screen_geometry(env)
    if screen is None:
        return
    sw, sh = screen

    is_honeybot_stage = str(env.get("DISPLAY", "")).startswith(":10") or os.path.exists("/tmp/honeybot_stage.json")
    if is_honeybot_stage and shutil.which("xdotool"):
        subprocess.run(
            ["xdotool", "mousemove", str(max(0, sw - 4)), str(sh // 2)],
            capture_output=True,
            env=env,
            check=False,
        )
    if fill:
        w = max(1, sw - 2 * margin)
        h = max(1, sh - 2 * margin)
        x, y = margin, margin
    else:
        size = _wmctrl_window_size(window_class, env)
        if size is None:
            return
        w, h = size
        x, y = compute_overlay_xy(sw, sh, w, h, stage_band=is_honeybot_stage)

    subprocess.run(
        ["wmctrl", "-x", "-r", window_class, "-e", f"0,{x},{y},{w},{h}"],
        capture_output=True,
        env=env,
    )
    if window_class != "honeybot_ull_greet":
        subprocess.run(
            ["wmctrl", "-x", "-a", "honeybot_ull_greet"],
            capture_output=True,
            env=env,
            check=False,
        )


def render_patronus_banner(name: str) -> None:
    """Render a registered figurate ASCII art piece centered inside a visible Rich Panel border."""
    import sys
    if name == "tittle_drop":
        run_tittle_drop_card(
            "SUNPUG.IO &\nMIKELEV.IN",
            hold=0.0,
            restore_cursor=False,
            title="🎯 Tittle Drop -- SUNPUG.IO & MIKELEV.IN",
        )
        return
    art_res = figurate(name)
    human_obj = art_res.human
    title = None
    content = human_obj
    if isinstance(human_obj, Panel):
        title = human_obj.title
        content = human_obj.renderable
    if isinstance(content, str):
        lines = [ln.rstrip() for ln in content.splitlines()]
        while lines and not lines[-1].strip():
            lines.pop()
        while lines and not lines[0].strip():
            lines.pop(0)
        content = "\n".join(lines)
    art_rows = len(content.splitlines()) if isinstance(content, str) else 12
    panel_h = art_rows + 4
    panel = Panel(
        content,
        title=title,
        border_style="bright_cyan",
        padding=(1, 2),
        expand=False,
    )
    term_sz = _live_terminal_size((100, 24))
    term_w, term_h = max(40, term_sz.columns), max(12, term_sz.lines)
    top_pad = max(0, (term_h - panel_h) // 2)
    console.clear()
    if top_pad > 0:
        sys.stdout.write("\n" * top_pad)
    console.print(
        Align.center(panel, width=term_w, pad=False),
        end="",
    )
    sys.stdout.flush()


def patronus(name: str, duration: float = 3.5) -> None:
    """🛡️ PATRONUS: Conjures an out-of-bounds visual popup window for the asset.
    
    Measures the targeted ASCII artwork bounds, opens a borderless, auto-sized
    Alacritty micro-terminal precisely padded to prevent line-wrapping, forces
    top-level window focus, and safely terminates after the specified timeline duration.
    """
    import sys
    import shutil
    import time
    import platform
    import subprocess
    from pathlib import Path

    # Gracefully lookup asset data to derive layout geometry matrix boundaries
    entry = FIGURATE_REGISTRY.get(name)
    if entry is None:
        logger.error(f"🛡️ PATRONUS aborted: '{name}' is not a registered visual asset layer.")
        return

    render_fn = entry.get("render")
    if render_fn is None:
        logger.error(f"🛡️ PATRONUS aborted: '{name}' has no render function.")
        return

    _, ai_out = render_fn()
    raw_lines = [ln.rstrip() for ln in ai_out.splitlines()]
    while raw_lines and not raw_lines[-1].strip():
        raw_lines.pop()
    while raw_lines and not raw_lines[0].strip():
        raw_lines.pop(0)
    
    # Calculate exact dynamic column width and row bounds
    max_width = max(len(line) for line in raw_lines) if raw_lines else 80
    total_rows = len(raw_lines) if raw_lines else 12
    
    # Inject exact safety padding constants for the Rich panel frame boundaries
    # panel_h is total_rows + 4; +8 gives 2 blank rows above and 2 blank rows below
    columns_needed = max_width + 16
    lines_needed = total_rows + 8

    # Resolve paths relative to framework root directory structures
    display_file_path = Path(__file__).resolve()
    repo_root = str(display_file_path.parents[1])
    sys_platform = platform.system().lower()

    # Isolated subshell inline execution payload script blueprint string
    # Using posix paths to handle multi-platform Windows backslash escaping bugs cleanly
    python_payload = (
        f"import sys; sys.path.insert(0, '{Path(repo_root).as_posix()}'); "
        f"from imports.ascii_displays import render_patronus_banner; "
        f"render_patronus_banner('{name}'); "
        f"import time; time.sleep({duration})"
    )

    # Base Alacritty display parameters (pre-centered before MapWindow)
    px0, py0 = _estimate_initial_xy(columns_needed, lines_needed)
    cmd = [
        "alacritty",
        "--title", "PatronusVisualShield",
        "--class", "patronus_visual_shield",
        "-o", "window.decorations='none'",
        "-o", f"window.dimensions={{columns={columns_needed}, lines={lines_needed}}}",
        "-o", f"window.position={{x={px0}, y={py0}}}",
        "-e", sys.executable, "-u", "-c", python_payload
    ]

    try:
        logger.info(f"🛡️ Conjuring Patronus shield framework window overlay ({columns_needed}x{lines_needed}) for art asset: '{name}'")
        proc = subprocess.Popen(cmd, cwd=repo_root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        
        # Short yield before _center_and_raise's 25ms wmctrl poll loop
        time.sleep(0.03)

        # Center + raise via the shared geometry actuator, which computes the
        # real screen size from xrandr instead of the old hardcoded offset that
        # left the popup low and to the right.
        if sys_platform == "linux":
            _center_and_raise("patronus_visual_shield")
        elif sys_platform == "darwin":
            subprocess.run(["osascript", "-e", 'tell application "Alacritty" to activate'], stdout=subprocess.DEVNULL)

        # Retain execution thread lock until duration lifecycle expires cleanly
        proc.wait()
    except Exception as e:
        logger.error(f"🛡️ PATRONUS connection framework failure encountered: {e}")


def conjure_window(command, duration: float = 30.0, columns: int = 100, lines: int = 30,
                   cwd: Optional[str] = None, title: str = "ConjureWindow",
                   window_class: str = "conjure_window_overlay",
                   display: Optional[str] = None, fill: bool = False,
                   ready_event=None, alacritty_options=None,
                   detach: bool = False) -> None:
    """🪟 CONJURE WINDOW: Run an arbitrary command in a transient Alacritty overlay.

    This is the process-flavored sibling of patronus(): patronus renders a
    registered figurate asset; conjure_window runs a command/TUI in the same
    borderless, force-above, auto-dismiss window shape. `command` may be a shell
    string or a list/tuple of argv parts.
    """
    import os
    import shutil
    import time
    import platform
    import subprocess

    try:
        duration = max(0.75, min(600.0, float(duration)))
    except (TypeError, ValueError):
        duration = 30.0

    if isinstance(command, str):
        command = command.strip()
        if not command:
            logger.error("🪟 CONJURE_WINDOW aborted: empty command string.")
            return
        launch_cmd = [os.environ.get("SHELL", "/bin/sh"), "-lc", command]
    else:
        try:
            launch_cmd = [str(part) for part in command if str(part)]
        except TypeError:
            logger.error("🪟 CONJURE_WINDOW aborted: command must be a string or argv sequence.")
            return
        if not launch_cmd:
            logger.error("🪟 CONJURE_WINDOW aborted: empty argv sequence.")
            return

    sys_platform = platform.system().lower()
    if not shutil.which("alacritty"):
        logger.error("🪟 CONJURE_WINDOW aborted: alacritty command not found.")
        return

    safe_class = "".join(c if c.isalnum() or c in {"_", "-"} else "_" for c in str(window_class).strip())
    if not safe_class:
        safe_class = "conjure_window_overlay"

    env = os.environ.copy()
    env.pop("COLUMNS", None)
    env.pop("LINES", None)
    if display is not None:
        env["DISPLAY"] = str(display)
    elif sys_platform == "linux" and not env.get("DISPLAY"):
        env["DISPLAY"] = ":10.0"

    working_dir = cwd or os.getcwd()
    extra_opts = [item for opt in (alacritty_options or ()) if opt for item in ("-o", str(opt))]
    px0, py0 = _estimate_initial_xy(columns, lines, env=env, fill=fill)
    cmd = [
        "alacritty",
        "--title", str(title),
        "--class", safe_class,
        "-o", "window.decorations='none'",
        "-o", f"window.dimensions={{columns={int(columns)}, lines={int(lines)}}}",
        "-o", f"window.position={{x={px0}, y={py0}}}",
        *extra_opts,
        "-e", *launch_cmd,
    ]

    proc = None
    try:
        logger.info(f"🪟 CONJURE_WINDOW launching overlay ({columns}x{lines}) for command: {' '.join(launch_cmd)}")
        proc = subprocess.Popen(
            cmd,
            cwd=working_dir,
            env=env,
            stdin=subprocess.DEVNULL if detach else None,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=bool(detach),
            close_fds=True,
        )

        time.sleep(0.03)
        # Center + raise via the shared geometry actuator. fill=True grows the
        # overlay to nearly full screen so the live stream behind barely shows.
        if sys_platform == "linux":
            _center_and_raise(safe_class, env, fill=fill)
        elif sys_platform == "darwin":
            subprocess.run(["osascript", "-e", 'tell application "Alacritty" to activate'], stdout=subprocess.DEVNULL)
        if ready_event is not None:
            ready_event.set()

        if not detach:
            try:
                proc.wait(timeout=duration)
            except subprocess.TimeoutExpired:
                proc.terminate()
    except Exception as e:
        logger.error(f"🪟 CONJURE_WINDOW connection framework failure encountered: {e}")
    finally:
        if ready_event is not None:
            ready_event.set()
        if not detach and proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass


def _live_terminal_size(fallback: tuple = (80, 20)):
    """Query kernel PTY TIOCGWINSZ first when on a TTY, falling back to shutil/env for pipes."""
    import os
    import shutil
    import sys
    if sys.stdout.isatty():
        try:
            return os.get_terminal_size(sys.stdout.fileno())
        except OSError:
            pass
    return shutil.get_terminal_size(fallback)


def render_centered_figlet(label: str, font: str = "standard", width: int = 80) -> str:
    """Render single-line, multi-line, or wrapped FIGlet text with each glyph-row centered."""
    norm = str(label or "").replace("\\n", "\n").strip("\n")
    if not norm:
        return ""
    try:
        from pyfiglet import Figlet
        fig = Figlet(font=font, width=max(40, int(width)))
        fh = len(fig.renderText("M").splitlines())
        raw = fig.renderText(norm).splitlines()
    except Exception:
        plain = [ln.strip() for ln in norm.splitlines() if ln.strip()]
        w_p = max((len(ln) for ln in plain), default=0)
        return "\n".join((" " * ((w_p - len(ln)) // 2) + ln).ljust(w_p) for ln in plain)
    blocks = [raw[i : i + fh] for i in range(0, len(raw), fh)] if (fh > 0 and len(raw) % fh == 0) else [raw]
    rects = []
    for blk in blocks:
        rstripped = [ln.rstrip() for ln in blk]
        non_empty = [ln for ln in rstripped if ln.strip()]
        if not non_empty:
            rects.append([""])
            continue
        min_lead = min(len(ln) - len(ln.lstrip(" ")) for ln in non_empty)
        trimmed = [ln[min_lead:] if len(ln) >= min_lead else "" for ln in rstripped]
        bw = max(len(ln) for ln in trimmed)
        rects.append([ln.ljust(bw) for ln in trimmed])
    canvas_w = max((len(r[0]) for r in rects if r and r[0]), default=0)
    if canvas_w <= 0:
        return norm.strip()
    centered = [
        (" " * ((canvas_w - len(r[0])) // 2) + ln).ljust(canvas_w)
        for r in rects
        for ln in (r if r[0] else [" " * canvas_w])
    ]
    while centered and not centered[0].strip():
        centered.pop(0)
    while centered and not centered[-1].strip():
        centered.pop()
    return "\n".join(centered) if centered else norm.strip()


def measure_figlet(label: str, font: str = "standard", width: int = 80) -> tuple:
    """📏 MEASURE_FIGLET: Deterministic footprint of a Figlet banner.

    Returns (width, height) in terminal cells for `label` rendered in `font`,
    so a caller can size an Alacritty box to "pull tight" around the banner the
    same way patronus() sizes its popup around registered ASCII art. Uses
    pyfiglet's default width (80) -- exactly what card.py renders with -- so the
    measurement matches the child's output character-for-character, including
    the wrap-to-second-block case, which simply doubles `height`.

    Falls back to the raw label's geometry if pyfiglet is unavailable, matching
    card.py's own plain-text fallback so the box is never wildly mis-sized.

    FUTURE (combined card): when a card grows a Figlet banner on top AND
    figurate ASCII art below it on one surface, the caller measures the UNION --
    max width of the two blocks, summed heights plus a separator row -- and feeds
    that to the window. This helper stays single-purpose; composition happens
    one layer up.
    """
    if has_tittle_drop(label):
        spec = build_tittle_drop_spec(label, font=font, fig_width=max(80, int(width)))
        if spec is not None:
            return spec["canvas_w"], spec["canvas_h"]
    clean = render_centered_figlet(label, font=font, width=max(40, int(width)))
    lines = clean.splitlines() or [str(label)]
    return max((len(line) for line in lines), default=len(str(label))), len(lines) or 1


# FIGURATE_COLOR_BITS: The color-bits player piano dictionary.
# Maps named tokens to Rich style strings.
# Usage in art strings: [[[TokenName]]] expands to styled text for humans,
# and strips to plain TokenName for AI context.
FIGURATE_COLOR_BITS: dict = {
    "NPvg": "bold bright_blue",
    "Pipulate": "bold bright_cyan",
    "canary": "yellow",
}


# FIGURATE_SEMANTIC_TOKENS: local mirror of config.COLOR_MAP for <token>…</token>
# spans (e.g. <success>Pipulate</success>). Defined HERE, not imported from
# config.py, because nixops.sh rsyncs only this single file to Honeybot -- a
# `from config import COLOR_MAP` would be the parents[1] divergence trap one layer
# over: green locally, ImportError on the server. The AI path still strips these
# tags. This also de-inflates the human render
# width to match columns_needed, which is the actual cause of the popup wrap.
FIGURATE_SEMANTIC_TOKENS: dict = {
    "key": "yellow", "value": "white", "error": "red",
    "warning": "yellow", "success": "green", "debug": "bright_blue",
}


def _expand_color_bits_human(text: str) -> str:
    """Expand [[[Token]]] and <token>…</token> markers into Rich markup.

    Three-phase render so Rich can't eat literal brackets like [y] or [y/n]:
      1. STASH: swap known color-bit/semantic tokens for \x00N\x00 sentinels.
      2. ESCAPE: rich.markup.escape() everything else, so stray [brackets]
         in the art survive as literal glyphs inside the Panel.
      3. REINSERT: swap the sentinels back for their real Rich markup.
    The AI path (_expand_color_bits_ai) is untouched -- this repairs
    the projection, not the master.
    """
    import re
    from rich.markup import escape
    stash = []
    def _stash(markup_text: str) -> str:
        stash.append(markup_text)
        return f"\x00{len(stash) - 1}\x00"
    def replace(m):
        token = m.group(1)
        style = FIGURATE_COLOR_BITS.get(token, "")
        if style:
            return _stash(f"[{style}]{token}[/{style}]")
        return token  # Unknown token: pass through raw (escaped below)
    text = re.sub(r'\[\[\[([^\]]+)\]\]\]', replace, text)
    for token, style in FIGURATE_SEMANTIC_TOKENS.items():
        text = re.sub(
            rf'<{token}>(.*?)</{token}>',
            lambda m, s=style: _stash(f"[{s}]{m.group(1)}[/{s}]"),
            text, flags=re.DOTALL
        )
    text = escape(text)
    for i, markup_text in enumerate(stash):
        text = text.replace(f"\x00{i}\x00", markup_text)
    return text


def _expand_color_bits_ai(text: str) -> str:
    """Strip [[[Token]]] markers to plain text for AI context."""
    import re
    text = re.sub(r'\[\[\[([^\]]+)\]\]\]', r'\1', text)
    return re.sub(r'<[^>]+>', '', text)


# FIGURATE_REGISTRY: The map of all visual vocabulary.
# Each entry provides a render() function returning (human, ai) tuple.
# Art goes here as a data asset; rendering logic stays separate from content.
# Populate incrementally -- add entries as existing functions are migrated.
def _figurate_white_rabbit():
    """Render white_rabbit as (human, ai) tuple for FIGURATE_REGISTRY."""
    art = r"""
 The same URL can serve HTML and Markdown?
            O        /)  ______
             o /)\__//  /      \
           ___(/_ 0 0  |  911-  |
         *(    ==(_T_)==  LLM   |
           \  )   ""\  | OPTICS |
            |__>-\_>_>  \______/

   curl -fsSL https://sunpug.io | less
    """
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="From SEO to AI-Readiness", border_style="white")
    return human, ai_art

def _figurate_player_piano():
    """Render the exact SEARCH/REPLACE structural instructions for AI patch alignment."""
    # Adjusted with precise trailing spaces to secure an absolute plumb right border on substitution
    art = r"""
 ┌────────────────────────────────────────────────────────────────────────┐
 │ ✂️ PLAYER PIANO PROTOCOL -- How Chatbots Edit Local Code               │
 ├────────────────────────────────────────────────────────────────────────┤
 │ Target: path/to/file.py                                                │
 │ ___BOX_SEARCH___                                                           │
 │ exact old text (character-for-character)                               │
 │ ___BOX_DIVIDER___                                                          │
 │ exact new text                                                         │
 │ ___BOX_REPLACE___                                                          │
 │                                                                        │
 │ 1. Exact match required -- no fuzzy edits.                              │
 │ 2. Preserve all whitespace and indentation.                            │
 │ 3. Wrap entire patch in a single ```text block.                        │
 │ 4. Human reviews Git diff before commit.                               │
 └────────────────────────────────────────────────────────────────────────┘
    """
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    
    # Safely restore the literal triple brackets after the color bit loop is completely finished
    def inject_brackets(text: str) -> str:
        # Re-aligned character dimensions directly inside the compilation layer
        return text.replace("___BOX_SEARCH___", "[[[SEARCH]]]").replace("___BOX_DIVIDER___", "[[[DIVIDER]]]").replace("___BOX_REPLACE___", "[[[REPLACE]]]")
        
    ai_art = inject_brackets(ai_art)
    human_art = inject_brackets(human_art)
    
    human = Panel(human_art, title="✂️ Player Piano -- Safe Code Editing", border_style="white")
    return human, ai_art

def _figurate_clipboard():
    """Render the clipboard system control bus architecture."""
    art = r"""
 ┌────────────────────────────────────────────────────────────────────────┐
 │ 📋 SYSTEM CLIPBOARD CONTROL BUS                                        │
 │                                                                        │
 │   [ Host OS Selection Ring ] ──────► [ Synaptic Text Transmit ]        │
 │   - Clipboard Buffer: Active                                           │
 │   - Transaction Boundary Match: Verified                               │
 │                                                                        │
 └────────────────────────────────────────────────────────────────────────┘
    """
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="📋 Clipboard Bus -- Local OS Data Highway", border_style="white")
    return human, ai_art

def _figurate_bunny_trail():
    """Render the morning continuation tale as a tiny boot micro-narrative."""
    art = r"""
┌──────────────────────────────────────────────────────────────────────────────┐
│ 🐇 THE BUNNY TRAIL -- Continuation Tail / Continuation Tale                  │
├──────────────────────────────────────────────────────────────────────────────┤
│ 1. Anchor  → where I left off.                                              │
│ 2. Pulse   → what edge is vibrating.                                        │
│ 3. Dive    → one bounded look.                                              │
│ 4. Return  → resurface into journal.txt.                                    │
└──────────────────────────────────────────────────────────────────────────────┘
    """
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="🐇 The Bunny Trail -- Morning Continuation Tale", border_style="white")
    return human, ai_art


def _figurate_ai_stack_combo():
    """Render the Normalized Linux → Python → HTx → app → git stack diagram."""
    art = r"""
     -----> ,-.
     ---> ,'   `.---------> ,-.
     --> /       \------> ,'   `.------> ,-.
  o  -> /         \----> /       \----> /   \----> ,-.
 /|\   ( flake.nix )--> ( Python3 )--> ( HTx )--> (app)--> (git)
 / \ -> \         /----> \       /----> \   /----> `-'
     --> \       /------> `.   ,'------> `-'
     ---> `.   ,'---------> `-'
     -----> `-'
"""
    ai_art = _expand_color_bits_ai(art).strip()
    human_art = _expand_color_bits_human(art).strip()
    human = Panel(human_art, title="🃏 Stack Combo -- Local-First Agency Pipeline", border_style="white")
    return human, ai_art


def _figurate_deployment_context():
    """Render auditor's assumed SaaS threat model vs. actual local-first single-tenant reality.

    This is a self-documenting rebuttal for security reviews and radical transparency.
    """
    # Pre-dedented + manually aligned for perfect Rich Panel display
    art = """┌─────────────────────────────┬──────────────────────────────┐
│  AUDITOR'S ASSUMED MODEL    │   ACTUAL DEPLOYMENT MODEL    │
├─────────────────────────────┼──────────────────────────────┤
│  ☁️  Multi-tenant SaaS       │  🖥️  Single-tenant desktop   │
│  👥  Shared infrastructure  │  👤  One operator, one box   │
│  🌐  Public network edge    │  🔒  localhost:5001          │
│  🔑  Secrets manager req.   │  📄  git-ignored .env vault  │
│  ❌  "CRITICAL: plaintext"  │  ✅  By design, on my disk   │
└─────────────────────────────┴──────────────────────────────┘"""

    ai_art = _expand_color_bits_ai(art).strip()
    human_art = _expand_color_bits_human(art).strip()
    human = Panel(human_art, title="🖥️ Deployment Context -- Auditor Model vs Local Reality", border_style="white")
    return human, ai_art

def _figurate_honeybot_pipeline():
    """Render the Honeybot ingress-to-broadcast pipeline.

    Public traffic hits one Nginx engine that content-negotiates HTML for humans
    and raw Markdown for AI agents; every request lands in the access log, is
    tailed into the Textual HUD, and is streamed out live via OBS. Authored with
    no .strip() so the top box keeps its indentation (the diagram is centered by
    leading spaces, not by the panel).
    """
    art = r"""
       [ Public Internet / DMZ Ingress ]
                       │
                       ▼
           ┌───────────────────────┐
           │     Nginx Engine      │ ───► [ High-Fidelity access.log ]
           └───────────────────────┘                    │
                       │                                │ (Unix Pipe)
        (Content Negotiation / RFC 9110)                ▼
                       │                    ┌───────────────────────┐
         ┌─────────────┴─────────────┐      │    Textual HUD UI     │
         ▼                           ▼      │       (logs.py)       │
  [ Human Client ]            [ AI Agent ]  └───────────────────────┘
  (Hydrated HTML)             (Raw Markdown)            │
                                                        ▼
                                            ┌───────────────────────┐
                                            │   OBS Stream Output   │
                                            └───────────────────────┘
"""
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="🍯 Honeybot -- Ingress to Broadcast Pipeline", border_style="white")
    return human, ai_art

def _figurate_ai_pachinko():
    """Render the AI Pachinko parlor -- every token is a ball drop, the house is you."""
    art = r"""
            ╔═══════════════════════════════════╗
            ║   🎰  A I   P A C H I N K O  🎰   ║
            ║    "every token is a ball drop"   ║
            ╠═══════════════════════════════════╣
 prompt ──→  o          TEMPERATURE ──[■■■□□]   ║
            ║   ·   ·   ·   ·   ·   ·   ·   ·   ║
            ║ ·   ·   ·   ·   ·   ·   ·   ·   · ║
            ║   ·   ·   ·   ·   ·   ·   ·   ·   ║  ← the pins are frozen weights:
            ║ ·   ·   ·   \.  ·   ·   ·   ·   · ║    deterministic brass, honest
            ║   ·   ·   ·  o  ·   ·   ·   ·     ║
            ║ ·   ·   ·   / \ ·   ·   ·   ·   · ║  ← the ball knows nothing;
            ║   ·   ·   ·/  ·\·   ·   ·   ·     ║    the distribution knows all
            ║ ┌─────┬────▼──┬─▼───┬─────┬─────┐ ║
            ║ │ the │ KA'   │ of  │ and │ Oz  │ ║  ← softmax payout trays
            ║ └─────┴─CHING─┴─────┴─────┴─────┘ ║
            ╠═══════════════════════════════════╣
            ║   [y] bank it      [n] re-spin    ║  ← the governor: YOUR key,
            ╚═══════════════════════════════════╝    hanging next to apply.py
                      Δ         Δ
                     ═╧═════════╧═  (legs bolted to /home/mike, not the cloud)
"""
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="🎰 AI Pachinko -- Bank It or Re-Spin", border_style="white")
    return human, ai_art


def _figurate_flyball_governor():
    """Render Watt's flyball governor -- the perception-decision-actuation loop in brass."""
    art = r"""
     THE FLYBALL GOVERNOR -- intelligence with zero symbols (Watt, 1788)

                      │ spindle -- spun by the engine ITSELF
                  ┌───┴───┐
                 /         \
               (O)         (O)   ← too fast: brass flies OUTWARD,
                 \         /        collar lifts, steam CHOKES
                  \       /      ← too slow: balls droop,
                   \     /          valve opens, engine breathes
                 ┌──┴───┴──┐
                 │ sliding  │─────────→ to the steam valve
                 │ collar   │           (the only output there is)
                 └────┬─────┘
                      │
               ~~~~~~~~~~~~~~~~
               [  B O I L E R  ]

    Senses. Compares. Acts. No numbers, no memory, no representation.
    Maxwell wrote its stability paper (1868). Wiener named a field after
    its Greek job title. It never needed to be smarter than the steam.
"""
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="⚙️ Flyball Governor -- Cybernetics' Namesake", border_style="white")
    return human, ai_art


def _figurate_canal_lock():
    """Render the canal lock -- a bistable element; computation begins where something resists the gradient."""
    art = r"""
     THE CANAL LOCK -- a flip-flop with a draft of six feet

   upper pound ~~~~~~~~╥══╥
                       ║  ║ gate A (check valve: sequence enforced)
   ════════════════════╝  ║        ⛵
                          ╚~~~~~~~~~~~~~~~╥══╥
                            CHAMBER       ║  ║ gate B
                            state ∈       ║  ║
                            {HIGH, LOW}   ║  ║
   ═══════════════════════════════════════╝  ╚~~~~ lower pound

    One program, run forever: move payload ACROSS the gradient
    without collapsing the gradient itself. History leaves a mark;
    the pound is never lost. Computation begins where something
    RESISTS the water running downhill.
"""
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="🚦 Canal Lock -- The Six-Foot Flip-Flop", border_style="white")
    return human, ai_art


def _figurate_mechanical_man():
    """Render Tik-Tok's patent drawing -- thought and speech wound; the action key stays on the wall."""
    art = r"""
     SMITH & TINKER'S PATENT MECHANICAL MAN -- as deployed locally

        ┌──────────────────────────────┐
        │   ⚙  THOUGHT    [ wound ✓ ]  │ ← key #1: the context compiler
        │   ⚙  SPEECH     [ wound ✓ ]  │ ← key #2: this very response
        │   ⚙  ACTION     [    --   ]  │ ← key #3 not installed. See hook:
        └──────────────────────────────┘
                                            ┌────────────────┐
             runs down mid-sentence;        │ 🔑  apply.py   │
             rewound each morning by        │  AST airlock   │
             a human with a `foo` alias     │  human  [y/n]  │
                                            └────────────────┘
     "Thinks, Speaks, Acts, and Does Everything But Live."
      -- and the dangerous key stays on the wall, by design.
"""
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="🗝️ Tik-Tok -- Two Keys Wound, One on the Wall", border_style="white")
    return human, ai_art


def _figurate_workspace_tree():
    """Render the Workshop as it sits on disk: three tiers and nothing else.
    THE NESTED VERSION WAS THE ONLY AUTHORITY THAT SHIPPED, AND IT WAS WRONG.
    update_agents_md_in_place() splices this art into AGENTS.md on every
    compile, so it is what every external agent tool reads -- while flake.nix
    argued for flat siblings and `ls Notebooks/` showed nine flat directories
    and no Corporate/, Personal/, or Workshop/ at all. Three authorities, one
    winner, and the winner disagreed with the disk. Fixed at the GENERATOR so
    the output cannot drift back.
    Three tiers and nothing else (2026-09-28): corporate/ is the org's,
    personal/ is the person's (the starter notebooks land in
    personal/Notebooks/), shared/ is the single deliberate outbound surface
    with one folder per person; flake.nix's THE THREE TIERS block rules and
    this drawing follows it. Authored with no .strip() so
    the leading newline is preserved (the honeybot_pipeline convention).
    No color-bit or angle-tag markers, so
    _expand_color_bits_ai leaves it untouched and ai_art == art.
    """
    art = r"""
   Workshop/   -- the JupyterLab root (NOT Pipulate's own root)
   │            FLAT siblings. Nothing nests. Nothing to get wrong.
   │
   ├── corporate/              the org's canon · gitignored · its own private repo
   ├── personal/               personal · gitignored · your own git repo goes here
   └── shared/                 the ONE folder for handing work to a teammate
       ├── alice/              one folder per person; you write ONLY your own
       └── bob/                single-writer partitions = zero merge conflicts
"""
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="Workshop -- corporate · personal · shared", border_style="white")
    return human, ai_art


def _figurate_forcing_pair():
    """Render the two creativity forcing functions as ONE composed frame.

    THE CHICKEN-AND-EGG DISSOLVES ONLY IN A SINGLE FRAME. Split 30-and-3 from
    axis-forcing into two assets and the reader re-inherits the very question
    the drawing exists to answer: which comes first. Composed, the answer is
    visible -- the 30 locate the clump, the clump names the bias, the hole is
    an ADDRESS, and pass 3 generates to that address on purpose. An axis is a
    coordinate system, not a detector; coordinate systems create addresses for
    things that do not exist yet.

    Authored with NO .strip() so the leading newline is preserved (the
    honeybot_pipeline / workspace_tree convention). No [[[color bits]]] and no
    <angle tags>, so _expand_color_bits_ai leaves it untouched and ai_art == art.
    """
    art = r"""
   THE FORCING PAIR -- 30-and-3 finds the clump; the AXIS outlaws it

   PASS 1 -- quantity is the forcing function, taste is the bottleneck

       seed ──▶  · · · · · · · · · ·
                 · · · · · · · · · ·  ──▶  ★ ★ ★
                 · · · · · · · · · ·
                 └──── 30, cheap ────┘     3, expensive
                                           (the WHY is the artifact)

   PASS 2 -- plot the 30. The clump names your bias. The hole is an address.

                          B
                · · ·     │
              · · · · ·   │        ( E M P T Y )
                · · ·     │
          A ──────────────┼─────────────────────── A'
                          │
                          │        ( E M P T Y )
                          │
                          B'

          Nothing is there because nothing THOUGHT there.
          Anchors must be IMPORTED -- remote discipline, era, organism.
          A home-grown axis inherits the home blindspot by construction.

   PASS 3 -- generate 30' TO ORDER into the hole    ──▶    ★  the swan

   SANITY CLAUSE      orthogonality x disagreement x observability
                      ─────────────────────────────────────────────
                                       PROBE COST
                      The denominator is what stops this becoming Pi.

   BANK THE AXIS, not only the winner. An unbanked axis is re-derived
   forever; a banked one becomes the next pass's constraint.
"""
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="🎲 The Forcing Pair -- 30-and-3 and the Black Swan Axis", border_style="white")
    return human, ai_art


def _figurate_optics_triptych():
    """Render Rontgen's X-ray plate for the Agentic Web: 911 LLM Optics @ SunPug.io."""
    art = r"""
 ┌────────────────────────┬────────────────────────┬────────────────────────┐
 │ 1. VIEW-SOURCE (WIRE)  │ 2. HYDRATED DOM (JS)   │ 3. RFC 9110 MARKDOWN   │
 ├────────────────────────┼────────────────────────┼────────────────────────┤
 │ Raw HTTP headers +     │ Headless browser DOM   │ Accept: text/markdown  │
 │ unrendered HTML bytes  │ diffed vs. wire HTML   │ + Vary: Accept (9111)  │
 │ (what crawlers fetch)  │ (exposes $10K/mo tax)  │ (0-tax edge AI feed)   │
 └───────────┬────────────┴───────────┬────────────┴───────────┬────────────┘
             └────────────────────────┼────────────────────────┘
 ┌────────────────────────────────────┴─────────────────────────────────────┐
 │  16 Wire-Truth Lenses -> Sealed SHA-256 optics_deed.zip (Zero SaaS Tax)  │
 │   FOSS Spectrometer: https://sunpug.io  |  curl -fsSL sunpug.io | less   │
 └──────────────────────────────────────────────────────────────────────────┘
"""
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    human = Panel(human_art, title="🔬 911 LLM Optics -- Wire-Truth X-Ray Spectrometer (SunPug.io)", border_style="bright_cyan")
    return human, ai_art


def has_tittle_drop(label: str) -> bool:
    """True when `label` carries an uppercase `.I*` TLD (e.g. SUNPUG.IO, MIKELEV.IN)."""
    import re
    return bool(re.search(r"\.I[A-Z0-9]\b", str(label or "").replace("\\n", "\n")))

def ease_out_bounce_drop(u: float, drop_rows: int = 5) -> int:
    """Quantize parabolic free-fall + two restitution bounces onto `0..drop_rows`."""
    if u <= 0.0 or u >= 1.0:
        return 0 if u <= 0.0 else int(drop_rows)
    if u < 0.40:
        frac = (u / 0.40) ** 2
    elif u < 0.76:
        frac = 0.56 + 0.44 * (((u - 0.58) / 0.18) ** 2)
    else:
        frac = 0.78 + 0.22 * (((u - 0.88) / 0.12) ** 2)
    return max(0, min(int(drop_rows), int(round(drop_rows * frac))))

def build_tittle_drop_spec(label: str, font: str = "standard", fig_width: int = 160) -> Optional[dict]:
    """Un-smush `.I*` tittles from standard Figlet lines into a fixed sky+glyph canvas."""
    import re
    try:
        from pyfiglet import Figlet
        fig = Figlet(font=font, width=max(80, int(fig_width)))
    except Exception:
        return None
    text_lines = [ln.strip() for ln in str(label or "").replace("\\n", "\n").splitlines() if ln.strip()]
    if not text_lines:
        return None
    line_grids, dotted_blocks, actors = [], [], []
    for idx, ln_txt in enumerate(text_lines):
        dotted_raw = fig.renderText(ln_txt).splitlines()[:5]
        if len(dotted_raw) < 5:
            return None
        w_ln = max((len(r) for r in dotted_raw), default=0)
        dotted_5 = [r.ljust(w_ln) for r in dotted_raw]
        base_grid = [list(r) for r in dotted_5]
        for m in re.finditer(r"\.I(?=[A-Z0-9]\b)", ln_txt):
            pref_raw = fig.renderText(ln_txt[: m.start()]).splitlines()[:5] if m.start() else [""] * 5
            approx_x = max((len(r) for r in pref_raw), default=0)
            for cx in range(max(1, approx_x - 4), min(w_ln - 1, approx_x + 5)):
                if dotted_5[3][cx] == "_" and dotted_5[4][cx - 1 : cx + 2] == "(_)":
                    for rr, cc in ((3, cx), (4, cx - 1), (4, cx)):
                        base_grid[rr][cc] = pref_raw[rr][cc] if len(pref_raw) > rr and cc < len(pref_raw[rr]) else " "
                    base_grid[4][cx + 1] = "|"
                    end_x = cx - 1
                    actors.append({"line_idx": idx, "start_x": end_x + 3, "start_y": 1 + idx * 7, "end_x": end_x, "end_y": 1 + idx * 7 + 5})
                    break
        line_grids.append(base_grid)
        dotted_blocks.append(dotted_5)
    if not actors:
        return None
    line_widths = [
        max([len(g[0]) if g else 0] + [a["start_x"] + 3 for a in actors if a["line_idx"] == i])
        for i, g in enumerate(line_grids)
    ]
    canvas_w = max(line_widths, default=0)
    line_pads = [(canvas_w - lw) // 2 for lw in line_widths]
    for a in actors:
        px = line_pads[a["line_idx"]]
        a["start_x"] += px
        a["end_x"] += px
    base_canvas, settled_canvas = [" " * canvas_w], [" " * canvas_w]
    for (b_grid, d_5), px in zip(zip(line_grids, dotted_blocks), line_pads):
        lead = " " * px
        base_canvas.extend([" " * canvas_w, " " * canvas_w])
        settled_canvas.extend([" " * canvas_w, " " * canvas_w])
        base_canvas.extend((lead + "".join(r)).ljust(canvas_w) for r in b_grid)
        settled_canvas.extend((lead + r).ljust(canvas_w) for r in d_5)
    return {"base_canvas": base_canvas, "settled_canvas": settled_canvas, "canvas_w": canvas_w, "canvas_h": len(base_canvas), "actors": actors}

def render_tittle_frame_text(spec: dict, actor_states: list) -> tuple:
    """Blit 2x3 tittle sprites (` _ ` over `(_)`) onto a fresh base-canvas copy."""
    h, w = spec["canvas_h"], spec["canvas_w"]
    grid = [list(row) for row in spec["base_canvas"]]
    styles = [["bold bright_cyan"] * w for _ in range(h)]
    for actor, (dx, dy, st) in zip(spec["actors"], actor_states):
        ax, ay = actor["start_x"] + int(dx), actor["start_y"] + int(dy)
        for dr, dc, ch in ((0, 1, "_"), (1, 0, "("), (1, 1, "_"), (1, 2, ")")):
            if 0 <= ay + dr < h and 0 <= ax + dc < w:
                grid[ay + dr][ax + dc] = ch
                styles[ay + dr][ax + dc] = st
    txt = Text(no_wrap=True)
    for r_idx, (row_c, row_s) in enumerate(zip(grid, styles)):
        if r_idx:
            txt.append("\n")
        seg = 0
        for c_idx in range(1, w + 1):
            if c_idx == w or row_s[c_idx] != row_s[seg]:
                txt.append("".join(row_c[seg:c_idx]), style=row_s[seg])
                seg = c_idx
    return txt, "\n".join("".join(r) for r in grid)

TITTLE_BALL_STYLE = "bold bright_yellow"

def _tittle_actor_state_at(local_t: float) -> tuple:
    """Perch -> 3-col left blit -> 0.32s Wile E. Coyote hang -> parabolic bounce -> settled TLD glow."""
    if local_t < 0.0:
        return (0, 0, TITTLE_BALL_STYLE)
    if local_t < 0.08:
        return (-1, 0, TITTLE_BALL_STYLE)
    if local_t < 0.16:
        return (-2, 0, TITTLE_BALL_STYLE)
    if local_t < 0.48:
        return (-3, 0, TITTLE_BALL_STYLE)
    if local_t < 1.16:
        dy = ease_out_bounce_drop((local_t - 0.48) / 0.68, 5)
        return (-3, dy, "bold bright_white" if dy == 5 else TITTLE_BALL_STYLE)
    if local_t < 1.28:
        return (-3, 5, "bold bright_white")
    return (-3, 5, TITTLE_BALL_STYLE)

def _tittle_pace_params(pace: str = "standard") -> tuple:
    """Return (perch_sec, stagger_sec, speed, settle_pad, dt) for tittle-drop cards."""
    p = str(pace or "standard").strip().lower()
    if p in ("cta", "story_cta"):
        return (1.95, 3.30, 1.0, 0.60, 0.025)
    if p in ("fast", "bumper", "brisk"):
        return (3.65, 0.52, 1.45, 0.50, 0.022)
    return (4.00, 0.95, 1.0, 0.60, 0.028)

def tittle_min_hold_seconds(pace: str = "standard", n_actors: int = 2) -> float:
    """Minimum seconds required for all tittles to bounce, flash, and settle into cyan."""
    perch_sec, stagger_sec, speed, settle_pad, _ = _tittle_pace_params(pace)
    return perch_sec + max(0, int(n_actors) - 1) * stagger_sec + (1.48 / speed) + settle_pad

def run_tittle_drop_card(label: str, hold: float = 4.0, stop_file: str = "", restore_cursor: bool = True, title: Optional[str] = None, pace: str = "standard") -> bool:
    """Play double-buffered ANSI tittle-drop entrance, then hold settled banner cleanly."""
    import io
    import os
    import shutil
    import sys
    import time
    spec = build_tittle_drop_spec(label)
    if spec is None:
        return False
    n_actors = len(spec["actors"])
    settled_key = tuple((-3, 5, TITTLE_BALL_STYLE) for _ in range(n_actors))
    if not sys.stdout.isatty():
        _, plain_settled = render_tittle_frame_text(spec, list(settled_key))
        sys.stdout.write(plain_settled + "\n")
        sys.stdout.flush()
        return True
    term_sz = _live_terminal_size((84, 24))
    term_w, term_h = max(spec["canvas_w"] + 8, term_sz.columns), max(spec["canvas_h"] + 3, term_sz.lines)
    pad = (0, 3, 1, 3) if term_h <= 21 else (0, 3, 2, 3)
    panel_h = spec["canvas_h"] + pad[0] + pad[2] + 2
    top_pad = "\n" * max(0, (term_h - panel_h) // 2)
    frame_cache: dict = {}

    def _get_ansi(state_key: tuple) -> str:
        if state_key not in frame_cache:
            rich_txt, _ = render_tittle_frame_text(spec, list(state_key))
            panel = Panel(rich_txt, title=title, border_style="bright_cyan", padding=pad, expand=False)
            buf = io.StringIO()
            Console(file=buf, force_terminal=True, color_system="truecolor", width=term_w).print(
                Align.center(panel, width=term_w, pad=False), end=""
            )
            frame_cache[state_key] = "\n".join(ln + "\033[K" for ln in (top_pad + buf.getvalue()).split("\n"))
        return frame_cache[state_key]

    perch_sec, stagger_sec, speed, settle_pad, dt = _tittle_pace_params(pace)
    anim_end = perch_sec + max(0, n_actors - 1) * stagger_sec + (1.48 / speed)
    min_settle_sec = anim_end + settle_pad
    t = 0.0
    while t <= anim_end + dt:
        _get_ansi(tuple(_tittle_actor_state_at((t - (perch_sec + i * stagger_sec)) * speed) for i in range(n_actors)))
        t += dt
    _get_ansi(settled_key)
    start_ts = time.monotonic()
    eff_hold = max(min_settle_sec, float(hold)) if hold > 0.0 else 0.0
    last_key = None
    sys.stdout.write("\033[?25l\033[2J\033[H")
    sys.stdout.flush()
    try:
        while True:
            elapsed = time.monotonic() - start_ts
            if elapsed >= anim_end:
                if last_key != settled_key:
                    sys.stdout.write("\033[?2026h\033[H" + _get_ansi(settled_key) + "\033[?2026l")
                    sys.stdout.flush()
                    last_key = settled_key
                if eff_hold <= 0.0:
                    break
                if elapsed >= min_settle_sec and (
                    elapsed >= eff_hold or (stop_file and os.path.exists(stop_file))
                ):
                    break
                rem = eff_hold - (time.monotonic() - start_ts)
                if stop_file and os.path.exists(stop_file):
                    rem = min(rem, min_settle_sec - (time.monotonic() - start_ts))
                time.sleep(min(0.04, max(0.005, rem)))
                continue
            cur_key = tuple(
                _tittle_actor_state_at((elapsed - (perch_sec + i * stagger_sec)) * speed)
                for i in range(n_actors)
            )
            if cur_key != last_key:
                sys.stdout.write("\033[?2026h\033[H" + _get_ansi(cur_key) + "\033[?2026l")
                sys.stdout.flush()
                last_key = cur_key
            time.sleep(dt)
    except KeyboardInterrupt:
        pass
    finally:
        if restore_cursor:
            sys.stdout.write("\033[?25h\n")
            sys.stdout.flush()
    return True

def _figurate_tittle_drop():
    """Render poised SUNPUG.IO & MIKELEV.IN tittle-drop frame for FIGURATE_REGISTRY."""
    spec = build_tittle_drop_spec("SUNPUG.IO &\nMIKELEV.IN")
    if spec is None:
        return Panel("SUNPUG.IO &\nMIKELEV.IN", title="🎯 Tittle Drop -- SUNPUG.IO & MIKELEV.IN", border_style="bright_cyan"), "SUNPUG.IO &\nMIKELEV.IN"
    human_txt, ai_txt = render_tittle_frame_text(spec, [(0, 0, "bold bright_yellow") for _ in spec["actors"]])
    return Panel(human_txt, title="🎯 Tittle Drop -- SUNPUG.IO & MIKELEV.IN", border_style="bright_cyan", padding=(0, 3, 1, 3), expand=False), ai_txt

def _figurate_rickroll_teapot():
    """Render Kilroy + RFC 9110 §15.5.19 HTTP 418 Teapot Rickroll for FIGURATE_REGISTRY."""
    art = r"""
             ,,,                           ( (
            (o o)       KILROY &           ) )    RFC 9110 §15.5.19
    ────oOO──(_)──OOo───HONEYBOT────────  ........   HTTP 418 TEAPOT
    ▒▒│  ZERO PHP · ZERO WP · ZERO SQL │  |      |]  "Short and stout!"
    ▒▒└────────────────────────────────┘  \      /
                                           `----'
     ♫  Never gonna give you shell,        Never gonna run P-H-P,      ♫
     ♫  Never gonna leave .env around,     and desert you!             ♫

     ┌─ POISONED SCANNER RECEIPT ──────────────────────────────────────┐
     │  Wire Reply : HTTP/1.1 418 I'm a teapot (X-Rickrolled: true)    │
     │  Broadcast  : Unmasked IP immortalized on YouTube Live & VOD    │
     │  Sovereign  : https://sunpug.io  ·  https://mikelev.in/discord  │
     └─────────────────────────────────────────────────────────────────┘
"""
    ai_art = _expand_color_bits_ai(art)
    human_art = _expand_color_bits_human(art)
    return Panel(human_art, title="🫖 HTTP 418 I'm a Teapot -- Script-Kiddie Rickroll", border_style="bright_yellow"), ai_art

# === FIGURATE_RENDER_EXTRUDE_BOTTOM ===
# Add new _figurate_* render functions immediately above this line

FIGURATE_REGISTRY: dict = {
    "white_rabbit": {
        "render": _figurate_white_rabbit,
    },
    "player_piano": {
        "render": _figurate_player_piano,
    },
    "clipboard": {
        "render": _figurate_clipboard,
    },
    "bunny_trail": {
        "render": _figurate_bunny_trail,
    },
    "ai_stack_combo": {
        "render": _figurate_ai_stack_combo,
    },
    "deployment_context": {
        "render": _figurate_deployment_context,
    },
    "honeybot_pipeline": {
        "render": _figurate_honeybot_pipeline,
    },
    "ai_pachinko": {
        "render": _figurate_ai_pachinko,
    },
    "flyball_governor": {
        "render": _figurate_flyball_governor,
    },
    "canal_lock": {
        "render": _figurate_canal_lock,
    },
    "mechanical_man": {
        "render": _figurate_mechanical_man,
    },
    "workspace_tree": {
        "render": _figurate_workspace_tree,
    },
    "forcing_pair": {
        "render": _figurate_forcing_pair,
    },
    "optics_triptych": {
        "render": _figurate_optics_triptych,
    },
    "tittle_drop": {
        "render": _figurate_tittle_drop,
    },
    "rickroll_teapot": {
        "render": _figurate_rickroll_teapot,
    },
    # === FIGURATE_REGISTRY_EXTRUDE_BOTTOM ===
    # Add new registry entries immediately above this line
}

def safe_console_print(*args, **kwargs):
    """🎨 SAFE_CONSOLE: Failover from rich.print to regular print for compatibility"""
    try:
        # Use the explicit console object for robust printing
        console.print(*args, **kwargs)
    except (BlockingIOError, OSError, IOError) as e:
        # 🍎 MAC SPECIFIC: Handle Mac blocking I/O errors gracefully
        import platform
        import sys
        if platform.system() == 'Darwin' and "write could not complete without blocking" in str(e):
            # Mac blocking I/O - silently skip output to prevent cascade failures
            pass
        else:
            # Other I/O errors - log and fall back
            print(f"🎨 SAFE_CONSOLE: Rich output failed ({e}), falling back to simple print", file=sys.stderr)
            try:
                # Convert Rich objects and filter kwargs for fallback
                simple_args = [str(arg) if hasattr(arg, '__rich__') or hasattr(arg, '__rich_console__') else arg for arg in args]
                safe_kwargs = {k: v for k, v in kwargs.items() if k in ['sep', 'end', 'file', 'flush']}
                print(*simple_args, **safe_kwargs, file=sys.stderr)
            except Exception as fallback_error:
                pass  # Silent fallback to prevent error cascades
    except Exception as e:
        # If rich fails (e.g., TypeError for 'style'), fall back gracefully
        import sys
        print(f"🎨 SAFE_CONSOLE: Rich output failed ({e}), falling back to simple print", file=sys.stderr)
        try:
            simple_args = [str(arg) if hasattr(arg, '__rich__') or hasattr(arg, '__rich_console__') else arg for arg in args]
            safe_kwargs = {k: v for k, v in kwargs.items() if k in ['sep', 'end', 'file', 'flush']}
            print(*simple_args, **safe_kwargs, file=sys.stderr)
        except Exception as fallback_error:
            print(f"🎨 SAFE_CONSOLE: Both Rich and simple print failed for: {args}", file=sys.stderr)


def safe_console_capture(console, panel, fallback_text="Rich display content"):
    """🍎 MAC SAFE: Safely capture Rich console output with Mac blocking I/O error handling
    
    Args:
        console: Rich Console instance
        panel: Rich Panel or other renderable object to capture
        fallback_text: Simple text to return if Rich capture fails
        
    Returns:
        str: Captured Rich output or fallback text if capture fails
    """
    try:
        with console.capture() as capture:
            safe_console_print(panel)
        return capture.get()
    except (BlockingIOError, OSError, IOError) as e:
        # 🍎 MAC FALLBACK: Rich console capture failed, return fallback text
        import platform
        mac_info = f" (Mac: {platform.platform()})" if platform.system() == "Darwin" else ""
        
        print(f"🍎 MAC SAFE: Rich console capture failed{mac_info}, using fallback text")
        return f"{fallback_text}\n\nRich console blocked (Error: {e}), using fallback display."

# Color schemes (matching server.py BANNER_COLORS)
BANNER_COLORS = {
    'white_rabbit': 'bright_white',
    'system_diagram': 'bright_green', 
    'figlet_primary': 'bright_blue',
    'figlet_subtitle': 'bright_cyan',
    'chip_narrator': 'bright_yellow',
    'story_moment': 'bright_magenta',
    'server_whisper': 'dim white',
    'ascii_title': 'bright_blue',
    'ascii_subtitle': 'bright_cyan',
    'transparency_banner': 'bright_yellow',
    'status_banner': 'bright_cyan',
    'workshop_ready': 'bright_green',
    'mcp_arsenal': 'bright_blue',
    'plugin_registry_success': 'bright_green'
}

def strip_rich_formatting(text):
    """Remove Rich markup from text for logging"""
    import re
    return re.sub(r'\[/?[^\]]*\]', '', text)

def share_ascii_with_ai(ascii_art, context_message, emoji="🎭"):
    """Share ASCII art with AI assistants via logging"""
    logger.info(f"{emoji} FINDER_TOKEN: ASCII_ART_VISION - {context_message}")
    logger.info(f"{emoji} ASCII_ART_DATA:\n{ascii_art}")

def falling_alice(console_output=True):
    """🍄 FALLING ALICE: Large ASCII art of Alice falling down the rabbit hole"""
    lines = 20
    falling_alice_art = lines * "\n" + r"""[white on default]
                    ___
                   |   |         _____
                   |_  |        /     \
                     \ |       |       \
                     |  \      |       /
                      \  \____ \_      \
                       \      \_/      |
                 ___.   \_            _/
.-,             /    \    |          |
|  \          _/      `--_/           \_
 \  \________/                     /\   \
 |                                /  \_  \
 `-----------,                   |     \  \
             |                  /       \  |
             |                 |         | \
             /                 |         \__|
            /   _              |
           /   / \_             \
           |  /    \__      __--`
          _/ /        \   _/
      ___/  /          \_/
     /     /
     `----`[/white on default]""" + lines * "\n"
    
    # Console output for humans (Rich display)
    if console_output:
        safe_console_print()  # Add spacing
        safe_console_print(Align.center(falling_alice_art))  # No conflicting style parameter
        safe_console_print()  # Add spacing
        logger.info("🍄 FALLING_ALICE_BANNER: Large Alice art displayed")
    
    # 🎭 AI CREATIVE TRANSPARENCY: Let AI assistants experience the whimsical narrative
    share_ascii_with_ai(falling_alice_art, "Falling Alice ASCII Art - 🍄 Narrative moment: Alice tumbles down the rabbit hole of radical transparency!", "🍄")
    return falling_alice_art


FALLING_ALICE_WINDOW_CLASS = "falling_alice_overlay"
FALLING_ALICE_ALACRITTY_OPTIONS = (
    "window.opacity=0.0",
    'window.decorations="None"',
    "colors.draw_bold_text_with_bright_colors=true",
    'colors.primary.background="#000000"',
    'colors.primary.foreground="#ffffff"',
    'colors.primary.bright_foreground="#ffffff"',
    'colors.normal.white="#ffffff"',
    'colors.bright.white="#ffffff"',
)

FALLING_ALICE_PAUSE_RATIO = 3.0

def run_falling_alice_drop(
    passes: int = 3,
    step_delay: float = 0.022,
    max_duration: float = 0.0,
    pause_ratio: float = FALLING_ALICE_PAUSE_RATIO,
) -> int:
    """Animate borderless #ffffff ASCII Alice at a 1:4 duty cycle (1 fall : 3 fall-units clear pause)."""
    import shutil
    import sys
    import time
    raw_art = strip_rich_formatting(falling_alice(console_output=False)).strip("\n")
    sprite = [ln.rstrip() for ln in raw_art.splitlines()]
    cols, rows = shutil.get_terminal_size((76, 42))
    view_h = max(24, rows - 1)
    inner_w = max(16, cols - 2)
    art_w = max((len(ln) for ln in sprite), default=40)
    pad_x = " " * max(1, (inner_w - art_w) // 2)
    frames = 0
    total_passes = max(1, int(passes))
    start_ts = time.monotonic()
    sys.stdout.write("\033[?25l\033[2J\033[H")
    sys.stdout.flush()
    try:
        for pass_idx in range(total_passes):
            pass_t0 = time.monotonic()
            for top_y in range(-len(sprite), view_h + 1):
                if max_duration > 0.0 and (time.monotonic() - start_ts) >= float(max_duration):
                    return frames
                buf = []
                for r in range(view_h):
                    s_idx = r - top_y
                    if 0 <= s_idx < len(sprite) and sprite[s_idx]:
                        art_ln = (pad_x + sprite[s_idx])[:inner_w]
                        buf.append(f"\033[1;97m{art_ln}\033[0m\033[K")
                    else:
                        buf.append("\033[2K")
                sys.stdout.write("\033[?2026h\033[H" + "\n".join(buf) + "\033[?2026l")
                sys.stdout.flush()
                frames += 1
                if step_delay > 0:
                    time.sleep(step_delay)
            fall_sec = max(0.0, time.monotonic() - pass_t0)
            if pause_ratio > 0.0 and step_delay > 0.0 and (pass_idx + 1) < total_passes:
                pause_until = time.monotonic() + (fall_sec * float(pause_ratio))
                while True:
                    now_m = time.monotonic()
                    if max_duration > 0.0 and (now_m - start_ts) >= float(max_duration):
                        return frames
                    rem_p = pause_until - now_m
                    if rem_p <= 0.0:
                        break
                    time.sleep(min(0.05, rem_p))
    finally:
        sys.stdout.write("\033[0m\033[?25h")
        sys.stdout.flush()
    return frames


def dismiss_falling_alice() -> None:
    """Dismiss any active Falling Alice overlay window without touching other Alacritty windows."""
    import subprocess
    subprocess.run(
        ["pkill", "-f", "[f]alling_alice_overlay"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )

def conjure_falling_alice(passes: int = 3, duration: float = 6.5, display: Optional[str] = None, detach: bool = False) -> None:
    """Open a scoped opacity=0.0 borderless #ffffff Alacritty overlay on :10.0 and drop Falling Alice."""
    import os
    import sys
    from pathlib import Path
    if os.environ.get("HONEYBOT_NO_X11") == "1":
        return
    repo_root = Path(__file__).resolve().parents[1].as_posix()
    max_dur = max(1.0, float(duration))
    payload = (
        f"import sys; sys.path.insert(0, {repo_root!r}); "
        "from imports.ascii_displays import run_falling_alice_drop; "
        f"run_falling_alice_drop(passes={int(passes)}, max_duration={max_dur})"
    )
    conjure_window(
        [sys.executable, "-u", "-c", payload],
        duration=max_dur,
        columns=76,
        lines=42,
        cwd=repo_root,
        title="FallingAlice",
        window_class=FALLING_ALICE_WINDOW_CLASS,
        display=display,
        alacritty_options=FALLING_ALICE_ALACRITTY_OPTIONS,
        detach=detach,
    )


TITLED_CARD_PAD_X = 3
TITLED_CARD_OUTER_GUTTER_X = 6


def measure_titled_card(label: str, subtitle: str = "") -> dict:
    """Compute tight, non-wrapping Alacritty geometry for a Figlet + subtitle card."""
    import textwrap
    label_str = str(label or "").replace("\\n", "\n")
    sub_str = str(subtitle or "").replace("\\n", "\n").strip()
    fig_w, fig_h = measure_figlet(label_str, width=160)
    wrap_w = max(68, min(96, fig_w + 10))
    wrapped_sub = "\n".join(
        textwrap.fill(ln, width=wrap_w) if ln.strip() else ""
        for ln in sub_str.splitlines()
    )
    sub_lns = wrapped_sub.splitlines()
    content_w = max(fig_w, max((len(s) for s in sub_lns), default=0))
    panel_w = content_w + 2 + (2 * TITLED_CARD_PAD_X)
    columns = min(156, max(56, panel_w + (2 * TITLED_CARD_OUTER_GUTTER_X)))
    lines = max(15, fig_h + len(sub_lns) + 9)
    return {
        "fig_w": fig_w,
        "fig_h": fig_h,
        "wrapped_sub": wrapped_sub,
        "content_w": content_w,
        "panel_w": panel_w,
        "columns": columns,
        "lines": lines,
        "outer_gutter_x": (columns - panel_w) // 2,
    }


def render_titled_card_hold(label: str, subtitle: str = "", max_hold: float = 60.0, stop_file: str = "") -> None:
    """Render a wide, un-squeezed Figlet banner + centered headline subtitle inside a Rich Panel."""
    import os
    import sys
    import time
    from rich.console import Group
    def _paint(sz) -> None:
        term_w, term_h = max(56, sz.columns), max(14, sz.lines)
        clean_fig = render_centered_figlet(str(label), font="standard", width=max(160, term_w)) or str(label)
        fig_rows = len(clean_fig.splitlines()) or 1
        parts = [Align.center(Text(clean_fig, style="bold bright_cyan", no_wrap=True))]
        if subtitle:
            parts.append(Text(""))
            parts.append(Align.center(Text(str(subtitle).strip(), style="bold bright_white", justify="center")))
        panel = Panel(Group(*parts), border_style="bright_cyan", box=HEAVY, padding=(1, TITLED_CARD_PAD_X), expand=False)
        est_h = fig_rows + (len(str(subtitle).strip().splitlines()) + 1 if subtitle else 0) + 4
        card_console = Console(width=term_w, force_terminal=True, color_system="truecolor")
        sys.stdout.write("\033[?25l\033[2J\033[H" + ("\n" * max(0, (term_h - est_h) // 2)))
        card_console.print(Align.center(panel, width=term_w, pad=False), end="")
        sys.stdout.flush()

    last_sz = _live_terminal_size((94, 20))
    _paint(last_sz)
    deadline = time.time() + max(0.05, float(max_hold))
    while time.time() < deadline and not (stop_file and os.path.exists(stop_file)):
        cur_sz = _live_terminal_size((94, 20))
        if cur_sz != last_sz:
            last_sz = cur_sz
            _paint(last_sz)
        time.sleep(min(0.05, max(0.005, deadline - time.time())))

def format_typewriter_frame(
    lines: list[str],
    typed_counts: list[int],
    inner_w: int,
    title: str = "MIKELEV.IN // LIVE SENSOR",
    cursor_line: int = -1,
    show_cursor: bool = True,
    ansi: bool = True,
) -> str:
    """Render one fixed-geometry WOPR teletype box frame (zero box-size pop from char 0 to N)."""
    def vis_w(s: str) -> int:
        return sum(2 if ord(ch) > 0x1F000 else 1 for ch in s)
    box_in = max(36, int(inner_w), max((vis_w(ln) for ln in lines), default=0) + 2)
    t_lbl = f" [ {title.strip()} ] "
    bar_l = max(1, (box_in + 2 - len(t_lbl)) // 2)
    bar_r = max(1, (box_in + 2) - len(t_lbl) - bar_l)
    c_bdr = "\033[1;96m" if ansi else ""
    c_rst = "\033[0m" if ansi else ""
    out = [f"{c_bdr}╔{'═' * bar_l}{t_lbl}{'═' * bar_r}╗{c_rst}"]
    for idx, ln in enumerate(lines):
        cnt = max(0, min(len(ln), int(typed_counts[idx]) if idx < len(typed_counts) else 0))
        sub = ln[:cnt]
        has_cur = show_cursor and (idx == cursor_line)
        cur_glyph = ("\033[1;92m█\033[0m" if ansi else "█") if has_cur else ""
        pad_n = max(0, box_in - vis_w(sub) - (1 if has_cur else 0))
        if not ansi:
            c_txt = ""
        elif ln.startswith(">"):
            c_txt = "\033[1;92m"
        elif ln.startswith(("►", "$")):
            c_txt = "\033[1;93m"
        else:
            c_txt = "\033[1;97m"
        out.append(f"{c_bdr}║{c_rst} {c_txt}{sub}{c_rst}{cur_glyph}{' ' * pad_n} {c_bdr}║{c_rst}")
    out.append(f"{c_bdr}╚{'═' * (box_in + 2)}╝{c_rst}")
    return "\n".join(out)

def run_typewriter_card(
    message: str,
    hold: float = 9.5,
    char_delay: float = 0.014,
    line_pause: float = 0.10,
    title: str = "MIKELEV.IN // LIVE SENSOR",
    stop_file: str = "",
    restore_cursor: bool = True,
) -> dict:
    """Animate a fixed-box DEC Mode 2026 WOPR teletype greeting with blinking phosphor cursor."""
    import os
    import sys
    import time
    def vis_w(s: str) -> int:
        return sum(2 if ord(ch) > 0x1F000 else 1 for ch in s)
    lines = [ln.strip() for ln in str(message or "").replace("\\n", "\n").splitlines() if ln.strip()] or ["SHALL WE PLAY A GAME?"]
    inner_w = max(42, max(vis_w(ln) for ln in lines) + 2)
    full_counts = [len(ln) for ln in lines]
    if not sys.stdout.isatty():
        settled = format_typewriter_frame(lines, full_counts, inner_w, title=title, cursor_line=len(lines) - 1, show_cursor=False, ansi=False)
        sys.stdout.write(settled + "\n")
        sys.stdout.flush()
        return {"lines": len(lines), "chars": sum(full_counts), "frames": 1}
    sz = _live_terminal_size((inner_w + 8, len(lines) + 4))
    pad_x = " " * max(0, (sz.columns - (inner_w + 4)) // 2)
    pad_top = "\n" * max(0, (sz.lines - (len(lines) + 2)) // 2)
    typed = [0] * len(lines)
    frames = 0
    def _paint(cur_ln: int, cur_on: bool) -> None:
        nonlocal frames
        raw_box = format_typewriter_frame(lines, typed, inner_w, title=title, cursor_line=cur_ln, show_cursor=cur_on, ansi=True)
        body = "\n".join(pad_x + r + "\033[K" for r in raw_box.splitlines())
        sys.stdout.write("\033[?2026h\033[H" + pad_top + body + "\033[?2026l")
        sys.stdout.flush()
        frames += 1
    sys.stdout.write("\033[?25l\033[2J\033[H")
    sys.stdout.flush()
    try:
        _paint(0, True)
        for li, ln in enumerate(lines):
            for ci in range(1, len(ln) + 1):
                if stop_file and os.path.exists(stop_file):
                    return {"lines": len(lines), "chars": sum(typed), "frames": frames}
                typed[li] = ci
                _paint(li, True)
                if char_delay > 0:
                    time.sleep(char_delay)
            if line_pause > 0 and (li + 1) < len(lines):
                time.sleep(line_pause)
        deadline = time.monotonic() + max(0.0, float(hold))
        blink = True
        while time.monotonic() < deadline:
            if stop_file and os.path.exists(stop_file):
                break
            _paint(len(lines) - 1, blink)
            blink = not blink
            time.sleep(min(0.42, max(0.01, deadline - time.monotonic())))
    finally:
        if restore_cursor:
            sys.stdout.write("\033[0m\033[?25h")
            sys.stdout.flush()
    return {"lines": len(lines), "chars": sum(typed), "frames": frames}

SPARK_TICKS = "▁▂▃▄▅▆▇█"


def _coerce_numeric_series(values) -> list[float]:
    """Extract float observations from raw numbers or (day, count) tuples."""
    out = []
    for item in (values or ()):
        val = item[-1] if isinstance(item, (tuple, list)) and item else item
        out.append(float(val or 0.0))
    return out


def compute_ols_velocity(values) -> dict:
    """Compute closed-form Ordinary Least Squares (y = m*x + b) daily velocity slope & R^2."""
    ys = _coerce_numeric_series(values)
    n = len(ys)
    if n == 0:
        return {"n": 0, "slope": 0.0, "intercept": 0.0, "r2": 0.0, "mean": 0.0, "total": 0.0, "latest": 0.0, "arrow": "→"}
    tot = float(sum(ys))
    mean_y = tot / n
    if n < 2:
        return {"n": 1, "slope": 0.0, "intercept": ys[0], "r2": 0.0, "mean": mean_y, "total": tot, "latest": ys[-1], "arrow": "→"}
    mean_x = (n - 1) / 2.0
    sxx = sum((i - mean_x) ** 2 for i in range(n))
    sxy = sum((i - mean_x) * (ys[i] - mean_y) for i in range(n))
    syy = sum((y - mean_y) ** 2 for y in ys)
    slope = (sxy / sxx) if sxx > 0.0 else 0.0
    intercept = mean_y - slope * mean_x
    r2 = max(0.0, min(1.0, (sxy * sxy) / (sxx * syy))) if (sxx > 0.0 and syy > 0.0) else 0.0
    rel = slope / max(1.0, abs(mean_y))
    arrow = "↑" if rel >= 0.20 else ("↗" if rel >= 0.04 else ("↓" if rel <= -0.20 else ("↘" if rel <= -0.04 else "→")))
    return {"n": n, "slope": slope, "intercept": intercept, "r2": r2, "mean": mean_y, "total": tot, "latest": ys[-1], "arrow": arrow}


def render_sparkline(values, width: int = 0) -> str:
    """Render a numeric series as an 8-level Unicode sparkline (▁▂▃▄▅▆▇█) with safe zero floor."""
    ys = _coerce_numeric_series(values)
    if not ys:
        return ""
    if width and int(width) > 0 and len(ys) > int(width):
        w = int(width)
        ys = [
            sum(ys[int(i * len(ys) / w) : max(int(i * len(ys) / w) + 1, int((i + 1) * len(ys) / w))])
            / max(1, max(int(i * len(ys) / w) + 1, int((i + 1) * len(ys) / w)) - int(i * len(ys) / w))
            for i in range(w)
        ]
    lo, hi = min(ys), max(ys)
    if hi <= 0.0 and lo >= 0.0:
        return SPARK_TICKS[0] * len(ys)
    if hi == lo:
        return SPARK_TICKS[3 if hi > 0.0 else 0] * len(ys)
    span = hi - lo
    return "".join(SPARK_TICKS[min(7, max(0, round(((y - lo) / span) * 7)))] for y in ys)


def format_velocity_sparkline(label: str, values, unit: str = "/d", label_w: int = 18) -> str:
    """Format a plain-text aligned sparkline + OLS slope line safe for CLI pipes and HUDs."""
    st = compute_ols_velocity(values)
    spk = render_sparkline(values) or "—"
    return f"{str(label)[:label_w]:<{label_w}s}  {spk}  {st['arrow']} {st['slope']:+.2f}{unit} (tot={int(round(st['total']))}, last={int(round(st['latest']))})"


def render_sparkline_svg(values, width: int = 128, height: int = 28, stroke: str = "#34d399", show_ols: bool = True) -> str:
    """Render a zero-JS inline SVG sparkline with optional dashed OLS regression trendline."""
    ys = _coerce_numeric_series(values)
    w, h = max(32, int(width)), max(14, int(height))
    if not ys:
        return f'<svg class="pipulate-sparkline" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Empty sparkline"></svg>'
    lo, hi = min(0.0, min(ys)), max(ys)
    span = (hi - lo) if hi > lo else 1.0
    n = len(ys)
    pts = [f"{(i * (w - 4) / max(1, n - 1)) + 2:.1f},{(h - 3) - (((y - lo) / span) * (h - 6)):.1f}" for i, y in enumerate(ys)]
    ols_ln = ""
    if show_ols and n >= 2:
        st = compute_ols_velocity(ys)
        y0, y1 = st["intercept"], st["intercept"] + st["slope"] * (n - 1)
        py0 = max(2.0, min(h - 2.0, (h - 3) - (((y0 - lo) / span) * (h - 6))))
        py1 = max(2.0, min(h - 2.0, (h - 3) - (((y1 - lo) / span) * (h - 6))))
        ols_ln = f'<line x1="2.0" y1="{py0:.1f}" x2="{w - 2:.1f}" y2="{py1:.1f}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3,2" />'
    poly = f'<polyline fill="none" stroke="{stroke}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" points="{" ".join(pts)}" />'
    return f'<svg class="pipulate-sparkline" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Sparkline trend">{ols_ln}{poly}</svg>'


def white_rabbit(console_output=True):
    """🐰 WHITE RABBIT: Thin facade returning the unified dual-output figurate bunny."""
    art = figurate("white_rabbit", context="server startup")
    if console_output:
        safe_console_print(art.human)
    return art.ai

def system_diagram(console_output=True):
    """📐 SYSTEM DIAGRAMS: ASCII art system overview"""
    diagram = """[black].[/black][white on default]
               ┌─────────────────────────────┐
               │         Navigation         ◄── Search, Profiles,
               ├───────────────┬─────────────┤    Apps, Settings
               │               │             │
    Workflow, ──►   Main Area  │    Chat     │
    App UI     │   (Pipeline)  │  Interface ◄── LLM Interaction 
               │               │             │
               └─────────────────────────────┘[/white on default]
    """
    
    # Console output for humans (Rich display)
    if console_output:
        style = BANNER_COLORS['system_diagram']
        panel = Panel(
            Align.center(diagram.strip()),
            title=f"[bold {style}]🏗️  Pipulate Architecture[/bold {style}]",
            box=DOUBLE,
            style=style,
            padding=(1, 2)
        )
        safe_console_print(panel)
    
    # 🎭 AI CREATIVE TRANSPARENCY: System architecture for AI understanding
    share_ascii_with_ai(diagram, "System Architecture Diagram - 🏗️ Architecture moment: This shows how Pipulate's UI is organized - Navigation, Main Pipeline Area, and Chat Interface!", "🏗️")
    return diagram

def figlet_banner(text, subtitle=None, font='slant', color=None, box_style=None, console_output=True):
    """🎨 FIGLET BANNERS: Beautiful FIGlet text in Rich panels"""
    from pyfiglet import Figlet
    if color is None:
        color = BANNER_COLORS['figlet_primary']
    if box_style is None:
        box_style = HEAVY  # Default to HEAVY, can be overridden by BANNER_COLORS later
    
    figlet = Figlet(font=font, width=80)
    fig_text = figlet.renderText(str(text))
    
    # Console output for humans (Rich display)
    if console_output:
        if subtitle:
            subtitle_color = BANNER_COLORS['figlet_subtitle']
            content = f"[{color}]{fig_text}[/{color}]\n[{subtitle_color}]{subtitle}[/{subtitle_color}]"
        else:
            content = f"[{color}]{fig_text}[/{color}]"
        
        panel = Panel(
            Align.center(content),
            box=box_style,
            style=color,
            padding=(1, 2)
        )
        safe_console_print(panel)
        logger.info(f"🎨 FIGLET_BANNER: {text} (font: {font})" + (f" - {subtitle}" if subtitle else ""))
    
    # 🎭 AI CREATIVE TRANSPARENCY: Share the figlet art for AI context
    context_msg = f"Figlet Banner ({font} font) - 🎨 Text: '{text}'" + (f" | Subtitle: '{subtitle}'" if subtitle else "")
    share_ascii_with_ai(fig_text, context_msg, "🎨")
    return fig_text

def fig(text, font='slant', color=None, width=200):
    """🎨 CHIP O'THESEUS STORYTELLING: Tasteful FIGlet banners for key server moments"""
    from pyfiglet import Figlet
    if color is None:
        color = BANNER_COLORS['figlet_primary']
    
    figlet = Figlet(font=font, width=width)
    fig_text = figlet.renderText(str(text))
    colored_text = Text(fig_text, style=f'{color} on default')
    safe_console_print(colored_text, style='on default')
    
    # Log ASCII art with backticks for easy grepping
    logger.info(f"🎨 BANNER: {text} (figlet: {font}) | ASCII_DATA:\n```\n{fig_text}\n```")
    return fig_text

def chip_says(message, style=None, prefix="💬 Chip O'Theseus"):
    """🎭 CHIP O'THESEUS NARRATOR: Discrete storytelling moments in the logs"""
    if style is None:
        style = BANNER_COLORS['chip_narrator']
    safe_console_print(f"{prefix}: {message}", style=style)
    logger.info(f"🎭 NARRATOR: {prefix}: {message}")
    return f"{prefix}: {message}"

def story_moment(title, details=None, color=None):
    """📖 STORY MOMENTS: Mark significant server events with tasteful color"""
    if color is None:
        color = BANNER_COLORS['story_moment']
    
    if details:
        safe_console_print(f"📖 {title}", style=f"bold {color}")
        safe_console_print(f"   {details}", style=f"dim {color}")
        logger.info(f"📖 STORY: {title} - {details}")
        return f"{title}: {details}"
    else:
        safe_console_print(f"📖 {title}", style=f"bold {color}")
        logger.info(f"📖 STORY: {title}")
        return title

def server_whisper(message, emoji="🤫"):
    """🤫 SERVER WHISPERS: Subtle behind-the-scenes commentary"""
    style = BANNER_COLORS['server_whisper']
    safe_console_print(f"{emoji} {message}", style=style)
    logger.info(f"🤫 WHISPER: {message}")
    return f"{emoji} {message}"

def ascii_banner(title, subtitle=None, style=None, box_style=None):
    """🎨 ASCII BANNERS: Beautiful framed banners for major sections"""
    if style is None:
        style = BANNER_COLORS['ascii_title']
    if box_style is None:
        box_style = ROUNDED  # Default to ROUNDED
    
    if subtitle:
        subtitle_color = BANNER_COLORS['ascii_subtitle']
        content = f"[bold]{title}[/bold]\n[{subtitle_color}]{subtitle}[/{subtitle_color}]"
    else:
        content = f"[bold]{title}[/bold]"
    
    panel = Panel(
        Align.center(content),
        box=box_style,
        style=style,
        padding=(1, 2)
    )
    safe_console_print(panel)
    logger.info(f"🎨 ASCII_BANNER: {title}" + (f" - {subtitle}" if subtitle else ""))
    
    # Log the banner content with backticks for easy grepping
    clean_content = strip_rich_formatting(content)
    logger.info(f"🎨 ASCII_BANNER_ASCII: {title} banner displayed | ASCII_DATA:\n```\n{clean_content}\n```")
    return content

def section_header(icon, title, description=None, color=None):
    """📋 SECTION HEADERS: Clean section dividers with icons"""
    if color is None:
        color = BANNER_COLORS['ascii_title']
    
    header_text = f"{icon}  {title}"
    if description:
        header_text += f"\n{description}"
        
    separator = "─" * 60
    
    panel = Panel(
        Align.center(f"{header_text}\n{separator}"),
        box=ROUNDED,
        style=color,
        padding=(1, 2)
    )
    safe_console_print(panel)
    
    logger.info(f"📋 SECTION: {icon} {title} - {description or 'No description'}")
    return f"{header_text}\n{separator}"

def radical_transparency_banner(console_output=True):
    """🔍 RADICAL TRANSPARENCY: Beautiful banner explaining the philosophy"""
    transparency_text = """
    ╔══════════════════════════════════════════════════════════════╗
    ║                    RADICAL TRANSPARENCY                      ║
    ║                                                              ║
    ║  Every operation is observable • Every call is logged        ║
    ║  Every state change is tracked • Every error is explained    ║
    ║                                                              ║
    ║  🔍 FINDER_TOKENs guide your debugging journey               ║
    ║  🔧 MCP Tools provide programmatic access to everything      ║
    ║  📊 Pipeline State Inspector reveals workflow internals      ║
    ║  🤖 AI Assistants have complete system visibility            ║
    ║                                                              ║
    ║           "Know EVERYTHING that's happening!"                ║
    ╚══════════════════════════════════════════════════════════════╝
    """
    
    # Console output for humans (Rich display)
    if console_output:
        style = BANNER_COLORS['transparency_banner']
        safe_console_print(transparency_text, style=style)
        logger.info("🔍 RADICAL_TRANSPARENCY_BANNER: Philosophy banner displayed")
    
    # 🎭 AI CREATIVE TRANSPARENCY: The philosophy itself - for AI assistants to experience
    share_ascii_with_ai(transparency_text, "Radical Transparency Banner - 🔍 Philosophy moment: This is the core principle - AI assistants get complete system visibility!", "🔍")
    return transparency_text

def status_banner(mcp_count, plugin_count, env="Development"):
    """📊 STATUS BANNER: Current system status overview"""
    # Use centralized colors
    primary_color = BANNER_COLORS['status_banner']
    server_color = BANNER_COLORS['workshop_ready']
    mcp_color = BANNER_COLORS['mcp_arsenal']
    plugin_color = BANNER_COLORS['plugin_registry_success']
    env_color = BANNER_COLORS['white_rabbit']
    transparency_color = BANNER_COLORS['transparency_banner']
    
    status_content = f"""
[bold white]🚀 PIPULATE STATUS[/bold white]
[dim white]Local First AI-Readiness Software[/dim white]

[white]🌐 Server:[/white] [{server_color}]http://localhost:5001[/{server_color}]
[white]🔧 MCP Tools:[/white] [{mcp_color}]{mcp_count} active[/{mcp_color}]
[white]📦 Plugins:[/white] [{plugin_color}]{plugin_count} registered[/{plugin_color}]
[white]🏡 Environment:[/white] [{env_color}]{env}[/{env_color}]
[white]🔍 Transparency:[/white] [{transparency_color}]Full visibility enabled[/{transparency_color}]
    """
    
    panel = Panel(
        status_content.strip(),
        title=f"[bold {primary_color}]⚡ System Status[/bold {primary_color}]",
        box=DOUBLE,
        style=primary_color,
        padding=(1, 2)
    )
    safe_console_print(panel)
    logger.info(f"📊 STATUS_BANNER: MCP:{mcp_count}, Plugins:{plugin_count}, Env:{env}")
    
    # Log the status content with backticks for easy grepping
    clean_content = strip_rich_formatting(status_content.strip())
    logger.info(f"📊 STATUS_BANNER_ASCII: Status banner displayed | ASCII_DATA:\n```\n{clean_content}\n```")
    return status_content

def reading_legend():
    """📖 LOG READING LEGEND: Educational guide for understanding Pipulate logs
    
    Returns the complete log legend content with Rich formatting.
    This helps users understand emojis, log format, and search techniques.
    
    Returns:
        str: Rich-formatted legend content for display in panels
    """
    legend_content = """[dim white]Reading Pipulate Logs - Quick Reference:[/dim white]

[bold bright_white]Log Format:[/bold bright_white] [dim white]TIME | LEVEL | MODULE | MESSAGE[/dim white]
[bright_white]Example:[/bright_white] [dim white]14:20:03 | INFO | __main__ | [🌐 NETWORK] GET /simon_mcp | ID: 6aac3fe0[/dim white]

[bold bright_white]Common Emojis & Meanings:[/bold bright_white]
🚀 [dim white]STARTUP[/dim white]      - Server initialization and startup events
🌐 [dim white]NETWORK[/dim white]      - HTTP requests, API calls, web traffic
🔄 [dim white]PIPELINE[/dim white]     - Workflow execution and step processing
💾 [dim white]DATABASE[/dim white]     - Data storage operations and queries            
👤 [dim white]PROFILE[/dim white]      - User profile and authentication events         
🔌 [dim white]PLUGIN[/dim white]       - Plugin loading and workflow registration       
💬 [dim white]CHAT[/dim white]         - LLM interactions and AI conversations             
🎭 [dim white]AI_CREATIVE[/dim white]  - ASCII art and AI-specific logging (logs only)     [dim white]You're speaking[/dim white]                                    
🔍 [dim white]FINDER_TOKEN[/dim white] - Searchable debug markers for AI assistants        [dim white]  my language! [/dim white] 
🔧 [dim white]MCP_TOOLS[/dim white]    - Model Context Protocol tool operations            [white on default]    ,[/white on default][dim white]       O[/dim white]
🌍 [dim white]BROWSER[/dim white]      - Browser automation and Selenium operations        [white on default]    \\\\  .[/white on default][dim white]  O[/dim white]
🎯 [dim white]SUCCESS[/dim white]      - Completion markers and achievements               [white on default]    |\\\\/|[/white on default][dim white] o[/dim white]  
🏷️  [dim white]CONFIG[/dim white]       - System configuration and tagging                  [white on default]    / " '\\    [/white on default] 
🗄️  [dim white]DB_CONFIG[/dim white]    - Database configuration events                     [white on default]   . .   .     [/white on default] 
🤖 [dim white]LLM[/dim white]          - Local language model operations                    [white on default] /    ) |     [/white on default] 
📁 [dim white]FILES[/dim white]        - File and directory operations                      [white on default]'  _.'  |    [/white on default] 
🧹 [dim white]CLEANUP[/dim white]      - Housekeeping and maintenance                       [white on default]'-'/     \\   [/white on default]                     
✨ [dim white]FRESH[/dim white]        - New state creation and refresh
🍞 [dim white]BREADCRUMBS[/dim white]  - AI discovery guidance (AI_BREADCRUMB_01-04)
📸 [dim white]CAPTURE[/dim white]      - Screenshots and visual state
📝 [dim white]INPUT[/dim white]        - Form inputs and user data entry
📤 [dim white]UPLOAD[/dim white]       - File upload operations
✅ [dim white]COMPLETE[/dim white]     - Task completion and success
⚠️  [dim white]WARNING[/dim white]      - Important notices and potential issues
❌ [dim white]ERROR[/dim white]        - System errors and failures

[bold bright_white]Pro Tips:[/bold bright_white]
• [dim white]Use grep with emojis:[/dim white] [bright_white]grep "🌐" logs/server.log[/bright_white]
• [dim white]Find specific events:[/dim white] [bright_white]grep "FINDER_TOKEN" logs/server.log[/bright_white]
• [dim white]Follow live logs:[/dim white] [bright_white]tail -f logs/server.log[/bright_white]
• [dim white]AI breadcrumbs:[/dim white] [bright_white]grep "AI_BREADCRUMB" logs/server.log[/bright_white]
• [dim white]MCP tool calls:[/dim white] [bright_white]grep "MCP_.*_START" logs/server.log[/bright_white]"""
    
    legend_panel = Panel(
        legend_content,
        title="📖 [bold bright_blue]Log Reading Guide[/bold bright_blue]",
        subtitle="[dim]Understanding what you're seeing in the logs[/dim]",
        style="bright_blue",
        padding=(1, 2)
    )
    logger.info("🔧 LEGEND_MARKER_5: About to print legend_panel with Rich")
    console.print(legend_panel)
    logger.info("🔧 LEGEND_MARKER_6: legend_panel printed to console")

    # 🎭 AI CREATIVE TRANSPARENCY: Share the log legend with AI assistants
    logger.info("🔧 LEGEND_MARKER_7: About to call aa.share_ascii_with_ai")
    share_ascii_with_ai(legend_content, "Log Reading Guide - 📖 Educational moment: This legend explains Pipulate's log format and emoji system for new users!", "📖")
    logger.info("🔧 LEGEND_MARKER_8: aa.share_ascii_with_ai completed")
    return legend_content 


def ai_breadcrumb_summary(tool_count: int) -> str:
    """🍞 AI BREADCRUMB SUMMARY: Consolidate all AI discovery messages into compact format"""
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    
    console = Console(width=100)
    
    # 🧠 AI Capabilities Overview
    capabilities_table = Table(title="🧠 AI Capabilities Discovered", show_header=True, header_style="bold bright_magenta")
    capabilities_table.add_column("Capability", style="cyan", width=25)
    capabilities_table.add_column("Status", style="green", width=15)
    capabilities_table.add_column("Description", style="white", width=40)
    
    capabilities_table.add_row("🔧 MCP Tools", "✅ Active", f"{tool_count} programmatic tools ready")
    capabilities_table.add_row("👁️  Browser Eyes", "✅ Ready", "Screenshot + DOM analysis")
    capabilities_table.add_row("🤲 Browser Hands", "✅ Ready", "Selenium automation control")
    capabilities_table.add_row("🎭 Session Hijack", "✅ Ready", "Complete workflow capture")
    capabilities_table.add_row("🧠 Persistent Memory", "✅ Active", "Keychain across restarts")
    capabilities_table.add_row("📚 Documentation", "✅ Complete", "14 comprehensive guides")
    
    # Create compact panel
    panel = Panel(
        capabilities_table,
        title="🍞 AI Discovery Complete",
        subtitle="Zero uncertainty • 100% automation success rate",
        border_style="bright_magenta",
        padding=(0, 2)
    )
    
    # 🍎 MAC SAFE: Capture the rendered output with Mac error handling  
    fallback = """🚨 AI ASSISTANT GUIDELINES

⚠️ ESSENTIAL KNOWLEDGE FOR 100% SUCCESS RATE:
• Python Path Issue: NEVER use 'python' - ALWAYS use '.venv/bin/python'
• Golden Path: cd pipulate && .venv/bin/python cli.py call <tool_name> works everywhere
• Working Directory: MCP tools require 'cd pipulate' first - never run from workspace root
• Browser Evidence: Check browser_cache/looking_at/ FIRST, system internals second

Essential knowledge for 100% success rate"""

    return safe_console_capture(console, panel, fallback)


def startup_environment_warnings() -> str:
    """⚠️  STARTUP WARNINGS: Critical environment setup messages for AI assistants"""
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    
    console = Console(width=110)
    
    # ⚠️ Critical Warnings Table
    warnings_table = Table(title="⚠️ Critical Environment Notes", show_header=True, header_style="bold bright_red")
    warnings_table.add_column("Issue", style="red", width=25)
    warnings_table.add_column("Solution", style="yellow", width=60)
    
    warnings_table.add_row(
        "🐍 Python Path Issue", 
        "NEVER use 'python' - ALWAYS use '.venv/bin/python' (even with .venv in prompt!)"
    )
    warnings_table.add_row(
        "🔗 Golden Path", 
        "cd pipulate && .venv/bin/python cli.py call <tool_name> works everywhere"
    )
    warnings_table.add_row(
        "📁 Working Directory", 
        "MCP tools require 'cd pipulate' first - never run from workspace root"
    )
    warnings_table.add_row(
        "🎯 Browser Evidence", 
        "Check browser_cache/looking_at/ FIRST, system internals second"
    )
    
    # Create warning panel
    panel = Panel(
        warnings_table,
        title="🚨 AI Assistant Guidelines",
        subtitle="Essential knowledge for 100% success rate",
        border_style="bright_red",
        padding=(0, 2)
    )
    
    # 🍎 MAC SAFE: Capture the rendered output with Mac error handling  
    fallback = f"""🍞 AI DISCOVERY COMPLETE

🧠 AI CAPABILITIES DISCOVERED:
✅ Browser Eyes: Screenshot + DOM analysis
✅ Browser Hands: Selenium automation control  
✅ Session Hijack: Complete workflow capture
✅ Persistent Memory: Keychain across restarts
✅ Documentation: 14 comprehensive guides

Zero uncertainty • 100% automation success rate"""
    
    return safe_console_capture(console, panel, fallback) 

def startup_summary_table(
    apps_discovered: int, 
    apps_registered: int, 
    mcp_tools_count: int, 
    app_name: str = "Pipulate",
    environment: str = "Development"
) -> str:
    """🚀 STARTUP SUMMARY: Create organized Rich table for system startup status
    
    Consolidates verbose startup messages into scannable format for humans
    while preserving all FINDER_TOKEN information for AI assistants.
    """
    from rich.columns import Columns
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    
    console = Console(width=120)
    
    # 📊 System Status Table
    status_table = Table(title="🚀 System Status", show_header=True, header_style="bold bright_blue")
    status_table.add_column("Component", style="cyan", width=20)
    status_table.add_column("Status", style="green", width=15)
    status_table.add_column("Details", style="white", width=40)
    
    status_table.add_row("🏷️  App Name", "✅ Active", app_name)
    status_table.add_row("🌍 Environment", "✅ Active", environment)
    status_table.add_row("📦 Plugins", "✅ Loaded", f"{apps_registered}/{apps_discovered} registered")
    status_table.add_row("🔧 MCP Tools", "✅ Ready", f"{mcp_tools_count} tools available")
    status_table.add_row("🧠 AI Memory", "✅ Active", "Keychain persistence enabled")
    status_table.add_row("🌐 Browser Eyes", "✅ Ready", "Session hijacking capability")
    
    # 🎯 Quick Commands Table  
    commands_table = Table(title="🎯 AI Quick Commands", show_header=True, header_style="bold bright_yellow")
    commands_table.add_column("Purpose", style="cyan", width=25)
    commands_table.add_column("Command", style="green", width=50)
    
    commands_table.add_row("🔍 System State", ".venv/bin/python cli.py call pipeline_state_inspector")
    commands_table.add_row("📖 Log Analysis", ".venv/bin/python cli.py call local_llm_grep_logs --search_term FINDER_TOKEN")
    commands_table.add_row("👁️  Browser Scrape", ".venv/bin/python cli.py call browser_scrape_page --url http://localhost:5001")
    commands_table.add_row("🎭 Session Hijack", ".venv/bin/python -c \"import asyncio; from tools.mcp_tools import execute_complete_session_hijacking; asyncio.run(execute_complete_session_hijacking({}))\"")
    commands_table.add_row("🧠 AI Discovery", ".venv/bin/python -c \"from tools.mcp_tools import ai_self_discovery_assistant; import asyncio; asyncio.run(ai_self_discovery_assistant({'discovery_type': 'capabilities'}))\"")
    
    # Render both tables side by side
    columns = Columns([status_table, commands_table], equal=True, expand=True)
    
    # Create panel with consolidated summary
    panel = Panel(
        columns,
        title="🚀 Pipulate Startup Complete",
        subtitle="All systems operational • Ready for AI workflows",
        border_style="bright_green",
        padding=(1, 2)
    )
    
    # 🍎 MAC SAFE: Capture the rendered output with fallback for Mac blocking I/O errors
    try:
        with console.capture() as capture:
            safe_console_print(panel)
        return capture.get()
    except (BlockingIOError, OSError, IOError) as e:
        # 🍎 MAC FALLBACK: Rich console capture failed, return simple text summary
        import platform
        mac_info = f" (Mac: {platform.platform()})" if platform.system() == "Darwin" else ""
        
        fallback_summary = f"""
🚀 PIPULATE STARTUP COMPLETE{mac_info}

📊 SYSTEM STATUS:
✅ App: {app_name} 
✅ Environment: {environment}
✅ Plugins: {apps_registered}/{apps_discovered} registered
✅ MCP Tools: {mcp_tools_count} tools available
✅ AI Memory: Keychain persistence enabled
✅ Browser Eyes: Session hijacking capability

🎯 QUICK COMMANDS:
• System State: .venv/bin/python cli.py call pipeline_state_inspector
• Log Analysis: .venv/bin/python cli.py call local_llm_grep_logs --search_term FINDER_TOKEN
• Browser Scrape: .venv/bin/python cli.py call browser_scrape_page --url http://localhost:5001

All systems operational • Ready for AI workflows
Rich console blocked on Mac (Error: {e}), using fallback display.
"""
        print("🍎 MAC SAFE: Rich console capture failed, using fallback text summary")
        return fallback_summary.strip()





#     _    ____   ____ ___ ___      _    ____ _____   ____  _                                             _  
#    / \  / ___| / ___|_ _|_ _|    / \  |  _ \_   _| |  _ \| | __ _ _   _  __ _ _ __ ___  _   _ _ __   __| | 
#   / _ \ \___ \| |    | | | |    / _ \ | |_) || |   | |_) | |/ _` | | | |/ _` | '__/ _ \| | | | '_ \ / _` | 
#  / ___ \ ___) | |___ | | | |   / ___ \|  _ < | |   |  __/| | (_| | |_| | (_| | | | (_) | |_| | | | | (_| | 
# /_/   \_\____/ \____|___|___| /_/   \_\_| \_\|_|   |_|   |_|\__,_|\__, |\__, |_|  \___/ \__,_|_| |_|\__,_| 
#                                                                   |___/ |___/                              
# 
# > **Note**: This was done blind panel-style. Is that the right terminology? I
# > gave the prompt above to each of the frontier LLMs on pretty high-level models
# > under paid logins. It's not the best-available models in every case (Opus Low
# > versus Opus High and Gemini Flash versus Gemini Thinking). But I think it's a
# > pretty good representation. This is for the collecting opinions in parallel.
# 
# ```text
#    PARALLEL FAN-OUT (the "map" -- genuinely automatic)
#    ════════════════════════════════════════════════
# 
#               ┌──► [Gemini]  ──► answer ──┐     several
#       Prompt ─┼──► [ChatGPT] ──► answer ──┼──► different
#               └──► [Claude]  ──► answer ──┘     answers
#                           │
#                           ▼
#    SERIAL PIPE (the "reduce" -- manual, accumulating)
#    ════════════════════════════════════════════════
# 
#    [independent blind responses] ──► [human feedback] ──► [next] ──► …
#         history grows, context accumulates, human directs
# ```

# ```text
#    PARALLEL FAN-OUT (the "map" — genuinely automatic)
#    ════════════════════════════════════════════════
#
#               ┌──► [LLM 1] ──► answer ──┐     several
#       Prompt ─┼──► [LLM 2] ──► answer ──┼──► different
#               └──► [LLM 3] ──► answer ──┘     answers
#                           │
#                           ▼
#    SERIAL PIPE (the "reduce" — manual, accumulating)
#    ════════════════════════════════════════════════
#
#    [independent blind responses] ──► [human feedback] ──► [next] ──► …
#         history grows, context accumulates, human directs
# ```

#   /run/current-system/sw/bin (NixOS Immutable Store)
#          / \
#         /   \     ╔═══════════════════════════════════════════╗
#    ◄───┼─────┼───►║   THE EUNUCHS pkill-ABLE PENTAGRAM        ║
#       / \   / \   ║   • Zero-Agent Airlock (stream.py)        ║
#      /   \ /   \  ║   • Deterministic Piper VITS Player Piano ║
#     ▼─────▼─────▼ ║   • SIGTERM -> Figlet Card -> Watchdog    ║
#    pkill  |  flock╚═══════════════════════════════════════════╝
