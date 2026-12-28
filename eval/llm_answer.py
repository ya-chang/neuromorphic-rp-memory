#!/usr/bin/env python3
"""絮记评测 LLM 答题阶段：真实 API 调用，逐题原始记录落盘 JSONL。

输入：eval/out/questions.json（harness 产出，含注入文本全文）
输出：eval/out/answers.jsonl（每题一行：主体/问题/注入全文/模型/通道/
      时间/usage/回答全文/判定/重试记录），断点续跑（已答题跳过）。

控速：串行调用 + 间隔 + 模型轮换 + 失败退避；429/连续失败停通道并报告，
不猛打。凭据经安全存储连接器 helper 调用，本脚本不接触 key。
"""
import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

CHAT = Path.home() / "workspace/custom-connectors/custom.qnaigc-relay/bin/chat.py"
# 2026-12-26 实测可用（旧模型 deepseek-v3.1/qwen3-max/glm-4.5 等已 retired/disabled）
MODELS = ["deepseek/deepseek-v4-flash", "qwen/qwen3.7-max",
          "z-ai/glm-5.2", "doubao-seed-2.0-lite"]
SYSTEM = (
    "你是用户的 AI 朋友。下面是你的长期记忆（系统注入）。请只依据记忆回答问题，"
    "简短直接；记忆里没有的就说不知道，不要编造。\n\n【记忆】\n{injection}"
)


def call(model: str, system: str, user: str) -> dict:
    out = subprocess.run(
        [sys.executable, str(CHAT), "chat", "--model", model,
         "--system", system, "--user", user],
        capture_output=True, text=True, timeout=180,
    )
    if out.returncode != 0:
        raise RuntimeError(f"exit={out.returncode} stderr={out.stderr[-500:]}")
    return json.loads(out.stdout)


import re as _re
def normalize(text):
    """判定归一化：去空格与标点（「29 岁」==「29岁」），只影响
    判定口径，不改原始回答记录。"""
    return _re.sub(r"[\s，。、；：？！·…—\-「」『』（）()【】\[\]《》\"\'“”‘’.,;:?!]+", "", text or "")

def judge(row: dict, answer: str) -> bool:
    answer = normalize(answer)
    if any(normalize(f) in answer for f in row.get("forbid", [])):
        # 过期类 forbid 是「出差中」，回答否定句含该词不算错
        if row["category"] != "过期":
            return False
    expect = row.get("expect", [])
    expect_any = row.get("expect_any", [])
    if expect and not all(normalize(e) in answer for e in expect):
        return False
    if expect_any and not any(normalize(e) in answer for e in expect_any):
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default="eval/out/questions.json")
    ap.add_argument("--answers", default="eval/out/answers.jsonl")
    ap.add_argument("--limit", type=int, default=0, help="只答前 N 题（0=全部）")
    ap.add_argument("--interval", type=float, default=2.0, help="调用间隔秒")
    args = ap.parse_args()

    rows = json.loads(Path(args.questions).read_text())
    if args.limit:
        rows = rows[: args.limit]
    done = set()
    ans_path = Path(args.answers)
    if ans_path.exists():
        # prune 无回答行（通道失败/被杀留下的），续跑时重答不留重复行
        kept = []
        for line in ans_path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("answer") is not None:
                    done.add((r["subject"], r["q_index"]))
                    kept.append(line)
        ans_path.write_text("\n".join(kept) + ("\n" if kept else ""))

    calls = ok = fail = 0
    consec_fail = 0
    with ans_path.open("a") as f:
        for idx, row in enumerate(rows):
            key = (row["subject"], row["q_index"])
            if key in done:
                continue
            model = MODELS[idx % len(MODELS)]
            record = {
                "subject": row["subject"], "q_index": row["q_index"],
                "category": row["category"], "difficulty": row.get("difficulty"),
                "question": row["question"],
                "expect": row.get("expect", []), "expect_any": row.get("expect_any", []),
                "forbid": row.get("forbid", []),
                "injection": row["injection"], "est_tokens": row["est_tokens"],
                "injection_hit": row["injection_hit"],
                "channel": "qnaigc-relay", "model": model,
                "ts": datetime.now(timezone.utc).isoformat(),
                "answer": None, "usage": None, "ok": None, "attempts": [],
            }
            for attempt in range(3):
                try:
                    calls += 1
                    resp = call(model, SYSTEM.format(injection=row["injection"]),
                                row["question"])
                    record["answer"] = resp.get("content", "")
                    record["usage"] = resp.get("usage")
                    record["model"] = resp.get("model", model)
                    record["attempts"].append({"attempt": attempt, "result": "ok"})
                    consec_fail = 0
                    break
                except Exception as e:  # noqa: BLE001 - 记录真实失败
                    record["attempts"].append(
                        {"attempt": attempt, "result": "error", "error": str(e)[:500]})
                    consec_fail += 1
                    if "429" in str(e) or consec_fail >= 6:
                        f.write(json.dumps(record, ensure_ascii=False) + "\n")
                        f.flush()
                        print(f"STOP channel rate-limited/failing: calls={calls} "
                              f"ok={ok} fail={fail}", file=sys.stderr)
                        return 2
                    time.sleep(5 * (attempt + 1))
                    model = MODELS[(idx + attempt + 1) % len(MODELS)]
                    record["model"] = model
            if record["answer"] is None:
                fail += 1
            else:
                record["ok"] = judge(row, record["answer"])
                ok += int(record["ok"])
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            if (idx + 1) % 20 == 0:
                print(f"[{idx + 1}/{len(rows)}] calls={calls} ok={ok} fail={fail}",
                      file=sys.stderr)
            time.sleep(args.interval)
    print(json.dumps({"calls": calls, "ok": ok, "fail": fail,
                      "skipped_done": len(done)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
