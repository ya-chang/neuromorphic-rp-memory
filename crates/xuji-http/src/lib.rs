//! 絮记 HTTP API：六动词 REST 路由，JSON 进出。
//!
//! 零新依赖：std TcpListener + 线程/连接，与 xuji-mcp 同风格，
//! 不引入 axum/tokio——本地单机服务不需要异步框架的体积与攻击面。
//! HTTP/1.1 子集：Content-Length 请求体、Connection: close 响应，
//! 不支持 chunked 上传与 keep-alive（SDK/本地调用足够，见 docs/API.md）。
//!
//! 安全默认（方案 5.5）：只绑 127.0.0.1；绑非回环地址必须带令牌，
//! 否则拒绝启动。令牌经 Authorization: Bearer 或 X-Xuji-Token 校验。

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{IpAddr, TcpListener, TcpStream};
use std::sync::Arc;

use serde_json::{json, Value};
use xuji_core::Xuji;

/// 请求体上限 64MB（import 资产包可能较大；record 单条文本远小于此）。
const MAX_BODY: usize = 64 * 1024 * 1024;
const MAX_SUBJECT: usize = 128;
const MAX_TEXT: usize = 100_000;

pub struct ServerConfig {
    pub token: Option<String>,
}

struct ApiError {
    status: u16,
    code: &'static str,
    message: String,
}

impl ApiError {
    fn new(status: u16, code: &'static str, message: impl Into<String>) -> Self {
        Self {
            status,
            code,
            message: message.into(),
        }
    }
    fn bad(code: &'static str, message: impl Into<String>) -> Self {
        Self::new(400, code, message)
    }
}

type ApiResult = Result<(u16, Value), ApiError>;

/// 管理台（记忆检查器）单文件页，嵌入二进制，零构建零外部依赖。
/// 页面本身不带数据；所有数据经 /v1/* API 读取，同令牌鉴权
/// （令牌在页面输入框填，存 sessionStorage，请求带 Authorization）。
const INSPECTOR_HTML: &str = include_str!("inspector.html");

/// 在已绑定的 listener 上阻塞服务（每连接一线程）。
pub fn serve(listener: TcpListener, xuji: Arc<Xuji>, config: ServerConfig) {
    let token = Arc::new(config.token);
    for stream in listener.incoming() {
        match stream {
            Ok(stream) => {
                let xuji = Arc::clone(&xuji);
                let token = Arc::clone(&token);
                std::thread::spawn(move || {
                    let _ = handle(stream, &xuji, token.as_deref());
                });
            }
            Err(_) => continue,
        }
    }
}

/// 校验绑定地址与令牌组合；非回环无令牌拒绝。
pub fn check_bind(ip: IpAddr, token: &Option<String>) -> Result<(), String> {
    if !ip.is_loopback() && token.as_deref().unwrap_or("").is_empty() {
        return Err(format!(
            "拒绝绑定非回环地址 {ip} 且未设令牌：请加 --token <令牌>（或环境变量 XUJI_TOKEN）"
        ));
    }
    Ok(())
}

fn handle(stream: TcpStream, xuji: &Xuji, token: Option<&str>) -> std::io::Result<()> {
    let mut writer = stream.try_clone()?;
    let mut reader = BufReader::new(stream);
    let (status, content_type, payload) = match read_request(&mut reader) {
        Ok(req) if req.method == "GET" && (req.path == "/" || req.path == "/inspector") => (
            200,
            "text/html; charset=utf-8",
            INSPECTOR_HTML.to_string(),
        ),
        Ok(req) => match route(xuji, token, &req) {
            Ok((status, value)) => (status, "application/json; charset=utf-8", value.to_string()),
            Err(e) => (
                e.status,
                "application/json; charset=utf-8",
                json!({"error": {"code": e.code, "message": e.message}}).to_string(),
            ),
        },
        Err(e) => (
            e.status,
            "application/json; charset=utf-8",
            json!({"error": {"code": e.code, "message": e.message}}).to_string(),
        ),
    };
    let reason = match status {
        200 => "OK",
        400 => "Bad Request",
        401 => "Unauthorized",
        404 => "Not Found",
        405 => "Method Not Allowed",
        413 => "Payload Too Large",
        422 => "Unprocessable Entity",
        _ => "Error",
    };
    write!(
        writer,
        "HTTP/1.1 {status} {reason}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{payload}",
        payload.len()
    )?;
    writer.flush()
}

struct Request {
    method: String,
    path: String,
    query: String,
    headers: Vec<(String, String)>,
    body: Vec<u8>,
}

