"""
CartPole closed loop on the MEA through the C# spike server.

Run on the rig:
  1. SpikeLayerApp.exe --serve
  2. python run_closed_loop.py <label>

Run it from the SpikeLayerApp folder so everything lands in one sessions/ folder:
  sessions/<name>.bin, .json        raw data and window log (written by the server)
  sessions/<name>_steps.csv         one row per game step, written as it goes
  sessions/<name>_params.json       settings and seed for this run
  sessions/<name>_episodes.csv      steps per game
"""
import argparse
import csv
import json
import os
import random
import subprocess
import re
import sys
import time
from datetime import datetime

import numpy as np
import gymnasium as gym

import encoder as encoder_module
from encoder import Encoder
from feedback import choose_action

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "Latency-Tests", "csharp", "SpikeLayerApp"))
import spike_client  # noqa: E402

GAMES = 20
REST_BETWEEN_GAMES_S = 2.0

STEP_COLUMNS = (["episode", "step", "window", "first_sample", "t_wall_s", "roundtrip_ms",
                 "cart_pos", "cart_vel", "pole_angle", "pole_vel",   # the observation that was encoded
                 "half", "n_pulses", "amp_uv", "wave",
                 "last_action", "action", "tie", "left_spikes", "right_spikes",
                 "terminated", "truncated"]
                + [f"ch{i}" for i in range(60)])


class StepLog:
    """One CSV row per game step, flushed every row so a crash keeps everything so far."""

    def __init__(self, path):
        self.file = open(path, "w", newline="")
        self.out = csv.writer(self.file)
        self.out.writerow(STEP_COLUMNS)
        self.t0 = time.monotonic()

    def log_step(self, episode, step, window, first_sample, t_start, roundtrip_ms, observation,
                 half, wave, last_action, action, counts, terminated, truncated):
        amplitudes, durations, _ = wave
        left, right = sum(counts[:30]), sum(counts[30:])
        n_pulses = sum(1 for a in amplitudes if a > 0)
        amp = max((abs(a) for a in amplitudes), default=0)
        wave_str = ";".join(f"{a}:{d}" for a, d in zip(amplitudes, durations))
        self.out.writerow([episode, step, window, first_sample, f"{t_start - self.t0:.3f}",
                           f"{roundtrip_ms:.1f}"]
                          + [f"{x:.6f}" for x in observation]
                          + [half, n_pulses, amp, wave_str,
                             "" if last_action is None else last_action, action, int(left == right),
                             left, right, int(terminated), int(truncated)]
                          + list(counts))
        self.file.flush()

    def close(self):
        self.file.close()


def git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True,
                              text=True, timeout=5).stdout.strip() or None
    except Exception:
        return None


def session_name(label):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", label):
        raise ValueError(f"invalid label {label!r}: use letters, digits, _ - .")
    return datetime.now().strftime("%Y-%m-%d_%H%M") + "_" + label


def to_halves(half, wave):
    amplitudes, durations, _ = wave
    pairs = list(zip(amplitudes, durations))
    if half == "left":
        return pairs, []
    if half == "right":
        return [], pairs
    raise ValueError(f"unexpected half {half!r}")


def play_game(env, encoder, episode, window, log, seed=None):
    observation, _ = env.reset(seed=seed)
    encoder.new_game()
    last_action = None
    step, done = 0, False

    while not done:
        half, wave = encoder.step(observation, last_action)
        # TODO: validate(wave) once encoder.py has it
        left, right = to_halves(half, wave)

        t_start = time.monotonic()
        first_sample, counts = spike_client.play_and_read(window, left, right)
        roundtrip_ms = (time.monotonic() - t_start) * 1000
        action = int(choose_action(np.array(counts)))

        encoded = observation
        observation, _, terminated, truncated, _ = env.step(action)
        log.log_step(episode, step, window, first_sample, t_start, roundtrip_ms, encoded,
                     half, wave, last_action, action, counts, terminated, truncated)

        last_action = action
        window += 1
        step += 1
        done = terminated or truncated

    return step, window


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    parser.add_argument("--games", type=int, default=GAMES)
    parser.add_argument("--rest", type=float, default=REST_BETWEEN_GAMES_S)
    parser.add_argument("--seed", type=int, default=None,
                        help="seed for the game, first stimulated half and tie-breaks (default: from the clock)")
    args = parser.parse_args()

    name = session_name(args.label)
    seed = args.seed if args.seed is not None else int(time.time()) % 2**31
    random.seed(seed)        # encoder's first half of each game
    np.random.seed(seed)     # choose_action's tie-break

    os.makedirs("sessions", exist_ok=True)
    with open(os.path.join("sessions", name + "_params.json"), "w") as f:
        json.dump({"session": name, "games": args.games, "rest_s": args.rest, "seed": seed,
                   "git_commit": git_commit(),
                   "encoder": {k: getattr(encoder_module, k) for k in
                               ("THETA_MAX", "OMEGA_MAX", "F_MIN", "F_MAX", "A_MIN_UV", "A_MAX_UV",
                                "PHASE_US", "STEP_MS")}}, f, indent=2)
    log = StepLog(os.path.join("sessions", name + "_steps.csv"))
    env = gym.make("CartPole-v1")
    encoder = Encoder()
    window = 0  # session-wide window ID sent to the server; never reset
    episodes = []

    spike_client.start_session(name)
    try:
        for episode in range(args.games):
            if episode > 0:
                time.sleep(args.rest)
            first_window = window
            steps, window = play_game(env, encoder, episode, window, log,
                                      seed=seed if episode == 0 else None)
            episodes.append((episode, steps, first_window))
            print(f"Episode {episode + 1}/{args.games}: {steps} steps")
    except KeyboardInterrupt:
        print("\nStopped by Ctrl+C. Steps up to here are saved.")
    finally:
        log.close()
        spike_client.close()
        env.close()
        if episodes:
            path = os.path.join("sessions", name + "_episodes.csv")
            np.savetxt(path, episodes, fmt="%d", delimiter=",",
                       header="episode,steps,first_window", comments="")


if __name__ == "__main__":
    main()
