import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock.notify import AllowanceNotifier, thresholds_for  # noqa: E402


def yt(used_min, minutes=30, exhausted=False):
    return [{"kind": "site", "target": "youtube.com", "minutes": minutes, "used": used_min * 60, "exhausted": exhausted}]


class NotifierTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "notified.json"
        self.day = "2026-11-29"
        self.n = AllowanceNotifier(self.path, today=lambda: self.day)

    def tearDown(self):
        self.tmp.cleanup()

    def bodies(self, allowances, **kw):
        return [b for _, b in self.n.check(allowances, **kw)]

    def test_threshold_lists(self):
        T = lambda m: [(k, round(sec / 60, 2)) for k, sec in thresholds_for(m)]
        self.assertEqual(T(120), [("half", 60), ("p25", 30), ("p10", 12), ("5", 5)])   # 全部都有
        self.assertEqual(T(60), [("half", 30), ("p25", 15), ("5", 5)])                 # 10% = 6 分，離 5 分太近 → 跳過
        self.assertEqual(T(30), [("half", 15), ("p25", 7.5), ("5", 5)])                # 10% = 3 分，比 5 分還晚 → 跳過
        self.assertEqual(T(20), [("half", 10), ("5", 5)])                              # 25% = 5 分，跟 5 分重疊 → 跳過
        self.assertEqual(T(10), [("5", 5)])                                            # 一半 = 5 分 → 只留 5 分
        self.assertEqual(T(5), [("half", 2.5)])                                        # 額度只有 5 分：沒有「剩 5 分」

    def test_allowance_token_rearms_notifications(self):
        self.assertEqual(len(self.bodies(yt(30, exhausted=True))), 1)
        self.assertEqual(self.bodies(yt(25)), ["YouTube 今天剩 5 分鐘。"])
        self.assertEqual(self.bodies(yt(25)), [])                         # 同一輪不重複
        again = yt(25)
        again[0]["resets"] = 1                                            # 用了額度重置券 → 重新提醒
        self.assertEqual(self.bodies(again), ["YouTube 今天剩 5 分鐘。"])
        out = yt(30, exhausted=True)
        out[0]["resets"] = 1
        self.assertEqual(len(self.bodies(out)), 1)                        # 第二次用完也會通知

    def test_last_ten_minutes_left_to_floating_timer(self):
        q = {"quiet_below": 600}                                          # 浮動計時器開著
        a = lambda used: yt(used, minutes=60)                             # 提醒：剩 30 / 15 / 5 分
        self.assertEqual(self.bodies(a(30), **q), ["YouTube 已經用了一半，今天剩 30 分鐘（額度 60 分）。"])
        self.assertEqual(self.bodies(a(45), **q), ["YouTube 今天剩 15 分鐘（剩 25%）。"])   # 還多於 10 分 → 照常
        self.assertEqual(self.bodies(a(55), **q), [])                     # 剩 5 分：交給計時器，不跳通知
        self.assertEqual(self.bodies(a(56)), [])                          # 已經標記過，之後也不補發
        self.assertEqual(self.bodies(yt(60, minutes=60, exhausted=True), **q),
                         ["YouTube 今天的 60 分鐘用完了，封鎖到午夜。"])   # 用完的通知照常

    def test_timer_off_keeps_last_reminders(self):
        self.assertEqual(self.bodies(yt(55, minutes=60), quiet_below=0), ["YouTube 今天剩 5 分鐘。"])

    def test_thresholds_once_each(self):
        self.assertEqual(self.bodies(yt(10)), [])
        self.assertEqual(self.bodies(yt(15)), ["YouTube 已經用了一半，今天剩 15 分鐘（額度 30 分）。"])
        self.assertEqual(self.bodies(yt(16)), [])                       # 同一門檻不重複
        self.assertEqual(self.bodies(yt(20)), [])                       # 舊的「剩 10 分」不再提醒
        self.assertEqual(self.bodies(yt(23)), ["YouTube 今天剩 7 分鐘（剩 25%）。"])
        self.assertEqual(self.bodies(yt(25)), ["YouTube 今天剩 5 分鐘。"])
        self.assertEqual(self.bodies(yt(29)), [])                       # 沒有「剩 1 分鐘」
        self.assertEqual(self.bodies(yt(30, exhausted=True)),
                         ["YouTube 今天的 30 分鐘用完了，封鎖到午夜。"])
        self.assertEqual(self.bodies(yt(31, exhausted=True)), [])

    def test_long_allowance_percentages(self):
        a = lambda used: yt(used, minutes=180)
        self.assertEqual(self.bodies(a(90)), ["YouTube 已經用了一半，今天剩 90 分鐘（額度 180 分）。"])
        self.assertEqual(self.bodies(a(120)), [])                       # 不再有固定的「剩 60 分」
        self.assertEqual(self.bodies(a(135)), ["YouTube 今天剩 45 分鐘（剩 25%）。"])
        self.assertEqual(self.bodies(a(162)), ["YouTube 今天剩 18 分鐘（剩 10%）。"])
        self.assertEqual(self.bodies(a(175)), ["YouTube 今天剩 5 分鐘。"])

    def test_jump_sends_only_nearest(self):
        self.assertEqual(self.bodies(yt(28)), ["YouTube 今天剩 2 分鐘。"])  # 一次跨過一半、10、5 → 只通知 5 分那個
        self.assertEqual(self.bodies(yt(29)), [])

    def test_small_allowance_only_half(self):
        self.assertEqual(self.bodies(yt(1, minutes=5)), [])
        self.assertEqual(self.bodies(yt(3, minutes=5)), ["YouTube 已經用了一半，今天剩 2 分鐘（額度 5 分）。"])

    def test_pending_usage_counted(self):
        # 引擎只知道 24 分鐘，但還有 60 秒沒回報 → 已經剩 5 分鐘
        self.assertEqual(self.bodies(yt(24), pending_sites={"m.youtube.com": 60}), ["YouTube 今天剩 5 分鐘。"])

    def test_excepted_pending_not_counted(self):
        self.assertEqual(self.bodies(yt(14), pending_sites={"music.youtube.com": 90},
                                     exceptions=["music.youtube.com"]), [])

    def test_survives_restart_and_resets_next_day(self):
        self.bodies(yt(25))
        again = AllowanceNotifier(self.path, today=lambda: self.day)       # 小幫手重開
        self.assertEqual([b for _, b in again.check(yt(25))], [])
        self.day = "2026-11-30"
        self.assertEqual([b for _, b in again.check(yt(25))], ["YouTube 今天剩 5 分鐘。"])

    def test_used_up_message_mentions_reset_time(self):
        self.assertEqual([b for _, b in self.n.check(yt(30, exhausted=True), reset="07:00")],
                         ["YouTube 今天的 30 分鐘用完了，封鎖到 07:00 重置。"])

    def test_engine_day_used(self):
        self.bodies(yt(25))
        self.assertEqual([b for _, b in self.n.check(yt(25), day="2026-11-29")], [])
        self.assertEqual([b for _, b in self.n.check(yt(25), day="2026-11-30")], ["YouTube 今天剩 5 分鐘。"])

    def test_bonus_restarts_thresholds(self):
        self.assertEqual(self.bodies(yt(30, exhausted=True)), ["YouTube 今天的 30 分鐘用完了，封鎖到午夜。"])
        b = [dict(yt(50)[0], bonus=30)]                          # 看完影片 +30 分 → 上限 60，剩 10 分
        self.assertEqual(self.bodies(b), ["YouTube 今天剩 10 分鐘（剩 25%）。"])
        b = [dict(yt(60, exhausted=True)[0], bonus=30)]
        self.assertEqual(self.bodies(b), ["YouTube 今天的 60 分鐘用完了，封鎖到午夜。"])

    def test_app_label(self):
        a = [{"kind": "app", "target": "masterduel.exe", "minutes": 45, "used": 40 * 60, "exhausted": False}]
        self.assertEqual(self.bodies(a), ["Yu-Gi-Oh! Master Duel 今天剩 5 分鐘。"])


if __name__ == "__main__":
    unittest.main()
