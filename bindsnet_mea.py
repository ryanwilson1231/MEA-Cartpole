"""
BindsNET version of the realistic simulated MEA (same layout and wiring recipe as realistic_mea.py).

Same interface as RealisticMEA, so common.py can use it with REWARD_SIM=bindsnet and the
three method files do not change:
    set_current(electrode_current)   length 60 vector, held until changed
    channel_counts()                 cumulative spikes per electrode (length 60)
    network.run(duration)            advance the simulation (duration is a Brian2 time, e.g. 5*ms)

What is the same as realistic_mea.py
  * 60 electrodes at their chip positions, 3 neurons around each plus 120 hidden neurons
  * 80 percent excitatory and 20 percent inhibitory Izhikevich neurons with varied parameters
  * distance dependent wiring, an electrode pulse spreads to nearby neurons, each electrode
    records only the neurons close to it
  * background noise to every neuron so the dish is spontaneously active

What is different (first prototype, read this before trusting any result)
  * Time step is 1 ms (BindsNET default), Brian2 used 0.1 ms. Standard for Izhikevich models.
  * Excitatory to excitatory weights learn with STDP (BindsNET PostPre). No homeostatic scaling yet.
  * No conduction delays.
  * The wiring is in BindsNET Connection objects: one plastic (excitatory to excitatory, STDP)
    and one fixed (everything involving inhibitory neurons). Reward modulated learning
    (MSTDP or MSTDPET) can replace PostPre on the plastic connection.
  * Noise is a Poisson drive added as current each step.

Needs:  pip install bindsnet
"""
import os
import numpy as np
import torch
from bindsnet.network import Network
from bindsnet.network.nodes import IzhikevichNodes
from bindsnet.network.topology import Connection
from bindsnet.learning import PostPre, MSTDPET
from brian2 import ms as _MS   # only used to read durations that common.py passes in

PITCH_UM = 200.0
PER_ELECTRODE = 3
N_HIDDEN = 120
JITTER_UM = 30.0
RECORD_RADIUS_UM = 60.0
STIM_SIGMA_UM = 50.0
P0, LAMBDA_UM = 0.06, 600.0
FRAC_INHIB = 0.2
W_EE_MAX_INIT = 2.0
W_EI, W_IE, W_II = 1.5, 2.5, 2.0
BG_RATE_HZ, BG_N, BG_W = 20.0, 100, 1.2
DT_MS = 1.0
FF_P = float(os.environ.get("BINDSNET_FF_P", 0.5))   # direct input to output links: chance per candidate pair
FF_W = float(os.environ.get("BINDSNET_FF_W", 2.0))   # direct link strength, uniform 0 to this
STDP_NU = (0.01, 0.03)     # learning rates (pre before post weakens, post before pre strengthens)
LEARNING = os.environ.get("BINDSNET_LEARNING", "stdp")   # stdp | mstdp | none
MSTDP_NU = float(os.environ.get("BINDSNET_MSTDP_NU", 0.005))
MSTDP_TC_E_MS = float(os.environ.get("BINDSNET_TC_E", 400.0))
W_EE_CAP = 3.0             # excitatory to excitatory weights are kept between 0 and this


class _Clock:
    """Gives the object the .run(duration) call that common.py makes on a Brian2 network."""

    def __init__(self, owner):
        self.owner = owner

    def run(self, duration):
        ms = float(duration / _MS)
        self.owner._advance(ms)


