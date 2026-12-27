# 絮记评测 harness

口径：一百万条中文对话消息（10 主体 × 10 万条），不是 100 万 Token。
消息为合成生成（固定种子，可复现），LLM 答题为真实 API 调用，两者分开标注。
mock/模拟不算测试。

## 复现

```bash
# 阶段 1+2：写入 + 召回（本地，零 Token）
cargo run --release --example eval_million -p xuji-core -- 10 100000 eval/out
# 产出 eval/out/report.json（写入耗时/条目/存储体积、召回命中/隔离/预算）
#      eval/out/questions.json（280 题 + 每题注入文本全文）

# 阶段 3：真实 LLM 答题（串行控速、模型轮换、断点续跑）
python3 eval/llm_answer.py --interval 2
# 产出 eval/out/answers.jsonl（每题原始记录：注入全文/模型/通道/usage/回答/判定）

# 真实形态主基线（发布口径）：10 主体 × 10 万条 = 100 万条口语形态对话
cargo run --release --example eval_realchat -p xuji-core -- 10 100000 eval/out-realchat-1m
# 答题优先免费通道（中转 403 不硬试，探针 1 次失败即全免费）
python3 eval/llm_answer_free.py --channel ovh-free --interval 4 \
  --questions eval/out-realchat-1m/questions.json --answers eval/out-realchat-1m/answers.jsonl
# 报告 eval/REPORT-2026-12-27-realchat-1m.md，证据 eval/results/2026-12-27-realchat-1m/
```

## 数据生成

`crates/xuji-core/examples/eval_million.rs` 内置生成器：种子
`0x5eed_2026_1226 + 主体编号 × 7919`（LCG），日常闲聊模板填充 +
埋点事实按进度插入（事实/偏好/约定/改主意冲突/搬家/临时状态过期/
AI 自述），每主体 28 题（事实/冲突/约定/过期/AI自述/隔离探针）。
埋点值按主体编号唯一化，隔离泄漏可程序判定。

## 判定

- 注入命中：recall 注入文本含答案要素且不含禁止项（旧值/邻主体值）。
- LLM 答对：回答含期望要素（过期类任一可接受表述）且不含禁止项。
- 隔离泄漏：隔离探针注入含邻主体唯一值的次数，必须为 0。
- 注入 Token 为本地估算（中文约 1 字 1 Token），只作预算口径；
  LLM usage 为 API 原始字段，逐题落盘。
