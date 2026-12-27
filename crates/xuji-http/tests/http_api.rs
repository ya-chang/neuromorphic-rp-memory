//! 真实 socket 往返测试：起真服务、发真 HTTP，不 mock。

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::Arc;

use serde_json::{json, Value};
use xuji_core::Xuji;
use xuji_http::{serve, ServerConfig};

fn start(token: Option<String>) -> SocketAddr {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let addr = listener.local_addr().unwrap();
    std::thread::spawn(move || {
        serve(
            listener,
            Arc::new(Xuji::in_memory()),
            ServerConfig { token },
        );
    });
    addr
}

fn req(
    addr: SocketAddr,
    method: &str,
    path: &str,
    body: Option<&Value>,
    token: Option<&str>,
) -> (u16, Value) {
    let payload = body.map(|b| b.to_string()).unwrap_or_default();
    let mut head = format!(
        "{method} {path} HTTP/1.1\r\nHost: {addr}\r\nContent-Type: application/json\r\nContent-Length: {}\r\n",
        payload.len()
    );
    if let Some(t) = token {
        head += &format!("Authorization: Bearer {t}\r\n");
    }
    head += "Connection: close\r\n\r\n";
    let mut s = TcpStream::connect(addr).unwrap();
    s.write_all(head.as_bytes()).unwrap();
    s.write_all(payload.as_bytes()).unwrap();
    let mut raw = String::new();
    s.read_to_string(&mut raw).unwrap();
    let status: u16 = raw
        .split_whitespace()
        .nth(1)
        .and_then(|c| c.parse().ok())
        .unwrap_or(0);
    let json_part = raw.split("\r\n\r\n").nth(1).unwrap_or("{}");
    (status, serde_json::from_str(json_part).unwrap_or(json!({})))
}

#[test]
fn six_verbs_over_http_with_isolation_and_conflict() {
    let addr = start(None);

    let (st, v) = req(addr, "GET", "/healthz", None, None);
    assert_eq!(st, 200);
    assert_eq!(v["ok"], true);

    // record：A 主体写入生日与旧址
    let (st, v) = req(
        addr,
        "POST",
        "/v1/record",
        Some(&json!({
            "subject": "lin", "role": "user",
            "text": "我生日是3月14日，我住在临江市滨江路12号"
        })),
        None,
    );
    assert_eq!(st, 200, "{v}");
    assert!(v["total_entries"].as_u64().unwrap() >= 1);

    // 冲突：搬家改址，旧值应 superseded
    let (st, _) = req(
        addr,
        "POST",
        "/v1/record",
        Some(&json!({
            "subject": "lin", "role": "user",
            "text": "我搬家了，现在住在海州市中山路88号"
        })),
        None,
    );
    assert_eq!(st, 200);

    // recall：注入含新址、不超 600
    let (st, v) = req(
        addr,
        "POST",
        "/v1/recall",
        Some(&json!({
            "subject": "lin", "query": "我生日是哪天，我住在哪里"
        })),
        None,
    );
    assert_eq!(st, 200, "{v}");
    assert!(v["est_tokens"].as_u64().unwrap() <= 600, "{v}");
    // 锚点以标题卡注入（截断到城市级），全文在 inspect 里核
    assert!(v["injection"].as_str().unwrap().contains("中山路"), "{v}");
    assert!(!v["injection"].as_str().unwrap().contains("滨江路"), "{v}");

    // 隔离：B 主体查不到 A 的事
    let (st, v) = req(
        addr,
        "POST",
        "/v1/recall",
        Some(&json!({
            "subject": "shen", "query": "生日 住在哪里"
        })),
        None,
    );
    assert_eq!(st, 200);
    assert!(!v["injection"].as_str().unwrap().contains("3月14"), "{v}");
    let (st, v) = req(addr, "GET", "/v1/inspect?subject=shen", None, None);
    assert_eq!(st, 200);
    assert_eq!(v["entries"].as_array().unwrap().len(), 0, "{v}");

    // inspect：旧址 superseded 可见
    let (st, v) = req(addr, "GET", "/v1/inspect?subject=lin", None, None);
    assert_eq!(st, 200);
    let entries = v["entries"].as_array().unwrap();
    assert!(
        entries.iter().any(|e| e["state"] == "active"
            && e["content"].as_str().unwrap().contains("海州市中山路88号")),
        "{v}"
    );
    assert!(
        entries.iter().any(
            |e| e["state"] == "superseded" && e["content"].as_str().unwrap().contains("滨江路")
        ),
        "{v}"
    );

    // remember + forget
    let (st, v) = req(
        addr,
        "POST",
        "/v1/remember",
        Some(&json!({
            "subject": "lin", "text": "每周五晚上和妈妈视频", "layer": "core"
        })),
        None,
    );
    assert_eq!(st, 200, "{v}");
    let id = v["entry_id"].as_str().unwrap().to_string();
    // 跨主体 forget 不得生效
    let (st, v) = req(
        addr,
        "POST",
        "/v1/forget",
        Some(&json!({
            "subject": "shen", "entry_id": id
        })),
        None,
    );
    assert_eq!(st, 200);
    assert_eq!(v["forgotten"], false);
    let (st, v) = req(
        addr,
        "POST",
        "/v1/forget",
        Some(&json!({
            "subject": "lin", "entry_id": id
        })),
        None,
    );
    assert_eq!(st, 200);
    assert_eq!(v["forgotten"], true);

    // export → import 到新主体，落点以参数为准
    let (st, pkg) = req(
        addr,
        "POST",
        "/v1/export",
        Some(&json!({"subject": "lin"})),
        None,
    );
    assert_eq!(st, 200);
    assert_eq!(pkg["format"], "xuji-export");
    let (st, v) = req(
        addr,
        "POST",
        "/v1/import",
        Some(&json!({
            "subject": "copy", "package": pkg
        })),
        None,
    );
    assert_eq!(st, 200, "{v}");
    assert!(v["imported_entries"].as_u64().unwrap() >= 1);
    let (st, v) = req(addr, "GET", "/v1/inspect?subject=copy", None, None);
    assert_eq!(st, 200);
    assert!(!v["entries"].as_array().unwrap().is_empty());
}

