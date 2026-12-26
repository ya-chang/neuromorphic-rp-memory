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
    current_turn, est_tokens, layer_name, rebuild_index, store_memory_layered, Entry,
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

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EntryView {
    pub id: String,
    pub title: String,
    pub content: String,
    pub category: String,
    pub layer: String,
    pub importance: i32,
    /// active / superseded（被新值替代，保留可查、不注入）。
    pub state: String,
    pub src_ids: Vec<i64>,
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
        let before = self.mem.memories(subject).len();
        self.mem.record_for(subject, role, text);
        let total = self.mem.memories(subject).len();
        RecordReport {
            subject: subject.to_string(),
            extracted: total.saturating_sub(before),
            total_entries: total,
            raw_messages: self.mem.raw_len(subject),
        }
    }

    /// 按预算装配注入文本 + 溯源账。budget 默认 600，钳制 200–2000。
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
    pub fn forget(&self, subject: &str, entry_id_str: &str) -> bool {
        self.mem.mutate_session(subject, |sess| {
            let before = sess.mem.len();
            sess.mem.retain(|e| entry_id(e) != entry_id_str);
            if sess.mem.len() != before {
                rebuild_index(sess, subject);
                true
            } else {
                false
            }
        })
    }

    /// 列该主体全部记忆条目（含 superseded，标明状态）。
    pub fn inspect(&self, subject: &str) -> InspectReport {
        let entries = self
            .mem
            .memories(subject)
            .iter()
            .map(|e| EntryView {
                id: entry_id(e),
                title: e.title_card(),
                content: e.c.clone(),
                category: e.cat.clone(),
                layer: layer_name(e.tau).to_string(),
                importance: e.imp,
                state: if e.is_superseded() {
                    "superseded".into()
                } else {
                    "active".into()
                },
                src_ids: e.src_ids.clone(),
            })
            .collect();
        InspectReport {
            subject: subject.to_string(),
            entries,
            summaries: self.mem.summaries(subject).len(),
            raw_messages: self.mem.raw_len(subject),
        }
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
