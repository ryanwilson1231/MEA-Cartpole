"""Connectivity mapping, run before and after a session.

Two jobs.

Before a session it answers the question the poster calls out: does
stimulating the centre band actually reach rows 1-2 and rows 7-8?  If it does
not, Option A (input in the middle, outputs at both edges) will not work on
this culture and we switch to Option B before spending the session.  The
layout is a config setting, so that switch costs nothing but the decision.

After a session, run it again and compare.  A change in the connectivity map
across a session is evidence about whether the network reorganised, and it is
independent of whether the culture got better at Pong.

Method, following the UCSC approach used in the saline kit:
  - stimulate one site at a time, well separated in time
  - count evoked spikes on every other site in a short window after the pulse
  - compare against the spontaneous rate on that site
  - an entry is "connected" when the evoked count clears the spontaneous
    baseline by a margin

This is a functional map, not an anatomical one.  It says that stimulating
here changes activity there, which is what the experiment depends on.
"""

import numpy as np

import config
import layout

EVOKED_WINDOW_MS = 20      # count spikes in this window after each pulse
BASELINE_WINDOW_MS = 200   # spontaneous window used for comparison
REPEATS = 10               # pulses per site
CONNECTED_SIGMA = 3.0      # evoked must clear baseline by this many SDs


def probe_all_sites(backend, amp_mv=None, repeats=REPEATS, sites=None, verbose=True):
    """Stimulate each site in turn, record what every other site does.

    backend must provide:
        stimulate_site_and_read(site, amp_mv, window_ms) -> 60 spike counts
        read_only(window_ms)                             -> 60 spike counts

    Returns an (n_sites, 60) matrix of mean evoked counts, and the matching
    spontaneous baseline mean and SD per recorded site.
    """
    amp_mv = amp_mv if amp_mv is not None else config.ARMS["spatial"]["amp_mv"]
    sites = sites or layout.SITES

    base = np.array([backend.read_only(BASELINE_WINDOW_MS) for _ in range(repeats)], float)
    base_mean, base_sd = base.mean(0), base.std(0) + 1e-9

    evoked = np.zeros((len(sites), layout.N_SITES))
    for i, site in enumerate(sites):
        trials = [backend.stimulate_site_and_read(site, amp_mv, EVOKED_WINDOW_MS)
                  for _ in range(repeats)]
        evoked[i] = np.mean(trials, axis=0)
        if verbose and (i + 1) % 10 == 0:
            print(f"  mapped {i + 1}/{len(sites)} sites")

    return evoked, base_mean, base_sd


def connectivity(evoked, base_mean, base_sd, sigma=CONNECTED_SIGMA):
    """Boolean matrix: does stimulating row i change activity at column j?

    Scaled to the baseline window so the comparison is rate against rate.
    """
    scale = EVOKED_WINDOW_MS / float(BASELINE_WINDOW_MS)
    expected = base_mean * scale
    spread = base_sd * scale
    z = (evoked - expected) / spread
    return z > sigma, z


def reaches_decode_regions(conn, mirrored=False):
    """The Option A / Option B gate.

    Returns the fraction of encode-band sites whose stimulation reaches each
    decode region.  If either fraction is near zero, the signal is not
    crossing 1 mm and Option A fails for this culture.
    """
    up_idx, down_idx = layout.decode_indices(mirrored=mirrored)
    enc_sites = [s for pair in layout.encode_pairs() for s in pair]
    enc_rows = [layout.SITE_INDEX[s] for s in enc_sites]

    up_hits = conn[np.ix_(enc_rows, up_idx)].any(axis=1)
    down_hits = conn[np.ix_(enc_rows, down_idx)].any(axis=1)
    return {
        "encode_sites": len(enc_rows),
        "reach_up_fraction": float(up_hits.mean()),
        "reach_down_fraction": float(down_hits.mean()),
        "reach_both_fraction": float((up_hits & down_hits).mean()),
    }


def layout_decision(reach, threshold=0.5):
    """Plain-language go/no-go on the layout, decided before Day 2."""
    both = reach["reach_both_fraction"]
    if both >= threshold:
        return ("A", f"Option A holds: {both:.0%} of encode sites reach both "
                     f"decode regions.")
    if max(reach["reach_up_fraction"], reach["reach_down_fraction"]) >= threshold:
        return ("B", f"Option A is one-sided (up {reach['reach_up_fraction']:.0%}, "
                     f"down {reach['reach_down_fraction']:.0%}). Switch to "
                     f"Option B, both decode regions equidistant and closer.")
    return ("none", f"Stimulation is not reaching either decode region "
                    f"({both:.0%} reach both). Check coupling and stimulation "
                    f"amplitude before running the session.")


def compare(before, after):
    """Change in the connectivity map across a session."""
    before, after = np.asarray(before, bool), np.asarray(after, bool)
    gained = int((after & ~before).sum())
    lost = int((~after & before).sum())
    kept = int((after & before).sum())
    total = before.size
    return {
        "edges_before": int(before.sum()),
        "edges_after": int(after.sum()),
        "gained": gained,
        "lost": lost,
        "kept": kept,
        "fraction_changed": (gained + lost) / float(total),
    }


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    n = layout.N_SITES
    base_mean = rng.uniform(2, 5, n)
    base_sd = np.sqrt(base_mean)

    # a culture where the centre band reaches both edges
    ev = np.tile(base_mean * EVOKED_WINDOW_MS / BASELINE_WINDOW_MS, (n, 1))
    up, down = layout.decode_indices()
    enc = [layout.SITE_INDEX[s] for pair in layout.encode_pairs() for s in pair]
    for r in enc:
        ev[r, up + down] += 10 * base_sd[up + down] * EVOKED_WINDOW_MS / BASELINE_WINDOW_MS
    conn, _ = connectivity(ev, base_mean, base_sd)
    reach = reaches_decode_regions(conn)
    print("connected culture:", layout_decision(reach)[1])

    # a culture where it does not
    ev2 = np.tile(base_mean * EVOKED_WINDOW_MS / BASELINE_WINDOW_MS, (n, 1))
    conn2, _ = connectivity(ev2, base_mean, base_sd)
    print("dead culture     :", layout_decision(reaches_decode_regions(conn2))[1])

    print("change:", compare(conn2, conn))
    assert layout_decision(reach)[0] == "A"
    assert layout_decision(reaches_decode_regions(conn2))[0] == "none"
    print("mapping OK")
