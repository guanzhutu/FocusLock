import importlib
import pkgutil
import re
import string
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import i18n  # noqa: E402

FIELDS = string.Formatter()


def fields(s: str) -> set[str]:
    return {f for _, f, _, _ in FIELDS.parse(s) if f is not None}


class I18n(unittest.TestCase):
    def tearDown(self):
        i18n.set_lang("zh")

    def test_default_chinese_unchanged(self):
        i18n.set_lang("zh")
        self.assertEqual(i18n.t("今天剩 {n} 分鐘。", n=5), "今天剩 5 分鐘。")
        self.assertEqual(i18n.t("自由時間"), "自由時間")

    def test_english_and_fallback(self):
        i18n.set_lang("en")
        i18n._load_en()["__測試__ {n} 個"] = "__test__ {n} items"
        self.assertEqual(i18n.t("__測試__ {n} 個", n=3), "__test__ 3 items")
        self.assertEqual(i18n.t("沒有翻譯的句子"), "沒有翻譯的句子")      # 找不到翻譯就顯示中文
        i18n.set_lang("xx")
        self.assertEqual(i18n.LANG, "zh")

    def test_translations_keep_same_placeholders(self):
        """每一筆英文翻譯的 {變數} 都要和中文原文一樣，否則英文模式會出錯。"""
        from focuslock import lang_en
        bad = []
        for m in pkgutil.iter_modules(lang_en.__path__):
            mod = importlib.import_module(f"focuslock.lang_en.{m.name}")
            for zh, en in getattr(mod, "EN", {}).items():
                try:
                    if fields(zh) != fields(en):
                        bad.append(f"{m.name}: {zh!r} -> {en!r}")
                except ValueError as e:
                    bad.append(f"{m.name}: {zh!r} ({e})")
                if re.search(r"[一-鿿]", en):
                    bad.append(f"{m.name}: English still has Chinese: {en!r}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
