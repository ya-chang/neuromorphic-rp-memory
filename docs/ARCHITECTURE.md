# 架构

一核多壳：Rust 核 `xuji-core` 是唯一引擎，MCP / HTTP / SDK / 管理台都是
它的壳，不存在第二套实现。

```
crates/xuji-core/   引擎 + 六动词 API + JSON 存储（trait 可换 SQLite 等）
crates/xuji-mcp/    MCP stdio server（六工具 = 六动词）
crates/xuji-http/   HTTP API server + 内置管理台（std 实现，零新依赖）
sdk/typescript/     TypeScript SDK（xuji-memory，零运行时依赖）
```

## 六动词

| 动词 | 说明 |
|---|---|
| `record(subject, role, text)` | 记录一轮对话，本地规则抽取入库（零 Token） |
| `record_configured(subject, role, text, config, provider)` | LLM 混合抽取（用户开关，默认关；见下） |
| `recall(subject, query, budget)` | 按预算装配注入文本 + 逐行溯源账（默认 600，钳制 200–2000） |
| `remember(subject, text, layer)` | 手动钉一条记忆（core/active/ephemeral） |
| `forget(subject, entry_id)` | 事实遗忘（FactOnly，默认）：删条目/派生+墓碑，raw 保留 |
| `forget_with_scope(..., EraseSource)` | 原始擦除：另删来源 raw，导出不含原文 |
| `inspect(subject)` | 列全部条目（含已被替代的旧值，标明状态与来源原文） |
| `export(subject)` / `import(subject, package)` | 资产迁移（JSON 包，不含密钥；落点以参数 subject 为准） |

## 写入：零 Token 本地抽取

`record` 不调 LLM，零 Token。`record_configured` 是用户自选的
混合抽取：默认 `RuleOnly` 永不调用 provider（误传也不调，
stats.skipped 明示）；开启须配置用户自备模型并注入 provider，
核不内置供应商、不保存 Key。规则先行，LLM 只提 `CandidateFact`
候选（无 id/status/subject/删除字段，物理上决定不了归属/覆盖/
删除/生效，输出里塞这些字段会被解析层忽略）；提交前经确定性
裁决——证据必须原文子串、规则侧独立识别证据主体与 LLM owner hint
交叉验证（不一致/无法确定进 unknown 拒绝）、低置信拒绝、过去/
已停止状态不写成当前喜好、冲突走既有槽位；Provenance
（event_id/文本区间/extractor/confidence）落盘到条目，
`inspect`/`inspect_facts` 显示 LLM 来源。LLM 失败/非法输出
回退规则结果。管道可用可注入的 `StaticLlmProvider`（mock）
离线测——mock 跑通不算真 LLM 实测。

本地规则从对话文本抽结构化条目：事实（生日/住址/职业）、
偏好、约定、临时状态、关系、AI 自述。口语形态（省略主语、错别字「生曰」、
多轮指代、反讽讨厌）有专门抽取路径，真实长聊口径评测见 [EVAL.md](EVAL.md)。

三条防污染规则（高干扰评测修前 28.2% 的教训）：

- **第三方事实不冒充用户锚点**：「我朋友对芒果过敏」「我们公司约定团建」
  降级到活跃层，不进核心锚点。
- **假设句不抽**：「如果我住在……」不当现住地址。
- **AI 侧第三方关系事实降级**：AI 谈朋友生日不占 AI 关系锚点。

## 三层衰减（NMAFC）

| 层 | 装什么 | 衰减 |
|---|---|---|
| 核心锚点 core | 身份、生日、现住、过敏等长期事实 | 不衰减 |
| 活跃上下文 active | 偏好、关系、近期事项 | 重复提及强化（LTP），否则渐淡 |
| 临时状态 ephemeral | 出差中、感冒了等时效状态 | 衰减最快，预算紧张先裁 |

强化次数与衰减权重在 `inspect` 里可见（`weight` / `decay_weight` /
`reinforcements`）。临时状态衰减殆尽后标 `expired`，不再注入、保留可查。

## 冲突替代

同槽新值替代旧值：搬家后旧址、改主意后旧偏好标 `superseded`，保留可查、
不再注入；值翻回去时旧条目复活。管理台里旧值行明示「已被新值替代」。

## 装配：标题卡先行，预算封顶

`recall` 在预算内（默认 600 Token，本地估算口径）装配：

