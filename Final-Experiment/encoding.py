"""The three encoding arms.

Each arm carries the same game variable (ball height, 0 .. N_LEVELS-1) and
varies exactly one thing:

    spatial    which electrode pair fires        rate and amplitude fixed
    rate       how fast the pulses come          pair and amplitude fixed
    amplitude  how hard each pulse pushes        pair and rate fixed

Everything else -- the decoder, the read window, the total number of pulses
per step where it can be held, the array itself -- is identical across arms.
That is the entire point of the comparison, so the asymmetries that remain are
written down in dose_report() rather than hidden.

The pulse-train construction follows the encoder Keerthana wrote for the
CartPole path: biphasic pulses, PHASE_US per half, with timing carried across
step boundaries so a 5 Hz train does not restart its phase every step.
"""

import random

import config
import layout


class StimSpec:
    """One step's worth of stimulation.

    sites       list of (row, col) grid positions to drive
    amplitudes  mV, signed, one per block
    durations   us, one per block, summing to the step length
    n_pulses    how many biphasic pulses this step actually contains
    """

    def __init__(self, sites, amplitudes, durations, n_pulses, meta=None):
        self.sites = sites
        self.amplitudes = amplitudes
        self.durations = durations
        self.n_pulses = n_pulses
        self.meta = meta or {}

    def total_us(self):
        return sum(self.durations)

    def charge_proxy(self):
        """Sum of |amplitude| x duration over the active blocks.

        Not real charge (that needs the measured current), but it is the
        quantity that has to be compared across arms when we claim the dose
        was matched.
        """
        return sum(abs(a) * d for a, d in zip(self.amplitudes, self.durations))

    def __repr__(self):
        return (f"<StimSpec sites={self.sites} pulses={self.n_pulses} "
                f"amp={self.meta.get('amp_mv')}mV rate={self.meta.get('rate_hz')}Hz>")


def _lerp(lo_hi, level, n_levels):
    """Map a level onto a (lo, hi) range, or pass a fixed number through."""
    if isinstance(lo_hi, (int, float)):
        return float(lo_hi)
    lo, hi = lo_hi
    if n_levels == 1:
        return float(lo)
    return float(lo) + (float(hi) - float(lo)) * (level / (n_levels - 1))


def _pulse_train(rate_hz, amp_mv, step_ms, carry_ms):
    """Biphasic pulses at rate_hz for step_ms, as (amplitudes, durations).

    carry_ms is how long it has been since the last pulse of the previous
    step, so trains stay evenly spaced across step boundaries instead of
    resetting.  Returns (amplitudes, durations, n_pulses, new_carry_ms).
    """
    amp = int(round(amp_mv))
    if abs(amp) > config.AMP_LIMIT_MV:
        raise ValueError(f"amplitude {amp} mV exceeds AMP_LIMIT_MV")

    gap_ms = 1000.0 / rate_hz
    pulse_ms = 2 * config.PHASE_US / 1000.0

    t = 0.0 if carry_ms is None else max(0.0, gap_ms - carry_ms)
    onsets = []
    while t <= step_ms - pulse_ms:
        onsets.append(t)
        t += gap_ms

    if onsets:
        new_carry = step_ms - onsets[-1]
    else:
        new_carry = (0.0 if carry_ms is None else carry_ms) + step_ms

    amplitudes, durations = [], []
    cursor = 0
    for t_ms in onsets:
        onset_us = int(round(t_ms * 1000 / 20) * 20)   # 20 us grid
        gap_us = onset_us - cursor
        if gap_us > 0:
            amplitudes.append(0)
            durations.append(gap_us)
        amplitudes += [amp, -amp]
        durations += [config.PHASE_US, config.PHASE_US]
        cursor = onset_us + 2 * config.PHASE_US

    tail = int(step_ms * 1000) - cursor
    if tail > 0:
        amplitudes.append(0)
        durations.append(tail)

    return amplitudes, durations, len(onsets), new_carry


