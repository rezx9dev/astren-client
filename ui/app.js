/* ==========================================================================
   Astren Client v1.0 — Frontend Controller
   ========================================================================== */

const state = {
  appName: "Astren Client",
  appVersion: "1.0.0",
  instancesMeta: [],
  consoleAutoScroll: true,
  pwStep: 1,
  pwLoader: "fabric",
  homeSkinYaw: -0.35,
  studioSkinYaw: -0.35,
  editProfileId: null,
  homeSkinBack: false,
  serverPings: {},
  serversAutoPinged: false,
  downloadsState: { active: [], history: [], active_count: 0, total_speed_bps: 0, default_workers: 8, engine: 'python_turbo', rust_available: false },
  activeDownloadId: '',
  modsFilter: 'all',
  modUpdates: {},
  partnerServers: [],
  featuredServers: [],
  serverCategory: "all",
  consoleLogs: [],
  consoleLevelFilter: "all",
  activeCrashAction: null,
  platform: null,
  hardware: null,
  config: null,
  translations: { en: {}, ar: {} },
  accentColors: {},
  fpsBoostSuite: [],
  systemRamMb: 8192,
  versions: [],
  installedVersions: [],
  versionFilter: "all",
  versionEra: "all",
  versionLimit: 60,
  modpackSource: "modrinth",
  modpackOffset: 0,
  modpacks: [],
  javaCatalog: [],
  skinsState: { active_skin_id: "", skins: [], addons: [] },
  skinBackView: false,
  instanceMods: [],
  currentTab: "play",
  gameRunning: false,
  launching: false,
};

const api = () => window.pywebview && window.pywebview.api;

function $(id) {
  return document.getElementById(id);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function t(key, fallback = "") {
  const lang = state.config?.language || "en";
  const dict = state.translations?.[lang] || state.translations?.en || {};
  return dict[key] || state.translations?.en?.[key] || fallback || key;
}

async function copyTextToClipboard(text) {
  const val = String(text ?? "");
  if (!val) return false;
  try {
    if (api()?.copy_to_clipboard) {
      const res = await api().copy_to_clipboard(val);
      if (res && res.ok) return true;
    }
  } catch (_) {}
  try {
    const ta = document.createElement("textarea");
    ta.value = val;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    if (ok) return true;
  } catch (_) {}
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(val);
      return true;
    }
  } catch (_) {}
  return false;
}

function showToast(message, type = "info") {
  const msg = String(message ?? "");
  if (type === "error") {
    appendConsole(msg, "error");
  }
  const stack = $("toast-stack");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  const isErrorOrWarn = type === "error" || type === "warn";

  const span = document.createElement("span");
  span.className = "toast-msg";
  span.textContent = msg;
  el.appendChild(span);

  if (isErrorOrWarn) {
    const actions = document.createElement("div");
    actions.className = "toast-actions";

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "toast-copy-btn";
    copyBtn.textContent = "📋 Copy";
    copyBtn.onclick = async (e) => {
      e.stopPropagation();
      const ok = await copyTextToClipboard(msg);
      copyBtn.textContent = ok ? "✓ Copied" : "Select text";
      setTimeout(() => { copyBtn.textContent = "📋 Copy"; }, 1800);
    };

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "toast-close-btn";
    closeBtn.textContent = "×";
    closeBtn.onclick = (e) => {
      e.stopPropagation();
      el.remove();
    };

    actions.appendChild(copyBtn);
    actions.appendChild(closeBtn);
    el.appendChild(actions);
  }

  stack.appendChild(el);
  const ttl = isErrorOrWarn ? 14000 : 3800;
  let timer = setTimeout(() => el.remove(), ttl);
  if (isErrorOrWarn) {
    el.onmouseenter = () => clearTimeout(timer);
    el.onmouseleave = () => { timer = setTimeout(() => el.remove(), 5000); };
  }
}

function renderConsoleBox() {
  const box = $("console-box");
  if (!box) return;
  const q = ($("console-search")?.value || "").trim().toLowerCase();
  const lvl = state.consoleLevelFilter || "all";
  box.innerHTML = "";
  const frag = document.createDocumentFragment();
  state.consoleLogs.forEach((entry) => {
    if (lvl !== "all" && entry.level !== lvl) return;
    if (q && !entry.text.toLowerCase().includes(q)) return;
    const div = document.createElement("div");
    div.className = `log-line ${entry.level}`;
    div.textContent = entry.text;
    frag.appendChild(div);
  });
  box.appendChild(frag);
  if (state.consoleAutoScroll) box.scrollTop = box.scrollHeight;
}

const _consoleQueue = [];
let _consoleRafId = 0;

function _flushConsoleQueue() {
  _consoleRafId = 0;
  if (!_consoleQueue.length) return;
  const batch = _consoleQueue.splice(0, _consoleQueue.length);
  if (state.currentTab !== "console") return;
  const box = $("console-box");
  if (!box) return;
  const q = ($("console-search")?.value || "").trim().toLowerCase();
  const lvl = state.consoleLevelFilter || "all";
  const frag = document.createDocumentFragment();
  let added = 0;
  for (const entry of batch) {
    if ((lvl === "all" || entry.level === lvl) && (!q || entry.text.toLowerCase().includes(q))) {
      const div = document.createElement("div");
      div.className = `log-line ${entry.level}`;
      div.textContent = entry.text;
      frag.appendChild(div);
      added++;
    }
  }
  if (!added) return;
  box.appendChild(frag);
  while (box.childNodes.length > 500) box.removeChild(box.firstChild);
  if (state.consoleAutoScroll) box.scrollTop = box.scrollHeight;
}

function appendConsole(message, level = "info") {
  const ts = new Date().toLocaleTimeString();
  const entry = { text: `[${ts}] ${message}`, level: level || "info" };
  state.consoleLogs.push(entry);
  if (state.consoleLogs.length > 500) {
    state.consoleLogs.shift();
  }
  if (state.currentTab === "console") {
    _consoleQueue.push(entry);
    if (!_consoleRafId) {
      _consoleRafId = requestAnimationFrame(_flushConsoleQueue);
    }
  }
}

function markSaving(isSaving) {
  const el = $("save-indicator");
  if (!el) return;
  if (isSaving) {
    el.classList.add("saving");
    el.textContent = `● ${t("saving_badge", "Saving...")}`;
  } else {
    el.classList.remove("saving");
    el.textContent = `✓ ${t("saved_badge", "Auto-saved")}`;
  }
}

async function saveConfigValue(path, value) {
  if (!api()) return;
  markSaving(true);
  try {
    state.config = await api().set_config_value(path, value);
  } catch (err) {
    showToast(err.message || String(err), "error");
  } finally {
    markSaving(false);
  }
}

async function patchConfig(patch) {
  if (!api()) return;
  markSaving(true);
  try {
    state.config = await api().update_config(patch);
  } catch (err) {
    showToast(err.message || String(err), "error");
  } finally {
    markSaving(false);
  }
}

function hexToRgb(hex) {
  const clean = (hex || "#C8F560").replace("#", "");
  if (clean.length !== 6) return "145, 97, 255";
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return `${r}, ${g}, ${b}`;
}

function applyThemeAndI18n() {
  const cfg = state.config || {};
  const theme = cfg.theme === "light" ? "light" : "dark";
  const lang = cfg.language === "ar" ? "ar" : "en";
  const rawAccentKey = cfg.accent && state.accentColors[cfg.accent] ? cfg.accent : "amber";
  const accentKey = rawAccentKey === "purple" ? "amber" : rawAccentKey;
  const accentEntry = state.accentColors[accentKey];
  const accentHex = (typeof accentEntry === "string" ? accentEntry : accentEntry?.hex) || "#F59E0B";
  const autoTier = (cfg.optimization?.hardware_tier || "auto") === "auto";
  const liteUi = Boolean(cfg.optimization?.lite_ui || (autoTier && state.hardware?.lite_ui));

  document.documentElement.setAttribute("data-theme", theme);
  document.documentElement.setAttribute("data-perf", liteUi ? "lite" : "full");
  document.documentElement.setAttribute("lang", lang);
  document.documentElement.setAttribute("dir", lang === "ar" ? "rtl" : "ltr");
  document.documentElement.style.setProperty("--accent", accentHex);
  document.documentElement.style.setProperty("--accent-rgb", hexToRgb(accentHex));

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (key) el.textContent = t(key, el.textContent);
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key) el.setAttribute("placeholder", t(key, el.getAttribute("placeholder") || ""));
  });

  // Sync theme / language buttons
  document.querySelectorAll("[data-theme-val]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.themeVal === theme);
  });
  document.querySelectorAll("[data-lang-val]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.langVal === lang);
  });

  renderAccentDots("settings-accents", accentKey);
  renderAccentDots("wizard-accents", accentKey);
  if ($("btn-quick-lang")) $("btn-quick-lang").textContent = lang === "ar" ? "AR" : "EN";
  if ($("btn-quick-theme")) $("btn-quick-theme").textContent = theme === "dark" ? "☀" : "☾";
  updateHeaderTitle();
  renderPartnerServers();
  if (state.featuredServers.length) renderFeaturedServers();
}

function renderAccentDots(containerId, activeKey) {
  const wrap = $(containerId);
  if (!wrap) return;
  wrap.innerHTML = "";
  Object.entries(state.accentColors || {}).forEach(([key, val]) => {
    const hex = typeof val === "string" ? val : (val?.hex || "#C8F560");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `accent-dot ${key === activeKey ? "active" : ""}`;
    btn.style.background = hex;
    btn.title = key;
    btn.onclick = async () => {
      await saveConfigValue("accent", key);
      applyThemeAndI18n();
    };
    wrap.appendChild(btn);
  });
}

function updateHeaderTitle() {
  const titleEl = $("header-page-title");
  if (!titleEl) return;
  const map = {
    play: "nav_play",
    servers: "nav_servers",
    boost: "nav_boost",
    shifter: "nav_shifter",
    mods: "nav_mods",
    modpacks: "nav_modpacks",
    content: "nav_content",
    skins: "nav_skins",
    versions: "nav_versions",
    downloads: "nav_downloads",
    accounts: "nav_accounts",
    java: "nav_java",
    settings: "nav_settings",
    console: "nav_console",
  };
  titleEl.textContent = t(map[state.currentTab] || "nav_play");
}

function switchTab(tabId) {
  state.currentTab = tabId;
  if (!_ongletState.switching) {
    const curOnglet = _ongletState.tabs.find((x) => x.id === _ongletState.activeId);
    if (curOnglet) {
      curOnglet.tabId = tabId;
      curOnglet.subType = tabId === "mods" ? "mod" : (tabId === "modpacks" ? "modpack" : "");
      curOnglet.title = _ongletLabelFor(tabId, curOnglet.subType);
      renderOngletsBar();
    }
  }
  const panelId = tabId === "mods" ? "tab-modpacks" : `tab-${tabId}`;
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === panelId);
  });
  document.querySelectorAll("#nav-list .rail-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabId);
  });
  updateHeaderTitle();

  if (tabId === "servers") {
    renderPartnerServers();
    renderFeaturedServers();
    renderServers();
    if (!state.serversAutoPinged && api()?.ping_all_servers) {
      state.serversAutoPinged = true;
      api().ping_all_servers().then((res) => {
        if (res && typeof res === "object") {
          state.serverPings = { ...state.serverPings, ...res };
          renderPartnerServers();
          renderFeaturedServers();
          renderServers();
        }
      }).catch(() => {});
    }
  } else if (tabId === "shifter") {
    loadShifterStudio();
  } else if (tabId === "boost") {
    renderFpsBoostSuite();
    renderServers();
    refreshInstanceMods();
  } else if (tabId === "downloads") {
    renderDownloadsTab();
    if (api()?.get_downloads_state) api().get_downloads_state().then((st) => { if (st) { state.downloadsState = st; renderDownloadsTab(); } }).catch(() => {});
  } else if (tabId === "versions" && state.versions.length === 0) {
    loadVersions(false);
  } else if (tabId === "mods" || tabId === "modpacks") {
    const desiredType = tabId === "mods" ? "mod" : "modpack";
    const typeSel = $("modpack-type-filter");
    const typeChanged = typeSel && typeSel.value !== desiredType;
    if (typeSel) typeSel.value = desiredType;
    document.querySelectorAll("#modhub-quick-pills .pill").forEach((pill) => {
      const isMatch = pill.dataset.qtype === desiredType && (pill.dataset.qcat || "all") === "all";
      pill.classList.toggle("active", isMatch);
    });
    refreshInstanceMods().then(() => {
      if (typeChanged || state.modpacks.length === 0) searchModpacks(false);
      else renderModpacksGrid();
    });
  } else if (tabId === "java" && state.javaCatalog.length === 0) {
    loadJavaCatalog(false);
  } else if (tabId === "content") {
    loadContentHub();
  } else if (tabId === "skins") {
    renderSkinsTab();
    loadOfficialCapes();
  } else if (tabId === "console") {
    if (api()?.get_console_logs && state.consoleLogs.length === 0) {
      api().get_console_logs().then((logs) => {
        if (Array.isArray(logs) && logs.length) {
          state.consoleLogs = logs.map((l) => ({
            text: `[${l.timestamp || ""}] ${l.message || ""}`,
            level: l.level || "info",
          }));
        }
        renderConsoleBox();
      }).catch(() => renderConsoleBox());
    } else {
      renderConsoleBox();
    }
  }
}
window.switchTab = switchTab;

/* ==========================================================================
   Play Dashboard, Instances & Servers
   ========================================================================== */
function getActiveInstance() {
  const list = state.config?.instances || [];
  const activeId = state.config?.selected_instance_id;
  return list.find((i) => i.id === activeId) || list[0] || { id: "vanilla-latest", name: "Astren Default", mc_version: "1.21.4", loader: "fabric", source: "fabric" };
}

