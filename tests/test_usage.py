import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import usage as U  # noqa: E402


class Clock:
    def __init__(self, dt):
        self.dt = dt

    def __call__(self):
        return self.dt


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.clock = Clock(datetime(2026, 11, 28, 10, 0))
        self.t = U.Tracker(self.folder, clock=self.clock)
        self.now = 1000.0

    def tearDown(self):
        self.tmp.cleanup()

    def run_secs(self, n, exe="chrome.exe", site="", active=True, step=1.0):
        for _ in range(int(n / step)):
            self.now += step
            self.t.add(self.now, exe, site, active, "Google Chrome")

    def test_counts_apps_and_sites(self):
        self.t.add(self.now, "chrome.exe", "", True)
        self.run_secs(60, site="youtube.com")
        self.run_secs(30, exe="winword.exe")
        d = self.t.data
        self.assertAlmostEqual(d["total"], 90)
        self.assertAlmostEqual(d["apps"]["chrome.exe"], 60)
        self.assertAlmostEqual(d["apps"]["winword.exe"], 30)
        self.assertAlmostEqual(d["sites"]["youtube.com"], 60)
        self.assertEqual(d["names"]["chrome.exe"], "Google Chrome")

    def test_idle_and_lock_screen_not_counted(self):
        self.t.add(self.now, "chrome.exe", "", True)
        self.run_secs(20, active=False)
        self.run_secs(20, exe="lockapp.exe")
        self.assertEqual(self.t.data["total"], 0)

    def test_sleep_gap_capped(self):
        self.t.add(self.now, "chrome.exe", "", True)
        self.now += 3600                          # 電腦睡眠一小時
        self.t.add(self.now, "chrome.exe", "", True)
        self.assertAlmostEqual(self.t.data["total"], U.MAX_STEP)

    def test_saved_and_reloaded(self):
        self.t.add(self.now, "chrome.exe", "", True)
        self.run_secs(45, site="ptt.cc")
        self.t.flush(self.now)
        again = U.Tracker(self.folder, clock=self.clock)    # 小幫手重新啟動
        self.assertAlmostEqual(again.data["sites"]["ptt.cc"], 45)
        self.assertEqual(U.recorded_days(self.folder), ["2026-11-28"])

    def test_midnight_rollover(self):
        self.clock.dt = datetime(2026, 11, 28, 23, 59, 50)
        t = U.Tracker(self.folder, clock=self.clock)
        t.add(self.now, "chrome.exe", "", True)
        for _ in range(10):
            self.now += 1; t.add(self.now, "chrome.exe", "", True)
        self.clock.dt = datetime(2026, 11, 29, 0, 0, 5)
        for _ in range(5):
            self.now += 1; t.add(self.now, "chrome.exe", "", True)
        t.flush(self.now)
        self.assertAlmostEqual(U.load_day("2026-11-28", self.folder)["total"], 10)
        self.assertAlmostEqual(U.load_day("2026-11-29", self.folder)["total"], 5)


class HelpersTest(unittest.TestCase):
    def test_fmt(self):
        self.assertEqual(U.fmt(0), "0 分")
        self.assertEqual(U.fmt(20), "< 1 分")
        self.assertEqual(U.fmt(125 * 60), "2 小時 5 分")

    def test_last_n_days(self):
        self.assertEqual(U.last_n_days(3, date(2026, 12, 1)), ["2026-11-29", "2026-11-30", "2026-12-01"])

    def test_system_probes_run(self):
        self.assertGreaterEqual(U.idle_seconds(), 0)
        self.assertIsInstance(U.display_required(), bool)
        self.assertIn("Python", U.file_description(sys.executable))


if __name__ == "__main__":
    unittest.main()
