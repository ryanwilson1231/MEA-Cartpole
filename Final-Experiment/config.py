"""Every knob for the final experiment, in one place.

The numbers here are the ones printed on the poster. Change them here, not in
the code that reads them, so a run is always described by one file.

Starting stimulation values come from Wagenaar, Pine & Potter (2004),
"Effective parameters for stimulation of dissociated cultures using
multi-electrode arrays", J Neurosci Methods 138:27-37.  Each culture's own
response sweep (see mapping.py) replaces them before the comparison runs, so
no arm gets an unfair window.
"""

# ----------------------------------------------------------------- the game
STEP_MS = 200          # one decision per step
N_LEVELS = 6           # ball height, quantised into this many bands
GAMES = 20             # games per session
REST_BETWEEN_GAMES_S = 2.0

# Ball speed is set so a rally gives several decisions rather than one.
BALL_STEPS_PER_CROSSING = 12
PADDLE_HALF_HEIGHT = 1.5   # in level units; 1.5 means the paddle covers 3 bands

# ------------------------------------------------------------- stimulation
PHASE_US = 200         # each half of a biphasic pulse
STIM_MODE = "voltage"  # the rig is configured for voltage mode

# Hard ceiling. Nothing in this codebase may ask for more than this.
AMP_LIMIT_MV = 1000.0

# --------------------------------------------------------------- the arms
# Three ways to carry the same game variable (ball height).
# Each arm varies exactly one thing and holds the other two constant.
#
#   electrodes : "level"  -> the level picks which encode pair fires
#                "center" -> always the middle pair
#   rate_hz    : a number (fixed) or (lo, hi) swept across levels
#   amp_mv     : a number (fixed) or (lo, hi) swept across levels
ARMS = {
    "spatial": {
        "electrodes": "level",
        "rate_hz": 20.0,
        "amp_mv": 500.0,
    },
    "rate": {
        "electrodes": "center",
        "rate_hz": (5.0, 30.0),
        "amp_mv": 500.0,
    },
    "amplitude": {
        "electrodes": "center",
        "rate_hz": 20.0,
        "amp_mv": (200.0, 800.0),
    },
}

# ------------------------------------------------------------- the feedback
# What happens after the paddle hits or misses.
#
#   "dishbrain" : hit  -> predictable stimulation
#                 miss -> unpredictable (random) stimulation
#                 This is Kagan et al. 2022.
#
#   "silence"   : hit  -> predictable stimulation
#                 miss -> nothing at all
#                 Saachi's variant. Lives on its own branch; see that
#                 branch's README for why the distinction matters.
FEEDBACK = "silence"   # this branch: no punishment, just absence

FEEDBACK_MS = 100            # length of the feedback burst
FEEDBACK_PREDICTABLE_HZ = 100.0
FEEDBACK_PREDICTABLE_MV = 500.0
FEEDBACK_RANDOM_HZ = (5.0, 30.0)   # drawn fresh each miss
FEEDBACK_RANDOM_MV = (200.0, 800.0)

# ---------------------------------------------------------------- recording
SAMPLE_RATE_HZ = 50_000
READ_WINDOW_MS = STEP_MS     # spikes are counted over the whole step
SPIKE_THRESHOLD_MADS = 3.0   # threshold = this many MADs above the noise floor

# ------------------------------------------------------- decodability probe
# The classifier control. See decodability.py.
PROBE_REPEATS_PER_LEVEL = 20   # open-loop presentations of each level
PROBE_SHUFFLES = 200           # label shuffles used to build the chance null
PROBE_EVERY_N_GAMES = 5        # re-probe this often during a session, 0 = never

# ------------------------------------------------------------------- output
SESSION_DIR = "sessions"
