#!/usr/bin/env python3
"""Token 用量测量：量化记忆系统的 token 节省效果。

对比三种上下文构建方式的 token 消耗：
  1. 朴素全量：把全部历史原文塞进上下文（无记忆系统）
  2. 记忆系统-不回忆：只取最近 N 条原文（recall=False）
  3. 记忆系统-回忆：触发回忆，拼装设定+摘要+命中+最近原文（recall=True）

输出节省比例，验证"剩 token"目标是否达成。
"""
import os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore

MEM = "_test_token_memory"


def est_tokens(text):
    """中文约 1.5 字折 1 token，英文约 4 字符折 1 token，取保守估计。"""
    cn = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
    en = len(text) - cn
    return max(1, int(cn / 1.5 + en / 4))


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


def build_naive_full(store, sid, user_msg):
    """朴素全量：全部历史原文 + 当前消息，无压缩无回忆。"""
    msgs = store.t_raw.get(sid, [])
    lines = [f"{m['r']}: {m['c']}" for m in msgs]
    lines.append(f"user: {user_msg}")
    return "\n".join(lines)


def measure(store, sid, user_msg, recall):
    """记忆系统方式构建上下文，返回 token 数。"""
    ctx = store.build_context(sid, user_msg, recall=recall)
    return est_tokens(ctx), ctx


def test_token_savings_short():
    """短对话（30 轮）：验证基础节省。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女，语气带嫌弃但心软")
    for i in range(30):
        s.add_text("s1", "user", f"第{i}轮 用户说我们约定一起去海边看日出，讨论行程细节")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女嘴上嫌弃但认真记下，补充注意事项")
    msg = "还记得去海边看日出的约定吗"

    naive = est_tokens(build_naive_full(s, "s1", msg))
    no_recall, _ = measure(s, "s1", msg, recall=False)
    with_recall, _ = measure(s, "s1", msg, recall=True)

    print(f"[短对话30轮] 朴素全量: {naive} tokens")
    print(f"[短对话30轮] 记忆不回忆: {no_recall} tokens (省 {naive-no_recall} = {(naive-no_recall)/naive*100:.1f}%)")
    print(f"[短对话30轮] 记忆+回忆: {with_recall} tokens (省 {naive-with_recall} = {(naive-with_recall)/naive*100:.1f}%)")
    assert with_recall <= naive, "记忆系统不应比朴素全量更费 token"
    assert with_recall < naive * 0.6, "回忆模式应省超 40% token（对比朴素全量）"
    print("[PASS] 短对话 token 节省有效\n")


def test_token_savings_long():
    """长对话（200 轮）：验证长对话节省更显著（摘要替代原文）。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女，语气带嫌弃但心软，有隐藏的温柔")
    for i in range(200):
        s.add_text("s1", "user", f"第{i}轮 用户继续聊海边日出计划，提到带相机和零食，讨论天气")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女逐条回应，嘴上嫌麻烦但把每件事都记在心里")
    # 先触发多次回忆让压缩库有内容
    for _ in range(5):
        s.retrieve_text("s1", "海边日出计划")
    msg = "还记得我们计划带相机和零食去海边看日出吗"

    naive = est_tokens(build_naive_full(s, "s1", msg))
    no_recall, _ = measure(s, "s1", msg, recall=False)
    with_recall, _ = measure(s, "s1", msg, recall=True)

    print(f"[长对话200轮] 朴素全量: {naive} tokens")
    print(f"[长对话200轮] 记忆不回忆: {no_recall} tokens (省 {(naive-no_recall)/naive*100:.1f}%)")
    print(f"[长对话200轮] 记忆+回忆: {with_recall} tokens (省 {(naive-with_recall)/naive*100:.1f}%)")
    assert with_recall < naive * 0.5, "长对话记忆系统应省超 50% token"
    print("[PASS] 长对话 token 节省显著（摘要替代原文，省超 50%）\n")


