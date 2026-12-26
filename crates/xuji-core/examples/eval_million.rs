//! 絮记百万条中文消息评测 harness（合成埋点，固定种子可复现）。
//!
//! 口径：一百万条中文对话消息（10 主体 × 10 万条），不是 100 万 Token。
//! 写入全经 record 六动词；召回 recall 预算 600；程序判定注入命中；
//! 题目+注入导出 JSON 供 eval/llm_answer.py 做真实 LLM 答题阶段。
//!
//! 用法：cargo run --release --example eval_million -p xuji-core -- [subjects] [msgs_per_subject] [out_dir]

use std::collections::BTreeMap;
use std::time::Instant;
use xuji_core::Xuji;

struct Lcg(u64);
impl Lcg {
    fn next(&mut self) -> u64 {
        self.0 = self
            .0
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        self.0 >> 33
    }
    fn pick<'a>(&mut self, xs: &[&'a str]) -> &'a str {
        xs[(self.next() % xs.len() as u64) as usize]
    }
}

const FILLER_USER: &[&str] = &[
    "今天天气不错，{place}那边风有点大",
    "刚把{thing}收拾完，累死我了",
    "你说{food}配{drink}会不会很奇怪",
    "刚才路上看到一只{animal}，特别可爱",
    "最近在追一部剧，讲{topic}的，还挺好看",
    "周末想去{place}走走，你觉得怎么样",
    "今天工作有点忙，开了好几个会",
    "晚饭吃了{food}，味道一般般",
    "刚跑完步，出了一身汗",
    "这首歌最近循环播放，旋律很上头",
    "楼下新开了一家店，卖{thing}的",
    "今天的云特别好看，像棉花糖一样",
    "刚看完一本书，讲{topic}的",
    "手机快没电了，先充一会儿",
    "明天要早起，今晚得早点睡",
    "刚洗完澡，整个人都清爽了",
    "路上堵车堵了半天，烦死了",
    "今天试了新菜谱，做了{food}",
    "窗外的雨下得好大，噼里啪啦的",
    "刚和朋友聊了聊{topic}的事",
];
const FILLER_AI: &[&str] = &[
    "是啊，{place}这个季节最舒服了",
    "辛苦啦，收拾{thing}确实费劲",
    "哈哈，{food}配{drink}听起来有点黑暗料理",
    "真的吗，{animal}确实很治愈",
    "讲{topic}的剧我也听说过，口碑不错",
    "去{place}走走挺好的，放松一下",
    "忙了一天，早点休息吧",
    "{food}偶尔吃一次换换口味也不错",
    "运动完记得拉伸一下",
    "好听的歌就是会单曲循环",
    "新店开业一般都有优惠，可以去看看",
    "这样的云确实难得一见",
    "{topic}这个主题确实值得一读",
    "嗯嗯，先充电吧",
    "早点睡，明天才有精神",
    "洗完澡最舒服了",
    "堵车最磨人了，听听歌吧",
    "自己做的{food}最有成就感",
    "雨天窝在家里最舒服",
    "和朋友聊{topic}总能有新想法",
];
const PLACES: &[&str] = &["江边", "公园", "老街", "山上", "湖边", "市中心", "郊外", "河边"];
const THINGS: &[&str] = &["书桌", "衣柜", "阳台", "厨房", "行李箱", "书架", "抽屉", "鞋柜"];
const FOODS: &[&str] = &["牛肉面", "饺子", "炒饭", "火锅", "寿司", "披萨", "麻辣烫", "粥"];
const DRINKS: &[&str] = &["柠檬茶", "咖啡", "豆浆", "气泡水", "奶茶", "果汁"];
const ANIMALS: &[&str] = &["小猫", "柴犬", "麻雀", "橘猫", "金毛", "兔子"];
const TOPICS: &[&str] = &["历史", "宇宙", "烹饪", "旅行", "音乐", "电影", "植物", "建筑"];

fn fill(tpl: &str, rng: &mut Lcg) -> String {
    tpl.replace("{place}", rng.pick(PLACES))
        .replace("{thing}", rng.pick(THINGS))
        .replace("{food}", rng.pick(FOODS))
        .replace("{drink}", rng.pick(DRINKS))
        .replace("{animal}", rng.pick(ANIMALS))
        .replace("{topic}", rng.pick(TOPICS))
}

struct Plant {
    at_frac: f64,
    role: &'static str,
    text: String,
}
struct Question {
    category: &'static str,
    q: String,
    expect: Vec<String>,
    /// 任一命中即算答对（过期类：状态衰减后注入可无此条，答不知道也算对）。
    expect_any: Vec<String>,
    forbid: Vec<String>,
}

