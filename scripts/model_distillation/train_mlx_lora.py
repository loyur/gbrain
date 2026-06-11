#!/usr/bin/env python3
"""Launch an MLX-LM LoRA run against the prepared 31B SFT dataset."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path


DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_MODEL_PATH = DEFAULT_WORKDIR / "models" / "gemma-4-31B-mlx-4bit"


def validate_training_inputs(model_path: Path, data_dir: Path) -> None:
    required_model_files = ["config.json", "model.safetensors.index.json"]
    required_data_files = ["train.jsonl", "valid.jsonl"]
    missing = [
        str(model_path / name)
        for name in required_model_files
        if not (model_path / name).exists()
    ]
    missing.extend(str(data_dir / name) for name in required_data_files if not (data_dir / name).exists())
    if missing:
        raise FileNotFoundError("missing training inputs: " + ", ".join(missing))


def build_lora_command(
    *,
    executable: str,
    model_path: Path,
    data_dir: Path,
    adapter_path: Path,
    iters: int,
    batch_size: int,
    learning_rate: str,
    max_seq_length: int,
    mask_prompt: bool = False,
    grad_checkpoint: bool = False,
    resume_adapter_file: Path | None = None,
    save_every: int | None = None,
    steps_per_report: int | None = None,
    steps_per_eval: int | None = None,
    val_batches: int | None = None,
) -> list[str]:
    command = [
        executable,
        "--model",
        str(model_path),
        "--train",
        "--data",
        str(data_dir),
        "--adapter-path",
        str(adapter_path),
        "--iters",
        str(iters),
        "--batch-size",
        str(batch_size),
        "--learning-rate",
        learning_rate,
        "--max-seq-length",
        str(max_seq_length),
    ]
    if mask_prompt:
        command.append("--mask-prompt")
    if grad_checkpoint:
        command.append("--grad-checkpoint")
    if resume_adapter_file is not None:
        command.extend(["--resume-adapter-file", str(resume_adapter_file)])
    if save_every is not None:
        command.extend(["--save-every", str(save_every)])
    if steps_per_report is not None:
        command.extend(["--steps-per-report", str(steps_per_report)])
    if steps_per_eval is not None:
        command.extend(["--steps-per-eval", str(steps_per_eval)])
    if val_batches is not None:
        command.extend(["--val-batches", str(val_batches)])
    return command


def main() -> int:
    parser = argparse.ArgumentParser(description="Run or dry-run the first 31B MLX-LM LoRA training step")
    parser.add_argument("--date", required=True)
    parser.add_argument("--workdir", default=os.environ.get("MODEL_TUNING_WORKDIR") or str(DEFAULT_WORKDIR))
    parser.add_argument(
        "--model-path",
        default=os.environ.get("TRAIN_31B_MLX_MODEL_DIR")
        or os.environ.get("TRAIN_31B_BASE_DIR")
        or str(DEFAULT_MODEL_PATH),
    )
    parser.add_argument("--executable", default=os.environ.get("MLX_LM_LORA") or "mlx_lm.lora")
    parser.add_argument("--iters", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--learning-rate", default="1e-5")
    parser.add_argument("--max-seq-length", type=int, default=4096)
    parser.add_argument("--data-dir", help="Override the dataset directory.")
    parser.add_argument("--adapter-path", help="Override the adapter output directory.")
    parser.add_argument("--adapter-name", help="Adapter directory name under workdir/adapters.")
    parser.add_argument("--mask-prompt", action="store_true")
    parser.add_argument("--grad-checkpoint", action="store_true")
    parser.add_argument("--resume-adapter-file", help="Resume LoRA training from an existing adapter weights file.")
    parser.add_argument("--save-every", type=int)
    parser.add_argument("--steps-per-report", type=int)
    parser.add_argument("--steps-per-eval", type=int)
    parser.add_argument("--val-batches", type=int)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    workdir = Path(args.workdir).expanduser()
    model_path = Path(args.model_path).expanduser()
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else workdir / "datasets" / "sft" / args.date
    resume_adapter_file = Path(args.resume_adapter_file).expanduser() if args.resume_adapter_file else None
    if resume_adapter_file is not None and not resume_adapter_file.exists():
        raise FileNotFoundError(f"missing resume adapter file: {resume_adapter_file}")
    if args.adapter_path:
        adapter_path = Path(args.adapter_path).expanduser()
    elif args.adapter_name:
        adapter_path = workdir / "adapters" / args.adapter_name
    else:
        adapter_path = workdir / "adapters" / f"{args.date}-mlx-lora-iters{args.iters}"

    validate_training_inputs(model_path, data_dir)
    command = build_lora_command(
        executable=args.executable,
        model_path=model_path,
        data_dir=data_dir,
        adapter_path=adapter_path,
        iters=args.iters,
        batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        max_seq_length=args.max_seq_length,
        mask_prompt=args.mask_prompt,
        grad_checkpoint=args.grad_checkpoint,
        resume_adapter_file=resume_adapter_file,
        save_every=args.save_every,
        steps_per_report=args.steps_per_report,
        steps_per_eval=args.steps_per_eval,
        val_batches=args.val_batches,
    )
    payload = {
        "command": command,
        "model_path": str(model_path),
        "data_dir": str(data_dir),
        "adapter_path": str(adapter_path),
        "resume_adapter_file": str(resume_adapter_file) if resume_adapter_file else None,
        "dry_run": args.dry_run,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))

    if args.dry_run:
        return 0
    if shutil.which(args.executable) is None:
        raise FileNotFoundError(f"{args.executable} is not installed or not on PATH")
    adapter_path.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(command, check=False)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
