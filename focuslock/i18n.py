"""雙語（預設中文，可以切換英文）。

用法：from focuslock.i18n import t
      t("今天剩 {n} 分鐘。", n=5)

- 原文（中文）就是 key；中文模式直接用原文，所以中文畫面和以前完全一樣
- 英文翻譯放在 focuslock/lang_en/*.py，每個檔案一個 EN = {"中文原文": "English"} 字典
  （依介面分檔，幾個人可以同時翻不同檔案；找不到翻譯就顯示原本的中文，不會壞掉）
- 原文裡的 {名稱} 是變數，英文翻譯要保留同樣的 {名稱}
- 語言設定：介面和小幫手存在 %LOCALAPPDATA%\\FocusLock\\agent_settings.json 的 "lang"；
  引擎（以 SYSTEM 執行）存在自己的狀態裡，由介面切換時一起送過去（cmd: set_lang）
"""
from __future__ import annotations

import importlib
import json
import os
import pkgutil
from pathlib import Path

LANGS = ("zh", "en")
LANG = "zh"
_EN: dict[str, str] | None = None


def _load_en() -> dict[str, str]:
    global _EN
    if _EN is None:
        _EN = {}
        try:
            from focuslock import lang_en
            for m in pkgutil.iter_modules(lang_en.__path__):
                mod = importlib.import_module(f"focuslock.lang_en.{m.name}")
                _EN.update(getattr(mod, "EN", {}))
        except Exception:
            pass
    return _EN


def t(zh: str, **kw) -> str:
    """把中文原文換成目前語言；kw 是原文裡 {名稱} 的值。"""
    s = zh if LANG == "zh" else _load_en().get(zh, zh)
    if kw:
        try:
            return s.format(**kw)
        except (KeyError, IndexError, ValueError):
            return zh.format(**kw)
    return s


def set_lang(lang: str) -> None:
    global LANG
    LANG = lang if lang in LANGS else "zh"


def _settings_path() -> Path:
    if os.environ.get("FOCUSLOCK_DEV") == "1":
        return Path(__file__).resolve().parent.parent / "dev_data" / "agent_settings.json"
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FocusLock" / "agent_settings.json"


def load_user_lang() -> str:
    """介面 / 小幫手：讀使用者選的語言並套用。"""
    try:
        lang = json.loads(_settings_path().read_text(encoding="utf-8")).get("lang", "zh")
    except (OSError, ValueError):
        lang = "zh"
    set_lang(lang)
    return LANG


def save_user_lang(lang: str) -> None:
    p = _settings_path()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d["lang"] = lang if lang in LANGS else "zh"
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d), encoding="utf-8")
    except OSError:
        pass
