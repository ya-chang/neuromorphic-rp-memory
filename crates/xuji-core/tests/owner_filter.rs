use xuji_core::Xuji;

#[test]
fn third_party_not_injected_by_default_but_expands_on_explicit_query() {
    let x = Xuji::in_memory();
    x.record("s1", "user", "我喜欢粉色，我妹妹喜欢苹果，我朋友对花生过敏");
    let def = x.recall("s1", "我喜欢什么颜色", None);
    assert!(def.injection.contains("粉色"), "user fact: {}", def.injection);
    assert!(!def.injection.contains("苹果"), "sister leaked: {}", def.injection);
    assert!(!def.injection.contains("花生"), "friend leaked: {}", def.injection);
    let exp = x.recall("s1", "我妹妹喜欢什么", None);
    assert!(exp.injection.contains("苹果"), "explicit sister: {}", exp.injection);
    // inspect owner 标注 + provenance 区间
    let facts = x.inspect_facts("s1");
    assert!(facts.iter().any(|f| f.owner_id.0 == "person:妹妹"));
    assert!(facts.iter().all(|f| !f.provenance.is_empty()));
    assert!(facts.iter().any(|f| f.provenance.iter().any(|p| p.start_offset.is_some())));
}
