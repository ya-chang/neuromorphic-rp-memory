#!/usr/bin/env python3
"""统一测试运行器：依次运行全部测试套件，汇总结果。

测试套件：
  1. 冒烟测试      — 基本可用性
  2. 白盒测试      — 内部算法逻辑
  3. 黑盒测试      — 公开 API 行为
  4. 客观模拟测试  — 真实对话模拟
  5. 综合测试      — 全功能集成
  6. 深度测试      — 边界与极端场景
  7. 重度测试      — 大数据量与性能
  8. 弱点优化专项  — 衰减/轮转/去重/快速路径/截断
  9. v3新功能专项  — 梦境/编号回溯/倒排索引/降级
 10. 回忆准确性专项 — 精确/隔离/时序/模糊/长距/对抗/跨类型/加权/压缩/编号
 11. 大体量对话专项 — 200/500/1000条短对话全链路
 12. Token 用量测量 — 量化 token 节省
"""
import os, sys, time, subprocess

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)

SUITES = [
    ("冒烟测试", "test_smoke.py"),
    ("白盒测试", "test_whitebox.py"),
    ("黑盒测试", "test_blackbox.py"),
    ("客观模拟测试", "test_simulation.py"),
    ("综合测试", "test_comprehensive.py"),
    ("深度测试", "test_depth.py"),
    ("重度测试", "test_heavy.py"),
    ("弱点优化专项", "test_optimize.py"),
    ("v3新功能专项", "test_v3.py"),
    ("回忆准确性专项", "test_accuracy.py"),
    ("大体量对话专项", "test_large.py"),
    ("Token 用量测量", "test_token_usage.py"),
]


def main():
    print("=" * 60)
    print("roleplay-memory 全量测试")
    print("=" * 60)
    results = []
    for name, file in SUITES:
        path = os.path.join(BASE, file)
        print(f"\n>>> {name} ({file})")
        t0 = time.time()
        ret = subprocess.run(
            [sys.executable, path],
            capture_output=True, text=True, cwd=ROOT)
        elapsed = time.time() - t0
        output = ret.stdout.strip()
        if ret.stdout:
            print(output)
        if ret.stderr.strip():
            print("STDERR:", ret.stderr.strip())
        ok = ret.returncode == 0
        results.append((name, ok, elapsed))
        status = "✅ 通过" if ok else "❌ 失败"
        print(f">>> {name} {status} ({elapsed:.1f}s)\n")

    print("=" * 60)
    print("测试汇总")
    print("=" * 60)
    pass_count = sum(1 for _, ok, _ in results if ok)
    for name, ok, elapsed in results:
        status = "✅" if ok else "❌"
        print(f"  {status} {name:16s} {elapsed:6.1f}s")
    print("-" * 60)
    print(f"  通过 {pass_count}/{len(results)} 套件")
    if pass_count == len(results):
        print("  全部测试通过 ✅")
    else:
        print("  存在失败套件 ❌")
    print("=" * 60)
    return 0 if pass_count == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
