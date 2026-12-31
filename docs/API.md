# 絮记 HTTP API

本地服务 `xuji-http` 把六动词暴露为 REST 路由，JSON 进出。
TypeScript SDK（`sdk/typescript`，包名 `xuji-memory`）与 Python SDK
（`sdk/python`，导入名 `xuji_memory`，零依赖）封装同一接口。

## 启动

```bash
cargo run --release -p xuji-http -- --port 8787 --data-dir ./data
```

| 参数 | 缺省 | 说明 |
|---|---|---|
| `--host` | `127.0.0.1` | 绑定地址。非回环地址必须带令牌，否则拒绝启动 |
| `--port` | `8787` | 端口 |
| `--data-dir` | 无（内存存储） | JSON 落盘目录（主体目录隔离、原子写） |
| `--token` | 自动生成 | 访问令牌；也可用环境变量 `XUJI_TOKEN`。未给时自动生成随机令牌并打印到启动日志 |
| `--no-token` | 关 | 显式关闭令牌（仅限回环绑定，本机可信开发用） |

令牌经 `Authorization: Bearer <令牌>` 或 `X-Xuji-Token: <令牌>` 校验；
`/healthz` 不需令牌。回环绑定同样要令牌（防本机其他进程/恶意网页
直连读写记忆）：未给令牌时启动自动生成并打印，SDK 传 `token`、
管理台在页面填。默认只绑回环是刻意的安全默认：记忆数据不出机器，
要暴露到局域网必须显式加令牌。另有 Host/Origin 校验防 DNS
rebinding 与跨站 CSRF（Host 须为回环主机名或绑定地址，跨站
Origin 直接 403），及请求行/头长、读超时、并发连接数上限。

## 路由

| 方法与路径 | 请求体 / 参数 | 响应 |
|---|---|---|
| `GET /` 或 `GET /inspector` | — | 管理台单文件页（HTML，嵌入二进制；数据经下方 API 读取，同令牌鉴权） |
| `GET /healthz` | — | `{ok, service, version}` |
| `POST /v1/record` | `{subject, role, text}` | `{subject, extracted, total_entries, raw_messages}` |
| `POST /v1/recall` | `{subject, query, budget?}` | `{subject, injection, lines[], est_tokens, budget, summaries[], match_status, matched_lines, notice, unresolved[]}` |
| `POST /v1/remember` | `{subject, text, layer?}` | `{subject, entry_id}` |
| `POST /v1/forget` | `{subject, entry_id}` | `{subject, forgotten}`（事实遗忘 FactOnly：raw 原文保留；原始擦除走 Rust API `forget_with_scope(EraseSource)`） |
| `GET /v1/inspect?subject=` | 查询参数 | `{subject, entries[], summaries, raw_messages}` |
| `POST /v1/export` | `{subject}` | 资产包 `{format:"xuji-export", version, subject, …}` |
| `POST /v1/import` | `{subject, package}` | `{subject, imported_entries}` |

字段说明：

- `subject`：主体 id（角色/Agent），隔离根，必填，≤128 字。跨主体读取无入口。
- `role`：`user` / `assistant` 等，必填非空。
- `text` / `query`：≤100,000 字。
- `budget`：注入 Token 预算，默认 600，钳制 200–2000。`est_tokens` 为本地估算口径，
  不是任何 LLM API 的真实 usage。
- `layer`：`core` / `active`（缺省）/ `ephemeral`，中文名亦可。
- `entries[]`：`{id, title, content, category, layer, importance, state, src_ids,
  weight, decay_weight, reinforcements, created_at, last_turn, sources[]}`；
  `state` 为 `active` / `superseded`（旧值被新值替代，保留可查、不注入）/
  `expired`（临时状态衰减权重 <0.05，不再注入、保留可查）；
  `weight` 为存储权重 w，`decay_weight` 为当前衰减权重（0–1，注入评分口径），
  `reinforcements` 为强化次数 k，`sources[]` 为来源原文
  `{id, role, text}`（原文已轮转清理时 text 为空串）。新字段均为
  向后兼容新增，旧客户端忽略即可。
