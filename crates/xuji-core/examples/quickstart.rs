//! 快速开始：cargo run -p xuji-core --example quickstart
use xuji_core::Xuji;

fn main() {
    let x = Xuji::in_memory();
    println!("{:?}", x.record("lin", "user", "我生日是3月14日，我最喜欢的颜色是粉色"));
    println!("{:?}", x.record("lin", "user", "我住在临江市滨江路12号"));
    println!("{:?}", x.record("lin", "user", "我搬家了，现在住在海州市中山路88号"));
    let r = x.recall("lin", "还记得我生日吗，我住在哪里", None);
    println!("\n注入文本（估算 {} / {} Token）:\n{}", r.est_tokens, r.budget, r.injection);
    println!("\n检查器:");
    for e in x.inspect("lin").entries {
        println!("  [{}·{}] {} — {}", e.layer, e.state, e.title, e.content);
    }
}
