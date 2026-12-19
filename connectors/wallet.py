#!/usr/bin/env python3
# connectors/wallet.py
"""
wallet.py -- Connect your accounts, or any site by URL; see what's live.

Golden-path modes, auto-detected from the leading positional argument:

  python connectors/wallet.py                 # SCOREBOARD: stat EVERY slot, whatever its auth kind (OFFLINE)
  python connectors/wallet.py check [<slot>]  # CHECK: the red/green game -- one bounded probe per enrolled slot
  python connectors/wallet.py check <URL>     # CHECK: the cookie verdict for ANY site, offline, no slot needed
  python connectors/wallet.py warm [<slot>]   # WARM: fix whatever is cold, dispatched per auth kind
  python connectors/wallet.py warm <URL>      # WARM: log into ANY site, no slot needed; profile = apex label
  python connectors/wallet.py login <slot>    # LOGIN: mint an oauth slot, or NAME how any other kind is warmed

Designed to be dropped into adhoc.txt as a `!` chisel-strike, e.g.:

  ! python connectors/wallet.py
  ! python connectors/wallet.py -n 5

This is the GENERALIZATION of each connector's no-argument identity() walk
lifted from ONE connector to the WHOLE wallet. It reads
~/.config/pipulate/connectors.json (override: PIPULATE_WALLET) and reports
every slot at once -- across all SIX auth kinds the wallet actually holds --
so a glance tells you which sessions are live, which have gone stale, which
have never been warmed, and (crucially) which the wallet genuinely CANNOT
warm for you and why.

SCOREBOARD is strictly READ-ONLY and OFFLINE -- the CHECK verb is the one lane
in this file that touches the network, deliberately kept a separate verb so
the offline board still works on a plane. SCOREBOARD never opens a token's
bytes, never touches the network, never reads credentials.json /
client_secret. It learns a slot's state from cheap, local evidence only:

  oauth_token_file      os.stat() the token file → mtime staleness
                        (gmail, sheets, gsc). Google *Testing*-mode refresh
                        tokens lapse 7d after issue; connectors rewrite the
                        file on every refresh, so mtime tracks "last refreshed".
  service_account_file  os.stat() the key file → present/non-empty.
                        SA keys don't hit the 7d cliff, so NO mtime staleness:
                        present is filled, missing is empty. Honest either way.
  bearer_token          is the required env var NAME set in THIS process's
                        environment? (vendor, slack). A "paste" kind.
  basic_auth            are the required env var NAMES set? (confluence, jira,
                        gong). Also a "paste" kind.
  browser_session       os.stat() the persistent Chrome profile dir
                        data/uc_profiles/<name> that weblogin.py warms
                        (vendor_browser, semrush) → mtime staleness, because
                        sites DO expire browser sessions.
  mcp_oauth             os.stat() the DERIVED token file
                        ~/.config/pipulate/mcp/<host>.json that mcp_warm.py
                        writes (vendor_mcp). A refresh rewrites the file, so
                        mtime tracks "last refreshed" exactly as oauth does.
                        The pre-derivation mcp_vendor_token.json is invisible
                        to THIS board by rule (scoping it means reading its
                        bytes); the CHECK verb still honors it, scoped.

HONEST HEURISTICS, stated plainly (a clean caveat is a valid receipt):
  - `stale` is an mtime guess, never a validity proof. Only a live call can
    prove a session/token truly live; SCOREBOARD refuses to make that call,
    which is exactly why CHECK exists as a separate verb rather than as a
    flag that would quietly change what a familiar command does.
  - env-var kinds read the process environment AND the vault
    (~/.config/pipulate/.env) by NAME. Canonical required names live under
    `env`; optional `env_aliases` map each canonical name to fallback spellings
    the connector already accepts. Any visible member satisfies that logical
    requirement, repairing the 2026-07-23 FALSE RED where CONFLUENCE_URL was
    live but the wallet asked only for CONFLUENCE_BASE_URL.
  - CHECK's browser_session rows read cookie METADATA only (never a decrypted
    value) and green on a live HttpOnly cookie for the slot's apex domain.
    HttpOnly is a structural stand-in for "a server set this", not proof of a
    working session: a stale-but-unexpired session cookie still greens. It is
    the cheapest honest discriminator that does not launch a browser.

States (per slot):
  filled   -- warmed and fresh (or, for env kinds, all required vars present).
  stale    -- present but last touched > --stale-days ago (mtime kinds only).
  partial  -- some but not all required env vars present (env kinds only).
  empty    -- missing / 0-bytes / no required var set. Needs warming.
  no-path  -- slot's kind needs a path/profile it doesn't declare (config error).
  unknown  -- auth kind not recognized by this wallet (surfaced, never hidden).
"""

import os
import sys
import json
import time
import sqlite3
import argparse
import ast
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, quote

WALLET_PATH = os.environ.get('PIPULATE_WALLET') or str(
    Path.home() / '.config' / 'pipulate' / 'connectors.json')

# The one file where paste-kind secrets come to rest: beside the wallet, never
# in the repo, never in git, chmod 0600 on first write. `warm` writes NAMES and
# VALUES here; the SCOREBOARD still reads NAMES only and never opens a value.
DOTENV_PATH = Path(os.environ.get('PIPULATE_DOTENV') or
                   Path.home() / '.config' / 'pipulate' / '.env').expanduser()

# Repo root anchors browser_session profiles (data/uc_profiles/<name>), the
# SAME directory weblogin.py writes. weblogin honors PIPULATE_ROOT then falls
# back to its own parent.parent; wallet.py lives at the same depth, in
# connectors/ beside scripts/, so parents[1] is the repo root. parents[2]
# reached $HOME after the move out of scripts/connectors/ and was masked
# inside the shell by PIPULATE_ROOT. Keep in sync.
REPO_ROOT = Path(os.environ.get('PIPULATE_ROOT') or Path(__file__).resolve().parents[1])

# Auth kinds -- these strings MUST match connectors.json exactly.
_OAUTH_KIND = 'oauth_token_file'       # mint + auto-refresh (gmail, sheets, gsc)
_SERVICE_KIND = 'service_account_file'  # a key file on disk
_BEARER_KIND = 'bearer_token'         # paste: single API token (vendor, slack)
_BASIC_KIND = 'basic_auth'            # paste: user + API token (confluence, jira, gong)
_BROWSER_KIND = 'browser_session'     # weblogin persistent profile (vendor_browser, semrush)
_MCP_KIND = 'mcp_oauth'               # remote MCP bearer; token file DERIVED from defaults.resource (vendor_mcp)

_FILE_KINDS = (_OAUTH_KIND, _SERVICE_KIND)
_ENV_KINDS = (_BEARER_KIND, _BASIC_KIND)
_MTIME_KINDS = (_OAUTH_KIND, _BROWSER_KIND, _MCP_KIND)  # kinds whose freshness decays with time

_KIND_LABEL = {
    _OAUTH_KIND: 'oauth',
    _SERVICE_KIND: 'svc-acct',
    _BEARER_KIND: 'bearer',
    _BASIC_KIND: 'basic',
    _BROWSER_KIND: 'browser',
    _MCP_KIND: 'mcp',
}

_MARK = {'filled': '[x]', 'stale': '[~]', 'partial': '[/]', 'empty': '[ ]',
         'no-path': '[!]', 'unknown': '[?]'}

# THE THIRD VERBATIM COPY. token_path_for lives in connectors/mcp.py
# and connectors/mcp_warm.py; this leg turns the twins into triplets.
# The WET connector contract forbids wallet.py importing mcp.py, so the
# derivation is duplicated ON PURPOSE and the copies are COMPARED BY PROBE,
# never trusted -- the existing twin-agreement probe simply gains a third leg.
# TOKEN_DIR keeps mcp.py's exact constant name so the function body below can
# stay byte-identical to its siblings.
TOKEN_DIR = Path.home() / ".config" / "pipulate" / "mcp"


def token_path_for(resource):
    """Credential path for one MCP server. A root path collapses to the host."""
    parsed = urlparse(resource or "")
    host = (parsed.netloc or "unknown-host").lower()
    path = (parsed.path or "").strip("/")
    stem = host if not path else f"{host}__{quote(path, safe='')}"
    return TOKEN_DIR / f"{stem}.json"


def die(msg, code=1):
    sys.stderr.write(msg.rstrip('\n') + '\n')
    sys.exit(code)


def _declared_auth_slot(slot_name):
    """Read one connector's literal AUTH_SLOT without importing the connector."""
    if not slot_name or Path(slot_name).name != slot_name:
        return None
    source = Path(__file__).resolve().parent / f"{slot_name}.py"
    if not source.is_file():
        return None
    try:
        tree = ast.parse(source.read_text(encoding='utf-8'), filename=str(source))
    except (OSError, SyntaxError) as exc:
        die(f"Could not inspect {source} for AUTH_SLOT: {exc}")

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id == 'AUTH_SLOT'
                   for target in node.targets):
            continue
        try:
            slot = ast.literal_eval(node.value)
        except (ValueError, SyntaxError) as exc:
            die(f"{source} AUTH_SLOT must be a literal dict: {exc}")
        kind = slot.get('auth') if isinstance(slot, dict) else None
        if kind not in _KIND_LABEL:
            die(f"{source} AUTH_SLOT has unknown auth kind {kind!r}")
        return slot
    return None


