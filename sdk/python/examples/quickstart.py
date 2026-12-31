#!/usr/bin/env python3
"""真实往返示例：连真实 xuji-http 服务跑六动词并自检。

先起服务：cargo run -p xuji-http -- --port 8787
再跑：    PYTHONPATH=sdk/python/src python3 sdk/python/examples/quickstart.py
环境变量 XUJI_BASE_URL / XUJI_TOKEN 可覆盖地址与令牌。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from xuji_memory import XujiClient, XujiError  # noqa: E402

xuji = XujiClient(
    base_url=os.environ.get("XUJI_BASE_URL", "http://127.0.0.1:8787"),
    token=os.environ.get("XUJI_TOKEN"),
)


def check(name, cond, detail=None):
    if not cond:
        raise SystemExit(f"自检失败: {name} {detail!r}")
    print(f"ok {name}")


health = xuji.health()
check("health", health["ok"], health)

xuji.record("lin", "user", "我生日是3月14日，我住在临江市滨江路12号")
xuji.record("lin", "user", "我搬家了，现在住在海州市中山路88号")
xuji.record("lin", "user", "我们约定周六去西湖划船，我计划下个月去大理旅行")

# recall 注入经 owner 硬过滤；原始对话历史不在此返回、未经 owner 过滤，勿当安全记忆直拼
r = xuji.recall("lin", "我生日是哪天，我住在哪里")
print("注入文本:\n" + r["injection"])
check("recall 含生日", "3月14" in r["injection"], r)
check("recall 含新址", "中山路" in r["injection"], r)
check("recall 不含旧址", "滨江路" not in r["injection"], r)
check("注入不超600", r["est_tokens"] <= 600, r["est_tokens"])
check("match_status matched", r["match_status"] == "matched", r["match_status"])
check("unresolved 含约定", any(i["kind"] == "commitment" for i in r["unresolved"]), r["unresolved"])
check("unresolved 含计划", any(i["kind"] == "plan" for i in r["unresolved"]), r["unresolved"])

p = xuji.recall("lin", "我生日是哪天，我的血型是什么")
check("partial 部分命中", p["match_status"] == "partial", p)
check("partial 未命中子问题入清单",
      any(i["kind"] == "unanswered_query" for i in p["unresolved"]), p["unresolved"])

other = xuji.recall("shen", "我生日是哪天，我住在哪里")
check("隔离：他人查不到", "3月14" not in other["injection"], other)
check("隔离：他人 no_match", other["match_status"] == "no_match", other)

insp = xuji.inspect("lin")
check("inspect 旧址 superseded",
      any(e["state"] == "superseded" and "滨江路" in e["content"] for e in insp["entries"]),
      insp["entries"])

entry_id = xuji.remember("lin", "每周五晚上和妈妈视频", "core")
check("remember 返回 id", isinstance(entry_id, str) and len(entry_id) > 0, entry_id)
check("跨主体 forget 无效", xuji.forget("shen", entry_id) is False)
check("forget 成功", xuji.forget("lin", entry_id) is True)

pkg = xuji.export("lin")
n = xuji.import_package("copy", pkg)
check("export/import", n >= 1, n)
check("导入落点有条目", len(xuji.inspect("copy")["entries"]) >= 1)

try:
    xuji.record("", "user", "x")
    raise SystemExit("空 subject 应报错")
except XujiError:
    print("ok 错误类型 XujiError")

print("六动词真实往返全部通过")
