#!/usr/bin/env python3
"""免费通道答题（Pollinations Classic 匿名，无 key）：中转限流/故障时按用户
规则切换。官方限制匿名 45 秒/次、100 次/天，本脚本间隔 46 秒串行，
402 即停。逐题原始记录与 llm_answer.py 同格式，channel=pollinations-free。
"""
import argparse, json, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path

SYSTEM = ("你是用户的 AI 朋友。下面是你的长期记忆（系统注入）。请只依据记忆回答问题，"
          "简短直接；记忆里没有的就说不知道，不要编造。\n\n【记忆】\n{injection}")

CHANNELS = {
    "pollinations-free": ("https://text.pollinations.ai/openai", "openai"),
    "kilo-free": ("https://ai-gateway.kilo.ai/api/v1/chat/completions",
                  "prime-intellect/intellect-4:free"),
    "blockrun-free": ("https://blockrun.ai/api/v1/chat/completions",
                      "nvidia/nemotron-3.5-lightning"),
    "ovh-free": ("https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/chat/completions",
                 "Qwen3.8-27B"),
    "freeai-free": ("https://api.free.ai/v1/chat/completions", "auto"),
}
CHANNEL = "pollinations-free"

def call(system, user):
    url, model = CHANNELS[CHANNEL]
    req = urllib.request.Request(
        url,
        data=json.dumps({"model": model, "max_tokens": 1024, "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user}]}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())

import re as _re
def normalize(text):
    """判定归一化：去空格与标点（「29 岁」==「29岁」），只影响
    判定口径，不改原始回答记录。"""
    return _re.sub(r"[\s，。、；：？！·…—\-「」『』（）()【】\[\]《》\"\'“”‘’.,;:?!]+", "", text or "")

def judge(row, answer):
    answer = normalize(answer)
    if any(normalize(f) in answer for f in row.get("forbid", [])) and row["category"] != "过期":
        return False
    if row.get("expect") and not all(normalize(e) in answer for e in row["expect"]):
        return False
    if row.get("expect_any") and not any(normalize(e) in answer for e in row["expect_any"]):
        return False
    return True

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", required=True)
    ap.add_argument("--answers", required=True)
    ap.add_argument("--interval", type=float, default=46.0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--channel", default="pollinations-free", choices=list(CHANNELS))
    args = ap.parse_args()
    global CHANNEL; CHANNEL = args.channel
    rows = json.loads(Path(args.questions).read_text())
    ans = Path(args.answers)
    done, kept = set(), []
    if ans.exists():
        for line in ans.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("answer") is not None:
                    done.add((r["subject"], r["q_index"])); kept.append(line)
        ans.write_text("\n".join(kept) + ("\n" if kept else ""))
    todo = [r for r in rows if (r["subject"], r["q_index"]) not in done]
    if args.limit: todo = todo[:args.limit]
    calls = ok = retries = no_content_final = 0
    with ans.open("a") as f:
        for idx, row in enumerate(todo):
            rec = {"subject": row["subject"], "q_index": row["q_index"],
                   "category": row["category"], "difficulty": row.get("difficulty"),
                   "question": row["question"], "expect": row.get("expect", []),
                   "expect_any": row.get("expect_any", []), "forbid": row.get("forbid", []),
                   "injection": row["injection"], "est_tokens": row["est_tokens"],
                   "injection_hit": row["injection_hit"],
                   "channel": CHANNEL, "model": CHANNELS[CHANNEL][1],
                   "ts": datetime.now(timezone.utc).isoformat(),
                   "answer": None, "usage": None, "ok": None, "attempts": []}
            try:
                # 通道无 content（reasoning 吃满 max_tokens 等）重试 1 次，
                # 单独计数 channel_retries/no_content_final，不混答题率；
                # HTTP 错误仍立即停（401/429 停损不变）。
                for attempt in (0, 1):
                    calls += 1
                    resp = call(SYSTEM.format(injection=row["injection"]), row["question"])
                    content = (resp.get("choices") or [{}])[0].get("message", {}).get("content")
                    if content:
                        rec["answer"] = content
                        rec["usage"] = resp.get("usage"); rec["model"] = resp.get("model", "openai")
                        rec["attempts"].append({"attempt": attempt, "result": "ok"})
                        break
                    rec["attempts"].append({"attempt": attempt, "result": "no_content"})
                    if attempt == 0:
                        retries += 1
                        time.sleep(min(args.interval, 5.0))
                    else:
                        no_content_final += 1
                        rec["usage"] = resp.get("usage")
                rec["channel_retries"] = sum(1 for a in rec["attempts"] if a["result"] == "no_content" and a["attempt"] == 0)
                if rec["answer"] is not None:
                    rec["ok"] = judge(row, rec["answer"]); ok += int(rec["ok"])
            except urllib.error.HTTPError as e:
                rec["attempts"].append({"attempt": 0, "result": "error", "error": f"HTTP {e.code}"})
                f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
                print(f"STOP free channel HTTP {e.code} calls={calls} ok={ok}", file=sys.stderr)
                return 2
            except Exception as e:
                rec["attempts"].append({"attempt": 0, "result": "error", "error": str(e)[:300]})
            f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
            if (idx + 1) % 10 == 0:
                print(f"[{idx+1}/{len(todo)}] calls={calls} ok={ok}", file=sys.stderr)
            if idx + 1 < len(todo): time.sleep(args.interval)
    print(json.dumps({"calls": calls, "ok": ok, "todo": len(todo),
                      "channel_retries": retries,
                      "no_content_final": no_content_final}))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
