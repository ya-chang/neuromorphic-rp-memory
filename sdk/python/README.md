# 絮记 Xuji Python SDK

本地文本记忆引擎 [絮记 Xuji](https://github.com/yac0v0/xuji) 的
Python SDK：封装本地 `xuji-http` 服务的六动词 REST API，
**零运行时依赖**（标准库 `urllib`，Python >= 3.9），与
TypeScript SDK（`sdk/typescript`）同接口同语义。

## 安装

尚未发布 PyPI。从仓库安装：

```bash
pip install ./sdk/python
# 或免安装直接用源码：
PYTHONPATH=sdk/python/src python3 your_app.py
```

## 用法

先起服务（默认只绑回环、内存存储）：

```bash
cargo run --release -p xuji-http -- --port 8787 --data-dir ./data
```

```python
from xuji_memory import XujiClient

xuji = XujiClient(base_url="http://127.0.0.1:8787")  # token=... 绑非回环时必填
xuji.record("lin", "user", "我生日是3月14日")
r = xuji.recall("lin", "我生日是哪天")
print(r["injection"])       # 拼进 system prompt（经 owner 硬过滤）
print(r["match_status"])    # matched / partial / no_match / unknown / not_applicable
print(r["unresolved"])      # 未解决清单层（约定/计划/待办+未命中子问题，非已确认事实）
```

六动词：`record` / `recall` / `remember`（返回条目 id）/
`forget`（返回 bool）/ `inspect` / `export` + `import_package`
（别名 `import_`；`import` 是 Python 关键字）。错误统一抛
`XujiError(status, code, message)`，网络失败 status=0。

边界：`recall` 的 injection/summaries 经 owner 硬过滤；SDK 不返回
原始对话历史，宿主自备历史未经 owner 过滤、勿当安全记忆直拼。
`lines` 条数永远不是命中证据，看 `match_status`/`matched_lines`。

## 自检

```bash
# 单元测试（假传输层，只测组装/错误映射）
python3 -m unittest discover -s sdk/python/tests
# 真实往返（先起 xuji-http 服务）
python3 sdk/python/examples/quickstart.py
```
