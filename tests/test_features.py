"""多組清單、網址關鍵字、番茄鐘、每日額度、舊資料轉換。"""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock.core import (Controller, RuleError, State, url_matches_keyword,  # noqa: E402
                            normalize_keyword)


class FakeClock:
    def __init__(self, start):
        self.wall_t, self.mono_t = start, 1000.0

    def wall(self):
        return self.wall_t

    def mono(self):
        return self.mono_t

    def advance(self, sec):
        self.wall_t += sec; self.mono_t += sec

    def set_clock(self, delta):
        self.wall_t += delta


def make(ts=datetime(2026, 11, 23, 10, 0).timestamp(), **kw):
    clk = FakeClock(ts)
    c = Controller(State(**kw), wall=clk.wall, mono=clk.mono, tokens_per_week=2)
    return c, clk


def go(c, clk, sec):
    clk.advance(sec); c.tick()


class Migration(unittest.TestCase):
    def test_old_state_file_becomes_default_list(self):
        old = {"end_time": 5e9, "sites": ["ptt.cc"], "apps": ["steam.exe"],
               "schedules": [{"days": [0], "start": "09:00", "end": "10:00"}], "tokens_used": []}
        s = State.from_dict(old)
        self.assertEqual(s.lists[0]["sites"], ["ptt.cc"])
        self.assertEqual(s.lists[0]["keywords"], [])
        self.assertEqual(s.timers, {"default": 5e9})
        self.assertEqual(s.schedules[0]["list"], "default")
        d = s.to_dict()
        self.assertNotIn("sites", d)
        self.assertEqual(State.from_dict(d).lists, s.lists)       # 存檔再讀回來一樣


class MultiList(unittest.TestCase):
    def setUp(self):
        self.c, self.clk = make(sites=["ptt.cc"])
        self.work = self.c.save_list(None, "工作", ["instagram.com"], ["discord.exe"], ["youtube.com/shorts"])

    def test_only_selected_list_blocked(self):
        self.c.start(seconds=600, lists=[self.work])
        act = self.c.active()
        self.assertEqual(act, {"sites": ["instagram.com"], "apps": ["discord.exe"], "keywords": ["youtube.com/shorts"],
                               "exceptions": []})
        self.assertEqual(self.c.locked_lists(), [self.work])

    def test_locked_list_add_only_other_list_free(self):
        self.c.start(seconds=600, lists=[self.work])
        with self.assertRaises(RuleError):
            self.c.save_list(self.work, "工作", [], ["discord.exe"], ["youtube.com/shorts"])
        self.c.save_list(self.work, "工作", ["instagram.com", "x.com"], ["discord.exe"], ["youtube.com/shorts"])
        self.c.save_list("default", "預設清單", [], [], [])          # 沒鎖的清單可以清空
        with self.assertRaises(RuleError):
            self.c.delete_list(self.work)

    def test_delete_list_removes_its_schedules(self):
        self.c.set_schedules([{"days": [6], "start": "09:00", "end": "10:00", "list": self.work}])
        self.c.delete_list(self.work)
        self.assertEqual(self.c.s.schedules, [])
        with self.assertRaises(RuleError):
            self.c.delete_list("default")                         # 至少留一份

    def test_schedule_per_list(self):
        self.c.set_schedules([{"days": [0], "start": "09:00", "end": "11:00", "list": self.work}])
        self.assertEqual(self.c.locked_lists(), [self.work])
        self.assertNotIn("ptt.cc", self.c.active()["sites"])
        # 別的清單的定時（現在沒在鎖）可以刪；鎖定中清單的定時不能刪
        self.c.set_schedules([{"days": [0], "start": "09:00", "end": "11:00", "list": self.work},
                              {"days": [5], "start": "20:00", "end": "21:00", "list": "default"}])
        self.c.set_schedules([{"days": [0], "start": "09:00", "end": "11:00", "list": self.work}])
        with self.assertRaises(RuleError):
            self.c.set_schedules([])

    def test_empty_list_cannot_start(self):
        empty = self.c.save_list(None, "空", [], [], [])
        with self.assertRaises(RuleError):
            self.c.start(seconds=60, lists=[empty])


