"""
Tests for Vercel serverless entrypoint, configuration, and lazy DB initialization.
"""

import importlib
import json
import os
import sys

from fastapi.testclient import TestClient

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def test_vercel_json_configuration():
    vercel_path = os.path.join(ROOT_DIR, "vercel.json")
    assert os.path.exists(vercel_path)
    with open(vercel_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    fn_cfg = cfg["functions"]["api/index.py"]
    assert isinstance(fn_cfg["includeFiles"], str)
    assert fn_cfg["includeFiles"] == "{backend/app,frontend}/**"
    assert cfg["rewrites"][0]["source"] == "/(.*)"
    assert cfg["rewrites"][0]["destination"] == "/api/index"


def test_vercel_entrypoint_lazy_db_init(monkeypatch):
    if ROOT_DIR not in sys.path:
        sys.path.insert(0, ROOT_DIR)

    import app.main as app_main

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(app_main, "_db_initialized_loop_id", None)

    vercel_index = importlib.import_module("api.index")
    with TestClient(vercel_index.app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["database"] == "connected"

        temple = client.get("/api/temple")
        assert temple.status_code == 200
        assert "name_en" in temple.json()

        donate = client.get("/donate")
        assert donate.status_code == 200
