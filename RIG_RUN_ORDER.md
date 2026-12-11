# First live-culture run: what to run, in order

Branch: `kai/closed-loop`. Everything here runs on the **Windows PC plugged into
the MEA2100-Mini**. It does not run on Linux or macOS: `McsUsbNet.dll` and the
MCS USB driver are Windows only.

Order: set up the PC (once), check the device, record spontaneous activity,
stimulation probe, CartPole game, save the data. Each step is only worth running
if the one before it passed.

No saline run has been done, so stimulation artifact length and timing offset
have not been measured. Steps 8 and 9 stimulate the culture anyway; read the
notes under them.

---

## Setup (once per PC)

### 1. Install what the PC needs

| What | Why | Check |
|---|---|---|
| MCS Multi Channel Experimenter (or Multi Channel Suite) | Installs the MEA2100 USB driver and the Visual C++ runtime the DLL needs | Experimenter can see the device |
| .NET SDK (current version, from Microsoft) | Builds the C# server | `dotnet --version` prints a version |
| Python 3 | Runs the probe and the game | `python --version` |
| Git | Gets the code (or copy the repo over on a USB stick) | `git --version` |

Then install the Python packages (only step 9 needs them; step 8 uses only the standard library):

```
pip install numpy gymnasium
```

### 2. Get the code

```
git clone https://github.com/ryanwilson1231/MEA-Cartpole.git
cd MEA-Cartpole
git checkout kai/closed-loop
git pull
```

### 3. Build the server

```
cd Latency-Tests\csharp\SpikeLayerApp
dotnet build -c Release
```

The exe should land in `bin\Release\net48\SpikeLayerApp.exe`, with `McsUsbNet.dll`
copied next to it. If the path is different, use the real one in every command below.
If Windows refuses to load the DLL, run this once in PowerShell:

```
Unblock-File bin\Release\net48\McsUsbNet.dll
```

### 4. Before every session

