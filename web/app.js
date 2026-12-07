const $ = (id) => document.getElementById(id);
const isMobile = () => window.matchMedia("(max-width: 960px), (max-height: 520px) and (pointer: coarse)").matches;

const state = {
  auto: true,
  style: "normal",
  source: "loopback",
  fsDesk: Number(localStorage.getItem("fs") || 28),
  fsMob: Number(localStorage.getItem("fs_m") || 21),
  streaming: false,
  buf: "",
  sheetOpen: false,
  segments: [],
};

const MODE_LABEL = { normal: "要点", shorter: "精简", star: "STAR", formal: "正式" };
const PLACEHOLDER_HTML =
  '<div class="a-placeholder">' +
  '<div class="a-ph-title">准备就绪，等待提问</div>' +
  '<div class="a-ph-sub">识别到问题后将自动流式生成口语化回答；上方可随时切换 <b>要点 / 精简 / STAR</b> 模式</div>' +
  "</div>";

// ---------- 连接 ----------
let ws, retry = 0;
function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(proto + "://" + location.host + "/ws");
  ws.onopen = () => {
    retry = 0;
    $("conn").classList.add("on");
  };
  ws.onclose = () => {
    $("conn").classList.remove("on");
    $("mobileHealth").textContent = "断线重连…";
    $("mobileHealth").className = "m-health bad";
    retry = Math.min(retry + 1, 6);
    setTimeout(connect, 400 * retry);
  };
  ws.onmessage = (ev) => {
    try { handle(JSON.parse(ev.data)); } catch (e) {}
  };
}
function send(obj) {
  if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj));
}

// ---------- 消息 ----------
function handle(m) {
  switch (m.type) {
    case "hello":
    case "status":
      renderState(m);
      break;
    case "segment":
      pushSegment(m.text, m.asr_ms, false);
      break;
    case "level": {
      const v = m.v || 0;
      const on = v > 0.002;
      const el = $("lvl");
      if (el) {
        el.style.width = Math.min(100, Math.round((v / 0.05) * 100)) + "%";
        el.style.background = on ? "var(--emerald)" : "#2c3a4f";
      }
      const wrap = el?.parentElement;
      if (wrap) wrap.title = "当前电平 " + v.toFixed(4) + (m.stalls ? " / 卡顿 " + m.stalls + " 次" : "");
      break;
    }
    case "refining":
      setMeta("听不清，正在用大模型重听…");
      break;
    case "segment_update": {
      if (state.segments.length) {
        state.segments[state.segments.length - 1].text = m.text;
      } else {
        state.segments.push({ text: m.text, ms: 0 });
      }
      renderSegments();
      setMeta("已用大模型重听最后一句");
      break;
    }
    case "refs":
      renderRefs(m.items || []);
      break;
    case "profile":
      setMeta("资料已更新：" + (m.profile?.cards?.length || 0) + " 张卡片");
      break;
    case "style":
      setMode(m.value || "normal");
      break;
    case "question":
      setQuestion(m.text);
      break;
    case "answer_start":
      setMode(m.style || state.style || "normal");
      state.buf = "";
      state.streaming = true;
      setQuestion(m.question);
      $("answer").innerHTML = "";
      $("answer").classList.add("streaming");
      setMeta("正在生成…");
      break;
    case "delta":
      state.buf += m.text;
      renderAnswer(state.buf, true);
      scrollAnswerBottom();
      break;
    case "answer_end": {
      const wasStreaming = state.streaming;
      state.streaming = false;
      $("answer").classList.remove("streaming");
      renderAnswer(state.buf, false);
      if (m.error) { setMeta("生成失败"); break; }
      if (m.cancelled) { if (wasStreaming) setMeta("已切换至新回答"); break; }
      setMeta("首字 " + (m.first_ms ?? "-") + "ms · 全文 " + m.ms + "ms · " + m.chars + " 字");
      break;
    }
    case "error":
      setMeta("⚠ " + m.msg, true);
      break;
    case "auto":
      state.auto = !!m.value;
      syncAuto();
      break;
    case "source":
      syncSource(m.value);
      setMeta("声源已切换为" + (m.value === "loopback" ? "系统声音" : "麦克风"));
      break;
    case "snapshot":
      if (typeof m.auto === "boolean") { state.auto = m.auto; syncAuto(); }
      if (m.style) setMode(m.style);
      state.segments = (m.segments || []).map((s) => ({ text: s.text, ms: s.asr_ms }));
      renderSegments(true);
      setQuestion(m.question || "");
      renderRefs(m.refs || []);
      state.buf = m.answer || "";
      state.streaming = false;
      $("answer").classList.remove("streaming");
      if (state.buf) renderAnswer(state.buf, false);
      else $("answer").innerHTML = PLACEHOLDER_HTML;
      break;
    case "cleared":
      state.segments = [];
      renderSegments(true);
      setQuestion("");
      renderRefs([]);
      state.buf = "";
      state.streaming = false;
      $("answer").classList.remove("streaming");
      $("answer").innerHTML = PLACEHOLDER_HTML;
      setMeta("已清屏");
      break;
  }
}

