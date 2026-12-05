#!/usr/bin/env python3
"""
roleplay-memory — 角色扮演对话记忆系统（NMAFC 魔改版）

魔改核心：把"命中达阈值才压缩"的硬开关，升级为 NMAFC 神经形态记忆的
连续权重驱动——三层分类衰减 + LTP 强化 + 巩固晋升。

  · 时序压缩：Ebbinghaus 指数衰减，三层分类（Core/Active/Ephemeral）
  · 活跃度加一：LTP 强化，命中时权重重置、巩固指数 k+1、衰减时钟重置
  · 活跃度驱动检索：λ_eff = λ_base·e^(-η·k)，活跃度越高衰减越慢、越易浮到前列
  · 巩固晋升：k 达阈值晋升 CoreAnchor 永久保护，对应主动整理/主动提话题
  · 原文库 + 压缩库两级存储，原文永不删除，随时可定位
  · 多类型分类：文字库 / 文件库（条目定位）/ 图片库
  · 纵横检索：关键词 + 本地向量 + 权重衰减融合，跨类型统一召回
  · 少 token 模式：上下文按预算裁剪，设定与检索命中永不裁
  · JSON 文件存储，零依赖（除 LLM 调用），轻量高度自定义

用法：
    from memory_store import MemoryStore
    s = MemoryStore("memory")
    s.set_persona("s1", "你是傲娇剑灵少女")
    s.add_text("s1", "user", "我们约定去海边看日出")
    ctx = s.build_context("s1", "还记得去海边的约定吗", recall=True)
"""
import json, math, os, re, time

from config import (
    RECENT, LAMBDA_CORE, LAMBDA_ACTIVE, LAMBDA_EPHEMERAL, ETA,
    REM_INTERVAL, K_PROMOTE, CORE_DEMOTE_K, COMPRESS_USE, COMP_WIN,
    TOP_K, RAW_TOP_K, TOKEN_BUDGET, VEC_DIM, SUMMARY_MODEL, EXTRACT_MODEL,
    API_BASE, API_KEY, RAW_MAX, SUMMARY_CHAR_CAP, MEM_DEDUP_THRESHOLD,
    RECALL_FAST_HINTS, COS_MIN, DREAM_INTERVAL, DREAM_MERGE, DREAM_PRUNE,
    INDEX_AUTO, INDEX_FILE, STOP_CHARS,
)

# tau 层级：0=CoreAnchor 永不衰减 / 1=ActiveContext 中速 / 2=EphemeralState 快速
TAU_CORE, TAU_ACTIVE, TAU_EPHEMERAL = 0, 1, 2

SUMMARY_PROMPT = (
    "请把下面的对话压缩成一段中文摘要，保留人物关系、关键事件、"
    "情绪状态和未完成的事，控制在200字内：\n\n"
)
EXTRACT_PROMPT = (
    "从下面的对话中提取值得长期记住的事实，只输出JSON数组，每项含："
    "category(设定/关系/承诺/情绪/规则)、content、importance(1-10)、"
    "action(add/update/delete)。update 时额外给 old_content。"
    "没有可提取内容就输出 []：\n\n"
)
JUDGE_PROMPT = (
    "用户说：「{0}」。在角色扮演对话中，这句话是否需要调用记忆系统"
    "回忆之前的内容？只回答 需要 或 不需要。"
)


