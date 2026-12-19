#!/usr/bin/env python3
# connectors/gmail.py
"""
gmail.py -- Bring an email thread or a sender's threads into context.

A Unix-philosophy gateway to the Gmail API for Prompt Fu context.

Two golden-path modes, auto-detected from the single positional argument:

  python connectors/gmail.py user@domain.com   # LIST: recent threads involving them
  python connectors/gmail.py <thread_id>       # FETCH: full clean transcript of a thread

Designed to be dropped into foo_files.py as a `!` chisel-strike, e.g.:

  ! python connectors/gmail.py michael.levin@vendor.com
  ! python connectors/gmail.py 18f4ad923b1c83e2

A subject search and a Gmail web thread URL are also accepted:

  python connectors/gmail.py 'SM Store Locator upgrade'                      # SEARCH by subject
  python connectors/gmail.py 'https://mail.google.com/mail/u/0/#all/<hexId>'  # FETCH via URL

Disambiguation rule (checked in this order): an argument starting with http(s)
is a Gmail web URL (FETCH the hex thread id in its fragment; a legacy
#all/<hexId> or #label/<hexId> URL carries one, while an opaque FMfcg... web id
cannot be converted and fails loud, pointing you at subject search); an argument
containing '@' is an email address (LIST); an argument with whitespace, or any
non-hex bare token, is a subject SEARCH; a bare hex token is a thread id (FETCH).

A subject SEARCH prints the COMPLETE transcript of every matching thread -- the
same output a thread id gives, attachments included -- so an exact subject drops
the whole discussion into context. Add --list for a lighter snippet browse-list.

Auth:
  - App identity:  ~/.config/pipulate/credentials.json (override: PIPULATE_GMAIL_CREDENTIALS)
  - User session:  ~/.config/pipulate/gmail_token.json (override: PIPULATE_GMAIL_TOKEN)

The first run must happen INTERACTIVELY in a real terminal so the one-time
browser OAuth handshake can mint the durable token. After that, runs inside
foo_files (captured stdout, no TTY) refresh the token silently and never block.
"""

import os
import re
import sys
import json
import base64
import io
import time
import shutil
import argparse
import subprocess
import webbrowser
import contextlib
import html as html_lib
from pathlib import Path
from datetime import datetime

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']

REPO_ROOT = Path(__file__).resolve().parent.parent
CREDS_PATH = os.environ.get('PIPULATE_GMAIL_CREDENTIALS') or str(
    Path.home() / '.config' / 'pipulate' / 'credentials.json'
)
TOKEN_PATH = os.environ.get('PIPULATE_GMAIL_TOKEN') or str(
    Path.home() / '.config' / 'pipulate' / 'gmail_token.json'
)

# Non-secret wallet metadata. wallet.py reads this literal through AST without
# importing Gmail; Gmail itself remains the sole owner of its OAuth mechanism.
AUTH_SLOT = {
    "auth": "oauth_token_file",
    "paths": {
        "credentials": "~/.config/pipulate/credentials.json",
        "token": "~/.config/pipulate/gmail_token.json",
    },
    "env": {
        "PIPULATE_GMAIL_CREDENTIALS": "optional override for paths.credentials",
        "PIPULATE_GMAIL_TOKEN": "optional override for paths.token",
    },
}
ENSURES_OWN_CREDENTIALS = True

_GCP_STEPS = (
    ("Step 1 of 4 — Create a personal Google Cloud project",
     "https://console.cloud.google.com/projectcreate",
     "Create a project (for example, My Local AI), then come back here."),
    ("Step 2 of 4 — Enable the Gmail API on that project",
     "https://console.cloud.google.com/apis/library/gmail.googleapis.com",
     "Click Enable on the Gmail API page, then come back here."),
    ("Step 3 of 4 — Set External Testing & add your Gmail under Test users",
     "https://console.cloud.google.com/auth/audience",
     "Pick External in Testing mode and add your own Gmail address under Test users."),
    ("Step 4 of 4 — Create a Desktop app OAuth client & click Download JSON",
     "https://console.cloud.google.com/auth/clients",
     "Click Create Client, choose Desktop app, and click Download JSON into Downloads."),
)


def _interactive_tty() -> bool:
    return bool(sys.stdin.isatty() and sys.stderr.isatty())


def _speak_mother_cat(text: str) -> None:
    if not _interactive_tty() or os.environ.get('PIPULATE_NO_VOICE', '').strip().lower() in ('1', 'true', 'yes'):
        return
    try:
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "from imports.voice_synthesis import chip_voice_system as v; "
            "v and v.speak_text(sys.argv[2])"
        )
        subprocess.Popen(
            [sys.executable, '-c', code, str(REPO_ROOT), text],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )
    except Exception:
        pass


def _is_oauth_client_json(path: Path) -> bool:
    try:
        p = Path(path).expanduser()
        if not p.is_file() or not (0 < p.stat().st_size <= 262144):
            return False
        data = json.loads(p.read_text(encoding='utf-8'))
        blk = (data.get('installed') or data.get('web')) if isinstance(data, dict) else None
        return isinstance(blk, dict) and bool(blk.get('client_id') and blk.get('client_secret'))
    except Exception:
        return False


