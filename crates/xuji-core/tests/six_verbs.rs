//! 六动词 + 隔离/冲突/预算集成测试（真实引擎，无 mock）。

use xuji_core::Xuji;

#[test]
fn isolation_zero_leak() {
    let x = Xuji::in_memory();
    x.record("lin", "user", "我生日是3月14日，我最喜欢的颜色是粉色");
    x.record("shen", "user", "我生日是11月2日，我最喜欢的颜色是灰色");
    let a = x.recall("lin", "还记得我生日和喜欢的颜色吗", None);
    let b = x.recall("shen", "还记得我生日和喜欢的颜色吗", None);
    assert!(a.injection.contains("3月14") || a.injection.contains("粉色"), "A: {}", a.injection);
    assert!(!a.injection.contains("11月2") && !a.injection.contains("灰色"), "A泄漏: {}", a.injection);
    assert!(b.injection.contains("11月2") || b.injection.contains("灰色"), "B: {}", b.injection);
    assert!(!b.injection.contains("3月14") && !b.injection.contains("粉色"), "B泄漏: {}", b.injection);
    // inspect 同样隔离
    assert!(x.inspect("lin").entries.iter().all(|e| !e.content.contains("灰色")));
    assert!(x.inspect("shen").entries.iter().all(|e| !e.content.contains("粉色")));
}

#[test]
fn conflict_supersede_kept_not_injected() {
    let x = Xuji::in_memory();
    x.record("u", "user", "我住在临江市滨江路12号");
    x.record("u", "user", "我搬家了，现在住在海州市中山路88号");
    let insp = x.inspect("u");
    let old: Vec<_> = insp.entries.iter().filter(|e| e.content.contains("临江")).collect();
    assert!(
        old.iter().any(|e| e.state == "superseded"),
        "旧址应标 superseded 保留可查: {:?}",
        insp.entries.iter().map(|e| (&e.content, &e.state)).collect::<Vec<_>>()
    );
    let r = x.recall("u", "我住在哪里", None);
    assert!(!r.injection.contains("滨江路"), "旧址不该注入: {}", r.injection);
}

#[test]
fn budget_hard_cap() {
    let x = Xuji::in_memory();
    for i in 0..80 {
        x.remember("u", &format!("约定第{i}条：每周{i}号要做一件很重要的事情并记录下来"), "active");
    }
    let r = x.recall("u", "约定", Some(600));
    assert!(r.est_tokens <= 600, "注入 {} 超预算", r.est_tokens);
    assert!(!r.lines.is_empty());
}

#[test]
fn remember_forget_export_import() {
    let x = Xuji::in_memory();
    let id = x.remember("u", "用户的猫叫团团", "core").expect("remember 应返回 id");
    assert!(x.inspect("u").entries.iter().any(|e| e.id == id));
    let pkg = x.export("u");
    let y = Xuji::in_memory();
    let n = y.import("v", &pkg).expect("import");
    assert!(n >= 1);
    assert!(y.inspect("v").entries.iter().any(|e| e.content.contains("团团")));
    assert!(y.inspect("u").entries.is_empty(), "导入落点以参数主体为准");
    assert!(x.forget("u", &id));
    assert!(x.inspect("u").entries.iter().all(|e| e.id != id));
    assert!(!x.forget("u", &id), "重复删除应为 false");
}
