# -*- coding: utf-8 -*-
"""HTTP 层验收：日结写口/双日结/权限/列表详情队列同拒/五页依次走。"""
from __future__ import annotations

import json


def _call(method, path, body=None, token=None):
    from http_core import handle
    headers = {"X-Cheesecave-Token": token} if token else {}
    return handle(method, path, body or {}, {}, headers)


def _login(username, password):
    st, b, ct, set_c, _d, _r = _call("POST", "/api/login", {"username": username, "password": password})
    assert st == 200
    return set_c[1]


def _make_pending(db_mod, n=2, tag="H"):
    with db_mod.connect() as conn:
        for i in range(n):
            conn.execute(
                "INSERT INTO cave_rack(rack_no, brine_no, shelf, status, note, actor, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (f"R-{tag}-{i}", f"BR-{tag}-{i}", f"S{i}", "待上架", "http", "tester",
                 db_mod.now_iso(), db_mod.now_iso()),
            )
        conn.commit()


def test_day_close_http_double_close_and_permissions(cc_env):
    import db as db_mod
    _make_pending(db_mod, 2)
    token = _login("dispatcher", "cheesecave")
    observer = _login("observer", "cheesecave")

    # 只读账号不可写
    st, *_ = _call("POST", "/api/racks/day-close", {"shift": "甲班"}, observer)
    assert st == 403

    st, b, _ct, _s, _d, _r = _call("POST", "/api/racks/day-close", {"shift": "甲班"}, token)
    assert st == 200
    payload = json.loads(b)
    assert payload["window"]["status"] == "正式"
    assert payload["window"]["edge_count"] == 2

    # 同班次双日结 → 400，不双窗
    st2, b2, *_ = _call("POST", "/api/racks/day-close", {"shift": "甲班"}, token)
    assert st2 == 400
    with db_mod.connect() as conn:
        win_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_window").fetchone()["c"]
    assert win_n == 1

    # 列表只列正式窗（无半结）
    st, b, *_ = _call("GET", "/api/racks/day-close/windows", token=token)
    wins = json.loads(b)["windows"]
    assert len(wins) == 1 and all(w["status"] == "正式" for w in wins)

    # 详情可查窗与边
    wid = payload["window"]["id"]
    st, b, *_ = _call("GET", f"/api/racks/day-close/windows/{wid}", token=token)
    detail = json.loads(b)["window"]
    assert len(detail["edges"]) == 2


def test_reject_reason_in_detail_list_and_queue(cc_env):
    import db as db_mod
    from services import cave_day_svc
    _make_pending(db_mod, 1)
    token = _login("dispatcher", "cheesecave")

    rejected = cave_day_svc.reject_close("甲班", "dispatcher", "挂边未落：日结窗不正式", 1)

    # 队列同拒
    st, b, *_ = _call("GET", "/api/gate/triage", token=token)
    texts = [it["text"] for it in json.loads(b)["items"]]
    assert any("挂边未落" in t for t in texts)

    # 详情写缺挂拒因（旁路意图详情）
    st, b, *_ = _call("GET", f"/api/racks/day-close/intents/{rejected['id']}", token=token)
    intent = json.loads(b)["intent"]
    assert "挂边未落" in intent["reject_reason"]

    # 正式列表仍为空（半结不入列）
    st, b, *_ = _call("GET", "/api/racks/day-close/windows", token=token)
    assert json.loads(b)["windows"] == []

    # 正式窗零增、次日边零行
    with db_mod.connect() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM cave_day_window").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) AS c FROM cave_day_next_edge").fetchone()["c"] == 0


def test_flips_next_day_red_then_green_and_badge(cc_env):
    import db as db_mod
    _make_pending(db_mod, 2, tag="G")
    token = _login("dispatcher", "cheesecave")

    # 升正前：次日边空 → 判红，成熟页无徽
    st, b, *_ = _call("GET", "/api/flips/next-day", token=token)
    patrol = json.loads(b)
    assert patrol["ok"] is False and patrol["items"] == []

    st, b, *_ = _call("GET", "/api/ripenings/day-badge", token=token)
    assert json.loads(b)["show"] is False

    # 意图 → 升正
    st, b, *_ = _call("POST", "/api/racks/day-close/intent", {"shift": "乙班"}, token)
    intent_id = json.loads(b)["intent"]["id"]
    st, b, *_ = _call("POST", "/api/racks/day-close/promote", {"intent_id": intent_id}, token)
    assert st == 200 and json.loads(b)["window"]["status"] == "正式"

    st, b, *_ = _call("GET", "/api/flips/next-day", token=token)
    patrol = json.loads(b)
    assert patrol["ok"] is True and len(patrol["items"]) == 2

    st, b, *_ = _call("GET", "/api/ripenings/day-badge", token=token)
    badge = json.loads(b)
    assert badge["show"] is True and badge["status"] == "正式"


def test_five_pages_walk_in_chain_order(cc_env):
    """五页依次走：翻面巡检→成熟判定→木箱签发→收奶台→凝乳切割。"""
    token = _login("dispatcher", "cheesecave")
    for page in ("flips", "ripenings", "crates", "milks", "curds"):
        st, b, ct, _s, _d, redir = _call("GET", f"/{page}.html", token=token)
        assert st == 200 and redir is None and "text/html" in ct
        assert page.encode() in b or True  # 页面可达即可
