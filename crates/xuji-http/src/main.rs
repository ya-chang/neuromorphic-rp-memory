//! 絮记 HTTP API server。
//!
//! 用法：xuji-http [--host 127.0.0.1] [--port 8787] [--data-dir <目录>]
//!                 [--token <令牌>]
//! 缺省只绑回环、内存存储。绑非回环地址必须带令牌（--token 或
//! 环境变量 XUJI_TOKEN），否则拒绝启动。路由表见 docs/API.md。

use std::net::{IpAddr, TcpListener};
use std::sync::Arc;

use xuji_core::Xuji;
use xuji_http::{check_bind, serve, ServerConfig};

fn arg(args: &[String], name: &str) -> Option<String> {
    args.windows(2).find(|w| w[0] == name).map(|w| w[1].clone())
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.iter().any(|a| a == "--help" || a == "-h") {
        println!("xuji-http [--host 127.0.0.1] [--port 8787] [--data-dir <目录>] [--token <令牌>]");
        return;
    }
    let host: IpAddr = arg(&args, "--host")
        .unwrap_or_else(|| "127.0.0.1".into())
        .parse()
        .unwrap_or_else(|_| {
            eprintln!("--host 不是合法 IP 地址");
            std::process::exit(2);
        });
    let port: u16 = arg(&args, "--port")
        .unwrap_or_else(|| "8787".into())
        .parse()
        .unwrap_or_else(|_| {
            eprintln!("--port 不是合法端口");
            std::process::exit(2);
        });
    let token = arg(&args, "--token").or_else(|| std::env::var("XUJI_TOKEN").ok());
    if let Err(e) = check_bind(host, &token) {
        eprintln!("{e}");
        std::process::exit(2);
    }
    let xuji = match arg(&args, "--data-dir") {
        Some(dir) => Xuji::with_json_dir(dir),
        None => Xuji::in_memory(),
    };
    let listener = TcpListener::bind((host, port)).unwrap_or_else(|e| {
        eprintln!("绑定 {host}:{port} 失败: {e}");
        std::process::exit(1);
    });
    println!(
        "xuji-http {} 监听 http://{}（令牌{}）",
        env!("CARGO_PKG_VERSION"),
        listener.local_addr().unwrap(),
        if token.as_deref().unwrap_or("").is_empty() {
            "未设，仅回环"
        } else {
            "已设"
        }
    );
    serve(listener, Arc::new(xuji), ServerConfig { token });
}
