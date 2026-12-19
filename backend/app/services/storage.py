"""Original-file storage.

Uploaded files are written once to `storage/cases/<case_id>/<area>/` under a
random name, hashed with SHA-256 while streaming, and never modified. Files
are only served through authenticated API endpoints, never as public URLs.

Note: a SHA-256 hash lets you detect later changes to the stored copy. It does
not prove that the file was authentic before upload. See services/custody.py for
integrity checks and the chain of custody.
"""

import hashlib
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationFailed

_CHUNK = 1024 * 1024


@dataclass
class StoredFile:
    relative_path: str
    size: int
    sha256: str
    original_filename: str
    extension: str


def safe_filename(name: str) -> str:
    name = Path(name or "upload").name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "upload"
    return name[:120]


def file_extension(name: str) -> str:
    return Path(name or "").suffix.lower().lstrip(".")


def save_upload(
    stream: BinaryIO,
    original_filename: str,
    case_id: str,
    area: str,
    allowed_extensions: set[str],
    max_mb: int | None = None,
) -> StoredFile:
    settings = get_settings()
    limit_mb = max_mb or settings.max_upload_mb
    ext = file_extension(original_filename)
    if ext not in allowed_extensions:
        raise ValidationFailed(
            f"File type '.{ext or '?'}' is not supported here. Allowed: {', '.join(sorted(allowed_extensions))}."
        )
    max_bytes = limit_mb * 1024 * 1024
    relative = Path("cases") / case_id / area / f"{uuid.uuid4().hex}_{safe_filename(original_filename)}"
    target = settings.storage_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)

    digest = hashlib.sha256()
    size = 0
    try:
        # "xb" = create new file, fail if it exists: never overwrite stored evidence.
        with target.open("xb") as out:
            while chunk := stream.read(_CHUNK):
                size += len(chunk)
                if size > max_bytes:
                    raise ValidationFailed(f"File is larger than the {limit_mb} MB limit.")
                digest.update(chunk)
                out.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    if size == 0:
        target.unlink(missing_ok=True)
        raise ValidationFailed("The uploaded file is empty.")
    return StoredFile(str(relative), size, digest.hexdigest(), Path(original_filename).name, ext)


def save_bytes(data: bytes, relative_path: str) -> tuple[int, str]:
    target = get_settings().storage_dir / relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        out.write(data)
    return len(data), hashlib.sha256(data).hexdigest()


def delete_file(relative_path: str) -> bool:
    """Remove one stored file that is not evidence (e.g. a replaced profile photo). Returns False if it failed."""
    root = (get_settings().storage_dir / "cases").resolve()
    path = (root.parent / relative_path).resolve()
    if root not in path.parents:
        raise ValueError(f"Refusing to delete outside case storage: {relative_path!r}")
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def delete_case_files(case_id: str) -> None:
    """Permanently remove every stored file of one case. Only used when a case is erased."""
    root = (get_settings().storage_dir / "cases").resolve()
    folder = (root / case_id).resolve()
    if folder.parent != root:
        raise ValueError(f"Refusing to delete outside case storage: {case_id!r}")
    if folder.exists():
        shutil.rmtree(folder)


def absolute_path(relative_path: str) -> Path:
    root = get_settings().storage_dir.resolve()
    path = (root / relative_path).resolve()
    if root not in path.parents or not path.is_file():
        raise NotFoundError("Stored file not found.")
    return path
