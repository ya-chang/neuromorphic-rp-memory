#!/usr/bin/env python3
"""Mem0 同题对比：LLM=BlockRun免费通道(OpenAI兼容)，embedder=fastembed本地，
vector=qdrant本地。标注：合成数据集；Mem0每add调LLM，絮记零Token。"""
import json, pathlib, sys, time
sys.path.insert(0, "/tmp/mem0test")
from mem0 import Memory
rows = json.loads(pathlib.Path(__file__).with_name("dataset.json").read_text())
config = {
 "llm": {"provider": "openai", "config": {"model": "nvidia/nemotron-3.5-lightning",
   "openai_base_url": "https://blockrun.ai/api/v1", "api_key": "free", "temperature": 0}},
 "embedder": {"provider": "fastembed", "config": {"model": "jinaai/jina-embeddings-v2-base-zh"}},
 "vector_store": {"provider": "qdrant", "config": {"path": "/tmp/mem0-qdrant", "embedding_model_dims": 512}},
}
m = Memory.from_config(config)
personas = {}
for r in rows: personas[r["persona"]] = r["messages"]
t0 = time.time()
for pid, msgs in personas.items():
    m.add([{"role": "user", "content": x} for x in msgs], user_id=pid)
    print("added", pid, f"{time.time()-t0:.0f}s", flush=True)
ok = 0
for r in rows:
    res = m.search(r["question"], filters={"user_id": r["persona"]}, limit=5)
    texts = " | ".join(x.get("memory", "") for x in res.get("results", []))
    hit = all(e in texts for e in r["expect"]) and all(f not in texts for f in r["forbid"])
    ok += hit
    print(("HIT " if hit else "MISS"), r["category"], r["question"], "=>", texts[:160], flush=True)
print(f"mem0 search hit {ok}/{len(rows)} elapsed={time.time()-t0:.0f}s")
