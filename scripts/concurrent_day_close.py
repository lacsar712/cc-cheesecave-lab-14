# -*- coding: utf-8 -*-
"""日结并发双请求脚本：同班次并发两次正式日结，验证只落一窗、一窗一边集合。

用法：
  CHEESECAVE_DATA=/tmp/cc-demo python scripts/concurrent_day_close.py
可通过环境变量 CHEESECAVE_DATA 指定库目录；脚本会自动播种并造若干未完批。
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))


def main() -> int:
    os.environ.setdefault("CHEESECAVE_DATA", "/tmp/cc-day-close-demo")
    os.environ.setdefault("LAB_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend"))

    from http_core import boot, handle
    import db as db_mod

    boot()
    with db_mod.connect() as conn:
        for i in range(3):
            conn.execute(
                "INSERT INTO cave_rack(rack_no, brine_no, shelf, status, note, actor, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (f"R-CONC-{i}", f"BR-CONC-{i}", f"S{i}", "待上架", "concurrency", "script",
                 db_mod.now_iso(), db_mod.now_iso()),
            )
        conn.commit()

    def login() -> str:
        st, b, _ct, set_c, _d, _r = handle(
            "POST", "/api/login",
            {"username": "dispatcher", "password": "cheesecave"}, {}, {},
        )
        if st != 200:
            raise RuntimeError("登录失败")
        return set_c[1]

    token = login()
    outcomes: list[tuple[int, str]] = []
    lock = threading.Lock()

    def worker() -> None:
        st, b, *_ = handle(
            "POST", "/api/racks/day-close", {"shift": "并发班"}, {},
            {"X-Cheesecave-Token": token},
        )
        with lock:
            outcomes.append((st, b.decode("utf-8")))

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start(); t2.start()
    t1.join(); t2.join()

    with db_mod.connect() as conn:
        win_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_window").fetchone()["c"]
        edge_n = conn.execute("SELECT COUNT(*) AS c FROM cave_day_next_edge").fetchone()["c"]
        distinct = conn.execute(
            "SELECT COUNT(DISTINCT rack_no) AS c FROM cave_day_next_edge"
        ).fetchone()["c"]

    print("== 同班次双日结并发结果 ==")
    for st, body in outcomes:
        print(f"HTTP {st}: {body}")
    print(f"日结窗数={win_n}（期望1） 次日边数={edge_n}（期望{distinct}=去重批数）")

    ok = len(outcomes) == 2 and sorted(s for s, _ in outcomes) == [200, 400] \
        and win_n == 1 and edge_n == distinct == 3
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
