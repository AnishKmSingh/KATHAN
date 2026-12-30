"""Download detector weights into VIDEO_MODELS_DIR.

    python -m app.video.models download             # the configured model (VIDEO_MODEL)
    python -m app.video.models download yolo26s.pt  # another official Ultralytics model
    python -m app.video.models faces                # face detection + face vectors for "Find in CCTV"
    python -m app.video.models list

Only model files are downloaded (from the official Ultralytics releases and the OpenCV Zoo on
GitHub). No evidence is sent anywhere.
"""

import hashlib
import shutil
import urllib.request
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


def ensure_faces() -> Path:
    """The YuNet and SFace files (OpenCV Zoo), downloaded once and checked against their SHA-256."""
    from app.video.faces import MODEL_FILES

    folder = get_settings().video_models_dir / "faces"
    folder.mkdir(parents=True, exist_ok=True)
    for name, (url, sha256) in MODEL_FILES.items():
        target = folder / name
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == sha256:
            continue
        partial = target.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as out:  # noqa: S310 - fixed https URL
            shutil.copyfileobj(response, out)
        actual = hashlib.sha256(partial.read_bytes()).hexdigest()
        if actual != sha256:
            partial.unlink(missing_ok=True)
            raise SystemExit(f"{name}: downloaded file does not match the expected SHA-256 (got {actual}); not used.")
        partial.replace(target)
    return folder


def main(argv: list[str]) -> None:
    settings = get_settings()
    if argv[:1] == ["download"]:
        path = ensure(argv[1] if len(argv) > 1 else None)
        print(f"Ready: {path} ({path.stat().st_size / 1e6:.1f} MB)")
    elif argv[:1] == ["faces"]:
        folder = ensure_faces()
        print(f"Ready: {folder} ({', '.join(p.name for p in sorted(folder.glob('*.onnx')))})")
    elif argv[:1] == ["list"]:
        folder = settings.video_models_dir
        files = sorted(folder.glob("*.pt")) if folder.exists() else []
        print("\n".join(f"{p.name}  {p.stat().st_size / 1e6:.1f} MB" for p in files) or f"No models in {folder}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
