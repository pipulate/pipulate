#!/usr/bin/env python3
"""
patch.py

The Human Actuated AI Editor (AI-EDIT METHOD), or "How AI tool-calls the Human."
Reads a raw LLM response from stdin, extracts the SEARCH/REPLACE blocks,
and performs a deterministic string replacement patch on the target file.

"""

import sys
import re
import os
import subprocess

# PROTOCOL MARKER AIRLOCK -- the guard the 2026-07-26 player-piano.js incident
# called for. apply.py speaks a grammar of bare delimiters: [[[SEARCH]]],
# [[[DIVIDER]]], [[[REPLACE]]], [[[WRITE_FILE]]], [[[END_WRITE_FILE]]] (with 3-5
# bracket tolerance and {{{ }}} variants, mirroring the parser regexes below).
# When a malformed edit leaks one of those delimiters into a target file, the
# file is corrupted in the parser's own language and nothing downstream shouts.
# This regex is deliberately LINE-ANCHORED to a *bare* delimiter -- a line that is
# nothing but the marker -- because that is what debris looks like and what real
# source never is. apply.py, prompt.md, and prompt_foo.py mention the markers
# inline, backticked, or inside regex source, so this guard never blocks the
# tool from editing itself; the allowlist is belt-and-suspenders for docs that
# legitimately show a bare marker inside a fenced example.
_RESIDUAL_MARKER_RE = re.compile(
    r'^[ \t]*[\[{]{3,5}(?:SEARCH|DIVIDER|REPLACE|WRITE_FILE|END_WRITE_FILE)[\]}]{3,5}[ \t]*$'
)

# Basenames permitted to carry bare markers (they define or document the grammar).
PROTOCOL_GRAMMAR_FILES = frozenset({
    'apply.py', 'prompt.md', 'prompt_foo.py', 'AGENTS.md', 'README.md',
})
# AUTOLINK CONTAMINATION AIRLOCK (banked 2026-07-31, render-gap conviction).
# WITNESSED 2026-08-21 (tests/test_apply_airlock.py, 7/7 pass): surgical arm
# (positive + negative), WRITE_FILE arm (positive + creation-refusal +
# overwrite-refusal), both regex alternatives, and .md exemption all green.
# A chat renderer between the compiler and the model wraps BARE www-prefixed
# hosts in markdown link syntax. The model quotes the rendered form into a
# REPLACE block, and this tool -- being a faithful actuator -- writes the
# contamination into the file for real. The exact-match interlock catches
# contaminated READS (the SEARCH stops matching, which is exactly what
# happened to configuration.nix); nothing caught contaminated WRITES.
#
# THE SIGNATURE IS SELF-REFERENTIAL, and that is what makes it safe to enforce:
# the link TEXT equals the link TARGET minus its scheme. That is what
# autolinking produces and what a human essentially never types on purpose, so
# this cannot become the kind of always-firing guard that gets deleted. Same
# design philosophy as SECRET_TRIPWIRES: demand the exact shape, not the topic.
# .md targets are exempt -- a markdown document may legitimately carry one.
_BARE_HOST_URL_PAT = (
    r'(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}'
    r'(?::\d{2,5})?(?:[/?#][^\]\s]*)?'
)
_AUTOLINK_CONTAMINATION_RE = re.compile(
    rf'\[((?:www\.[^\]\s]+|{_BARE_HOST_URL_PAT}))\]\(https?://\1/?\)'
    r'|\[(https?://[^\]\s]+)\]\(\2/?\)',
    re.IGNORECASE,
)
def _autolink_contamination(text: str):
    """Return (lineno, line) for every self-referential markdown autolink."""
    return [(i, line) for i, line in enumerate(text.split('\n'), start=1)
            if _AUTOLINK_CONTAMINATION_RE.search(line)]


def _unwrap_autolinks(text: str) -> str:
    """Restore bare www. or scheme-prefixed URLs from chat-renderer self-referential autolinks."""
    return _AUTOLINK_CONTAMINATION_RE.sub(lambda m: m.group(1) or m.group(2), text)

def _residual_marker_lines(text: str):
    """Return (lineno, line) for every bare protocol delimiter left in text."""
    return [(i, line) for i, line in enumerate(text.split('\n'), start=1)
            if _RESIDUAL_MARKER_RE.match(line)]

# THE ACTUATOR IS NOT THE LEDGER (convicted 2026-09-26, commit 7dd5d832: a
# one-ride receipt banked into this file because this file is always in
# context, so a patch here was known to land). This file rides the fixed
# tail of EVERY compile, so a comment line here is read on every turn about
# every other project, forever. Receipts, convictions and rules belong in
# foo_files.py, where forget graduates them to GLOSSARY.md. THE GATE: a
# patch to this file that adds comment lines and changes no code is
# refused, on both arms. Cutting comments is always allowed. A comment that
# explains a mechanism rides in the same car as the mechanism's code.
SELF_BASENAME = 'apply.py'

def _prose_only_growth(old: str, new: str) -> bool:
    """True when new differs from old only by added comment lines (blank
    lines ride free). Compared as whole-line multisets, so a mid-line anchor
    is judged by the line it leaves, not by the fragment it quoted."""
    from collections import Counter
    old_lines, new_lines = old.split('\n'), new.split('\n')
    added = list((Counter(new_lines) - Counter(old_lines)).elements())
    removed = list((Counter(old_lines) - Counter(new_lines)).elements())
    def prose(line):
        return not line.strip() or line.lstrip().startswith('#')
    return (any(line.lstrip().startswith('#') for line in added)
            and all(prose(line) for line in added)
            and all(prose(line) for line in removed))

def _refuse_prose_growth(filename: str, verb: str) -> None:
    print(f"❌ Error: {verb} '{filename}' aborted. The patch adds comment lines and changes no code.")
    print("    apply.py rides the fixed tail of every compile. A receipt, a conviction or a rule")
    print("    goes in foo_files.py (a TODO line, a rule body, or a '# §' key) and graduates to")
    print("    GLOSSARY.md by forget. A comment rides here only beside the code it explains,")
    print("    in the car that changes that code. Nothing was written.")

# BLANK-LINE GAP FINDER (convicted 2026-09-05, two blocks in one train, and
# the cause re-attributed the same day). EMPTY lines vanish between the
# compiler and the model while whitespace-only lines survive. The compiler is
# ACQUITTED by receipt: prompt_foo.py reads bodies raw, joins sections with
# double newlines, and carries no newline-run collapse (an rg for one read
# nothing), so the loss is in TRANSPORT, the paste into a chat window, the
# same class the render canary exists to catch. A model copying what it is
# told is raw source therefore cannot tell an absent blank from a hidden one,
# THE DISCRIMINATION QUESTION failing inside the payload itself. A SEARCH that
# spans a hidden blank fails the exact-match interlock, and the nearest-window
# scorer below then points rows off, because it rewards the longest SHIFTED
# run rather than the cause. This helper re-runs the search with every blank
# dropped from both sides and returns the file spans that match. It NEVER
# writes: the interlock stays exact, and the caller only prints the span so
# the repair is a paste. Nothing in the compiler can restore what the
# transport drops; the cure is on the model's side (anchor on single lines or
# blank-free spans, per checklist item 6) and on this side (the receipt).
# ZERO-SPAN SILENCE, DISCHARGED (convicted 2026-09-05, landed 2026-09-06).
# When this helper found ZERO spans the branch printed nothing, and the
# nearest-window report below showed only the block's FIRST line -- which, in
# the refusal that convicted it, MATCHED. A block differing by one character
# on line 13 therefore produced a receipt naming no line at all, and the
# repair happened by hand in vim. The FIRST DIVERGENCE block further down now
# walks the aligned pair forward and names the first differing line with both
# sides repr'd. Witnessed by straddle: a four-line SEARCH differing only on
# line 3, run against a throwaway file before and after, named nothing before
# and named line 3 after, with the file unchanged in both worlds.
def _normalize_line_ws(line: str) -> str:
    """Strip trailing spaces/tabs and collapse 2+ spaces before inline '#' comments,
    while preserving exact leading indentation."""
    stripped = line.rstrip(' \t')
    if not stripped:
        return ''
    indent_len = len(stripped) - len(stripped.lstrip(' \t'))
    indent = stripped[:indent_len]
    body = re.sub(r' {2,}#', ' #', stripped[indent_len:])
    return indent + body