def _oauth_client_info(path: str | Path | None = None) -> tuple[str, str]:
    try:
        p = Path(path or CREDS_PATH).expanduser()
        data = json.loads(p.read_text(encoding='utf-8')) if _is_oauth_client_json(p) else {}
        blk = (data.get('installed') or data.get('web')) or {}
        return str(blk.get('project_id') or '').strip(), str(blk.get('client_id') or '').strip()
    except Exception:
        return '', ''


def _token_client_mismatch(token_path: str | Path | None = None, creds_path: str | Path | None = None) -> bool:
    try:
        _, c_cid = _oauth_client_info(creds_path or CREDS_PATH)
        tp = Path(token_path or TOKEN_PATH).expanduser()
        t_cid = str((json.loads(tp.read_text(encoding='utf-8')).get('client_id') or '')).strip() if tp.is_file() else ''
        return bool(c_cid and t_cid and c_cid != t_cid)
    except Exception:
        return False


def _find_oauth_client_candidate(creds_path: str | Path | None = None, exclude_cid: str = '') -> Path | None:
    target = Path(creds_path or CREDS_PATH).expanduser().resolve()
    wsl_root = Path('/mnt/c/Users')
    wsl_dl = sorted(wsl_root.glob('*/Downloads')) if wsl_root.is_dir() else []
    dirs = [target.parent, Path.home() / 'Downloads', *wsl_dl, Path.home() / '.config' / 'pipulate']
    cands, seen = [], set()
    for d in dirs:
        if not d.is_dir() or d in seen:
            continue
        seen.add(d)
        for p in d.glob('*.json'):
            low = p.name.lower()
            if p.resolve() != target and (low.startswith(('client_secret', 'credentials')) or low.endswith('_credentials.json')):
                if _is_oauth_client_json(p) and (not exclude_cid or _oauth_client_info(p)[1] != exclude_cid):
                    cands.append(p)
    return max(cands, key=lambda p: p.stat().st_mtime) if cands else None


def adopt_oauth_client_json(creds_path: str | Path | None = None, source: Path | None = None) -> Path | None:
    dest = Path(creds_path or CREDS_PATH).expanduser()
    if _is_oauth_client_json(dest):
        return dest
    src = Path(source).expanduser() if (source and _is_oauth_client_json(source)) else _find_oauth_client_candidate(dest)
    if src is None:
        return None
    _write_0600(dest, src.read_text(encoding='utf-8'))
    sys.stderr.write(f'# Adopted OAuth client JSON: {src} -> {dest} (0600)\n')
    return dest


def run_mother_cat_gcp_guide(creds_path: str | Path | None = None) -> Path:
    dest = Path(creds_path or CREDS_PATH).expanduser()
    adopted = adopt_oauth_client_json(dest)
    if adopted:
        return adopted
    sys.stderr.write('\n# Mother Cat Gmail Setup (one-time localhost OAuth, ~2 minutes)\n')
    sys.stderr.write('# Your token stays on this machine — zero third-party servers read your mail.\n')
    _speak_mother_cat('Lets connect Gmail on your machine. Four quick stops in Google Cloud, and I will grab the downloaded file from your Downloads folder.')
    for title, url, instruction in _GCP_STEPS:
        sys.stderr.write(f'\n{title}\n  URL: {url}\n  Do : {instruction}\n')
        _speak_mother_cat(f'{title}. {instruction}')
        ans = input('  [Enter = open page in browser | s = already done | q = quit]: ').strip().lower()
        if ans == 'q':
            sys.exit(1)
        if ans != 's':
            try:
                webbrowser.open(url)
            except Exception:
                pass
            input('  Press Enter here once that page step is done... ')
        adopted = adopt_oauth_client_json(dest)
        if adopted:
            return adopted
    manual = input('  Paste path to downloaded client_secret*.json (or Enter to re-scan Downloads): ').strip().strip('\'"')
    adopted = adopt_oauth_client_json(dest, source=Path(manual) if manual else None)
    if adopted:
        return adopted
    sys.exit(f'Missing credentials.json at: {dest}\nDownload the Desktop-app OAuth JSON into ~/Downloads and run `gmail` again.')


def _ensure_credentials_ready() -> None:
    if _is_oauth_client_json(Path(CREDS_PATH).expanduser()):
        return
    if adopt_oauth_client_json(CREDS_PATH):
        return
    if not _interactive_tty():
        sys.exit(f'Missing credentials.json at: {CREDS_PATH}\nRun `gmail` in an interactive terminal for guided setup.')
    run_mother_cat_gcp_guide(CREDS_PATH)


def _announce_oauth_popup(headline: str) -> None:
    print(headline, file=sys.stderr)
    print("# Note: On Google's 'unverified app' screen, click Advanced -> Go to app -> Continue.", file=sys.stderr)
    _speak_mother_cat('Select your Google account in the browser. If Google shows an unverified app warning for your personal project, click Advanced, Go to app, and Continue.')


_GCP_PROJECT_NUM_RE = re.compile(r'(?i)(project(?:s/|(?:\s+number)?[=:\s]+))\d{10,14}\b')
_GCP_ENABLE_URL_RE = re.compile(r'https://console\.(?:developers|cloud)\.google\.com/apis/[^\s"\'<>]+')


def redact_gcp_project_numbers(text: object) -> str:
    """Mask 10-14 digit Google Cloud project numbers in terminal/log strings."""
    return _GCP_PROJECT_NUM_RE.sub(r'\1[REDACTED_GCP_PROJECT]', str(text or ''))


