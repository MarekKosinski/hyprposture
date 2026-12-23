# hyprposture

A posture reminder for Hyprland. It watches you through the webcam and puts a
soft glow around the screen edges when you have been slouching for a few
seconds. The glow fades as soon as you sit up.

![The glow around the screen edges](docs/glow.png)

Everything runs locally. No image ever leaves your machine or is written to
disk.

## How it detects slouching

Most webcam posture tools track where your nose is in the camera image. That
breaks whenever you move the chair, shift sideways or nudge the camera.

hyprposture measures your head against your own shoulders instead:

| Check | What is measured | What it catches |
|---|---|---|
| `neck_drop` | Head height above the shoulder line, in shoulder widths | Rounded back, head sinking or craning forward |
| `lean_in` | Face width relative to shoulder width | Head pushed towards the screen |
| `tilt` | Angle of the shoulder line | Leaning on one elbow, slumping sideways |

Because these are ratios of your own body, they stay the same wherever you sit
in the frame and however far you are from the camera. You calibrate once in
your good posture, and each check has its own limit for how far you may drift.

The camera needs to see your head and both shoulders. A front-facing camera
cannot see forward-head posture directly; it infers it from the neck looking
shorter and the face looking bigger.

## Install

Needs a wlroots-style compositor (Hyprland, Sway, …), GTK 4 and
gtk4-layer-shell.

```sh
# Arch
sudo pacman -S gtk4 gtk4-layer-shell python-gobject python-cairo python-pipx

pipx install --system-site-packages git+https://github.com/MarekKosinski/hyprposture
```

On first start it downloads MediaPipe's pose model (about 6 MB) to
`~/.local/share/hyprposture/`.

## Use

```sh
hyprposture              # start watching
hyprposture calibrate    # sit upright, hold still ~5 s (edges glow blue)
hyprposture status       # good / slouching / away / paused …
hyprposture settings     # sliders for every limit, with live meters
hyprposture watch        # live numbers in the terminal
hyprposture stats        # time upright and slouching (--by hour|week|month|year, --window)
hyprposture doctor       # check camera, compositor, tray and install
hyprposture pause        # stop and release the webcam (e.g. for a video call)
hyprposture resume
hyprposture toggle
hyprposture quit
```

Only one program can use the webcam at a time, so pause hyprposture before a
video call.

### Tray icon

hyprposture shows a head-and-shoulders icon in any StatusNotifierItem tray
(Waybar, Quickshell, …). It is light when your posture is good, red while you
slouch, amber when it needs calibrating or has no camera, and dim when paused
or you are away.

- Left click: pause / resume
- Middle click: calibrate
- Right click: menu with today's totals, pause, calibrate, statistics, settings, quit

### Hyprland

```ini
exec-once = hyprposture
bind = SUPER SHIFT, P, exec, hyprposture toggle
bind = SUPER SHIFT, C, exec, hyprposture calibrate
```

A systemd user unit is in [`contrib/`](contrib/hyprposture.service) if you
prefer that to `exec-once`.

### Waybar

```jsonc
"custom/posture": {
  "exec": "hyprposture status --waybar",
  "return-type": "json",
  "interval": 2,
  "on-click": "hyprposture toggle",
  "on-click-right": "hyprposture calibrate"
}
```

The module's CSS class is the current state (`good`, `slouching`, `away`, `obscured`,
`paused`, `calibrating`, `uncalibrated`, `no-camera`, `stopped`).

## Statistics

hyprposture keeps a small per-day record of how long it watched you, how much
of that you were slouching, how often the warning came on and why.

- **Statistics…** in the tray menu (or `hyprposture stats --window`) opens
  charts of time upright, slouches per hour, longest run without a slouch and
  hours watched, for today hour by hour or by day, week, month or year, with
  headline figures for today, the last 7 and 30 days and all time. Hover a bar
  for the details.
- `hyprposture stats --by month` prints the same as a table; `--last N` sets
  how many rows, `--json` dumps every recorded day. `--by hour` shows today
  hour by hour.

The record lives in `~/.local/state/hyprposture/history.json`, with today's
hours next to it in `history.hours.json`. Only these totals are stored, never
images.

## Configure

`hyprposture settings` (or **Settings…** in the tray menu) opens a window with
a slider for every limit. Under each one a bar shows how far you are drifting
right now, on the same scale as the slider, so you can sit well, then badly,
and put the limit between the two. Changes apply as you drag.

The same settings live in `~/.config/hyprposture/config.toml`, which is also
re-read whenever you edit it by hand:

```toml
[camera]
device = "/dev/video0"
fps = 5                 # measurements per second

[detection]
neck_drop = 0.12        # head sinking towards the shoulders (0.12 = 12%)
lean_in = 0.15          # head moving towards the screen (0.15 = 15%)
tilt = 8                # shoulders tipping sideways, in degrees
delay = 4               # seconds of bad posture before the glow appears
release = 1             # seconds of good posture before it fades

[glow]
color = "#e6331a"
strength = 0.5          # 0..1, how visible the glow is
width = 0.06            # glow depth as a fraction of the screen height

[praise]
every = 5               # minutes; 0 turns it off
```

Praise is a notification each time you have sat well for that long without a
slouch: after 5 minutes, 10, 15 and so on. Stepping away or pausing does
not end the run; the next slouch does.

Set a check to `0` to turn it off. Your calibrated posture is stored in
`~/.local/state/hyprposture/baseline.toml`.

## Develop

```sh
uv venv --system-site-packages && uv pip install -e '.[dev]'
.venv/bin/pytest && .venv/bin/ruff check .
```

The logic is pure Python and covered by tests: `metrics.py` (geometry),
`judge.py` (thresholds and timing), `calibration.py`, `history.py`, `status.py`
and `ipc.py` (the control socket). `camera.py`, `overlay.py`, `tray.py`, `settings.py` and
`stats_window.py` are the thin I/O
around them, and `daemon.py` wires everything together on the GLib main loop.

## Credits

Inspired by [Dorso](https://github.com/tldev/dorso) for macOS and
[dorso-linux](https://github.com/Gheop/dorso-linux). hyprposture is an
independent implementation and shares no code with either. Pose estimation is
[MediaPipe Pose Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker).

MIT licensed.
