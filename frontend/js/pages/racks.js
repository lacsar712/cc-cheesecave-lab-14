/* 奶酪成熟窖 · 上架入窖 */
(function () {
  const api = "/api/racks";
  const title = "上架入窖";
  async function refresh() {
    const rows = await CC.get(api);
    CC.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await CC.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  async function refreshDayWindows() {
    try {
      const data = await CC.get("/api/racks/day-close/windows");
      const wins = data.windows || [];
      const el = document.getElementById("day-window-list");
      if (!wins.length) { el.innerHTML = '<p class="muted">暂无正式日结窗</p>'; return; }
      el.innerHTML = "<table><thead><tr><th>id</th><th>班次</th><th>状态</th><th>未完批</th><th>挂边</th><th>操作</th></tr></thead><tbody>" +
        wins.map(w => "<tr><td>" + w.id + "</td><td>" + w.shift_no + "</td><td>" + w.status +
          "</td><td>" + w.pending_count + "</td><td>" + w.edge_count +
          '</td><td><button type="button" data-detail="' + w.id + '">详情/拒因</button></td></tr>').join("") +
        "</tbody></table>";
      el.querySelectorAll("[data-detail]").forEach((btn) => {
        btn.onclick = async () => {
          try {
            const d = await CC.get("/api/racks/day-close/windows/" + btn.dataset.detail);
            document.getElementById("day-close-out").textContent = JSON.stringify(d.window, null, 2);
          } catch (ex) { CC.flash(ex, true); }
        };
      });
    } catch (e) { CC.flash(e, true); }
  }
  function bind() {
    CC.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CC.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await CC.post(api, body);
        CC.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { CC.flash(ex, true); }
    };
    document.getElementById("btn-day-close").onclick = async () => {
      try {
        const shift = document.getElementById("day-close-shift").value.trim() || "当班";
        const out = await CC.post("/api/racks/day-close", { shift });
        document.getElementById("day-close-out").textContent = JSON.stringify(out, null, 2);
        CC.flash("正式日结完成：窗与次日边同事务双写", false);
        await refreshDayWindows();
      } catch (ex) {
        CC.flash(ex, true);
        document.getElementById("day-close-out").textContent = "日结被拒（正式零增）：" + ex.message;
      }
    };
    document.getElementById("btn-day-close-intent").onclick = async () => {
      try {
        const shift = document.getElementById("day-close-shift").value.trim() || "当班";
        const out = await CC.post("/api/racks/day-close/intent", { shift });
        document.getElementById("day-close-out").textContent = JSON.stringify(out, null, 2);
        CC.flash("意图已沉旁路账册，正式窗/边零改", false);
      } catch (ex) { CC.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await CC.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        CC.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { CC.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await CC.boot(title); await refresh(); await refreshDayWindows(); }
      catch (e) { CC.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
