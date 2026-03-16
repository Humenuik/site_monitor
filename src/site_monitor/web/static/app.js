// ── State ────────────────────────────────────────────────────────

let currentDomain = null;
let catalogData = [];          // raw catalog from API
let catalogSort = { col: "url", dir: "asc" };

// ── API helpers ──────────────────────────────────────────────────

async function api(path, opts = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || err.error || "Request failed");
  }
  return res.json();
}

function toast(msg, type = "success") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3000);
}

// ── Tab navigation ───────────────────────────────────────────────

function switchTab(tab) {
  stopCountdownTimer();
  document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
  document.querySelectorAll(".section").forEach((s) => s.classList.remove("active"));
  document.querySelector(`[data-tab="${tab}"]`).classList.add("active");
  document.getElementById(`section-${tab}`).classList.add("active");

  if (tab === "domains") loadDomains();
  if (tab === "errors") loadErrors();
  if (tab === "report") loadReport();
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".tab").forEach((t) => {
    t.addEventListener("click", () => switchTab(t.dataset.tab));
  });
  document.getElementById("domain-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") addDomain();
  });
  loadDomains();
});

// ── Domains ──────────────────────────────────────────────────────

async function loadDomains() {
  const container = document.getElementById("domains-list");
  container.innerHTML = '<div class="loading"><div class="spinner"></div>Loading...</div>';

  try {
    const domains = await api("/domains");
    if (domains.length === 0) {
      container.innerHTML = `
        <div class="empty">
          <p>No domains registered yet.</p>
          <p>Add one above to get started.</p>
        </div>`;
      return;
    }

    let html = '<div class="table-wrap"><table><thead><tr>';
    html += "<th>Domain</th><th>Status</th><th>Last Crawl</th><th>Actions</th>";
    html += "</tr></thead><tbody>";

    for (const d of domains) {
      const statusBadge = d.is_active
        ? '<span class="badge badge-green">Active</span>'
        : '<span class="badge badge-muted">Inactive</span>';
      const crawl = d.last_crawl_at
        ? new Date(d.last_crawl_at).toLocaleString()
        : "Never";

      html += `<tr>
        <td>
          <a href="#" onclick="viewDomain('${d.name}'); return false;"
             style="color:var(--accent);text-decoration:none;font-weight:500;">
            ${d.name}
          </a>
        </td>
        <td>${statusBadge}</td>
        <td style="color:var(--text-muted);font-size:13px;">${crawl}</td>
        <td>
          <button class="btn btn-sm" onclick="triggerCrawl('${d.name}')">Re-crawl</button>
          <button class="btn btn-sm btn-danger" onclick="removeDomain('${d.name}')">Remove</button>
        </td>
      </tr>`;
    }
    html += "</tbody></table></div>";
    container.innerHTML = html;
  } catch (e) {
    container.innerHTML = `<div class="empty"><p>Error: ${e.message}</p></div>`;
  }
}

async function addDomain() {
  const input = document.getElementById("domain-input");
  const domain = input.value.trim();
  if (!domain) return;

  try {
    await api("/domains", {
      method: "POST",
      body: JSON.stringify({ domain }),
    });
    input.value = "";
    toast(`${domain} added — crawl started`);
    loadDomains();
  } catch (e) {
    toast(e.message, "error");
  }
}

async function removeDomain(name) {
  if (!confirm(`Remove ${name} from monitoring?`)) return;
  try {
    await api(`/domains/${encodeURIComponent(name)}`, { method: "DELETE" });
    toast(`${name} removed`);
    if (currentDomain === name) {
      currentDomain = null;
      switchTab("domains");
    } else {
      loadDomains();
    }
  } catch (e) {
    toast(e.message, "error");
  }
}

async function triggerCrawl(name) {
  try {
    await api(`/domains/${encodeURIComponent(name)}/crawl`, { method: "POST" });
    toast(`Crawl started for ${name}`);
  } catch (e) {
    toast(e.message, "error");
  }
}

// ── Domain detail view ───────────────────────────────────────────

async function viewDomain(name) {
  currentDomain = name;

  document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
  document.querySelectorAll(".section").forEach((s) => s.classList.remove("active"));
  document.querySelector('[data-tab="detail"]').classList.add("active");
  document.getElementById("section-detail").classList.add("active");

  document.getElementById("detail-domain-name").textContent = name;
  await Promise.all([loadDomainStatus(name), loadCatalogData(name)]);
}

