# Walk sounds

Two short sounds the guided walk plays while a page opens. `tick.wav` loops
from the moment the browser is launched until the page has loaded, and
`ding.wav` plays once when it has. Both are CC0 (public domain dedication)
and were re-encoded to 16-bit PCM, 44.1 kHz, stereo with ffmpeg on
2026-09-19.

- `tick.wav` (3.66 s): "clock-1.wav", OpenGameArt node 16323, by AntumDeluge, CC0.
- `ding.wav` (2.52 s): Freesound sound 611113 by 5ro4, CC0.

A copy of either file under `~/.local/share/pipulate/` is played instead of
the one here, so you can swap in your own without touching the repo. No file
in either place means no sound.

## Optional CC0 Pinball Foley Slots (Honeybot `stream.py` & `logs.py`)

`remotes/honeybot/scripts/stream.py` (`PINBALL_SFX_SLOTS`) and `logs.py`
(`PINBALL_LOGS_SFX_SLOTS`) check `~/.local/share/pipulate/` and
`assets/sounds/` for optional CC0 electromechanical pinball WAVs (from
`relwin`'s CC0 vintage *Bally* / *Gottlieb* Freesound pack `#10675`),
degrading silently when absent:

- `pinball_flipper.wav`, `pinball_flipper_l.wav`, `pinball_flipper_r.wav`: Freesound sound `171055` (`ballspop_pc1d034_softflip.wav`, 1956 *Bally Balls-A-Poppin'*) by `relwin`, CC0 (`-0.2 dBFS` peak / `~-18.5 dBFS` RMS stereo-linked soft-knee master via `python scripts/articles/common.py --broadcast flippers 24`, 16-bit PCM, 22.05 kHz; centered `1.00x`, Left `#js_panel` `0.98x` `1.00:0.35`, Right `#md_panel` `1.04x` `0.35:1.00`).
- `pinball_plunger.wav`: Overture launch & live chat Jukebox spin.
- `pinball_bumper.wav`: RFC 9110 Markdown / RAG agent (`Claude`, `ChatGPT`, `Perplexity`) bumper hit.
- `pinball_reel.wav`: Score-reel tick on daily arcade leaderboard increments.
- `pinball_jackpot.wav`: Multi-chime cascade on `HTTP 418` Teapot Rickrolls & unmasked stealth bundles.

Normalize candidate CC0 clips gently (`-14 dB`, 16-bit PCM, 22.05 kHz):

    ffmpeg -i raw_clip.wav -af "volume=-14dB" -acodec pcm_s16le -ar 22050 -ac 2 assets/sounds/pinball_plunger.wav

## Off-Git Pinball Level-Unlock Quest Slots (`pinball_card.py`)

`remotes/honeybot/scripts/pinball_card.py` resolves five per-quest achievement
chimes from `~/.local/share/pipulate/sounds/` (and `/home/mike/www/mikelev.in/assets/sounds/`
on Honeybot), keeping operator-selected Freesound packs off-git while printing
32-character decibel-mapped UTF-8 sparklines (`·▁▂▃▄▅▆▇█`):

- `quest_1_show_up.wav` (`1. SHOW UP` +100): Freesound `33308` (`erlingx`, ascending sawtooth sweep).
- `quest_2_ai_bumper.wav` (`2. AI BUMPER` +250): Freesound `171052` (`relwin`, *Cyclone* double grind-bell).
- `quest_3_brain_zip.wav` (`3. BRAIN.ZIP` +300): Freesound `72571` (`relwin`, *Aztec* repeating point-rack bell).
- `quest_4_pop_max.wav` (`4. POP MAX` +150): Freesound `172265` (`relwin`, 1972 Bally *Nip-It* low clunks & bells).
- `quest_5_tip_coin.wav` (`5. TIP COIN` +1000): Freesound `840401` (`kirkm`, two herald bells into multi-bell jackpot cascade).

Ingest, trim dead air, soft-knee normalize (`22.05 kHz`, 16-bit stereo PCM), and inspect UTF-8 sparklines:

    .venv/bin/python remotes/honeybot/scripts/pinball_card.py --ingest-downloads ~/Downloads