class BindsnetMEA:
    def __init__(self, labels, stdp=True):
        self.stdp = stdp
        self.labels = list(labels)
        n_el = len(self.labels)
        ex = np.array([(l // 10 - 1) * PITCH_UM for l in self.labels], float)
        ey = np.array([(l % 10 - 1) * PITCH_UM for l in self.labels], float)
        self.electrode_xy = np.stack([ex, ey], 1)

        own = np.repeat(np.arange(n_el), PER_ELECTRODE)
        pos_near = self.electrode_xy[own] + np.random.randn(len(own), 2) * JITTER_UM
        lo, hi = self.electrode_xy.min(0) - PITCH_UM / 2, self.electrode_xy.max(0) + PITCH_UM / 2
        pos = np.vstack([pos_near, lo + np.random.rand(N_HIDDEN, 2) * (hi - lo)])
        N = len(pos)
        self.N, self.pos = N, pos

        d_el = np.linalg.norm(pos[:, None, :] - self.electrode_xy[None], axis=2)
        nearest = d_el.argmin(1)
        self.record_channel = np.where(d_el.min(1) <= RECORD_RADIUS_UM, nearest, -1)
        self.record_channel[:len(own)] = own
        gain = np.exp(-d_el ** 2 / (2 * STIM_SIGMA_UM ** 2))
        gain[gain < 0.02] = 0.0
        self.stim_gain = torch.tensor(gain, dtype=torch.float32)       # N x 60

        inhib = np.random.rand(N) < FRAC_INHIB
        self.inhib = inhib

        # --- wiring: S[post, pre] is the jump a spike of `pre` gives `post`
        D = np.linalg.norm(pos[:, None, :] - pos[None], axis=2)
        P = P0 * np.exp(-D / LAMBDA_UM)
        np.fill_diagonal(P, 0.0)
        connected = np.random.rand(N, N) < P           # [pre, post]
        rnd = np.random.rand(N, N)
        W = np.zeros((N, N))                           # [pre, post]
        pre_i = inhib[:, None]
        post_i = inhib[None, :]
        W = np.where(~pre_i & ~post_i, rnd * W_EE_MAX_INIT, W)
        W = np.where(~pre_i & post_i, rnd * W_EI, W)
        W = np.where(pre_i & ~post_i, -rnd * W_IE, W)
        W = np.where(pre_i & post_i, -rnd * W_II, W)
        W = W * connected
        # --- optional direct pathway from the input row to the output row (BINDSNET_PATHWAY)
        #   none      no extra links (default)
        #   matched   left input to left output, right input to right output
        #   crossed   left input to right output, right input to left output
        #   unbiased  each input reaches outputs on BOTH sides equally, so no side is favoured
        # Links are excitatory, so STDP can strengthen or weaken them like any other.
        self.pathway = os.environ.get("BINDSNET_PATHWAY", "none")
        if self.pathway != "none":
            import common as C
            def pick(chs):
                return np.array([i for i in range(len(own)) if own[i] in set(chs) and not inhib[i]])
            LI, RI, LO, RO = pick(C.SENSORY_LEFT), pick(C.SENSORY_RIGHT), pick(C.MOTOR_LEFT), pick(C.MOTOR_RIGHT)
            def link(src, dst, p):
                for i in src:
                    for j in dst[np.random.rand(len(dst)) < p]:
                        W[i, j] = np.random.rand() * FF_W
                        connected[i, j] = True
            if self.pathway == "matched":
                link(LI, LO, FF_P); link(RI, RO, FF_P)
            elif self.pathway == "crossed":
                link(LI, RO, FF_P); link(RI, LO, FF_P)
            elif self.pathway == "unbiased":
                both = np.concatenate([LO, RO])
                link(LI, both, FF_P / 2); link(RI, both, FF_P / 2)
            else:
                raise ValueError("BINDSNET_PATHWAY must be none, matched, crossed or unbiased")
        ee_mask = (~pre_i & ~post_i) & connected                     # [pre, post]
        W_ee = torch.tensor(np.where(ee_mask, W, 0.0), dtype=torch.float32)
        W_rest = torch.tensor(np.where(ee_mask, 0.0, W), dtype=torch.float32)

        # --- the neurons: BindsNET's Izhikevich layer with our per neuron parameters
        self.network = None
        net = Network(dt=DT_MS, batch_size=1)
        layer = IzhikevichNodes(n=N, excitatory=1.0, traces=True)
        net.add_layer(layer, name="culture")
        r = torch.rand(N)
        inh = torch.tensor(inhib)
        layer.a = torch.where(inh, 0.02 + 0.08 * r, torch.full((N,), 0.02))
        layer.b = torch.where(inh, 0.25 - 0.05 * r, torch.full((N,), 0.2))
        layer.c = torch.where(inh, torch.full((N,), -65.0), -65.0 + 15 * r ** 2)
        layer.d = torch.where(inh, torch.full((N,), 2.0), 8.0 - 6 * r ** 2)
        layer.S = torch.zeros(N, N)                    # wiring lives in Connection objects below
        layer.v = layer.rest * torch.ones(1, N)
        layer.u = layer.b * layer.v

        # ONE connection holds all synapses. BindsNET stores connections by (source, target),
        # so a second layer to layer connection would replace the first one.
        # STDP (PostPre) touches every entry, so after each step we restore the fixed ones
        # (everything involving inhibitory neurons) and clamp the excitatory ones to [0, W_EE_CAP].
        self._ee_mask = torch.tensor(ee_mask)
        self._w_fixed = W_rest.clone()
        self.learning = LEARNING if stdp else "none"
        if self.learning == "stdp":
            self._conn = Connection(layer, layer, w=W_ee + W_rest, update_rule=PostPre, nu=STDP_NU)
        elif self.learning == "mstdp":
            # reward modulated: weight change = reward x eligibility trace (Florian 2007)
            self._conn = Connection(layer, layer, w=W_ee + W_rest, update_rule=MSTDPET,
                                    nu=(MSTDP_NU, MSTDP_NU), tc_e_trace=MSTDP_TC_E_MS)
        else:
            self._conn = Connection(layer, layer, w=W_ee + W_rest)
        net.add_connection(self._conn, source="culture", target="culture")
        self._layer = layer
        self._net = net

        self._current = torch.zeros(N)
        self._reward = 0.0
        self._counts = np.zeros(N)
        self._elapsed_ms = 0.0
        self._target_ms = 0.0
        self.network = _Clock(self)

    # ---- the interface the culture uses
    def set_current(self, electrode_current):
        e = torch.tensor(np.asarray(electrode_current, float), dtype=torch.float32)
        self._current = self.stim_gain @ e

    def set_reward(self, r):
        """Reward signal for reward modulated learning, held until changed."""
        self._reward = float(r)

    def channel_counts(self):
        out = np.zeros(len(self.labels))
        m = self.record_channel >= 0
        np.add.at(out, self.record_channel[m], self._counts[m])
        return out

    # ---- time stepping
    def _advance(self, duration_ms):
        self._target_ms += duration_ms
        rate_per_step = BG_N * BG_RATE_HZ * DT_MS / 1000.0
        with torch.no_grad():
            while self._elapsed_ms < self._target_ms - 1e-9:
                noise = torch.poisson(torch.full((self.N,), rate_per_step)) * BG_W
                x = (self._current + noise).view(1, 1, self.N)          # [time, batch, neurons]
                if self.learning == "mstdp":
                    self._net.run(inputs={"culture": x}, time=1, progress_bar=False,
                                  reward=torch.full((1, 1, 1), self._reward))
                else:
                    self._net.run(inputs={"culture": x}, time=1, progress_bar=False)
                if self.learning != "none":                                           # keep fixed synapses fixed, cap the plastic ones
                    w = self._conn.w
                    w.copy_(torch.where(self._ee_mask, w.clamp(0.0, W_EE_CAP), self._w_fixed))
                self._counts += self._layer.s.view(-1).numpy()
                self._elapsed_ms += DT_MS

    def mean_ee_weight(self):
        """Average strength of the excitatory to excitatory synapses that exist (watch this to see learning)."""
        return float(self._conn.w[self._ee_mask].mean())
