# roleplay-memory

角色扮演对话记忆系统。**NMAFC 神经形态记忆魔改版**——时序压缩 + 活跃度加权 + 巩固晋升，原文库 + 压缩库两级存储，原文永不删除，多类型分类，少 token 模式。

## 魔改核心（基于 NMAFC 机制）

把"命中达阈值才压缩"的硬开关，升级为**连续权重驱动**：

- **时序压缩**：Ebbinghaus 指数衰减，三层分类——CoreAnchor 永不衰减、ActiveContext 中速衰减、EphemeralState 快速衰减
- **活跃度加一（LTP 强化）**：每次检索命中 → 权重重置为 1.0、巩固指数 k+1、衰减时钟重置
- **活跃度驱动检索**：`λ_eff = λ_base · e^(-η·k)`，活跃度越高衰减越慢，越易浮到检索前列
- **巩固晋升**：每 N 轮 REM 巩固，k 达阈值的 Active 晋升 CoreAnchor 永久保护——对应主动整理/主动提话题
- **原文库 + 压缩库两级**：原文全量保留随时可定位，压缩库只存活跃内容索引，检索时压缩库优先、原文库兜底、命中回填
- **多类型分类**：文字库、文件库（条目定位）、图片库，统一接口可扩展
- **纵横检索**：横向单类型多维（关键词 + 本地向量 + 权重衰减融合），纵向跨类型统一召回
- **少 token 模式**：上下文按预算裁剪，角色设定与检索命中永不裁
- **JSON 文件存储**：零依赖（除 LLM 调用），轻量高度自定义
- **两级触发**：关键词命中直接检索，未命中交给小模型判断，平时不说就不动记忆库
- **工具兜底**：`memory_tool` 可注册为聊天模型的工具，模型主动要求时查更深

## 弱点优化（v2 升级）

在 NMAFC 魔改基础上，针对实际运行暴露的弱点做了 6 项优化：

- **相关性门槛**：`_score` 引入 `COS_MIN` 门槛，无关键词且向量不够近的条目直接过滤。修复了旧版"重要性基础分让无关条目永远命中、原文兜底路径永远走不到、压缩永不触发"的致命弱点
- **原文衰减权重**：原文兜底检索加入 Ebbinghaus 衰减（Active 层，半衰期~139轮），旧原文权重自然下沉，保持兜底可检索性
- **原文库轮转**：`RAW_MAX` 上限，超限自动淘汰低活跃旧原文，保留最近 + 高活跃条目，防止 raw.json 无限膨胀
- **记忆语义去重**：`MEM_DEDUP_THRESHOLD` 余弦阈值，相似条目合并不重复写入，触发 LTP 强化，省存储省 token
- **回忆触发快速路径**：寒暄短句（"你好""嗯""好的"等）直接本地拦截不走 LLM，回忆词直接触发不走 LLM，86% 的消息零 token 消耗
- **摘要逐条截断**：摘要按重要性+活跃度排序后逐条保留，单条截断到 `SUMMARY_CHAR_CAP`，不再整段丢弃浪费预算

## v3 升级（梦境 / 搜索引擎 / 编号回溯 / 降级）

参考 DSH `dsh-compaction` 的锁式压缩机制（start→summary→end、影子保留、工具配对边界），做了 4 项深度升级：

- **梦境主动整理**：每 `DREAM_INTERVAL` 轮后台静默触发，三件事全自动——合并重叠摘要区间、清理极低权重 Ephemeral 条目、巩固晋升高 k 记忆。返回梦境报告可记日志，不占对话 token。参考 DSH 的离线 consolidation 思路
- **倒排搜索引擎**：中文按单字建倒排索引（`index.json`），英文/数字按词。查询时展开单字扩展匹配，支持"海边日出"这种子串式自然语言检索。写入路径只更新内存索引，检索时统一持久化，高频写入不拖性能
- **编号回溯**：每个压缩条目带 `src_ids` 精确记录被压缩原文编号 + `seq` 压缩序号。`get_original()` 一键回溯原文、`locate_compressed()` 定位压缩条目、`list_compressed_ids()` 审计全部被压缩编号
- **Core 降级机制**：`CORE_DEMOTE_K` 设为正数时，长期未命中的 Core 条目自动降回 Active，防止 Core 层无限膨胀。默认 0=永不降级

## v4 弱点全面修复

针对 22 项已知弱点逐项修复：

**摘要与抽取**
- **智能本地摘要**：不机械拼接，按句分割后按信息密度排序，过滤纯语气句，优先保留含主题字的句子
- **扩展记忆抽取**：从 3 条正则规则扩展到 8 类（设定/关系/承诺/情绪/事件/喜好/时间/地点）
- **摘要增量更新**：每 `SUMMARY_UPDATE_INTERVAL` 轮，自动把新对话中相关内容补充进已有摘要

