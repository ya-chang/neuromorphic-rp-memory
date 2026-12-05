#!/usr/bin/env python3
"""综合测试：全部功能集成验证，多类型 + 多会话 + 回忆 + 预算 + 导出联动。"""
import os, shutil, sys, json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore

MEM = "_test_comprehensive"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


def test_full_integration():
    """全功能联动：设定 + 文字 + 文件 + 图片 + 回忆 + 预算 + 导出。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女，语气带嫌弃但心软")
    # 文字
    for i in range(30):
        s.add_text("s1", "user", f"第{i}轮 约定去海边看日出，带相机和零食")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女嘴上嫌弃但认真记下")
    # 文件
    s.add_file("s1", "/notes/设定.md", "第2章第5行", "剑灵少女怕雷，喜欢海边")
    s.add_file("s1", "/notes/行程.md", "第1章", "海边日出行程安排")
    # 图片
    s.add_image("s1", "/img/sea.png", "海边日出场景图", "海边,日出")
    s.add_image("s1", "/img/girl.png", "剑灵少女立绘", "立绘,少女")
    # 触发回忆
    for _ in range(4):
        s.retrieve_text("s1", "海边日出")
    # 构建上下文（含所有类型 + 回忆）
    ctx = s.build_context("s1", "还记得去海边的约定吗", recall=True,
                          token_budget=2000, types=("text", "file", "image"))
    assert "【角色设定】" in ctx
    assert "【相关记忆】" in ctx or "【相关文件】" in ctx or "【相关图片】" in ctx
    assert "【当前用户消息】" in ctx
    # 跨类型召回
    merged = s.retrieve_all("s1", "海边日出")
    types = {m["type"] for m in merged}
    assert "text" in types
    # 工具函数
    tool_result = json.loads(s.memory_tool("s1", "海边日出"))
    assert "results" in tool_result
    # MD 导出
    md = s.export_md("s1")
    assert "# s1" in md and "## 摘要" in md and "## 记忆" in md
    assert "## 文件" in md and "## 图片" in md
    print("[PASS] 全功能集成联动正常")


def test_multi_session_parallel():
    """多会话并行：不同角色各自独立记忆，互不串扰。"""
    s = fresh()
    s.set_persona("s1", "傲娇剑灵少女")
    s.set_persona("s2", "温柔狐仙")
    for i in range(20):
        s.add_text("s1", "user", f"s1第{i}轮 海边日出计划")
        s.add_text("s1", "assistant", f"s1第{i}轮 剑灵少女回应")
        s.add_text("s2", "user", f"s2第{i}轮 森林露营计划")
        s.add_text("s2", "assistant", f"s2第{i}轮 狐仙回应")
    # s1 回忆海边，不应串到 s2 的森林（补足检索触发压缩）
    for _ in range(4):
        s.retrieve_text("s1", "海边日出")
    h1, _ = s.retrieve_text("s1", "海边日出")
    assert h1 and all("海边" in h["c"] for h in h1)
    # s2 回忆森林
    for _ in range(4):
        s.retrieve_text("s2", "森林露营")
    h2, _ = s.retrieve_text("s2", "森林露营")
    assert h2 and all("森林" in h["c"] for h in h2)
    # 导出各自独立（压缩后才有内容可导出）
    md1 = s.export_md("s1")
    md2 = s.export_md("s2")
    assert "海边" in md1, "s1 导出应含海边"
    assert "森林" not in md1, "s1 导出不应串入森林"
    assert "森林" in md2, "s2 导出应含森林"
    assert "海边" not in md2, "s2 导出不应串入海边"
    print("[PASS] 多会话并行隔离正确")


def test_recall_with_all_types_in_context():
    """回忆时所有类型都进入上下文，按预算裁剪。"""
    s = fresh()
    s.set_persona("s1", "测试角色")
    for i in range(50):
        s.add_text("s1", "user", f"第{i}轮 海边日出和森林露营都有")
        s.add_text("s1", "assistant", f"第{i}轮 回应")
    s.add_file("s1", "/a.md", "第1行", "海边日出地点")
    s.add_image("s1", "/a.png", "海边日出图", "海边")
    ctx = s.build_context("s1", "海边日出", recall=True,
                          token_budget=800, types=("text", "file", "image"))
    assert est(ctx) <= 800
    assert "【角色设定】" in ctx
    print(f"[PASS] 多类型回忆上下文在预算内（{est(ctx)} tokens）")


def est(text):
    cn = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
    return max(1, int(cn / 1.5 + (len(text) - cn) / 4))


def test_compression_backfill_cycle():
    """压缩-回填循环：原文命中压缩后，二次命中压缩库。"""
    s = fresh()
    for i in range(30):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划")
        s.add_text("s1", "assistant", f"第{i}轮 回应")
    # 第一次冷门细节命中原文
    h1, src1 = s.retrieve_text("s1", "第7轮用户说话的语气")
    assert src1 == "raw"
    # 补足命中触发压缩
    for _ in range(3):
        s.retrieve_text("s1", "第7轮用户说话的语气")
    # 再查应命中压缩库
    h2, src2 = s.retrieve_text("s1", "第7轮用户说话的语气")
    assert src2 == "compressed"
    print("[PASS] 压缩-回填循环完整")


if __name__ == "__main__":
    test_full_integration()
    test_multi_session_parallel()
    test_recall_with_all_types_in_context()
    test_compression_backfill_cycle()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n综合测试全部通过 ✅")