function setMeta(text, isWarn) {
  const m = $("meta"), mm = $("mobileMeta");
  if (m) { m.textContent = text; m.classList.toggle("warn", !!isWarn); }
  if (mm) { mm.textContent = text; mm.classList.toggle("warn", !!isWarn); }
}

function setQuestion(q) {
  const el = $("question");
  if (!el) return;
  if (q && q.trim()) {
    el.textContent = q.trim();
    el.classList.remove("is-empty");
  } else {
    el.innerHTML = '<span class="muted">等待面试官提问…</span>';
    el.classList.add("is-empty");
  }
}

function renderRefs(items) {
  $("refs").innerHTML = (items || []).map((x) => '<span class="ref-chip">' + esc(x) + "</span>").join("");
}

// ---------- 提词器排版渲染 ----------
const STAR_PREFIX = /^(情境|任务|行动|结果)[：:]\s*(.*)$/;

function renderAnswer(raw, streaming) {
  const box = $("answer");
  const trimmed = (raw || "").trim();
  if (!trimmed) {
    if (!streaming) box.innerHTML = PLACEHOLDER_HTML;
    return;
  }

  // 按句切分并整理成易读的口播提词块
  const normalized = trimmed
    .replace(/([。！？!?])\s*/g, "$1\n")
    .replace(/\n{2,}/g, "\n")
    .trim();
  const lines = normalized.split("\n").map((s) => s.trim()).filter(Boolean);

  const html = lines.map((line, idx) => {
    const starMatch = line.match(STAR_PREFIX);
    if (starMatch) {
      return (
        '<div class="a-block star-row">' +
        '<span class="star-tag">' + esc(starMatch[1]) + "</span>" +
        '<span class="a-txt">' + esc(starMatch[2]) + "</span>" +
        "</div>"
      );
    }
    const cls = idx === 0 ? "a-block lead" : "a-block";
    return '<div class="' + cls + '"><span class="a-txt">' + esc(line) + "</span></div>";
  }).join("");

  box.innerHTML = html;
}

function scrollAnswerBottom() {
  const a = $("answer");
  if (a && a.scrollHeight > a.clientHeight) a.scrollTop = a.scrollHeight;
  const stg = $("stage");
  if (stg && stg.scrollHeight > stg.clientHeight) stg.scrollTop = stg.scrollHeight;
}

// ---------- 语音转写列表（桌面侧栏 + 手机抽屉） ----------
function pushSegment(text, ms) {
  state.segments.push({ text, ms });
  if (state.segments.length > 30) state.segments.shift();
  renderSegments(false);
}

