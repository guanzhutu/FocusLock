import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import recommend as R  # noqa: E402
from focuslock import usage as U  # noqa: E402

TODAY = date(2026, 11, 29)


def day(d, sites, apps, names=None):
    x = U.empty_day(d)
    x["sites"], x["apps"], x["names"] = sites, apps, names or {}
    x["total"] = sum(apps.values())
    return x


class RecommendTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        H = 3600
        U.save_day(day("2026-11-28", {"www.youtube.com": 2 * H, "m.youtube.com": H, "music.youtube.com": H,
                                      "github.com": 2 * H, "ptt.cc": 30 * 60},
                       {"chrome.exe": 6 * H, "code.exe": 3 * H, "discord.exe": H, "explorer.exe": H},
                       {"code.exe": "Visual Studio Code"}), self.folder)
        U.save_day(day("2026-11-29", {"youtube.com": 3 * H, "ptt.cc": 30 * 60},
                       {"chrome.exe": 3 * H, "discord.exe": H}), self.folder)
        U.save_day(day("2026-11-10", {"youtube.com": 99 * H}, {"chrome.exe": 99 * H}), self.folder)  # 超過 7 天

    def tearDown(self):
        self.tmp.cleanup()

    def rows(self, **kw):
        s = R.summarize(7, self.folder, TODAY)
        return {r["target"]: r for r in R.build(s, **kw)}

    def test_summarize_window(self):
        s = R.summarize(7, self.folder, TODAY)
        self.assertEqual(s["days"], 2)                                  # 11/10 不算

    def test_grouping_and_average(self):
        r = self.rows(exceptions=["music.youtube.com"])
        self.assertAlmostEqual(r["youtube.com"]["avg"], 3 * 3600)      # (2+1+3)/2 小時，不含 Music
        self.assertEqual(r["youtube.com"]["suggest"], "none")           # 全部預設不處理，使用者自己挑
        self.assertTrue(r["youtube.com"]["known"])                      # 常見分心照樣標 ★
        self.assertEqual(r["youtube.com"]["minutes"], 90)              # 改成每日額度時預填平均的一半
        self.assertEqual(r["discord.exe"]["suggest"], "none")

    def test_unknown_items_default_none(self):
        r = self.rows()
        self.assertEqual(r["github.com"]["suggest"], "none")
        self.assertEqual(r["code.exe"]["label"], "Visual Studio Code")
        self.assertEqual(r["code.exe"]["suggest"], "none")

    def test_never_suggest_browsers_and_system(self):
        r = self.rows()
        self.assertNotIn("chrome.exe", r)
        self.assertNotIn("explorer.exe", r)

    def test_already_handled(self):
        r = self.rows(blocked_sites=["ptt.cc"], allowances=[{"kind": "app", "target": "discord.exe", "minutes": 30}])
        self.assertEqual(r["ptt.cc"]["status"], "已封鎖")
        self.assertEqual(r["ptt.cc"]["suggest"], "none")
        self.assertEqual(r["discord.exe"]["status"], "已有額度")

    def test_block_and_allowance_are_separate(self):
        # 封鎖清單和每日額度是兩份清單：已封鎖的還沒有額度 → allowed False（推薦視窗還能設額度）
        r = self.rows(blocked_sites=["ptt.cc"], allowances=[{"kind": "site", "target": "youtube.com"}])
        self.assertTrue(r["ptt.cc"]["blocked"])
        self.assertFalse(r["ptt.cc"]["allowed"])
        self.assertTrue(r["youtube.com"]["allowed"])
        self.assertFalse(r["youtube.com"]["blocked"])
        r = self.rows(blocked_sites=["youtube.com"], allowances=[{"kind": "site", "target": "youtube.com"}])
        self.assertTrue(r["youtube.com"]["blocked"] and r["youtube.com"]["allowed"])

    def test_minutes_rounding(self):
        self.assertEqual(R.suggested_minutes(7 * 60), 5)                # 最少 5 分
        self.assertEqual(R.suggested_minutes(100 * 60), 50)
        self.assertEqual(R.suggested_minutes(20 * 3600), 240)           # 最多 4 小時


if __name__ == "__main__":
    unittest.main()