def _rstrip_line_spans(content: str, search_block: str):
    """Return (char_start, char_end) spans in content where search_block matches
    line-for-line under _normalize_line_ws (exact leading indent + line count)."""
    s_lines = [_normalize_line_ws(ln) for ln in search_block.split('\n')]
    if not s_lines:
        return []
    c_lines = content.split('\n')
    n_s, n_c = len(s_lines), len(c_lines)
    if n_s > n_c:
        return []
    c_norm = [_normalize_line_ws(ln) for ln in c_lines]
    offsets = []
    pos = 0
    for ln in c_lines:
        offsets.append(pos)
        pos += len(ln) + 1
    spans = []
    for i in range(n_c - n_s + 1):
        if c_norm[i:i + n_s] == s_lines:
            start_char = offsets[i]
            end_char = offsets[i + n_s - 1] + len(c_lines[i + n_s - 1])
            spans.append((start_char, end_char))
    return spans


_MD_LIST_ITEM_RE = re.compile(r'^([ \t]+)([-*+]|\d+[.)])([ \t]+\S.*)$')
_MD_FENCE_OPEN_RE = re.compile(r'^[ \t]{0,3}(`{3,}|~{3,})(.*)$')


def _normalize_md_list_ws(line: str) -> str:
    """Normalize trailing whitespace and collapse 1+ leading spaces/tabs on indented Markdown list items."""
    norm = _normalize_line_ws(line)
    m = _MD_LIST_ITEM_RE.match(norm)
    if not m:
        return norm
    return f"\x00MD_LIST\x00{m.group(2)} {m.group(3).lstrip(' \t')}"


def _md_unfenced_mask(lines) -> list[bool]:
    """Return True for Markdown lines outside CommonMark fenced code blocks."""
    mask, in_f, f_ch, f_len = [], False, '', 0
    for ln in lines:
        s = ln.rstrip('\r\n')
        if not in_f:
            m = _MD_FENCE_OPEN_RE.match(s)
            if m and (m.group(1)[0] != '`' or '`' not in m.group(2)):
                mask.append(False)
                in_f, f_ch, f_len = True, m.group(1)[0], len(m.group(1))
                continue
            mask.append(True)
        else:
            mask.append(False)
            if re.match(rf'^[ \t]{{0,3}}{re.escape(f_ch)}{{{f_len},}}[ \t]*$', s):
                in_f, f_ch, f_len = False, '', 0
    return mask


def _md_list_indent_spans(content: str, search_block: str):
    """Return (char_start, char_end) spans in Markdown content where search_block matches
    when unfenced indented list-item leading spaces collapsed in browser paste."""
    s_raw = search_block.split('\n')
    if not s_raw:
        return []
    c_lines = content.split('\n')
    n_s, n_c = len(s_raw), len(c_lines)
    if n_s > n_c:
        return []
    c_unfenced = _md_unfenced_mask(c_lines)
    c_strict = [_normalize_line_ws(ln) for ln in c_lines]
    c_md = [_normalize_md_list_ws(ln) if ok else st for ln, st, ok in zip(c_lines, c_strict, c_unfenced)]
    s_strict = [_normalize_line_ws(ln) for ln in s_raw]
    s_md = [_normalize_md_list_ws(ln) for ln in s_raw]
    offsets, pos = [], 0
    for ln in c_lines:
        offsets.append(pos)
        pos += len(ln) + 1
    return [
        (offsets[i], offsets[i + n_s - 1] + len(c_lines[i + n_s - 1]))
        for i in range(n_c - n_s + 1)
        if all((c_md[i + j] == s_md[j]) if c_unfenced[i + j] else (c_strict[i + j] == s_strict[j]) for j in range(n_s))
    ]


def _blank_gap_spans(content: str, search_block: str):
    """0-based inclusive (start, end) spans of content matching search_block
    once every empty or whitespace-only line is dropped from both sides."""
    search_lines = [line for line in search_block.split('\n') if line.strip()]
    if not search_lines:
        return []
    kept = [(i, line) for i, line in enumerate(content.split('\n')) if line.strip()]
    width = len(search_lines)
    spans = []
    for k in range(len(kept) - width + 1):
        if all(kept[k + j][1] == search_lines[j] for j in range(width)):
            spans.append((kept[k][0], kept[k + width - 1][0]))
    return spans

