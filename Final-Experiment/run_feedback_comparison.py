"""Run both feedback schemes on the same culture and compare them.

    python run_feedback_comparison.py culture3 --arm spatial --backend sim --games 10

Only the rule for what follows a miss changes:

    dishbrain   miss -> unpredictable stimulation   (Kagan et al. 2022)
    silence     miss -> nothing                     (this branch)

Everything else is held constant.  See FEEDBACK_SILENCE.md for why the
distinction matters and why this uses Pong.

Two things this script does that matter for the result:

  - it rotates which scheme runs first, because a culture that has already
    been stimulated for twenty minutes is not the preparation a fresh one is

  - it counts the pulses each scheme actually delivered.  Silence is quieter
    by construction, so the schemes are not dose-matched, and that number has
    to be reported rather than assumed harmless.
"""

import argparse
import json
import os
import random

import config
import controls
import layout
from backends import make_backend
from encoding import Encoder
from pong import Pong

SCHEMES = ("dishbrain", "silence")


class PulseCounter:
    """Wraps a backend and counts what actually reached the cells."""

    def __init__(self, inner):
        self.inner = inner
        self.sensory_pulses = 0
        self.feedback_pulses = 0

    def stimulate_and_read(self, spec):
        self.sensory_pulses += spec.n_pulses
        return self.inner.stimulate_and_read(spec)

    def deliver_feedback(self, rate_hz, amp_mv, ms):
        self.feedback_pulses += max(1, int(rate_hz * ms / 1000.0))
        return self.inner.deliver_feedback(rate_hz, amp_mv, ms)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def run_one(scheme, arm, backend_name, games, seed, label):
    config.FEEDBACK = scheme
    backend = PulseCounter(make_backend(backend_name, seed=seed))
    encoder = Encoder(arm)
    control = controls.Control("full")
    rng = random.Random(seed)
    game = Pong(seed=seed)
    up_idx, down_idx = layout.decode_indices()

    backend.start_session(f"{label}_{scheme}")
    per_game = []
    try:
        for g in range(games):
            game.reset()
            encoder.new_game()
            hits_before, misses_before = game.hits, game.misses
            level = game.level()

            for _ in range(config.BALL_STEPS_PER_CROSSING * 6):
                counts = backend.stimulate_and_read(encoder.encode(level))
                up, down = float(counts[up_idx].sum()), float(counts[down_idx].sum())
                action = rng.randint(0, 1) if up == down else (0 if up > down else 1)
                level, event = game.step(action)

                fb = controls.feedback_spec(event, control, rng)
                if fb is not None:
                    backend.deliver_feedback(*fb)
                if hasattr(backend, "apply_reward"):
                    backend.apply_reward(1.0 if event == "hit" else
                                         (-1.0 if event == "miss" else 0.0))

            h = game.hits - hits_before
            m = game.misses - misses_before
            per_game.append({"game": g, "hits": h, "misses": m,
                             "hit_rate": h / float(h + m) if h + m else 0.0})
            print(f"    game {g + 1}/{games}: {h} hits, {m} misses")
    finally:
        backend.close()

    first = per_game[:max(1, len(per_game) // 3)]
    last = per_game[-max(1, len(per_game) // 3):]
    mean = lambda rows: sum(r["hit_rate"] for r in rows) / len(rows)

    return {
        "scheme": scheme,
        "overall": game.rally_summary(),
        "hit_rate_first_third": mean(first),
        "hit_rate_last_third": mean(last),
        "improvement": mean(last) - mean(first),
        "sensory_pulses": backend.sensory_pulses,
        "feedback_pulses": backend.feedback_pulses,
        "total_pulses": backend.sensory_pulses + backend.feedback_pulses,
        "per_game": per_game,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("label")
    ap.add_argument("--arm", default="spatial", choices=sorted(config.ARMS))
    ap.add_argument("--backend", default="sim",
                    choices=["sim", "sim-saline", "hardware"])
    ap.add_argument("--games", type=int, default=10)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--silence-first", action="store_true",
                    help="run silence before dishbrain; alternate across cultures")
    args = ap.parse_args()

    order = list(SCHEMES)
    if args.silence_first:
        order.reverse()

    print(f"arm {args.arm} | backend {args.backend} | order {' then '.join(order)}\n")

    results = {}
    for scheme in order:
        print(f"  --- {scheme} ---")
        results[scheme] = run_one(scheme, args.arm, args.backend,
                                  args.games, args.seed, args.label)
        print()

    a, b = results["dishbrain"], results["silence"]
    print("                      dishbrain    silence")
    print(f"  hit rate overall   {a['overall']['hit_rate']:9.1%}  {b['overall']['hit_rate']:9.1%}")
    print(f"  first third        {a['hit_rate_first_third']:9.1%}  {b['hit_rate_first_third']:9.1%}")
    print(f"  last third         {a['hit_rate_last_third']:9.1%}  {b['hit_rate_last_third']:9.1%}")
    print(f"  improvement        {a['improvement']:+9.1%}  {b['improvement']:+9.1%}")
    print(f"  pulses delivered   {a['total_pulses']:9,d}  {b['total_pulses']:9,d}")

    gap = a["total_pulses"] - b["total_pulses"]
    if a["total_pulses"]:
        pct = 100.0 * gap / a["total_pulses"]
        print(f"\n  silence delivered {pct:.1f}% fewer pulses. Any difference in")
        print("  outcome could be dose rather than contingency; see")
        print("  FEEDBACK_SILENCE.md for the third arm that would separate them.")

    out = os.path.join(config.SESSION_DIR, f"{args.label}_feedback_comparison.json")
    os.makedirs(config.SESSION_DIR, exist_ok=True)
    with open(out, "w", encoding="utf8") as f:
        json.dump({"arm": args.arm, "backend": args.backend,
                   "games": args.games, "order": order,
                   "results": results}, f, indent=2)
    print(f"\n  written to {out}")


if __name__ == "__main__":
    main()
