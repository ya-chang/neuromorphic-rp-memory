# 示例：陪伴 App 接入（多角色隔离）

场景：陪伴 App 里每个 AI 角色一个 `subject`，用户对不同角色说的话
各记各的，互不串话。经 TypeScript SDK 连本地 `xuji-http`。

## 运行

```bash
cargo run --release -p xuji-http -- --port 8787 --data-dir ./data   # 终端一
node examples/companion-app/main.mjs                                # 终端二
```

SDK 用仓库内构建产物 `sdk/typescript/dist`（npm 未发布）；若 dist 不存在，
先 `cd sdk/typescript && npm install && npm run build`。

## 看点

- `record` 写入零 Token 本地抽取；搬家后新址进注入、旧值标 superseded。
- `recall` 返回注入文本 + 溯源账，拼进对应角色的 system prompt。
- 脚本末尾做隔离断言：lin 的注入不含 su 的生日，su 的注入不含 lin 的过敏，
  串话即非零退出。