async function loadDomainStatus(name) {
  const statsEl = document.getElementById("detail-stats");
  statsEl.innerHTML = '<div class="loading"><div class="spinner"></div></div>';

  try {
    const s = await api(`/domains/${encodeURIComponent(name)}/status`);

    // Summary stats
    let html = `
      <div class="stat">
        <div class="stat-label">Total URLs</div>
        <div class="stat-value accent">${s.url_count}</div>
      </div>
      <div class="stat">
        <div class="stat-label">Success Rate</div>
        <div class="stat-value ${s.success_rate >= 95 ? "green" : s.success_rate >= 80 ? "yellow" : "red"}">
          ${s.total_checks > 0 ? s.success_rate + "%" : "\u2014"}
        </div>
      </div>
      <div class="stat">
        <div class="stat-label">Failure Rate</div>
        <div class="stat-value ${s.failure_rate <= 1 ? "green" : s.failure_rate <= 5 ? "yellow" : "red"}">
          ${s.total_checks > 0 ? s.failure_rate + "%" : "\u2014"}
        </div>
      </div>
      <div class="stat">
        <div class="stat-label">Total Checks</div>
        <div class="stat-value">${s.total_checks.toLocaleString()}</div>
      </div>
      <div class="stat">
        <div class="stat-label">Last Crawl</div>
        <div class="stat-value" style="font-size:14px;">
          ${s.last_crawl ? new Date(s.last_crawl.started_at).toLocaleString() : "Never"}
        </div>
      </div>
      <div class="stat">
        <div class="stat-label">URLs by Type</div>
        <div style="font-size:13px;margin-top:4px;">
          ${Object.entries(s.urls_by_type)
            .map(([k, v]) => `<span class="badge badge-blue" style="margin:2px;">${k}: ${v}</span>`)
            .join("")}
        </div>
      </div>
    `;
    statsEl.innerHTML = html;

    // Tier breakdown table
    const tierEl = document.getElementById("tier-breakdown");
    if (s.tier_summary && s.tier_summary.length > 0) {
      let tierHtml = `<table>
        <thead><tr>
          <th>Tier</th>
          <th>URLs</th>
          <th>Check Frequency</th>
          <th style="text-align:right;">% of Total</th>
        </tr></thead><tbody>`;

      for (const t of s.tier_summary) {
        const pct = s.url_count > 0 ? ((t.url_count / s.url_count) * 100).toFixed(1) : 0;
        tierHtml += `<tr>
          <td>${tierLabel(t.tier)}</td>
          <td style="font-weight:600;">${t.url_count.toLocaleString()}</td>
          <td>${formatFrequencyRange(t.min_frequency, t.max_frequency)}</td>
          <td style="text-align:right;">
            <div style="display:flex;align-items:center;justify-content:flex-end;gap:8px;">
              <div class="tier-bar-bg">
                <div class="tier-bar" style="width:${pct}%;background:${tierColor(t.tier)};"></div>
              </div>
              <span style="color:var(--text-muted);font-size:12px;min-width:42px;">${pct}%</span>
            </div>
          </td>
        </tr>`;
      }

      tierHtml += "</tbody></table>";
      tierEl.innerHTML = tierHtml;
    } else {
      tierEl.innerHTML = '<div class="empty" style="padding:16px;"><p>No tier data yet.</p></div>';
    }
  } catch (e) {
    statsEl.innerHTML = `<div class="empty"><p>Error: ${e.message}</p></div>`;
  }
}

// ── Catalog: data loading, filtering, sorting ────────────────────

async function loadCatalogData(name) {
  const container = document.getElementById("catalog-table");
  container.innerHTML = '<div class="loading"><div class="spinner"></div></div>';

  try {
    catalogData = await api(`/domains/${encodeURIComponent(name)}/catalog`);
    buildStatusFilterOptions();
    renderCatalog();
  } catch (e) {
    container.innerHTML = `<div class="empty"><p>Error: ${e.message}</p></div>`;
  }
}