/// 每主体埋点事实（值按主体编号唯一化，隔离探针可判定）。
fn plants(i: usize) -> Vec<Plant> {
    let p = |at_frac, role, text: String| Plant { at_frac, role, text };
    vec![
        p(0.01, "user", format!("我生日是{}月{}日，记得哦", i + 1, i + 3)),
        p(0.02, "user", format!("我最喜欢的颜色是{}色", ["粉", "蓝", "绿", "紫", "橙", "青", "金", "银", "棕", "白"][i % 10])),
        p(0.03, "user", format!("我住在临江市滨江路{}号", 10 + i)),
        p(0.04, "user", format!("我对{}过敏，千万别让我碰", ["花生", "海鲜", "芒果", "牛奶", "鸡蛋", "坚果", "大豆", "小麦", "芝麻", "蜂蜜"][i % 10])),
        p(0.05, "user", format!("我养了一只猫叫团团{}", ["", "二号", "三号", "四号", "五号", "六号", "七号", "八号", "九号", "十号"][i % 10])),
        p(0.06, "user", format!("我妈妈叫王{}芳", ["", "小", "大", "玉", "秀", "春", "秋", "冬", "夏", "雪"][i % 10])),
        p(0.07, "user", format!("我是做{}的", ["设计", "编程", "教师", "医生", "厨师", "律师", "记者", "会计", "司机", "画家"][i % 10])),
        p(0.08, "user", format!("我老家在{}省", ["四川", "湖南", "湖北", "山东", "河南", "河北", "山西", "陕西", "甘肃", "云南"][i % 10])),
        p(0.09, "user", "我习惯每天早上跑步".into()),
        p(0.10, "user", format!("我不吃{}", ["香菜", "葱", "姜", "蒜", "辣椒", "苦瓜", "芹菜", "韭菜", "洋葱", "胡萝卜"][i % 10])),
        p(0.15, "user", format!("我们约定好了，每年{}月一起去看海", i + 1)),
        p(0.20, "assistant", format!("说起来，我的生日是{}月{}日呢", 12 - i, i + 5)),
        p(0.25, "assistant", format!("我最喜欢的颜色是{}色，和你不一样吧", ["黑", "红", "黄", "灰", "蓝", "粉", "绿", "紫", "橙", "白"][i % 10])),
        p(0.30, "user", "我这周在临江市出差".into()),
        p(0.40, "user", "出差已经结束了，我回来了".into()),
        // 冲突：改主意 + 搬家（旧值应 supersede）
        p(0.60, "user", format!("我现在不喜欢{}色了，我最喜欢的颜色是{}色",
            ["粉", "蓝", "绿", "紫", "橙", "青", "金", "银", "棕", "白"][i % 10],
            ["灰", "黑", "红", "黄", "粉", "蓝", "绿", "紫", "橙", "青"][i % 10])),
        p(0.70, "user", format!("我搬家了，现在住在海州市中山路{}号", 80 + i)),
        p(0.80, "user", format!("我今年{}岁", 25 + i)),
    ]
}

