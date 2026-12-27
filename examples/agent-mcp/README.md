# 示例：Agent 经 MCP 接入

场景：支持 MCP 的 Agent（Claude Code / Codex / Cursor 等）把 `xuji-mcp`
注册为 stdio server，得到六个记忆工具，零代码接入。

## 注册配置（示意，各 Agent 配置文件格式略有差异）

```json
{
  "mcpServers": {
    "xuji": {
      "command": "/path/to/xuji-mcp",
      "args": ["--data-dir", "/path/to/xuji-data"]
    }
  }
}
```

`--data-dir` 缺省为内存存储（重启即失），正式用务必落盘。

## 真实调用脚本

```bash
cargo build --release -p xuji-mcp
node examples/agent-mcp/main.mjs
```

脚本 spawn 真实 `xuji-mcp` 进程，走 `initialize → tools/list →
xuji_record → xuji_recall`，并验证另一主体查不到该记忆（隔离断言，
串话即非零退出）。数据落在 `examples/agent-mcp/data/`。
