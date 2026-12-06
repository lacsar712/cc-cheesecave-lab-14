# -*- coding: utf-8 -*-
"""争用 · 同班次双日结并发，只允许一个正式窗。"""
from __future__ import annotations

import threading


def _make_pending_racks(db_mod, n=3):
    with db_mod.connect() as conn:
        for i in range(n):
            conn.execute(
                "INSERT INTO cave_rack(rack_no, brine_no, shelf, status, note, actor, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (f"R-R-{i}", f"BR-R-{i}", f"S{i}", "待上架", "race-pending", "tester",
                 db_mod.now_iso(), db_mod.now_iso()),
            )
        conn.commit()


def test_concurrent_same_shift_close_single_window(cc_env):
    """同班次双日结并发：仅一窗正式，另一请求被拒，边集合不重复。"""
    import db as db_mod
    import services.racks_svc as racks_svc

    _make_pending_racks(db_mod, 3)

    results: list = []
    errors: list = []

    def worker():
        try:
            results.append(racks_svc.close_day(shift="丙班", actor="dispatcher"))
        except Exception as e:  # 争用失败的一方
            errors.append(e)

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start(); t2.start()
    t1.join(); t2.join()

    assert len(results) == 1
    assert len(errors) == 1

    with db_mod.connect() as conn:
        win_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_window").fetchone()["c"]
        edge_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_next_edge").fetchone()["c"]
        distinct_racks = conn.execute(
            "SELECT COUNT(DISTINCT rack_no) AS c FROM cave_day_next_edge"
        ).fetchone()["c"]
    assert win_n == 1
    # 挂边不重复：边数 == 去重批数
    assert edge_n == distinct_racks == 3


def test_concurrent_intent_promote_race_single_promotion(cc_env):
    """同一意图并发升正：只允许一次正式升正。"""
    import db as db_mod
    import services.racks_svc as racks_svc

    _make_pending_racks(db_mod, 2)
    intent = racks_svc.close_day_intent(shift="丙班", actor="dispatcher")

    outcomes: list = []
    errors: list = []

    def worker():
        try:
            outcomes.append(racks_svc.promote_intent(intent["id"], actor="dispatcher"))
        except Exception as e:
            errors.append(e)

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start(); t2.start()
    t1.join(); t2.join()

    assert len(outcomes) == 1
    assert len(errors) == 1

    with db_mod.connect() as conn:
        win_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_window").fetchone()["c"]
    assert win_n == 1