class OneOffReservation(unittest.TestCase):
    """預定封鎖：例如明天 13:00–16:00 做報告（測試時間：11/23 週一 10:00）。"""

    def setUp(self):
        self.c, self.clk = make(sites=["ptt.cc"])
        self.work = self.c.save_list(None, "報告", ["youtube.com"], [], [])
        self.sc = {"date": "2026-11-24", "start": "13:00", "end": "16:00", "list": self.work}

    def test_blocks_only_that_window_then_disappears(self):
        self.c.add_schedule(self.sc)
        self.assertFalse(self.c.locked)
        tomorrow_13 = datetime(2026, 11, 24, 13, 0).timestamp()
        self.assertAlmostEqual(self.c.next_schedule_start(), tomorrow_13, delta=1)
        go(self.c, self.clk, tomorrow_13 - self.clk.wall_t + 5)              # 明天 13:00
        self.assertEqual(self.c.locked_lists(), [self.work])
        self.assertIn("定時 11/24（二） 13:00–16:00：報告", self.c.reasons())
        with self.assertRaises(RuleError):
            self.c.set_schedules([])                                    # 進行中不能刪
        go(self.c, self.clk, 3 * 3600)                                  # 16:00 之後
        self.assertFalse(self.c.locked)
        self.assertEqual(self.c.s.schedules, [])                        # 結束後自動刪掉
        go(self.c, self.clk, 7 * 86400)
        self.assertFalse(self.c.locked)                                 # 只有那一天，下週不會再鎖

    def test_cancel_needs_unlock_ticket(self):
        self.c.add_schedule(self.sc)
        with self.assertRaises(RuleError):
            self.c.set_schedules([])                                    # 直接刪不行，要用解鎖券
        self.assertEqual(self.c.unlock_tokens_left(), 3)
        self.c.cancel_reservation(self.sc)
        self.assertEqual(self.c.s.schedules, [])
        self.assertEqual(self.c.unlock_tokens_left(), 2)
        self.assertEqual(self.c.tokens_left(), 2)                       # 一般重置券沒動（測試設定每週 2 張）

    def test_reschedule_is_cancel_then_add(self):
        self.c.add_schedule(self.sc)
        self.c.cancel_reservation(self.sc)
        self.c.add_schedule(dict(self.sc, start="14:00", end="17:00"))  # 新增不用券
        self.assertEqual([s["start"] for s in self.c.s.schedules], ["14:00"])

    def test_unlock_tickets_three_per_week_and_not_while_running(self):
        for d in ("2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"):
            self.c.add_schedule(dict(self.sc, date=d))
        for d in ("2026-11-24", "2026-11-25", "2026-11-26"):
            self.c.cancel_reservation(dict(self.sc, date=d))
        with self.assertRaises(RuleError):
            self.c.cancel_reservation(dict(self.sc, date="2026-11-27"))  # 本週用完 → 照計畫封鎖
        go(self.c, self.clk, datetime(2026, 11, 30, 9, 0).timestamp() - self.clk.wall_t)   # 下週一補充
        self.assertEqual(self.c.unlock_tokens_left(), 3)
        self.c.add_schedule(dict(self.sc, date="2026-11-30", start="09:00", end="12:00"))
        go(self.c, self.clk, 60)
        with self.assertRaises(RuleError):
            self.c.cancel_reservation(dict(self.sc, date="2026-11-30", start="09:00", end="12:00"))   # 已經開始
        self.assertEqual(self.c.unlock_tokens_left(), 3)

    def test_weekly_schedules_unaffected(self):
        self.c.set_schedules([{"days": [5], "start": "20:00", "end": "21:00", "list": self.work}])
        self.c.set_schedules([])                                        # 每週固定的照舊（沒在鎖就能刪）

    def test_past_and_duplicate_rejected(self):
        with self.assertRaises(RuleError):
            self.c.add_schedule(dict(self.sc, date="2026-11-23", start="08:00", end="09:00"))   # 今天早上已經過了
        self.c.add_schedule(dict(self.sc, date="2026-11-23", start="09:00", end="11:00"))      # 進行中的可以加
        self.assertEqual(self.c.locked_lists(), [self.work])
        self.c.add_schedule(self.sc)
        with self.assertRaises(RuleError):
            self.c.add_schedule(self.sc)

    def test_overnight_and_token(self):
        self.c.add_schedule(dict(self.sc, start="23:00", end="01:00"))
        go(self.c, self.clk, datetime(2026, 11, 25, 0, 30).timestamp() - self.clk.wall_t)   # 隔天 00:30 還在鎖
        self.assertTrue(self.c.locked)
        self.c.use_token()                                              # 重置券跳過這一段
        self.assertFalse(self.c.locked)


class Keywords(unittest.TestCase):
    def test_matching(self):
        kw = normalize_keyword("https://www.YouTube.com/shorts/")
        self.assertEqual(kw, "youtube.com/shorts")
        self.assertTrue(url_matches_keyword("youtube.com/shorts/abc123", kw))
        self.assertTrue(url_matches_keyword("https://m.youtube.com/shorts/x", kw))
        self.assertFalse(url_matches_keyword("youtube.com/watch?v=1", kw))
        self.assertFalse(url_matches_keyword("notyoutube.com/shorts", kw))
        self.assertTrue(url_matches_keyword("google.com/search?q=gaming", "gaming"))
        self.assertFalse(url_matches_keyword("google.com/search?q=work", "gaming"))


class Pomodoro(unittest.TestCase):
    def test_cycle(self):
        c, clk = make(sites=["a.com"])
        c.start_pomodoro(25, 5, 2)
        self.assertTrue(c.locked)
        self.assertAlmostEqual(c.remaining(), 25 * 60, delta=2)
        go(c, clk, 25 * 60 + 1)
        self.assertFalse(c.locked)                                 # 休息
        self.assertIn("休息中", c.reasons()[0])
        go(c, clk, 5 * 60)
        self.assertTrue(c.locked)                                  # 第 2 輪專注
        self.assertIn("第 2/2 輪專注中", c.reasons()[0])
        go(c, clk, 25 * 60)
        self.assertFalse(c.locked)
        self.assertIsNone(c.s.pomodoro)                            # 最後一輪後直接結束，沒有休息

    def test_no_second_pomodoro_and_token_ends_it(self):
        c, clk = make(sites=["a.com"])
        c.start_pomodoro(25, 5, 4)
        with self.assertRaises(RuleError):
            c.start_pomodoro(10, 5, 1)
        c.use_token()
        self.assertIsNone(c.s.pomodoro)
        self.assertFalse(c.locked)

    def test_clock_jump(self):
        c, clk = make(sites=["a.com"])
        c.start_pomodoro(25, 5, 1)
        clk.set_clock(3600); c.tick()
        self.assertTrue(c.locked)