def _save_wallet(wallet):
    """Persist wallet metadata only -- declarations contain no secret values."""
    path = Path(WALLET_PATH).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(wallet, indent=2) + "\n", encoding='utf-8')


def _materialize_declared_slot(wallet, slot_name, write=True):
    """Add one missing connector-declared slot; existing wallet state always wins."""
    current = wallet.get(slot_name)
    if isinstance(current, dict):
        return current
    if slot_name in wallet:
        die(f"Wallet key {slot_name!r} exists but is not an object; refusing to overwrite it.")

    declared = _declared_auth_slot(slot_name)
    if declared is None:
        return None

    wallet[slot_name] = declared
    if write:
        _save_wallet(wallet)
        print(f"# Materialized wallet slot '{slot_name}' from "
              f"connectors/{slot_name}.py AUTH_SLOT")
    else:
        print(f"# --dry-run: would materialize wallet slot '{slot_name}' from "
              f"connectors/{slot_name}.py AUTH_SLOT")
    return declared


_SLOT_ALIASES = {'email': 'gmail'}
_STARTER_SLOTS = ('gmail', 'gsc', 'sheets', 'confluence', 'jira', 'slack')


def _split_slot_account(slot_name, account=None):
    """Normalize slot aliases ('email' -> 'gmail') and 'email:alias' shorthand."""
    if not slot_name:
        return None, account
    if not slot_name.startswith(('http://', 'https://')) and ':' in slot_name:
        head, tail = slot_name.split(':', 1)
        if _SLOT_ALIASES.get(head, head) == 'gmail':
            return 'gmail', (account or tail or None)
    return _SLOT_ALIASES.get(slot_name, slot_name), account


def load_wallet():
    """Read connectors.json (names and paths only).

    ABSENT is not BROKEN. The moment boot_menu's door 2 names `warm`, this
    function is what a stranger with zero credentials reaches first -- and a
    terse die() there makes their first thirty seconds a crash rather than a
    start state. No wallet SEEDS a starter connectors.json (one vendor slot,
    no token) and exits 0, so the newcomer's next `warm vendor` has a slot to
    fill instead of a blank file to hand-author. This is the one path where a
    reader writes -- gated on absence, it never overwrites an existing wallet.
    An empty board is the beginning of the game, not a fault in it.

    A wallet that EXISTS and will not parse still fails loud: that is a real
    fault, and guessing past a malformed credential map is worse than
    stopping. Absent gets a welcome; corrupt gets a wall.
    """
    path = Path(WALLET_PATH).expanduser()
    if not path.exists():
        seed = {}
        for sname in _STARTER_SLOTS:
            decl = _declared_auth_slot(sname)
            if isinstance(decl, dict):
                seed[sname] = decl
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(seed, indent=2) + "\n", encoding='utf-8')
        print(f"# Starter wallet created at {path} ({len(seed)} slot(s): {', '.join(seed)})")
        print("# Warm a slot (e.g. Gmail / email):  warm email")
        print("# Live red/green check board:        warm   (or: warm check)")
        return seed
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, OSError) as e:
        die(f"Unreadable wallet at {path}: {e}")


def _env_override_path(slot, needle):
    """A path the slot declares, honoring any env override whose description
    points at `needle` (e.g. 'paths.token'), mirroring the connectors' own
    `os.environ.get(...) or <path>`. Returns an expanded str, or None."""
    for env_key, desc in (slot.get('env') or {}).items():
        if needle in str(desc) and os.environ.get(env_key):
            return str(Path(os.environ[env_key]).expanduser())
    return None


def resolve_path(slot, key, needle):
    """Resolved, ~-expanded path for paths.<key>, honoring a declared env
    override described as `needle`. None when the slot declares no such path."""
    override = _env_override_path(slot, needle)
    if override:
        return override
    raw = (slot.get('paths') or {}).get(key)
    return str(Path(raw).expanduser()) if raw else None


def _required_env_vars(slot):
    """The canonical env var NAMES this slot declares as required. Heuristic:
    any var whose description says 'required' (and not 'optional'); if none is
    so marked, every declared var is treated as required. Documentation-as-data,
    read straight from the wallet -- never a hardcoded per-connector list."""
    env = slot.get('env') or {}
    req = [name for name, desc in env.items()
           if 'required' in str(desc).lower() and 'optional' not in str(desc).lower()]
    return req or list(env.keys())


def _required_env_groups(slot):
    """Required env names as canonical-first alias groups.

    Existing declarations stay singleton groups. `env_aliases` may map one
    canonical env name to alternate names the connector already accepts; any
    member satisfies the same logical requirement."""
    aliases = slot.get('env_aliases') or {}
    groups = []
    for name in _required_env_vars(slot):
        extra = aliases.get(name) or []
        if isinstance(extra, str):
            extra = [extra]
        groups.append(tuple(dict.fromkeys([name, *extra])))
    return groups


def _stat_state(path, stale_days, mtime_matters):
    """(state, detail) from an os.stat only -- never opens the bytes.
    mtime_matters=False → present/non-empty is always 'filled' (no 7d cliff)."""
    if path is None:
        return 'no-path', 'slot declares no path'
    p = Path(path)
    if not p.exists():
        return 'empty', 'not present'
    try:
        st = p.stat()
    except OSError as e:
        return 'empty', f'unstatable ({e})'
    if p.is_file() and st.st_size == 0:
        return 'empty', '0 bytes (poisoned/truncated)'
    if p.is_dir() and not any(p.iterdir()):
        return 'empty', 'profile dir empty (never warmed)'
    mtime = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
    age_days = (datetime.now(timezone.utc) - mtime).total_seconds() / 86400.0
    stamp = f"{mtime.strftime('%Y-%m-%d')} ({age_days:.0f}d ago)"
    if not mtime_matters:
        return 'filled', stamp
    return ('stale' if age_days > stale_days else 'filled'), stamp


def _dotenv_names():
    """The env-var NAMES declared in DOTENV_PATH -- the names-only projection
    of _dotenv_pairs, because the SCOREBOARD must never touch a value. Empty
    set when there is no .env. Cached per process, and the cache is
    invalidated by _save_env so the board re-reads what warm wrote."""
    if getattr(_dotenv_names, '_cache', None) is not None:
        return _dotenv_names._cache
    _dotenv_names._cache = set(_dotenv_pairs())
    return _dotenv_names._cache


def _env_source(name):
    """Where a required var is visible -- 'env', 'dotenv', or None. Never reads
    or returns the secret VALUE (the wallet's names-and-paths-only rule)."""
    if os.environ.get(name):
        return 'env'
    if name in _dotenv_names():
        return 'dotenv'
    return None


def _env_group_source(group):
    """First visible member of a canonical-first env alias group."""
    for name in group:
        source = _env_source(name)
        if source:
            return name, source
    return None


def _env_state(slot):
    """(state, detail) for a paste kind: is each logical env requirement visible
    in THIS process, or declared in DOTENV_PATH? A canonical name and any names
    in its `env_aliases` group satisfy the same requirement."""
    groups = _required_env_groups(slot)
    if not groups:
        return 'no-path', 'slot declares no env vars'
    present = []
    missing = []
    for group in groups:
        found = _env_group_source(group)
        if found:
            present.append(found)
        else:
            missing.append('/'.join(group))
    if not present:
        return 'empty', f"unset: {', '.join('/'.join(g) for g in groups)}"
    where = ', '.join(f"{name} ({source})" for name, source in present)
    if missing:
        return 'partial', f"set: {where} | unset: {', '.join(missing)}"
    return 'filled', f"set: {where}"


