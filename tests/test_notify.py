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
        self.assertEqual([k for k, _ in thresholds_for(30)], ["half", "10", "5"])        # 60、30 不小於額度 → 略過
        self.assertEqual([k for k, _ in thresholds_for(60)], ["half", "10", "5"])        # 一半 = 30 分 → 30 不重複
        self.assertEqual([k for k, _ in thresholds_for(120)], ["half", "30", "10", "5"])  # 一半 = 60 分 → 60 不重複
        self.assertEqual([k for k, _ in thresholds_for(180)], ["half", "60", "30", "10", "5"])
        self.assertEqual([k for k, _ in thresholds_for(5)], ["half"])

    def test_allowance_token_rearms_notifications(self):
        self.assertEqual(len(self.bodies(yt(30, exhausted=True))), 1)
        self.assertEqual(self.bodies(yt(20)), ["YouTube 今天剩 10 分鐘。"])
        self.assertEqual(self.bodies(yt(20)), [])                         # 同一輪不重複
        again = yt(20)
        again[0]["resets"] = 1                                            # 用了額度重置券 → 重新提醒
        self.assertEqual(self.bodies(again), ["YouTube 今天剩 10 分鐘。"])
        out = yt(30, exhausted=True)
        out[0]["resets"] = 1
        self.assertEqual(len(self.bodies(out)), 1)                        # 第二次用完也會通知

    def test_thresholds_once_each(self):
        self.assertEqual(self.bodies(yt(10)), [])
        self.assertEqual(self.bodies(yt(15)), ["YouTube 已經用了一半，今天剩 15 分鐘（額度 30 分）。"])
        self.assertEqual(self.bodies(yt(16)), [])                       # 同一門檻不重複
        self.assertEqual(self.bodies(yt(20)), ["YouTube 今天剩 10 分鐘。"])
        self.assertEqual(self.bodies(yt(25)), ["YouTube 今天剩 5 分鐘。"])
        self.assertEqual(self.bodies(yt(29)), [])                       # 沒有「剩 1 分鐘」
        self.assertEqual(self.bodies(yt(30, exhausted=True)),
                         ["YouTube 今天的 30 分鐘用完了，封鎖到午夜。"])
        self.assertEqual(self.bodies(yt(31, exhausted=True)), [])

    def test_long_allowance_60_and_30(self):
        a = lambda used: yt(used, minutes=180)
        self.assertEqual(self.bodies(a(90)), ["YouTube 已經用了一半，今天剩 90 分鐘（額度 180 分）。"])
        self.assertEqual(self.bodies(a(120)), ["YouTube 今天剩 60 分鐘。"])
        self.assertEqual(self.bodies(a(150)), ["YouTube 今天剩 30 分鐘。"])

    def test_jump_sends_only_nearest(self):
        self.assertEqual(self.bodies(yt(28)), ["YouTube 今天剩 2 分鐘。"])  # 一次跨過一半、10、5 → 只通知 5 分那個
        self.assertEqual(self.bodies(yt(29)), [])

    def test_small_allowance_only_half(self):
        self.assertEqual(self.bodies(yt(1, minutes=5)), [])
        self.assertEqual(self.bodies(yt(3, minutes=5)), ["YouTube 已經用了一半，今天剩 2 分鐘（額度 5 分）。"])

    def test_pending_usage_counted(self):
        # 引擎只知道 19 分鐘，但還有 90 秒沒回報 → 已經剩不到 10 分鐘
        self.assertEqual(self.bodies(yt(19), pending_sites={"m.youtube.com": 90}), ["YouTube 今天剩 10 分鐘。"])

    def test_excepted_pending_not_counted(self):
        self.assertEqual(self.bodies(yt(14), pending_sites={"music.youtube.com": 90},
                                     exceptions=["music.youtube.com"]), [])

    def test_survives_restart_and_resets_next_day(self):
        self.bodies(yt(20))
        again = AllowanceNotifier(self.path, today=lambda: self.day)       # 小幫手重開
        self.assertEqual([b for _, b in again.check(yt(20))], [])
        self.day = "2026-11-30"
        self.assertEqual([b for _, b in again.check(yt(20))], ["YouTube 今天剩 10 分鐘。"])

    def test_used_up_message_mentions_reset_time(self):
        self.assertEqual([b for _, b in self.n.check(yt(30, exhausted=True), reset="07:00")],
                         ["YouTube 今天的 30 分鐘用完了，封鎖到 07:00 重置。"])

    def test_engine_day_used(self):
        self.bodies(yt(20))
        self.assertEqual([b for _, b in self.n.check(yt(20), day="2026-11-29")], [])
        self.assertEqual([b for _, b in self.n.check(yt(20), day="2026-11-30")], ["YouTube 今天剩 10 分鐘。"])

    def test_bonus_restarts_thresholds(self):
        self.assertEqual(self.bodies(yt(30, exhausted=True)), ["YouTube 今天的 30 分鐘用完了，封鎖到午夜。"])
        b = [dict(yt(50)[0], bonus=30)]                          # 看完影片 +30 分 → 上限 60，剩 10 分
        self.assertEqual(self.bodies(b), ["YouTube 今天剩 10 分鐘。"])
        b = [dict(yt(60, exhausted=True)[0], bonus=30)]
        self.assertEqual(self.bodies(b), ["YouTube 今天的 60 分鐘用完了，封鎖到午夜。"])

    def test_app_label(self):
        a = [{"kind": "app", "target": "masterduel.exe", "minutes": 45, "used": 40 * 60, "exhausted": False}]
        self.assertEqual(self.bodies(a), ["Yu-Gi-Oh! Master Duel 今天剩 5 分鐘。"])


if __name__ == "__main__":
    unittest.main()
