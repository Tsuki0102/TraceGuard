# TraceGuard QLoRA 微调套件（一键执行手册）

> 目标：用项目自建标注数据对 Qwen2.5-Coder 做领域微调，产出"微调前 vs 微调后"量化对比——
> 这是回答评委"模型是自己训练的吗 / 训练量多大 / 如何训练"的硬证据。
> 全程本地运行，数据不出域；RTX 4060 8GB 实测可跑。

## 0. 前置环境

```powershell
# Python 3.10+（仅 build/eval 两个脚本用标准库，无需额外依赖）
# LLaMA-Factory（训练用，装在独立 conda/venv 里）
pip install llamafactory[torch,metrics] bitsandbytes
# Ollama（已有，用于推理与对比评测）
# llama.cpp（GGUF 导出用）：https://github.com/ggerganov/llama.cpp/releases 下载量化版
```

## 1. 生成 SFT 数据集（1 分钟）

```powershell
cd D:\Develop\TraceGuard
python scripts/finetune/build_sft_dataset.py
```

产出：
- `scripts/finetune/data/sft_train.json`——多任务指令集：判定 116 对+同义增强 ≈350 条 / Alloy 规约 45 条 / 逻辑描述 30 条
- `scripts/finetune/data/eval_validation.jsonl`——hold-out 61 对（仅评测，不进训练）

> LLaMA-Factory 需要注册数据集：把下面片段追加到 LLaMA-Factory 安装目录的 `data/dataset_info.json`：
```json
{
  "traceguard_sft": {
    "file_name": "D:/Develop/TraceGuard/scripts/finetune/data/sft_train.json",
    "formatting": "alpaca",
    "columns": { "prompt": "instruction", "query": "input", "response": "output" }
  }
}
```

## 2. 训练（3B/QLoRA，8GB 显存约 40~90 分钟）

```powershell
llamafactory-cli train scripts/finetune/qwen2.5-coder-3b-qlora.yaml
# 产物：saves/traceguard-3b-qlora/（LoRA 适配器 + loss 曲线）
```

显存不够（OOM）时：`per_device_train_batch_size` 改 1、`cutoff_len` 改 1536；
要上 7B：`model_name_or_path` 换 `Qwen/Qwen2.5-Coder-7B-Instruct`，batch 改 1（耗时约 3~5 小时）。

## 3. 导出 GGUF 并注册到 Ollama

```powershell
# 3.1 合并 LoRA（llamafactory）
llamafactory-cli export --model_name_or_path Qwen/Qwen2.5-Coder-3B-Instruct `
  --adapter_name_or_path saves/traceguard-3b-qlora `
  --template qwen --export_dir export/gt-coder-3b

# 3.2 转 GGUF（llama.cpp 的 convert_hf_to_gguf.py，q4_k_m 量化）
python convert_hf_to_gguf.py export/gt-coder-3b --outfile gt-coder-3b-q4km.gguf --outtype q8_0
llama-quantize gt-coder-3b-q8_0.gguf gt-coder-3b-q4km.gguf q4_k_m   # 如上一步直接出 q8

# 3.3 注册 Ollama
"FROM D:\Develop\TraceGuard\export\gt-coder-3b-q4km.gguf" | Out-File -Encoding ascii Modelfile
ollama create gt-coder-3b-qlora -f Modelfile
```

## 4. 对比评测（约 20~40 分钟，61 对 × 2 模型）

```powershell
# 基座先拉取：ollama pull qwen2.5-coder:3b
python scripts/finetune/eval_finetuned.py --base qwen2.5-coder:3b --finetuned gt-coder-3b-qlora
# 冒烟可加 --limit 10
```

产出 `scripts/finetune/data/finetune_compare.md`——acc/miss/fpr 三指标前后对比表，直接贴进答辩 PPT 与佐证材料。

## 5. 结果落库（跑完后）

1. 把 `finetune_compare.md` 数字填入《大模型训练与Agent技术强化方案.md》§3.1 表格；
2. 技术白皮书 §5.1"模型适配训练"小节补一句实测结论；
3. 佐证材料可加"微调实验报告"章（训练 loss 曲线截图 + 对比表）。

## 文件清单

| 文件 | 用途 |
|---|---|
| build_sft_dataset.py | 从项目真实评测资产生成 SFT 数据（标准库，无依赖） |
| qwen2.5-coder-3b-qlora.yaml | LLaMA-Factory QLoRA 训练配置 |
| eval_finetuned.py | 基座 vs 微调同集对比评测（acc/miss/fpr） |
| data/ | 生成产物（sft_train.json / eval_validation.jsonl / finetune_compare.*） |
