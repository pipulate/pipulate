#!/usr/bin/env python3
"""
🎤 Chip O'Theseus Voice Synthesis System
Based on Mike's tested Piper TTS implementation

This module provides voice synthesis capabilities for Chip O'Theseus,
enabling the AI to speak about its memories and experiences.
"""

import os
import wave
import subprocess
import tempfile
import re
import shutil
import signal
import sys
from pathlib import Path
from typing import Optional, Dict, Any
import contextlib
import logging
import warnings

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
from config import SERVER_PORT

# Try to import voice synthesis dependencies
try:
    from piper import PiperVoice
    from huggingface_hub import hf_hub_download
    VOICE_SYNTHESIS_AVAILABLE = True
except ImportError as e:
    VOICE_SYNTHESIS_AVAILABLE = False
    IMPORT_ERROR = str(e)

# Try to import ai_dictdb for memory integration
try:
    from ai_dictdb import keychain_instance
    KEYCHAIN_AVAILABLE = True
except ImportError:
    KEYCHAIN_AVAILABLE = False

logger = logging.getLogger(__name__)


def ensure_clean_piper_phonemizer(voice=None):
    """Strip espeak-ng IPA marks (e.g. U+0329 syllabic diacritic) absent from frozen ONNX phoneme_id_map."""
    logging.getLogger("piper").setLevel(logging.ERROR)
    cls = voice if isinstance(voice, type) else (type(voice) if voice is not None else None)
    if cls is None:
        try:
            from piper.voice import PiperVoice as cls
        except Exception:
            return voice
    orig = getattr(cls, "phonemize", None)
    if callable(orig) and not getattr(orig, "_pipulate_clean", False):
        def _clean_phonemize(self, text: str):
            id_map = getattr(getattr(self, "config", None), "phoneme_id_map", None)
            raw = orig(self, text)
            if not isinstance(id_map, dict):
                return raw
            allowed = frozenset(id_map.keys())
            return [[ph for ph in sent if ph in allowed] for sent in raw]

        _clean_phonemize._pipulate_clean = True
        cls.phonemize = _clean_phonemize
    return voice


@contextlib.contextmanager
def _quiet_hub():
    """Silence the hub for the length of the one download it ever makes.

    THE QUIET WALK (2026-09-18, Mac receipt, deed 1480): the first consent
    printed a three-line deprecation notice, a token nag and three progress
    bars between the card and the first spoken step. The hub speaks through
    two channels, its logger and the warnings module, and draws its bars
    through its own switch; all three are turned down here and restored on
    the way out, so nothing outside this block changes. The download itself
    is announced by one plain line in the caller.
    """
    try:
        from huggingface_hub.utils import (
            are_progress_bars_disabled,
            disable_progress_bars,
            enable_progress_bars,
        )
    except ImportError:
        are_progress_bars_disabled = disable_progress_bars = enable_progress_bars = None
    hub_logger = logging.getLogger("huggingface_hub")
    previous_level = hub_logger.level
    hub_logger.setLevel(logging.ERROR)
    bars_were_disabled = True if disable_progress_bars is None else are_progress_bars_disabled()
    if not bars_were_disabled:
        disable_progress_bars()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield
    finally:
        hub_logger.setLevel(previous_level)
        if not bars_were_disabled:
            enable_progress_bars()

# ---------------------------------------------------------------------------
# THE VOICE ASKS BEFORE IT SPEAKS (2026-09-17). Two functions, one file.
# voice_consent() is the BARRIER: every path to sound reads it, fresh, on every
# call. The answer comes from PIPULATE_VOICE (an unattended shell declaring
# intent, the way PIPULATE_BOOT_MENU=0 does) or from ~/.config/pipulate/voice,
# outside the worktree, so it survives rm -rf on the folder and is asked once
# per machine rather than once per install.
# ask_voice_consent() is the CEREMONY: it prints the card and reads one line
# from /dev/tty. The two are SEPARATE on purpose. flake.nix's door-1 greeting
# runs as a backgrounded python with stdout on /dev/null while the server holds
# the foreground on the same terminal; a speaker that ASKED would print the
# card into /dev/null and take the keystrokes meant for a prompt nobody can
# see. So the speaker never asks. The rider asks at the start of a walk, and
# the `voice` word asks again later; both own a terminal.
# NOTHING IS DOWNLOADED BEFORE A YES: the model loads in ensure_voice(), on
# the first speak after consent, never at import. Importing this module used
# to fetch the voice and spend seconds before anyone had asked to speak or
# been asked whether it may; that was also the import tax the tool roster
# measured at ~3.8 s.
# AMENDED 2026-10-01 (THE VOICE ASKS ONCE, OUT LOUD): first_contact() below,
# run once per machine right before the first menu, prints what the voice is,
# fetches the model with setup_voice_model's own one-line disclosure, and lets
# the voice ask the question itself, because a voice nobody has heard is a
# voice nobody can answer for (CONSENT CANNOT PRECEDE ITS OBJECT). The download
# is disclosed, never asked, and still never at import. The walk's card asks
# before it downloads, as before, and stays quiet once any answer is recorded.
# ---------------------------------------------------------------------------
VOICE_CONSENT_FILE = Path.home() / ".config" / "pipulate" / "voice"
VOICE_CARD = (
    "\nThe steps can be read aloud.\n\n"
    "The voice is Piper, a small text-to-speech program that runs on this\n"
    "computer; it was made for a Raspberry Pi. It reads sentences a person\n"
    "typed in advance. No AI writes them, and nothing you say or type is\n"
    "sent anywhere. Answering yes downloads the voice once, about 60 MB.\n\n"
    "Read the steps aloud? [y/N] "
)


DEFAULT_WORKSHOP_PORT = 5001
DEFAULT_STAGE_PORT = 5002


def active_server_port(port: Optional[int] = None) -> int:
    """Resolve active Pipulate port (explicit arg, dynamic PIPULATE_PORT env, or config.SERVER_PORT)."""
    if port is not None:
        return int(port)
    raw = os.environ.get("PIPULATE_PORT", "").strip()
    return int(raw) if raw.isdigit() else int(SERVER_PORT)


def voice_consent_file_for_port(port: Optional[int] = None) -> Path:
    """Return ~/.config/pipulate/voice for :5001, or ~/.config/pipulate/voice_<port> for sibling ports."""
    eff_port = active_server_port(port)
    return VOICE_CONSENT_FILE if eff_port == DEFAULT_WORKSHOP_PORT else (VOICE_CONSENT_FILE.parent / f"voice_{eff_port}")


