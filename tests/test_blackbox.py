#!/usr/bin/env python3
"""黑盒测试：只通过公开 API 测试，验证输入→输出行为符合预期。"""
import os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore

MEM = "_test_blackbox"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


def test_retrieve_returns_tuple():
    """retrieve_text 返回 (命中列表, 命中层) 二元组。"""
    s = fresh()
    s.add_text("s1", "user", "海边看日出")
    result = s.retrieve_text("s1", "海边")
    assert isinstance(result, tuple) and len(result) == 2
    hits, src = result
    assert isinstance(hits, list) and src in ("compressed", "raw", None)
    print("[PASS] retrieve_text 返回结构正确")


def test_retrieve_no_hit_returns_empty():
    """无命中时返回空列表和 None。"""
    s = fresh()
    s.add_text("s1", "user", "今天天气不错")
    hits, src = s.retrieve_text("s1", "量子力学")
    assert hits == [] and src is None
    print("[PASS] 无命中返回空")


def test_session_isolation():
    """多会话隔离：不同 session 的记忆互不干扰。"""
    s = fresh()
    s.add_text("s1", "user", "会话1的海边日出")
    s.add_text("s2", "user", "会话2的雪山滑雪")
    h1, src1 = s.retrieve_text("s1", "海边")
    h2, src2 = s.retrieve_text("s2", "雪山")
    assert h1 and "海边" in h1[0]["c"]
    assert h2 and "雪山" in h2[0]["c"]
    # s1 不应搜到 s2 的内容
    h1_check, _ = s.retrieve_text("s1", "雪山")
    assert not h1_check or "雪山" not in h1_check[0]["c"]
    print("[PASS] 多会话隔离正确")


def test_build_context_sections():
    """上下文包含各功能段落，顺序正确。"""
    s = fresh()
    s.set_persona("s1", "角色设定")
    s.add_text("s1", "user", "海边日出")
    s.add_text("s1", "assistant", "知道了")
    ctx = s.build_context("s1", "还记得吗", recall=True)
    # 设定在最前，当前消息在最后
    assert ctx.index("【角色设定】") < ctx.index("【当前用户消息】")
    assert "【当前用户消息】" in ctx and "还记得吗" in ctx
    print("[PASS] 上下文段落顺序正确")


def test_memory_tool_json():
    """memory_tool 返回合法 JSON，含 results 字段。"""
    s = fresh()
    s.add_text("s1", "user", "海边日出")
    import json
    result = json.loads(s.memory_tool("s1", "海边"))
    assert "results" in result
    assert isinstance(result["results"], list)
    print("[PASS] memory_tool 返回合法 JSON")


def test_retrieve_all_types():
    """retrieve_all 跨类型返回，每项含 type 和 content。"""
    s = fresh()
    s.add_text("s1", "user", "海边日出")
    s.add_file("s1", "/a.md", "第1行", "海边日出地点")
    s.add_image("s1", "/a.png", "海边日出图", "海边")
    merged = s.retrieve_all("s1", "海边日出")
    assert len(merged) > 0
    for m in merged:
        assert "type" in m and "content" in m
        assert m["type"] in ("text", "file", "image")
    print("[PASS] retrieve_all 跨类型结构正确")


def test_should_recall_keyword():
    """should_recall 关键词触发（无 API 时关键词命中返回 True）。"""
    s = fresh()
    assert s.should_recall("还记得去海边吗") is True
    assert s.should_recall("之前说好的约定") is True
    print("[PASS] 关键词触发正确")


def test_store_memory_add_update_delete():
    """记忆条目增删改：add 新增、update 覆盖、delete 删除。"""
    s = fresh()
    s.store_memory("s1", "承诺", "约定去海边", cur=0)
    s.store_memory("s1", "承诺", "约定去海边", cur=1)  # 已存在，强化
    mem = s.t_comp["s1"]["mem"]
    assert len(mem) == 1, "重复内容不应重复存储"
    s.store_memory("s1", "承诺", "约定去海边", action="delete")
    assert len(s.t_comp["s1"]["mem"]) == 0, "delete 应删除"
    print("[PASS] 记忆条目增删改正确")


if __name__ == "__main__":
    test_retrieve_returns_tuple()
    test_retrieve_no_hit_returns_empty()
    test_session_isolation()
    test_build_context_sections()
    test_memory_tool_json()
    test_retrieve_all_types()
    test_should_recall_keyword()
    test_store_memory_add_update_delete()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n黑盒测试全部通过 ✅")
