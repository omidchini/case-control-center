# Case control center: guide for AI agents

The full working knowledge of this repository: how it runs, the protocols, the limits, why things are the way they
are, and how to make a new theme. [README.md](README.md) is the short guide for people; keep both true to the
current state. Facts only: what is, and why; no history of how it got there.

## Rules for agents

- **Restart only through the scheduled task:**
  `Stop-ScheduledTask -TaskName 'Case control center'; Start-ScheduledTask -TaskName 'Case control center'`. Never
  start a second
  display or screen link by hand while the task runs: both would fight over the fans, the lights and the COM port.
- **Stop only processes you started.** The task's process tree (all `pythonw`): task → watchdog launcher → watchdog
  → display launcher → display → link launcher → screen link.
- **Commits:** with the repository's own git identity (`git config user.email`, not a work address). Push only
  when the owner asks: the repository is public.
- **Never print, log or commit a token.** The Home Assistant token lives only in the file `home.token_file` in
  `settings.json` names (default `~/.case-control-center/ha-token`), outside the repository.
- **Everything that differs between PCs and homes lives in `settings.json`**, which git ignores: sensor and fan
  names, fan curves, light layout, addresses, rooms, the token's place. `settings.example.json` shows every key, with
  this project's own PC as the example; the tests run against it (`tests\setup_tools.py`), never against
  `settings.json`. A new setting goes into both, and into Settings below.