impl Request {
    fn header(&self, name: &str) -> Option<&str> {
        self.headers
            .iter()
            .find(|(k, _)| k.eq_ignore_ascii_case(name))
            .map(|(_, v)| v.as_str())
    }
}

fn read_request(reader: &mut BufReader<TcpStream>) -> Result<Request, ApiError> {
    let mut line = String::new();
    reader
        .read_line(&mut line)
        .map_err(|e| ApiError::bad("bad_request", e.to_string()))?;
    let mut parts = line.split_whitespace();
    let method = parts.next().unwrap_or("").to_string();
    let target = parts.next().unwrap_or("").to_string();
    if method.is_empty() || target.is_empty() {
        return Err(ApiError::bad("bad_request", "请求行不合法"));
    }
    let (path, query) = match target.split_once('?') {
        Some((p, q)) => (p.to_string(), q.to_string()),
        None => (target, String::new()),
    };
    let mut headers = Vec::new();
    loop {
        let mut h = String::new();
        let n = reader
            .read_line(&mut h)
            .map_err(|e| ApiError::bad("bad_request", e.to_string()))?;
        if n == 0 || h.trim().is_empty() {
            break;
        }
        if let Some((k, v)) = h.split_once(':') {
            headers.push((k.trim().to_string(), v.trim().to_string()));
        }
        if headers.len() > 100 {
            return Err(ApiError::bad("bad_request", "请求头过多"));
        }
    }
    let req = Request {
        method,
        path,
        query,
        headers,
        body: Vec::new(),
    };
    if req.header("transfer-encoding").is_some() {
        return Err(ApiError::bad(
            "unsupported_transfer_encoding",
            "不支持 chunked 上传，请用 Content-Length",
        ));
    }
    let len: usize = req
        .header("content-length")
        .and_then(|v| v.parse().ok())
        .unwrap_or(0);
    if len > MAX_BODY {
        return Err(ApiError::new(
            413,
            "payload_too_large",
            "请求体超过 64MB 上限",
        ));
    }
    let mut body = vec![0u8; len];
    reader
        .read_exact(&mut body)
        .map_err(|e| ApiError::bad("bad_request", format!("读取请求体失败: {e}")))?;
    Ok(Request { body, ..req })
}

fn token_ok(req: &Request, token: Option<&str>) -> bool {
    let Some(expected) = token.filter(|t| !t.is_empty()) else {
        return true;
    };
    let provided = req
        .header("authorization")
        .and_then(|v| {
            v.strip_prefix("Bearer ")
                .or_else(|| v.strip_prefix("bearer "))
        })
        .or_else(|| req.header("x-xuji-token"))
        .unwrap_or("");
    // 常量时间比较，避免逐字节提前退出。
    let (a, b) = (provided.as_bytes(), expected.as_bytes());
    let mut diff = (a.len() ^ b.len()) as u8;
    for i in 0..a.len().max(b.len()) {
        diff |= a.get(i).copied().unwrap_or(0) ^ b.get(i).copied().unwrap_or(0);
    }
    diff == 0
}

fn json_body(req: &Request) -> Result<Value, ApiError> {
    if req.body.is_empty() {
        return Ok(json!({}));
    }
    serde_json::from_slice(&req.body)
        .map_err(|e| ApiError::bad("invalid_json", format!("JSON 解析失败: {e}")))
}

fn field<'a>(body: &'a Value, key: &str) -> Result<&'a str, ApiError> {
    match body.get(key) {
        None => Err(ApiError::bad("missing_field", format!("缺少字段 {key}"))),
        Some(v) => v
            .as_str()
            .ok_or_else(|| ApiError::bad("invalid_field", format!("字段 {key} 必须是字符串"))),
    }
}

fn subject_of(body: &Value) -> Result<String, ApiError> {
    let s = field(body, "subject")?.trim();
    if s.is_empty() || s.chars().count() > MAX_SUBJECT {
        return Err(ApiError::bad(
            "invalid_field",
            format!("subject 不能为空且不超过 {MAX_SUBJECT} 字"),
        ));
    }
    Ok(s.to_string())
}

fn text_of(body: &Value, key: &str) -> Result<String, ApiError> {
    let t = field(body, key)?;
    if t.chars().count() > MAX_TEXT {
        return Err(ApiError::bad(
            "invalid_field",
            format!("字段 {key} 超过 {MAX_TEXT} 字上限"),
        ));
    }
    Ok(t.to_string())
}

fn query_param(query: &str, key: &str) -> Option<String> {
    query.split('&').find_map(|pair| {
        let (k, v) = pair.split_once('=')?;
        if percent_decode(k) == key {
            Some(percent_decode(v))
        } else {
            None
        }
    })
}