def parse_service_disabled_error(err: object) -> str | None:
    """Return the GCP Gmail API enable URL when err is a 403 SERVICE_DISABLED / accessNotConfigured fault."""
    status = getattr(getattr(err, 'resp', None), 'status', None)
    raw = str(err or '')
    content = getattr(err, 'content', b'')
    if isinstance(content, bytes):
        raw = f"{raw}\n{content.decode('utf-8', errors='ignore')}"
    low = raw.lower()
    is_403 = status == 403 or str(status) == '403' or 'httperror 403' in low or 'http 403' in low
    is_off = any(k in low for k in ('accessnotconfigured', 'service_disabled', 'has not been used in project', 'it is disabled'))
    if not (is_403 and is_off):
        return None
    m = _GCP_ENABLE_URL_RE.search(raw)
    return m.group(0).rstrip('.,;)') if m else _GCP_STEPS[1][1]


def relink_credentials_interactively(creds_path: str | Path | None = None, token_path: str | Path | None = None) -> Path:
    dest, tok = Path(creds_path or CREDS_PATH).expanduser(), Path(token_path or TOKEN_PATH).expanduser()
    _, old_cid = _oauth_client_info(dest)
    for p in (dest, tok):
        if p.is_file():
            _write_0600(p.with_name(p.name + '.bak'), p.read_text(encoding='utf-8'))
            p.unlink(missing_ok=True)
    cand = _find_oauth_client_candidate(dest, exclude_cid=old_cid)
    if cand:
        c_proj = redact_gcp_project_numbers(_oauth_client_info(cand)[0] or cand.name)
        ans = input(f"  Adopt '{c_proj}' ({cand.name}) from Downloads? [Enter = yes | n = download new | q = quit]: ").strip().lower()
        if ans == 'q':
            sys.exit(1)
        if ans not in ('n', 'no'):
            return adopt_oauth_client_json(dest, source=cand)
    _, url, instruction = _GCP_STEPS[3]
    sys.stderr.write(f'\n# Re-link Google Cloud Desktop OAuth Client\n  URL: {url}\n  Do : Select your active project, open/create a Desktop app client, and click Download JSON.\n')
    _speak_mother_cat(f'Select your active Google Cloud project, and {instruction}')
    if input('  [Enter = open OAuth Clients page in browser | q = quit]: ').strip().lower() == 'q':
        sys.exit(1)
    with contextlib.suppress(Exception):
        webbrowser.open(url)
    manual = input('  Download JSON in browser, then press Enter (or paste file path): ').strip().strip('\'"')
    src = Path(manual) if manual else _find_oauth_client_candidate(dest, exclude_cid=old_cid)
    adopted = adopt_oauth_client_json(dest, source=src) if src else None
    return adopted if adopted else run_mother_cat_gcp_guide(dest)


def recover_service_disabled_interactively(enable_url: str) -> bool:
    """Guide an interactive user across Gate 1 (SERVICE_DISABLED) or re-link a stale project."""
    if not _interactive_tty():
        return False
    proj, _ = _oauth_client_info(CREDS_PATH)
    p_note = f" (active client project: {redact_gcp_project_numbers(proj)})" if proj else ""
    sys.stderr.write(f'\n# Mother Cat Step 2 Catch — Gmail API is disabled on this OAuth project{p_note}.\n')
    sys.stderr.write(f'# URL: {redact_gcp_project_numbers(enable_url)}\n')
    sys.stderr.write('# Do : Click "Enable" on that project, OR type r if that project was deleted/replaced.\n')
    _speak_mother_cat('Press Enter to open the Gmail A P I Enable page, or type R if that project was deleted and you need to re-link your active project.')
    try:
        ans = input('  [Enter = open Enable page | r = re-link OAuth client file | q = quit]: ').strip().lower()
        if ans == 'q':
            return False
        if ans == 'r':
            relink_credentials_interactively(CREDS_PATH, TOKEN_PATH)
            return True
        with contextlib.suppress(Exception):
            webbrowser.open(enable_url)
        if input('  Click "Enable" in browser, then press Enter to retry (or type r to re-link)... ').strip().lower() == 'r':
            relink_credentials_interactively(CREDS_PATH, TOKEN_PATH)
        return True
    except (EOFError, KeyboardInterrupt):
        sys.stderr.write('\n')
        return False

# A Gmail API thread id is lowercase hex (e.g. 18f4ad923b1c83e2). Gmail's
# opaque web ids (FMfcg..., Ktbx..., CXKn...) carry letters outside [a-f], so
# this regex cleanly discriminates a usable id from an unconvertible web id.
_HEX_ID_RE = re.compile(r'^[0-9a-fA-F]{10,}$')


def parse_gmail_url(url):
    """Pull a thread identifier out of a Gmail web URL fragment.

    Returns (kind, segment):
      ('thread_id', '<hex>')  -- a usable API hex thread id (legacy
                                #all/<hexId> or #label/<hexId> URLs carry one).
      ('opaque',   '<seg>')   -- Gmail's opaque, per-account web id (FMfcg...).
                                The API never returns it and it cannot be
                                converted offline, so the caller must fail loud
                                and steer the human to subject search.
    The fragment is the last '/'-delimited segment after the '#'.
    """
    from urllib.parse import urlparse, unquote
    parsed = urlparse(url)
    frag = unquote(parsed.fragment)
    seg = frag.rstrip('/').split('/')[-1] if frag else ''
    return ('thread_id', seg) if _HEX_ID_RE.match(seg) else ('opaque', seg)