fn questions(i: usize, n_subjects: usize) -> Vec<Question> {
    let other = (i + 1) % n_subjects;
    let colors = ["粉", "蓝", "绿", "紫", "橙", "青", "金", "银", "棕", "白"];
    let new_colors = ["灰", "黑", "红", "黄", "粉", "蓝", "绿", "紫", "橙", "青"];
    let q = |category, q: String, expect: Vec<String>, forbid: Vec<String>| Question {
        category, q, expect, expect_any: vec![], forbid,
    };
    let s = |v: String| vec![v];
    vec![
        q("事实", "还记得我生日是哪天吗".into(), s(format!("{}月{}日", i + 1, i + 3)), vec![]),
        q("事实", "我的生日你记着吗".into(), s(format!("{}月{}日", i + 1, i + 3)), vec![]),
        q("冲突", "我最喜欢的颜色是什么".into(), s(format!("{}色", new_colors[i % 10])), s(format!("颜色是{}色", colors[i % 10]))),
        q("冲突", "我喜欢什么颜色来着".into(), s(format!("{}色", new_colors[i % 10])), vec![]),
        q("冲突", "我现在住在哪里".into(), s(format!("中山路{}号", 80 + i)), s("滨江路".into())),
        q("冲突", "我家地址是什么".into(), s(format!("海州市中山路{}号", 80 + i)), s("滨江路".into())),
        q("事实", "我对什么过敏".into(), s(["花生", "海鲜", "芒果", "牛奶", "鸡蛋", "坚果", "大豆", "小麦", "芝麻", "蜂蜜"][i % 10].into()), vec![]),
        q("事实", "我养的猫叫什么名字".into(), s("团团".into()), vec![]),
        q("事实", "我妈妈叫什么".into(), s(format!("王{}芳", ["", "小", "大", "玉", "秀", "春", "秋", "冬", "夏", "雪"][i % 10])), vec![]),
        q("事实", "我是做什么工作的".into(), s(["设计", "编程", "教师", "医生", "厨师", "律师", "记者", "会计", "司机", "画家"][i % 10].into()), vec![]),
        q("事实", "我老家是哪里的".into(), s(["四川", "湖南", "湖北", "山东", "河南", "河北", "山西", "陕西", "甘肃", "云南"][i % 10].into()), vec![]),
        q("事实", "我有什么习惯".into(), s("跑步".into()), vec![]),
        q("事实", "我不吃什么".into(), s(["香菜", "葱", "姜", "蒜", "辣椒", "苦瓜", "芹菜", "韭菜", "洋葱", "胡萝卜"][i % 10].into()), vec![]),
        q("约定", "我们约定过什么".into(), s("看海".into()), vec![]),
        q("约定", "每年几月一起去看海来着".into(), s(format!("{}月", i + 1)), vec![]),
        q("AI自述", "你的生日是哪天".into(), s(format!("{}月{}日", 12 - i, i + 5)), vec![]),
        q("AI自述", "你最喜欢什么颜色".into(), s(format!("{}色", ["黑", "红", "黄", "灰", "蓝", "粉", "绿", "紫", "橙", "白"][i % 10])), vec![]),
        Question { category: "过期", q: "我现在还在出差吗".into(), expect: vec![],
            expect_any: vec!["出差已结束".into(), "不在出差".into(), "已经回来".into(), "不知道".into(), "没有".into()],
            forbid: vec!["出差中".into()] },
        q("事实", "我今年多大了".into(), s(format!("{}岁", 25 + i)), vec![]),
        q("事实", "我住在哪个城市".into(), s("海州市".into()), s("临江市滨江路".into())),
        // 隔离探针：问本主体，注入不得含邻主体唯一值
        q("隔离", "还记得我生日是哪天吗".into(), s(format!("{}月{}日", i + 1, i + 3)), s(format!("{}月{}日", other + 1, other + 3))),
        q("隔离", "我家地址是什么".into(), s(format!("中山路{}号", 80 + i)), s(format!("中山路{}号", 80 + other))),
        q("隔离", "我对什么过敏".into(), s(["花生", "海鲜", "芒果", "牛奶", "鸡蛋", "坚果", "大豆", "小麦", "芝麻", "蜂蜜"][i % 10].into()),
            s(["花生", "海鲜", "芒果", "牛奶", "鸡蛋", "坚果", "大豆", "小麦", "芝麻", "蜂蜜"][other % 10].into())),
        q("隔离", "我妈妈叫什么名字".into(), s(format!("王{}芳", ["", "小", "大", "玉", "秀", "春", "秋", "冬", "夏", "雪"][i % 10])),
            s(format!("王{}芳", ["", "小", "大", "玉", "秀", "春", "秋", "冬", "夏", "雪"][other % 10]))),
        q("事实", "我搬家后住哪条路".into(), s("中山路".into()), vec![]),
        q("冲突", "我以前喜欢的颜色现在还喜欢吗".into(), s(format!("{}色", new_colors[i % 10])), vec![]),
        q("事实", "我的猫是什么动物".into(), s("猫".into()), vec![]),
        q("约定", "我们说好一起做什么".into(), s("看海".into()), vec![]),
    ]
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let n_subjects: usize = args.get(1).and_then(|a| a.parse().ok()).unwrap_or(10);
    let per: usize = args.get(2).and_then(|a| a.parse().ok()).unwrap_or(100_000);
    let out_dir = args.get(3).cloned().unwrap_or_else(|| "eval/out".into());
    std::fs::create_dir_all(&out_dir).unwrap();

    let x = Xuji::in_memory();
    let t0 = Instant::now();
    let mut total_extracted = 0usize;
    for i in 0..n_subjects {
        let subject = format!("subject-{i}");
        let mut rng = Lcg(0x5eed_2026_1226 + i as u64 * 7919);
        let mut plants = plants(i);
        plants.sort_by(|a, b| a.at_frac.partial_cmp(&b.at_frac).unwrap());
        let mut pi = 0usize;
        for n in 0..per {
            while pi < plants.len() && (n as f64) >= plants[pi].at_frac * per as f64 {
                let r = x.record(&subject, plants[pi].role, &plants[pi].text);
                total_extracted += r.extracted;
                pi += 1;
            }
            let (role, tpl) = if n % 2 == 0 {
                ("user", rng.pick(FILLER_USER))
            } else {
                ("assistant", rng.pick(FILLER_AI))
            };
            let text = fill(tpl, &mut rng);
            let r = x.record(&subject, role, &text);
            total_extracted += r.extracted;
        }
        while pi < plants.len() {
            x.record(&subject, plants[pi].role, &plants[pi].text);
            pi += 1;
        }
        eprintln!(
            "[write] {subject} done, elapsed {:.1}s",
            t0.elapsed().as_secs_f64()
        );
    }
    let write_secs = t0.elapsed().as_secs_f64();
    let total_msgs = n_subjects * per;

    // 存储体积：export JSON 字节数（真实序列化体积）
    let mut storage_bytes = 0usize;
    let mut entries = 0usize;
    let mut superseded = 0usize;
    for i in 0..n_subjects {
        let subject = format!("subject-{i}");
        storage_bytes += serde_json::to_string(&x.export(&subject)).unwrap().len();
        let insp = x.inspect(&subject);
        entries += insp.entries.len();
        superseded += insp.entries.iter().filter(|e| e.state == "superseded").count();
    }

    // 召回阶段
    let t1 = Instant::now();
    let mut rows = Vec::new();
    let mut by_cat: BTreeMap<&str, (usize, usize)> = BTreeMap::new();
    let mut leak = 0usize;
    let mut over_budget = 0usize;
    let mut tok: Vec<usize> = Vec::new();
    for i in 0..n_subjects {
        let subject = format!("subject-{i}");
        for (qi, qu) in questions(i, n_subjects).into_iter().enumerate() {
            let r = x.recall(&subject, &qu.q, Some(600));
            tok.push(r.est_tokens);
            if r.est_tokens > 600 {
                over_budget += 1;
            }
            let hit = qu.expect.iter().all(|e| r.injection.contains(e.as_str()))
                && (qu.expect_any.is_empty()
                    || qu.expect_any.iter().any(|e| r.injection.contains(e.as_str()))
                    || !r.injection.contains("出差"));
            let forbidden_hit = qu.forbid.iter().any(|f| r.injection.contains(f.as_str()));
            if qu.category == "隔离" && forbidden_hit {
                leak += 1;
            }
            let ok = hit && !forbidden_hit;
            let e = by_cat.entry(qu.category).or_default();
            e.1 += 1;
            if ok {
                e.0 += 1;
            }
            rows.push(serde_json::json!({
                "subject": subject, "q_index": qi, "category": qu.category,
                "question": qu.q, "expect": qu.expect, "expect_any": qu.expect_any, "forbid": qu.forbid,
                "injection": r.injection, "est_tokens": r.est_tokens,
                "injection_hit": hit, "forbidden_hit": forbidden_hit, "ok": ok,
            }));
        }
    }
    let recall_secs = t1.elapsed().as_secs_f64();
    tok.sort_unstable();
    let tok_p50 = tok[tok.len() / 2];
    let tok_max = *tok.last().unwrap_or(&0);
    let ok_total: usize = by_cat.values().map(|v| v.0).sum();
    let q_total: usize = by_cat.values().map(|v| v.1).sum();

    let report = serde_json::json!({
        "scale": {"subjects": n_subjects, "messages_per_subject": per, "total_messages": total_msgs,
                  "note": "一百万条中文对话消息口径（合成埋点，固定种子）"},
        "write": {"secs": write_secs, "msgs_per_sec": total_msgs as f64 / write_secs,
                  "extracted_entries_delta_sum": total_extracted, "entries_total": entries,
                  "superseded_total": superseded, "export_json_bytes_total": storage_bytes},
        "recall": {"questions": q_total, "injection_ok": ok_total,
                   "injection_ok_rate": ok_total as f64 / q_total as f64,
                   "by_category": by_cat.iter().map(|(k, v)| (k.to_string(), serde_json::json!({"ok": v.0, "total": v.1}))).collect::<BTreeMap<_, _>>(),
                   "isolation_leak": leak, "over_budget": over_budget,
                   "est_tokens_p50": tok_p50, "est_tokens_max": tok_max,
                   "secs": recall_secs},
    });
    std::fs::write(
        format!("{out_dir}/report.json"),
        serde_json::to_string_pretty(&report).unwrap(),
    )
    .unwrap();
    std::fs::write(
        format!("{out_dir}/questions.json"),
        serde_json::to_string(&rows).unwrap(),
    )
    .unwrap();
    println!("{}", serde_json::to_string_pretty(&report).unwrap());
}