class Allowance(unittest.TestCase):
    def setUp(self):
        self.c, self.clk = make(sites=["ptt.cc"], allowance_reset="00:00")   # 這組測試用午夜重置
        self.c.set_allowances([{"kind": "site", "target": "youtube.com", "minutes": 30},
                               {"kind": "app", "target": "steam", "minutes": 60}])

    def use(self, sites=None, apps=None, minutes=1):
        for _ in range(minutes):
            self.c.add_usage({k: 60 for k in (sites or [])}, {k: 60 for k in (apps or [])})

    def test_exhausted_blocks_until_midnight(self):
        self.use(sites=["m.youtube.com"], minutes=29)
        self.assertFalse(self.c.enforcing)
        self.use(sites=["youtube.com"], minutes=1)
        self.assertTrue(self.c.enforcing)
        self.assertFalse(self.c.locked)                            # 額度不算「清單鎖定」
        self.assertEqual(self.c.active()["sites"], ["youtube.com"])
        self.assertAlmostEqual(self.c.remaining(), 14 * 3600, delta=2)   # 10:00 → 午夜
        go(self.c, self.clk, 14 * 3600 + 5)                        # 隔天
        self.assertFalse(self.c.enforcing)

    def test_app_allowance(self):
        self.use(apps=["steam.exe"], minutes=60)
        self.assertEqual(self.c.active()["apps"], ["steam.exe"])

    def test_clock_forward_does_not_reset(self):
        self.use(sites=["youtube.com"], minutes=30)
        self.clk.set_clock(+24 * 3600); self.c.tick()              # 把日期調到明天
        self.assertTrue(self.c.enforcing)

    def test_tighten_now_loosen_tomorrow(self):
        r = self.c.set_allowances([{"kind": "site", "target": "youtube.com", "minutes": 10},
                                   {"kind": "app", "target": "steam.exe", "minutes": 120}])
        mins = {a["target"]: a["minutes"] for a in self.c.s.allowances}
        self.assertEqual(mins, {"youtube.com": 10, "steam.exe": 60})   # 收緊立即，放寬還沒
        self.assertIsNotNone(r["pending"])
        go(self.c, self.clk, 14 * 3600 + 5)
        mins = {a["target"]: a["minutes"] for a in self.c.s.allowances}
        self.assertEqual(mins, {"youtube.com": 10, "steam.exe": 120})  # 隔天生效

    def test_remove_takes_effect_tomorrow(self):
        self.c.set_allowances([])
        self.assertEqual(len(self.c.s.allowances), 2)
        go(self.c, self.clk, 14 * 3600 + 5)
        self.assertEqual(self.c.s.allowances, [])

    def test_block_token_does_not_unlock_allowance(self):
        self.use(sites=["youtube.com"], minutes=30)
        with self.assertRaises(RuleError):
            self.c.use_token()                                     # 一般重置券不能拿來解額度
        self.assertEqual(self.c.tokens_left(), 2)
        self.assertTrue(self.c.enforcing)

    def test_allowance_token_gives_full_allowance_again(self):
        self.use(sites=["youtube.com"], minutes=10)
        with self.assertRaises(RuleError):
            self.c.use_allowance_token("site", "youtube.com")      # 還沒用完不能用
        self.use(sites=["youtube.com"], minutes=20)
        self.assertTrue(self.c.enforcing)
        self.c.use_allowance_token("site", "youtube.com")
        self.assertFalse(self.c.enforcing)
        a = next(x for x in self.c.status()["allowances"] if x["target"] == "youtube.com")
        self.assertEqual((a["used"], a["resets"]), (0, 1))
        self.assertEqual(self.c.allowance_raw_used(a), 30 * 60)    # 使用時間統計照實記錄
        self.use(sites=["youtube.com"], minutes=29)
        self.assertFalse(self.c.enforcing)
        self.use(sites=["youtube.com"], minutes=1)
        self.assertTrue(self.c.enforcing)                          # 再用滿一整份才封鎖
        go(self.c, self.clk, 14 * 3600 + 5)
        self.assertEqual(self.c.allowance_used(a), 0)              # 隔天重新計算，不受昨天的券影響

    def test_allowance_tokens_three_per_week(self):
        for i in range(3):
            self.use(sites=["youtube.com"], minutes=30)
            self.c.use_allowance_token("site", "youtube.com")
        self.assertEqual(self.c.allowance_tokens_left(), 0)
        self.use(sites=["youtube.com"], minutes=30)
        with self.assertRaises(RuleError):
            self.c.use_allowance_token("site", "youtube.com")      # 用完只能學習換時間
        n = self.c.earn_open("site", "youtube.com", "quiz")         # 換時間照樣可以用
        self.assertTrue(n)
        self.assertEqual(self.c.tokens_left(), 2)                  # 跟一般重置券分開算
        go(self.c, self.clk, 7 * 86400)                            # 下週一補充
        self.assertEqual(self.c.allowance_tokens_left(), 3)

    def test_bogus_usage_ignored(self):
        self.c.add_usage({"youtube.com": 99999}, {})
        self.assertFalse(self.c.enforcing)