- `import` 覆盖目标主体现有记忆；落点以 `subject` 参数为准，包内 subject 不决定落点。
- HTTP `record` 恒为零 Token 规则抽取。LLM 混合抽取只在 Rust 核
  `record_configured`（用户自选默认关、宿主注入自备模型 provider，
  Key 不进本服务/不进导出包）；HTTP 不开 LLM 入口，避免把用户
  Key 暴露给本地服务进程。
- `recall` 的 `injection`/`summaries` 均经 owner 硬过滤（第三方事实默认
  不注入）；本 API 不返回原始对话历史。
- `match_status` 是诚实边界：`matched` 注入中有与问题明确同话题的
  内容；`partial` 多子问题部分命中，未命中子问题列入 `unresolved`
  （kind=`unanswered_query`）且 `notice` 明示；`no_match` 记忆类问题
  但无明确相关内容——常驻锚点/标题卡是背景层、不构成答案，
  `injection` 首行带未找到声明、`notice` 同文，宿主/模型应明说
  没找到而非据背景推断；`unknown` 指代含糊无法判定；
  `not_applicable` 非记忆类输入。`matched_lines` 是明确相关条数，
  `lines` 总条数永远不是命中证据。
- `unresolved[]` 是未解决清单层：未闭环的约定/承诺/计划/待办/提醒
  （kind=`commitment`/`plan`/`pending`/`reminder`，由活跃条目与
  原始对话确定性派生，后续明确完成/取消即移出）+ 本次未命中
  子问题。清单项不是已确认事实（计划≠已发生）；`no_match`/
  `partial`/`unknown` 时以 `[未解决] …` 行注入（lines kind=
  `unresolved`，预算内优先于常驻背景），`matched` 时只在字段呈现。Rust 引擎 `MemoryContext` 的
  `recent_messages` 是未经 owner 过滤的逐字原始历史，宿主勿当安全记忆直拼。

## 错误

非 2xx 响应体统一为 `{"error": {"code": "...", "message": "..."}}`：

| HTTP | code | 情形 |
|---|---|---|
| 400 | `invalid_json` / `missing_field` / `invalid_field` / `bad_request` | 请求体或字段不合法 |
| 400 | `unsupported_transfer_encoding` | chunked 上传（请用 Content-Length） |
| 401 | `unauthorized` | 令牌缺失或不正确 |
| 404 | `not_found` | 未知路由 |
| 405 | `method_not_allowed` | 方法不对 |
| 413 | `payload_too_large` | 请求体超过 64MB |
| 422 | `remember_failed` / `import_failed` | 记忆未入库 / 资产包不合法 |

## 实现边界（如实标注）

零新依赖的 std 实现：HTTP/1.1 子集，Content-Length 请求体、
`Connection: close` 响应，每连接一线程。不支持 chunked 上传、keep-alive、
TLS 与压缩——定位是本机/局域网本地服务；要上公网请置于反向代理之后。

## 已知限制

- 第三方指代粗糙：查询含「他/她」即放行第三方事实，多名第三方并存时
  可能同时展开多人的事实；长期由查询实体解析解决。
- `EraseSource` 只擦除来源原文整条，同源其他派生事实仍保留（失去
  原始来源），不级联删除；需逐条 `forget`。
- `subject` 经 HTTP 先 trim（` lin` 与 `lin` 同一主体；Rust API 不
  trim，是两个主体）。JSON 落盘时主体 id 含 `/`、`\`、`:`、控制
  字符或超 128 字节不落盘（操作在临时副本执行、接口不报错，重启
  即失），宿主须自行校验 id。落盘目录名经单射编码（大写/中文等编
  为 `~u<hex>`），防大小写不敏感文件系统上 `lin`/`Lin` 撞目录串
  主体；纯 `[a-z0-9_-]` id 目录名不变，旧原样目录自动回退读迁移。
