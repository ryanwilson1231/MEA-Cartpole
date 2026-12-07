"""Where the stimulation goes and where the spikes come from.

Two backends with the same four methods, so every other file in this folder
works unchanged against either:

    stimulate_and_read(spec)                 -> 60 spike counts
    stimulate_site_and_read(site, mv, ms)    -> 60 spike counts
    read_only(ms)                            -> 60 spike counts
    deliver_feedback(rate_hz, amp_mv, ms)    -> None

Brian2Backend is the in-silico version, used to shake the protocol out before
cells are involved.  It is the original Brian2-Path simulator rearranged onto
the real electrode grid: neurons sit at the 60 site positions and connect with
a probability that falls off with distance, so a signal injected in the centre
band genuinely has to cross the network to reach rows 1-2 and 7-8.  Without
that, the decodability probe would be meaningless in simulation.

HardwareBackend talks to the rig through the C# spike server that Abbas and
Kai built.  It is deliberately thin: it formats stimulation and hands it over.
"""

import numpy as np

import config
import layout


# =====================================================================
#  Simulation
# =====================================================================
class Brian2Backend:
    """60 Izhikevich neurons laid out on the real array geometry.

    Same neuron model, same pair-based STDP and same reward trace as
    Brian2-Path/brian_simulator.py.  What changed: neurons have positions, and
    connectivity depends on distance instead of a left/right split.
    """

    SIGMA_SITES = 2.2      # connection length constant, in grid steps
    P_MAX = 0.55           # connection probability between neighbours
    DRIVE_PER_MV = 0.09    # injected current per mV at the stimulated site
    SIGMA_SPREAD = 3.0     # how far drive falls off, in grid steps (see note)
    W_SCALE = 8.0          # synaptic weight scale
    BG_N = 60              # background inputs per neuron
    BG_RATE_HZ = 55.0      # spontaneous drive
    BG_WEIGHT = 1.1

    def __init__(self, seed=0, with_cells=True):
        from brian2 import (NeuronGroup, Synapses, SpikeMonitor, Network,
                            PoissonInput, Hz, defaultclock, ms, prefs,
                            seed as b2seed)
        prefs.codegen.target = "numpy"
        self._ms = ms
        self.with_cells = with_cells          # False = saline, no cells
        self.rng = np.random.default_rng(seed)
        b2seed(seed)
        defaultclock.dt = 0.1 * ms

        self.n = layout.N_SITES
        self.pos = np.array(layout.SITES, dtype=float)
        self.reward_trace = 0.0

        neuron_eqs = """
        dv/dt = (0.04*v**2 + 5*v + 140 - u + I)/ms : 1
        du/dt = (a*(b*v - u))/ms : 1
        I : 1
        a : 1
        b : 1
        c : 1
        d : 1
        """
        self.neurons = NeuronGroup(self.n, neuron_eqs, threshold="v>=30",
                                   reset="v=c; u+=d", method="euler")
        self.neurons.a, self.neurons.b = 0.02, 0.2
        self.neurons.c, self.neurons.d = -65, 8
        self.neurons.v = -65
        self.neurons.u = self.neurons.b * self.neurons.v

        syn_eqs = """
        w : 1
        reward : 1
        dApre/dt  = -Apre  / (20*ms) : 1 (event-driven)
        dApost/dt = -Apost / (20*ms) : 1 (event-driven)
        """
        on_pre = """
        Apre += 0.01
        v_post += w
        w = clip(w + reward * Apost, 0, 1.0)
        """
        on_post = """
        Apost += -0.012
        w = clip(w + reward * Apre, 0, 1.0)
        """

        self.syn = Synapses(self.neurons, self.neurons, model=syn_eqs,
                            on_pre=on_pre, on_post=on_post)
        i_idx, j_idx = self._distance_connections()
        self.syn.connect(i=i_idx, j=j_idx)
        self.syn.w = f"{self.W_SCALE}*rand()"

        # Spontaneous activity. A silent culture propagates nothing, and a
        # culture with no background is not a model of anything real.
        self.bg = PoissonInput(self.neurons, "v", N=self.BG_N,
                               rate=self.BG_RATE_HZ * Hz, weight=self.BG_WEIGHT)
        self.spikes = SpikeMonitor(self.neurons)
        self.net = Network(self.neurons, self.syn, self.bg, self.spikes)
        self._last_count = 0

    def _distance_connections(self):
        """Connect with probability falling off as exp(-d^2 / 2 sigma^2)."""
        d = np.linalg.norm(self.pos[:, None, :] - self.pos[None, :, :], axis=-1)
        p = self.P_MAX * np.exp(-(d ** 2) / (2 * self.SIGMA_SITES ** 2))
        np.fill_diagonal(p, 0.0)
        draw = self.rng.random(p.shape) < p
        i_idx, j_idx = np.nonzero(draw)
        return i_idx.tolist(), j_idx.tolist()

    # ------------------------------------------------------------ internals
    def _counts_since(self, start_index):
        idx = np.asarray(self.spikes.i)[start_index:]
        counts = np.bincount(idx, minlength=self.n).astype(float)
        return counts

    def _run_ms(self, ms_duration):
        start = len(self.spikes.i)
        self.net.run(ms_duration * self._ms)
        return self._counts_since(start)

    def _drive(self, site_indices, amp_mv):
        """Inject current at the stimulated sites, falling off with distance.

        READ THIS BEFORE TRUSTING A NUMBER OUT OF THE SIMULATION.

        A randomly wired Izhikevich network of 60 neurons does not reliably
        carry a localised stimulus three rows across the array: the evoked
        response dies within a site or two, which is exactly the behaviour the
        team saw all semester.  Rather than tune the network until it does
        something it would not naturally do, the drive itself is given a
        distance-dependent spread.

        That makes this a HARNESS, not a model.  It is here so the protocol can
        be run end to end before Thursday: so the arms, the controls, the
        feedback switch, the logging and the classifier can all be exercised
        and shown to behave.  A decodability score from the simulation says
        the pipeline works.  It says nothing about whether a culture will
        carry the signal; that is precisely what the saline run and the first
        live runs are for.
        """
        self.neurons.I = 0
        if not self.with_cells:
            return                       # saline: nothing to drive
        src = self.pos[np.array(site_indices, dtype=int)]
        d = np.linalg.norm(self.pos[:, None, :] - src[None, :, :], axis=-1).min(axis=1)
        falloff = np.exp(-(d ** 2) / (2 * self.SIGMA_SPREAD ** 2))
        self.neurons.I = (amp_mv * self.DRIVE_PER_MV) * falloff

    # ---------------------------------------------------------- public api
    def stimulate_and_read(self, spec):
        idx = [layout.SITE_INDEX[s] for s in spec.sites]
        amp = abs(spec.meta.get("amp_mv", 0.0))
        pulses = max(1, spec.n_pulses)
        step_ms = spec.total_us() / 1000.0
        slice_ms = step_ms / pulses

        total = np.zeros(self.n)
        for _ in range(pulses):
            self._drive(idx, amp)
            total += self._run_ms(slice_ms * 0.2)
            self.neurons.I = 0
            total += self._run_ms(slice_ms * 0.8)
        return total

    def stimulate_site_and_read(self, site, amp_mv, window_ms):
        self._drive([layout.SITE_INDEX[site]], abs(amp_mv))
        counts = self._run_ms(min(window_ms, 5.0))
        self.neurons.I = 0
        if window_ms > 5.0:
            counts += self._run_ms(window_ms - 5.0)
        return counts

    def read_only(self, window_ms):
        self.neurons.I = 0
        return self._run_ms(window_ms)

    def deliver_feedback(self, rate_hz, amp_mv, ms_duration):
        """Feedback goes to the encode band, same as the sensory stimulus."""
        idx = [layout.SITE_INDEX[s] for pair in layout.encode_pairs() for s in pair]
        pulses = max(1, int(rate_hz * ms_duration / 1000.0))
        slice_ms = ms_duration / pulses
        for _ in range(pulses):
            self._drive(idx, abs(amp_mv))
            self._run_ms(slice_ms * 0.2)
            self.neurons.I = 0
            self._run_ms(slice_ms * 0.8)

    def apply_reward(self, reward):
        """Reward-modulated STDP, as in the original simulator."""
        self.reward_trace = 0.9 * self.reward_trace + 0.1 * reward
        self.syn.reward[:] = self.reward_trace

    def start_session(self, name):
        print(f"[sim] session {name} | {'cells' if self.with_cells else 'SALINE, no cells'}")

    def close(self):
        pass


