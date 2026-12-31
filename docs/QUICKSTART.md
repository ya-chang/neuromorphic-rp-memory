# 快速开始

絮记有三条接入路，按你的形态选一条：Agent 用 MCP，App/服务端用 HTTP + SDK，
Rust 项目直接嵌核。三条路共用同一套六动词：`record / recall / remember /
forget / inspect / export(+import)`，每个动词都必须带 `subject`（主体 =
角色/Agent，隔离根）。

## 路一：MCP（Agent 零代码）

```bash
cargo build --release -p xuji-mcp
```

在支持 MCP 的 Agent 里把 `target/release/xuji-mcp` 注册为 stdio server，
参数 `--data-dir <目录>` 落盘（缺省内存存储，重启即失）。注册后得到六个工具：
`xuji_record` / `xuji_recall` / `xuji_remember` / `xuji_forget` /
`xuji_inspect` / `xuji_export`。配置片段与真实调用脚本见
[examples/agent-mcp](../examples/agent-mcp/)。

## 路二：HTTP API + TypeScript / Python SDK（App / 服务端）

```bash
cargo run --release -p xuji-http -- --port 8787 --data-dir ./data
```

默认只绑 `127.0.0.1`；绑非回环地址必须带 `--token`（或环境变量
`XUJI_TOKEN`），否则拒绝启动。路由与字段表见 [API.md](API.md)。
浏览器打开 `http://127.0.0.1:8787/` 是内置管理台。

TypeScript SDK 在 `sdk/typescript`（包名 `xuji-memory`，零运行时依赖，
npm 未发布、仓库内使用）；Python SDK 在 `sdk/python`（包名
`xuji-memory`、导入名 `xuji_memory`，标准库 urllib 零依赖，
PyPI 未发布，`pip install ./sdk/python`）：

```ts
import { XujiClient } from "xuji-memory";
const xuji = new XujiClient({ baseUrl: "http://127.0.0.1:8787" });
await xuji.record("lin", "user", "我生日是3月14日，我最喜欢的颜色是粉色");
const r = await xuji.recall("lin", "还记得我生日吗");
console.log(r.injection); // 拼进 system prompt；r.lines 是逐行溯源账
```

完整示例：[examples/companion-app](../examples/companion-app/)（多角色隔离）、
[examples/tavern](../examples/tavern/)（角色卡 + 注入拼 prompt）。

## 路三：Rust 嵌核

```rust
use xuji_core::Xuji;

let x = Xuji::with_json_dir("./data"); // 或 Xuji::in_memory()
x.record("lin", "user", "我生日是3月14日，我最喜欢的颜色是粉色");
x.record("lin", "user", "我搬家了，现在住在海州市中山路88号");

let r = x.recall("lin", "还记得我生日吗，我住在哪里", None);
println!("{}", r.injection); // 预算默认 600 Token，钳制 200–2000
```

```bash
cargo run -p xuji-core --example quickstart
```

## 接入要点

- **subject 是隔离根**：一个角色/Agent 一个 subject。跨主体读取在 API 层
  不存在入口，不用自己做权限过滤。
- **每轮两步**：用户/AI 发言后 `record` 入库；组 prompt 前 `recall`
  拿注入文本拼进 system prompt。写入全本地规则，零 Token、不调 LLM。
- **预算**：注入默认 600 Token（本地估算口径），聊再久不涨。
- **数据**：`--data-dir` 下按主体目录隔离的 JSON，原子写；`export`
  导出资产包迁移，不含任何密钥。
