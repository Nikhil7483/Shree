"""
Unit tests for persistent media storage helper (Cloudinary + local fallback).
"""

import asyncio
import hashlib
import io
import time

import httpx
import pytest
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import app
from app.utils import storage


def test_parse_cloudinary_url_and_prefix_handling():
    settings = Settings(
        CLOUDINARY_URL="CLOUDINARY_URL=cloudinary://123456:sec%2Bret@my-temple-cloud"
    )
    cfg = storage.get_cloudinary_config(settings)
    assert cfg is not None
    assert cfg.cloud_name == "my-temple-cloud"
    assert cfg.api_key == "123456"
    assert cfg.api_secret == "sec+ret"


def test_parse_cloudinary_separate_env_vars():
    settings = Settings(
        CLOUDINARY_URL=None,
        CLOUDINARY_CLOUD_NAME="temple-cloud",
        CLOUDINARY_API_KEY="key123",
        CLOUDINARY_API_SECRET="secret456",
    )
    cfg = storage.get_cloudinary_config(settings)
    assert cfg is not None
    assert cfg.cloud_name == "temple-cloud"
    assert cfg.api_key == "key123"
    assert cfg.api_secret == "secret456"


def test_unconfigured_cloudinary_returns_none():
    settings = Settings(
        CLOUDINARY_URL=None,
        CLOUDINARY_CLOUD_NAME=None,
        CLOUDINARY_API_KEY=None,
        CLOUDINARY_API_SECRET=None,
    )
    assert storage.get_cloudinary_config(settings) is None


def test_invalid_cloudinary_url_raises():
    settings = Settings(CLOUDINARY_URL="https://invalid.example.com")
    with pytest.raises(HTTPException) as exc_info:
        storage.get_cloudinary_config(settings)
    assert exc_info.value.status_code == 500


def test_cloudinary_signature_matches_spec():
    sig = storage.build_cloudinary_signature(
        {"timestamp": "1700000000", "folder": "shree_temple/gallery"},
        "my_secret",
    )
    expected = hashlib.sha1(
        b"folder=shree_temple/gallery&timestamp=1700000000my_secret"
    ).hexdigest()
    assert sig == expected


def test_save_uploaded_file_cloudinary_mock():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = request.content.decode("utf-8", errors="ignore")
        return httpx.Response(
            200,
            json={"secure_url": "https://res.cloudinary.com/demo/image/upload/v1/temple.jpg"},
        )

    settings = Settings(
        CLOUDINARY_URL="cloudinary://999888:secret_key@demo"
    )
    upload = UploadFile(filename="../temple photo.png", file=io.BytesIO(b"fake-png-bytes"))

    url = asyncio.run(
        storage.save_uploaded_file(
            upload,
            folder="gallery",
            settings=settings,
            transport=httpx.MockTransport(handler),
        )
    )

    assert url == "https://res.cloudinary.com/demo/image/upload/v1/temple.jpg"
    assert captured["url"] == "https://api.cloudinary.com/v1_1/demo/auto/upload"
    assert 'name="folder"' in captured["body"]
    assert "shree_temple/gallery" in captured["body"]
    assert 'name="api_key"' in captured["body"]
    assert "999888" in captured["body"]
    assert 'name="signature"' in captured["body"]


def test_save_uploaded_file_local_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "FRONTEND_DIR", str(tmp_path))
    settings = Settings(
        CLOUDINARY_URL=None,
        CLOUDINARY_CLOUD_NAME=None,
        CLOUDINARY_API_KEY=None,
        CLOUDINARY_API_SECRET=None,
    )
    upload = UploadFile(filename="gallery_test.jpg", file=io.BytesIO(b"image-bytes"))

    url = asyncio.run(
        storage.save_uploaded_file(
            upload,
            folder="gallery",
            local_subdir="uploads",
            settings=settings,
        )
    )

    assert url.startswith("/static/assets/uploads/")
    assert url.endswith(".jpg")
    saved_name = url.rsplit("/", 1)[-1]
    saved_file = tmp_path / "assets" / "uploads" / saved_name
    assert saved_file.read_bytes() == b"image-bytes"


def test_empty_upload_raises_400():
    settings = Settings(CLOUDINARY_URL=None)
    upload = UploadFile(filename="empty.jpg", file=io.BytesIO(b""))
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(storage.save_uploaded_file(upload, folder="gallery", settings=settings))
    assert exc_info.value.status_code == 400


def test_upload_routes_use_cloudinary_when_configured(monkeypatch):
    uploaded_folders = []

    async def fake_upload(content, filename, content_type, folder, config, resource_type="auto", transport=None):
        uploaded_folders.append((folder, filename))
        return f"https://res.cloudinary.com/demo/image/upload/v1/{folder}/{filename}"

    monkeypatch.setattr(
        storage,
        "get_cloudinary_config",
        lambda settings=None: storage.CloudinaryConfig("demo", "key", "secret"),
    )
    monkeypatch.setattr(storage, "upload_to_cloudinary", fake_upload)

    with TestClient(app) as client:
        for _ in range(25):
            if client.get("/health").json().get("database") == "connected":
                break
            time.sleep(0.2)

        settings = get_settings()
        login_res = client.post(
            "/api/auth/login",
            json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
        )
        assert login_res.status_code == 200
        headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

        # 1. Gallery image upload
        gallery_res = client.post(
            "/api/gallery",
            headers=headers,
            data={"title_en": "Test Photo", "category": "temple"},
            files={"image": ("shrine.jpg", b"jpg-bytes", "image/jpeg")},
        )
        assert gallery_res.status_code == 200
        gallery_data = gallery_res.json()["data"]
        assert gallery_data["image_url"] == "https://res.cloudinary.com/demo/image/upload/v1/shree_temple/gallery/shrine.jpg"
        # Clean up test gallery item
        item_id = gallery_data["_id"]
        client.delete(f"/api/gallery/{item_id}", headers=headers)

        # 2. User avatar upload
        avatar_res = client.post(
            "/api/users/upload-photo",
            headers=headers,
            files={"file": ("avatar.png", b"png-bytes", "image/png")},
        )
        assert avatar_res.status_code == 200
        assert avatar_res.json()["photo_url"] == "https://res.cloudinary.com/demo/image/upload/v1/shree_temple/avatars/avatar.png"

        # 3. Official temple document upload
        doc_res = client.post(
            "/api/temple/official-info/upload?doc_type=image",
            headers=headers,
            files={"file": ("trust.jpg", b"doc-bytes", "image/jpeg")},
        )
        assert doc_res.status_code == 200
        assert doc_res.json()["file_url"] == "https://res.cloudinary.com/demo/image/upload/v1/shree_temple/documents/trust.jpg"

    assert uploaded_folders == [
        ("shree_temple/gallery", "shrine.jpg"),
        ("shree_temple/avatars", "avatar.png"),
        ("shree_temple/documents", "trust.jpg"),
    ]
