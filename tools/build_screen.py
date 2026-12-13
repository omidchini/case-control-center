"""Build the screen's own programs with Zig (toolchain\\zig-0.17.1), test them, and lay out the folder that goes onto
the card's small FAT drive.

1. Builds and runs the tests of the parts that need no Linux (screen/link/test_link_core.c) on Windows.
2. Builds caselink for the screen: 32-bit ARM, Cortex-A7, against the card's glibc 2.23.
3. Refuses a program that needs a newer glibc than the card has, or another program loader.
4. Copies start.sh and caselink into build\\boot-res\\case: copy that case folder to the card's small drive.
5. Builds build\\check_caselink, which tries a new caselink on the screen before it replaces the running one.
6. Tests the dial program's shape reader on Windows, also against the shapes the PC actually sends.
7. Makes the screen fonts from Saira, Kode Mono and Windows' icon fonts (tools/screen_fonts.py) and builds
   build\\casedials, the screen's own dial program, with LVGL, and build\\backdrop.rgb, the dials' still background, from
   tools/layout.py. Both go to the screen over the link (tools/screen_send.py put).

Zig: zig-x86_64-windows-0.17.1.zip from ziglang.org (sha256 b03f477a...562e), unpacked to toolchain\\zig-0.17.1.
LVGL: lvgl-9.6.0.tar.gz from github.com/lvgl/lvgl (sha256 985c8129...2f96, MIT), its src, include, lvgl.h and LICENCE.txt
unpacked to toolchain\\lvgl-9.6.0.
Usage: python build_screen.py
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import layout
import screen_fonts

ROOT = Path(__file__).resolve().parent.parent
ZIG = ROOT / "toolchain" / "zig-0.17.1" / "zig.exe"
LINK = ROOT / "screen" / "link"
DIALS = ROOT / "screen" / "dials"
LVGL = ROOT / "toolchain" / "lvgl-9.6.0"
BUILD = ROOT / "build"
CARD_FOLDER = BUILD / "boot-res" / "case"
SCREEN_TARGET = ["-target", "arm-linux-gnueabihf.2.23", "-mcpu=cortex_a7"]
CARD_GLIBC = (2, 23)
CARD_LOADER = b"/lib/ld-linux-armhf.so.3"
WARNINGS = ["-Wall", "-Wextra", "-Werror"]


def zig_cc(*arguments):
    subprocess.run([str(ZIG), "cc", *arguments], check=True)


def glibc_versions(program):
    data = program.read_bytes()
    return sorted({tuple(int(n) for n in v.split(b".")) for v in re.findall(rb"GLIBC_([\d.]+)", data)})


def check_for_card(program):
    data = program.read_bytes()
    if CARD_LOADER not in data:
        sys.exit(f"{program.name} does not use the card's program loader {CARD_LOADER.decode()}")
    newest = max(glibc_versions(program), default=(0,))
    if newest > CARD_GLIBC:
        sys.exit(f"{program.name} needs glibc {'.'.join(map(str, newest))}, the card has 2.23")
    print(f"{program.name}: {len(data):,} bytes, needs glibc up to {'.'.join(map(str, newest))}, fits the card")


def build_dials():
    tests = BUILD / "test_dials_core.exe"
    zig_cc("-target", "x86_64-windows-gnu", *WARNINGS, "-o", str(tests),
           str(DIALS / "test_dials_core.c"), str(DIALS / "dials_core.c"))
    subprocess.run([str(tests)], check=True)
    samples = "\n".join(screen_fonts.sample_scenes()) + "\n"
    subprocess.run([str(tests), "--lines"], input=samples.encode(), check=True)
    (BUILD / "backdrop.rgb").write_bytes(layout.backdrop().convert("RGB").tobytes())
    fonts = BUILD / "dial_fonts.c"
    fonts.write_text(screen_fonts.source(), encoding="utf-8", newline="\n")
    ours = [str(DIALS / "casedials.c"), str(DIALS / "dials_core.c")]
    lvgl = ["-DLV_CONF_INCLUDE_SIMPLE", f"-I{DIALS}", f"-I{LVGL}"]
    for source in ours:
        zig_cc(*SCREEN_TARGET, *WARNINGS, *lvgl, "-c", "-o", str(BUILD / "warnings_check.o"), source)
    lvgl_sources = BUILD / "lvgl_sources.txt"
    lvgl_sources.write_text("\n".join(p.as_posix() for p in sorted((LVGL / "src").rglob("*.c"))), encoding="utf-8")
    casedials = BUILD / "casedials"
    zig_cc(*SCREEN_TARGET, "-O2", "-s", *lvgl, "-o", str(casedials), *ours, str(fonts), f"@{lvgl_sources}", "-lm")
    check_for_card(casedials)


def main():
    if not ZIG.exists():
        sys.exit(f"Zig is missing: {ZIG}")
    BUILD.mkdir(exist_ok=True)
    tests = BUILD / "test_link_core.exe"
    zig_cc("-target", "x86_64-windows-gnu", *WARNINGS, "-o", str(tests),
           str(LINK / "test_link_core.c"), str(LINK / "link_core.c"))
    subprocess.run([str(tests)], check=True)
    caselink = BUILD / "caselink"
    zig_cc(*SCREEN_TARGET, "-O2", "-s", *WARNINGS, "-o", str(caselink),
           str(LINK / "caselink.c"), str(LINK / "link_core.c"))
    check_for_card(caselink)
    check = BUILD / "check_caselink"
    zig_cc(*SCREEN_TARGET, "-O2", "-s", *WARNINGS, "-o", str(check), str(LINK / "check_caselink.c"))
    check_for_card(check)
    shutil.rmtree(CARD_FOLDER, ignore_errors=True)
    CARD_FOLDER.mkdir(parents=True)
    shutil.copyfile(caselink, CARD_FOLDER / "caselink")
    start = (ROOT / "screen" / "case" / "start.sh").read_bytes()
    if b"\r" in start:
        sys.exit("start.sh has Windows line endings; the screen's shell needs plain line feeds")
    (CARD_FOLDER / "start.sh").write_bytes(start)
    build_dials()
    print(f"card folder ready: {CARD_FOLDER} (copy the case folder to the card's small drive)")


if __name__ == "__main__":
    main()
