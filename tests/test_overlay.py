import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import overlay as O  # noqa: E402

YT = {"kind": "site", "target": "youtube.com", "minutes": 60, "used": 51 * 60 + 18, "limit": 3600, "exhausted": False}
FB = {"kind": "site", "target": "facebook.com", "minutes": 30, "used": 0, "limit": 1800, "exhausted": False}
DC = {"kind": "app", "target": "discord.exe", "minutes": 45, "used": 41 * 60, "limit": 2700, "exhausted": False}


class TimerText(unittest.TestCase):
    def test_format(self):
        self.assertEqual(O.fmt_left(522), "8:42")
        self.assertEqual(O.fmt_left(3725), "1:02:05")
        self.assertEqual(O.fmt_left(-3), "0:00")

    def test_site_in_front(self):
        self.assertEqual(O.timer_text("chrome.exe", "m.youtube.com", [YT, FB]), ("YouTube　剩 8:42", False))

    def test_only_last_ten_minutes(self):
        self.assertIsNone(O.timer_text("chrome.exe", "facebook.com", [FB]))           # 還剩 30 分 → 不顯示
        self.assertEqual(O.timer_text("chrome.exe", "facebook.com", [dict(FB, used=20 * 60)])[0],
                         "Facebook　剩 10:00")                                       # 剩 10 分 → 出現
        self.assertIsNone(O.timer_text("chrome.exe", "facebook.com", [dict(FB, used=20 * 60 - 1)]))

    def test_unrelated_window_hidden(self):
        self.assertIsNone(O.timer_text("winword.exe", "", [YT, FB]))
        self.assertIsNone(O.timer_text("chrome.exe", "docs.google.com", [YT, FB]))

    def test_counts_unreported_seconds(self):
        # 引擎說剩 8:42，但小幫手還有 30 秒沒回報 → 顯示 8:12
        self.assertEqual(O.timer_text("chrome.exe", "youtube.com", [YT], {"www.youtube.com": 30})[0], "YouTube　剩 8:12")

    def test_warn_last_five_minutes(self):
        self.assertTrue(O.timer_text("discord.exe", "", [DC])[1])           # 剩 4 分 → 紅色
        self.assertEqual(O.timer_text("discord.exe", "", [DC])[0], "Discord　剩 4:00")

    def test_exception_and_exhausted(self):
        self.assertIsNone(O.timer_text("chrome.exe", "music.youtube.com", [YT], exceptions=["music.youtube.com"]))
        self.assertIsNone(O.timer_text("chrome.exe", "youtube.com", [dict(YT, exhausted=True)]))

    def test_shows_whichever_runs_out_first(self):
        chrome = {"kind": "app", "target": "chrome.exe", "minutes": 120, "used": 0, "limit": 7200, "exhausted": False}
        self.assertEqual(O.timer_text("chrome.exe", "youtube.com", [chrome, YT])[0], "YouTube　剩 8:42")


    def test_shared_limit_shows_from_sixty_minutes(self):
        # 共用總額度模式：成員沒有自己的分鐘數（enforced False），倒數的是整個共用池
        m = [dict(YT, enforced=False, used=0), dict(DC, enforced=False, used=0)]
        tot = {"minutes": 240, "limit": 240 * 60, "used": 180 * 60, "exhausted": False}
        self.assertEqual(O.timer_text("chrome.exe", "youtube.com", m, total=tot), ("共用總額度　剩 1:00:00", False))
        self.assertEqual(O.timer_text("discord.exe", "", m, total=dict(tot, used=200 * 60))[0], "共用總額度　剩 40:00")
        self.assertIsNone(O.timer_text("chrome.exe", "youtube.com", m, total=dict(tot, used=180 * 60 - 1)))   # 剩 60:01
        self.assertIsNone(O.timer_text("winword.exe", "", m, total=tot))           # 不是成員 → 不顯示
        self.assertTrue(O.timer_text("chrome.exe", "youtube.com", m, total=dict(tot, used=236 * 60))[1])   # 剩 4 分 → 紅色

class TrayToggle(unittest.TestCase):
    def test_menu_has_toggle(self):
        from focuslock import tray as T
        tr = T.Tray.__new__(T.Tray)
        tr.status = None
        tr.overlay = type("Ov", (), {"enabled": True})()
        items = {i: text for i, text, _ in tr.menu_items() if i > 0}
        self.assertTrue(items[5].startswith("✓ "))
        tr.overlay.enabled = False
        items = {i: text for i, text, _ in tr.menu_items() if i > 0}
        self.assertFalse(items[5].startswith("✓"))


if __name__ == "__main__":
    unittest.main()
