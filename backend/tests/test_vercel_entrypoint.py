"""
Tests for Vercel serverless entrypoint, configuration, and lazy DB initialization.
"""

import importlib
import json
import os
import sys

from fastapi import FastAPI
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
    assert cfg["rewrites"][0]["destination"] == "/api/index?__path=/$1"


def test_vercel_entrypoint_lazy_db_init(monkeypatch):
    if ROOT_DIR not in sys.path:
        sys.path.insert(0, ROOT_DIR)

    import app.main as app_main

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(app_main, "_db_initialized_loop_id", None)

    vercel_index = importlib.import_module("api.index")
    assert isinstance(vercel_index.app, FastAPI)

    with TestClient(vercel_index.app) as client:
        health = client.get("/api/index?__path=/health")
        assert health.status_code == 200
        assert health.json()["database"] == "connected"

        root_rewrite = client.get("/api/index?__path=/")
        assert root_rewrite.status_code == 200
        assert "text/html" in root_rewrite.headers.get("content-type", "")

        root_direct = client.get("/api/index")
        assert root_direct.status_code == 200
        assert "text/html" in root_direct.headers.get("content-type", "")

        temple = client.get("/api/index?__path=/api/temple")
        assert temple.status_code == 200
        assert "name_en" in temple.json()

        gallery = client.get("/api/index?__path=/api/gallery&category=temple")
        assert gallery.status_code == 200
        assert isinstance(gallery.json(), list)

        donate = client.get("/api/index?__path=/donate")
        assert donate.status_code == 200
        assert "Scan & Pay" in donate.text

        css = client.get("/api/index?__path=/static/css/style.css")
        assert css.status_code == 200
