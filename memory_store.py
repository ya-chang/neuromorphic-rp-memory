#!/usr/bin/env python3
"""
roleplay-memory — 角色扮演对话记忆系统

核心特性：
  · 原文库 + 压缩库两级存储，原文永不删除，随时可定位
  · 活跃度驱动压缩：未活跃不压缩，命中达阈值才压缩，原文保留垫底
  · 多类型分类：文字库 / 文件库（条目定位）/ 图片库，统一接口可扩展
  · 纵横检索：横向单类型多维（关键词+向量融合），纵向跨类型统一召回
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
    RECENT, COMPRESS_USE, COMP_WIN, TOP_K, RAW_TOP_K, DECAY_DAYS,
    TOKEN_BUDGET, VEC_DIM, SUMMARY_MODEL, EXTRACT_MODEL, API_BASE, API_KEY,
)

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
        }
        self.stores = {k: self._load(p) for k, p in self.paths.items()}
        self.t_raw  = self.stores["t_raw"]
        self.t_comp = self.stores["t_comp"]
        self.files  = self.stores["files"]
        self.images = self.stores["images"]
        self.per    = self.stores["per"]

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
        vec = [0.0] * VEC_DIM
        t = re.sub(r"\s+", "", text.lower())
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
        return set(re.findall(r"[\w\u4e00-\u9fff]+", query.lower()))

    def _fuse_score(self, content, terms, vec_q, ts, imp):
        """关键词命中 + 向量余弦 + 时间衰减 + 重要性，融合排序。"""
        kw = sum(1 for t in terms if t in content.lower())
        cos = self.cos(vec_q, self.embed(content))
        age = (time.time() - ts) / 86400
        decay = math.exp(-age / DECAY_DAYS)
        return kw * 2.0 * decay + cos * 1.5 + imp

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
        self._save("t_raw")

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
        for h in raw_hits:
            h["use"] = h.get("use", 0) + 1
            for m in self.t_raw.get(session_id, []):
                if m["id"] == h["id"]:
                    m["use"] = m.get("use", 0) + 1
        self._save("t_raw")

    def _maybe_compress(self, session_id, raw_hits):
        """活跃度驱动：命中原文 use 达阈值 -> 压缩区间进压缩库，原文保留。"""
        for h in raw_hits:
            if h["use"] < COMPRESS_USE:
                continue
            start, end = self._find_gap(session_id, h["id"])
            if start is None or start > end:
                continue
            if end - start + 1 > COMP_WIN:
                end = start + COMP_WIN - 1
            msgs = [m for m in self.t_raw.get(session_id, [])
                    if start <= m["id"] <= end]
            if not msgs:
                continue
            texts = [f"{m['r']}: {m['c']}" for m in msgs]
            try:
                digest = self.call_llm(
                    SUMMARY_PROMPT + "\n".join(texts), SUMMARY_MODEL)
            except Exception:
                digest = self._local_summary(texts)
            comp = self.t_comp.setdefault(session_id, {})
            comp.setdefault("sum", []).append(
                {"c": digest, "from": start, "to": end,
                 "ts": int(time.time()), "imp": 5,
                 "lu": int(time.time())})
            for m in self.extract_memories(texts):
                self.store_memory(session_id, **m)
            self._save("t_comp")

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
        digest = "；".join(texts[:8])
        return digest[:200]

    def store_memory(self, session_id, category, content, importance=5,
                     action="add", old_content=None):
        content = (content or "").strip()
        if not content:
            return
        comp = self.t_comp.setdefault(session_id, {})
        mem = comp.setdefault("mem", [])
        if action == "delete":
            mem[:] = [m for m in mem if m["c"] != content]
            self._save("t_comp")
            return
        if action == "update" and old_content:
            mem[:] = [m for m in mem if m["c"] != old_content]
        if any(m["c"] == content for m in mem):
            for m in mem:
                if m["c"] == content:
                    m["imp"] = max(m["imp"], importance)
                    m["ts"] = int(time.time())
        else:
            mem.append({"c": content, "cat": category,
                        "ts": int(time.time()),
                        "imp": importance, "lu": int(time.time())})
        self._save("t_comp")

    # ---------- 文字检索：压缩库优先，原文库兜底 ----------
    def _search_comp(self, session_id, terms, vec_q, top_k):
        comp = self.t_comp.get(session_id, {})
        scored = []
        for s in comp.get("sum", []):
            sc = self._fuse_score(s["c"], terms, vec_q,
                                  s.get("ts", 0), s.get("imp", 5))
            if sc > 0:
                scored.append((sc, s, "summary"))
        for m in comp.get("mem", []):
            sc = self._fuse_score(m["c"], terms, vec_q,
                                  m.get("ts", 0), m.get("imp", 5))
            if sc > 0:
                scored.append((sc, m, "memory"))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"c": s["c"], "imp": s.get("imp", 5),
                 "ts": s.get("ts", 0), "kind": k}
                for _, s, k in scored[:top_k]]

    def _search_raw(self, session_id, terms, vec_q, top_k):
        scored = []
        for m in self.t_raw.get(session_id, []):
            sc = self._fuse_score(m["c"], terms, vec_q,
                                  m.get("ts", 0), 5)
            if sc > 0:
                scored.append((sc, m))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"c": m["c"], "id": m["id"], "r": m["r"],
                 "ts": m.get("ts", 0), "use": m.get("use", 0)}
                for _, m in scored[:top_k]]

    def retrieve_text(self, session_id, query,
                      comp_k=TOP_K, raw_k=RAW_TOP_K):
        """返回 (命中列表, 命中层)。压缩库优先，原文库兜底。
        命中原文累加 use，达阈值触发压缩（原文保留垫底）。"""
        terms = self._terms(query)
        vec_q = self.embed(query)
        hits = self._search_comp(session_id, terms, vec_q, comp_k)
        if hits:
            self._touch(session_id, hits)
            return hits, "compressed"
        hits = self._search_raw(session_id, terms, vec_q, raw_k)
        if hits:
            self._bump_use(session_id, hits)
            self._maybe_compress(session_id, hits)
            return hits, "raw"
        return [], None

    def _touch(self, session_id, hits):
        comp = self.t_comp.setdefault(session_id, {})
        for h in hits:
            for bucket in ("sum", "mem"):
                for item in comp.get(bucket, []):
                    if item["c"] == h["c"]:
                        item["lu"] = int(time.time())
        self._save("t_comp")

    # ---------- 文件库：条目定位 ----------
    def add_file(self, session_id, path, location, summary):
        """path=文件路径, location=条目定位(章节/行/页/锚点), summary=摘要"""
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
            sc = self._fuse_score(content, terms, vec_q,
                                  f.get("ts", 0), f.get("use", 1) + 3)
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
            sc = self._fuse_score(content, terms, vec_q,
                                  img.get("ts", 0), img.get("use", 1) + 3)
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

    def should_recall(self, user_message):
        if any(h in user_message for h in self.RECALL_HINTS):
            return True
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
                        lines.append(f"- [{tag}] {m['c']}")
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
            parts.append(("var", "【过往摘要】\n"
                          + "\n".join(s["c"] for s in sums)))
        recent = self.recent_text(session_id)
        if recent:
            lines = [f"{m['r']}: {m['c']}" for m in recent]
            parts.append(("var", "【最近对话】\n" + "\n".join(lines)))
        parts.append(("fixed", "【当前用户消息】\n" + user_message))
        return self._fit_budget(parts, token_budget)

    def _fit_budget(self, parts, budget):
        """设定和检索命中永不裁，摘要和对话按预算裁剪。"""
        fixed = [t for k, t in parts if k == "fixed"]
        var = [t for k, t in parts if k == "var"]
        used = sum(self._est_tokens(t) for t in fixed)
        result = list(fixed)
        for text in var:
            if "【过往摘要】" in text:
                if used + self._est_tokens(text) <= budget:
                    result.append(text)
                    used += self._est_tokens(text)
        for text in var:
            if "【最近对话】" in text:
                lines = text.split("\n")
                kept = []
                for line in lines:
                    if used + self._est_tokens(line) <= budget:
                        kept.append(line)
                        used += self._est_tokens(line)
                    else:
                        break
                if kept:
                    result.append("\n".join(kept))
        return "\n\n".join(result)

    # ---------- MD 导出 ----------
    def export_md(self, session_id):
        comp = self.t_comp.get(session_id, {})
        lines = [f"# {session_id}", "", "## 摘要"]
        for s in comp.get("sum", []):
            lines.append(f"- [{s.get('from')}-{s.get('to')}] {s['c']}")
        lines += ["", "## 记忆"]
        for m in comp.get("mem", []):
            lines.append(f"- [{m.get('cat', '')}·{m.get('imp', 5)}] {m['c']}")
        lines += ["", "## 文件"]
        for f in self.files.get(session_id, []):
            lines.append(f"- {f['p']} @{f['l']}：{f['c']}")
        lines += ["", "## 图片"]
        for i in self.images.get(session_id, []):
            lines.append(f"- {i['p']}：{i['d']} {i['t']}")
        return "\n".join(lines)

    # ---------- 遗忘与清理 ----------
    def decay_cleanup(self):
        now = int(time.time())
        for sid, comp in self.t_comp.items():
            for bucket in ("sum", "mem"):
                comp[bucket] = [
                    m for m in comp.get(bucket, [])
                    if not (m.get("imp", 5) < 3
                            and (m.get("lu") is None
                                 or m.get("lu", 0) < now - 30 * 86400))]
        self._save("t_comp")
