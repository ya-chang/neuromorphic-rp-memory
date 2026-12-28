/**
 * 真实往返示例：连真实 xuji-http 服务跑六动词并自检。
 * 先起服务：cargo run -p xuji-http -- --port 8787
 * 再跑：    npm run build && npx tsc examples/quickstart.ts --module nodenext --target es2022 --outDir dist-example && node dist-example/quickstart.js
 * 环境变量 XUJI_BASE_URL / XUJI_TOKEN 可覆盖地址与令牌。
 */
import { XujiClient, XujiError } from "../src/index.js";

const xuji = new XujiClient({
  baseUrl: process.env.XUJI_BASE_URL ?? "http://127.0.0.1:8787",
  token: process.env.XUJI_TOKEN,
});

function check(name: string, cond: boolean, detail?: unknown) {
  if (!cond) throw new Error(`自检失败: ${name} ${JSON.stringify(detail)}`);
  console.log(`ok ${name}`);
}

const health = await xuji.health();
check("health", health.ok, health);

await xuji.record("lin", "user", "我生日是3月14日，我住在临江市滨江路12号");
await xuji.record("lin", "user", "我搬家了，现在住在海州市中山路88号");

// recall 注入经 owner 硬过滤；原始对话历史不在此返回、未经 owner 过滤，勿当安全记忆直拼
const r = await xuji.recall("lin", "我生日是哪天，我住在哪里");
console.log("注入文本:\n" + r.injection);
check("recall 含生日", r.injection.includes("3月14"), r);
check("recall 含新址", r.injection.includes("中山路"), r);
check("recall 不含旧址", !r.injection.includes("滨江路"), r);
check("注入不超600", r.est_tokens <= 600, r.est_tokens);

const other = await xuji.recall("shen", "生日 住在哪里");
check("隔离：他人查不到", !other.injection.includes("3月14"), other);

const insp = await xuji.inspect("lin");
check(
  "inspect 旧址 superseded",
  insp.entries.some((e) => e.state === "superseded" && e.content.includes("滨江路")),
  insp.entries,
);

const id = await xuji.remember("lin", "每周五晚上和妈妈视频", "core");
check("remember 返回 id", typeof id === "string" && id.length > 0, id);
check("跨主体 forget 无效", (await xuji.forget("shen", id)) === false);
check("forget 成功", (await xuji.forget("lin", id)) === true);

const pkg = await xuji.export("lin");
const n = await xuji.import("copy", pkg);
check("export/import", n >= 1, n);
const copy = await xuji.inspect("copy");
check("导入落点有条目", copy.entries.length >= 1, copy.entries.length);

try {
  await xuji.record("", "user", "x");
  throw new Error("空 subject 应报错");
} catch (e) {
  check("错误类型 XujiError", e instanceof XujiError, e);
}

console.log("六动词真实往返全部通过");