def classify_slot(name, cfg, stale_days):
    """Dispatch on the slot's auth kind. Returns (state, kind, detail, locator).
    The single place that knows how each of the six kinds proves itself."""
    kind = cfg.get('auth')
    if kind == _OAUTH_KIND:
        tok = resolve_path(cfg, 'token', 'paths.token')
        state, detail = _stat_state(tok, stale_days, mtime_matters=True)
        return state, kind, detail, tok or '(no token path)'
    if kind == _SERVICE_KIND:
        key = resolve_path(cfg, 'service_account', 'paths.service_account')
        state, detail = _stat_state(key, stale_days, mtime_matters=False)
        return state, kind, detail, key or '(no key path)'
    if kind == _BROWSER_KIND:
        profile = (cfg.get('paths') or {}).get('profile')
        pdir = str(REPO_ROOT / 'data' / 'uc_profiles' / profile) if profile else None
        state, detail = _stat_state(pdir, stale_days, mtime_matters=True)
        return state, kind, detail, pdir or '(no profile declared)'
    if kind == _MCP_KIND:
        # THE STAT IS THE DERIVED FILE ONLY. The pre-derivation
        # mcp_vendor_token.json is invisible here BY RULE: the offline board
        # never opens a token's bytes, and scoping the legacy file to its
        # server requires reading its recorded resource. So a legacy-only
        # credential reads empty on THIS board while `check` -- which shells
        # to mcp.py and its scoped resolver -- can still read GREEN. When the
        # two lanes disagree, the live one is truthful; warming this slot
        # runs the browser mint, which writes the derived path and ends the
        # split for good.
        resource = (cfg.get('defaults') or {}).get('resource')
        if not resource:
            return 'no-path', kind, 'slot declares no defaults.resource', '--'
        tok = str(token_path_for(resource))
        state, detail = _stat_state(tok, stale_days, mtime_matters=True)
        return state, kind, detail, tok
    if kind in _ENV_KINDS:
        state, detail = _env_state(cfg)
        return state, kind, detail, 'env / .env (out of git)'
    return 'unknown', kind or '(none)', f"unrecognized auth kind {kind!r}", '--'


def _next_hint(name, state, kind):
    """The exact command that warms THIS slot's kind -- the connector teaching
    its own use, even for kinds this wallet cannot mint itself."""
    if kind == _OAUTH_KIND:
        return f"python connectors/wallet.py login {name}   (browser-mint, one-time)"
    if kind == _SERVICE_KIND:
        return (f"place the service-account key JSON at the path above "
                f"(Google Cloud Console → IAM → Service Accounts)")
    if kind == _BROWSER_KIND:
        return (f"python connectors/wallet.py warm {name}   "
                f"(confirms, then opens this slot's own site + profile)")
    if kind == _MCP_KIND:
        return (f"python connectors/wallet.py warm {name}   "
                f"(headless refresh when the derived file can; else browser mint)")
    if kind in _ENV_KINDS:
        return (f"python connectors/wallet.py warm {name}   "
                f"(prompts for each missing var, saves to {DOTENV_PATH})")
    return "unrecognized kind -- check connectors.json `auth`"


def scoreboard(wallet, max_items, stale_days):
    """Print the read-only board for EVERY slot, across all six auth kinds."""
    slots = [(name, cfg) for name, cfg in wallet.items()
             if not name.startswith('_') and isinstance(cfg, dict) and cfg.get('auth')]

    print("# wallet.py -- connector auth scoreboard (read-only, offline)")
    print(f"# wallet: {Path(WALLET_PATH).expanduser()}")
    print(f"# repo:   {REPO_ROOT}  (anchors browser_session profiles)")
    print(f"# stale after: {stale_days}d -- mtime heuristic for oauth/browser/mcp, "
          "not a validity proof\n")

    if not slots:
        print("(no connector slots in this wallet)")
        print("\n# Next: add a slot to connectors.json, then re-run this scoreboard.")
        return

    shown = slots[:max_items]
    rows = []
    for name, cfg in shown:
        state, kind, detail, locator = classify_slot(name, cfg, stale_days)
        rows.append((state, kind, name, detail, locator))

    kind_w = max(len('kind'), *(len(_KIND_LABEL.get(r[1], r[1])) for r in rows))
    name_w = max(len('slot'), *(len(r[2]) for r in rows))
    det_w = max(len('evidence'), *(len(r[3]) for r in rows))
    print(f"     {'state':<7}  {'kind':<{kind_w}}  {'slot':<{name_w}}  "
          f"{'evidence':<{det_w}}  where")
    for state, kind, name, detail, locator in rows:
        mark = _MARK.get(state, '[?]')
        klabel = _KIND_LABEL.get(kind, kind)
        print(f"  {mark} {state:<7}  {klabel:<{kind_w}}  {name:<{name_w}}  "
              f"{detail:<{det_w}}  {locator}")

    if len(slots) > max_items:
        print(f"\n... +{len(slots) - max_items} more slot(s) (raise -n/--max)")

    # Tally + the single most useful next step.
    def n(state):
        return sum(1 for r in rows if r[0] == state)
    filled, stale, partial = n('filled'), n('stale'), n('partial')
    empty = sum(1 for r in rows if r[0] in ('empty', 'no-path'))
    unknown = n('unknown')
    tally = f"# {filled} filled | {stale} stale | {partial} partial | {empty} empty"
    if unknown:
        tally += f" | {unknown} unknown-kind"
    print(f"\n{tally}")

    warmed = filled + stale + partial
    if warmed == 0:
        # Fresh install: the Yen Sid nudge. Pure Python → identical on
        # macOS / WSL / Linux, so the curl|bash installer can echo it verbatim.
        first, fcfg = shown[0]
        fstate, fkind, _, _ = classify_slot(first, fcfg, stale_days)
        print("\n# 🧙 Your wallet is cold. Warm your first connector so it just "
              "keeps working:")
        print(f"#    {_next_hint(first, fstate, fkind)}")
        return

    # Point at the most warmable thing: empties first, then stales, then partials.
    def first_where(states):
        for r in rows:
            if r[0] in states:
                return r  # (state, kind, name, detail, locator)
        return None
    target = (first_where(('empty', 'no-path'))
              or first_where(('stale',)) or first_where(('partial',)))
    if target:
        _, kind, name, _, _ = target
        print(f"# Next: {_next_hint(name, target[0], kind)}")
    else:
        print("# Next: wallet fully warm -- nothing to warm.")


# ---------------------------------------------------------------------------
# login -- mints OAuth by reusing the connector's own walk; for every other
# kind it NAMES how that kind is warmed instead of pretending it can mint.
# ---------------------------------------------------------------------------
def _is_oauth_client_json(path):
    """True when path is a non-empty Google Desktop/Web OAuth client JSON."""
    try:
        p = Path(path).expanduser()
        if not p.is_file() or not (0 < p.stat().st_size <= 262144):
            return False
        data = json.loads(p.read_text(encoding='utf-8'))
        blk = (data.get('installed') or data.get('web')) if isinstance(data, dict) else None
        return isinstance(blk, dict) and bool(blk.get('client_id') and blk.get('client_secret'))
    except Exception:
        return False


def _find_oauth_client_candidate(creds_path):
    """Return newest valid local Desktop-app OAuth client JSON candidate path, or None."""
    target = Path(creds_path).expanduser().resolve() if creds_path else None
    wsl_root = Path('/mnt/c/Users')
    wsl_dl = sorted(wsl_root.glob('*/Downloads')) if wsl_root.is_dir() else []
    dirs = ([target.parent] if target else []) + [
        Path.home() / 'Downloads',
        *wsl_dl,
        Path.home() / '.config' / 'pipulate',
        Path.home() / 'repos' / 'nixos' / 'credentials',
    ]
    cands, seen = [], set()
    for d in dirs:
        if d in seen or not d.is_dir():
            continue
        seen.add(d)
        for p in d.glob('*.json'):
            low = p.name.lower()
            if (target is None or p.resolve() != target) and (
                low.startswith(('client_secret', 'credentials')) or low.endswith('_credentials.json')
            ):
                if _is_oauth_client_json(p):
                    cands.append(p)
    return max(cands, key=lambda p: p.stat().st_mtime) if cands else None


def _adopt_oauth_client_candidate(creds_path, candidate=None):
    """Copy a valid downloaded OAuth client JSON into creds_path at mode 0600."""
    if not creds_path:
        return None
    dest = Path(creds_path).expanduser()
    if _is_oauth_client_json(dest):
        return dest
    cand = Path(candidate).expanduser() if (candidate and _is_oauth_client_json(candidate)) else _find_oauth_client_candidate(dest)
    if cand is None:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(cand.read_text(encoding='utf-8'), encoding='utf-8')
    dest.chmod(0o600)
    print(f"# Adopted OAuth client JSON: {cand} -> {dest} (0600)", file=sys.stderr)
    return dest


def _connector_declares_own_credentials(slot_name):
    """True when connectors/<slot_name>.py sets literal ENSURES_OWN_CREDENTIALS = True."""
    source = Path(__file__).resolve().parent / f"{slot_name}.py"
    if not source.is_file():
        return False
    try:
        tree = ast.parse(source.read_text(encoding='utf-8'), filename=str(source))
        return any(
            isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == 'ENSURES_OWN_CREDENTIALS' for t in n.targets)
            and isinstance(n.value, ast.Constant)
            and n.value.value is True
            for n in tree.body
        )
    except Exception:
        return False


