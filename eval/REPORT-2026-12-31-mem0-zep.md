# Mem0 / Zep 同题对比报告（2026-12-31）

标注：**合成数据集**（`eval/longitudinal/dataset.json`，12 人格 / 18 题，
覆盖冲突/第三方/时间/反讽/归属/不确定/更正/否定/事实），非真实用户
对话。样本小，只作同题对照，不作排名结论。

## 口径（同题同判定，并标注口径偏向）

- 同一 dataset、同一 expect/forbid：检索/注入文本 expect 全含 +
  forbid 全不含才算命中（严格子串口径）。
- 絮记：`cargo run -p xuji-core --example eval_longitudinal`，
  零 Token 规则抽取，判定对象是预算内装配的注入文本。
- Mem0：`eval/longitudinal/run_mem0.py`，mem0ai 2.2.1，
  LLM = free.ai 免费通道 auto（实测路由 Qwen/Qwen3-30B-A3B-Instruct；
  BlockRun 免费通道同日 429 容量耗尽、OVH 未认证 prompt 上限
  1000 字容不下 Mem0 抽取 prompt，按既有规则切换），
  embedder = fastembed BAAI/bge-small-zh-v1.5 本地真模型（非 mock），
  vector = qdrant 本地文件，判定对象是 search top-5 记忆文本。
- **口径偏向如实标注**：严格子串口径偏向絮记——絮记注入是中文
  当前事实（旧值进历史层不注入），Mem0 记忆是英文叙事句且保留
  历史（"initially blue, now green"），expect 中文子串与 forbid
  旧值都会误杀语义正确的 Mem0 结果。故并列人工语义复判口径：
  检索文本含正确当前答案且归属正确即算对（历史叙事不扣分）。
- 数据集曾用于修絮记（首跑 15/18，修反讽/职业后 18/18），
  絮记成绩是同集复跑、非独立集成绩；Mem0 是首跑。
- Mem0 未装可选 `mem0ai[nlp]`（spaCy 词形还原缺失，日志明示），
  混合检索可能受影响；LLM 是免费小模型，非 Mem0 官方推荐配置。

## 结果（丑数字并列）

| 系统 | 严格子串 | 语义复判 | 写入成本 | 耗时 |
|---|---|---|---|---|
| 絮记（零 Token 规则） | **18/18** | 18/18 | 0 次 LLM 调用 | 全集 <2s，平均注入 29 est tokens |
| Mem0 2.2.1（LLM+嵌入+向量库） | **5/18** | **16/18** | 23 次 LLM 调用（12 persona add + 11 次 429 重试） | add+search 276s |
| Zep | 未跑 | 未跑 | — | 见下 |

Mem0 严格口径 13 个 miss 中 11 个是口径误杀（英文记忆缺中文
expect 子串 6 个、历史叙事含 forbid 旧值/第三方值 5 个），
语义上答案与归属都对。**真 miss 2 个**：

1. 反讽：「呵呵，香菜真是太好吃了，我可太爱香菜了」被抽成
   强喜欢香菜（此前不喜欢被叙事成"后来改喜欢"）——与絮记
   当年同类漏法相同，絮记靠专门反讽规则修掉。
2. 更正：p12「我最喜欢蓝色。不对，是粉色。」search 返回空，
   无任何记忆被检索到（抽取或检索环节丢失，未深挖）。

分类（严格 / 语义）：冲突 0/1·1/1，第三方 2/5·5/5，
时间 0/2·2/2，反讽 0/1·0/1，事实 2/3·3/3，归属 0/2·2/2，
不确定 0/1·1/1，更正 0/2·1/2，否定 1/1·1/1。
逐题原始检索文本：`eval/longitudinal/mem0_results.json`。

结论边界：18 题小样本 + 口径偏向 + 免费小模型，只能说明
「中文当前事实注入」形态下絮记零 Token 达到同等语义命中，
不能推出普遍优于 Mem0（Mem0 的语义检索/跨语言/生态不在本集
覆盖内）。成本差是实测事实：0 调用 <2s vs 23 调用 276s
（含免费通道限流重试，付费通道会快得多）。

## Zep：未跑，原因如实

Zep Cloud 需自有账号 API Key，本机无 key、无 docker，
不代注册。开源版已弃维护且需 Docker+Postgres+LLM 部署。
harness 已备：`eval/longitudinal/run_zep.py`（zep-cloud 4.x
签名编写，无 key 时明确报错退出 exit=2，已实跑验证该路径；
有 key 首跑需核对 graph_uuid 取得方式）。给 key 后同题可跑。

## 复现

```bash
cargo run -p xuji-core --example eval_longitudinal
python3 -m venv /tmp/mem0venv && /tmp/mem0venv/bin/pip install mem0ai fastembed
/tmp/mem0venv/bin/python eval/longitudinal/run_mem0.py   # 免费通道限流会重试
ZEP_API_KEY=... python3 eval/longitudinal/run_zep.py     # 需自有 key
```
