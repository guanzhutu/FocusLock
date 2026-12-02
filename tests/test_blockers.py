import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import blockers as B  # noqa: E402


def fake_getaddrinfo(host, *a, **k):
    if host.startswith("slow."):
        time.sleep(10)                         # 模擬以 SYSTEM 查不存在的網域時卡住
    if host.startswith("bad."):
        raise OSError("not found")
    ip = {"a.com": "1.2.3.4", "www.a.com": "1.2.3.5"}.get(host, "127.0.0.1")
    return [(2, 1, 6, "", (ip, 443))]


class ResolveTest(unittest.TestCase):
    def test_slow_lookup_does_not_block(self):
        with mock.patch.object(B.socket, "getaddrinfo", fake_getaddrinfo):
            t = time.perf_counter()
            ips = B.resolve_ips(["a.com", "www.a.com", "slow.b.com", "bad.c.com"], timeout=1.5)
            took = time.perf_counter() - t
        self.assertLess(took, 2.0)                       # 不會等那個卡住的查詢
        self.assertEqual(ips, {"1.2.3.4", "1.2.3.5"})    # 快的結果照樣拿到

    def test_loopback_filtered(self):
        with mock.patch.object(B.socket, "getaddrinfo", fake_getaddrinfo):
            self.assertEqual(B.resolve_ips(["other.com"]), set())


if __name__ == "__main__":
    unittest.main()
