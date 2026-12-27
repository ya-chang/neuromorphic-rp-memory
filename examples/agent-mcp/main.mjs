// Agent 经 MCP 接入示例：spawn xuji-mcp（stdio JSON-RPC），走完
// initialize → tools/list → xuji_record → xuji_recall → 隔离验证。
// 前置：cargo build --release -p xuji-mcp
// 运行：node examples/agent-mcp/main.mjs
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const bin = process.env.XUJI_MCP_BIN ?? join(root, "target", "release", "xuji-mcp");
const child = spawn(bin, ["--data-dir", join(root, "examples", "agent-mcp", "data")], {
  stdio: ["pipe", "pipe", "inherit"],
});

let id = 0;
const pending = new Map();
createInterface({ input: child.stdout }).on("line", (line) => {
  const msg = JSON.parse(line);
  if (msg.id != null && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
});
const rpc = (method, params = {}) =>
  new Promise((resolve) => {
    const myId = ++id;
    pending.set(myId, resolve);
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: myId, method, params }) + "\n");
  });
const tool = async (name, args) => {
  const r = await rpc("tools/call", { name, arguments: args });
  return JSON.parse(r.result.content[0].text);
};

const init = await rpc("initialize", {
  protocolVersion: "2024-11-05",
  capabilities: {},
  clientInfo: { name: "xuji-example", version: "0.1.0" },
});
console.log("server:", init.result.serverInfo);

const tools = await rpc("tools/list");
console.log("tools:", tools.result.tools.map((t) => t.name).join(", "));

console.log("record:", await tool("xuji_record", {
  subject: "agent-user", role: "user", text: "我生日是3月14日，我最喜欢的颜色是粉色",
}));
const recall = await tool("xuji_recall", { subject: "agent-user", query: "我生日是哪天" });
console.log("recall injection:\n" + recall.injection);
console.log(`注入 ${recall.est_tokens}/${recall.budget} Token`);

const other = await tool("xuji_recall", { subject: "someone-else", query: "我生日是哪天" });
const leaked = other.injection.includes("3月14日");
console.log("隔离检查：另一主体查到生日 =", leaked);
child.kill();
if (leaked) process.exit(1);
console.log("OK：MCP 六工具可用，主体隔离成立");
