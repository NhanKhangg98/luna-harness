"""SFT Dataset Exporter & 1-Click Fine-Tuning Script Generator.

Addresses:
- P-01 / P-05: Eliminates token burnout by packaging clean datasets for local model fine-tuning
- O-01 / O-02: Provides model sovereignty through open-weights adaptation (Qwen 2.5 Coder, DeepSeek)
"""

import json
import random
from pathlib import Path

from luna.flywheel.models import DatasetManifest, GoldenSample


class DatasetExporter:
    """Exports harvested golden samples into SFT formats (ChatML, Alpaca) and generates training scripts."""

    def __init__(self, target_dir: Path | str = "datasets/golden") -> None:
        self.target_dir = Path(target_dir)
        self.target_dir.mkdir(parents=True, exist_ok=True)

    def export_sft(
        self,
        samples: list[GoldenSample],
        format_type: str = "chatml",
        eval_split_ratio: float = 0.1,
        seed: int = 42,
    ) -> DatasetManifest:
        """Splits samples into train/eval sets and exports into JSONL format."""
        if not samples:
            raise ValueError("Không có golden sample nào để export. Hãy chạy harvest trước.")

        # Deterministic shuffle for reproducible split
        shuffled = list(samples)
        random.seed(seed)
        random.shuffle(shuffled)

        eval_count = max(1, int(len(shuffled) * eval_split_ratio)) if len(shuffled) > 1 else 0
        train_samples = shuffled[eval_count:]
        eval_samples = shuffled[:eval_count] if eval_count > 0 else []

        train_file = self.target_dir / "train.jsonl"
        eval_file = self.target_dir / "eval.jsonl"

        # 1. Write Train JSONL
        with train_file.open("w", encoding="utf-8") as f:
            for s in train_samples:
                line_data = s.to_chatml() if format_type == "chatml" else s.to_alpaca()
                f.write(json.dumps(line_data, ensure_ascii=False) + "\n")

        # 2. Write Eval JSONL
        with eval_file.open("w", encoding="utf-8") as f:
            for s in eval_samples:
                line_data = s.to_chatml() if format_type == "chatml" else s.to_alpaca()
                f.write(json.dumps(line_data, ensure_ascii=False) + "\n")

        # 3. Compute Manifest
        task_dist: dict[str, int] = {}
        for s in samples:
            task_dist[s.task_type.value] = task_dist.get(s.task_type.value, 0) + 1

        avg_score = sum(s.quality_score for s in samples) / len(samples)

        manifest = DatasetManifest(
            dataset_name="luna-golden-sft",
            version="1.0.0",
            total_samples=len(samples),
            train_count=len(train_samples),
            eval_count=len(eval_samples),
            task_distribution=task_dist,
            average_quality_score=round(avg_score, 2),
        )

        manifest_file = self.target_dir / "dataset_manifest.json"
        manifest_file.write_text(json.dumps(manifest.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")

        # 4. Generate 1-click training script
        self.generate_training_script(base_model="Qwen/Qwen2.5-Coder-7B-Instruct")

        return manifest

    def generate_training_script(
        self,
        base_model: str = "Qwen/Qwen2.5-Coder-7B-Instruct",
        output_adapter_dir: str = "models/luna-coder-lora",
    ) -> Path:
        """Generates an end-to-end, production-ready fine-tuning script using Unsloth & PEFT."""
        script_path = self.target_dir / "train_lora.py"
        script_code = f'''"""🌙 LUNA-HARNESS: 1-Click Automated SFT Fine-Tuning Pipeline.

Fine-tunes an open-weights model on verified Golden Trajectories harvested from Luna.
Supports: Unsloth, HuggingFace PEFT / TRL SFTTrainer.
Hardware: Single consumer GPU (RTX 3090 / 4090 / A10G) via QLoRA 4-bit.
"""

from transformers import TrainingArguments
from trl import SFTTrainer

from datasets import load_dataset

# Configuration
BASE_MODEL = "{base_model}"
DATASET_TRAIN = "datasets/golden/train.jsonl"
DATASET_EVAL = "datasets/golden/eval.jsonl"
OUTPUT_DIR = "{output_adapter_dir}"
MAX_SEQ_LENGTH = 4096

def run_fine_tuning():
    print(f"🚀 [LUNA] Khởi động quá trình Fine-Tuning LoRA cho Model: {{BASE_MODEL}}...")

    try:
        # Prefer Unsloth if available for 2x faster training and 70% less VRAM
        from unsloth import FastLanguageModel
        print("⚡ Phát hiện Unsloth! Kích hoạt chế độ tối ưu hóa phần hardware...")
        model, tokenizer = FastLanguageModel.from_pretrained(
            model_name=BASE_MODEL,
            max_seq_length=MAX_SEQ_LENGTH,
            load_in_4bit=True,
        )
        model = FastLanguageModel.get_peft_model(
            model,
            r=16,
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
            lora_alpha=16,
            lora_dropout=0,
            bias="none",
        )
    except ImportError:
        from peft import LoraConfig, get_peft_model
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        print("ℹ️ Unsloth chưa cài đặt; sử dụng HuggingFace PEFT BitsAndBytes 4-bit...")
        bnb_config = BitsAndBytesConfig(load_in_4bit=True)
        tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)
        model = AutoModelForCausalLM.from_pretrained(BASE_MODEL, quantization_config=bnb_config, device_map="auto")
        peft_config = LoraConfig(
            r=16,
            lora_alpha=16,
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
            lora_dropout=0.05,
            bias="none",
            task_type="CAUSAL_LM",
        )
        model = get_peft_model(model, peft_config)

    # Load dataset
    print(f"📂 Đang nạp tập dữ liệu vàng từ: {{DATASET_TRAIN}}...")
    train_dataset = load_dataset("json", data_files=DATASET_TRAIN, split="train")

    trainer = SFTTrainer(
        model=model,
        train_dataset=train_dataset,
        dataset_text_field="messages",
        max_seq_length=MAX_SEQ_LENGTH,
        dataset_num_proc=2,
        args=TrainingArguments(
            per_device_train_batch_size=2,
            gradient_accumulation_steps=4,
            warmup_steps=10,
            max_steps=100,
            learning_rate=2e-4,
            fp16=True,
            logging_steps=10,
            output_dir=OUTPUT_DIR,
            save_strategy="steps",
            save_steps=50,
        ),
    )

    print("🔥 Đang tiến hành huấn luyện...")
    trainer.train()

    print(f"💾 Hoàn thành! Đã lưu adapter tại: {{OUTPUT_DIR}}")
    model.save_pretrained(OUTPUT_DIR)
    tokenizer.save_pretrained(OUTPUT_DIR)
    print("✅ Model cá nhân của Luna đã sẵn sàng phục vụ on-premise qua vLLM / Ollama!")

if __name__ == "__main__":
    run_fine_tuning()
'''
        script_path.write_text(script_code, encoding="utf-8")
        return script_path
