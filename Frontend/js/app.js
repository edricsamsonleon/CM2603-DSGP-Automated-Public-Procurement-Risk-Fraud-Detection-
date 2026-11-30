/**
 * Shared UI Controller across all 4 HTML pages
 * Handles: Light/Dark Mode, Reference Scraper Trigger, Dual-Mode Right Sidebar
 * (Mode 1: OKF & RAG Audit Assistant + Export Audit PDF | Mode 2: CPV Document Categories)
 */

const AppState = {
  contracts: [...window.SEED_CONTRACTS],
  selectedContract: window.SEED_CONTRACTS[0],
  activeCpvFilter: "ALL",
  chatHistory: []
};

document.addEventListener("DOMContentLoaded", async () => {
  initTheme();
  injectSharedChrome();
  bindTopbarActions();
  renderRightSidebar();
  initPageSpecificLogic();
});

/* 1. LIGHT / DARK MODE ENGINE */
function initTheme() {
  const savedTheme = localStorage.getItem("promise_audit_theme") || "light";
  document.documentElement.setAttribute("data-theme", savedTheme);
}

function toggleTheme() {
  const current = document.documentElement.getAttribute("data-theme");
  const next = current === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("promise_audit_theme", next);
  const btn = document.getElementById("themeToggleBtn");
  if (btn) btn.textContent = next === "dark" ? "☀️ Light Mode" : "🌙 Dark Mode";
}

/* 2. SHARED TOPBAR, LEFT NAVIGATION & DUAL-MODE RIGHT SIDEBAR */
function injectSharedChrome() {
  const currentPage = window.location.pathname.split("/").pop() || "index.html";
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";

  const topbarEl = document.getElementById("sharedTopbar");
  if (topbarEl) {
    topbarEl.innerHTML = `
      <div class="brand-group">
        <div class="brand-logo">PL</div>
        <div>
          <div class="brand-title">PROMISE.LK // Audit Intelligence</div>
          <div class="brand-subtitle">
            <span class="status-dot"></span>
            <span>OCDS 1.1 Data Lake • 675 Indexed Contracts</span>
          </div>
        </div>
      </div>

      <div class="topbar-actions">
        <div class="ref-scraper-box" title="Trigger Playwright Scraper & OCDS Normalizer">
          <span style="font-size:12px;">🔍</span>
          <input type="text" id="refInput" placeholder="Enter Ref Code (e.g. DHS/P/2026/99)" />
          <button class="btn btn-primary" id="scrapeTriggerBtn">Scrape & Analyze</button>
        </div>
        <button class="btn" id="themeToggleBtn">${isDark ? "☀️ Light Mode" : "🌙 Dark Mode"}</button>
      </div>
    `;
  }

  const leftSidebarEl = document.getElementById("sharedLeftSidebar");
  if (leftSidebarEl) {
    leftSidebarEl.innerHTML = `
      <div>
        <div class="nav-section-label">4-Tier Architecture</div>
        <ul class="nav-list">
          <li>
            <a href="index.html" class="nav-link ${currentPage === "index.html" ? "active" : ""}">
              <span>🛡️ Audit & Risk Queue</span>
              <span class="tier-badge">T3</span>
            </a>
          </li>
          <li>
            <a href="pipeline.html" class="nav-link ${currentPage === "pipeline.html" ? "active" : ""}">
              <span>🗄️ Data Lake & Scraper</span>
              <span class="tier-badge">T1</span>
            </a>
          </li>
          <li>
            <a href="engines.html" class="nav-link ${currentPage === "engines.html" ? "active" : ""}">
              <span>⚙️ Rules & ML Engines</span>
              <span class="tier-badge">T2</span>
            </a>
          </li>
          <li>
            <a href="okf-reports.html" class="nav-link ${currentPage === "okf-reports.html" ? "active" : ""}">
              <span>🧠 OKF & Audit Reports</span>
              <span class="tier-badge">T4</span>
            </a>
          </li>
        </ul>
      </div>

      <div class="supabase-status-card">
        <strong>Supabase Backend Bridge</strong>
        <div style="color: var(--text-muted); margin-bottom: 6px;">
          PostgreSQL (OCDS) + <code>pgvector</code> (OKF Triples)
        </div>
        <span class="badge ${SupabaseBridge.isConfigured() ? "badge-low" : "badge-med"}">
          ${SupabaseBridge.isConfigured() ? "● Connected" : "● Ready (Seed Mode)"}
        </span>
      </div>
    `;
  }

  const rightSidebarEl = document.getElementById("sharedRightSidebar");
  if (rightSidebarEl) {
    rightSidebarEl.innerHTML = `
      <!-- Dual-Mode Switcher: OKF Assistant vs CPV Document Categories -->
      <div class="right-mode-tabs">
        <button class="mode-tab-btn active" data-target="modeOkfAssistant">🧠 OKF Audit Assistant</button>
        <button class="mode-tab-btn" data-target="modeCpvExplorer">📂 CPV Categories (675)</button>
      </div>

      <!-- MODE 1: OKF & RAG AUDIT ASSISTANT + LOWER-RIGHT EXPORT PDF -->
      <div id="modeOkfAssistant" class="right-panel-view active">
        <div class="assistant-context-banner" id="assistantContextBanner"></div>
        <div class="chat-stream" id="chatStream"></div>

        <div class="prompt-chips">
          <button class="chip-btn" data-prompt="Why was this contract flagged as an anomaly?">Why flagged?</button>
          <button class="chip-btn" data-prompt="Show OKF knowledge triples & vendor links.">OKF Triples</button>
          <button class="chip-btn" data-prompt="Compare against 20-year CPI price baseline.">CPI Price Check</button>
        </div>

        <div class="chat-composer-footer">
          <div class="chat-input-row">
            <input type="text" id="okfChatInput" placeholder="Ask OKF Assistant about this audit..." />
            <button class="btn btn-primary" id="okfSendBtn">Ask</button>
          </div>
          <div class="export-pdf-bar">
            <span>Export full AI-analyzed audit review:</span>
            <button class="btn btn-primary" id="exportAuditPdfBtn">📄 Export Audit PDF</button>
          </div>
        </div>
      </div>

      <!-- MODE 2: CPV CODE DOCUMENT CATEGORIZATION EXPLORER -->
      <div id="modeCpvExplorer" class="right-panel-view">
        <div class="cpv-explorer-body" id="cpvExplorerBody"></div>
      </div>
    `;
  }
}