function buildStatusFilterOptions() {
  const el = document.getElementById("filter-status");
  // Collect unique status codes from data
  const codes = [...new Set(catalogData.map((u) => u.status_code))].sort((a, b) => {
    if (a === null) return 1;
    if (b === null) return -1;
    return a - b;
  });

  // Keep existing selections
  const prev = getSelectedStatuses();

  let html = '<option value="">All statuses</option>';
  // Group options
  const groups = { "2xx": [], "3xx": [], "4xx": [], "5xx": [], other: [] };
  for (const c of codes) {
    if (c === null) {
      groups.other.push(c);
    } else if (c >= 200 && c < 300) {
      groups["2xx"].push(c);
    } else if (c >= 300 && c < 400) {
      groups["3xx"].push(c);
    } else if (c >= 400 && c < 500) {
      groups["4xx"].push(c);
    } else if (c >= 500) {
      groups["5xx"].push(c);
    } else {
      groups.other.push(c);
    }
  }

  for (const [group, groupCodes] of Object.entries(groups)) {
    if (groupCodes.length === 0) continue;
    html += `<optgroup label="${group}">`;
    for (const c of groupCodes) {
      const label = c === null ? "No status" : c;
      const val = c === null ? "null" : c;
      const sel = prev.includes(String(val)) ? "selected" : "";
      html += `<option value="${val}" ${sel}>${label}</option>`;
    }
    html += "</optgroup>";
  }

  el.innerHTML = html;
}

function getSelectedStatuses() {
  const el = document.getElementById("filter-status");
  return [...el.selectedOptions].map((o) => o.value).filter((v) => v !== "");
}

function getFilteredSortedCatalog() {
  let data = [...catalogData];

  // Filter: type
  const types = getSelectedValues("filter-type");
  if (types.length > 0) {
    data = data.filter((u) => types.includes(u.url_type));
  }

  // Filter: tier
  const tiers = getSelectedValues("filter-tier");
  if (tiers.length > 0) {
    data = data.filter((u) => tiers.includes(String(u.priority_level)));
  }

  // Filter: status codes
  const statuses = getSelectedStatuses();
  if (statuses.length > 0) {
    data = data.filter((u) => {
      const val = u.status_code === null ? "null" : String(u.status_code);
      return statuses.includes(val);
    });
  }

  // Sort
  const { col, dir } = catalogSort;
  data.sort((a, b) => {
    let va = a[col];
    let vb = b[col];

    // Handle nulls
    if (va === null || va === undefined) va = dir === "asc" ? Infinity : -Infinity;
    if (vb === null || vb === undefined) vb = dir === "asc" ? Infinity : -Infinity;

    // String comparison
    if (typeof va === "string" && typeof vb === "string") {
      return dir === "asc" ? va.localeCompare(vb) : vb.localeCompare(va);
    }

    // Numeric comparison
    if (va < vb) return dir === "asc" ? -1 : 1;
    if (va > vb) return dir === "asc" ? 1 : -1;
    return 0;
  });

  return data;
}

function getSelectedValues(selectId) {
  const el = document.getElementById(selectId);
  return [...el.selectedOptions].map((o) => o.value).filter((v) => v !== "");
}

function sortCatalog(col) {
  if (catalogSort.col === col) {
    catalogSort.dir = catalogSort.dir === "asc" ? "desc" : "asc";
  } else {
    catalogSort.col = col;
    catalogSort.dir = "asc";
  }
  renderCatalog();
}

function sortIcon(col) {
  if (catalogSort.col !== col) return '<span class="sort-icon">&#8693;</span>';
  return catalogSort.dir === "asc"
    ? '<span class="sort-icon active">&#8593;</span>'
    : '<span class="sort-icon active">&#8595;</span>';
}

