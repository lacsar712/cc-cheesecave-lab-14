# -*- coding: utf-8 -*-
"""乙路径 · 日结意图沉旁路账册物化包；升正后翻面改读次日边集合。

失败测（基线假绿）：
- flips 把“无挂边日结”刷成可巡绿（次日读集合空却显示可巡）；
- 意图只进旁路，正式零改；升正后才双写并把当日未完进只读归档。
"""
from __future__ import annotations

import pytest


def _make_pending_racks(db_mod, n=3):
    with db_mod.connect() as conn:
        for i in range(n):
            conn.execute(
                "INSERT INTO cave_rack(rack_no, brine_no, shelf, status, note, actor, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (f"R-B-{i}", f"BR-B-{i}", f"S{i}", "待上架", "beta-pending", "tester",
                 db_mod.now_iso(), db_mod.now_iso()),
            )
        conn.commit()


def test_intent_sinks_to_side_ledger_with_zero_formal_change(cc_env):
    """日结意图只写旁路账册 cave_day_intent，正式窗/边零改。"""
    import db as db_mod
    import services.racks_svc as racks_svc

    _make_pending_racks(db_mod, 3)
    intent = racks_svc.close_day_intent(shift="乙班", actor="dispatcher")
    assert intent["kind"] == "旁路"
    assert intent["status"] == "意图"

    with db_mod.connect() as conn:
        win_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_window").fetchone()["c"]
        edge_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_next_edge").fetchone()["c"]
        intent_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_intent").fetchone()["c"]
    assert win_n == 0 and edge_n == 0
    assert intent_n == 1


def test_flips_next_day_set_empty_without_edges_is_not_green(cc_env):
    """失败测乙：无挂边日结后，翻面次日读集合空，门闩不得判可巡绿。"""
    import db as db_mod
    import services.flips_svc as flips_svc
    import services.racks_svc as racks_svc
    import services.cave_gate as cave_gate

    _make_pending_racks(db_mod, 2)
    # 只沉意图、未升正 → 次日边集合空
    racks_svc.close_day_intent(shift="乙班", actor="dispatcher")

    patrol_set = flips_svc.next_day_patrol_set()
    assert patrol_set["items"] == []
    assert patrol_set["ok"] is False

    # 门闩必须把“次日翻面挂边”报成阻断（红），而非可巡绿
    snap = cave_gate.snapshot()
    check = next(c for c in snap["readiness"]["checks"] if c["title"] == "次日翻面挂边")
    assert check["ok"] is False


def test_promote_dual_writes_and_archives_readonly(cc_env):
    """升正：同事务写窗+挂边，翻面改读次日边集合，当日未完进只读归档。"""
    import db as db_mod
    import services.racks_svc as racks_svc
    import services.flips_svc as flips_svc

    _make_pending_racks(db_mod, 3)
    intent = racks_svc.close_day_intent(shift="乙班", actor="dispatcher")
    promoted = racks_svc.promote_intent(intent["id"], actor="dispatcher")
    window = promoted["window"]

    assert window["status"] == "正式"
    assert window["edge_count"] == 3

    patrol_set = flips_svc.next_day_patrol_set()
    assert patrol_set["ok"] is True
    assert sorted(i["rack_no"] for i in patrol_set["items"]) == [
        "R-B-0", "R-B-1", "R-B-2",
    ]

    # 当日未完批进入只读归档：归档行数与未完批一致，且标记只读
    archive = flips_svc.archived_pending()
    assert len(archive) == 3
    assert all(r.get("readonly") in (1, True) for r in archive)


def test_ripenings_page_has_day_close_badge_only_when_formal(cc_env):
    """成熟页无正式日结时无日结徽；升正后挂徽。"""
    import db as db_mod
    import services.ripenings_svc as ripenings_svc
    import services.racks_svc as racks_svc

    _make_pending_racks(db_mod, 1)
    # 仅意图阶段：成熟页无日结徽
    intent = racks_svc.close_day_intent(shift="乙班", actor="dispatcher")
    bundle_before = ripenings_svc.page_bundle()
    assert not bundle_before["day_close_badge"]["show"]

    racks_svc.promote_intent(intent["id"], actor="dispatcher")
    bundle_after = ripenings_svc.page_bundle()
    assert bundle_after["day_close_badge"]["show"] is True
    assert bundle_after["day_close_badge"]["status"] == "正式"


def test_no_window_without_edges_anywhere(cc_env):
    """禁止窗有、挂边无：任何阶段都不允许存在 edge_count=0 的正式窗。"""
    import db as db_mod
    import services.racks_svc as racks_svc

    _make_pending_racks(db_mod, 2)
    intent = racks_svc.close_day_intent(shift="乙班", actor="dispatcher")
    racks_svc.promote_intent(intent["id"], actor="dispatcher")

    with db_mod.connect() as conn:
        bad = conn.execute(
            "SELECT COUNT(*) AS c FROM cave_day_window WHERE status='正式' AND edge_count=0"
        ).fetchone()["c"]
    assert bad == 0
