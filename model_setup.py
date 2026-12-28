from __future__ import annotations

import sys
from pathlib import Path

from huggingface_hub import snapshot_download

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"

MODEL_REPOS = {
    "tamil-244m": "abishek-aiml/ada-stt-tamil-244m",
    "tamil-74m": "abishek-aiml/ada-stt-tamil-74m",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
}

DEFAULT_MODEL = "tamil-244m"
COMMON_FILES = ("config.json", "model.bin", "tokenizer.json")
VOCAB_FILES = ("vocabulary.json", "vocabulary.txt")
DOWNLOAD_PATTERNS = ["config.json", "model.bin", "tokenizer.json", "vocabulary.json", "vocabulary.txt"]


def model_path(name: str) -> Path:
    return MODELS_DIR / name


def is_model_ready(path: Path) -> bool:
    return (
        path.is_dir()
        and all((path / filename).is_file() for filename in COMMON_FILES)
        and any((path / filename).is_file() for filename in VOCAB_FILES)
    )


def installed_models() -> list[str]:
    return [name for name in MODEL_REPOS if is_model_ready(model_path(name))]


def download_model(name: str = DEFAULT_MODEL) -> Path:
    if name not in MODEL_REPOS:
        raise ValueError(f"Unknown model: {name}")
    target = model_path(name)
    if is_model_ready(target):
        return target
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_download(
        repo_id=MODEL_REPOS[name],
        local_dir=str(target),
        allow_patterns=DOWNLOAD_PATTERNS,
    )
    if not is_model_ready(target):
        raise RuntimeError(f"Model download incomplete: {target}")
    return target


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Download an offline Tamil Whisper model")
    parser.add_argument("model", nargs="?", default=DEFAULT_MODEL, choices=sorted(MODEL_REPOS))
    args = parser.parse_args()
    print(f"Downloading {args.model} ...")
    print(f"Ready: {download_model(args.model)}")
