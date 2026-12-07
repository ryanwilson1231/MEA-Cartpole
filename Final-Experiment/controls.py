"""Control conditions.

Each one removes a different explanation for apparent learning.  They all run
the same hardware, the same decoder and the same read window as the full loop.
Only what reaches the cells changes.

    full          everything on.  The experimental condition.
    silent        game and sensory encoding run; the feedback burst after a
                  hit or miss is replaced with silence.  If play still
                  improves, the feedback was not what drove it.
    sensory_only  cells receive the game state but nothing ever follows from
                  it.  Separates responding to input from learning from
                  outcome.
    rest          no game, no stimulation, recording only.  Baseline for
                  spontaneous drift across a session.
    no_cells      run the whole protocol on saline.  Decoding must fall to
                  chance.  If it does not, we are reading stimulation
                  artifact rather than neurons, and nothing else in the
                  session means anything.

Mirrored mapping is a separate switch rather than a mode, because it applies
to any of the above: see layout.decode_indices(mirrored=True).

These follow the three modes Skylar implemented for the CartPole path
(Skylar/Game-independent-control), restated for Pong.
"""

import config

MODES = ("full", "silent", "sensory_only", "rest", "no_cells")

_DESCRIPTIONS = {
    "full": "closed loop, sensory encoding and outcome feedback",
    "silent": "sensory encoding on, feedback window replaced with silence",
    "sensory_only": "sensory encoding on, no feedback ever",
    "rest": "no game, no stimulation, recording only",
    "no_cells": "full protocol on saline; decoding must be at chance",
}


class Control:
    def __init__(self, mode="full", mirrored=False):
        if mode not in MODES:
            raise ValueError(f"unknown control mode {mode!r}; choose from {MODES}")
        self.mode = mode
        self.mirrored = mirrored

    # what the mode allows -------------------------------------------------
    @property
    def runs_game(self):
        return self.mode != "rest"

    @property
    def sends_sensory(self):
        return self.mode in ("full", "silent", "sensory_only", "no_cells")

    @property
    def sends_feedback(self):
        return self.mode in ("full", "no_cells")

    @property
    def expects_chance(self):
        """True where a correct rig must produce chance-level decoding."""
        return self.mode in ("rest", "no_cells")

    def describe(self):
        line = f"{self.mode}: {_DESCRIPTIONS[self.mode]}"
        if self.mirrored:
            line += " | decode regions MIRRORED"
        return line

    def __repr__(self):
        return f"<Control {self.mode}{' mirrored' if self.mirrored else ''}>"


def feedback_spec(event, control, rng):
    """What to deliver after a hit or a miss.

    Returns (rate_hz, amp_mv, ms) or None for silence.

    config.FEEDBACK selects the scheme:

      "dishbrain"  hit  -> predictable burst
                   miss -> unpredictable burst, drawn fresh each time
                   Kagan et al. 2022.  The claim is that cultures act to make
                   their input predictable, so unpredictability is the thing
                   being avoided.

      "silence"    hit  -> predictable burst
                   miss -> nothing
                   Saachi's variant, on its own branch.  Tests whether the
                   driver is unpredictability specifically, or just the
                   absence of reward.
    """
    if event is None or not control.sends_feedback:
        return None

    if event == "hit":
        return (config.FEEDBACK_PREDICTABLE_HZ,
                config.FEEDBACK_PREDICTABLE_MV,
                config.FEEDBACK_MS)

    if event == "miss":
        if config.FEEDBACK == "silence":
            return None
        lo_hz, hi_hz = config.FEEDBACK_RANDOM_HZ
        lo_mv, hi_mv = config.FEEDBACK_RANDOM_MV
        return (rng.uniform(lo_hz, hi_hz),
                rng.uniform(lo_mv, hi_mv),
                config.FEEDBACK_MS)

    raise ValueError(f"unexpected event {event!r}")


if __name__ == "__main__":
    import random
    rng = random.Random(0)
    for m in MODES:
        c = Control(m)
        print(f"{m:13s} game={c.runs_game!s:5s} sensory={c.sends_sensory!s:5s} "
              f"feedback={c.sends_feedback!s:5s} chance={c.expects_chance!s:5s}")

    full = Control("full")
    assert feedback_spec("hit", full, rng) is not None
    assert feedback_spec("miss", full, rng) is not None
    assert feedback_spec(None, full, rng) is None
    assert feedback_spec("hit", Control("silent"), rng) is None

    config.FEEDBACK = "silence"
    assert feedback_spec("hit", full, rng) is not None
    assert feedback_spec("miss", full, rng) is None, "silence scheme must give nothing on a miss"
    config.FEEDBACK = "dishbrain"
    print("controls OK")
