# xuji-memory（TypeScript SDK）

絮记 Xuji 文本记忆引擎的 TypeScript SDK，封装本地 `xuji-http` 服务的六动词
REST API。零运行时依赖（全局 fetch，Node >= 18 / 现代浏览器）。

```bash
npm install xuji-memory
```

## 快速开始

先起服务（仓库根目录）：

```bash
cargo run --release -p xuji-http -- --port 8787 --data-dir ./data
```

再写代码：

```ts
import { XujiClient } from "xuji-memory";

const xuji = new XujiClient({ baseUrl: "http://127.0.0.1:8787" });
// 绑非回环时服务必填令牌：new XujiClient({ baseUrl, token: "..." })

await xuji.record("lin", "user", "我生日是3月14日，我住在临江市滨江路12号");
await xuji.record("lin", "user", "我搬家了，现在住在海州市中山路88号");

const r = await xuji.recall("lin", "我生日是哪天，我住在哪里");
console.log(r.injection); // 经 owner 硬过滤，可拼进 system prompt；r.lines 是逐行溯源账
// 注意：宿主自备的原始对话历史未经 owner 过滤（含第三方事实原文），
// 不是安全过滤后的记忆，勿与 injection 不加区分地直拼。

const id = await xuji.remember("lin", "每周五晚上和妈妈视频", "core");
await xuji.forget("lin", id);
const insp = await xuji.inspect("lin"); // 含 superseded 旧值
const pkg = await xuji.export("lin");
await xuji.import("copy", pkg);
```

错误统一抛 `XujiError`（含 `status` 与服务端 `code`）。

## 真实往返自检

```bash
npm install && npm run build
npx tsc examples/quickstart.ts --module nodenext --target es2022 \
  --moduleResolution nodenext --outDir dist-example --rootDir .
node dist-example/examples/quickstart.js   # 连真实服务跑六动词并自检
```

路由与字段表见仓库 `docs/API.md`。
