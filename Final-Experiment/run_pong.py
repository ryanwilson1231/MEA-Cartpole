"""Run one session of the final experiment.

    python run_pong.py demo --arm spatial --backend sim
    python run_pong.py demo --arm rate --control silent --backend sim
    python run_pong.py saline_check --backend sim-saline --probe --games 0
    python run_pong.py culture3 --arm amplitude --backend hardware --probe --map

One session is one arm and one control condition on one culture.  The
comparison the poster describes is three sessions on the same culture, one per
arm, with the order rotated between cultures.

Everything is written to sessions/<name>/ : the per-step log, the probe
results, the connectivity maps, and a summary with the numbers you would put
on a slide.
"""

import argparse
import json
import os
import random
from datetime import datetime

import numpy as np

import config
import controls
import decodability
import layout
import mapping
from backends import make_backend
from encoding import Encoder, session_dose
from pong import Pong


def session_name(label):
    safe = "".join(ch for ch in label if ch.isalnum() or ch in "._-")
    if not safe:
        raise ValueError("label must contain letters, digits, dot, dash or underscore")
    return datetime.now().strftime("%Y-%m-%d_%H%M") + "_" + safe


def play_games(backend, encoder, control, n_games, rng, log, probe_rows):
    """Closed-loop play. Returns per-game results."""
    game = Pong(seed=rng.randrange(1 << 30))
    up_idx, down_idx = layout.decode_indices(mirrored=control.mirrored)
    results = []

    for g in range(n_games):
        level = game.reset()
        encoder.new_game()
        hits_before = game.hits

        for step in range(config.BALL_STEPS_PER_CROSSING * 6):
            spec = encoder.encode(level)

            if control.sends_sensory:
                counts = backend.stimulate_and_read(spec)
            else:
                counts = backend.read_only(config.READ_WINDOW_MS)

            up = float(counts[up_idx].sum())
            down = float(counts[down_idx].sum())
            if up == down:
                action = rng.randint(0, 1)      # never let ties favour one side
            else:
                action = 0 if up > down else 1

            level, event = game.step(action)

            fb = controls.feedback_spec(event, control, rng)
            if fb is not None:
                backend.deliver_feedback(*fb)
            if hasattr(backend, "apply_reward"):
                backend.apply_reward(1.0 if event == "hit" else
                                     (-1.0 if event == "miss" else 0.0))

            log.append({
                "game": g, "step": step, "level": level, "action": action,
                "event": event or "", "up": up, "down": down,
                "arm": encoder.arm, "control": control.mode,
            })
            # the same window, kept for the in-play decodability check
            probe_rows.append((decodability.features_from_window(
                counts, mirrored=control.mirrored), level))

        s = game.rally_summary()
        results.append({"game": g, "hits": game.hits - hits_before,
                        "hit_rate_so_far": s["hit_rate"]})
        print(f"  game {g + 1}/{n_games}: hit rate so far {s['hit_rate']:.1%}")

    return results, game


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("label")
    ap.add_argument("--arm", default="spatial", choices=sorted(config.ARMS))
    ap.add_argument("--control", default="full", choices=controls.MODES)
    ap.add_argument("--backend", default="sim",
                    choices=["sim", "sim-saline", "hardware"])
    ap.add_argument("--mirrored", action="store_true",
                    help="swap which decode region drives which action")
    ap.add_argument("--games", type=int, default=config.GAMES)
    ap.add_argument("--probe", action="store_true",
                    help="run the open-loop decodability probe before and after")
    ap.add_argument("--map", action="store_true",
                    help="run connectivity mapping before and after")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    name = session_name(args.label)
    out = os.path.join(config.SESSION_DIR, name)
    os.makedirs(out, exist_ok=True)
    rng = random.Random(args.seed)

    control = controls.Control(args.control, mirrored=args.mirrored)
    encoder = Encoder(args.arm)
    backend = make_backend(args.backend, seed=args.seed)

    print(f"session   {name}")
    print(f"backend   {args.backend}")
    print(f"arm       {args.arm}  (session charge proxy "
          f"{session_dose(args.arm):,.0f} mV*us)")
    print(f"control   {control.describe()}")
    print(f"layout    {layout.describe()}")
    print(f"feedback  {config.FEEDBACK}")
    print()

    summary = {
        "session": name, "arm": args.arm, "control": args.control,
        "backend": args.backend, "mirrored": args.mirrored,
        "feedback": config.FEEDBACK, "games": args.games,
        "dose_table": encoder.dose_report(),
        "session_charge_proxy": session_dose(args.arm),
    }

    backend.start_session(name)
    try:
        # ---- connectivity map, before -------------------------------------
        conn_before = None
        if args.map:
            print("connectivity map (before)")
            ev, bm, bs = mapping.probe_all_sites(backend)
            conn_before, _ = mapping.connectivity(ev, bm, bs)
            reach = mapping.reaches_decode_regions(conn_before, control.mirrored)
            choice, why = mapping.layout_decision(reach)
            print(f"  {why}")
            summary["layout_decision"] = {"option": choice, "reason": why,
                                          "reach": reach}
            np.save(os.path.join(out, "connectivity_before.npy"), conn_before)

        # ---- decodability probe, before -----------------------------------
        if args.probe:
            print("decodability probe (before)")
            r = decodability.run_probe(backend, encoder, control, seed=args.seed)
            print(f"  {r['verdict']}")
            summary["probe_before"] = r

        # ---- play ---------------------------------------------------------
        log, probe_rows = [], []
        if control.runs_game and args.games > 0:
            print(f"playing {args.games} games")
            games, final = play_games(backend, encoder, control,
                                      args.games, rng, log, probe_rows)
            summary["games_detail"] = games
            summary["final"] = final.rally_summary()
            summary["level_counts"] = final.level_counts
            print(f"  final: {summary['final']}")
        elif control.mode == "rest":
            print(f"rest recording, {args.games} windows")
            for _ in range(max(args.games, 1) * 20):
                backend.read_only(config.READ_WINDOW_MS)

        # ---- does the mapping survive play? --------------------------------
        if probe_rows and len(probe_rows) >= 5 * config.N_LEVELS:
            X = np.array([f for f, _ in probe_rows])
            y = np.array([l for _, l in probe_rows])
            keep = np.array([c for c in range(config.N_LEVELS)
                             if (y == c).sum() >= 5])
            if len(keep) >= 2:
                m = np.isin(y, keep)
                remap = {c: i for i, c in enumerate(keep)}
                r = decodability.evaluate(
                    X[m], np.array([remap[v] for v in y[m]]),
                    n_classes=len(keep), shuffles=100, seed=args.seed)
                r["note"] = ("measured on ordinary game steps, where levels "
                             "are not presented equally often")
                print("in-play decodability: " + decodability.verdict(r))
                summary["probe_during_play"] = r

        # ---- decodability probe, after ------------------------------------
        if args.probe:
            print("decodability probe (after)")
            r = decodability.run_probe(backend, encoder, control,
                                       seed=args.seed + 1)
            print(f"  {r['verdict']}")
            summary["probe_after"] = r

        # ---- connectivity map, after ---------------------------------------
        if args.map:
            print("connectivity map (after)")
            ev, bm, bs = mapping.probe_all_sites(backend)
            conn_after, _ = mapping.connectivity(ev, bm, bs)
            np.save(os.path.join(out, "connectivity_after.npy"), conn_after)
            if conn_before is not None:
                summary["connectivity_change"] = mapping.compare(conn_before,
                                                                 conn_after)
                print(f"  {summary['connectivity_change']}")

    finally:
        backend.close()
        os.makedirs(out, exist_ok=True)   # survive the directory being cleared
        if log:
            keys = list(log[0].keys())
            with open(os.path.join(out, "steps.csv"), "w", encoding="utf8") as f:
                f.write(",".join(keys) + "\n")
                for row in log:
                    f.write(",".join(str(row[k]) for k in keys) + "\n")
        with open(os.path.join(out, "summary.json"), "w", encoding="utf8") as f:
            json.dump(summary, f, indent=2, default=str)
        print(f"\nwritten to {out}")


if __name__ == "__main__":
    main()