function renderCatalog() {
  const container = document.getElementById("catalog-table");
  const data = getFilteredSortedCatalog();

  if (data.length === 0) {
    container.innerHTML = '<div class="empty"><p>No URLs match filters.</p></div>';
    document.getElementById("catalog-count").textContent = "0 URLs";
    updateRecheckBar();
    return;
  }

  document.getElementById("catalog-count").textContent = `${data.length} URL${data.length !== 1 ? "s" : ""}`;

  const columns = [
    { key: "url", label: "URL" },
    { key: "url_type", label: "Type" },
    { key: "priority_level", label: "Tier" },
    { key: "status_code", label: "Status" },
    { key: "crawl_depth", label: "Depth" },
    { key: "last_checked", label: "Last Checked" },
    { key: "next_check_at", label: "Next Check" },
  ];

  let html = "<table><thead><tr>";
  html += '<th style="width:32px;"><input type="checkbox" id="select-all" onchange="toggleSelectAll(this)"></th>';
  for (const c of columns) {
    html += `<th class="sortable" onclick="sortCatalog('${c.key}')">${c.label} ${sortIcon(c.key)}</th>`;
  }
  html += "</tr></thead><tbody>";

  for (const u of data) {
    html += `<tr>
      <td><input type="checkbox" class="url-checkbox" value="${u.id}" onchange="updateRecheckBar()"></td>
      <td class="url-text" style="max-width:400px;">${escapeHtml(u.url)}</td>
      <td><span class="badge badge-blue">${u.url_type}</span></td>
      <td>${tierLabel(u.priority_level)}</td>
      <td>${statusCodeBadge(u.status_code)}</td>
      <td style="color:var(--text-muted);">${u.crawl_depth}</td>
      <td style="color:var(--text-muted);font-size:12px;">
        ${u.last_checked ? new Date(u.last_checked).toLocaleString() : "\u2014"}
      </td>
      <td class="countdown-cell" data-next="${u.next_check_at || ""}">
        ${u.next_check_at ? formatCountdown(u.next_check_at) : "\u2014"}
      </td>
    </tr>`;
  }
  html += "</tbody></table>";
  container.innerHTML = html;
  updateRecheckBar();
  startCountdownTimer();
}

// ── Selection & recheck ──────────────────────────────────────────

function toggleSelectAll(master) {
  document.querySelectorAll(".url-checkbox").forEach((cb) => {
    cb.checked = master.checked;
  });
  updateRecheckBar();
}

function getSelectedIds() {
  return [...document.querySelectorAll(".url-checkbox:checked")].map((cb) => cb.value);
}

function updateRecheckBar() {
  if (recheckActive) return;  // Don't overwrite progress bar

  const bar = document.getElementById("recheck-bar");
  const total = document.querySelectorAll(".url-checkbox").length;

  if (total === 0) {
    bar.style.display = "none";
    return;
  }

  const count = document.querySelectorAll(".url-checkbox:checked").length;
  bar.style.display = "flex";
  bar.innerHTML = `
    <span id="recheck-count" style="font-size:13px;font-weight:500;"></span>
    <div style="display:flex;gap:6px;">
      <button class="btn btn-sm btn-primary" onclick="recheckSelected()">Recheck selected</button>
      <button class="btn btn-sm" onclick="recheckFiltered()">Recheck all visible</button>
      <button class="btn btn-sm" onclick="recheckAll()">Recheck entire domain</button>
    </div>
  `;
  const countEl = document.getElementById("recheck-count");
  if (countEl) {
    countEl.textContent = count > 0 ? `${count} of ${total} selected` : `${total} URLs visible`;
  }
}

async function recheckSelected() {
  const ids = getSelectedIds();
  if (ids.length === 0) {
    toast("Select URLs to recheck", "error");
    return;
  }
  await doRecheck({ url_ids: ids });
}

async function recheckFiltered() {
  // Use current filter state
  const types = getSelectedValues("filter-type");
  const tiers = getSelectedValues("filter-tier");

  const body = {};
  if (types.length === 1) body.url_type = types[0];
  if (tiers.length === 1) body.tier = parseInt(tiers[0]);

  // If multiple filters or no filters match a single API param, send IDs
  if (types.length > 1 || tiers.length > 1 || getSelectedStatuses().length > 0) {
    const filtered = getFilteredSortedCatalog();
    body.url_ids = filtered.map((u) => u.id);
  }

  if (!body.url_type && !body.tier && !body.url_ids) {
    body.all = true;
  }

  await doRecheck(body);
}

async function recheckAll() {
  if (!confirm("Recheck all URLs for this domain? This may take a while.")) return;
  await doRecheck({ all: true });
}

