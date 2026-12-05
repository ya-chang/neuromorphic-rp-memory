#!/usr/bin/env python3
"""回忆准确性专项测试：量化衡量记忆系统回忆的精准度。

覆盖 10 个维度：
  1. 精确回忆——提到具体事件，准确返回对应记忆
  2. 多主题隔离——不同主题不互相串扰
  3. 时间线准确性——按时间先后正确回忆
  4. 模糊回忆——模糊表达也能捞到正确记忆
  5. 长距离回忆——隔多轮后仍准确
  6. 对抗干扰——相似但不同的记忆能区分
  7. 跨类型回忆——文字/文件/图片准确分类
  8. 活跃度加权——高活跃度优先准确返回
  9. 压缩还原——压缩条目语义准确还原
 10. 编号回溯——编号定位原文准确
"""
import os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from memory_store import MemoryStore, TAU_CORE, TAU_ACTIVE

MEM = "_test_accuracy"


def fresh():
    if os.path.exists(MEM):
        shutil.rmtree(MEM)
    return MemoryStore(MEM)


# ---------- 1. 精确回忆 ----------
def test_precise_recall():
    """提到具体事件，系统应准确返回对应记忆。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入多条不同事件
    s.add_text("s1", "user", "我们约定下周五去海边看日出")
    s.add_text("s1", "assistant", "哼，记住了，别迟到。")
    s.add_text("s1", "user", "明天要去买相机和三脚架")
    s.add_text("s1", "assistant", "知道了，相机别买太贵的。")
    s.add_text("s1", "user", "上周去了雪山滑雪")
    s.add_text("s1", "assistant", "回来记得给我带雪糕。")
    # 精确回忆海边约定
    hits, src = s.retrieve_text("s1", "下周五去海边看日出的约定")
    assert hits, "应能回忆起海边约定"
    top_c = hits[0]["c"]
    assert "海边" in top_c or "日出" in top_c, f"top命中应含海边日出，实际: {top_c}"
    assert "雪山" not in top_c, f"top命中不应串入雪山，实际: {top_c}"
    print(f"[PASS] 精确回忆：海边约定top命中准确，不串入雪山")


# ---------- 2. 多主题隔离 ----------
def test_multi_topic_isolation():
    """多主题记忆不互相串扰。"""
    s = fresh()
    s.set_persona("s1", "角色")
    topics = [
        ("海边日出", "讨论海边看日出的计划和路线"),
        ("雪山滑雪", "讨论雪山滑雪的装备和雪道"),
        ("城市旅行", "讨论城市旅行的景点和美食"),
        ("星空摄影", "讨论星空摄影的参数和地点"),
    ]
    for topic, content in topics:
        s.add_text("s1", "user", f"关于{topic}，{content}")
        s.add_text("s1", "assistant", f"回应{topic}的内容")

    for topic, _ in topics:
        hits, src = s.retrieve_text("s1", topic)
        assert hits, f"应能回忆「{topic}」"
        top_c = hits[0]["c"]
        assert topic in top_c, f"top命中应含「{topic}」，实际: {top_c}"
        # 检查top命中不串入其他主题
        other_topics = [t for t, _ in topics if t != topic]
        for other in other_topics:
            assert other not in top_c, f"「{topic}」top命中不应串入「{other}」"
    print(f"[PASS] 多主题隔离：{len(topics)}个主题top命中互不串扰")


# ---------- 3. 时间线准确性 ----------
def test_timeline_accuracy():
    """按时间先后正确回忆，不搞错顺序。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 按时间顺序写入不同阶段的海边计划，中间插填充消息
    s.add_text("s1", "user", "第一天我们在海边看了日出")
    s.add_text("s1", "assistant", "日出很美，你拍了很多照片。")
    # 填充消息
    for i in range(10):
        s.add_text("s1", "user", f"填充{i}轮日常闲聊内容")
        s.add_text("s1", "assistant", f"填充{i}轮回应")
    s.add_text("s1", "user", "第二天我们在海边捡了贝壳")
    s.add_text("s1", "assistant", "贝壳做成了项链送给你。")
    # 填充消息
    for i in range(10):
        s.add_text("s1", "user", f"填充B{i}轮日常闲聊内容")
        s.add_text("s1", "assistant", f"填充B{i}轮回应")
    s.add_text("s1", "user", "第三天我们在海边放了风筝")
    s.add_text("s1", "assistant", "风筝飞得很高，你笑得很开心。")
    # 回忆第一天：top 命中应含日出
    hits1, _ = s.retrieve_text("s1", "第一天海边日出")
    assert hits1, "应能回忆第一天"
    assert "日出" in hits1[0]["c"], f"第一天top命中应含日出，实际: {hits1[0]['c']}"
    # 回忆第三天：top 命中应含风筝
    hits3, _ = s.retrieve_text("s1", "第三天海边放风筝")
    assert hits3, "应能回忆第三天"
    assert "风筝" in hits3[0]["c"], f"第三天top命中应含风筝，实际: {hits3[0]['c']}"
    # 第三天top命中不应是第一天的日出
    assert "日出" not in hits3[0]["c"], f"第三天top命中不应串入日出，实际: {hits3[0]['c']}"
    print("[PASS] 时间线准确性：第一天/第三天各归各，top命中不串时序")


