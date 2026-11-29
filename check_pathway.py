"""Steering score: how much more does LEFT input push left minus right output than RIGHT input does?
Positive = left input steers left output (what the game needs). Averaged over several cultures."""
import numpy as np, common as C
def d(cul, chs, trials=6, n=10):
    out = []
    for _ in range(trials):
        tot = 0.0
        for _ in range(n):
            pulses = [((c,), t, C.PULSE_CURRENT) for c in chs for t in np.arange(0, 200, 40.0)]
            k = cul.run(C.WINDOW_MS, pulses=pulses)
            tot += (k[C.MOTOR_LEFT] / cul.baseline[C.MOTOR_LEFT]).mean() - (k[C.MOTOR_RIGHT] / cul.baseline[C.MOTOR_RIGHT]).mean()
        out.append(tot / n)
    return np.array(out)
scores = []
for seed in range(3):
    cul = C.Culture(seed)
    dl, dr = d(cul, C.SENSORY_LEFT), d(cul, C.SENSORY_RIGHT)
    scores.append(dl.mean() - dr.mean())
    print(f"  culture {seed}: left in {dl.mean():+.2f}  right in {dr.mean():+.2f}  steering {scores[-1]:+.2f}  (trial sd {np.sqrt((dl.var()+dr.var())/6):.2f})")
print(f"  MEAN steering {np.mean(scores):+.2f}")