- Close MCS Experimenter. Only one program can hold the device.
- Headstage on HS1 (the code assumes headstage 0).
- Free disk: at least 15 GB. Raw data is about 43 GB per hour of recording.
- **Run every command below from `Latency-Tests\csharp\SpikeLayerApp`.** The server
  and the Python scripts each write to `sessions\` in the folder they were started
  from, so both must start from the same folder.

---

## Live culture

### 5. Device check (no stimulation, ~2 min, saves nothing)

```
.\bin\Release\net48\SpikeLayerApp.exe --minutes 2
```

Tests that the device connects and data streams without dropped or late chunks.

- Write down the `GetResolutionPerDigit: res=.. resUnit=..` line and whether it
  says **FALLBACK**. That is the µV scale used for every number later.
- Pass: ends with `RESULT: PASS`, no device errors, and the `noise RMS uV` median
  between 1 and 30. Outside that range it prints a WARNING: send the res / resUnit line
  to whoever owns the server code.
- **If it fails, stop here.**

### 6. Spontaneous recording (no stimulation, ~6 min, ~3.6 GB)

```
.\bin\Release\net48\SpikeLayerApp.exe --save culture_spont_01 --seconds 300
```

Shows whether the cells are alive and which electrodes fire on their own. It is
also the baseline every later result is compared to.

- Pass: ends with `RESULT: OK`, and `samples saved` is about 15,000,000.
- It suggests running `tests/check_recording.py`; that script is not on this branch (see the end).
- Saves `sessions\culture_spont_01.bin` and `.json`.

### 7. Start the spike server (terminal 1, leave it running)

```
.\bin\Release\net48\SpikeLayerApp.exe --serve
```

Wait for `Listening on 127.0.0.1:5005`. Steps 8 and 9 talk to this server. Keep
it running for both.

### 8. Stimulation probe (terminal 2, ~2.3 min, ~1.7 GB)

Same folder as terminal 1:

```
python ..\..\..\Baseline-Protocol\Hardware\probe_stim.py live_probe01
```

Asks: do the cells respond to a pulse, and can we tell a real response from the
pulse's own electrical artifact?

- 20 silent windows of 500 ms, then single biphasic pulses (200 µs per phase,
  positive first) at 2 Hz: 40 at 50 mV, 40 at 75 mV, 40 at 100 mV, alternating
  left half (electrodes 0-29) and right half (30-59), then 20 silent windows again.
- Refuses anything above 150 mV (`LIMIT_MV` in `probe_stim.py`). Only raise it if
  the lab lead approves a higher amplitude. The server's own cap is 300 mV.
- At the end it prints mean spikes per window by amplitude and half, next to the
  silent windows.
- Ctrl+C is safe: every window up to then is saved.

How to read the table:
- **Real response**: more spikes than the silent windows, growing with amplitude,
  often also on the half that was not stimulated.
- **Artifact leaking in**: the stimulated half is higher at every amplitude, while
  the other half stays at baseline. The 2 ms mask after each pulse is a placeholder,
  so some leak is expected. The raw `.bin` shows how long the artifact really lasts.
- **Silent windows at the end close to the ones at the start**: stimulation did not
  disturb the culture.

Saves `sessions\<date>_live_probe01.bin`, `.json` and `_probe.csv`.

### 9. CartPole closed loop (terminal 2, ~1.5 min, ~1 GB)

```
python ..\..\..\Baseline-Protocol\Hardware\run_closed_loop.py live_game01 --games 20
```

Asks: does the whole stimulate, record, decide loop run on real hardware?

Every 100 ms: the pole angle becomes pulses on the left or right half, the server
counts spikes on all 60 electrodes, the half with more spikes picks the push, the
game steps. There is no reward signal yet, so the cells are not expected to learn.

- **About 22 steps per game**: chance level, same as random pushes. The loop works. This is the expected pass.
- **Near 9 steps per game**: stimulation (artifact or a direct response) makes the
  stimulated half fire more, so the cart keeps pushing the same way. The artifact
  mask needs fixing before game results mean anything.
- **Crash or timeout**: a pipeline bug. Copy both terminal windows' output.

Add `--seed N` to make a run reproducible. Without it a seed is chosen from the
clock and saved.

Saves in `sessions\`:
- `<name>.bin`, `.json`: raw data and window log (from the server)
- `<name>_steps.csv`: one row per step: game state, stimulation, action, tie, all 60 counts; written as it goes
- `<name>_params.json`: seed, git commit, encoder settings
- `<name>_episodes.csv`: steps per game

### 10. Stop the server

When Python has finished, press **Ctrl+C in terminal 1** and wait for
`Session '...' closed`. Do not close the window or kill the process: the server
writes the window list into the `.json` only when the session closes cleanly. A
killed server keeps the `.bin` but loses that list.

### 11. Save the data

- Copy the whole `Latency-Tests\csharp\SpikeLayerApp\sessions\` folder off the PC.
- In the lab notes write: the res / resUnit / FALLBACK line from step 5, the probe
  table from step 8, the steps per game from step 9, the culture ID and its age (DIV),
  and anything odd you saw.

---

## Quick reference

| # | Command (from `SpikeLayerApp\`) | Stimulates? | Saves? | Time |
|---|---|---|---|---|
| 5 | `.\bin\Release\net48\SpikeLayerApp.exe --minutes 2` | No | No | 2 min |
| 6 | `.\bin\Release\net48\SpikeLayerApp.exe --save culture_spont_01 --seconds 300` | No | Yes | 6 min |
| 7 | `.\bin\Release\net48\SpikeLayerApp.exe --serve` | (server) | (server) | keep running |
| 8 | `python ..\..\..\Baseline-Protocol\Hardware\probe_stim.py live_probe01` | Yes, 50-100 mV | Yes | 2.3 min |
| 9 | `python ..\..\..\Baseline-Protocol\Hardware\run_closed_loop.py live_game01 --games 20` | Yes, 50-100 mV | Yes | 1.5 min |
| 10 | Ctrl+C in the server window | | finishes `.json` | |

## Not covered here

- The Pong experiment (`final-experiment` branch) cannot run on hardware yet: its
  hardware backend calls a client function that does not exist, the server can only
  stimulate whole halves, and the channel map is empty.
- `tests/check_recording.py` and `compare_counts.py` (offline checks on a saved
  recording) are on `Abbas-changes`, not on this branch.
