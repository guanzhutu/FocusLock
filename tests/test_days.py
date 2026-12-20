"""每日額度分頁：勾選星期幾編輯（畫面上沒有方案），底層對應到引擎的 profiles + profile_days。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from focuslock import i18n  # noqa: E402
from focuslock.gui_allowance import (assign_days, auto_name, base_day, days_text, plan_for_edit,  # noqa: E402
                                     unused_plans)
from test_features import go, make  # noqa: E402

YT = {"kind": "site", "target": "youtube.com", "minutes": 30}
WK = ["wd"] * 5 + ["we"] * 2


class Helpers(unittest.TestCase):
    def tearDown(self):
        i18n.set_lang("zh")

    def test_days_text_and_auto_name(self):
        self.assertEqual(days_text({0, 1, 2, 3, 4}), "週一～週五")
        self.assertEqual(days_text({5, 6}), "週六、週日")
        self.assertEqual(days_text({0, 2, 3, 4, 6}), "週一、週三～週五、週日")
        self.assertEqual(days_text(set(range(7))), "每天")
        self.assertEqual(auto_name({0, 1, 2, 3, 4}), "週一～五")
        self.assertEqual(auto_name({0, 2, 5, 6}), "週一、三、六、日")
        i18n.set_lang("en")
        self.assertEqual(days_text({0, 1, 2, 3, 4}), "Mon–Fri")
        self.assertEqual(days_text({5, 6}), "Sat, Sun")
        self.assertEqual(days_text(set(range(7))), "Every day")

    def test_base_day(self):
        self.assertEqual(base_day({1, 5}, 5), 5)          # 勾了今天 → 顯示今天的設定
        self.assertEqual(base_day({1, 3}, 5), 1)          # 沒勾今天 → 第一個勾選的日子

    def test_edit_in_place_when_plan_only_used_by_ticked_days(self):
        info = plan_for_edit(WK, {5, 6}, 5)
        self.assertEqual((info["base"], info["mixed"], info["copy"]), ("we", False, False))

    def test_copy_when_unticked_days_share_the_plan(self):
        info = plan_for_edit(WK, {0}, 0)                  # 只改週一，週二～五不受影響
        self.assertEqual((info["base"], info["mixed"], info["copy"]), ("wd", False, True))

    def test_mixed_days_merge(self):
        info = plan_for_edit(WK, {4, 5}, 5)               # 週五（wd）＋週六（we），今天週六 → 以 we 為準
        self.assertEqual((info["base"], info["base_day"], info["mixed"], info["copy"]), ("we", 5, True, True))
        self.assertEqual(assign_days(WK, {4, 5}, "new"), ["wd"] * 4 + ["new", "new", "we"])
        info = plan_for_edit(WK, set(range(7)), 2)        # 全部勾選：wd 沒有別天在用 → 直接改 wd，we 合併進來
        self.assertEqual((info["base"], info["mixed"], info["copy"]), ("wd", True, False))
        self.assertEqual(assign_days(WK, set(range(7)), "wd"), ["wd"] * 7)

    def test_unused_plans(self):
        self.assertEqual(unused_plans(["wd", "we", "x"], ["wd"] * 7), ["we", "x"])
        self.assertEqual(unused_plans(["wd", "we"], ["wd"] * 7, override_pid="we"), [])   # 舊版臨時切換還在用


class WithEngine(unittest.TestCase):
    """照介面 _commit 的步驟呼叫引擎：複製 / 指定日子 / 刪除沒人用的方案；收緊立即、放寬等重置的規則照舊。"""

    def setUp(self):
        self.c, self.clk = make(sites=["a.com"])         # 2026-11-23（週一）10:00，07:00 重置
        self.c.set_allowances([YT])                      # 預設方案 default，七天都用

    def commit(self, ticked, items, shared=..., mode=...):
        days = list(self.c.s.profile_days)
        today = self.c.today()
        from datetime import date
        info = plan_for_edit(days, ticked, date.fromisoformat(today).weekday())
        base = self.c.get_profile(info["base"])
        if info["copy"]:
            pid = self.c.save_profile(None, auto_name(ticked), items,
                                      base["shared"] if shared is ... else shared, base["mode"] if mode is ... else mode)
        else:
            pid = self.c.save_profile(base["id"], base["name"], items, shared, mode)
        new = assign_days(days, ticked, pid)
        if new != days:
            self.c.set_profile_days(new)
            for x in unused_plans([p["id"] for p in self.c.s.allowance_profiles], new):
                self.c.delete_profile(x)
        return pid

    def test_edit_weekend_only_leaves_today_alone(self):
        pid = self.commit({5, 6}, [dict(YT, minutes=120)])
        self.assertEqual(self.c.s.profile_days, ["default"] * 5 + [pid] * 2)
        self.assertEqual(self.c.s.allowances[0]["minutes"], 30)                 # 今天（週一）不變
        self.assertEqual(self.c.get_profile(pid)["name"], "週六、日")

    def test_loosen_today_waits_for_reset_and_other_days_keep_plan(self):
        pid = self.commit({0}, [dict(YT, minutes=90)])                          # 只放寬週一
        self.assertEqual(self.c.s.allowances[0]["minutes"], 30)                 # 放寬：今天照舊
        self.assertEqual(self.c.s.profile_days, [pid] + ["default"] * 6)
        go(self.c, self.clk, 21 * 3600 + 5)                                     # 週二 07:00 後
        self.assertEqual(self.c.s.allowances[0]["minutes"], 30)                 # 週二還是 default

    def test_tighten_today_now(self):
        self.commit({0, 1, 2, 3, 4}, [dict(YT, minutes=10)])
        self.assertEqual(self.c.s.allowances[0]["minutes"], 10)

    def test_merge_then_cleanup(self):
        we = self.commit({5, 6}, [dict(YT, minutes=120)])
        self.assertEqual(len(self.c.s.allowance_profiles), 2)
        pid = self.commit(set(range(7)), [dict(YT, minutes=20)])                # 全部勾選 → 合併成一個
        self.assertEqual(self.c.s.profile_days, [pid] * 7)
        self.assertEqual([p["id"] for p in self.c.s.allowance_profiles], [pid])
        self.assertNotEqual(pid, we)

    def test_copy_carries_shared_and_mode(self):
        sh = {"items": [{"kind": "site", "target": "x.com"}], "minutes": 90}
        self.commit(set(range(7)), [YT], sh, "shared")                          # 每天都用共用總額度
        pid = self.commit({5, 6}, [dict(YT, minutes=120)])                      # 只改週末的各自額度 → 複製
        p = self.c.get_profile(pid)
        self.assertEqual((p["mode"], p["shared"]), ("shared", sh))              # 複本帶著共用總額度和模式
        self.assertEqual(p["items"], [dict(YT, minutes=120)])
        pid2 = self.commit({0}, [YT], mode="items")                             # 週一改回各自額度
        self.assertEqual(self.c.get_profile(pid2)["shared"], sh)
        self.assertEqual(self.c.get_profile(pid2)["mode"], "items")
        self.assertEqual(self.c.s.allowance_mode, "items")                      # 今天（週一）從來沒換過
        go(self.c, self.clk, 21 * 3600 + 5)                                     # 週二 → 共用總額度
        self.assertEqual(self.c.s.allowance_mode, "shared")
        self.assertEqual(self.c.total_today(), sh)

    def test_merge_keeps_base_shared(self):
        sh = {"items": [{"kind": "app", "target": "steam.exe"}], "minutes": 45}
        we = self.commit({5, 6}, [YT], sh, "shared")
        pid = self.commit({4, 5}, [YT])                                        # 週五＋週六，今天週一 → 以週五為準
        self.assertEqual(self.c.get_profile(pid)["mode"], "items")
        self.assertEqual(self.c.get_profile(we)["mode"], "shared")              # 週日還在用 we


if __name__ == "__main__":
    unittest.main()
