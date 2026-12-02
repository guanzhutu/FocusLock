import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import tray as T  # noqa: E402


def st(**kw):
    base = {"enforcing": False, "locked": False, "remaining": 0, "allowance_tokens_left": 2,
            "allowances": [
                {"kind": "site", "target": "youtube.com", "minutes": 60, "used": 45 * 60, "limit": 3600, "exhausted": False},
                {"kind": "app", "target": "discord.exe", "minutes": 30, "used": 1790, "limit": 1800, "exhausted": False},
            ]}
    base.update(kw)
    return base


class TrayText(unittest.TestCase):
    def test_free_time(self):
        head, lines, enforcing, out = T.describe(st())
        self.assertEqual(head, "🔓 自由時間")
        self.assertEqual(lines, ["YouTube　剩 15 分", "Discord　剩 10 秒"])
        self.assertFalse(enforcing or out)

    def test_exhausted_and_locked(self):
        s = st(enforcing=True)
        s["allowances"][0].update(used=3600, exhausted=True)
        head, lines, enforcing, out = T.describe(s)
        self.assertEqual(head, "🔒 額度用完（封鎖中）")
        self.assertEqual(lines[0], "YouTube　已用完")
        self.assertTrue(enforcing and out)
        head, *_ = T.describe(st(enforcing=True, locked=True, remaining=3725))
        self.assertEqual(head, "🔒 封鎖中　剩 1 小時 2 分")

    def test_engine_down(self):
        self.assertIn("沒有在執行", T.describe(None)[0])

    def test_tooltip_fits_windows_limit(self):
        s = st()
        s["allowances"] = [dict(s["allowances"][0], target=f"site{i}.example.com") for i in range(12)]
        tip = T.tooltip(s)
        self.assertLessEqual(len(tip), 127)
        self.assertTrue(tip.startswith("FocusLock　自由時間"))

    def test_menu_atoken_only_when_exhausted(self):
        tr = T.Tray.__new__(T.Tray)              # 不建立真的圖示
        tr.status = st()
        items = {i: (text, ok) for i, text, ok in tr.menu_items() if i > 0}
        self.assertFalse(items[3][1])
        s = st(enforcing=True)
        s["allowances"][0]["exhausted"] = True
        tr.status = s
        items = {i: (text, ok) for i, text, ok in tr.menu_items() if i > 0}
        self.assertTrue(items[3][1])
        self.assertIn("本週剩 2 張", items[3][0])
        tr.status = None
        items = {i: (text, ok) for i, text, ok in tr.menu_items() if i > 0}
        self.assertTrue(items[1][1])              # 引擎沒開也能開介面
        self.assertFalse(items[2][1])


if __name__ == "__main__":
    unittest.main()
