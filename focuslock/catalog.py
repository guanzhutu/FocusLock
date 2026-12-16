"""常用網站目錄：給介面的勾選式挑選器用。每一項是 (網域, 顯示名稱)。"""
from __future__ import annotations

from focuslock.i18n import t

SITE_CATEGORIES: list[tuple[str, list[tuple[str, str]]]] = [
    ("社群", [
        ("facebook.com", "Facebook"), ("instagram.com", "Instagram"), ("threads.net", "Threads"),
        ("x.com", "X（Twitter）"), ("bsky.app", "Bluesky"), ("tiktok.com", "TikTok"),
        ("reddit.com", "Reddit"), ("tumblr.com", "Tumblr"), ("pinterest.com", "Pinterest"),
        ("linkedin.com", "LinkedIn"), ("dcard.tw", "Dcard"), ("ptt.cc", "PTT"),
    ]),
    ("聊天", [
        ("discord.com", "Discord"), ("whatsapp.com", "WhatsApp"), ("messenger.com", "Messenger"),
        ("line.me", "LINE"), ("telegram.org", "Telegram"),
    ]),
    ("影音", [
        ("youtube.com", "YouTube"), ("bilibili.com", "bilibili"), ("twitch.tv", "Twitch"),
        ("dailymotion.com", "Dailymotion"), ("huya.com", "虎牙"), ("douyu.com", "鬥魚"),
        ("vimeo.com", "Vimeo"),
    ]),
    ("串流影劇", [
        ("netflix.com", "Netflix"), ("disneyplus.com", "Disney+"), ("primevideo.com", "Prime Video"),
        ("max.com", "Max"), ("hulu.com", "Hulu"), ("kktv.me", "KKTV"), ("friday.tw", "friDay影音"),
        ("linetv.tw", "LINE TV"),
    ]),
    ("遊戲", [
        ("store.steampowered.com", "Steam 商店"), ("steamcommunity.com", "Steam 社群"),
        ("epicgames.com", "Epic Games"), ("gamer.com.tw", "巴哈姆特"), ("gamer.com", "gamer.com"),
        ("masterduelmeta.com", "Master Duel Meta"), ("fandom.com", "Fandom"), ("ign.com", "IGN"),
    ]),
    ("其他", [
        ("imgur.com", "Imgur"), ("9gag.com", "9GAG"), ("xkcd.com", "xkcd"),
        ("shopee.tw", "蝦皮"), ("amazon.com", "Amazon"), ("news.ycombinator.com", "Hacker News"),
    ]),
]

# 常用例外（永遠允許）：(規則, 顯示名稱, 說明)
EXCEPTION_PRESETS: list[tuple[str, str, str]] = [
    ("music.youtube.com", "YouTube Music", "封鎖 YouTube 時仍可聽音樂"),
    ("studio.youtube.com", "YouTube Studio", "管理自己的頻道"),
    ("file://", "本機檔案", "file:// 開頭的本機檔案（例如 PDF），不會被關鍵字誤擋"),
    ("accounts.google.com", "Google 登入", "登入其他 Google 服務時需要"),
    ("discord.com/developers", "Discord 開發者", "封鎖 Discord 時仍可看開發文件"),
]


APP_CATEGORIES: list[tuple[str, list[tuple[str, str]]]] = [
    ("遊戲平台與遊戲", [
        ("steam.exe", "Steam"), ("epicgameslauncher.exe", "Epic Games"), ("battle.net.exe", "Battle.net"),
        ("riotclientservices.exe", "Riot（LoL / Valorant）"), ("leagueclient.exe", "League of Legends"),
        ("masterduel.exe", "Yu-Gi-Oh! Master Duel"), ("sc2_x64.exe", "StarCraft II"), ("genshinimpact.exe", "原神"),
        ("minecraft.exe", "Minecraft"), ("roblox.exe", "Roblox"),
    ]),
    ("聊天", [
        ("discord.exe", "Discord"), ("line.exe", "LINE"), ("telegram.exe", "Telegram"),
        ("whatsapp.exe", "WhatsApp"), ("messenger.exe", "Messenger"),
    ]),
    ("影音", [
        ("spotify.exe", "Spotify"), ("netflix.exe", "Netflix"), ("vlc.exe", "VLC"),
    ]),
]

# 永遠不推薦封鎖的程式（瀏覽器要用網站層級處理；其他是系統或 FocusLock 本身）
NEVER_SUGGEST_APPS = {
    "chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "explorer.exe",
    "python.exe", "pythonw.exe", "lockapp.exe", "searchhost.exe", "applicationframehost.exe",
    "shellexperiencehost.exe", "startmenuexperiencehost.exe", "textinputhost.exe", "systemsettings.exe",
    "taskmgr.exe", "dwm.exe", "",
}


def all_catalog_sites() -> set[str]:
    return {d for _, items in SITE_CATEGORIES for d, _ in items}


def all_catalog_apps() -> set[str]:
    return {a for _, items in APP_CATEGORIES for a, _ in items}


# 顯示用（資料結構裡是中文；介面顯示時要經過下面這些函式，英文模式才會翻譯）
def category_label(name: str) -> str:
    """分類名稱（社群、聊天、影音…）的顯示文字。"""
    return t(name)


def item_label(name: str) -> str:
    """SITE_CATEGORIES / APP_CATEGORIES 裡顯示名稱的目前語言版本（巴哈姆特 → Bahamut）。"""
    return t(name)


def exception_presets() -> list[tuple[str, str, str]]:
    """EXCEPTION_PRESETS 的目前語言版本：(規則, 顯示名稱, 說明)。"""
    return [(rule, t(name), t(desc)) for rule, name, desc in EXCEPTION_PRESETS]


def site_label(domain: str) -> str:
    for _, items in SITE_CATEGORIES:
        for d, name in items:
            if d == domain:
                return t(name)
    return ""


def app_label(exe: str) -> str:
    for _, items in APP_CATEGORIES:
        for a, name in items:
            if a == exe:
                return t(name)
    return ""
