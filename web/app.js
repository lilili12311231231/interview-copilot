const $ = (id) => document.getElementById(id);
const state = { auto: true, fs: 30, streaming: false, buf: "" };

// ---------- 连接 ----------
let ws, retry = 0;
function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(proto + "://" + location.host + "/ws");
  ws.onopen = () => { retry = 0; $("conn").classList.add("on"); };
  ws.onclose = () => {
    $("conn").classList.remove("on");
    retry = Math.min(retry + 1, 6);
    setTimeout(connect, 400 * retry);
  };
  ws.onmessage = (ev) => { try { handle(JSON.parse(ev.data)); } catch (e) {} };
}
function send(obj) {
  if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj));
}

// ---------- 消息 ----------
function handle(m) {
  switch (m.type) {
    case "hello":
    case "status": renderState(m); if (m.type === "status") flashPill(m.kind); break;
    case "segment": addLine(m.text, m.asr_ms); break;
    case "level": {
      const v = m.v || 0;
      const on = v > 0.002;
      const el = document.getElementById("lvl");
      if (el) {
        el.style.width = Math.min(100, Math.round(v / 0.05 * 100)) + "%";
        el.style.background = on ? "var(--accent)" : "#33445c";
      }
      const pill = document.querySelector(".pill.lv");
      if (pill) pill.title = "当前电平 " + v.toFixed(4) + (m.stalls ? " / 卡顿 " + m.stalls + " 次" : "");
      break;
    }
    case "refining":
      $("meta").textContent = "听不清，正在用大模型重听…";
      break;
    case "segment_update": {
      const lines = [...$("lines").querySelectorAll(".line")];
      const last = lines[lines.length - 1];
      if (last) { last.className = "line new"; last.textContent = m.text; }
      else addLine(m.text, 0);
      $("meta").textContent = "已用大模型重听最后一句";
      break;
    }
    case "refs":
      $("refs").innerHTML = (m.items || []).map((x) => "<span>引用 · " + esc(x) + "</span>").join("");
      break;
    case "profile":
      $("meta").textContent = "资料已更新：" + (m.profile?.cards?.length || 0) + " 个项目 / " + (m.profile?.resume_chars || 0) + " 字简历";
      break;
    case "question": $("question").textContent = m.text; break;
    case "answer_start":
      setMode(m.style || "normal");
      state.buf = ""; state.streaming = true;
      $("question").textContent = m.question;
      $("answer").textContent = "";
      $("answer").classList.add("streaming");
      $("meta").textContent = "生成中…";
      break;
    case "delta":
      state.buf += m.text;
      $("answer").textContent = fmt(state.buf);
      $("answer").scrollTop = $("answer").scrollHeight;
      break;
    case "answer_end":
      state.streaming = false;
      $("answer").classList.remove("streaming");
      if (m.error) { $("meta").textContent = "生成失败"; break; }
      if (m.cancelled) { $("meta").textContent = "已被新的提问打断"; break; }
      $("meta").textContent = "首字 " + (m.first_ms ?? "-") + "ms · 全文 " + m.ms + "ms · " + m.chars + " 字";
      break;
    case "error": $("meta").textContent = "⚠ " + m.msg; break;
    case "auto": state.auto = m.value; syncAuto(); break;
    case "source": syncSource(m.value); $("meta").textContent = "声源已切换，正在重开采集…"; break;
    case "snapshot":
      if (m.segments && m.segments.length) {
        $("lines").innerHTML = "";
        m.segments.forEach((s) => addLine(s.text, s.asr_ms, true));
      } else {
        $("lines").innerHTML = '<div class="empty">还没听到声音…<br><span class="muted">检查音频设备，或直接手动输入</span></div>';
        $("cnt").textContent = "0";
      }
      $("question").innerHTML = m.question ? esc(m.question) : '<span class="muted">等待面试官提问…</span>';
      state.buf = m.answer || "";
      $("answer").textContent = state.buf ? fmt(state.buf) : "";
      $("refs").innerHTML = "";
      break;
    case "cleared":
      $("lines").innerHTML = '<div class="empty">已清空</div>';
      $("cnt").textContent = "0"; break;
  }
}

const MODE_LABEL = { normal: "要点", shorter: "更短", star: "STAR" };
function setMode(style) {
  const label = MODE_LABEL[style] || style;
  const el = $("mode");
  if (el) {
    el.textContent = label;
    el.classList.toggle("star", style === "star");
  }
  const pill = $("modePill");
  if (pill) {
    pill.innerHTML = "模式 <b>" + esc(label) + "</b>";
    pill.classList.toggle("star", style === "star");
  }
}

function fmt(t) {
  return t.replace(/([。！？!?])\s*/g, "$1\n").replace(/\n{2,}/g, "\n").trim();
}

function addLine(text, ms, quiet) {
  const box = $("lines");
  if (box.querySelector(".empty")) box.innerHTML = "";
  if (!quiet) [...box.querySelectorAll(".line.new")].forEach((n) => n.classList.remove("new"));
  const div = document.createElement("div");
  div.className = quiet ? "line" : "line new";
  div.textContent = text;
  if (ms) { const s = document.createElement("span"); s.className = "muted"; s.textContent = "  " + ms + "ms"; div.appendChild(s); }
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
  $("cnt").textContent = box.querySelectorAll(".line").length;
}

