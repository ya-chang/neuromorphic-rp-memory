#!/usr/bin/env python3
"""白盒测试：直接测试内部函数与算法逻辑，验证 NMAFC 魔改核心正确性。"""
import os, shutil, sys, math

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore, TAU_CORE, TAU_ACTIVE, TAU_EPHEMERAL
from config import LAMBDA_ACTIVE, ETA, K_PROMOTE, REM_INTERVAL

MEM = "_test_whitebox"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


def test_decay_formula():
    """验证衰减公式 w = e^(-λ_eff·Δt)，λ_eff = λ_base·e^(-η·k)。"""
    s = fresh()
    # Core 永不衰减
    assert s._decay(TAU_CORE, 0, 0, 100) == 1.0
    # Active 衰减：k=0, Δt=10
    w = s._decay(TAU_ACTIVE, 0, 0, 10)
    expected = math.exp(-LAMBDA_ACTIVE * 10)
    assert abs(w - expected) < 0.001, f"衰减公式错误: {w} vs {expected}"
    # k 越大衰减越慢
    w_k5 = s._decay(TAU_ACTIVE, 5, 0, 10)
    w_k0 = s._decay(TAU_ACTIVE, 0, 0, 10)
    assert w_k5 > w_k0, "k 越大衰减应越慢（权重应更高）"
    print(f"[PASS] 衰减公式正确：k=0→w={w_k0:.4f}, k=5→w={w_k5:.4f}")


def test_ltp_reinforcement():
    """验证 LTP：命中后 w=1.0, k+1, lr=当前轮次。"""
    s = fresh()
    item = {"w": 0.3, "k": 2, "lr": 5, "tau": TAU_ACTIVE}
    s._ltp(item, 10)
    assert item["w"] == 1.0, "LTP 后 w 应为 1.0"
    assert item["k"] == 3, "LTP 后 k 应 +1"
    assert item["lr"] == 10, "LTP 后 lr 应重置"
    print("[PASS] LTP 强化逻辑正确")


def test_consolidate_promotion():
    """验证巩固晋升：k≥K_PROMOTE 且轮次达 REM_INTERVAL 倍数时 Active→Core。"""
    s = fresh()
    s.t_comp["s1"] = {"sum": [
        {"c": "测试", "k": K_PROMOTE, "tau": TAU_ACTIVE, "lr": 0},
        {"c": "不够", "k": K_PROMOTE - 1, "tau": TAU_ACTIVE, "lr": 0},
        {"c": "已Core", "k": 5, "tau": TAU_CORE, "lr": 0},
    ], "mem": []}
    # 写入原文使轮次达 REM_INTERVAL 倍数（10轮，不触发梦境）
    for i in range(REM_INTERVAL):
        s.add_text("s1", "user", f"第{i}轮")
        s.add_text("s1", "assistant", f"第{i}轮")
    s._consolidate("s1")
    items = s.t_comp["s1"]["sum"]
    assert items[0]["tau"] == TAU_CORE, "k 达标应晋升 Core"
    assert items[1]["tau"] == TAU_ACTIVE, "k 不达标不晋升"
    assert items[2]["tau"] == TAU_CORE, "Core 保持 Core"
    print("[PASS] 巩固晋升逻辑正确")


def test_score_weighting():
    """验证排序评分：高活跃度（高 k、高 w）得分更高。"""
    s = fresh()
    cur = 100
    vec_q = s.embed("海边日出")
    terms = {"海边", "日出"}
    high_k = {"c": "海边日出计划", "k": 10, "tau": TAU_ACTIVE, "lr": 100, "imp": 5}
    low_k = {"c": "海边日出计划", "k": 0, "tau": TAU_ACTIVE, "lr": 0, "imp": 5}
    core = {"c": "海边日出计划", "k": 0, "tau": TAU_CORE, "lr": 0, "imp": 5}
    sc_high = s._score(high_k["c"], terms, vec_q, high_k, cur)
    sc_low = s._score(low_k["c"], terms, vec_q, low_k, cur)
    sc_core = s._score(core["c"], terms, vec_q, core, cur)
    assert sc_high > sc_low, "高 k 应得分更高"
    assert sc_core >= sc_low, "Core 不衰减应不低于低活跃"
    print(f"[PASS] 排序评分正确：高k={sc_high:.2f} > 低k={sc_low:.2f}, Core={sc_core:.2f}")


def test_find_gap():
    """验证原文区间查找：已压缩区间跳过，未压缩区间正确返回。"""
    s = fresh()
    for i in range(10):
        s.add_text("s1", "user", f"第{i}轮")
    s.t_comp["s1"] = {"sum": [{"from": 1, "to": 4}], "mem": []}
    # 查找未压缩区间
    start, end = s._find_gap("s1", 6)
    assert start == 5 and end == 10, f"应返回 [5,10], 实际 [{start},{end}]"
    # 查找已压缩区间
    start, end = s._find_gap("s1", 3)
    assert start is None, "已压缩区间应返回 None"
    print("[PASS] 原文区间查找正确")


def test_embed_deterministic():
    """验证本地向量确定性：同文本同向量，不同文本不同向量。"""
    s = fresh()
    v1 = s.embed("海边看日出")
    v2 = s.embed("海边看日出")
    v3 = s.embed("完全不同的内容")
    assert v1 == v2, "同文本向量应一致"
    assert v1 != v3, "不同文本向量应不同"
    assert len(v1) == 256, "向量维度应为 256"
    print("[PASS] 本地向量确定性正确")


if __name__ == "__main__":
    test_decay_formula()
    test_ltp_reinforcement()
    test_consolidate_promotion()
    test_score_weighting()
    test_find_gap()
    test_embed_deterministic()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n白盒测试全部通过 ✅")