function renderSegments(quiet) {
  const box = $("lines");
  const mBox = $("mobileLines");
  const total = state.segments.length;
  $("cnt").textContent = String(total);
  $("peekCnt").textContent = total + (state.sheetOpen ? " ▴" : " ▾");

  if (!total) {
    box.innerHTML = '<div class="empty">还没听到声音…<br><span class="muted">检查音频设备，或直接在下方输入</span></div>';
    if (mBox) mBox.innerHTML = '<div class="empty-sm">暂无识别记录</div>';
    $("peekText").textContent = "等待面试官说话…";
    $("peekText").classList.add("muted");
    return;
  }

  const latest = state.segments[total - 1];
  $("peekText").textContent = latest.text;
  $("peekText").classList.remove("muted");

  const makeNode = (seg, isLast) => {
    const div = document.createElement("div");
    div.className = !quiet && isLast ? "line new" : "line";
    div.title = "点击让 AI 直接回答这句";
    const spanTxt = document.createElement("span");
    spanTxt.textContent = seg.text;
    div.appendChild(spanTxt);
    if (seg.ms) {
      const s = document.createElement("span");
      s.className = "ms-tag";
      s.textContent = seg.ms + "ms";
      div.appendChild(s);
    }
    div.onclick = () => {
      send({ type: "ask", text: seg.text, style: state.style });
      if (state.sheetOpen) toggleSheet(false);
    };
    return div;
  };

  box.innerHTML = "";
  state.segments.forEach((seg, idx) => box.appendChild(makeNode(seg, idx === total - 1)));
  box.scrollTop = box.scrollHeight;

  if (mBox) {
    mBox.innerHTML = "";
    state.segments.slice(-12).reverse().forEach((seg, idx) => {
      mBox.appendChild(makeNode(seg, idx === 0));
    });
  }
}

function toggleSheet(force) {
  state.sheetOpen = typeof force === "boolean" ? force : !state.sheetOpen;
  $("mobileSheet").hidden = !state.sheetOpen;
  $("peekCnt").textContent = state.segments.length + (state.sheetOpen ? " ▴" : " ▾");
}
$("livePeek").onclick = () => toggleSheet();
$("btnCloseSheet").onclick = () => toggleSheet(false);

// 点击问题可展开/收起超长问题
$("question").onclick = () => $("question").classList.toggle("expanded");

// ---------- 模式切换 ----------
function setMode(style) {
  state.style = style || "normal";
  const label = MODE_LABEL[state.style] || state.style;
  const el = $("mode");
  if (el) {
    el.textContent = label;
    el.classList.toggle("star", state.style === "star");
  }
  document.querySelectorAll("#modeSwitch .seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.style === state.style);
  });
}

document.querySelectorAll("#modeSwitch .seg-btn").forEach((btn) => {
  btn.onclick = () => {
    const nextStyle = btn.dataset.style || "normal";
    setMode(nextStyle);
    send({ type: "set_style", style: nextStyle, regen: true });
  };
});

$("btnRegen").onclick = () => send({ type: "regen", style: state.style });
$("btnRefine").onclick = () => send({ type: "refine" });
$("btnClear").onclick = () => send({ type: "clear" });

// ---------- 状态栏渲染 ----------
const LABEL = {
  audio: { starting: "启动中", ready: "就绪", switching: "切换中", error: "异常", demo: "演示" },
  asr: { idle: "待加载", loading: "加载中", ready: "就绪", error: "失败", demo: "演示" },
  llm: { ready: "就绪", "no-key": "未配置" },
};

function renderState(m) {
  if (m.demo) $("demoTag").hidden = false;
  if (m.version) {
    const vt = $("verTag"), mv = $("modalVer");
    if (vt) vt.textContent = "v" + m.version;
    if (mv) mv.textContent = "v" + m.version;
  }
  const s = m.state || {};
  if (typeof m.auto === "boolean") { state.auto = m.auto; syncAuto(); }
  if (m.style) setMode(m.style);
  if (m.config?.audio?.source) syncSource(m.config.audio.source);
  if (m.llm) {
    state.llm = m.llm;
    if (!state.promptedKey && !m.demo && !m.llm.has_key) {
      state.promptedKey = true;
      openSettings();
    }
  }
  if (m.profile) {
    const ps = $("profileSummary");
    if (ps) ps.textContent = (m.profile.cards?.length || 0) + " 张卡片 · " + (m.profile.resume_chars || 0) + " 字简历";
  }

  const audio = m.audio || {}, asr = m.asr || {}, llm = m.llm || {};
  const pills = [
    { k: "音频", v: (LABEL.audio[s.audio] || s.audio || "-") + (audio.device ? " · " + short(audio.device) : ""), ok: s.audio === "ready" || s.audio === "demo", bad: s.audio === "error" },
    { k: "识别", v: (LABEL.asr[s.asr] || s.asr || "-") + (asr.model ? " · " + shortModel(asr.model) : ""), ok: s.asr === "ready" || s.asr === "demo", bad: s.asr === "error" },
    { k: "模型", v: (LABEL.llm[s.llm] || s.llm || "-") + (llm.model ? " · " + llm.model : ""), ok: s.llm === "ready", bad: s.llm === "no-key" },
  ];
  $("pills").innerHTML = pills.map((p) =>
    '<span class="pill ' + (p.ok ? "ok" : p.bad ? "bad" : "") + '">' + p.k + " <b>" + esc(p.v) + "</b></span>"
  ).join("");

  const mh = $("mobileHealth");
  if (mh) {
    const allOk = pills.every((p) => p.ok);
    const anyBad = pills.some((p) => p.bad);
    if (allOk) {
      mh.textContent = "就绪";
      mh.className = "m-health ok";
    } else if (anyBad) {
      const badOne = pills.find((p) => p.bad);
      mh.textContent = badOne.k + "异常";
      mh.className = "m-health bad";
    } else {
      mh.textContent = s.asr === "loading" ? "模型加载中…" : "准备中…";
      mh.className = "m-health warn";
    }
    mh.onclick = () => {
      setMeta(pills.map((p) => p.k + ":" + p.v).join(" | "));
    };
  }

  if (audio.error) setMeta("音频：" + audio.error, true);
  if (asr.error) setMeta("识别：" + asr.error, true);
}

