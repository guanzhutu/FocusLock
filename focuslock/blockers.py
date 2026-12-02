"""實際執行封鎖：改寫 hosts 檔、結束黑名單程式。只用標準函式庫 + ctypes。"""
from __future__ import annotations

import ctypes
import socket
from concurrent.futures import ThreadPoolExecutor, wait
import struct
import subprocess
from ctypes import wintypes
from pathlib import Path

BEGIN = "# >>> FocusLock BEGIN (自動產生，封鎖中請勿修改)"
END = "# <<< FocusLock END"
CREATE_NO_WINDOW = 0x08000000


# ---------------------------------------------------------------- hosts
def expand_domains(sites: list[str]) -> list[str]:
    out: list[str] = []
    for s in sites:
        for d in (s, "www." + s, "m." + s):
            if d not in out:
                out.append(d)
    return out


def build_hosts_text(original: str, sites: list[str], exclude=()) -> str:
    """回傳移除舊區段、（若 sites 非空）加上新區段後的 hosts 內容。
    exclude：例外網域（例如 m.youtube.com 被設成例外時，就不寫進 hosts）。"""
    lines = original.splitlines()
    kept: list[str] = []
    inside = False
    for ln in lines:
        if ln.strip() == BEGIN:
            inside = True
            continue
        if ln.strip() == END:
            inside = False
            continue
        if not inside:
            kept.append(ln)
    while kept and not kept[-1].strip():
        kept.pop()
    if sites:
        kept.append("")
        kept.append(BEGIN)
        hosts_ex = [e for e in exclude if "/" not in e and not e.startswith("file:")]
        for d in expand_domains(sites):
            if any(d == e or d.endswith("." + e) for e in hosts_ex):
                continue
            kept.append(f"127.0.0.1 {d}")
            kept.append(f"::1 {d}")
        kept.append(END)
    return "\n".join(kept) + "\n"


def apply_hosts(path: Path, sites: list[str], exclude=()) -> bool:
    """讓 hosts 檔符合目前清單。有改寫才回傳 True。"""
    try:
        original = path.read_text(encoding="utf-8", errors="surrogateescape")
    except FileNotFoundError:
        original = ""
    new = build_hosts_text(original, sites, exclude)
    if new.replace("\r\n", "\n") == original.replace("\r\n", "\n"):
        return False
    # 若被設成唯讀就先解除
    try:
        if path.exists():
            path.chmod(0o666)
    except OSError:
        pass
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\r\n") as f:
        f.write(new)
    flush_dns()
    return True


def flush_dns() -> None:
    """清 DNS 快取。在背景執行，不等它跑完（不能拖慢封鎖）。"""
    try:
        subprocess.Popen(["ipconfig", "/flushdns"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=CREATE_NO_WINDOW)
    except Exception:
        pass


# ---------------------------------------------------------------- 瀏覽器網址封鎖原則
# Chrome / Edge / Brave 的 URLBlocklist：新開的分頁直接顯示「這個頁面遭到封鎖」，
# 也會擋子網域。已經開著的分頁要重新整理才會生效（由 agent.ps1 負責）。
POLICY_KEYS = [
    r"SOFTWARE\Policies\Google\Chrome\URLBlocklist",
    r"SOFTWARE\Policies\Microsoft\Edge\URLBlocklist",
    r"SOFTWARE\Policies\BraveSoftware\Brave\URLBlocklist",
]


def _read_list(key) -> list[str]:
    import winreg
    out, i = [], 0
    while True:
        try:
            name, val, _ = winreg.EnumValue(key, i)
        except OSError:
            break
        out.append((int(name) if name.isdigit() else 10**9, str(val)))
        i += 1
    return [v for _, v in sorted(out)]


def apply_browser_policy(sites: list[str]) -> bool:
    """讓三個瀏覽器的 URLBlocklist 等於 sites（空清單 = 刪除）。有改動才回傳 True。"""
    import winreg
    changed = False
    for path in POLICY_KEYS:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
                current = _read_list(k)
        except FileNotFoundError:
            current = None
        if (current or []) == sites and (sites or current is None):
            continue
        if current is not None:
            winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, path)
        if sites:
            with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
                for i, s in enumerate(sites, 1):
                    winreg.SetValueEx(k, str(i), 0, winreg.REG_SZ, s)
        changed = True
    return changed


