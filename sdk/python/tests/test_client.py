"""SDK 单元测试（注入假传输层，只测请求组装/错误映射）。

标注：这是 mock 传输，不算真往返；真往返见 examples/quickstart.py
连真实 xuji-http 服务跑六动词自检。
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from xuji_memory import XujiClient, XujiError  # noqa: E402


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, json.loads(body) if body else None))
        status, payload = self.responses.pop(0)
        return status, json.dumps(payload).encode()


class TestClient(unittest.TestCase):
    def test_record_recall_and_token_header(self):
        fake = FakeTransport([
            (200, {"subject": "lin", "extracted": 1, "total_entries": 1, "raw_messages": 1}),
            (200, {"subject": "lin", "injection": "生日：3月14日", "lines": [],
                   "est_tokens": 8, "budget": 600, "summaries": [],
                   "match_status": "matched", "matched_lines": 1,
                   "notice": None, "unresolved": []}),
        ])
        x = XujiClient(base_url="http://127.0.0.1:8787/", token="t", transport=fake)
        self.assertEqual(x.record("lin", "user", "我生日是3月14日")["extracted"], 1)
        self.assertEqual(x.recall("lin", "我生日是哪天")["match_status"], "matched")
        self.assertEqual(fake.calls[0][1], "http://127.0.0.1:8787/v1/record")
        self.assertEqual(fake.calls[0][2]["Authorization"], "Bearer t")

    def test_remember_forget_import_unwrap(self):
        fake = FakeTransport([
            (200, {"subject": "lin", "entry_id": "abc"}),
            (200, {"subject": "lin", "forgotten": True}),
            (200, {"subject": "copy", "imported_entries": 3}),
        ])
        x = XujiClient(transport=fake)
        self.assertEqual(x.remember("lin", "每周五视频", "core"), "abc")
        self.assertTrue(x.forget("lin", "abc"))
        self.assertEqual(x.import_("copy", {"format": "xuji-export"}), 3)

    def test_error_mapping(self):
        fake = FakeTransport([(401, {"error": {"code": "unauthorized", "message": "令牌缺失"}})])
        x = XujiClient(transport=fake)
        with self.assertRaises(XujiError) as cm:
            x.inspect("lin")
        self.assertEqual(cm.exception.status, 401)
        self.assertEqual(cm.exception.code, "unauthorized")

    def test_network_error_mapping(self):
        def boom(*a):
            raise ConnectionRefusedError("refused")
        x = XujiClient(transport=boom)
        with self.assertRaises(XujiError) as cm:
            x.health()
        self.assertEqual(cm.exception.status, 0)
        self.assertEqual(cm.exception.code, "network_error")

    def test_inspect_subject_url_encoded(self):
        fake = FakeTransport([(200, {"subject": "a b", "entries": [], "summaries": 0,
                                      "raw_messages": 0})])
        XujiClient(transport=fake).inspect("a b")
        self.assertIn("subject=a%20b", fake.calls[0][1])


if __name__ == "__main__":
    unittest.main()