def login(slot_name, stale_days, account=None, from_warm=False):
    slot_name, account = _split_slot_account(slot_name, account)
    if not slot_name:
        die("Usage: wallet.py login <slot> [account]   (e.g. wallet.py login email)\n"
            "Run the bare scoreboard to see every slot, its kind, and state.")

    wallet = load_wallet()
    slot = wallet.get(slot_name)
    if not isinstance(slot, dict):
        slot = _materialize_declared_slot(wallet, slot_name)
    if not isinstance(slot, dict):
        names = [n for n, c in wallet.items()
                 if not n.startswith('_') and isinstance(c, dict) and c.get('auth')]
        die(f"No slot '{slot_name}' in {Path(WALLET_PATH).expanduser()}.\n"
            f"Slots: {', '.join(names) or '(none)'}")

    kind = slot.get('auth')

    # Non-oauth kinds cannot be minted here -- but say EXACTLY how each is warmed.
    if kind != _OAUTH_KIND:
        state, _, detail, locator = classify_slot(slot_name, slot, stale_days)
        mark = _MARK.get(state, '[?]')
        msg = [f"Slot '{slot_name}' is auth={kind!r} -- there is no OAuth token to mint here.",
               f"  now: {mark} {state}  ({detail})",
               f"  warm it:  {_next_hint(slot_name, state, kind)}"]
        if kind == _SERVICE_KIND:
            msg.append(f"  key path: {locator}")
        die('\n'.join(msg), code=2)

    # --- OAuth mint path: reuse the connector's own get_service() walk. ---
    creds_path = resolve_path(slot, 'credentials', 'paths.credentials')
    token_path = resolve_path(slot, 'token', 'paths.token')
    if not token_path:
        die(f"Slot '{slot_name}' declares no paths.token -- cannot mint. "
            "Fix the wallet entry first.")

    if not creds_path or not _is_oauth_client_json(creds_path):
        adopted = _adopt_oauth_client_candidate(creds_path) if (_interactive() and creds_path) else None
        if not adopted and not (_interactive() and creds_path and _connector_declares_own_credentials(slot_name)):
            cand = _find_oauth_client_candidate(creds_path)
            hint = (f"\nFound existing OAuth client JSON -- adopt it with:\n"
                    f"    cp '{cand}' '{creds_path}'"
                    if cand and creds_path else "")
            die(f"Missing credentials.json for '{slot_name}' at: "
                f"{creds_path or '(no paths.credentials declared)'}\n"
                "Download the Desktop-app OAuth client JSON from the Google Cloud\n"
                "Console and place it there (the same client the other Google\n"
                "connectors use), then re-run:\n"
                f"    warm {slot_name}{hint}")

    connector_file = Path(__file__).resolve().parent / f"{slot_name}.py"
    if not connector_file.exists():
        die(f"No connector module for slot '{slot_name}' at: {connector_file}\n"
            "The slot name must match its connector filename to reuse its walk.")

    # Steer the reused connector at THIS slot's resolved paths via declared
    # env overrides, so a non-default wallet still mints to the right place.
    for needle, value in (('paths.credentials', creds_path), ('paths.token', token_path)):
        for env_key, desc in (slot.get('env') or {}).items():
            if needle in str(desc):
                os.environ[env_key] = value

    before_state, _, _, _ = classify_slot(slot_name, slot, stale_days)
    print(f"# wallet login {slot_name} -- reusing {connector_file.name}'s own "
          "OAuth walk (this slot only)")
    print(f"# credentials : {creds_path}")
    print(f"# token       : {token_path}  [{before_state} before]\n")

    import importlib.util
    spec = importlib.util.spec_from_file_location(
        f"_wallet_connector_{slot_name}", connector_file)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        die(f"Could not load connector '{connector_file.name}': {e}")

    get_service = getattr(mod, 'get_service', None)
    if not callable(get_service):
        die(f"Connector '{connector_file.name}' exposes no get_service() to "
            "reuse; refusing to re-implement its OAuth flow here.")

    try:
        warm_fn = getattr(mod, 'warm_or_switch', None)
        if callable(warm_fn) and (from_warm or account):
            warm_fn(account=account)
        else:
            get_service()  # refresh headlessly, or browser-mint on a TTY
    except SystemExit:
        raise
    except Exception as e:
        die(f"OAuth walk for '{slot_name}' failed: {e}\n"
            "If a stale refresh token was revoked (the Testing-mode 7-day\n"
            "cliff), re-run this in a real terminal to browser-mint a fresh one.")

    after_state, _, detail, _ = classify_slot(slot_name, slot, stale_days)
    mark = _MARK.get(after_state, '[?]')
    print("\n# minted -- this slot now reads:")
    print(f"  {mark} {after_state}  {slot_name}  {detail}  {token_path}")
    if after_state == 'filled':
        print("# Done. Re-run the bare scoreboard for the whole board.")
    else:
        print(f"# Note: slot still reads '{after_state}' -- check the walk output above.")


# ---------------------------------------------------------------------------
# warm -- the verb the scoreboard implies. One dispatch per auth kind, and each
# branch DELEGATES to the mechanism that already owns that kind: oauth reuses
# login()'s connector walk, browser shells out to weblogin.py, paste kinds
# prompt once and persist to DOTENV_PATH. Nothing here re-implements an OAuth
# dance or a login page. What genuinely cannot be minted is NAMED, not faked.
# ---------------------------------------------------------------------------
def _interactive():
    """True only on a real terminal. A `! python .../wallet.py` chisel-strike
    runs non-TTY inside a compile, so warm must print a PLAN there and never
    block on input() -- otherwise it would deadlock the compile that ran it."""
    try:
        return sys.stdin.isatty() and sys.stderr.isatty()
    except Exception:
        return False


def _ask(question, secret=False):
    """One prompt. Returns '' on EOF/Ctrl-C so a skipped answer is just a skip.
    Secrets go through getpass so they never echo and never enter shell history."""
    import getpass
    try:
        return (getpass.getpass(question) if secret else input(question)).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ''


def _confirm(question, assume_yes=False):
    return True if assume_yes else _ask(f"{question} [y/N] ").lower() in ('y', 'yes')


def _looks_secret(var):
    return any(w in var.lower() for w in ('token', 'secret', 'key', 'password', 'pass'))


def _save_env(name, value):
    """Upsert NAME=value into DOTENV_PATH at 0600. Prefers python-dotenv (a
    declared dependency) for correct quoting, with a stdlib fallback so this
    file still works outside the Nix shell -- wallet.py stays import-light."""
    DOTENV_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not DOTENV_PATH.exists():
        DOTENV_PATH.touch(mode=0o600)
    os.chmod(DOTENV_PATH, 0o600)
    try:
        from dotenv import set_key
        set_key(str(DOTENV_PATH), name, value)
    except ImportError:
        lines = DOTENV_PATH.read_text(encoding='utf-8').splitlines()
        rendered = "{}='{}'".format(name, value.replace("'", "'\\''"))
        for i, line in enumerate(lines):
            if line.split('=', 1)[0].strip().replace('export ', '') == name:
                lines[i] = rendered
                break
        else:
            lines.append(rendered)
        DOTENV_PATH.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    _dotenv_names._cache = None  # the board must re-read what we just wrote


def _warm_oauth(name, stale_days, assume_yes, account=None):
    """Reuse login() verbatim. SystemExit is caught so one failed slot cannot
    abort the walk over the rest of the board."""
    tgt = f"'{name}' ({account})" if account else f"'{name}'"
    if not _confirm(f"  mint/switch/refresh OAuth for {tgt} (may open a browser)?", assume_yes):
        return 'skipped'
    try:
        login(name, stale_days, account=account, from_warm=True)
    except SystemExit as e:
        return f"login aborted (exit {e.code}) -- see its message above"
    return 'oauth walk finished'