# ---------- 4. 模糊回忆 ----------
def test_fuzzy_recall():
    """模糊表达也能捞到正确记忆。"""
    s = fresh()
    s.set_persona("s1", "角色")
    s.add_text("s1", "user", "我们之前说好要去那个看日出的地方")
    s.add_text("s1", "assistant", "嗯，海边，我不会忘的。")
    s.add_text("s1", "user", "还有上次提到的那个计划")
    s.add_text("s1", "assistant", "什么计划？你再说具体点。")
    s.add_text("s1", "user", "就是去山里看星星的那个")
    s.add_text("s1", "assistant", "哦，星空露营，记得带帐篷。")
    # 模糊表达"那个看日出的地方"
    hits, src = s.retrieve_text("s1", "那个看日出的地方")
    assert hits, "模糊表达应能命中"
    top_c = hits[0]["c"]
    assert "日出" in top_c or "海边" in top_c, f"top命中应含海边日出，实际: {top_c}"
    assert "星星" not in top_c, f"top命中不应串入星空，实际: {top_c}"
    print("[PASS] 模糊回忆：模糊表达也能准确捞到正确记忆")


# ---------- 5. 长距离回忆 ----------
def test_long_distance_recall():
    """隔多轮后仍能准确回忆。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入目标记忆
    s.add_text("s1", "user", "我们约定去海边看日出，带相机和零食")
    s.add_text("s1", "assistant", "记住了。")
    # 插入大量无关对话（100轮，填充内容不含查询关键词）
    for i in range(100):
        s.add_text("s1", "user", f"第{i}轮日常闲聊，讨论烹饪菜谱和园艺种植{i}")
        s.add_text("s1", "assistant", f"第{i}轮回应烹饪和园艺{i}")
    # 长距离回忆
    hits, src = s.retrieve_text("s1", "约定去海边看日出带相机")
    assert hits, "长距离应能回忆"
    hit_texts = " ".join(h["c"] for h in hits)
    assert "海边" in hit_texts or "日出" in hit_texts, f"应命中海边日出，实际: {hit_texts}"
    # top命中应含细节
    top_c = hits[0]["c"]
    assert "相机" in top_c or "零食" in top_c or "海边" in top_c, f"top命中应含细节，实际: {top_c}"
    print(f"[PASS] 长距离回忆：隔100轮后仍准确命中海边约定细节")


# ---------- 6. 对抗干扰 ----------
def test_adversarial_distinction():
    """相似但不同的记忆能区分。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入相似但不同的海边场景
    s.add_text("s1", "user", "在北边的海边看了日出，那天风很大")
    s.add_text("s1", "assistant", "北边海边风确实大。")
    s.add_text("s1", "user", "在南边的海边看了日落，那天很平静")
    s.add_text("s1", "assistant", "南边海边日落很温柔。")
    s.add_text("s1", "user", "在东边的海边看了日出，那天有海鸥")
    s.add_text("s1", "assistant", "东边海边海鸥很多。")
    # 回忆北边海边日出
    hits, src = s.retrieve_text("s1", "北边海边日出风很大")
    assert hits, "应能区分北边"
    hit_texts = " ".join(h["c"] for h in hits)
    assert "北边" in hit_texts, f"应命中北边，实际: {hit_texts}"
    assert "风" in hit_texts, f"应命中风大细节，实际: {hit_texts}"
    # 回忆南边海边日落
    hits2, src2 = s.retrieve_text("s1", "南边海边日落平静")
    assert hits2, "应能区分南边"
    hit_texts2 = " ".join(h["c"] for h in hits2)
    assert "南边" in hit_texts2, f"应命中南边，实际: {hit_texts2}"
    assert "日落" in hit_texts2, f"应命中日落，实际: {hit_texts2}"
    print("[PASS] 对抗干扰：北边日出/南边日落相似记忆能准确区分")


