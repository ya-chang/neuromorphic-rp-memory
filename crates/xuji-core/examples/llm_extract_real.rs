//! 真实 LLM 抽取实测（宿主注入 provider，curl 走免费通道）。
//! 用法: cargo run -p xuji-core --example llm_extract_real
use std::process::Command;
use xuji_core::extraction::{ExtractionError, LlmProvider};
use xuji_core::Xuji;

struct CurlProvider;
impl LlmProvider for CurlProvider {
    fn generate_structured(&self, prompt: &str) -> Result<String, ExtractionError> {
        let body = serde_json::json!({"model":"nvidia/nemotron-3.5-lightning","max_tokens":4096,
            "messages":[{"role":"user","content":prompt}]}).to_string();
        let out = Command::new("curl").args(["-s","--max-time","120",
            "https://blockrun.ai/api/v1/chat/completions",
            "-H","Content-Type: application/json","-d",&body]).output()
            .map_err(|e| ExtractionError::ProviderUnavailable(e.to_string()))?;
        let v: serde_json::Value = serde_json::from_slice(&out.stdout)
            .map_err(|e| ExtractionError::InvalidOutput(format!("{e}: {}", String::from_utf8_lossy(&out.stdout))))?;
        println!("usage: {}", v.get("usage").cloned().unwrap_or_default());
        v.pointer("/choices/0/message/content").and_then(|c| c.as_str()).map(str::to_string)
            .ok_or_else(|| ExtractionError::InvalidOutput(v.to_string()))
    }
}
fn main() {
    let x = Xuji::in_memory();
    let text = "我以前很喜欢跑步，不过去年膝盖受伤后就不怎么跑了。我妹妹倒是天天跑，她最喜欢晨跑。";
    let (rep, stats) = x.record_llm_assisted("s", "user", text, CurlProvider);
    println!("rule extracted={} stats={stats:?}", rep.extracted);
    for e in x.inspect("s").entries { println!("[{}] {} owner={}", e.state, e.content, e.owner); }
    println!("recall user: {}", x.recall("s", "我喜欢跑步吗", None).injection);
}