def _warm_env(name, cfg, assume_yes, force=False):
    """bearer/basic: prompt for declared vars and persist them. The
    `env` block is documentation-as-data, so the prompt shows the wallet's own
    description and any non-secret example from `defaults`.

    FORCE (2026-08-26, receipt-convicted inside ONE compile): the offline
    scoreboard reads NAMES ONLY, so a REVOKED token still reads `filled` and
    warm's cold-gate skipped it -- `check slack` printed RED gate2 while
    `warm slack --dry-run` printed "already reads filled" in the same payload.
    Naming a slot on the command line IS the explicit act; every logical env
    requirement is re-offered. An already-present alias is re-offered by that
    name; otherwise warm offers the canonical name. Blank keeps what is there."""
    groups = _required_env_groups(cfg)
    offered = []
    for group in groups:
        present = _env_group_source(group)
        if force:
            offered.append((present[0] if present else group[0], group[0]))
        elif present is None:
            offered.append((group[0], group[0]))
    if not offered:
        return 'nothing missing'
    env_doc = cfg.get('env') or {}
    defaults = cfg.get('defaults') or {}
    print(f"  {len(offered)} value(s) -- blank keeps what is there, a paste overwrites.")
    saved = []
    unchanged = []
    for var, canonical in offered:
        desc = str(env_doc.get(canonical, '')).strip()
        if desc:
            print(f"    {var} -- {desc}")
        if defaults.get(canonical):
            print(f"    example: {defaults[canonical]}")
        secret = _looks_secret(var)
        label = f"    {var}{' (hidden)' if secret else ''} = "
        value = _ask(label, secret=secret)
        if not value:
            print(f"    kept {var}" if _env_source(var) else f"    skipped {var}")
            continue
        # THE UNCHANGED PASTE (convicted 2026-09-11, twice in one sitting).
        # A pasted value equal to the one the vault already held printed
        # "saved", and the SHADOWED block stayed silent because the shell's
        # export matched too -- so a paste copied from the WRONG app page (an
        # app of the same name registered to the other workspace) produced a
        # receipt that read as success in every world. Byte-equal is the test
        # and the value is never printed: say the string is the one already
        # on file, and that nothing moved.
        # WITNESSED the same day, first live run: the third paste printed
        # UNCHANGED, and that line -- not any Slack page -- is what sent the
        # operator to check which workspace the browser was signed into. The
        # app being copied from was the control workspace's, and the
        # corporate app was never approved. A no-op that speaks ended in one
        # run what two silent "saved" lines had let run for an hour.
        if value == _dotenv_pairs().get(var):
            print(f"    UNCHANGED {var}: the value pasted is byte-identical to what "
                  "the vault already holds -- nothing moved. If you meant a "
                  "different workspace, you copied from the wrong app page.")
            unchanged.append(var)
            continue
        _save_env(var, value)
        saved.append(var)
    if not saved:
        if unchanged:
            return f"unchanged {', '.join(unchanged)} (same value already on file)"
        return 'nothing entered'
    return f"saved {', '.join(saved)} → {DOTENV_PATH}"


def _warm_browser(name, cfg, assume_yes):
    """browser_session: hand off to weblogin.py, which already owns the
    persistent-profile format. Confirm first -- this pops a real window, and the
    human must either log in or simply dismiss it."""
    profile = (cfg.get('paths') or {}).get('profile') or name
    site = (cfg.get('defaults') or {}).get('site')
    if not site:
        # Never guess a hostname from a slot name (vendor_browser is not a domain).
        site = _ask(f"  no defaults.site declared for '{name}' -- site to open (blank skips): ")
        if not site:
            return 'skipped (no site declared)'
    if not _confirm(f"  open {site} in profile '{profile}'?", assume_yes):
        return 'skipped'
    script = REPO_ROOT / 'scripts' / 'weblogin.py'
    if not script.exists():
        return f"weblogin.py not found at {script}"
    print(f"  → {Path(sys.executable).name} {script.relative_to(REPO_ROOT)} {site} --profile {profile}")
    print("    Log in (or just dismiss it), then CLOSE the window to continue.")
    import subprocess
    try:
        rc = subprocess.call([sys.executable, str(script), site, '--profile', profile])
    except OSError as e:
        return f"could not run weblogin.py: {e}"
    return 'weblogin finished' if rc == 0 else f"weblogin exited {rc}"


def _warm_service(name, cfg):
    """service_account_file: genuinely un-mintable from here. Say so, and say
    exactly where the downloaded key must land."""
    key = resolve_path(cfg, 'service_account', 'paths.service_account')
    return ("cannot mint -- download the service-account JSON (Google Cloud "
            f"Console → IAM → Service Accounts) to {key or '(declare paths.service_account)'}")


def _warm_mcp(name, cfg, assume_yes):
    """mcp_oauth: delegate to mcp_warm.py, which owns the OAuth 2.1 dance.

    THE DECISION FILE IS THE DERIVED FILE -- the same file the offline
    scoreboard stats -- so this verb's reader and that board's reader can
    never drift onto different files (the VAULT_ENV conviction, applied to
    tokens). Derived file present with a refresh_token: headless refresh
    (the Cinderella rung). Anything else -- absent, unreadable, or
    refresh-less -- runs the browser PKCE mint, which WRITES the derived
    path. A credential living only in the pre-derivation
    mcp_vendor_token.json therefore migrates on its first warm here, and
    the offline board's under-reporting of it ends. Reading the token
    file's bytes is legal in THIS verb (warm already handles secret
    values); the offline scoreboard still never does.
    """
    resource = (cfg.get('defaults') or {}).get('resource')
    if not resource:
        return 'skipped (no defaults.resource declared)'
    script = Path(__file__).resolve().parent / 'mcp_warm.py'
    if not script.exists():
        return f"mcp_warm.py not found at {script}"
    tok = token_path_for(resource)
    can_refresh = False
    if tok.is_file():
        try:
            record = json.loads(tok.read_text(encoding='utf-8'))
            can_refresh = isinstance(record, dict) and bool(record.get('refresh_token'))
        except (OSError, ValueError):
            can_refresh = False
    failed = None
    if can_refresh:
        print(f"  → {Path(sys.executable).name} {script.name} {resource} --refresh   (headless)")
        try:
            rc = subprocess.call([sys.executable, str(script), resource, '--refresh'])
        except OSError as e:
            return f"could not run mcp_warm.py: {e}"
        if rc == 0:
            return 'refreshed headlessly'
        failed = rc
    if failed is not None:
        question = f"  refresh exited {failed} -- run the browser mint for {resource} instead?"
    else:
        question = f"  mint OAuth for {resource} (opens a browser)?"
    if not _confirm(question, assume_yes):
        return 'skipped' if failed is None else f"refresh exited {failed}; browser mint declined"
    print(f"  → {Path(sys.executable).name} {script.name} {resource}")
    print(f"    Authorize in the browser; the token lands at {tok}")
    try:
        rc = subprocess.call([sys.executable, str(script), resource])
    except OSError as e:
        return f"could not run mcp_warm.py: {e}"
    return 'browser mint finished' if rc == 0 else f"mcp_warm exited {rc}"


def _apex_label(url):
    """The per-domain profile NAME the `?` lane resolves, derived from a URL
    or host: app.vendor.com -> vendor, vendor.atlassian.net -> atlassian.

    DUPLICATED, NOT IMPORTED. tools/scraper_tools.py derives its own slug for
    uc_profiles/<apex-label>, and the WET contract forbids reaching into it;
    the two derivations are compared by probe, never trusted. Both browser
    slots in the wallet (vendor, semrush) already obey this rule, which is
    what lets an ad-hoc URL warm land exactly where a later `?URL` looks.
    Naive on multi-part TLDs exactly as _apex is, and for the same reason.
    """
    return _apex(url).split('.')[0]


def _warm_url(url, stale_days, assume_yes=False, dry_run=False):
    """warm <http(s)://...>: log into ANY site, no wallet slot required.

    THE URL IS WHAT THE HUMAN HAS (2026-09-10; jira.py's normalize_query
    rule, applied to logins). A Jira issue link is a login wall until the
    per-domain profile holds an Atlassian session, and no slot in
    connectors.json says `atlassian`, so `warm` answered "No slot" -- a
    message telling the human to edit a config before they could log in.
    The slot is now SYNTHESIZED from the address: profile = apex label,
    site = the URL itself, and the browser_session machinery that already
    exists (_warm_browser -> weblogin.py, classify_slot, check_browser_slot)
    runs on it unchanged, so this verb and the `check` board cannot disagree
    about where a profile lives. Nothing is written to the wallet; the
    breadcrumb names the slot to add if the site belongs on the board.
    """
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    host = urlparse(url).netloc or url
    label = _apex_label(url)
    cfg = {'auth': _BROWSER_KIND, 'paths': {'profile': label},
           'defaults': {'site': url}}
    state, _kind, detail, locator = classify_slot(label, cfg, stale_days)
    print("# wallet warm -- slot synthesized from a URL, nothing read from the wallet")
    print(f"# url:     {url}")
    print(f"# profile: {locator}")
    print(f"# ? lane:  resolves uc_profiles/{label} for {_apex(url)}, so a later "
          f"?{url} crawl inherits this login\n")
    print(f"  {_MARK.get(state, '[?]')} {state:<7}  browser   {label:<14}  {detail}")
    if dry_run:
        print("\n# --dry-run: nothing prompted, opened, or written.")
        return
    if not _interactive():
        print("\n# Not a TTY -- refusing to open a browser, because a `!` chisel-strike")
        print("# must never block the compile that embedded it. In a real terminal:")
        print(f"#    python connectors/wallet.py warm '{url}'")
        return
    print("\n" + "-" * 70)
    note = _warm_browser(label, cfg, assume_yes)
    after, _kind, adetail, _loc = classify_slot(label, cfg, stale_days)
    print("\n" + "-" * 70)
    print("# after warming:")
    print(f"  {_MARK.get(after, '[?]')} {after:<7}  browser   {label:<14}  {adetail}")
    print(f"        ↳ {note}")
    # The cheapest honest verdict, from cookie metadata alone: a live HttpOnly
    # cookie for the apex means a server set a session; a window that was
    # merely opened and dismissed reds with exactly that sentence. THE NAME
    # IS THE WARM ARGUMENT: a RED line ends in `warm <name>`, and for a
    # synthesized slot the only name that command accepts is the URL.
    code, line = check_browser_slot(url, cfg)
    print(f"  {_LIVE_MARK.get(code, '⚪')} {line}")
    slot = {label: {'auth': _BROWSER_KIND, 'paths': {'profile': label},
                    'defaults': {'site': host}}}
    print(f"\n# Next: put   ?{url}   in adhoc.txt for an authenticated crawl.")
    print("#       To keep this site on the check board, add to connectors.json:")
    print(f"#       {json.dumps(slot)[1:-1]}")


