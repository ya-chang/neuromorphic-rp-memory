#!/usr/bin/env python3
"""Mem0 同题对比（与絮记 eval_longitudinal 同一 dataset.json、同 expect/forbid 口径）。

- LLM: free.ai 免费 OpenAI 兼容通道（auto 路由，实测
  Qwen/Qwen3-30B-A3B-Instruct；BlockRun 免费通道同日 429 容量
  耗尽、OVH 未认证 prompt 上限 1000 字容不下 Mem0 抽取 prompt，
  按既有规则切换），Mem0 每 persona add 调 1 次 LLM 抽取；
  絮记零 Token 规则抽取。
- Embedder: fastembed BAAI/bge-small-zh-v1.5 本地真模型（512 维），
  非 mock；vector store: qdrant 本地文件。
- 判定: search top-5 记忆文本拼接后 expect 全含 + forbid 全不含，
  与絮记「注入文本 expect/forbid」同口径。差异如实标注：
  絮记注入是预算内全部装配行，Mem0 是 top-5 检索结果。
- 数据集为合成标注（12 人格/18 题），非真实用户对话。

用法: python3 -m venv /tmp/mem0venv && /tmp/mem0venv/bin/pip install mem0ai fastembed
      /tmp/mem0venv/bin/python eval/longitudinal/run_mem0.py
"""
import collections
import json
import pathlib
import shutil
import time

from mem0 import Memory

HERE = pathlib.Path(__file__).parent
rows = json.loads((HERE / "dataset.json").read_text())
shutil.rmtree("/tmp/mem0-qdrant", ignore_errors=True)
config = {
    "llm": {"provider": "openai", "config": {
        "model": "auto",
        "openai_base_url": "https://api.free.ai/v1",
        "api_key": "free", "temperature": 0, "max_tokens": 4000}},
    "embedder": {"provider": "fastembed", "config": {
        "model": "BAAI/bge-small-zh-v1.5"}},
    "vector_store": {"provider": "qdrant", "config": {
        "path": "/tmp/mem0-qdrant", "embedding_model_dims": 512}},
}
m = Memory.from_config(config)
personas = {}
for r in rows:
    personas[r["persona"]] = r["messages"]

t0 = time.time()
add_calls = 0
for pid, msgs in personas.items():
    for attempt in range(4):
        try:
            m.add([{"role": "user", "content": x} for x in msgs], user_id=pid)
            break
        except Exception as e:  # 免费通道限流：退避重试，次数如实计入
            add_calls += 1
            print("add retry", pid, attempt, str(e)[:120], flush=True)
            if attempt == 3:
                raise
            time.sleep(20 * (attempt + 1))
    add_calls += 1
    print("added", pid, f"{time.time()-t0:.0f}s", flush=True)
add_elapsed = time.time() - t0

ok = 0
by_cat = collections.defaultdict(lambda: [0, 0])
results = []
for r in rows:
    res = m.search(r["question"], filters={"user_id": r["persona"]}, limit=5)
    texts = " | ".join(x.get("memory", "") for x in res.get("results", []))
    hit = all(e in texts for e in r["expect"]) and all(f not in texts for f in r["forbid"])
    ok += hit
    by_cat[r["category"]][1] += 1
    by_cat[r["category"]][0] += hit
    results.append({"persona": r["persona"], "category": r["category"],
                    "question": r["question"], "expect": r["expect"],
                    "forbid": r["forbid"], "hit": bool(hit), "retrieved": texts})
    print(("HIT " if hit else "MISS"), r["category"], r["question"], "=>", texts[:160], flush=True)

total = time.time() - t0
print(f"mem0 search hit {ok}/{len(rows)} add_llm_calls={add_calls} "
      f"add_elapsed={add_elapsed:.0f}s total_elapsed={total:.0f}s")
for c, (a, b) in sorted(by_cat.items()):
    print(f"  {c}: {a}/{b}")
out = {"system": "mem0ai 2.2.1", "llm": "free.ai auto (Qwen/Qwen3-30B-A3B-Instruct); blockrun 429 + ovh prompt-limit, switched",
       "embedder": "fastembed BAAI/bge-small-zh-v1.5", "hit": ok, "total": len(rows),
       "add_llm_calls": add_calls, "add_elapsed_s": round(add_elapsed, 1),
       "total_elapsed_s": round(total, 1),
       "by_category": {c: v for c, v in sorted(by_cat.items())}, "results": results}
(HERE / "mem0_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
print("wrote", HERE / "mem0_results.json")
