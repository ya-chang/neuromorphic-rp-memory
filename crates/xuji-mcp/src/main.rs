//! 絮记 MCP server：stdio JSON-RPC，六工具对应六动词。
//!
//! 用法：xuji-mcp [--data-dir <目录>]（缺省内存存储，进程退出即失；
//! 给目录则 JSON 落盘）。Agent 侧配置示例见 README。

use std::io::{BufRead, Write};

use serde_json::{json, Value};
use xuji_core::Xuji;

fn tools() -> Value {
    let subj = json!({"type":"string","description":"主体 id（角色/Agent），隔离根，必填"});
    json!([
        {"name":"xuji_record","description":"记录一轮对话文本，本地零 Token 抽取事实入库",
         "inputSchema":{"type":"object","properties":{"subject":subj,"role":{"type":"string","description":"user/assistant"},"text":{"type":"string"}},"required":["subject","role","text"]}},
        {"name":"xuji_recall","description":"按预算（默认600 Token）装配注入文本并返回溯源账；match_status 明示命中/部分命中/未找到（partial/no_match 时 injection 首行声明未命中部分，常驻背景不构成答案，不要据注入条数推断）；unresolved 为未解决清单层（未闭环约定/计划/待办+未命中子问题，清单项不是已确认事实）；recalled_originals 为标题/摘要命中路由回取的原文块（问具体细节时以原文为准，未命中为 null）",
         "inputSchema":{"type":"object","properties":{"subject":subj,"query":{"type":"string"},"budget":{"type":"integer","description":"200-2000，默认600"}},"required":["subject","query"]}},
        {"name":"xuji_remember","description":"手动钉一条记忆（layer: core/active/ephemeral）",
         "inputSchema":{"type":"object","properties":{"subject":subj,"text":{"type":"string"},"layer":{"type":"string"}},"required":["subject","text"]}},
        {"name":"xuji_forget","description":"按条目 id 删除一条记忆（只作用于该主体）",
         "inputSchema":{"type":"object","properties":{"subject":subj,"entry_id":{"type":"string"}},"required":["subject","entry_id"]}},
        {"name":"xuji_inspect","description":"列该主体全部记忆条目（含已被替代的旧值）",
         "inputSchema":{"type":"object","properties":{"subject":subj},"required":["subject"]}},
        {"name":"xuji_export","description":"导出该主体记忆资产包（JSON，不含密钥）",
         "inputSchema":{"type":"object","properties":{"subject":subj},"required":["subject"]}}
    ])
}

fn call(xuji: &Xuji, name: &str, args: &Value) -> Result<Value, String> {
    let s = |k: &str| {
        args.get(k)
            .and_then(Value::as_str)
            .map(str::to_string)
            .ok_or_else(|| format!("缺少参数 {k}"))
    };
    let subject = s("subject")?;
    let v = match name {
        "xuji_record" => serde_json::to_value(xuji.record(&subject, &s("role")?, &s("text")?)),
        "xuji_recall" => serde_json::to_value(xuji.recall(
            &subject,
            &s("query")?,
            args.get("budget").and_then(Value::as_u64).map(|n| n as usize),
        )),
        "xuji_remember" => Ok(json!({"entry_id": xuji.remember(
            &subject,
            &s("text")?,
            args.get("layer").and_then(Value::as_str).unwrap_or("active"),
        )})),
        "xuji_forget" => Ok(json!({"forgotten": xuji.forget(&subject, &s("entry_id")?)})),
        "xuji_inspect" => serde_json::to_value(xuji.inspect(&subject)),
        "xuji_export" => Ok(xuji.export(&subject)),
        other => return Err(format!("未知工具 {other}")),
    };
    v.map_err(|e| e.to_string())
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data_dir = args
        .windows(2)
        .find(|w| w[0] == "--data-dir")
        .map(|w| w[1].clone());
    let xuji = match &data_dir {
        Some(dir) => Xuji::with_json_dir(dir),
        None => Xuji::in_memory(),
    };

    let stdin = std::io::stdin();
    let mut stdout = std::io::stdout().lock();
    for line in stdin.lock().lines() {
        let Ok(line) = line else { break };
        if line.trim().is_empty() {
            continue;
        }
        let Ok(req) = serde_json::from_str::<Value>(&line) else {
            continue;
        };
        let id = req.get("id").cloned();
        let method = req.get("method").and_then(Value::as_str).unwrap_or("");
        let result: Result<Value, (i64, String)> = match method {
            "initialize" => Ok(json!({
                "protocolVersion": req.pointer("/params/protocolVersion")
                    .and_then(Value::as_str).unwrap_or("2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "xuji-mcp", "version": env!("CARGO_PKG_VERSION")}
            })),
            "tools/list" => Ok(json!({"tools": tools()})),
            "tools/call" => {
                let name = req.pointer("/params/name").and_then(Value::as_str).unwrap_or("");
                let arguments = req.pointer("/params/arguments").cloned().unwrap_or(json!({}));
                match call(&xuji, name, &arguments) {
                    Ok(v) => Ok(json!({
                        "content": [{"type":"text","text": v.to_string()}],
                        "structuredContent": v,
                        "isError": false
                    })),
                    Err(e) => Ok(json!({
                        "content": [{"type":"text","text": e}],
                        "isError": true
                    })),
                }
            }
            "ping" => Ok(json!({})),
            _ if id.is_none() => continue, // 通知（如 notifications/initialized）不回
            other => Err((-32601, format!("未知方法 {other}"))),
        };
        let Some(id) = id else { continue };
        let resp = match result {
            Ok(r) => json!({"jsonrpc":"2.0","id":id,"result":r}),
            Err((code, msg)) => {
                json!({"jsonrpc":"2.0","id":id,"error":{"code":code,"message":msg}})
            }
        };
        let _ = writeln!(stdout, "{resp}");
        let _ = stdout.flush();
    }
}
