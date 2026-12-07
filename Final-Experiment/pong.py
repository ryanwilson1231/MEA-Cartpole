"""Simplified Pong.

One thing about the game changes from step to step: the ball's height relative
to the paddle, split into N_LEVELS bands.  That is the whole state we encode.

Why Pong rather than CartPole:
  - feedback is immediate, hit or miss, instead of arriving when the pole falls
  - one variable is enough to play
  - two actions, matching two decode regions
  - it is what the prior work used, so results are comparable

The paddle moves up or down, one decision per step.  Ball speed is set so each
rally gives several decisions.

Note the sampling caveat: a culture that plays well keeps the ball near the
paddle, so the inner levels come up more often.  level_counts() reports how
often each level was actually presented.  The open-loop probe in
decodability.py presents every level equally and does not have this problem.
"""

import random

import config


class Pong:
    def __init__(self, n_levels=None, seed=None):
        self.n_levels = n_levels or config.N_LEVELS
        self.rng = random.Random(seed)
        self.level_counts = [0] * self.n_levels
        self.hits = 0
        self.misses = 0
        self.reset()

    # ------------------------------------------------------------------ api
    def reset(self):
        """Start a rally. Ball enters at a random height, paddle in the middle."""
        self.ball = self.rng.uniform(0, self.n_levels - 1)
        self.paddle = (self.n_levels - 1) / 2.0
        self.direction = self.rng.choice([-1.0, 1.0])
        self.steps_to_wall = config.BALL_STEPS_PER_CROSSING
        self.last_event = None          # "hit", "miss" or None
        return self.level()

    def level(self):
        """Ball height as an integer band, 0 .. n_levels-1. This is the state
        the encoder sees."""
        lv = int(round(self.ball))
        return max(0, min(self.n_levels - 1, lv))

    def step(self, action):
        """action: 0 = paddle up, 1 = paddle down.

        Returns (level, event) where event is "hit", "miss" or None.
        A rally continues after a miss; only the counters change.
        """
        self.paddle += -1.0 if action == 0 else 1.0
        self.paddle = max(0.0, min(self.n_levels - 1.0, self.paddle))

        speed = (self.n_levels - 1) / float(config.BALL_STEPS_PER_CROSSING)
        self.ball += self.direction * speed
        if self.ball <= 0:
            self.ball, self.direction = 0.0, 1.0
        elif self.ball >= self.n_levels - 1:
            self.ball, self.direction = float(self.n_levels - 1), -1.0

        self.steps_to_wall -= 1
        event = None
        if self.steps_to_wall <= 0:
            # the ball has reached the paddle's wall: did the paddle meet it?
            if abs(self.ball - self.paddle) <= config.PADDLE_HALF_HEIGHT:
                event = "hit"
                self.hits += 1
            else:
                event = "miss"
                self.misses += 1
            self.direction = 1.0 if self.ball < self.paddle else -1.0
            self.steps_to_wall = config.BALL_STEPS_PER_CROSSING

        self.last_event = event
        lv = self.level()
        self.level_counts[lv] += 1
        return lv, event

    # --------------------------------------------------------------- physics
    def set_physics(self, steps_per_crossing=None, paddle_half_height=None):
        """Mid-session physics change (Skylar's adaptation probe).

        Only call this after the culture is already playing: the point is to
        see whether it re-adapts, which means nothing if it never adapted.
        """
        if steps_per_crossing is not None:
            config.BALL_STEPS_PER_CROSSING = steps_per_crossing
        if paddle_half_height is not None:
            config.PADDLE_HALF_HEIGHT = paddle_half_height

    # ----------------------------------------------------------------- stats
    def rally_summary(self):
        total = self.hits + self.misses
        rate = self.hits / total if total else 0.0
        return {"hits": self.hits, "misses": self.misses, "hit_rate": rate}


if __name__ == "__main__":
    # A random player should land near chance. Anything much above it means
    # the game is too easy and the comparison will have no headroom.
    game = Pong(seed=0)
    game.reset()
    for _ in range(2000):
        game.step(random.choice([0, 1]))
    s = game.rally_summary()
    print("random player:", s)
    print("level counts :", game.level_counts)
    assert s["hits"] + s["misses"] > 0
    print("pong OK")
