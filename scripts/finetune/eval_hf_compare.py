# -*- coding: utf-8 -*-
"""
基座 vs QLoRA 微调模型 · 同一 hold-out 集对比评测（transformers 直推，不经 Ollama）
输出：data/finetune_compare.md + finetune_compare.json
"""
import json, re, sys, time
from pathlib import Path

BASE = r"D:\develop\models\Qwen2.5-Coder-3B-Instruct"
ADAPTER = r"D:\Develop\TraceGuard\saves\traceguard-3b-qlora"
DATA = Path(r"D:\Develop\TraceGuard\scripts\finetune\data\eval_validation.jsonl")
OUT = Path(r"D:\Develop\TraceGuard\scripts\finetune\data")

SYS = ("你是软件需求-代码一致性审查专家。给定一条需求与一个 Java 方法，"
       "判定该方法是否实现了需求：consistent（一致）或 defective（存在不一致）。"
       "若 defective，给出缺陷类型与简要理由。"
       "只输出 JSON：{\"label\":\"consistent|defective\",\"defectType\":\"...\",\"reason\":\"...\"}")

def parse_label(text):
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            lab = str(json.loads(m.group(0)).get("label", "")).lower()
            if lab in ("consistent", "defective"):
                return lab
        except Exception:
            pass
    low = text.lower()                       # 兜底：JSON 截断时按关键词判
    if "defective" in low: return "defective"
    if "consistent" in low: return "consistent"
    return None

def run(mode, rows):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from peft import PeftModel
    bnb = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_compute_dtype=torch.bfloat16)
    tok = AutoTokenizer.from_pretrained(BASE, trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token          # transformers 5.x：必须有 pad_token
    model = AutoModelForCausalLM.from_pretrained(BASE, quantization_config=bnb,
                                                 device_map="auto", trust_remote_code=True)
    if mode == "finetuned":
        model = PeftModel.from_pretrained(model, ADAPTER)
        model = model.merge_and_unload()
    model.eval()
    tp = fp = fn = tn = fail = 0
    t0 = time.time()
    for i, r in enumerate(rows, 1):
        msgs = [{"role": "system", "content": SYS},
                {"role": "user", "content": f"【需求】{r['requirement']}\n【方法 {r['method']}】\n```java\n{r['code']}\n```"}]
        enc = tok.apply_chat_template(msgs, add_generation_prompt=True,
                                      return_tensors="pt", return_dict=True).to(model.device)
        with torch.no_grad():
            out = model.generate(**enc, max_new_tokens=512, do_sample=False,
                                 pad_token_id=tok.pad_token_id)
        text = tok.decode(out[0][enc["input_ids"].shape[1]:], skip_special_tokens=True)
        lab = parse_label(text)
        gt = r["label"]
        if lab is None: fail += 1
        elif lab == "defective" and gt == "defective": tp += 1
        elif lab == "defective" and gt == "consistent": fp += 1
        elif lab == "consistent" and gt == "defective": fn += 1
        else: tn += 1
        print(f"  [{mode}] {i}/{len(rows)} {r['id']} gt={gt} pred={lab}", flush=True)
    n = len(rows)
    return {"tag": mode, "total": n, "tp": tp, "fp": fp, "fn": fn, "tn": tn, "parse_fail": fail,
            "acc": round((tp+tn)/n*100, 1), "miss": round(fn/max(1, fn+tp)*100, 1),
            "fpr": round(fp/max(1, fp+tp)*100, 1), "cost_s": round(time.time()-t0, 1)}

def main():
    rows = [json.loads(l) for l in DATA.read_text(encoding="utf-8").splitlines() if l.strip()]
    print(f"[i] hold-out 评测集 {len(rows)} 对", flush=True)
    res = []
    for mode in ("base", "finetuned"):
        print(f"=== 评测 {mode} ===", flush=True)
        res.append(run(mode, rows))
    (OUT / "finetune_compare.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    b, f = res
    md = [f"# QLoRA 微调前后对比（hold-out {len(rows)} 对，同口径贪心解码）", "",
          "| 指标 | 基座 3B | 微调 3B (QLoRA) | 增量 |", "|---|---|---|---|"]
    for k, name in (("acc", "准确率 %"), ("miss", "漏检率 %"), ("fpr", "误报率 %")):
        md.append(f"| {name} | {b[k]} | {f[k]} | {round(f[k]-b[k],1):+} |")
    md += [f"| 解析失败 | {b['parse_fail']} | {f['parse_fail']} | — |",
           f"| 推理耗时 s | {b['cost_s']} | {f['cost_s']} | — |",
           "", "> 评测口径：acc=(TP+TN)/总数、miss=FN/(TP+FN)、fpr=FP/(TP+FP)，与系统评测门禁一致"]
    (OUT / "finetune_compare.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md), flush=True)
    print("[DONE]", flush=True)

if __name__ == "__main__":
    main()
