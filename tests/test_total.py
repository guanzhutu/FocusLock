"""額度模式：每個方案同時存「各自額度」（items）和「共用總額度」（shared：自己的網站 / 程式清單＋總時間），
mode 決定哪一套在用。舊資料的 total（both / total_only）轉成 mode shared。"""
import random
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from focuslock import i18n  # noqa: E402
from focuslock.core import Controller, RuleError, State  # noqa: E402
from focuslock.notify import AllowanceNotifier  # noqa: E402
from test_features import go, make  # noqa: E402

YT = {"kind": "site", "target": "youtube.com", "minutes": 30}
STEAM = {"kind": "app", "target": "steam.exe", "minutes": 60}
M_YT = {"kind": "site", "target": "youtube.com"}
M_STEAM = {"kind": "app", "target": "steam.exe"}
M_X = {"kind": "site", "target": "x.com"}
NEXT_RESET = 21 * 3600 + 5          # 週一 10:00 → 週二 07:00 之後


class Base(unittest.TestCase):
    def setUp(self):
        self.c, self.clk = make(sites=["a.com"])            # 2026-11-23（週一）10:00，07:00 重置
        self.c.set_allowances([YT, STEAM])

    def use(self, site=None, app=None, minutes=1):
        for _ in range(minutes):
            self.c.add_usage({site: 60} if site else {}, {app: 60} if app else {})

    def blocked(self):
        act = self.c.active()
        return sorted(act["sites"] + act["apps"])

    def to_shared(self, minutes=60, members=(M_YT, M_STEAM)):
        """切到共用總額度：模式下次重置才換。"""
        self.c.set_profile_shared("default", minutes, list(members), "shared")
        self.assertEqual(self.c.s.allowance_mode, "items")              # 今天照舊
        go(self.c, self.clk, NEXT_RESET)
        self.assertEqual(self.c.s.allowance_mode, "shared")
        self.assertEqual(self.c.total_today()["minutes"], minutes)


class ItemsMode(Base):
    def test_default_is_items_and_old_behaviour(self):
        self.assertEqual(self.c.get_profile("default")["mode"], "items")
        self.assertIsNone(self.c.status()["allowance_total"])
        self.use(site="youtube.com", minutes=30)
        self.assertEqual(self.blocked(), ["youtube.com"])
        self.assertEqual(self.c.reasons(), ["額度用完：youtube.com"])

    def test_shared_list_ignored_in_items_mode(self):
        """共用總額度的清單（含只在那裡的網站）在各自額度模式下完全不算。"""
        self.c.set_profile_shared("default", 10, [M_X, M_YT])
        self.use(site="x.com", minutes=60)
        self.use(site="youtube.com", minutes=20)
        self.assertEqual(self.blocked(), [])
        self.assertIsNone(self.c.total_today())


class SharedMode(Base):
    def test_only_members_count_and_block(self):
        self.to_shared(60, [M_YT, M_X])                                  # steam 不在共用清單
        self.use(app="steam.exe", minutes=120)                           # 各自額度 60 分不算、也不算進總額度
        self.assertFalse(self.c.enforcing)
        self.assertEqual(self.c.total_used(), 0)
        self.use(site="youtube.com", minutes=45)                         # 超過 YouTube 自己的 30 分也沒關係
        self.assertFalse(self.c.enforcing)
        self.use(site="x.com", minutes=15)
        self.assertEqual(self.blocked(), ["x.com", "youtube.com"])
        self.assertEqual(self.c.reasons(), ["共用總額度用完"])
        self.assertAlmostEqual(self.c.remaining(), self.c.next_allowance_reset() - self.c.now(), delta=1)   # 到下次重置
        go(self.c, self.clk, 86400)
        self.assertEqual(self.blocked(), [])

    def test_status_lists_members(self):
        self.to_shared(60, [M_YT, M_X])
        self.use(site="youtube.com", minutes=10)
        st = self.c.status()
        self.assertEqual(st["allowance_mode"], "shared")
        self.assertEqual([a["target"] for a in st["allowances"]], ["youtube.com", "x.com"])
        yt = st["allowances"][0]
        self.assertEqual((yt["enforced"], yt["own_out"], yt["exhausted"], yt["used"]), (False, False, False, 600))
        self.assertEqual(st["allowance_total"]["used"], 600)
        self.assertEqual(st["allowance_total"]["items"], [M_YT, M_X])
        self.assertEqual([a["target"] for a in st["allowance_items"]], ["youtube.com", "steam.exe"])

    def test_exceptions_not_counted(self):
        self.c.set_exceptions(["music.youtube.com"])
        self.to_shared(10, [M_YT])
        self.use(site="music.youtube.com", minutes=20)
        self.assertEqual(self.c.total_used(), 0)
        self.assertFalse(self.c.enforcing)

    def test_item_ticket_and_item_earn_refused(self):
        self.to_shared(60)
        self.use(site="youtube.com", minutes=60)
        with self.assertRaises(RuleError):
            self.c.use_allowance_token("site", "youtube.com")
        with self.assertRaises(RuleError):
            self.c.earn_open("site", "youtube.com", "quiz")
        self.assertEqual(self.c.allowance_tokens_left(), 3)


