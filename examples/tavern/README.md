# 示例：酒馆生态接入（角色卡 + 记忆注入）

场景：SillyTavern 类前端里，角色卡定义 persona，絮记负责长期记忆。
每轮发言后 `record`，组 prompt 前 `recall` 拿注入段拼在角色卡段之后，
再发给你的模型。记忆段预算封顶 600 Token，长聊不涨。

## 运行

```bash
cargo run --release -p xuji-http -- --port 8787 --data-dir ./data   # 终端一
node examples/tavern/main.mjs                                       # 终端二
```

SDK 用仓库内构建产物 `sdk/typescript/dist`（npm 未发布）；若 dist 不存在，
先 `cd sdk/typescript && npm install && npm run build`。

## 看点

- subject 用角色 id（`lin-wanzhou`），换角色即换记忆，天然隔离。
- 注入段含生日/现住/偏好，旧值不出现；`lines` 溯源账可查每行来源。
- 不需要向量库、不需要 embedding 服务，本地一个进程搞定。