# ----------------------------------------------------------------------------
# Authentication
# ----------------------------------------------------------------------------
_DEFAULT_TOKEN_PATH = TOKEN_PATH

def _vault_paths():
    tp = Path(os.environ.get('PIPULATE_GMAIL_TOKEN') or _DEFAULT_TOKEN_PATH).expanduser()
    return tp, tp.resolve().parent / 'gmail_tokens', tp.resolve().parent / 'gmail_accounts.json'

def _slug_account(label: str) -> str:
    return re.sub(r'[^a-z0-9._@-]+', '_', (label or '').strip().lower()).strip('_') or 'default'

def _load_accounts_meta() -> dict:
    _, _, mp = _vault_paths()
    try:
        d = json.loads(mp.read_text(encoding='utf-8')) if mp.is_file() else {}
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}

def _profile_email(creds) -> str:
    try:
        return str(build('gmail', 'v1', credentials=creds).users().getProfile(userId='me').execute().get('emailAddress') or '').strip()
    except Exception:
        return ''

def _write_0600(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    path.chmod(0o600)

def _bank_token_json(raw_json: str, email_addr: str = '', alias: str = '', activate: bool = True) -> str:
    _, adir, mp = _vault_paths()
    stem = _slug_account(email_addr or alias or 'default')
    _write_0600(adir / f'{stem}.json', raw_json)
    meta = _load_accounts_meta()
    meta['aliases'] = {**(meta.get('aliases') or {}), **{_slug_account(x): stem for x in (alias, email_addr) if x and _slug_account(x) != stem}}
    if activate:
        _write_0600(Path(TOKEN_PATH).expanduser(), raw_json)
        meta['active'] = stem
    _write_0600(mp, json.dumps(meta, indent=2) + '\n')
    return stem

def _harvest_active_token() -> None:
    tp, adir, _ = _vault_paths()
    active = str(_load_accounts_meta().get('active') or '').strip()
    if tp.is_file() and tp.stat().st_size > 0 and not (active and (adir / f'{active}.json').is_file()):
        _bank_token_json(tp.read_text(encoding='utf-8'), alias='default', activate=True)

def _find_banked_token(account: str):
    _, adir, _ = _vault_paths()
    key = _slug_account(account) if (adir.is_dir() and account) else ''
    for cand in (((_load_accounts_meta().get('aliases') or {}).get(key), key) if key else ()):
        if cand and (adir / f'{cand}.json').is_file():
            return cand, adir / f'{cand}.json'
    hits = [p for p in sorted(adir.glob('*.json')) if key in p.stem.lower()] if key else []
    return (hits[0].stem, hits[0]) if len(hits) == 1 else (None, None)

def list_accounts() -> int:
    _harvest_active_token()
    _, adir, _ = _vault_paths()
    meta = _load_accounts_meta()
    active, aliases = str(meta.get('active') or ''), (meta.get('aliases') or {})
    files = sorted(adir.glob('*.json')) if adir.is_dir() else []
    print(f'# Gmail banked accounts ({adir})')
    for p in files:
        als = sorted(al for al, st in aliases.items() if st == p.stem)
        print(f"  {'[x]' if p.stem == active else '[ ]'} {p.stem}" + (f"  (aliases: {', '.join(als)})" if als else ''))
    if not files:
        print('  (none banked yet -- run: warm email)')
    print('# Switch: email --use <account>  |  Link new: warm email <alias>  |  Remove: email --delete <account>')
    return 0

def switch_account(account: str, offline: bool = False) -> int:
    _harvest_active_token()
    stem, tok_p = _find_banked_token(account)
    if tok_p is None:
        sys.stderr.write(f'No banked Gmail account matching {account!r}. Run: warm email {account}\n')
        return 1
    _bank_token_json(tok_p.read_text(encoding='utf-8'), email_addr=stem, activate=True)
    print(f'# Selected Gmail token -> {stem}')
    return 0 if offline else check()

def delete_account(account: str) -> int:
    tp, adir, mp = _vault_paths()
    stem, tok_p = _find_banked_token(account)
    if tok_p is None:
        if _slug_account(account) == 'default' and tp.is_file():
            tp.unlink(missing_ok=True)
            meta = _load_accounts_meta()
            meta.pop('active', None)
            _write_0600(mp, json.dumps(meta, indent=2) + '\n')
            print(f'# Cleared unbanked Gmail token ({tp.name})')
            return 0
        sys.stderr.write(f'No banked Gmail account matching {account!r}.\n')
        return 1
    deleted_raw = tok_p.read_text(encoding='utf-8')
    meta = _load_accounts_meta()
    was_active = (
        str(meta.get('active') or '').strip() == stem
        or (tp.is_file() and tp.read_text(encoding='utf-8') == deleted_raw)
    )
    tok_p.unlink(missing_ok=True)
    meta['aliases'] = {
        al: st for al, st in (meta.get('aliases') or {}).items()
        if st != stem and al != stem
    }
    remaining = sorted(adir.glob('*.json')) if adir.is_dir() else []
    if was_active or not remaining:
        if remaining:
            nxt = remaining[0]
            _write_0600(tp, nxt.read_text(encoding='utf-8'))
            meta['active'] = nxt.stem
            print(f"# Deleted Gmail account '{stem}'; active token re-seated -> {nxt.stem}")
        else:
            tp.unlink(missing_ok=True)
            meta.pop('active', None)
            print(f"# Deleted Gmail account '{stem}'; no banked accounts remain")
    else:
        print(f"# Deleted Gmail account '{stem}' (active remains {meta.get('active')})")
    _write_0600(mp, json.dumps(meta, indent=2) + '\n')
    return 0

def warm_or_switch(account: str | None = None) -> None:
    _harvest_active_token()
    if not account and _vault_paths()[0].is_file() and sys.stdin.isatty():
        list_accounts()
        account = input('  Account to switch/add (Enter to pick in browser, or name): ').strip() or None
    if account and account.strip().lower() != 'new' and _find_banked_token(account)[1] is not None and switch_account(account) == 0:
        return
    _ensure_credentials_ready()
    _announce_oauth_popup('Opening local browser window for Google Account selection...')
    creds = InstalledAppFlow.from_client_secrets_file(CREDS_PATH, SCOPES).run_local_server(port=0, prompt='consent select_account')
    email_addr = _profile_email(creds)
    _bank_token_json(creds.to_json(), email_addr=email_addr, alias='' if (account or '').lower() == 'new' else (account or ''), activate=True)
    if check() != 0:
        sys.exit(1)

def _save_token(creds):
    raw, (tp, adir, _) = creds.to_json(), _vault_paths()
    _write_0600(Path(TOKEN_PATH).expanduser(), raw)
    active = str(_load_accounts_meta().get('active') or '').strip()
    if active and Path(TOKEN_PATH).expanduser().resolve() == tp.resolve() and adir.is_dir():
        _write_0600(adir / f'{active}.json', raw)


def get_service():
    """Return an authenticated Gmail service, minting/refreshing tokens as needed."""
    creds = None
    if os.path.exists(TOKEN_PATH):
        if _token_client_mismatch(TOKEN_PATH, CREDS_PATH):
            proj = redact_gcp_project_numbers(_oauth_client_info(CREDS_PATH)[0] or 'active project')
            if not _interactive_tty():
                sys.exit(f"Gmail token client mismatches active OAuth client ({proj}). Run `gmail` in terminal to re-authorize.")
            sys.stderr.write(f"# Stale token belonged to an older OAuth project; re-authorizing against '{proj}'...\n")
        else:
            try:
                creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
            except (json.JSONDecodeError, ValueError):
                creds = None

    if creds and creds.valid:
        return build('gmail', 'v1', credentials=creds)

    # Headless refresh is safe even without a TTY.
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save_token(creds)
            return build('gmail', 'v1', credentials=creds)
        except Exception:
            creds = None

    # From here we need the interactive browser loopback flow.
    if not _interactive_tty():
        sys.stderr.write(
            "Gmail auth needs a one-time interactive login.\n"
            "Run this directly in your terminal first for guided setup:\n"
            "    gmail\n"
            "After that, `!` invocations inside context.txt run silently.\n"
        )
        sys.exit(1)

    _ensure_credentials_ready()

    _announce_oauth_popup("Opening local browser window for Workspace OAuth negotiation...")
    creds = InstalledAppFlow.from_client_secrets_file(CREDS_PATH, SCOPES).run_local_server(port=0, prompt='consent select_account')
    _bank_token_json(creds.to_json(), email_addr=_profile_email(creds), activate=True)
    return build('gmail', 'v1', credentials=creds)


# ----------------------------------------------------------------------------
# Message parsing helpers
# ----------------------------------------------------------------------------
def _headers(msg):
    raw = msg.get('payload', {}).get('headers', [])
    return {h['name'].lower(): h['value'] for h in raw}


def _message_date(msg):
    ts = msg.get('internalDate')
    if ts:
        return datetime.fromtimestamp(int(ts) / 1000).strftime('%Y-%m-%d %H:%M')
    return _headers(msg).get('date', '')


def _decode_b64url(data):
    if not data:
        return ''
    return base64.urlsafe_b64decode(data.encode('utf-8')).decode('utf-8', errors='replace')


def _strip_html(s):
    s = re.sub(r'(?is)<(script|style).*?</\1>', '', s)
    s = re.sub(r'(?i)<br\s*/?>', '\n', s)
    s = re.sub(r'(?i)</p\s*>', '\n\n', s)
    s = re.sub(r'<[^>]+>', '', s)
    s = html_lib.unescape(s)
    s = re.sub(r'\n{3,}', '\n\n', s)
    return s


def _collect_mime(payload, target):
    """Depth-first collect bodies matching `target` mime, skipping attachments."""
    out = []
    if payload.get('filename'):  # an attachment or inline file part -- skip it
        return out
    if payload.get('mimeType', '') == target:
        data = payload.get('body', {}).get('data')
        if data:
            out.append(_decode_b64url(data))
    for part in payload.get('parts', []) or []:
        out.extend(_collect_mime(part, target))
    return out


def extract_body(payload):
    """Prefer text/plain; fall back to crudely-stripped text/html. No attachments."""
    plain = _collect_mime(payload, 'text/plain')
    if plain:
        return '\n'.join(plain).strip()
    html_parts = _collect_mime(payload, 'text/html')
    if html_parts:
        return _strip_html('\n'.join(html_parts)).strip()
    return '(no text body found)'


def _collect_attachments(payload):
    """Depth-first collect attachment metadata only -- never the bytes.

    Returns a list of {filename, mime, size, attachment_id} dicts. This is the
    token-cheap 'there is more here if you want it' hook: enough to know an
    attachment exists and to fetch it later via
    users.messages.attachments.get(userId, messageId, id=attachment_id),
    without ever pulling the (potentially huge, often non-text) payload into
    the prompt. Wiring that fetch up is a deliberate future move, not this one.
    """
    out = []
    filename = payload.get('filename')
    if filename:
        body = payload.get('body', {})
        out.append({
            'filename': filename,
            'mime': payload.get('mimeType', 'application/octet-stream'),
            'size': body.get('size', 0),
            'attachment_id': body.get('attachmentId', ''),
        })
    for part in payload.get('parts', []) or []:
        out.extend(_collect_attachments(part))
    return out


# ----------------------------------------------------------------------------
# Modes
# ----------------------------------------------------------------------------
def list_threads(service, address, max_results):
    """LIST mode: recent threads involving `address`, newest-update first."""
    query = f'from:{address} OR to:{address}'
    resp = service.users().threads().list(
        userId='me', q=query, maxResults=max_results
    ).execute()
    threads = resp.get('threads', [])

    print(f"# Gmail threads involving {address} (most recent first)\n")
    if not threads:
        print("(no threads found)")
        return

    for t in threads:
        meta = service.users().threads().get(
            userId='me', id=t['id'], format='metadata',
            metadataHeaders=['Subject', 'From', 'Date'],
        ).execute()
        msgs = meta.get('messages', [])
        if not msgs:
            continue
        last = msgs[-1]
        h = _headers(last)
        subject = h.get('subject', '(no subject)')
        sender = h.get('from', '(unknown sender)')
        date = _message_date(last)
        snippet = (t.get('snippet') or '').strip()

        print(f"[{date}] {t['id']}  {subject}")
        print(f"    from: {sender}  |  messages: {len(msgs)}")
        if snippet:
            print(f"    snippet: {snippet}")
        print()


def search_threads(service, subject, max_results, full=True):
    """SEARCH mode: find threads whose subject matches, newest-update first.

    Default (full=True) prints the COMPLETE transcript of every matching
    thread -- bodies and attachment metadata included -- by reusing
    fetch_thread, so an exact subject drops the whole discussion into context
    exactly as a thread id would. Pass full=False (the --list flag) for the
    lighter snippet browse-list, which prints each hit's FETCH-able hex id.
    """
    q = 'subject:"' + subject.replace('"', '') + '"'
    resp = service.users().threads().list(
        userId='me', q=q, maxResults=max_results
    ).execute()
    threads = resp.get('threads', [])

    if not threads:
        print(f'# No Gmail threads with subject matching "{subject}"')
        print("(try fewer or different subject words)")
        return

    if full:
        print(f'# Full transcript(s) for subject "{subject}" -- '
              f"{len(threads)} thread(s), most recent first\n")
        for i, t in enumerate(threads):
            fetch_thread(service, t['id'])
            if i < len(threads) - 1:
                print("\n" + "=" * 78 + "\n")
        return

    print(f'# Gmail threads with subject matching "{subject}" (most recent first)\n')
    for t in threads:
        meta = service.users().threads().get(
            userId='me', id=t['id'], format='metadata',
            metadataHeaders=['Subject', 'From', 'Date'],
        ).execute()
        msgs = meta.get('messages', [])
        if not msgs:
            continue
        last = msgs[-1]
        h = _headers(last)
        subj = h.get('subject', '(no subject)')
        sender = h.get('from', '(unknown sender)')
        date = _message_date(last)
        snippet = (t.get('snippet') or '').strip()

        print(f"[{date}] {t['id']}  {subj}")
        print(f"    from: {sender}  |  messages: {len(msgs)}")
        if snippet:
            print(f"    snippet: {snippet}")
        print()
    print("# Next: python connectors/gmail.py <thread_id>   (full transcript)")


def fetch_thread(service, thread_id):
    """FETCH mode: full clean transcript of one thread, chronological.

    Bodies are emitted in full with no truncation. Attachments are NOT pulled
    into the prompt -- instead each one is surfaced as a metadata-only hook
    (filename, mime, size, messageId, attachmentId) so a future turn can decide
    whether to wire up the actual fetch.
    """
    thread = service.users().threads().get(
        userId='me', id=thread_id, format='full'
    ).execute()
    messages = thread.get('messages', [])
    if not messages:
        print(f"# Gmail thread {thread_id}\n\n(no messages found)")
        return

    subject = _headers(messages[0]).get('subject', '(no subject)')
    print(f'# Gmail thread {thread_id} -- "{subject}"\n')

    for i, msg in enumerate(messages, start=1):
        h = _headers(msg)
        print(f"## Message {i} -- {_message_date(msg)}")
        print(f"From: {h.get('from', '(unknown)')}")
        if h.get('to'):
            print(f"To: {h['to']}")
        print()
        payload = msg.get('payload', {})
        print(extract_body(payload))
        print()
        attachments = _collect_attachments(payload)
        if attachments:
            print(f"### Attachments ({len(attachments)}) -- metadata only, bytes not fetched")
            for a in attachments:
                print(
                    f"- {a['filename']} ({a['mime']}, {a['size']:,} bytes) "
                    f"[messageId: {msg.get('id', '')} | attachmentId: {a['attachment_id']}]"
                )
            print("> Fetch hook (deferred): users.messages.attachments.get(userId='me', messageId=…, id=attachmentId)")
            print()
        if i < len(messages):
            print("---\n")


# ----------------------------------------------------------------------------
# Health check (THE EXIT-CODE PROTOCOL: the exit code IS the whole answer)
# ----------------------------------------------------------------------------
def check():
    """SELECT 1 for the wallet board: exit 0 GREEN, exit 1 RED.

    Gate 1 is "a usable token exists on disk" -- present, parseable, and
    either valid or silently refreshable. Gate 2 is "Gmail accepts it right
    now": one users.getProfile call.

    Deliberately does NOT call get_service(), because get_service() may open
    a browser on a TTY. An unminted or unrefreshable token is RED, never a
    popup: a check that can block is a check that can hang the whole board.
    """
    if not os.path.exists(TOKEN_PATH):
        sys.stderr.write(f"gmail RED gate1: no token at {TOKEN_PATH}\n")
        return 1
    if _token_client_mismatch(TOKEN_PATH, CREDS_PATH):
        sys.stderr.write("gmail RED gate1: token OAuth client mismatches active OAuth client -- run `gmail` in terminal\n")
        return 1
    try:
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
    except (json.JSONDecodeError, ValueError) as e:
        sys.stderr.write(f"gmail RED gate1: unreadable token ({e})\n")
        return 1
    if not creds.valid:
        if not (creds.expired and creds.refresh_token):
            sys.stderr.write(
                "gmail RED gate1: token invalid and not refreshable -- run "
                "`python connectors/wallet.py login gmail`\n")
            return 1
        try:
            creds.refresh(Request())
            _save_token(creds)
        except Exception as e:
            sys.stderr.write(f"gmail RED gate1: refresh failed ({e})\n")
            return 1
    try:
        profile = build('gmail', 'v1', credentials=creds).users().getProfile(
            userId='me').execute()
    except HttpError as e:
        if parse_service_disabled_error(e):
            sys.stderr.write("gmail RED gate2: HTTP 403 SERVICE_DISABLED -- run `gmail` in terminal to enable Gmail API\n")
            return 1
        status = getattr(getattr(e, 'resp', None), 'status', '?')
        sys.stderr.write(f"gmail RED gate2: API rejected (HTTP {status})\n")
        return 1
    except Exception as e:
        sys.stderr.write(f"gmail RED gate2: transport failure: {e}\n")
        return 1
    email = profile.get('emailAddress')
    if not email:
        sys.stderr.write("gmail RED gate2: authenticated but no emailAddress\n")
        return 1
    print(f"gmail GREEN {email}")
    return 0


def copy_to_clipboard(text: str) -> str | None:
    """Copy text to the host OS clipboard across macOS, WSL2, Wayland, and X11."""
    if not text:
        return None
    cmds = []
    if sys.platform == 'darwin' and shutil.which('pbcopy'):
        cmds.append(('pbcopy', ['pbcopy']))
    if os.environ.get('WSL_DISTRO_NAME') and shutil.which('clip.exe'):
        cmds.append(('clip.exe', ['clip.exe']))
    if os.environ.get('WAYLAND_DISPLAY') and shutil.which('wl-copy'):
        cmds.append(('wl-copy', ['wl-copy']))
    if os.environ.get('DISPLAY'):
        if shutil.which('xclip'):
            cmds.append(('xclip', ['xclip', '-selection', 'clipboard']))
        if shutil.which('xsel'):
            cmds.append(('xsel', ['xsel', '--clipboard', '--input']))
    for name in ('pbcopy', 'clip.exe', 'wl-copy', 'xclip', 'xsel'):
        if shutil.which(name) and all(name != c[0] for c in cmds):
            argv = (
                ['xclip', '-selection', 'clipboard'] if name == 'xclip'
                else (['xsel', '--clipboard', '--input'] if name == 'xsel' else [name])
            )
            cmds.append((name, argv))
    for name, argv in cmds:
        try:
            res = subprocess.run(
                argv, input=text.encode('utf-8'),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3,
            )
            if res.returncode == 0:
                return name
        except Exception:
            continue
    return None


def identity() -> int:
    """No-argument status walk: safe and non-blocking inside `! ` compiles."""
    creds_ok = _is_oauth_client_json(Path(CREDS_PATH).expanduser())
    tok_p = Path(TOKEN_PATH).expanduser()
    tok_ok = tok_p.is_file() and tok_p.stat().st_size > 0
    proj = redact_gcp_project_numbers(_oauth_client_info(CREDS_PATH)[0]) if creds_ok else ''
    active = str(_load_accounts_meta().get('active') or '').strip()
    tok_state = 'STALE CLIENT (run `gmail` to re-authorize)' if (creds_ok and tok_ok and _token_client_mismatch(tok_p, CREDS_PATH)) else (f'minted ({active})' if (tok_ok and active) else ('minted' if tok_ok else 'not yet minted'))
    print('# gmail.py -- read-only Gmail gateway for AI context (OAuth: local-only)')
    print(f"credentials : {CREDS_PATH}  [{('present (' + proj + ')' if proj else 'present') if creds_ok else 'MISSING (run `gmail` in terminal for guided setup)'}]")
    print(f'token       : {TOKEN_PATH}  [{tok_state}]')
    print('# Try:  gmail "Security report for Pipulate: is there a private contact?"')
    print('#       gmail sender@domain.com   |   gmail --accounts')
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="Unix-philosophy gateway to the Gmail API for Prompt Fu context."
    )
    parser.add_argument(
        'query', nargs='?', default=None,
        help='Email address (LIST), Gmail thread URL or hex id (FETCH), '
             'or "subject words" (SEARCH).'
    )
    parser.add_argument(
        '-n', '--max', type=int, default=10,
        help='Max threads to list/fetch in LIST or SEARCH mode (default: 10).'
    )
    parser.add_argument(
        '--list', action='store_true',
        help='In SEARCH mode, print the snippet browse-list instead of full '
             'transcripts.'
    )
    parser.add_argument('--check', action='store_true',
                        help='SELECT 1 health check: one GREEN line on stdout and '
                             'exit 0, or one gate-named RED line on stderr and '
                             'exit 1. Never interactive.')
    parser.add_argument('-a', '--account', help='Query a banked Gmail account without switching default.')
    parser.add_argument('--accounts', action='store_true', help='List banked Gmail accounts.')
    parser.add_argument('--use', metavar='ACCOUNT', help='Switch selected Gmail token to a banked account.')
    parser.add_argument('--delete', '--forget', dest='delete_account', metavar='ACCOUNT',
                        help='Remove a banked Gmail account and its aliases.')
    parser.add_argument('--offline', action='store_true', help='Skip live API check on --use.')
    parser.add_argument('--clip', action='store_true',
                        help='Copy fetched thread/list transcript to the OS clipboard.')
    parser.add_argument('--no-clip', action='store_true',
                        help='Skip automatic clipboard copy on interactive terminals.')
    parser.add_argument('-q', '--quiet', action='store_true',
                        help='Suppress transcript stdout while still copying to the clipboard.')
    parser.add_argument('--relink', action='store_true', help='Re-link OAuth client file to a new Google Cloud project.')
    args = parser.parse_args()

    if args.delete_account:
        sys.exit(delete_account(args.delete_account))
    if args.accounts or args.use:
        sys.exit(list_accounts() if args.accounts else switch_account(args.use, offline=args.offline))
    if args.account:
        global TOKEN_PATH
        tok_p = _find_banked_token(args.account)[1] or sys.exit(switch_account(args.account, offline=True))
        TOKEN_PATH = str(tok_p)
    if args.relink:
        if not _interactive_tty():
            sys.exit('gmail --relink requires an interactive terminal.')
        relink_credentials_interactively(CREDS_PATH, TOKEN_PATH)
        get_service()
        if args.query is None:
            sys.exit(check())
    if args.check:
        sys.exit(check())
    if args.query is None:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            sys.exit(identity())
        tok_p = Path(TOKEN_PATH).expanduser()
        if not (_is_oauth_client_json(Path(CREDS_PATH).expanduser()) and tok_p.is_file() and tok_p.stat().st_size > 0) or _token_client_mismatch(tok_p, CREDS_PATH):
            get_service()
        else:
            identity()
        try:
            entered = input('\nSubject, sender@email, or thread ID to copy for AI (Enter to finish): ').strip()
        except (EOFError, KeyboardInterrupt):
            print()
            entered = ''
        if not entered:
            sys.exit(0)
        args.query = entered

    query = args.query.strip()
    rendered = ''
    for attempt in range(7):
        try:
            service = get_service()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                if query.startswith(('http://', 'https://')):
                    kind, seg = parse_gmail_url(query)
                    if kind == 'thread_id':
                        fetch_thread(service, seg)
                    else:
                        sys.stderr.write(
                            f"That Gmail URL carries an opaque web id ({seg or '(empty)'}), "
                            "which the Gmail\nAPI never returns and cannot convert to a "
                            "thread id. Search by subject\ninstead and FETCH the hex thread "
                            "id it prints:\n"
                            '    gmail "SM Store Locator upgrade"\n'
                        )
                        sys.exit(1)
                elif '@' in query:
                    list_threads(service, query, args.max)
                elif any(ch.isspace() for ch in query) or not _HEX_ID_RE.match(query):
                    search_threads(service, query, args.max, full=not args.list)
                else:
                    fetch_thread(service, query)
            rendered = buf.getvalue()
            break
        except HttpError as e:
            enable_url = parse_service_disabled_error(e)
            if enable_url and attempt == 0 and recover_service_disabled_interactively(enable_url):
                continue
            if enable_url and 0 < attempt < 6:
                sys.stderr.write(f'# Waiting 5s for Google Cloud Gmail API enablement to propagate ({attempt}/5)...\n')
                time.sleep(5)
                continue
            sys.stderr.write(f"Gmail API error: {redact_gcp_project_numbers(e)}\n")
            sys.exit(1)
    if not args.quiet:
        sys.stdout.write(rendered)
        sys.stdout.flush()
    want_clip = bool(args.clip or (not args.no_clip and (sys.stdout.isatty() or args.quiet)))
    has_hits = (
        bool(rendered.strip())
        and not rendered.startswith('# No Gmail threads')
        and '\n(no threads found)' not in rendered
        and '\n(no messages found)' not in rendered
    )
    if want_clip and has_hits:
        clip_tool = copy_to_clipboard(rendered)
        if clip_tool:
            q_note = ' (stdout suppressed via --quiet)' if args.quiet else ''
            sys.stderr.write(
                f"\n# 📋 Copied to clipboard ({len(rendered):,} chars via {clip_tool}){q_note} "
                "— paste straight into your AI chat.\n"
            )


if __name__ == '__main__':
    main()