class ModeSwitch(Base):
    def test_items_to_shared_waits_for_reset(self):
        self.c.set_profile_shared("default", 30, [M_YT, M_STEAM], "shared")
        nxt = self.c.pending_allowances()
        self.assertEqual((nxt["mode"], nxt["shared"]["minutes"]), ("shared", 30))
        self.use(site="youtube.com", minutes=30)
        self.assertEqual(self.blocked(), ["youtube.com"])                # 今天還是各自額度
        go(self.c, self.clk, NEXT_RESET)
        self.assertIsNone(self.c.pending_allowances())
        self.use(app="steam.exe", minutes=30)
        self.assertEqual(self.blocked(), ["steam.exe", "youtube.com"])

    def test_shared_to_items_waits_for_reset(self):
        self.to_shared(60)
        self.c.save_profile("default", "預設", [YT, STEAM], mode="items")
        self.assertEqual(self.c.s.allowance_mode, "shared")
        self.assertEqual(self.c.pending_allowances()["mode"], "items")
        go(self.c, self.clk, 86400)
        self.assertEqual(self.c.s.allowance_mode, "items")
        self.assertIsNone(self.c.total_today())

    def test_switch_back_same_day_cancels_pending(self):
        self.c.save_profile("default", "預設", [YT, STEAM], mode="shared")
        self.c.save_profile("default", "預設", [YT, STEAM], mode="items")
        self.assertIsNone(self.c.pending_allowances())

    def test_validation(self):
        with self.assertRaises(RuleError):
            self.c.set_profile_shared("default", 2000)
        with self.assertRaises(RuleError):
            self.c.set_profile_shared("default", 60, mode="weird")
        with self.assertRaises(RuleError):
            self.c.set_profile_shared("default", 60, [{"kind": "app", "target": "svchost.exe"}])


class TightenLoosen(Base):
    def setUp(self):
        super().setUp()
        self.to_shared(120, [M_YT])

    def test_minutes_tighten_now_loosen_at_reset(self):
        self.c.set_profile_shared("default", 60)
        self.assertEqual(self.c.total_today()["minutes"], 60)            # 減少 = 立即
        self.c.set_profile_shared("default", 180)
        self.assertEqual(self.c.total_today()["minutes"], 60)            # 增加 = 下次重置
        self.assertEqual(self.c.pending_allowances()["shared"]["minutes"], 180)
        go(self.c, self.clk, 86400)
        self.assertEqual(self.c.total_today()["minutes"], 180)
        self.assertIsNone(self.c.pending_allowances())

    def test_add_member_now_remove_at_reset(self):
        self.c.set_profile_shared("default", items=[M_YT, M_STEAM])     # 新增成員 = 收緊，立即算
        self.assertEqual(self.c.shared_members(), [M_YT, M_STEAM])
        self.use(app="steam.exe", minutes=120)
        self.assertTrue(self.c.total_exhausted())
        self.assertEqual(self.blocked(), ["steam.exe", "youtube.com"])
        self.c.set_profile_shared("default", items=[M_YT])              # 拿掉 = 放寬，今天還在
        self.assertEqual(self.c.shared_members(), [M_YT, M_STEAM])
        self.assertTrue(self.c.enforcing)
        self.assertEqual(self.c.pending_allowances()["shared"]["items"], [M_YT])
        go(self.c, self.clk, 86400)
        self.assertEqual(self.c.shared_members(), [M_YT])
        self.use(app="steam.exe", minutes=200)
        self.assertFalse(self.c.enforcing)

    def test_items_edits_do_not_touch_shared_today(self):
        self.c.save_profile("default", "預設", [dict(YT, minutes=5)])     # 各自額度清單改了，今天是共用模式
        self.use(site="youtube.com", minutes=10)
        self.assertFalse(self.c.enforcing)
        self.assertEqual(self.c.total_today()["minutes"], 120)


