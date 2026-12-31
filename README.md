# 絮记 Xuji

给 AI 角色和 Agent 的**本地文本记忆引擎**（技术名 NMAFC）。对话文本进来，本地零 Token 抽取成结构化记忆条目；下一轮按预算装配注入，600 Token 装下长期记忆；按主体严格隔离，串话率为零；记忆可读、可改、可删、可溯源。

只做文本记忆。不做多模态、不做文档 RAG、不做向量数据库——长对话里记住人，是它唯一的核心场景。

文档站：https://yac0v0.github.io/xuji/ ｜ 动效演示：[docs/demo-memory-engine.html](docs/demo-memory-engine.html)（对话→抽取→条目/摘要→预算装配→路由回取原文→注入） ｜ 仓库：https://github.com/yac0v0/xuji

## 为什么

现有记忆产品要么上云（数据不在你手里、按量收费），要么重（embedding+VLM、嵌不进手机），要么是框架（接入等于换架构）。絮记把四件事一起给：

1. **本地优先**：数据不出机器，无账号、无云依赖，Rust 核可静态链接进桌面和移动 App。
2. **写入零 Token**：抽取、去重、冲突判定、摘要默认全本地规则完成，不调 LLM。
3. **预算装配**：注入硬上限默认 600 Token，标题卡先行、命中展开全文；聊一百万条，注入量不涨。
4. **隔离与可控**：主体为隔离根，跨主体读取在 API 层不存在入口；条目看得见、改得动、删得掉，旧值被新值替代后保留可查、不再注入。

机制：NMAFC 三层衰减（核心锚点 / 活跃上下文 / 临时状态）、LTP 强化、REM 巩固晋升、梦境整理、倒排索引 + bigram 向量融合检索、语义去重、标题卡（≤24 字）、冲突替代、AI 自述分级、原文默认保留可溯源（注入封顶；`EraseSource` 可彻底擦除）。

## 快速开始（Rust）

```rust
use xuji_core::Xuji;

let x = Xuji::with_json_dir("./data"); // 或 Xuji::in_memory()
x.record("lin", "user", "我生日是3月14日，我最喜欢的颜色是粉色");
x.record("lin", "user", "我搬家了，现在住在海州市中山路88号");

let r = x.recall("lin", "还记得我生日吗，我住在哪里", None);
println!("{}", r.injection); // 拼进 system prompt；r.lines 是溯源账
```

```bash
cargo run -p xuji-core --example quickstart
```

## MCP 接入（Agent 零代码）

```bash
cargo build --release -p xuji-mcp
```

在支持 MCP 的 Agent 里把 `xuji-mcp` 注册为 stdio server（`--data-dir <目录>` 落盘，缺省内存存储），得到六个工具：`xuji_record` / `xuji_recall` / `xuji_remember` / `xuji_forget` / `xuji_inspect` / `xuji_export`，与六动词一一对应。

## HTTP API + TypeScript / Python SDK（App/服务端接入）

```bash
cargo run --release -p xuji-http -- --port 8787 --data-dir ./data
```

六动词对应 REST 路由（`POST /v1/record|recall|remember|forget|export|import`、
`GET /v1/inspect?subject=`、`GET /healthz`），JSON 进出，错误体统一
`{error:{code,message}}`。默认只绑 `127.0.0.1`；绑非回环地址必须带
`--token`（或 `XUJI_TOKEN`），否则拒绝启动。路由与字段表见 [docs/API.md](docs/API.md)。

TypeScript SDK 在 `sdk/typescript`（包名 `xuji-memory`，零运行时依赖，
npm 未发布、仓库内使用）；Python SDK 在 `sdk/python`（包名
`xuji-memory`、导入名 `xuji_memory`，标准库 urllib 零依赖，
PyPI 未发布，`pip install ./sdk/python`）：

```ts
import { XujiClient } from "xuji-memory";
const xuji = new XujiClient({ baseUrl: "http://127.0.0.1:8787" });
await xuji.record("lin", "user", "我生日是3月14日");
const r = await xuji.recall("lin", "我生日是哪天");
console.log(r.injection);
```