fn req_raw(addr: SocketAddr, path: &str) -> (u16, String, String) {
    let mut s = TcpStream::connect(addr).unwrap();
    write!(
        s,
        "GET {path} HTTP/1.1\r\nHost: {addr}\r\nConnection: close\r\n\r\n"
    )
    .unwrap();
    let mut raw = String::new();
    s.read_to_string(&mut raw).unwrap();
    let status: u16 = raw
        .split_whitespace()
        .nth(1)
        .and_then(|c| c.parse().ok())
        .unwrap_or(0);
    let (head, body) = raw.split_once("\r\n\r\n").unwrap_or(("", ""));
    (status, head.to_string(), body.to_string())
}

#[test]
fn inspector_page_and_inspect_fields() {
    // M2 管理台：页面嵌入二进制，数据走 API 同令牌鉴权。
    let addr = start(Some("secret-token".into()));
    for path in ["/", "/inspector"] {
        let (st, head, body) = req_raw(addr, path);
        assert_eq!(st, 200, "{path}");
        assert!(head.contains("text/html"), "{head}");
        assert!(body.contains("记忆检查器"), "{path} 页面内容");
        assert!(body.contains("/v1/inspect"), "页面须真连 API");
        assert!(!body.contains("<select"), "无原生 select");
    }
    // inspect 新字段：权重/衰减/来源原文（管理台依赖）
    let (st, _) = req(
        addr,
        "POST",
        "/v1/record",
        Some(&json!({
            "subject": "lin", "role": "user",
            "text": "我搬家了，现在住在江城市解放路12号"
        })),
        Some("secret-token"),
    );
    assert_eq!(st, 200);
    let (st, v) = req(
        addr,
        "GET",
        "/v1/inspect?subject=lin",
        None,
        Some("secret-token"),
    );
    assert_eq!(st, 200);
    let e = v["entries"]
        .as_array()
        .unwrap()
        .iter()
        .find(|e| e["content"].as_str().unwrap().contains("江城市解放路12号"))
        .expect("完整地址条目");
    assert!(e["weight"].as_f64().unwrap() > 0.0, "{e}");
    assert!(e["decay_weight"].as_f64().unwrap() > 0.0, "{e}");
    assert!(e["reinforcements"].is_number(), "{e}");
    assert!(
        e["sources"].as_array().unwrap().iter().any(|s| {
            s["text"].as_str().unwrap().contains("江城市解放路12号") && s["role"] == "user"
        }),
        "来源原文: {e}"
    );
}

#[test]
fn errors_and_token() {
    let addr = start(Some("secret-token".into()));

    // 无令牌 401（health 除外）
    let (st, v) = req(
        addr,
        "POST",
        "/v1/record",
        Some(&json!({
            "subject": "a", "role": "user", "text": "你好"
        })),
        None,
    );
    assert_eq!(st, 401);
    assert_eq!(v["error"]["code"], "unauthorized");
    let (st, _) = req(addr, "GET", "/healthz", None, None);
    assert_eq!(st, 200);

    // 错令牌 401，对令牌 200
    let (st, _) = req(addr, "GET", "/v1/inspect?subject=a", None, Some("wrong"));
    assert_eq!(st, 401);
    let (st, _) = req(
        addr,
        "GET",
        "/v1/inspect?subject=a",
        None,
        Some("secret-token"),
    );
    assert_eq!(st, 200);

    // 缺字段 / 未知路由 / 方法不对
    let (st, v) = req(
        addr,
        "POST",
        "/v1/record",
        Some(&json!({"subject": "a"})),
        Some("secret-token"),
    );
    assert_eq!(st, 400);
    assert_eq!(v["error"]["code"], "missing_field");
    let (st, v) = req(
        addr,
        "POST",
        "/v1/nope",
        Some(&json!({})),
        Some("secret-token"),
    );
    assert_eq!(st, 404);
    assert_eq!(v["error"]["code"], "not_found");
    let (st, v) = req(addr, "GET", "/v1/record", None, Some("secret-token"));
    assert_eq!(st, 405);
    assert_eq!(v["error"]["code"], "method_not_allowed");

    // 非回环无令牌拒绝绑定
    assert!(xuji_http::check_bind("0.0.0.0".parse().unwrap(), &None).is_err());
    assert!(xuji_http::check_bind("0.0.0.0".parse().unwrap(), &Some("t".into())).is_ok());
    assert!(xuji_http::check_bind("127.0.0.1".parse().unwrap(), &None).is_ok());
}
