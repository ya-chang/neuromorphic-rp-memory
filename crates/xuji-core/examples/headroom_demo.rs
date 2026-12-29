//! headroom 五项真实演示：真 record/recall，不 mock。
use xuji_core::{metering_report, mine_failure_rules, FailureCase, MeterSample, RecallMode, Xuji};

fn main() {
    let x = Xuji::in_memory();
    x.record("alice", "user", "我叫小明，今年29岁，住在江城市解放路12号");
    x.record("alice", "user", "我最喜欢的颜色是红色");
    x.record("alice", "user", "我对花生过敏，千万别放花生");
    x.record("alice", "user", "其实我现在最喜欢的颜色是蓝色，红色看腻了");
    x.remember("alice", "核心约定：回答要简短", "core");

    let entries = x.inspect("alice").entries;
    println!("entries={}", entries.len());
    let orig = x.retrieve_original("alice", &entries[0].id).unwrap();
    println!(
        "CCR content={} raw_available={} source={}",
        orig.content,
        orig.raw_available,
        orig.sources.first().map(|s| s.text.as_str()).unwrap_or("")
    );
    println!("CCR cross-subject none={}", x.retrieve_original("bob", &entries[0].id).is_none());

    let (_, h1) = x.recall_with_mode("alice", "我喜欢什么颜色", None, RecallMode::Cache);
    let (_, h2) = x.recall_with_mode("alice", "今天天气", None, RecallMode::Cache);
    println!("cache prefix hash {h1} == {h2}: {}", h1 == h2);
    let (rt, _) = x.recall_with_mode("alice", "我喜欢什么颜色", None, RecallMode::Token);
    println!("token injection tokens={}/{}", rt.est_tokens, rt.budget);

    let crush = x.crush_subject("alice", 50);
    println!("crush kept={} folded={}", crush.kept, crush.folded);
    for d in &crush.decisions {
        println!("  kept={} reason={} {}", d.kept, d.reason, d.content);
    }

    let cands = mine_failure_rules(&[FailureCase {
        question: "以前喜欢什么颜色".into(),
        expected: "红色".into(),
        got: "蓝色".into(),
        injection_contained_expected: true,
    }]);
    println!("rule candidates={:?}", cands.iter().map(|c| &c.kind).collect::<Vec<_>>());

    let probes = [("我叫什么", "小明"), ("我住哪", "解放路"), ("过敏", "花生")];
    let mut samples = Vec::new();
    for round in 0..40 {
        for (q, e) in probes {
            let r = x.recall("alice", q, None);
            samples.push(MeterSample {
                key: format!("{q}#{round}"),
                hit: r.injection.contains(e),
                injected_tokens: r.est_tokens,
                baseline_tokens: 4000,
            });
        }
    }
    let m = metering_report(&samples, 10);
    println!(
        "metering label={} treatment={} holdout={} hit={:.3} saved_avg={:.0}",
        m.label, m.treatment_n, m.holdout_n, m.treatment_hit_rate, m.avg_saved_tokens
    );
}