class TicketAndEarn(Base):
    def test_ticket_on_total(self):
        self.to_shared(40)
        with self.assertRaises(RuleError):
            self.c.use_allowance_token("total", "")                      # 還沒用完
        self.use(app="steam.exe", minutes=40)
        self.c.use_allowance_token("total", "")
        self.assertFalse(self.c.enforcing)
        self.assertEqual(self.c.allowance_tokens_left(), 2)
        st = self.c.status()["allowance_total"]
        self.assertEqual((st["used"], st["resets"]), (0, 1))
        self.use(site="youtube.com", minutes=40)
        self.assertEqual(self.blocked(), ["steam.exe", "youtube.com"])   # 又用滿 40 分
        go(self.c, self.clk, 86400)
        self.assertEqual(self.c.total_used(), 0)

    def test_earn_bonus_on_total(self):
        self.to_shared(30)
        self.use(app="steam.exe", minutes=30)
        self.assertTrue(self.c.total_exhausted())
        n = self.c.earn_open("total", "", "quiz")
        self.c.quiz_start(n, random.Random(3))
        ans = list(self.c.earn["answers"])
        self.clk.advance(40)
        r = self.c.quiz_submit(n, ans)
        self.assertTrue(r["passed"])
        self.assertEqual(r["target"], "共用總額度")
        self.assertEqual(self.c.total_limit(), 60 * 60)                  # +30
        self.assertFalse(self.c.enforcing)
        self.assertEqual(self.c.status()["allowance_total"]["bonus"], 30)

    def test_total_ticket_and_earn_need_shared_mode(self):
        self.c.set_profile_shared("default", 30, [M_YT], "shared")       # 還沒重置 → 今天是各自額度
        with self.assertRaises(RuleError):
            self.c.earn_open("total", "", "quiz")
        with self.assertRaises(RuleError):
            self.c.use_allowance_token("total", "")


