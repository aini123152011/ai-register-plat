/**
 * RMF 管理台前端
 * 登录 / 任务 / 账号 / 系统；调用 /api/v1/*
 */

const API = "/api/v1";

const state = {
  view: "jobs",
  auth: null,
  user: null,
  jobs: [],
  accounts: [],
  providers: [],
  selectedJobId: null,
  jobEvents: [],
  captcha: null,
  mail: null,
  proxy: null,
  health: null,
  pollTimer: null,
  createOpen: false,
  accountDetail: null,
  selectedEmails: new Set(),
  cpa: null,
  grok2api: null,
  remoteBackend: "none",
  jobSearch: "",
  accountProviderFilter: "",
};

// --- API ---

async function api(path, options = {}) {
  const opts = {
    credentials: "include",
    headers: { Accept: "application/json", ...(options.headers || {}) },
    ...options,
  };
  if (opts.body && typeof opts.body === "object" && !(opts.body instanceof FormData)) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const res = await fetch(API + path, opts);
  let data = null;
  const text = await res.text();
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const msg =
      (data && data.error && data.error.message) ||
      data?.message ||
      `HTTP ${res.status}`;
    const err = new Error(msg);
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

function toast(message, type = "ok") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  document.getElementById("toasts").appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtTime(v) {
  if (!v) return "—";
  try {
    const d = new Date(v);
    if (Number.isNaN(d.getTime())) return String(v).slice(0, 19);
    return d.toLocaleString();
  } catch {
    return String(v);
  }
}

function shortId(id) {
  if (!id) return "—";
  return id.length > 10 ? id.slice(0, 8) + "…" : id;
}

function icon(name) {
  const paths = {
    jobs: '<path d="M4 6h16M4 12h16M4 18h10" stroke="currentColor" stroke-width="1.6" fill="none" stroke-linecap="round"/>',
    accounts:
      '<circle cx="12" cy="8" r="3.2" stroke="currentColor" stroke-width="1.6" fill="none"/><path d="M5 19c1.5-3 4-4.5 7-4.5S17.5 16 19 19" stroke="currentColor" stroke-width="1.6" fill="none" stroke-linecap="round"/>',
    plug: '<path d="M9 7v4M15 7v4M8 11h8v2a4 4 0 0 1-8 0v-2zM12 17v3" stroke="currentColor" stroke-width="1.6" fill="none" stroke-linecap="round"/>',
    system:
      '<circle cx="12" cy="12" r="3" stroke="currentColor" stroke-width="1.6" fill="none"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
    logout:
      '<path d="M10 5H6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h4M14 12h7M18 8l3 4-3 4" stroke="currentColor" stroke-width="1.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  };
  return `<svg viewBox="0 0 24 24" aria-hidden="true">${paths[name] || ""}</svg>`;
}

// --- Render ---

function render() {
  const root = document.getElementById("app");
  if (!state.auth) {
    root.innerHTML = `<div class="login-wrap"><div class="muted">加载中…</div></div>`;
    return;
  }
  if (state.auth.auth_enabled && !state.auth.logged_in) {
    root.innerHTML = renderLogin();
    bindLogin();
    return;
  }
  root.innerHTML = renderShell();
  bindShell();
  if (state.createOpen) {
    openCreateModal();
  }
}

function renderLogin() {
  const needBootstrap = state.auth && !state.auth.admin_configured;
  return `
  <div class="login-wrap">
    <div class="login-card">
      <h1>RMF 管理台</h1>
      <p class="sub">Register Machine Framework</p>
      ${
        needBootstrap
          ? `<p class="muted" style="margin-bottom:14px">管理员未初始化：请设置环境变量 <span class="mono">RMF_ADMIN_BOOTSTRAP_PASSWORD</span> 后重启服务。</p>`
          : ""
      }
      <form id="login-form">
        <div class="field">
          <label for="password">管理员密码</label>
          <input class="input" id="password" name="password" type="password" autocomplete="current-password" ${needBootstrap ? "disabled" : ""} />
        </div>
        <button class="btn btn-primary btn-block" type="submit" ${needBootstrap ? "disabled" : ""}>登录</button>
      </form>
      <p class="muted" style="margin-top:14px;font-size:12px">会话 Cookie · httponly</p>
    </div>
  </div>`;
}

function renderShell() {
  const views = {
    jobs: renderJobs,
    accounts: renderAccounts,
    integrations: renderIntegrations,
    system: renderSystem,
  };
  const title = { jobs: "任务", accounts: "账号", integrations: "对接", system: "系统" }[state.view];
  return `
  <div class="shell">
    <aside class="sidebar">
      <div class="brand">RMF<span>注册机控制台</span></div>
      <button class="nav-btn ${state.view === "jobs" ? "active" : ""}" data-nav="jobs">${icon("jobs")} 任务</button>
      <button class="nav-btn ${state.view === "accounts" ? "active" : ""}" data-nav="accounts">${icon("accounts")} 账号</button>
      <button class="nav-btn ${state.view === "integrations" ? "active" : ""}" data-nav="integrations">${icon("plug")} 对接</button>
      <button class="nav-btn ${state.view === "system" ? "active" : ""}" data-nav="system">${icon("system")} 系统</button>
      <div class="sidebar-foot">
        鉴权 ${state.auth?.auth_enabled ? "开启" : "关闭"}
      </div>
    </aside>
    <div class="main">
      <header class="topbar">
        <h2>${title}</h2>
        <div class="topbar-actions">
          ${
            state.view === "jobs"
              ? `<button class="btn btn-primary" id="btn-create-job">新建任务</button><button class="btn btn-ghost" id="btn-batch-job">批量注册</button>
                 <button class="btn btn-ghost" id="btn-refresh">刷新</button>`
              : `<button class="btn btn-ghost" id="btn-refresh">刷新</button>`
          }
          ${
            state.auth?.auth_enabled
              ? `<button class="btn btn-ghost" id="btn-logout">${icon("logout")} 退出</button>`
              : ""
          }
        </div>
      </header>
      <div class="content">${views[state.view]()}</div>
    </div>
  </div>`;
}

function renderJobs() {
  const rows = state.jobs
    .map((j) => {
      const sel = j.id === state.selectedJobId ? "selected" : "";
      return `<tr class="${sel}" data-job="${esc(j.id)}">
        <td class="mono truncate" title="${esc(j.id)}">${esc(shortId(j.id))}</td>
        <td>${esc(j.provider_id)}</td>
        <td>${esc(j.type)}</td>
        <td><span class="badge ${esc(j.status)}">${esc(j.status)}</span></td>
        <td class="muted truncate" title="${esc(j.stage)}">${esc(j.stage || "—")}</td>
        <td class="muted truncate" title="${esc(j.message)}">${esc(j.message || "—")}</td>
        <td class="muted mono" style="font-size:11px">${esc(fmtTime(j.created_at))}</td>
        <td class="row-actions">
          <button class="btn btn-ghost" data-detail="${esc(j.id)}" style="height:28px;padding:0 8px;font-size:12px">详情</button>
          ${
            ["queued", "running", "claimed", "starting"].includes(j.status)
              ? `<button class="btn btn-danger" data-cancel="${esc(j.id)}" style="height:28px;padding:0 8px;font-size:12px">取消</button>`
              : ""
          }
        </td>
      </tr>`;
    })
    .join("");

  const detail = state.selectedJobId
    ? renderJobDetail(state.jobs.find((x) => x.id === state.selectedJobId))
    : `<div class="card"><div class="empty">选择任务查看事件与结果</div></div>`;

  return `
  <div class="toolbar">
    <div class="field">
      <label>状态</label>
      <select class="select" id="filter-status">
        <option value="">全部</option>
        ${["queued", "running", "succeeded", "failed", "cancelled"]
          .map(
            (s) =>
              `<option value="${s}" ${state.jobStatusFilter === s ? "selected" : ""}>${s}</option>`
          )
          .join("")}
      </select>
    </div>
    <div class="field">
      <label>Provider</label>
      <select class="select" id="filter-provider">
        <option value="">全部</option>
        ${state.providers
          .map(
            (p) =>
              `<option value="${esc(p.id)}" ${state.jobProviderFilter === p.id ? "selected" : ""}>${esc(p.display_name || p.id)}</option>`
          )
          .join("")}
      </select>
    </div>
  </div>
  <div class="grid-2">
    <div class="card">
      <div class="card-head"><span>任务列表 · ${state.jobs.length}</span></div>
      <div class="table-wrap">
        ${
          state.jobs.length
            ? `<table class="data">
          <thead><tr>
            <th>ID</th><th>Provider</th><th>类型</th><th>状态</th><th>阶段</th><th>消息</th><th>创建</th><th></th>
          </tr></thead>
          <tbody>${rows}</tbody>
        </table>`
            : `<div class="empty">暂无任务</div>`
        }
      </div>
    </div>
    ${detail}
  </div>`;
}

function renderJobDetail(job) {
  if (!job) {
    return `<div class="card"><div class="empty">任务不存在</div></div>`;
  }
  const events = (state.jobEvents || [])
    .map(
      (e) =>
        `<div class="ev"><strong>${esc(e.stage)}</strong> · ${esc(e.message)} <span class="muted">${esc(fmtTime(e.ts))}</span></div>`
    )
    .join("");
  const result = job.result ? JSON.stringify(job.result, null, 2) : "—";
  return `
  <div class="card">
    <div class="card-head">
      <span>详情 · <span class="mono">${esc(shortId(job.id))}</span></span>
      <span class="badge ${esc(job.status)}">${esc(job.status)}</span>
    </div>
    <div class="card-body">
      <p class="muted" style="margin:0 0 8px;font-size:12px">完整 ID: <span class="mono">${esc(job.id)}</span></p>
      <p style="margin:0 0 12px">${esc(job.message || "无消息")}</p>
      <div class="field"><label>结果 JSON</label>
        <div class="secret-box">${esc(result)}</div>
      </div>
      <div class="field" style="margin-top:12px"><label>事件</label>
        <div class="event-log">${events || `<div class="muted">无事件</div>`}</div>
      </div>
    </div>
  </div>`;
}

function renderAccounts() {
  const rows = state.accounts
    .map(
      (a) => `<tr>
      <td><input type="checkbox" data-email-sel="${esc(a.email)}" ${state.selectedEmails.has(a.email) ? "checked" : ""} /></td>
      <td class="mono truncate" title="${esc(a.id)}">${esc(shortId(a.id))}</td>
      <td>${esc(a.provider_id)}</td>
      <td class="mono">${esc(a.email)}</td>
      <td><span class="badge ${esc(a.status)}">${esc(a.status)}</span></td>
      <td class="muted">${esc((a.remote_status && a.remote_status.classification) || "—")}</td>
      <td class="muted">${a.has_secrets ? "是" : "否"}</td>
      <td class="muted mono" style="font-size:11px">${esc(fmtTime(a.updated_at))}</td>
      <td><button class="btn btn-ghost" data-acc="${esc(a.id)}" style="height:28px;padding:0 8px;font-size:12px">查看</button></td>
    </tr>`
    )
    .join("");

  if (!state.selectedEmails) state.selectedEmails = new Set();
  const nSel = state.selectedEmails.size;
  return `
  <div class="toolbar">
    <button class="btn btn-ghost" id="btn-sel-all">全选本页</button>
    <button class="btn btn-ghost" id="btn-sel-none">清空</button>
    <button class="btn btn-primary" id="btn-upload-cpa" ${nSel ? "" : "disabled"}>上传 CPA (${nSel})</button>
    <button class="btn btn-primary" id="btn-upload-g2a" ${nSel ? "" : "disabled"}>上传 Grok2API (${nSel})</button>
    <button class="btn btn-ghost" id="btn-export-zip" ${nSel ? "" : "disabled"}>导出 ZIP (${nSel})</button>
    <button class="btn btn-ghost" id="btn-sync-remote">同步远端状态</button>
  </div>
  <div class="card">
    <div class="card-head"><span>账号 · ${state.accounts.length}</span><span class="muted">已选 ${nSel}</span></div>
    <div class="table-wrap">
      ${
        state.accounts.length
          ? `<table class="data">
        <thead><tr>
          <th></th><th>ID</th><th>Provider</th><th>邮箱</th><th>状态</th><th>远端</th><th>Secrets</th><th>更新</th><th></th>
        </tr></thead>
        <tbody>${rows}</tbody>
      </table>`
          : `<div class="empty">暂无账号</div>`
      }
    </div>
  </div>
  ${
    state.accountDetail
      ? `<div class="modal-backdrop" id="acc-modal">
    <div class="modal">
      <h3>账号详情</h3>
      <p class="mono muted" style="font-size:12px">${esc(state.accountDetail.id)}</p>
      <p>${esc(state.accountDetail.email)} · ${esc(state.accountDetail.provider_id)}</p>
      <div class="field"><label>Profile</label>
        <div class="secret-box">${esc(JSON.stringify(state.accountDetail.profile || {}, null, 2))}</div>
      </div>
      <div class="field"><label>Secrets（解密）</label>
        <div class="secret-box">${esc(JSON.stringify(state.accountDetail.secrets || {}, null, 2))}</div>
      </div>
      <div class="modal-actions">
        <button class="btn btn-ghost" id="acc-close">关闭</button>
      </div>
    </div>
  </div>`
      : ""
  }`;
}


function renderIntegrations() {
  const cpa = state.cpa || {};
  const g2a = state.grok2api || {};
  return `
  <div class="field" style="max-width:280px;margin-bottom:16px">
    <label>远端优先后端标记</label>
    <select class="select" id="remote-backend">
      ${["none", "cpa", "grok2api"]
        .map((b) => `<option value="${b}" ${state.remoteBackend === b ? "selected" : ""}>${b}</option>`)
        .join("")}
    </select>
  </div>
  <div class="grid-2">
    <div class="card">
      <div class="card-head">CPA</div>
      <div class="card-body">
        <div class="field"><label>Base URL</label>
          <input class="input" id="cpa-url" value="${esc(cpa.base_url || "")}" /></div>
        <div class="field"><label>Management Key ${cpa.management_key_set ? "(已保存)" : ""}</label>
          <input class="input" id="cpa-key" type="password" placeholder="${cpa.management_key_set ? "留空保留" : "密钥"}" /></div>
        <div class="field"><label><input type="checkbox" id="cpa-auto" ${cpa.auto_upload_after_register ? "checked" : ""}/> 注册成功后自动上传</label></div>
        <div class="modal-actions" style="justify-content:flex-start;gap:8px">
          <button class="btn btn-primary" id="cpa-save">保存</button>
          <button class="btn btn-ghost" id="cpa-test">测试</button>
          <button class="btn btn-ghost" id="cpa-sync">同步状态</button>
        </div>
        <p class="muted" style="margin-top:12px;font-size:12px">POST /v0/management/auth-files</p>
      </div>
    </div>
    <div class="card">
      <div class="card-head">Grok2API</div>
      <div class="card-body">
        <div class="field"><label>Base URL</label>
          <input class="input" id="g2a-url" value="${esc(g2a.base_url || "")}" /></div>
        <div class="field"><label>用户名</label>
          <input class="input" id="g2a-user" value="${esc(g2a.username || "")}" /></div>
        <div class="field"><label>密码 ${g2a.password_set ? "(已保存)" : ""}</label>
          <input class="input" id="g2a-pass" type="password" placeholder="${g2a.password_set ? "留空保留" : "密码"}" /></div>
        <div class="field"><label><input type="checkbox" id="g2a-auto" ${g2a.auto_upload_after_register ? "checked" : ""}/> 注册成功后自动上传</label></div>
        <div class="modal-actions" style="justify-content:flex-start;gap:8px">
          <button class="btn btn-primary" id="g2a-save">保存</button>
          <button class="btn btn-ghost" id="g2a-test">测试登录</button>
          <button class="btn btn-ghost" id="g2a-sync">同步状态</button>
        </div>
        <p class="muted" style="margin-top:12px;font-size:12px">POST /api/admin/v1/accounts/import</p>
      </div>
    </div>
  </div>
  <div class="card" style="margin-top:16px"><div class="card-head">说明</div>
    <div class="card-body muted" style="font-size:13px">在「账号」勾选后上传 CPA / Grok2API；从加密 secrets 组装 auth.json。</div>
  </div>`;
}

function renderSystem() {
  const h = state.health || {};
  const c = state.captcha || {};
  const m = state.mail || {};
  const p = state.proxy || {};
  const backends = (c.backends || [])
    .map(
      (b) => `<tr>
      <td class="mono">${esc(b.id)}</td>
      <td>${b.ok ? '<span class="badge succeeded">ok</span>' : '<span class="badge failed">down</span>'}</td>
      <td>${b.circuit_open ? "熔断" : "—"}</td>
      <td class="muted">${esc(b.message || "")}</td>
    </tr>`
    )
    .join("");

  return `
  <div class="grid-3" style="margin-bottom:16px">
    <div class="stat"><div class="label">服务</div><div class="value" style="font-size:16px">${esc(h.service || "—")}</div></div>
    <div class="stat"><div class="label">Providers</div><div class="value" style="font-size:16px">${esc((h.providers || []).join(", ") || "—")}</div></div>
    <div class="stat"><div class="label">Worker</div><div class="value" style="font-size:16px">${h.worker_embedded ? "内嵌" : "外置"}</div></div>
  </div>
  <div class="grid-2">
    <div class="card">
      <div class="card-head">Captcha · ${esc(c.mode || "—")}</div>
      <div class="table-wrap">
        <table class="data">
          <thead><tr><th>后端</th><th>健康</th><th>熔断</th><th>消息</th></tr></thead>
          <tbody>${backends || `<tr><td colspan="4" class="muted">无后端数据（假模式可为空列表）</td></tr>`}</tbody>
        </table>
      </div>
      <div class="card-body muted" style="font-size:12px">${esc(c.message || "")}</div>
    </div>
    <div>
      <div class="card" style="margin-bottom:16px">
        <div class="card-head">邮箱</div>
        <div class="card-body">
          <p style="margin:0 0 6px">模式 <strong>${esc(m.mode)}</strong> · 厂商 <strong>${esc(m.provider)}</strong></p>
          <p class="muted mono" style="margin:0;font-size:12px">${esc(m.base_url || "—")}</p>
          <p class="muted" style="margin:8px 0 0;font-size:12px">API Key ${m.api_key_configured ? "已配置" : "未配置"}</p>
        </div>
      </div>
      <div class="card">
        <div class="card-head">代理</div>
        <div class="card-body">
          <p style="margin:0">模式 <strong>${esc(p.mode)}</strong> · ${esc(p.strategy)} · ${esc(String(p.url_count ?? 0))} 条</p>
        </div>
      </div>
    </div>
  </div>
  <div class="card" style="margin-top:16px">
    <div class="card-head">Providers</div>
    <div class="table-wrap">
      <table class="data">
        <thead><tr><th>ID</th><th>名称</th><th>能力</th></tr></thead>
        <tbody>
          ${state.providers
            .map(
              (pr) => `<tr>
            <td class="mono">${esc(pr.id)}</td>
            <td>${esc(pr.display_name)}</td>
            <td class="muted">${esc((pr.capabilities || []).join(", "))}</td>
          </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>
  </div>`;
}

// --- Bind / actions ---

function bindLogin() {
  const form = document.getElementById("login-form");
  if (!form) return;
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const password = document.getElementById("password").value;
    try {
      await api("/auth/login", { method: "POST", body: { password } });
      toast("登录成功");
      await boot(true);
    } catch (err) {
      toast(err.message || "登录失败", "error");
    }
  });
}

function bindShell() {
  document.querySelectorAll("[data-nav]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.view = btn.getAttribute("data-nav");
      state.accountDetail = null;
      loadViewData().then(render);
    });
  });
  const refresh = document.getElementById("btn-refresh");
  if (refresh) refresh.addEventListener("click", () => loadViewData().then(render));
  const logout = document.getElementById("btn-logout");
  if (logout) {
    logout.addEventListener("click", async () => {
      try {
        await api("/auth/logout", { method: "POST" });
      } catch {
        /* ignore */
      }
      state.auth = { ...state.auth, logged_in: false };
      stopPoll();
      render();
    });
  }
  const createBtn = document.getElementById("btn-create-job");
  if (createBtn) createBtn.addEventListener("click", () => openCreateModal());
  const batchBtn = document.getElementById("btn-batch-job");
  if (batchBtn) batchBtn.addEventListener("click", () => openBatchModal());

  const fs = document.getElementById("filter-status");
  if (fs) {
    fs.addEventListener("change", () => {
      state.jobStatusFilter = fs.value;
      loadJobs().then(render);
    });
  }
  const fp = document.getElementById("filter-provider");
  if (fp) {
    fp.addEventListener("change", () => {
      state.jobProviderFilter = fp.value;
      loadJobs().then(render);
    });
  }

  document.querySelectorAll("[data-detail]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const id = btn.getAttribute("data-detail");
      state.selectedJobId = id;
      await loadJobEvents(id);
      render();
    });
  });
  document.querySelectorAll("[data-cancel]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const id = btn.getAttribute("data-cancel");
      try {
        await api(`/jobs/${id}/cancel`, { method: "POST" });
        toast("已请求取消");
        await loadJobs();
        render();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  });
  document.querySelectorAll("tr[data-job]").forEach((tr) => {
    tr.addEventListener("click", async () => {
      const id = tr.getAttribute("data-job");
      state.selectedJobId = id;
      await loadJobEvents(id);
      render();
    });
  });

  document.querySelectorAll("[data-acc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-acc");
      try {
        state.accountDetail = await api(`/accounts/${id}?include_secrets=true`);
        render();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  });
  const accClose = document.getElementById("acc-close");
  if (accClose) {
    accClose.addEventListener("click", () => {
      state.accountDetail = null;
      render();
    });
  }
  const accModal = document.getElementById("acc-modal");
  if (accModal) {
    accModal.addEventListener("click", (e) => {
      if (e.target === accModal) {
        state.accountDetail = null;
        render();
      }
    });
  }
}


async function uploadSelected(kind) {
  const emails = [...(state.selectedEmails || [])];
  if (!emails.length) { toast("请先勾选账号", "error"); return; }
  const path = kind === "cpa" ? "/integrations/cpa/upload" : "/integrations/grok2api/upload";
  try {
    toast(`上传 ${emails.length} 个到 ${kind}…`);
    const r = await api(path, { method: "POST", body: { emails, limit: 500 } });
    if (r.ok) toast(`成功 files=${r.files} uploaded=${r.uploaded}`);
    else toast(r.error || `部分失败 uploaded=${r.uploaded}`, "error");
  } catch (err) { toast(err.message, "error"); }
}

function bindIntegrations() {
  const rb = document.getElementById("remote-backend");
  if (rb) rb.onchange = async () => {
    try {
      const r = await api("/integrations/remote-backend", { method: "PUT", body: { backend: rb.value } });
      state.remoteBackend = r.backend; toast("已更新远端后端");
    } catch (e) { toast(e.message, "error"); }
  };
  const cpaSave = document.getElementById("cpa-save");
  if (cpaSave) cpaSave.onclick = async () => {
    try {
      const r = await api("/integrations/cpa", { method: "PUT", body: {
        base_url: document.getElementById("cpa-url").value.trim(),
        management_key: document.getElementById("cpa-key").value,
        auto_upload_after_register: !!(document.getElementById("cpa-auto") && document.getElementById("cpa-auto").checked),
      }});
      state.cpa = r.config; toast("CPA 已保存"); document.getElementById("cpa-key").value = ""; render();
    } catch (e) { toast(e.message, "error"); }
  };
  const cpaSync = document.getElementById("cpa-sync");
  if (cpaSync) cpaSync.onclick = async () => {
    try {
      const r = await api("/integrations/remote-status", { method: "POST", body: { backend: "cpa", mode: "problems" } });
      toast("CPA 同步 matched=" + r.local_matched);
    } catch (e) { toast(e.message, "error"); }
  };
  const cpaTest = document.getElementById("cpa-test");
  if (cpaTest) cpaTest.onclick = async () => {
    try { const r = await api("/integrations/cpa/test", { method: "POST", body: {} }); toast(`CPA OK total=${r.total ?? "?"}`); }
    catch (e) { toast(e.message, "error"); }
  };
  const g2aSave = document.getElementById("g2a-save");
  if (g2aSave) g2aSave.onclick = async () => {
    try {
      const r = await api("/integrations/grok2api", { method: "PUT", body: {
        base_url: document.getElementById("g2a-url").value.trim(),
        username: document.getElementById("g2a-user").value.trim(),
        password: document.getElementById("g2a-pass").value,
        auto_upload_after_register: !!(document.getElementById("g2a-auto") && document.getElementById("g2a-auto").checked),
      }});
      state.grok2api = r.config; toast("Grok2API 已保存"); document.getElementById("g2a-pass").value = ""; render();
    } catch (e) { toast(e.message, "error"); }
  };
  const g2aSync = document.getElementById("g2a-sync");
  if (g2aSync) g2aSync.onclick = async () => {
    try {
      const r = await api("/integrations/remote-status", { method: "POST", body: { backend: "grok2api", mode: "problems" } });
      toast("Grok2API 同步 matched=" + r.local_matched);
    } catch (e) { toast(e.message, "error"); }
  };
  const g2aTest = document.getElementById("g2a-test");
  if (g2aTest) g2aTest.onclick = async () => {
    try { const r = await api("/integrations/grok2api/test", { method: "POST", body: {} }); toast("登录成功 " + (r.token_prefix || "")); }
    catch (e) { toast(e.message, "error"); }
  };

  const selAll = document.getElementById("btn-sel-all");
  if (selAll) selAll.onclick = () => { for (const a of state.accounts) state.selectedEmails.add(a.email); render(); };
  const selNone = document.getElementById("btn-sel-none");
  if (selNone) selNone.onclick = () => { state.selectedEmails.clear(); render(); };
  const upCpa = document.getElementById("btn-upload-cpa");
  if (upCpa) upCpa.onclick = () => uploadSelected("cpa");
  const upG2a = document.getElementById("btn-upload-g2a");
  if (upG2a) upG2a.onclick = () => uploadSelected("grok2api");

  const exp = document.getElementById("btn-export-zip");
  if (exp) exp.onclick = async () => {
    const emails = [...(state.selectedEmails || [])];
    if (!emails.length) { toast("请先勾选账号", "error"); return; }
    try {
      const res = await fetch(API + "/exports/zip", {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json", Accept: "application/zip" },
        body: JSON.stringify({ emails, include_auth: true, include_sso: true }),
      });
      if (!res.ok) {
        let msg = "导出失败";
        try { const j = await res.json(); msg = (j.error && j.error.message) || msg; } catch (e) {}
        throw new Error(msg);
      }
      const blob = await res.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "rmf-export.zip";
      a.click();
      URL.revokeObjectURL(a.href);
      toast("ZIP 已下载");
    } catch (e) { toast(e.message, "error"); }
  };
  const syncBtn = document.getElementById("btn-sync-remote");
  if (syncBtn) syncBtn.onclick = async () => {
    try {
      const r = await api("/integrations/remote-status", { method: "POST", body: { backend: "auto", mode: "problems" } });
      toast("同步完成 matched=" + r.local_matched + " written=" + r.written);
      await loadAccounts(); render();
    } catch (e) { toast(e.message, "error"); }
  };

  document.querySelectorAll("[data-email-sel]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const email = cb.getAttribute("data-email-sel");
      if (cb.checked) state.selectedEmails.add(email); else state.selectedEmails.delete(email);
      render();
    });
  });
  if (typeof bindIntegrations === "function") bindIntegrations();

}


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

function openCreateModal() {
  state.createOpen = true;
  const existing = document.getElementById("create-modal");
  if (existing) existing.remove();

  const opts = state.providers
    .map((p) => `<option value="${esc(p.id)}">${esc(p.display_name || p.id)}</option>`)
    .join("");

  const backdrop = document.createElement("div");
  backdrop.className = "modal-backdrop";
  backdrop.id = "create-modal";
  backdrop.innerHTML = `
    <div class="modal">
      <h3>新建任务</h3>
      <div class="field">
        <label>Provider</label>
        <select class="select" id="c-provider">${opts || '<option value="demo">demo</option>'}</select>
      </div>
      <div class="field">
        <label>类型</label>
        <select class="select" id="c-type">
          <option value="register">register</option>
          <option value="relogin">relogin</option>
          <option value="alive">alive</option>
        </select>
      </div>
      <div class="field">
        <label>Input JSON</label>
        <textarea class="textarea" id="c-input">{
  "dry_run": true
}</textarea>
      </div>
      <div class="field">
        <label>幂等键（可选）</label>
        <input class="input" id="c-idem" placeholder="可选" />
      </div>
      <div class="modal-actions">
        <button class="btn btn-ghost" id="c-cancel">取消</button>
        <button class="btn btn-primary" id="c-submit">提交</button>
      </div>
    </div>`;
  document.body.appendChild(backdrop);

  const close = () => {
    state.createOpen = false;
    backdrop.remove();
  };
  backdrop.addEventListener("click", (e) => {
    if (e.target === backdrop) close();
  });
  document.getElementById("c-cancel").onclick = close;
  document.getElementById("c-submit").onclick = async () => {
    let input = {};
    const raw = document.getElementById("c-input").value.trim();
    try {
      input = raw ? JSON.parse(raw) : {};
    } catch {
      toast("Input JSON 无效", "error");
      return;
    }
    const body = {
      provider: document.getElementById("c-provider").value,
      type: document.getElementById("c-type").value,
      input,
    };
    const idem = document.getElementById("c-idem").value.trim();
    if (idem) body.idempotency_key = idem;
    try {
      const job = await api("/jobs", { method: "POST", body });
      toast("任务已创建 " + shortId(job.id));
      close();
      state.selectedJobId = job.id;
      await loadJobs();
      await loadJobEvents(job.id);
      render();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  // provider change → hint schema default
  const provSel = document.getElementById("c-provider");
  provSel.addEventListener("change", () => {
    const p = state.providers.find((x) => x.id === provSel.value);
    if (p?.id === "xai") {
      document.getElementById("c-input").value = '{\n  "dry_run": true\n}';
    } else if (p?.id === "demo") {
      document.getElementById("c-input").value =
        '{\n  "email_prefix": "user",\n  "delay_ms": 20\n}';
    }
  });
}

// --- Data ---

async function loadAuth() {
  state.auth = await api("/system/auth");
}

async function loadJobs() {
  const q = new URLSearchParams();
  if (state.jobStatusFilter) q.set("status", state.jobStatusFilter);
  if (state.jobProviderFilter) q.set("provider", state.jobProviderFilter);
  q.set("limit", "80");
  const qs = q.toString();
  state.jobs = await api("/jobs" + (qs ? `?${qs}` : ""));
}

async function loadJobEvents(id) {
  if (!id) {
    state.jobEvents = [];
    return;
  }
  try {
    state.jobEvents = await api(`/jobs/${id}/events`);
  } catch {
    state.jobEvents = [];
  }
}

async function loadAccounts() {
  state.accounts = await api("/accounts?limit=100");
}

async function loadIntegrations() {
  const [cpa, g2a, rb] = await Promise.all([
    api("/integrations/cpa"),
    api("/integrations/grok2api"),
    api("/integrations/remote-backend"),
  ]);
  state.cpa = cpa.config || {};
  state.grok2api = g2a.config || {};
  state.remoteBackend = rb.backend || "none";
}

async function loadSystem() {
  const [health, providers, captcha, mail, proxy] = await Promise.all([
    api("/system/health"),
    api("/providers"),
    api("/system/captcha").catch(() => ({})),
    api("/system/mail").catch(() => ({})),
    api("/system/proxy").catch(() => ({})),
  ]);
  state.health = health;
  state.providers = providers;
  state.captcha = captcha;
  state.mail = mail;
  state.proxy = proxy;
}

async function loadViewData() {
  try {
    if (state.view === "jobs") {
      await Promise.all([loadJobs(), loadProvidersSafe()]);
      if (state.selectedJobId) await loadJobEvents(state.selectedJobId);
    } else if (state.view === "accounts") {
      await loadAccounts();
    } else if (state.view === "system") {
      await loadSystem();
    }
  } catch (err) {
    if (err.status === 401) {
      state.auth = { ...(state.auth || {}), logged_in: false, auth_enabled: true };
      toast("请重新登录", "error");
    } else {
      toast(err.message || "加载失败", "error");
    }
  }
}

async function loadProvidersSafe() {
  try {
    state.providers = await api("/providers");
  } catch {
    /* ignore if unauthorized mid-flight */
  }
}

function startPoll() {
  stopPoll();
  state.pollTimer = setInterval(async () => {
    if (!state.auth?.logged_in && state.auth?.auth_enabled) return;
    if (state.view !== "jobs") return;
    try {
      await loadJobs();
      if (state.selectedJobId) await loadJobEvents(state.selectedJobId);
      // 轻量更新：仅重绘 content 代价高，直接 render
      render();
    } catch {
      /* silent poll */
    }
  }, 4000);
}

function stopPoll() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

async function boot(afterLogin = false) {
  try {
    await loadAuth();
    if (!state.auth.auth_enabled || state.auth.logged_in || afterLogin) {
      // 重新拉 auth 确认 cookie
      state.auth = await api("/system/auth");
      if (!state.auth.auth_enabled || state.auth.logged_in) {
        await loadViewData();
        startPoll();
      }
    }
  } catch (err) {
    toast(err.message || "无法连接 API", "error");
  }
  render();
}

boot();
