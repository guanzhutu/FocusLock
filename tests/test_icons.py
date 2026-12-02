import sys
import unittest
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import icons as I  # noqa: E402
from focuslock.catalog import all_catalog_sites  # noqa: E402


class IconHelpers(unittest.TestCase):
    def test_icon_links_prefers_big_and_skips_svg_mask(self):
        html = """<link rel="icon" href="/fav.svg"><link rel="mask-icon" href="/m.png">
        <link rel="shortcut icon" href="/favicon-32.png" sizes="32x32">
        <link href="/apple.png" rel="apple-touch-icon">"""
        self.assertEqual(I._icon_links(html, "https://x.com/a/"),
                         ["https://x.com/apple.png", "https://x.com/favicon-32.png"])

    def test_ico_largest_frame_to_png(self):
        from PIL import Image
        buf = BytesIO()
        Image.new("RGBA", (48, 48), "red").save(buf, "ICO", sizes=[(16, 16), (48, 48)])
        png = I._to_png(buf.getvalue())
        self.assertEqual(Image.open(BytesIO(png)).size, (48, 48))
        self.assertIsNone(I._to_png(b"<html>not an image</html>"))

    def test_domains(self):
        self.assertEqual(I.icon_domain("app", "Discord.exe"), "discord.com")
        self.assertIsNone(I.icon_domain("app", "unknown.exe"))
        self.assertEqual(I.icon_domain("site", "music.youtube.com/watch"), "music.youtube.com")

    def test_tray_icons_present(self):
        for name in ("tray_free.ico", "tray_lock.ico"):
            self.assertTrue((I.BUNDLED / name).exists(), name)
        self.assertTrue(all("." in d for d in all_catalog_sites()))


class IconCacheTk(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display")
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_cached_and_letter(self):
        from PIL import Image
        buf = BytesIO()
        Image.new("RGBA", (64, 64), "blue").save(buf, "PNG")
        c = I.IconCache(self.root, 20)
        c._should_fetch = lambda dom: False            # 測試不連網
        c._load = lambda dom: buf.getvalue() if dom == "facebook.com" else None   # 模擬已下載的圖示
        fb = c.get("site", "facebook.com")
        self.assertEqual((fb.width(), fb.height()), (20, 20))
        self.assertIs(c.get("site", "facebook.com"), fb)   # 快取
        letter = c.get("app", "unknown.exe")
        self.assertEqual(letter.width(), 20)


if __name__ == "__main__":
    unittest.main()
