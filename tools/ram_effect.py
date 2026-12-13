"""Shows one of the RAM's own effects now, through OpenRGB, to pick one by eye without restarting the display.

Usage, from the repository (no admin needed):
  .venv\\Scripts\\python.exe tools\\ram_effect.py                  lists the effects, their speeds and colour counts
  .venv\\Scripts\\python.exe tools\\ram_effect.py Slither [speed]  switches the RAM to that effect in the scene's ruby
  .venv\\Scripts\\python.exe tools\\ram_effect.py --record tests\\kingston_fury_openrgb.bin
      saves OpenRGB's description of the RAM, which tests\\test_ram_effect.py needs (Kingston Fury sticks only)

Use it while settings.json gives the RAM an effect: otherwise the display keeps sending it the scene, which fights
this. It holds until the display next connects to OpenRGB and sets the effect settings.json names again.
"""
import sys
from pathlib import Path

import settings
from lights import RAM_COLOURS
from openrgb import OpenRGB, effect

RAM_DEVICE = (settings.section("lights") or {}).get("ram_device")


def main(arguments):
    if not RAM_DEVICE:
        raise SystemExit("settings.json names no RAM under \"lights\": \"ram_device\"")
    client = OpenRGB("case-control-center RAM effect")
    try:
        device = next(device for device in client.devices() if RAM_DEVICE in device.name)
        if arguments[:1] == ["--record"]:
            Path(arguments[1]).write_bytes(client.description(device.index))
            return f"{device.name}: OpenRGB's description saved to {arguments[1]}"
        if not arguments:
            return "\n".join(f"{mode.name}: speed {mode.speed_min} to {mode.speed_max} (now {mode.speed}), "
                             f"{mode.colours_min} to {mode.colours_max} colours" for mode in device.modes)
        mode = effect(device, arguments[0], int(arguments[1]) if len(arguments) > 1 else None, RAM_COLOURS)
        client.set_mode(device.index, mode)
        return f"{device.name}: {mode.name} at speed {mode.speed} in {mode.colours}"
    finally:
        client.close()


if __name__ == "__main__":
    print(main(sys.argv[1:]))
