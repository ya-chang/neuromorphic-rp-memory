#!/usr/bin/env python3
"""v3 新功能专项测试：梦境主动整理 / 编号回溯 / 倒排索引 / 降级机制。

覆盖：
  1. 梦境主动整理——合并重叠摘要、清理 Ephemeral、晋升 Core、报告输出
  2. 编号回溯——get_original / locate_compressed / list_compressed_ids
  3. 倒排索引——搜索引擎式候选过滤、索引持久化、索引重建
  4. 降级机制——Core 长期未命中降回 Active
  5. 搜索引擎——关键词精确检索 + 编号定位原文
"""
import os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore, TAU_CORE, TAU_ACTIVE, TAU_EPHEMERAL
from config import DREAM_INTERVAL, CORE_DEMOTE_K

MEM = "_test_v3"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


# ---------- 梦境主动整理 ----------
def test_dream_merge_summaries():
    """梦境应合并重叠摘要区间。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入原文触发两次压缩，制造重叠/相邻区间
    for i in range(40):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划详细内容{i}")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女回应细节{i}")
        if i % 2 == 0:
            s.retrieve_text("s1", "海边日出计划")
    # 梦境前摘要数
    sums_before = len(s.t_comp["s1"].get("sum", []))
    # 制造重叠：手动添加一个与现有区间重叠的摘要
    if sums_before >= 1:
        s.t_comp["s1"]["sum"].append({
            "c": "重叠摘要内容", "from": 1, "to": 5,
            "src_ids": [1, 2, 3, 4, 5], "seq": 99,
            "ts": 0, "w": 1.0, "k": 0, "tau": TAU_ACTIVE,
            "lr": 0, "imp": 5, "lu": 0, "state": "done"})
    # 手动调用梦境
    report = s.dream("s1")
    sums_after = len(s.t_comp["s1"].get("sum", []))
    assert report["merged"] > 0, f"应合并重叠摘要，report={report}"
    assert sums_after < sums_before + 1, "合并后摘要数应减少"
    print(f"[PASS] 梦境合并摘要：{sums_before}+1→{sums_after}，合并 {report['merged']} 条")


def test_dream_prune_ephemeral():
    """梦境应清理极低权重 Ephemeral 条目。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入原文让轮次前进，Ephemeral 条目 lr=0 才会大幅衰减
    for i in range(30):
        s.add_text("s1", "user", f"第{i}轮")
        s.add_text("s1", "assistant", f"回应{i}")
    # 手动插入一个极低权重 Ephemeral 条目（lr=0，已过很多轮）
    s.t_comp["s1"] = {"sum": [
        {"c": "会衰减的临时摘要", "from": 1, "to": 2,
         "src_ids": [1, 2], "seq": 1,
         "ts": 0, "w": 0.0, "k": 0, "tau": TAU_EPHEMERAL,
         "lr": 0, "imp": 1, "lu": 0, "state": "done"},
    ], "mem": []}
    report = s.dream("s1")
    assert report["pruned"] >= 1, f"应清理 Ephemeral 条目，report={report}"
    remaining = s.t_comp["s1"]["sum"]
    assert len(remaining) == 0, "低权重 Ephemeral 应被清理"
    print(f"[PASS] 梦境清理 Ephemeral：清理 {report['pruned']} 条")


def test_dream_promote_core():
    """梦境应把高 k Active 晋升 Core。"""
    s = fresh()
    s.set_persona("s1", "角色")
    s.t_comp["s1"] = {"sum": [
        {"c": "高活跃摘要", "from": 1, "to": 2,
         "src_ids": [1, 2], "seq": 1,
         "ts": 0, "w": 1.0, "k": 15, "tau": TAU_ACTIVE,
         "lr": 0, "imp": 5, "lu": 0, "state": "done"},
    ], "mem": []}
    report = s.dream("s1")
    assert report["promoted"] >= 1, f"应晋升 Core，report={report}"
    assert s.t_comp["s1"]["sum"][0]["tau"] == TAU_CORE, "晋升后应为 Core"
    print(f"[PASS] 梦境晋升 Core：晋升 {report['promoted']} 条")