def is_local_audio_silenced(port: Optional[int] = None) -> bool:
    """True when local Prime speaker playback is hard-muted (always True on stage port :5002)."""
    if os.environ.get("PIPULATE_LOCAL_AUDIO_MUTE", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    raw_stg = os.environ.get("PIPULATE_STAGE_PORT", "").strip()
    stg_port = int(raw_stg) if raw_stg.isdigit() else DEFAULT_STAGE_PORT
    return active_server_port(port) == stg_port and stg_port != DEFAULT_WORKSHOP_PORT


def voice_consent(port: Optional[int] = None) -> str:
    """'yes', 'no' or 'unset': stage :5002 is always 'no' locally; else env, then port-scoped sentinel."""
    if is_local_audio_silenced(port):
        return "no"
    env = os.environ.get("PIPULATE_VOICE", "").strip().lower()
    if env in ("0", "no", "off", "false"):
        return "no"
    if env in ("1", "yes", "on", "true"):
        return "yes"
    try:
        recorded = voice_consent_file_for_port(port).read_text(encoding="utf-8").strip().lower()
    except OSError:
        return "unset"
    return recorded if recorded in ("yes", "no") else "unset"


def ask_voice_consent(later_hint: str = "talk", force: bool = False) -> str:
    """Ask on /dev/tty and record the answer. Returns 'yes', 'no' or 'unavailable'.

    Asks only when nothing is recorded, unless force is set (the `voice` word),
    and never when PIPULATE_VOICE decides. Without a terminal to ask on -- a
    pipe, a compile-lane probe, a backgrounded job -- it prints nothing and
    returns 'unavailable', so no prompt can ever block an unattended caller.
    Enter alone means no. A Ctrl+C is not recorded, so the question returns.
    """
    env = os.environ.get("PIPULATE_VOICE", "").strip().lower()
    if env in ("0", "no", "off", "false", "1", "yes", "on", "true"):
        return voice_consent()
    recorded = voice_consent()
    if recorded != "unset" and not force:
        return recorded
    if not sys.stdout.isatty():
        return "unavailable"
    try:
        tty = open("/dev/tty", "r", encoding="utf-8")
    except OSError:
        return "unavailable"
    try:
        print(VOICE_CARD, end="", flush=True)
        answer = tty.readline()
    except (OSError, KeyboardInterrupt):
        print()
        return "no"
    finally:
        tty.close()
    decision = "yes" if answer.strip().lower() in ("y", "yes") else "no"
    error = _record_voice_answer(decision)
    if error is not None:
        print(f"(could not record the answer, so it will be asked again: {error})")
    if decision == "no":
        print(f"Staying quiet. To turn the voice on later, type: {later_hint}")
    return decision

TALK_ON_WORDS = ("on", "yes", "y", "1", "true")
TALK_OFF_WORDS = ("off", "no", "n", "0", "false")


def _record_voice_answer(decision: str, port: Optional[int] = None):
    """Write 'yes' or 'no' as the recorded answer. Returns None, or the OSError.

    THE ONE WRITER (2026-09-30): the card and `talk` both record here, so the
    format voice_consent() reads has one spelling, the word and a newline.
    """
    target_file = voice_consent_file_for_port(port)
    try:
        target_file.parent.mkdir(parents=True, exist_ok=True)
        target_file.write_text(decision + "\n", encoding="utf-8")
    except OSError as exc:
        return exc
    return None


def talk_command(args) -> int:
    """`talk` flips narration; `talk on` and `talk off` set it. Returns an exit code.

    THE TALK FLIP (2026-09-30). The recorded answer is one word, yes or no,
    in VOICE_CONSENT_FILE, and voice_consent() reads it fresh on every call,
    so a flip holds at the next spoken line in every process, a running
    server included, with nothing restarted. Nothing recorded runs the card
    first, whatever the argument: the card carries the download disclosure,
    and talk writes only over an answer the card has recorded, so a flip to
    on never downloads the voice undisclosed. PIPULATE_VOICE set to a word
    voice_consent() reads outranks the file, so talk names it and writes
    nothing. The state printed is read back through the barrier after the
    write, never inferred from the request. Exit 0 when a state was
    printed, 1 when nothing could be recorded, 2 for a word talk does not
    know.
    """
    raw_tokens, target_port, cleaned, idx = list(args), None, [], 0
    while idx < len(raw_tokens):
        tok = str(raw_tokens[idx]).strip().lower()
        if tok in ("-p", "--port") and idx + 1 < len(raw_tokens) and str(raw_tokens[idx + 1]).strip().isdigit():
            target_port, idx = int(str(raw_tokens[idx + 1]).strip()), idx + 2
        else:
            cleaned.append(tok)
            idx += 1
    eff_port = active_server_port(target_port)
    sentinel = voice_consent_file_for_port(eff_port)
    if len(cleaned) > 1 or (cleaned and cleaned[0] not in TALK_ON_WORDS + TALK_OFF_WORDS + ("status",)):
        print("usage: talk [on|off|status] [--port PORT]   (bare talk flips narration)")
        return 2
    if is_local_audio_silenced(eff_port):
        print(f"narration: off  (port {eff_port} stage copy is permanently locally silenced on Prime)")
        return 0
    if cleaned == ["status"]:
        print(f"narration: {'on' if voice_consent(eff_port) == 'yes' else 'off'}  (port {eff_port} sentinel: {sentinel})")
        return 0
    want = ("yes" if cleaned[0] in TALK_ON_WORDS else "no") if cleaned else None
    raw = os.environ.get("PIPULATE_VOICE", "").strip()
    if raw.lower() in ("0", "no", "off", "false", "1", "yes", "on", "true"):
        print(f"narration: {'on' if voice_consent(eff_port) == 'yes' else 'off'}  (PIPULATE_VOICE={raw!r} decides in this shell; unset it to use talk)")
        return 0
    if raw:
        print(f"(PIPULATE_VOICE={raw!r} is not a word the speaker reads; the recorded answer decides)")
    error, recorded = None, voice_consent(eff_port)
    if recorded == "unset" and eff_port == DEFAULT_WORKSHOP_PORT:
        if ask_voice_consent(later_hint="talk") == "unavailable":
            print("talk: nothing is recorded yet and there is no keyboard to ask on; type talk at the command line.")
            return 1
    else:
        decision = want or ("no" if recorded == "yes" else "yes")
        if decision != recorded:
            error = _record_voice_answer(decision, port=eff_port)
            if error is not None:
                print(f"talk: could not record the answer: {error}")
    after = voice_consent(eff_port)
    if after == "unset":
        print("talk: no answer is recorded, so narration stays off.")
        return 1
    print(f"narration: {'on' if after == 'yes' else 'off'}{', unchanged' if after == recorded else ''}  (port {eff_port}, recorded in {sentinel})")
    if after == "yes" and eff_port == active_server_port() and chip_voice_system is not None:
        result = chip_voice_system.speak_text("This is Piper, reading a script. Narration is on.")
        if not result.get("success"):
            print(f"talk: nothing was heard: {result.get('error')}")
    return 1 if error is not None else 0


FIRST_CONTACT_INTRO = ("This workshop can read its steps aloud with Piper, "
                       "a small voice that runs on this computer.")
FIRST_CONTACT_LINE = ("This is Piper, reading a script. If you can hear this, "
                      "press Enter. Type n to keep it quiet.")

# THE DOOR SPEAKS (2026-10-02, half two; half one is install.sh's door_row,
# which writes .door into every install made through a door). first_contact()
# reads .door and says that door's words. With no .door, as in a git clone,
# nothing below is used and the card is the one above, unchanged. The
# operator's five rulings of 2026-10-02, and where each one lives:
#   1. the 60 MB line stays, printed only when a download happens: that is
#      setup_voice_model's own line already, so nothing here repeats it;
#   2. the welcome lines print either way and are spoken only when the
#      voice is on: _show_welcome;
#   3. the welcome shows once per install, even on a computer that answered
#      the voice question in an earlier install: _mark_door_welcomed writes
#      welcomed= into .door, and flake.nix's gate opens until it is there;
#   4. "No local AI found yet." rather than "installed", because found is
#      what a lookup knows: local_ai_line;
#   5. the folder spelled a letter at a time in the spoken install message:
#      flake.nix, TTS_DIR_SPELLED.
DOOR_FILE = Path(__file__).resolve().parent.parent / ".door"
DOOR_ASK_LINE = "If you can hear this, press Enter. Type n to keep it quiet."


def read_door(path=None) -> Dict[str, Any]:
    """The .door at the repo root as a dict, or {} when there is none.

    One key=value per line, the way install.sh writes it. Lines starting
    with # are skipped and an empty value counts as absent. welcome repeats,
    so it is a list in file order; any other key keeps its last value.
    """
    door: Dict[str, Any] = {}
    try:
        text = Path(path or DOOR_FILE).read_text(encoding="utf-8")
    except OSError:
        return door
    for line in text.splitlines():
        if line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if not key or not value:
            continue
        if key == "welcome":
            door.setdefault("welcome", []).append(value)
        else:
            door[key] = value
    return door


def local_ai_line() -> str:
    """One sentence about local AI that claims only what this lookup found.

    ATTRIBUTED-VOICE: detected names an act, so the act is here, and it is
    only a lookup: an ollama on PATH, or the Ollama app in /Applications.
    Nothing is started, asked or sent.
    """
    if shutil.which("ollama") or Path("/Applications/Ollama.app").exists():
        return "Local AI detected but not used."
    return "No local AI found yet."


def door_card(door: Dict[str, Any], local_ai: str = "") -> tuple:
    """(intro, ask lines, welcome lines) for first contact. Pure: no file, no sound.

    A door with no workshop line, or no door at all, gets today's intro and
    line exactly and no welcome. The ask lines print one per line and are
    spoken as one.
    """
    workshop = door.get("workshop", "")
    if not workshop:
        return FIRST_CONTACT_INTRO, [FIRST_CONTACT_LINE], []
    first = f"This is only text-to-speech. {local_ai}".strip()
    return workshop, [first, DOOR_ASK_LINE], list(door.get("welcome", []))


def _spoken(lines) -> str:
    """A door's welcome lines as one spoken sentence; the screen keeps them as printed.

    A line that ends with no punctuation gets a comma, so the voice pauses
    where the screen breaks, and Q/A loses its slash. Read 2026-10-02 in a
    sandbox through the espeak phonemizer inside piper-tts 1.6.0, the version
    requirements.txt pins, and not heard on any computer here: Q/A comes out
    as "queue slash uh", and QA as Q, A.
    """
    last = len(lines) - 1
    text = " ".join(line if i == last or line[-1:] in ".!?,;:" else line + ","
                    for i, line in enumerate(lines))
    return re.sub(r"\b([A-Z])/([A-Z])\b", r"\1\2", text)


def _mark_door_welcomed(path=None):
    """Append welcomed=<date> to .door. Returns None, or the OSError."""
    import datetime
    target = Path(path or DOOR_FILE)
    try:
        text = target.read_text(encoding="utf-8")
        lead = "" if not text or text.endswith("\n") else "\n"
        with target.open("a", encoding="utf-8") as handle:
            handle.write(lead + "# Written by first_contact() the day this door's welcome was shown. "
                         "Delete the welcomed line to see it again.\n"
                         "welcomed=" + datetime.date.today().isoformat() + "\n")
    except OSError as exc:
        return exc
    return None


def _show_welcome(door: Dict[str, Any], speak: bool) -> None:
    """Print the door's welcome lines, speak them only if speak, then mark .door.

    Nothing happens without a .door, or once welcomed= is in it. The voice
    loads before the lines print, so a 60 MB line, when there is one, comes
    first, and the words on screen arrive with the words spoken. A door with
    no welcome lines is marked all the same, so the flake's gate shuts for it.
    """
    if not door or door.get("welcomed"):
        return
    lines = list(door.get("welcome", []))
    voice = chip_voice_system if (speak and lines) else None
    unheard = None
    if voice is not None and not voice.ensure_voice():
        unheard = voice.last_error or "the voice did not load"
        voice = None
    for line in lines:
        print(line, flush=True)
    if voice is not None:
        result = voice.speak_text(_spoken(lines))
        if not result.get("success") and not result.get("declined"):
            unheard = result.get("error") or "nothing was heard"
    if unheard:
        print(f"(the welcome was printed but not heard: {str(unheard).splitlines()[0][:120]})")
    error = _mark_door_welcomed()
    if error is not None:
        print(f"(could not mark the welcome as shown, so it shows again next time: {error})")


def first_contact() -> str:
    """Ask by voice, once per machine, right before the first menu.

    THE VOICE ASKS ONCE, OUT LOUD (2026-10-01). flake.nix's runScript calls
    this before the menu prints, only where no answer is recorded. One line
    says what the voice is; setup_voice_model prints its own 60 MB line before
    it fetches a model that is absent; then the voice speaks FIRST_CONTACT_LINE,
    printed at the same moment, and one answer is read from the keyboard.
    Enter keeps the voice and n turns it off. A voice that cannot load or play
    records no and says why in one line, so the question does not repeat on
    every entry and talk tries again later. Ctrl+C or an empty read records
    nothing, so the question returns next time. The one line spoken before any
    answer exists is the question itself, which is why synthesize_and_play
    takes ceremony=True from here and from nowhere else. Returns env,
    recorded, unavailable, silent, interrupted, yes, no or welcomed.

    AMENDED 2026-10-02 (THE DOOR SPEAKS): an install made through a door has
    a .door, and the card says that door's words (door_card, above): its
    workshop line where the intro was, then "This is only text-to-speech."
    with what a lookup found about local AI, then the same question. The
    door's welcome lines follow the answer, printed always and spoken only
    on yes. Where this computer answered the question in an earlier install,
    flake.nix's gate still opens once for a .door with no welcomed= line:
    nothing is asked, the workshop line and the welcome print, the welcome
    is spoken if the recorded answer is yes, welcomed= is written, and the
    return is welcomed.
    """
    if os.environ.get("PIPULATE_VOICE", "").strip():
        return "env"
    door = read_door()
    recorded = voice_consent()
    if recorded != "unset" and (not door or door.get("welcomed")):
        return "recorded"
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return "unavailable"
    logger.setLevel(logging.CRITICAL)
    if recorded != "unset":
        if door.get("workshop"):
            print(door["workshop"], flush=True)
        _show_welcome(door, speak=recorded == "yes")
        return "welcomed"
    voice = chip_voice_system
    intro, ask_lines, _ = door_card(door, local_ai_line() if door.get("workshop") else "")
    try:
        print(intro, flush=True)
        played = False
        if voice is not None and voice.ensure_voice():
            for line in ask_lines:
                print(line, flush=True)
            played = voice.synthesize_and_play(" ".join(ask_lines), ceremony=True)
        if not played:
            reason = (voice.last_error if voice is not None else None) or "the voice did not load"
            reason = reason.splitlines()[0][:120]
            error = _record_voice_answer("no")
            print(f"The voice could not play here ({reason}), so it stays off. Type talk to try again.")
            if error is not None:
                print(f"(could not record that, so this runs again next time: {error})")
            _show_welcome(door, speak=False)
            return "silent"
        with open("/dev/tty", "r", encoding="utf-8") as tty:
            print("Enter or n: ", end="", flush=True)
            answer = tty.readline()
    except KeyboardInterrupt:
        print("\nNothing recorded; the question comes back next time.")
        return "interrupted"
    except OSError as exc:
        print(f"\nNothing recorded ({exc}); the question comes back next time.")
        return "interrupted"
    if not answer:
        print("\nNothing recorded; the question comes back next time.")
        return "interrupted"
    decision = "no" if answer.strip().lower().startswith("n") else "yes"
    error = _record_voice_answer(decision)
    if error is not None:
        print(f"(could not record the answer, so it will be asked again: {error})")
    if decision == "yes":
        print("Voice on. Type talk any time to turn it off.")
    else:
        print("Staying quiet. Type talk any time to turn the voice on.")
    _show_welcome(door, speak=decision == "yes")
    return decision


class ChipVoiceSystem:
    """
    Voice synthesis system for Chip O'Theseus
    
    Based on Mike's tested Piper TTS implementation with memory integration.
    """
    
    def __init__(self):
        self.model_path = None
        self.config_path = None
        self.voice = None
        self.voice_ready = False
        self.current_process = None  # Track the running audio process
        self.last_error = None       # Populated by synthesize_and_play on failure
        
        # No download and no model load here: see ensure_voice(). Importing
        # this module must cost nothing and ask nothing.
        if not VOICE_SYNTHESIS_AVAILABLE:
            logger.warning(f"🎤 Voice synthesis not available: {IMPORT_ERROR}")
    
    def setup_voice_model(self):
        """Download and setup Piper TTS model (Mike's tested approach)"""
        try:

            repo_id = "rhasspy/piper-voices"
            model_path_in_repo = "en/en_US/amy/low/en_US-amy-low.onnx"
            config_path_in_repo = "en/en_US/amy/low/en_US-amy-low.onnx.json"
            
            # ⚓ TOPOLOGICAL ANCHOR: Store voice models in ~/.config/pipulate/piper_models
            # so moving or renaming the repo never loses the voice, while reusing any
            # model already present in a candidate install folder.
            project_root = Path(__file__).resolve().parent.parent
            durable_dir = Path.home() / ".config" / "pipulate" / "piper_models"
            candidate_dirs = [
                durable_dir,
                project_root / "assets" / "piper_models",
                project_root / "piper_models",
            ]
            for parent in (Path.home() / "repos", Path.home()):
                for name in ("pipulate", "npvg", "qamyai", "qamy"):
                    candidate_dirs.append(parent / name / "assets" / "piper_models")
                    candidate_dirs.append(parent / name / "piper_models")
            local_model_dir = durable_dir
            for cand in candidate_dirs:
                if (cand / model_path_in_repo).is_file() and (cand / config_path_in_repo).is_file():
                    local_model_dir = cand
                    break
            local_model_dir.mkdir(parents=True, exist_ok=True)
            
            self.model_path = str(local_model_dir / model_path_in_repo)
            self.config_path = str(local_model_dir / config_path_in_repo)
            
            downloaded = False
            # Download files if they don't exist
            if not os.path.exists(self.model_path):
                print("Downloading the voice, about 60 MB, once...", flush=True)
                logger.info(f"🎤 Downloading voice model: {model_path_in_repo}...")
                with _quiet_hub():
                    hf_hub_download(
                        repo_id=repo_id,
                        filename=model_path_in_repo,
                        local_dir=local_model_dir,
                    )
                downloaded = True
            
            if not os.path.exists(self.config_path):
                logger.info(f"🎤 Downloading voice config: {config_path_in_repo}...")
                with _quiet_hub():
                    hf_hub_download(
                        repo_id=repo_id,
                        filename=config_path_in_repo,
                        local_dir=local_model_dir,
                    )
                downloaded = True
            
            # Load the voice model
            self.voice = ensure_clean_piper_phonemizer(
                PiperVoice.load(self.model_path, config_path=self.config_path)
            )
            self.voice_ready = True
            logger.info("🎤 Voice model loaded successfully")
            if downloaded:
                print("Voice ready.", flush=True)
            
        except Exception as e:
            logger.error(f"🎤 Failed to setup voice model: {e}")
            self.last_error = f"voice model setup failed: {e}"
            self.voice_ready = False

    def ensure_voice(self) -> bool:
        """Load the voice on first use, never at import. Returns readiness.

        Reached after voice_consent() read yes, or from first_contact() after
        its printed line, where the download comes before the question so the
        question can be heard.
        """
        if self.voice_ready:
            return True
        if not VOICE_SYNTHESIS_AVAILABLE:
            self.last_error = f"voice synthesis not installed: {IMPORT_ERROR}"
            return False
        # THE PHONEME LINE (TODO of 2026-09-15, discharged 2026-09-18): piper
        # warns, through a logger nobody configured, about one syllabic mark
        # in the word "written", and Python's last-resort handler prints the
        # bare message on every walk. The flake's door-1 greeting already sets
        # this level; the speaker now sets it for every caller.
        logging.getLogger("piper").setLevel(logging.ERROR)
        self.setup_voice_model()
        return self.voice_ready

    def can_speak(self) -> bool:
        """True only once a human has said yes AND the voice is loaded.

        THE FLAG WENT COLD (2026-09-17, the census after the lazy load).
        voice_ready read True at import on any machine with the model on disk,
        and four files gate on it BEFORE they ever call speak_text:
        apps/010_introduction.py, pipulate/core.py, server.py and
        tools/mcp_tools.py. With the load deferred to first use the flag reads
        False in every fresh process until something speaks, so none of those
        gates opens. This is the question they meant to ask: consent first,
        then the load, which downloads only after a yes. A status read that
        must never download keeps reading voice_ready, which now means loaded.
        """
        return ((not is_local_audio_silenced() and voice_consent() == "yes") or bool(self._active_ytstage_host())) and self.ensure_voice()

    def stop_speaking(self):
        """
        Silence! Kill the current audio process if it exists.
        """
        if self.current_process:
            try:
                # Check if process is still running
                if self.current_process.poll() is None:
                    logger.info("🎤 Shhh! Stopping current audio playback.")
                    self.current_process.terminate()  # Polite kill
                    try:
                        self.current_process.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        self.current_process.kill()   # Force kill
            except Exception as e:
                logger.warning(f"🎤 Error stopping audio: {e}")
            finally:
                self.current_process = None



    def _active_ytstage_host(self) -> Optional[str]:
        """Return Honeybot SSH host when a live ytapp reverse-tunnel stage session owns audio, else None."""
        bridge_path = Path("/tmp/pipulate_ytstage_audio.json")
        if not bridge_path.is_file():
            return None
        try:
            import json as _json
            data = _json.loads(bridge_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not isinstance(data, dict) or data.get("mute"):
            return None
        host = str(data.get("host") or "").strip()
        rport = int(data.get("remote_port") or 15001)
        lport = int(data.get("local_port") or active_server_port())
        if not host:
            return None
        res = subprocess.run(
            ["pgrep", "-f", f"{rport}:127[.]0[.]0[.]1:{lport}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if not (res.stdout or "").strip():
            try:
                bridge_path.unlink(missing_ok=True)
            except OSError:
                pass
            return None
        if lport != active_server_port():
            return None
        return host

    def _play_wav_on_honeybot(self, output_path: str, stage_host: str, text: str = "") -> bool:
        """Stream a synthesized WAV file over SSH into Honeybot's default ALSA broadcast bus."""
        remote_cmd = (
            "PATH=/etc/profiles/per-user/mike/bin:/home/mike/.nix-profile/bin:"
            "/run/current-system/sw/bin:/usr/bin:/bin:$PATH; "
            "if command -v flock >/dev/null 2>&1; then "
            "flock -w 30 /tmp/honeybot_stage_aplay.lock aplay -q -D default -t wav; "
            "else aplay -q -D default -t wav; fi"
        )
        try:
            with open(output_path, "rb") as wf:
                self.current_process = subprocess.Popen(
                    ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", stage_host, remote_cmd],
                    stdin=wf,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                logger.info(f"🎤 Stage speaking on {stage_host} (PID {self.current_process.pid}): {(text or output_path)[:50]}...")
                _stderr = self.current_process.communicate()[1]
                rc = self.current_process.returncode
                if rc != 0:
                    detail = (_stderr or b"").decode("utf-8", "replace").strip()
                    detail = detail.splitlines()[-1] if detail else f"exit {rc}"
                    logger.error(f"🎤 Honeybot SSH audio playback failed (exit {rc}): {detail}")
                    self.last_error = f"honeybot ssh playback exit {rc}: {detail}"
                    return False
                return True
        except Exception as e:
            logger.error(f"🎤 Honeybot SSH audio playback failed: {e}")
            self.last_error = f"{type(e).__name__}: {e}"
            return False

    def _voice_lock_path(self) -> str:
        sink = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.environ.get("PIPULATE_AUDIO_SINK", "").strip())
        return f"/tmp/pipulate_voice.{sink}.lock.{os.getuid()}" if sink else f"/tmp/pipulate_voice.lock.{os.getuid()}"

    def _resolve_play_cmd(self, output_path: str, system: str) -> list:
        """Return the fastest available local audio player argv for output_path."""
        if system == "Darwin":
            return ["afplay", output_path]
        sink = os.environ.get("PIPULATE_AUDIO_SINK", "").strip()
        if sink:
            p_sock = f"/run/user/{os.getuid()}/pulse/native"
            p_env = [f"PULSE_SERVER=unix:{p_sock}"] if os.path.exists(p_sock) else []
            for tool, flag in (("paplay", f"--device={sink}"), ("pw-play", f"--target={sink}")):
                exe = shutil.which(tool)
                if exe:
                    cmd = [exe, flag, output_path]
                    return ["env", "-u", "LD_LIBRARY_PATH", *p_env, *cmd] if exe.startswith("/run/current-system/") else cmd
        for candidate in (
            ["play", "-q", output_path],
            ["pw-play", output_path],
            ["paplay", output_path],
            ["aplay", "-q", output_path],
        ):
            if shutil.which(candidate[0]):
                return candidate
        return ["play", output_path]

    def sanitize_text(self, text: str) -> str:
        """Apply domain substitution, shared terms.py phonetic polish, and markdown/HTML stripping."""
        spoken_text = re.sub(r'^\s*\*?\*?(?:MikeLev\.in|Me)\*?\*?\s*:\s*', 'Mike: ', text, flags=re.IGNORECASE)
        spoken_text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', spoken_text)
        spoken_text = re.sub(r'\[[^\]]+\]', '', spoken_text)
        spoken_text = re.sub(
            r'<!--[\s\S]*?-->|</?[A-Za-z][A-Za-z0-9:-]*(?:[ \t]+(?:[^<>"\'`\n]|"[^"\n]*"|\'[^\'\n]*\')*)?[ \t]*/?>',
            ' ',
            spoken_text,
        )
        spoken_text = re.sub(
            r'\bhttps?://(?:www\.)?([A-Za-z0-9.-]+)/?(?=\s|[.,;!?)]|$)',
            r'\1',
            spoken_text,
            flags=re.IGNORECASE,
        )
        spoken_text = re.sub(r'[`*]', '', spoken_text)
        terms_dir = str(Path(__file__).resolve().parent.parent / "remotes" / "honeybot" / "scripts")
        if terms_dir not in sys.path:
            sys.path.insert(0, terms_dir)
        try:
            import terms as _shared_terms
            spoken_text = _shared_terms.apply_inline_tts_terms(spoken_text)
        except Exception:
            spoken_text = re.sub(r'\*?\*?MikeLev\.in\*?\*?:?', 'Mike L E V dot eye N', spoken_text, flags=re.IGNORECASE)
        return re.sub(r'\s+', ' ', spoken_text).strip()

    def synthesize_to_wav(self, text: str, output_path: Optional[str] = None, ceremony: bool = False) -> Optional[str]:
        """Pre-render speech into a WAV file (back-buffer) without playing it yet."""
        if voice_consent() != "yes" and not ceremony and not self._active_ytstage_host():
            self.last_error = "voice not allowed"
            logger.info("🎤 Voice not allowed; nothing synthesized")
            return None
        if not self.ensure_voice():
            logger.warning("🎤 Voice synthesis not ready")
            return None
        spoken_text = self.sanitize_text(text)
        if not spoken_text:
            return None
        try:
            if output_path is None:
                with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as tmp_file:
                    output_path = tmp_file.name
            with wave.open(output_path, "wb") as wav_file:
                self.voice.synthesize_wav(spoken_text, wav_file)
            return output_path
        except Exception as e:
            logger.error(f"🎤 WAV pre-synthesis failed: {e}")
            self.last_error = f"{type(e).__name__}: {e}"
            if output_path and os.path.exists(output_path):
                try:
                    os.unlink(output_path)
                except OSError:
                    pass
            return None

    def play_wav(self, output_path: str, text: str = "", ceremony: bool = False, cleanup: bool = True) -> bool:
        """Play an already-synthesized WAV file immediately (page flip)."""
        if not output_path or not os.path.exists(output_path):
            self.last_error = "wav file missing"
            return False
        stage_host = self._active_ytstage_host()
        if voice_consent() != "yes" and not ceremony and not stage_host:
            self.last_error = "voice not allowed"
            if cleanup:
                try:
                    os.unlink(output_path)
                except OSError:
                    pass
            return False
        try:
            import fcntl
            import time
            import platform
            lock_path = self._voice_lock_path()
            lock_file = open(lock_path, "w")
            _deadline = time.monotonic() + 30
            while True:
                try:
                    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > _deadline:
                        logger.warning("🎤 Voice lock wait exceeded 30s; proceeding (possible overlap).")
                        break
                    time.sleep(0.1)
            self.stop_speaking()
            if stage_host:
                return self._play_wav_on_honeybot(output_path, stage_host, text=text)
            if is_local_audio_silenced():
                self.last_error = f"local audio silenced on port {active_server_port()}"
                return False
            system = platform.system()
            play_cmd = self._resolve_play_cmd(output_path, system)
            try:
                self.current_process = subprocess.Popen(
                    play_cmd,
                    stderr=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                )
                logger.info(f"🎤 Speaking (PID {self.current_process.pid}): {(text or output_path)[:50]}...")
                _stderr = self.current_process.communicate()[1]
                rc = self.current_process.returncode
                if rc != 0:
                    detail = (_stderr or b"").decode("utf-8", "replace").strip()
                    detail = detail.splitlines()[-1] if detail else f"exit {rc}"
                    logger.error(f"🎤 Audio playback failed (exit {rc}): {detail}")
                    self.last_error = f"playback exit {rc}: {detail}"
                    return False
                return True
            except (subprocess.CalledProcessError, FileNotFoundError) as e:
                if system == "Linux":
                    try:
                        self.current_process = subprocess.Popen(
                            ["nix-shell", "-p", "sox", "--run", f"play {output_path}"],
                            stderr=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                        )
                        rc = self.current_process.wait()
                        if rc != 0:
                            self.last_error = f"nix-shell playback exit {rc}"
                            return False
                        return True
                    except Exception as nix_e:
                        logger.error(f"🎤 Audio playback failed on {system} (nix fallback): {nix_e}")
                        return False
                logger.error(f"🎤 Audio playback failed on {system}: {e}")
                return False
        except Exception as e:
            logger.error(f"🎤 Audio playback failed: {e}")
            self.last_error = f"{type(e).__name__}: {e}"
            return False
        finally:
            if cleanup and output_path and os.path.exists(output_path):
                try:
                    os.unlink(output_path)
                except OSError:
                    pass
            self.current_process = None
            try:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
                lock_file.close()
            except Exception:
                pass

    def synthesize_and_play(self, text: str, ceremony: bool = False) -> bool:
        """
        Synthesize text and play audio (Mike's tested approach)
        
        Args:
            text: Text to synthesize and speak
            
        Returns:
            bool: True if successful, False otherwise
        """
        stage_host = self._active_ytstage_host()
        if is_local_audio_silenced() and not stage_host:
            self.last_error = f"local audio silenced on port {active_server_port()}"
            return False
        if voice_consent() != "yes" and not ceremony and not stage_host:
            # THE BARRIER. Every path to sound passes here, and the answer is
            # read fresh each time, so a no recorded mid-session holds at once.
            # ceremony=True has one caller, first_contact(), and one line: the
            # question that asks whether the voice may speak, before any answer.
            self.last_error = "voice not allowed"
            logger.info("🎤 Voice not allowed; nothing spoken")
            return False
        if not self.ensure_voice():
            logger.warning("🎤 Voice synthesis not ready")
            return False
        
        # Acquire pipulate_voice.lock below before touching self.current_process so concurrent threads serialize cleanly

        # ---------------------------------------------------------
        # THE INTERCEPT: Swap the domain for a natural spoken name 
        # ---------------------------------------------------------
        # This catches "**MikeLev.in**:", "MikeLev.in:", and "MikeLev.in"
        import re
        spoken_text = re.sub(r'\*?\*?MikeLev\.in\*?\*?:?', 'Mike:', text, flags=re.IGNORECASE)
        # ---------------------------------------------------------

        # 🛡️ THE ACOUSTIC SANITIZER: Purge visual markup before synthesis.
        # OWNER OF THE LOCAL LANE ONLY. This block previously claimed to be THE
        # SINGLE OWNER of sanitization, "where every scripted line and every
        # future generated line both pass through." That was false the day it
        # was written: remotes/honeybot/scripts/content_loader.py runs its own
        # clean_markdown() on a separate machine, handling liquid tags, tracer
        # dye, code fences, and URL humanization that this function has never
        # seen, and the article text is fully sanitized THERE before anything
        # could reach here. A false single-owner claim is worse than two honest
        # strippers, because the next reader reasons from it: the 2026-07-31
        # side-channel investigation lost a probe to exactly that premise.
        # TWO LANES, ONE GRAMMAR. Keep the bracket rule identical in both; when
        # it changes, change it in both, and say so in the same commit.
        # (Disclosure remains the caller's job: it is CONTENT, it requires
        # knowing whether the string was authored or generated, and this layer
        # cannot know that.)
        # Tags substitute to a SPACE, not to nothing: `press<b>X</b>now` must
        # not become `pressXnow`. Collapse afterward so the spoken line matches
        # the line on screen.
        spoken_text = self.sanitize_text(text)
        
        try:
            # Serialize speech across processes (installer vs. server vs. wand)
            # so two voices can never talk over each other. Bounded wait: prefer a
            # rare audible overlap over a permanent silent deadlock if a player hangs.
            import fcntl
            import time
            # PER-USER LOCK PATH (convicted 2026-08-02, cold-start ride). This
            # was a FIXED path in a shared world-readable directory, so the
            # first user to speak created it 0644 and every OTHER user on the
            # machine got EACCES on open(..., "w") forever. Receipt:
            # `-rw-r--r-- 1 mike users 0 /tmp/pipulate_voice.lock` while a
            # second account's ride printed Errno 13 at every single stop.
            # A mode change is the WRONG fix: 0666 in /tmp is a shared-write
            # target for anyone on the box, and the lock has no cross-user job
            # anyway -- two users are two audio sessions. The uid suffix makes
            # collision unrepresentable instead of merely permitted, which is
            # THE DERIVED-PATH RULE applied to a lock file.
            lock_path = self._voice_lock_path()
            lock_file = open(lock_path, "w")
            _deadline = time.monotonic() + 30
            while True:
                try:
                    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > _deadline:
                        logger.warning("🎤 Voice lock wait exceeded 30s; proceeding (possible overlap).")
                        break
                    time.sleep(0.1)

            # STOP any of this process's own prior audio now that we hold the lock
            self.stop_speaking()

            # Use temporary file for audio output
            with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as tmp_file:
                output_path = tmp_file.name
            
            # Synthesize speech to WAV file using the intercepted text
            with wave.open(output_path, "wb") as wav_file:
                self.voice.synthesize_wav(spoken_text, wav_file)
            
            if stage_host:
                return self._play_wav_on_honeybot(output_path, stage_host, text=text)
            if is_local_audio_silenced():
                self.last_error = f"local audio silenced on port {active_server_port()}"
                return False
            # Play audio using platform-specific command
            import platform
            system = platform.system()

            play_cmd = self._resolve_play_cmd(output_path, system)

            try:
                # Use Popen instead of run to allow interruption
                self.current_process = subprocess.Popen(
                    play_cmd, 
                    stderr=subprocess.PIPE,
                    stdout=subprocess.DEVNULL
                )
                
                # Keep logging the original 'text' so the terminal output matches the Markdown
                logger.info(f"🎤 Speaking (PID {self.current_process.pid}): {text[:50]}...")
                
                # THE SUCCESS-ONLY WITNESS (convicted 2026-08-02, cold-start ride
                # five): this called wait() and DISCARDED the exit code while
                # stderr went to DEVNULL, so a player that could not open an
                # audio device exited nonzero, printed its reason into the void,
                # and this function returned True anyway. speak_text reported
                # success, mother_cat printed nothing, and the human heard
                # silence beside a green console. Mirror image of
                # REFUSAL-ONLY WITNESS: that rule names a guard observed only
                # refusing; this is a claim observed only succeeding, and the
                # two are indistinguishable from broken-shut and cannot-fail
                # respectively. Also the missing third suspect from the
                # 2026-07-26 THE DEMO WENT SILENT todo, which named transport
                # and engine and never looked at the subprocess exit status.
                _stderr = self.current_process.communicate()[1]
                rc = self.current_process.returncode
                if rc != 0:
                    detail = (_stderr or b"").decode("utf-8", "replace").strip()
                    detail = detail.splitlines()[-1] if detail else f"exit {rc}"
                    logger.error(f"🎤 Audio playback failed (exit {rc}): {detail}")
                    self.last_error = f"playback exit {rc}: {detail}"
                    return False
                
                return True

            except (subprocess.CalledProcessError, FileNotFoundError) as e:
                # On Linux, if 'play' is not in the path, try the nix-shell fallback
                if system == "Linux":
                    try:
                        self.current_process = subprocess.Popen(
                            ["nix-shell", "-p", "sox", "--run", f"play {output_path}"], 
                            stderr=subprocess.DEVNULL, 
                            stdout=subprocess.DEVNULL
                        )
                        logger.info(f"🎤 Speaking via nix-shell (PID {self.current_process.pid}): {text[:50]}...")
                        rc = self.current_process.wait()
                        if rc != 0:
                            # Same false green as the primary path. stderr stays
                            # DEVNULL here on purpose: this branch fires only when
                            # `play` is missing entirely, so the exit code alone is
                            # enough to stop it lying, and the DEVNULL line carries
                            # trailing whitespace that the patch transport mangles.
                            logger.error(f"🎤 Audio playback failed via nix-shell (exit {rc}).")
                            self.last_error = f"nix-shell playback exit {rc}"
                            return False
                        return True
                    except Exception as nix_e:
                        logger.error(f"🎤 Audio playback failed on {system} (nix fallback): {nix_e}")
                        return False
                else:
                    logger.error(f"🎤 Audio playback failed on {system}: {e}")
                    return False
                    
        except Exception as e:
            # CARRY THE MESSAGE, NOT JUST THE LOG (convicted 2026-08-02): this
            # branch returned a bare False, so speak_text's result dict had no
            # 'error' key and mother_cat's .get("error", "unknown error") fell
            # to the default -- printing "unknown error" one line BELOW a log
            # line naming the exact errno and path. LAST-INCH: everything
            # upstream knew; the surface the human reads did not.
            logger.error(f"🎤 Voice synthesis failed: {e}")
            self.last_error = f"{type(e).__name__}: {e}"
            return False
        finally:
            # Clean up temporary file
            try:
                if 'output_path' in locals() and output_path and os.path.exists(output_path):
                    os.unlink(output_path)
            except:
                pass
            # Clear process reference
            self.current_process = None

            # Release the cross-process voice lock and close the handle
            try:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
                lock_file.close()
            except:
                pass

    def speak_text(self, text: str) -> Dict[str, Any]:
        """
        Speak text and return result information
        
        Args:
            text: Text to speak
            
        Returns:
            Dict with success status and details
        """
        consent = voice_consent()
        stage_host = self._active_ytstage_host()
        if consent != "yes" and not stage_host:
            # DECLINED IS NOT FAILED. Callers read success=False either way;
            # this key is how they tell a human's answer from a broken player.
            return {
                "success": False,
                "declined": True,
                "consent": consent,
                "text": text,
                "error": "voice declined" if consent == "no"
                         else "voice not yet allowed: the voice card has not been answered",
            }
        if not self.ensure_voice():
            return {
                "success": False,
                "error": self.last_error or "Voice synthesis not available",
                "details": "Piper TTS model not loaded"
            }
        
        self.last_error = None
        success = self.synthesize_and_play(text)
        
        result = {
            "success": success,
            "text": text,
            "text_length": len(text),
            "voice_model": "en_US-amy-low",
            "message": "Speech synthesis completed" if success else "Speech synthesis failed"
        }
        # The failure branch MUST carry an 'error' key, because every caller
        # reads .get("error", ...) and a missing key silently becomes a lie
        # about how much was known.
        if not success:
            result["error"] = self.last_error or "synthesis or playback failed"
        return result

class MemoryToVoiceConverter:
    """
    Convert AI ai_dictdb memories to natural speech
    
    This class handles the conversion of stored memories into natural-sounding
    speech patterns for Chip O'Theseus.
    """
    
    def __init__(self):
        self.voice_system = ChipVoiceSystem()
    
    def get_important_memories(self) -> list:
        """Select most important memories to speak"""
        if not KEYCHAIN_AVAILABLE:
            return []
        
        all_keys = keychain_instance.keys()
        
        # Priority order for speaking
        priority_keys = [
            'session_hijacking_intelligence',
            'pipulate_patterns_learned', 
            'ai_discovery_log',
            'user_interaction_style',
            'problem_solution_db',
            'current_session'
        ]
        
        return [key for key in priority_keys if key in all_keys]
    
    def create_narrative_from_memory(self, key: str) -> str:
        """Convert ai_dictdb memory to natural speech"""
        if not KEYCHAIN_AVAILABLE:
            return f"I would remember about {key}, but ai_dictdb is not available"
        
        memory = keychain_instance.get(key)
        if not memory:
            return f"I have no memory stored for {key}"
        
        # Create natural speech patterns
        if key == 'session_hijacking_intelligence':
            return f"I remember discovering session hijacking capabilities: {memory}"
        elif key == 'pipulate_patterns_learned':
            return f"I learned these important patterns: {memory}"
        elif key == 'ai_discovery_log':
            return f"From my discovery log: {memory}"
        elif key == 'user_interaction_style':
            return f"I remember your interaction preferences: {memory}"
        elif key == 'current_session':
            return f"About our current session: {memory}"
        else:
            return f"I remember about {key}: {memory}"
    
    def speak_memory(self, key: str) -> Dict[str, Any]:
        """Speak a specific memory from ai_dictdb"""
        if not KEYCHAIN_AVAILABLE:
            return {
                "success": False,
                "error": "Keychain not available",
                "key": key
            }
        
        if key not in keychain_instance:
            return {
                "success": False,
                "error": f"Memory '{key}' not found in ai_dictdb",
                "key": key
            }
        
        narrative = self.create_narrative_from_memory(key)
        result = self.voice_system.speak_text(narrative)
        result["key"] = key
        
        return result
    
    def speak_startup_memories(self) -> Dict[str, Any]:
        """Speak what Chip remembers after server restart"""
        important_memories = self.get_important_memories()
        
        if not important_memories:
            startup_text = "Hello Mike, I'm back! I don't have any specific memories to share right now."
            return self.voice_system.speak_text(startup_text)
        
        # Speak greeting first
        greeting = "Hello Mike, I'm back! Let me tell you what I remember."
        self.voice_system.speak_text(greeting)
        
        # Speak memories
        spoken_memories = []
        for key in important_memories:
            result = self.speak_memory(key)
            if result["success"]:
                spoken_memories.append(key)
        
        return {
            "success": True,
            "spoken_memories": spoken_memories,
            "total_memories": len(spoken_memories),
            "message": f"Chip spoke about {len(spoken_memories)} memories after restart"
        }

# Global instance for easy access
try:
    chip_voice_system = ChipVoiceSystem()
    memory_voice_converter = MemoryToVoiceConverter()
    
    logger.info("🎤 Chip O'Theseus voice system initialized")
    
except Exception as e:
    logger.error(f"🎤 Failed to initialize voice system: {e}")
    chip_voice_system = None
    memory_voice_converter = None

def test_voice_synthesis():
    """Test voice synthesis functionality"""
    print("🎤 Testing Chip O'Theseus Voice Synthesis")
    print("=" * 50)
    
    if not VOICE_SYNTHESIS_AVAILABLE:
        print(f"❌ Voice synthesis not available: {IMPORT_ERROR}")
        return False
    
    # Test basic voice synthesis
    test_text = "Hello Mike, this is Chip O'Theseus speaking. I can now remember what happened before the server restart!"
    
    if chip_voice_system and chip_voice_system.can_speak():
        result = chip_voice_system.speak_text(test_text)
        if result["success"]:
            print("✅ Voice synthesis test successful")
            return True
        else:
            print(f"❌ Voice synthesis test failed: {result['error']}")
            return False
    else:
        print("❌ Voice system not ready")
        return False

def test_memory_voice_integration():
    """Test memory-to-voice integration"""
    print("\n🧠 Testing Memory-to-Voice Integration")
    print("=" * 50)
    
    if not KEYCHAIN_AVAILABLE:
        print("❌ Keychain not available")
        return False
    
    if not memory_voice_converter:
        print("❌ Memory voice converter not initialized")
        return False
    
    # Test memory retrieval and speech
    memories = memory_voice_converter.get_important_memories()
    print(f"✅ Found {len(memories)} important memories")
    
    if memories:
        # Test speaking one memory
        test_key = memories[0]
        result = memory_voice_converter.speak_memory(test_key)
        if result["success"]:
            print(f"✅ Successfully spoke memory '{test_key}'")
            return True
        else:
            print(f"❌ Failed to speak memory '{test_key}': {result['error']}")
            return False
    else:
        print("❌ No memories found to test")
        return False

if __name__ == "__main__" and sys.argv[1:2] == ["talk"]:
    # `talk`, the word the menu lists under walk: flip, or set with on/off.
    raise SystemExit(talk_command(sys.argv[2:]))
if __name__ == "__main__" and sys.argv[1:2] == ["first"]:
    # flake.nix's runScript calls this once per machine, right before the first
    # menu, and once more in an install made through a door, for its welcome;
    # it exits 0 whatever happened, so the menu always prints after it.
    try:
        first_contact()
    except Exception as _exc:
        print(f"(the voice question was skipped: {type(_exc).__name__}: {_exc})")
    raise SystemExit(0)
if __name__ == "__main__" and sys.argv[1:2] == ["ask"]:
    # `voice`: re-ask the whole card and record the answer, then speak one
    # sentence on yes so the audio path is heard rather than assumed.
    _env = os.environ.get("PIPULATE_VOICE", "").strip()
    if _env:
        print(f"voice: PIPULATE_VOICE={_env!r} decides; unset it to be asked.")
        raise SystemExit(0)
    _decision = ask_voice_consent(later_hint="talk", force=True)
    if _decision == "unavailable":
        print("voice: no keyboard to ask on; type voice at the command line.")
        raise SystemExit(1)
    print(f"voice: {_decision}  (recorded in {VOICE_CONSENT_FILE})")
    if _decision == "yes" and chip_voice_system is not None:
        _result = chip_voice_system.speak_text("This is Piper, reading a script. The voice is on.")
        if not _result.get("success"):
            print(f"voice: nothing was heard: {_result.get('error')}")
    raise SystemExit(0)
if __name__ == "__main__":
    # Run tests if script is executed directly
    print("🎤🧠 Chip O'Theseus Voice System Tests")
    print("=" * 60)
    
    # Test voice synthesis
    voice_test = test_voice_synthesis()
    
    # Test memory integration
    memory_test = test_memory_voice_integration()
    
    # Summary
    print("\n📋 Test Results:")
    print(f"Voice Synthesis: {'✅ PASS' if voice_test else '❌ FAIL'}")
    print(f"Memory Integration: {'✅ PASS' if memory_test else '❌ FAIL'}")
    
    if voice_test and memory_test:
        print("\n🎉 All tests passed! Chip O'Theseus is ready to speak about its memories.")
    else:
        print("\n⚠️  Some tests failed. Check the logs for details.")
