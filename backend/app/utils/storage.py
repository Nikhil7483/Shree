"""
Shared persistent media upload helper.

Uploads files to Cloudinary when configured (CLOUDINARY_URL or separate
CLOUDINARY_* credentials), and falls back to local static storage when
Cloudinary is not configured (e.g., local development).
"""

from dataclasses import dataclass
import hashlib
import os
import re
import time
from typing import Optional
from urllib.parse import unquote, urlparse
import uuid

from fastapi import HTTPException, UploadFile
import httpx

from app.core.config import Settings, get_settings

FRONTEND_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "frontend")
)


@dataclass(frozen=True)
class CloudinaryConfig:
    """Resolved Cloudinary API credentials."""

    cloud_name: str
    api_key: str
    api_secret: str


def get_cloudinary_config(settings: Optional[Settings] = None) -> Optional[CloudinaryConfig]:
    """Return Cloudinary credentials if configured, else None."""
    cfg = settings or get_settings()

    if cfg.CLOUDINARY_URL:
        raw_url = cfg.CLOUDINARY_URL.strip()
        if raw_url.startswith("CLOUDINARY_URL="):
            raw_url = raw_url[len("CLOUDINARY_URL="):].strip()

        parsed = urlparse(raw_url)
        if parsed.scheme == "cloudinary" and parsed.hostname and parsed.username and parsed.password:
            return CloudinaryConfig(
                cloud_name=parsed.hostname.strip(),
                api_key=unquote(parsed.username),
                api_secret=unquote(parsed.password),
            )
        raise HTTPException(
            status_code=500,
            detail="Invalid CLOUDINARY_URL format. Expected cloudinary://API_KEY:API_SECRET@CLOUD_NAME",
        )

    if cfg.CLOUDINARY_CLOUD_NAME and cfg.CLOUDINARY_API_KEY and cfg.CLOUDINARY_API_SECRET:
        return CloudinaryConfig(
            cloud_name=cfg.CLOUDINARY_CLOUD_NAME.strip(),
            api_key=cfg.CLOUDINARY_API_KEY.strip(),
            api_secret=cfg.CLOUDINARY_API_SECRET.strip(),
        )

    return None


def build_cloudinary_signature(params: dict[str, str], api_secret: str) -> str:
    """Compute SHA-1 upload signature per Cloudinary REST API specification."""
    filtered = {k: str(v) for k, v in params.items() if v is not None and str(v) != ""}
    sorted_pairs = "&".join(f"{k}={filtered[k]}" for k in sorted(filtered))
    return hashlib.sha1(f"{sorted_pairs}{api_secret}".encode("utf-8")).hexdigest()


def _sanitize_filename(filename: Optional[str]) -> tuple[str, str]:
    """Return a safe basename and normalized lowercase extension."""
    base = os.path.basename(filename or "upload")
    stem, ext = os.path.splitext(base)
    clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-") or "file"
    clean_ext = re.sub(r"[^A-Za-z0-9.]+", "", ext).lower()
    return f"{clean_stem}{clean_ext}", clean_ext


async def upload_to_cloudinary(
    content: bytes,
    filename: str,
    content_type: Optional[str],
    folder: str,
    config: CloudinaryConfig,
    resource_type: str = "auto",
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> str:
    """Upload file bytes to Cloudinary and return the HTTPS secure_url."""
    timestamp = str(int(time.time()))
    params_to_sign = {
        "folder": folder,
        "timestamp": timestamp,
    }
    signature = build_cloudinary_signature(params_to_sign, config.api_secret)

    upload_url = f"https://api.cloudinary.com/v1_1/{config.cloud_name}/{resource_type}/upload"
    form_data = {
        "api_key": config.api_key,
        "timestamp": timestamp,
        "folder": folder,
        "signature": signature,
    }
    files = {
        "file": (filename, content, content_type or "application/octet-stream"),
    }

    async with httpx.AsyncClient(timeout=30.0, transport=transport) as client:
        response = await client.post(upload_url, data=form_data, files=files)

    if response.status_code != 200:
        detail = response.text
        try:
            err_json = response.json()
            detail = err_json.get("error", {}).get("message", detail)
        except Exception:
            pass
        raise HTTPException(
            status_code=502,
            detail=f"Cloud upload failed ({response.status_code}): {detail}",
        )

    secure_url = response.json().get("secure_url")
    if not secure_url:
        raise HTTPException(status_code=502, detail="Cloud upload succeeded without returning secure_url")
    return secure_url


def save_to_local_disk(
    content: bytes,
    safe_filename: str,
    ext: str,
    local_subdir: str = "uploads",
    filename_prefix: str = "",
) -> str:
    """Persist file bytes under frontend/assets/<local_subdir> and return its /static URL."""
    target_dir = os.path.join(FRONTEND_DIR, "assets", local_subdir)
    os.makedirs(target_dir, exist_ok=True)

    unique_name = f"{filename_prefix}{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(target_dir, unique_name)
    with open(filepath, "wb") as f:
        f.write(content)

    return f"/static/assets/{local_subdir}/{unique_name}"


async def save_uploaded_file(
    file: UploadFile,
    *,
    folder: str,
    local_subdir: str = "uploads",
    filename_prefix: str = "",
    resource_type: str = "auto",
    settings: Optional[Settings] = None,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> str:
    """
    Save an uploaded file to Cloudinary when configured, or local disk otherwise.
    Returns the public URL (/static/... or https://res.cloudinary.com/...).
    """
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    safe_filename, ext = _sanitize_filename(file.filename)
    cloud_config = get_cloudinary_config(settings)
    if cloud_config is not None:
        return await upload_to_cloudinary(
            content=content,
            filename=safe_filename,
            content_type=file.content_type,
            folder=f"shree_temple/{folder}",
            config=cloud_config,
            resource_type=resource_type,
            transport=transport,
        )

    return save_to_local_disk(
        content=content,
        safe_filename=safe_filename,
        ext=ext,
        local_subdir=local_subdir,
        filename_prefix=filename_prefix,
    )
