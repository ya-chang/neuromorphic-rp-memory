#!/usr/bin/env python3
"""深度测试：边界条件、极端场景、异常输入，验证系统健壮性。"""
import os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore, TAU_CORE, TAU_ACTIVE

MEM = "_test_depth"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


def test_empty_query():
    """空查询不报错，返回空。"""
    s = fresh()
    s.add_text("s1", "user", "海边日出")
    hits, src = s.retrieve_text("s1", "")
    assert hits == [] and src is None
    print("[PASS] 空查询安全")


def test_empty_session():
    """空会话检索不报错。"""
    s = fresh()
    hits, src = s.retrieve_text("nonexistent", "海边")
    assert hits == [] and src is None
    print("[PASS] 空会话安全")


def test_very_long_message():
    """超长消息（单条 10000 字）不报错。"""
    s = fresh()
    long_msg = "海边日出计划细节" * 1000  # ~8000 字
    s.add_text("s1", "user", long_msg)
    hits, _ = s.retrieve_text("s1", "海边日出")
    assert hits
    print("[PASS] 超长消息安全")


def test_special_chars():
    """特殊字符、emoji、代码片段不报错。"""
    s = fresh()
    msgs = [
        "海边日出 <script>alert(1)</script>",
        "海边日出 🎉🎊 emoji测试",
        "海边日出 `code` **bold**",
        "海边日出 日本語 を 含む",
    ]
    for i, m in enumerate(msgs):
        s.add_text("s1", "user", m)
        s.add_text("s1", "assistant", f"回应{i}")
    hits, _ = s.retrieve_text("s1", "海边日出")
    assert hits
    print("[PASS] 特殊字符/emoji/多语言安全")


def test_token_budget_zero():
    """token 预算为 0 时，只保留设定和当前消息，不报错。"""
    s = fresh()
    s.set_persona("s1", "角色")
    for i in range(20):
        s.add_text("s1", "user", f"第{i}轮 海边日出")
        s.add_text("s1", "assistant", f"回应{i}")
    ctx = s.build_context("s1", "还记得吗", recall=True, token_budget=0)
    assert "【角色设定】" in ctx
    assert "【当前用户消息】" in ctx
    print("[PASS] token 预算为 0 安全，保留设定与当前消息")


def test_recall_hint_edge():
    """触发词边界：单个"他"字触发。"""
    s = fresh()
    s.add_text("s1", "user", "他提到了海边日出")
    assert s.should_recall("他") is True
    print("[PASS] 触发词边界正确")


def test_k_max_no_overflow():
    """k 极大时不溢出，巩固晋升正常。"""
    s = fresh()
    for i in range(200):
        s.add_text("s1", "user", f"第{i}轮 海边日出")
        s.add_text("s1", "assistant", f"回应{i}")
    # 反复检索让 k 累积到很高
    for _ in range(30):
        s.retrieve_text("s1", "海边日出")
        s.add_text("s1", "user", "续")
        s.add_text("s1", "assistant", "续")
    comp = s.t_comp.get("s1", {})
    all_items = comp.get("sum", []) + comp.get("mem", [])
    if all_items:
        max_k = max(m.get("k", 0) for m in all_items)
        assert max_k >= 10, f"k 应累积到 10 以上，实际 {max_k}"
    print(f"[PASS] k 极大不溢出，最大 k={max_k if all_items else 0}")


def test_decay_extreme_dt():
    """衰减 Δt 极大时权重趋近 0，不报错。"""
    s = fresh()
    w = s._decay(TAU_ACTIVE, 0, 0, 100000)
    assert 0 <= w <= 1
    w_core = s._decay(TAU_CORE, 0, 0, 100000)
    assert w_core == 1.0
    print(f"[PASS] 衰减极端值安全：Active(Δt=10万)→{w:.6f}, Core→1.0")


def test_many_sessions():
    """大量会话（100 个）各自独立。"""
    s = fresh()
    for i in range(100):
        sid = f"s{i}"
        s.set_persona(sid, f"角色{i}")
        s.add_text(sid, "user", f"会话{i}的海边日出")
        s.add_text(sid, "assistant", f"回应{i}")
    # 抽查几个会话
    for i in [0, 50, 99]:
        hits, _ = s.retrieve_text(f"s{i}", "海边")
        assert hits and f"会话{i}" in hits[0]["c"]
    print("[PASS] 100 会话独立隔离正常")


if __name__ == "__main__":
    test_empty_query()
    test_empty_session()
    test_very_long_message()
    test_special_chars()
    test_token_budget_zero()
    test_recall_hint_edge()
    test_k_max_no_overflow()
    test_decay_extreme_dt()
    test_many_sessions()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n深度测试全部通过 ✅")
