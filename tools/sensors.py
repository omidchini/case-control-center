"""Temperatures, loads, power and fans of this PC, read through LibreHardwareMonitor's library.

Needs admin rights, the PawnIO driver and the library unzipped into sensors\\LibreHardwareMonitor (see the README).
settings.json's "sensors" names this PC's parts as LibreHardwareMonitor shows them; a value whose part it doesn't name
is missing, shown as '-'. The sensor names below are LibreHardwareMonitor's for AMD processors and graphics cards and
Nuvoton fan chips; "values" in settings.json replaces any of them, for other parts.
"""
import ctypes
import logging
from pathlib import Path

import settings

LIBRARY = Path(__file__).resolve().parent.parent / "sensors" / "LibreHardwareMonitor"
CONFIG = settings.section("sensors") or {}
CASE_FANS_BACK_TO_FRONT = CONFIG.get("case_fans_back_to_front", {})
CPU_THREADS = 16
BOARD_TEMPERATURES = ("system_temp", "vrm_temp", "chipset_temp", "socket_temp", "pcie_temp")
SSD_TEMPERATURES = ("ssd_1_temp", "ssd_2_temp")
HOTTEST = ("ram_hottest_temp",)


def wanted(config):
    """Each value's sensor: (a name its part's name holds, sensor type, sensor name or names)."""
    cpu, gpu, memory, board = (config.get(part) for part in ("cpu", "gpu", "memory", "board"))
    case_fans = config.get("case_fans_back_to_front", {}).values()
    return {
        "cpu_temp": (cpu, "Temperature", "Core (Tctl/Tdie)"),
        "cpu_load": (cpu, "Load", "CPU Total"),
        "cpu_busiest_core": (cpu, "Load", "CPU Core Max"),
        **{f"cpu_thread_{n}": (cpu, "Load", f"CPU Core #{n}") for n in range(1, CPU_THREADS + 1)},
        "cpu_power": (cpu, "Power", "Package"),
        "cpu_clock": (cpu, "Clock", "Cores (Average Effective)"),
        "gpu_temp": (gpu, "Temperature", "GPU Core"),
        "gpu_hotspot": (gpu, "Temperature", "GPU Hot Spot"),
        "gpu_load": (gpu, "Load", "GPU Core"),
        "gpu_clock": (gpu, "Clock", "GPU Core"),
        "gpu_power": (gpu, "Power", "GPU Package"),
        "gpu_fan": (gpu, "Fan", "GPU Fan"),
        "gpu_fan_duty": (gpu, "Control", "GPU Fan"),
        "vram_used": (gpu, "SmallData", "GPU Memory Used"),
        "vram_total": (gpu, "SmallData", "GPU Memory Total"),
        "ram_used": ("Total Memory", "Data", "Memory Used"),
        "ram_available": ("Total Memory", "Data", "Memory Available"),
        "ram_load": ("Total Memory", "Load", "Memory"),
        "ram_temp": (memory, "Temperature", config.get("memory_modules", [])),
        "ram_hottest_temp": (memory, "Temperature", config.get("memory_modules", [])),
        "pump": (board, "Fan", "Pump Fan"),
        "cpu_fan": (board, "Fan", "CPU Fan"),
        "cpu_fan_duty": (board, "Control", "CPU Fan"),
        "cpu_core_voltage": (board, "Voltage", "Vcore"),
        "supply_12v": (board, "Voltage", "+12V"),
        "supply_5v": (board, "Voltage", "+5V"),
        **{f"{fan} rpm": (board, "Fan", fan) for fan in case_fans},
        **{f"{fan} duty": (board, "Control", fan) for fan in case_fans},
        **{key: (board, "Temperature", config.get("board_temperatures", {}).get(key)) for key in BOARD_TEMPERATURES},
        **{key: (config.get("ssds", {}).get(key), "Temperature", "Composite Temperature") for key in SSD_TEMPERATURES},
        **{key: tuple(sensor) for key, sensor in config.get("values", {}).items()},
    }


def matches(sensor, part_name, sensor_type, sensor_name):
    part, kind, names = sensor
    names = (names,) if isinstance(names, str) else tuple(names or ())
    return bool(part) and part in part_name and sensor_type == kind and sensor_name in names


WANTED = wanted(CONFIG)

class Sensors:
    def __init__(self):
        if not ctypes.windll.shell32.IsUserAnAdmin():
            raise SystemExit("reading the sensors needs admin rights: start it from an admin PowerShell")
        import clr
        clr.AddReference(str(LIBRARY / "LibreHardwareMonitorLib.dll"))
        from LibreHardwareMonitor.Hardware import Computer
        computer = Computer()
        computer.IsCpuEnabled = True
        computer.IsGpuEnabled = True
        computer.IsMemoryEnabled = True
        computer.IsMotherboardEnabled = True
        computer.IsStorageEnabled = True
        computer.Open()
        hardware = [device for top in computer.Hardware for device in [top, *top.SubHardware]]
        for device in hardware:
            device.Update()
        self.sensors = {}
        for key, sought in WANTED.items():
            self.sensors[key] = [sensor for device in hardware for sensor in device.Sensors
                                 if matches(sought, device.Name, str(sensor.SensorType), sensor.Name)]
        missing = [key for key, found in self.sensors.items() if not found]
        if missing:
            logging.warning("sensors not found, shown as '-': %s", ", ".join(missing))
        self.hardware = list({str(sensor.Hardware.Identifier): sensor.Hardware
                              for found in self.sensors.values() for sensor in found}.values())

    def read(self):
        for device in self.hardware:
            device.Update()
        return {key: (highest if key in HOTTEST else average)([sensor.Value for sensor in found])
                for key, found in self.sensors.items()}


def known(values):
    return [value for value in values if value is not None]


def average(values):
    values = known(values)
    return sum(values) / len(values) if values else None


def highest(values):
    return max(known(values), default=None)