function short(s) { return s.length > 22 ? s.slice(0, 20) + "…" : s; }
function shortModel(s) { const parts = String(s).split(/[\\/]/); return parts[parts.length - 1] || s; }
function esc(s) { return String(s).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c])); }

// ---------- 交互开关与字号 ----------
function syncAuto() {
  const b = $("btnAuto");
  if (isMobile()) {
    b.textContent = state.auto ? "自动" : "手动";
  } else {
    b.textContent = "自动 " + (state.auto ? "开" : "关");
  }
  b.classList.toggle("on", state.auto);
}
$("btnAuto").onclick = () => send({ type: "set_auto", value: !state.auto });

$("btnSource").onclick = () => {
  const next = state.source === "loopback" ? "microphone" : "loopback";
  send({ type: "set_source", value: next });
};
function syncSource(v) {
  state.source = v;
  if (isMobile()) {
    $("btnSource").textContent = v === "loopback" ? "系统" : "麦克风";
  } else {
    $("btnSource").textContent = "声源：" + (v === "loopback" ? "系统" : "麦克风");
  }
}
syncSource("loopback");

$("btnFull").onclick = () =>
  document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.();

$("askForm").onsubmit = (e) => {
  e.preventDefault();
  const input = $("askInput");
  const v = input.value.trim();
  if (!v) return;
  send({ type: "ask", text: v, style: state.style });
  input.value = "";
  input.blur();
};

function applyFontSize() {
  const px = isMobile() ? state.fsMob : state.fsDesk;
  document.documentElement.style.setProperty("--fs", px + "px");
}
function adjustFont(delta) {
  if (isMobile()) {
    state.fsMob = Math.max(16, Math.min(34, state.fsMob + delta));
    localStorage.setItem("fs_m", state.fsMob);
  } else {
    state.fsDesk = Math.max(18, Math.min(52, state.fsDesk + delta));
    localStorage.setItem("fs", state.fsDesk);
  }
  applyFontSize();
}
$("btnFontUp").onclick = () => adjustFont(2);
$("btnFontDown").onclick = () => adjustFont(-2);
window.addEventListener("resize", () => {
  applyFontSize();
  syncAuto();
  syncSource(state.source);
  if (typeof syncWakeBtn === "function") syncWakeBtn();
});
applyFontSize();
syncAuto();

// ---------- 剪贴板复制（兼容局域网 HTTP） ----------
async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(text); return true; } catch (e) {}
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.cssText = "position:fixed;top:-9999px;opacity:0";
    document.body.appendChild(ta);
    ta.focus(); ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch (e) { return false; }
}

// 手机访问地址：桌面端显示，点一下复制
let lastUrl = "";
async function refreshNet() {
  try {
    const info = await (await fetch("/api/net", { cache: "no-store" })).json();
    const ip = (info.ips || [])[0];
    if (!ip) return;
    const url = "http://" + ip + ":" + info.port;
    const el = $("phoneUrl");
    el.hidden = false;
    if (url !== lastUrl) {
      lastUrl = url;
      el.textContent = "手机：" + ip + ":" + info.port;
    }
    el.onclick = async () => {
      const ok = await copyText(url);
      el.textContent = (ok ? "已复制 " : "地址：") + url;
      setTimeout(() => { el.textContent = "手机：" + ip + ":" + info.port; }, 1500);
    };
  } catch (e) {}
}
refreshNet();
setInterval(refreshNet, 10000);

