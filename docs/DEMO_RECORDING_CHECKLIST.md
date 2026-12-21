# Demo recording checklist (owner)

You record; the assistant cannot. Goal: a backup video so the demo survives a broken laptop, a dead Docker or a missing network. Script and timings: [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

## What to record (four files)
1. **Full run, stored mode** (about 9 minutes): the whole click path of the script with hb002 stored, then hb004 stored. This is the main backup.
2. **Live-replay segment** (about 2 minutes): hb002, mode "Live replay + stored repair", showing the replay row turn LIVE RUN. Needs Docker Desktop.
3. **Red-to-green CI segment** (about 2 minutes, only if the sandbox pull request has been set up and verified, see [DEMO_PR_SANDBOX_PLAN.md](DEMO_PR_SANDBOX_PLAN.md)): the test commit alone red, then the patch commit green. If it is not set up, skip it and say so in the script.
4. **Architecture explanation** (about 2 minutes): talk over the opening pitch and the stage list; no live run needed.

## Before you start
- Charger plugged in. Never-sleep settings (print the current ones with `powercfg /query SCHEME_CURRENT SUB_SLEEP STANDBYIDLE`; to set them for the demo, and to restore them later):

```powershell
powercfg /change standby-timeout-ac 0
powercfg /change standby-timeout-dc 0
powercfg /change monitor-timeout-ac 0
powercfg /change monitor-timeout-dc 0
```

```powershell
powercfg /change standby-timeout-ac 30
powercfg /change standby-timeout-dc 15
powercfg /change monitor-timeout-ac 15
powercfg /change monitor-timeout-dc 5
```

(The second block is an example restore; use the values you had before.)
- Docker Desktop running. `scripts\demo_preflight.ps1` prints GO.
- Windows: turn on Focus assist / Do not disturb. Close Slack, WhatsApp, mail and every chat window. Close other browser windows.
- One clean browser window, no bookmarks bar (Ctrl+Shift+B), zoom 100 to 110 percent (Ctrl+0, then Ctrl+plus once), window about 1920 x 1080. Show the mouse pointer clearly (Settings, Accessibility, Mouse pointer).
- Start the app from your own terminal: `scripts\demo_start.ps1`. Open `http://127.0.0.1:3100/demo`.

## How to record on Windows
- **Game Bar:** Win+Alt+R starts and stops a recording of the focused window; Win+Alt+M toggles the microphone. Files land in `Videos\Captures`.
- **OBS Studio:** a Display or Window Capture source, 1920x1080, 30 fps, MP4 (Settings, Output, Recording Format), a microphone source. Do a 10-second test first and check that the audio is audible.

## Narration outline (tied to the script)
Opening pitch (30 s) -> pre-flight and the claim banner (1 min) -> live replay start and the replay row (2 min) -> necessity map, regression test, evidence package (2 min) -> the repair row and its STORED badge, the seven validation stages (1.5 min) -> patch tab and the PR body, awaiting human approval (1 min) -> hb004 stored (1 min) -> Research status and what is not done (1 min) -> close.
Say out loud, every time: which badge a step carries; that the repair was recorded earlier; that nothing is merged; that cost figures are locally computed.

## File names and storage
- Letters, digits, spaces, dot, underscore and hyphen only, for example `ReplaySmith demo 1 stored full run.mp4`, `ReplaySmith demo 2 live replay.mp4`.
- Keep one copy outside the repository (`Videos\ReplaySmith`), one on a phone and one on a USB stick. Do not commit videos.
- Play each file once to the end, with sound, before you rely on it.

## Day before
- [ ] `scripts\demo_preflight.ps1` is GO on the demo laptop; the price entry is valid (introductory price ends 2026-12-31).
- [ ] Videos recorded, copied to three places, played back once.
- [ ] Laptop updated or updates paused; charger and a spare adapter packed; HDMI or USB-C adapter tested with the room projector if you can.
- [ ] Paid-mode rehearsal done once if you want it (appendix in DEMO_SCRIPT.md); otherwise leave the paid mode alone.
- [ ] Sandbox pull request set up, or the CI segment marked "recording only".
- [ ] Remove any API key from anything you will screen-share; never show the environment-variable dialog.

## One hour before
- [ ] Charger in, sleep off, notifications off, chat apps closed.
- [ ] Docker Desktop running and idle for a few minutes (the first container start is slow).
- [ ] `scripts\demo_preflight.ps1` GO, `scripts\demo_start.ps1`, open `/demo`, click "Replay stored run" once (5 seconds) to warm everything up.
- [ ] The backup video open in a second window, paused at the start.
- [ ] Browser zoom 100 to 110 percent; window full screen; pointer visible.
- [ ] After the demo: `scripts\demo_stop.ps1`, restore the power settings.
