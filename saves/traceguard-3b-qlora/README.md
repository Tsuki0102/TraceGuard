---
library_name: peft
license: other
base_model: D:\develop\models\Qwen2.5-Coder-3B-Instruct
tags:
- base_model:adapter:D:\develop\models\Qwen2.5-Coder-3B-Instruct
- llama-factory
- lora
- transformers
pipeline_tag: text-generation
model-index:
- name: traceguard-3b-qlora
  results: []
---

<!-- This model card has been generated automatically according to the information the Trainer had access to. You
should probably proofread and complete it, then remove this comment. -->

# traceguard-3b-qlora

This model is a fine-tuned version of [D:\develop\models\Qwen2.5-Coder-3B-Instruct](https://huggingface.co/D:\develop\models\Qwen2.5-Coder-3B-Instruct) on the traceguard_sft dataset.
It achieves the following results on the evaluation set:
- Loss: 0.6289

## Model description

More information needed

## Intended uses & limitations

More information needed

## Training and evaluation data

More information needed

## Training procedure

### Training hyperparameters

The following hyperparameters were used during training:
- learning_rate: 0.0001
- train_batch_size: 2
- eval_batch_size: 2
- seed: 42
- gradient_accumulation_steps: 8
- total_train_batch_size: 16
- optimizer: Use OptimizerNames.ADAMW_TORCH_FUSED with betas=(0.9,0.999) and epsilon=1e-08 and optimizer_args=No additional optimizer arguments
- lr_scheduler_type: cosine
- lr_scheduler_warmup_steps: 0.05
- num_epochs: 3.0

### Training results

| Training Loss | Epoch | Step | Validation Loss |
|:-------------:|:-----:|:----:|:---------------:|
| 0.1850        | 3.0   | 45   | 0.6289          |


### Framework versions

- PEFT 0.18.1
- Transformers 5.6.0
- Pytorch 2.14.1+cu126
- Datasets 4.0.0
- Tokenizers 0.22.2