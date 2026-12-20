"""core.py 的英文翻譯（規則錯誤訊息、封鎖原因、定時 / 額度描述）。"""
EN = {
    # 列舉、預設名稱
    "、": ", ",
    "預設清單": "Default list",
    "預設": "Default",
    "未命名清單": "Untitled list",
    "未命名方案": "Untitled plan",
    "（已刪除的清單）": "(deleted list)",
    # 定時描述
    "週{days}": "{days}",
    "{start}–（隔天）{end}": "{start}–{end} (next day)",
    "{month}/{day}（{weekday}） {span}": "{month}/{day} ({weekday}) {span}",
    "{target} 每天 {minutes} 分鐘": "{target}: {minutes} min/day",
    # 封鎖原因
    "倒數：{name}": "Countdown: {name}",
    "番茄鐘第 {round}/{rounds} 輪專注中：{names}": "Pomodoro round {round}/{rounds}, focusing: {names}",
    "番茄鐘第 {round}/{rounds} 輪休息中：{names}": "Pomodoro round {round}/{rounds}, on break: {names}",
    "定時 {schedule}：{name}": "Schedule {schedule}: {name}",
    "額度用完：{target}": "Allowance used up: {target}",
    # 時間 / 定時錯誤
    "時間格式不正確：{value}（請用 HH:MM）": "Invalid time: {value} (use HH:MM)",
    "時間超出範圍：{value}": "Time out of range: {value}",
    "開始和結束時間不能一樣": "Start and end times can't be the same",
    "日期格式不正確：{value}": "Invalid date: {value}",
    "請至少選一天": "Select at least one day",
    # 額度錯誤
    "額度類型只能是網站或程式": "An allowance must be for a website or an app",
    "請輸入正確的網站（例如 youtube.com）或程式（例如 discord.exe）":
        "Enter a valid website (e.g. youtube.com) or app (e.g. discord.exe)",
    "{target} 是系統必要程式，不能設定額度": "{target} is a required system program and can't have an allowance",
    "分鐘數請輸入整數": "Minutes must be a whole number",
    "每日額度需介於 1 到 1440 分鐘": "Daily allowance must be between 1 and 1440 min",
    # 清單
    "找不到這份清單": "List not found",
    "「{name}」鎖定中，只能新增，不能移除：{items}": "\"{name}\" is locked. You can add items but not remove: {items}",
    "至少要保留一份清單": "You need to keep at least one list",
    "「{name}」鎖定中，不能刪除": "\"{name}\" is locked and can't be deleted",
    "「{name}」正在番茄鐘中，不能刪除": "\"{name}\" is in a Pomodoro and can't be deleted",
    "「{name}」是空的，請先加入要封鎖的網站、程式或關鍵字":
        "\"{name}\" is empty. Add websites, apps or keywords to block first",
    # 倒數 / 番茄鐘
    "封鎖時間需介於 {min} 秒到 {max} 天之間": "Block time must be between {min} seconds and {max} days",
    "目前的封鎖還有 {h} 小時 {m} 分，已經比你選的時間更晚結束了（封鎖只能延長，不能縮短）":
        "The current block still has {h} h {m} min left and already ends later than the time you picked "
        "(blocks can only be extended, not shortened)",
    "番茄鐘的時間和輪數請輸入整數": "Enter whole numbers for Pomodoro times and rounds",
    "番茄鐘：專注 1–240 分、休息 1–120 分、1–12 輪": "Pomodoro: focus 1–240 min, break 1–120 min, 1–12 rounds",
    "已經有一個番茄鐘在進行中": "A Pomodoro is already running",
    # 定時 / 預定
    "預定封鎖要用解鎖券才能取消或改時間：{items}":
        "Scheduled one-off blocks need an Unlock ticket to cancel or reschedule: {items}",
    "鎖定中的清單只能新增定時，不能刪除或修改：{items}":
        "Locked lists can only get new schedules; you can't delete or change: {items}",
    "這個時段已經過去了：{schedule}": "This time slot has already passed: {schedule}",
    "找不到這個預定封鎖": "Scheduled block not found",
    "這個預定封鎖已經開始了，只能用重置券結束": "This scheduled block has already started. Only a Reset ticket can end it",
    "本週的解鎖券用完了（下週一補充），這個預定封鎖會照計畫進行":
        "No Unlock tickets left this week (refilled Monday). This block will go ahead as planned",
    "預定封鎖最長 24 小時": "A scheduled one-off block can be at most 24 h",
    "已經有一模一樣的時段了": "That exact time slot already exists",
    # 方案
    "找不到這個額度方案": "Plan not found",
    "至少要保留一個額度方案": "You need to keep at least one plan",
    "「{name}」還被設定在平日或假日使用，請先改用別的方案":
        "\"{name}\" is still assigned to some days. Switch those days to another plan first",
    "「{name}」正在臨時使用中，請先取消臨時切換": "\"{name}\" is in temporary use. Cancel the temporary switch first",
    "需要指定週一到週日的方案": "A plan is needed for each day, Monday to Sunday",
    "結束日期格式不正確": "Invalid end date",
    "結束日期不能早於今天": "End date can't be before today",
    "臨時切換最長一年": "A temporary switch can last at most one year",
    # 換時間
    "不支援的換時間方式": "Unsupported way to earn time",
    "上一次測驗沒通過，請 {n} 分鐘後再試": "You didn't pass the last quiz. Try again in {n} min",
    "今天已經換過 {n} 次了，明天（下次重置後）再來": "You've already earned time {n} times today. Come back after the next reset",
    "今天的額度裡沒有這個項目": "This item isn't in today's allowances",
    "還沒有設定可以觀看的頻道": "No channels set up for watching yet",
    "這次觀看已經失效，請從 FocusLock 重新開始": "This session has expired. Start again from FocusLock",
    "影片代碼不正確": "Invalid video ID",
    "還沒選影片": "No video chosen yet",
    "這次不是 BBC 聽力": "This session isn't BBC listening",
    "這一集的重點單字太少，請換一集": "This episode has too few key words. Pick another one",
    "哪個說法的意思是：{definition}": "Which phrase means: {definition}",
    "節目裡的句子，空格應該填？\n「{sentence}」": "Fill in the blank from the episode:\n\"{sentence}\"",
    "這次不是 ELLLO": "This session isn't ELLLO",
    "這一課的測驗題目太少，請換一課": "This lesson has too few quiz questions. Pick another one",
    "（{prompt}）": "({prompt})",
    "要先把這一集聽完，才能開始測驗": "Finish listening to the episode before starting the quiz",
    "這次不是英文測驗": "This session isn't an English quiz",
    "「{word}」的意思是？": "What does \"{word}\" mean?",
    "哪個單字的意思是：{definition}": "Which word means: {definition}",
    "測驗還沒開始": "The quiz hasn't started",
    # 例外 / 券
    "封鎖中不能新增例外（只能刪除）：{items}": "Can't add exceptions while blocking (only remove): {items}",
    "今天的方案裡沒有這個額度": "This allowance isn't in today's plan",
    "這個額度還沒用完，用完之後才能用額度重置券": "This allowance isn't used up yet. Allowance tickets work only after it's used up",
    "本週的額度重置券用完了（下週一補充）。要再加時間，請用「換時間」學習":
        "No Allowance tickets left this week (refilled Monday). To get more time, use Earn time",
    "現在只有每日額度用完。重置券不能用在額度上，請到「每日額度」用額度重置券或換時間":
        "Only a daily allowance is used up. Reset tickets don't work on allowances; "
        "use an Allowance ticket or Earn time under Daily allowance",
    "目前沒有在封鎖，不需要使用重置券": "Nothing is blocked right now, so no Reset ticket is needed",
    "本週的重置券已經用完了，下週一才會補充": "No Reset tickets left this week. They refill on Monday",

    # 共用總額度
    "共用總額度": "Shared limit",
    "各自額度＋共用總額度": "per item + shared limit",
    "額度模式：各自額度": "Mode: per item",
    "額度模式：共用總額度 每天 {hm}": "Mode: shared limit {hm} a day",
    "共用總額度需介於 1 到 1440 分鐘": "The shared limit must be between 1 and 1440 min",
    "額度模式不正確": "Invalid allowance mode",
    "共用總額度用完": "Shared limit used up",
    "今天的方案沒有用共用總額度": "Today's plan doesn't use a shared limit",
    "今天是「共用總額度」模式，各項目的分鐘數不算；請把換到的時間加到共用總額度":
        "Today uses the shared limit: item minutes don't count. Add earned time to the shared limit instead",
    "共用總額度還沒用完，用完之後才能用額度重置券":
        "The shared limit isn't used up yet. Allowance tickets work only after it's used up",
    "今天是「共用總額度」模式，各項目不會因為自己的分鐘數封鎖；要解除請對共用總額度使用額度券":
        "Today uses the shared limit: items aren't blocked by their own minutes. Use the ticket on the shared limit instead",
    "「{target}」自己的額度還沒用完，是共用總額度用完了；請對共用總額度使用額度券":
        "\"{target}\" still has its own minutes; the shared limit is what ran out. Use the ticket on the shared limit",
}
