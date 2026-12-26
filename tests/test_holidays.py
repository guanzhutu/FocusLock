"""國定假日（台灣 / 美國）：放假的平日套用週末的額度設定。"""
import sys
import unittest
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from focuslock import holidays as H  # noqa: E402
from focuslock.core import RuleError, State  # noqa: E402
from test_features import go, make  # noqa: E402


def tw(y):
    return {d.isoformat(): n for d, n in H.holidays_of("TW", y).items()}


class Taiwan(unittest.TestCase):
    def test_2026_matches_dgpa_calendar(self):
        days = tw(2026)
        # 人事總處 115 年辦公日曆表的平日放假日
        for d in ("2026-01-01", "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20",
                  "2026-02-27", "2026-04-03", "2026-04-06", "2026-05-01", "2026-06-19", "2026-09-25",
                  "2026-09-28", "2026-10-09", "2026-10-26", "2026-12-25"):
            self.assertIn(d, days, d)
        self.assertEqual(days["2026-02-20"], "春節補假")         # 小年夜逢週日 → 春節後補
        self.assertEqual(days["2026-10-26"], "臺灣光復節補假")   # 週日 → 下一個上班日
        self.assertEqual(days["2026-02-27"], "和平紀念日補假")   # 週六 → 前一個上班日

    def test_children_and_qingming_same_day(self):
        days = tw(2028)                                          # 2028 清明 4/4（週二）→ 兒童節 4/3
        self.assertEqual(days["2028-04-04"], "清明節")
        self.assertEqual(days["2028-04-03"], "兒童節")

    def test_after_lunar_table_only_solar(self):
        days = tw(H.LAST_LUNAR_YEAR + 1)
        self.assertIn(f"{H.LAST_LUNAR_YEAR + 1}-10-10", days)
        self.assertNotIn("春節", days.values())


class US(unittest.TestCase):
    def test_2026_federal(self):
        days = {d.isoformat(): n for d, n in H.holidays_of("US", 2026).items()}
        self.assertEqual(days["2026-11-26"], "感恩節")
        self.assertEqual(days["2026-05-25"], "陣亡將士紀念日")
        self.assertEqual(days["2026-07-03"], "美國獨立紀念日補假")
        self.assertEqual(days["2026-01-19"], "馬丁路德金恩紀念日")

    def test_new_year_on_saturday(self):
        # 2028/1/1 是週六 → 2027/12/31 放
        self.assertEqual(H.holiday_name("2027-12-31", ["US"]), "元旦補假")


class HolidayName(unittest.TestCase):
    def test_both_countries_and_weekend(self):
        self.assertEqual(H.holiday_name("2026-12-25", ["TW", "US"]), "行憲紀念日 / 聖誕節")
        self.assertEqual(H.holiday_name("2026-12-25", []), "")
        self.assertEqual(H.holiday_name("2026-10-10", ["TW"]), "")     # 週六本來就照週末
        self.assertEqual(H.holiday_name("2026-12-24", ["TW", "US"]), "")

    def test_label_english(self):
        from focuslock import i18n
        i18n.set_lang("en")
        try:
            self.assertEqual(H.holiday_label("國慶日補假 / 聖誕節"), "National Day (observed) / Christmas Day")
        finally:
            i18n.set_lang("zh")


S = lambda t, m: {"kind": "site", "target": t, "minutes": m}  # noqa: E731


class EngineUsesWeekendPlan(unittest.TestCase):
    def setUp(self):
        # 2026/12/24（四）10:00；平日 youtube 30 分，週末另一個方案 youtube 120 分
        self.c, self.clk = make(datetime(2026, 12, 24, 10, 0).timestamp())
        self.c.save_profile("default", "平日", [S("youtube.com", 30)])
        wk = self.c.save_profile(None, "週末", [S("youtube.com", 120)])
        self.c.set_profile_days(["default"] * 5 + [wk] * 2)
        self.wk = wk

    def test_holiday_uses_weekend_after_reset(self):
        self.c.set_holidays(["TW"], 5)
        st = self.c.status()
        self.assertEqual(st["tomorrow_holiday"], "行憲紀念日")
        self.assertEqual(st["tomorrow_profile"], self.wk)
        self.assertEqual(st["holiday_countries"], ["TW"])
        go(self.c, self.clk, 24 * 3600)                          # 12/25 10:00（重置後）
        st = self.c.status()
        self.assertEqual(st["today_holiday"], "行憲紀念日")
        self.assertEqual(st["active_profile"], self.wk)
        self.assertEqual([a["minutes"] for a in self.c.s.allowances], [120])

    def test_off_keeps_weekday(self):
        self.assertEqual(self.c.status()["tomorrow_profile"], "default")
        go(self.c, self.clk, 24 * 3600)
        self.assertEqual([a["minutes"] for a in self.c.s.allowances], [30])

    def test_looser_today_waits(self):
        go(self.c, self.clk, 24 * 3600)                          # 已經是 12/25，照平日 30 分
        self.c.set_holidays(["US"], 6)                           # 週末比較鬆 → 今天不變
        self.assertEqual([a["minutes"] for a in self.c.s.allowances], [30])
        self.assertEqual(self.c.status()["active_profile"], self.wk)

    def test_validation_and_save(self):
        with self.assertRaises(RuleError):
            self.c.set_holidays(["TW"], 2)
        self.c.set_holidays(["US", "XX", "TW"], 6)
        self.assertEqual(self.c.s.holiday_countries, ["TW", "US"])
        s2 = State.from_dict(self.c.s.to_dict())
        self.assertEqual((s2.holiday_countries, s2.holiday_as), (["TW", "US"], 6))


if __name__ == "__main__":
    unittest.main()
