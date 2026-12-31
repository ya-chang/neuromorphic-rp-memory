//! 絮记 HTTP API server。
//!
//! 用法：xuji-http [--host 127.0.0.1] [--port 8787] [--data-dir <目录>]
//!                 [--token <令牌>] [--no-token]
//! 缺省只绑回环、内存存储。回环同样要令牌：未给 --token/XUJI_TOKEN
//! 时自动生成随机令牌并打印到启动日志，客户端/SDK/管理台填它；
//! --no-token 显式关闭（仅限回环，本机可信开发用）。绑非回环地址
//! 必须带令牌，否则拒绝启动。路由表见 docs/API.md。

use std::net::{IpAddr, TcpListener};
use std::sync::Arc;

use xuji_core::Xuji;
use xuji_http::{check_bind, generate_token, serve, ServerConfig};

fn arg(args: &[String], name: &str) -> Option<String> {
    args.windows(2).find(|w| w[0] == name).map(|w| w[1].clone())
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.iter().any(|a| a == "--help" || a == "-h") {
        println!("xuji-http [--host 127.0.0.1] [--port 8787] [--data-dir <目录>] [--token <令牌>] [--no-token]");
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
    let no_token = args.iter().any(|a| a == "--no-token");
    let mut token = arg(&args, "--token").or_else(|| std::env::var("XUJI_TOKEN").ok());
    let mut generated = false;
    if token.as_deref().unwrap_or("").is_empty() && !no_token {
        token = Some(generate_token());
        generated = true;
    }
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
            "未设，仅回环（--no-token）"
        } else if generated {
            "自动生成，见下行"
        } else {
            "已设"
        }
    );
    if generated {
        // 令牌只打印给启动者本人（本机终端），客户端/SDK/管理台填它
        println!(
            "访问令牌（Authorization: Bearer <令牌>）: {}",
            token.as_deref().unwrap()
        );
    }
    serve(
        listener,
        Arc::new(xuji),
        ServerConfig {
            token,
            ..ServerConfig::default()
        },
    );
}
