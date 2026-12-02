import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock.blockers import BEGIN, END, build_hosts_text  # noqa: E402
from focuslock.core import Controller, RuleError, State, normalize_app, normalize_schedule, normalize_site  # noqa: E402


class FakeClock:
    """可以分別控制「系統時間」和「開機計時器」。"""
    def __init__(self, start: float):
        self.wall_t = start
        self.mono_t = 1000.0

    def wall(self):
        return self.wall_t

    def mono(self):
        return self.mono_t

    def advance(self, sec):          # 真實時間經過
        self.wall_t += sec
        self.mono_t += sec

    def set_clock(self, delta):      # 使用者手動調系統時間
        self.wall_t += delta


MONDAY = datetime(2026, 11, 23, 9, 0).timestamp()


def make(clock=None, **kw):
    clock = clock or FakeClock(MONDAY)
    # 測試固定用每週 2 張，不受 TOKENS_PER_WEEK 目前的設定影響
    c = Controller(State(**kw), wall=clock.wall, mono=clock.mono, tokens_per_week=2)
    return c, clock


class TestNormalize(unittest.TestCase):
    def test_site(self):
        self.assertEqual(normalize_site("https://www.YouTube.com/watch?v=1"), "youtube.com")
        self.assertEqual(normalize_site("reddit.com:443/r/x"), "reddit.com")
        self.assertEqual(normalize_site("# 註解"), "")
        self.assertEqual(normalize_site("localhost"), "")

    def test_app(self):
        self.assertEqual(normalize_app("Discord"), "discord.exe")
        self.assertEqual(normalize_app(r'"C:\Games\Steam\steam.exe"'), "steam.exe")


class TestBlock(unittest.TestCase):
    def test_lock_and_expire(self):
        c, clk = make(sites=["youtube.com"])
        c.start(60)
        self.assertTrue(c.locked)
        clk.advance(59 * 60); c.tick()
        self.assertTrue(c.locked)
        clk.advance(61); c.tick()
        self.assertFalse(c.locked)

    def test_ten_second_block(self):
        c, clk = make(sites=["a.com"])
        with self.assertRaises(RuleError):
            c.start(seconds=5)
        c.start(seconds=10)
        clk.advance(9); c.tick()
        self.assertTrue(c.locked)
        clk.advance(2); c.tick()
        self.assertFalse(c.locked)

    def test_until_mode_sets_end_not_adds(self):
        c, clk = make(sites=["a.com"])
        c.start(seconds=3600, until=True)                      # 封鎖到 1 小時後
        end = c.s.timers["default"]
        c.start(seconds=2 * 3600, until=True)                  # 改成封鎖到 2 小時後 → 結束時間變成那時
        self.assertAlmostEqual(c.s.timers["default"] - end, 3600, delta=1)
        with self.assertRaises(RuleError):                     # 選更早的時間 = 縮短 → 不行
            c.start(seconds=1800, until=True)
        self.assertAlmostEqual(c.remaining(), 2 * 3600, delta=2)

    def test_until_mode_during_schedule(self):
        c, clk = make(FakeClock(datetime(2026, 11, 23, 10, 0).timestamp()), sites=["a.com"])
        c.set_schedules([{"days": [0], "start": "09:00", "end": "11:00"}])
        c.start(seconds=3 * 3600, until=True)                  # 定時到 11:00，另外封鎖到 13:00
        self.assertAlmostEqual(c.remaining(), 3 * 3600, delta=2)

    def test_empty_list_rejected(self):
        c, _ = make()
        with self.assertRaises(RuleError):
            c.start(10)

    def test_extend_only(self):
        c, _ = make(sites=["a.com"])
        c.start(60)
        end = c.s.timers["default"]
        c.start(30)
        self.assertAlmostEqual(c.s.timers["default"], end + 30 * 60)

    def test_lists_add_only_while_locked(self):
        c, _ = make(sites=["a.com"], apps=["x.exe"])
        c.start(60)
        c.set_lists(["a.com", "b.com"], ["x.exe"])              # 新增 OK
        with self.assertRaises(RuleError):
            c.set_lists(["b.com"], ["x.exe"])                   # 移除不行
        self.assertEqual(c.get_list("default")["sites"], ["a.com", "b.com"])

    def test_protected_apps_ignored(self):
        c, _ = make()
        c.set_lists([], ["pythonw.exe", "csrss.exe", "steam.exe"])
        self.assertEqual(c.get_list("default")["apps"], ["steam.exe"])