class AllowanceResetTime(unittest.TestCase):
    """預設每天 07:00 重置。"""
    def setUp(self):
        self.c, self.clk = make(datetime(2026, 11, 23, 22, 0).timestamp(), sites=["a.com"])   # 週一 22:00
        self.c.tick()
        self.c.set_allowances([{"kind": "site", "target": "youtube.com", "minutes": 30}])

    def use(self, minutes):
        for _ in range(minutes):
            self.c.add_usage({"youtube.com": 60}, {})

    def test_default_is_7am(self):
        self.assertEqual(self.c.s.allowance_reset, "07:00")
        self.assertEqual(self.c.status()["allowance_reset"], "07:00")

    def test_past_midnight_still_same_allowance_day(self):
        self.use(20)
        go(self.c, self.clk, 3 * 3600)                        # 凌晨 01:00
        self.use(10)
        self.assertTrue(self.c.enforcing)                     # 20 + 10 分鐘算同一天 → 用完
        self.assertAlmostEqual(self.c.remaining(), 6 * 3600, delta=2)   # 封鎖到 07:00
        go(self.c, self.clk, 6 * 3600 + 5)                    # 07:00 過後
        self.assertFalse(self.c.enforcing)

    def test_change_reset_time_applies_after_next_reset(self):
        self.use(30)
        self.assertTrue(self.c.enforcing)
        self.assertEqual(self.c.set_allowance_reset("21:00"), "21:00")   # 想調到現在之前「立刻重置」
        self.c.tick()
        self.assertTrue(self.c.enforcing)                     # 不會馬上生效
        self.assertEqual(self.c.s.allowance_reset, "07:00")
        go(self.c, self.clk, 9 * 3600 + 5)                    # 隔天 07:00 照舊重置 → 新時間這時才生效
        self.assertFalse(self.c.enforcing)
        self.assertEqual(self.c.s.allowance_reset, "21:00")
        self.assertIsNone(self.c.s.allowance_reset_next)

    def test_same_value_clears_pending(self):
        self.c.set_allowance_reset("06:00")
        self.assertIsNone(self.c.set_allowance_reset("07:00"))
        self.assertIsNone(self.c.s.allowance_reset_next)

    def test_loosen_waits_until_7am(self):
        self.c.set_allowances([{"kind": "site", "target": "youtube.com", "minutes": 90}])
        go(self.c, self.clk, 3 * 3600)                        # 凌晨 01:00：還沒過重置時間
        self.assertEqual(self.c.s.allowances[0]["minutes"], 30)
        go(self.c, self.clk, 6 * 3600 + 5)                    # 07:00 後
        self.assertEqual(self.c.s.allowances[0]["minutes"], 90)


class AllowanceProfiles(unittest.TestCase):
    """額度方案：平日 / 假日自動切換、臨時切換（考試週）。預設 07:00 重置。"""
    def setUp(self):
        self.c, self.clk = make(datetime(2026, 11, 26, 10, 0).timestamp(), sites=["a.com"])   # 週四 10:00
        c = self.c
        c.save_profile("default", "平日", [{"kind": "site", "target": "youtube.com", "minutes": 30}])
        self.weekend = c.save_profile(None, "假日", [{"kind": "site", "target": "youtube.com", "minutes": 90}])
        self.exam = c.save_profile(None, "考試週", [{"kind": "site", "target": "youtube.com", "minutes": 10},
                                                    {"kind": "app", "target": "masterduel.exe", "minutes": 1}])
        c.set_profile_days(["default"] * 5 + [self.weekend] * 2)

    def minutes(self):
        return {a["target"]: a["minutes"] for a in self.c.s.allowances}

    def test_migration_from_old_allowances(self):
        s = State.from_dict({"allowances": [{"kind": "site", "target": "x.com", "minutes": 20}]})
        self.assertEqual(s.allowance_profiles[0]["items"], [{"kind": "site", "target": "x.com", "minutes": 20}])
        self.assertEqual(s.profile_days, ["default"] * 7)

    def test_weekday_weekend_switch_at_reset(self):
        self.assertEqual(self.minutes(), {"youtube.com": 30})
        go(self.c, self.clk, 36 * 3600)                      # 週五 22:00 → 還是平日
        self.assertEqual(self.minutes(), {"youtube.com": 30})
        go(self.c, self.clk, 9 * 3600 + 5)                   # 週六 07:00 後 → 假日方案
        self.assertEqual(self.minutes(), {"youtube.com": 90})
        self.assertEqual(self.c.status()["active_profile"], self.weekend)

    def test_stricter_override_immediate_and_expires(self):
        self.c.set_profile_override(self.exam, "2026-11-27")    # 考試週到週五
        self.assertEqual(self.minutes(), {"youtube.com": 10, "masterduel.exe": 1})   # 更嚴 → 立即生效
        go(self.c, self.clk, 45 * 3600 + 5)                  # 週六 07:00 後：過了結束日 → 回到假日方案
        self.assertEqual(self.minutes(), {"youtube.com": 90})
        self.assertIsNone(self.c.s.profile_override)

    def test_looser_switch_waits_until_next_reset(self):
        self.c.set_profile_override(self.weekend, "2026-11-30")  # 平日想臨時改用假日（比較鬆）
        self.assertEqual(self.minutes(), {"youtube.com": 30})   # 今天不變
        self.assertEqual(self.c.pending_allowances()["profile"], self.weekend)
        go(self.c, self.clk, 21 * 3600 + 5)                  # 隔天 07:00
        self.assertEqual(self.minutes(), {"youtube.com": 90})

    def test_cancel_override_loosening_waits(self):
        self.c.set_profile_override(self.exam, "2026-12-15")
        self.c.set_profile_override(None)                     # 想取消考試週
        self.assertEqual(self.minutes(), {"youtube.com": 10, "masterduel.exe": 1})   # 今天還是考試週的嚴格額度
        go(self.c, self.clk, 21 * 3600 + 5)
        self.assertEqual(self.minutes(), {"youtube.com": 30})

    def test_editing_inactive_profile_does_not_touch_today(self):
        self.c.save_profile(self.weekend, "假日", [{"kind": "site", "target": "youtube.com", "minutes": 5}])
        self.assertEqual(self.minutes(), {"youtube.com": 30})   # 今天用平日方案

    def test_delete_rules(self):
        with self.assertRaises(RuleError):
            self.c.delete_profile(self.weekend)                # 假日還在用
        self.c.set_profile_override(self.exam, "2026-11-30")
        with self.assertRaises(RuleError):
            self.c.delete_profile(self.exam)                   # 臨時使用中
        self.c.set_profile_override(None)
        self.c.delete_profile(self.exam)
        self.assertEqual(len(self.c.s.allowance_profiles), 2)

    def test_override_validation(self):
        with self.assertRaises(RuleError):
            self.c.set_profile_override(self.exam, "2026-11-01")   # 過去的日期


