//! 真实 socket 往返测试：起真服务、发真 HTTP，不 mock。

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::Arc;

use serde_json::{json, Value};
use std::time::Duration;
use xuji_core::Xuji;

use xuji_http::{generate_token, serve, ServerConfig};

fn start(token: Option<String>) -> SocketAddr {
    start_cfg(ServerConfig {
        token,
        ..ServerConfig::default()
    })
}

fn start_cfg(config: ServerConfig) -> SocketAddr {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let addr = listener.local_addr().unwrap();
    std::thread::spawn(move || {
        serve(listener, Arc::new(Xuji::in_memory()), config);
    });
    addr
}

/// 原始请求（可自定义 Host/Origin 等头），返回状态码
fn req_headers(addr: SocketAddr, raw: &str) -> u16 {
    let mut s = TcpStream::connect(addr).unwrap();
    s.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    s.write_all(raw.as_bytes()).unwrap();
    let mut out = String::new();
    let _ = s.read_to_string(&mut out);
    out.split_whitespace()
        .nth(1)
        .and_then(|c| c.parse().ok())
        .unwrap_or(0)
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

#[test]
fn host_origin_guard() {
    let addr = start(None);
    let get = |headers: &str| {
        req_headers(
            addr,
            &format!("GET /healthz HTTP/1.1\r\n{headers}Connection: close\r\n\r\n"),
        )
    };
    assert_eq!(get(&format!("Host: {addr}\r\n")), 200);
    assert_eq!(get("Host: localhost\r\n"), 200);
    assert_eq!(get("Host: [::1]:8787\r\n"), 200);
    // DNS rebinding：Host 是攻击者域名
    assert_eq!(get("Host: evil.example.com\r\n"), 403);
    assert_eq!(get("Host: 127.0.0.1.evil.example.com\r\n"), 403);
    assert_eq!(get(""), 403, "缺 Host 拒绝");
    // 跨站 CSRF：Host 对、Origin 是攻击者站点（写接口同理）
    assert_eq!(
        get(&format!(
            "Host: {addr}\r\nOrigin: https://evil.example.com\r\n"
        )),
        403
    );
    assert_eq!(
        req_headers(addr, &format!(
            "POST /v1/forget HTTP/1.1\r\nHost: {addr}\r\nOrigin: https://evil.example.com\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{{}}"
        )),
        403
    );
    assert_eq!(
        get(&format!("Host: {addr}\r\nSec-Fetch-Site: cross-site\r\n")),
        403
    );
    // 同源管理台 Origin 放行
    assert_eq!(
        get(&format!("Host: {addr}\r\nOrigin: http://{addr}\r\n")),
        200
    );
}

#[test]
fn http_limits_line_timeout_concurrency() {
    // 行长：请求行与单头超限
    let addr = start(None);
    let long_path = "a".repeat(9000);
    assert_eq!(
        req_headers(
            addr,
            &format!("GET /{long_path} HTTP/1.1\r\nHost: {addr}\r\nConnection: close\r\n\r\n")
        ),
        414
    );
    let long_header = "b".repeat(9000);
    assert_eq!(
        req_headers(addr, &format!(
            "GET /healthz HTTP/1.1\r\nHost: {addr}\r\nX-Big: {long_header}\r\nConnection: close\r\n\r\n"
        )),
        431
    );
    // 服务未被打挂
    assert_eq!(req(addr, "GET", "/healthz", None, None).0, 200);

    // 读超时：发一半就挂着，服务端应在超时后回 408 并断开
    let addr = start_cfg(ServerConfig {
        read_timeout: Duration::from_millis(300),
        ..ServerConfig::default()
    });
    let mut s = TcpStream::connect(addr).unwrap();
    s.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    s.write_all(b"GET /healthz HTTP/1.1\r\nHost: 127.0.0.1\r\n")
        .unwrap();
    let t0 = std::time::Instant::now();
    let mut out = String::new();
    let _ = s.read_to_string(&mut out);
    assert!(out.contains("408"), "应回 408: {out}");
    assert!(t0.elapsed() < Duration::from_secs(4), "超时应及时断开");

    // 并发上限：1 条慢连接占满，第 2 条直接 503；释放后恢复
    let addr = start_cfg(ServerConfig {
        max_connections: 1,
        read_timeout: Duration::from_secs(10),
        ..ServerConfig::default()
    });
    let mut slow = TcpStream::connect(addr).unwrap();
    slow.write_all(b"GET /healthz HTTP/1.1\r\n").unwrap();
    std::thread::sleep(Duration::from_millis(200));
    assert_eq!(req(addr, "GET", "/healthz", None, None).0, 503);
    drop(slow);
    // 等服务端回收占位
    let mut ok = false;
    for _ in 0..50 {
        if req(addr, "GET", "/healthz", None, None).0 == 200 {
            ok = true;
            break;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    assert!(ok, "慢连接释放后应恢复服务");
}

#[test]
fn generated_token_shape() {
    let a = generate_token();
    let b = generate_token();
    assert_eq!(a.len(), 32);
    assert!(a.chars().all(|c| c.is_ascii_hexdigit()));
    assert_ne!(a, b);
}
