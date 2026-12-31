// 酒馆生态接入示例：角色卡（persona）+ 絮记注入拼 system prompt。
// 角色卡管「她是谁」，絮记管「她记得你什么」，两段拼好再发给你的模型。
// 前置：先起服务  cargo run --release -p xuji-http -- --port 8787 --data-dir ./data
// 运行：node examples/tavern/main.mjs
import { XujiClient } from "../../sdk/typescript/dist/index.js";

const xuji = new XujiClient({ baseUrl: process.env.XUJI_URL ?? "http://127.0.0.1:8787", token: process.env.XUJI_TOKEN });

// 角色卡（SillyTavern 风格字段的子集，示意）
const card = {
  name: "林晚舟",
  description: "江南小镇长大的插画师，说话温和，记性很好。",
  personality: "温和、细心、偶尔毒舌",
  scenario: "深夜的线上聊天",
};

// 历史对话逐轮 record（真实接入时在每轮发言后调用）
const history = [
  ["user", "我生日是3月14日，别忘了啊"],
  ["assistant", "记下了，3月14日，到时候给你画张画。"],
  ["user", "我搬家了，现在住在海州市中山路88号"],
  ["user", "对了，我最喜欢的颜色是粉色"],
];
for (const [role, text] of history) await xuji.record("lin-wanzhou", role, text);

// 组 prompt：角色卡段 + 记忆注入段（预算 600，聊再久不涨）
const userMsg = "还记得我生日吗，我现在住哪";
const mem = await xuji.recall("lin-wanzhou", userMsg);
const systemPrompt = [
  `你是${card.name}。${card.description}`,
  `性格：${card.personality}。场景：${card.scenario}。`,
  "",
  "【你记得的关于对方的事】",
  mem.injection,
].join("\n");

console.log("== 拼好的 system prompt ==");
console.log(systemPrompt);
console.log(`\n记忆段 ${mem.est_tokens}/${mem.budget} Token；下一步把 systemPrompt + 用户消息发给你的模型即可。`);
console.log("模型回复后，再 record(subject, 'assistant', 回复) 把这轮也记下。");