/* 3. BIND TOPBAR & RIGHT SIDEBAR EVENTS */
function bindTopbarActions() {
  const themeBtn = document.getElementById("themeToggleBtn");
  if (themeBtn) themeBtn.addEventListener("click", toggleTheme);

  const scrapeBtn = document.getElementById("scrapeTriggerBtn");
  if (scrapeBtn) {
    scrapeBtn.addEventListener("click", () => {
      const refVal = document.getElementById("refInput").value.trim();
      if (!refVal) {
        alert("Enter a Sri Lankan Procurement Reference Number (e.g., DHS/P/2026/99).");
        return;
      }
      simulateReferenceScrape(refVal);
    });
  }

  // Right Sidebar Mode Tabs
  document.querySelectorAll(".mode-tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".mode-tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".right-panel-view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(btn.dataset.target).classList.add("active");
    });
  });

  // OKF Chat Send & Quick Chips
  const sendBtn = document.getElementById("okfSendBtn");
  const chatInput = document.getElementById("okfChatInput");
  if (sendBtn && chatInput) {
    sendBtn.addEventListener("click", () => handleUserQuery(chatInput.value));
    chatInput.addEventListener("keypress", (e) => {
      if (e.key === "Enter") handleUserQuery(chatInput.value);
    });
  }

  document.querySelectorAll(".chip-btn").forEach((chip) => {
    chip.addEventListener("click", () => handleUserQuery(chip.dataset.prompt));
  });

  // Export Audit PDF (Lower Right Corner beside Text Box)
  const exportBtn = document.getElementById("exportAuditPdfBtn");
  if (exportBtn) {
    exportBtn.addEventListener("click", exportAiAuditReviewPdf);
  }
}

/* 4. RENDER RIGHT SIDEBAR CONTENT */
function renderRightSidebar() {
  updateAssistantContext(AppState.selectedContract);
  renderCpvCategories();
}

function updateAssistantContext(contract) {
  AppState.selectedContract = contract;
  const banner = document.getElementById("assistantContextBanner");
  const stream = document.getElementById("chatStream");
  if (!banner || !stream) return;

  banner.innerHTML = `
    <strong>Active Context:</strong> <span class="mono">${contract.refNo}</span><br/>
    <span style="color: var(--text-muted);">${contract.entity} • Risk Score: <b>${contract.riskScore}</b> (${contract.riskLevel})</span>
  `;

  AppState.chatHistory = [
    {
      role: "ai",
      text: `Loaded OKF graph & OCDS 1.1 record for <b>${contract.refNo}</b> (${contract.cpvLabel}).<br/><br/><b>Primary Triggers:</b><br/>• ${contract.cardinalFlags.join("<br/>• ")}`
    }
  ];
  renderChatStream();
}

function renderChatStream() {
  const stream = document.getElementById("chatStream");
  if (!stream) return;
  stream.innerHTML = AppState.chatHistory
    .map((m) => `<div class="chat-msg ${m.role}">${m.text}</div>`)
    .join("");
  stream.scrollTop = stream.scrollHeight;
}