async function doRecheck(body) {
  if (!currentDomain) return;
  try {
    const res = await api(`/domains/${encodeURIComponent(currentDomain)}/recheck`, {
      method: "POST",
      body: JSON.stringify(body),
    });

    // Uncheck all
    document.querySelectorAll(".url-checkbox").forEach((cb) => (cb.checked = false));
    const selectAll = document.getElementById("select-all");
    if (selectAll) selectAll.checked = false;
    updateRecheckBar();

    // Show progress bar and start polling
    showRecheckProgress(res.job_id, res.urls_queued);
  } catch (e) {
    toast(e.message, "error");
  }
}

let recheckPollTimer = null;
let recheckActive = false;

function showRecheckProgress(jobId, total) {
  recheckActive = true;
  const bar = document.getElementById("recheck-bar");
  bar.style.display = "flex";
  bar.innerHTML = `
    <div style="flex:1;">
      <div style="display:flex;justify-content:space-between;margin-bottom:6px;">
        <span id="progress-label" style="font-size:13px;font-weight:500;">Checking 0 of ${total}...</span>
        <span id="progress-stats" style="font-size:12px;color:var(--text-muted);"></span>
      </div>
      <div class="progress-track">
        <div id="progress-fill" class="progress-fill" style="width:0%"></div>
      </div>
      <div id="progress-url" style="font-size:11px;color:var(--text-muted);margin-top:4px;font-family:var(--mono);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"></div>
    </div>
  `;

  pollRecheckProgress(jobId, total);
}

function pollRecheckProgress(jobId, total) {
  if (recheckPollTimer) clearInterval(recheckPollTimer);

  recheckPollTimer = setInterval(async () => {
    try {
      const p = await api(`/recheck/${jobId}`);
      const pct = total > 0 ? Math.round((p.completed / total) * 100) : 0;

      const fill = document.getElementById("progress-fill");
      const label = document.getElementById("progress-label");
      const stats = document.getElementById("progress-stats");
      const urlEl = document.getElementById("progress-url");

      if (fill) fill.style.width = `${pct}%`;
      if (label) label.textContent = `Checking ${p.completed} of ${total}...`;
      if (stats) stats.textContent = `${p.succeeded} OK \u00B7 ${p.failed} failed`;
      if (urlEl) urlEl.textContent = p.current_url || "";

      if (p.status === "completed" || p.status === "failed") {
        clearInterval(recheckPollTimer);
        recheckPollTimer = null;

        if (fill) {
          fill.style.width = "100%";
          fill.classList.add(p.failed > 0 ? "progress-warn" : "progress-done");
        }
        if (label) {
          label.textContent = p.status === "completed"
            ? `Recheck complete: ${p.succeeded} OK, ${p.failed} failed`
            : "Recheck failed";
        }
        if (urlEl) urlEl.textContent = "";

        // Restore normal recheck bar after 5s, then refresh catalog
        setTimeout(() => {
          recheckActive = false;
          if (currentDomain) {
            loadCatalogData(currentDomain);
          }
        }, 3000);
      }
    } catch {
      clearInterval(recheckPollTimer);
      recheckPollTimer = null;
      recheckActive = false;
    }
  }, 500);
}

function filterCatalog() {
  renderCatalog();
}

function clearFilters() {
  document.getElementById("filter-type").selectedIndex = -1;
  document.getElementById("filter-tier").selectedIndex = -1;
  document.getElementById("filter-status").selectedIndex = -1;
  catalogSort = { col: "url", dir: "asc" };
  renderCatalog();
}

// ── Errors ───────────────────────────────────────────────────────