// 手机屏幕常亮（HTTPS / localhost 可用）
let wakeLock = null;
let syncWakeBtn = null;
const wakeBtn = $("btnWake");
if ("wakeLock" in navigator && window.isSecureContext) {
  wakeBtn.hidden = false;
  syncWakeBtn = () => {
    wakeBtn.classList.toggle("on", !!wakeLock);
    wakeBtn.textContent = !isMobile() && wakeLock ? "常亮 开" : "常亮";
  };
  wakeBtn.onclick = async () => {
    try {
      if (wakeLock) { await wakeLock.release(); wakeLock = null; }
      else {
        wakeLock = await navigator.wakeLock.request("screen");
        wakeLock.addEventListener("release", () => { wakeLock = null; syncWakeBtn(); });
      }
    } catch (e) {}
    syncWakeBtn();
  };
  document.addEventListener("visibilitychange", async () => {
    if (document.visibilityState === "visible" && !wakeLock) {
      try { wakeLock = await navigator.wakeLock.request("screen"); } catch (e) {}
      syncWakeBtn();
    }
  });
  syncWakeBtn();
}

// 桌面快捷键 Alt + 1..5
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("settingsModal").hidden) {
    $("settingsModal").hidden = true;
    return;
  }
  if (!e.altKey) return;
  const k = e.key;
  if (k === "1") { e.preventDefault(); setMode("normal"); send({ type: "regen", style: "normal" }); }
  if (k === "2") { e.preventDefault(); setMode("shorter"); send({ type: "regen", style: "shorter" }); }
  if (k === "3") { e.preventDefault(); setMode("star"); send({ type: "regen", style: "star" }); }
  if (k === "4") { e.preventDefault(); send({ type: "clear" }); }
  if (k === "5") { e.preventDefault(); send({ type: "refine" }); }
});

// ---------- 内置 API Key 与资料设置弹窗 ----------
function setCfgMsg(text, kind) {
  const el = $("cfgMsg");
  if (!el) return;
  el.textContent = text || "";
  el.className = "modal-msg" + (kind ? " " + kind : "");
}

let audioDevCache = { loopback: [], microphone: [], source: "loopback", device: "" };

function populateAudioDeviceSelect(src, selectedDev) {
  const sel = $("cfgAudioDevice");
  if (!sel) return;
  const list = src === "microphone" ? (audioDevCache.microphone || []) : (audioDevCache.loopback || []);
  sel.innerHTML = "";
  const autoOpt = document.createElement("option");
  autoOpt.value = "";
  const defName = src === "microphone" ? audioDevCache.default_mic : audioDevCache.default_speaker;
  autoOpt.textContent = defName ? ("自动跟随系统默认（" + defName + "）") : "自动跟随系统默认";
  sel.appendChild(autoOpt);
  list.forEach((name) => {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    sel.appendChild(opt);
  });
  sel.value = selectedDev || "";
  if (sel.value !== (selectedDev || "") && selectedDev) {
    const match = list.find((n) => n.toLowerCase().includes(selectedDev.toLowerCase()));
    if (match) sel.value = match;
  }
}

async function loadAudioDevices() {
  try {
    const r = await fetch("/api/audio/devices", { cache: "no-store" });
    const d = await r.json();
    audioDevCache = d;
    if ($("cfgAudioSource")) $("cfgAudioSource").value = d.source === "microphone" ? "microphone" : "loopback";
    populateAudioDeviceSelect($("cfgAudioSource").value, d.device || "");
  } catch {}
}

function openSettings() {
  const llm = state.llm || {};
  $("cfgBaseUrl").value = llm.base_url || "https://api.deepseek.com/v1";
  $("cfgModel").value = llm.model || "deepseek-chat";
  $("cfgApiKey").value = "";
  $("cfgApiKey").placeholder = llm.has_key ? "已配置 Key（留空则保持不变）" : "请填入你的 API Key（sk-...）";
  setCfgMsg(llm.has_key ? "" : "首次使用：选择模型商并填入 API Key，点击保存即可开始", llm.has_key ? "" : "warn");
  $("settingsModal").hidden = false;
  loadAudioDevices();
}

