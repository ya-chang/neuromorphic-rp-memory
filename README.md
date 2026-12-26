# 絮记 Xuji

给 AI 角色和 Agent 的**本地文本记忆引擎**（技术名 NMAFC）。对话文本进来，本地零 Token 抽取成结构化记忆条目；下一轮按预算装配注入，600 Token 装下长期记忆；按主体严格隔离，串话率为零；记忆可读、可改、可删、可溯源。

只做文本记忆。不做多模态、不做文档 RAG、不做向量数据库——长对话里记住人，是它唯一的核心场景。

## 为什么

现有记忆产品要么上云（数据不在你手里、按量收费），要么重（embedding+VLM、嵌不进手机），要么是框架（接入等于换架构）。絮记把四件事一起给：

1. **本地优先**：数据不出机器，无账号、无云依赖，Rust 核可静态链接进桌面和移动 App。
2. **写入零 Token**：抽取、去重、冲突判定、摘要默认全本地规则完成，不调 LLM。
3. **预算装配**：注入硬上限默认 600 Token，标题卡先行、命中展开全文；聊一百万条，注入量不涨。
4. **隔离与可控**：主体为隔离根，跨主体读取在 API 层不存在入口；条目看得见、改得动、删得掉，旧值被新值替代后保留可查、不再注入。

机制：NMAFC 三层衰减（核心锚点 / 活跃上下文 / 临时状态）、LTP 强化、REM 巩固晋升、梦境整理、倒排索引 + bigram 向量融合检索、语义去重、标题卡（≤24 字）、冲突替代、AI 自述分级、原文永不删除（注入封顶）。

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

## 六动词 API

| 动词 | 说明 |
|---|---|
| `record(subject, role, text)` | 记录一轮对话，本地抽取事实入库 |
| `recall(subject, query, budget)` | 按预算装配注入文本 + 溯源账（默认 600，钳制 200–2000） |
| `remember(subject, text, layer)` | 手动钉一条记忆（core/active/ephemeral） |
| `forget(subject, entry_id)` | 按 id 删除一条（只作用于该主体） |
| `inspect(subject)` | 列全部条目（含已被替代的旧值，标明状态） |
| `export(subject)` / `import(subject, package)` | 资产迁移（JSON 包，不含任何密钥） |

存储 trait 抽象：默认内存实现，内置 JSON 文件实现（原子写、主体目录隔离）；SQLite 等实现可自行接入 trait。

## 评测（全公开，含难看数字）

方法与指标定义见 [docs/EVAL.md](docs/EVAL.md)。口径先讲清：**「百万测试」指一百万条中文对话消息，不是 100 万 Token**；Token 只用于注入量。

本仓基线（2026-12-26 独立复测，报告 [eval/REPORT-2026-12-26.md](eval/REPORT-2026-12-26.md)，
原始逐题记录在 `eval/results/2026-12-26/`）：

| 规模 | 口径 | 结果 |
|---|---|---|
| 一百万条中文消息写入 | 10 主体 × 10 万条，合成埋点固定种子 | 900 秒，1,111 条/秒，条目 309，存储 876KB |
| 召回装配 | 280 题，预算 600 Token | 注入命中 278/280，隔离泄漏 0，超预算 0 |
| 真实 LLM 答题 | 299 次真实调用，四模型轮换 | 答对 275/280（98.2%），1 题通道超时无回答 |
| 本仓单元/集成测试 | `cargo test --workspace` | 57 通过，0 失败（引擎 49 + 六动词 7 + MCP 往返 1） |

难看的也写：本轮合成填充是低干扰闲聊模板，98.2% 与此前絮语移动端
高干扰口径的 44–45% 不可比，不证明真实长聊同等准确率；口语化抽取
召回不足。地址长值截断、约定逗号切段、职业首字停用字误杀已在本轮
修复并加回归测试。mock/模拟结果不算测试，合成与真实口径分开标注。

## 仓库结构

```
crates/xuji-core/   记忆核：引擎 + 六动词 API + JSON 存储
crates/xuji-mcp/    MCP stdio server
docs/EVAL.md        评测方法与基线
```

本仓前身是 NMAFC 的 Python 原型（neuromorphic-rp-memory，2026-12-05），后在絮语（Xuyu）移动端以 Rust 重写并长期实测；2026-12-26 起以絮记独立产品在此仓继续，旧 Python 内容已废除（历史提交保留）。絮语双端以依赖方式接入本核。

## 许可证

核心 Apache-2.0。Pro 功能（管理台高级治理、同步、企业授权）闭源，规划中。
