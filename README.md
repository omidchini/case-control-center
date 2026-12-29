# Case control center

Smooth, animated sensor panel for Waveshare's 5-inch USB case screen (800 x 480), replacing the stock PCMonitor and
AIDA64 software, plus case fan steering and one light show for the whole room, for a Windows PC. Not affiliated with
Waveshare.

- **Smooth dials, drawn by the screen itself:** the screen runs its own [LVGL](https://lvgl.io) program at about 55
  frames a second, glides every needle and bar, counts every number along and scrolls a 5-minute load chart; the PC
  sends only the values, once a second. No choppy pictures,
  and none of the stock screen's black or white screens after a few hours (see the section on that fault).
- **Works with what you have:** every sensor through
  [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor); case strips, GPU, RAM,
  keyboard, mouse, headset and soundbar through [OpenRGB](https://openrgb.org); Govee light bars with LAN control,
  light by light; room temperatures and alerts from [Home Assistant](https://www.home-assistant.io); the weather from
  [Open-Meteo](https://open-meteo.com).
- **One light show for the room:** bars sweep through the case, the desk devices and the screen's own frame in turn,
  copied from Kingston Fury RAM's own effect; or a calm ruby glow.
- **Fans that see the GPU** (optional): the case fans follow the hottest of CPU, GPU and case air, every second; a
  BIOS fan curve never sees the GPU.
- **Your PC, your look:** everything PC-specific lives in one settings file, and AGENTS.md shows how to make your own
  theme with AI.
- **Looks after itself:** a watchdog restarts what stops, nothing is written to disk in normal running, and logs hold
  only events, warnings and errors, unless you switch on a line of readings every 10 seconds to track down sudden
  restarts.

For AI agents, and for anyone who wants every detail (protocols, limits, design reasons, making your own theme
with AI): [AGENTS.md](AGENTS.md).

## How it fits together

```mermaid
flowchart LR
  subgraph PC["Windows PC"]
    task["Scheduled task 'Case control center'<br/>at Windows start, admin"] --> watchdog["watchdog.py<br/>restarts the display"]
    watchdog -->|starts| display["live_display.py"]
    display -.->|check-in line| watchdog
    sensors["LibreHardwareMonitor<br/>sensors.py"] --> display
    home["Home Assistant<br/>home.py, every 30 s"] --> display
    weather["Open-Meteo<br/>weather.py, every 15 min"] --> display
    display -->|every second| fans["Case fans<br/>fans.py"]
    display --> lights["Room lights<br/>lights.py, scene.py"]
    lights -->|"SDK, port 6742"| openrgb["OpenRGB<br/>case, GPU, RAM, desk devices"]
    lights -->|"UDP 4003"| govee["Govee desk bars"]
    display -->|"values, once a second"| link["screen_link.py<br/>values to shapes"]
  end
  subgraph SCREEN["Case screen: small Linux computer"]
    caselink["caselink"] --> casedials["casedials<br/>draws the dials"]
    caselink -.->|"paused while the dials run"| showjpg["showJPG<br/>stock picture program"]
  end
  link <-->|"USB serial: shapes in, logs out"| caselink
```

The screen is a small Linux computer (Allwinner T113) that starts from its microSD card. A built card image starts
the screen link program `caselink`, which talks to the PC over a USB serial port and runs the dial program
`casedials`. The PC turns the values into a list of shapes (text, rings, bars) with `tools\layout.py`, the one
place where the look is defined; the screen draws them with LVGL and glides each meter to its new value.
The load chart is the one shape the screen paints itself, so it can scroll smoothly between the PC's values.

## What you need

- The Waveshare 5inch USB Monitor and a USB card reader. The screen's own 4 GB card is the right size
  (4,026,531,840 bytes at least).
- Waveshare's card image zip "5inch-USB-Monitor-AIDA64" from the [Waveshare wiki](https://www.waveshare.com/wiki/5inch-USB-Monitor)
  (under "AIDA64-Compatible-TF Card Image File"): it has the USB picture mode this project builds on.
- SD Card Formatter 5.0.4 and Win32DiskImager 1.0.0, in `card\tools` or installed:

  ```powershell
  winget install --id SDAssociation.SDMemoryCardFormatter -e
  winget install --id Win32diskimager.win32diskimager -e
  ```

- Python 3.12, [OpenRGB](https://openrgb.org) 1.1 (`winget install --id OpenRGB.OpenRGB -e`), the PawnIO driver
  (`winget install --id namazso.PawnIO -e`) and
  [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) 0.9.6.
- To build the screen programs: Zig 0.17.1 and LVGL 9.6.0 in `toolchain\` (download links and checksums at the top
  of `tools\build_screen.py`).
- Optional, for the reset button: a 5 V one-channel relay board (see Optional: reset button for the screen).

`card\`, `sensors\`, `toolchain\`, `build\`, `logs\` and `settings.json` stay out of git. Everything the screen runs
is built from Waveshare's zip and this repository, so `card\` keeps only the zip. Keep a copy of it elsewhere: it is
served from a Google Drive link that may not last.

## Set up from scratch

All commands run in PowerShell in the repository folder.

### 1. Python

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

### 2. The card

1. **Put Waveshare's zip into `card\`** and build the image, about a minute. It ends with "matches the expected
   image": the result is bit for bit the image the screen runs. Any other ending means do not use it.

   ```powershell
   .venv\Scripts\python tools\make_card_image.py card\5inch-USB-Monitor-AIDA64.zip card\case-control-center.img
   ```

2. **Format the card** in SD Card Formatter: pick the card, Quick format, Format.
3. **Write the card** in Win32DiskImager: Image File = `card\case-control-center.img`, Device = the card, Write,
   then Verify Only. Click Cancel on any Windows "You need to format the disk" prompt.
4. **Build the screen programs** and copy the folder `build\boot-res\case` onto the card's small drive (the only one
   Windows gives a letter):

   ```powershell
   .venv\Scripts\python tools\build_screen.py
   ```

5. **Card into the screen**, then unplug and replug the screen's USB cable.

### 3. The PC

1. **Settings:** copy `settings.example.json` to `settings.json`. It describes the PC this project was built on;
   change what differs on yours. Every key is listed in AGENTS.md, Settings.
   - `sensors`: your parts' names as LibreHardwareMonitor shows them. List them as admin with
     `powershell -ExecutionPolicy Bypass -File tools\list_sensors.ps1`. A part you leave out shows "-".
   - `fans`: case fan steering stays off unless `"steer": true`. Read Safety notes first: on some boards it
     overwrites the BIOS fan curves until Windows restarts.
   - `lights`: which OpenRGB devices are in the room, the order of the lights through it, the Govee bars' address
     ("LAN Control" on in the Govee Home app) and the RAM's effect. Leave the section out to have no room lights.
   - `weather`: place name and coordinates (weather from [Open-Meteo](https://open-meteo.com), free, no account).
   - `home`: Home Assistant's address and the room sensors, in the order shown; more than four take turns in pages
     that flip over, letter by letter, every 8 seconds. Leave it out if you have none.
2. **Sensors:** install PawnIO, then unzip LibreHardwareMonitor's release zip into `sensors\LibreHardwareMonitor`.
3. **Lights:** install OpenRGB. The display starts it itself, minimised, with its SDK server on. If OpenRGB asks for
   the sizes of addressable headers ("Zone Initialization"), enter the same as in `lights.zone_sizes` and save.
4. **Home Assistant token:** in Home Assistant, log in as a user without admin rights, make a long-lived access
   token (Profile > Security), then save it. It asks for the token without showing it, saves it where
   `home.token_file` says (default: `.case-control-center` in your user folder) and checks it once. Keep it on this
   PC's disk, not only in a cloud folder such as OneDrive, which does not run before sign-in:

   ```powershell
   .venv\Scripts\python tools\home.py
   ```

5. **Screen driver**, once per USB port, as admin (lets the PC open the screen's picture part next to its serial
   port):

   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\screen_driver.ps1
   ```

6. **Start with Windows**, as admin. This creates the scheduled task 'Case control center', which starts the watchdog
   hidden at every Windows start, before anyone signs in, as you without storing your password, with admin rights
   and no time limit; it runs on through sign-outs. Running it again updates the task.

   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\install_task.ps1
   ```

### 4. The screen's dials

With the task running, send the dial program and its background to the screen, start it, and stop the PC's
fallback pictures:

```powershell
.venv\Scripts\python tools\screen_send.py put build\casedials
.venv\Scripts\python tools\screen_send.py put build\backdrop.rgb
.venv\Scripts\python tools\screen_send.py dials on
.venv\Scripts\python tools\screen_switch.py pictures off
```

The screen keeps the dial program and the "on" choice on its card.

## Everyday use

- It starts by itself with Windows, before anyone signs in. After changing code or settings, restart it (no admin
  prompt needed):

  ```powershell
  Stop-ScheduledTask -TaskName 'Case control center'; Start-ScheduledTask -TaskName 'Case control center'
  ```

- **Reset button** (only with the optional relay): hold the case's reset button for about 3 seconds to cut the
  screen's power; it is back with dials about 15 seconds after you let go.
- **Switches**, effective within seconds, no restart; the first three are off until switched on:
  - `screen_switch.py log on|off`: detailed logs (see When something goes wrong);
  - `screen_switch.py pictures on|off`: the PC's fallback pictures to the screen;
  - `screen_switch.py readings on|off`: a line of readings every 10 s kept on disk (see When something goes wrong);
  - `screen_send.py dials on|off`: the screen's own dial program.
- **Light scene:** `"lights": {"scene": "fury"}` (default) or `"ruby"` in `settings.json`, then restart.
- **Stop:** `Stop-ScheduledTask -TaskName 'Case control center'`; steered case fans then stay at 70 % until
  Windows restarts. `Unregister-ScheduledTask -TaskName 'Case control center'` removes the task for good.

## Changing things

| To change | Edit | Then |
|---|---|---|
| Dial positions, colours, texts, icons | `tools\layout.py` | restart the task |
| A new text size or weight, or a new icon | `tools\layout.py` | also `build_screen.py`, `put build\casedials`, `dials off`, `dials on` |
| The still background (glow, dots, frame shapes) | `backdrop()` in `tools\layout.py` | `build_screen.py`, `put build\backdrop.rgb`, `dials off`, `dials on` |
| Colours of the light running along the screen's frames | `FURY_COLOURS` in `tools\screen_scene.py` | restart the task |
| Speed and timing of that light | `screen\dials\casedials.c`, `screen\dials\dials_core.c` | `build_screen.py`, `put build\casedials`, `dials off`, `dials on` |
| Room light scene | `tools\scene.py` | restart the task |
| Fan steering and curves, sensors read, which lights and in what order, rooms, weather place, addresses, RAM effect | `settings.json` | restart the task |

To see a layout change before it goes live, draw a preview picture into `logs\preview.png` (no screen needed),
from the `tools` folder:

```powershell
..\.venv\Scripts\python -c "import datetime, layout, screen_fonts; p = layout.backdrop().convert('RGBA'); p.alpha_composite(layout.draw(screen_fonts.calm_values(), [], None, None, datetime.datetime.now())); p.save('../logs/preview.png')"
```

To try the dials on the screen with recorded values instead of live ones, run
`.venv\Scripts\python tools\screen_replay.py --demo` while the task runs; live values take over again a few seconds
after it ends.

Run the tests after any change (the screen programs' own tests run inside `build_screen.py`):

```powershell
.venv\Scripts\python -I -m unittest discover -s tests
```

## When something goes wrong

| What you see | First check | Fix |
|---|---|---|
| Screen black, white or frozen | nothing: try the fix first | cut the screen's power: unplug its cable, switch the PC off at the power supply, or hold the reset button 3 s if you built the optional relay |
| Screen says "waiting for the PC" | `logs\watchdog.log`, `logs\live-display.log`; in `logs\screen.log`, "Access is denied" means another program holds the screen's COM port | restart the task; close the other program, such as PCMonitor |
| Screen shows dials but they don't move | `logs\screen.log` | `screen_send.py dials off`, then `dials on` |
| Case fans loud and steady | `logs\watchdog.log`: the display stopped and parked them at 70 % | restart the task |
| Rooms show "-" | `logs\live-display.log` for Home Assistant errors | save the token again with `tools\home.py` |
| A light device stays still | `logs\live-display.log`: "OpenRGB connected" lists the devices found | restart the task; the soundbar sometimes drops out of OpenRGB and comes back by itself |
| Govee bars stay still | "LAN Control" in the Govee Home app; a VPN can capture their network | a fixed address for the bars, outside the VPN's ranges |
| RAM lights missing after a restart | `logs\live-display.log`: "OpenRGB did not find the RAM" | stop all RGB software and read RAM safety in AGENTS.md before anything else |

Logs, all in `logs\`, each capped at 3 MB or less, except `live-display.log` at 20 MB:

- `live-display.log`: starts, screen lost and found, warnings, errors. Each line goes straight to the disk, so the
  lines before a sudden restart survive it.
- `watchdog.log`: display starts, crashes and restarts.
- `screen.log`: what the screen says: link events, the dial program's messages, warnings.

If the PC restarts by itself, `.venv\Scripts\python tools\screen_switch.py readings on` adds, until `readings off`,
a line of readings every 10 seconds to `live-display.log`, each value's lowest and highest over those seconds (load,
clocks, power and temperatures of the CPU and graphics card, the CPU's core voltage, the power supply's 12 V and 5 V
as the board measures them, fans, board sensors, the hottest memory stick), and a line of the program's own timings
each minute: about 5 MB a day, so the 20 MB kept hold about four days. After the next sudden restart, the last
lines before the gap show what the PC was doing.

`.venv\Scripts\python tools\screen_switch.py log on` adds, until `log off`: the lines of readings and timings,
every picture sent, and from the screen its memory every 10 s and its kernel log. Leave it off otherwise: the screen
also keeps those logs on its card.

Ask the screen directly while the task runs: `screen_send.py ping` (does it answer), `screen_send.py read
/data/case/setup.log` (its start-up notes, fetched into `logs\screen-files`), `screen_send.py run "free"` (any
shell command, 20 s at most). Answers appear in `logs\screen.log`.

A test run of the display by hand, from an admin PowerShell with the task stopped:

```powershell
cd tools
..\.venv\Scripts\python live_display.py --fps 20 --seconds 60
```

## Known issues

- In the first 5 minutes after the screen powers on, a stuck stock picture program is restarted but never rebooted;
  a power cut helps then.

## Waveshare 5-inch USB screen goes black, white or freezes after hours: the cause

This affects the stock picture mode of Waveshare's 5-inch USB case screen (Allwinner T113), the mode its
AIDA64-compatible card image uses, in which the PC sends pictures.

**Symptoms.** After about two hours without pictures, or about 40 minutes at one picture a second, the screen shows
a frozen picture, turns black or turns white, and stays so until its power is cut. The PC sees no error: the screen's USB driver keeps
taking pictures and silently drops them.

**Causes**, measured on the screen:

- The stock picture program `/usr/bin/showJPG` leaks memory while pictures come slowly or not at all: about 0.47 MB a
  minute with no pictures, 28.5 kB a second at one picture a second. The screen has about 66 MB free after boot, so
  Linux's out-of-memory killer ends it (seen at 65,684 kB). At 20 pictures a second it stayed flat at 3,788 kB for
  81 minutes. The leak most likely sits in starting and stopping the hardware JPEG decoder for every picture
  (medium confidence: not traced inside `showJPG` itself).
- Waveshare's start script `/etc/init.d/qt_app` runs `showJPG` once. When it ends, the script blanks the screen and
  nothing starts it again: the black screen.
- A restarted `showJPG` sometimes never shows a picture again: the white screen.
- About 120 pictures a second froze the screen until its power was cut.

**How this repository deals with it:**

- The card image (`tools\make_card_image.py`, see Set up from scratch) replaces the start script: it restarts
  `showJPG` when it ends and, after the first 5 minutes, reboots the screen when free memory drops below 10 MB or
  `showJPG` ends. Its log of ends and reboots: `/data/showJPG-ends.log` on the screen.
- The screen draws its own dials, and `showJPG` is paused while they run (it holds its memory then) and resumed only
  if they stop.
- The PC's fallback pictures go at 20 a second and never above 30.

Since the screen draws its own dials, the freezes have not come back.

Staying with AIDA64 or another picture sender: the card image built without the `case` folder is Waveshare's
picture mode plus the restart and reboot safety net above, and sending at least 20 pictures a second kept memory
flat in our tests. Neither is checked with AIDA64 itself.

## Optional: reset button for the screen

Only needed if the screen freezes in a way that only a power cut fixes (see the section above); since the screen
draws its own dials that has not happened. On the board this was built on, Windows could not switch off the
screen's USB power, so a relay lets the case's reset button cut the screen's 5 V while held: wiring in
[docs/screen-reset-relay.svg](docs/screen-reset-relay.svg).

- **The cost:** the PC no longer resets from the case's reset button.
- Relay board: 5 V, one channel, optocoupler, trigger jumper on L.
- The red 5 V wire of the screen's own cable is cut near the 9-pin plug: board side to COM, screen side to NC. The
  relay board takes 5 V from the board side and ground from a tap on the black wire. Data wires stay whole.
- The reset button's 2-pin plug moves from the board's JFP1 header onto the relay board's DC– and IN.
- **Never connect any of it to a fan or JRGB header:** both give 12 V, which destroys the relay board and the screen.

## Safety notes

- **Admin rights:** the scheduled task runs the repository's scripts with admin rights, so anyone who can change
  them can get admin rights.
- **Fans:** off unless `fans.steer` is true. On boards with a Nuvoton NCT6687D fan chip, steering overwrites the
  board's fan curves until the next Windows restart. If the display stops on its own it leaves the case fans at
  70 %; if it crashes they keep their last speed until the watchdog restarts it.
- **RAM:** RGB programs have been reported to corrupt DDR5 settings chips. Switch off every OpenRGB device search you
  don't need (`tools\openrgb_searches.py`, which keeps those in `lights.openrgb_searches`), let the RAM run its own
  effect, and never run SignalRGB at the same time. Details in AGENTS.md, RAM safety.
- **Never use the direct RAM writer** (`tools\ram.py`, `"ram": "direct"`): it is shelved. It writes the RAM's lights
  straight over the memory bus; on other sticks or boards, or after an update, a wrong write can leave the PC unable
  to start. The RAM's own effect needs none of it. Why it exists and why it stays off: AGENTS.md, RAM safety.
- LibreHardwareMonitor's own web server is not used: it has no password by default and can change fan speeds.

## Way back to PCMonitor

Download Waveshare's "5inch-USB-Monitor-Windows-V2.25" image from the
[Waveshare wiki](https://www.waveshare.com/wiki/5inch-USB-Monitor) (V2.22 for screens without a V2 label), format the
card, write the image with Win32DiskImager and click Verify Only, put the card back in the screen. If you turned
off PCMonitor's scheduled tasks on the PC, turn them back on.

## Say thanks

This is free and stays free. If it helped you and you want to buy me a coffee:
[ko-fi.com/omidchini](https://ko-fi.com/omidchini). It buys no support, no promises and no licence for commercial use.

## Licence and credits

This project is under the [PolyForm Noncommercial License 1.0.0](LICENSE): free to use, change and share for any
noncommercial purpose; commercial use needs the author's permission.

- [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) (MPL-2.0), loaded through
  pythonnet; [LVGL](https://lvgl.io) 9.6 (MIT), built into the dial program; [Zig](https://ziglang.org) as compiler.
  Each is downloaded by you, none is included here.
- [OpenRGB](https://openrgb.org) (GPL-2.0) runs as its own program; this project talks to its SDK server.
- Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0); its free service is for noncommercial use.
- The text font is [Saira](https://github.com/Omnibus-Type/Saira) by the Saira Project Authors, the room names'
  font [Kode Mono](https://github.com/isaozler/kode-mono) by the Kode Mono Project Authors, both under the SIL Open
  Font License (`fonts\Saira-OFL.txt`, `fonts\KodeMono-OFL.txt`).
- Waveshare's card image and its programs, and the screen fonts built with Windows' Segoe icon fonts, are not ours
  to publish: they stay in `card\` and `build\`, which git ignores. Never share a built card image or screen
  program.
- The picture protocol was read from
  [chuanjinpang/t113_usb_display_kernel_driver_module](https://github.com/chuanjinpang/t113_usb_display_kernel_driver_module)
  (GPL-2.0); no code of it is copied here.
- Not affiliated with or endorsed by Waveshare, Kingston, MSI, Razer, Govee, OpenRGB or AIDA64; their names only say
  what this works with.
