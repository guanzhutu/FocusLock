"""共用設定：路徑、連接埠、與引擎溝通的函式。"""
import json
import os
import socket
from pathlib import Path

from focuslock.i18n import t

APP_NAME = "FocusLock"
TASK_NAME = "FocusLock"      # 工作排程器中的工作名稱

# 開發模式：資料放在專案資料夾，hosts 改寫到測試檔，不會動到系統
DEV = os.environ.get("FOCUSLOCK_DEV") == "1"
# 引擎只監聽 127.0.0.1；開發模式用不同連接埠，避免和已安裝的正式引擎互相干擾
PORT = 47614 if DEV else 47613
# 看影片換額度的播放頁（只監聽 127.0.0.1）
EARN_PORT = 47616 if DEV else 47615


def data_dir() -> Path:
    if DEV:
        d = Path(__file__).resolve().parent.parent / "dev_data"
    else:
        d = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def hosts_path() -> Path:
    if DEV:
        return data_dir() / "hosts_test.txt"
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return Path(root) / "System32" / "drivers" / "etc" / "hosts"


def send_request(msg: dict, timeout: float = 3.0) -> dict:
    """送一個 JSON 指令給引擎並取得回覆。引擎沒在跑時會拋出 OSError。"""
    with socket.create_connection(("127.0.0.1", PORT), timeout=timeout) as s:
        s.sendall((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
        with s.makefile("r", encoding="utf-8") as f:
            line = f.readline()
    if not line:
        raise OSError(t("引擎沒有回應"))
    return json.loads(line)
