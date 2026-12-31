// 陪伴 App 接入示例：两个 AI 角色（lin / su）各一个 subject，记忆严格隔离。
// 前置：先起服务  cargo run --release -p xuji-http -- --port 8787 --data-dir ./data
// 运行：node examples/companion-app/main.mjs
import { XujiClient } from "../../sdk/typescript/dist/index.js";

const xuji = new XujiClient({ baseUrl: process.env.XUJI_URL ?? "http://127.0.0.1:8787", token: process.env.XUJI_TOKEN });

// 角色 lin 的对话：用户告诉她生日、偏好，后来搬家改地址
await xuji.record("lin", "user", "我生日是3月14日，我最喜欢的颜色是粉色");
await xuji.record("lin", "user", "我对芒果过敏，千万别给我点芒果");
await xuji.record("lin", "user", "我搬家了，现在住在海州市中山路88号");

// 角色 su 的对话：完全另一套事实
await xuji.record("su", "user", "我生日是11月2日，我住在临江市滨江路5号");

const lin = await xuji.recall("lin", "还记得我生日吗，我住在哪里，我对什么过敏");
console.log("== lin 的注入（拼进她的 system prompt）==");
console.log(lin.injection);
console.log(`注入 ${lin.est_tokens}/${lin.budget} Token，溯源账 ${lin.lines.length} 行`);

const su = await xuji.recall("su", "我生日是哪天，我住在哪里");
console.log("\n== su 的注入 ==");
console.log(su.injection);

// 隔离断言：lin 的注入里不该有 su 的生日，su 的注入里不该有芒果过敏
const leak1 = lin.injection.includes("11月2日");
const leak2 = su.injection.includes("芒果");
console.log(`\n隔离检查：lin 串入 su 生日=${leak1}，su 串入 lin 过敏=${leak2}`);
if (leak1 || leak2) process.exit(1);
console.log("OK：两角色记忆互不串话");
