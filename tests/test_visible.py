"""其他螢幕上看得到的視窗也算使用時間（縮小、被擋住的不算）。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import agent as A  # noqa: E402
from focuslock import usage as U  # noqa: E402


class PickVisible(unittest.TestCase):
    def test_top_window_per_monitor(self):
        # 螢幕 1：最大化的遊戲擋住後面的 Chrome；螢幕 2：最大化的 YouTube
        rows = [(1, "m1", 1.0, False), (2, "m2", 0.95, False), (3, "m1", 1.0, False), (9, "m1", 1.0, True)]
        self.assertEqual(U.pick_visible(rows), [1, 2])

    def test_side_by_side_and_small(self):
        # 並排的兩個半邊視窗都看得到；太小的視窗不算、也不擋後面
        rows = [(1, "m1", 0.05, False), (2, "m1", 0.5, False), (3, "m1", 0.5, False), (4, "m1", 1.0, False)]
        self.assertEqual(U.pick_visible(rows), [2, 3, 4])

    def test_desktop_stops(self):
        rows = [(1, "m1", 0.3, False), (8, "m1", 1.0, True), (2, "m1", 1.0, False)]
        self.assertEqual(U.pick_visible(rows), [1])


class Tracker(unittest.TestCase):
    def test_add_visible_does_not_add_total(self):
        tr = U.Tracker.__new__(U.Tracker)
        tr.data = {"total": 10.0, "apps": {}, "sites": {}, "names": {}}
        tr.dirty = False
        tr.add_visible("chrome.exe", "youtube.com", 1.0, "Google Chrome")
        tr.add_visible("", "bilibili.com", 1.0)
        self.assertEqual(tr.data["total"], 10.0)
        self.assertEqual(tr.data["apps"], {"chrome.exe": 1.0})
        self.assertEqual(tr.data["sites"], {"youtube.com": 1.0, "bilibili.com": 1.0})


def make_agent(total=None):
    ag = A.Agent.__new__(A.Agent)
    ag.delta_apps, ag.delta_sites = {}, {}
    ag.app_names = {}
    ag.exceptions = ["music.youtube.com"]
    ag.total = total
    ag.site_cache = {}
    ag.tracker = mock.Mock()
    return ag


WINDOWS = {  # hwnd → (exe, 網站)
    1: ("masterduel.exe", ""),
    2: ("chrome.exe", "www.youtube.com"),
    3: ("chrome.exe", "facebook.com"),
    4: ("sc2_x64.exe", ""),
}


def run(ag, fg, visible):
    exe, site = WINDOWS[fg]
    with mock.patch.object(A, "visible_windows", return_value=visible), \
            mock.patch.object(A, "exe_info", side_effect=lambda h: (WINDOWS[h][0], "")), \
            mock.patch.object(A, "window_text", return_value="t"), \
            mock.patch.object(A, "is_browser", side_effect=lambda h: WINDOWS[h][0] == "chrome.exe"), \
            mock.patch.object(ag, "_site_of", side_effect=lambda h, title, now: WINDOWS[h][1], create=True):
        vis = ag._visible(fg, 0.0)
        ag._add_delta(exe, site, 1.0)
        ag._count_visible(vis, exe, site, 1.0)
    return vis


class CountVisible(unittest.TestCase):
    def test_video_on_other_monitor_counts(self):
        ag = make_agent()
        run(ag, 1, [1, 2])                       # 前景玩遊戲，另一個螢幕放 YouTube
        self.assertEqual(ag.delta_apps, {"masterduel.exe": 1.0, "chrome.exe": 1.0})
        self.assertEqual(ag.delta_sites, {"www.youtube.com": 1.0})

    def test_same_app_once(self):
        ag = make_agent()
        run(ag, 2, [2, 3])                       # 兩個 Chrome 視窗：程式只算一次，兩個網站各算
        self.assertEqual(ag.delta_apps, {"chrome.exe": 1.0})
        self.assertEqual(ag.delta_sites, {"www.youtube.com": 1.0, "facebook.com": 1.0})

    def test_shared_pool_once_per_second(self):
        total = {"items": [{"kind": "site", "target": "youtube.com"}, {"kind": "site", "target": "facebook.com"},
                           {"kind": "app", "target": "sc2_x64.exe"}]}
        ag = make_agent(total)
        run(ag, 2, [2, 3, 4])                    # 三個成員同時在螢幕上 → 共用池只扣一秒（前景那個）
        self.assertEqual(ag.delta_sites, {"www.youtube.com": 1.0})
        self.assertEqual(ag.delta_apps, {"chrome.exe": 1.0})
        ag = make_agent(total)
        run(ag, 1, [1, 3, 4])                    # 前景不是成員 → 另一個螢幕的第一個成員算一秒
        self.assertEqual(ag.delta_sites, {"facebook.com": 1.0})
        self.assertEqual(ag.delta_apps, {"masterduel.exe": 1.0, "chrome.exe": 1.0})


class OverlayOtherMonitor(unittest.TestCase):
    def test_timer_follows_visible_window(self):
        # 前景在別的程式，左邊螢幕開著 YouTube（共用總額度剩 29 分）→ 計時器照樣顯示，放在 YouTube 那個螢幕
        total = {"minutes": 60, "limit": 3600, "used": 31 * 60, "exhausted": False,
                 "items": [{"kind": "site", "target": "youtube.com"}]}
        ag = make_agent(total)
        ag.allowances = [{"kind": "site", "target": "youtube.com", "minutes": 0, "used": 0, "limit": 0,
                          "exhausted": False, "enforced": False}]
        ag.unconfirmed_sites, ag.unconfirmed_apps = {}, {}
        ag.overlay = mock.Mock(enabled=True)
        vis = run(ag, 1, [1, 2])
        ag.delta_sites, ag.delta_apps = {}, {}
        ag.update_overlay(1, "masterduel.exe", "", vis)
        text, warn, where = ag.overlay.show.call_args[0]
        self.assertEqual((text, warn, where), ("共用總額度　剩 29:00", False, 2))
        ag.update_overlay(1, "masterduel.exe", "", [])      # YouTube 縮小了 → 消失
        ag.overlay.hide.assert_called()


class FullscreenSite(unittest.TestCase):
    def test_keeps_site_when_address_bar_hidden(self):
        ag = make_agent()
        ag.reader = mock.Mock()
        ag.reader.url.return_value = "https://www.youtube.com/watch?v=x"
        self.assertEqual(ag._site_of(5, "影片 - YouTube", 0.0), "youtube.com")
        ag.reader.url.return_value = ""          # 按了全螢幕：網址列不見
        with mock.patch.object(A, "is_fullscreen", return_value=True):
            self.assertEqual(ag._site_of(5, "影片 - YouTube", 20.0), "youtube.com")
            self.assertEqual(ag._site_of(5, "下一部 - YouTube", 21.0), "youtube.com")
        with mock.patch.object(A, "is_fullscreen", return_value=False):
            self.assertEqual(ag._site_of(5, "新分頁", 40.0), "")      # 不是全螢幕又讀不到 → 不算網站


if __name__ == "__main__":
    unittest.main()
