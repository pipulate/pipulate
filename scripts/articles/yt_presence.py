#!/usr/bin/env python3
r"""Sawtooth viewer-presence state machine for `ytwatch` cybernetic audio cues.

  3+ |          .--.
  2  |      .--'    '--.          <- Active wave: 2<->3+ never resets stopwatch
  1  |_____/            \_______  <- Ground state (<=1 viewer = solo studio)
           ^   ^  ^   ^  ^     ^
         JOIN 1m 2m  4m DROP +10m
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass


def format_spoken_duration(seconds: float) -> str:
    """Format seconds into terse Piper-friendly speech without poll-jitter seconds."""
    sec = max(0, int(round(seconds)))
    if sec < 55:
        return "1 second" if sec == 1 else f"{sec} seconds"
    mins = max(1, int(round(sec / 60.0)))
    hours, rem = divmod(mins, 60)
    if hours == 0:
        return "1 minute" if mins == 1 else f"{mins} minutes"
    h_str = "1 hour" if hours == 1 else f"{hours} hours"
    m_str = "1 minute" if rem == 1 else f"{rem} minutes"
    return h_str if rem == 0 else f"{h_str} {m_str}"


@dataclass(frozen=True)
class PresenceEvent:
    kind: str  # "ascent" | "milestone" | "ground_drop" | "ground_tick"
    viewers: int
    elapsed_sec: float
    spoken: str
    step: int = 0


class ViewerPresenceMachine:
    """Track solo ground state (<=1) vs. escalating multi-viewer waves (>=2)."""

    def __init__(self, ground_floor: int = 1, base_dwell_sec: float = 60.0, ground_remind_sec: float = 600.0) -> None:
        self.ground_floor = int(ground_floor)
        self.base_dwell_sec = max(1.0, float(base_dwell_sec))
        self.ground_remind_sec = max(1.0, float(ground_remind_sec))
        self.reset(0.0)

    def reset(self, now: float | None = None) -> None:
        self.in_ground: bool | None = None
        self.state_since: float = float(time.monotonic() if now is None else now)
        self.step: int = 0
        self.last_viewers: int = 0
        self.peak_viewers: int = 0

    def next_threshold_sec(self) -> float:
        if self.in_ground is False:
            return self.base_dwell_sec * (2**self.step)
        return self.ground_remind_sec * (self.step + 1)

    def observe(self, viewers: int, now: float | None = None) -> list[PresenceEvent]:
        ts = float(time.monotonic() if now is None else now)
        v = max(0, int(viewers))
        self.last_viewers = v
        is_ground = v <= self.ground_floor
        if self.in_ground is None or (self.in_ground and not is_ground):
            self.in_ground, self.state_since, self.step, self.peak_viewers = is_ground, ts, 0, v
            if not is_ground:
                noun = "Viewer" if v == 2 else "Viewers"
                return [PresenceEvent("ascent", v, 0.0, f"{noun} joined. {v} watching.", 0)]
            return []
        if not self.in_ground and is_ground:
            wave_sec = max(0.0, ts - self.state_since)
            self.in_ground, self.state_since, self.step, self.peak_viewers = True, ts, 0, v
            msg = f"Ground state. Solo after {format_spoken_duration(wave_sec)}."
            return [PresenceEvent("ground_drop", v, wave_sec, msg, 0)]
        elapsed = max(0.0, ts - self.state_since)
        if not is_ground:
            self.peak_viewers = max(self.peak_viewers, v)
            if elapsed < self.next_threshold_sec():
                return []
            fired = self.step
            while elapsed >= self.base_dwell_sec * (2**self.step):
                fired = self.step
                self.step += 1
            return [PresenceEvent("milestone", v, elapsed, f"{format_spoken_duration(elapsed)}. {v} watching.", fired + 1)]
        if elapsed < self.next_threshold_sec():
            return []
        while elapsed >= self.ground_remind_sec * (self.step + 1):
            self.step += 1
        return [PresenceEvent("ground_tick", v, elapsed, f"Ground state, {format_spoken_duration(elapsed)}.", self.step)]

    def status_summary(self, now: float | None = None) -> str:
        if self.in_ground is None:
            return "UNINITIALIZED"
        ts = float(time.monotonic() if now is None else now)
        el = format_spoken_duration(max(0.0, ts - self.state_since))
        nxt = format_spoken_duration(self.next_threshold_sec())
        if self.in_ground:
            return f"GROUND ({self.last_viewers} watching, solo={el}, next={nxt})"
        return f"ACTIVE ({self.last_viewers} watching, wave={el}, next={nxt}, peak={self.peak_viewers})"

    def to_dict(self, now: float | None = None) -> dict:
        ts = float(time.monotonic() if now is None else now)
        el = round(max(0.0, ts - self.state_since), 3) if self.in_ground is not None else 0.0
        return {"ground_floor": self.ground_floor, "base_dwell_sec": self.base_dwell_sec,
                "ground_remind_sec": self.ground_remind_sec, "in_ground": self.in_ground,
                "elapsed_sec": el, "step": self.step, "last_viewers": self.last_viewers, "peak_viewers": self.peak_viewers}

    @classmethod
    def from_dict(cls, data: dict, now: float | None = None) -> ViewerPresenceMachine:
        ts = float(time.monotonic() if now is None else now)
        m = cls(data.get("ground_floor", 1), data.get("base_dwell_sec", 60.0), data.get("ground_remind_sec", 600.0))
        if data.get("in_ground") in (True, False):
            m.in_ground, m.state_since = bool(data["in_ground"]), ts - max(0.0, float(data.get("elapsed_sec", 0.0)))
            m.step = max(0, int(data.get("step", 0)))
            m.last_viewers, m.peak_viewers = max(0, int(data.get("last_viewers", 0))), max(0, int(data.get("peak_viewers", 0)))
        return m


def _selftest() -> int:
    m = ViewerPresenceMachine()
    assert m.observe(1, 0.0) == [] and m.observe(1, 600.0)[0].spoken == "Ground state, 10 minutes."
    assert m.observe(2, 610.0)[0].spoken == "Viewer joined. 2 watching."
    assert m.observe(3, 640.0) == [] and m.observe(2, 670.0)[0].spoken == "1 minute. 2 watching."
    assert m.observe(2, 730.0)[0].spoken == "2 minutes. 2 watching."
    assert m.observe(2, 850.0)[0].spoken == "4 minutes. 2 watching."
    assert m.observe(2, 1090.0)[0].spoken == "8 minutes. 2 watching."
    m2 = ViewerPresenceMachine.from_dict(m.to_dict(now=1090.0), now=1090.0)
    assert m2.observe(1, 1210.0)[0].spoken == "Ground state. Solo after 10 minutes."
    assert m2.observe(1, 1810.0)[0].spoken == "Ground state, 10 minutes."
    assert m2.observe(1, 2410.0)[0].spoken == "Ground state, 20 minutes."
    print(f"yt_presence selftest: OK | {m2.status_summary(now=2410.0)}")
    return 0


if __name__ == "__main__":
    sys.exit(_selftest() if ("--selftest" in sys.argv or len(sys.argv) == 1) else 0)