function renderPlayTab() {
  const cfg = state.config;
  if (!cfg) return;
  const inst = getActiveInstance();
  const _rawP = String(cfg.optimization?.jvm_preset || "astren_ultra").toLowerCase();
  const preset = _rawP === "balanced" ? "STANDARD" : (_rawP === "low_ram" ? "LOW-RAM" : "AUTO");

  $("hero-title").textContent = inst.name || "Astren Default";
  $("hero-source-badge").textContent = (inst.source || "vanilla").toUpperCase();
  $("hero-opt-badge").textContent = `${preset} OPTIMIZED`;
  $("hero-subtitle").textContent = `${t("hero_ready_prefix", "Ready with Astren Boost Engine")} • ${(inst.loader || cfg.last_loader || "fabric").toUpperCase()}`;

  const mcVer = inst.mc_version || cfg.last_version || "1.21.4";
  const loader = inst.loader || cfg.last_loader || "fabric";
  $("home-selected-version-pill").textContent = `MC ${mcVer}`;
  if ($("lsp-loader-label")) $("lsp-loader-label").textContent = (loader || "fabric").toUpperCase();
  const _rawPL = String(state.config?.optimization?.jvm_preset || "astren_ultra").toLowerCase();
  const presetLabel = _rawPL === "balanced" ? "STANDARD" : (_rawPL === "low_ram" ? "LOW-RAM" : "AUTO");
  const ramGb = ((Number(state.config?.java?.ram_mb || 4096)) / 1024).toFixed(1);
  if ($("hud-engine-val")) $("hud-engine-val").textContent = presetLabel;
  const _hudMetaMap = Object.fromEntries((state.instancesMeta || []).map((m) => [m.id, m]));
  const _hudModCount = Number((_hudMetaMap[inst.id] || {}).mod_count ?? inst.mod_count ?? 0);
  if ($("hud-ram-val")) $("hud-ram-val").textContent = `${ramGb} GB`;
  if ($("hud-mods-val")) $("hud-mods-val").textContent = `${_hudModCount} Mods`;
  if ($("hud-guard-val")) $("hud-guard-val").textContent = state.platform?.is_linux ? "Vulkan Guard" : "Optimal";
  const ramSel = $("play-ram-select");
  if (ramSel) {
    const curRam = String(Number(cfg.java?.ram_mb || 4096));
    if (![...ramSel.options].some((o) => o.value === curRam)) {
      const opt = document.createElement("option");
      opt.value = curRam;
      opt.textContent = `${(Number(curRam) / 1024).toFixed(1)} GB (Custom)`;
      ramSel.appendChild(opt);
    }
    ramSel.value = curRam;
  }
  const presetSel = $("play-preset-select");
  if (presetSel) {
    const curPreset = cfg.optimization?.jvm_preset || "astren_ultra";
    if ([...presetSel.options].some((o) => o.value === curPreset)) presetSel.value = curPreset;
  }
  const fsToggle = $("play-fullscreen-toggle");
  if (fsToggle) fsToggle.checked = Boolean(cfg.game?.fullscreen);
  const verSel = $("play-version-select");
  if (verSel && mcVer) {
    if (![...verSel.options].some((o) => o.value === mcVer)) {
      const opt = document.createElement("option");
      opt.value = mcVer;
      opt.textContent = mcVer;
      verSel.insertBefore(opt, verSel.firstChild);
    }
    verSel.value = mcVer;
  }

  // Instances select
  const instSel = $("play-instance-select");
  instSel.innerHTML = "";
  (cfg.instances || []).forEach((item) => {
    const opt = document.createElement("option");
    opt.value = item.id;
    opt.textContent = `${item.name} (${item.mc_version || "Latest"} • ${item.loader || "fabric"})`;
    opt.selected = item.id === inst.id;
    instSel.appendChild(opt);
  });

  // Loader select & pills
  $("play-loader-select").value = ["vanilla", "fabric", "forge", "neoforge", "quilt"].includes(loader) ? loader : "fabric";
  document.querySelectorAll("#home-loader-pills .pill").forEach((pill) => {
    pill.classList.toggle("active", pill.dataset.loaderPill === loader);
  });

  // Quick-Join server select
  const srvSel = $("play-server-select");
  if (srvSel) {
    const savedQuick = cfg.quick_join_server || "";
    srvSel.innerHTML = `<option value="">${escapeHtml(t("servers_direct_menu", "Direct Main Menu"))}</option>`;
    (cfg.servers || []).forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s.address;
      opt.textContent = `${s.name} (${s.address})`;
      opt.selected = s.address === savedQuick;
      srvSel.appendChild(opt);
    });
  }

  // Home Quick-Play server chips (1-click instant join)
  const hqpChips = $("home-quickplay-chips");
  if (hqpChips) {
    hqpChips.innerHTML = "";
    (cfg.servers || []).slice(0, 5).forEach((s) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "hqp-server-chip";
      chip.title = `Launch directly into ${s.name} (${s.address})`;
      chip.innerHTML = `<span class="hqp-dot"></span><span>${escapeHtml(s.name)}</span>`;
      chip.onclick = async () => {
        if ($("play-server-select")) $("play-server-select").value = s.address;
        await saveConfigValue("quick_join_server", s.address);
        showToast(`Joining ${s.name} (${s.address})...`, "info");
        triggerLaunch();
      };
      hqpChips.appendChild(chip);
    });
  }

  // Update Astren Control Center real game info
  const metaMap = Object.fromEntries((state.instancesMeta || []).map((m) => [m.id, m]));
  const activeMeta = metaMap[inst.id] || {};
  const activeModCount = Number(activeMeta.mod_count ?? 0);
  if ($("cc-profile")) $("cc-profile").textContent = inst.name || "Astren Default";
  if ($("cc-version")) $("cc-version").textContent = mcVer;
  if ($("cc-loader")) $("cc-loader").textContent = (loader || "fabric").toUpperCase();
  if ($("cc-mods")) $("cc-mods").textContent = `${activeModCount} Installed`;

  // Rich Profiles & Modpacks Grid
  const grid = $("instances-grid");
  grid.innerHTML = "";
  (cfg.instances || []).forEach((item) => {
    const meta = metaMap[item.id] || {};
    const modCount = Number(meta.mod_count ?? 0);
    const ramMb = Number(meta.ram_mb || cfg.java?.ram_mb || 4096);
    const lastPlayed = item.last_played ? String(item.last_played).slice(0, 10) : "Never";
    const card = document.createElement("div");
    card.className = `instance-card ${item.id === inst.id ? "active" : ""}`;
    card.innerHTML = `
      <div class="inst-top">
        <img class="inst-icon" src="${escapeHtml(item.icon || "icons/astren.svg")}" alt="" onerror="this.src='icons/astren.svg'" />
        <div class="inst-meta">
          <strong>${escapeHtml(item.name)}</strong>
          <span class="muted">${escapeHtml(item.mc_version || "Latest")} • ${escapeHtml((item.loader || "fabric").toUpperCase())}</span>
        </div>
        ${item.id === inst.id ? '<span class="pill-tag accent-pill">Active</span>' : ""}
      </div>
      <div class="inst-stats-row">
        <span class="inst-stat-chip">${modCount} Mods</span>
        <span class="inst-stat-chip">${(ramMb / 1024).toFixed(1)} GB RAM</span>
        <span class="inst-stat-chip">${formatPlaytime(item.playtime_sec || 0) || ("Played: " + escapeHtml(lastPlayed))}</span>
      </div>
      <div class="inst-actions">
        <button class="btn-primary-sm" data-act="launch">▶ Launch</button>
        <button class="btn-secondary btn-sm" data-act="edit">Edit</button>
        <button class="btn-secondary btn-sm" data-act="copy">${escapeHtml(t("copy_profile", "Duplicate"))}</button>
        <button class="btn-secondary btn-sm" data-act="export" title="Export portable .obsprofile.zip">📦</button>
        ${item.id !== "vanilla-latest" ? `<button class="btn-danger" data-act="delete">✕</button>` : ""}
      </div>
    `;
    card.querySelector('[data-act="launch"]').onclick = async (e) => {
      e.stopPropagation();
      if (item.id !== inst.id) await selectInstance(item.id);
      triggerLaunch();
    };
    card.querySelector('[data-act="edit"]').onclick = (e) => {
      e.stopPropagation();
      openEditProfileModal(item);
    };
    card.querySelector('[data-act="copy"]').onclick = async (e) => {
      e.stopPropagation();
      try {
        await api().copy_instance(item.id);
        await reloadBootstrapConfig();
  if (api()?.get_console_logs) {
    api().get_console_logs().then((logs) => {
      if (Array.isArray(logs) && logs.length) {
        state.consoleLogs = logs.map((l) => ({
          text: `[${l.timestamp || ""}] ${l.message || ""}`,
          level: l.level || "info",
        }));
        if (state.currentTab === "console") renderConsoleBox();
      }
    }).catch(() => {});
  } // bootstrap_sync_console
        showToast("Profile duplicated.", "success");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
    const expBtn = card.querySelector('[data-act="export"]');
    if (expBtn) {
      expBtn.onclick = async (e) => {
        e.stopPropagation();
        try {
          const res = await api().export_profile_archive(item.id);
          showToast(`Exported ${res.filename} (${res.files} files, ${res.size_kb} KB)`, "success");
        } catch (err) {
          showToast(err.message || String(err), "error");
        }
      };
    }
    const delBtn = card.querySelector('[data-act="delete"]');
    if (delBtn) {
      delBtn.onclick = async (e) => {
        e.stopPropagation();
        try {
          await api().delete_instance(item.id);
          await reloadBootstrapConfig();
          showToast("Profile removed.", "info");
        } catch (err) {
          showToast(err.message || String(err), "error");
        }
      };
    }
    card.onclick = () => selectInstance(item.id);
    grid.appendChild(card);
  });
}

async function selectInstance(instanceId) {
  try {
    await api().select_instance(instanceId);
    await reloadBootstrapConfig();
    if (state.currentTab === "boost") refreshInstanceMods();
  } catch (err) {
    showToast(err.message || String(err), "error");
  }
}

/* ==========================================================================
   Boost & Mods Tab (Astren Boost Engine)
   ========================================================================== */
function renderPlatformAndHardware() {
  const plat = state.platform || {};
  const hw = state.hardware || {};
  const badges = $("hardware-summary-badges");
  if (badges) {
    badges.innerHTML = "";
    const items = [
      `RAM: ${Math.round((hw.total_ram_mb || state.systemRamMb) / 1024)} GB`,
      `CPU: ${hw.cpu_cores || "?"} Cores`,
      plat.display_server ? `Display: ${plat.display_server}` : null,
      plat.is_linux ? (plat.has_gamemode ? "GameMode: Ready" : "GameMode: Not Installed") : null,
      plat.is_linux ? (plat.has_mangohud ? "MangoHud: Ready" : "MangoHud: Optional") : null,
    ].filter(Boolean);
    const activeTier = state.config?.optimization?.hardware_tier || "auto";
    [["btn-tier-auto", "auto"], ["btn-tier-low", "low"], ["btn-tier-medium", "medium"], ["btn-tier-high", "high"]].forEach(([id, val]) => {
      $(id)?.classList.toggle("tier-active", activeTier === val);
    });
    items.forEach((txt) => {
      const span = document.createElement("span");
      span.className = "pill-tag";
      span.textContent = txt;
      badges.appendChild(span);
    });
  }
}

async function applyHardwareTier(tier) {
  if (!api()) return;
  try {
    const res = await api().apply_hardware_tier(tier);
    state.config = res.config;
    applyThemeAndI18n();
    renderPlayTab();
    syncJavaAndSettingsUI();
    renderPlatformAndHardware();
    const p = res.profile || {};
    showToast(`Applied ${p.tier?.toUpperCase() || tier} tier: ${p.ram_mb} MB RAM, ${p.jvm_preset}, ${p.parallel_downloads} threads!`, "success");
  } catch (err) {
    showToast(err.message || String(err), "error");
  }
}

function renderFpsBoostSuite() {
  const list = $("fps-suite-list");
  if (!list) return;
  list.innerHTML = "";
  (state.fpsBoostSuite || []).forEach((mod) => {
    const row = document.createElement("div");
    row.className = "suite-item";
    row.innerHTML = `
      <div class="suite-info">
        <strong>${escapeHtml(mod.name)}</strong>
        <span class="muted">${escapeHtml(mod.role || mod.desc || "")}</span>
      </div>
      <span class="pill-tag accent-pill">${escapeHtml(mod.slug)}</span>
    `;
    list.appendChild(row);
  });
}

function formatBytesMb(bytes) {
  const b = Number(bytes || 0);
  if (b >= 1073741824) return `${(b / 1073741824).toFixed(2)} GB`;
  if (b >= 1048576) return `${(b / 1048576).toFixed(1)} MB`;
  if (b >= 1024) return `${(b / 1024).toFixed(0)} KB`;
  return `${b} B`;
}

function renderDownloadsTab() {
  const st = state.downloadsState || {};
  const active = st.active || [];
  const history = st.history || [];
  const isAr = (state.config?.language || "en") === "ar";

  // Update sidebar badge
  const badge = $("nav-downloads-badge");
  if (badge) {
    badge.textContent = String(active.length);
    badge.classList.toggle("hidden", active.length === 0);
  }

  if ($("dl-stat-active")) $("dl-stat-active").textContent = String(active.length);
  if ($("dl-stat-speed")) $("dl-stat-speed").textContent = `${((st.total_speed_bps || 0) / 1048576).toFixed(1)} MB/s`;
  if ($("dl-stat-workers")) $("dl-stat-workers").textContent = `${st.default_workers || 8}x`;
  if ($("dl-stat-engine")) {
    $("dl-stat-engine").textContent = st.rust_available ? "🦀 Rust Core Native" : "⚡ Python 8x Turbo";
  }
  if ($("downloads-workers-select") && st.default_workers) {
    $("downloads-workers-select").value = String(st.default_workers);
  }
  if ($("dl-active-pill")) $("dl-active-pill").textContent = `${active.length} ${isAr ? "نشط" : "Running"}`;
  if ($("dl-history-count")) $("dl-history-count").textContent = String(history.length);

  const activeList = $("downloads-active-list");
  if (activeList) {
    activeList.innerHTML = "";
    if (!active.length) {
      activeList.innerHTML = `<div class="muted dl-empty">${escapeHtml(t("downloads_empty_active", "No active downloads right now."))}</div>`;
    } else {
      active.forEach((task) => {
        const card = document.createElement("div");
        card.className = "dl-task-card active";
        const spdMb = ((task.speed_bps || 0) / 1048576).toFixed(1);
        const etaTxt = typeof task.eta_sec === "number" && task.eta_sec > 0 ? ` • ETA ${task.eta_sec}s` : "";
        const engTag = task.engine === "rust" ? "🦀 Rust" : "⚡ Turbo";
        card.innerHTML = `
          <div class="dl-task-head">
            <div class="dl-task-title">
              <strong>${escapeHtml(task.title)}</strong>
              <span class="pill-tag accent-pill">${escapeHtml((task.category || "game").toUpperCase())}</span>
              <span class="pill-tag">${engTag} ${task.workers || 8}x</span>
            </div>
            <button class="btn-danger btn-sm" data-act="cancel">✕ ${escapeHtml(t("downloads_cancel_btn", "Cancel"))}</button>
          </div>
          <div class="dl-task-meta muted mono">
            <span>${escapeHtml(task.stage || "")}</span>
            <span>${formatBytesMb(task.downloaded_bytes)}${task.total_bytes ? " / " + formatBytesMb(task.total_bytes) : ""} • ${spdMb} MB/s${etaTxt}</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" style="width:${Math.max(0, Math.min(100, task.progress || 0))}%"></div>
          </div>
        `;
        card.querySelector('[data-act="cancel"]').onclick = async () => {
          try {
            await api().cancel_download(task.id);
          } catch (err) {
            showToast(err.message || String(err), "error");
          }
        };
        activeList.appendChild(card);
      });
    }
  }

  const histList = $("downloads-history-list");
  if (histList) {
    histList.innerHTML = "";
    if (!history.length) {
      histList.innerHTML = `<div class="muted dl-empty">${escapeHtml(t("downloads_empty_history", "Completed and cancelled downloads will appear here."))}</div>`;
    } else {
      history.forEach((task) => {
        const card = document.createElement("div");
        card.className = `dl-task-card status-${task.status}`;
        const stLabel = task.status === "completed"
          ? (isAr ? "✓ مكتمل" : "✓ Completed")
          : task.status === "cancelled"
            ? (isAr ? "✕ ملغى" : "✕ Cancelled")
            : (isAr ? "⚠ فشل" : "⚠ Failed");
        const detailText = task.error || task.stage || "";
        card.innerHTML = `
          <div class="dl-task-head">
            <div class="dl-task-title">
              <strong>${escapeHtml(task.title)}</strong>
              <span class="dl-status-pill ${task.status}">${stLabel}</span>
            </div>
            <div style="display:flex;align-items:center;gap:8px">
              ${task.status === "failed" ? `<button type="button" class="btn-ghost btn-sm" data-act="copy-err">📋 ${isAr ? "نسخ الخطأ" : "Copy Error"}</button>` : ""}
              <span class="muted mono">${formatBytesMb(task.downloaded_bytes)}</span>
            </div>
          </div>
          <div class="muted dl-error-text" style="font-size:12px;word-break:break-word">${escapeHtml(detailText)}</div>
        `;
        const copyErrBtn = card.querySelector('[data-act="copy-err"]');
        if (copyErrBtn) {
          copyErrBtn.onclick = async () => {
            const ok = await copyTextToClipboard(`${task.title}: ${detailText}`);
            showToast(ok ? (isAr ? "تم نسخ الخطأ!" : "Error copied!") : (isAr ? "ظلّل النص وانسخه بـ Ctrl+C" : "Select text & press Ctrl+C"), ok ? "success" : "warn");
          };
        }
        histList.appendChild(card);
      });
    }
  }
}

function renderPartnerServers() {
  const grid = $("partner-servers-grid");
  if (!grid) return;
  const lang = state.config?.language || "en";
  const isAr = lang === "ar";
  const partners = state.partnerServers || [];
  const section = grid.closest(".partner-servers-section");
  if (section) section.hidden = partners.length === 0;
  const savedAddrs = new Set((state.config?.servers || []).map((s) => String(s.address || "").toLowerCase()));
  const activeQuick = String(state.config?.quick_join_server || "").toLowerCase();

  const countEl = $("partner-servers-count");
  if (countEl) countEl.textContent = `★ ${partners.length}`;

  grid.innerHTML = "";
  partners.forEach((srv) => {
    const card = document.createElement("div");
    card.className = "featured-server-card partner-server-card";
    card.style.setProperty("--srv-accent", srv.accent || "#FACC15");
    const isSaved = savedAddrs.has(String(srv.address || "").toLowerCase());
    const isActive = activeQuick === String(srv.address || "").toLowerCase();
    const p = state.serverPings[srv.address];
    let pingHtml = "";
    if (p) {
      if (!p.online) {
        pingHtml = '<span class="ping-badge offline">Offline</span>';
      } else {
        const cls = p.latency_ms <= 95 ? "good" : "warn";
        const playersTxt = typeof p.players_online === "number"
          ? `<span class="srv-players-badge">👥 ${p.players_online.toLocaleString()}</span>`
          : "";
        pingHtml = `${playersTxt}<span class="ping-badge ${cls}">● ${p.latency_ms} ms</span>`;
      }
    }
    const emblem = srv.icon || (srv.name || "OC").slice(0, 2).toUpperCase();
    const emblemHtml = p?.favicon
      ? `<img class="srv-favicon-img" src="${escapeHtml(p.favicon)}" alt="" />`
      : escapeHtml(emblem);
    const desc = isAr ? (srv.desc_ar || srv.desc_en) : (srv.desc_en || srv.desc_ar);
    const badge = isAr ? (srv.badge_ar || srv.badge_en) : (srv.badge_en || srv.badge_ar);
    const modesHtml = (srv.modes || [])
      .slice(0, 5)
      .map((m) => `<span class="srv-mode-chip">${escapeHtml(m)}</span>`)
      .join("");

    card.innerHTML = `
      <div class="srv-card-top">
        <div class="srv-card-identity">
          <div class="srv-emblem partner-emblem">${emblemHtml}</div>
          <div>
            <div class="srv-name-row">
              <strong>${escapeHtml(srv.name)}</strong>
              <span class="partner-crown-pill">★ ${escapeHtml(t("servers_partner_badge", "Official Partner"))}</span>
            </div>
            <div class="srv-meta-line">
              <span class="srv-highlight-text">${escapeHtml(badge || "")}</span>
              <span class="muted">· ${escapeHtml(srv.versions || "1.20+")}</span>
            </div>
          </div>
        </div>
        <div class="srv-ping-slot">${pingHtml}</div>
      </div>

      <p class="srv-desc">${escapeHtml(desc || "")}</p>

      <div class="srv-modes-row">${modesHtml}</div>

      <div class="srv-ip-bar">
        <span class="mono srv-ip-text">${escapeHtml(srv.address)}</span>
        <button class="btn-secondary btn-sm" data-act="copy" title="${escapeHtml(t("servers_copy_ip", "Copy IP"))}">📋 ${escapeHtml(t("servers_copy_ip", "Copy IP"))}</button>
      </div>

      <div class="srv-card-actions">
        <button class="btn-primary-sm srv-launch-btn" data-act="launch">⚡ ${escapeHtml(isActive ? (isAr ? "تشغيل الآن" : "Launch Now") : t("servers_launch_join", "Launch & Join"))}</button>
        <button class="${isSaved ? "btn-secondary btn-sm srv-saved-state" : "btn-secondary btn-sm"}" data-act="save">${isSaved ? "✓ " + escapeHtml(t("servers_saved_btn", "Saved")) : "+ " + escapeHtml(t("servers_save_btn", "Save"))}</button>
      </div>
    `;

    card.querySelector('[data-act="copy"]').onclick = async () => {
      try {
        await navigator.clipboard.writeText(srv.address);
      } catch (_) {
        const ta = document.createElement("textarea");
        ta.value = srv.address;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      showToast(`${isAr ? "تم نسخ الـ IP:" : "Copied IP:"} ${srv.address}`, "success");
    };

    card.querySelector('[data-act="save"]').onclick = async () => {
      try {
        await api().add_server(srv.name, srv.address, "Partner");
        await reloadBootstrapConfig();
        renderPlayTab();
        renderServers();
        renderPartnerServers();
        renderFeaturedServers();
        showToast(isAr ? `تم حفظ ${srv.name} في قائمتك.` : `Saved ${srv.name} to your servers.`, "success");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };

    card.querySelector('[data-act="launch"]').onclick = async () => {
      try {
        if (!isSaved) {
          await api().add_server(srv.name, srv.address, "Partner");
          await reloadBootstrapConfig();
        }
        await saveConfigValue("quick_join_server", srv.address);
        renderPlayTab();
        renderServers();
        renderPartnerServers();
        renderFeaturedServers();
        showToast(isAr ? `جاري تشغيل اللعبة والدخول إلى ${srv.name}...` : `Launching & joining ${srv.name}...`, "info");
        switchTab("play");
        const launchBtn = $("btn-play");
        if (launchBtn && !launchBtn.disabled) launchBtn.click();
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };

    grid.appendChild(card);
  });
}

function renderFeaturedServers() {
  const grid = $("featured-servers-grid");
  if (!grid) return;
  const lang = state.config?.language || "en";
  const isAr = lang === "ar";
  const q = ($("featured-servers-search")?.value || "").trim().toLowerCase();
  const cat = state.serverCategory || "all";
  const savedAddrs = new Set((state.config?.servers || []).map((s) => String(s.address || "").toLowerCase()));
  const activeQuick = String(state.config?.quick_join_server || "").toLowerCase();

  const pillEl = $("servers-active-quickjoin-pill");
  if (pillEl) {
    pillEl.textContent = activeQuick
      ? `⚡ ${state.config.quick_join_server}`
      : t("servers_direct_menu", "Direct Main Menu");
  }

  const list = (state.featuredServers || []).filter((srv) => {
    if (cat !== "all" && !(srv.categories || []).includes(cat)) return false;
    if (!q) return true;
    const hay = [
      srv.name,
      srv.address,
      srv.desc_en,
      srv.desc_ar,
      srv.badge_en,
      srv.badge_ar,
      ...(srv.modes || []),
    ]
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  });

  const countEl = $("featured-servers-count");
  if (countEl) countEl.textContent = `${list.length} / ${(state.featuredServers || []).length}`;

  grid.innerHTML = "";
  if (list.length === 0) {
    grid.innerHTML = `<div class="muted" style="padding:18px 4px">${isAr ? "لا توجد سيرفرات مطابقة للبحث." : "No servers match your filter."}</div>`;
    return;
  }
  const frag = document.createDocumentFragment();
  list.forEach((srv) => {
    const card = document.createElement("div");
    card.className = "featured-server-card";
    card.style.setProperty("--srv-accent", srv.accent || "#C8F560");
    const isSaved = savedAddrs.has(String(srv.address || "").toLowerCase());
    const isActive = activeQuick === String(srv.address || "").toLowerCase();
    const p = state.serverPings[srv.address];
    let pingHtml = "";
    if (p) {
      if (!p.online) {
        pingHtml = '<span class="ping-badge offline">Offline</span>';
      } else {
        const cls = p.latency_ms <= 95 ? "good" : "warn";
        const playersTxt = typeof p.players_online === "number"
          ? `<span class="srv-players-badge">👥 ${p.players_online.toLocaleString()}</span>`
          : "";
        pingHtml = `${playersTxt}<span class="ping-badge ${cls}">● ${p.latency_ms} ms</span>`;
      }
    }
    const initials = (srv.name || "MC").slice(0, 2).toUpperCase();
    const emblemHtml = p?.favicon
      ? `<img class="srv-favicon-img" src="${escapeHtml(p.favicon)}" alt="" />`
      : escapeHtml(initials);
    const desc = isAr ? (srv.desc_ar || srv.desc_en) : (srv.desc_en || srv.desc_ar);
    const badge = isAr ? (srv.badge_ar || srv.badge_en) : (srv.badge_en || srv.badge_ar);
    const modesHtml = (srv.modes || [])
      .slice(0, 5)
      .map((m) => `<span class="srv-mode-chip">${escapeHtml(m)}</span>`)
      .join("");

    card.innerHTML = `
      <div class="srv-card-top">
        <div class="srv-card-identity">
          <div class="srv-emblem">${emblemHtml}</div>
          <div>
            <div class="srv-name-row">
              <strong>${escapeHtml(srv.name)}</strong>
              <span class="srv-cracked-pill">${escapeHtml(t("servers_cracked_badge", "Cracked"))}</span>
              ${srv.arabic ? `<span class="srv-arabic-pill">${escapeHtml(t("servers_arabic_badge", "Arabic"))}</span>` : ""}
            </div>
            <div class="srv-meta-line">
              <span class="srv-highlight-text">${escapeHtml(badge || "")}</span>
              <span class="muted">· ${escapeHtml(srv.versions || "1.8+")}</span>
            </div>
          </div>
        </div>
        <div class="srv-ping-slot">${pingHtml}</div>
      </div>

      <p class="srv-desc">${escapeHtml(desc || "")}</p>

      <div class="srv-modes-row">${modesHtml}</div>

      <div class="srv-ip-bar">
        <span class="mono srv-ip-text">${escapeHtml(srv.address)}</span>
        <button class="btn-secondary btn-sm" data-act="copy" title="${escapeHtml(t("servers_copy_ip", "Copy IP"))}">📋 ${escapeHtml(t("servers_copy_ip", "Copy IP"))}</button>
      </div>

      <div class="srv-card-actions">
        <button class="btn-primary-sm srv-launch-btn" data-act="launch">⚡ ${escapeHtml(isActive ? (isAr ? "تشغيل الآن" : "Launch Now") : t("servers_launch_join", "Launch & Join"))}</button>
        <button class="${isSaved ? "btn-secondary btn-sm srv-saved-state" : "btn-secondary btn-sm"}" data-act="save">${isSaved ? "✓ " + escapeHtml(t("servers_saved_btn", "Saved")) : "+ " + escapeHtml(t("servers_save_btn", "Save"))}</button>
      </div>
    `;

    card.querySelector('[data-act="copy"]').onclick = async () => {
      try {
        await navigator.clipboard.writeText(srv.address);
      } catch (_) {
        const ta = document.createElement("textarea");
        ta.value = srv.address;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      showToast(`${isAr ? "تم نسخ الـ IP:" : "Copied IP:"} ${srv.address}`, "success");
    };

    card.querySelector('[data-act="save"]').onclick = async () => {
      try {
        await api().add_server(srv.name, srv.address, "Cracked");
        await reloadBootstrapConfig();
        renderPlayTab();
        renderServers();
        renderFeaturedServers();
        showToast(isAr ? `تم حفظ ${srv.name} في قائمتك.` : `Saved ${srv.name} to your servers.`, "success");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };

    card.querySelector('[data-act="launch"]').onclick = async () => {
      try {
        if (!isSaved) {
          await api().add_server(srv.name, srv.address, "Cracked");
          await reloadBootstrapConfig();
        }
        await saveConfigValue("quick_join_server", srv.address);
        renderPlayTab();
        renderServers();
        renderFeaturedServers();
        showToast(isAr ? `جاري تشغيل اللعبة والدخول إلى ${srv.name}...` : `Launching & joining ${srv.name}...`, "info");
        switchTab("play");
        const launchBtn = $("btn-play");
        if (launchBtn && !launchBtn.disabled) launchBtn.click();
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };

    frag.appendChild(card);
  });
  grid.appendChild(frag);
}

function renderServers() {
  const list = $("servers-list");
  if (!list) return;
  const servers = state.config?.servers || [];
  const activeAddr = state.config?.quick_join_server || "";
  list.innerHTML = "";
  if (servers.length === 0) {
    list.innerHTML = `<div class="muted">No servers saved yet.</div>`;
    return;
  }
  const srvFrag = document.createDocumentFragment();
  servers.forEach((srv) => {
    const row = document.createElement("div");
    row.className = "server-item";
    const isSelected = srv.address === activeAddr;
    row.innerHTML = `
      <div class="server-info">
        <strong>${escapeHtml(srv.name)}</strong>
        <span class="muted mono">${escapeHtml(srv.address)}</span>
      </div>
      ${(() => {
        const p = state.serverPings[srv.address];
        if (!p) return "";
        if (!p.online) return '<span class="ping-badge offline">Offline</span>';
        const cls = p.latency_ms <= 90 ? "good" : "warn";
        return `<span class="ping-badge ${cls}">● ${p.latency_ms} ms</span>`;
      })()}
      <div class="card-actions" style="margin-top:0">
        <button class="${isSelected ? "btn-primary-sm" : "btn-secondary btn-sm"}" data-act="pick">${isSelected ? "Selected" : "Quick-Join"}</button>
        <button class="btn-danger" data-act="remove">✕</button>
      </div>
    `;
    row.querySelector('[data-act="pick"]').onclick = async () => {
      const next = isSelected ? "" : srv.address;
      await saveConfigValue("quick_join_server", next);
      renderPlayTab();
      renderServers();
      showToast(next ? `Quick-Join set: ${srv.name}` : "Quick-Join cleared.", "success");
    };
    row.querySelector('[data-act="remove"]').onclick = async () => {
      await api().remove_server(srv.id);
      await reloadBootstrapConfig();
      renderServers();
    };
    srvFrag.appendChild(row);
  });
  list.appendChild(srvFrag);
}

async function refreshInstanceMods() {
  if (!api()?.list_instance_mods) return [];
  try {
    state.instanceMods = (await api().list_instance_mods()) || [];
    renderModsManagerList();
    return state.instanceMods;
  } catch (err) {
    console.warn("refreshInstanceMods failed:", err);
    return state.instanceMods || [];
  }
}

function renderModsManagerList() {
  const list = $("mods-manager-list");
  if (!list) return;
  const q = ($("mods-search-input")?.value || "").trim().toLowerCase();
  const fMode = state.modsFilter || "all";
  const isAr = (state.config?.language || "en") === "ar";
  const allMods = state.instanceMods || [];

  const filtered = allMods.filter((m) => {
    if (fMode === "enabled" && !m.enabled) return false;
    if (fMode === "disabled" && m.enabled) return false;
    if (fMode === "launcher" && !m.installed_by_launcher) return false;
    if (!q) return true;
    const hay = `${m.name || ""} ${m.display_name || ""} ${m.filename || ""} ${m.mod_id || ""} ${m.source || ""}`.toLowerCase();
    return hay.includes(q);
  });

  if ($("mods-count-pill")) {
    const enabledCount = allMods.filter((m) => m.enabled).length;
    const launcherCount = allMods.filter((m) => m.installed_by_launcher).length;
    $("mods-count-pill").textContent = `${enabledCount}/${allMods.length} Active • ${launcherCount} ${isAr ? "من اللانشر" : "Launcher"}`;
  }

  list.innerHTML = "";
  if (!filtered.length) {
    list.innerHTML = `<div class="muted">${escapeHtml(t("boost_no_mods", "No .jar mods installed in this profile yet."))}</div>`;
    return;
  }

  const modFrag = document.createDocumentFragment();
  filtered.forEach((mod) => {
    const row = document.createElement("div");
    row.className = `mod-item ${mod.enabled ? "" : "disabled"}`;
    const modTitle = mod.name || mod.display_name || mod.filename;
    const modIcon = mod.icon_data || "icons/modpacks.svg";
    const modVer = mod.version ? `<span class="mod-ver-badge">v${escapeHtml(mod.version)}</span>` : "";

    let srcBadge = `<span class="mod-origin-badge manual">📁 ${escapeHtml(t("mods_badge_manual", "Manual"))}</span>`;
    if (mod.source === "fps_suite") {
      srcBadge = `<span class="mod-origin-badge fps">⚡ ${escapeHtml(t("mods_badge_fps", "Astren FPS"))}</span>`;
    } else if (mod.source === "modhub") {
      srcBadge = `<span class="mod-origin-badge hub">🟣 ${escapeHtml(t("mods_badge_hub", "Astren Hub"))}</span>`;
    } else if (mod.source === "imported") {
      srcBadge = `<span class="mod-origin-badge imported">📥 ${escapeHtml(t("mods_badge_imported", "Imported"))}</span>`;
    }

    const upd = state.modUpdates?.[mod.filename];
    const hasUpdate = Boolean(upd && upd.update_available && upd.project_id);

    row.innerHTML = `
      <div class="mod-row-left">
        <img class="installed-mod-icon" src="${escapeHtml(modIcon)}" alt="" onerror="this.src='icons/modpacks.svg'" />
        <div class="mod-info">
          <div class="mod-title-line">
            <strong>${escapeHtml(modTitle)}</strong>
            ${modVer}
            ${srcBadge}
          </div>
          <span class="muted mono">${escapeHtml(mod.filename)} • ${mod.size_kb} KB${mod.mod_id ? " • " + escapeHtml(mod.mod_id) : ""}</span>
        </div>
      </div>
      <div class="card-actions" style="margin-top:0">
        ${hasUpdate ? `<button class="btn-update-sm" data-act="update" title="Update to ${escapeHtml(upd.latest_version_number || "latest")}">⬆ ${escapeHtml(t("mods_update_btn", "Update"))}</button>` : ""}
        <button class="mod-switch ${mod.enabled ? "on" : ""}" data-act="toggle" title="${mod.enabled ? "Disable mod" : "Enable mod"}" aria-label="Toggle ${escapeHtml(modTitle)}"></button>
        <button class="btn-danger" data-act="del" title="Delete mod">✕</button>
      </div>
    `;

    const updBtn = row.querySelector('[data-act="update"]');
    if (updBtn) {
      updBtn.onclick = async () => {
        try {
          updBtn.disabled = true;
          const inst = getActiveInstance();
          const mc = inst.mc_version || state.config?.last_version || "1.21.4";
          const ldr = inst.loader || state.config?.last_loader || "fabric";
          showProgress(`Updating ${modTitle}...`, 25);
          await api().quick_install_modrinth_project(upd.project_id, modTitle, "mod", mc, ldr, "");
          delete state.modUpdates[mod.filename];
          await refreshInstanceMods();
          renderModpacksGrid();
          hideProgress();
          showToast(isAr ? `تم تحديث ${modTitle} بنجاح!` : `Updated ${modTitle}!`, "success");
        } catch (err) {
          hideProgress();
          updBtn.disabled = false;
          showToast(err.message || String(err), "error");
        }
      };
    }

    row.querySelector('[data-act="toggle"]').onclick = async () => {
      state.instanceMods = await api().toggle_instance_mod(mod.filename);
      renderModsManagerList();
    };
    row.querySelector('[data-act="del"]').onclick = async () => {
      state.instanceMods = await api().delete_instance_mod(mod.filename);
      renderModsManagerList();
      renderModpacksGrid();
      showToast(`Deleted ${modTitle}`, "info");
    };
    modFrag.appendChild(row);
  });
  list.appendChild(modFrag);
}

const VERSION_QUICK_PICKS = [
  { id: "26.4", label: "Next-Gen 26.4", java: 25, defaultLoader: "fabric", hint: "Java 25 • Fabric/NeoForge" },
  { id: "1.21.11", label: "1.21 Latest", java: 21, defaultLoader: "fabric", hint: "Java 21 • Fabric/NeoForge" },
  { id: "1.21.5", label: "Modern 1.21.5", java: 21, defaultLoader: "fabric", hint: "Java 21 • Fabric/NeoForge" },
  { id: "1.21.4", label: "Modern LTS", java: 21, defaultLoader: "fabric", hint: "Java 21 • All Loaders" },
  { id: "1.20.4", label: "SMP 1.20.4", java: 17, defaultLoader: "fabric", hint: "Java 17 • Fabric/NeoForge" },
  { id: "1.20.1", label: "Modding Gold", java: 17, defaultLoader: "fabric", hint: "Java 17 • Fabric/Forge" },
];

const ERA_LABELS = {
  nextgen: "26.x Next-Gen",
  modern: "1.20–1.21",
};

async function loadVersions(force = false) {
  if (!api()?.get_versions) return;
  try {
    const res = await api().get_versions(Boolean(force));
    if (!res) return;
    state.versions = res.versions || [];
    state.installedVersions = res.installed_ids || [];
    const summary = $("mojang-summary");
    if (summary) {
      summary.textContent = res.offline
        ? `Offline: showing locally available versions (${res.total})`
        : `${res.total} Minecraft versions • ${state.installedVersions.length} installed profiles`;
    }
    populateVersionSelects();
    renderVersionQuickPicks();
    renderVersionsList();
  } catch (err) {
    console.warn("loadVersions failed:", err);
  }
}

function renderVersionQuickPicks() {
  const grid = $("version-quick-picks");
  if (!grid) return;
  const activeVer = getActiveInstance().mc_version || state.config?.last_version || "1.21.4";
  const frag = document.createDocumentFragment();
  VERSION_QUICK_PICKS.filter(p => state.versions.some(v => v.id === p.id)).forEach((p) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "version-quick-card" + (p.id === activeVer ? " active" : "");
    btn.innerHTML = `
      <div class="version-quick-top">
        <strong>${escapeHtml(p.id)}</strong>
        <span class="version-java-badge">Java ${p.java}</span>
      </div>
      <div style="font-size:12px;font-weight:600;">${escapeHtml(p.label)}</div>
      <div class="muted" style="font-size:11px;">${escapeHtml(p.hint)}</div>
    `;
    btn.onclick = async () => {
      const pickedLoader = $("version-loader-pick")?.value || p.defaultLoader;
      const vObj = state.versions.find((x) => x.id === p.id);
      const safeLoader = vObj && Array.isArray(vObj.supported_loaders) && !vObj.supported_loaders.includes(pickedLoader)
        ? p.defaultLoader
        : pickedLoader;
      if ($("version-loader-pick")) $("version-loader-pick").value = safeLoader;
      const inst = getActiveInstance();
      await api().update_instance(inst.id, p.id, safeLoader);
      await reloadBootstrapConfig();
      renderVersionQuickPicks();
      showToast(`Selected MC ${p.id} (${safeLoader} • Java ${p.java})`, "success");
    };
    frag.appendChild(btn);
  });
  grid.innerHTML = "";
  grid.appendChild(frag);
}

function populateVersionSelects() {
  const releases = state.versions.filter((v) => v.type === "release");
  const source = releases.length ? releases : state.versions;
  const activeVer = getActiveInstance().mc_version || state.config?.last_version || (source[0]?.id || "1.21.4");

  const groups = [
    { key: "nextgen", label: "Next-Gen (26.1 – 26.4+)" },
    { key: "modern", label: "Modern (1.20 – 1.21.x)" },
  ];

  ["play-version-select", "wizard-version-select", "pw-version"].forEach((id) => {
    const sel = $(id);
    if (!sel || !source.length) return;
    const frag = document.createDocumentFragment();
    let matchedActive = false;

    groups.forEach((g) => {
      const items = source.filter((v) => v.era === g.key);
      if (!items.length) return;
      const og = document.createElement("optgroup");
      og.label = g.label;
      items.forEach((v) => {
        const opt = document.createElement("option");
        opt.value = v.id;
        opt.textContent = v.popular_tag ? `${v.id} (${v.popular_tag})` : v.id;
        if (v.id === activeVer) {
          opt.selected = true;
          matchedActive = true;
        }
        og.appendChild(opt);
      });
      frag.appendChild(og);
    });

    if (!matchedActive && activeVer) {
      const opt = document.createElement("option");
      opt.value = activeVer;
      opt.textContent = activeVer;
      opt.selected = true;
      frag.insertBefore(opt, frag.firstChild);
    }

    sel.innerHTML = "";
    sel.appendChild(frag);
  });
}

function renderVersionsList() {
  const list = $("versions-list");
  if (!list) return;
  const q = ($("version-search")?.value || "").trim().toLowerCase();
  const sort = $("version-sort")?.value || "newest";
  const loader = $("version-loader-pick")?.value || "vanilla";

  let items = state.versions.filter((v) => {
    if (state.versionFilter !== "all" && v.type !== state.versionFilter) return false;
    if (state.versionEra === "installed") {
      if (!state.installedVersions.includes(v.id)) return false;
    } else if (state.versionEra !== "all" && v.era !== state.versionEra) {
      return false;
    }
    if (q && !v.id.toLowerCase().includes(q) && !(v.popular_tag || "").toLowerCase().includes(q)) return false;
    return true;
  });
  if (sort === "oldest") items = [...items].reverse();

  const slice = items.slice(0, state.versionLimit);
  const frag = document.createDocumentFragment();
  if (!slice.length) {
    const empty = document.createElement("div");
    empty.className = "card muted";
    empty.textContent = "No matching Minecraft versions found for current filters.";
    frag.appendChild(empty);
  } else {
    slice.forEach((v) => {
      const isInstalled = state.installedVersions.includes(v.id);
      const supportedLoaders = Array.isArray(v.supported_loaders) && v.supported_loaders.length
        ? v.supported_loaders
        : ["vanilla"];
      const loaderCompatible = supportedLoaders.includes(loader);
      const recJava = v.recommended_java || 21;
      const eraLabel = ERA_LABELS[v.era] || v.era || "";

      const row = document.createElement("div");
      row.className = "version-row";
      row.innerHTML = `
        <div class="version-row-left">
          <strong class="mono">${escapeHtml(v.id)}</strong>
          <span class="pill-tag">${escapeHtml(v.type)}</span>
          ${eraLabel ? `<span class="version-era-badge">${escapeHtml(eraLabel)}</span>` : ""}
          <span class="version-java-badge">Java ${recJava}</span>
          ${v.popular_tag ? `<span class="pill-tag accent-pill">${escapeHtml(v.popular_tag)}</span>` : ""}
          <span class="muted">${escapeHtml((v.releaseTime || "").slice(0, 10))}</span>
          ${isInstalled ? `<span class="pill-tag accent-pill">${escapeHtml(t("installed_badge", "Installed"))}</span>` : ""}
          <span style="display:inline-flex;gap:4px;flex-wrap:wrap;">
            ${supportedLoaders.map((l) => `<span class="loader-chip-mini">${escapeHtml(l)}</span>`).join("")}
          </span>
        </div>
        <div class="card-actions" style="margin-top:0">
          <button class="btn-secondary btn-sm" data-act="use">Select</button>
          <button class="btn-primary-sm" data-act="install" ${loaderCompatible ? "" : 'title="Selected loader unsupported; will use Vanilla/Forge"'}>${escapeHtml(t("install_btn", "Install"))}</button>
        </div>
      `;
      row.querySelector('[data-act="use"]').onclick = async () => {
        const targetLoader = loaderCompatible ? loader : supportedLoaders[0] || "vanilla";
        const inst = getActiveInstance();
        await api().update_instance(inst.id, v.id, targetLoader);
        await reloadBootstrapConfig();
        switchTab("play");
        showToast(`Selected MC ${v.id} (${targetLoader} • Java ${recJava})`, "success");
      };
      row.querySelector('[data-act="install"]').onclick = async () => {
        const targetLoader = loaderCompatible ? loader : supportedLoaders[0] || "vanilla";
        showProgress(`Installing ${v.id} (${targetLoader})...`, 10);
        try {
          await api().install_version(v.id, targetLoader);
        } catch (err) {
          showToast(err.message || String(err), "error");
        }
      };
      frag.appendChild(row);
    });
  }

  list.innerHTML = "";
  list.appendChild(frag);

  const moreBtn = $("btn-load-more-versions");
  if (moreBtn) moreBtn.classList.toggle("hidden", items.length <= state.versionLimit);
}

/* ==========================================================================
   Modpacks & Mods Hub
   ========================================================================== */
function formatDownloads(n) {
  const v = Number(n || 0);
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1_000) return `${(v / 1_000).toFixed(1)}K`;
  return String(v);
}

function syncModhubTargetBar() {
  const inst = getActiveInstance();
  const mc = inst.mc_version || state.config?.last_version || "1.21.4";
  const ldr = (inst.loader || state.config?.last_loader || "fabric").toUpperCase();
  if ($("modhub-target-label")) {
    $("modhub-target-label").textContent = `${inst.name || "Astren Default"} • MC ${mc} • ${ldr}`;
  }
}

async function searchModpacks(append = false) {
  if (!api()) return;
  syncModhubTargetBar();
  const grid = $("modpacks-grid");
  const banner = $("cf-key-banner");
  if (!append) {
    state.modpackOffset = 0;
    if (grid) grid.innerHTML = `<div class="muted">Searching ${state.modpackSource === "curseforge" ? "CurseForge" : "Modrinth"}...</div>`;
  }

  const query = $("modpack-search")?.value || "";
  const projectType = $("modpack-type-filter")?.value || "mod";
  const mcVer = $("modpack-mc-filter")?.value || "";
  const loader = $("modpack-loader-filter")?.value || "all";
  const sortBy = $("modpack-sort-filter")?.value || "downloads";
  const category = state.modpackCategory || "all";

  try {
    const res = await api().search_modpacks(state.modpackSource, query, mcVer, loader, state.modpackOffset, projectType, category, sortBy);
    if (banner) banner.classList.toggle("hidden", !res.requires_key);
    const items = res.items || [];
    state.modpacks = append ? [...state.modpacks, ...items] : items;
    renderModpacksGrid();
    const moreBtn = $("btn-load-more-modpacks");
    if (moreBtn) moreBtn.classList.toggle("hidden", items.length < 20);
  } catch (err) {
    if (grid) grid.innerHTML = `<div class="error-inline">${escapeHtml(err.message || String(err))}</div>`;
  }
}

function renderModpacksGrid() {
  const grid = $("modpacks-grid");
  if (!grid) return;
  grid.innerHTML = "";
  if (!state.modpacks.length) {
    grid.innerHTML = `<div class="muted">No matching mods or packs found. Try clearing MC version or category filters.</div>`;
    return;
  }
  const installedList = state.instanceMods || [];
  const findInstalledMatch = (proj) => {
    const pid = String(proj.project_id || proj.id || "").trim();
    const slug = String(proj.slug || "").trim().toLowerCase();
    const titleLow = String(proj.title || "").trim().toLowerCase();
    return installedList.find((m) => {
      if (pid && m.project_id && m.project_id === pid) return true;
      if (slug && ((m.slug && m.slug.toLowerCase() === slug) || (m.mod_id && m.mod_id.toLowerCase() === slug))) return true;
      const mName = String(m.name || m.display_name || "").toLowerCase();
      const mFile = String(m.filename || "").toLowerCase();
      if (slug && slug.length >= 4 && (mName === slug || mFile.startsWith(slug + "-") || mFile.startsWith(slug + "_"))) return true;
      if (titleLow && titleLow.length >= 4 && mName === titleLow) return true;
      return false;
    }) || null;
  };

  const frag = document.createDocumentFragment();
  state.modpacks.forEach((p) => {
    const pid = p.project_id || p.id || "";
    const match = findInstalledMatch(p);
    const isInstalled = Boolean(match);
    const updInfo = match ? state.modUpdates?.[match.filename] : null;
    const isOutdated = Boolean(
      match && (
        (updInfo && updInfo.update_available) ||
        (match.version_id && p.latest_version && match.version_id !== p.latest_version)
      )
    );
    const cats = (p.categories || []).slice(0, 3).map((c) => `<span class="inst-stat-chip">${escapeHtml(c)}</span>`).join("");
    const isModrinth = (p.source || state.modpackSource) === "modrinth";
    const card = document.createElement("div");
    card.className = `modpack-card ${isOutdated ? "mod-outdated-card" : (isInstalled ? "mod-installed-card" : "")}`;
    const iconSrc = p.icon_url || "icons/modpacks.svg";
    const coverSrc = p.featured_gallery || p.icon_url || "";
    const followsTxt = p.follows ? ` • ♥ ${formatDownloads(p.follows)}` : "";
    const chipClass = isOutdated ? "outdated" : (isInstalled ? "installed" : "");
    const chipLabel = isOutdated
      ? `⬆ ${t("mods_update_btn", "Update")}`
      : (isInstalled ? `✓ ${t("mods_installed_btn", "Installed")}` : (p.project_type || "mod").toUpperCase());

    let primaryBtnHtml = "";
    if (isModrinth) {
      if (isOutdated) {
        primaryBtnHtml = `<button class="btn-update-sm" data-act="quick">⬆ ${escapeHtml(t("mods_update_btn", "Update"))}</button>`;
      } else if (isInstalled) {
        primaryBtnHtml = `<button class="btn-secondary btn-sm srv-saved-state" data-act="installed" disabled>✓ ${escapeHtml(t("mods_installed_btn", "Installed"))}</button>`;
      } else {
        primaryBtnHtml = `<button class="btn-primary-sm" data-act="quick">⚡ Quick Install</button>`;
      }
    }

    card.innerHTML = `
      <div class="mod-card-cover${p.featured_gallery ? " has-gallery" : ""}">
        ${coverSrc ? `<img class="mod-card-cover-img" src="${escapeHtml(coverSrc)}" alt="" referrerpolicy="no-referrer" loading="lazy" onerror="this.style.display='none'" />` : ""}
        <span class="mod-card-type-chip ${chipClass}">${escapeHtml(chipLabel)}</span>
      </div>
      <div class="modpack-head mod-head-enhanced">
        <img class="modpack-icon" src="${escapeHtml(iconSrc)}" alt="" referrerpolicy="no-referrer" loading="lazy" onerror="this.src='icons/modpacks.svg'" />
        <div class="inst-meta">
          <strong>${escapeHtml(p.title)}</strong>
          <div class="muted">${escapeHtml(p.author || "Modrinth")} • ⬇ ${formatDownloads(p.downloads)}${followsTxt}</div>
        </div>
      </div>
      <div class="modpack-desc">${escapeHtml(p.description || "")}</div>
      ${cats ? `<div class="inst-stats-row">${cats}</div>` : ""}
      <div class="card-actions" style="margin-top:auto">
        ${primaryBtnHtml}
        <button class="btn-secondary btn-sm" data-act="versions">Versions</button>
      </div>
    `;
    const qBtn = card.querySelector('[data-act="quick"]');
    if (qBtn) {
      qBtn.onclick = async () => {
        if ((p.project_type || "mod") === "mod") {
          const ok = await confirmModConflictsBeforeInstall(p.slug || pid, p.title, "");
          if (!ok) return;
        }
        const inst = getActiveInstance();
        const mc = ($("modpack-mc-filter")?.value || "").trim() || inst.mc_version || state.config?.last_version || "1.21.4";
        const ldrPick = $("modpack-loader-filter")?.value || "all";
        const ldr = ldrPick !== "all" ? ldrPick : (inst.loader || state.config?.last_loader || "fabric");
        showProgress(`Installing ${p.title} + Dependencies...`, 20);
        await api().quick_install_modrinth_project(pid, p.title, p.project_type || "mod", mc, ldr, p.icon_url || "");
      };
    }
    card.querySelector('[data-act="versions"]').onclick = () => openModpackModal({ ...p, project_id: pid });
    frag.appendChild(card);
  });
  grid.appendChild(frag);
}

async function confirmModConflictsBeforeInstall(slug, title, filename = "") {
  if (!api()?.check_mod_conflicts) return true;
  let check;
  try {
    check = await api().check_mod_conflicts(slug || "", title || "", filename || "");
  } catch (err) {
    console.warn("check_mod_conflicts failed:", err);
    return true;
  }
  if (!check || !check.has_conflicts) return true;

  const modal = $("mod-conflict-modal");
  if (!modal) return true;

  const isAr = (state.config?.language || "en") === "ar";
  const conflicts = check.conflicts || [];
  const warnings = check.warnings || [];

  $("mod-conflict-title").textContent = isAr
    ? "⚠ تحذير: تعارض مع مودات الكلاينت"
    : "⚠ Warning: Mod Conflict Detected";

  if (conflicts.length > 0) {
    $("mod-conflict-desc").textContent = isAr
      ? `المود "${title || slug}" يتعارض مع ${conflicts.length} مود مفعّل حاليًا في الكلاينت. يمكنك إلغاء العملية أو تعطيل المود المتعارض تلقائيًا وتثبيت اختيارك:`
      : `"${title || slug}" conflicts with ${conflicts.length} currently enabled mod(s). You can cancel or disable the conflicting mod(s) and install your choice:`;
  } else {
    $("mod-conflict-desc").textContent = isAr
      ? `تحذير بخصوص المود "${title || slug}": قد يسبب مشكلة في الاتصال ببعض السيرفرات.`
      : `Warning about "${title || slug}": this mod may cause connection issues on some servers.`;
  }

  const listEl = $("mod-conflict-list");
  listEl.innerHTML = "";
  conflicts.forEach((c) => {
    const item = document.createElement("div");
    item.className = "conflict-item";
    const srcLabel = c.source === "fps_suite"
      ? (isAr ? "مود كلاينت" : "Client FPS Mod")
      : (isAr ? "مثبّت" : "Installed");
    item.innerHTML = `
      <div class="conflict-item-title">
        <span>⚠ ${escapeHtml(c.name || c.filename)}</span>
        <span class="mod-origin-badge fps">${escapeHtml(srcLabel)}</span>
      </div>
      <div class="muted mono" style="font-size:11px">${escapeHtml(c.filename)}</div>
      <div class="muted" style="font-size:12px">${escapeHtml(isAr ? (c.reason_ar || c.reason_en) : (c.reason_en || c.reason_ar))}</div>
    `;
    listEl.appendChild(item);
  });
  warnings.forEach((w) => {
    const item = document.createElement("div");
    item.className = "conflict-item";
    item.innerHTML = `
      <div class="conflict-item-title"><span>⚠ ${escapeHtml(title || slug)}</span></div>
      <div class="muted" style="font-size:12px">${escapeHtml(isAr ? (w.reason_ar || w.reason_en) : (w.reason_en || w.reason_ar))}</div>
    `;
    listEl.appendChild(item);
  });

  const cancelBtn = $("btn-conflict-cancel");
  const replaceBtn = $("btn-conflict-replace");
  const closeBtn = $("btn-conflict-close");
  cancelBtn.textContent = isAr ? "إلغاء العملية" : "Cancel";
  replaceBtn.textContent = conflicts.length > 0
    ? (isAr ? "تعطيل المود المتعارض وتثبيت اختياري" : "Disable Conflicting & Install")
    : (isAr ? "تثبيت على أي حال" : "Install Anyway");

  modal.classList.remove("hidden");

  return new Promise((resolve) => {
    const finish = (proceed) => {
      modal.classList.add("hidden");
      cancelBtn.onclick = null;
      closeBtn.onclick = null;
      replaceBtn.onclick = null;
      resolve(proceed);
    };
    cancelBtn.onclick = () => finish(false);
    closeBtn.onclick = () => finish(false);
    replaceBtn.onclick = async () => {
      replaceBtn.disabled = true;
      try {
        if (conflicts.length > 0 && api()?.disable_conflicting_mods) {
          const toDisable = conflicts.map((c) => c.filename).filter(Boolean);
          state.instanceMods = (await api().disable_conflicting_mods(toDisable)) || state.instanceMods;
          renderModsManagerList();
        }
      } catch (err) {
        console.warn("disable_conflicting_mods failed:", err);
      } finally {
        replaceBtn.disabled = false;
      }
      finish(true);
    };
  });
}

async function openModpackModal(pack) {
  $("modal-pack-title").textContent = `${pack.title} — Versions`;
  const list = $("modal-pack-versions");
  list.innerHTML = `<div class="muted">Loading versions...</div>`;
  $("modpack-modal").classList.remove("hidden");

  try {
    const versions = await api().get_modpack_versions(pack.source || state.modpackSource, pack.project_id || pack.id);
    list.innerHTML = "";
    if (!versions.length) {
      list.innerHTML = `<div class="muted">No downloadable files found.</div>`;
      return;
    }
    versions.slice(0, 25).forEach((v) => {
      const row = document.createElement("div");
      row.className = "version-row";
      const mc = (v.game_versions || []).slice(0, 3).join(", ");
      const ldr = (v.loaders || []).join(", ");
      row.innerHTML = `
        <div>
          <strong>${escapeHtml(v.name || v.filename)}</strong>
          <div class="muted">${escapeHtml(mc)} ${ldr ? `• ${escapeHtml(ldr)}` : ""}</div>
        </div>
        <button class="btn-primary-sm">Install</button>
      `;
      row.querySelector("button").onclick = async () => {
        if ((pack.project_type || "mod") === "mod") {
          const ok = await confirmModConflictsBeforeInstall(pack.slug || pack.project_id || "", pack.title, v.filename || "");
          if (!ok) return;
        }
        closeModpackModal();
      closeProfileWizard();
        showProgress(`Installing ${pack.title}...`, 15);
        await api().install_modpack(
          pack.source || state.modpackSource,
          pack.project_id,
          pack.title,
          v.download_url,
          v.filename,
          pack.icon_url || "",
          pack.project_type || "modpack",
          (v.game_versions || [""])[0] || "",
          (v.loaders || [""])[0] || ""
        );
      };
      list.appendChild(row);
    });
  } catch (err) {
    list.innerHTML = `<div class="error-inline">${escapeHtml(err.message || String(err))}</div>`;
  }
}

function closeModpackModal() {
  $("modpack-modal")?.classList.add("hidden");
}
window.closeModpackModal = closeModpackModal;

/* ==========================================================================
   Skins Studio & Canvas Renderer
   ========================================================================== */
const skinImageCache = new Map();
function getCachedImage(dataUrl, cb) {
  if (!dataUrl) return;
  const cached = skinImageCache.get(dataUrl);
  if (cached && cached.complete) {
    cb(cached);
    return;
  }
  const img = new Image();
  img.onload = () => {
    skinImageCache.set(dataUrl, img);
    cb(img);
  };
  img.src = dataUrl;
}

function debounce(fn, ms = 120) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

function _drawTexturedTri(ctx, img, sx0, sy0, sx1, sy1, sx2, sy2, x0, y0, x1, y1, x2, y2, shade) {
  const denom = (sx0 - sx2) * (sy1 - sy2) - (sx1 - sx2) * (sy0 - sy2);
  if (Math.abs(denom) < 1e-6) return;
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(x0, y0);
  ctx.lineTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.closePath();
  ctx.clip();

  const a = ((x0 - x2) * (sy1 - sy2) - (x1 - x2) * (sy0 - sy2)) / denom;
  const b = ((y0 - y2) * (sy1 - sy2) - (y1 - y2) * (sy0 - sy2)) / denom;
  const c = ((sx0 - sx2) * (x1 - x2) - (sx1 - sx2) * (x0 - x2)) / denom;
  const d = ((sx0 - sx2) * (y1 - y2) - (sx1 - sx2) * (y0 - y2)) / denom;
  const e = x2 - a * sx2 - c * sy2;
  const f = y2 - b * sx2 - d * sy2;

  ctx.transform(a, b, c, d, e, f);
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(img, 0, 0);
  if (shade > 0.01) {
    ctx.fillStyle = `rgba(0, 0, 0, ${shade.toFixed(2)})`;
    const minX = Math.min(sx0, sx1, sx2) - 0.5;
    const minY = Math.min(sy0, sy1, sy2) - 0.5;
    const maxX = Math.max(sx0, sx1, sx2) + 0.5;
    const maxY = Math.max(sy0, sy1, sy2) + 0.5;
    ctx.fillRect(minX, minY, maxX - minX, maxY - minY);
  }
  ctx.restore();
}

function drawSkinFull(canvas, dataUrl, model = "classic", backOrYaw = false) {
  if (!canvas || !dataUrl) return;
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;

  getCachedImage(dataUrl, (img) => {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const yaw = typeof backOrYaw === "number" ? backOrYaw : (backOrYaw ? Math.PI : -0.45);
    const pitch = typeof state.studioSkinPitch === "number" ? state.studioSkinPitch : 0.14;
    const cosY = Math.cos(yaw), sinY = Math.sin(yaw);
    const cosX = Math.cos(pitch), sinX = Math.sin(pitch);

    const W = canvas.width, H = canvas.height;
    const scale = Math.min(W / 24, H / 38);
    const fov = 95;
    const camZ = 82;
    const cx = W * 0.5, cy = H * 0.52;

    const project = (x, y, z) => {
      // Rotate Y (yaw), then X (pitch)
      const rx = x * cosY - z * sinY;
      const rz1 = x * sinY + z * cosY;
      const ry = y * cosX - rz1 * sinX;
      const rz = y * sinX + rz1 * cosX;
      const k = (fov / (camZ - rz)) * scale;
      return { x: cx + rx * k, y: cy + ry * k, z: rz };
    };

    const faces = [];
    const addBox = (bx, by, bz, bw, bh, bd, u, v, inflate = 0, isOverlay = false) => {
      const hx = bw * 0.5 + inflate, hy = bh * 0.5 + inflate, hz = bd * 0.5 + inflate;
      const pts = [
        project(bx - hx, by - hy, bz + hz), // 0: FTL
        project(bx + hx, by - hy, bz + hz), // 1: FTR
        project(bx + hx, by + hy, bz + hz), // 2: FBR
        project(bx - hx, by + hy, bz + hz), // 3: FBL
        project(bx - hx, by - hy, bz - hz), // 4: BTL
        project(bx + hx, by - hy, bz - hz), // 5: BTR
        project(bx + hx, by + hy, bz - hz), // 6: BBR
        project(bx - hx, by + hy, bz - hz), // 7: BBL
      ];
      // Standard Minecraft UV box layout: [u, v, bw, bh, bd]
      const quads = [
        { idx: [0, 1, 2, 3], uv: [u + bd, v + bd, bw, bh], shade: 0.00 },                 // Front
        { idx: [5, 4, 7, 6], uv: [u + bd + bw + bd, v + bd, bw, bh], shade: 0.18 },       // Back
        { idx: [4, 0, 3, 7], uv: [u, v + bd, bd, bh], shade: 0.14 },                      // Left
        { idx: [1, 5, 6, 2], uv: [u + bd + bw, v + bd, bd, bh], shade: 0.14 },            // Right
        { idx: [4, 5, 1, 0], uv: [u + bd, v, bw, bd], shade: 0.00 },                      // Top
        { idx: [3, 2, 6, 7], uv: [u + bd + bw, v, bw, bd], shade: 0.28 },                 // Bottom
      ];
      for (const q of quads) {
        const p0 = pts[q.idx[0]], p1 = pts[q.idx[1]], p2 = pts[q.idx[2]], p3 = pts[q.idx[3]];
        // Backface culling in screen space (signed area)
        const cross = (p1.x - p0.x) * (p2.y - p0.y) - (p1.y - p0.y) * (p2.x - p0.x);
        if (!isOverlay && cross <= 0) continue;
        const avgZ = (p0.z + p1.z + p2.z + p3.z) * 0.25 + (isOverlay ? 0.08 : 0);
        faces.push({ p0, p1, p2, p3, uv: q.uv, shade: q.shade, z: avgZ });
      }
    };

    const armW = model === "slim" ? 3 : 4;
    const is64 = img.height >= 64;
    const armX = 4 + armW * 0.5;

    // Ground contact shadow
    ctx.fillStyle = "rgba(0, 0, 0, 0.34)";
    ctx.beginPath();
    ctx.ellipse(cx, cy + 16.5 * scale, 7.2 * scale, 1.9 * scale, 0, 0, Math.PI * 2);
    ctx.fill();

    // Base limbs (centered around Y=0 at waist/chest)
    addBox(0, -12, 0, 8, 8, 8, 0, 0, 0, false);                  // Head
    addBox(0, -2, 0, 8, 12, 4, 16, 16, 0, false);                // Torso
    addBox(-armX, -2, 0, armW, 12, 4, 40, 16, 0, false);         // Right Arm
    addBox(armX, -2, 0, armW, 12, 4, is64 ? 32 : 40, is64 ? 48 : 16, 0, false); // Left Arm
    addBox(-2, 10, 0, 4, 12, 4, 0, 16, 0, false);                // Right Leg
    addBox(2, 10, 0, 4, 12, 4, is64 ? 16 : 0, is64 ? 48 : 16, 0, false); // Left Leg

    // 2nd Outer Layers (Hat, Jacket, Sleeves, Pants)
    addBox(0, -12, 0, 8, 8, 8, 32, 0, 0.45, true);               // Hat
    if (is64) {
      addBox(0, -2, 0, 8, 12, 4, 16, 32, 0.28, true);            // Jacket
      addBox(-armX, -2, 0, armW, 12, 4, 40, 32, 0.26, true);     // Right Sleeve
      addBox(armX, -2, 0, armW, 12, 4, 48, 48, 0.26, true);      // Left Sleeve
      addBox(-2, 10, 0, 4, 12, 4, 0, 32, 0.26, true);            // Right Pants
      addBox(2, 10, 0, 4, 12, 4, 0, 48, 0.26, true);             // Left Pants
    }

    faces.sort((a, b) => a.z - b.z);
    for (const f of faces) {
      const [u, v, uw, vh] = f.uv;
      _drawTexturedTri(ctx, img, u, v, u + uw, v, u + uw, v + vh, f.p0.x, f.p0.y, f.p1.x, f.p1.y, f.p2.x, f.p2.y, f.shade);
      _drawTexturedTri(ctx, img, u, v, u + uw, v + vh, u, v + vh, f.p0.x, f.p0.y, f.p2.x, f.p2.y, f.p3.x, f.p3.y, f.shade);
    }
  });
}
function drawSkinHead(canvas, dataUrl) {
  if (!canvas || !dataUrl) return;
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;
  getCachedImage(dataUrl, (img) => {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 8, 8, 8, 8, 0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 40, 8, 8, 8, 0, 0, canvas.width, canvas.height);
  });
}

async function loadOfficialCapes() {
  const sel = $("skin-cape-select");
  if (!sel || !api()) return;
  try {
    const capes = await api().get_official_capes();
    sel.innerHTML = `<option value="">None / Official Only</option>`;
    (capes || []).forEach((c) => {
      const opt = document.createElement("option");
      opt.value = c.id || "";
      opt.textContent = c.alias || c.id || "Cape";
      opt.selected = c.state === "ACTIVE";
      sel.appendChild(opt);
    });
  } catch (_) {}
}

function renderSkinsTab() {
  const st = state.skinsState || {};
  const skinsList = st.items || st.skins || [];
  const selectedId = st.selected_skin_id || st.active_skin_id || "";
  const active = skinsList.find((s) => s.id === selectedId) || skinsList[0];

  if (active) {
    const uri = active.data_uri || active.data_url || "";
    drawSkinFull($("skin-preview-canvas"), uri, active.model, state.studioSkinYaw);
    drawSkinFull($("home-skin-canvas"), uri, active.model, state.homeSkinYaw);
    drawSkinHead($("topbar-skin-head"), uri);
    document.querySelectorAll("#skin-model-seg .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.skinModel === (active.model || "classic"));
    });
  }

  const addonsBar = $("skin-addons-bar");
  if (addonsBar) {
    addonsBar.innerHTML = "";
    const rawAddons = st.addons || {};
    const addonsList = Array.isArray(rawAddons)
      ? rawAddons
      : Object.entries(rawAddons).map(([id, meta]) => ({
          id,
          name: (state.config?.language === "ar" ? meta?.name_ar : meta?.name_en) || meta?.name || id,
        }));
    addonsList.forEach((addon) => {
      const btn = document.createElement("button");
      btn.className = "pill";
      btn.textContent = addon.name;
      btn.onclick = async () => {
        try {
          state.skinsState = await api().apply_skin_addon(addon.id, active?.id || "");
          renderSkinsTab();
          showToast(`Applied addon: ${addon.name}`, "success");
        } catch (err) {
          showToast(err.message || String(err), "error");
        }
      };
      addonsBar.appendChild(btn);
    });
  }

  const grid = $("skins-grid");
  if (!grid) return;
  grid.innerHTML = "";
  skinsList.forEach((skin) => {
    const uri = skin.data_uri || skin.data_url || "";
    const card = document.createElement("div");
    card.className = `skin-card ${skin.id === active?.id ? "active" : ""}`;
    card.innerHTML = `
      <canvas width="72" height="96"></canvas>
      <strong>${escapeHtml(skin.name)}</strong>
      <div class="card-actions" style="margin-top:0">
        <button class="btn-secondary btn-sm" data-act="sel">Use</button>
        ${skinsList.length > 1 ? `<button class="btn-danger" data-act="del">✕</button>` : ""}
      </div>
    `;
    drawSkinFull(card.querySelector("canvas"), uri, skin.model, -0.35);
    card.querySelector('[data-act="sel"]').onclick = async (e) => {
      e.stopPropagation();
      state.skinsState = await api().select_skin(skin.id);
      renderSkinsTab();
    };
    const delBtn = card.querySelector('[data-act="del"]');
    if (delBtn) {
      delBtn.onclick = async (e) => {
        e.stopPropagation();
        state.skinsState = await api().delete_skin(skin.id);
        renderSkinsTab();
      };
    }
    card.onclick = async () => {
      state.skinsState = await api().select_skin(skin.id);
      renderSkinsTab();
    };
    grid.appendChild(card);
  });
}

function wireSkinDragRotation(canvasId, yawKey) {
  const cv = $(canvasId);
  if (!cv) return;
  let dragging = false;
  let lastX = 0;
  let lastY = 0;
  if (typeof state.studioSkinPitch !== "number") state.studioSkinPitch = 0.14;
  cv.addEventListener("pointerdown", (e) => {
    dragging = true;
    lastX = e.clientX;
    lastY = e.clientY;
    cv.setPointerCapture?.(e.pointerId);
  });
  cv.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const dx = e.clientX - lastX;
    const dy = e.clientY - lastY;
    lastX = e.clientX;
    lastY = e.clientY;
    state[yawKey] += dx * 0.018;
    state.studioSkinPitch = Math.max(-0.55, Math.min(0.55, (state.studioSkinPitch || 0.14) + dy * 0.012));
    renderSkinsTab();
  });
  const stop = () => { dragging = false; };
  cv.addEventListener("pointerup", stop);
  cv.addEventListener("pointercancel", stop);
}

function openEditProfileModal(item) {
  state.editProfileId = item.id;
  if ($("edit-prof-name")) $("edit-prof-name").value = item.name || "";
  if ($("edit-prof-version")) $("edit-prof-version").value = item.mc_version || state.config?.last_version || "1.21.4";
  if ($("edit-prof-loader")) $("edit-prof-loader").value = item.loader || "fabric";
  $("profile-edit-modal")?.classList.remove("hidden");
}

function closeEditProfileModal() {
  $("profile-edit-modal")?.classList.add("hidden");
  state.editProfileId = null;
}

function syncLaunchStopButtons(running, versionLabel = "Minecraft") {
  state.gameRunning = Boolean(running);
  document.body.classList.toggle("game-running-idle", state.gameRunning);
  document.body.classList.toggle("game-running", state.gameRunning);
  document.documentElement.dataset.gameRunning = state.gameRunning ? "true" : "false";
  const playBtn = $("btn-play");
  const killBtn = $("btn-kill");
  if (playBtn) {
    playBtn.disabled = state.gameRunning;
    playBtn.classList.toggle("hidden", state.gameRunning);
  }
  if (killBtn) {
    killBtn.disabled = !state.gameRunning;
    killBtn.classList.toggle("hidden", !state.gameRunning);
  }
  if (state.gameRunning) {
    $("launch-dock")?.classList.remove("launching");
    setLauncherStatus("playing", `Playing ${versionLabel}`);
  } else {
    $("launch-dock")?.classList.remove("launching");
    setLauncherStatus("ready", "Ready");
    hideProgress();
  }
}

function setLauncherStatus(mode, label) {
  const pill = $("header-launcher-status");
  if (pill) {
    pill.className = `status-pill ${mode}`;
    pill.innerHTML = `<span class="status-dot"></span><span>${escapeHtml(label)}</span>`;
  }
  if ($("cc-proc-status")) {
    $("cc-proc-status").textContent = mode === "playing" ? "Running" : mode === "launching" ? "Starting..." : "Idle";
  }
}

/* ==========================================================================
   Accounts Tab
   ========================================================================== */
function renderAccounts() {
  const cfg = state.config || {};
  const accounts = cfg.accounts || [];
  const active = accounts.find((a) => a.id === cfg.active_account_id) || accounts[0] || null;

  $("sidebar-acc-name").textContent = active ? active.username : t("no_account", "No account");
  $("sidebar-acc-type").textContent = active
    ? active.type === "official"
      ? t("mode_official", "Official")
      : t("mode_cracked", "Offline / Cracked")
    : t("mode_cracked", "Offline / Cracked");
  $("stage-player-name").textContent = active ? active.username : t("no_account", "No account");
  $("stat-mode").textContent = active?.type === "official" ? "Online" : "Offline";
  const dot = $("topbar-status-dot");
  if (dot) {
    dot.classList.toggle("online", active?.type === "official");
    dot.classList.toggle("offline", active?.type !== "official");
  }

  const list = $("accounts-list");
  if (!list) return;
  list.innerHTML = "";
  accounts.forEach((acc) => {
    const card = document.createElement("div");
    card.className = `account-card ${acc.id === active?.id ? "active" : ""}`;
    card.innerHTML = `
      <div>
        <strong>${escapeHtml(acc.username)}</strong>
        <div class="muted">${acc.type === "official" ? "Official Microsoft" : "Cracked Offline"}</div>
      </div>
      <div class="card-actions" style="margin-top:0">
        <button class="${acc.id === active?.id ? "btn-primary-sm" : "btn-secondary btn-sm"}" data-act="use">${acc.id === active?.id ? "Active" : "Use"}</button>
        ${acc.type === "official" ? `<button class="btn-secondary btn-sm" data-act="refresh">↻</button>` : ""}
        <button class="btn-danger" data-act="del">✕</button>
      </div>
    `;
    card.querySelector('[data-act="use"]').onclick = async () => {
      await api().set_active_account(acc.id);
      await reloadBootstrapConfig();
    };
    const refBtn = card.querySelector('[data-act="refresh"]');
    if (refBtn) {
      refBtn.onclick = async () => {
        try {
          await api().refresh_official_account(acc.id);
          await reloadBootstrapConfig();
          showToast("Microsoft session refreshed.", "success");
        } catch (err) {
          showToast(err.message || String(err), "error");
        }
      };
    }
    card.querySelector('[data-act="del"]').onclick = async () => {
      await api().remove_account(acc.id);
      await reloadBootstrapConfig();
    };
    list.appendChild(card);
  });
}

/* ==========================================================================
   Java & Settings Sync (No RAM or Mode Contradictions)
   ========================================================================== */
function syncJavaAndSettingsUI() {
  const cfg = state.config;
  if (!cfg) return;
  const maxSys = Math.max(2048, state.systemRamMb || 8192);
  const ramMb = cfg.java?.ram_mb || 4096;
  const minRamMb = cfg.java?.min_ram_mb || 1024;

  ["ram-slider", "settings-ram-slider"].forEach((id) => {
    const el = $(id);
    if (el) {
      el.max = String(maxSys);
      el.value = String(Math.min(ramMb, maxSys));
    }
  });
  const gbText = `${(ramMb / 1024).toFixed(1)} GB`;
  if ($("ram-readout")) $("ram-readout").textContent = `${ramMb} MB (${gbText})`;
  if ($("settings-ram-gb")) $("settings-ram-gb").textContent = gbText;
  if ($("stat-ram")) $("stat-ram").textContent = `RAM: ${ramMb} MB`;
  if ($("system-ram-label")) $("system-ram-label").textContent = `${Math.round(maxSys / 1024)} GB`;
  if ($("ram-mid-tick")) $("ram-mid-tick").textContent = `${Math.round(maxSys / 2048)} GB`;
  if ($("ram-max-tick")) $("ram-max-tick").textContent = `${Math.round(maxSys / 1024)} GB`;
  if ($("settings-ram-mid-tick")) $("settings-ram-mid-tick").textContent = `${Math.round(maxSys / 2048)} GB`;
  if ($("settings-ram-max-tick")) $("settings-ram-max-tick").textContent = `${Math.round(maxSys / 1024)} GB`;

  if ($("min-ram-input")) $("min-ram-input").value = String(minRamMb);
  if ($("java-mode-select")) $("java-mode-select").value = cfg.java?.mode || "auto";
  if ($("manual-java-path")) $("manual-java-path").value = cfg.java?.manual_path || "";
  if ($("jvm-args-input")) $("jvm-args-input").value = cfg.java?.jvm_args || "";
  const _normPreset = ["astren_ultra", "obsidian_ultra", "balanced", "low_ram"].includes(cfg.optimization?.jvm_preset) ? (cfg.optimization.jvm_preset === "obsidian_ultra" ? "astren_ultra" : cfg.optimization.jvm_preset) : "astren_ultra";
  if ($("opt-jvm-preset")) $("opt-jvm-preset").value = _normPreset;
  if ($("opt-parallel-input")) $("opt-parallel-input").value = String(cfg.optimization?.parallel_downloads || 12);
  if ($("opt-priority")) $("opt-priority").checked = (cfg.optimization?.process_priority || "high") === "high";
  if ($("opt-autotune")) $("opt-autotune").checked = Boolean(cfg.optimization?.auto_tune_options);
  if ($("opt-lite-ui")) $("opt-lite-ui").checked = Boolean(cfg.optimization?.lite_ui);
  if ($("opt-linux-gamemode")) $("opt-linux-gamemode").checked = Boolean(cfg.optimization?.linux_gamemode);
  if ($("opt-linux-mangohud")) $("opt-linux-mangohud").checked = Boolean(cfg.optimization?.linux_mangohud);
  if ($("opt-linux-dgpu")) $("opt-linux-dgpu").checked = Boolean(cfg.optimization?.linux_discrete_gpu);
  if ($("opt-linux-display")) $("opt-linux-display").value = cfg.optimization?.linux_display_backend || "auto";

  const javaMode = cfg.java?.mode === "manual" ? `Java ${cfg.java?.preferred_version || "Manual"}` : "Java: Auto";
  if ($("stat-java")) $("stat-java").textContent = javaMode;

  if ($("cfg-cf-key")) { $("cfg-cf-key").value = ""; $("cfg-cf-key").placeholder = cfg.api_keys?.curseforge_api_key_configured ? "Configured (stored securely)" : "Optional CurseForge API key"; }
  if ($("cfg-mr-key")) { $("cfg-mr-key").value = ""; $("cfg-mr-key").placeholder = cfg.api_keys?.modrinth_api_key_configured ? "Configured (stored securely)" : "Optional Modrinth API key"; }
  if ($("cfg-ms-client")) { $("cfg-ms-client").value = ""; $("cfg-ms-client").placeholder = cfg.api_keys?.microsoft_client_id_configured ? "Configured (stored securely)" : "Optional Microsoft Client ID"; }
  if ($("cfg-width")) $("cfg-width").value = String(cfg.game?.width || 1280);
  if ($("cfg-height")) $("cfg-height").value = String(cfg.game?.height || 720);
  if ($("cfg-fullscreen")) $("cfg-fullscreen").checked = Boolean(cfg.game?.fullscreen);
  if ($("cfg-borderless-fullscreen")) $("cfg-borderless-fullscreen").checked = Boolean(cfg.game?.borderless_fullscreen);
  if ($("cfg-hide-on-start")) $("cfg-hide-on-start").checked = Boolean(cfg.game?.close_launcher_on_start);
  if ($("cfg-offline-skin-pack")) $("cfg-offline-skin-pack").checked = Boolean(cfg.skins?.apply_offline_pack);

  renderQuickJavaPills();
}

function renderQuickJavaPills() {
  const wrap = $("settings-java-runtimes");
  if (!wrap) return;
  const mode = state.config?.java?.mode || "auto";
  const pref = Number(state.config?.java?.preferred_version || 21);
  wrap.innerHTML = "";

  const autoBtn = document.createElement("button");
  autoBtn.className = `pill ${mode === "auto" ? "active" : ""}`;
  autoBtn.textContent = "Auto (Smart)";
  autoBtn.onclick = async () => {
    await patchConfig({ java: { mode: "auto" } });
    syncJavaAndSettingsUI();
    showToast("Java mode set to Auto.", "success");
  };
  wrap.appendChild(autoBtn);

  [8, 17, 21, 25, 26].forEach((maj) => {
    const btn = document.createElement("button");
    btn.className = `pill ${mode === "manual" && pref === maj ? "active" : ""}`;
    btn.textContent = `Java ${maj}`;
    btn.onclick = () => useJavaMajor(maj);
    wrap.appendChild(btn);
  });
}

async function useJavaMajor(major) {
  const item = state.javaCatalog.find((j) => Number(j.major) === Number(major));
  await patchConfig({
    java: {
      mode: "manual",
      preferred_version: Number(major),
      manual_path: item?.path || state.config?.java?.manual_path || "",
    },
  });
  syncJavaAndSettingsUI();
  renderJavaGrid();
  showToast(`Pinned Java ${major} (Manual Mode).`, "success");
}

async function loadJavaCatalog(force = false) {
  if (!api()) return;
  try {
    const res = await api().get_java_catalog(force);
    state.javaCatalog = res.runtimes || res.catalog || [];
    if ($("java-api-badge")) $("java-api-badge").textContent = res.source || "Adoptium API";
    renderJavaGrid();
  } catch (err) {
    appendConsole(`Java catalog error: ${err.message || err}`, "error");
  }
}

function renderJavaGrid() {
  const grid = $("java-grid");
  if (!grid) return;
  const mode = state.config?.java?.mode || "auto";
  const pref = Number(state.config?.java?.preferred_version || 21);
  grid.innerHTML = "";
  state.javaCatalog.forEach((j) => {
    const card = document.createElement("div");
    card.className = `java-card ${j.installed ? "installed" : ""}`;
    const isPinned = mode === "manual" && pref === Number(j.major);
    card.innerHTML = `
      <div class="panel-header compact" style="margin-bottom:0">
        <strong>Java ${j.major}</strong>
        <span class="pill-tag ${j.installed ? "accent-pill" : ""}">${j.installed ? t("installed_badge", "Installed") : "Adoptium"}</span>
      </div>
      <div class="muted">${escapeHtml(j.recommended_for || "")}</div>
      <div class="card-actions" style="margin-top:auto">
        ${
          j.installed
            ? `<button class="${isPinned ? "btn-primary-sm" : "btn-secondary btn-sm"}" data-act="use">${isPinned ? "Active" : "Pin Runtime"}</button>`
            : `<button class="btn-primary-sm" data-act="dl">${escapeHtml(t("install_btn", "Download"))}</button>`
        }
      </div>
    `;
    const useBtn = card.querySelector('[data-act="use"]');
    if (useBtn) useBtn.onclick = () => useJavaMajor(j.major);
    const dlBtn = card.querySelector('[data-act="dl"]');
    if (dlBtn) {
      dlBtn.onclick = async () => {
        showProgress(`Downloading Java ${j.major}...`, 5);
        await api().install_java_version(j.major);
      };
    }
    grid.appendChild(card);
  });
}

/* ==========================================================================
   Progress, Telemetry & Command Palette
   ========================================================================== */
function showProgress(stage, percent = 0) {
  const card = $("progress-card");
  if (!card) return;
  card.classList.remove("hidden");
  $("progress-stage").textContent = stage;
  $("progress-percent").textContent = `${Math.max(0, Math.min(100, Math.round(percent)))}%`;
  $("progress-fill").style.width = `${Math.max(0, Math.min(100, percent))}%`;
}

function hideProgress() {
  $("progress-card")?.classList.add("hidden");
}

async function pollTelemetry() {
  if (!api() || document.hidden || state.gameRunning) return;
  try {
    const stats = await api().get_system_stats();
    if ($("stat-cpu")) $("stat-cpu").textContent = `CPU: ${stats.cpu_percent}%`;
    if ($("stat-ram-bar")) $("stat-ram-bar").style.width = `${stats.ram_used_percent}%`;
    if ($("stat-free-ram")) $("stat-free-ram").textContent = `Free: ${(stats.free_ram_mb / 1024).toFixed(1)} GB`;
  } catch (_) {}
}


function formatPlaytime(sec) {
  const s = Number(sec || 0);
  if (s < 60) return "";
  const mins = Math.floor(s / 60);
  const hrs = Math.floor(mins / 60);
  return hrs > 0 ? `⏱ ${hrs}h ${mins % 60}m` : `⏱ ${mins}m`;
}

async function openPreflightModal() {
  const modal = $("preflight-modal");
  const list = $("preflight-list");
  if (!modal || !list || !api()) return;
  list.innerHTML = '<div class="muted">Running live diagnostics...</div>';
  modal.classList.remove("hidden");
  try {
    const res = await api().run_preflight_check();
    list.innerHTML = (res.checks || []).map((c) => `
      <div class="preflight-row ${c.status === "ok" ? "ok" : "warn"}">
        <span class="pf-dot">${c.status === "ok" ? "✓" : "!"}</span>
        <div class="pf-body">
          <strong>${escapeHtml(c.title)}</strong>
          <small>${escapeHtml(c.detail)}</small>
        </div>
      </div>
    `).join("");
  } catch (err) {
    list.innerHTML = `<div class="error-inline">${escapeHtml(err.message || String(err))}</div>`;
  }
}

const PALETTE_HANDLERS = {
  launch: () => triggerLaunch(),
  mods: () => switchTab("mods"),
  import_jar: () => $("btn-modhub-import-jar")?.click(),
  open_mods: () => api()?.open_folder("mods"),
  open_instance: () => api()?.open_folder("instance"),
  fps_boost: () => $("btn-ultra-perf")?.click(),
  auto_ram: () => $("btn-play-auto-ram")?.click(),
  modpacks: () => switchTab("modpacks"),
  servers: () => switchTab("servers"),
  preflight: () => openPreflightModal(),
  update: () => switchTab("update"),
  import_profile: () => $("btn-import-profile")?.click(),
  content: () => switchTab("content"),
  clean_cache: () => runTurboOptimize(),
  toggle_theme: async () => { await saveConfigValue("theme", state.config?.theme === "dark" ? "light" : "dark"); applyThemeAndI18n(); },
  toggle_lang: async () => { await saveConfigValue("language", state.config?.language === "ar" ? "en" : "ar"); applyThemeAndI18n(); },
  console: () => switchTab("console"),
};

function openPalette() {
  const list = $("palette-list");
  if (!list) return;

  const renderFiltered = async (query = "") => {
    let matched = [];
    try {
      const res = await api()?.ui_rank_palette(query);
      if (res && Array.isArray(res.items)) matched = res.items;
    } catch (_) {}
    list.innerHTML = "";
    matched.forEach((a) => {
      const btn = document.createElement("button");
      btn.className = "palette-item";
      btn.textContent = a.label;
      btn.onclick = () => {
        closePalette();
        PALETTE_HANDLERS[a.id]?.();
      };
      list.appendChild(btn);
    });
    if (!matched.length) {
      const empty = document.createElement("div");
      empty.className = "muted";
      empty.style.padding = "12px";
      empty.textContent = "No matching quick actions.";
      list.appendChild(empty);
    }
    return matched;
  };

  renderFiltered("");
  $("palette-overlay")?.classList.remove("hidden");
  const searchEl = $("palette-search");
  if (searchEl) {
    searchEl.value = "";
    searchEl.oninput = debounce(() => renderFiltered(searchEl.value), 40);
    searchEl.onkeydown = (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        const first = list.querySelector(".palette-item");
        if (first) first.click();
      }
    };
    setTimeout(() => searchEl.focus(), 20);
  }
}