def warm(slot_name, stale_days, assume_yes=False, dry_run=False, account=None):
    """Walk every not-filled slot (or just one) and actually warm it.

    AN ADDRESS IS NOT A SLOT NAME. Anything with a scheme or a dot in it
    routes to _warm_url, which synthesizes a browser_session slot from the
    address; the wallet is neither consulted nor written. Checked first so
    the "No slot" die() below cannot fire at a URL that was never a slot.
    """
    slot_name, account = _split_slot_account(slot_name, account)
    if slot_name and ('://' in slot_name or '.' in slot_name):
        return _warm_url(slot_name, stale_days, assume_yes, dry_run)
    wallet = load_wallet()
    if slot_name and not isinstance(wallet.get(slot_name), dict):
        _materialize_declared_slot(wallet, slot_name, write=not dry_run)
    slots = [(n, c) for n, c in wallet.items()
             if not n.startswith('_') and isinstance(c, dict) and c.get('auth')]
    if slot_name:
        picked = [(n, c) for n, c in slots if n == slot_name]
        if not picked:
            die(f"No slot '{slot_name}' in {Path(WALLET_PATH).expanduser()}.\n"
                f"No literal AUTH_SLOT was found in connectors/{slot_name}.py.\n"
                f"Slots: {', '.join(n for n, _ in slots) or '(none)'}")
        slots = picked

    cold = []
    for n, c in slots:
        state, kind, detail, _loc = classify_slot(n, c, stale_days)
        # An explicitly NAMED slot always enters the list. classify_slot is
        # offline and names-only, so for an env kind it prints `filled` in the
        # world where the token works AND in the world where the service
        # revoked it -- the same printout in both, which makes it a ritual and
        # not a probe for THIS decision. `check` is the instrument that can
        # tell those worlds apart; naming a slot is how you say you ran it.
        if state != 'filled' or slot_name:
            cold.append((n, c, state, kind, detail))

    print("# wallet warm -- the verb the scoreboard implies")
    print(f"# wallet:  {Path(WALLET_PATH).expanduser()}")
    print(f"# secrets: {DOTENV_PATH}  (0600, out of git)\n")

    if not cold:
        scope = f"slot '{slot_name}'" if slot_name else 'every slot'
        print(f"# Nothing to warm -- {scope} already reads filled.")
        return

    print(f"# {len(cold)} slot(s) to warm:")
    for n, _c, state, kind, detail in cold:
        print(f"  {_MARK.get(state, '[?]')} {state:<7}  "
              f"{_KIND_LABEL.get(kind, kind):<8}  {n:<14}  {detail}")

    if dry_run:
        print("\n# --dry-run: nothing prompted, opened, or written.")
        return

    if not _interactive():
        target = f" {slot_name}" if slot_name else ''
        print("\n# Not a TTY -- refusing to prompt, because a `!` chisel-strike must")
        print("# never block the compile that embedded it. In a real terminal:")
        print(f"#    python connectors/wallet.py warm{target}")
        return

    results = []
    for n, c, state, kind, _detail in cold:
        print("\n" + "-" * 70)
        print(f"{_MARK.get(state, '[?]')} {n}  ({_KIND_LABEL.get(kind, kind)}, was {state})")
        if kind == _OAUTH_KIND:
            note = _warm_oauth(n, stale_days, assume_yes, account=account)
        elif kind in _ENV_KINDS:
            note = _warm_env(n, c, assume_yes, force=bool(slot_name))
        elif kind == _BROWSER_KIND:
            note = _warm_browser(n, c, assume_yes)
        elif kind == _MCP_KIND:
            note = _warm_mcp(n, c, assume_yes)
        elif kind == _SERVICE_KIND:
            note = _warm_service(n, c)
        else:
            note = f"unrecognized auth kind {kind!r} -- fix connectors.json"
        after, akind, adetail, _al = classify_slot(n, c, stale_days)
        results.append((after, akind, n, adetail, note))

    print("\n" + "-" * 70)
    print("# after warming:")
    for after, akind, n, adetail, note in results:
        print(f"  {_MARK.get(after, '[?]')} {after:<7}  "
              f"{_KIND_LABEL.get(akind, akind):<8}  {n:<14}  {adetail}")
        print(f"        ↳ {note}")
    # A PASTE IS CHECKED WHEN IT LANDS (2026-10-03, the operator's rule): the
    # live check runs for every env slot that now reads filled, so a bad paste
    # fails here, in seconds, and not in the middle of a walk.
    live_cfgs = dict(slots)
    for after, akind, n, adetail, note in results:
        if akind in _ENV_KINDS and after == 'filled':
            code, line = check_slot(n, live_cfgs[n])
            print(f"  {_LIVE_MARK.get(code, '⚪')} {line}")
            if code == 1:
                print(f"        ↳ not accepted: python connectors/wallet.py warm {n}")
    # THE TALLY COUNTS THE OFFLINE BOARD, WHICH CANNOT SEE A REVOKED TOKEN.
    # Witnessed 2026-08-26 in the same output that first printed the SHADOWED
    # block: this line read "1 warmed | 0 still cold" three lines above a
    # warning saying the value just pasted would not be read by anything.
    # "warmed" is a verb naming an act and no code here performed it --
    # classify_slot only re-read the NAMES. Say what was counted; `check` is
    # the verb that can say what the services accept.
    still = [r for r in results if r[0] != 'filled']
    print(f"\n# {len(results) - len(still)} filled | {len(still)} still cold "
          "(offline board -- run bare `warm` or `warm check` to see what the services accept)")
    if any(r[1] in _ENV_KINDS for r in results):
        print(f"# Saved to {DOTENV_PATH}. The CHECK board injects that file into")
        print("# every connector it runs, so type `warm` again RIGHT NOW to watch")
        print("# a PREVIOUSLY-UNSET var go green -- no shell restart needed.")
        print("# AN OVERWRITE IS DIFFERENT. _check_env puts os.environ LAST, and")
        print("# the flake sources the vault ONCE at shell entry, so a stale")
        print("# export outranks the value you just pasted. Connectors typed by")
        print("# hand (`slack`, `jira`) read os.environ only and never see it.")
        _by_name = dict(slots)
        _vault_now = _dotenv_pairs()
        _shadowed = []
        for _after, _akind, _n, _adetail, _note in results:
            if _akind not in _ENV_KINDS:
                continue
            for _group in _required_env_groups(_by_name.get(_n) or {}):
                _selected = _env_group_source(_group)
                if not _selected:
                    continue
                _var, _source = _selected
                _live = os.environ.get(_var)
                _stored = _vault_now.get(_var)
                if _live and _stored and _live != _stored:
                    _shadowed.append((_n, _var))
        if _shadowed:
            print("#")
            print("# SHADOWED -- this shell exported an OLDER value than the vault")
            print("# now holds, so `check` and every connector will keep reading")
            print("# the credential the service already rejected:")
            for _n, _var in _shadowed:
                print(f"#   {_n}: {_var}")
            print("# IGNITION:  exit   then   nix develop")
    print("# Re-run the bare scoreboard for the whole board.")


# ---------------------------------------------------------------------------
# check -- the LIVE lane. Every other verb here is offline; this one spends
# exactly one bounded API call per enrolled slot to answer the only question
# a stat() cannot: does the service accept this credential RIGHT NOW.
# ---------------------------------------------------------------------------
CHECK_TIMEOUT = 20      # each connector budgets 15s; this is the outer fence
CHECK_WORKERS = 8       # slots are subprocesses, so this is pure I/O overlap
_LIVE_MARK = {0: '✅', 1: '🛑'}


def _dotenv_pairs():
    """NAME -> value from the vault. Quotes are stripped because _save_env
    prefers python-dotenv's set_key, which writes them.

    This function and _check_env are the ONLY places in this file that touch a
    secret's VALUE. Nothing here prints, logs, or returns one to the renderer.
    """
    pairs = {}
    try:
        for line in DOTENV_PATH.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            name, value = line.split('=', 1)
            name = name.strip()
            if name.lower().startswith('export '):
                name = name[len('export '):].strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if name:
                pairs[name] = value
    except OSError:
        pass
    return pairs


def _check_env():
    """The environment each `--check` subprocess inherits: this process's env
    with the vault layered UNDER it, so an already-exported value wins --
    matching the flake's own precedence exactly.

    Without this, a token pasted by `warm` sixty seconds ago is invisible to
    the very board that asked for it, and you would have to exit and re-enter
    the shell between every single credential. The whole point of the game is
    to type one word, fix a red, and type the word again.
    """
    return {**_dotenv_pairs(), **os.environ}


