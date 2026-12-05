# roleplay-memory

角色扮演对话记忆系统。**原文库 + 压缩库两级存储，活跃度驱动压缩，原文永不删除，多类型分类，少 token 模式。**

## 核心特性

- **原文库 + 压缩库两级**：原文全量保留随时可定位，压缩库只存活跃内容的索引，检索时压缩库优先、原文库兜底、命中回填。
- **活跃度驱动压缩**：未被检索命中的原文永不压缩（保证能找到原文）；命中达到阈值（默认 3 次）才压缩，且原文保留做垫底。
- **多类型分类**：文字库、文件库（条目定位：章节/行/页/锚点）、图片库，统一接口，新增类型零侵入。
- **纵横检索**：横向单类型多维（关键词 + 本地向量余弦融合 + 时间衰减 + 重要性），纵向跨类型统一召回。
- **少 token 模式**：上下文按 token 预算裁剪，角色设定与检索命中永不裁，摘要和对话优先裁。
- **JSON 文件存储**：零依赖（除 LLM 调用），轻量，高度自定义，所有策略参数集中在 `config.py`。
- **两级触发**：关键词命中直接检索，未命中交给小模型判断，平时不说就不动记忆库。
- **工具兜底**：`memory_tool` 可注册为聊天模型的工具，模型主动要求时查更深。

## 目录结构

```
roleplay-memory/
├── memory_store.py      # 核心记忆库
├── config.py            # 全部策略参数（改数字即调策略）
├── examples/
│   └── chat_demo.py     # 聊天循环接入示例
├── tests/
│   └── test_memory.py   # 核心链路测试
├── requirements.txt
└── README.md
```

运行后生成的记忆文件：

```
memory/
├── persona.json              # 角色设定（常驻）
├── text/
│   ├── raw.json              # 文字原文库（全量保留，永不删除）
│   └── compressed.json       # 文字压缩库（仅活跃内容，原文垫底）
├── files/
│   └── files.json            # 文件库（路径 + 条目定位）
└── images/
    └── images.json           # 图片库（路径 + 描述 + 标签）
```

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

## 策略参数（config.py）

| 参数 | 默认 | 说明 |
|---|---|---|
| `RECENT` | 15 | 最近原文进上下文条数 |
| `COMPRESS_USE` | 3 | 原文命中次数达到此值才压缩（未活跃不压缩） |
| `COMP_WIN` | 30 | 单次压缩窗口最大条数 |
| `TOP_K` | 5 | 压缩库召回条数 |
| `RAW_TOP_K` | 8 | 原文库兜底召回条数 |
| `DECAY_DAYS` | 14 | 时间衰减周期（天） |
| `TOKEN_BUDGET` | 2000 | 少 token 模式上下文预算 |
| `VEC_DIM` | 128 | 本地向量维度 |
| `SUMMARY_MODEL` | CHAT_MODEL | 摘要用主模型（保角色扮演质量） |
| `EXTRACT_MODEL` | SMALL_MODEL | 抽取与判断用小模型（省成本） |

## 检索链路

```
用户消息
  │
  ▼
should_recall() —— 关键词命中 → 直接检索；未命中 → 小模型判断
  │
  ▼
retrieve_text()（横向·文字库）
  ├─ ① 压缩库：关键词+向量融合命中 → 返回 "compressed"
  └─ ② 原文库兜底：关键词+向量命中
         │
         ▼
         _bump_use() → use+1
         │
         ▼
         use ≥ 阈值 → 压缩该区间进压缩库，原文保留垫底
         │
         ▼
         返回 "raw"，并回填压缩库
```

## 测试

```bash
python tests/test_memory.py
```

覆盖：未活跃不压缩、活跃压缩原文保留、两级检索回填、文件/图片库、跨类型召回、少 token 裁剪、MD 导出。

## 扩展

- **新增记忆类型**：仿照 `add_file`/`retrieve_files` 加一对方法，在 `retrieve_all` 和 `build_context` 的 `types` 里加类型即可。
- **向量升级**：替换 `embed()` 方法为 embedding API，其余逻辑不变。
- **原文归档**：会话结束后按 `session_id` 拆文件归档，主文件只留活跃会话。

## License

MIT
