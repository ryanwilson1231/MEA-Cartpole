# Final Experiment — Pong with three encoding arms

The code behind the CNTC poster, *Benchmarking Stimulation Encoding Schemes
for Cultured Neural Networks*.

One question: **when everything else is held constant, which way of encoding
game information gets the most of it across the network — which electrode,
how fast the pulses come, or how hard they push?**

---

## Quick start

Nothing here needs hardware. The simulation backend runs the whole protocol.

```bash
cd Final-Experiment
python run_pong.py demo --arm spatial --backend sim --games 5
```

Check each piece on its own — every module runs standalone and self-tests:

```bash
python layout.py        # electrode geometry
python pong.py          # the game, with a random player
python encoding.py      # the three arms and their dose tables
python controls.py      # which mode allows what
python decodability.py  # the classifier, on synthetic data
python mapping.py       # connectivity mapping, on synthetic data
python backends.py      # the simulator
```

Useful runs:

```bash
# the saline control: decoding must come out at chance
python run_pong.py saline --backend sim-saline --probe --games 0

# does information reach the decode region at all, before playing?
python run_pong.py probe_only --arm rate --backend sim --probe --games 0

# mirrored map: if play survives the swap it was not the geometry
python run_pong.py mirror_check --arm spatial --backend sim --mirrored

# the control conditions
python run_pong.py c1 --arm spatial --backend sim --control silent
python run_pong.py c2 --arm spatial --backend sim --control sensory_only
python run_pong.py c3 --backend sim --control rest
```

Everything lands in `sessions/<timestamp>_<label>/` as `steps.csv`,
`summary.json` and the connectivity maps.

---

## What is where

| File | Job |
| --- | --- |
| `config.py` | Every parameter. The poster's numbers live here and nowhere else. |
| `layout.py` | The 60-site grid, the six encode pairs, the two decode regions, the mirrored map. |
| `pong.py` | Simplified Pong. Ball height in 6 levels, one decision per 200 ms. |
| `encoding.py` | The three arms, and `dose_report()` so matched-dose claims can be checked. |
| `controls.py` | full / silent / sensory_only / rest / no_cells, and the feedback scheme. |
| `decodability.py` | The classifier control. |
| `mapping.py` | Connectivity mapping, and the Option A vs Option B decision. |
| `backends.py` | `Brian2Backend` (simulation) and `HardwareBackend` (the rig). Same four methods. |
| `run_pong.py` | One session, start to finish. |

It is laid out to sit next to the original code rather than replace it.
`backends.Brian2Backend` is `Brian2-Path/brian_simulator.py` with the same
Izhikevich neurons, the same pair-based STDP and the same reward trace — what
changed is that neurons have positions on the real array instead of being
split into a left half and a right half. The pulse-train builder in
`encoding.py` is the one from Keerthana's `encoder.py`. The control modes are
Skylar's three, restated for Pong. `HardwareBackend` talks to the C# spike
server Abbas built, the way Kai's `run_closed_loop.py` does.

---

## The three arms

Ball height, 0–5, carried three different ways. Each arm changes one thing.

| Arm | Electrodes | Rate | Amplitude |
| --- | --- | --- | --- |
| `spatial` | one of 6 pairs, picked by level | 20 Hz | 500 mV |
| `rate` | centre pair | 5–30 Hz by level | 500 mV |
| `amplitude` | centre pair | 20 Hz | 200–800 mV by level |

Starting values are from Wagenaar, Pine & Potter (2004). Each culture's own
response sweep replaces them before the comparison runs.

### One thing to decide before Thursday

`python encoding.py` prints the charge delivered by each arm over one
presentation of every level:

```
spatial     4,800,000 mV*us
rate        4,200,000 mV*us     <-- 12.5% lower
amplitude   4,800,000 mV*us
```

The rate arm delivers less total stimulation than the other two, because
sweeping 5–30 Hz averages 17.5 Hz against the fixed 20 Hz elsewhere. That is
arithmetic, not a bug, but "every arm delivers the same total stimulation" is
a claim on the poster, so it needs a decision:

- **centre the sweep on 20 Hz** (e.g. 10–30 Hz) so the mean matches, or
- **keep 5–30 Hz** and state the 12.5% difference as a known asymmetry.

