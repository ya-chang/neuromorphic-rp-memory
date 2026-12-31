//! 絮记 HTTP API：六动词 REST 路由，JSON 进出。
//!
//! 零新依赖：std TcpListener + 线程/连接，与 xuji-mcp 同风格，
//! 不引入 axum/tokio——本地单机服务不需要异步框架的体积与攻击面。
//! HTTP/1.1 子集：Content-Length 请求体、Connection: close 响应，
//! 不支持 chunked 上传与 keep-alive（SDK/本地调用足够，见 docs/API.md）。
//!
//! 安全默认（方案 5.5）：只绑 127.0.0.1；绑非回环地址必须带令牌，
//! 否则拒绝启动。回环同样要令牌：xuji-http 主程序未给令牌时自动生成
//! 随机令牌并打印（--no-token 显式关闭，仅限回环）。令牌经
//! Authorization: Bearer 或 X-Xuji-Token 校验。
//! Host/Origin 校验防 DNS rebinding 与跨站 CSRF：Host 必须是回环
//! 主机名（或绑定地址本身），Origin 若存在必须是回环/绑定地址来源，
//! Sec-Fetch-Site: cross-site 直接拒绝。
//! 资源限额：请求行/单头行长、头总长、读超时、并发连接数都有上限。

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{IpAddr, TcpListener, TcpStream};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

use serde_json::{json, Value};
use xuji_core::Xuji;

/// 请求体上限 64MB（import 资产包可能较大；record 单条文本远小于此）。
const MAX_BODY: usize = 64 * 1024 * 1024;
const MAX_SUBJECT: usize = 128;
const MAX_TEXT: usize = 100_000;
/// 请求行与单个请求头行长上限（字节，含 CRLF）。
const MAX_LINE: usize = 8 * 1024;
/// 请求头总长上限（字节）。
const MAX_HEADERS_BYTES: usize = 64 * 1024;

#[derive(Clone)]
pub struct ServerConfig {
    pub token: Option<String>,
    /// 单次读等待超时（请求行/头/体每段）；防慢速连接长期占线程。
    pub read_timeout: Duration,
    /// 并发连接上限；超出直接回 503，不再 spawn 线程。
    pub max_connections: usize,
    /// 请求行/单头行长上限（字节）。
    pub max_line: usize,
}

impl Default for ServerConfig {
    fn default() -> Self {
        Self {
            token: None,
            read_timeout: Duration::from_secs(10),
            max_connections: 64,
            max_line: MAX_LINE,
        }
    }
}

