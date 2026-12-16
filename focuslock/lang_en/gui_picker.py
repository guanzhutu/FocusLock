"""English for focuslock/gui_picker.py (common sites / exceptions picker), incl. catalog labels it shows."""

EN = {
    "選擇文字檔（每行一個）": "Choose a text file (one per line)",
    "文字檔": "Text files",
    "所有檔案": "All files",
    "匯入": "Import",
    "看不懂這個檔案的編碼": "Can't read this file's encoding",
    "選擇常用網站與例外": "Common sites and exceptions",
    "  封鎖網站（{name}）  ": "  Blocked websites ({name})  ",
    "  例外（永遠允許）  ": "  Exceptions (always allowed)  ",
    "這份清單鎖定中：只能新增，已勾選的不能取消。": "This list is locked: you can add sites, but checked ones can't be unchecked.",
    "勾選要封鎖的網站（含子網域）。按「套用並儲存」後會更新清單；不在目錄裡的可以在下方「其他」或清單文字框加。":
        "Check websites to block (subdomains included). \"Apply and save\" updates the list; add sites not in "
        "the catalog under \"Other\" below or in the list text box.",
    "全選": "All",
    "全不選": "None",
    "其他（不在目錄中）": "Other (not in catalog)",
    "（沒有）": "(none)",
    "匯入文字檔…": "Import text file…",
    "取消": "Cancel",
    "套用並儲存": "Apply and save",
    "已勾選 {n} 個網站": "{n} websites checked",
    "讀到 {got} 個網站，新勾選 {added} 個。\n記得按「套用並儲存」。":
        "Read {got} websites, {added} newly checked.\nRemember to click \"Apply and save\".",
    "「{name}」已儲存：{n} 個網站。": "\"{name}\" saved: {n} websites.",
    "目前在封鎖中：只能取消勾選（刪除例外），不能新增。":
        "Blocking now: you can only uncheck (remove exceptions), not add new ones.",
    "勾選的網站永遠不會被封鎖（所有清單、網址關鍵字、每日額度都適用）。例如封鎖 youtube.com，但允許 YouTube Music。":
        "Checked sites are never blocked (applies to all lists, URL keywords and the daily allowance). "
        "E.g. block youtube.com but allow YouTube Music.",
    "常用例外": "Common exceptions",
    "{name}（{rule}）": "{name} ({rule})",
    "其他例外（每行一個，例如 docs.google.com 或 discord.com/developers）":
        "Other exceptions (one per line, e.g. docs.google.com or discord.com/developers)",
    "儲存例外": "Save exceptions",
    "讀到 {n} 個例外。記得按「儲存例外」。": "Read {n} exceptions. Remember to click \"Save exceptions\".",
    "、": ", ",
    "（無）": "(none)",
    "例外已儲存：{shown}": "Exceptions saved: {shown}",

    # catalog.py labels shown in this picker
    "社群": "Social",
    "聊天": "Chat",
    "影音": "Video",
    "串流影劇": "Streaming",
    "遊戲": "Games",
    "其他": "Other",
    "X（Twitter）": "X (Twitter)",
    "虎牙": "Huya",
    "鬥魚": "Douyu",
    "friDay影音": "friDay Video",
    "Steam 商店": "Steam Store",
    "Steam 社群": "Steam Community",
    "巴哈姆特": "Bahamut",
    "蝦皮": "Shopee",
    "封鎖 YouTube 時仍可聽音樂": "Music still works while YouTube is blocked",
    "管理自己的頻道": "Manage your own channel",
    "本機檔案": "Local files",
    "file:// 開頭的本機檔案（例如 PDF），不會被關鍵字誤擋": "Local file:// files (e.g. PDFs) won't be caught by keywords",
    "Google 登入": "Google sign-in",
    "登入其他 Google 服務時需要": "Needed to sign in to other Google services",
    "Discord 開發者": "Discord Developers",
    "封鎖 Discord 時仍可看開發文件": "Developer docs still work while Discord is blocked",
}