async function handleUserQuery(rawText) {
  const text = rawText.trim();
  if (!text) return;

  const input = document.getElementById("okfChatInput");
  if (input) input.value = "";

  AppState.chatHistory.push({ role: "user", text });
  renderChatStream();

  const c = AppState.selectedContract;
  const pgResult = await SupabaseBridge.queryPgVectorOKF(text, c.ocid);

  let reply = "";
  if (pgResult && pgResult.length) {
    reply = pgResult.map((r) => `• ${r.triple_statement}`).join("<br/>");
  } else if (text.toLowerCase().includes("triple") || text.toLowerCase().includes("okf")) {
    reply = `<b>Open Knowledge Format (OKF) Semantic Triples:</b><br/><code style="font-size:11px;">${c.okfTriples.join("<br/>")}</code>`;
  } else if (text.toLowerCase().includes("cpi") || text.toLowerCase().includes("price")) {
    const diff = (((c.awardAmountLkr - c.cpiBaselineLkr) / c.cpiBaselineLkr) * 100).toFixed(1);
    reply = `<b>20-Year CPI Price Verification:</b><br/>• Awarded Value: <b>LKR ${c.awardAmountLkr.toLocaleString()}</b><br/>• CPI-Adjusted Market Baseline: <b>LKR ${c.cpiBaselineLkr.toLocaleString()}</b><br/>• Variance: <b>${diff > 0 ? "+" + diff : diff}%</b> within CPV cohort <span class="mono">${c.cpv}</span>.`;
  } else {
    reply = `<b>OKF Grounded Analysis (${c.refNo}):</b><br/>Clustered inside CPV <b>${c.cpv}</b> (${c.cpvLabel}), Isolation Forest scored this tender at <b>${c.riskScore}</b> due to ${c.bidderCount} bidder(s) over a ${c.bidWindowDays}-day window.<br/><br/><b>Evidence Citations:</b><br/>• ${c.cardinalFlags.join("<br/>• ")}`;
  }

  AppState.chatHistory.push({ role: "ai", text: reply });
  renderChatStream();
}

function renderCpvCategories() {
  const container = document.getElementById("cpvExplorerBody");
  if (!container) return;

  const totalDocs = window.CPV_CATEGORIES.reduce((acc, item) => acc + item.docCount, 0);

  container.innerHTML = `
    <div class="cpv-summary-strip">
      <span><strong>Total Scraped Files:</strong> ${totalDocs} PDFs/JSONs</span>
      <span><strong>Cohorts:</strong> ${window.CPV_CATEGORIES.length} CPVs</span>
    </div>
    <p style="font-size:11.5px; color:var(--text-muted);">
      Contracts are clustered by Common Procurement Vocabulary (CPV) before Isolation Forest training. Click a cohort to filter the Audit Queue:
    </p>
    ${window.CPV_CATEGORIES.map((cat) => {
      const pct = Math.round((cat.docCount / totalDocs) * 100);
      return `
        <div class="cpv-card" onclick="filterByCpvFromSidebar('${cat.cpv}')">
          <div class="cpv-card-top">
            <span class="cpv-code-tag mono">${cat.cpv}</span>
            <span class="cpv-doc-count">${cat.docCount} Docs (${pct}%)</span>
          </div>
          <div style="font-size:12.5px; font-weight:600; margin-bottom:3px;">${cat.category}</div>
          <div style="font-size:11px; color:var(--text-muted); display:flex; justify-content:space-between;">
            <span>Synthetic Aug: +${cat.syntheticCount}</span>
            <span style="color:var(--risk-high-text); font-weight:600;">${cat.flaggedCount} Flagged</span>
          </div>
          <div class="cpv-progress-track">
            <div class="cpv-progress-fill" style="width:${pct}%"></div>
          </div>
        </div>
      `;
    }).join("")}
  `;
}

function filterByCpvFromSidebar(cpvCode) {
  const cpvDropdown = document.getElementById("cpvFilterSelect");
  if (cpvDropdown) {
    cpvDropdown.value = cpvCode;
    cpvDropdown.dispatchEvent(new Event("change"));
  } else {
    window.location.href = `index.html?cpv=${encodeURIComponent(cpvCode)}`;
  }
}

