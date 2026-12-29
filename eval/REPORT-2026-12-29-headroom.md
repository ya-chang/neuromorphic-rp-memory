# headroom 思路落絮记（2026-12-29）

来源：headroomlabs-ai/headroom 学习轮五项。社会实践实测（真
record/recall/inspect，mock 不算），本地提交未推仓。

## 落地
1. CCR 原文回取：`Xuji::retrieve_original(subject, entry_id)`，
   条目全文+来源原文+Provenance；raw 轮转后 raw_available=false
   不捏造；跨主体 id 查不到，隔离不开洞。
2. cache/token 双模式：`recall_with_mode`。Cache 只注核心锚点
   标题卡确定性排序、无易变段，返回前缀哈希；Token 既有口径不变。
3. SmartCrusher 冲突保留：`crush_subject/crush_entries`，同槽保
   当前/异常（否定/数字不同）/历史，折叠低方差重复，只给决策账
   不删条目，折叠项原文可 CCR 回取。
4. 失败挖规则：`mine_failure_rules` 确定性分类（注入缺失/过期
   答当前/反转/冲突中间档/模型选择），候选恒 pending_review
   永不自动生效。
5. 计量 holdout：`metering_report` hash 确定性分流，对照组 <30
   只标 estimated，够量 measured+95% CI，节省账明示。

## 实测（examples/headroom_demo 真跑）
- entries=6；CCR content=设定：小明，raw_available=true，
  来源原文完整；跨主体回取 none=true。
- cache 前缀哈希两 query 恒等 ba31a533ac27ee35。
- token 注入 46/600。
- crush kept=6 folded=0（该样本同槽仅当前+历史，无低方差重复；
  折叠路径由集成测试同槽四值场景覆盖：folded>=1、异常保留）。
- 规则候选 expired_as_current，pending_review。
- metering：120 样本 treatment=107 holdout=13，命中 1.000，
  label=estimated（对照组不足 30 不冒充 measured），
  平均节省 3954 token（基线 4000 为演示口径，非真实账单）。

## 测试
cargo test --workspace 全过（119 项，含新增 tests/headroom.rs 5 项）。

## 边界
不引入小模型压缩/遥测；双模式不改 recall() 默认口径；
crush 不删数据；规则候选不自动改抽取；计量节省为估算口径，
真实缓存命中仍需宿主 API usage 验证。