Either is defensible. Saying nothing is not. `session_dose()` recomputes the
table whenever the config changes, so whichever you pick stays checkable.

---

## The decodability control

The one measurement that does not need the culture to learn anything.

Stimulate the encode band with a pattern that depends on ball height, then
look **only** at the decode regions a millimetre away and ask a classifier
which level was presented. Above chance means the information crossed the
network. At chance, closed-loop play cannot work no matter how good the
feedback is — and you know that before spending a culture on it.

Three nulls, all of which must behave:

- **label shuffle** — refit on shuffled labels, 200 times. The real score has
  to sit outside that distribution. Reported as a p-value.
- **saline** — the same probe with no cells must come out at chance. If it
  does not, the classifier is reading stimulation artifact and nothing else
  in the session means anything.
- **rest** — spontaneous activity carries no level labels at all.

It runs in two places. `--probe` does the clean open-loop version before and
after a session, every level presented equally often. Separately, every
ordinary game step is scored the same way, which answers the question that
matters once feedback is in the loop: **does the activity still map to game
state after the network has been trained on it, or does the mapping decay?**
That second number is in `summary.json` as `probe_during_play`, with the
caveat that game steps do not sample levels evenly.

---

## Before anything touches hardware

> **Blocker: the spike server cannot stimulate selected electrodes yet.**
>
> `Stimulator.cs` hardcodes `SetupTrigger(0, {255}, {255}, ...)`, so a
> stimulus goes to a whole half of the array — including the decode regions
> this experiment reads. Every arm needs selected electrodes:
> `spatial` has to pick one of six pairs, and `rate` and `amplitude` have to
> stay on the centre pair without touching rows 1–2 and 7–8.
>
> Four changes, in order:
> 1. `Stimulator.cs` — accept a channel bitmask per generator, pass it to
>    `SetupTrigger` instead of the constant `255`.
> 2. `SpikeServer.cs` — carry two masks in the `WAVE` message.
> 3. `spike_client.py` — add them to `play_and_read`.
> 4. `layout.CHANNEL_MAP` — fill in, so grid sites convert to bitmasks.
>
> `HardwareBackend` refuses to start until then. Flip
> `SUPPORTS_SITE_ADDRESSING` when it is done. Note the wire protocol is in
> **microvolts** while `config.py` is in millivolts; `_wave()` converts.

1. **Fill in `layout.CHANNEL_MAP`** from the MCS layout sheet for the array in
   the rig, then set `CHANNEL_MAP_CHECKED = True`. `HardwareBackend` refuses
   to start until you do. Stimulating the wrong electrodes produces a
   believable-looking result that means nothing, which is worse than a crash.
2. **Run the saline probe.** `--backend hardware --control no_cells --probe`.
   Decoding must be at chance.
3. **Run the connectivity map.** `--map` prints whether the centre band
   actually reaches rows 1–2 and rows 7–8. If it does not, switch to Option B
   before Day 2 — that is a config change, not a code change.
4. **Check the stimulation amplitudes** against the voltage range the device
   reports. `config.AMP_LIMIT_MV` is a backstop, not a substitute.

---

## What the simulation is, and what it is not

It is a **harness**. It exists so the protocol can be run end to end before
Thursday: so the arms, the controls, the feedback switch, the logging and the
classifier can all be exercised and shown to behave.

It is **not** a model of whether a culture will carry the signal. A randomly
wired network of 60 Izhikevich neurons does not reliably propagate a localised
stimulus three rows across the array — the response dies within a site or two,
which is exactly what we saw all semester. Rather than tune the network until
it did something it would not naturally do, the injected drive is given a
distance-dependent spread, written up in `Brian2Backend._drive`.

So a decodability score from the simulation says the pipeline works. Whether
the information actually crosses a dish is what the saline run and the first
live runs are for. Do not put a simulation number on a slide without that
sentence next to it.

---

## Feedback schemes

`config.FEEDBACK` selects what happens after a hit or a miss.

- `"dishbrain"` — hit gives predictable stimulation, miss gives unpredictable
  stimulation. This is Kagan et al. 2022, and the default here.
- `"silence"` — hit gives predictable stimulation, miss gives nothing at all.
  Saachi's variant, developed on the `saachi/silence-feedback` branch.

The two make different predictions, which is the point of running both. See
that branch's README.
