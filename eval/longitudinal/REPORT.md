# 独立长对话评测集（可用版）报告

标注：**合成数据**（12 人格 / 18 题），非真实用户对话。无授权脱敏真实数据前，
不得称真实评测；数百用户数万轮规模待真实数据授权后扩。

覆盖：偏好变化、第三方归属、反讽、更正、不确定拒绝、否定、时间、事实。
指标分开统计（不看综合分掩盖归属错误）：见 harness 输出分类。

## 结果（2026-12-28）
- 絮记（零 Token 规则，注入命中口径）：**18/18**，平均注入 16 est tokens。
  首跑 15/18，抓到反讽无别放形态、职业抽取两类真漏，修复后 18/18（同集复跑，非独立集成绩）。
- Mem0：**未跑通，标注原因**。mem0ai 2.2.1 已真实安装；LLM 可走 BlockRun 免费
  OpenAI 兼容通道，但 embedder（fastembed bge-small-zh / jina-zh）模型下载源
  在本机不可达（HuggingFace 与镜像均失败），无本地嵌入模型无法 search。
  mock embedder 不算测试，未采用。harness 已备：run_mem0.py，模型可达后直接跑。
- Zep：**未跑，标注原因**。Zep Cloud 需 API Key（无账号），开源版已弃维护；
  不代注册。Letta 同理需部署服务+模型 Key，待用户提供通道后同题跑。

## 复现
- 数据集：gen_dataset.py → dataset.json
- 絮记：cargo run -p xuji-core --example eval_longitudinal
- Mem0：python3 eval/longitudinal/run_mem0.py（需 mem0ai+fastembed+模型下载）

## 更新（2026-12-31）：Mem0 已跑通，Zep 仍未跑
- 絮记同集复跑仍 **18/18**，平均注入 29 est tokens（未解决清单层/
  partial 落地后），全集 <2s、0 次 LLM 调用。
- Mem0 2.2.1 真跑通（fastembed bge-small-zh 真嵌入 + free.ai 免费
  LLM，23 次调用含限流重试，276s）：严格子串口径 **5/18**，
  人工语义复判 **16/18**（11 个 miss 是英文叙事记忆对中文子串/
  旧值 forbid 的口径误杀，真 miss 是反讽与一例更正检索为空）。
  口径偏向与逐题证据见 `eval/REPORT-2026-12-31-mem0-zep.md`。
- Zep：仍未跑（无 API Key、无 docker，不代注册）；
  harness `run_zep.py` 已备，无 key 明确报错退出。