# ---------------------------------------------------------------------------
# browser_session -- checked HERE, by auth kind, never by filename. A browser
# profile is not a gateway, so "no connector module (semrush.py)" was a message
# telling the human to go write a program that should not exist.
# ---------------------------------------------------------------------------
_CHROME_EPOCH_OFFSET = 11644473600  # seconds between 1601-01-01 and 1970-01-01


def _apex(site):
    """Registrable-ish apex from a slot's defaults.site. Naive on multi-part
    TLDs (co.uk), which only ever WIDENS the match -- never narrows it."""
    host = site.split('://')[-1].split('/')[0].split(':')[0].lower()
    if host.startswith('www.'):
        host = host[4:]
    labels = [part for part in host.split('.') if part]
    return '.'.join(labels[-2:]) if len(labels) > 2 else host


def _cookie_db(profile_dir):
    """Chrome has relocated this file before; try every layout we have seen."""
    for rel in ('Default/Network/Cookies', 'Default/Cookies',
                'Network/Cookies', 'Cookies'):
        candidate = profile_dir / rel
        if candidate.exists():
            return candidate
    return None


def check_browser_slot(name, cfg):
    """SELECT 1 for a browser_session slot, from cookie METADATA alone.

    Probe-witnessed 2026-07-23: the profile's Cookies SQLite opens read-only
    with the browser closed, host_key and expires_utc are PLAINTEXT, and every
    secret sits in encrypted_value while value is empty. So a login is
    checkable without decrypting anything, without CDP, and without launching a
    browser -- which is the point, since a browser per row is the exact opposite
    of slamming through the board.

    THE HTTPONLY DISCRIMINATOR (a labeled heuristic, never a proof): that same
    probe found the ONLY cookies present for both domains were _ga, ttcsid, and
    kndctr_* -- analytics, set by page JavaScript on a mere VISIT. Greening on
    "any unexpired cookie" would therefore report a login that never happened,
    the precise false-green this board exists to refuse. Page JavaScript cannot
    set an HttpOnly cookie; it arrives in a server's Set-Cookie header. That
    difference is readable in the same table, so GREEN requires at least one
    LIVE HttpOnly cookie for the slot's apex, and a profile that was browsed
    but never logged into reds with exactly that sentence.
    """
    profile = (cfg.get('paths') or {}).get('profile') or name
    site = (cfg.get('defaults') or {}).get('site')
    if not site:
        return 1, (f"{name} RED gate1: slot declares no defaults.site, so "
                   "there is no domain to check")
    profile_dir = REPO_ROOT / 'data' / 'uc_profiles' / profile
    db = _cookie_db(profile_dir)
    if db is None:
        return 1, (f"{name} RED gate1: no cookie store under {profile_dir} -- "
                   f"run `python connectors/wallet.py warm {name}`")
    apex = _apex(site)
    now = int((time.time() + _CHROME_EPOCH_OFFSET) * 1_000_000)
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        try:
            rows = conn.execute(
                "SELECT host_key, is_httponly, has_expires, expires_utc "
                "FROM cookies"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 1, (f"{name} RED gate2: cookie store unreadable ({e}) -- close "
                   "the browser, which locks a live profile")
    mine = [r for r in rows if str(r[0]).lstrip('.').endswith(apex)]
    if not mine:
        return 1, (f"{name} RED gate2: profile '{profile}' holds no cookies "
                   f"for {apex} at all -- never visited, never logged in")
    live = [r for r in mine if not r[2] or r[3] > now]
    if not live:
        return 1, (f"{name} RED gate2: all {len(mine)} cookies for {apex} have "
                   f"expired -- run `wallet.py warm {name}`")
    session = [r for r in live if r[1]]
    if not session:
        return 1, (f"{name} RED gate2: {len(live)} live cookies for {apex} but "
                   "none HttpOnly -- the site was VISITED, not logged into")
    dated = [r[3] for r in session if r[2] and r[3] > now]
    when = ''
    if dated:
        days = (min(dated) / 1_000_000 - _CHROME_EPOCH_OFFSET - time.time()) / 86400
        when = f", soonest expiry {days:.0f}d"
    return 0, (f"{name} GREEN {len(session)} HttpOnly cookie(s) for {apex} in "
               f"profile '{profile}' ({len(live)} live total{when})")


def check_mcp_slot(name, cfg):
    """SELECT 1 for an mcp_oauth slot: refresh, then check, both delegated.

    DISPATCH BY KIND, mirroring check_browser_slot: an mcp_oauth slot is a
    remote server plus a derived token file, not a connector module, so the
    filename lookup would demand a vendor_mcp.py that should never exist.

    THE CHAIN IS THE CHECK (the combination-lock rule, banked 2026-08-30):
    this credential class mints access tokens shorter-lived than the human
    loop -- 300 seconds, witnessed -- so a bare `mcp.py --check` would read
    RED gate2 (401) for a perfectly healthy credential almost every time.
    The durable credential is the REFRESH token, and the Google oauth slots
    already green exactly this way: their connectors' get_service() refreshes
    transparently inside their own --check. So: best-effort
    `mcp_warm.py <resource> --refresh` first (headless by design), then
    `mcp.py <resource> --check`. The check's exit code is the whole verdict,
    so a still-live token or an env-lane token can green even when the
    refresh half fails, and a dead refresh surfaces as the check's own RED.

    stderr caveat: mcp.py's atexit FDR-receipt line lands AFTER the RED gate
    line, so the diagnostic is the last line STARTING with 'mcp RED', never
    blindly stderr's tail.
    """
    resource = (cfg.get('defaults') or {}).get('resource')
    if not resource:
        return 1, (f"{name} RED gate1: slot declares no defaults.resource, "
                   "so there is no server to check")
    here = Path(__file__).resolve().parent
    check_script = here / 'mcp.py'
    warm_script = here / 'mcp_warm.py'
    if not check_script.exists():
        return 2, f"no client module ({check_script.name})"
    env = _check_env()
    if warm_script.exists():
        try:
            subprocess.run(
                [sys.executable, str(warm_script), resource, '--refresh'],
                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                timeout=CHECK_TIMEOUT, env=env,
            )
        except (subprocess.TimeoutExpired, OSError):
            pass  # the check below is the verdict; a dead refresh reds there
    try:
        proc = subprocess.run(
            [sys.executable, str(check_script), resource, '--check'],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=CHECK_TIMEOUT, env=env,
        )
    except subprocess.TimeoutExpired:
        return 1, f"{name} RED gate2: no answer within {CHECK_TIMEOUT}s"
    except OSError as e:
        return 2, f"could not run {check_script.name}: {e}"
    if proc.returncode == 0:
        out = [ln for ln in (proc.stdout or '').strip().splitlines()
               if ln.strip() and not ln.lstrip().startswith('#')]
        return 0, out[-1] if out else f"{name} GREEN"
    gates = [ln.strip() for ln in (proc.stderr or '').strip().splitlines()
             if ln.strip().startswith('mcp RED')]
    if gates:
        return 1, gates[-1]
    return 1, f"{name} RED (exit {proc.returncode}, no gate line)"


def check_slot(name, cfg=None):
    """Check one slot. Returns (code, line).

    DISPATCH IS ON AUTH KIND, never on filename. A browser_session slot is a
    Chrome profile, not a gateway, and routing it through the connector lookup
    produced "no connector module (semrush.py)" -- a message instructing the
    human to write a program that should never exist. File and env kinds shell
    out to a connector; browser kinds are answered here, by the file that
    already knows where the profile lives.

    THE EXIT-CODE PROTOCOL, one layer out: nothing here parses a connector's
    stdout to DECIDE anything -- the exit code is the whole answer. A connector
    may reword its receipt freely, and this renderer can be swapped for Rich
    or Textual, and neither can ever come to disagree with the other.

    0 = GREEN, 1 = RED, anything else = this slot has no `--check` yet
    (argparse exits 2). An uninstrumented slot renders UNCHECKED, never red:
    a missing instrument is not a failing credential. It does block GOLD,
    because surfacing exactly that gap is what the board is for.

    stdin is /dev/null and the timeout is hard, so no connector can hang the
    board on a prompt or a stalled socket.
    """
    if (cfg or {}).get('auth') == _BROWSER_KIND:
        return check_browser_slot(name, cfg)
    if (cfg or {}).get('auth') == _MCP_KIND:
        return check_mcp_slot(name, cfg)
    script = Path(__file__).resolve().parent / f"{name}.py"
    if not script.exists():
        return 2, f"no connector module ({script.name})"
    try:
        proc = subprocess.run(
            [sys.executable, str(script), '--check'],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=CHECK_TIMEOUT, env=_check_env(),
        )
    except subprocess.TimeoutExpired:
        return 1, f"{name} RED gate2: no answer within {CHECK_TIMEOUT}s"
    except OSError as e:
        return 2, f"could not run {script.name}: {e}"
    out = [ln for ln in (proc.stdout or '').strip().splitlines() if ln.strip()]
    err = [ln for ln in (proc.stderr or '').strip().splitlines() if ln.strip()]
    if proc.returncode == 0:
        return 0, out[-1] if out else f"{name} GREEN"
    if proc.returncode == 1:
        return 1, err[-1] if err else f"{name} RED (no diagnostic)"
    return 2, 'no --check yet -- this connector has no health probe'


def board(wallet, slot_name):
    """The red/green game: one live call per enrolled slot, GOLD at all-green.

    ENROLLMENT is what keeps the game winnable. A slot nobody intends to use
    -- a service account, an untested vendor -- would otherwise sit red or
    unchecked forever, making GOLD unreachable and draining the color of all
    meaning. Set "enrolled": false on such a slot in connectors.json and it
    is benched: shown, never scored. An absent flag defaults to enrolled.

    Slots run in parallel because the whole point is to type one word, see
    what is red, fix it, and type the word again.

    A URL IS ITS OWN ROW (2026-09-10). `check <URL>` synthesizes the same
    browser_session slot `warm <URL>` did and reads its cookie verdict
    offline, so the line a warm ended with can be re-read without reopening
    a browser and without a wallet edit -- the crawl-side pre-check before a
    `?URL` line goes into adhoc.txt. The exit code is that row's verdict.
    """
    if slot_name and ('://' in slot_name or '.' in slot_name):
        url = slot_name
        if not url.startswith(('http://', 'https://')):
            url = 'https://' + url
        label = _apex_label(url)
        cfg = {'auth': _BROWSER_KIND, 'paths': {'profile': label},
               'defaults': {'site': url}}
        print("# wallet check -- one browser_session row synthesized from a URL")
        print(f"# profile: {REPO_ROOT / 'data' / 'uc_profiles' / label}\n")
        code, line = check_browser_slot(url, cfg)
        print(f"  {_LIVE_MARK.get(code, '⚪')} browser   {line}")
        return code
    slots = [(n, c) for n, c in wallet.items()
             if not n.startswith('_') and isinstance(c, dict) and c.get('auth')]
    if slot_name:
        slots = [(n, c) for n, c in slots if n == slot_name]
        if not slots:
            die(f"No slot '{slot_name}' in {Path(WALLET_PATH).expanduser()}.\n"
                f"Run: python connectors/wallet.py warm {slot_name}\n"
                "If the connector declares AUTH_SLOT, warm materializes it first.")
    enrolled = [(n, c) for n, c in slots if c.get('enrolled', True)]
    benched = [(n, c) for n, c in slots if not c.get('enrolled', True)]

    print("# wallet check -- LIVE credential board (one bounded call per slot)")
    print(f"# wallet: {Path(WALLET_PATH).expanduser()}")
    print("# green means the service accepted this credential just now, "
          "not merely that a token exists\n")

    results = {}
    if enrolled:
        with ThreadPoolExecutor(max_workers=CHECK_WORKERS) as pool:
            futures = [(n, pool.submit(check_slot, n, c)) for n, c in enrolled]
            for n, fut in futures:
                results[n] = fut.result()

    width = max([len(n) for n, _ in slots] + [4])
    green = red = unchecked = 0
    for n, cfg in enrolled:
        code, line = results[n]
        kind = str(_KIND_LABEL.get(cfg.get('auth'), cfg.get('auth')))
        print(f"  {_LIVE_MARK.get(code, '⚪')} {n.ljust(width)}  {kind:<8}  {line}")
        if code == 0:
            green += 1
        elif code == 1:
            red += 1
        else:
            unchecked += 1
    for n, cfg in benched:
        kind = str(_KIND_LABEL.get(cfg.get('auth'), cfg.get('auth')))
        print(f"  ·  {n.ljust(width)}  {kind:<8}  benched "
              '("enrolled": false in the wallet)')

    total = len(enrolled)
    tally = f"\n# {green} green | {red} red | {unchecked} unchecked"
    if benched:
        tally += f" | {len(benched)} benched"
    print(tally)
    if total and green == total:
        print(f"# 🏆 GOLD -- every enrolled credential ({green}/{total}) is live.")
        return 0
    if red:
        print("# Fix a red:  python connectors/wallet.py warm <slot>")
    if unchecked:
        print("# An unchecked slot blocks GOLD on purpose: give it a --check, "
              'or bench it with "enrolled": false.')
    return 1


def _delete_slot_account(slot_name, account, dry_run=False):
    """Forward banked-account deletion to a connector that supports --delete."""
    slot_name, tail_acct = _split_slot_account(slot_name)
    account = account or tail_acct
    slot_name = slot_name or 'gmail'
    if not account:
        die(f"Usage: warm {slot_name} --delete <account>")
    script = Path(__file__).resolve().parent / f"{slot_name}.py"
    if not script.is_file():
        die(f"No connector module for slot '{slot_name}' at: {script}")
    if dry_run:
        print(f"# --dry-run: would run {script.name} --delete {account}")
        return 0
    return subprocess.call([sys.executable, str(script), '--delete', account], env=_check_env())


def main():
    parser = argparse.ArgumentParser(
        description="Scoreboard, live check, and warmer for the Pipulate wallet.")
    parser.add_argument('command', nargs='?', default=None,
                        help="omit for the OFFLINE scoreboard; 'check [slot]' "
                             "plays the LIVE red/green game; 'warm [slot]' "
                             "warms what is cold; 'login <slot>' mints one "
                             "oauth slot.")
    parser.add_argument('slot', nargs='?', default=None,
                        help="slot name for 'login' / 'warm' (e.g. gmail).")
    parser.add_argument('-y', '--yes', action='store_true',
                        help="skip per-slot confirmations (still prompts for "
                             "values warm cannot invent).")
    parser.add_argument('--dry-run', action='store_true',
                        help="'warm' lists what it WOULD do, then stops.")
    parser.add_argument('-n', '--max', type=int, default=25,
                        help='Max slots to show per THE PROBE ECONOMY RULE '
                             '(default: 25).')
    parser.add_argument('--stale-days', type=int, default=7,
                        help='mtime age (days) above which oauth/browser slots '
                             'read stale (default: 7 -- the Testing-mode cliff).')
    parser.add_argument('account', nargs='?', default=None,
                        help="optional account alias/email for oauth slots "
                             "(e.g. 'warm email personal' or 'warm email work').")
    parser.add_argument('extra', nargs='?', default=None, help=argparse.SUPPRESS)
    parser.add_argument('--delete', '--forget', dest='delete_account', metavar='ACCOUNT',
                        help="remove a banked OAuth account (e.g. 'warm email --delete work').")
    args = parser.parse_args()

    if args.delete_account:
        target_slot = args.slot if args.command in ('warm', 'login', 'delete', 'forget') else args.command
        sys.exit(_delete_slot_account(target_slot, args.delete_account, dry_run=args.dry_run))
    if args.command in ('delete', 'forget'):
        sys.exit(_delete_slot_account(args.slot, args.account, dry_run=args.dry_run))
    if args.command in (None, 'scoreboard', 'status'):
        scoreboard(load_wallet(), args.max, args.stale_days)
    elif args.command in ('check', 'board'):
        sys.exit(board(load_wallet(), _split_slot_account(args.slot)[0]))
    elif args.command == 'login':
        login(args.slot, args.stale_days, account=args.account)
    elif args.command == 'warm':
        if args.slot in ('check', 'board'):
            sys.exit(board(load_wallet(), _split_slot_account(args.account)[0]))
        if args.slot in ('delete', 'forget'):
            sys.exit(_delete_slot_account(args.account, args.extra, dry_run=args.dry_run))
        if args.account in ('delete', 'forget') and args.extra:
            sys.exit(_delete_slot_account(args.slot, args.extra, dry_run=args.dry_run))
        warm(args.slot, args.stale_days, assume_yes=args.yes, dry_run=args.dry_run, account=args.account)
    elif '://' in args.command or '.' in args.command:
        # A bare address as the verb: `wallet.py https://...` is `warm <URL>`
        # whichever shell word carries it, so a wrapper forwarding "$@" raw
        # and a human typing the address first both land in _warm_url.
        warm(args.command, args.stale_days, assume_yes=args.yes, dry_run=args.dry_run)
    else:
        die(f"Unknown command: {args.command}\n"
            "Usage: wallet.py                 (offline scoreboard)\n"
            "       wallet.py check [slot]    (LIVE red/green board)\n"
            "       wallet.py warm [slot]     (warm every cold slot, per kind)\n"
            "       wallet.py warm <URL>      (log into ANY site; profile = apex label)\n"
            "       wallet.py login <slot>    (mint one oauth slot)")


if __name__ == '__main__':
    main()