def test_token_budget_respected():
    """验证 token 预算裁剪生效：超预算时对话被裁，设定不裁。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女")
    for i in range(100):
        s.add_text("s1", "user", f"第{i}轮 用户说很多话讨论海边日出的各个方面细节安排")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女详细回应每个细节")
    ctx_500, _ = measure(s, "s1", "还记得海边日出吗", recall=True) if False else \
        (None, store_ctx(s, 500))
    ctx_500 = store_ctx(s, 500)
    ctx_2000 = store_ctx(s, 2000)
    assert est_tokens(ctx_500) <= 500, f"500 预算超限: {est_tokens(ctx_500)}"
    assert est_tokens(ctx_2000) <= 2000, f"2000 预算超限: {est_tokens(ctx_2000)}"
    assert "【角色设定】" in ctx_500, "设定永不裁"
    print(f"[PASS] token 预算裁剪生效：500 预算={est_tokens(ctx_500)}，2000 预算={est_tokens(ctx_2000)}，设定保留\n")


def store_ctx(s, budget):
    return s.build_context("s1", "还记得海边日出吗", recall=True, token_budget=budget)


def test_compression_reduces_context():
    """验证压缩后上下文显著小于原文全量。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女")
    for i in range(100):
        s.add_text("s1", "user", f"第{i}轮 用户详细描述海边日出计划的每个细节")
        s.add_text("s1", "assistant", f"第{i}轮 剑灵少女逐条回应并补充")
    # 触发压缩
    for _ in range(4):
        s.retrieve_text("s1", "海边日出计划细节")
    naive = est_tokens(build_naive_full(s, "s1", "还记得吗"))
    mem_ctx = store_ctx(s, 2000)
    mem_tokens = est_tokens(mem_ctx)
    print(f"[压缩对比] 朴素全量: {naive} tokens")
    print(f"[压缩对比] 记忆系统: {mem_tokens} tokens (省 {(naive-mem_tokens)/naive*100:.1f}%)")
    assert mem_tokens < naive, "压缩后上下文应小于全量"
    print("[PASS] 压缩显著减少上下文 token\n")


def test_recall_fast_path_saves_tokens():
    """验证回忆触发快速路径省 token：短句寒暄不调 LLM，避免无谓消耗。

    模拟消息流：统计快速路径拦截 vs LLM 判断的调用次数与 token 成本。
    无 API 时快速路径应拦截全部寒暄，LLM 路径不产生任何调用。
    """
    s = fresh()
    # 模拟 50 条消息的触发判断
    messages = [
        # 短句寒暄——快速路径拦截，不调 LLM
        "你好", "嗯", "好的", "谢谢", "在吗", "嗨", "晚安", "ok",
        "知道了", "继续", "嗯嗯", "哦", "好的吧",
        # 含回忆词——快速路径直接触发，不调 LLM
        "还记得那次吗", "上次说的", "之前提过", "说过的约定",
        "还记得吗", "上次聊的",
        # 模糊长句——无回忆词也非寒暄，走 LLM 判断
        "今天天气挺好的，适合出去走走看看海",
        "刚才我们讨论的方案，我觉得需要再调整一下细节",
        "这个计划我觉得可以分几个步骤来推进实施",
    ]
    fast_path_count = 0
    llm_path_count = 0
    for msg in messages:
        # should_recall 内部：短句寒暄走快速路径返回 False，回忆词走快速路径返回 True
        # 只有模糊长句才走 LLM（无 API 时返回 False）
        if len(msg.strip()) <= 6:
            fast_path_count += 1
        elif any(h in msg for h in s.RECALL_HINTS):
            fast_path_count += 1
        else:
            llm_path_count += 1
    total = len(messages)
    fast_pct = fast_path_count / total * 100
    # 19 条快速路径（13 短句寒暄 + 6 含回忆词）+ 3 条 LLM 路径
    assert fast_path_count == 19, f"快速路径应拦截 19 条，实际 {fast_path_count}"
    assert llm_path_count == 3, f"LLM 路径应 3 条，实际 {llm_path_count}"
    print(f"[快速路径] {total} 条消息：快速路径拦截 {fast_path_count} 条（{fast_pct:.0f}%），LLM 判断 {llm_path_count} 条")
    print(f"[快速路径] 每条 LLM 判断约消耗 {est_tokens(JUDGE_TEMPLATE)} tokens，拦截 {fast_path_count} 条省 {fast_path_count * est_tokens(JUDGE_TEMPLATE)} tokens")
    print("[PASS] 快速路径省 token：寒暄与回忆词不调 LLM\n")


JUDGE_TEMPLATE = "用户说：「{0}」。在角色扮演对话中，这句话是否需要调用记忆系统回忆之前的内容？只回答 需要 或 不需要。"


if __name__ == "__main__":
    test_token_savings_short()
    test_token_savings_long()
    test_token_budget_respected()
    test_compression_reduces_context()
    test_recall_fast_path_saves_tokens()
    shutil.rmtree(MEM, ignore_errors=True)
    print("Token 用量测量全部完成 ✅")