class MigrationAndState(unittest.TestCase):
    def test_old_total_only_becomes_shared(self):
        old = {"allowance_profiles": [{"id": "default", "name": "預設", "items": [YT, STEAM],
                                       "total": {"minutes": 90, "mode": "total_only"}}],
               "allowances": [YT, STEAM], "allowance_total": {"minutes": 90, "mode": "total_only"}}
        s = State.from_dict(old)
        p = s.allowance_profiles[0]
        self.assertEqual((p["mode"], p["shared"]), ("shared", {"items": [M_YT, M_STEAM], "minutes": 90}))
        self.assertNotIn("total", p)
        self.assertEqual(s.allowance_mode, "shared")
        self.assertEqual(s.allowance_shared, {"items": [M_YT, M_STEAM], "minutes": 90})
        self.assertIsNone(s.allowance_total)

    def test_old_both_is_treated_as_shared(self):
        old = {"allowance_profiles": [{"id": "default", "name": "預設", "items": [YT],
                                       "total": {"minutes": 60, "mode": "both"}}],
               "allowances": [YT], "allowance_total": {"minutes": 60, "mode": "both"}}
        c = Controller(State.from_dict(old))
        self.assertEqual(c.s.allowance_mode, "shared")
        self.assertEqual(c.total_today(), {"items": [M_YT], "minutes": 60})
        self.assertFalse(c.items_enforced())

    def test_old_state_without_total_loads_unchanged(self):
        old = {"allowance_profiles": [{"id": "default", "name": "預設", "items": [YT]}],
               "allowances": [YT], "earn_log": {}, "allowance_resets": {}}
        c = Controller(State.from_dict(old))
        st = c.status()
        self.assertIsNone(st["allowance_total"])
        self.assertTrue(st["allowances"][0]["enforced"])
        self.assertEqual(c.get_profile("default")["mode"], "items")
        self.assertIsNone(c.pending_allowances())

    def test_round_trip(self):
        c, clk = make(sites=["a.com"])
        c.set_allowances([YT])
        c.set_profile_shared("default", 75, [M_X], "shared")
        go(c, clk, NEXT_RESET)
        s2 = State.from_dict(c.s.to_dict())
        self.assertEqual((s2.allowance_mode, s2.allowance_shared), ("shared", {"items": [M_X], "minutes": 75}))
        self.assertEqual(s2.allowance_profiles[0]["shared"], {"items": [M_X], "minutes": 75})
        self.assertEqual(s2.allowance_profiles[0]["items"], [YT])

    def test_snapshot_at_reset_follows_day_plan(self):
        c, clk = make(datetime(2026, 11, 27, 10, 0).timestamp(), sites=["a.com"])   # 週五
        c.save_profile("default", "平日", [YT])
        we = c.save_profile(None, "假日", [YT], {"items": [M_YT, M_X], "minutes": 120}, "shared")
        c.set_profile_days(["default"] * 5 + [we] * 2)
        self.assertIsNone(c.total_today())                               # 編輯今天沒用的方案不影響今天
        go(c, clk, NEXT_RESET)                                           # 週六 07:00 後
        self.assertEqual(c.total_today(), {"items": [M_YT, M_X], "minutes": 120})
        go(c, clk, 2 * 86400)                                            # 週一 → 平日，各自額度
        self.assertIsNone(c.total_today())

    def test_new_profile_defaults_and_save_keeps_fields(self):
        c, _ = make(sites=["a.com"])
        pid = c.save_profile(None, "新", [YT])
        p = c.get_profile(pid)
        self.assertEqual((p["mode"], p["shared"]), ("items", {"items": [], "minutes": 240}))
        c.save_profile(pid, "新", [YT], {"items": [M_X], "minutes": 50}, "shared")
        c.save_profile(pid, "新", [STEAM])                                # 沒給 shared / mode → 保留
        p = c.get_profile(pid)
        self.assertEqual((p["mode"], p["shared"], p["items"]), ("shared", {"items": [M_X], "minutes": 50}, [STEAM]))


