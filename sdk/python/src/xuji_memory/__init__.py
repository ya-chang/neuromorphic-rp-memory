"""絮记 Xuji 文本记忆引擎 Python SDK。

封装本地 xuji-http 服务的六动词 REST API，零运行时依赖
（标准库 urllib，Python >= 3.9），与 TypeScript SDK
（sdk/typescript）同接口同语义。

>>> from xuji_memory import XujiClient
>>> xuji = XujiClient(base_url="http://127.0.0.1:8787")
>>> xuji.record("lin", "user", "我生日是3月14日")
>>> r = xuji.recall("lin", "我生日是哪天")
>>> print(r["injection"])  # 拼进 system prompt
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, TypedDict

__all__ = [
    "XujiClient",
    "XujiError",
    "RecordReport",
    "RecallLine",
    "RecallReport",
    "UnresolvedItem",
    "SourceView",
    "EntryView",
    "InspectReport",
    "ExportPackage",
    "__version__",
]

__version__ = "0.3.2"


class XujiError(Exception):
    """服务端返回的错误（HTTP 非 2xx 或网络失败）。"""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


class RecordReport(TypedDict):
    subject: str
    extracted: int  # 本轮新抽取入库条数（本地规则，零 Token）
    total_entries: int
    raw_messages: int


class RecallLine(TypedDict):
    text: str
    est_tokens: int  # 本地估算 Token（预算裁剪口径，非 API 真实 usage）
    kind: str  # anchor / relevant / notice / unresolved


class UnresolvedItem(TypedDict, total=False):
    text: str
    # commitment / plan / pending / reminder / unanswered_query
    kind: str
    source: str  # entry / raw / query
    entry_id: str


class RecallReport(TypedDict):
    subject: str
    injection: str  # 可直接拼进 system prompt；no_match/partial 首行是声明
    lines: List[RecallLine]
    est_tokens: int
    budget: int
    summaries: List[str]
    # matched / partial / no_match / unknown / not_applicable。
    # lines 长度永远不是命中证据。
    match_status: str
    matched_lines: int
    notice: Optional[str]
    # 未解决清单层：未闭环约定/计划/待办/提醒 + 未命中子问题。
    # 清单项不是已确认事实。
    unresolved: List[UnresolvedItem]


class SourceView(TypedDict):
    id: int
    role: str
    text: str  # 来源原文；已被轮转清理时为空串


class EntryView(TypedDict, total=False):
    id: str
    title: str
    content: str
    category: str
    layer: str
    importance: int
    state: str  # active / superseded / expired
    src_ids: List[int]
    weight: float
    decay_weight: float
    reinforcements: int
    created_at: int
    last_turn: int
    sources: List[SourceView]
    owner: str
    provenance: List[Dict[str, Any]]


class InspectReport(TypedDict):
    subject: str
    entries: List[EntryView]
    summaries: int
    raw_messages: int


class ExportPackage(TypedDict, total=False):
    format: str  # "xuji-export"
    version: int
    subject: str


# 传输层注入点（测试/特殊运行时）：(method, url, headers, body_bytes, timeout)
# -> (status, body_bytes)。默认走 urllib。
Transport = Callable[[str, str, Dict[str, str], Optional[bytes], float], Any]


def _urllib_transport(method, url, headers, body, timeout):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class XujiClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8787",
        token: Optional[str] = None,
        timeout: float = 10.0,
        transport: Optional[Transport] = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._transport = transport or _urllib_transport

    def _request(self, method: str, path: str, body: Any = None) -> Any:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        payload = None if body is None else json.dumps(body).encode("utf-8")
        try:
            status, raw = self._transport(
                method, f"{self.base_url}{path}", headers, payload, self.timeout
            )
        except XujiError:
            raise
        except Exception as e:  # 网络失败统一成 XujiError(status=0)
            raise XujiError(
                0, "network_error", f"连接 xuji-http 失败（{self.base_url}）: {e}"
            ) from e
        text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            raise XujiError(status, "invalid_response", f"服务端返回非 JSON: {text[:200]}")
        if not (200 <= status < 300):
            err = data.get("error") or {} if isinstance(data, dict) else {}
            raise XujiError(
                status, err.get("code", "http_error"), err.get("message", f"HTTP {status}")
            )
        return data

    def health(self) -> Dict[str, Any]:
        """健康检查（不需令牌）。"""
        return self._request("GET", "/healthz")

    def record(self, subject: str, role: str, text: str) -> RecordReport:
        """记录一轮对话文本，本地零 Token 抽取事实入库。"""
        return self._request(
            "POST", "/v1/record", {"subject": subject, "role": role, "text": text}
        )

    def recall(
        self, subject: str, query: str, budget: Optional[int] = None
    ) -> RecallReport:
        """按预算装配注入文本 + 溯源账。budget 默认 600，钳制 200–2000。

        injection/summaries 经 owner 硬过滤，可拼进 prompt；本 SDK
        不返回原始对话历史。宿主自备的对话历史未经 owner 过滤，
        勿当安全记忆直拼。match_status 明示命中/部分命中/未找到，
        unresolved 是未解决清单层（清单项不是已确认事实）。
        """
        return self._request(
            "POST", "/v1/recall", {"subject": subject, "query": query, "budget": budget}
        )

    def remember(self, subject: str, text: str, layer: str = "active") -> str:
        """手动钉一条记忆（layer: core/active/ephemeral），返回条目 id。"""
        r = self._request(
            "POST", "/v1/remember", {"subject": subject, "text": text, "layer": layer}
        )
        return r["entry_id"]

    def forget(self, subject: str, entry_id: str) -> bool:
        """按 id 删除一条记忆（只作用于该主体），返回是否删到。"""
        r = self._request(
            "POST", "/v1/forget", {"subject": subject, "entry_id": entry_id}
        )
        return bool(r["forgotten"])

    def inspect(self, subject: str) -> InspectReport:
        """列该主体全部记忆条目（含已被替代的旧值）。"""
        q = urllib.parse.quote(subject, safe="")
        return self._request("GET", f"/v1/inspect?subject={q}")

    def export(self, subject: str) -> ExportPackage:
        """导出该主体记忆资产包（JSON，不含任何密钥）。"""
        return self._request("POST", "/v1/export", {"subject": subject})

    def import_package(self, subject: str, package: ExportPackage) -> int:
        """导入资产包到指定主体（覆盖现有记忆；落点以 subject 为准）。

        Python 关键字 import 不能作方法名，故名 import_package，
        另有别名 import_ 与 TS SDK 的 import 对应。
        """
        r = self._request(
            "POST", "/v1/import", {"subject": subject, "package": package}
        )
        return int(r["imported_entries"])

    import_ = import_package