- **Never publish built screen programs, fonts or card images** (`build\`, `card\`): they hold bitmaps made from
  Windows' fonts and Waveshare's image, which are not ours to share.
- **Never connect anything of the reset relay to a fan or JRGB header**: 12 V destroys it and the screen.
- **Bugs:** write a failing test first, fix it to green, then put the bug back on purpose to prove the test catches
  it.
- **`tools\layout.py` is the one description of the look.** The screen's shapes are recorded from it
  (`tools\screen_scene.py`); never draw a dial a second way. The one exception is the load chart: the screen paints
  and scrolls it itself from a `C` line, `layout.Canvas.chart` draws the same on the PC for previews and picture mode,
  and `tests\test_screen_scene.py` checks that both draw the same line; change both together.
- **Keep the room lights' Fury scene (`tools\scene.py`) and the screen's frame bars (`screen\dials\dials_core.c`)
  alike**: same bar kinds, timings and colour order, except that the screen has no dark bar (over the red frame it
  reads as the frame vanishing).
- **Files that change line endings:** `.gitattributes` keeps `screen/**` and `*.sh` in LF; `start.sh` must stay LF
  or the screen's shell fails.
- **Zero disk writes in normal running** is a requirement: values and check-ins pass through pipes in memory. Do
  not add a file written every second. The one exception is the line of readings every 10 s (`readings` switch),
  each value's lowest and highest since the last line, meant for tracking down sudden restarts; `live-display.log`
  pushes every line through to the disk (`DiskLog`) so the last lines before such a restart survive it.
- **No work-in-progress files** in the repository or in `logs\`: a plan file is deleted when its work is done, with
  what still matters moved into this guide.

## Repository map

| Path | What it is |
|---|---|
| `tools\watchdog.py` | Started by the task. Starts the display, restarts it when it exits or stops checking in |
| `tools\live_display.py` | The main program: reads sensors, sets fans, runs the lights, hands values to the screen link; fallback JPEG pictures |
| `tools\sensors.py` | LibreHardwareMonitor through pythonnet; the value names below and which sensor gives each, from `settings.json` |
| `tools\fans.py` | Case fan curves and steering |
| `tools\lights.py`, `tools\scene.py` | Room lights: devices and the Fury and ruby scenes |
| `tools\openrgb.py` | Client for OpenRGB's SDK server (protocol 3) |
| `tools\govee.py` | Govee bars over UDP, light by light |
| `tools\ram_effect.py` | Shows one of the RAM's own effects now, to pick by eye |
| `tools\ram.py` | Direct RAM light writer over the memory bus. Shelved: do not use; see RAM safety |
| `tools\openrgb_searches.py` | Switches off all OpenRGB device searches but the 7 needed |
| `tools\home.py`, `tools\weather.py` | Home Assistant rooms and alerts (run `home.py` to save the token); Open-Meteo weather; both in background threads |
| `tools\settings.py` | Reads sections of `settings.json` (not in git), or of the file `CASE_CONTROL_CENTER_SETTINGS` names |
| `tools\layout.py` | Draws dials and background: the look |
| `tools\screen_scene.py` | Records `layout.draw()` as shape lines for the screen; the frame-bar edges and colours |
| `tools\screen_link.py` | PC end of the screen link: COM port, logs, file transfer, values to shapes |
| `tools\screen_send.py`, `tools\screen_switch.py` | Commands to the screen through the running link; logging and pictures switches |
| `tools\screen_replay.py` | Plays recorded values into `logs\screen-values-demo.json` to test the dials |
| `tools\screen_fonts.py` | Makes LVGL bitmap fonts from Saira, Kode Mono and the icon fonts, for the text styles the scene uses |
| `fonts\` | Saira, the text font, and Kode Mono, the font of the room names and alerts, each with its licence (SIL Open Font License) |
| `tools\build_screen.py` | Tests and builds the screen programs with Zig and LVGL |
| `tools\screen.py`, `tools\send_picture.py` | Picture mode over libusb: find the screen, send a JPEG |
| `tools\make_card_image.py` | Builds the card image from Waveshare's zip in one step, checked by sha256 |
| `tools\copy_partition.py` | Copies one partition of a disk into a file, read-only, as admin (to read the card's logs) |
| `tools\install_task.ps1`, `tools\screen_driver.ps1`, `tools\list_sensors.ps1`, `tools\make_test_picture.ps1` | Setup helpers |
| `screen\case\start.sh` | Runs on the screen at power-on from the card's FAT drive: USB gadget, then caselink |
| `screen\link\caselink.c`, `link_core.c/.h`, `check_caselink.c` | The screen's link program; its testable core; a pre-flight check for new versions |
| `screen\dials\casedials.c`, `dials_core.c/.h`, `lv_conf.h`, `dial_fonts.h` | The screen's dial program; its shape reader and motion (testable on Windows); LVGL config |
| `tests\` | Python tests (`-I -m unittest discover -s tests`); the C tests run inside `build_screen.py` |
| `docs\screen-reset-relay.svg` | Reset relay wiring |

## How it runs

### Processes and pipes

1. The scheduled task 'Case control center' starts `.venv\Scripts\pythonw.exe watchdog.py` in `tools\` at every
   Windows start, before anyone signs in, and at the user's sign-in should it not be running; as that user without
   a stored password (S4U logon: everything but Windows file shares), with highest rights (admin, needed by the
   sensor library), no time limit. It runs in the background session (session 0), so it goes on through sign-ins
   and sign-outs and never shows on the desktop. On the example PC OpenRGB is a Windows service, so it runs from
   Windows start too; an OpenRGB the display starts itself before sign-in was not tried.
2. The watchdog starts the display with `--stop-with-watchdog`, its stdin and stdout as pipes. The display writes
   one newline to stdout after each sensor reading and fan setting: the check-in. A thread in the watchdog
   (`CheckIns`) notes the time of each line. No check-in for 30 s (`QUIET_LIMIT_SECONDS`, after a 60 s start grace)
   or an exit: the watchdog kills the display's process tree and starts it again after 2, 5, 15, 60, then 300 s
   while it keeps failing; 600 s of steady running resets the delays.
3. When the watchdog ends (also when the task is stopped), the display sees its stdin close, finishes its current
   step, stops the sensor thread, then parks the case fans at 70 %. That order matters: a late reading would
   otherwise put the fans back on their curve. A new display waits (up to 30 s) until the last one has ended, through
   a Windows lock only one display holds: one that opened the sensors while the last was still parking found none of
   the board's fan sensors, and the case fans stayed parked.
4. The display starts the screen link as a child with stdin as a pipe and stdout to nothing. Once a second it
   hands over one JSON line: `{"values": {...}, "home": {...} or null, "weather": [...] or null}`. A one-slot queue
   keeps only the newest line and a daemon thread writes it, so a stuck link never holds up the fans. If the link
   ends, the display starts it again within 5 s. The display holds itself in a Windows job that ends every
   program it starts as soon as the display ends, however it ends (`end_helpers_with_this_process`): a crashed
   display once left its screen link holding the COM port, so the next display's link could not reach the
   screen. OpenRGB is started to break away from the job and keeps running.
5. The screen link keeps the newest values in memory (`LiveValues`), plus the last 5 minutes and 10 seconds of CPU
   and GPU load and temperature and of what each of their bars shows (`layout.remembered`), for the chart and the
   5-minute marks (memory only, empty after a restart). While the values are fresh (5 s), it turns them into shapes
   with `screen_scene.scene()` and sends them to the screen. Fresh replayed values in
   `logs\screen-values-demo.json` take precedence (`DialFeed`).
6. The display raises itself to above-normal priority: at the task's default below-normal priority, a fully busy CPU
   starved it to pauses of up to 9 s.

### Values

`values` holds, per second (names from `tools\sensors.py`; `None` when a sensor is missing):
`cpu_temp`, `cpu_load`, `cpu_power`, `cpu_clock` (effective clock: average including sleep; the plain core clock
reads near top speed at idle because a core reports only while awake), `cpu_busiest_core`, `cpu_thread_1` to
`cpu_thread_16`, `cpu_fan`, `cpu_fan_duty`, `pump`, `gpu_temp`, `gpu_hotspot`, `gpu_load`, `gpu_power`,
`gpu_clock`, `gpu_fan`, `gpu_fan_duty`, `vram_used`, `vram_total`, `ram_used`, `ram_available`, `ram_load`,
`ram_temp` (average of the sticks), `ram_hottest_temp`, `cpu_core_voltage`, `supply_12v` and `supply_5v` (as the
board measures them), `ssd_1_temp`, `ssd_2_temp`, `system_temp`, `vrm_temp`, `chipset_temp`, `socket_temp`,
`pcie_temp`, and per case fan header `System Fan #n rpm` and `System Fan #n duty`.

`home`: `{"rooms": [[name, degrees or null], ...], "alerts": [[name, detail, "safety", "held" or "house"], ...]}`.
`weather`: `[temperature, condition, today's low, today's high]`, condition one of the keys of
`layout.WEATHER_ICONS`.

### Settings

`settings.json`, in sections (`settings.example.json` holds every key):

| Section | Keys |
|---|---|
| `sensors` | `cpu`, `gpu`, `memory`, `board`: a part of the hardware name LibreHardwareMonitor shows (`tools\list_sensors.ps1` lists them); `memory_modules`; `board_temperatures` and `ssds` by value name; `case_fans_back_to_front`: header names by position; `values`: `{value: [hardware, type, sensor]}` to replace any sensor, for parts other than AMD processors and graphics cards and Nuvoton fan chips. A part not named gives no value ("-") |
| `fans` | `steer`: false unless set; `curves`: `{value: [start, end]}` in °C |
| `lights` | `scene` (`fury` or `ruby`); `openrgb` (program path); `devices`: parts of OpenRGB device names in the room (all when missing); `ram_device`; `ram` (effect, speed, colours, or `"direct"`); `zone_sizes`; `zone_pieces`: a zone split into named pieces; `right_to_left`; `order`: the pieces through the room; `govee_bars` (address) and `govee_pieces`; `openrgb_searches` (for `tools\openrgb_searches.py`) |
| `screen` | `pictures`, `log`, `readings`: the switches `screen_switch.py` sets, each off unless true |
| `weather` | `place`, `latitude`, `longitude` |
| `home` | `url`, `token_file`, `rooms`: `{label: entity}` in order |

### Fans

- Off unless `fans.steer` is true, the curves are given and the case fans are named; until then the BIOS steers them. With
  steering on, `tools\fans.py` sets the case fans every second from the hottest of the sources in `fans.curves`,
  each with its own range; the example: GPU 45–60 °C, case air (`system_temp`) 40–48 °C, CPU 92–95 °C. From 40 % at
  the start of a range to 100 % at its end. Up by at most 5 % a second, down by 1 %. A missing temperature counts as
  70 %.
- The case fans barely change the CPU's temperature (measured: 40 % against 100 %, CPU alone at about 133 W: 90.2
  against 89.8 °C); they matter when the GPU heats the case (both at full power: CPU 95.0 against 92.1 °C, case air
  48.4 against 46.3 °C). So the CPU range is only a safety.
- On boards with a Nuvoton NCT6687D (the example's MSI B650 GAMING PLUS WIFI), the sensor library sets a fan by
  overwriting its whole BIOS curve with one value and cannot restore it; only a Windows restart reloads the BIOS
  curves. Hence steering is opt-in.
- On the example PC, radiator fans and pump stay with the BIOS. The front header carries three fans and reports one
  rpm, so two front fans can stop unnoticed. Top speeds: front about 1,810 rpm, back 1,640, centre 2,040.
- Header to position: `sensors.case_fans_back_to_front`; without it the screen shows no case fan gauges.

### Home Assistant and weather

- The token file must sit on the local disk: before sign-in, OneDrive and the like do not run, so a file they keep
  only online cannot be read.
- `tools\home.py` reads `/api/states` every 30 s with a long-lived token of a Home Assistant user without admin
  rights; stale after 300 s. Then, or when the first reading after a start fails, the rooms show "-" and the strip has an
  alert of its own, "Home Assistant not read", with the reason and the time of the last reading ("No answer since
  09:05, VPN on?": a VPN on the PC that takes the home's addresses is the usual cause). It tries again every 60 s and
  the alert goes with the first answer.
- Rooms: the entities listed under `home.rooms` in `settings.json`, in order, any number: the strip shows them in
  evenly filled pages of at most four (`ROOMS_PER_PAGE`), each room in a place of its own; every 8 s
  (`PAGE_SECONDS`) the names flip letter by letter to the next page's, like a split-flap board, and the
  temperatures count to theirs. A short last page leaves its last places blank.
- Alerts: every `binary_sensor.alert_<key>` that is `on`; its detail is the state of `sensor.alert_<key>_detail`
  ("none" means no detail). `device_class: safety` sorts first and shows in red with a siren. One that Home Assistant
  keeps on after its cause has ended says so in `sensor.alert_<key>_phase`: while that is "held", it comes after the
  ongoing ones and shows in yellow with a warning sign; without that sensor, or with any other state, it counts as
  ongoing. All others are white without an icon (`layout.ALERT_LOOKS`). The strip shows
  one open alert after each page of rooms, its name over its detail, each alert in turn (`layout.strip_turn`): 8 s
  (`PAGE_SECONDS`) a turn, of which the first 2 after rooms (`ROOMS_CLEAR_SECONDS`) and 3 after an alert
  (`ALERT_CLEAR_SECONDS`) let the last letters flip away before the next come.
  Without rooms the alerts follow each other. Home Assistant owns these entities and uses the same ones for phone notifications; the screen only reads them.
- The PC's own alerts come first: pump below 1,000 rpm, GPU hot spot at 100 °C or more (the card throttles at
  110 °C), a case fan under 200 rpm while set to 30 % or more (`layout.alarms`).
- Weather: Open-Meteo, every 15 min, stale after an hour.

## The screen

### Hardware and card

- Allwinner T113: two Cortex-A7 cores, 115,196 kB RAM in total, about 66 MB available after boot. glibc 2.23
  (hard-float), kernel 5.4.61, libjpeg 9. Screen 800 x 480, refreshed 59.1 times a second.
- Card: 4,026,531,840 bytes. Partition 1, "boot-resource", FAT16, 2 MB (about 1.9 MB free), is the only one Windows
  gives a letter; the screen mounts it read-only at `/boot-res`. The system partition is ext4 without journal or
  checksums, mounted read-only with the last partition (UDISK, 2.9 GB, ext4) as a writable overlay: everything the
  screen writes lands in UDISK under `upper/`.
- Waveshare's stock start script `/etc/init.d/qt_app` starts PCMonitor's screen program (`/data/PCMonitorLinux`)
  unless `/USBDisplyOnFlag.txt` says `true`, which no Waveshare software writes; then it runs the picture program
  `/usr/bin/showJPG` once. When `showJPG` ends it blanks the screen (`dd if=/dev/zero of=/dev/fb0`) and nothing
  restarts it. Waveshare's image written unchanged is therefore the way back to PCMonitor.
- `make_card_image.py` replaces `qt_app` (1,367 bytes at byte 243,359,744 of the image) with a script of the same
  length: first the launcher (if `/boot-res/case/start.sh` exists, run it), then always picture mode; after 5
  minutes of uptime, reboot (`reboot -f`) when available memory drops below 10 MB (checked every 5 s) or `showJPG`
  ends; in the first 5 minutes only restart `showJPG`, so a fault at start cannot loop reboots. It logs power-ons,
  ends (exit status, last output, last kernel lines, processes) and reboots to `/data/showJPG-ends.log`, and writes
  nothing on a schedule. For a newer Waveshare image: find `qt_app` (its first line `#!/bin/sh` followed by
  `START=99`) and update `OFFSET`, `LENGTH` and the sha256 values in the script.
- Waveshare offers three 5-inch images: Windows PCMonitor V2.22 (screens without a V2 label), V2.25 (labelled V2)
  and AIDA64-compatible. The AIDA64 one contains `showJPG` and the picture driver setup, and also starts PCMonitor by
  default. The card this screen shipped with, most likely the V2.25 image, had no `showJPG` at all.
- The builder reproduces the card image bit for bit from Waveshare's zip, checked against a pinned sha256. `card\`
  keeps only the zip (served from a Google Drive link, so kept rather than fetched again); the card's `case` folder
  comes from `build_screen.py`, the programs sent over the link from `build\`.
- To read the card's logs on the PC: card in the reader, find the 4,026,531,840-byte disk (`Get-Disk`) and partition
  6's offset and size (`Get-Partition -DiskNumber <n> -PartitionNumber 6`), copy it with
  `tools\copy_partition.py <disk> <offset> <size> <file>` as admin, open `upper\data\` in the copy with 7-Zip. Choose
  "Continue without scanning" if Windows offers to fix the card. Usually unnecessary: `screen_send.py read` fetches
  files over the link.
- Writing cards: Raspberry Pi Imager and diskpart fail on these cards with "Incorrect function"; after SD Card
  Formatter, Win32DiskImager writes and verifies at once.

### Start-up on the screen

1. `start.sh` (from `/boot-res/case`, never updated over the link: the fixed starting point) stops adb, loads the
   picture function module `f_udisp_drv.ko`, and builds one USB gadget through configfs with two functions: the
   picture function and an ACM serial port. It keeps the product id 303a:2986 and the name
   `t113udisp1_R800x480_Ejpg5_Ergb16_Ergb32`, so Windows finds the picture part as before, plus a COM port. Any
   failure undoes the gadget and the stock script sets up picture mode alone. Steps go to `/data/case/setup.log`.
2. It starts `caselink` from `/data/case/run` if an updated version is there, else from `/boot-res/case`. Each
   start counts in `/data/case/run/tries`; caselink clears it when the PC first speaks. After 3 starts that never
   heard from the PC, start.sh goes back to the card's own copy.
3. On Windows, `tools\screen_driver.ps1` (admin, once per USB port) gives the picture interface (`MI_00`) a device
   interface GUID, so libusb can open it next to the COM port.

### The link protocol

Serial lines, text. Screen to PC: kind, tab, seconds since power-on, tab, text. The PC prefixes its own time and
writes them to `logs\screen.log`.

| Screen to PC | Meaning |
|---|---|
| `HELLO` | at start: version, logging state |
| `STATE` | after each command: logging on or off, restarts, forgets |
| `MEM` | every 10 s (logging on): total, available, free, cached, slab, shared memory (kB), showJPG's and caselink's memory, each core's load, the dial program's memory, shapes dropped |
| `KMSG` | each kernel log line (logging on), except the video decoder's clock line |
| `PROC` | showJPG started, gone, paused, resumed |
| `DROP` | lines lost because the PC did not read in time |
| `PONG`, `PUT`, `FILE`, `OUT`, `RUN` | answers to PING, PUT, READ, RUN |
| `DIALS` | the dial program's own output, its starts and ends |

| PC to screen | Meaning |
|---|---|
| `LOG on\|off` | detailed logging, kept on the card |
| `PING` | answer with PONG |
| `PUT <name> <bytes> <sha256>`, `DATA <base64>`..., `END` | store a new program version in `/data/case/run` (at most 4 MB), used from the next start |
| `READ <path>` | send a file back as `FILE begin`, `FILE data <base64>`..., `FILE end <path> <sha256>` |
| `RUN <command>` | run a shell command, output as `OUT` lines, stopped after 20 s |
| `RESTART`, `FORGET` | restart caselink (start.sh starts it again); delete all updated versions |
| `DIALS on\|off` | start or stop `/data/case/run/casedials`, kept on the card; restarted when it ends |
| `SHOW <shape>` | one shape line for the dial program; `SHOW FRAME` ends a set |

- Writes to the serial port never block: lines wait in a 64 KB queue and are dropped, and counted, when it is full.
  Each logged line is also kept on the card.
- The PC opens the COM port with a 1 MB receive buffer: Windows' small default buffer garbled long file
  transfers.
- `tools\screen_send.py` does not open the port: it queues a request in `logs\screen-outbox`, which the running link
  sends within a second. Files sent back land in `logs\screen-files`, checked by sha256.
- The detailed logs (`MEM`, `KMSG`, the PC's readings and timings lines and picture log) are off unless
  `"screen": {"log": true}` is in `settings.json`; `screen_switch.py` edits that, the link sends it within 2 s.
  `"screen": {"readings": true}` keeps the PC's readings and timings lines alone, with the detailed logs off.

### The dial program and its shapes

`casedials` draws on `/dev/fb0` with LVGL 9.6 above the picture program's layer, blended by alpha. It reads shape
lines on stdin and draws a set at each `FRAME`. Until the first frame, and again after 10 s without one
(`STALE_MS`), it shows the background with "waiting for the PC". When it ends, the framebuffer turns transparent
and the picture program's layer shows. Every 60 s it reports frames per second, its share of one core, its memory,
shape count, the charts' share of one core, its slowest drawing, how many drawings took longer than one of the
panel's frames (the panel refreshes 59.1 times a second, by its display driver's own status; the dial program draws
at most about 61) and how many redrew the whole screen.

Shape lines (numbers in screen pixels, colours `rrggbbaa`, fills 0–1 or `-` when unknown, stops
`position:rrggbb,...`), defined in `tools\screen_scene.py`:

| Line | Shape |
|---|---|
| `T x y size weight anchor colour text` | text, possibly empty; size and weight must be among the fonts built. In the weight `Flap` (`layout.SPLIT_FLAP`, Kode Mono, a monospace font, with capitals as tall as Saira's) a changed text flips letter by letter (`flip_text`) |
| `B left top right bottom radius colour` | box or dot |
| `M x y radius width start sweep fill track-colour stops` | ring meter |
| `R left top right bottom fill track-colour stops upright` | bar |
| `L colour width x y x y ...` | line, at most 16 points per line (long lines come in pieces) |
| `P colour x y x y ...` | filled polygon (the fan speed arrows) |
| `G colour milliseconds height` | the side glow pulsing above the panels |
| `F side x y x y opacity stops` | one straight frame edge; side 0–3 clockwise from the top; the screen runs the Fury bars along it |
| `C fill-colour line-colour fade window step age corners values` | load chart: a polygon outline (`x,y,...`), values 0–100 per `step` seconds oldest first (`-` unknown), the newest step's middle `age` seconds ago; the screen draws a smooth line through them that never overshoots, scrolls it at the outline's width per `window` seconds and fades it out over `fade` pixels towards both ends |

Limits (`screen\dials\casedials.c`, `dials_core.h`): 320 shapes per frame (the current look uses about 225 with eight rooms), 4
gradient stops, 16 points, 64 chart values, 160 bytes of text, 640 bytes per line (634 for the shape itself, after
caselink's `SHOW `; `tests\test_screen_scene.py` checks every line).

Motion: meters, bars, polygons and the places of texts chase their newest value through two critically damped springs in a row, so
each move starts and ends gently, takes about 1.2 s, keeps its speed when a new value comes mid-move and never
overshoots. Settled shapes are not redrawn; a gliding text moves only when it reaches another whole pixel. Tried and dropped: steady moves of 1.1 times the gap between values (turns
looked like a bounce) and a curve through the values (smooth turns, but about 1 s more lag). A text whose only
change is its number counts to the new one with the same springs (`counts_between`, `write_number`), so a number
keeps pace with its meter. A split-flap text (the rooms' names and the alerts) flips: each letter steps through `FLAPS` (space, A to
Z, 0 to 9) every 45 ms until it shows the new one, the letters starting 35 ms apart (`FLAP_MS`, `FLAP_STAGGER_MS` in
`dials_core.h`); a flip cut short by a newer text goes on from what it shows. Any other change (the clock's minute,
an alert's icon) fades the old text out as the new one fades in over 0.5 s, in place (`swaps_softly`,
`SWAP_MS`). After a fresh start (the first frame, or the first
after "waiting for the PC"), meters and bars sweep to full for 1 s and glide back to their values (`fill_target`).

Chart (`draw_chart` in `dials_core.c`): each chart is an image of its own, painted again whenever it has scrolled on
half a pixel or new values came; only its rows from the line's highest point down are redrawn on the screen. Below
the line every pixel of a column has the same colour, so it is worked out once per column; the full calculation runs
only near the line and at the panel's edges. Worked out for every pixel, painting took 16 % of one core and held the
screen at 48 to 52 frames a second; at every quarter pixel with the whole panel redrawn, at 41.

Frame bars (`dials_core.c`, `casedials.c`): on one side of all three panels at a time, panel after panel, in a
random direction, each bar in the next colour of the `F` line's stops (bright red, warm white; no dark bar, which
over the red frame read as the frame vanishing). A bar either fills an edge from one end over 1.5 s, holds 0.3 s
and cuts off in 0.08 s, or sits on about half of it for 2 s with its inner edge creeping; each fades in over 0.6 s.
A new wave every 1.15 to 3.25 s, panels 0.5 to 1.5 s apart.

Fonts: `screen_fonts.py` makes LVGL bitmap fonts from Saira (`fonts\Saira.ttf`, variable weights by name, such as
`Regular`, `SemiBold`, `Bold`), Kode Mono for the split-flap style (`fonts\KodeMono.ttf`, its default Regular) and
the icon fonts `Icons` (Segoe Icons) and `Symbols` (Segoe UI Symbol), for exactly the text styles and icon
characters that its sample scenes use (`sample_scenes()`, `layout.ICON_CHARACTERS`). A new size, weight or icon
needs a rebuild of `casedials`. Saira and Kode Mono are under the SIL Open Font License (`fonts\Saira-OFL.txt`,
`fonts\KodeMono-OFL.txt`) and are shared here; the icon fonts are Microsoft's, so the built fonts are not ours to
publish.

Cost, measured on the screen with live values, full 5-minute charts, marks, counting numbers and frame bars: 54 to
60 frames a second at 43 to 70 % of one core, depending on how much the values move; the charts' painting 1 to 3 %
of it; without any chart: 61 at 33 to 35 %. With flipping room names: 55.9 to 58.6 at 54 to 64 % in the first
minutes, against 53.8 to 55.5 at 64 to 70 % with the whole row sliding just before (values moved differently, so
not a fair comparison). LVGL keeps at most 32 changed areas per drawing and redraws the whole screen beyond that:
16 texts sliding one by one pushed it there 306 to 366 times a minute and held the screen at 50 to 52 frames. Raising that limit to
128 cut whole-screen redraws to 1 a minute but gained no frames, since many small areas cost as much. Waiting for
the panel's refresh before each frame (`LV_LINUX_FBDEV_VSYNC`) was tried: the minute reports could not tell its cost
apart from changes in how much the values move (56.5 to 56.8 frames a second at 65 to 66 % with it, 54.9 to 56.1 at
65 to 70 % without it five minutes later), so it stays off. The backdrop
is kept in the screen's own 4 bytes a pixel, so redrawing it is a plain copy (from 3 bytes a pixel it was converted
pixel by pixel: about 4 % of one core more). The dial program holds about 6.3 MB and stays flat. Budget: all our
programs together at most about 29 MB, flat.

### The stock picture program and its leak

`showJPG` leaks memory while pictures come slowly or not at all: about 0.47 MB a minute with no pictures, 28.5 kB a
second at one picture a second (the kernel's out-of-memory killer ended it at 65,684 kB). At 20 pictures a second
it stayed flat at 3,788 kB for 81 minutes. Most likely the leak sits in creating and destroying the hardware JPEG
decoder per picture, as the driver author's public demo does. Paused with SIGSTOP it stays flat, so caselink pauses
it while the dial program runs and resumes it whenever the dial program is not running. A restarted `showJPG`
sometimes never shows a picture again without ending, which no check catches; a power cut helps then. The README's
section on the black, white or frozen screen tells the same for people searching for the fault.

### Picture mode (fallback)

With `"screen": {"pictures": true}` the display also sends the dials as JPEG pictures over libusb, shown by
`showJPG` under the dial program's layer. One picture is one USB bulk write: a 16-byte header, then the JPEG.
Header, little-endian: CRC-16/MODBUS of the JPEG (2 bytes), type 3 = JPEG (1), command 0 (1), x, y, width, height
(2 each), then 4 bytes with the frame number (0–1023) in the low 10 bits and the JPEG length in the upper 22. A
USB packet shorter than 512 bytes ends a picture, so a JPEG ending exactly on a packet boundary gets one padding
byte. Source: `f_udisp.c` in chuanjinpang/t113_usb_display_kernel_driver_module (GPL-2.0). The driver queues up to
three pictures and silently drops new ones when `showJPG` stops reading, so the PC never sees an error. About 120
pictures a second froze the screen until it lost power; the display refuses more than 30 (`MAX_FPS`). The picture
link cannot carry data back: the driver's return direction is switched off.

### Power and the optional reset relay

The screen hangs off the chipset's USB controller (port 15), together with the desk camera, the headset, the
Bluetooth adapter and the board's light controller. That controller switches port power only all together, and
turning it off in Windows did not cut the screen's power. Hence the optional relay on the screen's 5 V wire, driven
by the case's reset button, which then no longer resets the PC (wiring in `docs\screen-reset-relay.svg`, steps in the
README). It was needed in picture mode; with the own dials the screen has not frozen. Holding the button about 3 s
cuts the power; the screen is back with dials about 15 s after release. A short between the relay's DC+ and DC–
drops the screen and the board's Bluetooth until the next Windows restart.

## Room lights

### Devices and light map

Where the lights sit is `settings.json`'s `lights`; the example describes this project's own room:

- Through [OpenRGB](https://openrgb.org) 1.1's SDK server, port 6742 (`tools\openrgb.py`, protocol 3): case lights
  on the board's two addressable headers, the RAM, the GPU, keyboard, mouse, headset and the Razer Leviathan V2 X
  soundbar. The display starts OpenRGB minimised with the server on when it is not running.
- JRAINBOW1: one chain of 30 lights, the bar inside the case along its right edge, bottom to top; fans, pump and
  hub on it show the same.
- JRAINBOW2: one chain of 91: case top 1–28 left to right, case bottom 29–56 right to left (a cable without lights
  between them), monitor top bar 57–91 right to left. The display sets the zone sizes itself, from `zone_sizes`
  and `zone_pieces`.
- The board's two 12 V JRGB headers (one colour each) are empty and must stay so.
- Govee H6046 desk bars: 20 lights, 1–10 left of the monitor, 11–20 right of it, each from the monitor outwards.
  Sent directly in Govee's streaming mode over UDP port 4003 (`tools\govee.py`), one way: replies from their network
  do not reach the PC, which is also why OpenRGB cannot drive them light by light. Their own brightness is set to 8
  of 100.
- The soundbar drops out of OpenRGB's device list now and then and comes back by itself; the lights take it back
  when OpenRGB reports a changed list. After a Windows reinstall it ignored OpenRGB until its lighting mode was
  switched once on the soundbar itself.
- The scene sees the room as pieces in the order of `lights.order`, each one or more rows of neighbouring lights from left
  to right or bottom to top. That order follows where the pieces sit; it was not checked by eye. A zone with a key
  grid of several rows (only the keyboard: 6 rows by 23 places, 138 lights) gives its rows, read from OpenRGB's grid,
  and each bar runs along one of them at random; a bar along the 138 lights in their numbered order covered 3 to 4
  rows at once.

### Scenes

- **Fury** (default, `scene.FuryScene`) copies the Kingston Fury RAM's own effect, worked out frame by frame from a
  video: on a base red (60, 1, 0), bars that fill a piece from one end over 1.5 s and cut off, or sit on about half
  of it for 2 s; each bar in the next of full red (255, 2, 0), warm white (255, 150, 60) and dark (5, 0, 0). Like
  the RAM's four sticks one after another, each bar runs through the room's pieces in turn, 0.2 to 0.6 s apart; a
  new one every 2 to 4 s. The Govee bars go only half way from the base to a bar's colour: at full reach they
  outshone the room. The base sits between dark and full red as on the RAM.
- **Ruby** (`scene.RubyScene`): every light deep red (25, 1, 0); pairs of neighbours briefly rising to full red and
  single lights dimming to (5, 0, 0) for 0.6–1.75 s; about 1.5 lights a second flashing warm white like a star.
- LED colour is not screen colour: LEDs show low levels far brighter than a screen, and the little green and blue
  that make ruby on a screen turn LEDs pink; at half brightness 2 to 8 of 255 green looked orange. The eye sees LED
  power unevenly (CIE lightness: 2 % looks 16 % as bright, a tenth 38 %, 30 % 62 %, half 76 %). Pick LED colours by
  eye on the LEDs.

### RAM

- Kingston Fury, 4 sticks of 12 lights at bus addresses 0x60–0x63. They run one of their own effects, which OpenRGB
  sets once each time the lights connect: `"lights": {"ram": {"effect": "Fury", "speed": 100, "colours": [...]}}` in
  `settings.json`. On Fury, 255 is the slowest speed and 0 the fastest; the effect's last colour is its background
  (OpenRGB's `RGBController_KingstonFuryDRAM.cpp`). `tools\ram_effect.py` lists the 19 effects and shows one until
  the lights next connect.
- `tests\test_ram_effect.py` checks effects against OpenRGB's own description of the sticks, recorded in
  `tests\kingston_fury_openrgb.bin`, which git ignores (recorded from a device, not written by hand). Without it
  those tests are skipped; record it with OpenRGB running: `tools\ram_effect.py --record
  tests\kingston_fury_openrgb.bin`. A new recording differs where the sticks' current effect is stored; the tests
  pass with any recording of Kingston Fury sticks.
- Why an effect and not the scene: OpenRGB's driver waits 10 ms after every changed colour byte, so the RAM would
  move about 4 times a second while the room moves 20.

### RAM safety

[OpenRGB issue 4934](https://gitlab.com/CalcProgrammer1/OpenRGB/-/issues/4934) collects reports of DDR5 settings
chips (SPD: the data the PC reads at every start to run the RAM) going corrupt while RGB programs ran; similar
reports exist for Corsair iCUE and ASUS Aura. First sign: OpenRGB no longer finds the RAM after a restart (logged as
"OpenRGB did not find the RAM"); worst case a PC that will not start until the sticks' data is rewritten. Suspected
causes: device searches writing where other chips sit, programs using the bus at once without the shared lock, bugs.

| What touches the RAM's bus | Risk (judged from the sources, medium confidence) |
|---|---|
| BIOS reading the settings chips at start | negligible, the reference |
| LibreHardwareMonitor reading RAM temperature every second | very low: reads only, switches pages inside the shared lock |
| OpenRGB's Kingston search at each OpenRGB start | very low to low: reads maker and model, then talks only to the light controllers |
| OpenRGB's other device searches | low to medium: switched off but those in `lights.openrgb_searches`, on the example PC 7 of 1,924 (RAM, GPU, "MSI Mystic Light Common", keyboard, mouse, "HID LampArray Device", soundbar) |
| The direct writer `tools\ram.py` | cannot reach settings or power chips on the sticks it was built for; unknown wear on the light controllers at about 800 writes a second. Shelved: do not use |

- `tools\openrgb_searches.py` switches the searches. Back up `%APPDATA%\OpenRGB\OpenRGB.json` first; restore it
  with OpenRGB closed.
- The direct writer writes only setup and colour bytes to 0x60–0x63, never 0x50–0x57 (settings chips) or 0x48–0x4F
  (power chips), never reads or searches, only inside the shared bus lock, only through the reviewed `PawnIOLib.dll`
  (PawnIO 2.2.0) and OpenRGB's `SmbusPIIX4.bin`, pinned by fingerprint. Its proofs: `tests\test_ram.py` (all 16.7
  million address, register and value combinations), `tests\test_ram_driver_and_lock.py`, `tests\break_ram.py` (39
  deliberate breaks, each caught), `tests\dry_run_ram.py`.
- **Do not use the direct writer.** It exists because OpenRGB moves the RAM only about 4 times a second, and was
  shelved once the RAM's own effect looked smooth: a write to the wrong address on the memory bus can corrupt the
  settings chips the PC needs to start, the wear of 800 writes a second on the light controllers is unknown, and its
  checks hold only for Kingston Fury DDR5 sticks at 0x60–0x63 on an AMD chipset bus, the PawnIO and OpenRGB versions
  pinned above. No setting turns it on by mistake: `"ram": "direct"` has to be written by hand.
- Never run SignalRGB alongside: it drives the same lights.

## Measurements to compare against

| What | Value |
|---|---|
| Display's CPU use | about 0.8 % of the whole CPU (12 % of one of 16 threads); OpenRGB about 1 % |
| Display's memory | about 74 MB |
| Disk writes in normal running | none (display: about 85 KB a minute, all to pipes); with `readings` on, a line of about 570 bytes every 10 s and one of about 200 bytes a minute, about 5.2 MB a day; the log's four files of 5 MB keep about four days |
| Screen link to screen | about 600 KB a minute of shapes |
| Sensor reading | 36–48 ms usually; some hours 144–211 ms, single readings up to 1 s, cause unchecked |
| GPU at full load | at its power limit of about 375 W, about 58 °C main sensor, 85 °C hot spot |
| Board sensor "PCIe x1" | 78–80 °C at idle with nothing nearby that warm: a phantom reading, kept off the screen |
| A killed display back | within 7 s |

## Design decisions and their reasons

- **The screen draws, the PC describes.** Pictures once a second jumped; the screen's own LVGL program glides at
  55+ frames a second. The PC keeps the look in `layout.py`, so a theme is a Python change and a task restart.
- **Stock picture program paused, not removed:** it is the fallback and the screen's way back if our programs fail.
- **No disk writes:** pipes in memory instead of files replaced every second; the screen's card no longer writes a
  memory line each minute; detailed logs off by default.
- **Chart in memory only**, empty after a restart: a saved copy would mean regular disk writes.
- **Top strip:** clock left, rooms in pages of four that flip like a split-flap board every 8 s, weather as an icon
  with today's high and low. Open alerts come in between the pages, one at a time, safety alerts first.
  Red only for a safety alert that lasts, so red always means act now; a held one stays yellow, minor ones white.
  Pages, so every room stays reachable without crowding the strip. Flipping rather than sliding: a slide of the whole row stalled visibly
  whenever the screen fell behind (with busy values 8 to 13 % of its drawings came late), because the whole strip
  moved at once; a flip changes a few letters at a time in places that stay put, so a late drawing barely shows.
- **CPU panel:** RAM in GB in place of a "busiest core" row, so CPU and GPU panels match (RAM against VRAM). The 16
  thread bars in the bottom panel show per-thread load, on the fans' 0–100 % scale with the same grid.
- **Load chart:** behind the whole CPU and GPU panels, 100 % at the panel's top, faint light gold: a low strip read
  as 25 % while the CPU was at 95 %. The last 5 minutes in 5-second averages, scrolling steadily (about 1.3 pixels a
  second) and fading out towards both ends; the screen paints it, because a chart redrawn by the PC moved in a jump
  every second.
- **5-minute marks:** small arrows at the lowest (grey), average (gold) and highest (white) value of the chart's 5
  minutes: outside the temperature ring and inside the load ring, so the two rings sit side by side with nothing
  between them, and under each CPU and GPU bar; average rather than median, as the chart shows averages too. A mark
  on one of the scale's ticks takes the tick as its shaft.
- **Font:** Saira, a free font in the squared style of AMD's Radeon lettering, shareable unlike Bahnschrift. Its
  digits already take one cell each (`layout.advance`), so numbers hold still without a monospace font. The room
  names and alerts are in Kode Mono, a free monospace font of the same squared look: a split-flap board needs every
  letter in one cell, and Saira's letters in cells as wide as a W looked spaced out (LIVING 66 pixels wide against 35).
- **Colours:** use (load, clock, memory, fans, threads) runs dark gold to near white; heat (temperatures, power)
  gold to red, each thermometer reaching red at its own part's limit. Thermometer bulbs are gold, the colour of the
  tube's bottom, and drawn after the tube, so the tube's rounded end leaves no dark notch.
- **Screen reds lean orange** (frame 245, 44, 22): with as much blue as green they looked ruby to burgundy next to
  the case's pure red LEDs.
- **Frame bars only**, no embers or short flashes; both directions; fading in; 30 % less often than first built:
  calmer.
- **Fans:** the BIOS could follow only one sensor and never sees the GPU, hence the PC's own steering.
- **No own picture program:** the stock `showJPG`, paused while the dials run, is enough as fallback; replacing it
  was not needed.
- **Own link protocol:** PCMonitor's screen program (Qt5, `QSerialPort` on `/dev/ttyGS0`) speaks a closed protocol,
  so the link is our own text protocol on the same kind of USB serial port.

## Making a theme with AI

A theme changes how the dials, the screen's frame light and the room lights look. Most of it is Python constants
and needs only a task restart.

### Where each part of the look lives

| Part | Where | Needs |
|---|---|---|
| Panel shapes, positions, dot grid, side glow (the still background) | `layout.backdrop()`, `PANELS`, `BIG_CUT`, `SMALL_CUT`, `DOT_SPACING`, `BACKGROUND`, `GLOW`, `DOTS`, `FRAME`, `ACCENT`, `PANEL_TOP`, `PANEL_BOTTOM` in `tools\layout.py` | build, `put build\backdrop.rgb`, dials off and on |
| Text colours, track colours, alert red and yellow | `WHITE`, `GREY`, `TRACK`, `LINE`, `MINOR_TICK`, `ONGOING`, `HELD` in `tools\layout.py` | restart |
| Gradients of meters and bars | `HEAT` (temperatures, power) and `USE` (load, clock, memory, fans, threads) in `tools\layout.py`, 4 stops each | restart |
| Chart | `CHART_SECONDS`, `CHART_STEP_SECONDS`, `CHART_INSET`, `CHART_FADE`, `CHART_FILL`, `CHART_LINE` | restart |
| 5-minute marks | `MARK_COLOURS`, `MARK_LENGTH`, `MARK_WIDTH` | restart |
| Room pages and alert turns | `ROOMS_PER_PAGE`, `PAGE_SECONDS`, `ROOMS_CLEAR_SECONDS`, `ALERT_CLEAR_SECONDS` in `tools\layout.py`; the flip's `FLAPS`, `FLAP_MS`, `FLAP_STAGGER_MS` in `dials_core.h` (`FLAPS` and `SPLIT_FLAP` also in `layout.py`: a test keeps them equal) | restart; for the flip build, put, dials off and on |
| Start-up sweep, text fades | `SWEEP_MS` in `dials_core.h`, `SWAP_MS` in `casedials.c` | build, put, dials off and on |
| Icons | `ROW_ICONS`, `WEATHER_ICONS`, `ICON_CHARACTERS` | rebuild `casedials` (new glyphs become font characters) |
| Text sizes and weights | the `canvas.text(...)` calls | rebuild `casedials` if a new size or weight appears |
| Frame light colours and strength | `FURY_COLOURS`, `FURY_OPACITY` in `tools\screen_scene.py` | restart |
| Frame light timing and thickness | `EDGE_CORE`, `EDGE_HALO`, `HALO_SHARE`, `CASCADE_*`, `BAR_FADE_IN_S`, `PANEL_*` in `screen\dials\casedials.c`; `FURY_*`, `BLOCK_*`, `FILL_SHARE` in `screen\dials\dials_core.c` | build, `put build\casedials`, dials off and on |
| Glide speed | `GLIDE_RATE` in `casedials.c` | build, put, dials off and on |
| Room light colours and motion | `FURY_BASE`, `FURY_COLOURS`, `FURY_*`, `BLOCK_*`, `CASCADE_SECONDS`, `PIECE_DELAY_SECONDS` in `tools\scene.py`; RAM colours in `settings.json` | restart |

### Steps

1. Change the constants. Keep the dark-background, bright-value contrast: the screen sits in a lit case and is
   read from a chair.
2. Draw a preview on the PC, from `tools\`:

   ```python
   import datetime, layout, screen_fonts, screen_scene
   values, now = screen_fonts.calm_values(), datetime.datetime.now()
   picture = layout.backdrop().convert("RGBA")
   picture.alpha_composite(layout.draw(values, [], None, None, now))
   picture.save("../logs/preview.png")
   print(len(screen_scene.scene(values, [], None, None, now)), "shapes of 320")
   ```

   For a busy moment use `values | {"pump": 0, "gpu_hotspot": 110}`; for the top strip pass a `home` and `weather`
   like those in `screen_fonts.sample_scenes()`.
3. Run the tests: `.venv\Scripts\python -I -m unittest discover -s tests`. `tests\test_screen_scene.py` checks the
   shapes, among them the thermometer order and colours.
4. If text styles, icons or the background changed: `tools\build_screen.py`, then send and restart as in the table.
5. Restart the task and judge on the real screen: its panel shifts colours (photos show white as light blue), so
   decide by eye, not from the preview alone.
6. For the room lights, look at the LEDs themselves, at night too.

### Limits a theme must keep

- At most 320 shapes per frame and 4 gradient stops per meter or bar.
- Only fonts made from Saira, Kode Mono and the two icon fonts; every icon character must be in `layout.ICON_CHARACTERS`.
- The screen's two cores also run the link: leave headroom (today the dial program uses 43 to 70 % of one core) and
  keep its memory flat.
- The still background is one 800 x 480 RGB picture (`build\backdrop.rgb`); anything moving must be a shape.
- Room lights: nothing that makes every light change at once many times a second (reads as pulsing); a light scene
  runs 20 steps a second.

### Prompt for an AI

> Read AGENTS.md, then tools\layout.py, tools\screen_scene.py and tools\scene.py. Make a theme called <name>:
> <colours, mood, references>. Change only constants unless a shape must move. Draw the preview, count the shapes,
> run the tests, and tell me which steps of "Where each part of the look lives" are needed to put it on the screen.

