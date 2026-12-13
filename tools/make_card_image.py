"""Make the screen's card image from Waveshare's 5inch USB Monitor AIDA64 zip, in one step.

Waveshare's start script (/etc/init.d/qt_app) enters picture mode only when /USBDisplyOnFlag.txt contains "true", and
runs the picture program (/usr/bin/showJPG) once: when it ends, it blanks the screen and nothing starts it again.
START_SCRIPT replaces it, padded to the same length:
- a launcher mounts the card's small FAT partition ("boot-resource", 2 MB, the only one Windows gives a drive letter)
  read-only at /boot-res and runs case/start.sh from it. The card's own mount table asks for a name no partition has,
  so it is mounted by its real name; a failure is noted in /data/boot-res-mount.log;
- without a case folder, or if its start.sh fails, the screen stays in picture mode for good;
- showJPG leaks memory: after 5 minutes up, the screen reboots when memory runs low or showJPG ends, and logs boots,
  ends and reboots to /data/showJPG-ends.log. In the first 5 minutes it only restarts showJPG, so a fault at start
  cannot loop reboots.

The system partition is ext4 without checksums or journal and the script sits in one data block, so same-length bytes
are safe. The screen mounts its system partition read-only under an overlay on the UDISK partition, so its logs land
in UDISK's upper/data.

Usage: python make_card_image.py <5inch-USB-Monitor-AIDA64.zip> <output.img>
"""
import hashlib
import sys
import zipfile

ZIP_SHA256 = "ffc0216a5612564f8f622b59ef0ad9cb32a325533aaa4c100549dec56fd24676"
OUT_SHA256 = "96656bc538b67017bb9d28431b8e1ab5eaf5ce49073c696a84ddfd4009c8cc9d"
OFFSET, LENGTH = 243359744, 1367
WAVESHARE_SCRIPT_SHA256 = "55d71ff2e340a7772c6ab76be9f4bb21a4c09b03f7a681170c5b6348b6726650"
SMALL_PARTITION = "boot-resource"
CHUNK = 64 * 1024 * 1024

START_SCRIPT = b"""#!/bin/sh

START=99

mkdir -p /boot-res
mount -t vfat -o ro /dev/by-name/""" + SMALL_PARTITION.encode() + b""" /boot-res 2>/data/boot-res-mount.log
sh /boot-res/case/start.sh

/etc/init.d/adbd stop
/etc/init.d/adbd disable
insmod /lib/modules/5.4.61/f_udisp_drv.ko
insmod /lib/modules/5.4.61/usb_disp_drv.ko
cat /sys/devices/platform/soc@3000000/soc@3000000:usbc0@0/usb_device

cd /data
echo "== boot" $(grep MemTotal /proc/meminfo) >> showJPG-ends.log
upt() { read u r < /proc/uptime; s=${u%.*}; }
rbt() { [ $s -gt 300 ] && { echo "== $u s: reboot, $1" >> showJPG-ends.log; sync; reboot -f; }; }
while true; do
    upt
    a=$(awk '/^MemAvailable/{print $2}' /proc/meminfo)
    [ $a -lt 10000 ] && rbt "MemAvailable $a kB"
    sleep 5
done &

while true; do
    { /usr/bin/showJPG; echo "status $?"; } 2>&1 | tail -n 40 > last.out
    upt
    { echo "== $u s: showJPG ended"; cat last.out; dmesg | grep -v urx: | tail -n 120; ps; } >> showJPG-ends.log
    sync
    rbt "showJPG ended"
    sleep 1
done
"""


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def padded(script):
    padding = LENGTH - len(script)
    if padding < 2:
        sys.exit(f"the start script is {len(script)} bytes; it must stay under {LENGTH - 1}")
    return script + b"#" * (padding - 1) + b"\n"


def main(zip_path, out_path):
    got = sha256_of(zip_path)
    if got != ZIP_SHA256:
        sys.exit(f"download sha256 {got} is not the expected {ZIP_SHA256}")
    with zipfile.ZipFile(zip_path) as z, z.open("5inch-USB-Monitor-AIDA64.img") as src, open(out_path, "wb") as dst:
        for block in iter(lambda: src.read(CHUNK), b""):
            dst.write(block)
    with open(out_path, "r+b") as f:
        f.seek(OFFSET)
        if hashlib.sha256(f.read(LENGTH)).hexdigest() != WAVESHARE_SCRIPT_SHA256:
            sys.exit("the start script is not where expected; not Waveshare's 5inch AIDA64 image?")
        f.seek(OFFSET)
        f.write(padded(START_SCRIPT))
    got = sha256_of(out_path)
    print("card image:", out_path)
    if got != OUT_SHA256:
        sys.exit(f"sha256 {got} is not the expected {OUT_SHA256}: do not use this image")
    print("sha256:", got, "(matches the expected image)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
