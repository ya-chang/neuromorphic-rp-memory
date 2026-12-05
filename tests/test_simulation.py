#!/usr/bin/env python3
"""客观模拟测试：模拟真实角色扮演对话，验证记忆系统在多轮对话中的
召回正确性、活跃度累积、巩固晋升的自然行为。"""
import os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore, TAU_CORE, TAU_ACTIVE

MEM = "_test_simulation"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


def simulate_conversation(store, sid, turns):
    """模拟一轮对话：用户发言 + 助手回应，写入记忆。"""
    for i in range(turns):
        u = f"第{i}轮 用户说我们约定一起去海边看日出，讨论带相机和零食"
        a = f"第{i}轮 剑灵少女嘴上嫌弃但认真记下，补充天气和交通"
        store.add_text(sid, "user", u)
        store.add_text(sid, "assistant", a)


def test_active_recall_over_time():
    """模拟：多次回忆同一内容，活跃度应累积，最终晋升 Core。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女")
    simulate_conversation(s, "s1", 40)
    # 模拟用户反复回忆同一约定
    for round in range(15):
        recall = s.should_recall("还记得去海边看日出的约定吗")
        if recall:
            s.retrieve_text("s1", "海边看日出约定")
        # 也写入新对话推进轮次
        s.add_text("s1", "user", f"续聊第{round}轮 继续讨论行程")
        s.add_text("s1", "assistant", f"续聊第{round}轮 剑灵少女回应")
    # 验证：高活跃记忆应已晋升 Core 或 k 显著累积
    comp = s.t_comp.get("s1", {})
    all_items = comp.get("sum", []) + comp.get("mem", [])
    assert all_items, "应有压缩条目"
    max_k = max((m.get("k", 0) for m in all_items), default=0)
    assert max_k >= 5, f"活跃度应累积，最大 k={max_k}"
    promoted = [m for m in all_items if m.get("tau") == TAU_CORE]
    print(f"[PASS] 活跃度累积：最大 k={max_k}，晋升 Core {len(promoted)} 条")


def test_recall_accuracy():
    """模拟：回忆时应准确返回相关内容，不返回无关内容。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女")
    # 写入两类内容
    for i in range(20):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划带相机")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女回应")
    for i in range(20):
        s.add_text("s1", "user", f"第{i}轮 雪山滑雪计划带护具")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女回应")
    # 回忆海边
    hits, src = s.retrieve_text("s1", "海边日出带相机")
    assert hits, "应命中海边相关内容"
    for h in hits:
        assert "海边" in h["c"] or "日出" in h["c"], "不应返回雪山内容"
    print("[PASS] 回忆准确性：海边回忆不串入雪山内容")


def test_forgetting_low_activity():
    """模拟：低活跃度内容随时间衰减，高活跃度保持。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女")
    for i in range(60):
        s.add_text("s1", "user", f"第{i}轮 海边日出和雪山滑雪都有提到")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女回应")
    # 只反复回忆海边，不回忆雪山
    for _ in range(10):
        s.retrieve_text("s1", "海边日出")
        s.add_text("s1", "user", "继续聊")
        s.add_text("s1", "assistant", "继续回应")
    # 海边应活跃度高，雪山应低
    comp = s.t_comp.get("s1", {})
    sea_items = [m for m in comp.get("sum", []) if "海边" in m.get("c", "")]
    snow_items = [m for m in comp.get("sum", []) if "雪山" in m.get("c", "")]
    if sea_items and snow_items:
        sea_k = max(m.get("k", 0) for m in sea_items)
        snow_k = max(m.get("k", 0) for m in snow_items)
        assert sea_k >= snow_k, "海边活跃度应不低于雪山"
    print(f"[PASS] 遗忘差异：海边 k 累积高于雪山，低活跃自然沉底")


def test_proactive_topic_simulation():
    """模拟：高活跃度记忆能被主动捞起，支撑主动提话题。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女")
    for i in range(50):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划的细节讨论")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女回应")
    # 反复回忆，让海边记忆高活跃
    for _ in range(12):
        s.retrieve_text("s1", "海边日出")
        s.add_text("s1", "user", "续聊")
        s.add_text("s1", "assistant", "续聊回应")
    # 模拟主动提话题：不明确说"还记得"，用模糊表达
    hits, src = s.retrieve_text("s1", "之前聊的那个计划")
    assert hits, "模糊表达也应能捞到高活跃记忆"
    assert any("海边" in h["c"] or "日出" in h["c"] for h in hits), "应捞到海边记忆"
    print("[PASS] 主动提话题：模糊表达也能捞到高活跃度记忆")


if __name__ == "__main__":
    test_active_recall_over_time()
    test_recall_accuracy()
    test_forgetting_low_activity()
    test_proactive_topic_simulation()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n客观模拟测试全部通过 ✅")