1. 锚点以**标题卡**（≤24 字，本地规则生成，零 Token）注入；
2. 与查询命中的条目至多 3 条展开全文；
3. 剩余预算用标题卡填满；
4. 每行带溯源账（`lines[]`：文本、估算 Token、种类），超预算在装配期
   裁剪——临时层先裁、低权重活跃层其次、锚点最后。聊一百万条，
   注入量不涨。

原文默认保留（注入封顶、原文可溯源），条目 `sources[]` 回指来源消息。

诚实边界：常驻锚点/标题卡每轮注入是人格背景层，与「查到了答案」
是两回事。`recall` 另返回 `match_status`（matched / partial /
no_match / unknown / not_applicable）与 `matched_lines`：记忆类
问题无明确同话题内容时为 `no_match`，多子问题部分命中为
`partial`（未命中子问题逐条列出），注入首行明示未找到/未命中
部分、背景不构成答案（预算内裁背景行让位），模型应明说没找到
而非拿背景推断；指代含糊为 `unknown`，不冒充命中也不冒充
没找到；注入条数永远不是命中证据。Cache 模式常驻前缀不做
查询声明（`not_applicable`）。

未解决清单层（`unresolved[]`）：未闭环的约定/承诺/计划/待办/
提醒与本次未命中子问题。此前约定埋在常驻锚点里与事实无区别，
计划/待办被「不确定不确认为事实」丢弃后整层消失；现由活跃
条目与原始对话确定性派生（不新增存储 schema），后续明确
完成/取消即移出，第三方/假设/疑问句不进用户清单。清单项
不是已确认事实（计划≠已发生）；`no_match`/`partial`/`unknown`
时以 `[未解决]` 行注入且预算内优先于常驻背景，`matched` 时
只在报告字段呈现、不重复注入。

## owner 硬过滤与删除语义（2.0）

`subject`（记忆命名空间）与 `owner`（事实描述谁）分离。召回最终
注入前统一硬过滤：锚点/标题卡/raw 原文命中/摘要全部过同一道门，
第三方事实仅查询明确指向该第三方才展开，unknown 永不注入；
`recent_messages`（仅 Rust 引擎 `MemoryContext` 暴露，六动词
`recall()` 不返回）是**未经 owner 过滤的逐字原始对话历史**，含第三方
事实原文，不是安全过滤后的记忆注入。宿主不得把整个 `MemoryContext`
不加区分地直拼进 prompt 当记忆用，否则第三方事实经此绕过硬过滤；
是否作为对话历史使用由宿主自行决定并承担边界责任。

删除分两档：`forget` = 事实遗忘（条目+摘要引用+索引+标题卡清除、
墓碑防派生路径复活，raw 保留）；`forget_with_scope(EraseSource)`
另删来源 raw 整条（可能含同句其他事实），导出不再含原文。

Fact 模型为渐进迁移：`Fact`/`CandidateFact`/`Provenance` 已落地
治理与投影（`inspect_facts`），实际读写仍以旧 `Entry` 为存储载体，
未全面迁移到 Fact 存储——这是裁剪版的既定节奏，不提前重构。

## 主体隔离

`subject` 是隔离根：存储按主体目录分开，六动词全部显式带 subject，
跨主体读取没有 API 入口。`import` 落点以参数 subject 为准，包内 subject
不决定落点，防串主体落地。评测隔离探针跨主体泄漏为 0（严格口径下
本主体干扰池同值进注入单独计数，见评测报告）。

## 存储与安全默认

- 存储 trait 抽象：默认内存实现，内置 JSON 文件实现（原子写、主体目录隔离）。
- HTTP 默认只绑 `127.0.0.1`；绑非回环必须带令牌，否则拒绝启动。
  HTTP 为 1.1 子集（不支持 chunked 上传/keep-alive/TLS），定位本机/局域网，
  上公网置反代之后。
- 无账号、无云依赖、数据不出机器；导出包不含任何密钥。

## 已知限制（非阻塞，记录在案）

- **第三方指代粗糙**：查询含「他/她」即放行第三方事实，多名第三方
  并存时「她喜欢什么」可能同时展开多人的事实。属实体指代精度问题，
  长期应由查询实体解析解决，短期接受。
- **EraseSource 同源派生事实**：原始擦除按来源消息整条删除 raw；
  同一条消息产生的其他事实仍留在记忆中（仅失去原始来源），不做
  同源派生事实级联删除。产品语义即「擦除原文」，非「擦除同源全部
  派生事实」；需要后者时逐条 `forget`。
- **recent_messages 边界**：见上「owner 硬过滤与删除语义」。
