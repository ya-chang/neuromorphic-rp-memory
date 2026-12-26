//! MCP 真协议往返：子进程 stdio 发 initialize/tools/list/tools/call。

use std::io::{BufRead, BufReader, Write};
use std::process::{Child, Command, Stdio};

use serde_json::{json, Value};

fn spawn() -> Child {
    Command::new(env!("CARGO_BIN_EXE_xuji-mcp"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .expect("spawn xuji-mcp")
}

#[test]
fn mcp_roundtrip() {
    let mut child = spawn();
    let mut stdin = child.stdin.take().unwrap();
    let mut stdout = BufReader::new(child.stdout.take().unwrap());
    // 通知（无 id）不应有响应行，后续 rpc 读到的第一行必须是自己的响应
    writeln!(stdin, "{}", json!({"jsonrpc":"2.0","method":"notifications/initialized"})).unwrap();
    stdin.flush().unwrap();
    let mut rpc = |req: Value| -> Value {
        writeln!(stdin, "{req}").unwrap();
        stdin.flush().unwrap();
        let mut line = String::new();
        stdout.read_line(&mut line).unwrap();
        serde_json::from_str(&line).unwrap_or_else(|_| panic!("非 JSON 响应: {line}"))
    };

    let init = rpc(json!({"jsonrpc":"2.0","id":1,"method":"initialize",
        "params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"test","version":"0"}}}));
    assert_eq!(init.pointer("/result/serverInfo/name").and_then(Value::as_str), Some("xuji-mcp"));

    let list = rpc(json!({"jsonrpc":"2.0","id":2,"method":"tools/list"}));
    let tools = list.pointer("/result/tools").and_then(Value::as_array).unwrap();
    assert_eq!(tools.len(), 6, "六工具: {tools:?}");

    let rec = rpc(json!({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{
        "name":"xuji_record","arguments":{"subject":"lin","role":"user","text":"我生日是3月14日"}}}));
    assert_eq!(rec.pointer("/result/isError").and_then(Value::as_bool), Some(false), "{rec}");

    let call = rpc(json!({"jsonrpc":"2.0","id":4,"method":"tools/call","params":{
        "name":"xuji_recall","arguments":{"subject":"lin","query":"还记得我生日吗"}}}));
    let text = call.pointer("/result/content/0/text").and_then(Value::as_str).unwrap_or("");
    assert!(text.contains("3月14"), "召回应含生日: {text}");

    // 隔离：另一主体召不到
    let other = rpc(json!({"jsonrpc":"2.0","id":5,"method":"tools/call","params":{
        "name":"xuji_recall","arguments":{"subject":"shen","query":"还记得我生日吗"}}}));
    let text2 = other.pointer("/result/content/0/text").and_then(Value::as_str).unwrap_or("");
    assert!(!text2.contains("3月14"), "跨主体泄漏: {text2}");

    drop(stdin);
    let _ = child.wait();
}