## 管理台（记忆检查器）

`xuji-http` 内置单文件管理台，嵌入二进制、零构建零外部依赖。
服务起来后浏览器打开 `http://127.0.0.1:8787/`（或 `/inspector`）即用：
主体切换、条目列表（标题卡/层级/重要度/权重/衰减/状态/来源原文）、
钉住/编辑/删除、手动新增、对话录入看新抽取条目高亮、注入预览
（预算条 + 逐行溯源账）、导出/导入资产包。页面本身不带数据，
全部经 `/v1/*` API 读取，与 API 同令牌鉴权（令牌在页面填、
存 sessionStorage）。编辑语义：新文本 remember 入库、旧条目 forget。

## 六动词 API

| 动词 | 说明 |
|---|---|
| `record(subject, role, text)` | 记录一轮对话，本地规则抽取入库（零 Token，不调 LLM） |
| `record_configured(subject, role, text, config, provider)` | LLM 混合抽取（用户自选、默认关=RuleOnly 永不调用 provider；开启须自备模型/Key 注入 provider，LLM 只提候选，归属/覆盖/删除/生效由核内确定性裁决，owner 与证据交叉验证，失败回退规则） |
| `recall(subject, query, budget)` | 按预算装配注入文本 + 溯源账（默认 600，钳制 200–2000） |
| `remember(subject, text, layer)` | 手动钉一条记忆（core/active/ephemeral） |
| `forget(subject, entry_id)` | 事实遗忘：删条目/派生引用+墓碑防复活，raw 原文保留可溯源（只作用于该主体） |
| `forget_with_scope(subject, entry_id, EraseSource)` | 原始擦除：另删来源 raw 消息，导出不含原文 |
| `inspect(subject)` | 列全部条目（含已被替代的旧值，标明状态） |
| `export(subject)` / `import(subject, package)` | 资产迁移（JSON 包，不含任何密钥） |

存储 trait 抽象：默认内存实现，内置 JSON 文件实现（原子写、主体目录隔离）；SQLite 等实现可自行接入 trait。

## 评测（全公开，含难看数字）

方法与指标定义见 [docs/EVAL.md](docs/EVAL.md)。口径先讲清：**「百万测试」指一百万条中文对话消息，不是 100 万 Token**；Token 只用于注入量。

本仓三口径基线（原始逐题记录在 `eval/results/`）：

