"""
Stimulation probe for a live culture: no game, single pulses at a low rate,
amplitudes stepped up from low to high. Everything is recorded by the server.

Run on the rig, from the SpikeLayerApp folder so both programs write to the
same sessions/ folder:
  1. SpikeLayerApp.exe --serve
  2. python ..\\..\\..\\Baseline-Protocol\\Hardware\\probe_stim.py live_probe01

What it does, in order (one window = 500 ms, one pulse at its start):
  - BASELINE windows with no stimulation,
  - for each amplitude (default 50, 75, 100 mV), PULSES windows that alternate
    left half / right half,
  - BASELINE windows with no stimulation again at the end.

The 60 counts the server returns skip 2 ms after each pulse (a placeholder
mask), so an early evoked response is partly hidden and a long artifact can
show up as extra counts. The .bin file has the raw data; use it for the real
analysis. The CSV written here is for a quick look during the run.

Files:
  sessions/<name>.bin, .json        written by the server
  sessions/<name>_probe.csv         one row per window, written as it goes

Needs only the Python standard library.
"""
import argparse
import csv
import os
import re
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "Latency-Tests", "csharp", "SpikeLayerApp"))
import spike_client  # noqa: E402

WINDOW_US = 500_000     # one pulse per 500 ms = 2 Hz
PHASE_US = 200          # each half of the biphasic pulse, same as encoder.py
LIMIT_MV = 150          # this script refuses anything higher; the server's own cap is 300 mV
HALF = 30               # electrodes 0-29 = left, 30-59 = right


def session_name(label):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", label):
        raise ValueError(f"invalid label {label!r}: use letters, digits, _ - .")
    return datetime.now().strftime("%Y-%m-%d_%H%M") + "_" + label


def pulse_wave(amp_uv, polarity):
    """One charge-balanced biphasic pulse at the start of a 500 ms window."""
    first = amp_uv if polarity == "+-" else -amp_uv
    return [(first, PHASE_US), (-first, PHASE_US), (0, WINDOW_US - 2 * PHASE_US)]


SILENT = [(0, WINDOW_US)]   # a zero-amplitude piece: nothing is stimulated, the window is recorded


def plan(amps_mv, pulses, baseline):
    """List of (phase, half, amp_mv) for every window, in order."""
    windows = [("baseline", "none", 0)] * baseline
    for mv in amps_mv:
        for i in range(pulses):
            windows.append(("stim", "left" if i % 2 == 0 else "right", mv))
    windows += [("baseline_end", "none", 0)] * baseline
    return windows


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("label")
    p.add_argument("--amps", default="50,75,100", help="amplitudes in mV, low to high (default 50,75,100)")
    p.add_argument("--pulses", type=int, default=40, help="pulses per amplitude, split left/right (default 40)")
    p.add_argument("--baseline", type=int, default=20, help="silent windows before and after (default 20)")
    p.add_argument("--polarity", choices=["+-", "-+"], default="+-",
                   help="+- = positive first, same as encoder.py (default); -+ = negative first")
    args = p.parse_args()

    amps_mv = [float(a) for a in args.amps.split(",")]
    for mv in amps_mv:
        if not 0 < mv <= LIMIT_MV:
            sys.exit(f"amplitude {mv} mV is outside 0-{LIMIT_MV} mV. Change LIMIT_MV on purpose if it was approved.")
    if amps_mv != sorted(amps_mv):
        sys.exit("give amplitudes low to high, so the culture sees the gentlest first")

    name = session_name(args.label)
    windows = plan(amps_mv, args.pulses, args.baseline)
    print(f"Session {name}: {len(windows)} windows of {WINDOW_US // 1000} ms, about "
          f"{len(windows) * WINDOW_US / 1e6 / 60:.1f} min. Amplitudes {amps_mv} mV, polarity {args.polarity}.")

    os.makedirs("sessions", exist_ok=True)
    csv_path = os.path.join("sessions", name + "_probe.csv")
    totals = {}   # (phase, half, amp) -> [windows, left-half spikes, right-half spikes]

    spike_client.start_session(name)
    with open(csv_path, "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["window", "first_sample", "phase", "half", "amp_mv", "polarity",
                      "t_wall_s", "roundtrip_ms", "left_spikes", "right_spikes"]
                     + [f"ch{i}" for i in range(60)])
        t0 = time.monotonic()
        try:
            for window, (phase, half, mv) in enumerate(windows):
                wave = SILENT if half == "none" else pulse_wave(int(round(mv * 1000)), args.polarity)
                left, right = (wave, []) if half in ("left", "none") else ([], wave)

                t = time.monotonic()
                first_sample, counts = spike_client.play_and_read(window, left, right)
                rt_ms = (time.monotonic() - t) * 1000

                l, r = sum(counts[:HALF]), sum(counts[HALF:])
                out.writerow([window, first_sample, phase, half, mv, args.polarity,
                              f"{t - t0:.3f}", f"{rt_ms:.1f}", l, r] + list(counts))
                f.flush()
                tot = totals.setdefault((phase, half, mv), [0, 0, 0])
                tot[0] += 1; tot[1] += l; tot[2] += r

                if window % 10 == 9 or window == len(windows) - 1:
                    print(f"  window {window + 1}/{len(windows)}  {phase:<12} {half:<5} {mv:>5g} mV  "
                          f"spikes L {l:>4} R {r:>4}  round trip {rt_ms:.0f} ms")
        except KeyboardInterrupt:
            print("\nStopped by Ctrl+C. Everything up to here is saved.")
        finally:
            spike_client.close()

    print(f"\nMean spikes per 500 ms window (masked 2 ms after each pulse):")
    print(f"  {'phase':<12} {'stim half':<9} {'mV':>5}  {'n':>4}  {'left half':>9}  {'right half':>10}")
    for (phase, half, mv), (n, l, r) in totals.items():
        print(f"  {phase:<12} {half:<9} {mv:>5g}  {n:>4}  {l / n:>9.1f}  {r / n:>10.1f}")
    print(f"\nWrote {csv_path}. Raw data: sessions/{name}.bin (server side).")


if __name__ == "__main__":
    main()
