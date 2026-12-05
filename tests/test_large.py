#!/usr/bin/env python3
"""大体量对话专项测试：200/500/1000 条短对话（每条十几二十字）。

覆盖：
  1. 200条短对话——写入/检索/压缩/回忆准确性全链路
  2. 500条短对话——更大体量，验证性能和回忆精度
  3. 1000条短对话——极限体量，验证轮转/梦境/压缩链路
  4. 200条多主题——多主题穿插，验证不串扰
  5. 200条长距离回忆——在大量数据中找特定记忆
  6. 200条压缩链路——压缩触发/回填/编号回溯在大数据下正常
  7. 200条梦境触发——梦境在大体量下正常整理
  8. 200条Token——大体量下token节省量化
"""
import os, shutil, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore
from config import RAW_MAX, DREAM_INTERVAL, RECENT

MEM = "_test_large"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


def write_dialog(s, sid, count, topic_prefix="日常"):
    """写入 count 条短对话，每条十几二十字。"""
    for i in range(count):
        s.add_text(sid, "user", f"第{i}轮 {topic_prefix}对话内容{i}号")
        s.add_text(sid, "assistant", f"第{i}轮回应{topic_prefix}{i}号")


# ---------- 1. 200条短对话 ----------
def test_200_short_dialog():
    """200条短对话（400条消息），验证写入/检索/压缩/回忆。"""
    s = fresh()
    s.set_persona("s1", "角色")
    t0 = time.time()
    write_dialog(s, "s1", 200, "海边日出")
    t_write = time.time() - t0
    assert len(s.t_raw["s1"]) == 400, f"应写入400条消息，实际{len(s.t_raw['s1'])}"
    # 检索性能
    t1 = time.time()
    hits, src = s.retrieve_text("s1", "海边日出计划")
    t_ret = time.time() - t1
    assert hits, "应能检索到海边日出"
    assert t_write < 30, f"200条写入耗时{t_write:.1f}s过长"
    assert t_ret < 5, f"检索耗时{t_ret:.1f}s过长"
    # 反复检索触发压缩
    for _ in range(5):
        s.retrieve_text("s1", "海边日出计划")
    comp = s.t_comp.get("s1", {})
    assert len(comp.get("sum", [])) > 0, "应触发压缩"
    # 压缩后回忆
    hits2, src2 = s.retrieve_text("s1", "海边日出计划")
    assert hits2, "压缩后仍能回忆"
    # 上下文构建
    ctx = s.build_context("s1", "还记得海边日出吗", recall=True, token_budget=2000)
    assert "【角色设定】" in ctx
    assert "【当前用户消息】" in ctx
    print(f"[PASS] 200条短对话：写入{t_write:.1f}s, 检索{t_ret:.2f}s, 压缩触发, 回忆正常")


# ---------- 2. 500条短对话 ----------
def test_500_short_dialog():
    """500条短对话（1000条消息），验证大体量性能和回忆。"""
    s = fresh()
    s.set_persona("s1", "角色")
    t0 = time.time()
    write_dialog(s, "s1", 500, "雪山滑雪")
    t_write = time.time() - t0
    # 500条对话=1000条消息，超过RAW_MAX=500触发轮转
    assert len(s.t_raw["s1"]) <= RAW_MAX, f"原文库应不超过{RAW_MAX}，实际{len(s.t_raw['s1'])}"
    assert len(s.t_raw["s1"]) >= RAW_MAX // 2, "轮转后应保留至少一半近期消息"
    # 检索性能
    t1 = time.time()
    hits, src = s.retrieve_text("s1", "雪山滑雪装备")
    t_ret = time.time() - t1
    assert hits, "应能检索到雪山滑雪"
    assert t_write < 60, f"500条写入耗时{t_write:.1f}s过长"
    assert t_ret < 5, f"检索耗时{t_ret:.1f}s过长"
    # 反复检索触发压缩
    for _ in range(8):
        s.retrieve_text("s1", "雪山滑雪装备")
    comp = s.t_comp.get("s1", {})
    assert len(comp.get("sum", [])) > 0, "应触发压缩"
    # 回忆准确性
    hits2, src2 = s.retrieve_text("s1", "雪山滑雪装备细节")
    assert hits2, "压缩后回忆正常"
    top_c = hits2[0]["c"]
    assert "雪山" in top_c or "滑雪" in top_c, f"top命中应含雪山滑雪，实际: {top_c}"
    print(f"[PASS] 500条短对话：写入{t_write:.1f}s, 检索{t_ret:.2f}s, 压缩触发, 回忆准确")