# ---------------------------------------------------------------- processes
TH32CS_SNAPPROCESS = 0x00000002
PROCESS_TERMINATE = 0x0001


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
_k32.Process32FirstW.restype = wintypes.BOOL
_k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
_k32.Process32NextW.restype = wintypes.BOOL
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
_k32.TerminateProcess.restype = wintypes.BOOL
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.CloseHandle.restype = wintypes.BOOL
_k32.GetTickCount64.restype = ctypes.c_ulonglong
INVALID_HANDLE = wintypes.HANDLE(-1).value


def tick_seconds() -> float:
    """開機後經過的秒數（包含睡眠時間，不受改系統時鐘影響）。"""
    return _k32.GetTickCount64() / 1000.0


def list_processes() -> list[tuple[int, str]]:
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE:
        return []
    out: list[tuple[int, str]] = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            out.append((entry.th32ProcessID, entry.szExeFile))
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return out


def kill_pid(pid: int) -> bool:
    h = _k32.OpenProcess(PROCESS_TERMINATE, False, pid)
    if not h:
        return False
    try:
        return bool(_k32.TerminateProcess(h, 1))
    finally:
        _k32.CloseHandle(h)


# ---------------------------------------------------------------- 既有連線
# 瀏覽器會重複使用封鎖前就建立的連線（不再查 DNS），hosts 管不到。
# 所以封鎖開始時先查出網站的 IP，再把通往這些 IP 的 TCP 連線砍掉（需要系統管理員權限）。
class MIB_TCPROW_OWNER_PID(ctypes.Structure):
    _fields_ = [("dwState", wintypes.DWORD), ("dwLocalAddr", wintypes.DWORD),
                ("dwLocalPort", wintypes.DWORD), ("dwRemoteAddr", wintypes.DWORD),
                ("dwRemotePort", wintypes.DWORD), ("dwOwningPid", wintypes.DWORD)]


class MIB_TCPROW(ctypes.Structure):
    _fields_ = [("dwState", wintypes.DWORD), ("dwLocalAddr", wintypes.DWORD),
                ("dwLocalPort", wintypes.DWORD), ("dwRemoteAddr", wintypes.DWORD),
                ("dwRemotePort", wintypes.DWORD)]


_iphlp = ctypes.WinDLL("iphlpapi")
_iphlp.GetExtendedTcpTable.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL,
                                       wintypes.ULONG, ctypes.c_int, wintypes.ULONG]
_iphlp.GetExtendedTcpTable.restype = wintypes.DWORD
_iphlp.SetTcpEntry.argtypes = [ctypes.POINTER(MIB_TCPROW)]
_iphlp.SetTcpEntry.restype = wintypes.DWORD
AF_INET = 2
TCP_TABLE_OWNER_PID_ALL = 5
MIB_TCP_STATE_DELETE_TCB = 12
WEB_PORTS = {80, 443}


def _ip_str(addr: int) -> str:
    return socket.inet_ntoa(struct.pack("<I", addr))


def _port(raw: int) -> int:
    return socket.ntohs(raw & 0xFFFF)


_dns_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="dns")


def _lookup(d: str) -> set[str]:
    out = set()
    try:
        for info in socket.getaddrinfo(d, 443, socket.AF_INET, socket.SOCK_STREAM):
            ip = info[4][0]
            if not ip.startswith(("127.", "0.")):
                out.add(ip)
    except OSError:
        pass
    return out


