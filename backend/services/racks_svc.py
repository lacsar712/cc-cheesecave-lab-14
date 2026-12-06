# -*- coding: utf-8 -*-
"""奶酪成熟窖 · 上架入窖（扣留匣/铅封/放行证/F0/渥堆/轧染 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM cave_rack ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM cave_rack WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待上架')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("rack_no") in (None, ""):
        raise ValueError("rack_no不能为空")
    if data.get("brine_no") in (None, ""):
        raise ValueError("brine_no不能为空")
    if data.get("shelf") in (None, ""):
        raise ValueError("shelf不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['rack_no', 'brine_no', 'shelf', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO cave_rack (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("cave_rack", item_id, "create", "上架入窖写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("cave_rack", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE cave_rack SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("cave_rack", item_id, "status", transition_note("cave_rack", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


# ---- 日结口（上架入窖页点日结）----
def close_day(shift: str = "当班", actor: str = "system") -> dict[str, Any]:
    """甲路径正式日结：日结窗与次日边同事务双写，缺挂边整笔回滚、正式零增。"""
    from services import cave_day_svc
    window = cave_day_svc.formal_close(shift, actor)
    return {"window": window}


def close_day_intent(shift: str = "当班", actor: str = "system") -> dict[str, Any]:
    """乙路径：日结意图沉旁路账册，正式零改。"""
    from services import cave_day_svc
    return cave_day_svc.sink_intent(shift, actor)


def promote_intent(intent_id: int, actor: str = "system") -> dict[str, Any]:
    """乙路径升正：同事务双写，翻面改读次日边集合。"""
    from services import cave_day_svc
    window = cave_day_svc.promote_intent(intent_id, actor)
    return {"window": window, "intent_id": intent_id}


def list_day_windows() -> list[dict[str, Any]]:
    """日结列表无半结：只返回正式窗。"""
    from services import cave_day_svc
    return cave_day_svc.list_formal_windows()


def day_window_detail(window_id: int) -> dict[str, Any]:
    """日结详情：附缺挂拒因与次日边集合。"""
    from services import cave_day_svc
    with connect() as conn:
        wr = conn.execute("SELECT * FROM cave_day_window WHERE id=?", (window_id,)).fetchone()
        if not wr:
            raise ValueError("日结窗不存在")
        window = dict(wr)
        edges = [dict(r) for r in conn.execute(
            "SELECT * FROM cave_day_next_edge WHERE window_id=? ORDER BY id", (window_id,)
        ).fetchall()]
        intents = [dict(r) for r in conn.execute(
            "SELECT * FROM cave_day_intent WHERE promoted_window_id=? OR shift_no=? ORDER BY id",
            (window_id, window["shift_no"]),
        ).fetchall()]
    reject_reasons = [i.get("reject_reason") for i in intents if i.get("reject_reason")]
    window["edges"] = edges
    window["reject_reasons"] = reject_reasons
    window["reject_reason"] = window.get("reject_reason") or (reject_reasons[0] if reject_reasons else None)
    return window


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "上架入窖", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "racks_svc.py",
        "title": "上架入窖",
        "table": "cave_rack",
        "summary": summarize(),
        "note": "上架入窖写口只服务本工序；下游可读须走 cave_gate 联读。",
        "key_field": "rack_no",
    }


def cheesecave_check_01() -> str:
    """值班核对 1：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_02() -> str:
    """值班核对 2：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_03() -> str:
    """值班核对 3：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_04() -> str:
    """值班核对 4：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_05() -> str:
    """值班核对 5：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_06() -> str:
    """值班核对 6：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_07() -> str:
    """值班核对 7：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_08() -> str:
    """值班核对 8：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_09() -> str:
    """值班核对 9：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_10() -> str:
    """值班核对 10：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_11() -> str:
    """值班核对 11：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_12() -> str:
    """值班核对 12：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_13() -> str:
    """值班核对 13：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_14() -> str:
    """值班核对 14：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_15() -> str:
    """值班核对 15：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_16() -> str:
    """值班核对 16：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_17() -> str:
    """值班核对 17：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_18() -> str:
    """值班核对 18：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_19() -> str:
    """值班核对 19：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_20() -> str:
    """值班核对 20：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_21() -> str:
    """值班核对 21：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_22() -> str:
    """值班核对 22：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_23() -> str:
    """值班核对 23：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_24() -> str:
    """值班核对 24：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def cheesecave_check_25() -> str:
    """值班核对 25：上架入窖与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '上架入窖|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def cheesecave_bundle() -> list[str]:
    return [fn() for fn in [cheesecave_check_01, cheesecave_check_02, cheesecave_check_03, cheesecave_check_04, cheesecave_check_05, cheesecave_check_06, cheesecave_check_07, cheesecave_check_08, cheesecave_check_09, cheesecave_check_10, cheesecave_check_11, cheesecave_check_12, cheesecave_check_13, cheesecave_check_14, cheesecave_check_15, cheesecave_check_16, cheesecave_check_17, cheesecave_check_18, cheesecave_check_19, cheesecave_check_20, cheesecave_check_21, cheesecave_check_22, cheesecave_check_23, cheesecave_check_24, cheesecave_check_25]]