// ---------- 状态 ----------
const LABEL = {
  audio: { starting: "启动中", ready: "就绪", error: "异常", demo: "演示" },
  asr: { idle: "待加载", loading: "加载中", ready: "就绪", error: "失败", demo: "演示" },
  llm: { ready: "就绪", "no-key": "未配置" },
};
function renderState(m) {
  if (m.demo) $("demoTag").hidden = false;
  const s = m.state || {};
  if (typeof m.auto === "boolean") { state.auto = m.auto; syncAuto(); }
  const audio = m.audio || {}, asr = m.asr || {}, llm = m.llm || {};
  const pills = [
    { k: "音频", v: (LABEL.audio[s.audio] || s.audio || "-") + (audio.device ? " · " + short(audio.device) : ""),  ok: s.audio === "ready" || s.audio === "demo", bad: s.audio === "error" },
    { k: "识别", v: (LABEL.asr[s.asr] || s.asr || "-") + (asr.model ? " · " + asr.model : ""), ok: s.asr === "ready" || s.asr === "demo", bad: s.asr === "error" },
    { k: "模型", v: (LABEL.llm[s.llm] || s.llm || "-") + (llm.model ? " · " + llm.model : ""), ok: s.llm === "ready", bad: s.llm === "no-key" },
  ];
  $("pills").innerHTML = pills.map((p) =>
    '<span class="pill ' + (p.ok ? "ok" : p.bad ? "bad" : "") + '">' + p.k + " <b>" + esc(p.v) + "</b></span>"
  ).join("");
  if (audio.error) $("meta").textContent = "音频：" + audio.error;
  if (asr.error) $("meta").textContent = "识别：" + asr.error;
}
function short(s) { return s.length > 26 ? s.slice(0, 24) + "…" : s; }
function esc(s) { return String(s).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c])); }
function flashPill(kind) { /* 预留：状态变化时的高亮动画 */ }

// ---------- 交互 ----------
function syncAuto() {
  const b = $("btnAuto");
  b.textContent = "自动作答 " + (state.auto ? "开" : "关");
  b.classList.toggle("on", state.auto);
}
$("btnAuto").onclick = () => send({ type: "set_auto", value: !state.auto });
state.source = "loopback";
$("btnSource").onclick = () => {
  const next = state.source === "loopback" ? "microphone" : "loopback";
  send({ type: "set_source", value: next });
};
function syncSource(v) {
  state.source = v;
  $("btnSource").textContent = "声源：" + (v === "loopback" ? "系统" : "麦克风");
}
syncSource("loopback");
$("btnFull").onclick = () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen();
$("askForm").onsubmit = (e) => {
  e.preventDefault();
  const v = $("askInput").value.trim();
  if (!v) return;
  send({ type: "ask", text: v });
  $("askInput").value = "";
};
function setFont(d) {
  state.fs = Math.max(18, Math.min(52, state.fs + d));
  document.documentElement.style.setProperty("--fs", state.fs + "px");
  localStorage.setItem("fs", state.fs);
}
$("btnFontUp").onclick = () => setFont(2);
$("btnFontDown").onclick = () => setFont(-2);
state.fs = Number(localStorage.getItem("fs") || 30);
document.documentElement.style.setProperty("--fs", state.fs + "px");

// 手机访问地址：桌面端显示一次，点一下复制
let lastUrl = "";
async function refreshNet() {
  try {
    const info = await (await fetch("/api/net", { cache: "no-store" })).json();
    const ip = (info.ips || [])[0];
    if (!ip) return;
    const url = "http://" + ip + ":" + info.port;
    const el = $("phoneUrl");
    el.hidden = false;
    if (url !== lastUrl) {          // 网络换了才会变
      lastUrl = url;
      el.textContent = "手机：" + ip + ":" + info.port;
    }
    el.onclick = () => {
      navigator.clipboard?.writeText(url);
      el.textContent = "已复制 " + url;
      setTimeout(() => { el.textContent = "手机：" + ip + ":" + info.port; }, 1500);
    };
  } catch (e) { }
}
refreshNet();
setInterval(refreshNet, 10000);

// 手机常亮：息屏就断线，所以给个开关
let wakeLock = null;
const wakeBtn = $("btnWake");
if ("wakeLock" in navigator && window.isSecureContext) {   // http 局域网下浏览器不给用
  wakeBtn.hidden = false;
  const syncWake = () => {
    wakeBtn.classList.toggle("on", !!wakeLock);
    wakeBtn.textContent = wakeLock ? "常亮 开" : "保持常亮";
  };
  wakeBtn.onclick = async () => {
    try {
      if (wakeLock) { await wakeLock.release(); wakeLock = null; }
      else { wakeLock = await navigator.wakeLock.request("screen"); wakeLock.addEventListener("release", () => { wakeLock = null; syncWake(); }); }
    } catch (e) { }
    syncWake();
  };
  document.addEventListener("visibilitychange", async () => {
    if (document.visibilityState === "visible" && !wakeLock) {
      try { wakeLock = await navigator.wakeLock.request("screen"); } catch (e) {}
      syncWake();
    }
  });
  syncWake();
}

document.addEventListener("keydown", (e) => {
  if (!e.altKey) return;
  const k = e.key;
  if (k === "1") { e.preventDefault(); send({ type: "regen", style: "normal" }); }
  if (k === "2") { e.preventDefault(); send({ type: "regen", style: "shorter" }); }
  if (k === "3") { e.preventDefault(); send({ type: "regen", style: "star" }); }
  if (k === "4") { e.preventDefault(); send({ type: "clear" }); $("answer").textContent = ""; }
  if (k === "5") { e.preventDefault(); send({ type: "refine" }); }
});

connect();