class EarnByVideo(unittest.TestCase):
    def setUp(self):
        self.c, self.clk = make(sites=["a.com"])
        self.c.set_allowances([{"kind": "site", "target": "youtube.com", "minutes": 30},
                               {"kind": "app", "target": "steam.exe", "minutes": 30}])
        for _ in range(15):
            self.c.add_usage({"youtube.com": 120}, {})        # YouTube 用完
        self.assertTrue(self.c.enforcing)

    def start(self):
        n = self.c.earn_open("site", "youtube.com")
        self.c.earn_choose(n, "dQw4w9WgXcQ", "Some Kurzgesagt video")
        return n

    def watch(self, n, seconds, duration=600, start_at=0.0, visible=True, playing=True, step=5):
        cur = start_at
        r = None
        for _ in range(int(seconds / step)):
            self.clk.advance(step)
            cur += step if playing else 0
            r = self.c.earn_heartbeat(n, playing, visible, min(cur, duration), duration)
            if r["state"] == "done":
                break
        return r, cur

    def test_full_watch_gives_bonus_to_target_only(self):
        n = self.start()
        self.c.earn_heartbeat(n, True, True, 0, 600)
        r, _ = self.watch(n, 605)
        self.assertEqual(r["state"], "done")
        yt = next(a for a in self.c.s.allowances if a["target"] == "youtube.com")
        st = next(a for a in self.c.s.allowances if a["target"] == "steam.exe")
        self.assertEqual(self.c.earn_bonus(yt), 30)
        self.assertEqual(self.c.earn_bonus(st), 0)
        self.assertFalse(self.c.enforcing)                    # 30 + 30 分 > 已用 30 分 → 解除
        self.assertEqual(self.c.earn_left(), 1)
        self.assertFalse(self.c.earn_active())

    def test_seeking_to_end_does_not_count(self):
        n = self.start()
        self.c.earn_heartbeat(n, True, True, 0, 600)
        self.clk.advance(5)
        r = self.c.earn_heartbeat(n, True, True, 595, 600)    # 直接拉到結尾
        self.assertEqual(r["state"], "watching")
        self.assertLess(r["watched"], 10)

    def test_hidden_or_paused_time_not_counted(self):
        n = self.start()
        self.c.earn_heartbeat(n, True, True, 0, 600)
        r, _ = self.watch(n, 300, visible=False)              # 切到別的視窗
        self.assertEqual(r["watched"], 0)
        r, _ = self.watch(n, 300, playing=False)              # 暫停
        self.assertEqual(r["watched"], 0)

    def test_long_gap_capped(self):
        n = self.start()
        self.c.earn_heartbeat(n, True, True, 0, 600)
        self.clk.advance(3600)                                # 睡眠一小時後才回報
        r = self.c.earn_heartbeat(n, True, True, 10, 600)
        self.assertLessEqual(r["watched"], 7)

    def test_short_video_rejected(self):
        n = self.start()
        r = self.c.earn_heartbeat(n, True, True, 0, 59)
        self.assertEqual(r["state"], "too_short")

    def test_daily_limit_and_reset(self):
        for _ in range(2):
            n = self.start()
            self.c.earn_heartbeat(n, True, True, 0, 300)
            self.watch(n, 305, duration=300)
        with self.assertRaises(RuleError):
            self.c.earn_open("site", "youtube.com")           # 每天最多 2 次
        go(self.c, self.clk, 24 * 3600)                       # 隔天
        self.assertEqual(self.c.earn_left(), 2)
        yt = next(a for a in self.c.s.allowances if a["target"] == "youtube.com")
        self.assertEqual(self.c.earn_bonus(yt), 0)            # 加時只算當天

    def test_session_expires_and_nonce_checked(self):
        n = self.start()
        with self.assertRaises(RuleError):
            self.c.earn_heartbeat("wrong", True, True, 0, 600)
        self.clk.advance(4 * 3600)
        with self.assertRaises(RuleError):
            self.c.earn_heartbeat(n, True, True, 0, 600)

    def test_target_must_exist(self):
        with self.assertRaises(RuleError):
            self.c.earn_open("site", "netflix.com")


