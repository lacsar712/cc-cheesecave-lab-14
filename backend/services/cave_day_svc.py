# -*- coding: utf-8 -*-
"""日结账册 · 日结窗 / 次日边 / 旁路意图 / 只读归档。

铁律：
- 正式日结必须同事务写「日结窗」并把未完批挂「次日边」；缺挂边则整笔回滚、正式零增。
- 日结意图只沉旁路账册 cave_day_intent，正式零改；升正后才双写。
- 禁止「窗有、挂边无」：正式窗 edge_count 恒大于 0。
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from db import audit, connect, now_iso

# 上架批的终态：进入这些状态即视为当日已结，不再挂次日边
TERMINAL_RACK_STATUS = ("已完成", "已封", "已签发")


def _today() -> str:
    return date.today().isoformat()


def _next_day(work_date: str) -> str:
    return (datetime.strptime(work_date, "%Y-%m-%d").date() + timedelta(days=1)).isoformat()


def shift_key(shift: str, work_date: str | None = None) -> str:
    return f"{work_date or _today()}#{shift}"


def list_pending_racks(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """当日未完批：非终态的上架入窖批。"""
    marks = ", ".join("?" for _ in TERMINAL_RACK_STATUS)
    rows = conn.execute(
        f"SELECT * FROM cave_rack WHERE status NOT IN ({marks}) ORDER BY id",
        TERMINAL_RACK_STATUS,
    ).fetchall()
    return [dict(r) for r in rows]


def insert_next_edges(conn: sqlite3.Connection, window_id: int, shift_no: str,
                      work_date: str, next_date: str,
                      pending: list[dict[str, Any]], actor: str) -> int:
    """把未完批挂次日边（与日结窗同事务）。返回挂边行数。"""
    n = 0
    for r in pending:
        conn.execute(
            "INSERT INTO cave_day_next_edge"
            "(window_id, shift_no, rack_no, work_date, next_date, status, actor, created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (window_id, shift_no, r["rack_no"], work_date, next_date,
             "待次日翻面", actor, now_iso()),
        )
        n += 1
    return n


def _insert_archive(conn: sqlite3.Connection, window_id: int, work_date: str,
                    pending: list[dict[str, Any]], actor: str) -> int:
    n = 0
    for r in pending:
        conn.execute(
            "INSERT INTO cave_day_archive"
            "(window_id, rack_no, work_date, source_status, readonly, actor, created_at)"
            " VALUES (?,?,?,?,1,?,?)",
            (window_id, r["rack_no"], work_date, str(r.get("status") or ""), actor, now_iso()),
        )
        n += 1
    return n


def _formal_dual_write(conn: sqlite3.Connection, shift: str, actor: str,
                       intent_id: int | None) -> dict[str, Any]:
    """同一连接/事务内：校验 → 写窗 → 挂边 → 归档 → 拒窗有边无。"""
    work_date = _today()
    shift_no = shift_key(shift, work_date)
    pending = list_pending_racks(conn)
    if not pending:
        # 无未完批可挂边：宁可不开正式窗，也禁止「窗有、挂边无」
        raise ValueError("无未完批可挂边，日结窗不正式")

    cur = conn.execute(
        "INSERT INTO cave_day_window"
        "(shift_no, work_date, kind, status, pending_count, edge_count, reject_reason, intent_id, actor, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (shift_no, work_date, "正式", "正式", len(pending), 0, None, intent_id, actor,
         now_iso(), now_iso()),
    )
    window_id = int(cur.lastrowid)

    next_date = _next_day(work_date)
    # 挂边失败（被钉红夹具模拟）会抛异常，由外层整笔回滚
    edge_n = insert_next_edges(conn, window_id, shift_no, work_date, next_date, pending, actor)
    if edge_n != len(pending) or edge_n == 0:
        raise ValueError("挂边未落：日结窗不正式")

    _insert_archive(conn, window_id, work_date, pending, actor)

    conn.execute(
        "UPDATE cave_day_window SET edge_count=?, updated_at=? WHERE id=?",
        (edge_n, now_iso(), window_id),
    )
    return get_window(conn, window_id)  # type: ignore[return-value]


def get_window(conn: sqlite3.Connection, window_id: int) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM cave_day_window WHERE id=?", (window_id,)).fetchone()
    return dict(r) if r else None


def formal_close(shift: str, actor: str) -> dict[str, Any]:
    """甲路径：正式日结，同事务双写；争用/缺挂边均回滚。"""
    with connect() as conn:
        try:
            window = _formal_dual_write(conn, shift, actor, None)
            conn.commit()
        except sqlite3.IntegrityError as e:
            conn.rollback()
            raise ValueError(f"同班次日结已存在，禁止双窗：{e}") from e
        except Exception:
            conn.rollback()
            raise
    audit("cave_day_window", window["id"], "day_close", f"正式日结双写 shift={shift}", actor)
    return window


def sink_intent(shift: str, actor: str) -> dict[str, Any]:
    """乙路径：日结意图沉旁路账册，正式窗/边零改。"""
    work_date = _today()
    shift_no = shift_key(shift, work_date)
    with connect() as conn:
        pending = list_pending_racks(conn)
        cur = conn.execute(
            "INSERT INTO cave_day_intent"
            "(shift_no, work_date, kind, status, pending_count, reject_reason, promoted_window_id, actor, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (shift_no, work_date, "旁路", "意图", len(pending), None, None, actor,
             now_iso(), now_iso()),
        )
        conn.commit()
        intent_id = int(cur.lastrowid)
    audit("cave_day_intent", intent_id, "day_close_intent", f"日结意图沉旁路 shift={shift}", actor)
    return get_intent(intent_id)  # type: ignore[return-value]


def promote_intent(intent_id: int, actor: str) -> dict[str, Any]:
    """乙路径升正：把旁路意图转正，同事务双写并回写意图。"""
    with connect() as conn:
        row = conn.execute("SELECT * FROM cave_day_intent WHERE id=?", (intent_id,)).fetchone()
        if not row:
            raise ValueError("日结意图不存在")
        intent = dict(row)
        if intent["status"] != "意图":
            raise ValueError("该意图已升正或被拒，禁止重复升正")

        try:
            window = _formal_dual_write(conn, intent["shift_no"].split("#", 1)[1], actor, intent_id)
            mark = conn.execute(
                "UPDATE cave_day_intent SET status='已升正', promoted_window_id=?, updated_at=?"
                " WHERE id=? AND status='意图'",
                (window["id"], now_iso(), intent_id),
            )
            if mark.rowcount != 1:
                raise sqlite3.IntegrityError("意图升正争用")
            conn.commit()
        except sqlite3.IntegrityError as e:
            conn.rollback()
            raise ValueError(f"升正争用或同班次双窗：{e}") from e
        except Exception:
            conn.rollback()
            raise
    audit("cave_day_window", window["id"], "promote", f"意图升正双写 intent={intent_id}", actor)
    return window


def reject_close(shift: str, actor: str, reason: str, pending_count: int) -> dict[str, Any]:
    """缺挂边拒因入账（旁路），正式窗/边零增。"""
    work_date = _today()
    shift_no = shift_key(shift, work_date)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO cave_day_intent"
            "(shift_no, work_date, kind, status, pending_count, reject_reason, promoted_window_id, actor, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (shift_no, work_date, "旁路", "拒绝", pending_count, reason, None, actor,
             now_iso(), now_iso()),
        )
        conn.commit()
        intent_id = int(cur.lastrowid)
    audit("cave_day_intent", intent_id, "day_close_reject", reason, actor)
    return get_intent(intent_id)  # type: ignore[return-value]


def get_intent(intent_id: int) -> dict[str, Any]:
    with connect() as conn:
        r = conn.execute("SELECT * FROM cave_day_intent WHERE id=?", (intent_id,)).fetchone()
    if not r:
        raise ValueError("日结意图不存在")
    return dict(r)


def list_formal_windows() -> list[dict[str, Any]]:
    """日结列表只列正式窗（无半结、无拒绝/草稿）。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM cave_day_window WHERE status='正式' ORDER BY id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def latest_formal_window() -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM cave_day_window WHERE status='正式' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return dict(r) if r else None
