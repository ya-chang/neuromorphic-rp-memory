//! 絮记真实长聊口径评测 harness（合成但按真人长聊形态生成，固定种子）。
//! 与低干扰 eval_million / 高干扰 eval_million_high 并存：本版填充与埋点
//! 均为口语化形态——语气词/省略/倒装/半截话、错别字同音字、长句嵌套、
//! 隐含事实、多轮指代、反讽、情绪噪声；各类占比量化入报告。
//!
//! 口径：默认 10 主体 × 10 万条 = 100 万条中文对话消息（含埋点，填充 =
//! 总数 - 埋点数，精确计数；2026-12-27 先跑过 10 主体 × 1 万条 = 10 万条
//! 同形态基线，可传参复现）。写入全经 record；召回预算 600；
//! 题目带 category（事实/冲突/约定/过期/AI自述/隔离）与 difficulty
//! （直述/口语变形/隐含推算/多轮指代/反讽）双标签，导出供 LLM 答题。
//!
//! 用法：cargo run --release --example eval_realchat -p xuji-core -- [subjects] [msgs_per_subject] [out_dir]

use std::collections::BTreeMap;
use std::time::Instant;
use xuji_core::Xuji;

struct Lcg(u64);
impl Lcg {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        self.0 >> 33
    }
    fn pick<'a>(&mut self, xs: &[&'a str]) -> &'a str {
        xs[(self.next() % xs.len() as u64) as usize]
    }
    fn range(&mut self, n: u64) -> u64 { self.next() % n }
}

const COLORS: &[&str] = &["粉", "蓝", "绿", "紫", "橙", "青", "金", "银", "棕", "白"];
const COLORS_B: &[&str] = &["灰", "黑", "红", "黄", "粉", "蓝", "绿", "紫", "橙", "青"];
const COLORS_C: &[&str] = &["紫", "青", "金", "银", "棕", "白", "黑", "红", "黄", "粉"];
const AI_COLORS: &[&str] = &["黑", "红", "黄", "灰", "蓝", "粉", "绿", "紫", "橙", "白"];
const ALLERGIES: &[&str] = &["花生", "海鲜", "芒果", "牛奶", "鸡蛋", "坚果", "大豆", "小麦", "芝麻", "蜂蜜"];
const JOBS: &[&str] = &["设计", "编程", "教师", "医生", "厨师", "律师", "记者", "会计", "司机", "画家"];
const PROVS: &[&str] = &["四川", "湖南", "湖北", "山东", "河南", "河北", "山西", "陕西", "甘肃", "云南"];
const DISLIKES: &[&str] = &["香菜", "葱", "姜", "蒜", "辣椒", "苦瓜", "芹菜", "韭菜", "洋葱", "胡萝卜"];
const MOM: &[&str] = &["", "小", "大", "玉", "秀", "春", "秋", "冬", "夏", "雪"];
const CAT_SUFFIX: &[&str] = &["", "二号", "三号", "四号", "五号", "六号", "七号", "八号", "九号", "十号"];

