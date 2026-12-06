# -*- coding: utf-8 -*-
"""甲路径 · 日结窗与次日边同事务双写；缺挂边整笔回滚。

失败测（基线无日结能力）：
- 日结窗在而次日边空（半结假绿）必须被拒；
- 缺挂边时正式零增（cave_day_window 行数不增），整笔回滚。
"""
from __future__ import annotations

import pytest


def _make_pending_racks(db_mod, n=3):
    with db_mod.connect() as conn:
        for i in range(n):
            conn.execute(
                "INSERT INTO cave_rack(rack_no, brine_no, shelf, status, note, actor, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (f"R-A-{i}", f"BR-A-{i}", f"S{i}", "待上架", "alpha-pending", "tester",
                 db_mod.now_iso(), db_mod.now_iso()),
            )
        # 一条已完成批，不应进入次日边
        conn.execute(
            "INSERT INTO cave_rack(rack_no, brine_no, shelf, status, note, actor, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            ("R-A-DONE", "BR-DONE", "S9", "已完成", "alpha-done", "tester",
             db_mod.now_iso(), db_mod.now_iso()),
        )
        conn.commit()


def test_formal_day_close_dual_writes_window_and_edges(cc_env):
    """正式日结：同一事务写日结窗 + 把未完批挂次日边，账实对账一致。"""
    import db as db_mod
    import services.racks_svc as racks_svc

    _make_pending_racks(db_mod, 3)
    result = racks_svc.close_day(shift="甲班", actor="dispatcher")

    window = result["window"]
    assert window["kind"] == "正式"
    assert window["status"] == "正式"
    assert window["pending_count"] == 3
    assert window["edge_count"] == 3
    assert window["reject_reason"] in (None, "")

    with db_mod.connect() as conn:
        win_rows = conn.execute("SELECT * FROM cave_day_window").fetchall()
        edge_rows = conn.execute("SELECT * FROM cave_day_next_edge").fetchall()
    assert len(win_rows) == 1
    assert len(edge_rows) == 3
    # 双写必须同窗引用，且只挂未完批（已完成批不挂边）
    assert all(dict(r)["window_id"] == window["id"] for r in edge_rows)
    assert sorted(dict(r)["rack_no"] for r in edge_rows) == ["R-A-0", "R-A-1", "R-A-2"]
    # 禁止“窗有、挂边无”
    assert len(edge_rows) == window["edge_count"] and window["edge_count"] > 0


def test_missing_edges_rolls_back_entire_window(cc_env, monkeypatch):
    """缺挂边：日结窗不落正式，正式零增，整笔回滚，拒因入详情。"""
    import db as db_mod
    import services.racks_svc as racks_svc
    import services.cave_day_svc as day_svc

    _make_pending_racks(db_mod, 2)

    real_insert = day_svc.insert_next_edges

    def boom(*a, **k):  # 模拟挂边失败：窗已准备、边未落地
        return real_insert(*a, **k)

    def broken(*a, **k):
        raise RuntimeError("挂边未落")

    monkeypatch.setattr(day_svc, "insert_next_edges", broken)
    with pytest.raises(Exception):
        racks_svc.close_day(shift="甲班", actor="dispatcher")

    with db_mod.connect() as conn:
        win_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_window").fetchone()["c"]
        edge_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_next_edge").fetchone()["c"]
    # 整笔回滚：正式零增、边零行
    assert win_n == 0
    assert edge_n == 0


def test_rejected_close_zero_formal_growth_and_detail_reason(cc_env):
    """缺挂边被拒：日结计数不增、拒因在日结详情、次日边零行、列表无半结。"""
    import db as db_mod
    import services.racks_svc as racks_svc
    import services.cave_day_svc as day_svc

    _make_pending_racks(db_mod, 1)

    rejected = day_svc.reject_close(shift="甲班", actor="dispatcher",
                                    reason="挂边未落：日结窗不正式", pending_count=1)
    assert rejected["status"] == "拒绝"
    assert rejected["reject_reason"]

    # 正式窗计数不增
    with db_mod.connect() as conn:
        formal_n = conn.execute(
            "SELECT COUNT(*) AS c FROM cave_day_window WHERE status='正式'"
        ).fetchone()["c"]
        edge_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_next_edge").fetchone()["c"]
    assert formal_n == 0
    assert edge_n == 0

    # 列表无半结（不返回拒绝/草稿窗），详情写缺挂拒因
    listing = racks_svc.list_day_windows()
    assert all(w["status"] == "正式" for w in listing)
    detail = day_svc.get_intent(rejected["id"])
    assert "挂边未落" in detail["reject_reason"]


def test_double_close_does_not_double_window(cc_env):
    """双日结不双窗：同班次重复日结被拒，不产生第二个窗。"""
    import db as db_mod
    import services.racks_svc as racks_svc

    _make_pending_racks(db_mod, 2)
    first = racks_svc.close_day(shift="甲班", actor="dispatcher")
    assert first["window"]["status"] == "正式"

    with pytest.raises(ValueError):
        racks_svc.close_day(shift="甲班", actor="dispatcher")

    with db_mod.connect() as conn:
        win_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_window").fetchone()["c"]
    assert win_n == 1


def test_cross_table_reconciliation_window_matches_edges(cc_env):
    """日结挂边账实对账：跨表联查，窗计数与边集合、未完批集合一致。"""
    import db as db_mod
    import services.racks_svc as racks_svc

    _make_pending_racks(db_mod, 4)
    racks_svc.close_day(shift="甲班", actor="dispatcher")

    with db_mod.connect() as conn:
        rec = conn.execute(
            "SELECT w.id AS wid, w.pending_count AS pc, w.edge_count AS ec,"
            " (SELECT COUNT(*) FROM cave_day_next_edge e WHERE e.window_id=w.id) AS actual_edges,"
            " (SELECT COUNT(*) FROM cave_rack r WHERE r.status NOT IN ('已完成','已封','已签发')) AS actual_pending"
            " FROM cave_day_window w"
        ).fetchone()
    row = dict(rec)
    assert row["pc"] == row["actual_pending"]
    assert row["ec"] == row["actual_edges"] == row["pc"]