class EarnByQuiz(unittest.TestCase):
    def setUp(self):
        import random
        self.c, self.clk = make(sites=["a.com"])
        self.c.set_allowances([{"kind": "site", "target": "youtube.com", "minutes": 30}])
        for _ in range(15):
            self.c.add_usage({"youtube.com": 120}, {})
        self.rng = random.Random(7)

    def open_quiz(self):
        n = self.c.earn_open("site", "youtube.com", "quiz")
        qs = self.c.quiz_start(n, self.rng)
        return n, qs, list(self.c.earn["answers"])

    def test_questions_shape_and_no_answers_leaked(self):
        n, qs, _ = self.open_quiz()
        self.assertEqual(len(qs), 10)
        self.assertTrue(all(len(q["options"]) == 4 and set(q) == {"prompt", "options"} for q in qs))
        self.assertFalse(self.c.earn_video_active())          # 測驗不會放行 YouTube

    def test_pass_grants_bonus(self):
        n, qs, ans = self.open_quiz()
        self.clk.advance(40)
        r = self.c.quiz_submit(n, ans[:8] + [(a + 1) % 4 for a in ans[8:]])   # 答對 8 題
        self.assertTrue(r["passed"])
        self.assertEqual(r["correct"], 8)
        self.assertFalse(self.c.enforcing)
        self.assertEqual(self.c.earn_left(), 1)

    def test_fail_starts_cooldown(self):
        n, qs, ans = self.open_quiz()
        self.clk.advance(40)
        r = self.c.quiz_submit(n, ans[:7] + [(a + 1) % 4 for a in ans[7:]])   # 7 題
        self.assertFalse(r["passed"])
        self.assertTrue(self.c.enforcing)
        with self.assertRaises(RuleError):
            self.c.earn_open("site", "youtube.com", "quiz")   # 10 分鐘內不能再考
        self.c.earn_open("site", "youtube.com", "video")      # 但可以改看影片
        self.c.earn_cancel()
        self.clk.advance(601)
        self.c.earn_open("site", "youtube.com", "quiz")
        self.assertEqual(self.c.earn_left(), 2)               # 沒通過不扣次數

    def test_too_fast_is_rejected(self):
        n, qs, ans = self.open_quiz()
        self.clk.advance(12)                                  # 10 題 12 秒 → 太快
        r = self.c.quiz_submit(n, ans)
        self.assertTrue(r["too_fast"])
        self.assertFalse(r["passed"])

    def test_review_contains_correct_answers(self):
        n, qs, ans = self.open_quiz()
        self.clk.advance(40)
        r = self.c.quiz_submit(n, [0] * 10)
        self.assertEqual([x["answer"] for x in r["review"]], ans)


SAMPLE_BBC = """<title>BBC Learning English - 6 Minute English / Is Gen Z getting less intelligent?</title>
<a href="https://downloads.bbc.co.uk/learningenglish/features/6min/x_download_.mp3">mp3</a>
<h3>This week's question</h3><p>How many 15-year-olds take PISA?</p>
<p>a) 250,000<br />b) 500,000? or,<br />c) 750,000</p><p>Listen to the programme to hear the answer.</p>
<h3>Vocabulary</h3>
<p><strong>disruption</strong><br />disturbance that interrupts something<br />&nbsp;<br /><strong>the elephant in the room</strong><br />something obvious that nobody talks about<br />&nbsp;<br />
<strong>deteriorate</strong><br />get worse<br />&nbsp;<br /><strong>steep drop</strong><br />big fall<br />&nbsp;<br />
<strong>blanket ban</strong><br />rule that covers everyone without exceptions<br />&nbsp;<br /><strong>put (someone) at ease</strong><br />make someone relaxed</p>
<p><strong>TRANSCRIPT</strong></p><p><strong>Phil</strong><br />Hello. Exams caused a lot of <strong>disruption</strong> for students this year, honestly.<br />&nbsp;<br />
<strong>Georgie<br /></strong>Scores started to deteriorate after the pandemic, said the report.
Many schools introduced a blanket ban on phones in classrooms last year. A good teacher can put nervous students at ease very quickly.
Let's recap the vocabulary, starting with disruption, which means stopping things.</p>
<p>Latest 6 Minute English</p>"""


