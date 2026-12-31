#!/usr/bin/env python3
"""Zep 同题对比 harness（与絮记/Mem0 同一 dataset.json、同 expect/forbid 口径）。

Zep Cloud 需自有账号 API Key（环境变量 ZEP_API_KEY），开源版已弃
维护且需 Docker+Postgres+LLM 部署。本机无 key、无 docker，
**未跑通**：无 key 时本脚本明确报错退出，不伪造数字。
有 key 时：pip install zep-cloud && ZEP_API_KEY=... python3 run_zep.py
判定口径与 run_mem0.py 一致：检索文本 expect 全含 + forbid 全不含。
注：zep-cloud 4.x API（user.create/thread.create/add_messages/
graph.search_edges）按 SDK 签名编写，无 key 未实测，首跑需核对
graph_uuid 取得方式（user 节点 uuid）。
"""
import collections
import json
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).parent
rows = json.loads((HERE / "dataset.json").read_text())

api_key = os.environ.get("ZEP_API_KEY")
if not api_key:
    print("ZEP_API_KEY 未设置：Zep Cloud 需自有账号 key，本机无 key 未跑。"
          "不代注册、不伪造数字。", file=sys.stderr)
    sys.exit(2)

from zep_cloud.client import Zep  # noqa: E402
from zep_cloud.types import AddMessage  # noqa: E402

client = Zep(api_key=api_key)
personas = {}
for r in rows:
    personas[r["persona"]] = r["messages"]

t0 = time.time()
graph_uuids = {}
for pid, msgs in personas.items():
    user = client.user.create(user_id=f"xuji-eval-{pid}-{int(t0)}")
    thread = client.thread.create(user_uuid=user.uuid_)
    client.thread.add_messages(
        thread.uuid_,
        messages=[AddMessage(role="user", content=x) for x in msgs],
    )
    graph_uuids[pid] = user.uuid_
    print("added", pid, f"{time.time()-t0:.0f}s", flush=True)
# Zep 图谱抽取异步完成，等索引就绪再查（固定等待，首跑需核对）
time.sleep(30)

ok = 0
by_cat = collections.defaultdict(lambda: [0, 0])
results = []
for r in rows:
    page = client.graph.search_edges(
        graph_uuids[r["persona"]], query=r["question"], page_size=5)
    texts = " | ".join(getattr(e, "fact", "") or "" for e in page)
    hit = all(e in texts for e in r["expect"]) and all(f not in texts for f in r["forbid"])
    ok += hit
    by_cat[r["category"]][1] += 1
    by_cat[r["category"]][0] += hit
    results.append({"persona": r["persona"], "category": r["category"],
                    "question": r["question"], "hit": bool(hit), "retrieved": texts})
    print(("HIT " if hit else "MISS"), r["category"], r["question"], "=>", texts[:160], flush=True)

print(f"zep search hit {ok}/{len(rows)} total_elapsed={time.time()-t0:.0f}s")
for c, (a, b) in sorted(by_cat.items()):
    print(f"  {c}: {a}/{b}")
out = {"system": "zep-cloud", "hit": ok, "total": len(rows),
       "by_category": {c: v for c, v in sorted(by_cat.items())}, "results": results}
(HERE / "zep_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