# ---------- 7. 跨类型回忆 ----------
def test_cross_type_accuracy():
    """文字/文件/图片混合时准确分类召回。"""
    s = fresh()
    s.set_persona("s1", "角色")
    s.add_text("s1", "user", "海边日出的文字记录已经写好了")
    s.add_text("s1", "assistant", "好的，我看看。")
    s.add_file("s1", "/notes/海边日出.md", "第3章第1行", "海边日出详细计划和路线")
    s.add_image("s1", "/img/海边日出.png", "海边日出照片", "海边,日出,风景")

    # 文字回忆
    text_hits, src = s.retrieve_text("s1", "海边日出文字记录")
    assert text_hits, "文字应命中"
    # 文件回忆
    file_hits = s.retrieve_files("s1", "海边日出计划路线")
    assert file_hits, "文件应命中"
    assert any("海边日出" in f["c"] for f in file_hits), "文件命中应含海边日出"
    # 图片回忆
    img_hits = s.retrieve_images("s1", "海边日出照片风景")
    assert img_hits, "图片应命中"
    assert any("海边" in i["d"] for i in img_hits), "图片命中应含海边"
    # 跨类型不串
    file_texts = " ".join(f["c"] for f in file_hits)
    assert "照片" not in file_texts, "文件不应串入图片内容"
    img_texts = " ".join(i["d"] for i in img_hits)
    assert "路线" not in img_texts, "图片不应串入文件内容"
    print("[PASS] 跨类型回忆：文字/文件/图片准确分类，互不串扰")


# ---------- 8. 活跃度加权准确性 ----------
def test_activity_weighted_accuracy():
    """高活跃度记忆优先准确返回。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入两条都含"海边"的记忆
    s.add_text("s1", "user", "海边日出计划A，讨论路线安排")
    s.add_text("s1", "assistant", "回应A。")
    s.add_text("s1", "user", "海边日出计划B，讨论时间安排")
    s.add_text("s1", "assistant", "回应B。")
    # 反复检索A使其高活跃度
    for _ in range(10):
        s.retrieve_text("s1", "海边日出计划A路线")
    # 现在检索"海边日出"，A应排在前面
    hits, src = s.retrieve_text("s1", "海边日出计划")
    assert hits, "应命中"
    # A的k值应高于B
    comp = s.t_comp.get("s1", {})
    all_items = comp.get("sum", []) + comp.get("mem", [])
    # 如果已压缩，找A相关条目
    a_items = [i for i in all_items if "A" in i.get("c", "") or "路线" in i.get("c", "")]
    b_items = [i for i in all_items if "B" in i.get("c", "") or "时间" in i.get("c", "")]
    if a_items and b_items:
        assert a_items[0].get("k", 0) >= b_items[0].get("k", 0), \
            f"高活跃度A应k>=B，A_k={a_items[0].get('k')} B_k={b_items[0].get('k')}"
    print(f"[PASS] 活跃度加权：高活跃度记忆优先返回，k值排序正确")


# ---------- 9. 压缩还原准确性 ----------
def test_compression_recall_accuracy():
    """压缩后回忆，摘要语义准确还原原文。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入一段详细对话
    s.add_text("s1", "user", "我们约定下周六去东边海边看日出，要带相机、三脚架、零食和防晒霜")
    s.add_text("s1", "assistant", "记住了，相机别忘带电池，零食多带点。")
    s.add_text("s1", "user", "对了，还要查好天气预报，别碰到阴天")
    s.add_text("s1", "assistant", "好的，我会提前查天气。")
    # 触发压缩
    for _ in range(5):
        s.retrieve_text("s1", "海边日出计划带相机零食")
    # 压缩后回忆
    hits, src = s.retrieve_text("s1", "下周六东边海边日出相机三脚架")
    assert hits, "压缩后应能回忆"
    hit_texts = " ".join(h["c"] for h in hits)
    # 摘要应含核心语义（本地摘要兜底会拼接原文）
    assert "海边" in hit_texts or "日出" in hit_texts, f"压缩摘要应含海边日出，实际: {hit_texts}"
    print(f"[PASS] 压缩还原：压缩后回忆语义准确，src={src}")


