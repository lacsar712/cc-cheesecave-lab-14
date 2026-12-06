/* 奶酪成熟窖 · 翻转巡检 */
(function () {
  const api = "/api/flips";
  const title = "翻转巡检";
  async function refresh() {
    const rows = await CC.get(api);
    CC.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await CC.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  async function refreshNextDay() {
    const el = document.getElementById("next-day-box");
    try {
      const set = await CC.get("/api/flips/next-day");
      const chip = '<span class="chip ' + (set.ok ? "ok" : "warn") + '">' +
        (set.ok ? "可巡" : "阻断") + "</span> " + set.detail;
      if (!set.items || !set.items.length) {
        el.innerHTML = chip + '<p class="muted">次日边零行：无挂边日结，禁止刷成可巡绿</p>';
        return;
      }
      el.innerHTML = chip + "<table><thead><tr><th>rack_no</th><th>next_date</th><th>状态</th></tr></thead><tbody>" +
        set.items.map(i => "<tr><td>" + i.rack_no + "</td><td>" + i.next_date + "</td><td>" + i.status + "</td></tr>").join("") +
        "</tbody></table>";
    } catch (e) { el.textContent = e.message || String(e); }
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
      try { await CC.boot(title); await refresh(); await refreshNextDay(); }
      catch (e) { CC.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