/* 5. EXPORT AI-ANALYZED AUDIT REVIEW TO PRINTABLE PDF */
function exportAiAuditReviewPdf() {
  const c = AppState.selectedContract;
  const win = window.open("", "_blank", "width=850,height=900");
  const transcriptHtml = AppState.chatHistory
    .map(
      (m) => `
      <div style="margin-bottom:12px; padding:10px; border-left:3px solid ${
        m.role === "ai" ? "#1d4ed8" : "#0a2540"
      }; background:#f8fafc;">
        <strong>${m.role === "ai" ? "OKF & RAG Audit Intelligence" : "Auditor Query"}:</strong>
        <div style="margin-top:4px; font-size:13px;">${m.text}</div>
      </div>`
    )
    .join("");

  win.document.write(`
    <html>
      <head>
        <title>Audit Brief - ${c.refNo}</title>
        <style>
          body { font-family: Arial, sans-serif; padding: 32px; color: #0a2540; line-height: 1.5; }
          h1 { font-size: 20px; border-bottom: 2px solid #0a2540; padding-bottom: 8px; }
          .meta { background: #f1f5f9; padding: 14px; border-radius: 6px; margin-bottom: 20px; font-size: 13px; }
          h2 { font-size: 15px; margin-top: 20px; color: #1d4ed8; }
        </style>
      </head>
      <body>
        <h1>PROMISE.LK // Preliminary Forensic Procurement Audit Brief</h1>
        <div class="meta">
          <strong>Reference Number:</strong> ${c.refNo} (${c.ocid})<br/>
          <strong>Procuring Entity:</strong> ${c.entity}<br/>
          <strong>Awarded Supplier:</strong> ${c.supplier}<br/>
          <strong>CPV Classification:</strong> ${c.cpv} — ${c.cpvLabel}<br/>
          <strong>Awarded Value vs CPI Baseline:</strong> LKR ${c.awardAmountLkr.toLocaleString()} vs LKR ${c.cpiBaselineLkr.toLocaleString()}<br/>
          <strong>Composite Risk Score:</strong> ${c.riskScore} (${c.riskLevel})
        </div>
        <h2>1. Deterministic Cardinal Rule & Anomaly Flags</h2>
        <ul>${c.cardinalFlags.map((f) => `<li>${f}</li>`).join("")}</ul>
        <h2>2. Open Knowledge Format (OKF) Semantic Triples</h2>
        <pre style="background:#f8fafc; padding:10px; border:1px solid #cbd5e1;">${c.okfTriples.join("\n")}</pre>
        <h2>3. AI-Summarized & Interactive Audit Q&A Log</h2>
        ${transcriptHtml}
        <script>window.onload = function() { window.print(); };</script>
      </body>
    </html>
  `);
  win.document.close();
}

/* 6. SIMULATE ON-DEMAND REFERENCE SCRAPER */
function simulateReferenceScrape(refNo) {
  const newRecord = {
    ocid: `ocds-lk-2026-LIVE-${Math.floor(100 + Math.random() * 900)}`,
    refNo: refNo.toUpperCase(),
    title: "Live Scraped Tender Schedule (promise.lk / EPMS)",
    entity: "Ceylon Electricity Board (CEB)",
    cpv: "09000000-3",
    cpvLabel: "Petroleum, Fuel & Energy Supplies",
    supplier: "Lanka Grid Engineering (Pvt) Ltd",
    awardAmountLkr: 112500000,
    cpiBaselineLkr: 79000000,
    bidWindowDays: 6,
    bidderCount: 1,
    riskScore: 0.88,
    riskLevel: "HIGH",
    cardinalFlags: [
      "SL-R01: Abbreviated Bidding Window (6 days < 14-day NPA minimum)",
      "SL-R04: +42.4% Deviation Over CPI Energy Supply Baseline"
    ],
    okfTriples: [
      `(Contract:${refNo.toUpperCase()}) -[scrapedLiveFrom]-> (Source:promise.lk)`,
      `(Contract:${refNo.toUpperCase()}) -[normalizedTo]-> (Schema:OCDS_1.1)`
    ],
    ocdsJson: {
      ocid: `ocds-lk-2026-LIVE`,
      tender: { id: refNo.toUpperCase(), numberOfTenderers: 1, tenderPeriod: { durationInDays: 6 } },
      awards: [{ value: { amount: 112500000, currency: "LKR" } }]
    }
  };

  AppState.contracts.unshift(newRecord);
  updateAssistantContext(newRecord);
  if (typeof renderContractsTable === "function") {
    renderContractsTable();
  }
  alert(`Scraped, cleaned, and normalized ${refNo.toUpperCase()} into OCDS 1.1 JSON.`);
}

/* 7. PAGE-SPECIFIC INITIALIZER */
function initPageSpecificLogic() {
  if (typeof renderContractsTable === "function") {
    const params = new URLSearchParams(window.location.search);
    const cpvParam = params.get("cpv");
    const cpvSelect = document.getElementById("cpvFilterSelect");
    if (cpvParam && cpvSelect) cpvSelect.value = cpvParam;
    renderContractsTable();
  }
}s