class SharedNotifications(unittest.TestCase):
    """共用總額度模式：引擎狀態的 allowances 是成員（enforced False），總額度提醒用成員的使用量。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.n = AllowanceNotifier(Path(self.tmp.name) / "n.json", today=lambda: "2026-11-29")
        self.members = [{"kind": "site", "target": "youtube.com", "minutes": 0, "used": 0, "limit": 0,
                         "exhausted": False, "own_out": False, "enforced": False}]

    def tearDown(self):
        self.tmp.cleanup()

    def bodies(self, used_min, exhausted=False, items=None, **kw):
        tot = {"minutes": 60, "used": used_min * 60, "bonus": 0, "resets": 0, "exhausted": exhausted}
        return [b for _, b in self.n.check(items if items is not None else self.members, total=tot, **kw)]

    def test_thresholds_and_out(self):
        self.assertEqual(self.bodies(29), [])
        self.assertEqual(self.bodies(30), ["共用總額度 已經用了一半，今天剩 30 分鐘（額度 60 分）。"])
        self.assertEqual(self.bodies(45), ["共用總額度 今天剩 15 分鐘（剩 25%）。"])
        self.assertEqual(self.bodies(55), ["共用總額度 今天剩 5 分鐘。"])
        blocked = [dict(self.members[0], exhausted=True)]
        self.assertEqual(self.bodies(60, exhausted=True, items=blocked),
                         ["共用總額度（60 分鐘）用完了，所有額度項目封鎖到午夜。"])
        self.assertEqual(self.bodies(61, exhausted=True, items=blocked), [])

    def test_pending_usage_of_members_counted(self):
        self.assertEqual(self.bodies(29, pending_sites={"youtube.com": 60}),
                         ["共用總額度 已經用了一半，今天剩 30 分鐘（額度 60 分）。"])
        self.assertEqual(self.bodies(10, pending_sites={"x.com": 3000}), [])    # 不是成員 → 不算

    def test_quiet_below(self):
        self.assertEqual(self.bodies(55, quiet_below=600), [])

    def test_engine_status_feeds_notifier(self):
        c, clk = make(sites=["a.com"])
        c.set_allowances([YT])
        c.set_profile_shared("default", 60, [M_X], "shared")
        go(c, clk, NEXT_RESET)
        for _ in range(30):
            c.add_usage({"x.com": 60, "youtube.com": 60}, {})
        st = c.status()
        out = [b for _, b in self.n.check(st["allowances"], total=st["allowance_total"])]
        self.assertEqual(out, ["共用總額度 已經用了一半，今天剩 30 分鐘（額度 60 分）。"])


class OverlayAndTray(unittest.TestCase):
    def test_overlay_uses_shared_members(self):
        from focuslock.overlay import timer_text
        c, clk = make(sites=["a.com"])
        c.set_allowances([YT])
        c.set_profile_shared("default", 60, [M_X], "shared")
        go(c, clk, NEXT_RESET)
        for _ in range(51):
            c.add_usage({"x.com": 60}, {})
        st = c.status()
        allow, tot = st["allowances"], st["allowance_total"]
        self.assertEqual(timer_text("chrome.exe", "x.com", allow, total=tot), ("共用總額度　剩 9:00", False))
        self.assertIsNone(timer_text("chrome.exe", "youtube.com", allow, total=tot))   # 只在各自額度清單
        self.assertEqual(timer_text("chrome.exe", "x.com", allow, {"x.com": 60}, total=tot)[0], "共用總額度　剩 8:00")

    def test_tray_lines(self):
        from focuslock import tray as T
        st = {"enforcing": True, "locked": False, "allowance_tokens_left": 2,
              "allowance_total": {"minutes": 60, "used": 3600, "limit": 3600, "exhausted": True},
              "allowances": [{"kind": "site", "target": "youtube.com", "minutes": 0, "used": 3600, "limit": 0,
                              "exhausted": True, "own_out": False, "enforced": False}]}
        head, lines, enforcing, out = T.describe(st)
        self.assertEqual(lines, ["共用總額度　已用完", "YouTube　已用完"])
        self.assertTrue(out)
        st["allowance_total"].update(used=600, exhausted=False)
        st["allowances"][0].update(exhausted=False, used=600)
        self.assertEqual(T.describe(st)[1], ["共用總額度　剩 50 分", "YouTube　已用 10 分"])


class GuiHelpers(unittest.TestCase):
    def tearDown(self):
        i18n.set_lang("zh")

    def test_mode_switch_when(self):
        from focuslock.gui_allowance import mode_switch_when as when
        self.assertEqual(when("items", "shared", True, "07:00"), "今天照舊用各自額度，下次重置（07:00）起改成共用總額度")
        self.assertEqual(when("shared", "items", True, "07:00"), "今天照舊用共用總額度，下次重置（07:00）起改成各自額度")
        self.assertEqual(when("shared", "shared", True, "07:00"), "立即生效")
        self.assertEqual(when("items", "shared", False, "07:00"), "勾選的日子不含今天，到那一天才生效")
        i18n.set_lang("en")
        self.assertEqual(when("items", "shared", True, "07:00"),
                         "Today keeps per-item limits; switches to the shared limit from the next reset (07:00)")

    def test_parse_total(self):
        from focuslock.gui_allowance import parse_total
        self.assertEqual(parse_total("4:00"), 240)
        self.assertEqual(parse_total("1:30"), 90)
        self.assertEqual(parse_total("4"), 240)          # 24 以內當小時
        self.assertEqual(parse_total("90"), 90)          # 超過 24 當分鐘
        self.assertEqual(parse_total("0:15"), 15)
        for bad in ("", "abc", "0:00", "25:00", "1:75"):
            self.assertIsNone(parse_total(bad))

    def test_header_text(self):
        from focuslock.gui_allowance import today_allowance_text as txt
        self.assertEqual(txt({"allowance_total": {"minutes": 240}}), "今天額度：共用總額度 4:00　·　")
        self.assertEqual(txt({"allowances": [YT]}), "今天額度：各自額度　·　")
        self.assertEqual(txt({}), "")
        i18n.set_lang("en")
        self.assertEqual(txt({"allowance_total": {"minutes": 240}}), "Today: shared 4:00  ·  ")
        self.assertEqual(txt({"allowances": [YT]}), "Today: per item  ·  ")


if __name__ == "__main__":
    unittest.main()