| 口径 | 数据 | 结果 |
|---|---|---|
| **百万条真实形态（发布主基线，2026-12-27）** | 10主体×10万=100万条口语形态对话（填充999,760+埋点240；口语闲聊34.9%/情绪15.0%/长句10.0%/错别字10.0%/第三方10.0%等，占比见报告），同280题（直述20/口语100/长句40/隐含30/多轮60/反讽30），v0.3.1 | 写入369.2秒/2,708条每秒、条目3,666；召回注入250/280（89.3%）、超预算0、隔离严格探针9（干扰池同值）；真实LLM 273/280（97.5%严格/98.2%语义，OVH免费单通道286次调用，中转探针403停用）。报告 [eval/REPORT-2026-12-27-realchat-1m.md](eval/REPORT-2026-12-27-realchat-1m.md) |
| 真实长聊10万条（对照，2026-12-27） | 10主体×1万=10万条同形态对话 | 修前LLM 84/280（30.0%，口语抽取丢）；补口语抽取后同数据召回252/280、真实LLM 266/280（95.0%严格/96.4%语义，混合通道分开报）。报告 [eval/REPORT-2026-12-27-realchat.md](eval/REPORT-2026-12-27-realchat.md) |
| 高干扰百万条 | 70%填充与埋点同槽竞争（朋友过敏/同事地址/旧值回忆/假设句/改主意链），干扰70.03%、同槽不同值25,576个 | 写入1,278秒/783条每秒、条目17,000；召回注入262/280、超预算0；真实LLM 280次调用答对277/280（98.9%）。报告 [eval/REPORT-2026-12-26-high.md](eval/REPORT-2026-12-26-high.md) |
| 低干扰（对照） | 填充为无关闲聊模板，条目309 | 写入900秒/1,111条每秒；召回278/280、隔离0；真实LLM 299次调用答对275/280（98.2%），1题通道超时。报告 [eval/REPORT-2026-12-26.md](eval/REPORT-2026-12-26.md) |
| v0.3.2 写入速度（2026-12-27，同机前后对比） | 高干扰2主体×5万条 / 真实长聊10主体×1万条，固定种子 | 高干扰693→11,199条/秒（约16×）、真实长聊3,820→23,360条/秒（约6.1×），条目/导出字节/注入命中前后逐项一致；高干扰百万条同机全量1,834.1秒/545条/秒→91.3秒/10,947条/秒（约20×），条目24,610/注入263/280逐类一致；真实长聊百万条优化后44.3秒/22,596条/秒、注入250/280与主基线一致。索引化去重+增量倒排+内存存储免逐条整会话克隆，语义不变，见 CHANGELOG v0.3.2 |
| Canary 隔离（2026-12-29） | 12 主体唯一标记，确定性本地实测不调 LLM | recall/inspect/export 全矩阵 792 次缺席检查泄漏 0、正对照 12/12；导入落点/伪造、跨主体 forget、删除双语义、JSON 重启易混 id 全过，首跑抓到落盘目录大小写撞名已修。报告 [eval/REPORT-2026-12-29-canary.md](eval/REPORT-2026-12-29-canary.md) |
| 本仓测试 | `cargo test --workspace` | 114 通过 0 失败（xuji-2.0 分支，2026-12-29：引擎单测 72 + 对抗 13 + canary 隔离 4 + 冲突 4 + 历史过期 4 + owner 过滤 5 + 六动词 8 + HTTP 往返 3 + MCP 往返 1） |

难看的也写：高干扰首跑（修前）LLM仅79/280（28.2%）——第三方事实
（朋友过敏/公司团建/假设地址）被抽成用户锚点挤爆预算；本轮已修
（第三方主语降级+假设句不抽+AI侧第三方降级，回归测试入仓）并同
数据重跑得98.9%，修前证据保留在 `eval/results/2026-12-26-high-prefix/`。
隔离探针注入泄漏8（本主体干扰池同值，非跨主体读取，严格口径如实计）。
合成埋点非真实长聊；mock不算测试，合成与真实分开标注。

## 仓库结构

```
crates/xuji-core/   记忆核：引擎 + 六动词 API + JSON 存储
crates/xuji-mcp/    MCP stdio server
crates/xuji-http/   HTTP API server + 内置管理台（零新依赖 std 实现）
sdk/typescript/     TypeScript SDK（xuji-memory，零运行时依赖）
sdk/python/         Python SDK（xuji_memory，标准库零依赖）
examples/           三个接入示例：companion-app / agent-mcp / tavern（均可真跑）
docs/index.html     文档站首页（GitHub Pages）
docs/QUICKSTART.md  快速开始（MCP / HTTP+SDK / Rust 嵌核三路）
docs/ARCHITECTURE.md 架构：六动词 / 三层衰减 / 标题卡装配 / 主体隔离
docs/API.md         HTTP 路由与字段表
docs/EVAL.md        评测方法与三口径基线
docs/FAQ.md         常见问题（与 Mem0/OpenViking 区别、数据与许可证）
```

本仓前身是 NMAFC 的 Python 原型（neuromorphic-rp-memory，2026-12-05），后在絮语（Xuyu）移动端以 Rust 重写并长期实测；2026-12-26 起以絮记独立产品在此仓继续，旧 Python 内容已废除（历史提交保留）。絮语双端以依赖方式接入本核。仓库已于 2026-12-27 改名为 `xuji`，旧链接由 GitHub 自动跳转。

## 许可证

核心 Apache-2.0。Pro 功能（管理台高级治理、同步、企业授权）闭源，规划中。
