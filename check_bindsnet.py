"""Does a pulse train on a left input electrode push the left outputs more than the right? (like check_sim.py)"""
import numpy as np, common as C
cul = C.Culture(0)
def trial(chs, n=10):
    L=R=0.0
    for _ in range(n):
        pulses=[((c,), t, C.PULSE_CURRENT) for c in chs for t in np.arange(0,200,40.0)]  # 25 Hz
        k = cul.run(C.WINDOW_MS, pulses=pulses)
        L += (k[C.MOTOR_LEFT]/cul.baseline[C.MOTOR_LEFT]).mean(); R += (k[C.MOTOR_RIGHT]/cul.baseline[C.MOTOR_RIGHT]).mean()
    return L/n, R/n
print("input side   left_out right_out   left minus right")
for name, chs in [("none", []), ("left", C.SENSORY_LEFT), ("right", C.SENSORY_RIGHT)]:
    rows=[trial(chs) for _ in range(3)]; l=np.mean([r[0] for r in rows]); r=np.mean([r[1] for r in rows])
    print(f"{name:<12}{l:9.2f}{r:10.2f}{l-r:18.2f}")