class EarnByBBC(unittest.TestCase):
    def setUp(self):
        import random
        from focuslock.earn import parse_bbc_episode
        self.ep = parse_bbc_episode(SAMPLE_BBC, "https://www.bbc.co.uk/x")
        self.c, self.clk = make(sites=["a.com"])
        self.c.set_allowances([{"kind": "site", "target": "youtube.com", "minutes": 30}])
        for _ in range(15):
            self.c.add_usage({"youtube.com": 120}, {})
        self.n = self.c.earn_open("site", "youtube.com", "bbc")
        self.c.earn_choose_bbc(self.n, self.ep, random.Random(4))

    def listen(self, seconds=380, duration=375):
        self.c.earn_heartbeat(self.n, True, True, 0, duration)
        r, cur = None, 0
        for _ in range(int(seconds / 5)):
            self.clk.advance(5); cur += 5
            r = self.c.earn_heartbeat(self.n, True, True, min(cur, duration), duration)
            if r["state"] != "watching":
                break
        return r

    def test_parse_sample(self):
        ep = self.ep
        self.assertEqual(ep["title"], "Is Gen Z getting less intelligent?")
        self.assertTrue(ep["mp3"].endswith(".mp3"))
        self.assertEqual(ep["options"], ["250,000", "500,000", "750,000"])
        self.assertEqual([t for t, _ in ep["vocab"]][:3], ["disruption", "the elephant in the room", "deteriorate"])
        self.assertEqual(len(ep["vocab"]), 6)                       # 主持人名字（粗體）不會被當成單字
        self.assertNotIn("recap", ep["transcript"][-30:])

    def test_cloze_skips_recap_and_handles_someone(self):
        from focuslock.earn import cloze_sentences
        cz = {c["answer"]: c["sentence"] for c in cloze_sentences(self.ep["transcript"], self.ep["vocab"], limit=10)}
        self.assertIn("put (someone) at ease", cz)
        self.assertIn("_____", cz["put (someone) at ease"])
        self.assertNotIn("recap", " ".join(cz.values()))

    def test_quiz_only_after_listening(self):
        with self.assertRaises(RuleError):
            self.c.bbc_questions(self.n)
        r = self.listen()
        self.assertEqual(r["state"], "quiz")
        self.assertTrue(self.c.enforcing)                          # 聽完還沒加時
        qs = self.c.bbc_questions(self.n)
        self.assertGreaterEqual(len(qs), 6)
        self.assertTrue(all(set(q) == {"prompt", "options"} for q in qs))

    def test_pass_80_percent(self):
        self.listen()
        ans = list(self.c.earn["answers"])
        need = -(-len(ans) * 8 // 10)
        self.clk.advance(60)
        picks = ans[:need] + [(a + 1) % 4 for a in ans[need:]]
        r = self.c.bbc_submit(self.n, picks)
        self.assertTrue(r["passed"])
        self.assertFalse(self.c.enforcing)

    def test_fail_and_too_fast(self):
        self.listen()
        ans = list(self.c.earn["answers"])
        self.clk.advance(2)
        r = self.c.bbc_submit(self.n, ans)                          # 全對但太快
        self.assertTrue(r["too_fast"])
        self.assertFalse(r["passed"])
        with self.assertRaises(RuleError):
            self.c.earn_open("site", "youtube.com", "bbc")          # 冷卻中

    def test_listening_counts_in_background(self):
        self.c.earn_heartbeat(self.n, True, False, 0, 375)
        for i in range(1, 13):
            self.clk.advance(5)
            r = self.c.earn_heartbeat(self.n, True, False, i * 5, 375)   # 分頁不在最前面
        self.assertGreaterEqual(r["watched"], 55)                         # BBC 照樣計時
        self.clk.advance(5)
        r2 = self.c.earn_heartbeat(self.n, False, True, 60, 375)          # 暫停就不算
        self.assertAlmostEqual(r2["watched"], r["watched"])

    def test_transcript_passed_to_page(self):
        info = self.c.earn_info(self.n)
        self.assertTrue(info["bbc"]["transcript"])
        self.assertEqual([s for s, _ in info["bbc"]["transcript"]], ["Phil", "Georgie"])   # 兩種名字寫法都認得
        self.assertIn("disruption", info["bbc"]["transcript"][0][1])                     # 句中粗體單字留在內文
        self.assertIn("disruption", info["bbc"]["terms"])

    def test_abandon_quiz_is_fail(self):
        self.listen()
        self.c.earn_cancel(self.n)
        with self.assertRaises(RuleError):
            self.c.earn_open("site", "youtube.com", "quiz")


SAMPLE_ELLLO_PAGE = """<html><head><title>1507 Good Morning | ELLLO</title></head><body>
<iframe src="https://player.vimeo.com/video/123456789?h=1"></iframe>
<audio controls><source src="../../mp3/1507.mp3" type="audio/mpeg"></audio>
<script src="quiz/1507-quiz.js"></script>
<div class="transcript" id="transcript">
<p><strong>Todd</strong>: So how do you <span class="audionotes">wake up</span> in the morning?</p>
<p><strong>Meg:</strong> I use an alarm, but I <span class="audionotes">hit snooze</span> a lot.</p>
</div></body></html>"""

SAMPLE_ELLLO_QUIZ = """
questions[0] = "1) How does Meg wake up?";
choices[0][0] = "a) With an alarm";
choices[0][1] = "b) Naturally";
choices[0][2] = "c) Her dog";
answers[0] = 0;
questions[1] = "2) What does she hit a lot?";
choices[1][0] = "a) The wall";
choices[1][1] = "b) Snooze";
answers[1] = 1;
questions[2] = "3) Who asks the question?";
choices[2][0] = "a) Meg";
choices[2][1] = "b) Todd";
answers[2] = 1;
questions[3] = "4) Broken question with no choices";
answers[3] = 0;
"""


class EarnByELLLO(unittest.TestCase):
    def setUp(self):
        from focuslock.earn import parse_elllo_lesson, parse_elllo_quiz
        self.L = parse_elllo_lesson(SAMPLE_ELLLO_PAGE, "https://elllo.org/english/1501/1507-Todd.html")
        self.L["quiz"] = parse_elllo_quiz(SAMPLE_ELLLO_QUIZ)
        self.c, self.clk = make(sites=["a.com"])
        self.c.set_allowances([{"kind": "site", "target": "youtube.com", "minutes": 30}])
        for _ in range(15):
            self.c.add_usage({"youtube.com": 120}, {})
        self.n = self.c.earn_open("site", "youtube.com", "elllo")
        self.c.earn_choose_elllo(self.n, self.L)

    def test_parse(self):
        L = self.L
        self.assertEqual(L["title"], "1507 Good Morning | ELLLO")
        self.assertEqual(L["mp3"], "https://elllo.org/mp3/1507.mp3")
        self.assertEqual(L["vimeo"], "123456789")
        self.assertEqual(L["quiz_js"], "https://elllo.org/english/1501/quiz/1507-quiz.js")
        self.assertEqual(L["transcript_lines"][0][0], "Todd")
        self.assertEqual(L["transcript_lines"][1], ["Meg", "I use an alarm, but I hit snooze a lot."])
        self.assertEqual(L["terms"], ["wake up", "hit snooze"])
        self.assertEqual(len(L["quiz"]), 3)                           # 沒有選項的題目會被丟掉
        self.assertEqual(L["quiz"][0], {"prompt": "How does Meg wake up?",
                                        "options": ["With an alarm", "Naturally", "Her dog"], "answer": 0})

    def test_page_info_uses_vimeo(self):
        info = self.c.earn_info(self.n)
        self.assertEqual(info["lesson"]["media"], "vimeo")
        self.assertEqual(info["lesson"]["source"], "ELLLO")
        self.assertEqual(info["bonus"], 15)

    def test_listen_then_pass_gives_15_minutes(self):
        with self.assertRaises(RuleError):
            self.c.bbc_questions(self.n)
        dur = 120
        self.c.earn_heartbeat(self.n, True, False, 0, dur)            # 背景播放也算
        cur, r = 0, None
        for _ in range(40):
            self.clk.advance(5); cur = min(cur + 5, dur)
            r = self.c.earn_heartbeat(self.n, True, False, cur, dur)
            if r["state"] != "watching":
                break
        self.assertEqual(r["state"], "quiz")
        self.assertEqual(len(self.c.bbc_questions(self.n)), 3)
        self.clk.advance(60)
        res = self.c.bbc_submit(self.n, [0, 1, 1])
        self.assertTrue(res["passed"])
        self.assertEqual(res["bonus"], 15)
        self.assertFalse(self.c.enforcing)

    def test_level_filter_skips_a1_a2(self):
        from focuslock.earn import filter_elllo_levels
        side = '<a href="../../english/1501/1507-Todd.htm">featured</a>'          # 每個等級頁都有的側欄連結
        pages = {
            "A1": side + '<a href="../../video/A1BEG/A1-001-SARAH.htm">a</a>',
            "A2": side + '<a href="../../english/1451/1460-Easy.htm">b</a>',
            "B1": side + '<a href="../../english/1451/1486-Shantel.htm">c</a><a href="../../english/1451/1460-Easy.htm">dup</a>'
                       '<a href="../../video/A2ELEM/A2-003-X.htm">mislabelled</a>',
            "B2": '<a href="../../video/B2INT/B2-009-ARTHUR.htm">d</a><a href="../../english/1451/1486-Shantel.htm">c</a>',
        }
        self.assertEqual(filter_elllo_levels(pages), [
            "https://elllo.org/english/1451/1486-Shantel.htm",
            "https://elllo.org/video/B2INT/B2-009-ARTHUR.htm"])

    def test_too_few_questions_rejected(self):
        n2 = self.n
        with self.assertRaises(RuleError):
            self.c.earn_choose_elllo(n2, dict(self.L, quiz=self.L["quiz"][:2]))


class RandomVideoPick(unittest.TestCase):
    def test_pick_in_range(self):
        import random
        from unittest import mock
        from focuslock import earn as E
        vids = [{"id": f"vid{i:08d}", "title": f"T{i}", "published": ""} for i in range(10)]
        lengths = {v["id"]: (100 if i < 7 else 600) for i, v in enumerate(vids)}   # 只有 3 部在 5～15 分鐘
        with mock.patch.object(E, "fetch_videos", lambda cid: vids), \
             mock.patch.object(E, "video_length", lambda vid: lengths[vid]):
            for seed in range(5):
                v = E.pick_random([{"id": "c", "name": "TED-Ed"}], 300, 900, tries=10, rng=random.Random(seed))
                self.assertEqual(v["length"], 600)
                self.assertEqual(v["channel"], "TED-Ed")
            self.assertIsNone(E.pick_random([{"id": "c", "name": "x"}], 1000, 2000, rng=random.Random(1)))

    def test_old_state_gets_ted_ed(self):
        s = State.from_dict({"earn_channels": [{"id": "UCsXVk37bltHxD1rDPwtNM8Q", "name": "Kurzgesagt"}]})
        self.assertIn("TED-Ed", [c["name"] for c in s.earn_channels])


class Exceptions(unittest.TestCase):
    def test_normalize_and_match(self):
        from focuslock.core import normalize_exception as N, url_is_excepted as X
        self.assertEqual(N("file://*.*"), "file://")
        self.assertEqual(N("https://music.youtube.com/"), "music.youtube.com")
        self.assertEqual(N("youtube"), "")                          # 不是網域
        ex = ["music.youtube.com", "file://", "discord.com/developers"]
        self.assertTrue(X("music.youtube.com/watch?v=1", ex))
        self.assertFalse(X("youtube.com/watch?v=1", ex))
        self.assertTrue(X("C:/Users/me/gaming notes.pdf", ex))       # Chrome 顯示的本機檔案
        self.assertTrue(X("file:///C:/x.pdf", ex))
        self.assertTrue(X("discord.com/developers/docs", ex))
        self.assertFalse(X("discord.com/channels/1", ex))

    def test_cannot_add_while_blocking(self):
        c, _ = make(sites=["youtube.com"])
        c.set_exceptions(["music.youtube.com"])
        c.start(seconds=600)
        with self.assertRaises(RuleError):
            c.set_exceptions(["music.youtube.com", "studio.youtube.com"])
        c.set_exceptions([])                                         # 刪除可以
        self.assertEqual(c.s.exceptions, [])

    def test_excepted_usage_not_counted(self):
        c, _ = make()
        c.set_exceptions(["music.youtube.com"])
        c.set_allowances([{"kind": "site", "target": "youtube.com", "minutes": 1}])
        c.add_usage({"music.youtube.com": 120}, {})
        self.assertFalse(c.enforcing)                                # 聽音樂不算 YouTube 額度
        c.add_usage({"youtube.com": 60}, {})
        self.assertTrue(c.enforcing)

    def test_hosts_skip_excepted_subdomain(self):
        from focuslock.blockers import build_hosts_text
        t = build_hosts_text("", ["youtube.com"], exclude=["m.youtube.com", "file://"])
        self.assertIn("127.0.0.1 www.youtube.com", t)
        self.assertNotIn("m.youtube.com", t)


if __name__ == "__main__":
    unittest.main()
