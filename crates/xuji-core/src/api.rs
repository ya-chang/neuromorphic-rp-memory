//! 六动词 API：絮记对外的稳定接口面。
//!
//! record / recall / remember / forget / inspect / export+import。
//! 一切以 subject 为隔离根：每个动词必须显式传主体，API 层不存在
//! 跨主体读取入口（底层引擎的全局 current 指针路径不在此暴露）。

use std::path::Path;
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::memory::{
    current_turn, decay, est_tokens, layer_name, rebuild_index, store_memory_layered, Entry,
    InMemoryStore, Memory, MemoryStore, TAU_ACTIVE, TAU_CORE, TAU_EPHEMERAL, TOKEN_BUDGET,
};
use crate::store_json::JsonFileMemoryStore;

pub struct Xuji {
    mem: Memory,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RecordReport {
    pub subject: String,
    /// 本轮新抽取入库的记忆条数（本地规则，零 Token）。
    pub extracted: usize,
    pub total_entries: usize,
    pub raw_messages: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RecallLine {
    pub text: String,
    /// 本地估算 Token（仅预算裁剪口径，非 API 真实 usage）。
    pub est_tokens: usize,
    /// anchor=核心锚点标题卡 / relevant=命中展开或标题卡填充。
    pub kind: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RecallReport {
    pub subject: String,
    /// 可直接拼进 system prompt 的注入文本。
    pub injection: String,
    pub lines: Vec<RecallLine>,
    pub est_tokens: usize,
    pub budget: usize,
    pub summaries: Vec<String>,
}

/// 条目来源原文（溯源）：来源消息 id + 角色 + 原文。
/// 原文已被轮转清理时 text 为空串，id 仍保留可查。
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SourceView {
    pub id: i64,
    pub role: String,
    pub text: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EntryView {
    pub id: String,
    pub title: String,
    pub content: String,
    pub category: String,
    pub layer: String,
    pub importance: i32,
    /// active / superseded（被新值替代进历史层）/ expired（临时
    /// 状态到期进历史层）。历史层不作当前事实注入，过去式问题
    /// 带 [已过期] 标记注入。
    pub state: String,
    /// 临时状态有效期截止轮次（0=无期限）。
    #[serde(default)]
    pub valid_until: i64,
    /// 进入历史层轮次（0=仍为当前事实）。
    #[serde(default)]
    pub expired_at: i64,
    pub src_ids: Vec<i64>,
    /// 存储权重 w（LTP 强化时重置为 1）。
    #[serde(default = "one_f64")]
    pub weight: f64,
    /// 当前衰减权重 decay(tau,k,last,cur)，注入评分口径，0–1。
    #[serde(default = "one_f64")]
    pub decay_weight: f64,
    /// 强化次数 k（被重复提及/命中晋升的计数）。
    #[serde(default)]
    pub reinforcements: u32,
    /// 创建时间戳（秒）。
    #[serde(default)]
    pub created_at: i64,
    /// 最近强化轮次（消息 id 时钟）。
    #[serde(default)]
    pub last_turn: i64,
    /// 来源原文列表（与 src_ids 对应）。
    #[serde(default)]
    pub sources: Vec<SourceView>,
    /// PR-002 owner 归属：user/assistant/person:<称谓>/unknown。
    #[serde(default)]
    pub owner: String,
    /// P1 落盘 Provenance（extractor/区间/confidence/event_id）。
    #[serde(default)]
    pub provenance: Vec<crate::domain::Provenance>,
}

/// 删除范围（P1 明确化）：事实遗忘 ≠ 原始数据擦除。
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ForgetScope {
    /// 事实级遗忘：删条目/派生引用 + 墓碑，raw 原文保留可溯源。
    FactOnly,
    /// 原始擦除：另删来源 raw 消息，导出不含原文。
    EraseSource,
}

fn one_f64() -> f64 {
    1.0
}

/// CCR 原文回取结果：注入的标题卡是压缩版，这里给条目全文 +
/// 来源原文。raw 已轮转清理时 sources.text 为空并置 raw_available=false，
/// 不捏造原文。
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OriginalView {
    pub entry_id: String,
    pub content: String,
    pub title: String,
    pub state: String,
    pub owner: String,
    pub sources: Vec<SourceView>,
    pub raw_available: bool,
    pub provenance: Vec<crate::domain::Provenance>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InspectReport {
    pub subject: String,
    pub entries: Vec<EntryView>,
    pub summaries: usize,
    pub raw_messages: usize,
}

fn entry_id(e: &Entry) -> String {
    // 内容寻址 id：类别+内容+来源。forget/inspect 共用，跨重启稳定。
    let mut h: u64 = 0xcbf29ce484222325;
    for b in format!("{}|{}|{:?}", e.cat, e.c, e.src_ids).bytes() {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    format!("{h:016x}")
}

fn parse_layer(layer: &str) -> u8 {
    match layer.trim().to_ascii_lowercase().as_str() {
        "core" | "anchor" | "coreanchor" | "核心" | "锚点" | "核心锚点" => TAU_CORE,
        "ephemeral" | "temporary" | "临时" | "临时状态" => TAU_EPHEMERAL,
        _ => TAU_ACTIVE,
    }
}

impl Default for Xuji {
    fn default() -> Self {
        Self::in_memory()
    }
}

impl Xuji {
    pub fn in_memory() -> Self {
        Self {
            mem: Memory::with_store(InMemoryStore::new()),
        }
    }

    /// JSON 文件存储：<data_dir>/memory/<subject>/…（原子写，主体目录隔离）。
    pub fn with_json_dir(data_dir: impl AsRef<Path>) -> Self {
        let store: Arc<dyn MemoryStore> =
            Arc::new(JsonFileMemoryStore::new(data_dir.as_ref().to_path_buf()));
        Self {
            mem: Memory::with_store(store),
        }
    }

    pub fn with_store(store: Arc<dyn MemoryStore>) -> Self {
        Self {
            mem: Memory::with_store(store),
        }
    }

    /// 记录一轮对话文本，本地抽取事实入库（零 Token，不调 LLM）。
    pub fn record(&self, subject: &str, role: &str, text: &str) -> RecordReport {
        let (before, total, raw_messages) = self.mem.record_for_count(subject, role, text);
        RecordReport {
            subject: subject.to_string(),
            extracted: total.saturating_sub(before),
            total_entries: total,
            raw_messages,
        }
    }

    /// LLM 混合抽取（用户显式开启才调用；默认 record() 零 Token）。
    /// 规则先行入库，LLM 只提候选，经确定性裁决后走既有冲突槽位提交；
    /// LLM 失败回退规则结果，不阻塞、不丢已入库事实。
    pub fn record_llm_assisted<P: crate::extraction::LlmProvider>(
        &self,
        subject: &str,
        role: &str,
        text: &str,
        provider: P,
    ) -> (RecordReport, crate::extraction_llm::LlmStats) {
        let report = self.record(subject, role, text);
        let mut stats = crate::extraction_llm::LlmStats::default();
        // P1：绑定刚落盘的原始事件 id，Provenance 不再丢失来源。
        let event_id = self.mem.mutate_session(subject, |sess| {
            sess.raw.iter().rev().find(|m| m.c == text).map(|m| m.id)
        });
        let input = crate::extraction::ExtractionInput {
            text: text.to_string(),
            event_id,
            speaker_hint: role.to_string(),
        };
        let extractor = crate::extraction_llm::LlmExtractor { provider };
        stats.llm_calls = 1;
        let (result, latency) = crate::extraction_llm::timed_extract(&extractor, &input);
        stats.llm_latency_ms = latency;
        match result {
            Ok(cands) => {
                stats.candidates = cands.len();
                let (accepted, rejected) = crate::extraction_llm::adjudicate(cands, &input);
                stats.rejected = rejected;
                stats.accepted = accepted.len();
                if !accepted.is_empty() {
                    self.mem.mutate_session(subject, |sess| {
                        let cur = current_turn(sess);
                        for c in &accepted {
                            let (cat, content) = candidate_to_entry(c);
                            store_memory_layered(
                                sess,
                                subject,
                                &cat,
                                &content,
                                c.importance,
                                crate::memory::TAU_ACTIVE,
                                cur,
                                event_id,
                            );
                            // P1：Provenance 落盘到条目（去重命中已有
                            // 规则条目时合并来源），owner 以交叉验证
                            // 通过的 hint 为准，inspect 显示 LLM 来源。
                            if let Some(e) = sess
                                .mem
                                .iter_mut()
                                .rev()
                                .find(|e| !e.is_superseded() && e.cat == cat && e.c == content)
                            {
                                e.owner = c.owner_hint.0.clone();
                                for p in &c.provenance {
                                    if !e.prov.contains(p) {
                                        e.prov.push(p.clone());
                                    }
                                }
                                if let Some(id) = event_id {
                                    if !e.src_ids.contains(&id) {
                                        e.src_ids.push(id);
                                    }
                                }
                            }
                        }
                    });
                }
            }
            Err(_) => {
                stats.llm_failures = 1;
                stats.fell_back_to_rule = true;
            }
        }
        (report, stats)
    }

    /// 按预算装配注入文本 + 溯源账。budget 默认 600，钳制 200–2000。
    /// 返回的 injection/summaries 均经 owner 硬过滤；本接口不暴露
    /// recent_messages（原始历史未经 owner 过滤，见 MemoryContext）。
    pub fn recall(&self, subject: &str, query: &str, budget: Option<usize>) -> RecallReport {
        let budget = budget.unwrap_or(TOKEN_BUDGET);
        let ctx = self
            .mem
            .context_with_budgets_for(subject, query, budget, 200);
        let mut lines = Vec::new();
        for t in &ctx.core_anchors {
            lines.push(RecallLine {
                est_tokens: est_tokens(t),
                text: t.clone(),
                kind: "anchor".into(),
            });
        }
        for t in &ctx.relevant_memories {
            lines.push(RecallLine {
                est_tokens: est_tokens(t),
                text: t.clone(),
                kind: "relevant".into(),
            });
        }
        let est: usize = lines.iter().map(|l| l.est_tokens).sum();
        let injection = lines
            .iter()
            .map(|l| l.text.as_str())
            .collect::<Vec<_>>()
            .join("\n");
        RecallReport {
            subject: subject.to_string(),
            injection,
            lines,
            est_tokens: est,
            budget: crate::memory::clamp_token_budget(budget),
            summaries: ctx.summaries,
        }
    }

    /// 双模式 recall（headroom CacheAligner）：
    /// - Cache：只注核心锚点标题卡，(类别,内容) 确定性排序，
    ///   无 query 易变段/摘要；同记忆状态任意 query 字节一致。
    /// - Token：既有 recall() 口径不变。
    /// 返回 (报告, 前缀哈希 hex)；cache 模式哈希跨 query 应恒等，
    /// 宿主可据此验 KV-cache 前缀未被易变段污染。
    pub fn recall_with_mode(
        &self,
        subject: &str,
        query: &str,
        budget: Option<usize>,
        mode: crate::headroom::RecallMode,
    ) -> (RecallReport, String) {
        match mode {
            crate::headroom::RecallMode::Token => {
                let r = self.recall(subject, query, budget);
                let h = format!("{:016x}", crate::headroom::fnv1a64(&r.injection));
                (r, h)
            }
            crate::headroom::RecallMode::Cache => {
                let budget = crate::memory::clamp_token_budget(budget.unwrap_or(TOKEN_BUDGET));
                let report = self.inspect(subject);
                let mut anchors: Vec<&EntryView> = report
                    .entries
                    .iter()
                    .filter(|e| e.layer == "CoreAnchor" && e.state == "active")
                    .collect();
                anchors.sort_by(|a, b| {
                    (a.category.as_str(), a.content.as_str())
                        .cmp(&(b.category.as_str(), b.content.as_str()))
                });
                let mut lines = Vec::new();
                let mut used = 0usize;
                for e in anchors {
                    let t = est_tokens(&e.title);
                    if used + t > budget {
                        continue;
                    }
                    used += t;
                    lines.push(RecallLine {
                        text: e.title.clone(),
                        est_tokens: t,
                        kind: "anchor".into(),
                    });
                }
                let injection = lines
                    .iter()
                    .map(|l| l.text.as_str())
                    .collect::<Vec<_>>()
                    .join("\n");
                let h = format!("{:016x}", crate::headroom::fnv1a64(&injection));
                (
                    RecallReport {
                        subject: subject.to_string(),
                        injection,
                        lines,
                        est_tokens: used,
                        budget,
                        summaries: Vec::new(),
                    },
                    h,
                )
            }
        }
    }

    /// CCR 原文回取：按 entry_id（inspect/recall 溯源给的 id）取
    /// 条目全文与来源原文。只作用于该主体，跨主体 id 查不到
    /// （隔离不因回取开洞）。
    pub fn retrieve_original(&self, subject: &str, entry_id_str: &str) -> Option<OriginalView> {
        let report = self.inspect(subject);
        report
            .entries
            .into_iter()
            .find(|e| e.id == entry_id_str)
            .map(|e| OriginalView {
                raw_available: e.sources.iter().any(|s| !s.text.is_empty()),
                entry_id: e.id,
                content: e.content,
                title: e.title,
                state: e.state,
                owner: e.owner,
                sources: e.sources,
                provenance: e.provenance,
            })
    }

    /// SmartCrusher 冲突保留（对该主体全部条目）：同槽保当前/
    /// 异常/历史，折叠低方差重复。只给决策账，不删条目——
    /// 被折叠条目原文仍可 retrieve_original 回取。
    pub fn crush_subject(&self, subject: &str, max_lines: usize) -> crate::headroom::CrushReport {
        crate::headroom::crush_entries(&self.inspect(subject).entries, max_lines)
    }

    /// 手动钉一条记忆。layer: core/active/ephemeral（或中文名）。
    /// 返回条目 id（内容寻址，forget 用）。
    pub fn remember(&self, subject: &str, text: &str, layer: &str) -> Option<String> {
        let tau = parse_layer(layer);
        let imp = if tau == TAU_CORE { 9 } else { 7 };
        self.mem.mutate_session(subject, |sess| {
            let cur = current_turn(sess);
            store_memory_layered(sess, subject, "手动", text, imp, tau, cur, None);
        });
        self.mem
            .memories(subject)
            .iter()
            .find(|e| !e.is_superseded() && (e.c == text.trim() || text.contains(&e.c)))
            .map(entry_id)
    }

    /// 删除一条记忆（按 inspect 给出的 id）。只作用于该主体。
    /// 语义 = 事实遗忘（[`ForgetScope::FactOnly`]）：条目/摘要引用/
    /// 索引/标题卡清除 + 墓碑防复活；原始消息保留可溯源，
    /// 不是原始数据物理擦除。彻底擦除用 [`Self::forget_with_scope`]
    /// 的 [`ForgetScope::EraseSource`]。
    pub fn forget(&self, subject: &str, entry_id_str: &str) -> bool {
        self.forget_with_scope(subject, entry_id_str, ForgetScope::FactOnly)
    }

    /// 带删除范围的 forget：
    /// - FactOnly：事实级遗忘 + 召回抑制，raw 原文保留（默认）；
    /// - EraseSource：另删来源原始消息（src_ids 指向的 raw 整条，
    ///   可能含同句其他事实，调用方须知情），导出不再含原文。
    pub fn forget_with_scope(&self, subject: &str, entry_id_str: &str, scope: ForgetScope) -> bool {
        self.mem.mutate_session(subject, |sess| {
            let targets: Vec<(String, Vec<i64>)> = sess
                .mem
                .iter()
                .filter(|e| entry_id(e) == entry_id_str)
                .map(|e| (e.c.clone(), e.src_ids.clone()))
                .collect();
            if targets.is_empty() {
                return false;
            }
            let deleted: Vec<String> = targets.iter().map(|(c, _)| c.clone()).collect();
            if scope == ForgetScope::EraseSource {
                let src: Vec<i64> = targets.iter().flat_map(|(_, ids)| ids.clone()).collect();
                sess.raw.retain(|m| !src.contains(&m.id));
            }
            // 删除级联：活跃条目 + 摘要引用 + 墓碑（索引重建、标题卡随条目消失）
            sess.mem.retain(|e| entry_id(e) != entry_id_str);
            for content in &deleted {
                let core = content
                    .split('：')
                    .nth(1)
                    .unwrap_or(content)
                    .trim()
                    .trim_end_matches(['。', '！', '？'])
                    .to_string();
                if core.chars().count() >= 2 {
                    sess.sum.retain(|e| !e.c.contains(&core));
                    if !sess.deleted.contains(&core) {
                        sess.deleted.push(core);
                    }
                }
            }
            rebuild_index(sess, subject);
            true
        })
    }

    /// 列该主体全部记忆条目（含 superseded/expired，标明状态，
    /// 带权重与来源原文，供管理台检查器展示）。
    pub fn inspect(&self, subject: &str) -> InspectReport {
        self.mem.mutate_session(subject, |sess| {
            let cur = current_turn(sess);
            let entries = sess
                .mem
                .iter()
                .map(|e| {
                    let decay_weight = decay(e.tau, e.k, e.lr, cur);
                    let state = if e.is_history() {
                        e.state.as_str()
                    } else if e.tau == TAU_EPHEMERAL
                        && ((e.valid_until > 0 && cur > e.valid_until)
                            || (e.valid_until == 0 && decay_weight < 0.05))
                    {
                        // 与注入侧同口径：有效期到（旧数据衰减 <0.05）
                        // 即历史层，不作当前事实注入。
                        "expired"
                    } else {
                        "active"
                    };
                    let sources = e
                        .src_ids
                        .iter()
                        .map(|id| {
                            let raw = sess.raw.iter().find(|m| m.id == *id);
                            SourceView {
                                id: *id,
                                role: raw.map(|m| m.r.clone()).unwrap_or_default(),
                                text: raw.map(|m| m.c.clone()).unwrap_or_default(),
                            }
                        })
                        .collect();
                    EntryView {
                        id: entry_id(e),
                        title: e.title_card(),
                        content: e.c.clone(),
                        category: e.cat.clone(),
                        layer: layer_name(e.tau).to_string(),
                        importance: e.imp,
                        state: state.into(),
                        valid_until: e.valid_until,
                        expired_at: e.expired_at,
                        src_ids: e.src_ids.clone(),
                        weight: e.w,
                        decay_weight,
                        reinforcements: e.k,
                        created_at: e.ts,
                        last_turn: e.lr,
                        sources,
                        owner: crate::owner::entry_owner(e).0,
                        provenance: e.prov.clone(),
                    }
                })
                .collect();
            InspectReport {
                subject: subject.to_string(),
                entries,
                summaries: sess.sum.len(),
                raw_messages: sess.raw.len(),
            }
        })
    }

    /// PR-002：该主体全部 Fact 视图（owner + Provenance 文本区间）。
    /// 区间在来源原文中定位证据子串；定位不到则区间为 None（不捏造）。
    pub fn inspect_facts(&self, subject: &str) -> Vec<crate::domain::Fact> {
        self.mem.mutate_session(subject, |sess| {
            sess.mem
                .iter()
                .map(|e| {
                    let mut f = crate::domain::Fact::from_legacy_entry(subject, e);
                    for prov in f.provenance.iter_mut() {
                        // 已落盘的真实区间/证据（LLM）不覆盖
                        if prov.start_offset.is_some() {
                            continue;
                        }
                        if let Some(id) = prov.event_id {
                            if let Some(raw) = sess.raw.iter().find(|m| m.id == id) {
                                // 证据值部分在原文中定位（取冒号后值或全文）
                                let needle = e.c.split('：').nth(1).unwrap_or(&e.c).trim();
                                if !needle.is_empty() {
                                    if let Some(pos) = raw.c.find(needle) {
                                        let start = raw.c[..pos].chars().count() as u32;
                                        prov.start_offset = Some(start);
                                        prov.end_offset =
                                            Some(start + needle.chars().count() as u32);
                                        prov.evidence_text = needle.to_string();
                                    }
                                }
                            }
                        }
                    }
                    f
                })
                .collect()
        })
    }

    /// 导出该主体全部记忆资产（JSON 包，不含任何 API Key）。
    pub fn export(&self, subject: &str) -> Value {
        self.mem.mutate_session(subject, |sess| {
            json!({
                "format": "xuji-export",
                "version": 1,
                "subject": subject,
                "persona": sess.persona,
                "raw": sess.raw,
                "sum": sess.sum,
                "mem": sess.mem,
            })
        })
    }

    /// 导入资产包到指定主体（覆盖该主体现有记忆；主体以参数为准，
    /// 包内 subject 仅作记录，不决定落点，防串话）。
    pub fn import(&self, subject: &str, package: &Value) -> Result<usize, String> {
        if package.get("format").and_then(Value::as_str) != Some("xuji-export") {
            return Err("不是 xuji-export 资产包".into());
        }
        let raw: Vec<crate::memory::RawMessage> =
            serde_json::from_value(package.get("raw").cloned().unwrap_or(json!([])))
                .map_err(|e| e.to_string())?;
        let sum: Vec<Entry> =
            serde_json::from_value(package.get("sum").cloned().unwrap_or(json!([])))
                .map_err(|e| e.to_string())?;
        let mem: Vec<Entry> =
            serde_json::from_value(package.get("mem").cloned().unwrap_or(json!([])))
                .map_err(|e| e.to_string())?;
        let n = mem.len();
        let persona = package
            .get("persona")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        self.mem.mutate_session(subject, |sess| {
            sess.persona = persona;
            sess.raw = raw;
            sess.sum = sum;
            sess.mem = mem;
            rebuild_index(sess, subject);
        });
        Ok(n)
    }
}

/// 候选 → 条目形态（确定性）：第三方加关系前缀，AI 加 AI· 前缀。
fn candidate_to_entry(c: &crate::domain::CandidateFact) -> (String, String) {
    let text = c.memory_text.trim().to_string();
    if c.owner_hint.0 == "assistant" {
        let t = if text.starts_with("AI·") {
            text
        } else {
            format!("AI·{text}")
        };
        return ("AI自述".into(), t);
    }
    if let Some(who) = c.owner_hint.0.strip_prefix("person:") {
        if text.starts_with("关系：") {
            return ("关系".into(), text);
        }
        return ("关系".into(), format!("关系：{who}·{text}"));
    }
    let cat = match c.predicate.name.as_str() {
        "likes" => "喜好",
        "dislikes_or_allergy" => "忌口",
        "birthday" => "生日",
        "lives_in" => "地点",
        "profession" => "职业",
        "relationship" => "关系",
        "event" => "事件",
        _ => "anchor",
    };
    (cat.into(), text)
}