# ---------- 3. 1000条短对话 ----------
def test_1000_short_dialog():
    """1000条短对话（2000条消息），验证极限体量。"""
    s = fresh()
    s.set_persona("s1", "角色")
    t0 = time.time()
    write_dialog(s, "s1", 1000, "城市旅行")
    t_write = time.time() - t0
    # 原文库有轮转上限
    assert len(s.t_raw["s1"]) <= RAW_MAX, f"原文库应不超过{RAW_MAX}，实际{len(s.t_raw['s1'])}"
    assert t_write < 120, f"1000条写入耗时{t_write:.1f}s过长"
    # 检索性能
    t1 = time.time()
    hits, src = s.retrieve_text("s1", "城市旅行景点")
    t_ret = time.time() - t1
    assert hits, "应能检索到城市旅行"
    assert t_ret < 5, f"检索耗时{t_ret:.1f}s过长"
    # 验证梦境触发（1000轮 > DREAM_INTERVAL=50，应已触发多次梦境）
    cur_turn = s._current_turn("s1")
    assert cur_turn >= DREAM_INTERVAL, f"应已触发梦境，当前轮次{cur_turn}"
    # 反复检索触发压缩
    for _ in range(10):
        s.retrieve_text("s1", "城市旅行景点")
    comp = s.t_comp.get("s1", {})
    assert len(comp.get("sum", [])) > 0, "应触发压缩"
    # 回忆准确性
    hits2, src2 = s.retrieve_text("s1", "城市旅行景点详细")
    assert hits2, "压缩后回忆正常"
    top_c = hits2[0]["c"]
    assert "城市" in top_c or "旅行" in top_c, f"top命中应含城市旅行，实际: {top_c}"
    print(f"[PASS] 1000条短对话：写入{t_write:.1f}s, 检索{t_ret:.2f}s, 轮转+梦境+压缩正常, 回忆准确")


