# Rig quickstart (this PC)

Companion to `RIG_RUN_ORDER.md`. Same sequence, adapted to the lab PC, which has
**no .NET SDK** — the server is built with the C# compiler that ships with
Windows, so the exe sits in `SpikeLayerApp\` and not in `bin\Release\net48\`.

Branch: `fix/ringqueue-overflow` (Kai's `kai/closed-loop` plus two server fixes).

---

## 0. Pre-flight

Only one process can hold the MEA. A leftover `--serve` is the usual culprit and
it fails as `Connect failed: 3760128016` (`0xE01F0010`). This must print nothing:

```powershell
Get-Process -Name SpikeLayerApp, "Multi Channel Experimenter" -ErrorAction SilentlyContinue
```

If something is there, Ctrl+C its window (clean), or `Stop-Process -Id <id>` (loses
the window list in the `.json`).

## 1. Folder

Every command, both terminals, runs from here so they share `sessions\`:

```powershell
cd "C:\Users\rjw89\OneDrive\Desktop\NTB\Git(10-11)\Latency-Tests\csharp\SpikeLayerApp"
```

## 2. Device check — 2 min, saves nothing

```powershell
.\SpikeLayerApp.exe --minutes 2
```

Pass: `RESULT: PASS`, no device errors, noise RMS median between 1 and 30 µV.
Write down the `GetResolutionPerDigit: res=.. resUnit=..` line.

## 3. Spontaneous recording — 5 min, ~3.6 GB

```powershell
.\SpikeLayerApp.exe --save culture_spont_01 --seconds 300
```

No stimulation, so nothing here can be artifact. This is what tells you the cells
are alive and which electrodes fire on their own.

## 4. Server — terminal 1, leave running

```powershell
.\SpikeLayerApp.exe --serve
```

Wait for `Listening on 127.0.0.1:5005`.

## 5. Stimulation probe — terminal 2, 2.3 min

```powershell
python ..\..\..\Baseline-Protocol\Hardware\probe_stim.py live_probe01
```

Single biphasic pulses at 50 / 75 / 100 mV, alternating halves, silent windows
before and after. Ctrl+C is safe; everything up to that point is saved.

Measures how long the stimulation artifact really lasts, which is what
`SpikeCounter.MASK_AFTER_US` has to be set from. It is currently 2000 µs and
marked "tune after the saline run".

## 6. CartPole closed loop — terminal 2, 1.5 min

```powershell
python ..\..\..\Baseline-Protocol\Hardware\run_closed_loop.py live_game01 --games 20 --seed 1
```

Proves the stimulate → record → decide → step loop runs on cells. There is no
reward signal yet (`encoder.after_game()` is `pass`), so this is the
sensory-only condition, not a learning run.

**Do not read the step count as a result until `MASK_AFTER_US` is set from
step 5.** ~22 steps is chance and means the loop works. ~9 steps means the
stimulated half is dominating the decode and the cart pushes one way forever.

## 7. Stop the server

Ctrl+C in terminal 1. Wait for `Session '...' closed`. Do not close the window:
the per-window spike counts are only written into the `.json` on a clean exit.

## 8. Save

```powershell
explorer .\sessions
```

Copy the folder off the PC. Note in the lab book: the `res / resUnit / FALLBACK`
line, the probe table, steps per game, culture ID and DIV.

---

## Build, if the server ever needs rebuilding

No SDK on this machine, so `dotnet build` does not work. From `SpikeLayerApp\`:

```powershell
& "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe" -nologo -platform:x64 -optimize+ -out:SpikeLayerApp.exe -reference:McsUsbNet.dll Program.cs Recording.cs SpikeCounter.cs SpikeServer.cs Stimulator.cs Wave.cs
```

That compiler is **C# 5 only**. The code builds clean today; adding string
interpolation (`$"..."`) or anything newer will break it with a confusing error.

`McsUsbNet.dll` must sit next to the exe, and must be unblocked once:

```powershell
Unblock-File -Path ".\McsUsbNet.dll"
```

---

## Known state of the rig

**Fixed** (both on `fix/ringqueue-overflow`):

- *Undrained streams.* The device delivers 70 data streams (60 electrodes, 8
  auxiliary, 2 housekeeping) but the callback read only 60, so streams 60–69
  overflowed and stalled acquisition — the `RingQueue overflow: Handle 60`
  errors. Measured before/after over 10 s: callbacks completed 10 → 100,
  worst callback interval 9408 ms → 759 ms, duplicate reads 95% → 38%.
- *Microvolt scale off by 12×.* `GetResolutionPerDigit` returns
  `res=866976651, resUnit=17`, where resUnit is the negative power of ten of a
  volt. The code computed `10^(resUnit + 6)` instead of `10^(-resUnit + 6)`,
  got 8.67e31, rejected it, and fell back to a hardcoded 0.1042 µV/digit. The
  correct value is **0.00867 µV/digit**, i.e. ±72.7 mV over 24 bits, matching
  the headstage's ±70 mV range. Every microvolt figure recorded before this fix
  is 12× too large: 162 µV noise was really 13.5 µV.

**Still open:**

- *Artifact masking.* `MASK_AFTER_US = 2000` is a placeholder. Until it is set
  from probe data, the stimulated half dominates the decode and game results
  mean nothing.
- *No reward signal.* `encoder.after_game()` is `pass`, so the loop has no
  feedback contingency.
- *No amplitude validation.* `encoder.validate()` is `pass` and the call site in
  `run_closed_loop.py` is commented out. Nothing checks a wave before it plays.
  The server's own 300 mV cap is the only backstop.
- *Whole-half stimulation only.* `Stimulator.cs` hardcodes
  `SetupTrigger(0, {255}, {255}, ...)`, so a stimulus reaches 30 electrodes at
  once. Per-electrode addressing is what the Pong experiment on
  `final-experiment` needs.
- *One flat channel* in every recording. Expected: the array is a
  `60-3DMEA200/12/80iR-Ti` and the `iR` is an internal reference.
