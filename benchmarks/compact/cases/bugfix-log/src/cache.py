from pathlib import Path
import os


def hub_cache():
    return Path(os.environ.get("HF_HUB_CACHE", "~/.cache/huggingface/hub")).expanduser()
