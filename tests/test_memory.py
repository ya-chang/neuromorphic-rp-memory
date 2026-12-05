#!/usr/bin/env python3
"""memory_store 核心链路测试：活跃度驱动压缩、两级检索、多类型库、少token。"""
import os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore

MEM = "_test_memory"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


def test_inactive_no_compress():
    """未活跃不压缩：写入后不检索，压缩库应为空。"""
    s = fresh()
    for i in range(30):
        s.add_text("s1", "user", f"第{i}轮 约定去海边看日出")
        s.add_text("s1", "assistant", f"第{i}轮 少女嫌弃地答应")
    assert len(s.t_comp.get("s1", {}).get("sum", [])) == 0, "未活跃不应压缩"
    assert len(s.t_raw.get("s1", [])) == 60, "原文应全量保留"
    print("[PASS] 未活跃不压缩，原文全保留")


def test_active_compress_keeps_raw():
    """活跃压缩：命中达阈值触发压缩，原文仍保留。"""
    s = fresh()
    for i in range(30):
        s.add_text("s1", "user", f"第{i}轮 约定去海边看日出")
        s.add_text("s1", "assistant", f"第{i}轮 少女嫌弃地答应")
    for _ in range(3):
        s.retrieve_text("s1", "海边看日出")
    comp_sum = len(s.t_comp.get("s1", {}).get("sum", []))
    assert comp_sum >= 1, "命中3次应触发压缩"
    assert len(s.t_raw.get("s1", [])) == 60, "压缩后原文必须保留"
    print(f"[PASS] 活跃压缩生效，压缩摘要 {comp_sum} 条，原文 60 条保留")


def test_two_tier_retrieval_and_backfill():
    """两级检索：压缩库优先，原文兜底，命中回填。"""
    s = fresh()
    for i in range(30):
        s.add_text("s1", "user", f"第{i}轮 约定去海边看日出")
        s.add_text("s1", "assistant", f"第{i}轮 少女嫌弃地答应")
    h1, src1 = s.retrieve_text("s1", "第7轮用户说话的语气")
    assert src1 == "raw", "冷门细节首次应命中原文"
    # 再命中两次达到压缩阈值（COMPRESS_USE=3），触发压缩回填
    s.retrieve_text("s1", "第7轮用户说话的语气")
    s.retrieve_text("s1", "第7轮用户说话的语气")
    # 该区间已压缩，再查应命中压缩库
    h2, src2 = s.retrieve_text("s1", "第7轮用户说话的语气")
    assert src2 == "compressed", "达阈值压缩后应命中压缩库（回填生效）"
    print("[PASS] 两级检索：raw -> compressed，回填生效")


def test_file_and_image_lib():
    """文件库条目定位 + 图片库检索。"""
    s = fresh()
    s.add_file("s1", "/notes/角色设定.md", "第2章第5行", "剑灵少女怕雷")
    s.add_image("s1", "/img/avatar.png", "剑灵少女立绘", "立绘,少女")
    fh = s.retrieve_files("s1", "怕雷")
    assert fh and "第2章第5行" in fh[0]["l"], "文件库应返回定位条目"
    ih = s.retrieve_images("s1", "立绘")
    assert ih and "立绘" in ih[0]["d"], "图片库应返回描述条目"
    print("[PASS] 文件库条目定位 + 图片库检索正常")


def test_cross_type_retrieve():
    """纵向跨类型统一召回。"""
    s = fresh()
    s.add_text("s1", "user", "约定去海边看日出")
    s.add_file("s1", "/notes/lore.md", "第1章", "海边日出地点")
    s.add_image("s1", "/img/sea.png", "海边日出场景", "海边,日出")
    merged = s.retrieve_all("s1", "海边日出")
    types = {m["type"] for m in merged}
    assert "text" in types and "file" in types and "image" in types, "应跨类型召回"
    print(f"[PASS] 纵向跨类型召回：{types}")


def test_token_budget():
    """少 token 模式：设定与检索命中不裁，对话按预算裁剪。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女")
    for i in range(30):
        s.add_text("s1", "user", f"第{i}轮 约定去海边看日出")
        s.add_text("s1", "assistant", f"第{i}轮 少女嫌弃地答应")
    ctx = s.build_context("s1", "还记得去海边的约定吗",
                          recall=True, token_budget=500)
    assert "【角色设定】" in ctx, "设定永不裁"
    assert len(ctx) // 2 <= 500, "应在 token 预算内"
    print(f"[PASS] 少token模式：token估算 {len(ctx)//2}，设定保留")


def test_md_export():
    """MD 导出格式。"""
    s = fresh()
    s.set_persona("s1", "测试角色")
    s.add_text("s1", "user", "约定去海边")
    md = s.export_md("s1")
    assert "# s1" in md and "## 摘要" in md and "## 记忆" in md
    print("[PASS] MD 导出格式正常")


if __name__ == "__main__":
    test_inactive_no_compress()
    test_active_compress_keeps_raw()
    test_two_tier_retrieval_and_backfill()
    test_file_and_image_lib()
    test_cross_type_retrieve()
    test_token_budget()
    test_md_export()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n全部测试通过 ✅")
