"""🌙 LUNA-HARNESS: 1-Click Automated SFT Fine-Tuning Pipeline.

Fine-tunes an open-weights model on verified Golden Trajectories harvested from Luna.
Supports: Unsloth, HuggingFace PEFT / TRL SFTTrainer.
Hardware: Single consumer GPU (RTX 3090 / 4090 / A10G) via QLoRA 4-bit.
"""

from transformers import TrainingArguments
from trl import SFTTrainer

from datasets import load_dataset

# Configuration
BASE_MODEL = "Qwen/Qwen2.5-Coder-7B-Instruct"
DATASET_TRAIN = "datasets/golden/train.jsonl"
DATASET_EVAL = "datasets/golden/eval.jsonl"
OUTPUT_DIR = "models/luna-coder-lora"
MAX_SEQ_LENGTH = 4096

def run_fine_tuning():
    print(f"🚀 [LUNA] Khởi động quá trình Fine-Tuning LoRA cho Model: {BASE_MODEL}...")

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
    print(f"📂 Đang nạp tập dữ liệu vàng từ: {DATASET_TRAIN}...")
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

    print(f"💾 Hoàn thành! Đã lưu adapter tại: {OUTPUT_DIR}")
    model.save_pretrained(OUTPUT_DIR)
    tokenizer.save_pretrained(OUTPUT_DIR)
    print("✅ Model cá nhân của Luna đã sẵn sàng phục vụ on-premise qua vLLM / Ollama!")

if __name__ == "__main__":
    run_fine_tuning()
