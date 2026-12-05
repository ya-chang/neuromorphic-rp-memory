#!/usr/bin/env python3
"""冒烟测试：快速验证系统基本可用，核心链路无阻断性缺陷。"""
import os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore

MEM = "_test_smoke"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


def test_init_and_persona():
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女")
    assert s.per["s1"] == "你是傲娇剑灵少女"
    print("[PASS] 初始化与角色设定正常")


def test_add_and_retrieve():
    s = fresh()
    s.add_text("s1", "user", "约定去海边看日出")
    s.add_text("s1", "assistant", "哼，知道了")
    hits, src = s.retrieve_text("s1", "海边看日出")
    assert hits and src == "raw", "应能检索到原文"
    print("[PASS] 写入与检索正常")


def test_build_context():
    s = fresh()
    s.set_persona("s1", "测试角色")
    s.add_text("s1", "user", "你好")
    ctx = s.build_context("s1", "还记得吗", recall=True)
    assert "【角色设定】" in ctx and "【当前用户消息】" in ctx
    print("[PASS] 上下文构建正常")


def test_multi_type():
    s = fresh()
    s.add_file("s1", "/a.md", "第1行", "摘要A")
    s.add_image("s1", "/a.png", "描述A", "标签A")
    assert s.retrieve_files("s1", "摘要A")
    assert s.retrieve_images("s1", "描述A")
    print("[PASS] 多类型库正常")


def test_md_export():
    s = fresh()
    s.set_persona("s1", "角色")
    s.add_text("s1", "user", "测试")
    md = s.export_md("s1")
    assert "# s1" in md
    print("[PASS] MD 导出正常")


if __name__ == "__main__":
    test_init_and_persona()
    test_add_and_retrieve()
    test_build_context()
    test_multi_type()
    test_md_export()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n冒烟测试全部通过 ✅")
