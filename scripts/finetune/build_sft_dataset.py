#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TraceGuard SFT 数据集构建脚本（QLoRA 微调用）
==============================================
从项目真实评测资产生成多任务指令微调数据（Alpaca 格式，LLaMA-Factory 直接可用）：

  1. 一致性判定任务   samples/dataset/consistency-labels.json（116 对，tune 进训练、validation 仅评测）
  2. 需求->Alloy 规约  samples/dataset/spec-conversion-pairs.json（45 对）
  3. 代码->中文逻辑描述 samples/logic-eval/samples.json + Method*.java（30 条）
  4. 同义增强          对判定任务需求文本做保守扰动（GT 不变），扩至 ~3 倍

输出：
  scripts/finetune/data/sft_train.json        —— 训练集（alpaca 列表）
  scripts/finetune/data/eval_validation.jsonl —— hold-out 评测集（61 对，微调前后对比用）

运行：python scripts/finetune/build_sft_dataset.py   （在仓库根目录执行，仅依赖标准库）
"""
import json
import re
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # 仓库根目录
SAMPLES = ROOT / "samples"
OUT_DIR = Path(__file__).resolve().parent / "data"

random.seed(2026)  # 固定种子保证可复现

SYS_JUDGE = (
    "你是软件需求-代码一致性审查专家。给定一条需求与一个 Java 方法，"
    "判定该方法是否实现了需求：consistent（一致）或 defective（存在不一致）。"
    "若 defective，给出缺陷类型（业务逻辑不一致/约束条件不满足/需求缺失/超范围实现之一）与简要理由。"
    "只输出 JSON：{\"label\":\"consistent|defective\",\"defectType\":\"...\",\"reason\":\"...\"}"
)
SYS_ALLOY = (
    "你是形式化规约专家。将给定软件需求转换为 Alloy 形式化规约（sig/fact/pred/check）。"
    "只输出 Alloy 代码，不要解释。"
)
SYS_DESC = (
    "你是代码审查助手。用一句简洁中文描述给定 Java 方法的行为逻辑"
    "（做什么、关键分支、异常处理），不逐行翻译代码。只输出描述。"
)


def load_json(p: Path):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def parse_requirements(source: str) -> dict:
    """解析 samples/<source>/requirements.txt -> {REQ-xxx: 描述}"""
    req = {}
    p = SAMPLES / source / "requirements.txt"
    if not p.exists():
        return req
    for line in p.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*(REQ-[A-Za-z]*\d+)\s*[:：|]\s*(.+)", line)
        if m:
            req[m.group(1)] = m.group(2).strip()
    return req


def find_code_file(source: str, code_file: str):
    """在 samples/<source>/code/ 下递归查找指定文件名"""
    base = SAMPLES / source / "code"
    if not base.exists():
        return None
    hits = list(base.rglob(code_file))
    return hits[0] if hits else None


def extract_method(src: str, method: str, max_len=2200):
    """按大括号配对提取方法体；找不到返回 None"""
    m = re.search(r"(?:public|private|protected|static|synchronized|final|\s)*[\w<>\[\],\s]+\s+" +
                  re.escape(method) + r"\s*\(", src)
    if not m:
        return None
    i = src.find("{", m.end())
    if i < 0:
        return None
    depth, j = 0, i
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                break
    seg = src[m.start():j + 1]
    return seg[:max_len]


def paraphrase(req_text: str, variant: int) -> str:
    """保守同义增强：仅做不改语义的前后缀/连接词扰动，GT 继承原标注"""
    t = req_text.strip()
    heads = ["需求说明：", "要求：", ""]
    swaps = [("必须", "需要"), ("支持", "提供"), ("时，", "时需"), ("，否则", "，若不满足则"),
             ("返回错误", "报错并返回失败"), ("查询", "检索")]
    out = t
    # 每个变体做 1~2 处确定性替换
    for k, (a, b) in enumerate(swaps):
        if variant == 0 and k % 2 == 0 and a in out:
            out = out.replace(a, b, 1)
        if variant == 1 and k % 2 == 1 and a in out:
            out = out.replace(a, b, 1)
    return heads[variant % len(heads)] + out


def reason_for(label: str, defect_type: str) -> str:
    if label == "consistent":
        return "方法实现了该需求的关键行为与约束，未发现语义偏差。"
    return f"方法与需求存在不一致，缺陷类型判定为：{defect_type}（依据人工标注 ground truth）。"


def build_judge_pairs():
    """一致性判定：tune 进训练，validation 进评测集"""
    data = load_json(SAMPLES / "dataset" / "consistency-labels.json")
    req_cache, miss = {}, 0
    train, extra, ev = [], [], []
    for p in data["pairs"]:
        if p.get("scope") == "exclude":
            continue
        src = p["source"]
        if src not in req_cache:
            req_cache[src] = parse_requirements(src)
        req_text = req_cache[src].get(p.get("requirementCode", ""), "")
        cf = find_code_file(src, p["codeFile"])
        if not req_text or not cf:
            miss += 1
            continue
        code = extract_method(cf.read_text(encoding="utf-8"), p["method"])
        if not code:
            miss += 1
            continue
        rec = {
            "id": p["id"], "source": src, "split": p.get("split", "tune"),
            "requirement": req_text, "method": p["method"], "code": code,
            "label": p["label"], "defectType": p.get("defectType", ""),
        }
        sample = {
            "instruction": SYS_JUDGE,
            "input": f"【需求】{req_text}\n【方法 {p['method']}】\n```java\n{code}\n```",
            "output": json.dumps(
                {"label": rec["label"], "defectType": rec["defectType"],
                 "reason": reason_for(rec["label"], rec["defectType"])},
                ensure_ascii=False),
        }
        if rec["split"] == "validation":
            ev.append(rec)
        else:
            train.append(sample)
            # 同义增强（仅 tune 集，GT 继承；每对 2 个变体）
            for v in (0, 1):
                pt = paraphrase(req_text, v)
                extra.append({
                    "instruction": SYS_JUDGE,
                    "input": f"【需求】{pt}\n【方法 {p['method']}】\n```java\n{code}\n```",
                    "output": sample["output"],
                })
    return train + extra, ev, miss


def build_alloy_pairs():
    data = load_json(SAMPLES / "dataset" / "spec-conversion-pairs.json")
    out = []
    for p in data["pairs"]:
        out.append({
            "instruction": SYS_ALLOY,
            "input": f"【需求】{p['requirementText']}",
            "output": p["referenceAlloy"],
        })
    return out


def build_desc_pairs():
    data = load_json(SAMPLES / "logic-eval" / "samples.json")
    out = []
    for it in data:
        f = SAMPLES / "logic-eval" / it["file"]
        if not f.exists():
            continue
        code = f.read_text(encoding="utf-8")[:1800]
        out.append({
            "instruction": SYS_DESC,
            "input": f"```java\n{code}\n```",
            "output": it["reference"],
        })
    return out


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    judge_train, judge_eval, miss = build_judge_pairs()
    alloy = build_alloy_pairs()
    desc = build_desc_pairs()

    sft = judge_train + alloy + desc
    random.shuffle(sft)

    (OUT_DIR / "sft_train.json").write_text(
        json.dumps(sft, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(OUT_DIR / "eval_validation.jsonl", "w", encoding="utf-8") as f:
        for r in judge_eval:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"[OK] SFT 训练集 {len(sft)} 条（判定+增强 {len(judge_train)} / 规约 {len(alloy)} / 逻辑描述 {len(desc)}）")
    print(f"[OK] hold-out 评测集 {len(judge_eval)} 对 -> data/eval_validation.jsonl")
    if miss:
        print(f"[WARN] 跳过 {miss} 对（需求原文或方法代码未定位到，不影响整体）")


if __name__ == "__main__":
    main()