**检索精度**
- **词级+单字匹配**：查询同时提取双字短语和单字，短语命中权重高、单字命中权重低，精确匹配优先于模糊匹配
- **向量维度提升**：`VEC_DIM` 从 128 升到 256，减少哈希碰撞
- **评分权重可配**：`KW_WEIGHT`/`COS_WEIGHT`/`IMP_WEIGHT`/`K_WEIGHT` 全部移入 config，改数字即调策略
- **文件/图片衰减**：文件库和图片库检索加入 Ebbinghaus 衰减，旧条目自然下沉

**压缩与存储**
- **轮转前压缩**：原文轮转时，只压缩已达标（use≥3）的消息，未达标的直接淘汰，防丢数据且不拖性能
- **原子写**：t_comp/索引用临时文件+rename 原子写防损坏；t_raw 高频写入用直接写保证性能
- **批量写入**：`add_text_batch()` 一次构建索引、一次落盘，导入历史对话快数倍

**梦境与巩固**
- **动态梦境间隔**：根据原文量自动调整（数据量越大间隔越长），避免频繁整理
- **降级默认开启**：`CORE_DEMOTE_K=50`，Core 条目 50 轮未命中自动降回 Active
- **语义合并**：梦境时不仅合并重叠区间，余弦相似度超阈值的摘要也合并

**触发与上下文**
- **扩展快速路径**：新增委婉回忆词和本地启发式判断（疑问词+过去指代），无 API 时也能正确触发回忆
- **按词截断**：摘要截断优先在标点处断，避免截在词中间破坏语义

**架构与工程**
- **并发安全**：`threading.RLock` 保护所有读写操作
- **向量接口抽象**：`set_embedder()` 可替换内置 bigram 哈希为任意 embedding 函数，零代码升级

## 目录结构

```
roleplay-memory/
├── memory_store.py      # 核心记忆库（NMAFC 魔改版）
├── config.py            # 全部策略参数（改数字即调策略）
├── examples/
│   └── chat_demo.py     # 聊天循环接入示例
├── tests/
│   ├── test_smoke.py           # 冒烟测试
│   ├── test_whitebox.py        # 白盒测试（内部算法）
│   ├── test_blackbox.py        # 黑盒测试（公开 API）
│   ├── test_simulation.py      # 客观模拟测试
│   ├── test_comprehensive.py   # 综合测试
│   ├── test_depth.py           # 深度测试（边界/极端）
│   ├── test_heavy.py           # 重度测试（大数据/性能）
│   ├── test_optimize.py        # 弱点优化专项测试
│   ├── test_v3.py              # v3新功能专项（梦境/索引/回溯/降级）
│   ├── test_token_usage.py     # Token 用量测量
│   └── run_all.py              # 统一运行器
├── requirements.txt
└── README.md
```

运行后生成的记忆文件：

```
memory/
├── persona.json              # 角色设定（常驻）
├── index.json                # 倒排搜索引擎（中文单字 + 英文词 → 条目键）
├── text/
│   ├── raw.json              # 文字原文库（全量保留，永不删除）
│   └── compressed.json       # 文字压缩库（含权重/巩固指数/层级/src_ids编号）
├── files/
│   └── files.json            # 文件库（路径 + 条目定位）
└── images/
    └── images.json           # 图片库（路径 + 描述 + 标签）
```

## 核心机制

### 三层分类衰减

| 层级 | λ（每轮） | 半衰期 | 说明 |
|---|---|---|---|
| CoreAnchor | 0.0 | 永不衰减 | 晋升后的永久记忆 |
| ActiveContext | 0.005 | ~139 轮 | 常规活跃记忆 |
| EphemeralState | 0.69 | ~1 轮 | 瞬时状态，快速遗忘 |

衰减公式：`w(t) = w₀ · e^(-λ_eff · Δt)`，`λ_eff = λ_base · e^(-0.15·k)`

### LTP 强化（命中时）

```
w = 1.0          # 权重重置
k = k + 1        # 巩固指数 +1
Δt 重置为 0      # 衰减时钟重置
```

活跃度越高 → k 越大 → λ_eff 越小 → 衰减越慢 → 检索排序越靠前 → 越容易被再次命中 → 形成正反馈，自然浮到前列。

### 巩固晋升（每 REM_INTERVAL 轮）

```
if k >= K_PROMOTE 且 层级=ActiveContext:
    层级 = CoreAnchor   # 晋升永久保护
    w = 1.0
```

### 活跃度驱动压缩

