"""網站 / 程式的小圖示（介面用）。

順序：內建圖示（focuslock/icons，常用網站）→ 本機快取（%LOCALAPPDATA%\\FocusLock\\icons）→ 先顯示彩色字母，
背景直接向那個網站要 favicon（不經過第三方服務），抓到後存進快取、通知介面重畫。
被封鎖中的網站抓不到（hosts 擋住），會先用字母，之後再試。
"""
from __future__ import annotations

import hashlib
import os
import queue
import re
import threading
import time
from io import BytesIO
from pathlib import Path

BUNDLED = Path(__file__).resolve().parent / "icons"
RETRY_AFTER = 3 * 86400            # 抓不到的網站，幾秒後再試
MASTER = 64                        # 存檔尺寸（顯示時再縮小）

# 程式 → 用哪個網站的圖示
APP_SITES = {
    "steam.exe": "store.steampowered.com", "epicgameslauncher.exe": "epicgames.com",
    "battle.net.exe": "battle.net", "riotclientservices.exe": "riotgames.com",
    "leagueclient.exe": "leagueoflegends.com", "masterduel.exe": "konami.com",
    "sc2_x64.exe": "starcraft2.blizzard.com", "genshinimpact.exe": "genshin.hoyoverse.com",
    "minecraft.exe": "minecraft.net", "roblox.exe": "roblox.com", "discord.exe": "discord.com",
    "line.exe": "line.me", "telegram.exe": "telegram.org", "whatsapp.exe": "whatsapp.com",
    "messenger.exe": "messenger.com", "spotify.exe": "spotify.com", "netflix.exe": "netflix.com",
    "vlc.exe": "videolan.org",
}

_LIMIT = threading.Semaphore(4)

PALETTE = ["#3d6fb6", "#2f7d4f", "#b5472a", "#7a4fb0", "#b0832a", "#2a8a8a", "#a0406e", "#5a6b7d"]


def cache_dir() -> Path:
    if os.environ.get("FOCUSLOCK_DEV") == "1":
        d = Path(__file__).resolve().parent.parent / "dev_data" / "icons"
    else:
        d = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FocusLock" / "icons"
    return d


def _safe(name: str) -> str:
    return re.sub(r"[^a-z0-9._-]", "_", name.lower())[:80]


def icon_domain(kind: str, target: str) -> str | None:
    if kind == "app":
        return APP_SITES.get(target.lower())
    t = target.lower().strip().split("/")[0]
    return t if "." in t else None


# ---------------------------------------------------------------- 下載（不需要 Tk）
def _get(url: str, timeout: float = 4.0) -> tuple[bytes, str]:
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) FocusLock-icons"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(2_000_000), r.geturl()


def _icon_links(html: str, base: str) -> list[str]:
    """首頁裡宣告的圖示，大的優先（apple-touch-icon 通常 180px）。"""
    from urllib.parse import urljoin
    found = []
    for tag in re.findall(r"(?is)<link\b[^>]*>", html):
        rel = re.search(r'(?i)\brel\s*=\s*["\']?([^"\'>]+)', tag)
        href = re.search(r'(?i)\bhref\s*=\s*["\']?([^"\'\s>]+)', tag)
        if not rel or not href or "icon" not in rel.group(1).lower() or "mask" in rel.group(1).lower():
            continue
        sizes = re.search(r'(?i)\bsizes\s*=\s*["\']?(\d+)', tag)
        size = int(sizes.group(1)) if sizes else (180 if "apple" in rel.group(1).lower() else 32)
        u = urljoin(base, href.group(1).replace("&amp;", "&"))
        if not u.lower().endswith(".svg"):
            found.append((size, u))
    found.sort(key=lambda x: -x[0])
    return [u for _, u in found]


def _to_png(data: bytes) -> bytes | None:
    from PIL import Image
    try:
        img = Image.open(BytesIO(data))
        if getattr(img, "format", "") == "ICO" and hasattr(img, "ico"):
            img.size = max(img.ico.sizes())          # .ico 裡挑最大的那張
        img = img.convert("RGBA")
    except Exception:
        return None
    if img.width < 12 or img.height < 12:
        return None
    img.thumbnail((MASTER, MASTER), Image.LANCZOS)
    out = BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def fetch_favicon(domain: str) -> bytes | None:
    """直接向網站本身要圖示，回傳 64px PNG；抓不到回 None。"""
    for host in (domain, "www." + domain) if not domain.startswith("www.") else (domain,):
        from urllib.parse import urljoin
        try:
            html, final = _get(f"https://{host}/")
            cands = _icon_links(html[:400_000].decode("utf-8", "ignore"), final)
        except Exception:                            # 首頁讀不到時，直接試 /favicon.ico
            final, cands = f"https://{host}/", []
        cands.append(urljoin(final, "/favicon.ico"))
        for u in cands[:4]:
            try:
                png = _to_png(_get(u)[0])
            except Exception:
                png = None
            if png:
                return png
    return None