fn percent_decode(s: &str) -> String {
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        match bytes[i] {
            b'%' if i + 2 < bytes.len() => {
                let hex = std::str::from_utf8(&bytes[i + 1..i + 3]).unwrap_or("");
                match u8::from_str_radix(hex, 16) {
                    Ok(b) => {
                        out.push(b);
                        i += 3;
                    }
                    Err(_) => {
                        out.push(bytes[i]);
                        i += 1;
                    }
                }
            }
            b'+' => {
                out.push(b' ');
                i += 1;
            }
            b => {
                out.push(b);
                i += 1;
            }
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn route(xuji: &Xuji, token: Option<&str>, req: &Request) -> ApiResult {
    if req.path == "/healthz" || req.path == "/v1/health" {
        if req.method != "GET" {
            return Err(ApiError::new(
                405,
                "method_not_allowed",
                "health 只支持 GET",
            ));
        }
        return Ok((
            200,
            json!({"ok": true, "service": "xuji-http", "version": env!("CARGO_PKG_VERSION")}),
        ));
    }
    if !token_ok(req, token) {
        return Err(ApiError::new(401, "unauthorized", "令牌缺失或不正确"));
    }
    let post = |req: &Request| -> Result<Value, ApiError> {
        if req.method != "POST" {
            return Err(ApiError::new(
                405,
                "method_not_allowed",
                "该路由只支持 POST",
            ));
        }
        json_body(req)
    };
    match req.path.as_str() {
        "/v1/record" => {
            let body = post(req)?;
            let subject = subject_of(&body)?;
            let role = field(&body, "role")?;
            if role.trim().is_empty() {
                return Err(ApiError::bad("invalid_field", "role 不能为空"));
            }
            let text = text_of(&body, "text")?;
            Ok((
                200,
                serde_json::to_value(xuji.record(&subject, role, &text)).unwrap(),
            ))
        }
        "/v1/recall" => {
            let body = post(req)?;
            let subject = subject_of(&body)?;
            let query = text_of(&body, "query")?;
            let budget = match body.get("budget") {
                None | Some(Value::Null) => None,
                Some(v) => Some(
                    v.as_u64()
                        .ok_or_else(|| ApiError::bad("invalid_field", "budget 必须是正整数"))?
                        as usize,
                ),
            };
            Ok((
                200,
                serde_json::to_value(xuji.recall(&subject, &query, budget)).unwrap(),
            ))
        }
        "/v1/remember" => {
            let body = post(req)?;
            let subject = subject_of(&body)?;
            let text = text_of(&body, "text")?;
            if text.trim().is_empty() {
                return Err(ApiError::bad("invalid_field", "text 不能为空"));
            }
            let layer = body
                .get("layer")
                .and_then(Value::as_str)
                .unwrap_or("active");
            match xuji.remember(&subject, &text, layer) {
                Some(id) => Ok((200, json!({"subject": subject, "entry_id": id}))),
                None => Err(ApiError::new(422, "remember_failed", "记忆未能入库")),
            }
        }
        "/v1/forget" => {
            let body = post(req)?;
            let subject = subject_of(&body)?;
            let entry_id = field(&body, "entry_id")?;
            Ok((
                200,
                json!({"subject": subject, "forgotten": xuji.forget(&subject, entry_id)}),
            ))
        }
        "/v1/inspect" => {
            if req.method != "GET" {
                return Err(ApiError::new(
                    405,
                    "method_not_allowed",
                    "inspect 只支持 GET",
                ));
            }
            let subject = query_param(&req.query, "subject")
                .filter(|s| !s.trim().is_empty() && s.chars().count() <= MAX_SUBJECT)
                .ok_or_else(|| ApiError::bad("missing_field", "缺少查询参数 subject"))?;
            Ok((
                200,
                serde_json::to_value(xuji.inspect(subject.trim())).unwrap(),
            ))
        }
        "/v1/export" => {
            let body = post(req)?;
            let subject = subject_of(&body)?;
            Ok((200, xuji.export(&subject)))
        }
        "/v1/import" => {
            let body = post(req)?;
            let subject = subject_of(&body)?;
            let package = body
                .get("package")
                .ok_or_else(|| ApiError::bad("missing_field", "缺少字段 package"))?;
            match xuji.import(&subject, package) {
                Ok(n) => Ok((200, json!({"subject": subject, "imported_entries": n}))),
                Err(e) => Err(ApiError::new(422, "import_failed", e)),
            }
        }
        _ => Err(ApiError::new(
            404,
            "not_found",
            format!("未知路由 {}", req.path),
        )),
    }
}