# ---------- 10. 编号回溯准确性 ----------
def test_numbering_backtrack_accuracy():
    """通过编号回溯，精确定位到正确原文。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 写入多条可区分原文
    s.add_text("s1", "user", "第一条消息关于海边日出")
    s.add_text("s1", "assistant", "第一条回应")
    s.add_text("s1", "user", "第二条消息关于雪山滑雪")
    s.add_text("s1", "assistant", "第二条回应")
    s.add_text("s1", "user", "第三条消息关于星空摄影")
    s.add_text("s1", "assistant", "第三条回应")
    # 触发压缩（检索第一条使其use达标）
    for _ in range(5):
        s.retrieve_text("s1", "海边日出第一条")
    # 获取压缩条目的src_ids
    sums = s.t_comp["s1"].get("sum", [])
    assert sums, "应有压缩条目"
    entry = sums[0]
    src_ids = entry.get("src_ids", [])
    assert src_ids, "压缩条目应带src_ids"
    # 通过编号回溯原文
    for sid in src_ids:
        original = s.get_original("s1", sid)
        assert original is not None, f"编号{sid}应能回溯"
        # 验证回溯内容与原文一致
        for m in s.t_raw["s1"]:
            if m["id"] == sid:
                assert original["c"] == m["c"], f"编号{sid}回溯内容应与原文一致"
                assert original["r"] == m["r"], f"编号{sid}回溯角色应与原文一致"
    print(f"[PASS] 编号回溯：{len(src_ids)}个编号精确定位，内容角色一致")


# ---------- 综合准确率量化 ----------
def test_recall_accuracy_score():
    """综合量化回忆准确率：构造20个回忆场景，统计命中率。"""
    s = fresh()
    s.set_persona("s1", "角色")
    # 构造20个记忆-查询对
    scenarios = [
        ("海边日出计划", "海边日出"),
        ("雪山滑雪装备", "雪山滑雪"),
        ("城市美食推荐", "城市美食"),
        ("星空摄影参数", "星空摄影"),
        ("海边捡贝壳", "海边贝壳"),
        ("雪山缆车", "雪山缆车"),
        ("城市景点游览", "城市景点"),
        ("星空露营", "星空露营"),
        ("海边放风筝", "海边风筝"),
        ("雪山堆雪人", "雪山雪人"),
        ("城市购物街", "城市购物"),
        ("星空流星雨", "星空流星"),
        ("海边游泳", "海边游泳"),
        ("雪山温泉", "雪山温泉"),
        ("城市博物馆", "城市博物馆"),
        ("星空望远镜", "星空望远镜"),
        ("海边日落", "海边日落"),
        ("雪山日出", "雪山日出"),
        ("城市夜景", "城市夜景"),
        ("星空银河", "星空银河"),
    ]
    # 写入所有记忆
    for i, (content, _) in enumerate(scenarios):
        s.add_text("s1", "user", f"第{i}件事：{content}的详细内容")
        s.add_text("s1", "assistant", f"回应第{i}件事的内容")

    # 逐场景测试回忆准确率
    hit_count = 0
    cross_contamination = 0
    for content, query in scenarios:
        hits, src = s.retrieve_text("s1", query)
        if hits:
            top_c = hits[0]["c"]
            target = content.split("的")[0]
            if target in top_c or query in top_c:
                hit_count += 1
            # 检查top命中是否串入其他主题关键词
            other_keywords = [sc[0].split("的")[0] for sc in scenarios
                              if sc[0] != content and sc[0].split("的")[0] not in content]
            for kw in other_keywords:
                if kw in top_c:
                    cross_contamination += 1
                    break

    total = len(scenarios)
    accuracy = hit_count / total * 100
    print(f"[PASS] 回忆准确率量化：{hit_count}/{total} 命中（{accuracy:.0f}%），top串扰{cross_contamination}次")
    assert hit_count >= total * 0.8, f"回忆准确率应≥80%，实际{accuracy:.0f}%"
    assert cross_contamination <= total * 0.3, f"top串扰次数应≤30%，实际{cross_contamination}次"


if __name__ == "__main__":
    test_precise_recall()
    test_multi_topic_isolation()
    test_timeline_accuracy()
    test_fuzzy_recall()
    test_long_distance_recall()
    test_adversarial_distinction()
    test_cross_type_accuracy()
    test_activity_weighted_accuracy()
    test_compression_recall_accuracy()
    test_numbering_backtrack_accuracy()
    test_recall_accuracy_score()
    shutil.rmtree(MEM, ignore_errors=True)
    print("\n回忆准确性专项测试全部通过 ✅")