未活跃的原文不压缩，保持原文随时可定位；命中达阈值（默认 3 次）才压缩进压缩库，原文保留垫底。

## 快速开始

```bash
pip install -r requirements.txt

# 编辑 config.py 填入你的 API_BASE、API_KEY、模型名
```

```python
from memory_store import MemoryStore

store = MemoryStore("memory")
store.set_persona("s1", "你是傲娇剑灵少女，语气带嫌弃但心软")

store.add_text("s1", "user", "我们约定一起去海边看日出")
store.add_text("s1", "assistant", "哼，知道了，别罗嗦。")

# 触发回忆：两级触发（关键词 + 模型判断）
recall = store.should_recall("还记得去海边的约定吗")
ctx = store.build_context("s1", "还记得去海边的约定吗", recall=recall)
# ctx 即拼装好的上下文，交给你的聊天模型
```

## 聊天循环接入

```python
def chat(session_id, user_msg):
    recall = store.should_recall(user_msg)
    ctx = store.build_context(session_id, user_msg, recall=recall)
    reply = call_chat_model(ctx, tools={"memory": store.memory_tool})
    store.add_text(session_id, "user", user_msg)
    store.add_text(session_id, "assistant", reply)
    return reply
```

## 多类型记忆

```python
# 文件库：条目定位
store.add_file("s1", "/notes/角色设定.md", "第2章第5行", "剑灵少女怕雷")

# 图片库
store.add_image("s1", "/img/avatar.png", "剑灵少女立绘", "立绘,少女")

# 纵向跨类型统一召回
merged = store.retrieve_all("s1", "海边日出")
```

## 编号回溯（搜索引擎定位）

压缩条目带 `src_ids` 精确编号，可一键回溯定位原文：

```python
# 通过编号回溯原文
original = store.get_original("s1", src_id=5)
# → {"id": 5, "r": "user", "c": "第5轮 海边日出计划细节"}

# 定位某原文属于哪个压缩条目
idx, entry = store.locate_compressed("s1", src_id=5)
# → (0, {"c": "摘要...", "from": 1, "to": 10, "src_ids": [...], "seq": 1, ...})

# 审计全部被压缩的原文编号
all_ids = store.list_compressed_ids("s1")
# → {1: (1, 1, 10), 2: (1, 1, 10), ..., 11: (2, 11, 20), ...}

# 主动梦境（手动触发深度整理）
report = store.dream("s1")
# → {"turn": 50, "merged": 2, "pruned": 1, "promoted": 3, ...}

# 批量写入历史对话（比逐条 add_text 快数倍）
store.add_text_batch("s1", [
    ("user", "第1轮对话内容"),
    ("assistant", "第1轮回应"),
    ("user", "第2轮对话内容"),
])

# 替换向量方案（零代码升级到 embedding API）
store.set_embedder(my_embedding_fn)  # fn(text) -> [归一化向量]
```

## 策略参数（config.py）

| 参数 | 默认 | 说明 |
|---|---|---|
| `LAMBDA_CORE` | 0.0 | CoreAnchor 衰减率（永不衰减） |
| `LAMBDA_ACTIVE` | 0.005 | ActiveContext 衰减率 |
| `LAMBDA_EPHEMERAL` | 0.69 | EphemeralState 衰减率 |
| `ETA` | 0.15 | 巩固减速系数 |
| `REM_INTERVAL` | 10 | 每多少轮跑一次巩固 |
| `K_PROMOTE` | 10 | 巩固指数达此值晋升 CoreAnchor |
| `CORE_DEMOTE_K` | 50 | Core 降级阈值：长期未命中超此轮数降回 Active |
| `COMPRESS_USE` | 3 | 原文命中次数达此值才压缩 |
| `COMP_WIN` | 30 | 单次压缩窗口最大条数 |
| `SUMMARY_UPDATE_INTERVAL` | 50 | 每多少轮增量更新已有摘要 |
| `DREAM_INTERVAL` | 50 | 基础梦境间隔 |
| `DREAM_MIN_INTERVAL` | 20 | 数据量小时的最小梦境间隔 |
| `DREAM_MAX_INTERVAL` | 100 | 数据量大时的最大梦境间隔 |
| `DREAM_MERGE` | True | 梦境时合并重叠摘要区间 |
| `DREAM_PRUNE` | True | 梦境时清理极低权重 Ephemeral |
| `DREAM_SEMANTIC_MERGE` | True | 梦境时语义相似摘要也合并 |
| `RECENT` | 15 | 最近原文进上下文条数 |
| `TOP_K` | 5 | 压缩库召回条数 |
| `RAW_TOP_K` | 8 | 原文库兜底召回条数 |
| `TOKEN_BUDGET` | 2000 | 少 token 模式上下文预算 |
| `SUMMARY_CHAR_CAP` | 100 | 单条摘要在上下文中最大字符数 |
| `RAW_MAX` | 500 | 原文库单会话上限，超出轮转淘汰 |
| `MEM_DEDUP_THRESHOLD` | 0.80 | 记忆语义去重余弦阈值 |
| `VEC_DIM` | 256 | 本地向量维度 |
| `COS_MIN` | 0.05 | 向量余弦最低门槛（相关性过滤） |
| `KW_WEIGHT` | 0.5 | 关键词命中权重（短语×2 + 单字×0.5） |
| `COS_WEIGHT` | 1.5 | 向量余弦权重 |
| `IMP_WEIGHT` | 0.1 | 重要性加成权重 |
| `K_WEIGHT` | 0.05 | 巩固指数加成权重 |
| `FILE_LAMBDA` | 0.003 | 文件库衰减率 |
| `IMAGE_LAMBDA` | 0.005 | 图片库衰减率 |
| `INDEX_AUTO` | True | 写入时自动维护倒排索引 |
| `ATOMIC_WRITE` | True | JSON 原子写（临时文件+rename） |
| `BATCH_INDEX_SAVE` | True | 批量写入时延迟索引落盘 |
| `LOCAL_SUMMARY_MAX_CHARS` | 120 | 本地摘要最大字符数 |
| `SUMMARY_MODEL` | CHAT_MODEL | 摘要用主模型 |
| `EXTRACT_MODEL` | SMALL_MODEL | 抽取与判断用小模型 |

