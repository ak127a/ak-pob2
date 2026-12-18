(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = {
    app: null,
    messages: [],
    historyLoaded: false,
    sending: false,
    recording: false,
    processingVoice: false,
    audio: null,
    audioUrl: null,
    streamAbort: null,
    viewerRaw: "",
    viewerGuideSlug: null,
  };

  const el = {
    charSelect: $("charSelect"),
    syncCharsBtn: $("syncCharsBtn"),
    refreshCharBtn: $("refreshCharBtn"),
    viewCharBtn: $("viewCharBtn"),
    charMeta: $("charMeta"),
    charSnapshotInfo: $("charSnapshotInfo"),
    guideSelect: $("guideSelect"),
    guideMeta: $("guideMeta"),
    viewGuideBtn: $("viewGuideBtn"),
    importGuideBtn: $("importGuideBtn"),
    importGuideWideBtn: $("importGuideWideBtn"),
    modelSelect: $("modelSelect"),
    refreshModelsBtn: $("refreshModelsBtn"),
    voiceSpeedSelect: $("voiceSpeedSelect"),
    autoSpeakToggle: $("autoSpeakToggle"),
    chatHeading: $("chatHeading"),
    chatSubheading: $("chatSubheading"),
    chatScroll: $("chatScroll"),
    messages: $("messages"),
    welcome: $("welcome"),
    suggestions: $("suggestions"),
    messageInput: $("messageInput"),
    sendBtn: $("sendBtn"),
    micBtn: $("micBtn"),
    micMeter: $("micMeter"),
    micMeterBar: $("micMeterBar"),
    voiceStatus: $("voiceStatus"),
    voiceStatusRow: $("voiceStatusRow"),
    stopGenBtn: $("stopGenBtn"),
    stopAudioBtn: $("stopAudioBtn"),
    newChatBtn: $("newChatBtn"),
    footStatus: $("footStatus"),
    statusDot: $("statusDot"),
    modalBackdrop: $("modalBackdrop"),
    modalCloseBtn: $("modalCloseBtn"),
    importCancelBtn: $("importCancelBtn"),
    importSubmitBtn: $("importSubmitBtn"),
    importTitleInput: $("importTitleInput"),
    importUrlInput: $("importUrlInput"),
    importTextInput: $("importTextInput"),
    importFileInput: $("importFileInput"),
    importFileName: $("importFileName"),
    importError: $("importError"),
    viewerBackdrop: $("viewerBackdrop"),
    viewerTitle: $("viewerTitle"),
    viewerSub: $("viewerSub"),
    viewerContent: $("viewerContent"),
    viewerCloseBtn: $("viewerCloseBtn"),
    viewerDoneBtn: $("viewerDoneBtn"),
    viewerCopyBtn: $("viewerCopyBtn"),
    viewerDeleteBtn: $("viewerDeleteBtn"),
    toastContainer: $("toastContainer"),
  };

  function escapeHtml(s) {
    return String(s)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function renderInline(text) {
    let s = escapeHtml(text);
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    return s;
  }

  function mdToHtml(md) {
    if (!md) return "";
    const lines = String(md).replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let inUl = false, inOl = false, inCode = false;
    const closeLists = () => {
      if (inUl) { out.push("</ul>"); inUl = false; }
      if (inOl) { out.push("</ol>"); inOl = false; }
    };
    let para = [];
    const flushPara = () => {
      if (para.length) {
        out.push("<p>" + para.map(renderInline).join("<br>") + "</p>");
        para = [];
      }
    };
    const splitRow = (row) => {
      let s = row.trim();
      if (s.startsWith("|")) s = s.slice(1);
      if (s.endsWith("|")) s = s.slice(0, -1);
      return s.split("|").map((c) => c.trim());
    };
    for (let i = 0; i < lines.length; i++) {
      const raw = lines[i];
      const line = raw.replace(/\s+$/, "");
      if (/^```/.test(line.trim())) {
        closeLists(); flushPara();
        if (!inCode) { out.push("<pre><code>"); inCode = true; }
        else { out.push("</code></pre>"); inCode = false; }
        continue;
      }
      if (inCode) { out.push(escapeHtml(raw) + "\n"); continue; }
      if (!line.trim()) { closeLists(); flushPara(); continue; }
      // Markdown tables
      if (line.includes("|") && i + 1 < lines.length && /^\s*\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$/.test(lines[i + 1])) {
        closeLists(); flushPara();
        const headers = splitRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
          rows.push(splitRow(lines[i]));
          i++;
        }
        i--;
        out.push(
          "<table><thead><tr>" +
          headers.map((h) => `<th>${renderInline(h)}</th>`).join("") +
          "</tr></thead><tbody>" +
          rows.map((r) => "<tr>" + headers.map((_, ci) => `<td>${renderInline(r[ci] ?? "")}</td>`).join("") + "</tr>").join("") +
          "</tbody></table>"
        );
        continue;
      }
      const h = line.match(/^(#{1,4})\s+(.*)$/);
      if (h) {
        closeLists(); flushPara();
        const lvl = Math.min(h[1].length, 3);
        out.push(`<h${lvl}>${renderInline(h[2])}</h${lvl}>`);
        continue;
      }
      if (/^\s*([-*+])\s+/.test(line)) {
        flushPara();
        if (inOl) { out.push("</ol>"); inOl = false; }
        if (!inUl) { out.push("<ul>"); inUl = true; }
        out.push("<li>" + renderInline(line.replace(/^\s*[-*+]\s+/, "")) + "</li>");
        continue;
      }
      if (/^\s*\d+\.\s+/.test(line)) {
        flushPara();
        if (inUl) { out.push("</ul>"); inUl = false; }
        if (!inOl) { out.push("<ol>"); inOl = true; }
        out.push("<li>" + renderInline(line.replace(/^\s*\d+\.\s+/, "")) + "</li>");
        continue;
      }
      if (/^\s*---+\s*$/.test(line)) { closeLists(); flushPara(); out.push("<hr>"); continue; }
      if (/^\s*>\s?/.test(line)) {
        closeLists(); flushPara();
        out.push("<blockquote>" + renderInline(line.replace(/^\s*>\s?/, "")) + "</blockquote>");
        continue;
      }
      closeLists();
      para.push(line);
    }
    closeLists(); flushPara();
    if (inCode) out.push("</code></pre>");
    return out.join("");
  }

  function toast(message, kind = "info", timeout = 4200) {
    if (!message) return;
    const div = document.createElement("div");
    div.className = "toast" + (kind === "error" ? " error" : kind === "ok" ? " ok" : "");
    div.textContent = message;
    el.toastContainer.appendChild(div);
    setTimeout(() => {
      div.style.opacity = "0";
      div.style.transform = "translateY(4px)";
      div.style.transition = "all 0.2s ease";
      setTimeout(() => div.remove(), 220);
    }, timeout);
  }

  function timeAgo(iso) {
    if (!iso) return "unknown time";
    const d = new Date(iso);
    const sec = Math.max(0, Math.floor((Date.now() - d.getTime()) / 1000));
    if (sec < 60) return "just now";
    if (sec < 3600) return `${Math.floor(sec / 60)}m ago`;
    if (sec < 86400) return `${Math.floor(sec / 3600)}h ago`;
    return `${Math.floor(sec / 86400)}d ago`;
  }

  async function api(path, options = {}) {
    const resp = await fetch(path, {
      headers: options.body && !(options.body instanceof Blob) ? { "Content-Type": "application/json" } : {},
      ...options,
    });
    const text = await resp.text();
    let data;
    try { data = text ? JSON.parse(text) : {}; } catch { data = { error: text || resp.statusText }; }
    if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
    return data;
  }

  function setBusy(button, busy) {
    if (!button) return;
    button.disabled = busy;
    if (button === el.refreshCharBtn || button === el.refreshModelsBtn || button === el.syncCharsBtn) {
      button.classList.toggle("spinning", busy);
    }
  }

  function renderState(appState) {
    state.app = appState;
    const chars = appState.characters || [];
    const guides = appState.guides || [];
    const selChar = appState.selected_character || "";

    el.charSelect.innerHTML = chars.map((c) => {
      const name = c.name || "?";
      const cls = c.class || "?";
      const lvl = c.level || "?";
      const league = c.league || "";
      return `<option value="${escapeHtml(name)}" ${name === selChar ? "selected" : ""}>${escapeHtml(name)} — ${escapeHtml(cls)} · lvl ${escapeHtml(String(lvl))}${league ? " · " + escapeHtml(league) : ""}</option>`;
    }).join("");
    if (!chars.length) el.charSelect.innerHTML = `<option value="">No characters found</option>`;

    const snap = appState.snapshot;
    if (snap) {
      el.charMeta.innerHTML = `
        <div class="meta-chip"><span class="k">Class</span><span class="v" title="${escapeHtml(snap.class || "")}">${escapeHtml(snap.class || "?")}</span></div>
        <div class="meta-chip gold"><span class="k">Level</span><span class="v">${escapeHtml(String(snap.level ?? "?"))}</span></div>
        <div class="meta-chip blue"><span class="k">Spirit</span><span class="v">${escapeHtml(String(snap.spirit_reserved ?? 0))} used</span></div>`;
      el.charSnapshotInfo.innerHTML = `
        <div>League: ${escapeHtml(snap.league || "?")}</div>
        <div>Snapshot: ${escapeHtml(timeAgo(snap.pulled_at))}${snap.age_seconds != null ? ` · ${snap.age_seconds}s old` : ""}</div>`;
    } else {
      el.charMeta.innerHTML = "";
      el.charSnapshotInfo.textContent = "No snapshot yet — click refresh to pull this character.";
    }

    const selGuide = appState.selected_guide_slug || "";
    el.guideSelect.innerHTML = guides.map((g) => {
      const title = g.title || g.slug;
      return `<option value="${escapeHtml(g.slug)}" ${g.slug === selGuide ? "selected" : ""}>${escapeHtml(title)}</option>`;
    }).join("");
    const g = appState.selected_guide;
    if (g) {
      const parts = [];
      if (g.source_url) parts.push(`<a href="${escapeHtml(g.source_url)}" target="_blank" rel="noopener">Source</a>`);
      if (g.chars) parts.push(`${Number(g.chars).toLocaleString()} chars`);
      if (g.imported_at) parts.push(`added ${escapeHtml(timeAgo(g.imported_at))}`);
      el.guideMeta.innerHTML = parts.join(" · ") || "Local guide knowledge file";
    } else {
      el.guideMeta.textContent = "No guide selected";
    }

    if (g && snap) {
      el.chatHeading.textContent = g.title || g.slug;
      el.chatSubheading.textContent = `${snap.name} · ${snap.class} lvl ${snap.level} · ${snap.league}`;
    } else if (g) {
      el.chatHeading.textContent = g.title || g.slug;
      el.chatSubheading.textContent = "Select a character to start coaching";
    }

    if (!state.historyLoaded && Array.isArray(appState.messages) && appState.messages.length) {
      state.historyLoaded = true;
      state.messages = appState.messages.map((m) => ({ role: m.role, content: m.content }));
      renderMessages();
    } else {
      state.historyLoaded = true;
    }

    const models = appState.models || [];
    const selModel = appState.selected_model || "";
    const grouped = new Map();
    for (const m of models) {
      const slash = m.indexOf("/");
      const provider = slash > 0 ? m.slice(0, slash) : "other";
      if (!grouped.has(provider)) grouped.set(provider, []);
      grouped.get(provider).push(m);
    }
    let modelOpts = `<option value="" ${!selModel ? "selected" : ""}>Default (OpenCode config)</option>`;
    if (selModel && !models.includes(selModel)) {
      modelOpts += `<option value="${escapeHtml(selModel)}" selected>${escapeHtml(selModel)}</option>`;
    }
    for (const [provider, list] of grouped.entries()) {
      modelOpts += `<optgroup label="${escapeHtml(provider)}">` + list.map((m) => {
        const label = m.slice(m.indexOf("/") + 1);
        return `<option value="${escapeHtml(m)}" ${m === selModel ? "selected" : ""}>${escapeHtml(label)}</option>`;
      }).join("") + `</optgroup>`;
    }
    el.modelSelect.innerHTML = modelOpts;

    const warnings = appState.warnings || [];
    warnings.forEach((w) => toast(w, "error", 5500));
    el.statusDot.className = "status-dot ok";
    const shortModel = selModel ? selModel.split("/").pop() : "OpenCode default";
    el.footStatus.textContent = `${shortModel} · local voice ready`;
  }

  async function loadState(showError = true) {
    try {
      const appState = await api("/api/state");
      renderState(appState);
    } catch (err) {
      el.statusDot.className = "status-dot err";
      el.footStatus.textContent = "Backend error";
      if (showError) toast(err.message || String(err), "error", 6000);
    }
  }

  function scrollBottom(force = false) {
    const c = el.chatScroll;
    if (!c) return;
    const nearBottom = c.scrollHeight - c.scrollTop - c.clientHeight < 160;
    if (force || nearBottom) c.scrollTop = c.scrollHeight;
  }

  function updateWelcomeVisibility() {
    el.welcome.classList.toggle("hidden", state.messages.length > 0);
  }

  function renderMessages() {
    updateWelcomeVisibility();
    el.messages.innerHTML = "";
    state.messages.forEach((m, idx) => el.messages.appendChild(buildMessageEl(m, idx)));
    scrollBottom(true);
  }

  function buildMessageEl(m, idx) {
    const row = document.createElement("div");
    row.className = `msg ${m.role}`;
    const avatar = document.createElement("div");
    avatar.className = "msg-avatar";
    avatar.textContent = m.role === "user" ? "YOU" : "AI";
    const body = document.createElement("div");
    body.className = "msg-body";
    if (m.role === "user") {
      body.textContent = m.content;
      row.appendChild(body);
      row.appendChild(avatar);
      return row;
    }
    if (m.error) body.classList.add("error");
    const content = document.createElement("div");
    content.className = "md";
    if (m.streaming && !m.content) {
      content.innerHTML = `<div class="typing"><span></span><span></span><span></span></div>`;
    } else {
      content.innerHTML = mdToHtml(m.content || "");
    }
    body.appendChild(content);
    if (m.status && m.streaming) {
      const st = document.createElement("div");
      st.className = "msg-tools";
      st.innerHTML = `<span class="status-chip">${escapeHtml(m.status)}</span>`;
      body.appendChild(st);
    }
    if (!m.streaming && m.content) {
      const tools = document.createElement("div");
      tools.className = "msg-tools";
      const speakBtn = document.createElement("button");
      speakBtn.type = "button";
      speakBtn.innerHTML = "🔊 Read aloud";
      speakBtn.addEventListener("click", () => speakText(m.content));
      tools.appendChild(speakBtn);

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.innerHTML = "📋 Copy";
      copyBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(m.content);
          toast("Copied reply to clipboard.", "ok", 2200);
        } catch {
          toast("Could not access clipboard.", "error");
        }
      });
      tools.appendChild(copyBtn);
      body.appendChild(tools);
    }
    row.appendChild(avatar);
    row.appendChild(body);
    return row;
  }

  function updateAssistantMessage(index) {
    const row = el.messages.children[index];
    if (!row) return;
    const newRow = buildMessageEl(state.messages[index], index);
    row.replaceWith(newRow);
    scrollBottom();
  }

  function addMessage(role, content, extra = {}) {
    const msg = { role, content, ...extra };
    state.messages.push(msg);
    updateWelcomeVisibility();
    el.messages.appendChild(buildMessageEl(msg, state.messages.length - 1));
    scrollBottom(true);
    return state.messages.length - 1;
  }

  async function sendMessage(text, voice = false) {
    const message = String(text || "").trim();
    if (!message || state.sending) return;
    if (!state.app?.selected_character || !state.app?.selected_guide_slug) {
      toast("Select a character and build guide first.", "error");
      return;
    }
    stopAudio();
    state.sending = true;
    el.sendBtn.disabled = true;
    const abortCtrl = new AbortController();
    state.streamAbort = abortCtrl;
    el.stopGenBtn.classList.remove("hidden");
    addMessage("user", message);
    el.messageInput.value = "";
    autoGrow();
    const idx = addMessage("assistant", "", { streaming: true, status: "Thinking…" });
    setVoiceStatus(voice ? "Thinking about your voice question…" : "Thinking…", "processing");

    let assistantText = "";
    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, voice }),
        signal: abortCtrl.signal,
      });
      if (!resp.ok || !resp.body) {
        const errText = await resp.text();
        let msg = errText;
        try { msg = JSON.parse(errText).error || errText; } catch {}
        throw new Error(msg || `HTTP ${resp.status}`);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      const processEvent = (block) => {
        const lines = block.split("\n").filter((l) => l.startsWith("data:"));
        for (const line of lines) {
          const raw = line.slice(5).trim();
          if (!raw) continue;
          let evt;
          try { evt = JSON.parse(raw); } catch { continue; }
          if (evt.type === "delta") {
            assistantText += evt.text || "";
            state.messages[idx].content = assistantText;
            state.messages[idx].status = "";
            updateAssistantMessage(idx);
          } else if (evt.type === "status") {
            state.messages[idx].status = evt.status === "tool" ? `Using ${evt.tool || "tool"}…` : "Thinking…";
            updateAssistantMessage(idx);
          } else if (evt.type === "warning") {
            toast(evt.text, "error", 5000);
          } else if (evt.type === "error") {
            throw new Error(evt.text || "Agent error");
          } else if (evt.type === "done") {
            assistantText = evt.text || assistantText;
            state.messages[idx].content = assistantText;
            state.messages[idx].streaming = false;
            state.messages[idx].status = "";
            updateAssistantMessage(idx);
          }
        }
      };
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let sep;
        while ((sep = buffer.indexOf("\n\n")) !== -1) {
          const block = buffer.slice(0, sep);
          buffer = buffer.slice(sep + 2);
          processEvent(block);
        }
      }
      if (buffer.trim()) processEvent(buffer);
      state.messages[idx].streaming = false;
      state.messages[idx].status = "";
      if (!state.messages[idx].content) state.messages[idx].content = "(No response text returned.)";
      updateAssistantMessage(idx);
      setVoiceStatus("Voice chat ready · click mic or press Alt+V", "");
      if ((voice || el.autoSpeakToggle?.checked) && assistantText.trim()) {
        await speakText(assistantText);
      }
    } catch (err) {
      state.messages[idx].streaming = false;
      state.messages[idx].status = "";
      if (err.name === "AbortError") {
        state.messages[idx].content = assistantText || "(Stopped.)";
        updateAssistantMessage(idx);
        setVoiceStatus("Generation stopped · click mic or press Alt+V", "");
      } else {
        state.messages[idx].error = true;
        state.messages[idx].content = assistantText + (assistantText ? "\n\n" : "") + `Error: ${err.message || err}`;
        updateAssistantMessage(idx);
        setVoiceStatus("Voice chat ready · click mic or press Alt+V", "");
        toast(err.message || String(err), "error", 6000);
      }
    } finally {
      state.streamAbort = null;
      el.stopGenBtn.classList.add("hidden");
      state.sending = false;
      el.sendBtn.disabled = false;
      el.messageInput.focus();
    }
  }

  function autoGrow() {
    const t = el.messageInput;
    t.style.height = "auto";
    t.style.height = Math.min(t.scrollHeight, 140) + "px";
  }

  function setVoiceStatus(text, cls = "") {
    el.voiceStatus.textContent = text;
    el.voiceStatus.className = "voice-status" + (cls ? " " + cls : "");
  }

  /* ---------- Audio / voice ---------- */

  function stopAudio() {
    if (state.audio) {
      try { state.audio.pause(); } catch {}
      state.audio = null;
    }
    if (state.audioUrl) {
      URL.revokeObjectURL(state.audioUrl);
      state.audioUrl = null;
    }
    el.stopAudioBtn.classList.add("hidden");
  }

  async function speakText(text) {
    if (!text || !text.trim()) return;
    stopAudio();
    setVoiceStatus("Generating voice…", "processing");
    try {
      const speed = parseFloat(el.voiceSpeedSelect?.value || "1.25") || 1.25;
      const resp = await fetch("/api/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, speed }),
      });
      if (!resp.ok) {
        const errText = await resp.text();
        let msg = errText;
        try { msg = JSON.parse(errText).error || errText; } catch {}
        throw new Error(msg || "TTS failed");
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      state.audioUrl = url;
      const audio = new Audio(url);
      state.audio = audio;
      el.stopAudioBtn.classList.remove("hidden");
      setVoiceStatus("Speaking…", "speaking");
      audio.onended = () => {
        stopAudio();
        if (!state.recording && !state.processingVoice) setVoiceStatus("Voice chat ready · click the mic to talk", "");
      };
      audio.onerror = () => {
        stopAudio();
        setVoiceStatus("Audio playback failed", "");
      };
      await audio.play().catch((err) => {
        stopAudio();
        setVoiceStatus("Click anywhere then try speaking again (audio blocked)", "");
        throw err;
      });
    } catch (err) {
      setVoiceStatus("TTS error: " + (err.message || err), "");
      toast("TTS failed: " + (err.message || err), "error");
    }
  }

  let mediaRecorder = null;
  let mediaStream = null;
  let audioChunks = [];
  let audioCtx = null;
  let analyser = null;
  let vadRaf = null;
  let speechStartedAt = 0;
  let silenceStartedAt = 0;
  let recordStartedAt = 0;
  let hadSpeech = false;
  let discardRecording = false;

  async function startRecording() {
    if (state.recording || state.processingVoice) return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      toast("Voice recording is not supported in this browser.", "error");
      return;
    }
    stopAudio();
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (err) {
      toast("Microphone permission denied or unavailable: " + (err.message || err), "error", 5500);
      setVoiceStatus("Microphone unavailable", "");
      return;
    }
    audioChunks = [];
    hadSpeech = false;
    discardRecording = false;
    speechStartedAt = 0;
    silenceStartedAt = 0;
    recordStartedAt = performance.now();
    const preferred = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
    const mimeType = preferred.find((t) => MediaRecorder.isTypeSupported?.(t)) || "";
    try {
      mediaRecorder = mimeType ? new MediaRecorder(mediaStream, { mimeType }) : new MediaRecorder(mediaStream);
    } catch {
      mediaRecorder = new MediaRecorder(mediaStream);
    }
    mediaRecorder.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) audioChunks.push(ev.data); };
    mediaRecorder.onstop = () => finishRecording();
    mediaRecorder.start(100);
    state.recording = true;
    el.micBtn.classList.add("recording");
    el.micMeter.classList.remove("hidden");
    el.micMeterBar.style.width = "4%";
    setVoiceStatus("Listening… speak now (auto-stops on silence, click or Alt+V to stop)", "recording");
    setupVad();
  }

  function setupVad() {
    try {
      audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
      if (audioCtx.state === "suspended") audioCtx.resume();
      const source = audioCtx.createMediaStreamSource(mediaStream);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      analyser.smoothingTimeConstant = 0.15;
      source.connect(analyser);
      const data = new Uint8Array(analyser.fftSize);
      const loop = () => {
        if (!state.recording) return;
        analyser.getByteTimeDomainData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i++) {
          const v = (data[i] - 128) / 128;
          sum += v * v;
        }
        const rms = Math.sqrt(sum / data.length);
        const pct = Math.min(100, Math.max(4, Math.round(rms * 420)));
        el.micMeterBar.style.width = pct + "%";
        const now = performance.now();
        const threshold = 0.028;
        if (rms > threshold) {
          if (!hadSpeech) { hadSpeech = true; speechStartedAt = now; }
          silenceStartedAt = 0;
        } else if (hadSpeech && now - speechStartedAt > 250) {
          if (!silenceStartedAt) silenceStartedAt = now;
          if (now - silenceStartedAt > 1250) {
            stopRecording();
            return;
          }
        }
        if (!hadSpeech && now - recordStartedAt > 12000) {
          stopRecording(true);
          return;
        }
        vadRaf = requestAnimationFrame(loop);
      };
      vadRaf = requestAnimationFrame(loop);
    } catch {
      // If VAD fails, user can click mic again to stop.
    }
  }

  function stopRecording(cancel = false) {
    if (!state.recording) return;
    state.recording = false;
    discardRecording = cancel;
    if (vadRaf) { cancelAnimationFrame(vadRaf); vadRaf = null; }
    el.micBtn.classList.remove("recording");
    el.micMeter.classList.add("hidden");
    el.micMeterBar.style.width = "0%";
    try { mediaRecorder?.stop(); } catch {}
    if (cancel) {
      cleanupMedia();
      setVoiceStatus("No speech detected — try again", "");
    }
  }

  function cleanupMedia() {
    try { mediaStream?.getTracks().forEach((t) => t.stop()); } catch {}
    mediaStream = null;
    mediaRecorder = null;
  }

  async function finishRecording() {
    const mime = mediaRecorder?.mimeType || audioChunks[0]?.type || "audio/webm";
    cleanupMedia();
    if (discardRecording) {
      discardRecording = false;
      audioChunks = [];
      return;
    }
    if (!audioChunks.length) {
      setVoiceStatus("No audio captured — try again", "");
      return;
    }
    const blob = new Blob(audioChunks, { type: mime });
    audioChunks = [];
    if (blob.size < 1200) {
      setVoiceStatus("Recording too short — try again", "");
      return;
    }
    state.processingVoice = true;
    setVoiceStatus("Transcribing locally with Whisper…", "processing");
    try {
      const resp = await fetch("/api/transcribe", {
        method: "POST",
        headers: { "Content-Type": blob.type || "audio/webm" },
        body: blob,
      });
      const textResp = await resp.text();
      let data;
      try { data = JSON.parse(textResp); } catch { data = { error: textResp }; }
      if (!resp.ok) throw new Error(data.error || "Transcription failed");
      const transcript = (data.text || "").trim();
      if (!transcript) {
        setVoiceStatus("Didn't catch any words — try again", "");
        return;
      }
      setVoiceStatus(`Heard: “${transcript}” — asking coach…`, "processing");
      await sendMessage(transcript, true);
    } catch (err) {
      setVoiceStatus("Voice error — try again", "");
      toast("Voice input failed: " + (err.message || err), "error", 6000);
    } finally {
      state.processingVoice = false;
    }
  }

  function toggleMic() {
    if (state.recording) {
      stopRecording();
      return;
    }
    if (state.processingVoice) return;
    startRecording();
  }

  /* ---------- Import modal ---------- */

  function openImportModal() {
    el.modalBackdrop.classList.remove("hidden");
    el.importError.classList.add("hidden");
    el.importTitleInput.value = "";
    el.importUrlInput.value = "";
    el.importTextInput.value = "";
    el.importFileInput.value = "";
    el.importFileName.textContent = "Choose file…";
    setTimeout(() => el.importTitleInput.focus(), 30);
  }

  function closeImportModal() {
    if (el.importSubmitBtn.disabled) return;
    el.modalBackdrop.classList.add("hidden");
  }

  async function submitImport() {
    const title = el.importTitleInput.value.trim();
    const source_url = el.importUrlInput.value.trim();
    const text = el.importTextInput.value.trim();
    el.importError.classList.add("hidden");
    if (!text && !source_url) {
      el.importError.textContent = "Paste/upload guide text or provide a URL.";
      el.importError.classList.remove("hidden");
      return;
    }
    el.importSubmitBtn.disabled = true;
    el.importSubmitBtn.querySelector(".btn-label").textContent = "Learning…";
    el.importSubmitBtn.querySelector(".btn-spinner").classList.remove("hidden");
    try {
      const appState = await api("/api/guides/import", {
        method: "POST",
        body: JSON.stringify({ title, source_url, text }),
      });
      renderState(appState);
      el.modalBackdrop.classList.add("hidden");
      toast("Guide imported and selected.", "ok");
    } catch (err) {
      el.importError.textContent = err.message || String(err);
      el.importError.classList.remove("hidden");
    } finally {
      el.importSubmitBtn.disabled = false;
      el.importSubmitBtn.querySelector(".btn-label").textContent = "Learn guide";
      el.importSubmitBtn.querySelector(".btn-spinner").classList.add("hidden");
    }
  }

  /* ---------- Viewer modal (character snapshot / build guide) ---------- */

  function openViewer(title, sub, markdown, guideSlug = null) {
    state.viewerRaw = markdown || "";
    state.viewerGuideSlug = guideSlug;
    el.viewerTitle.textContent = title || "Inspector";
    el.viewerSub.textContent = sub || "";
    el.viewerContent.innerHTML = mdToHtml(markdown || "_Nothing to display._");
    const canDelete = Boolean(guideSlug && (state.app?.guides?.length || 0) > 1);
    el.viewerDeleteBtn.classList.toggle("hidden", !canDelete);
    el.viewerBackdrop.classList.remove("hidden");
  }

  function closeViewer() {
    el.viewerBackdrop.classList.add("hidden");
  }

  async function inspectCharacter() {
    const name = el.charSelect.value || state.app?.selected_character;
    if (!name) return;
    try {
      const data = await api(`/api/character/snapshot?name=${encodeURIComponent(name)}`);
      const sn = data.snapshot;
      openViewer(
        `${sn.name} — ${sn.class} (lvl ${sn.level})`,
        `${sn.league} · Snapshot ${timeAgo(sn.pulled_at)} · ${sn.spirit_reserved} Spirit reserved`,
        sn.summary_markdown || "(No summary available.)"
      );
    } catch (err) {
      toast("Could not load snapshot: " + (err.message || err), "error");
    }
  }

  async function inspectGuide() {
    const slug = el.guideSelect.value || state.app?.selected_guide_slug;
    if (!slug) return;
    try {
      const data = await api(`/api/guide?slug=${encodeURIComponent(slug)}`);
      const g = data.guide;
      const subParts = [];
      if (g.author) subParts.push(`by ${g.author}`);
      if (g.source_url) subParts.push(g.source_url);
      if (g.chars) subParts.push(`${Number(g.chars).toLocaleString()} chars`);
      openViewer(g.title || g.slug, subParts.join(" · "), data.markdown, g.slug);
    } catch (err) {
      toast("Could not load guide: " + (err.message || err), "error");
    }
  }

  /* ---------- Wire events ---------- */

  el.syncCharsBtn.addEventListener("click", async () => {
    setBusy(el.syncCharsBtn, true);
    try {
      const appState = await api("/api/characters/refresh", { method: "POST", body: "{}" });
      renderState(appState);
      toast("Character list synced from GGG.", "ok");
    } catch (err) {
      toast("Character list sync failed: " + (err.message || err), "error", 6000);
    } finally {
      setBusy(el.syncCharsBtn, false);
    }
  });

  el.viewCharBtn.addEventListener("click", inspectCharacter);
  el.viewGuideBtn.addEventListener("click", inspectGuide);

  el.viewerCloseBtn.addEventListener("click", closeViewer);
  el.viewerDoneBtn.addEventListener("click", closeViewer);
  el.viewerBackdrop.addEventListener("click", (e) => { if (e.target === el.viewerBackdrop) closeViewer(); });
  el.viewerCopyBtn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(state.viewerRaw);
      toast("Copied Markdown to clipboard.", "ok", 2200);
    } catch {
      toast("Could not access clipboard.", "error");
    }
  });
  el.viewerDeleteBtn.addEventListener("click", async () => {
    const slug = state.viewerGuideSlug;
    if (!slug) return;
    if (!window.confirm(`Delete build guide "${el.viewerTitle.textContent}"?`)) return;
    try {
      const appState = await api("/api/guides/delete", { method: "POST", body: JSON.stringify({ slug }) });
      renderState(appState);
      closeViewer();
      toast("Build guide deleted.", "ok");
    } catch (err) {
      toast("Delete failed: " + (err.message || err), "error");
    }
  });

  el.stopGenBtn.addEventListener("click", () => {
    if (state.streamAbort) state.streamAbort.abort();
  });

  if (el.voiceSpeedSelect) {
    const savedSpeed = localStorage.getItem("pob2_voice_speed");
    if (savedSpeed) el.voiceSpeedSelect.value = savedSpeed;
    el.voiceSpeedSelect.addEventListener("change", () => {
      localStorage.setItem("pob2_voice_speed", el.voiceSpeedSelect.value);
    });
  }

  if (el.autoSpeakToggle) {
    el.autoSpeakToggle.checked = localStorage.getItem("pob2_auto_speak") === "1";
    el.autoSpeakToggle.addEventListener("change", () => {
      localStorage.setItem("pob2_auto_speak", el.autoSpeakToggle.checked ? "1" : "0");
    });
  }

  el.charSelect.addEventListener("change", async () => {
    const name = el.charSelect.value;
    if (!name) return;
    setBusy(el.refreshCharBtn, true);
    try {
      const appState = await api("/api/character/select", { method: "POST", body: JSON.stringify({ name }) });
      renderState(appState);
    } catch (err) {
      toast("Character select failed: " + (err.message || err), "error", 6000);
    } finally {
      setBusy(el.refreshCharBtn, false);
    }
  });

  el.refreshCharBtn.addEventListener("click", async () => {
    const name = el.charSelect.value || state.app?.selected_character;
    if (!name) return;
    setBusy(el.refreshCharBtn, true);
    try {
      const appState = await api("/api/character/refresh", { method: "POST", body: JSON.stringify({ name }) });
      renderState(appState);
      toast("Character snapshot refreshed.", "ok");
    } catch (err) {
      toast("Refresh failed: " + (err.message || err), "error", 6000);
    } finally {
      setBusy(el.refreshCharBtn, false);
    }
  });

  el.guideSelect.addEventListener("change", async () => {
    const slug = el.guideSelect.value;
    if (!slug) return;
    try {
      const appState = await api("/api/guides/select", { method: "POST", body: JSON.stringify({ slug }) });
      renderState(appState);
    } catch (err) {
      toast("Guide select failed: " + (err.message || err), "error", 5000);
    }
  });

  el.modelSelect.addEventListener("change", async () => {
    const model = el.modelSelect.value;
    try {
      const appState = await api("/api/model/select", { method: "POST", body: JSON.stringify({ model }) });
      renderState(appState);
      toast(model ? `Model set to ${model}` : "Model reset to OpenCode default", "ok", 2600);
    } catch (err) {
      toast("Model select failed: " + (err.message || err), "error", 5000);
    }
  });

  el.refreshModelsBtn.addEventListener("click", async () => {
    setBusy(el.refreshModelsBtn, true);
    try {
      const appState = await api("/api/models/refresh", { method: "POST", body: "{}" });
      renderState(appState);
      toast(`Loaded ${(appState.models || []).length} OpenCode models.`, "ok", 2600);
    } catch (err) {
      toast("Model refresh failed: " + (err.message || err), "error", 5000);
    } finally {
      setBusy(el.refreshModelsBtn, false);
    }
  });

  el.importGuideBtn.addEventListener("click", openImportModal);
  el.importGuideWideBtn.addEventListener("click", openImportModal);
  el.modalCloseBtn.addEventListener("click", closeImportModal);
  el.importCancelBtn.addEventListener("click", closeImportModal);
  el.importSubmitBtn.addEventListener("click", submitImport);
  el.modalBackdrop.addEventListener("click", (e) => { if (e.target === el.modalBackdrop) closeImportModal(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!el.modalBackdrop.classList.contains("hidden")) closeImportModal();
      if (!el.viewerBackdrop.classList.contains("hidden")) closeViewer();
    }
    if (e.altKey && (e.key === "v" || e.key === "V")) {
      e.preventDefault();
      toggleMic();
    }
  });

  el.importFileInput.addEventListener("change", () => {
    const file = el.importFileInput.files?.[0];
    if (!file) return;
    el.importFileName.textContent = file.name;
    const reader = new FileReader();
    reader.onload = () => {
      el.importTextInput.value = String(reader.result || "");
      if (!el.importTitleInput.value.trim()) {
        const m = String(reader.result || "").match(/^#\s+(.+)$/m);
        el.importTitleInput.value = m ? m[1].trim() : file.name.replace(/\.[^.]+$/, "");
      }
    };
    reader.readAsText(file);
  });

  el.sendBtn.addEventListener("click", () => sendMessage(el.messageInput.value, false));
  el.messageInput.addEventListener("input", autoGrow);
  el.messageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage(el.messageInput.value, false);
    }
  });

  el.micBtn.addEventListener("click", toggleMic);
  el.stopAudioBtn.addEventListener("click", () => {
    stopAudio();
    setVoiceStatus("Voice chat ready · click the mic to talk", "");
  });

  el.newChatBtn.addEventListener("click", async () => {
    try { await api("/api/chat/new", { method: "POST", body: "{}" }); } catch {}
    state.messages = [];
    renderMessages();
    el.messageInput.focus();
    setVoiceStatus("New chat started · click the mic to talk", "");
  });

  el.suggestions.addEventListener("click", (e) => {
    const btn = e.target.closest(".suggestion");
    if (!btn) return;
    sendMessage(btn.dataset.q || btn.textContent, false);
  });

  // Boot
  autoGrow();
  setVoiceStatus("Voice chat ready · click mic or press Alt+V", "");
  loadState(true);
})();
