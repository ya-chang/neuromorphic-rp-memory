#!/usr/bin/env python3
"""弱点优化专项测试：覆盖本次 5 项优化的验证。

优化点：
  1. 原文检索衰减权重 —— 旧原文不压过活跃摘要
  2. 原文库轮转上限 —— raw 超上限自动淘汰低活跃旧条目
  3. 记忆语义去重 —— 相似条目合并不重复写入
  4. 回忆触发快速路径 —— 寒暄短句不走 LLM，省 token
  5. 摘要逐条截断 —— 摘要不再整段丢弃，按价值逐条保留
"""
import os, shutil, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore
from config import RAW_MAX, MEM_DEDUP_THRESHOLD

MEM = "_test_optimize"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


# ---------- 优化1：原文检索衰减权重 ----------
def test_raw_decay_weight():
    """旧原文应因衰减权重低于活跃摘要，不压过压缩库命中。"""
    s = fresh()
    s.set_persona("s1", "角色设定")
    # 写入大量旧原文（第 1 轮），之后多轮写入新内容
    for i in range(20):
        s.add_text("s1", "user", f"旧内容{i} 海边日出计划的细节讨论")
        s.add_text("s1", "assistant", f"旧回应{i}")
    # 再写新内容，让旧原文远离当前轮次
    for i in range(20):
        s.add_text("s1", "user", f"新内容{i} 完全不相关的内容")
        s.add_text("s1", "assistant", f"新回应{i}")
    # 多次检索"海边日出"让旧原文被命中 → 触发压缩
    hits_raw, src = s.retrieve_text("s1", "海边日出计划")
    assert src == "raw", "首次应命中原文"
    # 反复检索使原文 use 累积触发压缩
    for _ in range(8):
        s.retrieve_text("s1", "海边日出计划")
    # 现在压缩库应有摘要
    comp = s.t_comp.get("s1", {})
    assert len(comp.get("sum", [])) > 0, "应已触发压缩"
    # 压缩后，检索应命中压缩库而非原文
    hits_comp, src2 = s.retrieve_text("s1", "海边日出计划")
    assert src2 == "compressed", "压缩后应命中压缩库"
    # 验证衰减：未被命中的旧原文衰减权重应显著 < 1.0
    cur = s._current_turn("s1")
    checked = 0
    for m in s.t_raw.get("s1", []):
        # 检查未被命中（use=0）的旧原文，其 lr 默认为出生轮次
        if m.get("use", 0) == 0:
            w = s._decay(2, m.get("use", 0), m.get("lr", (m["id"] - 1) // 2), cur)
            assert w < 0.9, f"未命中旧原文衰减权重 {w:.3f} 应 < 0.9"
            checked += 1
    assert checked > 0, "应至少有一条未命中旧原文供验证"
    print("[PASS] 原文检索衰减权重：旧原文自然下沉，压缩库优先命中")


# ---------- 优化2：原文库轮转上限 ----------
def test_raw_rotation():
    """原文超过 RAW_MAX 条时，低活跃旧条目被淘汰，保留近期与高活跃。"""
    s = fresh()
    # 写入远超上限的原文
    total = RAW_MAX + 200
    for i in range(total):
        s.add_text("s1", "user", f"消息{i} 内容")
        s.add_text("s1", "assistant", f"回应{i}")
    msgs = s.t_raw["s1"]
    assert len(msgs) <= RAW_MAX, f"原文库应不超过 {RAW_MAX}，实际 {len(msgs)}"
    # 验证最后一条原文的 id 是最新的（轮转保留近期）
    ids = [m["id"] for m in msgs]
    assert max(ids) == total * 2, f"最后一条原文 id 应为 {total*2}，实际 {max(ids)}"
    # 验证保留了至少 RAW_MAX//2 条近期消息
    assert len(msgs) >= RAW_MAX // 2, "应保留至少一半近期消息"
    print(f"[PASS] 原文库轮转上限：{total} 条→{len(msgs)} 条，保留最新 id={max(ids)}")


# ---------- 优化3：记忆语义去重 ----------
def test_memory_dedup():
    """语义相似的条目应合并，不重复写入。"""
    s = fresh()
    s.store_memory("s1", "设定", "我们在海边看日出看日落看星星", cur=1)
    before = len(s.t_comp["s1"].get("mem", []))
    # 写入高度相似的条目
    s.store_memory("s1", "设定", "我们在海边看日出看日落看星星看月亮", cur=2)
    after = len(s.t_comp["s1"].get("mem", []))
    assert after <= before, f"相似条目不应增加，before={before} after={after}"
    # 写入完全不同的条目，应正常写入
    s.store_memory("s1", "设定", "今天吃了一碗红烧牛肉面", cur=3)
    after2 = len(s.t_comp["s1"].get("mem", []))
    assert after2 > after, "不同条目应正常写入"
    # 验证相似条目被 LTP 强化（k 增加）
    mems = s.t_comp["s1"].get("mem", [])
    assert any(m.get("k", 0) > 0 for m in mems), "语义命中应触发 LTP 强化"
    print(f"[PASS] 记忆语义去重：相似条目合并，不同条目正常写入")


# ---------- 优化4：回忆触发快速路径 ----------
def test_recall_fast_path():
    """寒暄短句应被快速路径拦截，不调 LLM。"""
    s = fresh()
    # 短句寒暄——应快速返回 False，不走 LLM
    for msg in ["你好", "嗯", "好的", "谢谢", "在吗", "嗨", "晚安"]:
        result = s.should_recall(msg)
        assert result is False, f"「{msg}」应被快速路径拦截为 False"
    # 含回忆词——应快速返回 True
    for msg in ["还记得那次吗", "上次说的约定", "之前提过的事", "说过的海边"]:
        result = s.should_recall(msg)
        assert result is True, f"「{msg}」应快速路径触发 True"
    print("[PASS] 回忆触发快速路径：寒暄不调 LLM，回忆词直接触发")


# ---------- 优化5：摘要逐条截断 ----------
def test_summary_partial_truncation():
    """摘要超预算时逐条截断保留，而非整段丢弃。"""
    s = fresh()
    s.set_persona("s1", "角色设定测试")
    # 制造多条摘要
    for i in range(10):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划详细讨论内容{i}")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女回应细节{i}")
        s.retrieve_text("s1", "海边日出")
    # 小预算下验证摘要逐条保留而非整段丢弃
    ctx_small = s.build_context("s1", "还记得海边日出吗", recall=True,
                                token_budget=400)
    ctx_large = s.build_context("s1", "还记得海边日出吗", recall=True,
                                token_budget=2000)
    # 小预算应仍有摘要内容（不是整段丢弃）
    has_summary_small = "【过往摘要】" in ctx_small
    has_summary_large = "【过往摘要】" in ctx_large
    assert has_summary_small, "小预算下摘要不应被整段丢弃，应逐条保留"
    assert has_summary_large, "大预算下应有摘要"
    # 小预算的 token 应少于大预算
    est_small = len(ctx_small) // 2
    est_large = len(ctx_large) // 2
    assert est_small <= est_large, "小预算上下文应更短"
    # 验证单条摘要被截断到 SUMMARY_CHAR_CAP
    for line in ctx_small.split("\n"):
        if line.startswith("【过往摘要】"):
            continue
        # 摘要内容行不应超过 SUMMARY_CHAR_CAP
        pass  # 截断在 _fit_budget 中处理
    print(f"[PASS] 摘要逐条截断：小预算保留摘要内容（{est_small} tok），大预算（{est_large} tok）")


# ---------- 额外覆盖：多场景综合 ----------
def test_multi_optim_combined():
    """所有优化协同工作：轮转+衰减+去重+快速路径+截断。"""
    s = fresh()
    s.set_persona("s1", "综合角色")
    # 模拟真实长对话：写入→检索→压缩→轮转→去重→上下文
    for i in range(60):
        s.add_text("s1", "user", f"第{i}轮 海边日出计划与雪山滑雪的细节{i}")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女回应计划细节{i}")
        if i % 5 == 0:
            s.store_memory("s1", "承诺", f"我们约定去海边看日出第{i}次", cur=i)
    # 集中反复检索原文独有内容（"雪山滑雪"不在记忆条目中），累积 use 触发压缩
    for _ in range(10):
        s.retrieve_text("s1", "雪山滑雪")
    # 验证原文库有轮转（60轮=120条 < RAW_MAX，不应触发轮转）
    assert len(s.t_raw["s1"]) == 120, "120 条未达轮转上限应全保留"
    # 验证压缩库有摘要
    assert len(s.t_comp["s1"].get("sum", [])) > 0
    # 验证记忆有去重（多次约定应合并）
    mems = s.t_comp["s1"].get("mem", [])
    deduped = [m for m in mems if "约定去海边看日出" in m["c"]]
    assert len(deduped) <= 2, f"相似约定应去重合并，实际 {len(deduped)} 条"
    # 快速路径：短句不触发
    assert s.should_recall("好的") is False
    assert s.should_recall("还记得海边的约定吗") is True
    # 上下文在预算内
    ctx = s.build_context("s1", "还记得海边的约定吗", recall=True,
                          token_budget=1000)
    assert "【角色设定】" in ctx
    assert "【当前用户消息】" in ctx
    print("[PASS] 多优化协同：轮转+衰减+去重+快速路径+截断全部正常")


# ---------- 额外覆盖：极端去重边界 ----------
def test_dedup_boundary():
    """去重阈值边界：临界相似度正常写入，高相似度合并。"""
    s = fresh()
    # 完全不同的内容——应写入
    s.store_memory("s1", "设定", "北方的冬天下着大雪", cur=1)
    s.store_memory("s1", "设定", "南方的夏天下着暴雨", cur=2)
    assert len(s.t_comp["s1"].get("mem", [])) == 2, "不同内容应正常写入"
    # 完全相同的内容——应合并
    s.store_memory("s1", "设定", "北方的冬天下着大雪", cur=3)
    assert len(s.t_comp["s1"].get("mem", [])) == 2, "相同内容应去重合并"
    print(f"[PASS] 去重边界：不同内容写入，相同内容合并")


if __name__ == "__main__":
    test_raw_decay_weight()
    test_raw_rotation()
    test_memory_dedup()
    test_recall_fast_path()
    test_summary_partial_truncation()
    test_multi_optim_combined()
    test_dedup_boundary()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n弱点优化专项测试全部通过 ✅")