# =====================================================================
#  Hardware
# =====================================================================
class HardwareBackend:
    """The real rig, through the C# spike server.

    Expects SpikeLayerApp to be running with --serve, and
    layout.CHANNEL_MAP to have been filled in and checked.
    """

    def __init__(self, spike_client=None):
        if spike_client is None:
            import spike_client as sc        # noqa: F401
            spike_client = sc
        self.client = spike_client
        self.window = 0
        if not layout.CHANNEL_MAP_CHECKED:
            raise RuntimeError(
                "layout.CHANNEL_MAP is not filled in. Stimulating the wrong "
                "electrodes produces a believable but meaningless result, so "
                "this refuses to start until the map is verified against the "
                "MCS layout sheet for this array.")

    def _pairs(self, spec):
        return list(zip(spec.amplitudes, spec.durations))

    def stimulate_and_read(self, spec):
        channels = [layout.to_channel(s) for s in spec.sites]
        counts = self.client.play_and_read_sites(
            self.window, channels, self._pairs(spec))
        self.window += 1
        return np.asarray(counts, float)

    def stimulate_site_and_read(self, site, amp_mv, window_ms):
        amp = int(round(amp_mv))
        pairs = [(amp, config.PHASE_US), (-amp, config.PHASE_US),
                 (0, int(window_ms * 1000) - 2 * config.PHASE_US)]
        counts = self.client.play_and_read_sites(
            self.window, [layout.to_channel(site)], pairs)
        self.window += 1
        return np.asarray(counts, float)

    def read_only(self, window_ms):
        counts = self.client.play_and_read_sites(
            self.window, [], [(0, int(window_ms * 1000))])
        self.window += 1
        return np.asarray(counts, float)

    def deliver_feedback(self, rate_hz, amp_mv, ms_duration):
        from encoding import _pulse_train
        amps, durs, _, _ = _pulse_train(rate_hz, amp_mv, ms_duration, None)
        channels = [layout.to_channel(s)
                    for pair in layout.encode_pairs() for s in pair]
        self.client.play_and_read_sites(self.window, channels, list(zip(amps, durs)))
        self.window += 1

    def apply_reward(self, reward):
        pass        # plasticity happens in the dish, not in our code

    def start_session(self, name):
        self.client.start_session(name)

    def close(self):
        self.client.close()


def make_backend(name, seed=0):
    if name == "sim":
        return Brian2Backend(seed=seed, with_cells=True)
    if name == "sim-saline":
        return Brian2Backend(seed=seed, with_cells=False)
    if name == "hardware":
        return HardwareBackend()
    raise ValueError(f"unknown backend {name!r}: sim | sim-saline | hardware")


if __name__ == "__main__":
    from encoding import Encoder
    be = Brian2Backend(seed=0)
    enc = Encoder("rate")
    enc.new_game()
    counts = be.stimulate_and_read(enc.encode(3))
    print("counts shape:", counts.shape, "total spikes:", counts.sum())
    up, down = layout.decode_indices()
    print("decode-up spikes:", counts[up].sum(), "decode-down:", counts[down].sum())
    print("rest window:", be.read_only(50).sum(), "spikes")
    assert counts.shape == (60,)
    print("backends OK")