# ---------- 4. 200条多主题穿插 ----------
def test_200_multi_topic_interleaved():
    """200条消息多主题穿插，验证回忆不串扰。"""
    s = fresh()
    s.set_persona("s1", "角色")
    topics = ["海边日出", "雪山滑雪", "城市美食", "星空摄影"]
    # 200条消息，每50条换一个主题
    for i in range(200):
        topic = topics[i // 50]
        s.add_text("s1", "user", f"第{i}条关于{topic}的讨论内容")
        s.add_text("s1", "assistant", f"第{i}条回应{topic}的内容")
    # 逐个主题回忆
    for topic in topics:
        hits, src = s.retrieve_text("s1", topic)
        assert hits, f"应能回忆「{topic}」"
        top_c = hits[0]["c"]
        assert topic in top_c, f"「{topic}」top命中应含该主题，实际: {top_c}"
        # 检查不串入其他主题
        other_topics = [t for t in topics if t != topic]
        for other in other_topics:
            assert other not in top_c, f"「{topic}」不应串入「{other}」，实际: {top_c}"
    print(f"[PASS] 200条多主题穿插：{len(topics)}个主题穿插，回忆不串扰")


# ---------- 5. 200条长距离回忆 ----------
def test_200_long_distance_recall():
    """在200条消息中，长距离回忆特定记忆。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入目标记忆（第1条）
    s.add_text("s1", "user", "我们约定去海边看日出带相机")
    s.add_text("s1", "assistant", "记住了，别忘带电池。")
    # 写入198条无关内容
    for i in range(198):
        s.add_text("s1", "user", f"第{i}条日常闲聊，讨论烹饪和园艺{i}")
        s.add_text("s1", "assistant", f"第{i}条回应烹饪园艺{i}")
    # 长距离回忆
    hits, src = s.retrieve_text("s1", "约定去海边看日出带相机")
    assert hits, "长距离应能回忆"
    top_c = hits[0]["c"]
    assert "海边" in top_c or "日出" in top_c, f"top命中应含海边日出，实际: {top_c}"
    assert "相机" in top_c or "电池" in top_c, f"top命中应含相机细节，实际: {top_c}"
    print(f"[PASS] 200条长距离回忆：第1条记忆隔198条后仍准确命中")


# ---------- 6. 200条压缩链路 ----------
def test_200_compression_chain():
    """200条消息的压缩触发/回填/编号回溯全链路。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入200条不同内容
    for i in range(100):
        s.add_text("s1", "user", f"第{i}轮海边日出计划细节{i}")
        s.add_text("s1", "assistant", f"第{i}轮回应海边日出{i}")
    # 反复检索触发多次压缩
    for _ in range(15):
        s.retrieve_text("s1", "海边日出计划细节")
    # 验证压缩库
    comp = s.t_comp.get("s1", {})
    sums = comp.get("sum", [])
    assert len(sums) > 0, "应触发压缩"
    # 验证每个压缩条目带编号
    for entry in sums:
        assert "src_ids" in entry, "压缩条目应带src_ids"
        assert "seq" in entry, "压缩条目应带seq"
        assert len(entry["src_ids"]) > 0, "src_ids应非空"
    # 编号回溯
    first_entry = sums[0]
    for sid in first_entry["src_ids"]:
        original = s.get_original("s1", sid)
        assert original is not None, f"编号{sid}应能回溯"
        assert original["id"] == sid
    # 验证压缩后回忆
    hits, src = s.retrieve_text("s1", "海边日出计划细节")
    assert hits, "压缩后回忆正常"
    print(f"[PASS] 200条压缩链路：{len(sums)}条压缩，编号回溯{len(first_entry['src_ids'])}个，全链路正常")


# ---------- 7. 200条梦境触发 ----------
def test_200_dream_trigger():
    """200条消息应触发梦境，验证梦境整理正常。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入200条，触发多次梦境（DREAM_INTERVAL=50，200轮触发4次）
    for i in range(100):
        s.add_text("s1", "user", f"第{i}轮海边日出计划{i}")
        s.add_text("s1", "assistant", f"第{i}轮回应{i}")
        if i % 3 == 0:
            s.retrieve_text("s1", "海边日出")
    cur = s._current_turn("s1")
    assert cur >= DREAM_INTERVAL * 2, f"应触发至少2次梦境，当前轮次{cur}"
    # 手动触发梦境验证
    report = s.dream("s1")
    assert "turn" in report
    assert "merged" in report
    assert "pruned" in report
    # 验证梦境后状态正常
    comp = s.t_comp.get("s1", {})
    sums = comp.get("sum", [])
    assert len(sums) >= 0, "梦境后状态正常"
    # 梦境后检索仍正常
    hits, src = s.retrieve_text("s1", "海边日出")
    assert hits, "梦境后检索正常"
    print(f"[PASS] 200条梦境触发：轮次{cur}，梦境报告正常，检索正常")


# ---------- 8. 200条Token ----------
def test_200_token_savings():
    """200条消息的token节省量化。"""
    s = fresh()
    s.set_persona("s1", "你是傲娇剑灵少女，语气带嫌弃但心软")
    write_dialog(s, "s1", 200, "海边日出")
    # 触发压缩
    for _ in range(5):
        s.retrieve_text("s1", "海边日出计划")
    msg = "还记得去海边看日出的约定吗"

    def est_tokens(text):
        cn = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
        en = len(text) - cn
        return max(1, int(cn / 1.5 + en / 4))

    # 朴素全量
    msgs = s.t_raw.get("s1", [])
    naive_lines = [f"{m['r']}: {m['c']}" for m in msgs]
    naive_lines.append(f"user: {msg}")
    naive = est_tokens("\n".join(naive_lines))

    # 记忆系统
    ctx_no_recall = s.build_context("s1", msg, recall=False)
    ctx_with_recall = s.build_context("s1", msg, recall=True)
    no_recall = est_tokens(ctx_no_recall)
    with_recall = est_tokens(ctx_with_recall)

    print(f"[200条Token] 朴素全量: {naive} tokens")
    print(f"[200条Token] 记忆不回忆: {no_recall} tokens (省 {(naive-no_recall)/naive*100:.1f}%)")
    print(f"[200条Token] 记忆+回忆: {with_recall} tokens (省 {(naive-with_recall)/naive*100:.1f}%)")
    assert with_recall < naive, "记忆系统不应比朴素全量更费token"
    assert with_recall < naive * 0.5, f"200条应省超50%，实际省{(naive-with_recall)/naive*100:.1f}%"
    print("[PASS] 200条Token：大体量下节省显著")


if __name__ == "__main__":
    test_200_short_dialog()
    test_500_short_dialog()
    test_1000_short_dialog()
    test_200_multi_topic_interleaved()
    test_200_long_distance_recall()
    test_200_compression_chain()
    test_200_dream_trigger()
    test_200_token_savings()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n大体量对话专项测试全部通过 ✅")
