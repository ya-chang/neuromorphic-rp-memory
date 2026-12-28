//! 独立评测集 harness（合成标注）：注入命中口径，分错误类型统计。
use std::collections::BTreeMap;
fn main() {
    let path = std::env::args().nth(1).unwrap_or("eval/longitudinal/dataset.json".into());
    let rows: Vec<serde_json::Value> =
        serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
    let mut by_cat: BTreeMap<String, (usize, usize)> = BTreeMap::new();
    let (mut ok, mut tokens) = (0, 0usize);
    for r in &rows {
        let x = xuji_core::Xuji::in_memory();
        for m in r["messages"].as_array().unwrap() {
            x.record("s", "user", m.as_str().unwrap());
        }
        let rep = x.recall("s", r["question"].as_str().unwrap(), None);
        tokens += rep.est_tokens;
        let hit = r["expect"].as_array().unwrap().iter().all(|e| rep.injection.contains(e.as_str().unwrap()))
            && r["forbid"].as_array().unwrap().iter().all(|f| !rep.injection.contains(f.as_str().unwrap()));
        let e = by_cat.entry(r["category"].as_str().unwrap().into()).or_default();
        e.1 += 1;
        if hit { ok += 1; e.0 += 1; } else {
            println!("MISS [{}] {} inj={}", r["category"].as_str().unwrap(), r["question"].as_str().unwrap(), rep.injection.replace('\n', " | "));
        }
    }
    println!("xuji injection hit {ok}/{} avg_tokens={}", rows.len(), tokens / rows.len().max(1));
    for (c, (a, b)) in by_cat { println!("  {c}: {a}/{b}"); }
}