function closePalette() {
  $("palette-overlay")?.classList.add("hidden");
}

/* ==========================================================================
   Launch & Optimization Helpers
   ========================================================================== */
async function triggerLaunch() {
  if (!api() || state.launching || state.gameRunning) return;
  state.launching = true;
  const mcVer = $("play-version-select")?.value || getActiveInstance().mc_version || "1.21.4";
  const loader = $("play-loader-select")?.value || getActiveInstance().loader || "fabric";
  const server = $("play-server-select")?.value || "";

  $("launch-dock")?.classList.add("launching");
  setLauncherStatus("launching", `Launching ${mcVer}...`);
  showProgress(`Launching Astren Client (${mcVer} • ${loader})...`, 12);
  try {
    await api().launch_game(mcVer, loader, server);
  } catch (err) {
    state.launching = false;
    $("launch-dock")?.classList.remove("launching");
    hideProgress();
    syncLaunchStopButtons(false);
    setLauncherStatus("ready", "Ready");
    showToast(err.message || String(err), "error");
  }
}

async function runTurboOptimize() {
  if (!api()) return;
  try {
    const res = await api().optimize_launcher();
    showToast(`Cleaned ${res.removed_files || 0} temp files (${res.freed_mb || 0} MB freed).`, "success");
    pollTelemetry();
  } catch (err) {
    showToast(err.message || String(err), "error");
  }
}