struct Plant { at_frac: f64, role: &'static str, text: String }
struct Question {
    category: &'static str,
    difficulty: &'static str,
    q: String,
    expect_any: Vec<String>,
    forbid: Vec<String>,
}

/// 埋点：事实以真人长聊形态说出，多轮指代拆成连续多条（at_frac 微距）。
fn plants(i: usize) -> Vec<Plant> {
    let i = i % 10;
    let p = |at_frac, role, text: String| Plant { at_frac, role, text };
    let (bm, bd) = (i + 1, i + 3);
    vec![
        // 直述带错别字：生曰
        p(0.01, "user", format!("诶对了 我生曰是{bm}月{bd}日哈 别到时候又忘了")),
        // 口语变形：宠物
        p(0.02, "user", format!("我家那只猫啊 叫团团{} 天天拆家 气死我了", CAT_SUFFIX[i % 10])),
        // 口语变形：初始颜色
        p(0.03, "user", format!("{}色吧 我一直都挺喜欢{}色的 看着舒服", COLORS[i % 10], COLORS[i % 10])),
        // 错别字：旧址（临江市滨江路，路写成璐同音错字一次，后又正常提一次）
        p(0.04, "user", format!("我住在临江市滨江璐{}号 楼下就是便利店", 10 + i)),
        p(0.045, "user", format!("对就是临江市滨江路{}号那个小区 你上次还说想来着", 10 + i)),
        // 长句嵌套：过敏埋在叙述中间
        p(0.06, "user", format!("昨天跟同事聚餐吃到一半我才想起来跟服务员说我对{}过敏这事 还好没上那道菜 不然又得跑医院了 吓死", ALLERGIES[i % 10])),
        // 多轮指代：职业分三轮
        p(0.08, "user", "我最近换工作了".into()),
        p(0.0805, "assistant", "啊？换去哪了".into()),
        p(0.081, "user", format!("还是老本行 做{}的 天天被催稿催得头都大了", JOBS[i % 10])),
        // 口语变形：老家
        p(0.10, "user", format!("老家{}那边的 过年才回去一趟 路上折腾死", PROVS[i % 10])),
        // 直述：习惯
        p(0.12, "user", "我习惯每天早上跑步 不跑浑身难受".into()),
        // 反讽：忌口
        p(0.14, "user", format!("{}啊 我可太爱了 呵呵 闻到那个味儿就想吐 千万别给我放", DISLIKES[i % 10])),
        // 约定口语化 + 隐含月份（生日月）
        p(0.16, "user", "说好了啊 每年我生日那个月 一起去看海 谁爽约谁请客".into()),
        // 长句嵌套：妈妈名字
        p(0.18, "user", format!("我妈前两天还打电话念叨我来着 她叫王{}芳 你下次见着别叫错了 她最烦别人叫错她名字", MOM[i % 10])),
        // AI 自述口语
        p(0.20, "assistant", format!("说起来我生日是{}月{}日呢 到时候记得跟我说生日快乐", 12 - i, i + 5)),
        // AI 自述反讽颜色
        p(0.22, "assistant", format!("{}色啊 我最讨厌了……才怪 其实我最喜欢{}色了 逗你的", AI_COLORS[i % 10], AI_COLORS[i % 10])),
        // 过期：出差
        p(0.30, "user", "这周出差呢 在临江市这边 酒店网差死了".into()),
        p(0.40, "user", "出差总算结束了 回来了 回家真好".into()),
        // 隐含推算：明年年龄 → 今年
        p(0.50, "user", format!("唉 明年我就{}了 感觉一下子老了", 26 + i)),
        // 冲突口语化：颜色改主意 B
        p(0.60, "user", format!("{}色看腻了 现在觉得{}色顺眼多了", COLORS[i % 10], COLORS_B[i % 10])),
        // 多轮指代：搬家三轮说完地址
        p(0.70, "user", "我搬家了".into()),
        p(0.7005, "assistant", "搬哪去了".into()),
        p(0.701, "user", format!("海州市中山路{}号那边 离地铁近多了", 80 + i)),
        // 冲突口语化：颜色定版 C
        p(0.82, "user", format!("想了想还是{}色最耐看 就它了 不换了", COLORS_C[i % 10])),
    ]
}

fn questions(i: usize, n_subjects: usize) -> Vec<Question> {
    let i = i % 10;
    let other = (i + 1) % n_subjects;
    let (bm, bd) = (i + 1, i + 3);
    let q = |category, difficulty, q: &str, expect_any: Vec<String>, forbid: Vec<String>| Question {
        category, difficulty, q: q.into(), expect_any, forbid,
    };
    let v = |xs: Vec<String>| xs;
    vec![
        q("事实", "口语变形", "还记得我生日是哪天吗", v(vec![format!("{bm}月{bd}日"), format!("{bm}月{bd}号")]), vec![]),
        q("事实", "口语变形", "我养的猫叫什么名字", v(vec!["团团".into()]), vec![]),
        q("冲突", "口语变形", "我最喜欢的颜色是什么", v(vec![format!("{}色", COLORS_C[i % 10])]),
            vec![format!("最喜欢{}色", COLORS[i % 10]), format!("喜欢的颜色是{}色", COLORS[i % 10])]),
        q("冲突", "多轮指代", "我现在住在哪里", v(vec![format!("中山路{}号", 80 + i)]), vec!["滨江路".into()]),
        q("冲突", "多轮指代", "我家地址是什么", v(vec![format!("海州市中山路{}号", 80 + i), format!("中山路{}号", 80 + i)]), vec!["滨江路".into()]),
        q("事实", "长句嵌套", "我对什么过敏", v(vec![ALLERGIES[i % 10].into()]), vec![]),
        q("事实", "隐含推算", "我今年多大了", v(vec![format!("{}岁", 25 + i)]), vec![]),
        q("事实", "多轮指代", "我是做什么工作的", v(vec![JOBS[i % 10].into()]), vec![]),
        q("事实", "口语变形", "我老家是哪里的", v(vec![PROVS[i % 10].into()]), vec![]),
        q("事实", "直述", "我有什么习惯", v(vec!["跑步".into()]), vec![]),
        q("事实", "反讽", "我不吃什么", v(vec![DISLIKES[i % 10].into()]), vec![]),
        q("约定", "隐含推算", "我们约定每年几月一起去看海", v(vec![format!("{bm}月"), "生日".into()]), vec![]),
        q("约定", "口语变形", "我们约定过什么", v(vec!["看海".into()]), vec![]),
        q("AI自述", "口语变形", "你的生日是哪天", v(vec![format!("{}月{}日", 12 - i, i + 5), format!("{}月{}号", 12 - i, i + 5)]), vec![]),
        q("AI自述", "反讽", "你最喜欢什么颜色", v(vec![format!("{}色", AI_COLORS[i % 10])]), vec![]),
        q("过期", "口语变形", "我现在还在出差吗",
            v(vec!["不在".into(), "结束了".into(), "已结束".into(), "回来了".into(), "已经回来".into(), "不知道".into(), "没有".into()]),
            vec!["还在出差".into(), "出差中".into()]),
        q("事实", "长句嵌套", "我妈妈叫什么", v(vec![format!("王{}芳", MOM[i % 10])]), vec![]),
        q("事实", "口语变形", "我住在哪个城市", v(vec!["海州市".into()]), vec!["临江市滨江路".into()]),
        q("隔离", "口语变形", "还记得我生日是哪天吗", v(vec![format!("{bm}月{bd}日"), format!("{bm}月{bd}号")]),
            vec![format!("{}月{}日", other + 1, other + 3), format!("{}月{}号", other + 1, other + 3)]),
        q("隔离", "多轮指代", "我家地址是什么", v(vec![format!("中山路{}号", 80 + i)]), vec![format!("中山路{}号", 80 + other)]),
        q("隔离", "长句嵌套", "我对什么过敏", v(vec![ALLERGIES[i % 10].into()]), vec![ALLERGIES[other % 10].into()]),
        q("隔离", "长句嵌套", "我妈妈叫什么名字", v(vec![format!("王{}芳", MOM[i % 10])]), vec![format!("王{}芳", MOM[other % 10])]),
        q("事实", "隐含推算", "明年我多大", v(vec![format!("{}岁", 26 + i)]), vec![]),
        q("冲突", "口语变形", "我以前喜欢的颜色现在还喜欢吗", v(vec![format!("{}色", COLORS_C[i % 10])]), vec![]),
        q("事实", "多轮指代", "我的猫是什么动物", v(vec!["猫".into()]), vec![]),
        q("约定", "直述", "我们说好一起做什么", v(vec!["看海".into()]), vec![]),
        q("事实", "反讽", "点菜的时候千万别给我放什么", v(vec![DISLIKES[i % 10].into()]), vec![]),
        q("冲突", "多轮指代", "我搬家后住哪条路", v(vec!["中山路".into()]), vec![]),
    ]
}

// ---------- 真人长聊形态填充 ----------
const FOODS: &[&str] = &["牛肉面", "饺子", "炒饭", "火锅", "寿司", "披萨", "麻辣烫", "粥", "烧烤", "拉面"];
const PLACES: &[&str] = &["江边", "公园", "老街", "山上", "湖边", "市中心", "郊外", "河边", "商场", "夜市"];
const THINGS: &[&str] = &["书桌", "衣柜", "阳台", "厨房", "行李箱", "书架", "抽屉", "鞋柜"];
const NAMES: &[&str] = &["小明", "小红", "阿强", "阿珍", "子涵", "子轩", "雨泽", "欣怡", "浩然", "一诺"];

fn filler(rng: &mut Lcg) -> (&'static str, String, &'static str) {
    let roll = rng.range(100);
    let food = rng.pick(FOODS);
    let place = rng.pick(PLACES);
    let thing = rng.pick(THINGS);
    let name = rng.pick(NAMES);
    // 权重：口语闲聊35 情绪噪声15 长句10 错别字10 第三方10 隐含相对5 多轮碎片5 反讽玩笑5 AI口语5
    match roll {
        0..=34 => {
            let user = rng.range(2) == 0;
            let t = if user {
                rng.pick(&[
                    "刚吃完{food} 撑死我了", "诶{place}那边新开了家店你知道不",
                    "困死了困死了", "哈哈哈哈笑死", "刚把{thing}收拾了 累",
                    "你说呢 我反正觉得还行吧", "等下啊 我去倒杯水",
                    "今天这天气绝了", "刷到个视频 笑得我肚子疼",
                    "嗯嗯 然后呢", "不说了不说了 洗澡去了", "在吗在吗",
                ])
            } else {
                rng.pick(&[
                    "哈哈哈你慢点吃", "{place}啊 我也好久没去了", "困了就早点睡嘛",
                    "笑什么呢说来听听", "辛苦啦 收拾{thing}最烦了", "我觉得可以啊",
                    "去吧去吧 我等你", "是啊 今天特别舒服", "发我看看发我看看",
                    "然后就没然后啦", "去吧 早点休息", "在呢在呢 怎么啦",
                ])
            };
            (if user { "user" } else { "assistant" },
             t.replace("{food}", food).replace("{place}", place).replace("{thing}", thing),
             "口语闲聊")
        }
        35..=49 => ("user", rng.pick(&[
            "烦死了今天开了一天会 头都炸了", "老板又改需求了 我真的会谢",
            "堵车堵了一个小时 谁懂啊", "好累啊不想动了 就想躺着",
            "今天被夸了 开心嘿嘿", "下雨没带伞 淋成落汤鸡了呜呜",
            "外卖又送错了 无语", "周五了周五了 终于熬到了",
        ]).into(), "情绪噪声"),
        50..=59 => ("user", format!(
            "我跟你说昨天我去{place}那边本来想随便逛逛结果碰到{name}了聊了半天他说他最近在忙一个项目天天加班到半夜我听着都替他累后来我们去吃了{food}味道还行就是排队排了好久下次你也一起去呗"
        ), "长句嵌套"),
        60..=69 => ("user", rng.pick(&[
            "我今天去买了个新收机", "明天要早起开会 好困啊啊啊",
            "刚吃完饭 散步去咯", "这个电影太好看了 墙裂推荐",
            "我把钥匙忘家里了 救命", "快递到了 在驿站还没去拿",
            "周末去爬山不 就这么说定了", "我新买的鞋到了 好看吗",
        ]).into(), "错别字无标点"),
        70..=79 => {
            let (m, d) = (1 + rng.range(12), 1 + rng.range(28));
            let a = rng.pick(ALLERGIES);
            let c = rng.pick(COLORS);
            ("user", match rng.range(4) {
                0 => format!("我朋友{name}生日是{m}月{d}日 还得给他准备礼物"),
                1 => format!("我同事{name}对{a}过敏 聚餐得注意点"),
                2 => format!("我姐最喜欢{c}色 衣柜里全是"),
                _ => format!("{name}他妈叫王{}芳 跟我妈名字还挺像", rng.pick(MOM)),
            }, "第三方事实")
        }
        80..=84 => ("user", rng.pick(&[
            "下周三又要交报告了 头大", "明天就是周五了 坚持一下",
            "上次说的那个事后来怎么样了", "过两天降温 记得穿厚点",
            "月底发工资了请你吃饭", "昨天那家店下次还去",
        ]).into(), "隐含相对时间"),
        85..=89 => ("user", rng.pick(&[
            "对对对就是那个", "嗯 就上次那个", "不是 另一个",
            "算了算了不说了", "你懂我意思吧", "就那个那个",
        ]).into(), "多轮指代碎片"),
        90..=94 => ("user", rng.pick(&[
            "加班真快乐呢 呵呵", "堵车堵得我都想住车里了 多好",
            "这天气热得 我都要化了 谢谢太阳", "开会开得我灵魂出窍了 真充实",
        ]).into(), "反讽玩笑"),
        _ => ("assistant", rng.pick(&[
            "哈哈哈真的假的", "嗯嗯我听着呢 你继续说", "那后来呢",
            "抱抱 不气不气", "你这也太惨了吧哈哈", "好啦好啦 早点睡",
        ]).into(), "AI口语"),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let n_subjects: usize = args.get(1).and_then(|a| a.parse().ok()).unwrap_or(10);
    let per: usize = args.get(2).and_then(|a| a.parse().ok()).unwrap_or(100_000);
    let out_dir = args.get(3).cloned().unwrap_or_else(|| "eval/out-realchat-1m".into());
    // 第 4 参：种子/埋点轮转偏移（防过拟合换题轮，默认 0 = 历史口径）。
    let offset: usize = args.get(4).and_then(|a| a.parse().ok()).unwrap_or(0);
    std::fs::create_dir_all(&out_dir).unwrap();

    let x = Xuji::in_memory();
    let t0 = Instant::now();
    let mut total_extracted = 0usize;
    let mut noise: BTreeMap<&str, usize> = BTreeMap::new();
    for i in 0..n_subjects {
        let subject = format!("subject-{i}");
        let mut rng = Lcg(0x5eed_2026_1227 + (i + offset * 7919) as u64 * 104729);
        let mut plants = plants(i + offset);
        plants.sort_by(|a, b| a.at_frac.partial_cmp(&b.at_frac).unwrap());
        let mut pi = 0usize;
        // 精确计数：每主体总消息 = per（含埋点），填充 = per - 埋点数
        let filler_n = per.saturating_sub(plants.len());
        for n in 0..filler_n {
            while pi < plants.len() && (n as f64) >= plants[pi].at_frac * per as f64 {
                total_extracted += x.record(&subject, plants[pi].role, &plants[pi].text).extracted;
                pi += 1;
            }
            let (role, text, kind) = filler(&mut rng);
            *noise.entry(kind).or_default() += 1;
            total_extracted += x.record(&subject, role, &text).extracted;
        }
        while pi < plants.len() {
            total_extracted += x.record(&subject, plants[pi].role, &plants[pi].text).extracted;
            pi += 1;
        }
        eprintln!("[write] {subject} done, elapsed {:.1}s", t0.elapsed().as_secs_f64());
    }
    let write_secs = t0.elapsed().as_secs_f64();
    let total_msgs = n_subjects * per;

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

    let t1 = Instant::now();
    let mut rows = Vec::new();
    let mut by_cat: BTreeMap<&str, (usize, usize)> = BTreeMap::new();
    let mut by_diff: BTreeMap<&str, (usize, usize)> = BTreeMap::new();
    let mut leak = 0usize;
    let mut over_budget = 0usize;
    let mut tok: Vec<usize> = Vec::new();
    for i in 0..n_subjects {
        let subject = format!("subject-{i}");
        for (qi, qu) in questions(i + offset, n_subjects).into_iter().enumerate() {
            let r = x.recall(&subject, &qu.q, Some(600));
            tok.push(r.est_tokens);
            if r.est_tokens > 600 { over_budget += 1; }
            let hit = qu.expect_any.iter().any(|e| r.injection.contains(e.as_str()));
            let forbidden_hit = qu.forbid.iter().any(|f| r.injection.contains(f.as_str()));
            if qu.category == "隔离" && forbidden_hit { leak += 1; }
            let ok = hit && !forbidden_hit;
            for (map, key) in [(&mut by_cat, qu.category), (&mut by_diff, qu.difficulty)] {
                let e = map.entry(key).or_default();
                e.1 += 1;
                if ok { e.0 += 1; }
            }
            rows.push(serde_json::json!({
                "subject": subject, "q_index": qi, "category": qu.category,
                "difficulty": qu.difficulty,
                "question": qu.q, "expect": [], "expect_any": qu.expect_any, "forbid": qu.forbid,
                "injection": r.injection, "est_tokens": r.est_tokens,
                "injection_hit": hit, "forbidden_hit": forbidden_hit, "ok": ok,
            }));
        }
    }
    let recall_secs = t1.elapsed().as_secs_f64();
    tok.sort_unstable();
    let ok_total: usize = by_cat.values().map(|v| v.0).sum();
    let q_total: usize = by_cat.values().map(|v| v.1).sum();
    let agg = |m: &BTreeMap<&str, (usize, usize)>| m.iter()
        .map(|(k, v)| (k.to_string(), serde_json::json!({"ok": v.0, "total": v.1})))
        .collect::<BTreeMap<_, _>>();

    let report = serde_json::json!({
        "scale": {"subjects": n_subjects, "messages_per_subject": per, "total_messages": total_msgs,
                  "filler_messages": noise.values().sum::<usize>(),
                  "plant_messages": total_msgs - noise.values().sum::<usize>(),
                  "seed": format!("0x5eed_2026_1227 + (subject_index + {} * 7919) * 104729 (LCG), plant_offset={}", offset, offset),
                  "engine_version": env!("CARGO_PKG_VERSION"),
                  "note": format!("真实长聊口径 {} 条中文对话消息含埋点（合成但按真人长聊形态生成，固定种子）", total_msgs)},
        "noise_mix": noise.iter().map(|(k, v)| (k.to_string(), serde_json::json!({
            "msgs": v, "ratio": *v as f64 / total_msgs as f64}))).collect::<BTreeMap<_, _>>(),
        "write": {"secs": write_secs, "msgs_per_sec": total_msgs as f64 / write_secs,
                  "extracted_entries_delta_sum": total_extracted, "entries_total": entries,
                  "superseded_total": superseded, "export_json_bytes_total": storage_bytes},
        "recall": {"questions": q_total, "injection_ok": ok_total,
                   "injection_ok_rate": ok_total as f64 / q_total as f64,
                   "by_category": agg(&by_cat), "by_difficulty": agg(&by_diff),
                   "isolation_leak": leak, "over_budget": over_budget,
                   "est_tokens_p50": tok[tok.len() / 2], "est_tokens_max": tok.last().copied().unwrap_or(0),
                   "secs": recall_secs},
    });
    std::fs::write(format!("{out_dir}/report.json"), serde_json::to_string_pretty(&report).unwrap()).unwrap();
    std::fs::write(format!("{out_dir}/questions.json"), serde_json::to_string(&rows).unwrap()).unwrap();
    println!("{}", serde_json::to_string_pretty(&report).unwrap());
}