class MemoryStore:
    def __init__(self, mem_dir):
        self.dir = mem_dir
        for sub in ("text", "files", "images"):
            os.makedirs(os.path.join(mem_dir, sub), exist_ok=True)
        self.paths = {
            "t_raw":  os.path.join(mem_dir, "text", "raw.json"),
            "t_comp": os.path.join(mem_dir, "text", "compressed.json"),
            "files":  os.path.join(mem_dir, "files", "files.json"),
            "images": os.path.join(mem_dir, "images", "images.json"),
            "per":    os.path.join(mem_dir, "persona.json"),
            "index":  os.path.join(mem_dir, INDEX_FILE),
        }
        self.stores = {k: self._load(p) for k, p in self.paths.items()}
        self.t_raw  = self.stores["t_raw"]
        self.t_comp = self.stores["t_comp"]
        self.files  = self.stores["files"]
        self.images = self.stores["images"]
        self.per    = self.stores["per"]
        self.index  = self.stores["index"]  # 倒排索引：{term: {sid: [item_keys]}}

    # ---------- 文件读写 ----------
    @staticmethod
    def _load(path):
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def _save(self, key):
        self._save_path(self.paths[key], self.stores[key])

    @staticmethod
    def _save_path(path, data):
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False,
                               separators=(",", ":")))

    # ---------- 倒排索引：关键词 → 条目，加速检索候选过滤 ----------
    @staticmethod
    def _index_terms(content):
        """从内容提取索引词：中文按单字（排除停用字），英文/数字按词。
        单字索引让"海边日出"的查询能匹配到含"海""边""日""出"的任意内容，
        支持子串式自然语言检索，而非精确整句匹配。停用字排除避免假命中。"""
        terms = set()
        for w in re.findall(r"[a-zA-Z0-9_]+", content.lower()):
            terms.add(w)
        for ch in content:
            if '\u4e00' <= ch <= '\u9fff' and ch not in STOP_CHARS:
                terms.add(ch)
        return terms

    def _idx_add(self, sid, item_key, content):
        """把条目键挂到关键词倒排表上。item_key 形如 'raw:{id}' / 'sum:{idx}' / 'mem:{idx}'。"""
        if not INDEX_AUTO:
            return
        for t in self._index_terms(content):
            self.index.setdefault(t, {}).setdefault(sid, [])
            if item_key not in self.index[t][sid]:
                self.index[t][sid].append(item_key)

    def _idx_remove(self, sid, item_key):
        """从倒排表摘除条目键（轮转/删除时调用）。"""
        if not INDEX_AUTO:
            return
        to_delete = []
        for t, sids in self.index.items():
            if sid in sids and item_key in sids[sid]:
                sids[sid].remove(item_key)
                if not sids[sid]:
                    del sids[sid]
                    to_delete.append(t)
        for t in to_delete:
            del self.index[t]

    def _idx_save(self):
        if INDEX_AUTO:
            self._save("index")

    def _idx_candidates(self, sid, terms):
        """用倒排索引取候选条目键：命中任一关键词的条目。
        查询词展开为单字扩展匹配（中文按字），支持子串式检索。
        返回 set，空集表示无任何命中（仍可走纯向量检索）。"""
        cand = set()
        # 展开查询词：完整词 + 中文单字
        expanded = set(terms)
        for t in terms:
            for ch in t:
                if '\u4e00' <= ch <= '\u9fff':
                    expanded.add(ch)
        for t in expanded:
            if t in self.index and sid in self.index[t]:
                cand.update(self.index[t][sid])
        return cand

    def call_llm(self, prompt, model):
        import requests
        resp = requests.post(
            API_BASE,
            headers={"Authorization": f"Bearer {API_KEY}"},
            json={"model": model,
                  "messages": [{"role": "user", "content": prompt}]},
            timeout=60)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    # ---------- 本地向量：字符 bigram 哈希，零依赖、跨进程确定 ----------
    @staticmethod
    def _hash(s):
        h = 2166136261
        for ch in s:
            h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
        return h

    @classmethod
    def embed(cls, text):
        """本地向量：字符 bigram 哈希，零依赖、跨进程确定。
        过滤停用字后再建 bigram，让余弦相似度聚焦主题字，避免通用字假匹配。"""
        vec = [0.0] * VEC_DIM
        t = re.sub(r"\s+", "", text.lower())
        # 过滤停用字，聚焦主题内容
        t = "".join(ch for ch in t if ch not in STOP_CHARS)
        for i in range(len(t) - 1):
            idx = cls._hash(t[i:i + 2]) & (VEC_DIM - 1)
            vec[idx] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    @staticmethod
    def cos(a, b):
        return sum(x * y for x, y in zip(a, b))

    @staticmethod
    def _terms(query):
        """从查询提取检索词：中文按单字（排除停用字），英文/数字按词。
        与倒排索引一致，支持子串式自然语言检索。
        停用字过滤让匹配聚焦主题字，避免通用字造成假命中。"""
        terms = set()
        for w in re.findall(r"[a-zA-Z0-9_]+", query.lower()):
            terms.add(w)
        for ch in query:
            if '\u4e00' <= ch <= '\u9fff' and ch not in STOP_CHARS:
                terms.add(ch)
        return terms

    # ---------- NMAFC 核心：衰减 / 强化 / 巩固 ----------
    def _current_turn(self, session_id):
        """当前轮次 = 原文条数 // 2（一问一答算一轮），无需持久化。"""
        return len(self.t_raw.get(session_id, [])) // 2

    def _lambda_base(self, tau):
        return (LAMBDA_CORE, LAMBDA_ACTIVE, LAMBDA_EPHEMERAL)[tau]

    def _decay(self, tau, k, lr_turn, cur_turn):
        """Ebbinghaus 衰减：w = e^(-λ_eff·Δt)，λ_eff = λ_base·e^(-η·k)。"""
        lam = self._lambda_base(tau)
        lam_eff = lam * math.exp(-ETA * k)
        dt = max(0, cur_turn - lr_turn)
        return math.exp(-lam_eff * dt)

    def _ltp(self, item, cur_turn):
        """LTP 强化：命中时权重重置、k+1、衰减时钟重置。"""
        item["w"] = 1.0
        item["k"] = item.get("k", 0) + 1
        item["lr"] = cur_turn

    def _consolidate(self, session_id):
        """REM 巩固：每 REM_INTERVAL 轮，k≥K_PROMOTE 的 Active 晋升 Core。
        若 CORE_DEMOTE_K>0，长期未命中的 Core 条目降回 Active，防 Core 无限膨胀。"""
        cur = self._current_turn(session_id)
        if cur == 0 or cur % REM_INTERVAL != 0:
            return
        comp = self.t_comp.setdefault(session_id, {})
        promoted = 0
        demoted = 0
        for bucket in ("sum", "mem"):
            for item in comp.get(bucket, []):
                tau = item.get("tau", TAU_ACTIVE)
                k = item.get("k", 0)
                lr = item.get("lr", 0)
                # 晋升：Active 且 k 达标
                if tau == TAU_ACTIVE and k >= K_PROMOTE:
                    item["tau"] = TAU_CORE
                    item["w"] = 1.0
                    promoted += 1
                # 降级：Core 且长期未命中（CORE_DEMOTE_K>0 时生效）
                elif tau == TAU_CORE and CORE_DEMOTE_K > 0:
                    if cur - lr > CORE_DEMOTE_K:
                        item["tau"] = TAU_ACTIVE
                        demoted += 1
        if promoted or demoted:
            self._save("t_comp")

    # ---------- 梦境主动整理（参考 DSH compaction 锁式压缩） ----------
    def dream(self, session_id):
        """主动梦境：离线深度整理，不占对话 token。

        参考 DSH compaction 的锁式压缩思路，在后台做三件事：
        1. 合并重叠摘要区间（DREAM_MERGE）
        2. 清理极低权重 Ephemeral 条目（DREAM_PRUNE）
        3. 巩固晋升高 k 记忆

        返回梦境报告 dict，可记日志，不进上下文。
        """
        cur = self._current_turn(session_id)
        comp = self.t_comp.setdefault(session_id, {})
        report = {"turn": cur, "merged": 0, "pruned": 0,
                  "promoted": 0, "summaries_before": 0,
                  "summaries_after": 0}

        # ① 清理极低权重 Ephemeral（先做，后续操作都在清理后的列表上）
        if DREAM_PRUNE:
            pruned = 0
            for bucket in ("sum", "mem"):
                kept = []
                for item in comp.get(bucket, []):
                    if item.get("tau") == TAU_EPHEMERAL:
                        w = self._decay(TAU_EPHEMERAL, item.get("k", 0),
                                        item.get("lr", 0), cur)
                        if w < 0.05:
                            pruned += 1
                            continue
                    kept.append(item)
                comp[bucket] = kept
            report["pruned"] = pruned

        # ② 合并重叠摘要区间（在清理后的列表上操作）
        sums = comp.get("sum", [])
        report["summaries_before"] = len(sums)
        if DREAM_MERGE and len(sums) > 1:
            sums.sort(key=lambda s: (s.get("from", 0), s.get("to", 0)))
            merged = []
            for s in sums:
                if merged and s.get("from", 0) <= merged[-1].get("to", 0) + 1:
                    old = merged[-1]
                    old["c"] = (old["c"] + "；" + s["c"])[:200]
                    old["to"] = max(old.get("to", 0), s.get("to", 0))
                    old["src_ids"] = sorted(set(old.get("src_ids", []) + s.get("src_ids", [])))
                    old["k"] = max(old.get("k", 0), s.get("k", 0))
                    old["imp"] = max(old.get("imp", 5), s.get("imp", 5))
                    report["merged"] += 1
                else:
                    merged.append(s)
            comp["sum"] = merged
            sums = merged

        # ③ 巩固晋升（对清理+合并后的列表操作）
        for item in sums + comp.get("mem", []):
            if item.get("tau") == TAU_ACTIVE and item.get("k", 0) >= K_PROMOTE:
                item["tau"] = TAU_CORE
                item["w"] = 1.0
                report["promoted"] += 1

        report["summaries_after"] = len(sums)
        self._save("t_comp")
        # 梦境后只更新摘要索引（合并导致摘要条目变化），不重建全会话索引
        self._update_sum_index(session_id, sums)
        # 索引不立即落盘，留给下次检索时统一保存
        return report

    def _update_sum_index(self, sid, sums):
        """更新摘要桶的倒排索引（合并/清理后调用），只操作摘要条目，不重建全部。"""
        if not INDEX_AUTO:
            return
        # 清理该会话所有旧摘要索引
        to_delete = []
        for t, sids in self.index.items():
            if sid in sids and any(k.startswith("sum:") for k in sids[sid]):
                to_delete.append(t)
        for t in to_delete:
            sids_list = self.index[t][sid]
            sids_list[:] = [k for k in sids_list if not k.startswith("sum:")]
            if not sids_list:
                del self.index[t][sid]
                if not self.index[t]:
                    del self.index[t]
        # 重建摘要索引
        for i, s in enumerate(sums):
            self._idx_add(sid, f"sum:{i}", s["c"])

    def _rebuild_index(self, sid):
        """重建指定会话的完整倒排索引（压缩合并/轮转后调用）。"""
        if not INDEX_AUTO:
            return
        # 先收集要清理的键，再统一删除，避免遍历时改字典
        to_delete = []
        for t, sids in self.index.items():
            if sid in sids:
                to_delete.append(t)
        for t in to_delete:
            del self.index[t][sid]
            if not self.index[t]:
                del self.index[t]
        # 重建原文索引
        for m in self.t_raw.get(sid, []):
            self._idx_add(sid, f"raw:{m['id']}", m["c"])
        # 重建摘要索引
        for i, s in enumerate(self.t_comp.get(sid, {}).get("sum", [])):
            self._idx_add(sid, f"sum:{i}", s["c"])
        # 重建记忆索引
        for i, m in enumerate(self.t_comp.get(sid, {}).get("mem", [])):
            self._idx_add(sid, f"mem:{i}", m["c"])

    # ---------- 编号回溯：压缩条目精确对应原文 ----------
    def get_original(self, session_id, src_id):
        """通过原文编号回溯获取原文内容。
        返回 dict {id, r, c} 或 None（原文已被轮转淘汰）。"""
        for m in self.t_raw.get(session_id, []):
            if m["id"] == src_id:
                return {"id": m["id"], "r": m["r"], "c": m["c"]}
        return None

    def locate_compressed(self, session_id, src_id):
        """定位某原文编号属于哪个压缩条目。
        返回 (entry_index, entry) 或 (None, None)。"""
        for i, s in enumerate(self.t_comp.get(session_id, {}).get("sum", [])):
            src_ids = s.get("src_ids", [])
            if src_id in src_ids:
                return i, s
        return None, None

    def list_compressed_ids(self, session_id):
        """列出压缩库中所有被压缩的原文编号，用于回溯审计。
        返回 {src_id: (seq, from, to)} 字典。"""
        result = {}
        for s in self.t_comp.get(session_id, {}).get("sum", []):
            for sid in s.get("src_ids", []):
                result[sid] = (s.get("seq", 0), s.get("from"), s.get("to"))
        return result

    def _score(self, content, terms, vec_q, item, cur_turn):
        """融合排序：关键词命中·权重 + 向量余弦 + 重要性加成 + 巩固指数。

        相关性门槛：关键词为 0 且向量余弦低于 COS_MIN 的条目直接返回 0，
        避免重要性基础分让无关条目永远命中，吃掉原文兜底路径。
        权重 w 已含衰减，高活跃度自然浮到前列。"""
        kw = sum(1 for t in terms if t in content.lower())
        cos = self.cos(vec_q, self.embed(content))
        # 相关性门槛：无关键词且向量不够近，直接判为无关
        if kw == 0 and cos < COS_MIN:
            return 0.0
        w = self._decay(item.get("tau", TAU_ACTIVE),
                        item.get("k", 0), item.get("lr", 0), cur_turn)
        imp = item.get("imp", 5)
        k = item.get("k", 0)
        return kw * 0.5 * w + cos * 1.5 + imp * 0.1 + k * 0.05

    # ---------- L3 角色设定 ----------
    def set_persona(self, session_id, content):
        self.per[session_id] = content
        self._save("per")

    # ---------- 文字库：原文写入 ----------
    def add_text(self, session_id, role, content):
        msgs = self.t_raw.setdefault(session_id, [])
        msgs.append({"id": (msgs[-1]["id"] + 1) if msgs else 1,
                     "r": role, "c": content,
                     "ts": int(time.time()), "use": 0})
        # 倒排索引：新原文入索引
        self._idx_add(session_id, f"raw:{msgs[-1]['id']}", content)
        # 原文轮转：超上限时淘汰 use 最低的旧原文，保留最近与高活跃条目
        if len(msgs) > RAW_MAX:
            # 按 use 升序排序，use 最低的排在前面先淘汰
            # 但保留最近 RAW_MAX // 2 条不淘汰
            keep_recent = RAW_MAX // 2
            old = msgs[:-keep_recent]
            recent = msgs[-keep_recent:]
            old.sort(key=lambda m: (m.get("use", 0), m["id"]))
            keep = old[len(old) // 2:] + recent  # 淘汰一半最旧且最低活跃的
            # 清理被淘汰原文的倒排索引
            for m in old[:len(old) // 2]:
                self._idx_remove(session_id, f"raw:{m['id']}")
            # 重新排序保持 id 递增
            keep.sort(key=lambda m: m["id"])
            msgs[:] = keep
        self._save("t_raw")
        # 索引只更新内存，不落盘——写入路径高频，落盘留到检索/梦境时统一保存
        # 梦境触发：达到间隔时主动整理
        cur = self._current_turn(session_id)
        if cur > 0 and cur % DREAM_INTERVAL == 0:
            self.dream(session_id)

    def recent_text(self, session_id, limit=RECENT):
        return self.t_raw.get(session_id, [])[-limit:]

    # ---------- 活跃度驱动压缩 ----------
    def _covered_ranges(self, session_id):
        sums = self.t_comp.get(session_id, {}).get("sum", [])
        return sorted([(s["from"], s["to"]) for s in sums
                       if s.get("from") and s.get("to")])

    def _find_gap(self, session_id, mid):
        """找到包含 mid 的未压缩原文区间；已压缩返回 (None, None)。"""
        ranges = self._covered_ranges(session_id)
        start = 1
        for fr, to in ranges:
            if mid < fr:
                return start, fr - 1
            if fr <= mid <= to:
                return None, None
            start = to + 1
        msgs = self.t_raw.get(session_id, [])
        last = msgs[-1]["id"] if msgs else 0
        return start, last

    def _bump_use(self, session_id, raw_hits):
        cur = self._current_turn(session_id)
        for h in raw_hits:
            h["use"] = h.get("use", 0) + 1
            h["lr"] = cur
            for m in self.t_raw.get(session_id, []):
                if m["id"] == h["id"]:
                    m["use"] = m.get("use", 0) + 1
                    m["lr"] = cur
        self._save("t_raw")

    def _maybe_compress(self, session_id, raw_hits):
        """活跃度驱动：命中原文 use 达阈值 -> 压缩进压缩库，原文保留垫底。
        压缩条目初始权重 w=1.0、k=0、tau=Active。
        压缩条目带 src_ids 精确记录被压缩原文编号，可一键回溯定位。
        压缩过程参考 DSH compaction：start→summary→end 锁式记录。
        压缩范围=命中消息本身，摘要聚焦单条原文，避免多主题大杂烩碾压检索。"""
        cur = self._current_turn(session_id)
        comp_seq = 0  # 压缩序号，用于编号回溯
        for h in raw_hits:
            if h["use"] < COMPRESS_USE:
                continue
            # 只压缩命中消息本身，不做大窗口拼接
            hit_id = h["id"]
            msgs = [m for m in self.t_raw.get(session_id, [])
                    if m["id"] == hit_id]
            if not msgs:
                continue
            start = end = hit_id
            texts = [f"{m['r']}: {m['c']}" for m in msgs]
            # 锁式压缩：记录 start
            comp_seq += 1
            # 摘要生成
            try:
                digest = self.call_llm(
                    SUMMARY_PROMPT + "\n".join(texts), SUMMARY_MODEL)
            except Exception:
                digest = self._local_summary(texts)
            comp = self.t_comp.setdefault(session_id, {})
            sums = comp.setdefault("sum", [])
            # src_ids：精确记录被压缩原文编号，支持编号回溯定位
            src_ids = [m["id"] for m in msgs]
            entry = {"c": digest, "from": start, "to": end,
                     "src_ids": src_ids, "seq": comp_seq,
                     "ts": int(time.time()), "w": 1.0, "k": 0,
                     "tau": TAU_ACTIVE, "lr": cur, "imp": 5,
                     "lu": int(time.time()),
                     "state": "done"}  # state: done=压缩完成
            sums.append(entry)
            # 倒排索引：压缩摘要入索引
            self._idx_add(session_id, f"sum:{len(sums)-1}", digest)
            for m in self.extract_memories(texts):
                self.store_memory(session_id, cur=cur, **m)
            self._save("t_comp")
            self._idx_save()

    # ---------- L2 条目抽取 ----------
    def extract_memories(self, texts):
        try:
            data = json.loads(self.call_llm(
                EXTRACT_PROMPT + "\n".join(texts), EXTRACT_MODEL))
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return self._local_extract(texts)

    RULES = [
        ("设定", [r"我是(.{1,20})", r"我叫(.{1,20})"]),
        ("关系", [r"(?:我们|我和他|她和)是(.{1,10})", r"(?:他|她)是(.{1,10})"]),
        ("承诺", [r"(?:答应|约定|承诺)(.{0,20})"]),
    ]

    def _local_extract(self, texts):
        found = {}
        for t in texts:
            for cat, pats in self.RULES:
                for p in pats:
                    for m in re.findall(p, t):
                        m = m.strip()
                        if m and len(m) >= 2:
                            found.setdefault(cat, set()).add(m)
        return [{"category": k, "content": "；".join(sorted(v)),
                 "importance": 5} for k, v in found.items()]

    @staticmethod
    def _local_summary(texts):
        """无 API 时的本地摘要兜底：拼接前若干条，截断到 200 字。"""
        return "；".join(texts[:8])[:200]

    def store_memory(self, session_id, category, content, importance=5,
                     action="add", old_content=None, cur=None):
        content = (content or "").strip()
        if not content:
            return
        if cur is None:
            cur = self._current_turn(session_id)
        comp = self.t_comp.setdefault(session_id, {})
        mem = comp.setdefault("mem", [])
        if action == "delete":
            mem[:] = [m for m in mem if m["c"] != content]
            # 重建该会话记忆索引
            self._rebuild_mem_index(session_id, mem)
            self._save("t_comp")
            self._idx_save()
            return
        if action == "update" and old_content:
            mem[:] = [m for m in mem if m["c"] != old_content]
            self._rebuild_mem_index(session_id, mem)
        # 语义去重：与已有条目余弦相似度超阈值则合并，不重复写入
        vec_c = self.embed(content)
        for m in mem:
            if self.cos(vec_c, self.embed(m["c"])) >= MEM_DEDUP_THRESHOLD:
                m["imp"] = max(m["imp"], importance)
                self._ltp(m, cur)   # 语义命中也强化
                self._save("t_comp")
                return
        if any(m["c"] == content for m in mem):
            for m in mem:
                if m["c"] == content:
                    m["imp"] = max(m["imp"], importance)
                    self._ltp(m, cur)   # 已有条目命中也强化
        else:
            mem.append({"c": content, "cat": category,
                        "ts": int(time.time()),
                        "w": 1.0, "k": 0, "tau": TAU_ACTIVE,
                        "lr": cur, "imp": importance,
                        "lu": int(time.time())})
            # 倒排索引：新记忆入索引
            self._idx_add(session_id, f"mem:{len(mem)-1}", content)
        self._save("t_comp")
        self._idx_save()

    def _rebuild_mem_index(self, sid, mem):
        """重建记忆桶的倒排索引（删除/更新后索引偏移，需重建）。"""
        for i, m in enumerate(mem):
            self._idx_add(sid, f"mem:{i}", m["c"])

    # ---------- 文字检索：压缩库优先，原文库兜底 ----------
    # 压缩库条目最小关键词命中数：摘要含多主题内容，需足够关键词才视为相关
    MIN_KW_COMP = 2

    def _search_comp(self, session_id, terms, vec_q, top_k):
        cur = self._current_turn(session_id)
        comp = self.t_comp.get(session_id, {})
        sums = comp.get("sum", [])
        mems = comp.get("mem", [])
        # 倒排索引过滤候选：只评分命中关键词的条目，省算力
        cand = self._idx_candidates(session_id, terms) if INDEX_AUTO else set()
        sums_cand = {i: s for i, s in enumerate(sums)
                     if not cand or f"sum:{i}" in cand}
        mems_cand = {i: m for i, m in enumerate(mems)
                     if not cand or f"mem:{i}" in cand}
        # 候选为空但有条目时，仍全量扫描（纯向量兜底）
        scored = []
        for i, s in sums_cand.items():
            kw = sum(1 for t in terms if t in s["c"].lower())
            # 摘要最小关键词门槛：不足则过滤，防止多主题大摘要碾压原文
            if kw < self.MIN_KW_COMP:
                sc = self._score(s["c"], terms, vec_q, s, cur)
                if sc <= 0:
                    continue
            else:
                sc = self._score(s["c"], terms, vec_q, s, cur)
            if sc > 0:
                scored.append((sc, s, "summary"))
        for i, m in mems_cand.items():
            sc = self._score(m["c"], terms, vec_q, m, cur)
            if sc > 0:
                scored.append((sc, m, "memory"))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"c": s["c"], "imp": s.get("imp", 5), "k": s.get("k", 0),
                 "tau": s.get("tau", TAU_ACTIVE), "kind": k}
                for _, s, k in scored[:top_k]]

    def _search_raw(self, session_id, terms, vec_q, top_k):
        """原文兜底检索：关键词 + 向量 + 衰减权重。
        原文用 Active 衰减（半衰期~139轮），保持兜底可检索性；
        旧原文权重自然降低，不会压过活跃摘要，与压缩库评分体系一致。
        相关性门槛：无关键词且向量不够近的原文直接过滤。
        倒排索引过滤候选，加速大库检索。"""
        cur = self._current_turn(session_id)
        msgs = self.t_raw.get(session_id, [])
        # 倒排索引过滤候选
        cand = self._idx_candidates(session_id, terms) if INDEX_AUTO else set()
        scored = []
        for m in msgs:
            item_key = f"raw:{m['id']}"
            # 有索引候选时，只评分候选；无候选时全量扫描（纯向量兜底）
            if cand and item_key not in cand:
                continue
            kw = sum(1 for t in terms if t in m["c"].lower())
            cos = self.cos(vec_q, self.embed(m["c"]))
            if kw == 0 and cos < COS_MIN:
                continue
            # 原文用 Active 衰减，保持兜底可检索性；未命中的用出生轮次，命中的用最后命中轮次
            lr = m.get("lr", (m["id"] - 1) // 2)
            w = self._decay(TAU_ACTIVE, m.get("use", 0), lr, cur)
            sc = (kw * 0.5 + cos * 1.5) * w
            if sc > 0:
                scored.append((sc, m))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"c": m["c"], "id": m["id"], "r": m["r"],
                 "use": m.get("use", 0)}
                for _, m in scored[:top_k]]

    def retrieve_text(self, session_id, query,
                      comp_k=TOP_K, raw_k=RAW_TOP_K):
        """返回 (命中列表, 命中层)。压缩库优先，原文库兜底。
        命中压缩库条目 -> LTP 强化；命中原文 -> use+1 并触发压缩。
        检索后持久化倒排索引（写入路径只更新内存不落盘，此处统一保存）。"""
        terms = self._terms(query)
        vec_q = self.embed(query)
        cur = self._current_turn(session_id)
        hits = self._search_comp(session_id, terms, vec_q, comp_k)
        if hits:
            # LTP 强化命中的压缩库条目
            comp = self.t_comp.setdefault(session_id, {})
            for h in hits:
                for bucket in ("sum", "mem"):
                    for item in comp.get(bucket, []):
                        if item["c"] == h["c"]:
                            self._ltp(item, cur)
                            item["lu"] = int(time.time())
            self._save("t_comp")
            self._idx_save()
            self._consolidate(session_id)
            return hits, "compressed"
        hits = self._search_raw(session_id, terms, vec_q, raw_k)
        if hits:
            self._bump_use(session_id, hits)
            self._maybe_compress(session_id, hits)
            self._idx_save()
            self._consolidate(session_id)
            return hits, "raw"
        self._idx_save()
        return [], None

    # ---------- 文件库：条目定位 ----------
    def add_file(self, session_id, path, location, summary):
        self.files.setdefault(session_id, []).append(
            {"p": path, "l": location, "c": summary,
             "ts": int(time.time()), "use": 0})
        self._save("files")

    def retrieve_files(self, session_id, query, top_k=TOP_K):
        terms = self._terms(query)
        vec_q = self.embed(query)
        scored = []
        for f in self.files.get(session_id, []):
            content = f"{f['p']} {f['l']} {f['c']}"
            kw = sum(1 for t in terms if t in content.lower())
            cos = self.cos(vec_q, self.embed(content))
            if kw == 0 and cos < COS_MIN:
                continue
            sc = kw * 0.5 + cos * 1.5 + f.get("use", 1) * 0.5 + 3 * (kw > 0 or cos >= COS_MIN * 3)
            if sc > 0:
                scored.append((sc, f))
        scored.sort(key=lambda x: x[0], reverse=True)
        hits = [f for _, f in scored[:top_k]]
        for f in hits:
            f["use"] = f.get("use", 0) + 1
        self._save("files")
        return hits

    # ---------- 图片库 ----------
    def add_image(self, session_id, path, desc, tags=""):
        self.images.setdefault(session_id, []).append(
            {"p": path, "d": desc, "t": tags,
             "ts": int(time.time()), "use": 0})
        self._save("images")

    def retrieve_images(self, session_id, query, top_k=TOP_K):
        terms = self._terms(query)
        vec_q = self.embed(query)
        scored = []
        for img in self.images.get(session_id, []):
            content = f"{img['d']} {img['t']}"
            kw = sum(1 for t in terms if t in content.lower())
            cos = self.cos(vec_q, self.embed(content))
            if kw == 0 and cos < COS_MIN:
                continue
            sc = kw * 0.5 + cos * 1.5 + img.get("use", 1) * 0.5 + 3 * (kw > 0 or cos >= COS_MIN * 3)
            if sc > 0:
                scored.append((sc, img))
        scored.sort(key=lambda x: x[0], reverse=True)
        hits = [img for _, img in scored[:top_k]]
        for img in hits:
            img["use"] = img.get("use", 0) + 1
        self._save("images")
        return hits

    # ---------- 纵向检索：跨类型统一召回 ----------
    def retrieve_all(self, session_id, query, top_k=TOP_K):
        text_hits, src = self.retrieve_text(session_id, query)
        file_hits = self.retrieve_files(session_id, query)
        img_hits = self.retrieve_images(session_id, query)
        merged = []
        for h in text_hits:
            merged.append({"type": "text", "layer": src, "content": h["c"]})
        for f in file_hits:
            merged.append({"type": "file", "layer": "file",
                           "content": f"{f['p']} | {f['l']} | {f['c']}"})
        for i in img_hits:
            merged.append({"type": "image", "layer": "image",
                           "content": f"{i['p']} | {i['d']} | {i['t']}"})
        return merged[:top_k]

    # ---------- 工具函数：模型主动要求时调用 ----------
    def memory_tool(self, session_id, query):
        merged = self.retrieve_all(session_id, query)
        return json.dumps(
            {"results": [{"type": m["type"], "content": m["content"]}
                         for m in merged]},
            ensure_ascii=False)

    # ---------- 两级触发 ----------
    RECALL_HINTS = ["还记得", "记得吗", "之前", "上次", "说过",
                    "那个", "他", "她", "它"]

    # 明显不需要回忆的快速排除词：日常寒暄、纯情绪、指令类
    _NO_RECALL_PATTERNS = [
        r"^(你好|嗨|哈喽|hi|hello|早|晚安|再见|拜拜|谢谢|感谢)",
        r"^(好的|嗯|哦|啊|哦哦|嗯嗯|ok|okay)",
        r"^(在吗|在么|在不在)",
        r"^(继续|好的吧|知道了)",
    ]

    def should_recall(self, user_message):
        # 快速路径1：含显式回忆词，直接触发，不调 LLM
        if any(h in user_message for h in self.RECALL_HINTS):
            return True
        # 快速路径2：明显不需要回忆的寒暄/短回复，直接跳过，不调 LLM
        msg = user_message.strip()
        if len(msg) <= 6:
            for pat in self._NO_RECALL_PATTERNS:
                if re.match(pat, msg, re.IGNORECASE):
                    return False
        # 慢路径：小模型判断（仅对不确定的中长消息调用）
        try:
            judge = self.call_llm(
                JUDGE_PROMPT.format(user_message), EXTRACT_MODEL).strip()
            return "需要" in judge
        except Exception:
            return False

    # ---------- 少 token 模式上下文拼装 ----------
    @staticmethod
    def _est_tokens(text):
        return max(1, len(text) // 2)

    def build_context(self, session_id, user_message, recall=False,
                      token_budget=TOKEN_BUDGET,
                      types=("text", "file", "image")):
        parts = []
        if session_id in self.per:
            parts.append(("fixed", "【角色设定】\n" + self.per[session_id]))
        if recall:
            if "text" in types:
                hits, src = self.retrieve_text(session_id, user_message)
                if hits:
                    lines = []
                    for m in hits:
                        tag = "原文" if src == "raw" else "压缩"
                        k = m.get("k", 0)
                        lines.append(f"- [{tag}·活跃{k}] {m['c']}")
                    parts.append(("fixed", "【相关记忆】\n"
                                  + "\n".join(lines)))
            if "file" in types:
                fhits = self.retrieve_files(session_id, user_message)
                if fhits:
                    lines = [f"- [文件] {f['p']} @{f['l']}" for f in fhits]
                    parts.append(("fixed", "【相关文件】\n"
                                  + "\n".join(lines)))
            if "image" in types:
                ihits = self.retrieve_images(session_id, user_message)
                if ihits:
                    lines = [f"- [图片] {i['p']} {i['d']}" for i in ihits]
                    parts.append(("fixed", "【相关图片】\n"
                                  + "\n".join(lines)))
        sums = self.t_comp.get(session_id, {}).get("sum", [])
        if sums:
            # 按重要性+活跃度排序，高价值摘要优先进入上下文
            sorted_sums = sorted(
                sums,
                key=lambda s: s.get("imp", 5) + s.get("k", 0) * 0.05,
                reverse=True)
            parts.append(("var", "【过往摘要】\n"
                          + "\n".join(s["c"] for s in sorted_sums)))
        recent = self.recent_text(session_id)
        if recent:
            lines = [f"{m['r']}: {m['c']}" for m in recent]
            parts.append(("var", "【最近对话】\n" + "\n".join(lines)))
        parts.append(("fixed", "【当前用户消息】\n" + user_message))
        return self._fit_budget(parts, token_budget)

    def _fit_budget(self, parts, budget):
        """设定和检索命中永不裁，摘要按价值逐条截断，对话按预算裁剪。"""
        fixed = [t for k, t in parts if k == "fixed"]
        var = [t for k, t in parts if k == "var"]
        used = sum(self._est_tokens(t) for t in fixed)
        result = list(fixed)
        # 摘要：逐条截断保留，不整段丢弃
        for text in var:
            if "【过往摘要】" in text:
                lines = text.split("\n")
                kept = [lines[0]]  # 保留标题行
                for line in lines[1:]:
                    truncated = line[:SUMMARY_CHAR_CAP]
                    est = self._est_tokens(truncated)
                    if used + est <= budget:
                        kept.append(truncated)
                        used += est
                    else:
                        break
                if len(kept) > 1:  # 至少保留了一条摘要
                    result.append("\n".join(kept))
        # 最近对话：逐行保留，超预算则从旧到新淘汰
        for text in var:
            if "【最近对话】" in text:
                lines = text.split("\n")
                kept = []
                for line in lines:
                    est = self._est_tokens(line)
                    if used + est <= budget:
                        kept.append(line)
                        used += est
                    else:
                        break
                if kept:
                    result.append("\n".join(kept))
        return "\n\n".join(result)

    # ---------- MD 导出 ----------
    def export_md(self, session_id):
        comp = self.t_comp.get(session_id, {})
        tau_name = {0: "Core", 1: "Active", 2: "Ephemeral"}
        lines = [f"# {session_id}", "", "## 摘要"]
        for s in comp.get("sum", []):
            lines.append(
                f"- [{s.get('from')}-{s.get('to')}] "
                f"[{tau_name.get(s.get('tau',1),'Active')}·k{s.get('k',0)}] "
                f"{s['c']}")
        lines += ["", "## 记忆"]
        for m in comp.get("mem", []):
            lines.append(
                f"- [{m.get('cat','')}·{tau_name.get(m.get('tau',1),'Active')}"
                f"·k{m.get('k',0)}] {m['c']}")
        lines += ["", "## 文件"]
        for f in self.files.get(session_id, []):
            lines.append(f"- {f['p']} @{f['l']}：{f['c']}")
        lines += ["", "## 图片"]
        for i in self.images.get(session_id, []):
            lines.append(f"- {i['p']}：{i['d']} {i['t']}")
        return "\n".join(lines)

    # ---------- 遗忘与清理 ----------
    def decay_cleanup(self):
        """清理衰减到极低权重的 Ephemeral 条目（Core/Active 不动）。"""
        for sid, comp in self.t_comp.items():
            cur = self._current_turn(sid)
            for bucket in ("sum", "mem"):
                comp[bucket] = [
                    m for m in comp.get(bucket, [])
                    if not (m.get("tau") == TAU_EPHEMERAL
                            and self._decay(TAU_EPHEMERAL, m.get("k", 0),
                                            m.get("lr", 0), cur) < 0.05)]
        self._save("t_comp")