class TestClockTamper(unittest.TestCase):
    def test_forward_jump_does_not_end_block(self):
        c, clk = make(sites=["a.com"])
        c.start(60)
        clk.set_clock(+2 * 3600); c.tick()       # 把時鐘調快 2 小時
        self.assertTrue(c.locked)
        self.assertAlmostEqual(c.remaining(), 3600, delta=2)

    def test_backward_jump_gives_no_new_tokens(self):
        c, clk = make(sites=["a.com"])
        for _ in range(2):
            c.start(60); c.use_token()
        self.assertEqual(c.tokens_left(), 0)
        clk.set_clock(-7 * 86400); c.tick()      # 調回上週
        self.assertEqual(c.tokens_left(), 0)

    def test_small_drift_is_normal(self):
        c, clk = make(sites=["a.com"])
        c.start(60)
        clk.set_clock(30); c.tick()              # 正常校時
        self.assertAlmostEqual(c.remaining(), 3600 - 30, delta=2)

    def test_rollback_across_restart(self):
        c, clk = make(sites=["a.com"])
        c.start(60)
        saved = State.from_dict(c.s.to_dict())
        clk.set_clock(-86400)                    # 關機時把時間調回一天
        c2 = Controller(saved, wall=clk.wall, mono=clk.mono)
        self.assertAlmostEqual(c2.remaining(), 3600, delta=2)


class TestTokens(unittest.TestCase):
    def test_two_per_week(self):
        c, clk = make(sites=["a.com"])
        for expected in (1, 0):
            c.start(60); c.use_token()
            self.assertFalse(c.locked)
            self.assertEqual(c.tokens_left(), expected)
        c.start(60)
        with self.assertRaises(RuleError):
            c.use_token()
        self.assertTrue(c.locked)

    def test_refills_next_monday(self):
        c, clk = make(sites=["a.com"])
        for _ in range(2):
            c.start(60); c.use_token()
        clk.advance(6 * 86400); c.tick()         # 下週日，還沒補
        self.assertEqual(c.tokens_left(), 0)
        clk.advance(86400); c.tick()             # 下週一
        self.assertEqual(c.tokens_left(), 2)

    def test_token_requires_lock(self):
        c, _ = make(sites=["a.com"])
        with self.assertRaises(RuleError):
            c.use_token()


def at(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi).timestamp()


WEEKDAY_9_16 = {"days": [0, 1, 2, 3, 4], "start": "09:00", "end": "16:00"}


