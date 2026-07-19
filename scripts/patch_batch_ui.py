# -*- coding: utf-8 -*-
from pathlib import Path

p = Path(__file__).resolve().parents[1] / "web" / "admin" / "assets" / "app.js"
js = p.read_text(encoding="utf-8")

if "btn-batch-job" not in js:
    a = 'id="btn-create-job">新建任务</button>'
    b = 'id="btn-create-job">新建任务</button><button class="btn btn-ghost" id="btn-batch-job">批量注册</button>'
    if a not in js:
        raise SystemExit("create button not found")
    js = js.replace(a, b, 1)

if "function openBatchModal" not in js:
    block = r'''
function openBatchModal() {
  const existing = document.getElementById("batch-modal");
  if (existing) existing.remove();
  const opts = state.providers
    .map((p) => `<option value="${esc(p.id)}">${esc(p.display_name || p.id)}</option>`)
    .join("");
  const backdrop = document.createElement("div");
  backdrop.className = "modal-backdrop";
  backdrop.id = "batch-modal";
  backdrop.innerHTML = `
    <div class="modal">
      <h3>批量注册</h3>
      <div class="field"><label>Provider</label>
        <select class="select" id="b-provider">${opts || '<option value="demo">demo</option>'}</select></div>
      <div class="field"><label>数量 (1-50)</label>
        <input class="input" id="b-count" type="number" min="1" max="50" value="3" /></div>
      <div class="field"><label>base_input JSON</label>
        <textarea class="textarea" id="b-input">{
  "dry_run": true
}</textarea></div>
      <div class="modal-actions">
        <button class="btn btn-ghost" id="b-cancel">取消</button>
        <button class="btn btn-primary" id="b-submit">提交批量</button>
      </div>
    </div>`;
  document.body.appendChild(backdrop);
  const close = () => backdrop.remove();
  backdrop.addEventListener("click", (e) => { if (e.target === backdrop) close(); });
  document.getElementById("b-cancel").onclick = close;
  document.getElementById("b-submit").onclick = async () => {
    let base_input = {};
    try { base_input = JSON.parse(document.getElementById("b-input").value || "{}"); }
    catch { toast("JSON 无效", "error"); return; }
    const count = Math.max(1, Math.min(50, parseInt(document.getElementById("b-count").value || "1", 10)));
    try {
      const r = await api("/jobs/batch", {
        method: "POST",
        body: {
          provider: document.getElementById("b-provider").value,
          type: "register",
          count,
          base_input,
        },
      });
      toast("已创建 " + r.count + " 个任务");
      close();
      state.view = "jobs";
      await loadJobs();
      render();
    } catch (e) { toast(e.message, "error"); }
  };
}

'''
    if "function openCreateModal() {" not in js:
        raise SystemExit("openCreateModal missing")
    js = js.replace("function openCreateModal() {", block + "function openCreateModal() {", 1)

if 'getElementById("btn-batch-job")' not in js:
    js = js.replace(
        'if (createBtn) createBtn.addEventListener("click", () => openCreateModal());',
        'if (createBtn) createBtn.addEventListener("click", () => openCreateModal());\n'
        '  const batchBtn = document.getElementById("btn-batch-job");\n'
        '  if (batchBtn) batchBtn.addEventListener("click", () => openBatchModal());',
        1,
    )
    js = js.replace(
        'if (createBtn) createBtn.addEventListener("click", openCreateModal);',
        'if (createBtn) createBtn.addEventListener("click", openCreateModal);\n'
        '  const batchBtn = document.getElementById("btn-batch-job");\n'
        '  if (batchBtn) batchBtn.addEventListener("click", openBatchModal);',
        1,
    )

p.write_text(js, encoding="utf-8")
print("batch UI ok", "openBatchModal" in js, "btn-batch-job" in js)
