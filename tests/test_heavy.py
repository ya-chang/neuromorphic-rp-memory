#!/usr/bin/env python3
"""重度测试：大数据量、性能压力、长时间运行稳定性。"""
import os, shutil, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore

MEM = "_test_heavy"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


def test_large_conversation():
    """超长对话（500 轮 = 1000 条消息），验证压缩与检索性能。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女")
    t0 = time.time()
    for i in range(500):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划，讨论带相机零食和天气安排细节")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女嘴上嫌弃但逐条回应补充")
    t_write = time.time() - t0
    # 触发多次回忆
    t1 = time.time()
    for _ in range(20):
        s.retrieve_text("s1", "海边日出计划")
    t_retrieve = time.time() - t1
    # 构建上下文
    t2 = time.time()
    ctx = s.build_context("s1", "还记得去海边的约定吗", recall=True, token_budget=2000)
    t_context = time.time() - t2

    # 原文库有轮转上限，验证不超过上限且保留最近条目
    assert len(s.t_raw["s1"]) <= 500, "原文库不应超过轮转上限"
    assert len(s.t_raw["s1"]) >= 250, "原文库应保留足够条目（上限一半+近期）"
    # 验证最后写入的消息 id 最大（轮转保留最近的）
    ids = [m["id"] for m in s.t_raw["s1"]]
    assert max(ids) == 1000, f"最后一条原文 id 应为 1000，实际 {max(ids)}"
    assert t_write < 30, f"写入 1000 条耗时 {t_write:.1f}s 过长"
    assert t_retrieve < 10, f"20 次检索耗时 {t_retrieve:.1f}s 过长"
    assert t_context < 5, f"上下文构建耗时 {t_context:.1f}s 过长"
    print(f"[PASS] 超长对话500轮：写入{t_write:.1f}s, 检索20次{t_retrieve:.1f}s, 上下文{t_context:.1f}s")


def test_many_memories():
    """大量记忆条目（500 条），验证检索排序性能。"""
    s = fresh()
    for i in range(500):
        s.store_memory("s1", "设定", f"第{i}条设定内容关于海边日出计划的细节{i}", cur=i)
    t0 = time.time()
    hits, _ = s.retrieve_text("s1", "海边日出计划细节")
    t = time.time() - t0
    assert hits
    assert t < 5, f"500 条记忆检索耗时 {t:.1f}s 过长"
    print(f"[PASS] 500 条记忆检索：{t:.2f}s，返回 {len(hits)} 条")


def test_multi_session_heavy():
    """多会话重度：20 个会话各 100 轮，验证隔离与性能。"""
    s = fresh()
    t0 = time.time()
    for sid_i in range(20):
        sid = f"s{sid_i}"
        s.set_persona(sid, f"角色{sid_i}")
        for i in range(100):
            s.add_text(sid, "user", f"第{i}轮 海边日出计划{sid_i}")
            s.add_text(sid, "assistant", f"回应{sid_i}_{i}")
    t_write = time.time() - t0
    # 每个会话检索一次
    t1 = time.time()
    for sid_i in range(20):
        s.retrieve_text(f"s{sid_i}", "海边日出")
    t_retrieve = time.time() - t1
    assert t_write < 30, f"20会话×100轮写入耗时 {t_write:.1f}s 过长"
    assert t_retrieve < 10, f"20会话检索耗时 {t_retrieve:.1f}s 过长"
    print(f"[PASS] 多会话重度：写入{t_write:.1f}s, 检索20会话{t_retrieve:.1f}s")


def test_long_running_stability():
    """长时间运行稳定性：200 次检索+写入循环，验证无内存泄漏/崩溃。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女")
    for i in range(200):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划和雪山滑雪都有提到")
        s.add_text("s1", "assistant", f"回应{i}")
        # 交替检索不同内容
        if i % 2 == 0:
            s.retrieve_text("s1", "海边日出")
        else:
            s.retrieve_text("s1", "雪山滑雪")
    # 最终验证状态正常
    ctx = s.build_context("s1", "还记得吗", recall=True)
    assert "【角色设定】" in ctx
    md = s.export_md("s1")
    assert "# s1" in md
    print(f"[PASS] 长时间运行稳定：200 轮检索+写入循环无异常")


def test_file_and_image_heavy():
    """大量文件和图片条目，验证跨类型检索性能。"""
    s = fresh()
    for i in range(300):
        s.add_file("s1", f"/notes/{i}.md", f"第{i}行", f"海边日出相关文件内容{i}")
        s.add_image("s1", f"/img/{i}.png", f"海边日出图片描述{i}", "海边,日出")
    t0 = time.time()
    fh = s.retrieve_files("s1", "海边日出文件")
    ih = s.retrieve_images("s1", "海边日出图片")
    merged = s.retrieve_all("s1", "海边日出")
    t = time.time() - t0
    assert fh and ih and merged
    assert t < 10, f"600 条文件/图片检索耗时 {t:.1f}s 过长"
    print(f"[PASS] 文件/图片重度：300文件+300图片检索{t:.2f}s")


if __name__ == "__main__":
    test_large_conversation()
    test_many_memories()
    test_multi_session_heavy()
    test_long_running_stability()
    test_file_and_image_heavy()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n重度测试全部通过 ✅")