/* ==========================================================================
   Backend Events Bridge
   ========================================================================== */
window.__onBackendEvent = (eventName, payload = {}) => {
  if (eventName === "log") {
    appendConsole(payload.message || "", payload.level || "info");
  } else if (eventName === "logs_batch") {
    if (Array.isArray(payload)) {
      for (const entry of payload) appendConsole(entry.message || "", entry.level || "info", entry.timestamp);
    }
  } else if (eventName === "downloads_update") {
    if (payload && typeof payload === "object") {
      state.downloadsState = payload;
      const firstActive = (payload.active || [])[0];
      state.activeDownloadId = firstActive ? firstActive.id : "";
      renderDownloadsTab();
    }
  } else if (eventName === "progress_cancelled") {
    state.launching = false;
    state.activeDownloadId = "";
    hideProgress();
    const launchBtn = $("btn-play");
    if (launchBtn) {
      launchBtn.disabled = false;
    }
    showToast(state.config?.language === "ar" ? "تم إلغاء التحميل فوراً." : "Download cancelled.", "warn");
  } else if (eventName === "progress") {
    if (payload?.task_id) state.activeDownloadId = payload.task_id;
    showProgress(payload.stage || "Working...", payload.percent || 0);
  } else if (eventName === "game_state") {
    state.launching = false;
    if (!payload.running) {
      state.liveServer = "";
      updateLiveServerBadge("");
    }
    syncLaunchStopButtons(Boolean(payload.running), payload.version || "Minecraft");
  } else if (eventName === "game_server_changed") {
    state.liveServer = payload?.server || "";
    updateLiveServerBadge(state.liveServer);
  } else if (eventName === "ultra_perf_progress") {
    renderUltraPerfProgress(payload || {});
  } else if (eventName === "ultra_perf_done") {
    handleUltraPerfDone(payload || {});
  } else if (eventName === "launch_result") {
    state.launching = false;
    $("launch-dock")?.classList.remove("launching");
    if (!payload.ok) {
      hideProgress();
      syncLaunchStopButtons(false);
      setLauncherStatus("ready", "Ready");
      if (!payload.cancelled) {
        showToast(payload.error || "Launch failed.", "error");
      }
    } else {
      syncLaunchStopButtons(true, payload.version || "Minecraft");
      showToast(`Minecraft launched (PID ${payload.pid})!`, "success");
      setTimeout(hideProgress, 1800);
    }
  } else if (eventName === "install_complete") {
    hideProgress();
    if (payload.ok) {
      showToast(`Installed ${payload.version_id}`, "success");
      loadVersions(false);
    } else {
      showToast(payload.error || "Install failed.", "error");
    }
  } else if (eventName === "launch_error") {
    state.launching = false;
    syncLaunchStopButtons(false);
    hideProgress();
    showToast(payload.message || payload.error || "Operation failed.", "error");
  } else if (eventName === "playstyle_pack_done") {
    hideProgress();
    const installedCount = (payload.installed || []).length;
    showToast(`${payload.title || "Pro Pack"} ready! (${installedCount} mods installed & tuned)`, "success");
    reloadBootstrapConfig();
    refreshInstanceMods();
  } else if (eventName === "fps_suite_installed") {
    hideProgress();
    if (payload.ok) {
      showToast(`FPS Boost Suite ready: ${(payload.installed || []).length} mods installed!`, "success");
      refreshInstanceMods();
    } else {
      showToast(payload.error || "FPS Suite install failed.", "error");
    }
  } else if (eventName === "content_installed") {
    hideProgress();
    showToast(`Installed ${payload.kind || "pack"}: ${payload.title || payload.filename}`, "success");
    if (state.currentTab === "content") loadContentHub();
  } else if (eventName === "mod_installed") {
    hideProgress();
    if (payload.deps_failed?.length) showToast(`Installed, but required dependencies could not be installed: ${payload.deps_failed.join(", ")}`, "warn");
    const depNote = payload.deps_count ? ` (+${payload.deps_count} required deps)` : "";
    showToast(`Installed mod: ${payload.mod?.title || "Mod"}${depNote}`, "success");
    refreshInstanceMods();
  } else if (eventName === "modpack_installed") {
    hideProgress();
    if (payload.ok) {
      showToast(`Modpack installed: ${payload.instance?.name || ""}`, "success");
      reloadBootstrapConfig();
    } else {
      showToast(payload.error || "Modpack install failed.", "error");
    }
  } else if (eventName === "java_installed") {
    hideProgress();
    if (payload.ok) {
      showToast(`Java ${payload.major} installed!`, "success");
      loadJavaCatalog(true);
    } else {
      showToast(payload.error || "Java download failed.", "error");
    }
  } else if (eventName === "crash_diagnosis") {
    state.activeCrashAction = payload.action_id || "open_console";
    if ($("crash-title")) $("crash-title").textContent = payload.title || "Minecraft Crashed";
    if ($("crash-advice")) $("crash-advice").textContent = payload.advice || "";
    if ($("btn-crash-action")) $("btn-crash-action").textContent = payload.action_label || "Inspect Console";
    $("crash-banner")?.classList.remove("hidden");
  } else if (eventName === "microsoft_login_done") {
    $("ms-device-box")?.classList.add("hidden");
    if (payload.ok) {
      showToast(`Linked Microsoft account: ${payload.account?.username || ""}`, "success");
      reloadBootstrapConfig();
    } else if (!payload.cancelled) {
      showToast(payload.error || "Microsoft sign-in failed.", "error");
    }
  }
};

/* ==========================================================================
   Event Wiring & Bootstrap
   ========================================================================== */
