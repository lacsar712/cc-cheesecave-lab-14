# -*- coding: utf-8 -*-
"""日结题公共夹具：每个用例独立临时库，先播种再测。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture
def cc_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CHEESECAVE_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend"))
    import db as db_mod
    monkeypatch.setattr(db_mod, "DATA", tmp_path)
    monkeypatch.setattr(db_mod, "DB_PATH", tmp_path / "cheesecave.sqlite3")
    import seed
    seed.seed_data()
    return tmp_path
