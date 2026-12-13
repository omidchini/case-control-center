"""Tests for tools/make_card_image.py: the start script fits Waveshare's, runs the launcher first, keeps the
low-memory reboot without writing a memory log, and mounts the small partition under the name it has on the card."""
import struct
import unittest
import zipfile
from pathlib import Path

import setup_tools  # noqa: E402,F401
import make_card_image as card  # noqa: E402

ZIP = Path(__file__).resolve().parent.parent / "card" / "5inch-USB-Monitor-AIDA64.zip"


def partition_names(image):
    image.seek(512)
    entries_lba, count, size = struct.unpack_from("<QII", image.read(92), 72)
    image.read(entries_lba * 512 - 512 - 92)
    entries = [image.read(size) for _ in range(count)]
    return [e[56:128].decode("utf-16-le").rstrip("\0") for e in entries if e[:16] != bytes(16)]


class TestStartScript(unittest.TestCase):
    def test_it_keeps_the_length_of_waveshares_script(self):
        self.assertEqual(len(card.padded(card.START_SCRIPT)), card.LENGTH)

    def test_a_script_too_long_is_refused(self):
        with self.assertRaises(SystemExit):
            card.padded(b"x" * (card.LENGTH - 1))

    def test_the_launcher_mounts_the_small_partition_before_running_from_it_and_before_anything_else(self):
        script = card.START_SCRIPT
        mount = script.index(b"mount -t vfat -o ro /dev/by-name/boot-resource /boot-res")
        launch = script.index(b"sh /boot-res/case/start.sh")
        self.assertLess(mount, launch)
        self.assertLess(launch, script.index(b"insmod"))
        self.assertLess(launch, script.index(b"/usr/bin/showJPG"))

    def test_the_low_memory_reboot_stays_and_no_memory_log_is_written(self):
        self.assertIn(b'rbt "MemAvailable $a kB"', card.START_SCRIPT)
        self.assertIn(b'rbt "showJPG ended"', card.START_SCRIPT)
        self.assertNotIn(b"mem.log", card.START_SCRIPT)

    @unittest.skipUnless(ZIP.exists(), "Waveshare's zip not in card\\")
    def test_the_small_partition_name_is_the_one_on_the_card(self):
        with zipfile.ZipFile(ZIP) as z, z.open("5inch-USB-Monitor-AIDA64.img") as image:
            self.assertEqual(partition_names(image)[0], card.SMALL_PARTITION)


if __name__ == "__main__":
    unittest.main()
