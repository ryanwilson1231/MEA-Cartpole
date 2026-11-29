"""
Adapter so the reward experiments can run on the team's Brian2-Path simulation
(MEA-Cartpole/Brian2-Path/brian_simulator.py) without changing the team's files.

Brian2-Path: 60 Izhikevich neurons, one per electrode. The first 30 channels (left half) wire
only to each other and the last 30 (right half) wire only to each other, 10 percent connection
probability, weights 0 to 0.5. It has reward modulated STDP driven by a reward trace.

Here the reward trace is left at zero. Our methods can only deliver electrical pulses, as the
real chip would, so we do not use the simulation's built in reward input.

The only way anything gets in is the per neuron current (set_current).
"""
import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
for _rel in ("..", "../..", "../MEA-Cartpole", "."):
    _root = os.path.normpath(os.path.join(_HERE, _rel))
    if os.path.exists(os.path.join(_root, "Brian2-Path", "brian_simulator.py")):
        sys.path.insert(0, os.path.join(_root, "Brian2-Path"))
        sys.path.insert(0, _root)          # square.py and spike.py live here
        break



class PathMEA:
    def __init__(self):
        from brian_simulator import Brian2MEASimulator  # only needed when REWARD_SIM=path
        self.sim = Brian2MEASimulator(num_channels=60)
        self.network = self.sim.network
        self.neurons = self.sim.neurons
        self.spikes = self.sim.spike_monitor