def resolve_ips(domains: list[str], timeout: float = 1.5) -> set[str]:
    """平行查出網域目前的 IPv4 位址（要在寫入 hosts 之前呼叫），最多等 timeout 秒。

    查不到或太慢的就放棄：這只是用來切斷既有連線的輔助步驟，絕對不能拖慢寫入 hosts。
    （以 SYSTEM 身分查不存在的網域時，Windows 會改試其他查詢方式，可能卡住幾十秒。）
    """
    futures = [_dns_pool.submit(_lookup, d) for d in domains]
    done, _ = wait(futures, timeout=timeout)
    ips: set[str] = set()
    for f in done:
        ips |= f.result()
    return ips


def list_tcp() -> list[MIB_TCPROW_OWNER_PID]:
    size = wintypes.DWORD(0)
    _iphlp.GetExtendedTcpTable(None, ctypes.byref(size), False, AF_INET, TCP_TABLE_OWNER_PID_ALL, 0)
    for _ in range(3):
        buf = ctypes.create_string_buffer(size.value + 4096)
        if _iphlp.GetExtendedTcpTable(buf, ctypes.byref(size), False, AF_INET,
                                      TCP_TABLE_OWNER_PID_ALL, 0) == 0:
            n = wintypes.DWORD.from_buffer(buf).value
            rows = (MIB_TCPROW_OWNER_PID * n).from_buffer(buf, ctypes.sizeof(wintypes.DWORD))
            return list(rows)
    return []


def kill_connections(ips: set[str]) -> int:
    """切斷所有通往 ips（80/443 埠）的 TCP 連線，回傳切斷數量。"""
    if not ips:
        return 0
    n = 0
    for r in list_tcp():
        if r.dwState in (1, 2, MIB_TCP_STATE_DELETE_TCB):    # CLOSED / LISTEN
            continue
        if _port(r.dwRemotePort) in WEB_PORTS and _ip_str(r.dwRemoteAddr) in ips:
            row = MIB_TCPROW(MIB_TCP_STATE_DELETE_TCB, r.dwLocalAddr, r.dwLocalPort,
                             r.dwRemoteAddr, r.dwRemotePort)
            if _iphlp.SetTcpEntry(ctypes.byref(row)) == 0:
                n += 1
    return n


def kill_blocked(apps: list[str], skip: set[str] = frozenset()) -> list[str]:
    """結束名稱在清單中的程式（skip 中的除外），回傳被結束的程式名稱。"""
    targets = set(apps) - set(skip)
    if not targets:
        return []
    killed: list[str] = []
    for pid, name in list_processes():
        if name.lower() in targets and kill_pid(pid):
            killed.append(name)
    return killed


# ---------------------------------------------------------------- 倒數提醒
_k32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
_k32.ProcessIdToSessionId.restype = wintypes.BOOL
_wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
_wts.WTSSendMessageW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, wintypes.DWORD,
                                 wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                 ctypes.POINTER(wintypes.DWORD), wintypes.BOOL]
_wts.WTSSendMessageW.restype = wintypes.BOOL
MB_ICONWARNING, MB_SETFOREGROUND, MB_TOPMOST = 0x30, 0x10000, 0x40000


def running_blocked(apps: list[str]) -> dict[str, set[int]]:
    """清單中正在執行的程式 -> 它們所在的登入工作階段編號。"""
    targets = set(apps)
    out: dict[str, set[int]] = {}
    for pid, name in list_processes():
        if name.lower() in targets:
            sid = wintypes.DWORD()
            if _k32.ProcessIdToSessionId(pid, ctypes.byref(sid)):
                out.setdefault(name.lower(), set()).add(sid.value)
    return out


def notify(session_id: int, title: str, text: str, timeout: int) -> bool:
    """在使用者桌面跳出最上層的提示視窗（不等待回應）。SYSTEM 身分也能顯示。"""
    resp = wintypes.DWORD()
    return bool(_wts.WTSSendMessageW(None, session_id, title, len(title) * 2, text, len(text) * 2,
                                     MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST,
                                     timeout, ctypes.byref(resp), False))
