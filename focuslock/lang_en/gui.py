"""English for focuslock/gui.py (main window, Block tab, dialogs)."""

EN = {
    # constants translated where shown
    "我確定要放棄這次專注": "I give up this focus session",
    "（全部清單）": "(All lists)",
    "全部清單": "all lists",
    "倒數": "Countdown",
    "封鎖到": "Block until",
    "番茄鐘": "Pomodoro",
    "延長封鎖": "Extend block",
    "開始封鎖": "Start block",

    "{d} 天 ": "{d} d ",
    "FocusLock 專注鎖": "FocusLock",
    "  每日額度  ": "  Daily allowance  ",
    "  封鎖  ": "  Block  ",
    "  定時封鎖  ": "  Schedules  ",
    "  使用時間  ": "  Screen time  ",
    "連線中…": "Connecting…",
    "清單：": "List:",
    "新增清單": "New list",
    "重新命名": "Rename",
    "刪除清單": "Delete list",
    "網站（例如 youtube.com）": "Websites (e.g. youtube.com)",
    "程式（例如 discord.exe）": "Apps (e.g. discord.exe)",
    "網址關鍵字（例如 youtube.com/shorts）": "URL keywords (e.g. youtube.com/shorts)",
    "儲存清單": "Save list",
    "還原": "Revert",
    "✓ 常用網站…": "✓ Common sites…",
    "例外…": "Exceptions…",
    "例外（{n}）…": "Exceptions ({n})…",
    "★ 推薦": "★ Suggestions",
    "＋ 執行中的程式…": "+ Running apps…",
    "小時": "h",
    "分": "min",
    "秒": "s",
    "10 秒測試": "10s test",
    "25 分": "25 min",
    "1 小時": "1 h",
    "專注": "Focus",
    "休息": "Break",
    "共": "Rounds",
    "輪": "",
    "套用到：": "Apply to:",
    "重置券（立即結束倒數、番茄鐘、定時封鎖）": "Reset ticket (ends countdown, Pomodoro and schedules now)",
    "使用重置券": "Use reset ticket",
    "請輸入 00:00～23:59": "Enter 00:00–23:59",
    "明天 ": "tomorrow ",
    "{h} 小時 {m} 分": "{h} h {m} min",
    "{m} 分": "{m} min",
    "→ {day}{time}，還有 {hm}": "→ {day}{time}, {hm} from now",
    "連不上背景引擎。\n請確認已執行 install.ps1 完成安裝。":
        "Can't reach the background engine.\nMake sure install.ps1 has been run to install it.",
    "未知錯誤": "Unknown error",
    "⚠ 背景引擎沒有在執行": "⚠ The background engine isn't running",
    "請以系統管理員身分執行 install.ps1；安裝後引擎最多 1 分鐘內會自動啟動。":
        "Run install.ps1 as administrator; after installing, the engine starts within 1 minute.",
    "🔒 鎖定中，到 {time}": "🔒 Locked until {time}",
    "這份清單鎖定中：只能新增項目，不能刪除。": "This list is locked: you can add items but not remove them.",
    "關鍵字：含「/」代表網站＋路徑（例如 youtube.com/shorts 只擋 Shorts）；不含「/」則網址裡有這個字就擋。":
        "Keywords: with \"/\" it means site + path (e.g. youtube.com/shorts blocks only Shorts); "
        "without \"/\" any URL containing the word is blocked.",
    "🔒 封鎖中　剩餘 {left}": "🔒 Blocking · {left} left",
    "時間到之前無法關閉，只能使用重置券（每日額度用完的部分要到「每日額度」用額度券或換時間）。":
        "Can't be turned off before time is up except with a reset ticket (for a used-up daily allowance, "
        "use an allowance ticket or Earn time in the Daily allowance tab).",
    "每日額度用完了：到「每日額度」分頁用額度券，或用「換時間」學習加時。":
        "Daily allowance used up: use an allowance ticket in the Daily allowance tab, or study to Earn time.",
    "；": "; ",
    "。預計 {end} 全部結束。": ". All ends at {end}. ",
    "。": ". ",
    "☕ 番茄鐘休息中　{left} 後繼續專注": "☕ Pomodoro break · focus resumes in {left}",
    "第 {round}/{rounds} 輪": "Round {round}/{rounds}",
    "🔓 目前沒有封鎖": "🔓 Not blocking",
    "下一次定時封鎖：": "Next schedule: ",
    "封鎖中": "Blocking",
    "剩餘 {left}　·　重置券 {tl}/{tw}　·　額度券 {al}/{aw}":
        "{left} left  ·  Reset tickets {tl}/{tw}  ·  Allowance tickets {al}/{aw}",
    "自由時間": "Free time",
    "今天額度方案：{act}　·　": "Today's plan: {act}  ·  ",
    "重置券 {tl}/{tw}　·　額度券 {al}/{aw}": "Reset tickets {tl}/{tw}  ·  Allowance tickets {al}/{aw}",
    "本週剩餘：{left} / {per} 張（每週一補充）": "Left this week: {left} / {per} (refilled every Monday)",
    "這份清單有還沒儲存的變更，要先儲存嗎？": "This list has unsaved changes. Save first?",
    "「{name}」已儲存。": "\"{name}\" saved.",
    "清單名稱（例如：工作、晚上）：": "List name (e.g. Work, Evening):",
    "新的清單名稱：": "New list name:",
    "確定要刪除「{name}」嗎？\n這份清單的定時封鎖也會一起刪除。":
        "Delete \"{name}\"?\nIts schedules will be deleted too.",
    "執行中的程式（雙擊加入）": "Running apps (double-click to add)",
    "加入選取的程式（記得按儲存清單）": "Add selected app (remember to Save list)",
    "「{name}」": "\"{name}\"",
    "請先在清單裡加入要封鎖的網站、程式或關鍵字": "Add websites, apps or keywords to the list first",
    "番茄鐘的時間和輪數請輸入整數": "Enter whole numbers for Pomodoro times and rounds",
    "即將開始番茄鐘（{label}）：專注 {w} 分 → 休息 {b} 分，共 {n} 輪，約 {h} 小時 {m} 分。\n\n專注時段會封鎖，休息時段自動解除。":
        "Starting Pomodoro ({label}): focus {w} min → break {b} min, {n} rounds, "
        "about {h} h {m} min.\n\nFocus periods are blocked; breaks unblock automatically.",
    "確認": "Confirm",
    "\n開始後無法中途停止，只能使用重置券。確定嗎？":
        "\nOnce started it can't be stopped except with a reset ticket. Continue?",
    "請輸入正確的時間（00:00～23:59）": "Enter a valid time (00:00–23:59)",
    "請輸入整數的小時、分鐘與秒": "Enter whole numbers for hours, minutes and seconds",
    "封鎖時間至少要 10 秒": "Block time must be at least 10 seconds",
    "即將封鎖{label}到 {day}{time}（還有 {left}）。": "About to block {label} until {day}{time} ({left} from now).",
    "即將延長{label} {left}。": "About to extend {label} by {left}.",
    "即將封鎖{label} {left}。": "About to block {label} for {left}.",
    "\n\n開始後在時間結束前無法取消，只能使用重置券。確定嗎？":
        "\n\nOnce started it can't be cancelled before time is up except with a reset ticket. Continue?",
    "這會立即結束目前所有的封鎖（倒數、番茄鐘、這一段定時；每日額度不包含，請用額度重置券），並用掉 1 張重置券（本週剩 {left} 張）。\n\n如果確定，請輸入：{phrase}":
        "This ends all current blocking now (countdown, Pomodoro, the current schedule; not the daily "
        "allowance, which needs an allowance ticket) and uses 1 reset ticket ({left} left this week).\n\n"
        "If you're sure, type: {phrase}",
    "輸入的文字不正確": "The text doesn't match",
    "已解除封鎖。本週剩餘 {left} 張重置券。": "Unblocked. {left} reset tickets left this week.",
    "確定使用": "Use it",
    "清單有還沒儲存的變更，確定要關閉嗎？": "The list has unsaved changes. Close anyway?",
    "定時封鎖有還沒儲存的變更。\n\n要先儲存嗎？\n（是 = 儲存、否 = 不儲存直接關閉、取消 = 回去）":
        "Schedules have unsaved changes.\n\nSave first?\n(Yes = save, No = close without saving, Cancel = go back)",
}
