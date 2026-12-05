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

## Optional CC0 Pinball Foley Slots (Honeybot `stream.py`)

`remotes/honeybot/scripts/stream.py` (`PINBALL_SFX_SLOTS`) checks
`~/.local/share/pipulate/` and `assets/sounds/` for five optional CC0
electromechanical pinball WAVs (e.g. `relwin`'s CC0 vintage *Bally* /
*Gottlieb* Freesound pack `#10675`), degrading silently when absent:

- `pinball_plunger.wav`: Overture launch & live chat Jukebox spin.
- `pinball_flipper.wav`: Live chat `RESTART` flipper slap.
- `pinball_bumper.wav`: RFC 9110 Markdown / RAG agent (`Claude`, `ChatGPT`, `Perplexity`) bumper hit.
- `pinball_reel.wav`: Score-reel tick on daily arcade leaderboard increments.
- `pinball_jackpot.wav`: Multi-chime cascade on `HTTP 418` Teapot Rickrolls & unmasked stealth bundles.

Normalize candidate CC0 clips gently (`-14 dB`, 16-bit PCM, 22.05 kHz):

    ffmpeg -i raw_clip.wav -af "volume=-14dB" -acodec pcm_s16le -ar 22050 -ac 2 assets/sounds/pinball_plunger.wav
