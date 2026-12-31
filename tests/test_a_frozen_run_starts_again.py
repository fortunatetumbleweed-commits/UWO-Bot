"""The graphics chip never answered, and the bot waited 20 minutes at sea (Hutu, 2026-12-31)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# A stand-in for a vision library whose call never returns, and a run that uses it once.
LIBRARY = "import threading\ndef read():\n    threading.Event().wait()\n"
RUN = """
import os, sys, time
sys.path[:0] = [{here!r}, {root!r}]
from brain import freeze_watch
from easyocr import reader
print("started", os.getpid(), sys.argv[1:], flush=True)
freeze_watch.start(limit_s=0.5, look_every_s=0.1)
if os.environ.get("UWO_FREEZE_RESTARTS", "0") == "{ends_after}":
    time.sleep(1.5)                    # a planned wait, longer than the limit
    print("finished", flush=True)
    sys.exit(0)
reader.read()
"""


class AFrozenRunStartsAgain(unittest.TestCase):

    def _run(self, ends_after, **env):
        with tempfile.TemporaryDirectory() as here:
            lib = Path(here) / "easyocr"
            lib.mkdir()
            (lib / "__init__.py").write_text("")
            (lib / "reader.py").write_text(LIBRARY)
            script = Path(here) / "run.py"
            script.write_text(RUN.format(here=here, root=str(ROOT), ends_after=ends_after))
            try:
                return subprocess.run([sys.executable, str(script), "a mission", "--flag"], text=True,
                                      capture_output=True, timeout=8, env={**os.environ, **env})
            except subprocess.TimeoutExpired as e:
                return e

    def test_the_same_command_is_started_again_and_a_wait_is_left_alone(self):
        out = self._run(ends_after=1)
        started = [l for l in out.stdout.splitlines() if l.startswith("started")]
        self.assertEqual(len(started), 2)
        self.assertEqual(started[0], started[1], "same process, same arguments")
        self.assertIn("finished", out.stdout)
        self.assertIn("starting the same command again", out.stderr)

    def test_it_gives_up_after_five(self):
        out = self._run(ends_after=99, UWO_FREEZE_RESTARTS="5")
        self.assertIn(b"leaving it for a person", out.stderr)


if __name__ == "__main__":
    unittest.main()