## 检索链路

```
用户消息
  │
  ▼
should_recall() —— 关键词命中 → 直接检索；未命中 → 小模型判断
  │
  ▼
retrieve_text()（横向·文字库）
  ├─ 倒排搜索引擎：中文单字 + 英文词 → 候选条目过滤
  │
  ├─ ① 压缩库：关键词·权重 + 向量融合命中
  │     命中 → LTP 强化（w=1, k+1, 时钟重置）→ 巩固检查 → 返回 "compressed"
  │
  └─ ② 原文库兜底：关键词 + 向量命中
         │
         ▼
         use+1 → 达阈值触发压缩（原文保留垫底，压缩条目带 src_ids 编号）
         │
         ▼
         巩固检查 → 梦境检查（达 DREAM_INTERVAL 触发主动整理）
         │
         ▼
         返回 "raw"，并回填压缩库
```

## 测试

```bash
# 运行全部 10 套件
python tests/run_all.py

# 或单独运行
python tests/test_smoke.py        # 冒烟：基本可用性
python tests/test_whitebox.py     # 白盒：衰减/LTP/巩固/评分算法
python tests/test_blackbox.py     # 黑盒：公开 API 行为
python tests/test_simulation.py   # 客观模拟：活跃度/回忆/遗忘/主动话题
python tests/test_comprehensive.py # 综合：全功能集成联动
python tests/test_depth.py        # 深度：边界/极端/特殊字符
python tests/test_heavy.py        # 重度：大数据量/性能压力
python tests/test_optimize.py     # 弱点优化专项：衰减/轮转/去重/快速路径/截断
python tests/test_v3.py           # v3新功能：梦境/编号回溯/倒排索引/降级
python tests/test_token_usage.py  # Token 用量测量
```

**Token 节省实测**（对比朴素全量）：

| 场景 | 朴素全量 | 记忆系统 | 节省 |
|---|---|---|---|
| 短对话 30 轮 | 1087 tokens | 471 tokens | 56.7% |
| 长对话 200 轮 | 8126 tokens | 1300 tokens | 84.0% |
| 压缩对比 100 轮 | 2757 tokens | 1078 tokens | 60.9% |
| 快速路径（19 条寒暄） | 551 tokens（LLM 判断） | 0 tokens | 100% |

## 扩展

- **新增记忆类型**：仿照 `add_file`/`retrieve_files` 加一对方法，在 `retrieve_all` 和 `build_context` 的 `types` 里加类型即可。
- **向量升级**：替换 `embed()` 方法为 embedding API，其余逻辑不变。
- **原文归档**：会话结束后按 `session_id` 拆文件归档，主文件只留活跃会话。
- **主动行为**：巩固晋升本身就是主动整理；可在此基础上加定时"梦境"扫描，主动捞高 k 记忆生成话题。

## 参考

- NMAFC（blok-hamster/nmafc）：神经形态记忆，三层衰减、LTP 强化、巩固晋升
- llm-chat-memory（johanneslatzel）：主动工具调用 + 被动钩子注入的双触发架构
- Microsoft ACON：长程 Agent 上下文压缩，保留决策关键信息、压冗余

## License

MIT