/// 生成随机访问令牌（32 位 hex）。优先 /dev/urandom，
/// 不可用时退化为时间+进程号混合（仍优于无令牌）。
pub fn generate_token() -> String {
    let mut buf = [0u8; 16];
    let filled = std::fs::File::open("/dev/urandom")
        .and_then(|mut f| f.read_exact(&mut buf))
        .is_ok();
    if !filled {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let mut x = (nanos as u64) ^ ((std::process::id() as u64) << 32) ^ 0x9e37_79b9_7f4a_7c15;
        for b in buf.iter_mut() {
            // xorshift64*
            x ^= x >> 12;
            x ^= x << 25;
            x ^= x >> 27;
            *b = (x.wrapping_mul(0x2545_f491_4f6c_dd1d) >> 56) as u8;
        }
    }
    buf.iter().map(|b| format!("{b:02x}")).collect()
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

/// 在已绑定的 listener 上阻塞服务（每连接一线程，并发有上限）。
pub fn serve(listener: TcpListener, xuji: Arc<Xuji>, config: ServerConfig) {
    let bound_ip = listener.local_addr().map(|a| a.ip()).ok();
    let config = Arc::new(config);
    let active = Arc::new(AtomicUsize::new(0));
    for stream in listener.incoming() {
        match stream {
            Ok(stream) => {
                // 并发上限：先占位，超限直接 503，不 spawn
                if active.fetch_add(1, Ordering::SeqCst) >= config.max_connections {
                    active.fetch_sub(1, Ordering::SeqCst);
                    reject_busy(stream);
                    continue;
                }
                let xuji = Arc::clone(&xuji);
                let config = Arc::clone(&config);
                let active = Arc::clone(&active);
                std::thread::spawn(move || {
                    let _ = handle(stream, &xuji, &config, bound_ip);
                    active.fetch_sub(1, Ordering::SeqCst);
                });
            }
            Err(_) => continue,
        }
    }
}

fn reject_busy(mut stream: TcpStream) {
    let _ = stream.set_write_timeout(Some(Duration::from_secs(5)));
    let payload = json!({"error": {"code": "too_many_connections", "message": "并发连接已达上限"}})
        .to_string();
    let _ = write!(
        stream,
        "HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{payload}",
        payload.len()
    );
    let _ = stream.flush();
    graceful_close(&mut stream);
}

/// 响应后优雅关闭：先 shutdown 写端，再短暂排空客户端已发数据，
/// 避免未读数据触发 RST 把已写的响应冲掉（如 503/414 提前拒绝时）。
fn graceful_close(stream: &mut TcpStream) {
    let _ = stream.shutdown(std::net::Shutdown::Write);
    let _ = stream.set_read_timeout(Some(Duration::from_millis(200)));
    let mut buf = [0u8; 4096];
    let mut drained = 0usize;
    loop {
        match stream.read(&mut buf) {
            Ok(0) | Err(_) => break,
            Ok(n) => {
                drained += n;
                if drained > 64 * 1024 {
                    break;
                }
            }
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

fn handle(
    stream: TcpStream,
    xuji: &Xuji,
    config: &ServerConfig,
    bound_ip: Option<IpAddr>,
) -> std::io::Result<()> {
    let _ = stream.set_read_timeout(Some(config.read_timeout));
    let _ = stream.set_write_timeout(Some(config.read_timeout));
    let mut writer = stream.try_clone()?;
    let mut reader = BufReader::new(stream);
    let (status, content_type, payload) = match read_request(&mut reader, config.max_line) {
        Ok(req) if !host_origin_allowed(&req, bound_ip) => (
            403,
            "application/json; charset=utf-8",
            json!({"error": {"code": "forbidden_host_origin", "message": "Host/Origin 校验不通过"}})
                .to_string(),
        ),
        Ok(req) if req.method == "GET" && (req.path == "/" || req.path == "/inspector") => (
            200,
            "text/html; charset=utf-8",
            INSPECTOR_HTML.to_string(),
        ),
        Ok(req) => match route(xuji, config.token.as_deref(), &req) {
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
        403 => "Forbidden",
        404 => "Not Found",
        405 => "Method Not Allowed",
        408 => "Request Timeout",
        413 => "Payload Too Large",
        414 => "URI Too Long",
        431 => "Request Header Fields Too Large",
        422 => "Unprocessable Entity",
        _ => "Error",
    };
    write!(
        writer,
        "HTTP/1.1 {status} {reason}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{payload}",
        payload.len()
    )?;
    writer.flush()?;
    let mut stream = reader.into_inner();
    graceful_close(&mut stream);
    Ok(())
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

/// 限长读一行：超过 max_line 字节仍无换行即报错，不无限吞内存。
fn read_line_limited(
    reader: &mut BufReader<TcpStream>,
    max_line: usize,
    too_long: ApiError,
) -> Result<String, ApiError> {
    let mut line = String::new();
    let n = reader
        .by_ref()
        .take((max_line + 1) as u64)
        .read_line(&mut line)
        .map_err(io_api_error)?;
    if n > max_line && !line.ends_with('\n') {
        return Err(too_long);
    }
    Ok(line)
}

fn io_api_error(e: std::io::Error) -> ApiError {
    if matches!(
        e.kind(),
        std::io::ErrorKind::TimedOut | std::io::ErrorKind::WouldBlock
    ) {
        ApiError::new(408, "request_timeout", "读取请求超时")
    } else {
        ApiError::bad("bad_request", e.to_string())
    }
}

fn read_request(reader: &mut BufReader<TcpStream>, max_line: usize) -> Result<Request, ApiError> {
    let line = read_line_limited(
        reader,
        max_line,
        ApiError::new(414, "uri_too_long", "请求行过长"),
    )?;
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
    let mut headers_bytes = 0usize;
    loop {
        let h = read_line_limited(
            reader,
            max_line,
            ApiError::new(431, "headers_too_large", "请求头行过长"),
        )?;
        headers_bytes += h.len();
        if headers_bytes > MAX_HEADERS_BYTES {
            return Err(ApiError::new(431, "headers_too_large", "请求头总长超限"));
        }
        if h.is_empty() || h.trim().is_empty() {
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
        .map_err(|e| match io_api_error(e) {
            e if e.status == 408 => e,
            _ => ApiError::bad("bad_request", "读取请求体失败"),
        })?;
    Ok(Request { body, ..req })
}

/// Host 头主机名（去端口/IPv6 括号、小写）；非法返回 None。
fn host_name_of(host: &str) -> Option<String> {
    let h = host.trim().to_ascii_lowercase();
    if h.is_empty() || h.chars().any(|c| c.is_whitespace() || c == '/' || c == '@') {
        return None;
    }
    if let Some(rest) = h.strip_prefix('[') {
        let (name, tail) = rest.split_once(']')?;
        if !tail.is_empty()
            && !(tail.starts_with(':') && tail[1..].chars().all(|c| c.is_ascii_digit()))
        {
            return None;
        }
        return Some(name.to_string());
    }
    match h.split_once(':') {
        Some((name, port)) => {
            if port.is_empty() || !port.chars().all(|c| c.is_ascii_digit()) {
                return None;
            }
            Some(name.to_string())
        }
        None => Some(h),
    }
}

fn host_allowed(name: &str, bound_ip: Option<IpAddr>) -> bool {
    if name == "localhost" {
        return true;
    }
    match name.parse::<IpAddr>() {
        Ok(ip) => ip.is_loopback() || Some(ip) == bound_ip,
        Err(_) => false,
    }
}

/// Host/Origin/Sec-Fetch-Site 校验（防 DNS rebinding + 跨站 CSRF）。
fn host_origin_allowed(req: &Request, bound_ip: Option<IpAddr>) -> bool {
    let Some(host) = req.header("host").and_then(host_name_of) else {
        return false;
    };
    if !host_allowed(&host, bound_ip) {
        return false;
    }
    if let Some(origin) = req.header("origin") {
        let Some(rest) = origin
            .strip_prefix("http://")
            .or_else(|| origin.strip_prefix("https://"))
        else {
            return false;
        };
        let authority = rest.split('/').next().unwrap_or("");
        match host_name_of(authority) {
            Some(name) if host_allowed(&name, bound_ip) => {}
            _ => return false,
        }
    }
    if req.header("sec-fetch-site") == Some("cross-site") {
        return false;
    }
    true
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
