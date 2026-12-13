"""Tests for the version choice in screen/case/start.sh: the updated caselink is used and its starts are counted, and
after 3 starts that never heard from the PC the card's own copy is used again. Runs the script's pick_caselink
function in a scratch folder with the PC's sh (Git Bash), which stands in for the screen's busybox sh."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

START = Path(__file__).resolve().parent.parent / "screen" / "case" / "start.sh"
SH = shutil.which("sh")


def pick_function():
    text = START.read_text(encoding="utf-8")
    return re.search(r"^pick_caselink\(\) \{.*?^\}\n", text, re.S | re.M)[0]


@unittest.skipUnless(SH, "no sh on this PC")
class TestPickCaselink(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        for name in ("card", "run", "tmp"):
            (self.folder / name).mkdir()
        (self.folder / "card" / "caselink").write_text("card version")

    def pick(self):
        script = (f'HERE="{self.folder.as_posix()}/card"; RUN="{self.folder.as_posix()}/run"\n'
                  f'note() {{ echo "note: $*"; }}\nsync() {{ :; }}\n'
                  + pick_function().replace("/tmp/caselink", f"{self.folder.as_posix()}/tmp/caselink")
                  + 'pick_caselink; echo "origin=$ORIGIN"\n')
        result = subprocess.run([SH, "-c", script], capture_output=True, text=True, check=True)
        return re.search(r"origin=(\w*)", result.stdout)[1], (self.folder / "tmp" / "caselink").read_text()

    def tries(self):
        path = self.folder / "run" / "tries"
        return path.read_text().strip() if path.exists() else None

    def test_without_an_update_the_cards_own_runs(self):
        self.assertEqual(self.pick(), ("card", "card version"))
        self.assertIsNone(self.tries())

    def test_an_update_runs_three_times_then_the_cards_own(self):
        (self.folder / "run" / "caselink").write_text("updated version")
        for start in ("1", "2", "3"):
            self.assertEqual(self.pick(), ("updated", "updated version"))
            self.assertEqual(self.tries(), start)
        self.assertEqual(self.pick(), ("card", "card version"))

    def test_hearing_from_the_pc_resets_the_count(self):
        (self.folder / "run" / "caselink").write_text("updated version")
        self.pick()
        self.pick()
        (self.folder / "run" / "tries").unlink()
        self.assertEqual(self.pick(), ("updated", "updated version"))
        self.assertEqual(self.tries(), "1")

    def test_a_damaged_count_falls_back_to_the_cards_own(self):
        (self.folder / "run" / "caselink").write_text("updated version")
        (self.folder / "run" / "tries").write_text("garbage")
        self.assertEqual(self.pick()[0], "card")


if __name__ == "__main__":
    unittest.main()