# ---------------------------------------------------------------- Tk 圖片
class IconCache:
    """在主執行緒用：get() 立刻回傳圖片（沒有就先給字母），下載完成時呼叫 on_update()。"""

    def __init__(self, widget, size: int = 20, on_update=None):
        self.widget = widget
        self.size = size
        self.callbacks = [on_update] if on_update else []
        self.images: dict = {}
        self._alive: list = []         # Tk 圖片沒有參照就會被刪掉（已經顯示在畫面上的也會變空白），所以全部留著
        self.pending: set = set()
        self.inflight = 0
        self.q: queue.Queue = queue.Queue()
        self.ok = True
        try:
            import PIL.ImageTk  # noqa: F401
        except Exception:
            self.ok = False

    def subscribe(self, fn):
        self.callbacks.append(fn)

    def get(self, kind: str, target: str, size: int | None = None):
        if not self.ok:
            return ""
        size = size or self.size
        key = (kind, target.lower(), size)
        if key in self.images:
            return self.images[key]
        dom = icon_domain(kind, target)
        png = self._load(dom) if dom else None
        if png is None and dom and self._should_fetch(dom):
            self._fetch_later(dom)
        img = self._photo(png, size) if png else None
        if img is None:
            img = self._letter(target, size)
            self._alive.append(img)
        else:
            self.images[key] = img          # 只快取真的圖示；字母等下載結果出來再換
            return img
        self.images[("letter",) + key] = img
        return img

    def _load(self, dom: str) -> bytes | None:
        for p in (BUNDLED / f"{_safe(dom)}.png", cache_dir() / f"{_safe(dom)}.png"):
            try:
                return p.read_bytes()
            except OSError:
                continue
        return None

    def _should_fetch(self, dom: str) -> bool:
        if dom in self.pending:
            return False
        miss = cache_dir() / f"{_safe(dom)}.none"
        try:
            return time.time() - miss.stat().st_mtime > RETRY_AFTER
        except OSError:
            return True

    def _fetch_later(self, dom: str):
        self.pending.add(dom)
        self.inflight += 1

        def work():
            png = None
            try:
                with _LIMIT:
                    png = fetch_favicon(dom)
            except Exception:
                pass
            d = cache_dir()
            try:
                d.mkdir(parents=True, exist_ok=True)
                if png:
                    (d / f"{_safe(dom)}.png").write_bytes(png)
                else:
                    (d / f"{_safe(dom)}.none").write_text("", encoding="utf-8")
            except OSError:
                pass
            self.q.put(dom)
        threading.Thread(target=work, daemon=True).start()
        if self.inflight == 1:
            self.widget.after(500, self._poll)

    def _poll(self):
        changed = False
        while True:
            try:
                self.q.get_nowait()
            except queue.Empty:
                break
            changed = True
            self.inflight -= 1
        if changed:
            self.images = {k: v for k, v in self.images.items() if k[0] != "letter"}
            for fn in self.callbacks:
                try:
                    fn()
                except Exception:
                    pass
        if self.inflight > 0:
            try:
                self.widget.after(500, self._poll)
            except Exception:
                pass

    def _photo(self, png: bytes, size: int):
        from PIL import Image, ImageTk
        try:
            img = Image.open(BytesIO(png)).convert("RGBA")
            img = img.resize((size, size), Image.LANCZOS)
            return ImageTk.PhotoImage(img, master=self.widget)
        except Exception:
            return None

    def _letter(self, name: str, size: int):
        """沒有圖示時：圓角色塊＋第一個字。"""
        from PIL import Image, ImageDraw, ImageFont, ImageTk
        label = re.sub(r"^(www\.|m\.)", "", name.lower())
        ch = (label[:1] or "?").upper()
        color = PALETTE[int(hashlib.md5(label.encode()).hexdigest(), 16) % len(PALETTE)]
        s = size * 4
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((0, 0, s - 1, s - 1), radius=s // 4, fill=color)
        font = None
        for f in ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf"):
            try:
                font = ImageFont.truetype(f, int(s * 0.62))
                break
            except OSError:
                continue
        font = font or ImageFont.load_default()
        d.text((s / 2, s / 2), ch, fill="white", font=font, anchor="mm")
        img = img.resize((size, size), Image.LANCZOS)
        return ImageTk.PhotoImage(img, master=self.widget)


_shared: dict = {}


def shared(widget, size: int = 20) -> IconCache:
    """同一個視窗共用一份（同一張圖不重複下載）。"""
    root = widget.winfo_toplevel().nametowidget(".")
    key = (str(root), size)
    if key not in _shared:
        _shared[key] = IconCache(root, size)
    return _shared[key]