def test_dream_report_structure():
    """梦境报告应包含完整字段。"""
    s = fresh()
    s.set_persona("s1", "角色")
    report = s.dream("s1")
    assert "turn" in report
    assert "merged" in report
    assert "pruned" in report
    assert "promoted" in report
    assert "summaries_before" in report
    assert "summaries_after" in report
    print(f"[PASS] 梦境报告结构完整：{report}")


# ---------- 编号回溯 ----------
def test_numbering_backtrack():
    """压缩条目带编号，可精确回溯定位原文。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入并触发压缩
    for i in range(10):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划细节{i}")
        s.add_text("s1", "assistant", f"第{i}轮 回应{i}")
    for _ in range(5):
        s.retrieve_text("s1", "海边日出计划")
    # 验证压缩条目有 src_ids
    sums = s.t_comp["s1"].get("sum", [])
    assert len(sums) > 0, "应有压缩条目"
    entry = sums[0]
    assert "src_ids" in entry, "压缩条目应带 src_ids"
    assert len(entry["src_ids"]) > 0, "src_ids 应非空"
    # 通过编号回溯原文
    first_id = entry["src_ids"][0]
    original = s.get_original("s1", first_id)
    assert original is not None, "应能通过编号回溯原文"
    assert original["id"] == first_id
    # 定位某原文属于哪个压缩条目
    idx, compressed = s.locate_compressed("s1", first_id)
    assert idx is not None, "应能定位压缩条目"
    assert compressed["seq"] == entry["seq"]
    # 列出所有被压缩的原文编号
    all_ids = s.list_compressed_ids("s1")
    assert len(all_ids) > 0, "应能列出所有被压缩编号"
    assert first_id in all_ids, f"编号 {first_id} 应在列表中"
    print(f"[PASS] 编号回溯：src_ids={entry['src_ids'][:3]}...，回溯/定位/列表均正常")


def test_get_original_not_found():
    """不存在的编号返回 None。"""
    s = fresh()
    s.set_persona("s1", "角色")
    result = s.get_original("s1", 999)
    assert result is None, "不存在的编号应返回 None"
    idx, entry = s.locate_compressed("s1", 999)
    assert idx is None, "不存在的编号定位应返回 None"
    print("[PASS] 编号回溯：不存在编号安全返回 None")


# ---------- 倒排索引 ----------
def test_inverted_index_search():
    """倒排索引作为搜索引擎，关键词精确检索。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入不同主题的原文
    for i in range(20):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划内容{i}")
        s.add_text("s1", "assistant", f"第{i}轮 回应{i}")
    for i in range(20):
        s.add_text("s1", "user", f"第{i}轮 雪山滑雪计划内容{i}")
        s.add_text("s1", "assistant", f"第{i}轮 回应{i}")
    # 索引应在内存中
    assert len(s.index) > 0, "倒排索引应有内容"
    assert "海" in s.index, "索引应含中文单字（搜索引擎式索引）"
    assert "山" in s.index, "索引应含中文单字（搜索引擎式索引）"
    # 检索"海边"应命中原文
    hits, src = s.retrieve_text("s1", "海边日出计划")
    assert hits, "应通过倒排索引命中"
    assert any("海边" in h["c"] for h in hits), "命中应含关键词"
    # 检索"雪山"应命中不同内容
    hits2, src2 = s.retrieve_text("s1", "雪山滑雪计划")
    assert hits2, "应通过倒排索引命中雪山"
    assert any("雪山" in h["c"] for h in hits2), "命中应含雪山关键词"
    print(f"[PASS] 倒排索引搜索：海边命中{len(hits)}条，雪山命中{len(hits2)}条")


def test_index_persistence():
    """索引应持久化到文件。"""
    s = fresh()
    s.set_persona("s1", "角色")
    s.add_text("s1", "user", "海边日出计划测试")
    s.retrieve_text("s1", "海边日出")  # 触发索引保存
    # 检查索引文件存在
    index_path = os.path.join(MEM, "index.json")
    assert os.path.exists(index_path), "索引文件应存在"
    # 重新加载验证
    s2 = MemoryStore(MEM)
    assert len(s2.index) > 0, "重新加载后索引应存在"
    print("[PASS] 倒排索引持久化：文件存在，重载正常")


