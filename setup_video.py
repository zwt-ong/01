"""Explicit, optional speech-model setup. All model/cache files stay in project data/."""
import os
from pathlib import Path


def main():
    data = Path(__file__).resolve().parent / "data"
    target = data / "speech-models" / "small"
    os.environ["HF_HOME"] = str(data / "speech-cache")
    if (target / "model.bin").is_file():
        print("Speech model already installed: " + str(target))
        return
    try:
        from faster_whisper.utils import download_model
    except ImportError:
        raise SystemExit("First run: python -m pip install -r requirements-video.txt") from None
    print("Downloading multilingual Whisper small (about 484 MB) to: " + str(target), flush=True)
    download_model("small", output_dir=str(target))
    print("Speech model installed. Enable video text in local 01 settings.")


if __name__ == "__main__":
    main()