function wireEvents() {
  // v4.0 Quick Header Controls & Smart Crash Doctor
  $("btn-quick-lang").onclick = async () => {
    const next = state.config?.language === "ar" ? "en" : "ar";
    await saveConfigValue("language", next);
    applyThemeAndI18n();
  };
  $("btn-quick-theme").onclick = async () => {
    const next = state.config?.theme === "dark" ? "light" : "dark";
    await saveConfigValue("theme", next);
    applyThemeAndI18n();
  };
  $("btn-crash-dismiss").onclick = () => $("crash-banner")?.classList.add("hidden");
  $("btn-crash-action").onclick = async () => {
    $("crash-banner")?.classList.add("hidden");
    const act = state.activeCrashAction;
    if (act === "auto_ram") {
      $("btn-auto-ram")?.click();
    } else if (act === "java_auto") {
      await patchConfig({ java: { mode: "auto" } });
      syncJavaAndSettingsUI();
      showToast("Switched Java to Auto Smart-Match.", "success");
    } else if (act === "fix_vulkan_x11") {
      await saveConfigValue("optimization.linux_display_backend", "x11");
      syncJavaAndSettingsUI();
      showToast("Applied X11 / XWayland Vulkan Fix! Click Launch Astren.", "success");
    } else if (act === "reset_jvm") {
      await saveConfigValue("optimization.jvm_preset", "astren_ultra");
      syncJavaAndSettingsUI();
      showToast("JVM Preset reset to Astren Ultra FPS.", "success");
    } else if (act === "heal_dynamic_fps") {
      try {
        const res = await api().heal_dynamic_fps_config();
        showToast(
          res && res.migrated
            ? "Dynamic FPS config repaired (HIDDEN → INVISIBLE). Press Launch again."
            : "Dynamic FPS config is already up to date.",
          "success"
        );
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    } else if (act === "open_boost") {
      switchTab("boost");
    } else if (act === "open_accounts") {
      switchTab("accounts");
    } else {
      switchTab("console");
    }
  };
  $("btn-home-flip-skin").onclick = () => {
    state.homeSkinYaw += Math.PI;
    renderSkinsTab();
  };
  wireSkinDragRotation("home-skin-canvas", "homeSkinYaw");
  wireSkinDragRotation("skin-preview-canvas", "studioSkinYaw");
  $("btn-close-edit-profile").onclick = closeEditProfileModal;
  $("profile-edit-modal").onclick = (e) => {
    if (e.target.id === "profile-edit-modal") closeEditProfileModal();
  };
  $("btn-save-edit-profile").onclick = async () => {
    if (!state.editProfileId) return;
    try {
      await api().update_instance(
        state.editProfileId,
        ($("edit-prof-version").value || "").trim(),
        $("edit-prof-loader").value || "vanilla"
      );
      closeEditProfileModal();
      await reloadBootstrapConfig();
      showToast("Profile updated!", "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-boost-auto-ram").onclick = () => $("btn-auto-ram")?.click();
  $("btn-backup-profile").onclick = async () => {
    try {
      const res = await api().backup_instance();
      showToast(`Backup saved: ${res.filename} (${res.files} files, ${res.size_kb} KB)`, "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  if ($("btn-ping-all-servers")) {
    $("btn-ping-all-servers").onclick = async () => {
      showToast(t("servers_ping_all", "Ping All Servers") + "...", "info");
      try {
        state.serverPings = await api().ping_all_servers();
        renderPartnerServers();
        renderFeaturedServers();
        renderServers();
        showToast("Server ping complete.", "success");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
  }
  if ($("btn-srv-direct-connect")) {
    const doDirectConnect = async () => {
      const rawIp = ($("srv-direct-ip-input")?.value || "").trim();
      if (!rawIp) {
        showToast("Enter a server IP first.", "error");
        return;
      }
      try {
        await api().add_server(rawIp.split(":")[0], rawIp, "Direct");
        await reloadBootstrapConfig();
        await saveConfigValue("quick_join_server", rawIp);
        renderPlayTab();
        renderServers();
        renderPartnerServers();
        renderFeaturedServers();
        showToast(`Connecting to ${rawIp}...`, "info");
        switchTab("play");
        const launchBtn = $("btn-play");
        if (launchBtn && !launchBtn.disabled) launchBtn.click();
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
    $("btn-srv-direct-connect").onclick = doDirectConnect;
    $("srv-direct-ip-input").onkeydown = (e) => { if (e.key === "Enter") doDirectConnect(); };
  }
  document.querySelectorAll("#modhub-quick-pills .pill").forEach((pill) => {
    pill.onclick = () => {
      document.querySelectorAll("#modhub-quick-pills .pill").forEach((p) => p.classList.toggle("active", p === pill));
      if ($("modpack-type-filter") && pill.dataset.qtype) $("modpack-type-filter").value = pill.dataset.qtype;
      if (pill.dataset.qcat) { state.modpackCategory = pill.dataset.qcat === "all" ? "" : pill.dataset.qcat; document.querySelectorAll("#modpack-category-pills .pill").forEach((c) => c.classList.toggle("active", (c.dataset.cat || "") === state.modpackCategory)); }
      searchModpacks(false);
    };
  });
  if ($("featured-servers-search")) {
    $("featured-servers-search").oninput = debounce(renderFeaturedServers, 100);
  }
  document.querySelectorAll("#servers-category-pills .pill").forEach((pill) => {
    pill.onclick = () => {
      state.serverCategory = pill.dataset.srvCat || "all";
      document.querySelectorAll("#servers-category-pills .pill").forEach((p) => {
        p.classList.toggle("active", p === pill);
      });
      renderFeaturedServers();
    };
  });
  if ($("btn-ping-servers")) $("btn-ping-servers").onclick = async () => {
    showToast("Pinging servers...", "info");
    try {
      state.serverPings = await api().ping_servers();
      renderServers();
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("mods-search-input").oninput = debounce(renderModsManagerList, 120);
  $("skin-cape-select").onchange = async (e) => {
    try {
      await api().set_official_cape(e.target.value);
      showToast(e.target.value ? "Official cape updated!" : "Official cape hidden.", "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-cancel-ms-login").onclick = async () => {
    await api().cancel_microsoft_login();
    $("ms-device-box")?.classList.add("hidden");
    $("ms-manual-wrap")?.classList.add("hidden");
    showToast("Microsoft sign-in cancelled.", "info");
  };
  $("console-search").oninput = debounce(renderConsoleBox, 120);
  document.querySelectorAll("#console-level-pills .pill").forEach((p) => {
    p.onclick = () => {
      state.consoleLevelFilter = p.dataset.logLevel || "all";
      document.querySelectorAll("#console-level-pills .pill").forEach((x) => x.classList.toggle("active", x === p));
      renderConsoleBox();
    };
  });
  $("btn-export-diagnostics").onclick = async () => {
    try {
      const result = await api().export_diagnostics();
      const copied = await copyTextToClipboard(result.path);
      showToast(`Diagnostics saved: ${result.filename}. Review before sharing.${copied ? " Path copied." : ""}`, "success");
      try { await api().open_folder("diagnostics"); } catch (_) { /* ZIP was already saved. */ }
    } catch (err) { showToast(`Could not export diagnostics: ${err.message || err}`, "error"); }
  };
  $("btn-copy-console").onclick = async () => {
    const text = state.consoleLogs.map((l) => l.text).join("\n");
    const ok = await copyTextToClipboard(text);
    showToast(ok ? "Console logs copied to clipboard!" : "Could not access clipboard — select text manually.", ok ? "success" : "warn");
  };

  // Navigation
  document.querySelectorAll("#nav-list .rail-btn").forEach((btn) => {
    btn.onclick = () => switchTab(btn.dataset.tab);
  });

  // Command Palette & Shortcuts
  $("btn-open-palette").onclick = openPalette;
  if ($("btn-close-preflight")) $("btn-close-preflight").onclick = () => $("preflight-modal")?.classList.add("hidden");
  if ($("preflight-modal")) $("preflight-modal").onclick = (e) => { if (e.target.id === "preflight-modal") $("preflight-modal").classList.add("hidden"); };
  if ($("btn-preflight-recheck")) $("btn-preflight-recheck").onclick = openPreflightModal;
  if ($("btn-preflight-hyperdrive")) {
    $("btn-preflight-hyperdrive").onclick = async () => {
      $("preflight-modal")?.classList.add("hidden");
      $("btn-ultra-perf")?.click();
    };
  }
  if ($("btn-import-profile")) {
    $("btn-import-profile").onclick = async () => {
      if (!api()) return;
      try {
        const res = await api().pick_and_import_profile();
        if (res && !res.cancelled) {
          await reloadBootstrapConfig();
          showToast(`Imported profile "${res.instance?.name || ""}" (${res.extracted_files || 0} files)!`, "success");
        }
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
  }
  $("btn-close-palette").onclick = closePalette;
  $("palette-overlay").onclick = (e) => {
    if (e.target.id === "palette-overlay") closePalette();
  };
  document.addEventListener("keydown", (e) => {
    const tag = (e.target?.tagName || "").toLowerCase();
    const typing = tag === "input" || tag === "textarea" || tag === "select";
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openPalette();
    } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      triggerLaunch();
    } else if (e.altKey && !typing) {
      const altTabs = { "1": "play", "2": "mods", "3": "modpacks", "4": "servers", "5": "boost", "6": "settings" };
      if (altTabs[e.key]) {
        e.preventDefault();
        switchTab(altTabs[e.key]);
      }
    } else if (e.key === "Escape") {
      closePalette();
      closeModpackModal();
      closeProfileWizard();
      $("launch-config-drawer")?.classList.add("hidden");
    }
  });

  $("btn-hide-progress").onclick = async () => {
    const activeCount = state.downloadsState?.active_count || 0;
    if (activeCount > 0 || state.activeDownloadId) {
      try {
        await api().cancel_download(state.activeDownloadId || "");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    }
    hideProgress();
  };
  if ($("btn-open-downloads-bar")) {
    $("btn-open-downloads-bar").onclick = () => switchTab("downloads");
  }
  if ($("btn-cancel-all-downloads")) {
    $("btn-cancel-all-downloads").onclick = async () => {
      try {
        await api().cancel_all_downloads();
        hideProgress();
        renderDownloadsTab();
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
  }
  if ($("btn-clear-finished-downloads")) {
    $("btn-clear-finished-downloads").onclick = async () => {
      try {
        await api().clear_finished_downloads();
        state.downloadsState = await api().get_downloads_state();
        renderDownloadsTab();
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
  }
  if ($("downloads-workers-select")) {
    $("downloads-workers-select").onchange = async (e) => {
      try {
        const res = await api().set_parallel_downloads(Number(e.target.value) || 8);
        if (res?.state) state.downloadsState = res.state;
        renderDownloadsTab();
        showToast(`Parallel download connections set to ${res?.workers || 8}x.`, "success");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
  }

  // Play Controls
  $("play-instance-select").onchange = (e) => selectInstance(e.target.value);
  $("play-version-select").onchange = async (e) => {
    const inst = getActiveInstance();
    await api().update_instance(inst.id, e.target.value, $("play-loader-select").value);
    await reloadBootstrapConfig();
  };
  $("play-loader-select").onchange = async (e) => {
    const inst = getActiveInstance();
    await api().update_instance(inst.id, $("play-version-select").value, e.target.value);
    await reloadBootstrapConfig();
  };
  if ($("play-server-select")) $("play-server-select").onchange = async (e) => {
    await saveConfigValue("quick_join_server", e.target.value);
    renderServers();
  };
  document.querySelectorAll("#home-loader-pills .pill").forEach((pill) => {
    pill.onclick = async () => {
      const loader = pill.dataset.loaderPill;
      $("play-loader-select").value = loader;
      const inst = getActiveInstance();
      await api().update_instance(inst.id, $("play-version-select").value, loader);
      await reloadBootstrapConfig();
    };
  });
  $("btn-install-loader").onclick = async () => {
    const mcVer = $("play-version-select").value || "1.21.4";
    const loader = $("play-loader-select").value || "fabric";
    showProgress(`Installing ${loader} for ${mcVer}...`, 10);
    await api().install_version(mcVer, loader);
  };
  $("btn-play").onclick = triggerLaunch;
  $("btn-kill").onclick = async () => {
    await api().kill_game();
    showToast("Game process stopped.", "info");
  };
  $("btn-open-inst-folder").onclick = () => api()?.open_folder("instance");
  const doHomeQuickJoin = async () => {
    const ip = ($("home-quick-ip")?.value || "").trim();
    if (!ip) {
      showToast("Enter a server IP first (e.g. blocksmc.com).", "error");
      return;
    }
    await saveConfigValue("quick_join_server", ip);
    if ($("play-server-select")) {
      if (![...$("play-server-select").options].some((o) => o.value === ip)) {
        const opt = document.createElement("option");
        opt.value = ip;
        opt.textContent = ip;
        $("play-server-select").appendChild(opt);
      }
      $("play-server-select").value = ip;
    }
    showToast(`Launching directly into ${ip}...`, "info");
    triggerLaunch();
  };
  if ($("btn-home-quick-join")) $("btn-home-quick-join").onclick = doHomeQuickJoin;
  if ($("home-quick-ip")) {
    $("home-quick-ip").onkeydown = (e) => { if (e.key === "Enter") doHomeQuickJoin(); };
  }
  document.querySelectorAll("[data-playstyle-pack]").forEach((card) => {
    card.onclick = async () => {
      const packId = card.dataset.playstylePack;
      const inst = getActiveInstance();
      const mcVer = $("play-version-select")?.value || inst.mc_version || "1.21.4";
      const loader = $("play-loader-select")?.value || inst.loader || "fabric";
      showProgress(`Installing ${packId.replace("_", " ").toUpperCase()} Pack for MC ${mcVer}...`, 15);
      try {
        await api().install_playstyle_pack(packId, mcVer, loader);
      } catch (err) {
        hideProgress();
        showToast(err.message || String(err), "error");
      }
    };
  });
  if ($("btn-hero-mods")) {
    $("btn-hero-mods").onclick = () => switchTab("mods");
  }
  if ($("btn-open-mods-folder")) {
    $("btn-open-mods-folder").onclick = () => api()?.open_folder("mods");
  }
  if ($("btn-modhub-open-mods")) {
    $("btn-modhub-open-mods").onclick = () => api()?.open_folder("mods");
  }
  if ($("btn-modhub-import-jar")) {
    $("btn-modhub-import-jar").onclick = async () => {
      try {
        const res = await api().pick_and_import_mod();
        if (res?.cancelled) return;
        showToast(`Imported ${res?.imported || "mod"} into active profile!`, "success");
        await reloadBootstrapConfig();
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
  }
  if ($("play-ram-select")) {
    $("play-ram-select").onchange = async (e) => {
      const mb = Number(e.target.value) || 4096;
      await saveConfigValue("java.ram_mb", mb);
      renderPlayTab();
      showToast(`Allocated RAM set to ${(mb / 1024).toFixed(1)} GB.`, "success");
    };
  }
  if ($("btn-play-auto-ram")) {
    $("btn-play-auto-ram").onclick = async () => {
      try {
        const res = await api().auto_tune_ram();
        await reloadBootstrapConfig();
        const mb = Number(res?.recommended_mb || state.config?.java?.ram_mb || 4096);
        showToast(`RAM auto-tuned to ${(mb / 1024).toFixed(1)} GB for your system.`, "success");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
  }
  if ($("play-preset-select")) {
    $("play-preset-select").onchange = async (e) => {
      await saveConfigValue("optimization.jvm_preset", e.target.value);
      renderPlayTab();
      showToast(`Performance mode switched to ${e.target.value.replace(/_/g, " ").toUpperCase()}.`, "success");
    };
  }
  if ($("play-fullscreen-toggle")) {
    $("play-fullscreen-toggle").onchange = async (e) => {
      await saveConfigValue("game.fullscreen", Boolean(e.target.checked));
      showToast(e.target.checked ? "Fullscreen launch enabled." : "Windowed launch enabled.", "info");
    };
  }
  if ($("modpack-mc-filter")) {
    $("modpack-mc-filter").onkeydown = (e) => {
      if (e.key === "Enter") {
        state.modpackOffset = 0;
        searchModpacks(false);
      }
    };
  }
  $("btn-create-profile").onclick = async () => {
    const name = ($("new-profile-name").value || "").trim();
    try {
      await api().create_instance(name, $("play-version-select").value || "1.21.4", $("play-loader-select").value || "fabric");
      $("new-profile-name").value = "";
      await reloadBootstrapConfig();
      showToast(`Created profile: ${name}`, "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };

  // Boost & Mods Tab (Adaptive Hardware Tiers + Linux Boost)
  $("btn-tier-auto").onclick = () => applyHardwareTier("auto");
  $("btn-tier-low").onclick = () => applyHardwareTier("low");
  $("btn-tier-medium").onclick = () => applyHardwareTier("medium");
  $("btn-tier-high").onclick = () => applyHardwareTier("high");
  $("opt-lite-ui").onchange = async (e) => {
    await saveConfigValue("optimization.lite_ui", e.target.checked);
    applyThemeAndI18n();
  };
  $("opt-linux-gamemode").onchange = (e) => saveConfigValue("optimization.linux_gamemode", e.target.checked);
  $("opt-linux-mangohud").onchange = (e) => saveConfigValue("optimization.linux_mangohud", e.target.checked);
  $("opt-linux-dgpu").onchange = (e) => saveConfigValue("optimization.linux_discrete_gpu", e.target.checked);
  if ($("opt-linux-display")) $("opt-linux-display").onchange = (e) => saveConfigValue("optimization.linux_display_backend", e.target.value);
  $("btn-auto-ram").onclick = async () => {
    try {
      const res = await api().auto_tune_ram();
      state.config = res.config;
      syncJavaAndSettingsUI();
      showToast(`Optimal RAM set to ${res.recommended_mb} MB (Xms ${res.min_mb} MB).`, "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };

  $("btn-install-fps-suite").onclick = async () => {
    const inst = getActiveInstance();
    showProgress("Installing 1-Click FPS Boost Suite...", 8);
    await api().install_fps_boost_suite(inst.mc_version || "1.21.4", inst.loader || "fabric");
  };
  $("btn-boost-clean-cache").onclick = runTurboOptimize;
  $("btn-turbo-optimize").onclick = runTurboOptimize;
  $("btn-apply-pro-options").onclick = async () => {
    const res = await api().optimize_game_options_now(false);
    showToast(`Applied Pro FPS options (${res.keys || 0} tuned, backup saved).`, "success");
  };
  $("btn-apply-extreme-options").onclick = async () => {
    const res = await api().optimize_game_options_now(true);
    showToast(`Applied Extreme Potato-PC options (${res.keys || 0} tuned).`, "success");
  };
  if ($("btn-add-server")) $("btn-add-server").onclick = async () => {
    try {
      await api().add_server($("srv-name-input").value, $("srv-addr-input").value, "Custom");
      $("srv-name-input").value = "";
      $("srv-addr-input").value = "";
      await reloadBootstrapConfig();
      renderServers();
      showToast("Server added.", "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-refresh-mods").onclick = refreshInstanceMods;
  document.querySelectorAll("#mods-filter-pills .pill").forEach((pill) => {
    pill.onclick = () => {
      state.modsFilter = pill.dataset.modFilter || "all";
      document.querySelectorAll("#mods-filter-pills .pill").forEach((p) => p.classList.toggle("active", p === pill));
      renderModsManagerList();
    };
  });
  if ($("btn-enable-all-mods")) {
    $("btn-enable-all-mods").onclick = async () => {
      const res = await api().set_all_instance_mods_enabled(true);
      if (Array.isArray(res)) state.instanceMods = res;
      renderModsManagerList();
      showToast("Enabled all mods.", "success");
    };
  }
  if ($("btn-disable-all-mods")) {
    $("btn-disable-all-mods").onclick = async () => {
      const res = await api().set_all_instance_mods_enabled(false);
      if (Array.isArray(res)) state.instanceMods = res;
      renderModsManagerList();
      showToast("Disabled all mods.", "info");
    };
  }
  if ($("btn-check-mod-updates")) {
    $("btn-check-mod-updates").onclick = async () => {
      showToast("Checking Modrinth for mod updates...", "info");
      try {
        const res = await api().check_mod_updates();
        state.modUpdates = res || {};
        const count = Object.values(state.modUpdates).filter((u) => u && u.update_available).length;
        renderModsManagerList();
        if (state.modpacks.length) renderModpacksGrid();
        showToast(count > 0 ? `${count} mod update(s) available!` : "All tracked mods are up to date!", count > 0 ? "success" : "info");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
  }
  $("btn-open-mods-dir").onclick = () => api()?.open_folder("mods");

  // Versions Tab
  $("btn-refresh-mojang").onclick = () => loadVersions(true);
  $("version-search").oninput = debounce(renderVersionsList, 120);
  $("version-sort").onchange = renderVersionsList;
  if ($("version-loader-pick")) $("version-loader-pick").onchange = renderVersionsList;
  document.querySelectorAll("#version-era-filters .pill").forEach((p) => {
    p.onclick = () => {
      state.versionEra = p.dataset.vera;
      document.querySelectorAll("#version-era-filters .pill").forEach((x) => x.classList.toggle("active", x === p));
      renderVersionsList();
    };
  });
  document.querySelectorAll("#version-filters .pill").forEach((p) => {
    p.onclick = () => {
      state.versionFilter = p.dataset.vtype;
      document.querySelectorAll("#version-filters .pill").forEach((x) => x.classList.toggle("active", x === p));
      renderVersionsList();
    };
  });
  $("btn-load-more-versions").onclick = () => {
    state.versionLimit += 60;
    renderVersionsList();
  };

  // Modpacks Tab
  document.querySelectorAll("#modpack-source-tabs .seg-btn").forEach((b) => {
    b.onclick = () => {
      state.modpackSource = b.dataset.source;
      document.querySelectorAll("#modpack-source-tabs .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
      searchModpacks(false);
    };
  });
  $("btn-search-modpacks").onclick = () => searchModpacks(false);
  if ($("modpack-sort-filter")) $("modpack-sort-filter").onchange = () => searchModpacks(false);
  if ($("modpack-category-pills")) {
    $("modpack-category-pills").querySelectorAll("[data-mp-cat]").forEach((btn) => {
      btn.onclick = () => {
        state.modpackCategory = btn.dataset.mpCat || "all";
        $("modpack-category-pills").querySelectorAll("[data-mp-cat]").forEach((b) => b.classList.toggle("active", b === btn));
        searchModpacks(false);
      };
    });
  }
  if ($("btn-match-profile-filters")) {
    $("btn-match-profile-filters").onclick = () => {
      const inst = getActiveInstance();
      const mc = inst.mc_version || state.config?.last_version || "";
      const ldr = (inst.loader || state.config?.last_loader || "all").toLowerCase();
      if ($("modpack-mc-filter")) $("modpack-mc-filter").value = mc;
      if ($("modpack-loader-filter")) $("modpack-loader-filter").value = ["fabric", "forge", "neoforge", "quilt"].includes(ldr) ? ldr : "all";
      syncModhubTargetBar();
      searchModpacks(false);
      showToast(`Matched filters to ${inst.name || "Active Profile"} (MC ${mc || "Any"})`, "info");
    };
  }
  $("modpack-search").onkeydown = (e) => {
    if (e.key === "Enter") searchModpacks(false);
  };
  $("btn-load-more-modpacks").onclick = () => {
    state.modpackOffset += 20;
    searchModpacks(true);
  };

  // Skins Tab
  $("btn-flip-skin").onclick = () => {
    state.studioSkinYaw += Math.PI;
    renderSkinsTab();
  };
  document.querySelectorAll("#skin-model-seg .seg-btn").forEach((b) => {
    b.onclick = async () => {
      const id = state.skinsState?.selected_skin_id || state.skinsState?.active_skin_id;
      if (!id) return;
      state.skinsState = await api().set_skin_model(id, b.dataset.skinModel);
      renderSkinsTab();
    };
  });
  $("cfg-offline-skin-pack").onchange = (e) => saveConfigValue("skins.apply_offline_pack", e.target.checked);
  $("btn-apply-skin").onclick = async () => {
    try {
      const res = await api().apply_active_skin("");
      $("skin-status-msg").textContent = res.message || "Skin applied!";
      showToast(res.message || "Skin applied!", "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-sync-official-skin").onclick = async () => {
    try {
      state.skinsState = await api().sync_official_skin();
      renderSkinsTab();
      showToast("Official skin synced.", "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-install-csl").onclick = async () => {
    try {
      const res = await api().install_skin_mod_addon();
      showToast(`Installed ${res.filename}`, "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-open-skins-dir").onclick = () => api()?.open_folder("skins");
  $("btn-reset-skin").onclick = async () => {
    try {
      await api().reset_official_skin();
      showToast("Official skin reset.", "info");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-skin-import-user").onclick = async () => {
    try {
      state.skinsState = await api().import_skin_user($("skin-import-input").value);
      renderSkinsTab();
      showToast("Skin imported from player!", "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-skin-import-url").onclick = async () => {
    try {
      state.skinsState = await api().import_skin_url($("skin-import-input").value, "classic");
      renderSkinsTab();
      showToast("Skin imported from URL!", "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-skin-import-file").onclick = async () => {
    try {
      const res = await api().pick_and_import_skin_file("classic");
      if (!res.cancelled && res.state) {
        state.skinsState = res.state;
        renderSkinsTab();
        showToast("PNG skin imported!", "success");
      }
    } catch (_) {
      $("skin-file-fallback").click();
    }
  };
  $("skin-file-fallback").onchange = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        state.skinsState = await api().import_skin_base64(file.name.replace(/\.png$/i, ""), reader.result, "classic");
        renderSkinsTab();
        showToast("PNG skin imported!", "success");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
    reader.readAsDataURL(file);
  };

  // Accounts Tab
  $("btn-add-cracked").onclick = async () => {
    const errEl = $("cracked-error-msg");
    errEl.classList.add("hidden");
    try {
      await api().add_cracked_account($("cracked-username-input").value);
      $("cracked-username-input").value = "";
      await reloadBootstrapConfig();
      showToast("Cracked account added!", "success");
    } catch (err) {
      errEl.textContent = err.message || String(err);
      errEl.classList.remove("hidden");
    }
  };
  $("btn-microsoft-login").onclick = async () => {
    try {
      const res = await api().start_microsoft_login("");
      $("ms-auth-status").textContent = "Complete sign-in in the Microsoft window...";
      if (res.mode === "browser") $("ms-manual-wrap").classList.remove("hidden");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-microsoft-device-login").onclick = async () => {
    try {
      const res = await api().start_microsoft_device_login("");
      $("ms-device-code").textContent = res.user_code || "----";
      $("ms-device-box").classList.remove("hidden");
      try { await navigator.clipboard?.writeText(res.user_code || ""); } catch {}
      showToast(state.config?.language === "ar" ? `تم نسخ الكود (${res.user_code}) — الصقه في microsoft.com/link` : `Code ${res.user_code} copied! Paste it at microsoft.com/link`, "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-copy-device-code").onclick = () => {
    navigator.clipboard?.writeText($("ms-device-code").textContent || "");
    showToast("Code copied!", "success");
  };
  $("btn-ms-manual-finish").onclick = async () => {
    try {
      await api().finish_microsoft_login_manual($("ms-manual-url").value);
      $("ms-manual-wrap").classList.add("hidden");
      await reloadBootstrapConfig();
      showToast("Microsoft account linked!", "success");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };

  // Java & RAM Controls
  const onRamChange = async (val) => {
    const mb = Number(val);
    const minRam = Math.min(Number($("min-ram-input")?.value || 1024), mb);
    await patchConfig({ java: { ram_mb: mb, min_ram_mb: minRam } });
    syncJavaAndSettingsUI();
  };
  $("ram-slider").oninput = (e) => {
    const mb = Number(e.target.value);
    $("ram-readout").textContent = `${mb} MB (${(mb / 1024).toFixed(1)} GB)`;
    $("settings-ram-gb").textContent = `${(mb / 1024).toFixed(1)} GB`;
    $("settings-ram-slider").value = String(mb);
  };
  $("ram-slider").onchange = (e) => onRamChange(e.target.value);
  $("settings-ram-slider").oninput = (e) => {
    const mb = Number(e.target.value);
    $("ram-readout").textContent = `${mb} MB (${(mb / 1024).toFixed(1)} GB)`;
    $("settings-ram-gb").textContent = `${(mb / 1024).toFixed(1)} GB`;
    $("ram-slider").value = String(mb);
  };
  $("settings-ram-slider").onchange = (e) => onRamChange(e.target.value);

  $("min-ram-input").onchange = async (e) => {
    await saveConfigValue("java.min_ram_mb", Number(e.target.value));
    syncJavaAndSettingsUI();
  };
  $("java-mode-select").onchange = async (e) => {
    await saveConfigValue("java.mode", e.target.value);
    syncJavaAndSettingsUI();
    renderJavaGrid();
  };
  $("manual-java-path").onchange = (e) => saveConfigValue("java.manual_path", e.target.value);
  $("jvm-args-input").onchange = (e) => saveConfigValue("java.jvm_args", e.target.value);
  $("opt-jvm-preset").onchange = async (e) => {
    await saveConfigValue("optimization.jvm_preset", e.target.value);
    renderPlayTab();
  };
  $("opt-parallel-input").onchange = async (e) => {
    await saveConfigValue("optimization.parallel_downloads", Number(e.target.value));
    syncJavaAndSettingsUI();
  };
  $("opt-priority").onchange = (e) => saveConfigValue("optimization.process_priority", e.target.checked ? "high" : "normal");
  $("opt-autotune").onchange = (e) => saveConfigValue("optimization.auto_tune_options", e.target.checked);
  $("btn-refresh-java").onclick = () => loadJavaCatalog(true);

  // Settings Tab
  document.querySelectorAll("[data-theme-val]").forEach((b) => {
    b.onclick = async () => {
      await saveConfigValue("theme", b.dataset.themeVal);
      applyThemeAndI18n();
    };
  });
  document.querySelectorAll("[data-lang-val]").forEach((b) => {
    b.onclick = async () => {
      await saveConfigValue("language", b.dataset.langVal);
      applyThemeAndI18n();
    };
  });
  $("cfg-cf-key").onchange = (e) => saveConfigValue("api_keys.curseforge_api_key", e.target.value);
  $("cfg-mr-key").onchange = (e) => saveConfigValue("api_keys.modrinth_api_key", e.target.value);
  $("cfg-ms-client").onchange = (e) => saveConfigValue("api_keys.microsoft_client_id", e.target.value);
  $("cfg-width").onchange = (e) => saveConfigValue("game.width", Number(e.target.value));
  $("cfg-height").onchange = (e) => saveConfigValue("game.height", Number(e.target.value));
  $("cfg-fullscreen").onchange = (e) => saveConfigValue("game.fullscreen", e.target.checked);
  if ($("cfg-borderless-fullscreen")) $("cfg-borderless-fullscreen").onchange = (e) => saveConfigValue("game.borderless_fullscreen", e.target.checked);
  $("cfg-hide-on-start").onchange = (e) => saveConfigValue("game.close_launcher_on_start", e.target.checked);

  $("btn-test-apis").onclick = async () => {
    const row = $("api-status-row");
    row.innerHTML = `<span class="muted">Testing APIs...</span>`;
    try {
      const res = await api().test_apis();
      row.innerHTML = "";
      Object.entries(res).forEach(([k, v]) => {
        const pill = document.createElement("span");
        pill.className = `pill-tag ${v.ok ? "accent-pill" : ""}`;
        pill.textContent = `${k}: ${v.ok ? `OK (${v.latency_ms || 0}ms)` : v.status}`;
        row.appendChild(pill);
      });
    } catch (err) {
      row.innerHTML = `<span class="error-inline">${escapeHtml(err.message || String(err))}</span>`;
    }
  };

  $("btn-clear-console").onclick = () => {
    state.consoleLogs = [];
    $("console-box").innerHTML = "";
  };

  // First-Run Wizard
  $("btn-reopen-wizard").onclick = () => $("wizard-overlay").classList.remove("hidden");
  document.querySelectorAll("#wizard-mode .seg-btn").forEach((b) => {
    b.onclick = () => {
      const mode = b.dataset.modeVal;
      document.querySelectorAll("#wizard-mode .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
      $("wizard-cracked-box").classList.toggle("hidden", mode !== "cracked");
      $("wizard-official-box").classList.toggle("hidden", mode !== "official");
    };
  });
  $("btn-wizard-ms-login").onclick = async () => {
    try {
      await api().start_microsoft_login("");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-wizard-finish").onclick = async () => {
    const errEl = $("wizard-error-msg");
    errEl.classList.add("hidden");
    const isCracked = !$("wizard-cracked-box").classList.contains("hidden");
    const uname = ($("wizard-username").value || "").trim();
    if (isCracked && uname) {
      try {
        await api().add_cracked_account(uname);
      } catch (err) {
        errEl.textContent = err.message || String(err);
        errEl.classList.remove("hidden");
        return;
      }
    }
    const ver = $("wizard-version-select").value || "1.21.4";
    const ldr = $("wizard-loader-select").value || "vanilla";
    await patchConfig({ first_run_completed: true, last_version: ver, last_loader: ldr });
    const inst = getActiveInstance();
    await api().update_instance(inst.id, ver, ldr);
    $("wizard-overlay").classList.add("hidden");
    await reloadBootstrapConfig();
    showToast("Welcome to Astren Client!", "success");
  };
}


/* ==========================================================================
   Astren Client — Profile Wizard, Splash & Navigation
   ========================================================================== */
function dismissSplash() {
  const sp = $("splash-screen");
  if (sp && !sp.classList.contains("fade-out")) {
    sp.classList.add("fade-out");
  }
}

const PW_TITLES = [
  "",
  "STEP 01 — Profile Identity",
  "STEP 02 — Minecraft Version",
  "STEP 03 — Mod Loader",
  "STEP 04 — Java Configuration",
  "STEP 05 — Memory Allocation",
  "STEP 06 — Review & Create",
];

function renderProfileWizardStep() {
  const step = state.pwStep || 1;
  if ($("pw-step-subtitle")) $("pw-step-subtitle").textContent = PW_TITLES[step] || "";
  document.querySelectorAll("#pw-stepper .pw-step-dot").forEach((d) => {
    const n = Number(d.dataset.pwDot);
    d.classList.toggle("active", n === step);
    d.classList.toggle("done", n < step);
  });
  document.querySelectorAll("#profile-wizard-modal .pw-step-pane").forEach((pane) => {
    pane.classList.toggle("active", Number(pane.dataset.pwStep) === step);
  });
  if ($("btn-pw-prev")) $("btn-pw-prev").disabled = step <= 1;
  if ($("btn-pw-next")) $("btn-pw-next").classList.toggle("hidden", step >= 6);
  if ($("btn-pw-create")) $("btn-pw-create").classList.toggle("hidden", step < 6);
  if (step === 6 && $("pw-review-box")) {
    const ramMb = Number($("pw-ram-slider")?.value || 4096);
    $("pw-review-box").innerHTML = `
      <div class="pw-review-row"><span>Profile Name</span><strong>${escapeHtml($("pw-name")?.value || "")}</strong></div>
      <div class="pw-review-row"><span>Minecraft</span><strong class="mono">${escapeHtml($("pw-version")?.value || "1.21.4")}</strong></div>
      <div class="pw-review-row"><span>Mod Loader</span><strong>${escapeHtml((state.pwLoader || "vanilla").toUpperCase())}</strong></div>
      <div class="pw-review-row"><span>Java Runtime</span><strong>${escapeHtml(($("pw-java-mode")?.value || "auto").toUpperCase())}</strong></div>
      <div class="pw-review-row"><span>Allocated RAM</span><strong class="mono">${ramMb} MB (${(ramMb / 1024).toFixed(1)} GB)</strong></div>
      <div class="pw-review-row"><span>Isolation</span><strong>Dedicated Directory</strong></div>
    `;
  }
}

function openProfileWizard() {
  state.pwStep = 1;
  state.pwLoader = "fabric";
  if ($("pw-name")) $("pw-name").value = "";
  if ($("pw-error")) $("pw-error").classList.add("hidden");
  const curRam = Math.min(16384, Math.max(1024, Number(state.config?.java?.ram_mb || 4096)));
  if ($("pw-ram-slider")) $("pw-ram-slider").value = String(curRam);
  if ($("pw-ram-label")) $("pw-ram-label").textContent = `${curRam} MB (${(curRam / 1024).toFixed(1)} GB)`;
  document.querySelectorAll("#pw-loader-grid .pw-choice").forEach((b) => {
    b.classList.toggle("active", b.dataset.pwLoader === "fabric");
  });
  renderProfileWizardStep();
  $("profile-wizard-modal")?.classList.remove("hidden");
}

function closeProfileWizard() {
  $("profile-wizard-modal")?.classList.add("hidden");
}

function wireBlackDiamondControls() {
  // Collapsible Sidebar
  $("btn-toggle-sidebar").onclick = () => {
    $("astren-rail")?.classList.toggle("collapsed");
  };

  // Silent-style Version/Loader Quick-Config Drawer
  $("btn-toggle-launch-drawer").onclick = () => {
    $("launch-config-drawer")?.classList.toggle("hidden");
  };

  // Boost 3-Section Filter Tabs
  document.querySelectorAll("#boost-cat-tabs .seg-btn").forEach((btn) => {
    btn.onclick = () => {
      const target = btn.dataset.boostSec || "all";
      document.querySelectorAll("#boost-cat-tabs .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll("#tab-boost .boost-group").forEach((grp) => {
        grp.classList.toggle("hidden", target !== "all" && grp.dataset.boostGroup !== target);
      });
    };
  });

  // Categorized Settings Sub-Nav
  document.querySelectorAll("#settings-cat-nav .settings-cat-btn").forEach((btn) => {
    btn.onclick = () => {
      const cat = btn.dataset.settingsCat || "all";
      document.querySelectorAll("#settings-cat-nav .settings-cat-btn").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll("#tab-settings [data-settings-panel]").forEach((panel) => {
        panel.classList.toggle("hidden", cat !== "all" && panel.dataset.settingsPanel !== cat);
      });
    };
  });

  // Console Auto-Scroll Toggle
  $("console-autoscroll").onchange = (e) => {
    state.consoleAutoScroll = Boolean(e.target.checked);
    if (state.consoleAutoScroll && $("console-box")) {
      $("console-box").scrollTop = $("console-box").scrollHeight;
    }
  };

  // 6-Step Profile Creation Wizard
  $("btn-open-profile-wizard").onclick = openProfileWizard;
  $("btn-close-profile-wizard").onclick = closeProfileWizard;
  $("profile-wizard-modal").onclick = (e) => {
    if (e.target.id === "profile-wizard-modal") closeProfileWizard();
  };
  document.querySelectorAll("#pw-loader-grid .pw-choice").forEach((btn) => {
    btn.onclick = () => {
      state.pwLoader = btn.dataset.pwLoader || "vanilla";
      document.querySelectorAll("#pw-loader-grid .pw-choice").forEach((b) => b.classList.toggle("active", b === btn));
    };
  });
  $("pw-ram-slider").oninput = (e) => {
    const mb = Number(e.target.value);
    $("pw-ram-label").textContent = `${mb} MB (${(mb / 1024).toFixed(1)} GB)`;
  };
  document.querySelectorAll("#pw-ram-presets .pill").forEach((btn) => {
    btn.onclick = () => {
      const mb = Number(btn.dataset.pwRam || 4096);
      $("pw-ram-slider").value = String(mb);
      $("pw-ram-label").textContent = `${mb} MB (${(mb / 1024).toFixed(1)} GB)`;
      document.querySelectorAll("#pw-ram-presets .pill").forEach((b) => b.classList.toggle("active", b === btn));
    };
  });
  $("btn-pw-prev").onclick = () => {
    if (state.pwStep > 1) {
      state.pwStep -= 1;
      $("pw-error")?.classList.add("hidden");
      renderProfileWizardStep();
    }
  };
  $("btn-pw-next").onclick = () => {
    if (state.pwStep === 1) {
      const name = ($("pw-name")?.value || "").trim();
      if (name.length < 3 || !/^[A-Za-z0-9_ -]+$/.test(name)) {
        $("pw-error").textContent = "Profile name must be at least 3 English characters (A-Z, 0-9, _, -).";
        $("pw-error").classList.remove("hidden");
        return;
      }
    }
    $("pw-error")?.classList.add("hidden");
    if (state.pwStep < 6) {
      state.pwStep += 1;
      renderProfileWizardStep();
    }
  };
  $("btn-pw-create").onclick = async () => {
    const name = ($("pw-name")?.value || "").trim();
    const mcVer = $("pw-version")?.value || "1.21.4";
    const loader = state.pwLoader || "vanilla";
    const javaMode = $("pw-java-mode")?.value || "auto";
    const ramMb = Number($("pw-ram-slider")?.value || 4096);
    try {
      await api().create_instance(name, mcVer, loader);
      await patchConfig({
        java: {
          mode: javaMode,
          ram_mb: ramMb,
          min_ram_mb: Math.min(ramMb, Math.max(512, Math.floor(ramMb / 4))),
        },
      });
      closeProfileWizard();
      await reloadBootstrapConfig();
      showToast(`Profile "${name}" created & activated!`, "success");
    } catch (err) {
      $("pw-error").textContent = err.message || String(err);
      $("pw-error").classList.remove("hidden");
    }
  };
}


/* ==========================================================================
   Zero-File-Manager Content Hub (Worlds, Resource Packs, Shaders, Screenshots)
   ========================================================================== */
async function loadContentHub() {
  if (!api()) return;
  try {
    const [worlds, rps, shaders, shots] = await Promise.all([
      api().list_worlds(),
      api().list_resource_packs(),
      api().list_shader_packs(),
      api().list_screenshots(),
    ]);
    renderWorldsList(worlds || []);
    renderPackList("resourcepacks-list", rps || [], "rp");
    renderPackList("shaders-list", shaders || [], "shader");
    renderScreenshotsGrid(shots || []);
  } catch (err) {
    showToast(err.message || String(err), "error");
  }
}

function renderWorldsList(worlds) {
  const wrap = $("worlds-list");
  if (!wrap) return;
  wrap.innerHTML = "";
  if (!worlds.length) {
    wrap.innerHTML = `<div class="muted">No worlds found in this profile yet. Import a .zip world or create one in-game!</div>`;
    return;
  }
  worlds.forEach((w) => {
    const card = document.createElement("div");
    card.className = "world-card";
    card.innerHTML = `
      <div class="world-top">
        <img class="world-icon" src="${escapeHtml(w.icon_uri || "icons/cube.svg")}" alt="" />
        <div class="inst-meta">
          <strong>${escapeHtml(w.name)}</strong>
          <span class="muted">${w.size_mb} MB • ${escapeHtml(w.modified || "")}</span>
        </div>
      </div>
      <div class="card-actions" style="margin-top:0">
        <button class="btn-primary-sm" data-act="backup">Backup .zip</button>
        <button class="btn-secondary btn-sm" data-act="dup">Duplicate</button>
        <button class="btn-danger" data-act="del">✕</button>
      </div>
    `;
    card.querySelector('[data-act="backup"]').onclick = async () => {
      try {
        const res = await api().backup_world(w.name);
        showToast(`Backed up "${w.name}" (${res.size_kb} KB)`, "success");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
    card.querySelector('[data-act="dup"]').onclick = async () => {
      try {
        const next = await api().duplicate_world(w.name);
        renderWorldsList(next || []);
        showToast(`Duplicated world "${w.name}"`, "success");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
    card.querySelector('[data-act="del"]').onclick = async () => {
      if (!window.confirm(`Delete world "${w.name}" permanently? This cannot be undone.`)) return;
      try {
        const next = await api().delete_world(w.name);
        renderWorldsList(next || []);
        showToast(`Deleted world "${w.name}"`, "info");
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    };
    wrap.appendChild(card);
  });
}

function renderPackList(containerId, items, kind) {
  const wrap = $(containerId);
  if (!wrap) return;
  wrap.innerHTML = "";
  if (!items.length) {
    wrap.innerHTML = `<div class="muted">None installed yet. Browse Modrinth or import a .zip directly!</div>`;
    return;
  }
  items.forEach((item) => {
    const row = document.createElement("div");
    row.className = "mod-item";
    row.innerHTML = `
      <div class="mod-info">
        <strong>${escapeHtml(item.name)}</strong>
        <span class="muted mono">${escapeHtml(item.filename)} • ${item.size_kb} KB</span>
      </div>
      <button class="btn-danger" data-act="del" title="Remove">✕</button>
    `;
    row.querySelector('[data-act="del"]').onclick = async () => {
      const next = kind === "rp"
        ? await api().delete_resource_pack(item.filename)
        : await api().delete_shader_pack(item.filename);
      renderPackList(containerId, next || [], kind);
      showToast(`Removed ${item.name}`, "info");
    };
    wrap.appendChild(row);
  });
}

function renderScreenshotsGrid(shots) {
  const wrap = $("screenshots-grid");
  if (!wrap) return;
  wrap.innerHTML = "";
  if (!shots.length) {
    wrap.innerHTML = `<div class="muted">No screenshots taken in this profile yet (press F2 in-game!).</div>`;
    return;
  }
  shots.forEach((s) => {
    const card = document.createElement("div");
    card.className = "shot-card";
    card.innerHTML = `
      <img src="${s.data_uri}" alt="${escapeHtml(s.filename)}" loading="lazy" />
      <div class="shot-meta">
        <span title="${escapeHtml(s.filename)}">${escapeHtml(s.filename)}</span>
        <button class="btn-danger" data-act="del">✕</button>
      </div>
    `;
    card.querySelector('[data-act="del"]').onclick = async () => {
      const next = await api().delete_screenshot(s.filename);
      renderScreenshotsGrid(next || []);
      showToast(`Deleted ${s.filename}`, "info");
    };
    wrap.appendChild(card);
  });
}

function wireContentHubControls() {
  document.querySelectorAll("#content-subtabs .seg-btn").forEach((btn) => {
    btn.onclick = () => {
      const sec = btn.dataset.contentSec || "worlds";
      document.querySelectorAll("#content-subtabs .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll("#tab-content .content-pane").forEach((p) => {
        p.classList.toggle("hidden", p.dataset.contentPane !== sec);
      });
    };
  });
  $("btn-refresh-content").onclick = loadContentHub;
  $("btn-import-mod-file").onclick = async () => {
    try {
      const res = await api().pick_and_import_mod();
      if (!res.cancelled) {
        state.instanceMods = res.mods || [];
        renderModsManagerList();
        showToast("Mod (.jar) imported!", "success");
      }
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-import-world-zip").onclick = async () => {
    try {
      const res = await api().pick_and_import_world();
      if (!res.cancelled) {
        renderWorldsList(res.worlds || []);
        showToast("World imported into saves/!", "success");
      }
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-import-rp-zip").onclick = async () => {
    try {
      const res = await api().pick_and_import_resource_pack();
      if (!res.cancelled) {
        renderPackList("resourcepacks-list", res.items || [], "rp");
        showToast("Resource Pack imported!", "success");
      }
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-import-shader-zip").onclick = async () => {
    try {
      const res = await api().pick_and_import_shader_pack();
      if (!res.cancelled) {
        renderPackList("shaders-list", res.items || [], "shader");
        showToast("Shader Pack imported!", "success");
      }
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
  $("btn-browse-mr-rp").onclick = () => {
    state.modpackSource = "modrinth";
    if ($("modpack-type-filter")) $("modpack-type-filter").value = "resourcepack";
    switchTab("modpacks");
    searchModpacks(false);
  };
  $("btn-browse-mr-shaders").onclick = () => {
    state.modpackSource = "modrinth";
    if ($("modpack-type-filter")) $("modpack-type-filter").value = "shader";
    switchTab("modpacks");
    searchModpacks(false);
  };
  $("btn-install-desktop-icon").onclick = async () => {
    try {
      const res = await api().install_desktop_shortcut();
      showToast(res.message || "Desktop shortcut created!", res.ok ? "success" : "info");
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  };
}

async function reloadBootstrapConfig() {
  if (!api()) return;
  const boot = await api().get_bootstrap_state();
  state.appName = boot.app_name || "Astren Client";
  state.appVersion = boot.app_version || "1.0.0";
  state.config = boot.config;
  state.translations = boot.translations || state.translations;
  state.accentColors = boot.accent_colors || {};
  state.fpsBoostSuite = boot.fps_boost_suite || [];
  state.partnerServers = boot.partner_servers || [];
  state.featuredServers = boot.featured_servers || [];
  if (boot.downloads) state.downloadsState = boot.downloads;
  state.systemRamMb = boot.system_ram_mb || 8192;
  state.skinsState = boot.skins || state.skinsState;
  state.platform = boot.platform || state.platform;
  state.hardware = boot.hardware || state.hardware;
  state.instancesMeta = boot.instances_meta || state.instancesMeta;

  if ($("cfg-app-dir")) $("cfg-app-dir").value = boot.app_dir || "";

  const safe = (fn) => { try { fn(); } catch (e) { console.error(e); } };
  safe(applyThemeAndI18n);
  safe(renderPlatformAndHardware);
  safe(renderPlayTab);
  safe(renderAccounts);
  safe(renderSkinsTab);
  safe(syncJavaAndSettingsUI);
  safe(renderFpsBoostSuite);
  safe(renderPartnerServers);
  safe(renderFeaturedServers);
  safe(renderDownloadsTab);
  safe(renderServers);
  if (typeof boot.game_running === "boolean") {
    syncLaunchStopButtons(boot.game_running, getActiveInstance().mc_version || state.config?.last_version || "Minecraft");
  }
}

async function bootstrap() {
  try { wireEvents(); } catch (e) { console.error("wireEvents error:", e); }
  try { wireBlackDiamondControls(); wireRailTooltipPortal(); } catch (e) { console.error("wireBlackDiamondControls error:", e); }
  try { wireContentHubControls(); } catch (e) { console.error("wireContentHubControls error:", e); }
  if (!api()) {
    setTimeout(dismissSplash, 350);
    return;
  }
  await reloadBootstrapConfig();
  setTimeout(dismissSplash, 280);
  if (!state.config?.first_run_completed) {
    $("wizard-overlay")?.classList.remove("hidden");
  }
  loadVersions(false);
  pollTelemetry();
  const isLite = document.documentElement.getAttribute("data-perf") === "lite";
  setInterval(() => { if (!document.hidden && !state.gameRunning) pollTelemetry(); }, isLite ? 20000 : 10000);
}
setTimeout(dismissSplash, 1400);

window.addEventListener("pywebviewready", bootstrap);
if (document.readyState === "complete" && api()) {
  bootstrap();
}


// --- Discord RPC & GitHub Self-Updater ---
let __pendingUpdateAsset = null;

async function syncDiscordRpcSettings() {
  const elEnable = $("cfg-discord-rpc");
  const elServer = $("cfg-discord-rpc-server");
  if (!elEnable || !elServer || !api()?.set_discord_rpc) return;
  await api().set_discord_rpc(Boolean(elEnable.checked), Boolean(elServer.checked));
}

async function initDiscordRpcAndUpdaterUI() {
  try {
    const rpcStatus = await api()?.get_discord_rpc_status?.();
    if (rpcStatus) {
      if ($("cfg-discord-rpc")) $("cfg-discord-rpc").checked = rpcStatus.enabled !== false;
      if ($("cfg-discord-rpc-server")) $("cfg-discord-rpc-server").checked = rpcStatus.show_server !== false;
    }
  } catch (_) {}

  $("cfg-discord-rpc")?.addEventListener("change", syncDiscordRpcSettings);
  $("cfg-discord-rpc-server")?.addEventListener("change", syncDiscordRpcSettings);

  $("btn-check-launcher-update")?.addEventListener("click", async () => {
    const statusEl = $("update-status-text");
    const notesEl = $("update-release-notes");
    const applyBtn = $("btn-apply-launcher-update");
    if (statusEl) statusEl.textContent = "Checking GitHub Releases...";
    if (applyBtn) applyBtn.classList.add("hidden");
    if (notesEl) notesEl.classList.add("hidden");
    try {
      const res = await api().check_launcher_updates();
      if (res && res.update_available) {
        __pendingUpdateAsset = { url: res.asset_url || "", name: res.asset_name || "", sha256: res.asset_sha256 || "" };
        if (statusEl) {
          statusEl.textContent = res.asset_sha256
            ? `New version v${res.latest_version} available (SHA-256 verified)! (Current: v${res.current_version})`
            : `New version v${res.latest_version} available — download manually from GitHub Releases (no SHA-256 manifest published).`;
        }
        if (notesEl && res.release_notes) {
          notesEl.textContent = res.release_notes;
          notesEl.classList.remove("hidden");
        }
        if (applyBtn && res.asset_url && res.asset_sha256) applyBtn.classList.remove("hidden");
      } else if (res && res.ok) {
        if (statusEl) statusEl.textContent = `You are on the latest version (v${res.current_version}).`;
      } else {
        if (statusEl) statusEl.textContent = res?.error ? `Update check failed: ${res.error}` : "You are on the latest version.";
      }
    } catch (err) {
      if (statusEl) statusEl.textContent = `Update check error: ${err}`;
    }
  });

  $("btn-apply-launcher-update")?.addEventListener("click", async () => {
    const statusEl = $("update-status-text");
    const applyBtn = $("btn-apply-launcher-update");
    if (!__pendingUpdateAsset?.url || !__pendingUpdateAsset?.sha256) return;
    if (applyBtn) applyBtn.disabled = true;
    if (statusEl) statusEl.textContent = "Backing up config, downloading & verifying SHA-256...";
    try {
      const res = await api().apply_launcher_update(__pendingUpdateAsset.url, __pendingUpdateAsset.name, __pendingUpdateAsset.sha256);
      if (res?.ok) {
        if (statusEl) statusEl.textContent = res.message || "Update downloaded safely! Restart Astren Client to finish.";
      } else {
        if (statusEl) statusEl.textContent = `Update failed: ${res?.error || "Unknown error"}`;
      }
    } finally {
      if (applyBtn) applyBtn.disabled = false;
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  setTimeout(initDiscordRpcAndUpdaterUI, 250);
});


/* ==========================================================================
   Global Fixed-Position Sidebar Tooltip Portal (Zero Clipping / Topmost)
   ========================================================================== */
function wireRailTooltipPortal() {
  const tip = $("astren-rail-tooltip");
  const rail = $("astren-rail");
  if (!tip || !rail) return;

  const hideTip = () => {
    tip.classList.remove("visible");
    tip.setAttribute("aria-hidden", "true");
  };

  const showTip = (btn) => {
    if (!rail.classList.contains("collapsed")) {
      hideTip();
      return;
    }
    const labelEl = btn.querySelector(".rail-label");
    const text = (labelEl?.textContent || btn.getAttribute("data-tooltip") || btn.getAttribute("title") || "").trim();
    if (!text) return;
    tip.textContent = text;
    const rect = btn.getBoundingClientRect();
    const isRtl = document.documentElement.getAttribute("dir") === "rtl";
    tip.style.top = `${Math.round(rect.top + rect.height / 2)}px`;
    if (isRtl) {
      tip.style.left = "auto";
      tip.style.right = `${Math.round(window.innerWidth - rect.left + 12)}px`;
    } else {
      tip.style.right = "auto";
      tip.style.left = `${Math.round(rect.right + 12)}px`;
    }
    tip.classList.add("visible");
    tip.setAttribute("aria-hidden", "false");
  };

  document.querySelectorAll("#nav-list .rail-btn[data-tooltip]").forEach((btn) => {
    // Remove native browser title tooltip on collapsed rail so only our crisp portal shows
    btn.removeAttribute("title");
    btn.addEventListener("mouseenter", () => showTip(btn));
    btn.addEventListener("mouseleave", hideTip);
    btn.addEventListener("focus", () => showTip(btn));
    btn.addEventListener("blur", hideTip);
    btn.addEventListener("click", hideTip);
  });

  rail.addEventListener("scroll", hideTip, true);
  window.addEventListener("resize", hideTip);
}

// Zero-GPU-Overhead Sleep Mode when window is minimized/hidden
document.addEventListener("visibilitychange", () => {
  document.documentElement.dataset.windowHidden = document.hidden ? "true" : "false";
});

function updateLiveServerBadge(server) {
  let pill = document.getElementById("astren-live-server-pill");
  const clean = String(server || "").trim();
  if (!clean) {
    if (pill) pill.remove();
    return;
  }
  const host = document.querySelector(".topbar-actions") || document.querySelector(".topbar");
  if (!host) return;
  if (!pill) {
    pill = document.createElement("span");
    pill.id = "astren-live-server-pill";
    pill.className = "live-server-pill";
    host.prepend(pill);
  }
  pill.textContent = clean;
  pill.title = clean;
}

function formatAstrenPresetName(rawPreset) {
  const key = String(rawPreset || "astren_cloor").toLowerCase().trim();
  const map = {
    astren_cloor: "Astren Cloor",
    astren_lokey: "Astren Lokey",
    astren_ultra: "Astren Ultra",
    astren_mini: "Astren Mini",
    astren_lite: "Astren Lite",
    obsidian_ultra: "Astren Ultra",
    obsidian_mini: "Astren Mini",
    obsidian_lite: "Astren Lite",
    hyperdrive: "Astren Hyperdrive",
    zgc: "Generational ZGC",
    aikar: "Aikar G1GC",
    extreme_fps: "Extreme FPS",
    fps: "Balanced FPS",
    balanced: "Balanced",
    low_ram: "Low-RAM Safe",
  };
  return map[key] || String(rawPreset || "Astren Ultra").replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
}

function setUltraPerfModalStatus(mode) {
  const pill = $("up-modal-status-pill");
  if (!pill) return;
  const isAr = state.config?.language === "ar";
  pill.classList.remove("is-active", "is-running");
  if (mode === "running") {
    pill.classList.add("is-running");
    pill.textContent = isAr ? "جاري المعايرة..." : "CALIBRATING";
  } else if (mode === "active") {
    pill.classList.add("is-active");
    pill.textContent = isAr ? "مُفعّل" : "ACTIVE";
  } else {
    pill.textContent = isAr ? "جاهز" : "STANDBY";
  }
}

function updateUltraPerfPipelineSteps(percent) {
  const steps = document.querySelectorAll("#ultra-perf-steps .up-step-card");
  if (!steps.length) return;
  const p = Number(percent || 0);
  const thresholds = [0, 25, 55, 85];
  steps.forEach((card, idx) => {
    card.classList.remove("is-active", "is-done");
    if (p <= 0) return;
    const nextT = thresholds[idx + 1] ?? 100;
    if (p >= nextT) {
      card.classList.add("is-done");
    } else if (p >= thresholds[idx]) {
      card.classList.add("is-active");
    }
  });
}

function syncUltraPerfButton(enabled) {
  const btn = $("btn-ultra-perf");
  if (!btn) return;
  btn.classList.toggle("active", Boolean(enabled));
  const label = btn.querySelector("span");
  if (label) {
    label.textContent = enabled ? "ULTRA-PERF ON" : "ULTRA-PERF";
  }
  setUltraPerfModalStatus(enabled ? "active" : "standby");
}

function renderUltraPerfReport(report) {
  const grid = $("ultra-perf-report-grid");
  if (!grid) return;
  if (!report || !report.applied) {
    grid.classList.add("hidden");
    grid.innerHTML = "";
    return;
  }
  const hw = report.hardware || {};
  const ap = report.applied || {};
  const sc = report.scores || {};
  const ver = report.verification || {};
  const isAr = state.config?.language === "ar";
  const composite = Math.max(0, Math.min(100, Math.round(Number(sc.composite || 0))));
  const tierLabel = String(report.tier || "mid").toUpperCase();
  const bottleneck = String(report.primary_bottleneck || "balanced").replace(/_/g, " ").toUpperCase();
  const verLabel = ver.passed ? `Verified (${ver.total_checks || 0}/${ver.total_checks || 0})` : "Checked";
  const winnerPretty = formatAstrenPresetName(ap.jvm_preset || "astren_cloor");

  // SVG circular score gauge geometry (r=34 -> circumference ~ 213.63)
  const radius = 34;
  const circ = 2 * Math.PI * radius;
  const dashOffset = (circ * (1 - composite / 100)).toFixed(2);
  const ringColor = composite >= 75 ? "#C8F560" : (composite >= 45 ? "#F59E0B" : "#38BDF8");

  // 3-day freshness shield countdown
  const calAt = Number(report.calibrated_at || 0);
  const ageDays = calAt > 0 ? Math.max(0, (Date.now() / 1000 - calAt) / 86400) : 99;
  const remDays = Math.max(0, 3.0 - ageDays);
  const shieldText = remDays > 0
    ? (isAr ? `محمي ${remDays.toFixed(1)} يوم` : `Shield ${remDays.toFixed(1)}d`)
    : (isAr ? "يُنصح بالتحديث" : "Refresh Recommended");
  const shieldCls = remDays > 0 ? "fresh" : "stale";

  // Hardware sub-score micro-bars
  const subScores = [
    [isAr ? "المعالج" : "CPU", sc.cpu],
    [isAr ? "الكرت" : "GPU", sc.gpu],
    [isAr ? "الرام" : "RAM", sc.ram],
    [isAr ? "القرص" : "DISK", sc.storage],
  ].filter(([, val]) => val != null && !Number.isNaN(Number(val)));

  const subBarsHtml = subScores.length
    ? `<div class="up-subscores-grid">
        ${subScores.map(([lbl, val]) => {
          const v = Math.max(0, Math.min(100, Math.round(Number(val))));
          return `<div class="up-subscore-item">
            <div class="up-subscore-head"><span>${escapeHtml(lbl)}</span><strong class="mono">${v}</strong></div>
            <div class="up-subscore-track"><div class="up-subscore-fill" style="width:${v}%"></div></div>
          </div>`;
        }).join("")}
      </div>`
    : "";

  const heroHtml = `
    <div class="up-hero-banner up-hero-v2" style="grid-column:1/-1">
      <div class="up-hero-score-wrap">
        <div class="up-ring-gauge" aria-label="Score ${composite} of 100">
          <svg viewBox="0 0 84 84" width="84" height="84">
            <circle class="up-ring-bg" cx="42" cy="42" r="${radius}"></circle>
            <circle class="up-ring-fg" cx="42" cy="42" r="${radius}" stroke="${ringColor}" stroke-dasharray="${circ.toFixed(2)}" stroke-dashoffset="${dashOffset}"></circle>
          </svg>
          <div class="up-ring-center">
            <span class="up-ring-val mono">${composite}</span>
            <span class="up-ring-cap">/100</span>
          </div>
        </div>
        <div class="up-hero-meta">
          <div class="up-hero-title-row">
            <span class="up-tier-chip">${escapeHtml(tierLabel)} TIER</span>
            <span class="up-winner-chip">${escapeHtml(winnerPretty)}</span>
            <span class="up-shield-chip ${shieldCls}">${escapeHtml(shieldText)}</span>
          </div>
          <div class="up-hero-sub">
            ${escapeHtml(isAr ? "عنق الزجاجة الأساسي" : "Primary Bottleneck")}: <strong>${escapeHtml(bottleneck)}</strong>
            · ${escapeHtml(isAr ? "فحص الأمان" : "Audit")}: <strong>${escapeHtml(verLabel)}</strong>
          </div>
          ${subBarsHtml}
        </div>
      </div>
    </div>`;

  const wb = ap.winning_gc_benchmark || null;
  const gcSummary = wb
    ? `${winnerPretty} · ${wb.max_pause_ms}ms max · ${Math.round(wb.ops_per_sec || 0).toLocaleString()} ops/s`
    : `${winnerPretty} (${ap.jvm_flags_count || 0} flags)`;
  const javaLabel = `${ap.java_detected_version || "Auto"} · ${ap.jvm_flags_verified ? "JDK Verified" : "Checked"}`;
  const storageLabel = `${hw.storage_is_ssd ? "SSD" : "HDD"} · ${(hw.storage_random_4k_iops || 0).toLocaleString()} 4K IOPS`;
  const thermalLabel = `${ap.chunk_builder_threads || 2} chunk T · ${hw.thermal_drop_pct || 0}% drop`;

  const items = [
    ["JAVA", isAr ? "بيئة الجافا" : "Java Runtime", javaLabel],
    ["GC", isAr ? "محرك الـ GC الفائز" : "Winning Engine", gcSummary],
    ["RAM", isAr ? "الرام والأنوية" : "RAM & Threads", `${ap.ram_max_mb || 4096} MB · ${thermalLabel}`],
    ["GPU", isAr ? "كرت الشاشة" : "GPU & Display", `${hw.gpu_name || "Detected"} · ${hw.display_hz || 60}Hz`],
    ["IO", isAr ? "التخزين والرندر" : "Storage & Render", `${storageLabel} · ${ap.render_distance || 8}/${ap.simulation_distance || 6} ch`],
    ["SAFE", isAr ? "فحص الأمان" : "Zero-Crash Audit", `${verLabel} · ${(ap.quarantined_mods || []).length + (ap.cleaned_duplicate_mods || []).length} cleaned`],
  ];

  // Unified single ranked GC leaderboard with clean Astren preset labels
  const rawBench = (Array.isArray(report.benchmark_table) && report.benchmark_table.length)
    ? report.benchmark_table
    : (Array.isArray(ap.gc_benchmarks) ? ap.gc_benchmarks.map(b => ({
        preset: b.preset,
        winner: b.preset === ap.jvm_preset,
        ops_per_sec: b.gc_benchmark?.ops_per_sec || 0,
        p99_ms: b.gc_benchmark?.p99_ms,
        max_pause_ms: b.gc_benchmark?.max_pause_ms,
        score: b.empirical_score || 0,
      })) : []);
  const sortedBench = [...rawBench].filter(r => r && r.preset).sort((a, b) => Number(b.score || 0) - Number(a.score || 0));
  const maxOps = Math.max(1, ...sortedBench.map(r => Number(r.ops_per_sec || 0)));

  const benchHtml = sortedBench.length
    ? `<div class="up-leaderboard up-arena-card" style="grid-column:1/-1">
         <div class="up-lb-header">
           <span>${escapeHtml(isAr ? "حلبة اختبار محركات الـ GC الحية (متوسط 3 جولات)" : "Live JDK GC Arena (3-Pass Median)")}</span>
           <span class="up-arena-count mono">${sortedBench.length} ${escapeHtml(isAr ? "أوضاع" : "engines")}</span>
         </div>
         <div class="up-lb-rows">
           ${sortedBench.map((r, idx) => {
             const isWin = Boolean(r.winner || r.preset === ap.jvm_preset);
             const opsVal = Number(r.ops_per_sec || 0);
             const barW = Math.max(10, Math.round((opsVal / maxOps) * 100));
             const pause = r.max_pause_ms != null ? `${Number(r.max_pause_ms).toFixed(2)}ms` : "—";
             const opsTxt = opsVal > 0 ? `${Math.round(opsVal).toLocaleString()} ops/s` : "—";
             const scTxt = Number(r.score || 0).toFixed(1);
             const pretty = formatAstrenPresetName(r.preset);
             return `<div class="up-lb-row ${isWin ? "winner" : ""}">
               <div class="up-lb-top">
                 <span class="up-lb-name">
                   <span class="up-rank-pill mono">#${idx + 1}</span>
                   ${escapeHtml(pretty)}
                   ${isWin ? ' <span class="up-win-tag">WINNER</span>' : ""}
                 </span>
                 <span class="up-lb-metrics mono">${escapeHtml(opsTxt)} · max ${escapeHtml(pause)} · <strong>${escapeHtml(scTxt)}</strong></span>
               </div>
               <div class="up-lb-bar"><div class="up-lb-bar-fill" style="width:${barW}%"></div></div>
             </div>`;
           }).join("")}
         </div>
       </div>`
    : "";

  const recs = Array.isArray(report.recommendations) && report.recommendations.length
    ? `<div class="up-insights-card" style="grid-column:1/-1">
         <div class="up-insights-head">${escapeHtml(isAr ? "توصيات Astren الذكية" : "Astren Smart Insights")}</div>
         <div class="up-insights-list">${report.recommendations.map(r => `<span class="up-insight-pill">${escapeHtml(r)}</span>`).join("")}</div>
       </div>`
    : "";

  grid.innerHTML = heroHtml + items
    .map(([tag, k, v]) => `<div class="ultra-perf-stat up-metric-card"><div class="up-metric-head"><span class="up-metric-tag mono">${escapeHtml(tag)}</span><span class="muted">${escapeHtml(k)}</span></div><strong>${escapeHtml(v)}</strong></div>`)
    .join("") + benchHtml + recs;
  grid.classList.remove("hidden");
}

function renderUltraPerfProgress(payload) {
  const wrap = $("ultra-perf-progress-wrap");
  if (wrap) wrap.classList.remove("hidden");
  const stage = $("ultra-perf-stage");
  const pct = $("ultra-perf-percent");
  const fill = $("ultra-perf-fill");
  const detail = $("ultra-perf-detail");
  const p = Math.max(0, Math.min(100, Number(payload.percent || 0)));
  if (stage) stage.textContent = payload.stage || "Calibrating...";
  if (pct) pct.textContent = `${p}%`;
  if (fill) fill.style.width = `${p}%`;
  if (detail) detail.textContent = payload.detail || "";
  setUltraPerfModalStatus("running");
  updateUltraPerfPipelineSteps(p);
}

function handleUltraPerfDone(payload) {
  const confirmBtn = $("btn-ultra-perf-confirm");
  const cancelBtn = $("btn-ultra-perf-cancel");
  const disableBtn = $("btn-ultra-perf-disable");
  if (confirmBtn) confirmBtn.disabled = false;
  if (cancelBtn) cancelBtn.disabled = false;
  if (!payload.ok) {
    setUltraPerfModalStatus("standby");
    showToast(payload.error || "ULTRA-PERF calibration failed.", "error");
    return;
  }
  const report = payload.report || {};
  updateUltraPerfPipelineSteps(100);
  syncUltraPerfButton(true);
  renderUltraPerfReport(report);
  if (disableBtn) disableBtn.classList.remove("hidden");
  showToast(
    state.config?.language === "ar"
      ? `تم تفعيل ULTRA-PERF بنجاح (${report.tier || "optimal"} · ${report.scores?.composite || 0}/100)!`
      : `ULTRA-PERF activated (${report.tier || "optimal"} · ${report.scores?.composite || 0}/100)!`,
    "success",
  );
  if (typeof reloadBootstrapConfig === "function") {
    reloadBootstrapConfig().catch(() => {});
  }
}

async function openUltraPerfModal() {
  const modal = $("ultra-perf-modal");
  if (!modal) return;
  modal.classList.remove("hidden");
  const disableBtn = $("btn-ultra-perf-disable");
  const progressWrap = $("ultra-perf-progress-wrap");
  try {
    const status = await api().get_ultra_perf_status();
    syncUltraPerfButton(Boolean(status?.enabled));
    if (disableBtn) disableBtn.classList.toggle("hidden", !status?.enabled);
    if (progressWrap && !status?.running) progressWrap.classList.add("hidden");
    updateUltraPerfPipelineSteps(status?.enabled ? 100 : 0);
    renderUltraPerfReport(status?.report);
  } catch (_) {}
}

function closeUltraPerfModal() {
  const modal = $("ultra-perf-modal");
  if (modal) modal.classList.add("hidden");
}

function bindUltraPerfUI() {
  const topBtn = $("btn-ultra-perf");
  const closeBtn = $("btn-close-ultra-perf");
  const cancelBtn = $("btn-ultra-perf-cancel");
  const confirmBtn = $("btn-ultra-perf-confirm");
  const disableBtn = $("btn-ultra-perf-disable");
  if (topBtn && !topBtn.dataset.bound) {
    topBtn.dataset.bound = "1";
    topBtn.addEventListener("click", openUltraPerfModal);
  }
  if (closeBtn && !closeBtn.dataset.bound) {
    closeBtn.dataset.bound = "1";
    closeBtn.addEventListener("click", closeUltraPerfModal);
  }
  if (cancelBtn && !cancelBtn.dataset.bound) {
    cancelBtn.dataset.bound = "1";
    cancelBtn.addEventListener("click", closeUltraPerfModal);
  }
  if (confirmBtn && !confirmBtn.dataset.bound) {
    confirmBtn.dataset.bound = "1";
    confirmBtn.addEventListener("click", async () => {
      confirmBtn.disabled = true;
      if (cancelBtn) cancelBtn.disabled = true;
      renderUltraPerfProgress({ stage: "Starting ULTRA-PERF calibration...", percent: 5, detail: "" });
      try {
        const res = await api().start_ultra_perf_calibration();
        if (!res?.ok) {
          confirmBtn.disabled = false;
          if (cancelBtn) cancelBtn.disabled = false;
          showToast(res?.error || "Could not start ULTRA-PERF.", "error");
        }
      } catch (err) {
        confirmBtn.disabled = false;
        if (cancelBtn) cancelBtn.disabled = false;
        showToast(String(err), "error");
      }
    });
  }
  if (disableBtn && !disableBtn.dataset.bound) {
    disableBtn.dataset.bound = "1";
    disableBtn.addEventListener("click", async () => {
      try {
        await api().disable_ultra_perf();
        syncUltraPerfButton(false);
        disableBtn.classList.add("hidden");
        showToast(state.config?.language === "ar" ? "تم إيقاف وضع ULTRA-PERF." : "ULTRA-PERF disabled.", "info");
      } catch (err) {
        showToast(String(err), "error");
      }
    });
  }
  setTimeout(async () => {
    try {
      const status = await api().get_ultra_perf_status();
      syncUltraPerfButton(Boolean(status?.enabled));
    } catch (_) {}
  }, 500);
}
document.addEventListener("DOMContentLoaded", bindUltraPerfUI);

// ============================================================================
// ASTRENSHIFTER v1.0 STUDIO (CARBON STUDIO HUD + 45 MODULES + INSPECTOR)
// ============================================================================
const shifterState = {
  data: null,
  category: "all",
  search: "",
  inspectId: null,
  recordingKey: false,
  saveTimer: null,
};

const SHIFTER_PREVIEW_LABELS = {
  fps: "240 FPS | 198 1%",
  cps: "14 | 11 CPS",
  coords: "X 124 Y 68 Z -42 • N",
  direction: "W  ·  N 0°  ·  E",
  ping: "24 ms",
  armor: "HELM 98% • SWORD 94%",
  potions: "SPEED II 1:42",
  reach: "2.84 blocks",
  combo: "4 Combo",
  scoreboard: "SCOREBOARD",
  clock: "21:45 • 1h12m",
  server_ip: "play.astren.gg",
  memory: "1420/4096 MB (34%)",
  togglesprint: "[Sprint: ON]",
  speedometer: "5.61 b/s",
  biome: "plains",
  daycounter: "Day 14 · DAY",
  saturation: "Food 20/20 · 5.0",
  health_bar: "20.0 / 20 HP",
  item_counter: "Arrows: 64",
  target_hud: "Zombie · 3.1m",
  entity_count: "Entities: 42",
  light_level: "Light 12 / Sky 15",
  stopwatch: "▶ 01:23.4",
  fps_graph: "4.2 ms",
  hurt_indicator: "COMBAT 4.2s",
  attack_cooldown: "ATK READY 100%",
  xp_progress: "LVL 30 · 64%",
  chunk_coords: "C 7, -3 [12,6]",
  player_count: "Players: 24",
  air_supply: "O2 70%",
  held_item: "✦ Netherite Sword",
  potion_counter: "Pots: 18",
  inventory_slots: "Inv: 12 free",
  pitch_yaw: "Y 180.0° · P -12.4°",
  elytra_hud: "Y 128 ▼ 0.4",
  cps_peak: "Peak 16 | 14 CPS",
  fps_stability: "91% SMOOTH",
};

async function loadShifterStudio() {
  if (!api()?.get_shift_gui_config) return;
  try {
    shifterState.data = await api().get_shift_gui_config();
    bindShifterControlsOnce();
    renderShifterStudio();
  } catch (err) {
    showToast(err.message || String(err), "error");
  }
}

function scheduleSaveShifter() {
  if (!shifterState.data || !api()?.save_shift_gui_config) return;
  clearTimeout(shifterState.saveTimer);
  shifterState.saveTimer = setTimeout(async () => {
    try {
      const payload = {
        enabled: shifterState.data.enabled,
        menu_key: shifterState.data.menu_key,
        zoom_key: shifterState.data.zoom_key,
        active_profile: shifterState.data.active_profile,
        accent_color: shifterState.data.accent_color,
        bg_opacity: shifterState.data.bg_opacity,
        show_border: shifterState.data.show_border,
        snap_grid: shifterState.data.snap_grid,
        grid_size: shifterState.data.grid_size,
        hide_in_f3: shifterState.data.hide_in_f3,
        zoom_fov: shifterState.data.zoom_fov,
        modules: shifterState.data.modules,
      };
      const res = await api().save_shift_gui_config(payload);
      if (res?.config) {
        Object.assign(shifterState.data, res.config);
      }
    } catch (err) {
      showToast(err.message || String(err), "error");
    }
  }, 130);
}

function bindShifterControlsOnce() {
  const en = $("shifter-enabled-toggle");
  if (en && !en.dataset.bound) {
    en.dataset.bound = "1";
    en.addEventListener("change", () => {
      if (!shifterState.data) return;
      shifterState.data.enabled = Boolean(en.checked);
      scheduleSaveShifter();
      renderShifterStudio();
    });
  }
  const snap = $("shifter-snap-toggle");
  if (snap && !snap.dataset.bound) {
    snap.dataset.bound = "1";
    snap.addEventListener("change", () => {
      if (!shifterState.data) return;
      shifterState.data.snap_grid = Boolean(snap.checked);
      scheduleSaveShifter();
    });
  }
  const f3 = $("shifter-f3-toggle");
  if (f3 && !f3.dataset.bound) {
    f3.dataset.bound = "1";
    f3.addEventListener("change", () => {
      if (!shifterState.data) return;
      shifterState.data.hide_in_f3 = Boolean(f3.checked);
      scheduleSaveShifter();
    });
  }
  const border = $("shifter-border-toggle");
  if (border && !border.dataset.bound) {
    border.dataset.bound = "1";
    border.addEventListener("change", () => {
      if (!shifterState.data) return;
      shifterState.data.show_border = Boolean(border.checked);
      scheduleSaveShifter();
      renderShifterHudStage();
    });
  }
  const op = $("shifter-opacity-slider");
  if (op && !op.dataset.bound) {
    op.dataset.bound = "1";
    op.addEventListener("input", () => {
      if (!shifterState.data) return;
      shifterState.data.bg_opacity = Number(op.value);
      const ov = $("shifter-opacity-val");
      if (ov) ov.textContent = `${Math.round(shifterState.data.bg_opacity * 100)}%`;
      scheduleSaveShifter();
      renderShifterHudStage();
    });
  }
  const bindBtn = $("btn-shifter-bind-menu");
  if (bindBtn && !bindBtn.dataset.bound) {
    bindBtn.dataset.bound = "1";
    bindBtn.addEventListener("click", () => {
      if (!shifterState.data) return;
      // Re-arm must drop the previous recorder first: clicking BIND twice before
      // pressing a key used to stack window keydown listeners (one leak per click,
      // and every one of them rewrote the same menu_key on the next key press).
      if (bindBtn._keyRecorder) {
        window.removeEventListener("keydown", bindBtn._keyRecorder, true);
        bindBtn._keyRecorder = null;
      }
      shifterState.recordingKey = true;
      bindBtn.classList.add("recording");
      const lbl = $("shifter-menu-key-label");
      if (lbl) lbl.textContent = "PRESS KEY...";
      const onKey = (ev) => {
        ev.preventDefault();
        window.removeEventListener("keydown", onKey, true);
        if (bindBtn._keyRecorder === onKey) bindBtn._keyRecorder = null;
        shifterState.recordingKey = false;
        bindBtn.classList.remove("recording");
        const code = (ev.code || ev.key || "RSHIFT").replace(/^Key/, "").replace(/^ShiftRight$/, "RSHIFT").replace(/^ShiftLeft$/, "LSHIFT").toUpperCase();
        shifterState.data.menu_key = code.slice(0, 16);
        scheduleSaveShifter();
        renderShifterStudio();
      };
      bindBtn._keyRecorder = onKey;
      window.addEventListener("keydown", onKey, true);
    });
  }
  const copyTextSafe = async (text) => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_) {}
    const ta = $("shifter-json-textarea");
    if (ta) {
      ta.focus();
      ta.select();
      try {
        return Boolean(document.execCommand("copy"));
      } catch (_) {}
    }
    return false;
  };
  const openShifterJsonModal = (mode, content = "") => {
    const modal = $("shifter-json-modal");
    const title = $("shifter-json-modal-title");
    const hint = $("shifter-json-modal-hint");
    const ta = $("shifter-json-textarea");
    const copyBtn = $("btn-shifter-json-copy");
    const applyBtn = $("btn-shifter-json-apply");
    if (!modal || !ta) return;
    const isAr = state.config?.language === "ar";
    modal.dataset.mode = mode;
    ta.value = content;
    ta.readOnly = mode === "export";
    if (title) {
      title.textContent = mode === "export"
        ? (isAr ? "تصدير بروفايل AstrenShifter (JSON)" : "Export AstrenShifter Profile (JSON)")
        : (isAr ? "استيراد بروفايل AstrenShifter (JSON)" : "Import AstrenShifter Profile (JSON)");
    }
    if (hint) {
      hint.textContent = mode === "export"
        ? (isAr ? "انسخ النص التالي لمشاركة إعدادات الـ HUD والموديولات." : "Copy the JSON below to back up or share your HUD & module layout.")
        : (isAr ? "الصق نص JSON لبروفايل AstrenShifter واضغط تطبيق." : "Paste an AstrenShifter profile JSON below and click Apply Import.");
    }
    if (copyBtn) copyBtn.classList.toggle("hidden", mode !== "export");
    if (applyBtn) applyBtn.classList.toggle("hidden", mode !== "import");
    modal.classList.remove("hidden");
    ta.focus();
    if (mode === "export") ta.select();
  };
  const closeShifterJsonModal = () => {
    const modal = $("shifter-json-modal");
    if (modal) modal.classList.add("hidden");
  };
  const expBtn = $("btn-shifter-export");
  if (expBtn && !expBtn.dataset.bound) {
    expBtn.dataset.bound = "1";
    expBtn.addEventListener("click", async () => {
      if (!api()?.export_shift_gui_profile) return;
      try {
        const res = await api().export_shift_gui_profile();
        if (res?.json) {
          openShifterJsonModal("export", res.json);
          const copied = await copyTextSafe(res.json);
          if (copied) {
            showToast(state.config?.language === "ar" ? "تم نسخ ملف البروفايل JSON!" : "AstrenShifter profile JSON copied!", "success");
          }
        }
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    });
  }
  const impBtn = $("btn-shifter-import");
  if (impBtn && !impBtn.dataset.bound) {
    impBtn.dataset.bound = "1";
    impBtn.addEventListener("click", () => {
      openShifterJsonModal("import", "");
    });
  }
  const jsonCloseBtn = $("btn-shifter-json-close");
  if (jsonCloseBtn && !jsonCloseBtn.dataset.bound) {
    jsonCloseBtn.dataset.bound = "1";
    jsonCloseBtn.addEventListener("click", closeShifterJsonModal);
  }
  const jsonModal = $("shifter-json-modal");
  if (jsonModal && !jsonModal.dataset.bound) {
    jsonModal.dataset.bound = "1";
    jsonModal.addEventListener("click", (ev) => {
      if (ev.target === jsonModal) closeShifterJsonModal();
    });
    window.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape") return;
      if (!jsonModal.classList.contains("hidden")) {
        closeShifterJsonModal();
      } else if (shifterState.inspectId) {
        shifterState.inspectId = null;
        renderShifterInspector();
        renderShifterHudStage();
      }
    });
  }
  const jsonCopyBtn = $("btn-shifter-json-copy");
  if (jsonCopyBtn && !jsonCopyBtn.dataset.bound) {
    jsonCopyBtn.dataset.bound = "1";
    jsonCopyBtn.addEventListener("click", async () => {
      const ta = $("shifter-json-textarea");
      if (!ta?.value) return;
      const ok = await copyTextSafe(ta.value);
      showToast(
        ok
          ? (state.config?.language === "ar" ? "تم النسخ بنجاح!" : "Copied to clipboard!")
          : (state.config?.language === "ar" ? "حدد النص واضغط Ctrl+C للنسخ." : "Select the text and press Ctrl+C."),
        ok ? "success" : "info"
      );
    });
  }
  const jsonApplyBtn = $("btn-shifter-json-apply");
  if (jsonApplyBtn && !jsonApplyBtn.dataset.bound) {
    jsonApplyBtn.dataset.bound = "1";
    jsonApplyBtn.addEventListener("click", async () => {
      if (!api()?.import_shift_gui_profile) return;
      const ta = $("shifter-json-textarea");
      const raw = (ta?.value || "").trim();
      if (!raw) return;
      try {
        const res = await api().import_shift_gui_profile(raw);
        if (res?.config && shifterState.data) {
          Object.assign(shifterState.data, res.config);
          closeShifterJsonModal();
          renderShifterStudio();
          showToast(state.config?.language === "ar" ? "تم استيراد البروفايل بنجاح!" : "Profile imported!", "success");
        }
      } catch (err) {
        showToast(err.message || String(err), "error");
      }
    });
  }
  const resetBtn = $("btn-shifter-reset-layout");
  if (resetBtn && !resetBtn.dataset.bound) {
    resetBtn.dataset.bound = "1";
    resetBtn.addEventListener("click", async () => {
      if (!api()?.reset_shift_gui_layout) return;
      const res = await api().reset_shift_gui_layout();
      if (res?.config && shifterState.data) {
        Object.assign(shifterState.data, res.config);
        renderShifterStudio();
        showToast(state.config?.language === "ar" ? "تمت إعادة تخطيط الـ HUD." : "HUD layout reset.", "success");
      }
    });
  }
  const closeIns = $("btn-shifter-inspector-close");
  if (closeIns && !closeIns.dataset.bound) {
    closeIns.dataset.bound = "1";
    closeIns.addEventListener("click", () => {
      shifterState.inspectId = null;
      renderShifterInspector();
    });
  }
  const resetModBtn = $("btn-shifter-inspector-reset");
  if (resetModBtn && !resetModBtn.dataset.bound) {
    resetModBtn.dataset.bound = "1";
    resetModBtn.addEventListener("click", () => {
      const data = shifterState.data;
      const id = shifterState.inspectId;
      if (!data || !id) return;
      const spec = (data.catalog?.modules || []).find((m) => m.id === id);
      if (!spec || !data.modules?.[id]) return;
      const defaults = {};
      (spec.settings || []).forEach((s) => { defaults[s.key] = s.default; });
      data.modules[id].scale = 1.0;
      data.modules[id].show_background = true;
      data.modules[id].x = spec.x;
      data.modules[id].y = spec.y;
      data.modules[id].settings = defaults;
      scheduleSaveShifter();
      renderShifterStudio();
      showToast(state.config?.language === "ar" ? "تمت إعادة إعدادات الموديول للافتراضي." : `${spec.name} reset to defaults.`, "success");
    });
  }
  document.querySelectorAll(".shifter-preset-btn").forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", async () => {
      if (!api()?.apply_shift_gui_preset) return;
      const res = await api().apply_shift_gui_preset(btn.dataset.preset);
      if (res?.config && shifterState.data) {
        Object.assign(shifterState.data, res.config);
        renderShifterStudio();
      }
    });
  });
  document.querySelectorAll(".shifter-cat-btn").forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", () => {
      shifterState.category = btn.dataset.cat || "all";
      document.querySelectorAll(".shifter-cat-btn").forEach((b) => b.classList.toggle("active", b === btn));
      renderShifterModuleGrid();
    });
  });
  const search = $("shifter-search-input");
  if (search && !search.dataset.bound) {
    search.dataset.bound = "1";
    let searchTimer = null;
    search.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        shifterState.search = search.value.trim().toLowerCase();
        renderShifterModuleGrid();
      }, 90);
    });
  }
}

function renderShifterStudio() {
  const data = shifterState.data;
  if (!data) return;

  const pill = $("shifter-compat-pill");
  if (pill && data.support) {
    pill.textContent = data.support.supported
      ? `${(data.instance_loader || "fabric").toUpperCase()} ${data.instance_mc || ""} • Ready`
      : (data.support.message || "Requires Fabric / NeoForge / Forge");
    pill.classList.toggle("ready", Boolean(data.support.supported));
    pill.classList.toggle("warn", !data.support.supported);
  }
  const catalog = data.catalog?.modules || [];
  const activeCount = catalog.filter((m) => data.modules?.[m.id]?.enabled).length;
  const counter = $("shifter-active-counter");
  if (counter) counter.textContent = `${activeCount} / ${catalog.length} ON`;

  const en = $("shifter-enabled-toggle");
  if (en) en.checked = Boolean(data.enabled);
  const snap = $("shifter-snap-toggle");
  if (snap) snap.checked = Boolean(data.snap_grid);
  const f3 = $("shifter-f3-toggle");
  if (f3) f3.checked = Boolean(data.hide_in_f3);
  const border = $("shifter-border-toggle");
  if (border) border.checked = Boolean(data.show_border);
  const op = $("shifter-opacity-slider");
  if (op) op.value = String(data.bg_opacity ?? 0.86);
  const ov = $("shifter-opacity-val");
  if (ov) ov.textContent = `${Math.round((data.bg_opacity ?? 0.86) * 100)}%`;
  const keyLbl = $("shifter-menu-key-label");
  if (keyLbl && !shifterState.recordingKey) keyLbl.textContent = data.menu_key || "RSHIFT";

  document.querySelectorAll(".shifter-preset-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.preset === data.active_profile);
  });

  const swWrap = $("shifter-accent-swatches");
  if (swWrap && data.catalog?.swatches) {
    swWrap.innerHTML = "";
    data.catalog.swatches.forEach((hex) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `shifter-swatch ${(data.accent_color || "").toUpperCase() === hex.toUpperCase() ? "active" : ""}`;
      b.style.background = hex;
      b.title = hex;
      b.addEventListener("click", () => {
        data.accent_color = hex;
        scheduleSaveShifter();
        renderShifterStudio();
      });
      swWrap.appendChild(b);
    });
  }

  renderShifterHudStage();
  renderShifterInspector();
  renderShifterModuleGrid();
}

function renderShifterHudStage() {
  const stage = $("shifter-hud-stage");
  const layer = $("shifter-hud-layer") || stage;
  const guideX = $("shifter-guide-x");
  const guideY = $("shifter-guide-y");
  const data = shifterState.data;
  if (!stage || !layer || !data) return;
  layer.innerHTML = "";
  const catalog = data.catalog?.modules || [];
  const accent = data.accent_color || "#C8F560";
  const alpha = Math.max(0.15, Math.min(1.0, Number(data.bg_opacity ?? 0.86)));

  catalog.filter((m) => m.hud).forEach((m) => {
    const st = data.modules?.[m.id];
    if (!st || !st.enabled) return;
    const chip = document.createElement("div");
    chip.className = `shifter-hud-chip ${shifterState.inspectId === m.id ? "inspecting" : ""}`;
    const chipScale = Math.max(0.65, Math.min(1.55, Number(st.scale || 1.0)));
    chip.style.transform = `scale(${chipScale.toFixed(2)})`;
    chip.style.transformOrigin = "top left";
    if (m.id === "keystrokes") {
      chip.innerHTML = `<div class="shifter-mini-keys"><span></span><span class="lit">W</span><span></span><span>A</span><span>S</span><span>D</span></div>`;
    } else {
      chip.textContent = SHIFTER_PREVIEW_LABELS[m.id] || m.name;
    }
    chip.style.left = `${Math.round((st.x || 0) * 84)}%`;
    chip.style.top = `${Math.round((st.y || 0) * 82)}%`;
    chip.style.background = st.show_background === false ? "transparent" : `rgba(20, 22, 26, ${alpha.toFixed(2)})`;
    chip.style.borderColor = data.show_border && st.show_background !== false ? accent : "transparent";
    chip.style.color = (m.id === "fps" || m.id === "togglesprint" || m.id === "direction" || m.id === "reach") ? accent : "#F2F4F8";

    chip.addEventListener("dblclick", () => {
      shifterState.inspectId = m.id;
      renderShifterInspector();
      renderShifterHudStage();
    });

    chip.addEventListener("mousedown", (ev) => {
      ev.preventDefault();
      const rect = stage.getBoundingClientRect();
      const chipRect = chip.getBoundingClientRect();
      const offX = ev.clientX - chipRect.left;
      const offY = ev.clientY - chipRect.top;
      const onMove = (mv) => {
        let nx = (mv.clientX - rect.left - offX) / Math.max(1, rect.width - chipRect.width);
        let ny = (mv.clientY - rect.top - offY) / Math.max(1, rect.height - chipRect.height);
        nx = Math.max(0, Math.min(1, nx));
        ny = Math.max(0, Math.min(1, ny));
        if (data.snap_grid) {
          nx = Math.round(nx * 40) / 40;
          ny = Math.round(ny * 20) / 20;
        }
        const nearCx = Math.abs(nx - 0.5) < 0.03;
        const nearCy = Math.abs(ny - 0.5) < 0.04;
        if (nearCx) nx = 0.5;
        if (nearCy) ny = 0.5;
        if (guideX) guideX.classList.toggle("hidden", !nearCx);
        if (guideY) guideY.classList.toggle("hidden", !nearCy);
        st.x = Number(nx.toFixed(4));
        st.y = Number(ny.toFixed(4));
        chip.style.left = `${Math.round(st.x * 84)}%`;
        chip.style.top = `${Math.round(st.y * 82)}%`;
      };
      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        if (guideX) guideX.classList.add("hidden");
        if (guideY) guideY.classList.add("hidden");
        scheduleSaveShifter();
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });
    layer.appendChild(chip);
  });
}

function renderShifterInspector() {
  const panel = $("shifter-inspector");
  const body = $("shifter-inspector-body");
  const data = shifterState.data;
  if (!panel || !body || !data) return;
  const spec = (data.catalog?.modules || []).find((m) => m.id === shifterState.inspectId);
  if (!spec) {
    panel.classList.add("hidden");
    return;
  }
  panel.classList.remove("hidden");
  const nameEl = $("shifter-inspector-name");
  const descEl = $("shifter-inspector-desc");
  if (nameEl) nameEl.textContent = `${spec.name} — Settings`;
  if (descEl) descEl.textContent = spec.desc;

  const st = data.modules[spec.id];
  if (!st.settings) st.settings = {};
  body.innerHTML = "";

  if (spec.hud) {
    const bgRow = document.createElement("label");
    bgRow.className = "shifter-setting-row";
    bgRow.innerHTML = `<span>${t("shifter_show_bg", "Show Background")}</span>`;
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = st.show_background !== false;
    cb.addEventListener("change", () => {
      st.show_background = Boolean(cb.checked);
      scheduleSaveShifter();
      renderShifterHudStage();
    });
    bgRow.appendChild(cb);
    body.appendChild(bgRow);
  }

  (spec.settings || []).forEach((s) => {
    const row = document.createElement("label");
    row.className = "shifter-setting-row";
    const lbl = document.createElement("span");
    lbl.textContent = s.label;
    row.appendChild(lbl);

    const cur = st.settings[s.key] !== undefined ? st.settings[s.key] : s.default;
    if (s.kind === "toggle") {
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = Boolean(cur);
      cb.addEventListener("change", () => {
        st.settings[s.key] = Boolean(cb.checked);
        scheduleSaveShifter();
      });
      row.appendChild(cb);
    } else if (s.kind === "slider") {
      const wrap = document.createElement("span");
      wrap.className = "shifter-scale-wrap";
      const valSpan = document.createElement("span");
      valSpan.textContent = String(cur);
      const rng = document.createElement("input");
      rng.type = "range";
      rng.min = String(s.min);
      rng.max = String(s.max);
      rng.step = String(s.step);
      rng.value = String(cur);
      rng.addEventListener("input", () => {
        st.settings[s.key] = Number(rng.value);
        valSpan.textContent = rng.value;
        scheduleSaveShifter();
      });
      wrap.append(rng, valSpan);
      row.appendChild(wrap);
    } else if (s.kind === "choice") {
      const sel = document.createElement("select");
      (s.choices || []).forEach((c) => {
        const opt = document.createElement("option");
        opt.value = c;
        opt.textContent = c.toUpperCase();
        opt.selected = String(cur).toLowerCase() === c.toLowerCase();
        sel.appendChild(opt);
      });
      sel.addEventListener("change", () => {
        st.settings[s.key] = sel.value;
        scheduleSaveShifter();
      });
      row.appendChild(sel);
    }
    body.appendChild(row);
  });
}

function renderShifterModuleGrid() {
  const grid = $("shifter-module-grid");
  const data = shifterState.data;
  if (!grid || !data) return;
  const catalog = data.catalog?.modules || [];
  const q = shifterState.search;
  const cat = shifterState.category;
  const frag = document.createDocumentFragment();

  catalog.forEach((m) => {
    if (cat !== "all" && m.category !== cat) return;
    if (q && !`${m.id} ${m.name} ${m.desc} ${m.category}`.toLowerCase().includes(q)) return;
    const st = data.modules?.[m.id] || { enabled: false, scale: 1.0 };

    const card = document.createElement("div");
    card.className = `shifter-mod-card ${st.enabled ? "enabled" : ""}`;

    const top = document.createElement("div");
    top.className = "shifter-mod-top";
    const title = document.createElement("span");
    title.className = "shifter-mod-title";
    title.textContent = m.name;
    const badge = document.createElement("span");
    badge.className = "shifter-mod-cat";
    badge.textContent = m.category;
    top.append(title, badge);

    const desc = document.createElement("p");
    desc.className = "shifter-mod-desc";
    desc.textContent = m.desc;

    const foot = document.createElement("div");
    foot.className = "shifter-mod-foot";

    if (m.hud) {
      const wrap = document.createElement("label");
      wrap.className = "shifter-scale-wrap";
      const lbl = document.createElement("span");
      lbl.textContent = `${Number(st.scale || 1).toFixed(1)}x`;
      const slider = document.createElement("input");
      slider.type = "range";
      slider.min = "0.5";
      slider.max = "2.5";
      slider.step = "0.1";
      slider.value = String(st.scale || 1.0);
      slider.addEventListener("input", () => {
        st.scale = Number(slider.value);
        lbl.textContent = `${st.scale.toFixed(1)}x`;
        scheduleSaveShifter();
        renderShifterHudStage();
      });
      wrap.append(slider, lbl);
      foot.appendChild(wrap);
    } else {
      foot.appendChild(document.createElement("span"));
    }

    const actions = document.createElement("div");
    actions.className = "shifter-mod-actions";

    const gear = document.createElement("button");
    gear.type = "button";
    gear.className = "shifter-gear-btn";
    gear.textContent = "⚙";
    gear.title = "Configure module";
    gear.addEventListener("click", () => {
      shifterState.inspectId = shifterState.inspectId === m.id ? null : m.id;
      renderShifterInspector();
      renderShifterHudStage();
    });

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `shifter-toggle-btn ${st.enabled ? "on" : ""}`;
    btn.textContent = st.enabled ? "ON" : "OFF";
    btn.addEventListener("click", () => {
      st.enabled = !st.enabled;
      data.active_profile = "custom";
      scheduleSaveShifter();
      renderShifterStudio();
    });

    actions.append(gear, btn);
    foot.appendChild(actions);
    card.append(top, desc, foot);
    frag.appendChild(card);
  });
  grid.replaceChildren(frag);
}

// =============================================================================
// MULTI-ONGLET WORKSPACE TABS ENGINE (Mods + Resource Packs + Play, etc.)
// =============================================================================
const _ongletState = {
  nextId: 2,
  activeId: 1,
  switching: false,
  tabs: [
    { id: 1, tabId: "play", subType: "", title: "Play", searchQuery: "", scrollTop: 0 },
  ],
};

function _ongletLabelFor(tabId, subType) {
  if (tabId === "mods" || tabId === "modpacks") {
    if (subType === "resourcepack") return "Resource Packs";
    if (subType === "shader") return "Shaders";
    if (subType === "modpack") return "Modpacks";
    return "Mods";
  }
  const map = {
    play: "Play",
    servers: "Servers",
    boost: "Boost & Mods",
    shifter: "AstrenShifter",
    content: "Worlds & Packs",
    skins: "Skins",
    versions: "Versions",
    downloads: "Downloads",
    accounts: "Accounts",
    java: "Java",
    settings: "Settings",
    update: "Update",
    console: "Console",
  };
  return map[tabId] || tabId;
}

function _saveActiveOngletSnapshot() {
  const cur = _ongletState.tabs.find((x) => x.id === _ongletState.activeId);
  if (!cur) return;
  const ws = document.querySelector(".astren-workspace");
  if (ws) cur.scrollTop = ws.scrollTop || 0;
  if (cur.tabId === "mods" || cur.tabId === "modpacks") {
    const typeSel = document.getElementById("modpack-type-filter");
    if (typeSel && typeSel.value) cur.subType = typeSel.value;
    const searchEl = document.getElementById("modpack-search");
    if (searchEl) cur.searchQuery = searchEl.value || "";
    cur.title = _ongletLabelFor(cur.tabId, cur.subType);
  }
}

function renderOngletsBar() {
  const listEl = document.getElementById("onglets-list");
  if (!listEl) return;
  listEl.innerHTML = "";
  _ongletState.tabs.forEach((tab) => {
    const item = document.createElement("div");
    item.className = "onglet-item" + (tab.id === _ongletState.activeId ? " active" : "");
    item.setAttribute("role", "tab");
    item.setAttribute("aria-selected", tab.id === _ongletState.activeId ? "true" : "false");
    item.title = tab.title;

    const dot = document.createElement("span");
    const dotCls = tab.tabId === "play" ? "dot-play"
      : (tab.subType === "resourcepack" ? "dot-rp"
      : (tab.subType === "shader" ? "dot-shader"
      : (tab.tabId === "modpacks" || tab.subType === "modpack" ? "dot-pack"
      : (tab.tabId === "mods" ? "dot-mods"
      : (tab.tabId === "shifter" ? "dot-shifter"
      : (tab.tabId === "servers" ? "dot-server" : "dot-cfg"))))));
    dot.className = "onglet-dot " + dotCls;
    item.appendChild(dot);

    const lbl = document.createElement("span");
    lbl.className = "onglet-title";
    lbl.textContent = tab.title;
    item.appendChild(lbl);

    if (_ongletState.tabs.length > 1) {
      const closeBtn = document.createElement("button");
      closeBtn.className = "onglet-close";
      closeBtn.type = "button";
      closeBtn.textContent = "×";
      closeBtn.title = "Close Tab (Ctrl+W)";
      closeBtn.onclick = (e) => {
        e.stopPropagation();
        closeOnglet(tab.id);
      };
      item.appendChild(closeBtn);
    }

    item.onclick = () => activateOnglet(tab.id);
    item.onauxclick = (e) => {
      if (e.button === 1 && _ongletState.tabs.length > 1) {
        e.preventDefault();
        closeOnglet(tab.id);
      }
    };
    listEl.appendChild(item);
  });
}

function activateOnglet(id) {
  const target = _ongletState.tabs.find((x) => x.id === id);
  if (!target) return;
  _saveActiveOngletSnapshot();
  _ongletState.activeId = id;
  _ongletState.switching = true;
  try {
    switchTab(target.tabId);
    if ((target.tabId === "mods" || target.tabId === "modpacks") && target.subType) {
      const typeSel = document.getElementById("modpack-type-filter");
      const searchEl = document.getElementById("modpack-search");
      const needSearch = (typeSel && typeSel.value !== target.subType) || (searchEl && searchEl.value !== (target.searchQuery || ""));
      if (typeSel) typeSel.value = target.subType;
      if (searchEl) searchEl.value = target.searchQuery || "";
      document.querySelectorAll("#modhub-quick-pills .pill").forEach((pill) => {
        const isMatch = pill.dataset.qtype === target.subType && (pill.dataset.qcat || "all") === "all";
        pill.classList.toggle("active", isMatch);
      });
      if (needSearch && typeof searchModpacks === "function") {
        searchModpacks(false);
      }
    }
    const ws = document.querySelector(".astren-workspace");
    if (ws) ws.scrollTop = target.scrollTop || 0;
  } finally {
    _ongletState.switching = false;
  }
  renderOngletsBar();
}

function openNewOnglet(tabId, subType = "", customTitle = "") {
  _saveActiveOngletSnapshot();
  let nextTabId = tabId;
  let nextSub = subType;
  if (!nextTabId) {
    const existing = _ongletState.tabs.map((x) => `${x.tabId}:${x.subType}`);
    if (!existing.includes("mods:mod")) {
      nextTabId = "mods"; nextSub = "mod";
    } else if (!existing.includes("mods:resourcepack")) {
      nextTabId = "mods"; nextSub = "resourcepack";
    } else if (!existing.includes("mods:shader")) {
      nextTabId = "mods"; nextSub = "shader";
    } else {
      nextTabId = "play"; nextSub = "";
    }
  }
  if (_ongletState.tabs.length >= 9) {
    if (typeof showToast === "function") showToast("Maximum 9 workspace tabs open.", "info");
    return;
  }
  const id = _ongletState.nextId++;
  const title = customTitle || _ongletLabelFor(nextTabId, nextSub);
  _ongletState.tabs.push({ id, tabId: nextTabId, subType: nextSub, title, searchQuery: "", scrollTop: 0 });
  activateOnglet(id);
}

function closeOnglet(id) {
  if (_ongletState.tabs.length <= 1) return;
  const idx = _ongletState.tabs.findIndex((x) => x.id === id);
  if (idx < 0) return;
  _ongletState.tabs.splice(idx, 1);
  if (_ongletState.activeId === id) {
    const fallback = _ongletState.tabs[Math.max(0, idx - 1)] || _ongletState.tabs[0];
    activateOnglet(fallback.id);
  } else {
    renderOngletsBar();
  }
}

function openModpackKitOnglets() {
  _ongletState.tabs = [
    { id: _ongletState.nextId++, tabId: "mods", subType: "mod", title: "Mods", searchQuery: "", scrollTop: 0 },
    { id: _ongletState.nextId++, tabId: "mods", subType: "resourcepack", title: "Resource Packs", searchQuery: "", scrollTop: 0 },
    { id: _ongletState.nextId++, tabId: "play", subType: "", title: "Play", searchQuery: "", scrollTop: 0 },
  ];
  activateOnglet(_ongletState.tabs[0].id);
  if (typeof showToast === "function") showToast("Modpack Kit opened: Mods + Resource Packs + Play.", "success");
}

function initWorkspaceOnglets() {
  const addBtn = document.getElementById("btn-onglet-add");
  const picker = document.getElementById("onglet-picker-menu");
  if (addBtn && picker) {
    addBtn.onclick = (e) => {
      e.stopPropagation();
      picker.classList.toggle("hidden");
    };
    picker.querySelectorAll(".onglet-pick-item").forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        picker.classList.add("hidden");
        openNewOnglet(btn.dataset.pickTab || "play", btn.dataset.pickSub || "");
      };
    });
    document.addEventListener("click", (e) => {
      if (!picker.classList.contains("hidden") && !picker.contains(e.target) && e.target !== addBtn) {
        picker.classList.add("hidden");
      }
    });
  } else if (addBtn) {
    addBtn.onclick = () => openNewOnglet("");
  }
  const kitBtn = document.getElementById("btn-onglet-modpack-kit");
  if (kitBtn) kitBtn.onclick = () => openModpackKitOnglets();

  // Ctrl+Click or Middle-Click on any nav button opens it in a new onglet
  document.querySelectorAll("#nav-list .rail-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        e.stopImmediatePropagation();
        const tid = btn.dataset.tab;
        openNewOnglet(tid, tid === "mods" ? "mod" : (tid === "modpacks" ? "modpack" : ""));
      }
    }, true);
    btn.addEventListener("auxclick", (e) => {
      if (e.button === 1) {
        e.preventDefault();
        const tid = btn.dataset.tab;
        openNewOnglet(tid, tid === "mods" ? "mod" : (tid === "modpacks" ? "modpack" : ""));
      }
    });
  });

  // Sync active onglet title when user changes ModHub type filter
  const typeSel = document.getElementById("modpack-type-filter");
  if (typeSel) {
    typeSel.addEventListener("change", () => {
      const cur = _ongletState.tabs.find((x) => x.id === _ongletState.activeId);
      if (cur && (cur.tabId === "mods" || cur.tabId === "modpacks")) {
        cur.subType = typeSel.value;
        cur.title = _ongletLabelFor(cur.tabId, cur.subType);
        renderOngletsBar();
      }
    });
  }

  // Browser-style shortcuts: Ctrl+T (new tab), Ctrl+W (close tab), Ctrl+1..9 (switch tab)
  window.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : "";
    if (tag === "input" || tag === "textarea" || tag === "select") return;
    const k = (e.key || "").toLowerCase();
    if (k === "t") {
      e.preventDefault();
      openNewOnglet("");
    } else if (k === "w" && _ongletState.tabs.length > 1) {
      e.preventDefault();
      closeOnglet(_ongletState.activeId);
    } else if (k >= "1" && k <= "9") {
      const idx = parseInt(k, 10) - 1;
      if (_ongletState.tabs[idx]) {
        e.preventDefault();
        activateOnglet(_ongletState.tabs[idx].id);
      }
    }
  });

  renderOngletsBar();
}

if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', initWorkspaceOnglets); } else { initWorkspaceOnglets(); }