class Encoder:
    """Turns a ball-height level into stimulation, under one arm."""

    def __init__(self, arm, n_levels=None, step_ms=None):
        if arm not in config.ARMS:
            raise ValueError(f"unknown arm {arm!r}; choose from {sorted(config.ARMS)}")
        self.arm = arm
        self.spec = config.ARMS[arm]
        self.n_levels = n_levels or config.N_LEVELS
        self.step_ms = step_ms or config.STEP_MS
        self.pairs = layout.encode_pairs()
        self.center = layout.center_pair()
        self._carry_ms = None

        if self.spec["electrodes"] == "level" and len(self.pairs) < self.n_levels:
            raise ValueError(
                f"spatial arm needs one pair per level: {self.n_levels} levels "
                f"but only {len(self.pairs)} pairs in the encode band")

    def new_game(self):
        self._carry_ms = None

    def encode(self, level):
        """level -> StimSpec."""
        if not 0 <= level < self.n_levels:
            raise ValueError(f"level {level} outside 0..{self.n_levels - 1}")

        if self.spec["electrodes"] == "level":
            pair = self.pairs[level]
        else:
            pair = self.center

        rate_hz = _lerp(self.spec["rate_hz"], level, self.n_levels)
        amp_mv = _lerp(self.spec["amp_mv"], level, self.n_levels)

        amplitudes, durations, n_pulses, self._carry_ms = _pulse_train(
            rate_hz, amp_mv, self.step_ms, self._carry_ms)

        return StimSpec(
            sites=list(pair),
            amplitudes=amplitudes,
            durations=durations,
            n_pulses=n_pulses,
            meta={"arm": self.arm, "level": level,
                  "rate_hz": round(rate_hz, 2), "amp_mv": round(amp_mv, 1)},
        )

    # ----------------------------------------------------------------- dose
    def dose_report(self):
        """What this arm delivers at each level, so matched-dose claims can be
        checked rather than asserted.

        The spatial arm holds dose constant by construction.  The rate and
        amplitude arms cannot hold it constant and still vary their parameter;
        that is inherent, not a bug, and it is why the poster says the arms are
        matched on *total stimulation across the session* rather than per step.
        Levels are presented equally often in the open-loop probe, so session
        dose is what this table should be read against.
        """
        rows = []
        saved = self._carry_ms
        for lv in range(self.n_levels):
            self._carry_ms = None
            s = self.encode(lv)
            rows.append({
                "level": lv,
                "pair": s.sites,
                "rate_hz": s.meta["rate_hz"],
                "amp_mv": s.meta["amp_mv"],
                "pulses": s.n_pulses,
                "charge_proxy": s.charge_proxy(),
            })
        self._carry_ms = saved
        return rows


def session_dose(arm, n_levels=None):
    """Charge proxy summed over one presentation of every level.

    Compare this across arms: it is the number that says whether the
    equal-dose control actually holds.
    """
    enc = Encoder(arm, n_levels=n_levels)
    return sum(r["charge_proxy"] for r in enc.dose_report())


if __name__ == "__main__":
    for arm in config.ARMS:
        enc = Encoder(arm)
        print(f"\n=== {arm} ===")
        for r in enc.dose_report():
            print(f"  level {r['level']}  pair {r['pair']}  "
                  f"{r['rate_hz']:5.1f} Hz  {r['amp_mv']:6.1f} mV  "
                  f"{r['pulses']:3d} pulses")
        total = session_dose(arm)
        print(f"  session charge proxy: {total:,.0f} mV*us")

    # every step must fill exactly one step length
    for arm in config.ARMS:
        enc = Encoder(arm)
        enc.new_game()
        for lv in range(config.N_LEVELS):
            s = enc.encode(lv)
            assert s.total_us() == config.STEP_MS * 1000, (arm, lv, s.total_us())
    print("\nencoding OK")