class TestSchedule(unittest.TestCase):
    def make_at(self, ts, **kw):
        clk = FakeClock(ts)
        return make(clk, sites=["a.com"], **kw)

    def goto(self, c, clk, ts):
        """真實時間往前走到 ts（不是調時鐘）。"""
        clk.advance(ts - clk.wall_t); c.tick()

    def test_weekday_window(self):
        c, clk = self.make_at(at(2026, 11, 23, 8, 59))           # 週一 08:59
        c.set_schedules([WEEKDAY_9_16])
        self.assertFalse(c.locked)
        self.goto(c, clk, at(2026, 11, 23, 9, 0))
        self.assertTrue(c.locked)
        self.assertAlmostEqual(c.remaining(), 7 * 3600, delta=2)
        self.assertEqual(c.status()["reasons"], ["定時 平日 09:00–16:00：預設清單"])
        self.goto(c, clk, at(2026, 11, 23, 16, 0))
        self.assertFalse(c.locked)
        self.goto(c, clk, at(2026, 11, 28, 10, 0))               # 週六
        self.assertFalse(c.locked)

    def test_overnight_window(self):
        c, clk = self.make_at(at(2026, 11, 27, 21, 0))           # 週五 21:00
        c.set_schedules([{"days": [4], "start": "22:00", "end": "02:00"}])
        self.goto(c, clk, at(2026, 11, 27, 23, 0))
        self.assertTrue(c.locked)
        self.goto(c, clk, at(2026, 11, 28, 1, 30))               # 週六凌晨，仍屬週五的時段
        self.assertTrue(c.locked)
        self.goto(c, clk, at(2026, 11, 28, 2, 0))
        self.assertFalse(c.locked)

    def test_cannot_remove_while_locked(self):
        c, clk = self.make_at(at(2026, 11, 23, 10, 0))
        c.set_schedules([WEEKDAY_9_16])
        with self.assertRaises(RuleError):
            c.set_schedules([])
        with self.assertRaises(RuleError):                        # 修改也不行
            c.set_schedules([{**WEEKDAY_9_16, "end": "10:30"}])
        extra = {"days": [5, 6], "start": "20:00", "end": "23:00"}
        c.set_schedules([WEEKDAY_9_16, extra])                     # 新增可以
        self.goto(c, clk, at(2026, 11, 23, 17, 0))
        c.set_schedules([extra])                                   # 沒鎖的時候可以刪
        self.assertEqual(c.s.schedules, [normalize_schedule(extra)])

    def test_token_skips_only_current_window(self):
        c, clk = self.make_at(at(2026, 11, 23, 10, 0))
        c.set_schedules([WEEKDAY_9_16])
        c.use_token()
        self.assertFalse(c.locked)
        self.goto(c, clk, at(2026, 11, 23, 15, 0))
        self.assertFalse(c.locked)                                 # 今天這段跳過了
        self.goto(c, clk, at(2026, 11, 24, 9, 30))
        self.assertTrue(c.locked)                                  # 隔天照樣鎖

    def test_clock_jump_does_not_escape(self):
        c, clk = self.make_at(at(2026, 11, 23, 10, 0))
        c.set_schedules([WEEKDAY_9_16])
        clk.set_clock(+7 * 3600); c.tick()                        # 把時鐘調到 17:00
        self.assertTrue(c.locked)

    def test_timer_and_schedule_combined(self):
        c, clk = self.make_at(at(2026, 11, 23, 15, 0))
        c.set_schedules([WEEKDAY_9_16])
        c.start(120)                                               # 倒數到 17:00
        self.assertAlmostEqual(c.remaining(), 2 * 3600, delta=2)
        self.assertEqual(c.status()["reasons"], ["倒數：預設清單", "定時 平日 09:00–16:00：預設清單"])
        self.goto(c, clk, at(2026, 11, 23, 16, 30))
        self.assertTrue(c.locked)                                  # 定時結束了，倒數還沒

    def test_validation(self):
        c, _ = self.make_at(at(2026, 11, 23, 8, 0))
        for bad in ({"days": [], "start": "09:00", "end": "16:00"},
                    {"days": [0], "start": "25:00", "end": "16:00"},
                    {"days": [0], "start": "09:00", "end": "09:00"}):
            with self.assertRaises(RuleError):
                c.set_schedules([bad])
        empty, _ = make(FakeClock(at(2026, 11, 23, 8, 0)))
        with self.assertRaises(RuleError):                        # 清單空的不能設定時
            empty.set_schedules([WEEKDAY_9_16])

    def test_next_start_and_describe(self):
        c, _ = self.make_at(at(2026, 11, 28, 12, 0))               # 週六
        c.set_schedules([WEEKDAY_9_16])
        self.assertAlmostEqual(c.next_schedule_start(), at(2026, 11, 30, 9, 0))   # 下週一
        from focuslock.core import describe_schedule
        self.assertEqual(describe_schedule(WEEKDAY_9_16), "平日 09:00–16:00")
        self.assertEqual(describe_schedule({"days": [4], "start": "22:00", "end": "02:00"}), "週五 22:00–（隔天）02:00")


class TestHosts(unittest.TestCase):
    ORIG = "# 原本的內容\n127.0.0.1 my.local\n"

    def test_add_and_remove(self):
        t = build_hosts_text(self.ORIG, ["youtube.com"])
        self.assertIn(BEGIN, t)
        self.assertIn("127.0.0.1 www.youtube.com", t)
        self.assertIn("127.0.0.1 my.local", t)
        back = build_hosts_text(t, [])
        self.assertNotIn(BEGIN, back)
        self.assertEqual(back, self.ORIG)

    def test_idempotent(self):
        t = build_hosts_text(self.ORIG, ["a.com"])
        self.assertEqual(build_hosts_text(t, ["a.com"]), t)
        self.assertEqual(t.count(END), 1)


if __name__ == "__main__":
    unittest.main()
