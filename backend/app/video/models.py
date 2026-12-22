"""Download detector weights into VIDEO_MODELS_DIR.

    python -m app.video.models download             # the configured model (VIDEO_MODEL)
    python -m app.video.models download yolo26s.pt  # another official Ultralytics model
    python -m app.video.models list

Only model files are downloaded (from the official Ultralytics releases on GitHub). No evidence is sent anywhere.
"""

import shutil
import sys
from pathlib import Path

from app.core.config import get_settings


def ensure(name: str | None = None) -> Path:
    settings = get_settings()
    name = name or settings.video_model
    target = Path(name) if Path(name).is_absolute() else settings.video_models_dir / name
    if target.is_file():
        return target
    from ultralytics.utils.downloads import attempt_download_asset

    from app.video.detector import disable_ultralytics_telemetry

    disable_ultralytics_telemetry()
    target.parent.mkdir(parents=True, exist_ok=True)
    downloaded = Path(attempt_download_asset(str(target)))
    if downloaded.resolve() != target.resolve():
        shutil.move(str(downloaded), target)
    if not target.is_file():
        raise SystemExit(f"Download failed: {name}")
    return target


def main(argv: list[str]) -> None:
    settings = get_settings()
    if argv[:1] == ["download"]:
        path = ensure(argv[1] if len(argv) > 1 else None)
        print(f"Ready: {path} ({path.stat().st_size / 1e6:.1f} MB)")
    elif argv[:1] == ["list"]:
        folder = settings.video_models_dir
        files = sorted(folder.glob("*.pt")) if folder.exists() else []
        print("\n".join(f"{p.name}  {p.stat().st_size / 1e6:.1f} MB" for p in files) or f"No models in {folder}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