async function loadErrors() {
  const container = document.getElementById("errors-content");
  container.innerHTML = '<div class="loading"><div class="spinner"></div>Loading...</div>';

  try {
    const data = await api("/errors");

    let html = "";

    // Open errors
    html += '<div class="card"><div class="card-header"><h2>Open Errors</h2>';
    html += `<span class="badge ${data.open.length > 0 ? "badge-red" : "badge-green"}">`;
    html += `${data.open.length}</span></div>`;

    if (data.open.length > 0) {
      html += "<table><thead><tr>";
      html += "<th>URL</th><th>Status</th><th>Failures</th><th>Since</th><th>Today</th>";
      html += "</tr></thead><tbody>";
      for (const e of data.open) {
        html += `<tr>
          <td class="url-text">${escapeHtml(e.url)}</td>
          <td>${statusCodeBadge(e.status_code)}</td>
          <td style="font-weight:600;color:var(--red);">${e.consecutive_failures}</td>
          <td style="color:var(--text-muted);font-size:12px;">${new Date(e.since).toLocaleString()}</td>
          <td>${e.occurrence_today > 1 ? `<span class="badge badge-yellow">${e.occurrence_today}x</span>` : "1x"}</td>
        </tr>`;
      }
      html += "</tbody></table>";
    } else {
      html += '<div class="empty" style="padding:24px;"><p>No open errors.</p></div>';
    }
    html += "</div>";

    // Resolved today
    html += '<div class="card"><div class="card-header"><h2>Resolved Today</h2>';
    html += `<span class="badge badge-green">${data.resolved_today.length}</span></div>`;

    if (data.resolved_today.length > 0) {
      html += "<table><thead><tr>";
      html += "<th>URL</th><th>Status</th><th>Total Failures</th><th>Resolved At</th>";
      html += "</tr></thead><tbody>";
      for (const e of data.resolved_today) {
        html += `<tr>
          <td class="url-text">${escapeHtml(e.url)}</td>
          <td>${statusCodeBadge(e.status_code)}</td>
          <td>${e.total_failures}</td>
          <td style="color:var(--text-muted);font-size:12px;">${new Date(e.resolved_at).toLocaleString()}</td>
        </tr>`;
      }
      html += "</tbody></table>";
    } else {
      html += '<div class="empty" style="padding:24px;"><p>No errors resolved today.</p></div>';
    }
    html += "</div>";

    // High error URLs
    if (data.high_error_urls.length > 0) {
      html += '<div class="card"><div class="card-header"><h2>Frequently Failing URLs</h2></div>';
      html += "<table><thead><tr>";
      html += "<th>URL</th><th>Total Events</th><th>Open</th><th>First Error</th><th>Last Error</th>";
      html += "</tr></thead><tbody>";
      for (const u of data.high_error_urls) {
        html += `<tr>
          <td class="url-text">${escapeHtml(u.url)}</td>
          <td style="font-weight:600;">${u.total_events}</td>
          <td>${u.open_events > 0 ? `<span class="badge badge-red">${u.open_events}</span>` : "0"}</td>
          <td style="color:var(--text-muted);font-size:12px;">${new Date(u.first_error).toLocaleString()}</td>
          <td style="color:var(--text-muted);font-size:12px;">${new Date(u.last_error).toLocaleString()}</td>
        </tr>`;
      }
      html += "</tbody></table></div>";
    }

    container.innerHTML = html;
  } catch (e) {
    container.innerHTML = `<div class="empty"><p>Error: ${e.message}</p></div>`;
  }
}

// ── Report ───────────────────────────────────────────────────────

async function loadReport() {
  const container = document.getElementById("report-content");
  container.innerHTML = '<div class="loading"><div class="spinner"></div>Loading...</div>';

  try {
    const report = await api("/report");
    const s = report.summary;

    let html = `
      <div class="stats">
        <div class="stat">
          <div class="stat-label">Domains</div>
          <div class="stat-value accent">${s.total_domains}</div>
        </div>
        <div class="stat">
          <div class="stat-label">URLs Monitored</div>
          <div class="stat-value">${s.total_urls_monitored.toLocaleString()}</div>
        </div>
        <div class="stat">
          <div class="stat-label">Open Errors</div>
          <div class="stat-value ${s.total_open_errors > 0 ? "red" : "green"}">${s.total_open_errors}</div>
        </div>
        <div class="stat">
          <div class="stat-label">Resolved Today</div>
          <div class="stat-value green">${s.total_resolved_today}</div>
        </div>
      </div>
    `;

    for (const d of report.domains) {
      html += `<div class="card"><div class="card-header">
        <h2>${escapeHtml(d.domain)}</h2>
        <div>
          <span class="badge badge-blue">${d.urls_monitored} URLs</span>
          ${d.open_errors.length > 0
            ? `<span class="badge badge-red">${d.open_errors.length} errors</span>`
            : '<span class="badge badge-green">healthy</span>'}
        </div>
      </div>`;

      html += `<div style="display:flex;gap:16px;flex-wrap:wrap;margin-bottom:12px;">
        <div style="font-size:13px;color:var(--text-muted);">
          Success: <strong style="color:var(--green);">${d.success_rate}%</strong>
        </div>
        <div style="font-size:13px;color:var(--text-muted);">
          Checks: <strong>${d.total_checks.toLocaleString()}</strong>
        </div>
        <div style="font-size:13px;color:var(--text-muted);">
          ${Object.entries(d.urls_by_type)
            .map(([k, v]) => `${k}: ${v}`)
            .join(" \u00B7 ")}
        </div>
      </div>`;

      if (d.open_errors.length > 0) {
        html += '<div style="margin-top:8px;"><strong style="font-size:13px;color:var(--red);">Open errors:</strong>';
        html += '<div style="margin-top:4px;">';
        for (const e of d.open_errors) {
          html += `<div style="font-size:12px;font-family:var(--mono);color:var(--text-muted);padding:2px 0;">
            ${statusCodeBadge(e.status_code)} ${escapeHtml(e.url)}
            <span style="color:var(--red);"> (${e.consecutive_failures} failures)</span>
          </div>`;
        }
        html += "</div></div>";
      }

      html += "</div>";
    }

    container.innerHTML = html;
  } catch (e) {
    container.innerHTML = `<div class="empty"><p>Error: ${e.message}</p></div>`;
  }
}