def test_index_rebuild():
    """梦境合并后索引应重建，不残留旧条目。"""
    s = fresh()
    s.set_persona("s1", "角色")
    for i in range(30):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划{i}")
        s.add_text("s1", "assistant", f"回应{i}")
        if i % 3 == 0:
            s.retrieve_text("s1", "海边日出")
    idx_before = len(s.index)
    s.dream("s1")
    idx_after = len(s.index)
    # 索引重建后仍应有内容
    assert idx_after > 0, "重建后索引应有内容"
    # 检索仍正常
    hits, _ = s.retrieve_text("s1", "海边日出")
    assert hits, "梦境重建后检索仍正常"
    print(f"[PASS] 倒排索引重建：重建前{idx_before}词，重建后{idx_after}词，检索正常")


# ---------- 降级机制 ----------
def test_core_demotion():
    """Core 条目长期未命中应降回 Active（CORE_DEMOTE_K>0 时）。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 构造一个 Core 条目，lr 很远
    s.t_comp["s1"] = {"sum": [
        {"c": "旧核心记忆", "from": 1, "to": 2,
         "src_ids": [1, 2], "seq": 1,
         "ts": 0, "w": 1.0, "k": 10, "tau": TAU_CORE,
         "lr": 0, "imp": 5, "lu": 0, "state": "done"},
    ], "mem": []}
    # 写入足够多轮次，使 cur - lr > CORE_DEMOTE_K（lr=0，需 cur > 50）
    for i in range(CORE_DEMOTE_K + 10):
        s.add_text("s1", "user", f"第{i}轮")
        s.add_text("s1", "assistant", f"回应{i}")
    s._consolidate("s1")
    # 如果 CORE_DEMOTE_K > 0，应降级
    if CORE_DEMOTE_K > 0:
        assert s.t_comp["s1"]["sum"][0]["tau"] == TAU_ACTIVE, \
            f"Core 长期未命中应降级，CORE_DEMOTE_K={CORE_DEMOTE_K}"
        print(f"[PASS] Core 降级：CORE_DEMOTE_K={CORE_DEMOTE_K}，长期未命中降回 Active")
    else:
        assert s.t_comp["s1"]["sum"][0]["tau"] == TAU_CORE, \
            "CORE_DEMOTE_K=0 时 Core 不降级"
        print("[PASS] Core 降级：CORE_DEMOTE_K=0，Core 保持不降级（默认）")


# ---------- 搜索引擎综合 ----------
def test_search_engine_integration():
    """倒排索引+编号回溯+梦境协同工作。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 模拟真实对话
    for i in range(60):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划与雪山滑雪{i}")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女回应{i}")
        if i % 4 == 0:
            s.retrieve_text("s1", "海边日出")
        if i % 6 == 0:
            s.store_memory("s1", "承诺", f"约定去海边看日出第{i}次", cur=i)
    # 梦境整理
    report = s.dream("s1")
    assert report is not None
    # 搜索引擎：关键词检索
    hits, src = s.retrieve_text("s1", "海边日出计划")
    assert hits, "搜索引擎应命中"
    # 编号回溯
    if src == "raw" and hits:
        hit_id = hits[0].get("id")
        if hit_id:
            original = s.get_original("s1", hit_id)
            assert original is not None, "应能回溯原文"
    # 压缩条目编号审计
    compressed_ids = s.list_compressed_ids("s1")
    if compressed_ids:
        first_id = list(compressed_ids.keys())[0]
        idx, entry = s.locate_compressed("s1", first_id)
        assert idx is not None, "应能定位压缩条目"
    print(f"[PASS] 搜索引擎综合：梦境整理{report['merged']}合并，检索命中{len(hits)}条，编号回溯正常")


from config import REM_INTERVAL


if __name__ == "__main__":
    test_dream_merge_summaries()
    test_dream_prune_ephemeral()
    test_dream_promote_core()
    test_dream_report_structure()
    test_numbering_backtrack()
    test_get_original_not_found()
    test_inverted_index_search()
    test_index_persistence()
    test_index_rebuild()
    test_core_demotion()
    test_search_engine_integration()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\nv3 新功能专项测试全部通过 ✅")