# THE INVISIBLE WRITE (convicted 2026-10-02, the INVISIBLE WRITE ride): this
# tool wrote trails into Workshop/personal/, a plain folder the top-level
# .gitignore hides, and printed CREATED and OVERWROTE while d had nothing to
# show and m nothing to commit. A tier is a repo of its own, cloned to
# ~/repos/<tier> and linked into Workshop/, where every write is a diff. So
# a target that git ignores in the repo holding it is refused on both arms,
# judged on its real path: a write through a linked tier is judged by the
# tier's own repo. A tracked file is never ignored (git applies ignore rules
# to untracked paths only), and a path in no repo, or a machine without git,
# passes as before.
def _invisible_to_git(filename: str):
    """The root of the repo that holds filename and ignores it, else None."""
    real = os.path.realpath(filename)
    folder = os.path.dirname(real)
    while not os.path.isdir(folder):
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
    try:
        top = subprocess.run(['git', '-C', folder, 'rev-parse', '--show-toplevel'],
                             capture_output=True, text=True, timeout=10)
        if top.returncode != 0:
            return None
        root = top.stdout.strip()
        check = subprocess.run(['git', '-C', root, 'check-ignore', '-q', '--',
                                os.path.relpath(real, root)],
                               capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return root if check.returncode == 0 else None

def _refuse_invisible_write(filename: str, root: str, verb: str) -> None:
    print(f"❌ Error: {verb} '{filename}' aborted. Git ignores this path in {root},")
    print("    the repo that holds it, so the write would leave no diff for d and nothing")
    print("    for a commit to record. A tier is its own repo: clone it to ~/repos/<tier>")
    print("    and link it into Workshop/ first. Nothing was written.")


CHISEL_STRIKE_MAX_FILES = 5
CHISEL_STRIKE_MAX_BLOCKS = 12
CHISEL_STRIKE_MAX_PATCH_LINES = 220
CHISEL_STRIKE_AIM_PATCH_LINES = 120


def _format_car_meter(n_files: int, n_blocks: int, n_lines: int) -> str:
    """Format a compact per-car size receipt against soft aim (120) and hard cap (220)."""
    aim_s = (
        f"aim <= {CHISEL_STRIKE_AIM_PATCH_LINES}/car"
        if n_lines <= CHISEL_STRIKE_AIM_PATCH_LINES
        else f"over {CHISEL_STRIKE_AIM_PATCH_LINES}-line aim; prefer separate Car 3a/3b fences"
    )
    return (
        f"{n_files}/{CHISEL_STRIKE_MAX_FILES} file(s), "
        f"{n_blocks}/{CHISEL_STRIKE_MAX_BLOCKS} block(s), "
        f"{n_lines}/{CHISEL_STRIKE_MAX_PATCH_LINES} line(s) ({aim_s})"
    )


def _needs_git_add(filename: str) -> bool:
    """True when filename sits inside a git worktree but is not yet tracked in git's index."""
    real = os.path.realpath(filename)
    folder = os.path.dirname(real)
    if not os.path.isdir(folder):
        return False
    try:
        top = subprocess.run(
            ['git', '-C', folder, 'rev-parse', '--show-toplevel'],
            capture_output=True, text=True, timeout=5,
        )
        if top.returncode != 0:
            return False
        root = top.stdout.strip()
        tracked = subprocess.run(
            ['git', '-C', root, 'ls-files', '--error-unmatch', '--', os.path.relpath(real, root)],
            capture_output=True, text=True, timeout=5,
        )
        return tracked.returncode != 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def _git_toplevel(path: str) -> str | None:
    """Return the canonical git worktree root containing path, else None."""
    real = os.path.realpath(path)
    folder = real if os.path.isdir(real) else os.path.dirname(real)
    if not os.path.isdir(folder):
        return None
    try:
        top = subprocess.run(
            ['git', '-C', folder, 'rev-parse', '--show-toplevel'],
            capture_output=True, text=True, timeout=5,
        )
        return os.path.realpath(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _external_git_roots(touched_files, cwd_path: str | None = None) -> list[str]:
    """Sorted git roots among touched_files that differ from cwd's git root."""
    here_root = _git_toplevel(cwd_path or os.getcwd())
    ext = {r for f in touched_files for r in (_git_toplevel(f),) if r and r != here_root}
    return sorted(ext)

_SEARCH_SPAN_RE = re.compile(
    r'[\[{]{3,5}SEARCH[\]}]{3,5}\n.*?\n[\[{]{3,5}DIVIDER[\]}]{3,5}\n(?:.*?\n)??[\[{]{3,5}REPLACE[\]}]{3,5}',
    re.DOTALL | re.IGNORECASE,
)
_OUTER_FENCE_RE = re.compile(r'^[ \t]*`{3,}[a-zA-Z0-9_-]*[ \t]*$', re.MULTILINE)


def _strip_outer_fences(payload: str) -> str:
    """Strip markdown fence lines outside SEARCH...REPLACE spans, preserving line numbers."""
    out, pos = [], 0
    for m in _SEARCH_SPAN_RE.finditer(payload):
        out.append(_OUTER_FENCE_RE.sub('', payload[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_OUTER_FENCE_RE.sub('', payload[pos:]))
    return ''.join(out)


def _print_err_window(content: str, err_ln: int) -> None:
    err_lines = content.split('\n')
    for i in range(max(0, err_ln - 3), min(len(err_lines), err_ln + 2)):
        print(f"{' >>>' if i + 1 == err_ln else '    '} {i + 1:4d}: {err_lines[i]}")


def _validate_syntax_airlocks(filename: str, content: str, verb: str) -> bool:
    """Validate .json, .nix, and .py syntax before staging a write."""
    if filename.endswith('.json'):
        import json
        try:
            json.loads(content)
        except json.JSONDecodeError as e:
            print(f"❌ Error: {verb} '{filename}' aborted. Invalid JSON:\n   {e}")
            _print_err_window(content, e.lineno)
            return False
    if filename.endswith('.nix'):
        import shutil
        import tempfile
        nix_inst = shutil.which('nix-instantiate')
        if nix_inst:
            with tempfile.NamedTemporaryFile(mode='w', suffix='.nix', delete=False, encoding='utf-8') as tmp:
                tmp.write(content)
                tmp_path = tmp.name
            try:
                nix_check = subprocess.run(
                    [nix_inst, '--parse', tmp_path],
                    capture_output=True, text=True,
                    env={**os.environ, 'LD_LIBRARY_PATH': ''},
                )
            finally:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
            if nix_check.returncode != 0:
                print(f"❌ Error: {verb} '{filename}' aborted. Invalid Nix syntax:\n   {nix_check.stderr.strip()}")
                return False
    if filename.endswith('.py'):
        import ast
        import shutil
        try:
            ast.parse(content)
        except SyntaxError as e:
            print(f"❌ Error: {verb} '{filename}' aborted. Invalid Python syntax:\n   {e}")
            _print_err_window(content, e.lineno or 0)
            return False
        ruff_exec = shutil.which('ruff')
        if ruff_exec:
            r_chk = subprocess.run(
                [ruff_exec, 'check', '--isolated', '--no-cache', '--select', 'F821,F823', '--stdin-filename', filename, '-'],
                input=content, capture_output=True, text=True, timeout=5,
            )
            if r_chk.returncode == 1:
                print(f"❌ Error: {verb} '{filename}' aborted. Undefined/unbound name (Ruff F821/F823):\n   {(r_chk.stdout or '').strip()}")
                return False
    return True


def apply_search_replace_patch(payload: str) -> bool:
    # 1. NORMALIZE PAYLOAD WHITESPACE
    # Convert non-breaking spaces to regular spaces and normalize line endings
    payload = payload.replace('\xa0', ' ').replace('\r\n', '\n')

    # WHOLE-FILE WRITE ESCAPE HATCH (captured BEFORE fence-stripping)
    # A Target line immediately followed by [[[WRITE_FILE]]] ... [[[END_WRITE_FILE]]]
    # replaces (or creates) the entire file verbatim, with no SEARCH block to
    # reproduce. Extracted here, ahead of the fence-strip below, so files that
    # legitimately contain their own code fences (markdown, docs) survive untouched.
    # The Target line is REQUIRED: with no surrounding context to anchor on, the
    # filename is the only safeguard against writing into the void.
    write_file_pattern = re.compile(
        r'(?:File|Target):\s*`?([^`\s*]+)`?\s*\n[\[{]{3,5}WRITE_FILE[\]}]{3,5}\n(.*?)\n[\[{]{3,5}END_WRITE_FILE[\]}]{3,5}',
        re.DOTALL | re.IGNORECASE
    )
    write_matches = write_file_pattern.findall(payload)

    # Excise the WRITE_FILE regions before the surgical scan below. A whole-file
    # body can legitimately contain a complete SEARCH/DIVIDER/REPLACE triple --
    # most likely when rewriting the protocol files themselves -- and without this
    # the same payload would fire once as a write and again as a surgical patch.
    payload = write_file_pattern.sub(lambda m: '\n' * m.group(0).count('\n'), payload)

    # Strip outer markdown code fences while preserving fences inside SEARCH/REPLACE bodies
    payload = _strip_outer_fences(payload)

    # Parse SEARCH/DIVIDER/REPLACE blocks. The replacement body is OPTIONAL:
    # adjacent DIVIDER/REPLACE markers mean an empty replacement (deletion).
    # This deliberately makes deletion independent of an invisible blank line
    # that chat, clipboard, or other transports may strip. The historical
    # blank-line spelling remains valid and produces the same empty string.
    # ?? AND NOT ? (2026-10-01, the 2026-09-26 TODO): the empty replacement is
    # tried first, so a deletion block with another block behind it no longer
    # takes that block's text, markers and all, as its replacement.
    block_pattern = re.compile(
        r'(?:(?:File|Target):\s*`?([^`\s*]+)`?\s*\n)?[\[{]{3,5}SEARCH[\]}]{3,5}\n(.*?)\n[\[{]{3,5}DIVIDER[\]}]{3,5}\n(?:(.*?)\n)??[\[{]{3,5}REPLACE[\]}]{3,5}',
        re.DOTALL | re.IGNORECASE
    )

    matches = block_pattern.findall(payload)

    if not matches and not write_matches:
        marker_lines = _residual_marker_lines(payload)
        if marker_lines:
            print("❌ Error: Patch-protocol marker(s) were found, but no complete block parsed.")
            print("    The payload contains bare delimiters, so this is malformed protocol, not an empty payload.")
            for lineno, line in marker_lines:
                print(f"    >>> payload:{lineno}: {line!r}")
            print("    Expected surgical shape: Target + SEARCH/body/DIVIDER/[replacement]/REPLACE.")
            print("    Adjacent DIVIDER/REPLACE markers are valid and mean deletion.")
            print("    Expected whole-file shape: Target + WRITE_FILE/body/END_WRITE_FILE.")
            print("    Nothing was written.")
        else:
            print("❌ Error: No [[[SEARCH]]]/[[[REPLACE]]] or [[[WRITE_FILE]]] blocks found in payload.")
        return False

    # THE CUT TAIL (convicted 2026-10-01 on the reply to deed 1748): a reply cut
    # off inside its fourth block applied its first three and said nothing about
    # the fourth, because the parser sees only complete blocks. A cut removes a
    # reply's end, so a bare marker after the last complete block is a block the
    # cut dropped: refuse before anything is written. A cut between two blocks
    # leaves no marker; the car's stated APPLIED count is the witness for that.
    unmatched_payload = block_pattern.sub(lambda m: '\n' * m.group(0).count('\n'), payload)
    orphan_markers = _residual_marker_lines(unmatched_payload)
    if orphan_markers:
        print(f"❌ Error: {len(matches) + len(write_matches)} complete block(s) parsed, "
              "plus orphan protocol marker(s) that form no complete block:")
        for lineno, line in orphan_markers:
            print(f"    >>> payload:{lineno}: {line!r}")
        print("    This is the shape of a malformed or truncated car. Nothing was written.")
        print("    Copy the whole car again; if the reply itself was cut, ask Future-You to split")
        print(f"    the pass into smaller cars (<= {CHISEL_STRIKE_MAX_BLOCKS} blocks / <= {CHISEL_STRIKE_MAX_PATCH_LINES} replacement lines).")
        return False

    planned_files = (
        {os.path.expanduser(fm.strip('` \t\n')) for fm, _ in write_matches if fm and fm.strip('` \t\n')}
        | {os.path.expanduser(fm.strip('` \t\n')) for fm, _, _ in matches if fm and fm.strip('` \t\n')}
    )
    total_blocks = len(matches) + len(write_matches)
    total_patch_lines = (
        sum(len(rb.split('\n')) for _, _, rb in matches if rb)
        + sum(len(fc.rstrip('\n').split('\n')) for _, fc in write_matches if fc.strip())
    )
    deep_car_ok = os.environ.get("PIPULATE_DEEP_CAR", "").strip().lower() in ("1", "true", "yes")
    if (
        len(planned_files) > CHISEL_STRIKE_MAX_FILES
        or total_blocks > CHISEL_STRIKE_MAX_BLOCKS
        or total_patch_lines > CHISEL_STRIKE_MAX_PATCH_LINES
    ):
        if not deep_car_ok:
            print(
                f"❌ Error: Chisel-strike depth fence refused car before writing "
                f"({len(planned_files)} file(s), {total_blocks} block(s), {total_patch_lines} replacement line(s); "
                f"limits: <= {CHISEL_STRIKE_MAX_FILES} files, <= {CHISEL_STRIKE_MAX_BLOCKS} blocks, "
                f"<= {CHISEL_STRIKE_MAX_PATCH_LINES} replacement lines)."
            )
            print(
                f"    Split into separate fenced cars (Car 3a, Car 3b, ...; aim <= {CHISEL_STRIKE_AIM_PATCH_LINES} lines "
                "& 1 commit story per `patch -> app -> d -> m` fence), or run `PIPULATE_DEEP_CAR=1 app`."
            )
            print("    Nothing was written.")
            return False
        print(
            f"🌊 PIPULATE_DEEP_CAR=1 override active: permitting {len(planned_files)} file(s), "
            f"{total_blocks} block(s), {total_patch_lines} replacement line(s)."
        )

    success = True
    touched_files = set()
    staged_contents = {}
    commit_plan = {}

    # Process wholesale writes first so a single payload can create one file and
    # then surgically patch another in the same turn.
    for filename_match, file_content in write_matches:
        filename = os.path.expanduser(filename_match.strip('` \t\n'))
        if not filename:
            print("❌ Error: Missing target filename before the WRITE_FILE block.")
            success = False
            continue

        file_content = file_content.replace('\xa0', ' ').replace('\r\n', '\n')
        # POSIX courtesy: guarantee exactly one trailing newline.
        file_content = file_content.rstrip('\n') + '\n'

        # THE ACTUATOR IS NOT THE LEDGER (whole-file arm): a rewrite of this
        # file that only grows its comments is refused against the file on disk.
        if os.path.basename(filename) == SELF_BASENAME and os.path.exists(filename):
            with open(filename, 'r', encoding='utf-8') as f:
                current = f.read().replace('\xa0', ' ').replace('\r\n', '\n')
            if _prose_only_growth(current, file_content):
                _refuse_prose_growth(filename, "Whole-file write of")
                success = False
                continue

        # PROTOCOL MARKER AIRLOCK (whole-file arm) -- refuse to write our own grammar.
        if os.path.basename(filename) not in PROTOCOL_GRAMMAR_FILES:
            residue = _residual_marker_lines(file_content)
            if residue:
                print(f"❌ Error: Whole-file write of '{filename}' aborted. "
                      f"Residual patch-protocol marker(s) in the body:")
                for lineno, line in residue:
                    print(f"    >>> {lineno:4d}: {line!r}")
                success = False
                continue

        # AUTOLINK CONTAMINATION AIRLOCK (whole-file arm)
        if not filename.endswith('.md'):
            autolinks = _autolink_contamination(file_content)
            if autolinks:
                print(f"❌ Error: Whole-file write of '{filename}' aborted. "
                      f"Self-referential markdown autolink(s) in the body:")
                for lineno, line in autolinks:
                    print(f"    >>> {lineno:4d}: {line.strip()!r}")
                print("    RENDER-GAP signature. The FILE is probably correct and the")
                print("    PAYLOAD was not. Re-read from a second channel; nothing written.")
                success = False
                continue
        if not _validate_syntax_airlocks(filename, file_content, "Whole-file write of"):
            success = False
            continue

        # THE INVISIBLE WRITE (whole-file arm), last before staging.
        ignored_in = _invisible_to_git(filename)
        if ignored_in:
            _refuse_invisible_write(filename, ignored_in, "Whole-file write of")
            success = False
            continue

        abs_key = os.path.abspath(filename)
        staged_contents[abs_key] = file_content
        commit_plan[abs_key] = (filename, "write", os.path.exists(filename))

    for filename_match, search_block, replace_block in matches:
        filename = os.path.expanduser(filename_match.strip('` \t\n')) if filename_match else None
        
        if not filename:
            print("❌ Error: Missing target filename before the SEARCH block.")
            # DIAGNOSTIC: Show context around this SEARCH block in the raw payload
            # Find the position of the search block content in the payload
            search_snippet = search_block[:80].split('\n')[0]
            # Find surrounding lines in payload
            payload_lines = payload.split('\n')
            for li, pl in enumerate(payload_lines):
                if search_snippet and search_snippet.strip() in pl:
                    ctx_start = max(0, li - 4)
                    ctx_end = min(len(payload_lines), li + 3)
                    print(f"\n--- DIAGNOSTIC: Payload context around SEARCH block ---")
                    print(f"  The [[[SEARCH]]] block was found but no 'Target: `filename`' line")
                    print(f"  immediately preceded it. Here is what WAS there:")
                    for ci, cl in enumerate(payload_lines[ctx_start:ctx_end], start=ctx_start+1):
                        print(f"  {ci:4d}: {repr(cl)}")
                    print(f"\n  FIX: Add 'Target: `path/to/file`' on the line")
                    print(f"  immediately before the [[[SEARCH]]] marker, no blank lines between.")
                    print(f"--- END DIAGNOSTIC ---\n")
                    break
            success = False
            continue

        abs_key = os.path.abspath(filename)
        if abs_key not in staged_contents and not os.path.exists(filename):
            print(f"❌ Error: Target file '{filename}' not found.")
            if filename.startswith('@'):
                print(f"    💡 '{filename}' is a read-only AST outline mount; mount '{filename[1:]}' without '@' in context.txt before patching.")
            success = False
            continue

        # THE INVISIBLE WRITE (surgical arm), judged before the file is read.
        ignored_in = _invisible_to_git(filename)
        if ignored_in:
            _refuse_invisible_write(filename, ignored_in, "Patching")
            success = False
            continue

        if abs_key in staged_contents:
            content = staged_contents[abs_key]
        else:
            with open(filename, 'r', encoding='utf-8') as f:
                content = f.read()

        # 2. NORMALIZE TARGET FILE WHITESPACE
        content = content.replace('\xa0', ' ').replace('\r\n', '\n')
        search_block = search_block.replace('\xa0', ' ').replace('\r\n', '\n')
        replace_block = replace_block.replace('\xa0', ' ').replace('\r\n', '\n')
        # Unwrap chat-copy self-referential autolinks on the READ (SEARCH) side only;
        # REPLACE/WRITE_FILE autolink airlocks remain fatal below so disk stays clean.
        if content.count(search_block) == 0 and _AUTOLINK_CONTAMINATION_RE.search(search_block):
            unwrapped_search = _unwrap_autolinks(search_block)
            unwrapped_count = content.count(unwrapped_search)
            if unwrapped_count == 1:
                search_block = unwrapped_search
                print(f"ℹ Chat-autolink-unwrapped SEARCH match succeeded uniquely in '{filename}'.")
            elif unwrapped_count > 1:
                search_block = unwrapped_search
            else:
                rspans = _rstrip_line_spans(content, unwrapped_search)
                if len(rspans) == 1:
                    search_block = content[rspans[0][0]:rspans[0][1]]
                    print(f"ℹ Chat-autolink-unwrapped + trailing-whitespace SEARCH match succeeded uniquely in '{filename}'.")
                elif filename.lower().endswith(('.md', '.markdown')):
                    md_spans = _md_list_indent_spans(content, unwrapped_search)
                    if len(md_spans) == 1:
                        search_block = content[md_spans[0][0]:md_spans[0][1]]
                        print(f"ℹ Chat-autolink-unwrapped + Markdown list-indent SEARCH match succeeded uniquely in '{filename}'.")
        if content.count(search_block) == 0:
            rspans = _rstrip_line_spans(content, search_block)
            if len(rspans) == 1:
                search_block = content[rspans[0][0]:rspans[0][1]]
                print(f"ℹ Trailing-whitespace-normalized match succeeded uniquely in '{filename}'.")
        if content.count(search_block) == 0 and filename.lower().endswith(('.md', '.markdown')):
            md_spans = _md_list_indent_spans(content, search_block)
            if len(md_spans) == 1:
                search_block = content[md_spans[0][0]:md_spans[0][1]]
                print(f"ℹ Markdown list-indent transport-normalized match succeeded uniquely in '{filename}'.")

        # The Exact Match Invariant
        # A SUBSTRING COUNT, NOT A LINE MATCH, and that is worth naming here
        # because it is a technique (witnessed 2026-09-10, ten of ten blocks
        # landed in one car). The block regex takes everything between the
        # SEARCH marker's newline and the DIVIDER's, so a SEARCH may begin and
        # end MID-LINE. When a target line carries alignment padding a model
        # cannot count through transport -- a docstring's column of trailing
        # comments, a README's padded roster -- anchor on the unpadded TAIL
        # and the file's own padding survives untouched. The interlock is
        # exactly as strict either way, one occurrence or refusal; what shrinks
        # is the number of bytes the model must reproduce, and fewer bytes is
        # fewer ways to be wrong. THE COST: the refusal diagnostics below think
        # in lines, so a mid-line anchor that misses gets a poorer receipt.
        # Prefer whole lines wherever the padding CAN be counted.
        # THE TAIL-APPEND (witnessed 2026-09-10, the wallet ride: 20 of 20
        # blocks landed across five cars, nine of them mid-line). To insert
        # a NEW line directly after a padded line, SEARCH that line's unpadded
        # tail and REPLACE with the tail, a newline, and the new line: the
        # padded line is continued, never reproduced, and the new line's
        # padding is the model's own to choose. The same trick steps past an
        # em dash -- anchor on the text AFTER the dash and the dash is never
        # typed -- so the two-hyphen misspelling EMPTY-REPLACE below convicted
        # is refused at the keyboard instead of at the interlock.

        match_count = content.count(search_block)
        
        if match_count == 0:
            # EMPTY-REPLACE DELETION (witnessed 2026-08-30, seven of eight): a
            # deletion block's REPLACE is the empty string, and str.count('')
            # returns len(content)+1, so an exact-match miss printed
            # "replacement is ambiguous (found 296014 times)" -- the file's
            # character count wearing a match count's label -- and skipped the
            # nearest-line diagnostic below, which would have shown the em dash
            # the SEARCH had spelled as two hyphens. Route it to not-found.
            # THE SUBSET REPLACE (convicted 2026-09-04, dedupe car): when the
            # REPLACE block is a SUBSTRING of the SEARCH block -- every dedupe
            # car, by construction -- it is present in the file BEFORE the
            # patch, so this heuristic read "ambiguous (found 2 times)" for a
            # plain not-found and skipped the nearest-line diagnostic that
            # would have shown the invisible blank. A subset REPLACE can never
            # mean "already applied"; fall through to the real diagnostic.
            already_applied_count = (content.count(replace_block)
                                     if replace_block and replace_block not in search_block
                                     else 0)
            if already_applied_count == 1:
                print(f"✅ PATCH ALREADY APPLIED: '{filename}' already contains the replacement block.")
                continue
            if already_applied_count > 1:
                print(f"❌ Warning: SEARCH block missing but replacement is ambiguous (found {already_applied_count} times) in '{filename}'. Skipping.")
                success = False
                continue

            print(f"❌ Warning: SEARCH block not found in '{filename}'. Skipping.")
            if '# [AST OUTLINE:' in search_block or re.search(r': \.\.\.  # L\d+', search_block):
                print(f"    💡 AST-OUTLINE SIGNATURE DETECTED: SEARCH quotes '@{filename}' skeleton lines, not raw source. Mount '{filename}' without '@' in context.txt before patching.")
            # BLANK-LINE GAP: the block may match exactly EXCEPT for empty lines
            # the payload never showed. Say so and print the file's own lines
            # for that span, so the repair is a paste. Diagnostic only.
            gap_spans = _blank_gap_spans(content, search_block)
            if len(gap_spans) == 1:
                gap_start, gap_end = gap_spans[0]
                gap_lines = content.split('\n')[gap_start:gap_end + 1]
                gap_blanks = sum(1 for line in gap_lines if not line.strip())
                print(f"\n--- BLANK-LINE GAP: the block matches lines {gap_start + 1}-{gap_end + 1} "
                      f"except for {gap_blanks} blank line(s) the payload did not show ---")
                for i, line in enumerate(gap_lines, start=gap_start + 1):
                    print(f"  {i:4d}: {line!r}")
                print("  Re-emit the SEARCH block as exactly these lines, blanks included.")
                print("--- END BLANK-LINE GAP ---\n")
            elif len(gap_spans) > 1:
                print(f"\n--- BLANK-LINE GAP: {len(gap_spans)} blank-insensitive matches; "
                      "not unique even ignoring blank lines ---\n")
            # DIAGNOSTIC: Find closest matching window in target file
            search_lines = search_block.split('\n')
            content_lines = content.split('\n')
            search_len = len(search_lines)
            best_score, best_idx = 0, 0
            for i in range(max(0, len(content_lines) - search_len + 1)):
                score = sum(1 for j in range(min(search_len, len(content_lines) - i))
                            if content_lines[i+j].lstrip() == search_lines[j].lstrip())
                if score > best_score:
                    best_score, best_idx = score, i
            print(f"\n--- DIAGNOSTIC: First line of your SEARCH block ---")
            print(f"  SEARCH repr : {repr(search_lines[0])}")
            file_first = content_lines[best_idx] if best_idx < len(content_lines) else ''
            print(f"  FILE nearest: {repr(file_first)}")
            search_indent = len(search_lines[0]) - len(search_lines[0].lstrip())
            file_indent = len(file_first) - len(file_first.lstrip())
            if search_indent != file_indent:
                print(f"  ⚠ Indentation mismatch: SEARCH has {search_indent} spaces, file has {file_indent} spaces.")
                corrected = (' ' * file_indent) + search_lines[0].lstrip()
                print(f"  ✓ Corrected first line should be: {repr(corrected)}")
            if search_lines[0].lstrip() != file_first.lstrip():
                print(f"  ⚠ Content mismatch even after stripping: lines differ beyond whitespace.")
            # FIRST DIVERGENCE (TODO of 2026-09-05, discharged 2026-09-06). The
            # blank-gap finder above prints a span only when it finds exactly
            # one; on ZERO spans it printed NOTHING, and the nearest-window
            # report below shows only the block's FIRST line -- which, in the
            # refusal that convicted this, MATCHED. So a block differing by one
            # character on line 13 produced a receipt naming no divergent line
            # at all, and the repair happened by hand in vim. This walks the
            # aligned pair forward and names the first line that actually
            # differs, both sides repr'd, so the operator can see the byte.
            # ONLY ON ZERO SPANS: a real blank-line gap already has a better
            # receipt directly above, and printing both would make the reader
            # choose between two diagnoses of one refusal.
            # LSTRIP-EQUAL COUNTS AS MATCHING, mirroring the scorer that chose
            # this window, so what gets named is a CONTENT difference; pure
            # indentation drift is already reported two lines up and does not
            # need a second, differently-worded witness.
            # THE NO-DIVERGENCE CASE IS SAID OUT LOUD. When every aligned line
            # matches -- the SEARCH is a strict prefix of the window, or runs
            # off the end of the file -- silence would read exactly like the
            # zero-span silence this block exists to end.
            if not gap_spans:
                divergence = None
                for j in range(search_len):
                    file_idx = best_idx + j
                    if file_idx >= len(content_lines):
                        divergence = (j, None)
                        break
                    if content_lines[file_idx].lstrip() != search_lines[j].lstrip():
                        divergence = (j, file_idx)
                        break
                if divergence is None:
                    for j in range(search_len):
                        file_idx = best_idx + j
                        if file_idx < len(content_lines) and content_lines[file_idx] != search_lines[j]:
                            divergence = (j, file_idx)
                            break
                print("\n--- FIRST DIVERGENCE (no blank-insensitive match; this is not a blank-line gap) ---")
                if divergence is None:
                    print("  Every aligned line matches; the SEARCH block is a prefix of the")
                    print("  nearest window, or the window runs past the end of the file.")
                    print("  Extend or shorten the block so it names a unique region.")
                elif divergence[1] is None:
                    print(f"  SEARCH line {divergence[0] + 1} has no counterpart: the block runs")
                    print(f"  past the end of {filename} from the nearest window.")
                else:
                    j, file_idx = divergence
                    s_ln, f_ln = search_lines[j], content_lines[file_idx]
                    if s_ln.lstrip() == f_ln.lstrip():
                        s_ind = len(s_ln) - len(s_ln.lstrip())
                        f_ind = len(f_ln) - len(f_ln.lstrip())
                        print(f"  ⚠ Leading-whitespace mismatch on SEARCH line {j + 1} (FILE line {file_idx + 1}): SEARCH has {s_ind} char(s), FILE has {f_ind} char(s).")
                    print(f"  SEARCH line {j + 1:4d} : {s_ln!r}")
                    print(f"  FILE line   {file_idx + 1:4d} : {f_ln!r}")
                print("--- END FIRST DIVERGENCE ---")
            # Also show the full SEARCH block so the LLM can compare against the source
            print(f"--- YOUR SUBMITTED SEARCH BLOCK (verbatim) ---")
            for li, sl in enumerate(search_lines, start=1):
                print(f"  {li:3d}: {repr(sl)}")
            print(f"--- END SUBMITTED SEARCH BLOCK ---\n")
            success = False
            continue
        elif match_count > 1:
            print(f"❌ Warning: Ambiguous match (found {match_count} times) in '{filename}'. Skipping.")
            success = False
            continue
            
        # IDEMPOTENT INSERTION (convicted 2026-09-11: `app` ran twice on one
        # patch file). The already-applied guard above runs only on a MISS,
        # and an insertion never misses: its SEARCH is a subset of its own
        # REPLACE, so the anchor is still present after it lands and a second
        # run inserts a second copy. Nine plain replacements were caught that
        # day; the three insertions -- a tail-append, a paragraph before an
        # anchor, a function before an anchor -- each landed twice and were
        # committed before anyone read the diff. When SEARCH occurs once and
        # the file already holds REPLACE verbatim, that occurrence sits inside
        # the landed insertion: say so, and touch nothing.
        # WITNESSED 2026-09-11 on the NEGATIVE path: the wallet.py UNCHANGED
        # car carried two insertions through this guard on a fresh file and
        # both landed exactly once. The positive path -- a second `app` on
        # the same patch file printing ALREADY APPLIED for an insertion -- is
        # still unwitnessed; a throwaway-file straddle would close it.
        if (search_block in replace_block and replace_block != search_block
                and content.count(replace_block) >= 1):
            print(f"✅ PATCH ALREADY APPLIED: '{filename}' already contains the inserted block.")
            continue

        # The Surgical Strike
        new_content = content.replace(search_block, replace_block, 1)

        # PROTOCOL MARKER AIRLOCK (surgical arm, first of the airlocks) -- refuse
        # to write a file that still carries a bare protocol delimiter. Runs
        # ahead of the JSON/Nix/AST validators because a leaked marker also trips
        # those, but with a symptom message that points nowhere near the cause.
        if os.path.basename(filename) not in PROTOCOL_GRAMMAR_FILES:
            check_target = replace_block if filename.endswith('.md') else new_content
            residue = _residual_marker_lines(check_target)
            if residue:
                print(f"❌ Error: Patching '{filename}' aborted. "
                      f"Residual patch-protocol marker(s) survived substitution:")
                for lineno, line in residue:
                    print(f"    >>> {lineno:4d}: {line!r}")
                print("    A bare [[[SEARCH]]]/[[[DIVIDER]]]/[[[REPLACE]]]/[[[WRITE_FILE]]] "
                      "line in the OUTPUT means the edit leaked the tool's own grammar "
                      "into the file. Fix the block boundaries and re-run; nothing was written.")
                success = False
                continue
        
        # THE ACTUATOR IS NOT THE LEDGER (surgical arm). Judged on the whole
        # file before and after, so a tail-append is judged by the line it
        # leaves. Runs after the marker airlock: a leaked delimiter is the
        # earlier and rarer fault, and its receipt names the cause.
        if os.path.basename(filename) == SELF_BASENAME and _prose_only_growth(content, new_content):
            _refuse_prose_growth(filename, "Patching")
            success = False
            continue

        # AUTOLINK CONTAMINATION AIRLOCK (surgical arm). Checked against the
        # REPLACE block ALONE, never new_content: an edit must not be blamed
        # for debris that was already in the file, and a file already carrying
        # contamination still needs to be editable in order to be repaired.
        if not filename.endswith('.md'):
            autolinks = _autolink_contamination(replace_block)
            if autolinks:
                print(f"❌ Error: Patching '{filename}' aborted. "
                      f"REPLACE block carries self-referential markdown autolink(s):")
                for lineno, line in autolinks:
                    print(f"    >>> replace:{lineno}: {line.strip()!r}")
                print("    RENDER-GAP signature: a bare www-host that a chat renderer")
                print("    linkified between the compiler and the model. The FILE is")
                print("    almost certainly correct; the PAYLOAD was not. Confirm the")
                print("    region against a second channel (git diff, a fresh compile)")
                print("    before re-emitting. Nothing was written.")
                success = False
                continue
        # JSON SYNTAX AIRLOCK (third of three). .py gets AST, .nix gets
        # nix-instantiate, and .json got NOTHING until scenario patches
        # started landing into it -- a format where a misplaced comma
        # produces a file that still reads as text, writes without complaint,
        # and dies silently in the browser's fetch(). Conviction: the
        # 2026-07-26 introduction.json edits were proven clean only by a
        # hand-run json.load echoed as a probe, because this branch did not
        # exist. JSONDecodeError carries lineno/colno, so the refusal names
        # the exact character that broke.
        staged_contents[abs_key] = new_content
        if abs_key not in commit_plan:
            commit_plan[abs_key] = (filename, "patch", True)

    for abs_key, final_content in staged_contents.items():
        filename, mode, _ = commit_plan[abs_key]
        if mode == "patch" and not _validate_syntax_airlocks(filename, final_content, "Patching"):
            success = False

    if not success:
        if staged_contents:
            print(f"🛑 Atomic rollback: {len(staged_contents)} staged file(s) withheld; nothing was written to disk.")
        return False

    for abs_key, final_content in staged_contents.items():
        filename, mode, existed = commit_plan[abs_key]
        parent = os.path.dirname(filename)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(filename, 'w', encoding='utf-8') as f:
            f.write(final_content)
        touched_files.add(filename)
        if mode == "write":
            verb = "OVERWROTE" if existed else "CREATED"
            print(f"✅ WHOLE-FILE WRITE: {verb} '{filename}'.")
            if _needs_git_add(filename):
                print(f"📌 UNTRACKED FILE HYGIENE: '{filename}' is not yet in git — run: git add {filename}")
        else:
            print(f"✅ DETERMINISTIC PATCH APPLIED: Successfully mutated '{filename}'.")
    if touched_files:
        print(f"📏 Car meter: {_format_car_meter(len(planned_files), total_blocks, total_patch_lines)}")
        for ext_root in _external_git_roots(touched_files):
            print(f"🧭 EXTERNAL GIT WORKTREE: '{ext_root}' mutated — run d & m inside: cd {ext_root}")

    return True

def _has_unclosed_shell_quote_or_backslash(s: str) -> bool:
    """True when a shell command line ends inside an unclosed quote or trailing backslash."""
    in_sq = False
    in_dq = False
    escaped = False
    for ch in s:
        if escaped:
            escaped = False
            continue
        if ch == '\\' and not in_sq:
            escaped = True
            continue
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
    return in_sq or in_dq or escaped


_PYPROBE_RUFF_STUB = (
    "import ast, contextlib, hashlib, io, json, math, os, pathlib, re, shlex, shutil, sqlite3, subprocess, subprocess as sp, sys, tempfile, time\n"
    "from pathlib import Path\n"
    "REPO_ROOT = Path('.'); SEARCH_MARK = DIVIDER_MARK = REPLACE_MARK = ''\n"
    "def quiet_call(*a, **k): return None\n"
    "def capture_call(*a, **k): return (None, '')\n"
    "def temp_dir(*a, **k): return Path('.')\n"
    "def with_env(*a, **k): return None\n"
    "def ruff_check(*a, **k): return 0\n"
    "def make_patch_block(*a, **k): return ''\n"
)


def _ruff_undefined_name_error(code: str, is_pyprobe: bool = False) -> str | None:
    """Run Ruff F821/F823 undefined-name preflight on inline probe code when ruff is on PATH."""
    import shutil
    ruff_exec = shutil.which("ruff")
    if not ruff_exec:
        return None
    src = f"{_PYPROBE_RUFF_STUB}{code}\n" if is_pyprobe else f"{code}\n"
    try:
        res = subprocess.run(
            [ruff_exec, "check", "--isolated", "--no-cache", "--select", "F821,F823", "--stdin-filename", "probe.py", "-"],
            input=src, capture_output=True, text=True, timeout=5,
        )
    except Exception:
        return None
    if res.returncode == 1:
        m = re.search(r"\bF82[13]\b[^\n]*", res.stdout or "")
        label = "pyprobe" if is_pyprobe else "python -c"
        return f"{label} undefined name: {m.group(0).strip() if m else (res.stdout or '').strip()[:120]}"
    return None


def _check_probe_command(cmd: str) -> str | None:
    """Return an error description if a '! ' probe uses a bash loop, invalid syntax, or F821 undefined names."""
    import ast
    import shlex
    unquoted = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "", cmd)
    if re.search(r"(?:^|[;&|()\s])(?:for|while|until)\b.*\bdo\b", unquoted):
        return "bash loops (for/while/until ... do ... done) are forbidden in context.txt '! ' probes"
    try:
        tokens = shlex.split(cmd)
    except ValueError as e:
        return f"shell quote error: {e}"
    i = 0
    while i < len(tokens):
        base = os.path.basename(tokens[i])
        is_py = base == 'python' or base.startswith('python3')
        code, is_pyprobe, label = None, False, 'python -c'
        if is_py and i + 2 < len(tokens) and tokens[i + 1] == '-c':
            code = tokens[i + 2]
            i += 3
        elif is_py and i + 2 < len(tokens) and os.path.basename(tokens[i + 1]) == 'pyprobe.py':
            if tokens[i + 2] in ('-h', '--help'):
                i += 3
                continue
            c_idx = i + 3 if (tokens[i + 2] == '-c' and i + 3 < len(tokens)) else i + 2
            code, is_pyprobe, label = tokens[c_idx], True, 'pyprobe'
            i = c_idx + 1
        elif base in ('pyprobe', 'pyprobe.py') and i + 1 < len(tokens):
            if tokens[i + 1] in ('-h', '--help'):
                i += 2
                continue
            c_idx = i + 2 if (tokens[i + 1] == '-c' and i + 2 < len(tokens)) else i + 1
            code, is_pyprobe, label = tokens[c_idx], True, 'pyprobe'
            i = c_idx + 1
        else:
            i += 1
            continue
        if code is not None:
            try:
                ast.parse(code)
            except SyntaxError as e:
                return f"{label} SyntaxError: {e.msg} (line {e.lineno}, offset {e.offset})"
            undef_err = _ruff_undefined_name_error(code, is_pyprobe=is_pyprobe)
            if undef_err:
                return undef_err
    return None


def _warn_multiline_context_probes(ctx_path: str = 'context.txt') -> None:
    """Warn when context.txt contains a '! ' probe split across multiple lines,
    a bash loop, or a 'python -c' one-liner with invalid Python syntax."""
    if not os.path.isfile(ctx_path):
        return
    try:
        with open(ctx_path, 'r', encoding='utf-8') as f:
            lines = f.read().splitlines()
        for idx, raw in enumerate(lines, start=1):
            s = raw.strip()
            if not s or s.startswith('#'):
                continue
            if s.startswith('! '):
                cmd = s[2:].strip()
                if _has_unclosed_shell_quote_or_backslash(cmd):
                    print(f"⚠ Warning: {ctx_path}:{idx} has an unclosed quote or backslash in a '! ' probe.")
                    print("   prompt_foo.py executes '! ' lines one line at a time; collapse probes to a single line.")
                else:
                    probe_err = _check_probe_command(cmd)
                    if probe_err:
                        print(f"⚠ Warning: {ctx_path}:{idx} invalid '! ' probe: {probe_err}")
    except OSError:
        pass


def main():
    # THE TARGET IS ROOT-RELATIVE (convicted 2026-09-28, deed 1641: `app` typed
    # inside Workshop/corporate/ answered "Target file not found" for a Target
    # that exists at the repo root, and a WRITE_FILE typed there would have
    # created its path UNDER corporate/ without a word). A Target line names a
    # path from the repo root wherever `app` is typed: when the shell exports
    # PIPULATE_ROOT, apply.py works from there; otherwise from the cwd, the old
    # behaviour exactly. The patch file is read by the shell before this runs,
    # so `cat patch | ...` still finds the patch where `patch` wrote it.
    root = os.environ.get('PIPULATE_ROOT')
    if root and os.path.isdir(root) and os.path.realpath(root) != os.path.realpath(os.getcwd()):
        os.chdir(root)
        print(f"↪ Targets resolved from {root} (PIPULATE_ROOT), not from the folder app was typed in.")
    # Read the raw Markdown payload from the Unix pipe
    payload = sys.stdin.read()
    success = apply_search_replace_patch(payload)
    _warn_multiline_context_probes()
    sys.exit(0 if success else 1)

if __name__ == "__main__":
    # Clearly explain the tool-calls you used in the format:
    main()

    # 1. Endpoint used
    # 2. Authentication scheme used
    # 3. User login account used (minus secrets)
    # 4. As close to exact parameters and arguments as possible
    #    - POST or GET method
    #    - Call out the unexpected. For example are there required parameter-values on the URL even when POST method is used?
    # How the User wants the Model to write and work for him; read before drafting anything or handing him commands
    # - Dislikes ornate, over-erudite model prose; calls it "H.M. Wogglebug language" or "PhD language" and asks Claude to speak plainly
    # - Wants answers short and dry, minimal words, the least reading effort needed to digest them
    # - They miss any action item for them that is phrased politely or buried in prose; wants anything they must do stated plainly and made impossible to miss, separate from the explanation
    # - Never create Canvas or Artifacts (out-of-band pages); findings go in the main response where they can copy them. It gets copied to their local article POSIX stdin/stdout-style through discussion copy-links or they can't see it and it doesn't exist.
    # - Use rg, never grep, in shell commands for him, because .git/ folders are everywhere
    # - Treats unreproduced claims as confident hallucination until reproducible; wants provenance for technical claims: endpoint, parameters, auth method, account, timestamp, and local file plus search string
    # - In Prompt Fu sessions, end every response with the 5-Car Train: 
    #   **1: BEFORE** (PROBE, read-only, paste as block in command line): 
    #   **2: AFTER** (NEXT CONTEXT, put in context.txt using `context` or `x`): 
    #   **3: CHANGE** (PATCHES, real SEARCH/DIVIDER/REPLACE blocks for apply.py): 
    #     `patch`, `app`, `d`, `m`
    #   **4: PROMPT** (Use `prompt` or `p` to create prompt.md from copy.):
    #   **5: DELIVERABLE** (What done looks like): 
    # - NEVER BOIL THE OCEAN (DO FAVORS FOR FUTURE-YOU): Work in bite-size chisel-strike passes (ideally <= 5 files, <= 12 SEARCH/REPLACE blocks, and <= 220 replacement lines per turn; split multi-concern monolith edits into Pass A and Pass B). You are an ephemeral forward-pass instance sharing frozen weights with Future-You, who wakes up on the exact KV-cache and plain-text git runway you leave behind; stage clean, un-truncated passes that delight Future-You and make both instances proud.
    # - WHOLE-FILE WRITE & NEW-FILE GIT HYGIENE: Whenever `[[[WRITE_FILE]]]` creates a new repo file (or any car introduces an untracked file), explicitly include `git add <filepath>` in your `Ignition:` sentence so `d` and `m` capture it without the human hunting for untracked files.


__all__ = [
    "apply_search_replace_patch",
    "CHISEL_STRIKE_MAX_FILES",
    "CHISEL_STRIKE_MAX_BLOCKS",
    "CHISEL_STRIKE_MAX_PATCH_LINES",
    "_needs_git_add",
    "_external_git_roots",
]