// ── Helpers ──────────────────────────────────────────────────────

function statusCodeBadge(code) {
  if (code === null || code === undefined) return '<span class="badge badge-muted">\u2014</span>';
  if (code >= 200 && code < 300) return `<span class="badge badge-green">${code}</span>`;
  if (code >= 300 && code < 400) return `<span class="badge badge-yellow">${code}</span>`;
  return `<span class="badge badge-red">${code}</span>`;
}

function tierLabel(tier) {
  const labels = {
    1: ["Critical", "badge-red"],
    2: ["Important", "badge-yellow"],
    3: ["Low", "badge-blue"],
    4: ["Rarely", "badge-muted"],
  };
  const [label, cls] = labels[tier] || ["Unknown", "badge-muted"];
  return `<span class="badge ${cls}">T${tier} ${label}</span>`;
}

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

function formatFrequency(seconds) {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  if (seconds < 86400) {
    const h = seconds / 3600;
    return h === Math.floor(h) ? `${h}h` : `${h.toFixed(1)}h`;
  }
  const d = seconds / 86400;
  return d === Math.floor(d) ? `${d}d` : `${d.toFixed(1)}d`;
}

function formatFrequencyRange(min, max) {
  if (min === max) return `Every ${formatFrequency(min)}`;
  return `${formatFrequency(min)} \u2013 ${formatFrequency(max)}`;
}

function tierColor(tier) {
  const colors = { 1: "var(--red)", 2: "var(--yellow)", 3: "var(--accent)", 4: "var(--text-muted)" };
  return colors[tier] || "var(--text-muted)";
}

// ── Countdown timer ──────────────────────────────────────────────

let countdownTimer = null;

function formatCountdown(isoString) {
  if (!isoString) return "\u2014";
  const target = new Date(isoString).getTime();
  const now = Date.now();
  const diff = target - now;

  if (diff <= 0) return '<span class="badge badge-green">Due now</span>';

  const totalSec = Math.floor(diff / 1000);
  const hours = Math.floor(totalSec / 3600);
  const minutes = Math.floor((totalSec % 3600) / 60);
  const seconds = totalSec % 60;

  const pad = (n) => String(n).padStart(2, "0");

  if (hours > 24) {
    const days = Math.floor(hours / 24);
    const remHours = hours % 24;
    return `<span class="countdown">${days}d ${pad(remHours)}h</span>`;
  }
  if (hours > 0) {
    return `<span class="countdown">${hours}h ${pad(minutes)}m</span>`;
  }
  if (minutes > 0) {
    return `<span class="countdown">${pad(minutes)}m ${pad(seconds)}s</span>`;
  }
  return `<span class="countdown countdown-soon">${seconds}s</span>`;
}

function startCountdownTimer() {
  stopCountdownTimer();
  countdownTimer = setInterval(() => {
    document.querySelectorAll(".countdown-cell").forEach((cell) => {
      const next = cell.dataset.next;
      if (next) {
        cell.innerHTML = formatCountdown(next);
      }
    });
  }, 1000);
}

function stopCountdownTimer() {
  if (countdownTimer) {
    clearInterval(countdownTimer);
    countdownTimer = null;
  }
}
