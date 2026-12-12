#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微调前后对比评测脚本
====================
在同一 hold-out 验证集（data/eval_validation.jsonl，61 对）上，分别调用基座模型与微调模型，
按系统评测口径（acc / miss / fpr）对比，结果输出为 Markdown 报告。

前提：
  - 本地 Ollama 运行中（http://localhost:11434/v1）
  - 已注册基座（如 qwen2.5-coder:3b）与微调模型（如 gt-coder-3b-qlora，见 README 导出步骤）
  - 已运行 build_sft_dataset.py 生成 data/eval_validation.jsonl

用法：
  python scripts/finetune/eval_finetuned.py --base qwen2.5-coder:3b --finetuned gt-coder-3b-qlora
"""
import argparse
import json
import re
import time
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "eval_validation.jsonl"
OUT = Path(__file__).resolve().parent / "data"
ENDPOINT = "http://localhost:11434/v1/chat/completions"

SYS = (
    "你是软件需求-代码一致性审查专家。给定一条需求与一个 Java 方法，"
    "判定该方法是否实现了需求：consistent（一致）或 defective（存在不一致）。"
    "若 defective，给出缺陷类型与简要理由。"
    "只输出 JSON：{\"label\":\"consistent|defective\",\"defectType\":\"...\",\"reason\":\"...\"}"
)


def chat(model: str, prompt: str, timeout=180):
    body = json.dumps({
        "model": model,
        "messages": [{"role": "system", "content": SYS}, {"role": "user", "content": prompt}],
        "temperature": 0.1,
        "max_tokens": 512,
    }).encode("utf-8")
    req = urllib.request.Request(ENDPOINT, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())["choices"][0]["message"]["content"]


def parse_label(text: str):
    """宽松解析 JSON 输出；解析失败返回 None（计入解析失败率）"""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        j = json.loads(m.group(0))
        lab = str(j.get("label", "")).lower()
        if lab in ("consistent", "defective"):
            return lab
    except Exception:
        pass
    return None


def evaluate(model: str, rows, tag: str):
    tp = fp = fn = tn = fail = 0
    t0 = time.time()
    for i, r in enumerate(rows, 1):
        prompt = f"【需求】{r['requirement']}\n【方法 {r['method']}】\n```java\n{r['code']}\n```"
        try:
            lab = parse_label(chat(model, prompt))
        except Exception as e:
            print(f"  [{tag}] {r['id']} 请求失败: {e}")
            lab = None
        gt = r["label"]
        if lab is None:
            fail += 1
        elif lab == "defective" and gt == "defective":
            tp += 1
        elif lab == "defective" and gt == "consistent":
            fp += 1
        elif lab == "consistent" and gt == "defective":
            fn += 1
        else:
            tn += 1
        print(f"  [{tag}] {i}/{len(rows)} {r['id']} gt={gt} pred={lab}")
    total = len(rows)
    acc = (tp + tn) / total * 100
    miss = fn / max(1, fn + tp) * 100
    fpr = fp / max(1, fp + tp) * 100
    return {"model": model, "tag": tag, "total": total, "tp": tp, "fp": fp,
            "fn": fn, "tn": tn, "parse_fail": fail, "acc": round(acc, 1),
            "miss": round(miss, 1), "fpr": round(fpr, 1),
            "cost_s": round(time.time() - t0, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="基座模型（Ollama tag）")
    ap.add_argument("--finetuned", required=True, help="微调模型（Ollama tag）")
    ap.add_argument("--limit", type=int, default=0, help="仅评测前 N 对（冒烟用）")
    args = ap.parse_args()

    rows = [json.loads(l) for l in DATA.read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.limit:
        rows = rows[:args.limit]
    print(f"[i] 评测集 {len(rows)} 对；基座={args.base} 微调={args.finetuned}")

    r_base = evaluate(args.base, rows, "base")
    r_tuned = evaluate(args.finetuned, rows, "tuned")

    (OUT / "finetune_compare.json").write_text(
        json.dumps([r_base, r_tuned], ensure_ascii=False, indent=2), encoding="utf-8")

    md = ["# QLoRA 微调前后对比（hold-out {n} 对）".format(n=len(rows)), "",
          "| 指标 | 基座 {b} | 微调 {f} | 增量 |".format(b=args.base, f=args.finetuned),
          "|---|---|---|---|"]
    for k, name in (("acc", "准确率 %"), ("miss", "漏检率 %"), ("fpr", "误报率 %")):
        d = round(r_tuned[k] - r_base[k], 1)
        md.append(f"| {name} | {r_base[k]} | {r_tuned[k]} | {d:+} |")
    md.append(f"| 解析失败 | {r_base['parse_fail']} | {r_tuned['parse_fail']} | — |")
    md.append(f"| 耗时 s | {r_base['cost_s']} | {r_tuned['cost_s']} | — |")
    (OUT / "finetune_compare.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))
    print(f"\n[OK] 已写入 {OUT / 'finetune_compare.md'}")


if __name__ == "__main__":
    main()