if ($("cfgAudioSource")) {
  $("cfgAudioSource").onchange = () => {
    populateAudioDeviceSelect($("cfgAudioSource").value, "");
  };
}
if ($("btnRefreshAudio")) {
  $("btnRefreshAudio").onclick = async () => {
    setCfgMsg("正在刷新系统音频设备…", "");
    await loadAudioDevices();
    setCfgMsg("✓ 设备列表已刷新", "ok");
  };
}
if ($("btnApplyAudio")) {
  $("btnApplyAudio").onclick = async () => {
    const source = $("cfgAudioSource").value;
    const device = $("cfgAudioDevice").value;
    setCfgMsg("正在切换音频设备…", "");
    try {
      const r = await fetch("/api/audio/device", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source, device }),
      });
      const d = await r.json();
      if (d.ok) {
        setCfgMsg("✓ 已切换音频设备并保存（" + (device || "自动默认") + "）", "ok");
      } else {
        setCfgMsg("✗ 切换失败：" + (d.error || ""), "bad");
      }
    } catch (e) {
      setCfgMsg("✗ 切换失败：" + e.message, "bad");
    }
  };
}

$("btnSettings").onclick = openSettings;
$("btnCloseSettings").onclick = () => { $("settingsModal").hidden = true; };
$("settingsModal").onclick = (e) => { if (e.target === $("settingsModal")) $("settingsModal").hidden = true; };

document.querySelectorAll("#presetRow .preset-btn").forEach((btn) => {
  btn.onclick = () => {
    $("cfgBaseUrl").value = btn.dataset.url || "";
    $("cfgModel").value = btn.dataset.model || "";
    setCfgMsg("已填入 " + btn.textContent + " 预设，请填 API Key", "");
  };
});

$("btnTestApi").onclick = async () => {
  setCfgMsg("正在测试接口连通性…", "");
  try {
    const r = await fetch("/api/settings/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_url: $("cfgBaseUrl").value.trim(),
        model: $("cfgModel").value.trim(),
        api_key: $("cfgApiKey").value.trim(),
      }),
    });
    const d = await r.json();
    if (d.ok) setCfgMsg("✓ 接口连通正常（返回：" + d.reply + "）", "ok");
    else setCfgMsg("✗ " + (d.error || "连接失败"), "bad");
  } catch (e) {
    setCfgMsg("✗ 请求失败：" + e.message, "bad");
  }
};

$("btnSaveApi").onclick = async () => {
  setCfgMsg("正在保存…", "");
  try {
    const r = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_url: $("cfgBaseUrl").value.trim(),
        model: $("cfgModel").value.trim(),
        api_key: $("cfgApiKey").value.trim(),
      }),
    });
    const d = await r.json();
    if (d.ok) {
      setCfgMsg("✓ 已保存到 config.yaml 并立即生效", "ok");
      setTimeout(() => { $("settingsModal").hidden = true; }, 650);
    } else {
      setCfgMsg("✗ " + (d.error || "保存失败"), "bad");
    }
  } catch (e) {
    setCfgMsg("✗ 保存失败：" + e.message, "bad");
  }
};

$("btnImportProfile").onclick = async () => {
  const resume = $("cfgResume").value.trim();
  const github = $("cfgGithub").value.trim();
  if (!resume && !github) {
    setCfgMsg("请先粘贴简历文本或输入 GitHub 用户名", "warn");
    return;
  }
  setCfgMsg("正在导入资料并重建索引…", "");
  try {
    const r = await fetch("/api/profile/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ resume, github }),
    });
    const d = await r.json();
    if (d.ok) {
      const p = d.profile || {};
      $("profileSummary").textContent = (p.cards?.length || 0) + " 张卡片 · " + (p.resume_chars || 0) + " 字简历";
      setCfgMsg("✓ 资料已导入并生效", "ok");
    } else {
      setCfgMsg("✗ " + (d.error || "导入失败"), "bad");
    }
  } catch (e) {
    setCfgMsg("✗ 导入失败：" + e.message, "bad");
  }
};

connect();
