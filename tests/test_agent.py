"""模擬瀏覽器視窗測試小幫手的判斷邏輯（不會開任何視窗、不會送按鍵）。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import agent as A  # noqa: E402

BLOCK_URL = "C:/Program Files/FocusLock/focuslock/blocked.html?site="


class FakeDesktop:
    """假的桌面：每個 hwnd 有網址和標題，可以切換前景視窗。"""
    def __init__(self):
        self.windows = {}          # hwnd -> [url, title]
        self.fg = 0
        self.redirects = []        # 被導到封鎖頁的視窗
        self.nav_works = True      # False = 模擬導向失敗（例如網址列沒反應）
        self.f5, self.back = [], []

    def set(self, hwnd, url, title):
        self.windows[hwnd] = [url, title]

    def go_block_page(self, reader, hwnd, host):
        self.redirects.append(hwnd)
        if self.nav_works:
            self.set(hwnd, BLOCK_URL + host, "FocusLock 封鎖中：" + host + " - Google Chrome")
        return self.nav_works


class AgentSim(unittest.TestCase):
    def setUp(self):
        self.d = d = FakeDesktop()
        self.status = {"locked": False, "sites": ["instagram.com"]}
        self.counted = 0.0          # Tracker.add 回傳的「這次算進去的秒數」
        self.reports = []           # 送給引擎的 usage_report
        patches = [
            mock.patch.object(A, "AddressBarReader", lambda: mock.Mock(url=lambda h: d.windows.get(h, ["", ""])[0])),
            mock.patch.object(A, "send_request", self.fake_send),
            mock.patch.object(A, "window_text", lambda h: d.windows.get(h, ["", ""])[1]),
            mock.patch.object(A, "is_browser", lambda h: h in d.windows),
            mock.patch.object(A, "exe_name", lambda h: "chrome.exe"),
            mock.patch.object(A, "browser_windows", lambda: list(d.windows)),
            mock.patch.object(A, "go_block_page", d.go_block_page),
            mock.patch.object(A, "post_f5", lambda h: d.f5.append(h)),
            mock.patch.object(A, "post_back", lambda h: d.back.append(h)),
            mock.patch.object(A.u32, "GetForegroundWindow", lambda: d.fg),
            mock.patch.object(A.time, "sleep", lambda s: None),
            # 使用時間的部分另外在 test_usage.py 測，這裡不寫檔
            mock.patch.object(A, "Tracker", lambda: mock.Mock(add=lambda *a, **k: self.counted)),
            mock.patch.object(A, "exe_info", lambda h: ("chrome.exe", "")),
            mock.patch.object(A, "file_description", lambda p: ""),
            mock.patch.object(A, "idle_seconds", lambda: 0.0),
            mock.patch.object(A, "is_fullscreen", lambda h: False),
            mock.patch.object(A, "display_required", lambda: False),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.agent = A.Agent(tray=False)
        self.t = 0.0

    def fake_send(self, msg, **k):
        if msg.get("cmd") == "usage_report":
            self.reports.append(msg)
        return dict(self.status)

    def run_for(self, seconds, dt=0.25):
        end = self.t + seconds
        while self.t < end:
            self.agent.step(self.t)
            self.t += dt

    def test_idle_does_nothing(self):
        self.d.set(1, "instagram.com", "Instagram - Google Chrome"); self.d.fg = 1
        self.run_for(10)
        self.assertEqual(self.d.redirects, [])

    def test_open_tab_redirected_to_block_page(self):
        self.d.set(1, "instagram.com", "Instagram - Google Chrome"); self.d.fg = 1
        self.status["locked"] = True
        self.run_for(2.5)
        self.assertEqual(self.d.redirects, [1])
        self.run_for(20)
        self.assertEqual(self.d.redirects, [1])                # 已在封鎖頁，不再動作

    def test_retry_every_3s_when_redirect_fails(self):
        self.d.set(1, "instagram.com", "Instagram - Google Chrome"); self.d.fg = 1
        self.d.nav_works = False
        self.status["locked"] = True
        self.run_for(7)
        self.assertEqual(len(self.d.redirects), 3)             # 0、3、6 秒
        self.d.nav_works = True
        self.run_for(3)
        self.assertEqual(len(self.d.redirects), 4)
        self.run_for(20)
        self.assertEqual(len(self.d.redirects), 4)             # 成功後就停

    def test_error_page_left_alone(self):
        self.d.set(1, "instagram.com", "www.instagram.com - Google Chrome"); self.d.fg = 1   # hosts 已擋下
        self.status["locked"] = True
        self.run_for(10)
        self.assertEqual(self.d.redirects, [])

    def test_background_window_handled_on_switch(self):
        self.d.set(1, "youtube.com", "YouTube - Google Chrome")
        self.d.set(2, "instagram.com", "Instagram - Google Chrome")
        self.d.fg = 1
        self.status["locked"] = True
        self.run_for(10)
        self.assertEqual(self.d.redirects, [])                 # 背景的 Instagram 不動
        self.d.fg = 2
        self.run_for(0.5)
        self.assertEqual(self.d.redirects, [2])                # 切過去的瞬間處理

    def test_non_browser_foreground_not_checked_periodically(self):
        self.d.fg = 99                                         # 例如 Word
        self.status["locked"] = True
        with mock.patch.object(self.agent, "check_foreground", wraps=self.agent.check_foreground) as cf:
            self.run_for(30)
            self.assertLessEqual(cf.call_count, 1)             # 只有一開始那次

    def test_block_end_restores_tabs(self):
        self.d.set(1, "instagram.com", "Instagram - Google Chrome")          # 會被導到封鎖頁
        self.d.set(2, "ptt.cc/bbs", "www.ptt.cc - Google Chrome")           # hosts 錯誤頁
        self.d.set(3, "youtube.com", "YouTube - Google Chrome")             # 無關
        self.status["sites"] = ["instagram.com", "ptt.cc"]
        self.d.fg = 1
        self.status["locked"] = True
        self.run_for(3)
        self.status = {"locked": False, "enforcing": False, "sites": [], "active_sites": [], "active_keywords": []}
        self.run_for(3)
        self.assertEqual(self.d.back, [1])                     # 封鎖頁 → 上一頁
        self.assertEqual(self.d.f5, [2])                       # 錯誤頁 → 重新整理


    def test_keyword_redirect(self):
        self.status = {"locked": True, "enforcing": True, "active_sites": [], "active_keywords": ["youtube.com/shorts"]}
        self.d.set(1, "youtube.com/watch?v=abc", "影片 - YouTube - Google Chrome"); self.d.fg = 1
        self.run_for(6)
        self.assertEqual(self.d.redirects, [])                 # 一般影片可以看
        self.d.set(1, "youtube.com/shorts/xyz", "#shorts - YouTube - Google Chrome")   # 在同一個分頁點進 Shorts
        self.run_for(1)
        self.assertEqual(self.d.redirects, [1])
        self.assertIn("blocked.html?site=youtube.com/shorts", self.d.windows[1][0])

    def test_exceptions_not_redirected(self):
        self.status = {"locked": True, "enforcing": True, "active_sites": ["youtube.com"],
                       "active_keywords": ["gaming"], "exceptions": ["music.youtube.com", "file://"]}
        self.d.set(1, "music.youtube.com/watch?v=1", "YouTube Music - Google Chrome"); self.d.fg = 1
        self.run_for(6)
        self.d.set(1, "C:/Users/me/gaming.pdf", "gaming.pdf - Google Chrome")
        self.run_for(6)
        self.assertEqual(self.d.redirects, [])                 # 例外：YouTube Music、本機檔案都不擋
        self.d.set(1, "youtube.com/watch?v=1", "影片 - YouTube - Google Chrome")
        self.run_for(1)
        self.assertEqual(self.d.redirects, [1])                # 一般 YouTube 照擋

    def test_partial_unblock_only_frees_that_list(self):
        self.status = {"locked": True, "enforcing": True, "active_sites": ["a.com", "b.com"], "active_keywords": []}
        self.d.set(1, BLOCK_URL + "a.com", "FocusLock 封鎖中：a.com - Google Chrome")
        self.d.set(2, BLOCK_URL + "b.com", "FocusLock 封鎖中：b.com - Google Chrome")
        self.d.fg = 1
        self.run_for(3)
        self.status = {"locked": True, "enforcing": True, "active_sites": ["b.com"], "active_keywords": []}
        self.run_for(3)
        self.assertEqual(self.d.back, [1])                     # a.com 的清單結束 → 只放 a.com

    def test_usage_reported_every_second(self):
        self.d.set(1, "youtube.com/watch", "YouTube - Google Chrome"); self.d.fg = 1
        self.counted = 1.0
        self.run_for(20, dt=1.0)
        self.assertGreaterEqual(len(self.reports), 19)         # 每秒一次 → 介面的狀態欄每秒倒數
        self.assertTrue(all(sum(r["apps"].values()) <= 1.0 for r in self.reports))   # 每次只送這一秒的增量
        total = sum(sum(r["apps"].values()) for r in self.reports)
        self.assertAlmostEqual(total, 20, delta=1)
        self.assertIn("youtube.com", self.reports[-1]["sites"])

    def test_nothing_sent_when_nothing_counted(self):
        self.d.set(1, "youtube.com/watch", "YouTube - Google Chrome"); self.d.fg = 1
        self.counted = 0.0                                     # 閒置 / 鎖定畫面：沒有增量就不送
        self.run_for(10, dt=1.0)
        self.assertEqual(self.reports, [])


class Helpers(unittest.TestCase):
    def test_block_page_detection(self):
        self.assertTrue(A.is_block_page(BLOCK_URL + "instagram.com"))
        self.assertTrue(A.is_block_page(A.BLOCK_PAGE.as_uri() + "?site=x.com"))
        self.assertFalse(A.is_block_page("instagram.com/blocked.html"))
        self.assertEqual(A.url_host(BLOCK_URL + "instagram.com"), "c")   # 本機檔案不會被當成封鎖網站
        self.assertFalse(A.matches(A.url_host(BLOCK_URL + "instagram.com"), ["instagram.com"]))


if __name__ == "__main__":
    unittest.main()
