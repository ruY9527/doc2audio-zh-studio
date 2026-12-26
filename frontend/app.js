/* ============================================================
   中文语音工坊 · Doc2Audio — 交互逻辑 (V2.0)
   ============================================================ */
(function () {
  'use strict';

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  /* ---------------- 停顿标签（与后端 MANUAL_PAUSE_RE 同语法） ---------------- */
  const PAUSE_UNIT = '毫秒|ms|秒钟|seconds|second|secs|sec|s|秒';
  const PAUSE_TOKEN_RE = new RegExp(
    '[' + '\\[［【（(' + ']\\s*' +
      '(?:(short|long|短|长)[_\\-\\s]*)?' +
      '(停顿|pause|break|silence)\\s*' +
      '(?:(?:time\\s*[=:]\\s*)?(?:[:：=]\\s*)?["\']?(\\d+(?:\\.\\d+)?)\\s*(' + PAUSE_UNIT + ')?["\']?)?' +
      '\\s*[\\]］】）)]' +
    '|<\\s*(break|pause)\\b([^<>]*?)\\s*/?\\s*>',
    'gi'
  );
  /* V2.4：「不停顿 / 连读」点状与包裹起止标签，严格整词匹配防误伤 */
  const NO_PAUSE_WORDS_JS = '不停顿|无缝|不换气|nopause|no[\\s_\\-]*pause|no[\\s_\\-]*break|连读|flow';
  const NO_PAUSE_TOKEN_RE = new RegExp(
    '[' + '\\[［【（(' + ']\\s*\\/?\\s*(?:' + NO_PAUSE_WORDS_JS + ')\\s*[\\]］】）)]',
    'gi'
  );
  const FLOW_WORDS_JS = '连读|不停顿|nopause|no[\\s_\\-]*pause|no[\\s_\\-]*break|flow';
  const FLOW_OPEN_SRC_JS = '[\\[［【（(]\\s*(?:' + FLOW_WORDS_JS + ')\\s*[\\]］】）)]';
  const FLOW_CLOSE_SRC_JS = '[\\[［【（(]\\s*\\/\\s*(?:' + FLOW_WORDS_JS + ')\\s*[\\]］】）)]';

  const SSML_TIME_RE = new RegExp('time\\s*[=:]\\s*["\']?\\s*(\\d+(?:\\.\\d+)?)\\s*(' + PAUSE_UNIT + ')?', 'i');
  const DEFAULT_TAG_PAUSE_MS = { pause: 800, break: 1000, silence: 1000, short: 400, long: 1500, zh: 800 };
  const MANUAL_PAUSE_MIN_MS = 100;
  const MANUAL_PAUSE_MAX_MS = 10000;

  function parsePauseTokenMs(token) {
    const re = new RegExp(PAUSE_TOKEN_RE.source, 'i');
    const m = re.exec(token);
    if (!m) return 0;
    let value = m[3];
    let unit = m[4] || '';
    let tag = m[2] ? m[2].toLowerCase() : '';
    const modifier = (m[1] || '').toLowerCase();

    if (m[5]) {
      tag = m[5].toLowerCase();
      const hit = SSML_TIME_RE.exec(m[6] || '');
      if (hit) { value = hit[1]; unit = hit[2] || ''; }
    }

    let ms;
    if (value !== undefined && value !== null && value !== '') {
      const num = parseFloat(value);
      // 显式 0 秒就是「不停顿」，不得抬升为 100ms
      if (num === 0) return 0;
      const low = unit.toLowerCase();
      if (low === 'ms' || low === '毫秒') ms = num;
      else if (low) ms = num * 1000;
      else ms = num <= 20 ? num * 1000 : num;
    } else if (modifier === 'short' || modifier === '短') {
      ms = DEFAULT_TAG_PAUSE_MS.short;
    } else if (modifier === 'long' || modifier === '长') {
      ms = DEFAULT_TAG_PAUSE_MS.long;
    } else if (tag === 'break' || tag === 'silence') {
      ms = DEFAULT_TAG_PAUSE_MS[tag];
    } else if (tag === '停顿') {
      ms = DEFAULT_TAG_PAUSE_MS.zh;
    } else {
      ms = DEFAULT_TAG_PAUSE_MS.pause;
    }
    return Math.max(MANUAL_PAUSE_MIN_MS, Math.min(MANUAL_PAUSE_MAX_MS, Math.round(ms)));
  }

  function findPauseTokens(text) {
    const out = [];
    const re = new RegExp(PAUSE_TOKEN_RE.source, 'gi');
    let m;
    while ((m = re.exec(text)) !== null) {
      const ms = parsePauseTokenMs(m[0]);
      // 0 秒 / 不停顿 / 连读标签不是正停顿，不参与手动停顿统计
      if (ms > 0) out.push({ token: m[0], ms });
    }
    return out;
  }

  function findNoPauseTokens(text) {
    const out = [];
    const re = new RegExp(NO_PAUSE_TOKEN_RE.source, 'gi');
    let m;
    while ((m = re.exec(text)) !== null) out.push(m[0]);
    const pauseRe = new RegExp(PAUSE_TOKEN_RE.source, 'gi');
    while ((m = pauseRe.exec(text)) !== null) {
      if (parsePauseTokenMs(m[0]) === 0) out.push(m[0]);
    }
    return out;
  }

  /* ---------------- 指令标签（角色 / 语速 / 音量 / 音高 / 语气） ----------------
     只认 [ ［ 【 三种左括号，刻意排除圆括号，避免误伤「（强调）」这类正文注释。 */
  const VOICE_ALIASES = {
    '晓晓': 'zh-CN-XiaoxiaoNeural', 'xiaoxiao': 'zh-CN-XiaoxiaoNeural',
    '晓伊': 'zh-CN-XiaoyiNeural', 'xiaoyi': 'zh-CN-XiaoyiNeural',
    '晓北': 'zh-CN-XiaobeiNeural', 'xiaobei': 'zh-CN-XiaobeiNeural',
    '晓妮': 'zh-CN-XiaoniNeural', 'xiaoni': 'zh-CN-XiaoniNeural',
    '云健': 'zh-CN-YunjianNeural', 'yunjian': 'zh-CN-YunjianNeural',
    '云希': 'zh-CN-YunxiNeural', 'yunxi': 'zh-CN-YunxiNeural',
    '云扬': 'zh-CN-YunyangNeural', 'yunyang': 'zh-CN-YunyangNeural',
    '云夏': 'zh-CN-YunxiaNeural', 'yunxia': 'zh-CN-YunxiaNeural',
  };
  Object.keys(VOICE_ALIASES).forEach((k) => {
    VOICE_ALIASES['zh-cn-' + k + 'neural'] = VOICE_ALIASES[k];
  });
  ['zh-cn-xiaoxiaoneural', 'zh-cn-xiaoyineural', 'zh-cn-xiaobeineural', 'zh-cn-xiaonineural',
   'zh-cn-yunjianneural', 'zh-cn-yunxineural', 'zh-cn-yunyangneural', 'zh-cn-yunxianeural'
  ].forEach((id) => { VOICE_ALIASES[id] = id.replace('zh-cn-', 'zh-CN-').replace(/^\w/, (c) => c.toUpperCase()); });

  const DIRECTIVE_RE = new RegExp(
    '[\\[［【]\\s*(?:' +
      '(?<reset>恢复默认|重置默认|reset)' + '|' +
      '(?<resetone>恢复声音|恢复音色|恢复语速|恢复音量|恢复音高|恢复语气|默认声音|默认音色)' + '|' +
      '(?<voicekw>声音|音色|角色|voice)\\s*[:：=]\\s*(?<voiceval>[^\\]］】]+)' + '|' +
      '(?<tonekw>语气|语调|tone)\\s*[:：=]\\s*(?<toneval>[^\\]］】]+)' + '|' +
      '(?<ratekw>语速|rate|speed)\\s*[:：=]?\\s*(?<rateval>[^\\]］】]+)' + '|' +
      '(?<volkw>音量|volume|vol)\\s*[:：=]?\\s*(?<volval>[^\\]］】]+)' + '|' +
      '(?<pitchkw>音高|pitch)\\s*[:：=]?\\s*(?<pitchval>[^\\]］】]+)' + '|' +
      '(?<gender>女声|男声|female|male)' + '|' +
      '(?<alias>慢速|中速|快速|很慢|很快|响亮|大声|轻声|小声)' + '|' +
      '(?<wrapopen>强调|重点强调|重读|emphasis|strong)' + '|' +
      '(?<soft>轻声补充|柔声|soft|whisper)' +
    ')\\s*[\\]］】]' +
    '|[\\[［【]\\s*\\/\\s*(?:强调|重点强调|重读|emphasis|strong|轻声补充|柔声|soft|whisper)\\s*[\\]］】]',
    'gi'
  );

  const COMBINED_TAG_RE = new RegExp(
    '(?:' + NO_PAUSE_TOKEN_RE.source + ')|(?:' + PAUSE_TOKEN_RE.source + ')|(?:' + DIRECTIVE_RE.source + ')',
    'gi'
  );

  function stripControlTags(text) {
    return String(text || '').replace(COMBINED_TAG_RE, '');
  }

  function findDirectives(text) {
    const out = [];
    const re = new RegExp(DIRECTIVE_RE.source, 'gi');
    let m;
    while ((m = re.exec(text)) !== null) {
      const g = m.groups || {};
      let kind = 'unknown';
      let label = m[0];
      if (g.reset) kind = 'reset';
      else if (g.resetone) kind = 'resetone';
      else if (g.voicekw) { kind = 'voice'; label = g.voiceval.trim(); }
      else if (g.tonekw) { kind = 'tone'; label = g.toneval.trim(); }
      else if (g.ratekw) { kind = 'rate'; label = g.rateval.trim(); }
      else if (g.volkw) { kind = 'volume'; label = g.volval.trim(); }
      else if (g.pitchkw) { kind = 'pitch'; label = g.pitchval.trim(); }
      else if (g.gender) { kind = 'voice'; label = g.gender.trim(); }
      else if (g.alias) { kind = 'alias'; label = g.alias.trim(); }
      else if (g.wrapopen) kind = 'emphasis';
      else if (g.soft) kind = 'soft';
      if (!/^\s*\/\s*/.test(m[0])) out.push({ kind, label, token: m[0] });
    }
    return out;
  }

  const PRESET_PAUSE = {
    compact: { heading: 0.7, paragraph: 0.35, list: 0.25 },
    standard: { heading: 1.0, paragraph: 0.5, list: 0.35 },
    relaxed: { heading: 1.4, paragraph: 0.8, list: 0.5 },
  };

  const state = {
    mode: 'single',
    voices: [],
    gender: 'female',
    selectedVoice: 'zh-CN-XiaoxiaoNeural',
    preset: 'standard',
    rate: 1.0,
    busy: false,
    taskId: null,
    pollTimer: null,
    currentAudio: null,
    currentFilename: '',
    currentResult: null,
    history: [],
    previewAudio: null,
    previewVoiceId: null,
    lastFileBase: '',
    pptxMode: 'smart',
    // V2.3
    aiMode: 'oral_script',
    aiSettings: null,
    aiResult: '',
    aiBusy: false,
    videoMode: 'audio',
    pptxSessionId: '',
    slideImageFiles: [],
    coverDataUrl: '',
    // V2.3
    finePause: { heading: 1.0, paragraph: 0.5, list: 0.35 },
    fineDirty: false,
    subtitleLines: [],
    subtitleTimer: null,
    // 批量
    batch: {
      items: [],
      batchId: null,
      pollTimer: null,
      genders: { female: 'female' },
      gender: 'female',
      voice: 'zh-CN-XiaoxiaoNeural',
      rate: 1.0,
      preset: 'standard',
      zipUrl: '',
      running: false,
    },
    lastInsertPos: 0,
    lastSelStart: 0,
    lastSelEnd: 0,
    editorTouched: false,
    customPauseRange: null,
    // 桌面版
    desktop: null,
    desktopReady: false,
    // V2.1
    selectionAudio: null,
    selectionBusy: false,
    pronRules: [],
    pronEnabled: true,
    bgmTracks: [],
    bgmAudio: null,
    presets: [],
    draftTimer: null,
    currentSubtitleFile: '',
    originalSubtitleLines: [],
    subtitleEditorOpen: false,
    activeSubtitleIndex: -1,
    historyQuery: '',
    historyMediaType: 'all',
    historySearchTimer: null,
    highlightEnabled: true,
    // V2.5
    subtitleUndoStack: [],
    subtitleRedoStack: [],
    highlightTimer: null,
    pptxSlides: [],
    slideOverrides: {},
    lastDiagnostics: [],
  };

  function resolveMp3Bitrate(exportFormat) {
    const map = { mp3_128: '128k', mp3_192: '192k', mp3_320: '320k' };
    return map[String(exportFormat || '').toLowerCase()] || '128k';
  }

  const EXPORT_EXT = {
    mp3_128: '.mp3', mp3_192: '.mp3', mp3_320: '.mp3', wav: '.wav', m4a: '.m4a',
    m4b: '.m4b',
  };
  const DRAFT_KEY = 'doc2audio_autosave_v21';

  /* ============================================================
     桌面版能力（pywebview 内可用，浏览器模式自动降级）
     ============================================================ */
  const Desktop = {
    /** 是否运行在 pywebview 桌面壳里 */
    get shell() {
      return !!(window.pywebview && window.pywebview.api);
    },
    /** 是否具备本地文件定位能力（桌面壳或本地后端） */
    get local() {
      return this.shell || /^https?:\/\/(127\.0\.0\.1|localhost)/i.test(location.origin);
    },
    /** 后端是否允许打开访客本机的资源管理器（Docker / 远程部署时为 false） */
    get canOpenFolder() {
      const info = state.desktop;
      if (info && typeof info.can_open_local_folder === 'boolean') {
        return info.can_open_local_folder && this.local;
      }
      return this.local;
    },
    api() {
      return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
    },
    /** 原生「另存为」；桌面壳内返回保存结果，否则返回 null 表示走普通下载 */
    async saveAs(url, defaultName) {
      const api = this.api();
      if (!api || typeof api.save_file_dialog !== 'function') return null;
      try {
        return await api.save_file_dialog(defaultName || '', url || '');
      } catch (err) {
        return { saved: false, error: String(err && err.message ? err.message : err) };
      }
    },
    async openFolder(target) {
      if (!this.canOpenFolder) {
        toast('当前为容器/远程部署模式，请使用网页上的下载按钮', true);
        return;
      }
      try {
        const res = await api('/api/desktop/open-folder', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ target }),
        });
        toast('已打开：' + (res.path || target));
      } catch (err) {
        toast('打开目录失败：' + err.message, true);
      }
    },
    async revealFile(category, filename) {
      if (!filename) return;
      if (!this.canOpenFolder) {
        toast('当前为容器/远程部署模式，请使用网页上的下载按钮', true);
        return;
      }
      try {
        await api('/api/desktop/reveal-file', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ category, filename }),
        });
      } catch (err) {
        toast('定位失败：' + err.message, true);
      }
    },
  };

  /** 统一的下载处理：桌面壳内先弹原生「另存为」，浏览器模式走 <a download> */
  async function downloadFile(url, defaultName) {
    if (!url || url === '#') return;
    if (Desktop.shell) {
      const res = await Desktop.saveAs(url, defaultName);
      if (res && res.saved) {
        toast('已保存到 ' + (res.path || res.name || defaultName));
        return;
      }
      if (res && res.cancelled) return;
      if (res && res.error) toast('保存失败：' + res.error, true);
      return;
    }
    const a = document.createElement('a');
    a.href = url;
    if (defaultName) a.setAttribute('download', defaultName);
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  /** 桌面壳里的原生「另存为」是不可靠的（用户可能取消），统一走事件委托 */
  document.addEventListener('click', (ev) => {
    const el = ev.target.closest('[data-save-url]');
    if (!el) return;
    ev.preventDefault();
    downloadFile(el.dataset.saveUrl, el.dataset.saveName || '');
  });

  /* ---------------- 通用 ---------------- */
  let toastTimer = null;
  function toast(msg, isError) {
    const el = $('#toast');
    el.textContent = msg;
    el.classList.toggle('error', !!isError);
    el.classList.remove('hidden');
    requestAnimationFrame(() => el.classList.add('show'));
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.classList.remove('show');
      setTimeout(() => el.classList.add('hidden'), 220);
    }, isError ? 3600 : 2400);
  }

  /** 统计栏专用的时长文案（外层已经有「预计」二字）。 */
  function fmtDurationPlain(totalSeconds) {
    const s = Math.max(0, Math.round(totalSeconds));
    const m = Math.floor(s / 60);
    const sec = s % 60;
    if (m >= 60) {
      const h = Math.floor(m / 60);
      return `${h} 小时 ${m % 60} 分 ${sec} 秒`;
    }
    if (m > 0) return `${m} 分 ${sec} 秒`;
    return `${sec} 秒`;
  }

  function fmtClock(seconds) {
    if (!isFinite(seconds) || seconds < 0) seconds = 0;
    const s = Math.floor(seconds % 60);
    const m = Math.floor((seconds / 60) % 60);
    const h = Math.floor(seconds / 3600);
    if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    return `${m}:${String(s).padStart(2, '0')}`;
  }

  async function api(path, options = {}) {
    const res = await fetch(path, options);
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = { detail: text }; }
    if (!res.ok) {
      const detail = (data && (data.detail || data.message)) || `请求失败（${res.status}）`;
      throw new Error(detail);
    }
    return data;
  }

  /* ---------------- 健康检查 ---------------- */
  async function checkHealth() {
    const dot = $('#statusDot');
    const label = $('#statusText');
    try {
      const data = await api('/api/health');
      const ok = data && data.ffmpeg && data.ffmpeg.ok;
      dot.className = 'dot ' + (ok ? 'ok' : 'bad');
      label.textContent = ok ? '语音服务就绪' : 'ffmpeg 不可用';
      if (!data?.doc_parser?.doc) {
        $('#importHint').textContent =
          '不传文件也可以：直接输入或粘贴中文内容。当前系统无 Word/LibreOffice，旧版 .doc 需先另存为 .docx。';
      }
    } catch (err) {
      dot.className = 'dot bad';
      label.textContent = '服务异常';
    }
  }

  /* ---------------- 播音员 ---------------- */
  async function loadVoices() {
    try {
      const data = await api('/api/voices');
      state.voices = data.voices || [];
      state.extraVoices = data.extra_voices || [];
      const female = state.voices.find((v) => v.gender === 'female' && v.recommended) || state.voices[0];
      if (female) state.selectedVoice = female.id;
      renderVoices();
      renderBatchVoices();
      buildRoleMenu();
    } catch (err) {
      toast('播音员列表加载失败：' + err.message, true);
    }
  }

  function voiceCardHtml(voice, selectedId) {
    return `
      <span class="check-mark">✓</span>
      <div class="voice-top">
        <span class="voice-name">${escapeHtml(voice.name)}</span>
        ${voice.badge ? `<span class="badge">${escapeHtml(voice.badge)}</span>` : ''}
      </div>
      <div class="voice-style">${escapeHtml(voice.style || '')}</div>
      <div class="voice-actions">
        <button class="play-btn" type="button" data-preview="${voice.id}">▶ 试听</button>
      </div>`;
  }

  function bindVoiceGrid(grid, list, selectedId, onSelect) {
    grid.innerHTML = '';
    list.forEach((voice) => {
      const card = document.createElement('div');
      card.className = 'voice-card-item' + (voice.id === selectedId ? ' selected' : '');
      card.dataset.voiceId = voice.id;
      card.innerHTML = voiceCardHtml(voice, selectedId);
      card.addEventListener('click', (ev) => {
        if (ev.target.closest('.play-btn')) return;
        onSelect(voice.id);
      });
      const playBtn = card.querySelector('.play-btn');
      playBtn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        togglePreview(voice.id, playBtn);
      });
      grid.appendChild(card);
    });
  }

  function renderVoices() {
    let list;
    if (state.gender === 'dialect' || state.gender === 'foreign') {
      list = (state.extraVoices || []).filter((v) => v.group === state.gender);
    } else {
      list = state.voices.filter((v) => v.gender === state.gender);
    }
    bindVoiceGrid($('#voiceGrid'), list, state.selectedVoice, selectVoice);
  }

  function selectVoice(voiceId) {
    state.selectedVoice = voiceId;
    $$('#voiceGrid .voice-card-item').forEach((el) => {
      el.classList.toggle('selected', el.dataset.voiceId === voiceId);
    });
  }

  function stopPreview() {
    if (state.previewAudio) {
      try { state.previewAudio.pause(); } catch (e) { /* ignore */ }
      state.previewAudio = null;
    }
    if (state.previewVoiceId) {
      $$(`.play-btn[data-preview="${state.previewVoiceId}"]`).forEach((btn) => {
        btn.classList.remove('playing');
        btn.textContent = '▶ 试听';
      });
      state.previewVoiceId = null;
    }
  }

  function togglePreview(voiceId, btn) {
    if (state.previewVoiceId === voiceId) {
      stopPreview();
      return;
    }
    stopPreview();
    const audio = new Audio(`/api/voices/${encodeURIComponent(voiceId)}/preview`);
    audio.preload = 'auto';
    state.previewAudio = audio;
    state.previewVoiceId = voiceId;
    btn.classList.add('playing');
    btn.textContent = '■ 停止';
    audio.play().catch(() => {
      toast('试听失败，请检查网络或稍后重试', true);
      stopPreview();
    });
    audio.addEventListener('ended', stopPreview);
    audio.addEventListener('error', () => {
      toast('试听音频加载失败', true);
      stopPreview();
    });
  }

  /* ---------------- Tab（单篇 + 批量各自独立） ---------------- */
  $$('.card.voice-card').forEach((card) => {
    const isBatch = card.closest('#batchView');
    $$('.tab', card).forEach((tab) => {
      tab.addEventListener('click', () => {
        $$('.tab', card).forEach((t) => t.classList.remove('active'));
        tab.classList.add('active');
        if (isBatch) {
          state.batch.gender = tab.dataset.gender;
          renderBatchVoices();
        } else {
          state.gender = tab.dataset.gender;
          renderVoices();
        }
      });
    });
  });

  /* ---------------- 语速 ---------------- */
  const rateSlider = $('#rateSlider');
  rateSlider.addEventListener('input', () => {
    state.rate = parseFloat(rateSlider.value);
    $('#rateValue').textContent = state.rate.toFixed(2) + 'x';
    updateStats();
  });

  /* ---------------- 停顿预设 ---------------- */
  const presetGroup = $('#presetGroup');
  presetGroup.addEventListener('click', (ev) => {
    const btn = ev.target.closest('button[data-preset]');
    if (!btn) return;
    state.preset = btn.dataset.preset;
    state.fineDirty = false;
    $$('button', presetGroup).forEach((b) => b.classList.toggle('active', b === btn));
    applyPresetToFine(state.preset);
    updatePresetHint();
    updateStats();
  });

  function applyPresetToFine(preset) {
    const p = PRESET_PAUSE[preset] || PRESET_PAUSE.standard;
    state.finePause = { ...p };
    $('#headingPause').value = p.heading;
    $('#paraPause').value = p.paragraph;
    $('#listPause').value = p.list;
    updateFineLabels();
  }

  function updateFineLabels() {
    $('#headingPauseVal').textContent = Number($('#headingPause').value).toFixed(1) + 's';
    $('#paraPauseVal').textContent = Number($('#paraPause').value).toFixed(2).replace(/0$/, '') + 's';
    $('#listPauseVal').textContent = Number($('#listPause').value).toFixed(2).replace(/0$/, '') + 's';
  }

  function updatePresetHint() {
    const p = state.fineDirty ? state.finePause : (PRESET_PAUSE[state.preset] || PRESET_PAUSE.standard);
    const fmt = (v) => (Number.isInteger(v) ? v.toFixed(1) : String(v));
    $('#presetHint').textContent =
      `标题 ${fmt(p.heading)}s / 段落 ${fmt(p.paragraph)}s / 列表 ${fmt(p.list)}s`;
  }

  [['#headingPause', 'heading'], ['#paraPause', 'paragraph'], ['#listPause', 'list']].forEach(([sel, key]) => {
    $(sel).addEventListener('input', () => {
      state.finePause[key] = parseFloat($(sel).value);
      state.fineDirty = true;
      updateFineLabels();
      updatePresetHint();
      updateStats();
    });
  });

  /* ---------------- 精细折叠 ---------------- */
  const fineToggle = $('#fineToggle');
  fineToggle.addEventListener('click', () => {
    const open = fineToggle.getAttribute('aria-expanded') === 'true';
    fineToggle.setAttribute('aria-expanded', String(!open));
    $('#fineBody').classList.toggle('hidden', open);
  });

  /* ---------------- 导入折叠 ---------------- */
  $('#toggleImport').addEventListener('click', (ev) => {
    const body = $('#importBody');
    const hidden = body.classList.toggle('hidden');
    ev.target.textContent = hidden ? '展开' : '收起';
  });

  /* ---------------- 模式切换 ---------------- */
  $$('#modeSwitch .mode-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const mode = btn.dataset.mode;
      if (mode === state.mode) return;
      state.mode = mode;
      $$('#modeSwitch .mode-btn').forEach((b) => b.classList.toggle('active', b === btn));
      $('#singleView').classList.toggle('hidden', mode !== 'single');
      $('#batchView').classList.toggle('hidden', mode !== 'batch');
      if (mode === 'batch') renderBatchTable();
    });
  });

  /* ---------------- PPT 提取模式 ---------------- */
  $('#pptxModeGroup').addEventListener('click', (ev) => {
    const btn = ev.target.closest('button[data-pptx-mode]');
    if (!btn) return;
    state.pptxMode = btn.dataset.pptxMode;
    $$('#pptxModeGroup button').forEach((b) => b.classList.toggle('active', b === btn));
  });

  /* ---------------- 文件上传（单篇） ---------------- */
  const dropzone = $('#dropzone');
  const fileInput = $('#fileInput');
  const ALLOWED_EXT = ['.doc', '.docx', '.txt', '.md', '.markdown', '.pptx', '.pdf'];

  dropzone.addEventListener('click', () => fileInput.click());
  dropzone.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' || ev.key === ' ') {
      ev.preventDefault();
      fileInput.click();
    }
  });
  ['dragenter', 'dragover'].forEach((evName) => {
    dropzone.addEventListener(evName, (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      dropzone.classList.add('dragover');
    });
  });
  ['dragleave', 'drop'].forEach((evName) => {
    dropzone.addEventListener(evName, (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      dropzone.classList.remove('dragover');
    });
  });
  dropzone.addEventListener('drop', (ev) => {
    const files = ev.dataTransfer && ev.dataTransfer.files;
    if (!files || !files.length) return;
    const file = files[0];
    if (file.name.toLowerCase().endsWith('.d2a')) {
      const reader = new FileReader();
      reader.onload = () => {
        try { openProjectPayload(JSON.parse(String(reader.result))); }
        catch (err) { toast('工程文件解析失败：' + err.message, true); }
      };
      reader.readAsText(file, 'utf-8');
      return;
    }
    uploadFile(file);
  });
  fileInput.addEventListener('change', () => {
    if (fileInput.files && fileInput.files.length) {
      uploadFile(fileInput.files[0]);
      fileInput.value = '';
    }
  });

  async function uploadFile(file) {
    const lower = file.name.toLowerCase();
    if (!ALLOWED_EXT.some((ext) => lower.endsWith(ext))) {
      toast('仅支持 .docx / .doc / .txt / .md / .pptx / .pdf 文件', true);
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      toast('文件超过 20MB 限制', true);
      return;
    }

    const isPptx = lower.endsWith('.pptx');
    $('#pptxModeRow').classList.toggle('hidden', !isPptx);

    const form = new FormData();
    form.append('file', file);
    form.append('pptx_mode', state.pptxMode);
    form.append('slide_pause_ms', '1500');

    dropzone.classList.add('hidden');
    $('#fileChip').classList.remove('hidden');
    $('#fileName').textContent = '已导入：' + file.name;
    $('#fileMeta').textContent = '解析中…';

    try {
      const data = await api('/api/parse-file', { method: 'POST', body: form });
      const text = data.text || '';
      $('#textArea').value = text;
      state.lastFileBase = (data.suggested_name || '').replace(/\.mp3$/i, '');
      if (state.lastFileBase) $('#filenameInput').value = state.lastFileBase;
      const typeLabel = data.file_type_label || '';
      $('#fileMeta').textContent =
        `${typeLabel ? typeLabel + ' · ' : ''}${data.char_count || 0} 字 · ` +
        `${data.structure?.heading_count || 0} 标题 · ${data.structure?.paragraph_count || 0} 段`;
      $('#importHint').textContent = '已解析完成，可继续编辑正文或在任意位置插入停顿标记。';
      updateStats();
      if (isPptx) {
        try {
          await stagePptxForVideo(file);
        } catch (err) {
          $('#videoCapabilityHint').textContent = 'PPT 视频会话初始化失败：' + (err.message || '未知错误');
        }
      } else {
        resetVideoSession();
      }
      toast('文档解析完成');
    } catch (err) {
      toast(err.message || '文件解析失败', true);
      $('#fileChip').classList.add('hidden');
      dropzone.classList.remove('hidden');
    }
  }

  $('#replaceFile').addEventListener('click', () => fileInput.click());
  $('#clearFile').addEventListener('click', () => {
    $('#fileChip').classList.add('hidden');
    $('#pptxModeRow').classList.add('hidden');
    resetVideoSession();
    dropzone.classList.remove('hidden');
    $('#importHint').textContent = '不传文件也可以：直接在下方输入或粘贴中文内容。';
  });

  /* ---------------- 编辑区统计 ---------------- */
  const textArea = $('#textArea');

  const HEADING_RE = [
    /^第[一二三四五六七八九十百千0-9]+[章节篇部讲节]/,
    /^[一二三四五六七八九十]+[、.]/,
    /^（[一二三四五六七八九十]+）/,
    /^\d+(\.\d+){0,3}\s+\S+/,
  ];
  const LIST_RE = [
    /^\s*\d{1,2}\s*[.、)）]\s*(?![\d.．])\S+/,
    /^\s*[•●▪\-—*]\s*\S+/,
    /^\s*（\d+）\s*\S+/,
  ];

  function classifyLines(lines) {
    let headingCount = 0;
    let listCount = 0;
    lines.forEach((line) => {
      const body = line.trim();
      if (!body) return;
      if (LIST_RE.some((re) => re.test(body))) {
        listCount += 1;
        return;
      }
      const compact = body.replace(/\s/g, '').length;
      const hasEnd = /[。！？!?]$/.test(body);
      if (compact <= 35 && !hasEnd && HEADING_RE.some((re) => re.test(body))) {
        headingCount += 1;
      }
    });
    return { headingCount, listCount };
  }

  /** 统计涉及的角色数（面板默认音色 + 文本内切换标签）。 */
  function countVoices(text) {
    const ids = new Set([state.selectedVoice]);
    findDirectives(text).forEach((d) => {
      if (d.kind !== 'voice') return;
      const raw = d.label.toLowerCase().replace(/[：:\s]/g, '');
      if (['默认', 'default', '恢复默认'].includes(raw)) return;
      if (['女声', 'female'].includes(raw)) { ids.add('zh-CN-XiaoxiaoNeural'); return; }
      if (['男声', 'male'].includes(raw)) { ids.add('zh-CN-YunjianNeural'); return; }
      const hit = VOICE_ALIASES[raw] || VOICE_ALIASES[d.label.trim()];
      ids.add(hit || d.label.trim());
    });
    return ids.size;
  }

  function computeLocalStats() {
    const raw = textArea.value || '';
    const cleaned = stripControlTags(raw);
    const chars = cleaned.replace(/\s/g, '').length;
    const rawLines = raw.split(/\n+/).map((l) => l.trim()).filter(Boolean);
    const lines = rawLines.map((l) => stripControlTags(l).trim()).filter(Boolean);
    const paragraphs = lines.length;
    const manualPauseItems = findPauseTokens(raw);
    const manualPauses = manualPauseItems.length;
    const { headingCount, listCount } = classifyLines(lines);

    const p = state.fineDirty ? state.finePause : (PRESET_PAUSE[state.preset] || PRESET_PAUSE.standard);
    let autoMs = 0;
    if ($('#autoPauseToggle').checked && rawLines.length > 1) {
      const pointNoPauseTailRe = new RegExp('(?:' + NO_PAUSE_TOKEN_RE.source + ')\\s*$', 'i');
      const flowCloseTailRe = new RegExp(FLOW_CLOSE_SRC_JS + '\\s*$', 'i');
      const pauseTailRe = new RegExp('(?:' + PAUSE_TOKEN_RE.source + ')\\s*$', 'i');
      const flowOpenRe = new RegExp(FLOW_OPEN_SRC_JS, 'gi');
      const flowCloseRe = new RegExp(FLOW_CLOSE_SRC_JS, 'gi');
      let inFlow = false;
      const hasAnyFlowClose = flowCloseRe.test(raw);
      for (let i = 0; i < rawLines.length - 1; i++) {
        const line = rawLines[i];
        const nextLine = rawLines[i + 1];
        if (hasAnyFlowClose) {
          flowOpenRe.lastIndex = 0;
          flowCloseRe.lastIndex = 0;
          const opens = (line.match(flowOpenRe) || []).length;
          const closes = (line.match(flowCloseRe) || []).length;
          if (opens > closes) inFlow = true;
          else if (closes >= opens && inFlow) inFlow = false;
        }
        if (inFlow) continue;
        // 本行以手动停顿或点状 [不停顿]/[停顿 0秒] 收尾（排除成对 [/连读] 闭合）
        const isFlowCloseTail = hasAnyFlowClose && flowCloseTailRe.test(line);
        if (!isFlowCloseTail && (pointNoPauseTailRe.test(line) || pauseTailRe.test(line))) continue;
        // 下一行以点状 [不停顿]/[停顿 0秒] 开头（排除成对 [连读] 开始）
        const nextPauseHead = nextLine.match(new RegExp('^\\s*(?:' + PAUSE_TOKEN_RE.source + ')', 'i'));
        const nextNoPauseHead = nextLine.match(new RegExp('^\\s*(?:' + NO_PAUSE_TOKEN_RE.source + ')', 'i'));
        const nextFlowOpenHead = hasAnyFlowClose && new RegExp('^\\s*' + FLOW_OPEN_SRC_JS, 'i').test(nextLine);
        if ((nextPauseHead && parsePauseTokenMs(nextPauseHead[0]) === 0) || (nextNoPauseHead && !nextFlowOpenHead)) {
          continue;
        }
        const body = stripControlTags(line).trim();
        if (!body) continue;
        if (LIST_RE.some((re) => re.test(body))) autoMs += p.list * 1000;
        else if (body.replace(/\s/g, '').length <= 35 && !/[。！？!?]$/.test(body) && HEADING_RE.some((re) => re.test(body))) {
          autoMs += p.heading * 1000;
        } else {
          autoMs += p.paragraph * 1000;
        }
      }
    }
    const manualMs = manualPauseItems.reduce((sum, item) => sum + item.ms, 0);

    const speechSeconds = chars / 4.6 / state.rate;
    const totalSeconds = speechSeconds + (autoMs + manualMs) / 1000;
    return { chars, paragraphs, manualPauses, totalSeconds, headingCount, listCount };
  }

  let statsTimer = null;
  function updateStats() {
    refreshEditorHighlight();
    clearTimeout(statsTimer);
    statsTimer = setTimeout(() => {
      const s = computeLocalStats();
      $('#statChars').textContent = s.chars;
      $('#statParas').textContent = s.paragraphs;
      $('#statPauses').textContent = s.manualPauses;
      $('#statDuration').textContent = s.chars > 0 ? fmtDurationPlain(s.totalSeconds) : '0 秒';
      const structEl = $('#statStructure');
      structEl.textContent = s.chars > 0
        ? `标题 ${s.headingCount} · 列表 ${s.listCount}`
        : '—';

      const voices = s.chars > 0 ? countVoices(textArea.value || '') : 1;
      const tag = $('#statVoices');
      if (voices > 1) {
        tag.textContent = `多角色：${voices} 位播音员`;
        tag.classList.remove('hidden');
      } else {
        tag.classList.add('hidden');
      }
    }, 120);
  }

  function syncTextAreaSelection() {
    state.editorTouched = true;
    if (typeof textArea.selectionStart === 'number') {
      state.lastSelStart = textArea.selectionStart;
      state.lastSelEnd = typeof textArea.selectionEnd === 'number'
        ? textArea.selectionEnd
        : textArea.selectionStart;
      state.lastInsertPos = state.lastSelEnd;
    }
    if (typeof updateNoPauseButtonState === 'function') updateNoPauseButtonState();
  }

  textArea.addEventListener('focus', syncTextAreaSelection);
  textArea.addEventListener('input', () => { syncTextAreaSelection(); updateStats(); });
  textArea.addEventListener('click', syncTextAreaSelection);
  textArea.addEventListener('keyup', syncTextAreaSelection);
  textArea.addEventListener('mouseup', syncTextAreaSelection);
  textArea.addEventListener('select', syncTextAreaSelection);
  $('#autoPauseToggle').addEventListener('change', updateStats);

  /* ---------------- 智能清洗 ---------------- */
  $('#cleanBtn').addEventListener('click', async () => {
    const raw = textArea.value || '';
    if (!raw.trim()) {
      toast('文本为空，无需清洗', true);
      return;
    }
    try {
      const data = await api('/api/clean-text', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: raw }),
      });
      textArea.value = data.text || '';
      updateStats();
      const before = data.before || {};
      const after = data.after || {};
      const delta = (before.lines || 0) - (after.lines || 0);
      showInlineToast(
        `清洗完成：${before.chars || 0} 字 → ${after.chars || 0} 字，` +
        `行数 ${before.lines || 0} → ${after.lines || 0}` +
        (delta > 0 ? `（合并了 ${delta} 行异常换行）` : '')
      );
    } catch (err) {
      toast('清洗失败：' + err.message, true);
    }
  });

  function showInlineToast(msg) {
    const el = $('#inlineToast');
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(showInlineToast._t);
    showInlineToast._t = setTimeout(() => el.classList.add('hidden'), 5200);
  }

  /* ---------------- 标出自动停顿 ---------------- */
  $('#markBtn').addEventListener('click', async () => {
    const text = textArea.value || '';
    if (!text.trim()) {
      toast('请先输入或导入文本', true);
      return;
    }
    try {
      const data = await api('/api/mark-pauses', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text,
          auto_pause: true,
          preset: state.preset,
          pause_profile: state.fineDirty ? state.finePause : null,
        }),
      });
      textArea.value = data.text || '';
      updateStats();
      showInlineToast(`已标出 ${data.pause_count || 0} 处停顿，可手动微调数值后重新生成。`);
    } catch (err) {
      toast('标注失败：' + err.message, true);
    }
  });

  /* ---------------- 光标插入与选区替换（保留 Ctrl+Z 撤销栈） ---------------- */
  function getEditorRange() {
    const len = (textArea.value || '').length;
    if (document.activeElement === textArea && typeof textArea.selectionStart === 'number') {
      const s = Math.max(0, Math.min(len, textArea.selectionStart));
      const e = Math.max(s, Math.min(len, textArea.selectionEnd));
      return { start: s, end: e };
    }
    const s = Math.max(0, Math.min(len, typeof textArea.selectionStart === 'number' ? textArea.selectionStart : state.lastSelStart));
    const e = Math.max(s, Math.min(len, typeof textArea.selectionEnd === 'number' ? textArea.selectionEnd : state.lastSelEnd));
    return { start: s, end: e };
  }

  /** 替换 textArea[from..to] 并保留浏览器原生 Ctrl+Z 撤销历史。 */
  function replaceEditorRange(from, to, replacement, nextSelStart, nextSelEnd) {
    const value = textArea.value || '';
    const s = Math.max(0, Math.min(value.length, from));
    const e = Math.max(s, Math.min(value.length, to));
    textArea.focus();
    textArea.setSelectionRange(s, e);
    let usedExec = false;
    try {
      usedExec = document.execCommand('insertText', false, replacement);
    } catch (err) {
      usedExec = false;
    }
    if (!usedExec) {
      textArea.value = value.slice(0, s) + replacement + value.slice(e);
      textArea.dispatchEvent(new Event('input', { bubbles: true }));
    }
    const newLen = (textArea.value || '').length;
    const ns = Math.max(0, Math.min(newLen, typeof nextSelStart === 'number' ? nextSelStart : s + replacement.length));
    const ne = Math.max(ns, Math.min(newLen, typeof nextSelEnd === 'number' ? nextSelEnd : ns));
    textArea.setSelectionRange(ns, ne);
    state.lastSelStart = ns;
    state.lastSelEnd = ne;
    state.lastInsertPos = ne;
    state.editorTouched = true;
    updateStats();
    if (typeof updateSelectionButton === 'function') updateSelectionButton();
    if (typeof updateNoPauseButtonState === 'function') updateNoPauseButtonState();
  }

  /** 根据当前选区实时更新「🔗 不停顿」按钮文案与高亮状态，让操作零猜测。 */
  function updateNoPauseButtonState() {
    const btn = $('#noPauseBtn');
    if (!btn) return;
    const value = textArea.value || '';
    const { start, end } = getEditorRange();
    btn.classList.remove('is-active');
    if (end <= start) {
      btn.textContent = '🔗 不停顿';
      btn.title = '在光标处插入 [不停顿]（紧邻停顿标签时自动替换）';
      return;
    }
    const sel = value.slice(start, end);
    if (isSinglePauseTag(sel)) {
      btn.textContent = '🔗 改为不停顿';
      btn.classList.add('is-active');
      btn.title = '将选中的停顿标签直接替换为 [不停顿]';
      return;
    }
    if (isSingleNoPauseTag(sel)) {
      btn.textContent = '✕ 移除不停顿';
      btn.classList.add('is-active');
      btn.title = '移除选中的 [不停顿] 标签';
      return;
    }
    const wrapped = sel.match(new RegExp('^\\s*(' + FLOW_OPEN_SRC_JS + ')([\\s\\S]*?)(' + FLOW_CLOSE_SRC_JS + ')\\s*$', 'i'));
    const before = value.slice(0, start);
    const after = value.slice(end);
    const outerWrapped =
      new RegExp('(' + FLOW_OPEN_SRC_JS + ')\\s*$', 'i').test(before) &&
      new RegExp('^\\s*(' + FLOW_CLOSE_SRC_JS + ')', 'i').test(after);
    if (wrapped || outerWrapped) {
      btn.textContent = '✕ 取消连读';
      btn.classList.add('is-active');
      btn.title = '取消当前选中区域的 [连读]...[/连读] 包裹';
      return;
    }
    btn.textContent = '🔗 设为连读';
    btn.title = '将选中文字包裹为 [连读]...[/连读]，一口气连贯朗读';
  }

  /** 防止用户刚导入文档还没点文本框就直接点按钮，把标签误插到文章第 0 个字。 */
  function ensureEditorPosition(range) {
    const value = textArea.value || '';
    if (!value.trim()) return true;
    if (!state.editorTouched && range.start === 0 && range.end === 0) {
      toast('请先在下方文本中点击要插入的位置，或框选一段文字', true);
      textArea.focus();
      return false;
    }
    return true;
  }

  /** 仅匹配整个字符串为单个停顿/不停顿标签（不含多余正文）。 */
  function isSinglePauseTag(str) {
    const t = (str || '').trim();
    if (!t) return false;
    const re = new RegExp('^(?:' + PAUSE_TOKEN_RE.source + ')$', 'i');
    return re.test(t);
  }

  function isSingleNoPauseTag(str) {
    const t = (str || '').trim();
    if (!t) return false;
    const re = new RegExp('^(?:' + NO_PAUSE_TOKEN_RE.source + ')$', 'i');
    return re.test(t) || (isSinglePauseTag(t) && parsePauseTokenMs(t) === 0);
  }

  /** 查找紧邻 pos 左侧或右侧的指定正则标签，返回 { start, end } 或 null。 */
  function findAdjacentTag(value, pos, tokenSource) {
    const before = value.slice(0, pos);
    const leftRe = new RegExp('(?:' + tokenSource + ')[ \\t]*$', 'i');
    const lm = before.match(leftRe);
    if (lm) return { start: pos - lm[0].length, end: pos };
    const after = value.slice(pos);
    const rightRe = new RegExp('^[ \\t]*(?:' + tokenSource + ')', 'i');
    const rm = after.match(rightRe);
    if (rm) return { start: pos, end: pos + rm[0].length };
    return null;
  }

  function insertAtCursor(snippet) {
    const { start, end } = getEditorRange();
    // 若选中了普通文字，插到选区末尾而非误删用户正文
    const pos = end > start ? end : start;
    replaceEditorRange(pos, pos, snippet, pos + snippet.length, pos + snippet.length);
  }

  /** 插入正时长停顿标签：不误删选中正文；选中或紧邻旧停顿/不停顿标签时直接替换。 */
  function insertPauseTag(snippet, forcedRange) {
    const value = textArea.value || '';
    const range = forcedRange || getEditorRange();
    if (!forcedRange && !ensureEditorPosition(range)) return;
    const { start, end } = range;
    if (end > start) {
      const sel = value.slice(start, end);
      if (isSinglePauseTag(sel) || isSingleNoPauseTag(sel)) {
        replaceEditorRange(start, end, snippet, start + snippet.length, start + snippet.length);
        toast(`已替换为 ${snippet}`);
        return;
      }
      // 选中了普通文字：插到选中文字末尾，绝不删除正文
      const adj = findAdjacentTag(value, end, NO_PAUSE_TOKEN_RE.source);
      if (adj) {
        replaceEditorRange(adj.start, adj.end, snippet, adj.start + snippet.length, adj.start + snippet.length);
        toast(`已将紧邻不停顿替换为 ${snippet}`);
      } else {
        replaceEditorRange(end, end, snippet, end + snippet.length, end + snippet.length);
        toast(`已在选中文字末尾插入 ${snippet}`);
      }
      return;
    }
    // 未选中：若光标紧邻 [不停顿]，直接替换为新的停顿标签避免互相打架
    const adjNoPause = findAdjacentTag(value, start, NO_PAUSE_TOKEN_RE.source);
    if (adjNoPause) {
      replaceEditorRange(adjNoPause.start, adjNoPause.end, snippet, adjNoPause.start + snippet.length, adjNoPause.start + snippet.length);
      toast(`已替换为 ${snippet}`);
      return;
    }
    replaceEditorRange(start, start, snippet, start + snippet.length, start + snippet.length);
    toast(`已插入 ${snippet}`);
  }

  /** 用包裹标签包住当前选中文字；没选中就插一对空标签。 */
  function wrapSelection(open, close) {
    const { start, end } = getEditorRange();
    const value = textArea.value || '';
    if (end > start) {
      const sel = value.slice(start, end);
      replaceEditorRange(
        start,
        end,
        open + sel + close,
        start + open.length + sel.length + close.length,
        start + open.length + sel.length + close.length
      );
    } else {
      const innerPos = start + open.length;
      replaceEditorRange(start, start, open + close, innerPos, innerPos);
    }
  }

  function pauseLabel(sec) {
    const value = Number(sec);
    if (value === 0) return '[不停顿]';
    const text = Number.isInteger(value) ? String(value) : String(value).replace(/0+$/, '').replace(/\.$/, '');
    return `[停顿 ${text}秒]`;
  }

  $$('[data-pause]').forEach((btn) => {
    btn.addEventListener('mousedown', (ev) => ev.preventDefault());
    btn.addEventListener('click', () => {
      insertPauseTag(pauseLabel(btn.dataset.pause));
    });
  });

  /* ---------------- 🔗 不停顿 / 连读 ---------------- */
  function toggleNoPause() {
    const range = getEditorRange();
    if (!ensureEditorPosition(range)) return;
    const { start, end } = range;
    const value = textArea.value || '';
    if (end <= start) {
      // 光标紧邻已有 [停顿 X秒] 时，直接替换成 [不停顿]，避免叠成 [停顿 1秒][不停顿]
      const adjPause = findAdjacentTag(value, start, PAUSE_TOKEN_RE.source);
      if (adjPause) {
        const tag = '[不停顿]';
        replaceEditorRange(adjPause.start, adjPause.end, tag, adjPause.start + tag.length, adjPause.start + tag.length);
        toast('已将此处停顿改为 [不停顿]');
        return;
      }
      // 光标紧邻已有 [不停顿] 时，不再重复叠加
      const adjNoPause = findAdjacentTag(value, start, NO_PAUSE_TOKEN_RE.source);
      if (adjNoPause) {
        toast('此处已经是 [不停顿] 了');
        textArea.focus();
        textArea.setSelectionRange(adjNoPause.end, adjNoPause.end);
        return;
      }
      const tag = '[不停顿]';
      replaceEditorRange(start, start, tag, start + tag.length, start + tag.length);
      toast('已插入 [不停顿]');
      return;
    }

    const sel = value.slice(start, end);

    // 选中的本身就是单个停顿标签（例如 [停顿 1秒] / [pause]）：直接替换为 [不停顿]
    if (isSinglePauseTag(sel)) {
      const tag = '[不停顿]';
      replaceEditorRange(start, end, tag, start + tag.length, start + tag.length);
      toast('已将选中停顿改为 [不停顿]');
      return;
    }

    // 选中的本身就是单个 [不停顿] 标签：点击移除该标签
    if (isSingleNoPauseTag(sel)) {
      replaceEditorRange(start, end, '', start, start);
      toast('已移除 [不停顿]');
      return;
    }

    // 选中区域本身就是一对连读标签：一键拆掉外层标签，精确选中拆出的正文
    const wrapped = sel.match(new RegExp('^\\s*(' + FLOW_OPEN_SRC_JS + ')([\\s\\S]*?)(' + FLOW_CLOSE_SRC_JS + ')\\s*$', 'i'));
    if (wrapped) {
      const inner = wrapped[2];
      replaceEditorRange(start, end, inner, start, start + inner.length);
      toast('已取消连读包裹');
      return;
    }

    // 选区外侧紧贴一对连读标签：取消包裹，精确保持选中原正文
    const before = value.slice(0, start);
    const after = value.slice(end);
    const openMatch = before.match(new RegExp('(' + FLOW_OPEN_SRC_JS + ')\\s*$', 'i'));
    const closeMatch = after.match(new RegExp('^\\s*(' + FLOW_CLOSE_SRC_JS + ')', 'i'));
    if (openMatch && closeMatch) {
      const openStart = start - openMatch[0].length;
      const closeEnd = end + closeMatch[0].length;
      replaceEditorRange(openStart, closeEnd, sel, openStart, openStart + sel.length);
      toast('已取消连读包裹');
      return;
    }

    // 普通选区：先清除选区内已有的停顿/不停顿冲突标签，再包裹为 [连读]...[/连读]
    const cleanSel = sel
      .replace(new RegExp(PAUSE_TOKEN_RE.source, 'gi'), '')
      .replace(new RegExp(NO_PAUSE_TOKEN_RE.source, 'gi'), '');
    const openTag = '[连读]';
    const closeTag = '[/连读]';
    const innerStart = start + openTag.length;
    const innerEnd = innerStart + cleanSel.length;
    replaceEditorRange(start, end, openTag + cleanSel + closeTag, innerStart, innerEnd);
    toast('已将选中内容设为 [连读]，再次点击可取消');
  }

  const noPauseBtn = $('#noPauseBtn');
  if (noPauseBtn) {
    noPauseBtn.addEventListener('mousedown', (ev) => ev.preventDefault());
    noPauseBtn.addEventListener('click', toggleNoPause);
  }

  const customPauseBox = $('#customPauseBox');
  $('#customPauseBtn').addEventListener('mousedown', (ev) => ev.preventDefault());
  $('#customPauseBtn').addEventListener('click', () => {
    const opening = customPauseBox.classList.contains('hidden');
    if (opening) {
      state.customPauseRange = getEditorRange();
    }
    customPauseBox.classList.toggle('hidden');
    if (!customPauseBox.classList.contains('hidden')) {
      $('#customPauseInput').focus();
      $('#customPauseInput').select();
    }
  });
  $('#customPauseCancel').addEventListener('click', () => {
    customPauseBox.classList.add('hidden');
    state.customPauseRange = null;
  });
  $('#customPauseConfirm').addEventListener('click', applyCustomPause);
  $('#customPauseInput').addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') { ev.preventDefault(); applyCustomPause(); }
    if (ev.key === 'Escape') { customPauseBox.classList.add('hidden'); state.customPauseRange = null; }
  });

  function applyCustomPause() {
    let value = parseFloat($('#customPauseInput').value);
    if (!isFinite(value)) value = 1.5;
    value = value <= 0 ? 0 : Math.min(5, Math.max(0.1, value));
    $('#customPauseInput').value = value;
    const savedRange = state.customPauseRange;
    state.customPauseRange = null;
    customPauseBox.classList.add('hidden');
    if (value === 0) {
      if (savedRange) {
        textArea.focus();
        textArea.setSelectionRange(savedRange.start, savedRange.end);
      }
      toggleNoPause();
    } else {
      insertPauseTag(pauseLabel(value), savedRange);
    }
  }

  /* ---------------- 🎭 切换角色 ---------------- */
  function buildRoleMenu() {
    const menu = $('#roleMenu');
    const female = state.voices.filter((v) => v.gender === 'female');
    const male = state.voices.filter((v) => v.gender === 'male');
    const item = (v) =>
      `<button class="menu-item" type="button" data-voice="${v.id}">
         ${escapeHtml(v.name)}<span class="menu-sub">${escapeHtml(v.style || '')}</span>
       </button>`;
    menu.innerHTML =
      '<div class="menu-label">女声</div>' +
      female.map(item).join('') +
      '<div class="menu-sep"></div><div class="menu-label">男声</div>' +
      male.map(item).join('') +
      '<div class="menu-sep"></div>' +
      '<button class="menu-item" type="button" data-voice-quick="female">[女声]<span class="menu-sub">快捷</span></button>' +
      '<button class="menu-item" type="button" data-voice-quick="male">[男声]<span class="menu-sub">快捷</span></button>' +
      '<button class="menu-item" type="button" data-voice-default="1">恢复默认声音<span class="menu-sub">[默认声音]</span></button>';

    menu.addEventListener('click', (ev) => {
      const btn = ev.target.closest('.menu-item');
      if (!btn) return;
      let snippet = '';
      if (btn.dataset.voice) {
        const v = state.voices.find((x) => x.id === btn.dataset.voice);
        snippet = `[声音:${v ? v.name : btn.dataset.voice}]`;
      } else if (btn.dataset.voiceQuick) {
        snippet = btn.dataset.voiceQuick === 'male' ? '[男声]' : '[女声]';
      } else if (btn.dataset.voiceDefault) {
        snippet = '[默认声音]';
      }
      if (snippet) insertAtCursor(snippet);
      toggleMenu('#roleMenu', '#roleMenuBtn', false);
    });
  }

  /* ---------------- 🎚 语气/语速 ---------------- */
  const TONE_MENU = [
    { label: '热情 (×1.06 / +10% / +3Hz)', snippet: '[语气:热情]' },
    { label: '沉稳 (×0.92 / +5% / -3Hz)', snippet: '[语气:沉稳]' },
    { label: '温柔 (×0.90 / -5% / +1Hz)', snippet: '[语气:温柔]' },
    { label: '播报 (×1.03 / +8%)', snippet: '[语气:播报]' },
  ];
  const RATE_MENU = [
    { label: '慢速 0.85x', snippet: '[慢速]' },
    { label: '快速 1.15x', snippet: '[快速]' },
    { label: '自定义语速', snippet: '[语速 1.0x]' },
  ];

  function buildToneMenu() {
    const menu = $('#toneMenu');
    menu.innerHTML =
      '<div class="menu-label">包裹选中文字</div>' +
      '<button class="menu-item" type="button" data-wrap="emphasis">重点强调<span class="menu-sub">[强调]</span></button>' +
      '<button class="menu-item" type="button" data-wrap="soft">轻声补充<span class="menu-sub">[轻声]</span></button>' +
      '<div class="menu-sep"></div><div class="menu-label">语气预设</div>' +
      TONE_MENU.map((t, i) => `<button class="menu-item" type="button" data-tone="${i}">${escapeHtml(t.label)}</button>`).join('') +
      '<div class="menu-sep"></div><div class="menu-label">语速</div>' +
      RATE_MENU.map((t, i) => `<button class="menu-item" type="button" data-rate-quick="${i}">${escapeHtml(t.label)}</button>`).join('') +
      '<div class="menu-sep"></div>' +
      '<button class="menu-item" type="button" data-reset="1">恢复默认（全部）<span class="menu-sub">[恢复默认]</span></button>';

    menu.addEventListener('click', (ev) => {
      const btn = ev.target.closest('.menu-item');
      if (!btn) return;
      if (btn.dataset.wrap === 'emphasis') {
        wrapSelection('[强调]', '[/强调]');
      } else if (btn.dataset.wrap === 'soft') {
        wrapSelection('[轻声]', '[/轻声]');
      } else if (btn.dataset.tone !== undefined) {
        insertAtCursor(TONE_MENU[Number(btn.dataset.tone)].snippet);
      } else if (btn.dataset.rateQuick !== undefined) {
        insertAtCursor(RATE_MENU[Number(btn.dataset.rateQuick)].snippet);
      } else if (btn.dataset.reset) {
        insertAtCursor('[恢复默认]');
      }
      toggleMenu('#toneMenu', '#toneMenuBtn', false);
    });
  }

  function toggleMenu(menuSel, btnSel, force) {
    const menu = $(menuSel);
    const btn = $(btnSel);
    const open = force === undefined ? menu.classList.contains('hidden') : force;
    // 先关闭其它菜单
    $$('.menu').forEach((m) => {
      if (m !== menu) m.classList.add('hidden');
    });
    $$('.menu-wrap > button').forEach((b) => {
      if (b !== btn) b.setAttribute('aria-expanded', 'false');
    });
    menu.classList.toggle('hidden', !open);
    btn.setAttribute('aria-expanded', String(open));
  }

  $('#roleMenuBtn').addEventListener('click', (ev) => { ev.stopPropagation(); toggleMenu('#roleMenu', '#roleMenuBtn'); });
  $('#toneMenuBtn').addEventListener('click', (ev) => { ev.stopPropagation(); toggleMenu('#toneMenu', '#toneMenuBtn'); });
  $('#subtitleMenuBtn').addEventListener('click', (ev) => { ev.stopPropagation(); toggleMenu('#subtitleMenu', '#subtitleMenuBtn'); });
  document.addEventListener('click', () => {
    $$('.menu').forEach((m) => m.classList.add('hidden'));
    $$('.menu-wrap > button').forEach((b) => b.setAttribute('aria-expanded', 'false'));
  });

  /* ---------------- 清空文本 ---------------- */
  $('#clearTextBtn').addEventListener('click', () => {
    const hasText = (textArea.value || '').trim().length > 0;
    if (hasText && !confirm('确定清空当前全部文本？此操作不可撤销。')) return;
    textArea.value = '';
    $('#filenameInput').value = '';
    state.lastFileBase = '';
    updateStats();
    toast('已清空');
  });

  /* ---------------- 生成 ---------------- */
  const generateBtn = $('#generateBtn');
  const cancelBtn = $('#cancelBtn');

  generateBtn.addEventListener('click', startGenerate);
  cancelBtn.addEventListener('click', cancelGenerate);

  function setBusy(busy) {
    state.busy = busy;
    generateBtn.disabled = busy;
    $('#progressArea').classList.toggle('hidden', !busy && !state.currentResult);
    if (!busy) {
      const label = state.videoMode === 'video' ? '开始合成讲解视频' : '开始生成音频';
      generateBtn.innerHTML =
        '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 3v12m0 0-4-4m4 4 4-4"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg> ' + label;
    } else {
      generateBtn.textContent = '正在生成…';
    }
    cancelBtn.classList.toggle('hidden', !busy);
  }

  async function startGenerate() {
    if (state.busy) return;
    const text = textArea.value || '';
    if (!text.trim()) {
      toast('请先输入或导入文本内容', true);
      textArea.focus();
      return;
    }
    if (state.videoMode === 'video') {
      await startVideoGenerate();
      return;
    }

    const payload = {
      text,
      voice_id: state.selectedVoice,
      rate: state.rate,
      auto_pause: $('#autoPauseToggle').checked,
      preset: state.preset,
      pause_profile: state.fineDirty ? state.finePause : null,
      filename: ($('#filenameInput').value || '').trim(),
      source_name: state.lastFileBase,
      generate_subtitles: $('#subtitleToggle').checked,
      split_by_chapter: $('#chapterToggle').checked,
      parse_dialogue_prefix: $('#dialogueToggle').checked,
      use_pronunciation_dict: $('#pronEnabledToggle').checked,
      export_format: $('#exportFormatSelect').value,
      mp3_bitrate: resolveMp3Bitrate($('#exportFormatSelect').value),
      loudnorm: $('#bgmLoudnormToggle').checked,
      bgm: collectBgmConfig(),
      cover_data_url: $('#exportFormatSelect').value === 'm4b' ? state.coverDataUrl : '',
      voice_mastering: $('#masteringPresetSelect')?.value || 'raw',
      intro_id: $('#introJingleSelect')?.value || '',
      outro_id: $('#outroJingleSelect')?.value || '',
      metadata: {
        title: ($('#filenameInput')?.value || '').trim(),
        artist: ($('#metaArtistInput')?.value || '').trim(),
        album: ($('#metaAlbumInput')?.value || '').trim(),
        comment: ($('#metaCommentInput')?.value || '').trim(),
      },
      auto_bilingual: !!$('#autoBilingualToggle')?.checked,
      study_repeat: Number($('#studyRepeatSelect')?.value || 1),
      study_pause_sec: Number($('#studyPauseInput')?.value || 0),
    };

    setBusy(true);
    setProgress(0, '正在提交任务…');
    stopPlayer();
    $('#playerArea').classList.add('hidden');
    $('#chapterArea').classList.add('hidden');
    $('#subtitlePreview').classList.add('hidden');

    try {
      const data = await api('/api/synthesize', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      state.taskId = data.task_id;
      pollTask(data.task_id);
    } catch (err) {
      setBusy(false);
      toast(err.message || '提交任务失败', true);
    }
  }

  function setProgress(pct, stageLabel) {
    $('#progressArea').classList.remove('hidden');
    $('#progressBar').style.width = Math.max(0, Math.min(100, pct)) + '%';
    $('#progressPercent').textContent = Math.round(pct) + '%';
    if (stageLabel) $('#progressStage').textContent = stageLabel;
  }

  function pollTask(taskId) {
    clearTimeout(state.pollTimer);
    const tick = async () => {
      if (!state.taskId) return;
      try {
        const data = await api(`/api/tasks/${encodeURIComponent(taskId)}`);
        const stageLabel = data.stage_label || '';
        const message = data.message || '';
        const label = data.status === 'synthesizing' && data.total_segments
          ? `正在合成第 ${data.done_segments || 0}/${data.total_segments} 段`
          : (message || stageLabel);
        setProgress(data.progress || 0, label);

        if (data.status === 'done' && data.result) {
          setBusy(false);
          state.taskId = null;
          onComplete(data.result);
          loadHistory();
          return;
        }
        if (data.status === 'failed') {
          setBusy(false);
          state.taskId = null;
          setProgress(0, '生成失败');
          toast(data.error || '生成失败，请重试', true);
          return;
        }
        if (data.status === 'cancelled') {
          setBusy(false);
          state.taskId = null;
          setProgress(0, '已取消');
          toast('已取消生成');
          return;
        }
        state.pollTimer = setTimeout(tick, 700);
      } catch (err) {
        setBusy(false);
        state.taskId = null;
        toast('进度查询失败：' + err.message, true);
      }
    };
    tick();
  }

  async function cancelGenerate() {
    if (!state.taskId) return;
    const taskId = state.taskId;
    try {
      await api(`/api/tasks/${encodeURIComponent(taskId)}/cancel`, { method: 'POST' });
      setProgress(0, '正在取消…');
    } catch (err) {
      toast('取消失败：' + err.message, true);
    }
  }

  /* ---------------- 完成：播放器 + 字幕 + 分章 ---------------- */
  function onComplete(result) {
    state.currentResult = result;
    if (result.media_type === 'video') {
      onVideoComplete(result);
      return;
    }
    state.currentFilename = result.filename || result.audio_filename || 'audio.mp3';
    state.currentAudio = result.audio_url || `/api/audio/${result.audio_filename}`;

    const audioSrc = result.chapters && result.chapters.length
      ? result.audio_url
      : (result.audio_url || `/api/audio/${encodeURIComponent(result.audio_filename)}`);

    const videoPlayer = $('#videoPlayer');
    if (videoPlayer) {
      try { videoPlayer.pause(); } catch (e) { /* ignore */ }
      videoPlayer.classList.add('hidden');
      videoPlayer.removeAttribute('src');
    }
    const srtBtn = $('#srtDownloadBtn');
    if (srtBtn) srtBtn.classList.add('hidden');

    const player = $('#player');
    player.classList.remove('hidden');
    player.src = audioSrc + '?t=' + Date.now();
    player.playbackRate = 1;
    $('#playerArea').classList.remove('hidden');
    document.body.classList.add('has-result-dock');
    const openVideoBtn = $('#openVideoStudioBtn');
    if (openVideoBtn) openVideoBtn.classList.add('hidden');

    const downloadBtn = $('#downloadBtn');
    const audioUrl = `/api/audio/${encodeURIComponent(result.audio_filename)}?download=1`;
    downloadBtn.href = audioUrl;
    downloadBtn.setAttribute('download', state.currentFilename);
    downloadBtn.dataset.saveUrl = audioUrl;
    downloadBtn.dataset.saveName = state.currentFilename;
    downloadBtn.lastChild.textContent = ` 下载 ${(state.currentFilename.split('.').pop() || 'mp3').toUpperCase()}`;

    const locateBtn = $('#locateBtn');
    if (locateBtn) {
      locateBtn.classList.toggle('hidden', !Desktop.canOpenFolder || !result.audio_filename);
      locateBtn.onclick = () => Desktop.revealFile('audio', result.audio_filename);
    }

    const voicePart = result.voice_count > 1
      ? `多角色 ${result.voice_count} 位播音员`
      : `${result.voice_name}（${result.gender_label}）`;
    $('#playerMeta').textContent =
      `${result.filename} · ${voicePart} · ${result.char_count} 字 · 时长 ${result.duration_label}`;

    player.load();
    setProgress(100, '完成');

    setupSubtitles(result);
    setupChapters(result);
    const segBtn = $('#openSegmentStudioBtn');
    if (segBtn) {
      const segs = result.segments_preview || [];
      segBtn.classList.toggle('hidden', !segs.length);
      if (segs.length) segBtn.textContent = `🧩 分段 (${segs.length})`;
    }
    const cacheHits = Number(result.cache_hits || 0);
    toast(cacheHits > 0 ? `生成完成（⚡ 闪电复用 ${cacheHits} 段缓存）` : '生成完成，可直接播放或下载');
  }

  function setupSubtitles(result) {
    const subs = result.subtitles || {};
    const btn = $('#subtitleMenuBtn');
    const menu = $('#subtitleMenu');
    const editToggle = $('#subtitleEditToggle');
    const formats = Object.keys(subs);
    if (!formats.length) {
      btn.classList.add('hidden');
      menu.classList.add('hidden');
      if (editToggle) {
        editToggle.classList.add('hidden');
        editToggle.textContent = '✎ 编辑字幕';
      }
      $('#subtitleEditor')?.classList.add('hidden');
      const previewEl = $('#subtitlePreview');
      previewEl.classList.add('hidden');
      previewEl.dataset.text = '';
      previewEl.textContent = '';
      state.subtitleLines = [];
      state.currentSubtitleFile = '';
      state.originalSubtitleLines = [];
      state.subtitleEditorOpen = false;
      state.activeSubtitleIndex = -1;
      stopSubtitleSync();
      return;
    }
    btn.classList.remove('hidden');
    const labelMap = { srt: 'SRT 字幕', lrc: 'LRC 歌词', vtt: 'VTT 字幕' };
    menu.innerHTML = formats
      .map((fmt) => {
        const name = subs[fmt];
        const url = `/api/subtitles/${encodeURIComponent(name)}?download=1`;
        return `<a class="menu-item" href="${url}" download data-save-url="${url}" data-save-name="${escapeHtml(name)}">
          ${escapeHtml(labelMap[String(fmt).toLowerCase()] || String(fmt).toUpperCase())}
          <span class="menu-sub">.${escapeHtml(fmt)}</span>
        </a>`;
      })
      .join('');

    // 拉取 SRT 做实时高亮
    const srtName = subs.srt || subs.vtt;
    state.currentSubtitleFile = srtName || '';
    if (editToggle) editToggle.classList.toggle('hidden', !state.currentSubtitleFile);
    if (srtName) {
      const previewEl = $('#subtitlePreview');
      if (previewEl) {
        previewEl.dataset.text = '';
        previewEl.textContent = '';
      }
      fetch(`/api/subtitles/${encodeURIComponent(srtName)}?t=${Date.now()}`)
        .then((r) => (r.ok ? r.text() : ''))
        .then((txt) => {
          state.subtitleLines = parseSrt(txt);
          state.originalSubtitleLines = state.subtitleLines.map((l) => ({ ...l }));
          state.activeSubtitleIndex = -1;
          startSubtitleSync();
          if (state.subtitleEditorOpen) renderSubtitleEditor();
        })
        .catch(() => { state.subtitleLines = []; });
    }
  }

  function parseTimeTag(stamp) {
    const m = /(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{1,3})/.exec(String(stamp || '').trim());
    if (!m) return 0;
    const h = m[1] ? (+m[1]) : 0;
    const ms = +String(m[4]).padEnd(3, '0').slice(0, 3);
    return (h * 3600 + (+m[2]) * 60 + (+m[3])) * 1000 + ms;
  }

  function parseSrt(text) {
    const lines = [];
    String(text || '')
      .replace(/\r\n/g, '\n')
      .split(/\n{2,}/)
      .forEach((block) => {
        const rows = block.split('\n').filter((r) => r.trim());
        const tIdx = rows.findIndex((r) => r.includes('-->'));
        if (tIdx < 0) return;
        const [a, b] = rows[tIdx].split('-->');
        const body = rows.slice(tIdx + 1).join(' ').trim();
        if (!body) return;
        lines.push({ start: parseTimeTag(a), end: parseTimeTag(b), text: body });
      });
    return lines;
  }

  function getActiveMediaPlayer() {
    const video = $('#videoPlayer');
    if (video && !video.classList.contains('hidden')) return video;
    return $('#player');
  }

  function startSubtitleSync() {
    stopSubtitleSync();
    if (!state.subtitleLines.length) {
      $('#subtitlePreview').classList.add('hidden');
      return;
    }
    $('#subtitlePreview').classList.remove('hidden');
    const render = () => {
      const media = getActiveMediaPlayer();
      const ms = (media ? media.currentTime : 0) * 1000;
      const hitIdx = state.subtitleLines.findIndex((l) => ms >= l.start - 80 && ms <= l.end + 120);
      const el = $('#subtitlePreview');
      if (hitIdx >= 0) {
        const hit = state.subtitleLines[hitIdx];
        if (el.dataset.text !== hit.text) {
          el.dataset.text = hit.text;
          el.textContent = hit.text;
        }
      } else if (!el.dataset.text && state.subtitleLines[0]) {
        el.textContent = state.subtitleLines[0].text;
        el.dataset.text = state.subtitleLines[0].text;
      }
      if (hitIdx !== state.activeSubtitleIndex) {
        state.activeSubtitleIndex = hitIdx;
        if (state.subtitleEditorOpen) {
          const rows = $$('#subtitleEditorList .sub-row');
          rows.forEach((row, idx) => row.classList.toggle('active', idx === hitIdx));
          if (hitIdx >= 0 && rows[hitIdx]) {
            rows[hitIdx].scrollIntoView({ block: 'nearest' });
          }
        }
      }
    };
    render();
    state.subtitleTimer = setInterval(render, 220);
  }

  function stopSubtitleSync() {
    if (state.subtitleTimer) {
      clearInterval(state.subtitleTimer);
      state.subtitleTimer = null;
    }
  }

  function setupChapters(result) {
    const area = $('#chapterArea');
    const list = $('#chapterList');
    const openBtn = $('#openChapterStudioBtn');
    const chapters = result.chapters || [];
    if (!chapters.length) {
      area.classList.add('hidden');
      if (openBtn) openBtn.classList.add('hidden');
      return;
    }
    area.classList.remove('hidden');
    if (openBtn) {
      openBtn.classList.remove('hidden');
      openBtn.textContent = `📑 分章 (${chapters.length})`;
    }
    const zipUrl = result.zip_url || '';
    $('#zipBtn').href = zipUrl || '#';
    $('#zipBtn').classList.toggle('hidden', !zipUrl);
    $('#zipBtn').dataset.saveUrl = zipUrl ? `${zipUrl}?download=1` : '';
    $('#zipBtn').dataset.saveName = result.zip_filename || '';
    list.innerHTML = '';
    chapters.forEach((ch) => {
      const row = document.createElement('div');
      row.className = 'chapter-item';
      const subs = ch.subtitles || {};
      const subLinks = Object.keys(subs)
        .map((fmt) => {
          const url = `/api/subtitles/${encodeURIComponent(subs[fmt])}?download=1`;
          return `<a class="link-btn" href="${url}" download data-save-url="${url}" data-save-name="${escapeHtml(subs[fmt])}">${fmt.toUpperCase()}</a>`;
        })
        .join(' ');
      const audioUrl = `/api/audio/${encodeURIComponent(ch.audio_filename)}?download=1`;
      row.innerHTML = `
        <span class="chapter-index">${ch.index}</span>
        <span class="chapter-name" title="${escapeHtml(ch.title || '')}">${escapeHtml(ch.filename || ch.title || '')}</span>
        <span class="chapter-dur">${escapeHtml(ch.duration_label || '')}</span>
        <span class="chapter-ops">
          <button class="link-btn" type="button" data-act="play">试听</button>
          <a class="link-btn" href="${audioUrl}" download data-save-url="${audioUrl}" data-save-name="${escapeHtml(ch.filename || '')}">下载</a>
          <button class="link-btn" type="button" data-act="locate" title="在资源管理器中定位">📂 定位</button>
          ${subLinks}
        </span>`;
      row.querySelector('[data-act="play"]').addEventListener('click', () => {
        const videoPlayer = $('#videoPlayer');
        if (videoPlayer) {
          try { videoPlayer.pause(); } catch (e) { /* ignore */ }
          videoPlayer.classList.add('hidden');
          videoPlayer.removeAttribute('src');
        }
        const player = $('#player');
        player.classList.remove('hidden');
        $('#playerArea').classList.remove('hidden');
        $('#playerMeta').textContent = `${ch.filename} · ${ch.duration_label || ''}`;
        player.src = `/api/audio/${encodeURIComponent(ch.audio_filename)}?t=${Date.now()}`;
        player.load();
        player.play().catch(() => toast('播放失败，请重试', true));
        const srtBtn = $('#srtDownloadBtn');
        if (srtBtn) srtBtn.classList.add('hidden');
        const dl = $('#downloadBtn');
        dl.href = audioUrl;
        dl.setAttribute('download', ch.filename);
        dl.dataset.saveUrl = audioUrl;
        dl.dataset.saveName = ch.filename;
        dl.lastChild.textContent = ` 下载 ${(String(ch.filename || '').split('.').pop() || 'mp3').toUpperCase()}`;
        const locateBtn = $('#locateBtn');
        if (locateBtn) {
          locateBtn.classList.toggle('hidden', !Desktop.canOpenFolder || !ch.audio_filename);
          locateBtn.onclick = () => Desktop.revealFile('audio', ch.audio_filename);
        }
        dl.dataset.saveUrl = audioUrl;
        dl.dataset.saveName = ch.filename;
      });
      row.querySelector('[data-act="locate"]').addEventListener('click', () => {
        Desktop.revealFile('audio', ch.audio_filename);
      });
      list.appendChild(row);
    });
  }

  function stopPlayer() {
    const player = $('#player');
    try { player.pause(); } catch (e) { /* ignore */ }
    stopSubtitleSync();
  }

  /* ---------------- 播放倍速 ---------------- */
  $('#playRateTabs').addEventListener('click', (ev) => {
    const btn = ev.target.closest('button[data-rate]');
    if (!btn) return;
    $$('#playRateTabs button').forEach((b) => b.classList.toggle('active', b === btn));
    $('#player').playbackRate = parseFloat(btn.dataset.rate);
  });

  /* ============================================================
     批量转换
     ============================================================ */
  const batchDropzone = $('#batchDropzone');
  const batchFileInput = $('#batchFileInput');

  batchDropzone.addEventListener('click', () => batchFileInput.click());
  batchDropzone.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); batchFileInput.click(); }
  });
  ['dragenter', 'dragover'].forEach((evName) => {
    batchDropzone.addEventListener(evName, (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      batchDropzone.classList.add('dragover');
    });
  });
  ['dragleave', 'drop'].forEach((evName) => {
    batchDropzone.addEventListener(evName, (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      batchDropzone.classList.remove('dragover');
    });
  });
  batchDropzone.addEventListener('drop', (ev) => {
    const files = ev.dataTransfer && ev.dataTransfer.files;
    if (files && files.length) batchUpload(Array.from(files));
  });
  batchFileInput.addEventListener('change', () => {
    if (batchFileInput.files && batchFileInput.files.length) {
      batchUpload(Array.from(batchFileInput.files));
      batchFileInput.value = '';
    }
  });

  function renderBatchVoices() {
    bindVoiceGrid(
      $('#batchVoiceGrid'),
      state.voices.filter((v) => v.gender === state.batch.gender),
      state.batch.voice,
      (id) => {
        state.batch.voice = id;
        $$('#batchVoiceGrid .voice-card-item').forEach((el) => {
          el.classList.toggle('selected', el.dataset.voiceId === id);
        });
      }
    );
  }

  $('#batchRateSlider').addEventListener('input', (ev) => {
    state.batch.rate = parseFloat(ev.target.value);
    $('#batchRateValue').textContent = state.batch.rate.toFixed(2) + 'x';
  });

  $('#batchPresetGroup').addEventListener('click', (ev) => {
    const btn = ev.target.closest('button[data-preset]');
    if (!btn) return;
    state.batch.preset = btn.dataset.preset;
    $$('#batchPresetGroup button').forEach((b) => b.classList.toggle('active', b === btn));
  });

  async function batchUpload(files) {
    const ok = files.filter((f) => ALLOWED_EXT.some((ext) => f.name.toLowerCase().endsWith(ext)));
    if (!ok.length) {
      toast('请选择 .docx / .doc / .txt / .md / .pptx / .pdf 文件', true);
      return;
    }
    if (state.batch.items.length + ok.length > 30) {
      toast('单批最多 30 个文件，请分批上传', true);
      return;
    }
    const form = new FormData();
    ok.forEach((f) => form.append('files', f));
    form.append('pptx_mode', state.pptxMode);
    form.append('slide_pause_ms', '1500');

    $('#batchStatus').textContent = '正在解析…';
    try {
      const data = await api('/api/batch/upload', { method: 'POST', body: form });
      (data.items || []).forEach((it) => {
        state.batch.items.push({
          itemId: it.item_id,
          filename: it.filename,
          fileTypeLabel: it.file_type_label || '',
          charCount: it.char_count || 0,
          status: it.status || 'pending',
          statusLabel: it.status_label || '等待中',
          progress: 0,
          error: it.error || '',
          preview: it.text_preview || '',
          audioUrl: '',
          audioFilename: '',
          subtitles: {},
        });
      });
      renderBatchTable();
      const failed = state.batch.items.filter((i) => i.status === 'failed').length;
      $('#batchStatus').textContent =
        `共 ${state.batch.items.length} 个文件` + (failed ? `，${failed} 个解析失败` : '');
      toast(`已加入 ${data.ready || 0} 个文件` + (data.failed ? `，${data.failed} 个失败` : ''));
    } catch (err) {
      $('#batchStatus').textContent = '解析失败';
      toast('批量上传失败：' + err.message, true);
    }
  }

  const STATUS_CLASS = { pending: '', running: 'running', done: 'done', failed: 'failed' };

  function renderBatchTable() {
    const body = $('#batchTableBody');
    const items = state.batch.items;
    if (!items.length) {
      body.innerHTML = '<tr class="batch-empty"><td colspan="5">还没有文件，先在上方拖入或选择文档。</td></tr>';
      return;
    }
    body.innerHTML = '';
    items.forEach((it, idx) => {
      const tr = document.createElement('tr');
      const cls = STATUS_CLASS[it.status] || '';
      const ops = [];
      if (it.status === 'done') {
        const audioUrl = `/api/audio/${encodeURIComponent(it.audioFilename)}?download=1`;
        ops.push(`<button class="link-btn" type="button" data-act="play" data-idx="${idx}">试听</button>`);
        ops.push(`<a class="link-btn" href="${audioUrl}" download data-save-url="${audioUrl}" data-save-name="${escapeHtml(it.audioFilename || '')}">下载</a>`);
        ops.push(`<button class="link-btn" type="button" data-act="locate" data-idx="${idx}" title="在资源管理器中定位">📂</button>`);
        if (it.subtitles && it.subtitles.srt) {
          const subUrl = `/api/subtitles/${encodeURIComponent(it.subtitles.srt)}?download=1`;
          ops.push(`<a class="link-btn" href="${subUrl}" download data-save-url="${subUrl}" data-save-name="${escapeHtml(it.subtitles.srt)}">字幕</a>`);
        }
      }
      if (it.status === 'failed') {
        ops.push(`<button class="link-btn" type="button" data-act="retry" data-idx="${idx}">失败重试</button>`);
      }
      if (it.status !== 'running') {
        ops.push(`<button class="link-btn danger" type="button" data-act="remove" data-idx="${idx}">移除</button>`);
      }
      const statusText = it.status === 'running'
        ? `合成中 ${Math.round(it.progress || 0)}%`
        : (it.statusLabel || '等待中');
      tr.innerHTML = `
        <td>
          <span class="batch-name" title="${escapeHtml(it.filename)}">${escapeHtml(it.filename)}</span>
          <span class="batch-preview">${escapeHtml(it.preview || '')}</span>
          ${it.error ? `<span class="batch-error">${escapeHtml(it.error)}</span>` : ''}
        </td>
        <td class="col-type"><span class="type-badge">${escapeHtml(it.fileTypeLabel || '—')}</span></td>
        <td class="col-chars">${it.charCount || 0}</td>
        <td class="col-status">
          <span class="status-badge ${cls}"><span class="status-dot"></span>${escapeHtml(statusText)}</span>
        </td>
        <td class="col-ops"><span class="batch-ops">${ops.join(' ')}</span></td>`;
      body.appendChild(tr);
    });

    body.querySelectorAll('[data-act]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const idx = Number(btn.dataset.idx);
        const item = state.batch.items[idx];
        if (!item) return;
        if (btn.dataset.act === 'play') {
          const player = $('#player');
          $('#playerArea').classList.remove('hidden');
          $('#playerMeta').textContent = `${item.filename} · ${item.charCount} 字`;
          player.src = `/api/audio/${encodeURIComponent(item.audioFilename)}?t=${Date.now()}`;
          player.load();
          player.play().catch(() => toast('播放失败，请重试', true));
        } else if (btn.dataset.act === 'retry') {
          batchRetry(item);
        } else if (btn.dataset.act === 'locate') {
          Desktop.revealFile('audio', item.audioFilename);
        } else if (btn.dataset.act === 'remove') {
          state.batch.items.splice(idx, 1);
          renderBatchTable();
        }
      });
    });
  }

  $('#batchClearBtn').addEventListener('click', () => {
    if (state.batch.running) {
      toast('批量任务进行中，请先取消', true);
      return;
    }
    if (state.batch.items.length && !confirm('确定清空任务清单？')) return;
    state.batch.items = [];
    state.batch.zipUrl = '';
    $('#batchZipBtn').classList.add('hidden');
    $('#batchProgressArea').classList.add('hidden');
    $('#batchStatus').textContent = '尚未上传';
    renderBatchTable();
  });

  $('#batchStartBtn').addEventListener('click', batchStart);
  $('#batchCancelBtn').addEventListener('click', batchCancel);

  async function batchStart() {
    const ready = state.batch.items.filter((i) => i.itemId && i.status !== 'done' && i.status !== 'running');
    if (!ready.length) {
      toast('没有待处理的文件', true);
      return;
    }
    const payload = {
      item_ids: ready.map((i) => i.itemId),
      voice_id: state.batch.voice,
      rate: state.batch.rate,
      auto_pause: $('#batchAutoPauseToggle').checked,
      preset: state.batch.preset,
      generate_subtitles: $('#batchSubtitleToggle').checked,
      parse_dialogue_prefix: false,
      use_pronunciation_dict: $('#batchPronToggle').checked,
      export_format: $('#batchExportFormatSelect').value,
      mp3_bitrate: resolveMp3Bitrate($('#batchExportFormatSelect').value),
      loudnorm: $('#bgmLoudnormToggle').checked,
      bgm: collectBgmConfig(),
    };

    setBatchRunning(true);
    $('#batchProgressArea').classList.remove('hidden');
    $('#batchZipBtn').classList.add('hidden');
    setBatchProgress(0, '正在启动…');

    try {
      const data = await api('/api/batch/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      state.batch.batchId = data.batch_id;
      state.batch.items.forEach((i) => {
        if (ready.some((r) => r.itemId === i.itemId)) {
          i.status = 'pending';
          i.statusLabel = '等待中';
          i.progress = 0;
          i.error = '';
        }
      });
      renderBatchTable();
      pollBatch(data.batch_id);
    } catch (err) {
      setBatchRunning(false);
      toast('启动失败：' + err.message, true);
    }
  }

  function setBatchRunning(running) {
    state.batch.running = running;
    $('#batchStartBtn').disabled = running;
    $('#batchCancelBtn').classList.toggle('hidden', !running);
  }

  function setBatchProgress(pct, label) {
    $('#batchProgressBar').style.width = Math.max(0, Math.min(100, pct)) + '%';
    $('#batchProgressPercent').textContent = Math.round(pct) + '%';
    if (label) $('#batchProgressStage').textContent = label;
  }

  function pollBatch(batchId) {
    clearTimeout(state.batch.pollTimer);
    const tick = async () => {
      try {
        const data = await api(`/api/batch/${encodeURIComponent(batchId)}`);
        const label = data.message ||
          `已完成 ${data.done_count || 0}/${data.count || 0}` +
          (data.failed_count ? `，失败 ${data.failed_count}` : '');
        setBatchProgress(data.progress || 0, label);

        (data.items || []).forEach((it) => {
          const local = state.batch.items.find((x) => x.itemId === it.item_id);
          if (!local) return;
          local.status = it.status;
          local.statusLabel = it.status_label || local.statusLabel;
          local.progress = it.progress || 0;
          local.error = it.error || '';
          local.charCount = it.char_count || local.charCount;
          if (it.result) {
            local.audioFilename = it.result.audio_filename || '';
            local.audioUrl = it.result.audio_url || '';
            local.subtitles = it.result.subtitles || {};
          }
        });
        renderBatchTable();

        if (['done', 'failed', 'cancelled'].includes(data.status)) {
          setBatchRunning(false);
          state.batch.batchId = null;
          if (data.zip_url) {
            state.batch.zipUrl = data.zip_url;
            $('#batchZipBtn').href = data.zip_url;
            $('#batchZipBtn').classList.remove('hidden');
          }
          $('#batchStatus').textContent =
            `完成 ${data.done_count || 0}/${data.count || 0}` +
            (data.failed_count ? `，失败 ${data.failed_count}` : '');
          if (data.status === 'cancelled') toast('批量任务已取消');
          else if (data.failed_count) toast(`批量完成，${data.failed_count} 个失败可重试`, true);
          else toast('批量转换全部完成');
          loadHistory();
          return;
        }
        state.batch.pollTimer = setTimeout(tick, 900);
      } catch (err) {
        setBatchRunning(false);
        toast('批量进度查询失败：' + err.message, true);
      }
    };
    tick();
  }

  async function batchCancel() {
    if (!state.batch.batchId) return;
    try {
      await api(`/api/batch/${encodeURIComponent(state.batch.batchId)}/cancel`, { method: 'POST' });
      setBatchProgress(0, '正在取消…');
    } catch (err) {
      toast('取消失败：' + err.message, true);
    }
  }

  async function batchRetry(item) {
    if (!state.batch.batchId) {
      toast('请先启动批量任务再重试', true);
      return;
    }
    try {
      const data = await api(
        `/api/batch/${encodeURIComponent(state.batch.batchId)}/retry/${encodeURIComponent(item.itemId)}`,
        { method: 'POST' }
      );
      item.status = 'pending';
      item.statusLabel = '等待中';
      item.error = '';
      renderBatchTable();
      setBatchRunning(true);
      pollBatch(data.batch.batch_id);
      toast('已重新排队');
    } catch (err) {
      toast('重试失败：' + err.message, true);
    }
  }

  /* ============================================================
     历史记录
     ============================================================ */
  async function loadHistory() {
    try {
      const params = new URLSearchParams();
      if (state.historyQuery) params.set('q', state.historyQuery);
      if (state.historyMediaType && state.historyMediaType !== 'all') {
        params.set('media_type', state.historyMediaType);
      }
      const qs = params.toString();
      const data = await api(qs ? `/api/history?${qs}` : '/api/history');
      state.history = data.records || [];
      const totalCount = typeof data.all_total === 'number' ? data.all_total : state.history.length;
      $('#historyCount').textContent = totalCount;
      renderHistory();
    } catch (err) {
      // 静默失败，不打断主流程
    }
  }

  function formatHistoryBadge(rec) {
    const isVideo = rec.media_type === 'video' || rec.type === 'video' || Boolean(rec.video_filename);
    if (isVideo) return { label: 'MP4', cls: 'video' };
    const fmt = String(rec.export_format || '').toLowerCase();
    const audioName = String(rec.audio_filename || '').toLowerCase();
    if (fmt === 'm4b' || audioName.endsWith('.m4b')) return { label: 'M4B', cls: 'm4b' };
    if (fmt === 'wav' || audioName.endsWith('.wav')) return { label: 'WAV', cls: '' };
    if (fmt === 'm4a' || audioName.endsWith('.m4a')) return { label: 'M4A', cls: '' };
    if (fmt === 'mp3_320') return { label: 'MP3 320k', cls: '' };
    if (fmt === 'mp3_192') return { label: 'MP3 192k', cls: '' };
    return { label: rec.mp3_bitrate ? `MP3 ${rec.mp3_bitrate}` : 'MP3', cls: '' };
  }

  function renderHistory() {
    const list = $('#historyList');
    if (!state.history.length) {
      list.innerHTML = '<div class="empty-state">还没有生成记录。<br>完成一次合成后，历史会显示在这里。</div>';
      return;
    }
    list.innerHTML = '';
    state.history.forEach((rec) => {
      const item = document.createElement('div');
      item.className = 'history-item';
      const isVideoHistory = rec.media_type === 'video';
      const historyFileName = isVideoHistory ? (rec.video_filename || rec.filename) : (rec.audio_filename || rec.filename);
      const genderClass = rec.gender_label === '男声' ? 'male' : '';
      const subLinks = rec.subtitles
        ? Object.keys(rec.subtitles)
            .map((fmt) => {
              const url = `/api/subtitles/${encodeURIComponent(rec.subtitles[fmt])}?download=1`;
              return `<a class="btn btn-chip" href="${url}" download data-save-url="${url}" data-save-name="${escapeHtml(rec.subtitles[fmt])}">${fmt.toUpperCase()}</a>`;
            })
            .join('')
        : '';
      const zipLink = rec.zip_filename
        ? (() => {
            const url = `/api/archives/${encodeURIComponent(rec.zip_filename)}?download=1`;
            return `<a class="btn btn-chip" href="${url}" download data-save-url="${url}" data-save-name="${escapeHtml(rec.zip_filename)}">ZIP</a>`;
          })()
        : '';
      const voicePart = rec.voice_count > 1
        ? `多角色 ${rec.voice_count} 位`
        : `${escapeHtml(rec.voice_name || '')} · ${escapeHtml(rec.gender_label || '')}`;
      const audioUrl = isVideoHistory
        ? `/api/video/${encodeURIComponent(historyFileName)}?download=1`
        : `/api/audio/${encodeURIComponent(historyFileName)}?download=1`;
      const badge = formatHistoryBadge(rec);
      item.innerHTML = `
        <div class="history-top">
          <div>
            <div class="history-title">${escapeHtml(rec.title || rec.filename)}<span class="format-badge ${badge.cls}">${escapeHtml(badge.label)}</span></div>
            <p class="history-sub">
              <span class="gender-tag ${genderClass}">${voicePart}</span>
              &nbsp;${rec.char_count || 0} 字 · ${escapeHtml(rec.duration_label || '')}<br>
              ${escapeHtml(rec.created_at_label || '')} · ${escapeHtml(rec.filename || '')}
            </p>
          </div>
        </div>
        <div class="history-actions">
          <button class="btn btn-chip" data-action="play" type="button">${isVideoHistory ? '观看' : '试听'}</button>
          <a class="btn btn-chip" href="${audioUrl}" download data-save-url="${audioUrl}" data-save-name="${escapeHtml(historyFileName || '')}">下载</a>
          <button class="btn btn-chip${Desktop.canOpenFolder ? '' : ' hidden'}" data-action="locate" type="button" title="在文件管理器中定位">📂 定位</button>
          ${subLinks}${zipLink}
          <button class="btn btn-chip" data-action="reuse" type="button" title="仅复用该条的播音员、语速、停顿与格式参数">复用参数</button>
          <button class="btn btn-chip" data-action="load" type="button">载入原文</button>
          <button class="btn btn-chip danger-text" data-action="delete" type="button">删除</button>
        </div>`;
      item.querySelector('[data-action="play"]').addEventListener('click', () => playHistory(rec));
      item.querySelector('[data-action="locate"]').addEventListener('click', () => Desktop.revealFile(isVideoHistory ? 'video' : 'audio', historyFileName));
      item.querySelector('[data-action="reuse"]').addEventListener('click', () => reuseHistoryParams(rec));
      item.querySelector('[data-action="load"]').addEventListener('click', () => loadHistoryText(rec));
      item.querySelector('[data-action="delete"]').addEventListener('click', () => deleteHistory(rec));
      list.appendChild(item);
    });
  }

  function playHistory(rec) {
    if (rec.media_type === 'video' || rec.type === 'video') {
      onVideoComplete(rec);
      closeDrawer();
      return;
    }
    const videoPlayer = $('#videoPlayer');
    if (videoPlayer) {
      try { videoPlayer.pause(); } catch (e) { /* ignore */ }
      videoPlayer.classList.add('hidden');
      videoPlayer.removeAttribute('src');
    }
    const srtBtn = $('#srtDownloadBtn');
    if (srtBtn) srtBtn.classList.add('hidden');
    const player = $('#player');
    $('#player').classList.remove('hidden');
    $('#playerArea').classList.remove('hidden');
    const displayName = rec.filename || rec.audio_filename || 'audio.mp3';
    $('#playerMeta').textContent =
      `${displayName} · ${rec.voice_name}（${rec.gender_label}）· ${rec.char_count} 字 · 时长 ${rec.duration_label}`;
    player.src = `/api/audio/${encodeURIComponent(rec.audio_filename)}?t=${Date.now()}`;
    player.load();
    player.play().catch(() => toast('播放失败，请重试', true));
    const dlUrl = `/api/audio/${encodeURIComponent(rec.audio_filename)}?download=1`;
    const downloadBtn = $('#downloadBtn');
    downloadBtn.href = dlUrl;
    downloadBtn.setAttribute('download', displayName);
    downloadBtn.dataset.saveUrl = dlUrl;
    downloadBtn.dataset.saveName = displayName;
    downloadBtn.lastChild.textContent = ` 下载 ${(String(displayName).split('.').pop() || 'mp3').toUpperCase()}`;
    const locateBtn = $('#locateBtn');
    if (locateBtn) {
      locateBtn.classList.toggle('hidden', !Desktop.canOpenFolder || !rec.audio_filename);
      locateBtn.onclick = () => Desktop.revealFile('audio', rec.audio_filename);
    }
    setupSubtitles(rec);
    setupChapters(rec);
    closeDrawer();
  }

  async function reuseHistoryParams(rec) {
    try {
      const detail = await api(`/api/history/${encodeURIComponent(rec.id)}`);
      if (detail.voice_id) {
        selectVoice(detail.voice_id);
        const voice = state.voices.find((v) => v.id === detail.voice_id);
        if (voice && voice.gender !== state.gender) {
          state.gender = voice.gender;
          $$('.card.voice-card .tab').forEach((t) => {
            if (t.closest('#batchView')) return;
            t.classList.toggle('active', t.dataset.gender === voice.gender);
          });
          renderVoices();
        }
      }
      if (typeof detail.rate === 'number') {
        state.rate = detail.rate;
        if ($('#rateSlider')) $('#rateSlider').value = String(detail.rate);
        if ($('#rateVal')) $('#rateVal').textContent = `${Number(detail.rate).toFixed(2).replace(/\.?0+$/, '')}x`;
      }
      if (typeof detail.auto_pause === 'boolean' && $('#autoPauseToggle')) {
        $('#autoPauseToggle').checked = detail.auto_pause;
      }
      if (detail.export_format && $('#exportFormatSelect') && detail.export_format !== 'mp4') {
        $('#exportFormatSelect').value = detail.export_format;
        updateExportExt();
        updateM4bOptions();
      }
      if (typeof detail.loudnorm === 'boolean' && $('#bgmLoudnormToggle')) {
        $('#bgmLoudnormToggle').checked = detail.loudnorm;
      }
      if (typeof detail.use_pronunciation_dict === 'boolean' && $('#pronEnabledToggle')) {
        $('#pronEnabledToggle').checked = detail.use_pronunciation_dict;
      }
      updateStats();
      closeDrawer();
      toast('已复用该历史记录的合成参数（正文未覆盖）');
    } catch (err) {
      toast('复用参数失败：' + err.message, true);
    }
  }

  async function loadHistoryText(rec) {
    try {
      const detail = await api(`/api/history/${encodeURIComponent(rec.id)}`);
      if (state.mode !== 'single') {
        state.mode = 'single';
        $$('#modeSwitch .mode-btn').forEach((b) => b.classList.toggle('active', b.dataset.mode === 'single'));
        $('#singleView').classList.remove('hidden');
        $('#batchView').classList.add('hidden');
      }
      textArea.value = detail.text || '';
      $('#filenameInput').value = (detail.title || '').replace(/\.mp3$/i, '');
      if (detail.voice_id) {
        selectVoice(detail.voice_id);
        const voice = state.voices.find((v) => v.id === detail.voice_id);
        if (voice && voice.gender !== state.gender) {
          state.gender = voice.gender;
          $$('.card.voice-card .tab').forEach((t) => {
            if (t.closest('#batchView')) return;
            t.classList.toggle('active', t.dataset.gender === voice.gender);
          });
          renderVoices();
        }
      }
      updateStats();
      closeDrawer();
      textArea.focus();
      toast('已载入原文，可继续编辑或重新生成');
    } catch (err) {
      toast('载入失败：' + err.message, true);
    }
  }

  async function deleteHistory(rec) {
    if (!confirm(`确定删除「${rec.title || rec.filename}」？对应 MP3、字幕与压缩包也会一并删除。`)) return;
    try {
      await api(`/api/history/${encodeURIComponent(rec.id)}`, { method: 'DELETE' });
      await loadHistory();
      toast('已删除');
    } catch (err) {
      toast('删除失败：' + err.message, true);
    }
  }

  function escapeHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  /* ---------------- 抽屉 ---------------- */
  function openDrawer() {
    $('#historyDrawer').classList.add('open');
    $('#historyDrawer').setAttribute('aria-hidden', 'false');
    $('#drawerMask').classList.remove('hidden');
    loadHistory();
  }
  function closeDrawer() {
    $('#historyDrawer').classList.remove('open');
    $('#historyDrawer').setAttribute('aria-hidden', 'true');
    $('#drawerMask').classList.add('hidden');
  }

  $('#historyBtn').addEventListener('click', openDrawer);
  $('#closeDrawer').addEventListener('click', closeDrawer);
  $('#drawerMask').addEventListener('click', closeDrawer);
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') {
      closeDrawer();
      customPauseBox.classList.add('hidden');
      $$('.menu').forEach((m) => m.classList.add('hidden'));
    }
  });

  /* ============================================================
     V2.1：局部试听 / 读音词典 / BGM / 预设 / 工程 / 草稿 / 更新
     ============================================================ */
  function currentSettings() {
    return {
      voice_id: state.selectedVoice,
      rate: state.rate,
      preset: state.preset,
      auto_pause: $('#autoPauseToggle').checked,
      pause_profile: state.fineDirty ? state.finePause : null,
      generate_subtitles: $('#subtitleToggle').checked,
      split_by_chapter: $('#chapterToggle').checked,
      parse_dialogue_prefix: $('#dialogueToggle').checked,
      use_pronunciation_dict: $('#pronEnabledToggle').checked,
      export_format: $('#exportFormatSelect').value,
      mp3_bitrate: resolveMp3Bitrate($('#exportFormatSelect').value),
      loudnorm: $('#bgmLoudnormToggle').checked,
      bgm: collectBgmConfig(),
    };
  }

  function applySettings(settings) {
    if (!settings || typeof settings !== 'object') return;
    if (settings.voice_id && state.voices.some((v) => v.id === settings.voice_id)) {
      state.selectedVoice = settings.voice_id;
    }
    if (settings.rate !== undefined) {
      state.rate = Math.max(0.75, Math.min(1.5, Number(settings.rate) || 1));
      $('#rateSlider').value = String(state.rate);
      $('#rateValue').textContent = state.rate.toFixed(2) + 'x';
    }
    if (settings.preset) {
      state.preset = settings.preset;
      $$('#presetGroup button').forEach((b) => b.classList.toggle('active', b.dataset.preset === state.preset));
      applyPresetToFine(state.preset);
    }
    if (settings.pause_profile) {
      state.finePause = {
        heading: Number(settings.pause_profile.heading ?? 1.0),
        paragraph: Number(settings.pause_profile.paragraph ?? 0.5),
        list: Number(settings.pause_profile.list ?? 0.35),
      };
      state.fineDirty = true;
      $('#headingPause').value = String(state.finePause.heading);
      $('#paraPause').value = String(state.finePause.paragraph);
      $('#listPause').value = String(state.finePause.list);
      updateFineLabels();
    }
    const toggles = {
      autoPauseToggle: settings.auto_pause,
      subtitleToggle: settings.generate_subtitles,
      chapterToggle: settings.split_by_chapter,
      dialogueToggle: settings.parse_dialogue_prefix,
      pronEnabledToggle: settings.use_pronunciation_dict,
      bgmEnabledToggle: settings.bgm && settings.bgm.enabled,
      bgmDuckingToggle: settings.bgm && settings.bgm.ducking,
      bgmLoudnormToggle: settings.loudnorm !== undefined ? settings.loudnorm : settings.bgm && settings.bgm.loudnorm,
    };
    Object.entries(toggles).forEach(([id, value]) => {
      const el = $('#' + id);
      if (el && value !== undefined) el.checked = !!value;
    });
    if (settings.export_format) {
      $('#exportFormatSelect').value = settings.export_format;
      updateExportExt();
    }
    const bgm = settings.bgm || {};
    if (bgm.bgm_id) $('#bgmTrackSelect').value = bgm.bgm_id;
    if (bgm.volume !== undefined) $('#bgmVolumeSlider').value = String(Math.round(bgm.volume * 100));
    if (bgm.intro_ms !== undefined) $('#bgmIntroSlider').value = String(bgm.intro_ms / 1000);
    if (bgm.outro_ms !== undefined) $('#bgmOutroSlider').value = String(bgm.outro_ms / 1000);
    updateBgmLabels();
    renderVoices();
  }

  function updateExportExt() {
    const fmt = $('#exportFormatSelect').value;
    $('#filenameExt').textContent = EXPORT_EXT[fmt] || '.mp3';
    updateM4bOptions();
  }
  $('#exportFormatSelect').addEventListener('change', updateExportExt);

  /* ---------------- 局部选中试听 ---------------- */
  const previewBtn = $('#previewSelectionBtn');

  function selectionInfo() {
    const start = textArea.selectionStart || 0;
    const end = textArea.selectionEnd || 0;
    const raw = textArea.value.slice(start, end);
    return { start, end, raw, chars: stripControlTags(raw).replace(/\s/g, '').length };
  }

  function updateSelectionButton() {
    if (state.selectionBusy) return;
    const info = selectionInfo();
    const ok = info.chars > 0;
    previewBtn.disabled = !ok;
    $('#selectionCount').textContent = ok ? `(${info.chars}字)` : '';
    previewBtn.title = ok
      ? `试听选中的 ${info.chars} 个字（Ctrl+Shift+P），自动继承前文角色与语气，支持 [不停顿]/[连读]`
      : '选中一段文字可快速试听（Ctrl+Shift+P）';
  }

  function stopSelectionPreview() {
    if (state.selectionAudio) {
      try { state.selectionAudio.pause(); } catch (e) { /* ignore */ }
    }
    state.selectionBusy = false;
    previewBtn.textContent = '▶ 试听选中 ';
    previewBtn.appendChild($('#selectionCount'));
    updateSelectionButton();
  }

  async function toggleSelectionPreview() {
    if (state.selectionBusy) { stopSelectionPreview(); return; }
    const info = selectionInfo();
    if (!info.chars) { toast('请先选中一段文字', true); return; }
    if (info.chars > 800) { toast('单次试听最多 800 字，请缩小选中范围', true); return; }
    state.selectionBusy = true;
    previewBtn.disabled = false;
    previewBtn.textContent = '⏹ 停止试听';
    try {
      const profile = state.fineDirty ? state.finePause : null;
      const res = await fetch('/api/preview-selection', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          full_text: textArea.value,
          selection_start: info.start,
          selection_end: info.end,
          voice_id: state.selectedVoice,
          rate: state.rate,
          preset: state.preset,
          pause_profile: profile,
          auto_pause: $('#autoPauseToggle').checked,
          parse_dialogue_prefix: $('#dialogueToggle').checked,
          use_pronunciation_dict: $('#pronEnabledToggle').checked,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || '试听失败');
      }
      if (!state.selectionBusy) return; // 请求期间用户已点停止
      const blob = await res.blob();
      if (state.selectionAudio) {
        try { state.selectionAudio.pause(); } catch (e) { /* ignore */ }
      }
      state.selectionAudio = new Audio(URL.createObjectURL(blob));
      state.selectionAudio.onended = stopSelectionPreview;
      await state.selectionAudio.play();
    } catch (err) {
      stopSelectionPreview();
      toast(err.message || '试听失败', true);
    }
  }

  previewBtn.addEventListener('click', toggleSelectionPreview);
  ['keyup', 'mouseup', 'select', 'focus', 'input'].forEach((evt) => {
    textArea.addEventListener(evt, updateSelectionButton);
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.ctrlKey && ev.shiftKey && (ev.key === 'P' || ev.key === 'p')) {
      ev.preventDefault();
      toggleSelectionPreview();
    }
  });

  /* ---------------- 读音词典 ---------------- */
  async function loadPronRules() {
    try {
      const data = await api('/api/pronunciation');
      state.pronRules = data.rules || [];
      $('#pronDictBadge').textContent = String(data.enabled_count || 0);
      renderPronRules();
    } catch (err) {
      toast('读音词典加载失败：' + err.message, true);
    }
  }

  function renderPronRules() {
    const keyword = ($('#pronSearchInput').value || '').trim().toLowerCase();
    const tbody = $('#pronTableBody');
    const rows = state.pronRules.filter((r) =>
      !keyword || [r.source, r.replacement, r.category, r.note].some((v) => String(v || '').toLowerCase().includes(keyword))
    );
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="muted">没有匹配的词条</td></tr>';
      return;
    }
    tbody.innerHTML = rows.map((r) => `
      <tr data-id="${escapeHtml(r.id)}">
        <td><input type="checkbox" data-act="enabled" ${r.enabled ? 'checked' : ''} /></td>
        <td><b>${escapeHtml(r.source)}</b></td>
        <td>${escapeHtml(r.replacement)}</td>
        <td><span class="pron-cat">${escapeHtml(r.category)}</span><span class="pron-note">${escapeHtml(r.note || '')}</span></td>
        <td class="pron-ops">
          <button class="link-btn" data-act="test" type="button">试听</button>
          <button class="link-btn" data-act="edit" type="button">编辑</button>
          <button class="link-btn danger" data-act="delete" type="button">删除</button>
        </td>
      </tr>`).join('');
  }

  function pronFormPayload() {
    return {
      source: ($('#pronSourceInput').value || '').trim(),
      replacement: ($('#pronReplacementInput').value || '').trim(),
      category: ($('#pronCategoryInput').value || '').trim() || '自定义',
      enabled: true,
    };
  }

  async function addPronRule() {
    const payload = pronFormPayload();
    if (!payload.source || !payload.replacement) { toast('请填写原词与替换读法', true); return; }
    try {
      await api('/api/pronunciation', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      });
      $('#pronSourceInput').value = '';
      $('#pronReplacementInput').value = '';
      await loadPronRules();
      toast('读音规则已保存');
    } catch (err) { toast(err.message, true); }
  }

  function playBlob(blob, onEnded) {
    if (state.bgmAudio) { try { state.bgmAudio.pause(); } catch (e) { /* ignore */ } }
    state.bgmAudio = new Audio(URL.createObjectURL(blob));
    if (onEnded) state.bgmAudio.onended = onEnded;
    return state.bgmAudio.play().catch(() => {});
  }

  async function testPronRule(rule) {
    try {
      const res = await fetch('/api/pronunciation/test', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source: rule.source, replacement: rule.replacement, voice_id: state.selectedVoice,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || '读音试听失败');
      }
      await playBlob(await res.blob());
    } catch (err) { toast(err.message, true); }
  }

  $('#pronTableBody').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('button[data-act]');
    if (!btn) return;
    const id = btn.closest('tr').dataset.id;
    const rule = state.pronRules.find((r) => r.id === id);
    if (!rule) return;
    if (btn.dataset.act === 'test') { await testPronRule(rule); return; }
    if (btn.dataset.act === 'delete') {
      try {
        await api(`/api/pronunciation/${encodeURIComponent(id)}`, { method: 'DELETE' });
        await loadPronRules();
        toast('已删除该词条');
      } catch (err) { toast(err.message, true); }
      return;
    }
    if (btn.dataset.act === 'edit') {
      $('#pronSourceInput').value = rule.source;
      $('#pronReplacementInput').value = rule.replacement;
      $('#pronCategoryInput').value = rule.category || '自定义';
      $('#pronSourceInput').dataset.editId = rule.id;
      $('#pronAddBtn').textContent = '更新';
    }
  });

  $('#pronTableBody').addEventListener('change', async (ev) => {
    const box = ev.target.closest('input[data-act="enabled"]');
    if (!box) return;
    const id = box.closest('tr').dataset.id;
    const rule = state.pronRules.find((r) => r.id === id);
    if (!rule) return;
    rule.enabled = box.checked;
    try {
      await api('/api/pronunciation', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(rule),
      });
      await loadPronRules();
    } catch (err) { toast(err.message, true); }
  });

  $('#pronAddBtn').addEventListener('click', async () => {
    const editId = $('#pronSourceInput').dataset.editId;
    if (editId) {
      const payload = pronFormPayload();
      payload.id = editId;
      try {
        await api('/api/pronunciation', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
        });
        delete $('#pronSourceInput').dataset.editId;
        $('#pronAddBtn').textContent = '添加';
        await loadPronRules();
        toast('词条已更新');
      } catch (err) { toast(err.message, true); }
      return;
    }
    await addPronRule();
  });

  $('#pronTestBtn').addEventListener('click', () => testPronRule(pronFormPayload()));
  $('#pronSearchInput').addEventListener('input', renderPronRules);
  $('#pronDictBtn').addEventListener('click', () => {
    $('#pronMask').classList.remove('hidden');
    $('#pronModal').classList.remove('hidden');
    loadPronRules();
  });
  const closePron = () => {
    $('#pronMask').classList.add('hidden');
    $('#pronModal').classList.add('hidden');
  };
  $('#closePron').addEventListener('click', closePron);
  $('#pronMask').addEventListener('click', closePron);

  function downloadBlob(content, filename, type) {
    const url = URL.createObjectURL(new Blob([content], { type: type || 'text/plain' }));
    const a = document.createElement('a');
    a.href = url;
    a.setAttribute('download', filename);
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  $('#pronImportBtn').addEventListener('click', () => $('#pronImportFile').click());
  $('#pronImportFile').addEventListener('change', async () => {
    const file = $('#pronImportFile').files[0];
    if (!file) return;
    const form = new FormData();
    form.append('file', file);
    try {
      const data = await api('/api/pronunciation/import', { method: 'POST', body: form });
      await loadPronRules();
      toast(`已合并导入 ${data.imported} 条规则`);
    } catch (err) { toast(err.message, true); }
    $('#pronImportFile').value = '';
  });

  async function exportPron(fmt) {
    try {
      const res = await fetch(`/api/pronunciation/export?format=${fmt}`);
      if (!res.ok) throw new Error('导出失败');
      downloadBlob(await res.text(), `pronunciation_dict.${fmt}`, fmt === 'csv' ? 'text/csv' : 'application/json');
    } catch (err) { toast(err.message, true); }
  }
  $('#pronExportJsonBtn').addEventListener('click', () => exportPron('json'));
  $('#pronExportCsvBtn').addEventListener('click', () => exportPron('csv'));

  /* ---------------- BGM 曲库与后期 ---------------- */
  function collectBgmConfig() {
    return {
      enabled: $('#bgmEnabledToggle').checked,
      bgm_id: $('#bgmTrackSelect').value || '',
      volume: Number($('#bgmVolumeSlider').value) / 100,
      intro_ms: Math.round(Number($('#bgmIntroSlider').value) * 1000),
      outro_ms: Math.round(Number($('#bgmOutroSlider').value) * 1000),
      ducking: $('#bgmDuckingToggle').checked,
      loudnorm: $('#bgmLoudnormToggle').checked,
    };
  }

  function updateBgmLabels() {
    $('#bgmVolumeVal').textContent = $('#bgmVolumeSlider').value + '%';
    $('#bgmIntroVal').textContent = Number($('#bgmIntroSlider').value).toFixed(1) + 's';
    $('#bgmOutroVal').textContent = Number($('#bgmOutroSlider').value).toFixed(1) + 's';
  }
  ['bgmVolumeSlider', 'bgmIntroSlider', 'bgmOutroSlider'].forEach((id) => {
    $('#' + id).addEventListener('input', updateBgmLabels);
  });

  $('#bgmToggle').addEventListener('click', () => {
    const body = $('#bgmBody');
    const expanded = !body.classList.contains('hidden');
    body.classList.toggle('hidden', expanded);
    $('#bgmToggle').setAttribute('aria-expanded', String(!expanded));
  });

  async function loadBgmTracks() {
    try {
      const data = await api('/api/bgm');
      state.bgmTracks = data.tracks || [];
      const select = $('#bgmTrackSelect');
      const current = select.value;
      select.innerHTML = '<option value="">未选择曲目</option>' + state.bgmTracks.map((t) =>
        `<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}（${Math.round((t.duration_ms || 0) / 1000)}s）</option>`
      ).join('');
      if (state.bgmTracks.some((t) => t.id === current)) select.value = current;
    } catch (err) { toast('BGM 曲库加载失败：' + err.message, true); }
  }

  $('#bgmUploadBtn').addEventListener('click', () => $('#bgmFileInput').click());
  $('#bgmFileInput').addEventListener('change', async () => {
    const file = $('#bgmFileInput').files[0];
    if (!file) return;
    const form = new FormData();
    form.append('file', file);
    try {
      const data = await api('/api/bgm/upload', { method: 'POST', body: form });
      await loadBgmTracks();
      $('#bgmTrackSelect').value = data.track.id;
      $('#bgmEnabledToggle').checked = true;
      toast('BGM 已加入曲库');
    } catch (err) { toast(err.message, true); }
    $('#bgmFileInput').value = '';
  });

  $('#bgmPreviewBtn').addEventListener('click', async () => {
    const id = $('#bgmTrackSelect').value;
    if (!id) { toast('请先选择曲目', true); return; }
    try {
      const res = await fetch(`/api/bgm/${encodeURIComponent(id)}/audio`);
      if (!res.ok) throw new Error('试听失败');
      await playBlob(await res.blob());
    } catch (err) { toast(err.message, true); }
  });

  $('#bgmDeleteBtn').addEventListener('click', async () => {
    const id = $('#bgmTrackSelect').value;
    if (!id) { toast('请先选择曲目', true); return; }
    try {
      await api(`/api/bgm/${encodeURIComponent(id)}`, { method: 'DELETE' });
      await loadBgmTracks();
      toast('已从曲库删除');
    } catch (err) { toast(err.message, true); }
  });

  /* ---------------- 场景预设 ---------------- */
  async function loadPresets() {
    try {
      const data = await api('/api/presets');
      state.presets = data.presets || [];
      const select = $('#scenePresetSelect');
      const current = select.value;
      select.innerHTML = '<option value="">— 选择场景 —</option>' + state.presets.map((p) =>
        `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}${p.builtin ? '' : '（自定义）'}</option>`
      ).join('');
      if (state.presets.some((p) => p.id === current)) select.value = current;
    } catch (err) { toast('场景预设加载失败：' + err.message, true); }
  }

  $('#scenePresetSelect').addEventListener('change', () => {
    const preset = state.presets.find((p) => p.id === $('#scenePresetSelect').value);
    if (!preset) return;
    applySettings(preset.settings || {});
    toast('已应用预设：' + preset.name);
  });

  $('#savePresetBtn').addEventListener('click', async () => {
    const suggested = $('#scenePresetSelect').selectedOptions[0]?.textContent || '';
    const name = window.prompt('给这套参数起个名字：', suggested.replace('（自定义）', '') + ' 副本');
    if (!name) return;
    try {
      await api('/api/presets', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, description: '用户自定义场景预设', settings: currentSettings() }),
      });
      await loadPresets();
      toast('预设已保存');
    } catch (err) { toast(err.message, true); }
  });

  /* ---------------- .d2a 工程文件与自动草稿 ---------------- */
  function buildProject() {
    return {
      schema_version: '2.1',
      app_version: '3.5.0',
      saved_at: new Date().toISOString(),
      filename: ($('#filenameInput').value || '').trim(),
      text: textArea.value,
      settings: currentSettings(),
    };
  }

  function saveProject() {
    const project = buildProject();
    const name = (project.filename || '未命名工程') + '.d2a';
    downloadBlob(JSON.stringify(project, null, 2), name, 'application/json;charset=utf-8');
    toast('工程已保存为 ' + name);
  }

  function openProjectPayload(payload) {
    if (!payload || typeof payload !== 'object' || typeof payload.text !== 'string') {
      throw new Error('不是有效的 .d2a 工程文件');
    }
    textArea.value = payload.text;
    const settings = payload.settings || {};
    if (payload.filename) $('#filenameInput').value = payload.filename;
    applySettings(settings);
    updateStats();
    updateSelectionButton();
    toast('工程已还原：' + (payload.filename || payload.text.slice(0, 12)));
  }

  $('#saveProjectBtn').addEventListener('click', saveProject);
  $('#openProjectBtn').addEventListener('click', () => $('#projectFileInput').click());
  $('#projectFileInput').addEventListener('change', () => {
    const file = $('#projectFileInput').files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      try { openProjectPayload(JSON.parse(String(reader.result))); }
      catch (err) { toast(err.message || '工程打开失败', true); }
    };
    reader.readAsText(file, 'utf-8');
    $('#projectFileInput').value = '';
  });

  function saveDraft() {
    try {
      const payload = buildProject();
      if (!payload.text.trim()) return;
      localStorage.setItem(DRAFT_KEY, JSON.stringify(payload));
    } catch (err) { /* localStorage 不可用时静默降级 */ }
  }

  function restoreDraft() {
    try {
      const raw = localStorage.getItem(DRAFT_KEY);
      if (!raw) return;
      const payload = JSON.parse(raw);
      if (typeof payload.text !== 'string' || !payload.text.trim()) return;
      openProjectPayload(payload);
      $('#draftTime').textContent = payload.saved_at || '';
      $('#draftBar').classList.remove('hidden');
    } catch (err) { /* 损坏草稿直接忽略，不阻断启动 */ }
  }

  $('#clearDraftBtn').addEventListener('click', () => {
    localStorage.removeItem(DRAFT_KEY);
    $('#draftBar').classList.add('hidden');
    toast('草稿已清空');
  });

  /* ---------------- 检查更新 ---------------- */
  $('#checkUpdateBtn').addEventListener('click', async () => {
    const box = $('#updateResult');
    box.classList.remove('hidden');
    box.classList.remove('error');
    box.textContent = '正在检查 GitHub Releases…';
    $('#checkUpdateBtn').disabled = true;
    try {
      const data = await api('/api/desktop/check-update');
      if (data.status !== 'ok') {
        box.textContent = data.message || '暂时无法检查更新，请稍后重试。';
        return;
      }
      const version = data.latest_version || '未知';
      const assetLinks = (data.assets || []).slice(0, 3).map((a) =>
        `<li><a href="${escapeHtml(a.download_url)}" target="_blank" rel="noopener">${escapeHtml(a.name)}</a></li>`
      ).join('');
      box.innerHTML = `<p><b>${escapeHtml(data.message || '')}</b> <span class="muted">${escapeHtml(version)}</span></p>` +
        (data.has_update && data.summary ? `<p class="update-summary">${escapeHtml(data.summary.slice(0, 500))}</p>` : '') +
        `<p><a href="${escapeHtml(data.html_url)}" target="_blank" rel="noopener">前往 GitHub Releases →</a>` +
        ` &nbsp; <a href="https://www.workbuddy.cn" target="_blank" rel="noopener">访问官网 →</a></p>` +
        (assetLinks ? `<ul class="update-assets">${assetLinks}</ul>` : '');
    } catch (err) {
      box.textContent = '检查更新失败：' + err.message;
    } finally {
      $('#checkUpdateBtn').disabled = false;
    }
  });

  /* ---------------- 初始化 ---------------- */
  /* ============================================================
     V2.3：AI 智能改写 / PPT 讲解视频 / M4B 有声书
     ============================================================ */
  let aiAbortController = null;

  function openAiWorkbench() {
    if (aiAbortController) aiAbortController.abort();
    const modal = $('#aiModal');
    $('#aiMask').classList.remove('hidden');
    modal.classList.remove('hidden');
    const source = (textArea.value || '').trim();
    $('#aiOriginal').textContent = source || '（编辑区当前为空，可先输入或导入文档）';
    $('#aiOriginalCount').textContent = `${source.replace(/\s/g, '').length} 字`;
    $('#aiResult').textContent = '';
    state.aiResult = '';
    $('#aiDiffView').classList.add('hidden');
    $('#aiFidelityHint').classList.add('hidden');
    $('#aiStartBtn').classList.remove('hidden');
    $('#aiApplyBtn').classList.add('hidden');
    $('#aiRegenBtn').disabled = true;
    $('#aiPreviewBtn').disabled = true;
    $('#aiStatus').textContent = '等待生成';
    buildAiVoiceSelects();
    setAiMode(state.aiMode);
    loadAiSettings();
  }

  function closeAiWorkbench() {
    if (aiAbortController) aiAbortController.abort();
    aiAbortController = null;
    state.aiBusy = false;
    $('#aiMask').classList.add('hidden');
    $('#aiModal').classList.add('hidden');
  }

  function buildAiVoiceSelects() {
    const options = (state.voices || []).map((v) =>
      `<option value="${escapeHtml(v.name)}">${escapeHtml(v.name)} · ${escapeHtml(v.gender_label || '')}</option>`
    ).join('');
    ['#aiHostA', '#aiHostB'].forEach((sel) => {
      const el = $(sel);
      if (el && !el.dataset.ready) {
        el.innerHTML = options || '<option value="云健">云健</option><option value="晓晓">晓晓</option>';
        el.dataset.ready = '1';
      }
    });
    if ($('#aiHostA')) $('#aiHostA').value = '云健';
    if ($('#aiHostB')) $('#aiHostB').value = '晓晓';
  }

  async function loadAiSettings() {
    try {
      const data = await api('/api/ai/settings');
      state.aiSettings = data;
      $('#aiProviderSelect').innerHTML = (data.presets || [])
        .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`)
        .join('');
      $('#aiProviderSelect').value = data.provider || 'deepseek';
      $('#aiBaseUrlInput').value = data.base_url || '';
      $('#aiModelInput').value = data.model || '';
      $('#aiApiKeyInput').value = data.api_key_masked || '';
      $('#aiSettingsSummary').textContent = data.has_api_key ? '已保存密钥' : '未配置密钥';
      $('#aiConfigDot').classList.toggle('configured', !!data.has_api_key);
      $('#aiConfigDot').title = data.has_api_key ? '模型接口已配置' : '尚未配置模型接口';
    } catch (err) {
      $('#aiSettingsSummary').textContent = '读取失败';
    }
  }

  async function saveAiSettings() {
    try {
      const data = await api('/api/ai/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          provider: $('#aiProviderSelect').value,
          base_url: $('#aiBaseUrlInput').value.trim(),
          model: $('#aiModelInput').value.trim(),
          api_key: $('#aiApiKeyInput').value.trim(),
          temperature: 0.7,
        }),
      });
      state.aiSettings = data;
      $('#aiApiKeyInput').value = data.api_key_masked || '';
      $('#aiSettingsSummary').textContent = data.has_api_key ? '已保存密钥' : '未配置密钥';
      $('#aiConfigDot').classList.toggle('configured', !!data.has_api_key);
      toast('模型接口设置已保存');
    } catch (err) {
      toast(err.message || '保存失败', true);
    }
  }

  async function testAiSettings() {
    $('#aiTestResult').textContent = '正在测试…';
    try {
      const data = await api('/api/ai/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      $('#aiTestResult').textContent = `连接成功 · ${data.latency_ms}ms · ${data.reply || 'OK'}`;
    } catch (err) {
      $('#aiTestResult').textContent = '连接失败：' + (err.message || '未知错误');
    }
  }

  function setAiMode(mode) {
    state.aiMode = mode;
    document.querySelectorAll('[data-ai-mode]').forEach((el) => {
      el.classList.toggle('active', el.dataset.aiMode === mode);
    });
    $('#aiPodcastOptions').classList.toggle('hidden', mode !== 'dual_podcast');
    $('#aiSummaryOptions').classList.toggle('hidden', mode !== 'summary_audio');
    updateAiBudget();
  }

  function updateAiBudget() {
    const minutes = Number($('#aiMinutes').value || 3);
    $('#aiBudgetHint').textContent = `约 ${minutes * 260} 字`;
  }

  function aiPayload() {
    const options = {};
    if (state.aiMode === 'dual_podcast') {
      options.host_a = $('#aiHostA').value || '云健';
      options.host_b = $('#aiHostB').value || '晓晓';
    }
    if (state.aiMode === 'summary_audio') {
      options.target_minutes = Number($('#aiMinutes').value || 3);
    }
    return { text: textArea.value || '', mode: state.aiMode, options, stream: true };
  }

  function highlightAiTags(text) {
    const safe = escapeHtml(text || '');
    const tagRe = new RegExp(
      '(' + NO_PAUSE_TOKEN_RE.source +
      '|\\[(?:停顿|pause|break|silence)[^\\]]*\\]' +
      '|\\[(?:声音|语气|语速|音量|音高)[^\\]]*\\]' +
      '|\\[\\/?(?:强调|轻声)\\]' +
      '|\\[恢复默认\\]' +
      '|&lt;\\s*(?:break|pause)\\b[^&]*?\\/?\\s*&gt;)',
      'gi'
    );
    const noPauseRe = new RegExp(NO_PAUSE_WORDS_JS, 'i');
    return safe.replace(tagRe, (tag) => {
      let cls = 'ai-tag-tone';
      if (noPauseRe.test(tag) || /(?:停顿|pause|break)\s*[:：=]?\s*0(?:\.0+)?\s*(?:秒钟|秒|ms|毫秒|s)?\b/i.test(tag)) {
        cls = 'ai-tag-nopause';
      } else if (/停顿|pause|break|silence/i.test(tag)) cls = 'ai-tag-pause';
      else if (/声音|voice/i.test(tag)) cls = 'ai-tag-voice';
      else if (/强调|轻声/i.test(tag)) cls = 'ai-tag-emphasis';
      return `<span class="${cls}">${tag}</span>`;
    });
  }

  function renderAiResult(text) {
    $('#aiResult').innerHTML = highlightAiTags(text) || '<span class="hint-inline">生成中…</span>';
    const pane = $('#aiResult');
    pane.scrollTop = pane.scrollHeight;
  }

  async function startAiRewrite() {
    if (state.aiBusy) return;
    if (!(textArea.value || '').trim()) {
      toast('编辑区为空，请先输入或导入文档', true);
      return;
    }
    state.aiBusy = true;
    aiAbortController = new AbortController();
    $('#aiStartBtn').disabled = true;
    $('#aiRegenBtn').disabled = true;
    $('#aiPreviewBtn').disabled = true;
    $('#aiApplyBtn').classList.add('hidden');
    $('#aiDiffView').classList.add('hidden');
    $('#aiResult').classList.remove('hidden');
    $('#aiStatus').textContent = '正在连接模型…';
    state.aiResult = '';
    renderAiResult('');

    try {
      const response = await fetch('/api/ai/rewrite', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(aiPayload()),
        signal: aiAbortController.signal,
      });
      if (!response.ok) {
        const detail = await response.text();
        let message = detail;
        try { message = JSON.parse(detail).detail || detail; } catch (e) { /* 保留原文 */ }
        throw new Error(message);
      }
      if (!response.body) throw new Error('当前浏览器不支持流式读取');
      const reader = response.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buffer = '';
      let done = false;
      while (!done && !aiAbortController.signal.aborted) {
        const chunk = await reader.read();
        done = chunk.done;
        if (done) break;
        buffer = (buffer + decoder.decode(chunk.value, { stream: true })).replace(/\r/g, '');
        let cut = buffer.indexOf('\n\n');
        while (cut >= 0) {
          const frame = buffer.slice(0, cut);
          buffer = buffer.slice(cut + 2);
          cut = buffer.indexOf('\n\n');
          for (const line of frame.split('\n')) {
            if (!line.startsWith('data:')) continue;
            let event = null;
            try { event = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }
            if (!event) continue;
            if (event.event === 'delta') {
              state.aiResult += event.text || '';
              renderAiResult(state.aiResult);
              $('#aiStatus').textContent = '流式生成中…';
            } else if (event.event === 'done') {
              state.aiResult = event.text || state.aiResult;
              renderAiResult(state.aiResult);
              $('#aiDiffOriginal').innerHTML = highlightAiTags(event.original || textArea.value || '');
              $('#aiDiffResult').innerHTML = highlightAiTags(state.aiResult);
              $('#aiDiffView').classList.remove('hidden');
              $('#aiResult').classList.add('hidden');
              if (event.fidelity_ok === false) {
                $('#aiFidelityHint').textContent = '⚠ 本次输出未能通过原文保真校验，请检查是否有文字被模型改写。';
                $('#aiFidelityHint').classList.remove('hidden');
              } else if (event.fidelity_ok === true) {
                $('#aiFidelityHint').textContent = '✅ 原文保真校验通过：仅插入了控制标签，有效文字一字未改。';
                $('#aiFidelityHint').classList.remove('hidden');
              }
              $('#aiStatus').textContent = `完成 · 分 ${event.chunks || 1} 段 · ${event.elapsed_ms || 0}ms`;
              $('#aiApplyBtn').classList.remove('hidden');
              $('#aiPreviewBtn').disabled = false;
            } else if (event.event === 'error') {
              throw new Error(event.detail || '改写失败');
            }
          }
        }
      }
      toast('AI 改写完成');
    } catch (err) {
      if (err.name !== 'AbortError') {
        $('#aiStatus').textContent = '失败：' + (err.message || '未知错误');
        toast(err.message || '改写失败', true);
      }
    } finally {
      state.aiBusy = false;
      $('#aiStartBtn').disabled = false;
      $('#aiRegenBtn').disabled = !state.aiResult;
    }
  }

  async function previewAiResult() {
    const first = (state.aiResult || '').slice(0, 100);
    if (!first.trim()) return;
    const full = state.aiResult;
    const start = 0;
    const form = new FormData();
    form.append('full_text', full);
    form.append('selection_start', String(start));
    form.append('selection_end', String(Math.min(full.length, 100)));
    form.append('voice_id', state.selectedVoice);
    form.append('rate', String(state.rate));
    try {
      const res = await fetch('/api/preview-selection', { method: 'POST', body: form });
      if (!res.ok) throw new Error((await res.json()).detail || '试听失败');
      const blob = await res.blob();
      playBlob(blob);
    } catch (err) {
      toast(err.message || '试听失败', true);
    }
  }

  function applyAiResult() {
    if (!state.aiResult) return;
    textArea.value = state.aiResult;
    updateStats();
    updateM4bOptions();
    saveDraft();
    closeAiWorkbench();
    toast('改写稿已应用到编辑区');
  }

  /* ---------------- V2.3：PPT 视频联动 ---------------- */
  function resetVideoSession() {
    state.pptxSessionId = '';
    state.pptxFile = null;
    state.slideImageFiles = [];
    state.pptxSessionId = '';
    state.pptxSlides = [];
    state.slideOverrides = {};
    $('#slideScriptsPanel')?.classList.add('hidden');
    state.videoMode = 'audio';
    $('#videoModeSwitch').classList.add('hidden');
    $('#videoConfig').classList.add('hidden');
    $('#exportAudioMode').classList.add('active');
    $('#exportVideoMode').classList.remove('active');
    setBusy(false);
  }

  async function stagePptxForVideo(file) {
    state.pptxFile = file;
    const form = new FormData();
    form.append('file', file);
    form.append('pptx_mode', state.pptxMode);
    state.slideImageFiles.forEach((img) => form.append('images', img));
    const data = await api('/api/video/upload-pptx', { method: 'POST', body: form });
    state.pptxSessionId = data.pptx_session_id;
    state.pptxSlides = Array.isArray(data.slides) ? data.slides : [];
    state.slideOverrides = {};
    renderSlideScripts();
    $('#videoModeSwitch').classList.remove('hidden');
    renderVideoCapabilities(data.capabilities || {});
    $('#fileMeta').textContent += ` · ${data.slide_count} 页幻灯片，可导出讲解视频`;
  }

  function renderSlideScripts() {
    const panel = $('#slideScriptsPanel');
    const list = $('#slideScriptsList');
    const count = $('#slideScriptsCount');
    if (!panel || !list) return;
    const slides = state.pptxSlides || [];
    if (!slides.length) {
      panel.classList.add('hidden');
      return;
    }
    panel.classList.remove('hidden');
    if (count) count.textContent = `${slides.length} 页`;
    list.innerHTML = '';
    slides.forEach((s, idx) => {
      const pageNo = String(s.index || idx + 1);
      const wrap = document.createElement('div');
      wrap.className = 'slide-script-item';
      wrap.innerHTML = `
        <div class="slide-script-label">第 ${escapeHtml(pageNo)} 页 · ${escapeHtml(s.title || '无标题')}</div>
        <textarea class="slide-script-input" data-slide="${escapeHtml(pageNo)}" placeholder="该页无讲稿（将按空页时长停留）">${escapeHtml(state.slideOverrides[pageNo] !== undefined ? state.slideOverrides[pageNo] : (s.script || ''))}</textarea>`;
      wrap.querySelector('textarea').addEventListener('input', (ev) => {
        state.slideOverrides[pageNo] = ev.target.value;
      });
      list.appendChild(wrap);
    });
  }

  function renderVideoCapabilities(cap) {
    const names = [];
    if (cap.powerpoint) names.push('PowerPoint/WPS');
    if (cap.libreoffice) names.push('LibreOffice');
    if (cap.pillow_card) names.push('内置演示卡片');
    if (cap.custom_images) names.push('自定义图片');
    $('#videoCapabilityHint').textContent =
      `可用画面渲染：${names.join(' / ') || '未知'}；当前优先 ${cap.preferred || '自动'}。未安装 Office 时仍可用内置卡片出片。`;
  }

  async function loadVideoCapabilities() {
    try { renderVideoCapabilities(await api('/api/video/capabilities')); } catch (err) { /* 静默降级 */ }
  }

  function setVideoMode(mode) {
    state.videoMode = mode;
    const isVideo = mode === 'video';
    $('#exportAudioMode').classList.toggle('active', !isVideo);
    $('#exportVideoMode').classList.toggle('active', isVideo);
    $('#videoConfig').classList.toggle('hidden', !isVideo);
    $('#m4bOptions').classList.toggle('hidden', isVideo || $('#exportFormatSelect').value !== 'm4b');
    setBusy(false);
  }

  async function startVideoGenerate() {
    if (!state.pptxSessionId) {
      toast('请先导入 .pptx 文件', true);
      return;
    }
    const options = {
      resolution: $('#videoResolution').value,
      transition: $('#videoTransition').value,
      subtitle_mode: $('#videoSubtitleMode').value,
      subtitle_style: $('#videoSubtitleStyle')?.value || 'classic',
      slide_pause_ms: Number($('#videoSlidePause').value || 1000),
      pptx_mode: state.pptxMode,
    };
    const payload = {
      pptx_session_id: state.pptxSessionId,
      options,
      voice_id: state.selectedVoice,
      rate: state.rate,
      auto_pause: $('#autoPauseToggle').checked,
      pause_profile: state.fineDirty ? state.finePause : null,
      filename: ($('#filenameInput').value || '').trim(),
      source_name: state.lastFileBase,
      bgm: collectBgmConfig(),
      loudnorm: $('#bgmLoudnormToggle').checked,
      use_pronunciation_dict: $('#pronEnabledToggle')?.checked !== false,
      slide_overrides: state.slideOverrides || {},
    };
    try {
      const data = await api('/api/video/synthesize-pptx', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      state.taskId = data.task_id;
      setBusy(true);
      setProgress(0, '正在提交视频任务…');
      $('#playerArea').classList.add('hidden');
      pollTask(data.task_id);
    } catch (err) {
      toast(err.message || '提交视频任务失败', true);
    }
  }

  function onVideoComplete(result) {
    state.currentFilename = result.video_filename;
    $('#player').classList.add('hidden');
    const player = $('#videoPlayer');
    player.classList.remove('hidden');
    player.src = `${result.video_url}?t=${Date.now()}`;
    player.load();
    $('#playerArea').classList.remove('hidden');
    document.body.classList.add('has-result-dock');
    const openVideoBtn = $('#openVideoStudioBtn');
    if (openVideoBtn) openVideoBtn.classList.remove('hidden');
    const downloadBtn = $('#downloadBtn');
    const url = `${result.video_url}?download=1`;
    downloadBtn.href = url;
    downloadBtn.setAttribute('download', result.video_filename);
    downloadBtn.dataset.saveUrl = url;
    downloadBtn.dataset.saveName = result.video_filename;
    downloadBtn.lastChild.textContent = ' 下载 MP4';
    const srtBtn = $('#srtDownloadBtn');
    if (result.srt_url && result.srt_filename) {
      srtBtn.classList.remove('hidden');
      const srtDlUrl = `${result.srt_url}?download=1`;
      srtBtn.href = srtDlUrl;
      srtBtn.setAttribute('download', result.srt_filename);
      srtBtn.dataset.saveUrl = srtDlUrl;
      srtBtn.dataset.saveName = result.srt_filename;
    } else {
      srtBtn.classList.add('hidden');
    }
    const locateBtn = $('#locateBtn');
    locateBtn.classList.toggle('hidden', !Desktop.canOpenFolder);
    locateBtn.onclick = () => Desktop.revealFile('video', result.video_filename);
    $('#playerMeta').textContent =
      `${result.title} · ${result.slide_count} 页 · ${result.render_engine || '自动渲染'} · 时长 ${result.duration_label}`;
    setupSubtitles(result);
    setupChapters({ chapters: [] });
    stopPlayer();
    setProgress(100, '视频已生成');
    toast('讲解视频已生成');
  }

  function updateM4bOptions() {
    const isM4b = $('#exportFormatSelect').value === 'm4b';
    $('#m4bOptions').classList.toggle('hidden', !isM4b || state.videoMode === 'video');
    if (!isM4b) return;
    const text = textArea.value || '';
    const chapters = (text.match(/^第[一二三四五六七八九十百千0-9]+[章节篇部讲节]/gm) || []).length;
    $('#m4bChapterHint').textContent = chapters > 1
      ? `已识别 ${chapters} 个章节书签${state.coverDataUrl ? ' · 已上传自定义封面' : ' · 使用内置封面'}`
      : `未识别到多个一级标题，将生成 1 个整章书签${state.coverDataUrl ? ' · 已上传自定义封面' : ' · 使用内置封面'}`;
  }

  function init() {
    applyPresetToFine('standard');
    updatePresetHint();
    buildToneMenu();
    checkHealth();
    loadVoices();
    loadHistory();
    updateStats();
    updateExportExt();
    updateBgmLabels();
    loadPronRules();
    loadBgmTracks();
    loadPresets();
    updateSelectionButton();
    restoreDraft();
    state.draftTimer = setInterval(saveDraft, 3000);
    initDesktop();
    initV23();
    initV24();
    initV25();
    initV32();
    initV33();
    initV34();
    initV35();
  }

  /* ============================================================
     V2.4：可视化指令高亮 / 字幕在线微调 / 历史记录搜索筛选
     ============================================================ */
  const HIGHLIGHT_STORAGE_KEY = 'doc2audio_tag_highlight_v24';
  const HIGHLIGHT_MAX_LEN = 50000;
  const HIGHLIGHT_TAG_RE = new RegExp(
    [
      '(<\\s*(?:break|pause)\\b[^<>]*?\\/?\\s*>)',
      '(\\[\\s*(?:\\/\\s*)?(?:不停顿|无缝|不换气|nopause|no[\\s_\\-]*pause|no[\\s_\\-]*break|连读|flow)\\s*\\])',
      '([［【（(]\\s*(?:\\/\\s*)?(?:不停顿|无缝|不换气|nopause|no[\\s_\\-]*pause|no[\\s_\\-]*break|连读|flow)\\s*[］】）)])',
      '([\\[［【（(]\\s*(?:(?:short|long|短|长)[_\\-\\s]*)?(?:停顿|pause|break|silence)[^\\]］】）)]*[\\]］】）)])',
      // 指令标签与后端 DIRECTIVE_RE 一致：仅允许 [] / ［］ / 【】，排除普通正文圆括号（）
      '([\\[［【]\\s*(?:声音|音色|角色|voice|speaker|女声|男声|默认声音|默认角色|恢复声音|恢复默认|重置全部|全部重置|reset|clear|\\/?\\s*role)[^\\]］】]*[\\]］】])',
      '([\\[［【]\\s*(?:\\/\\s*)?(?:强调|重读|emphasis|strong)\\s*[\\]］】])',
      '([\\[［【]\\s*(?:\\/\\s*)?(?:语速|音量|音高|语气|情绪|风格|轻柔|rate|volume|pitch|style|tone|prosody)[^\\]］】]*[\\]］】])',
    ].join('|'),
    'gi'
  );

  function isZeroPauseToken(token) {
    const raw = String(token || '');
    const m = /(?:time\s*[=:]\s*["']?|[:：=\s])(\d+(?:\.\d+)?)\s*(?:毫秒|ms|秒钟|seconds|second|secs|sec|s|秒)?\s*(?:["']|\/?>|[\]］】）)])/i.exec(raw);
    if (!m) return false;
    return parseFloat(m[1]) === 0;
  }

  function renderHighlightedHtml(rawText) {
    let html = '';
    let lastIndex = 0;
    const re = new RegExp(HIGHLIGHT_TAG_RE.source, 'gi');
    let m;
    while ((m = re.exec(rawText)) !== null) {
      if (m.index > lastIndex) {
        html += escapeHtml(rawText.slice(lastIndex, m.index));
      }
      const token = m[0];
      let cls = 'hl-pause';
      if (m[2] || m[3]) cls = 'hl-nopause';
      else if (m[1] || m[4]) cls = isZeroPauseToken(token) ? 'hl-nopause' : 'hl-pause';
      else if (m[5]) cls = 'hl-voice';
      else if (m[6]) cls = 'hl-emphasis';
      else if (m[7]) cls = 'hl-tone';
      html += `<span class="hl ${cls}">${escapeHtml(token)}</span>`;
      lastIndex = re.lastIndex;
    }
    if (lastIndex < rawText.length) {
      html += escapeHtml(rawText.slice(lastIndex));
    }
    // 末尾换行哨兵：避免最后一行回车时高度错位
    if (rawText.endsWith('\n')) html += '\n';
    return html;
  }

  function syncBackdropGeometry() {
    const backdrop = $('#editorBackdrop');
    if (!backdrop || !textArea) return;
    backdrop.style.height = `${textArea.offsetHeight}px`;
    // 同步去除原生垂直滚动条宽度，防止长文换行错位
    backdrop.style.width = `${Math.max(0, textArea.clientWidth + 2)}px`;
  }

  function refreshEditorHighlight() {
    const backdrop = $('#editorBackdrop');
    if (!backdrop || !textArea) return;
    const raw = textArea.value || '';
    const active = state.highlightEnabled && raw.length <= HIGHLIGHT_MAX_LEN;
    backdrop.classList.toggle('hidden', !active);
    textArea.classList.toggle('has-highlight', active);
    if (!active) return;
    backdrop.innerHTML = renderHighlightedHtml(raw);
    backdrop.scrollTop = textArea.scrollTop;
    backdrop.scrollLeft = textArea.scrollLeft;
    syncBackdropGeometry();
  }

  function initEditorHighlight() {
    const toggle = $('#highlightToggle');
    const backdrop = $('#editorBackdrop');
    if (!toggle || !backdrop || !textArea) return;
    try {
      const saved = localStorage.getItem(HIGHLIGHT_STORAGE_KEY);
      if (saved === '0') state.highlightEnabled = false;
    } catch (_) { /* ignore storage errors */ }
    toggle.checked = state.highlightEnabled;
    toggle.addEventListener('change', () => {
      state.highlightEnabled = toggle.checked;
      try {
        localStorage.setItem(HIGHLIGHT_STORAGE_KEY, state.highlightEnabled ? '1' : '0');
      } catch (_) { /* ignore storage errors */ }
      refreshEditorHighlight();
    });
    textArea.addEventListener('input', () => {
      clearTimeout(state.highlightTimer);
      state.highlightTimer = setTimeout(() => {
        refreshEditorHighlight();
        updateTagDiagnostics();
      }, 55);
    });
    textArea.addEventListener('scroll', () => {
      backdrop.scrollTop = textArea.scrollTop;
      backdrop.scrollLeft = textArea.scrollLeft;
    });
    if (typeof ResizeObserver !== 'undefined') {
      const ro = new ResizeObserver(() => {
        if (state.highlightEnabled) {
          syncBackdropGeometry();
        }
      });
      ro.observe(textArea);
    }
    refreshEditorHighlight();
  }

  function formatSubClock(ms) {
    const total = Math.max(0, Math.round(ms || 0));
    const m = Math.floor(total / 60000);
    const s = Math.floor((total % 60000) / 1000);
    const cs = Math.floor((total % 1000) / 100);
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}.${cs}`;
  }

  function cloneSubtitleLines(lines) {
    return (lines || []).map((l) => ({ start: l.start, end: l.end, text: l.text }));
  }

  function updateSubtitleUndoButtons() {
    const undoBtn = $('#subtitleUndoBtn');
    const redoBtn = $('#subtitleRedoBtn');
    if (undoBtn) undoBtn.disabled = !(state.subtitleUndoStack && state.subtitleUndoStack.length);
    if (redoBtn) redoBtn.disabled = !(state.subtitleRedoStack && state.subtitleRedoStack.length);
  }

  function pushSubtitleUndo() {
    state.subtitleUndoStack = state.subtitleUndoStack || [];
    state.subtitleUndoStack.push(cloneSubtitleLines(state.subtitleLines));
    if (state.subtitleUndoStack.length > 30) state.subtitleUndoStack.shift();
    state.subtitleRedoStack = [];
    updateSubtitleUndoButtons();
  }

  function renderSubtitleEditor() {
    const list = $('#subtitleEditorList');
    const meta = $('#subtitleEditorMeta');
    if (!list) return;
    const lines = state.subtitleLines || [];
    if (meta) meta.textContent = `共 ${lines.length} 条 · 点击时间戳跳转试听`;
    updateSubtitleUndoButtons();
    if (!lines.length) {
      list.innerHTML = '<div class="empty-state" style="padding:18px 8px;">暂无可编辑的字幕行</div>';
      return;
    }
    list.innerHTML = '';
    lines.forEach((line, idx) => {
      const row = document.createElement('div');
      row.className = 'sub-row' + (idx === state.activeSubtitleIndex ? ' active' : '');
      row.innerHTML = `
        <button class="sub-nudge" data-op="nudge-minus" type="button" title="提前 0.1 秒">-0.1</button>
        <button class="sub-time" type="button" title="跳转到此处播放">${formatSubClock(line.start)}</button>
        <button class="sub-nudge" data-op="nudge-plus" type="button" title="延后 0.1 秒">+0.1</button>
        <input class="sub-text" type="text" value="${escapeHtml(line.text)}" aria-label="第 ${idx + 1} 行字幕" />
        <span class="sub-ops">
          <button class="sub-op" data-op="split" type="button" title="拆分成两行">✂</button>
          <button class="sub-op" data-op="merge" type="button" title="并入下一行"${idx === lines.length - 1 ? ' disabled' : ''}>⇣</button>
          <button class="sub-op danger" data-op="del" type="button" title="删除该行">✕</button>
        </span>`;
      row.querySelector('[data-op="nudge-minus"]').addEventListener('click', () => {
        pushSubtitleUndo();
        const delta = -100;
        const start = Math.max(0, Math.round((line.start || 0) + delta));
        const end = Math.max(start + 100, Math.round((line.end || start + 100) + delta));
        state.subtitleLines[idx].start = start;
        state.subtitleLines[idx].end = end;
        renderSubtitleEditor();
      });
      row.querySelector('[data-op="nudge-plus"]').addEventListener('click', () => {
        pushSubtitleUndo();
        const delta = 100;
        const start = Math.max(0, Math.round((line.start || 0) + delta));
        const end = Math.max(start + 100, Math.round((line.end || start + 100) + delta));
        state.subtitleLines[idx].start = start;
        state.subtitleLines[idx].end = end;
        renderSubtitleEditor();
      });
      row.querySelector('.sub-time').addEventListener('click', () => {
        const media = getActiveMediaPlayer();
        if (media) {
          media.currentTime = Math.max(0, (line.start || 0) / 1000);
          media.play().catch(() => {});
        }
      });
      row.querySelector('.sub-text').addEventListener('change', () => {
        pushSubtitleUndo();
      });
      row.querySelector('.sub-text').addEventListener('input', (ev) => {
        state.subtitleLines[idx].text = ev.target.value;
      });
      row.querySelector('[data-op="split"]').addEventListener('click', () => {
        const txt = String(line.text || '').trim();
        if (txt.length < 2) return;
        pushSubtitleUndo();
        const mid = Math.floor(txt.length / 2);
        const start = Math.max(0, Math.round(line.start || 0));
        const end = Math.max(start + 2, Math.round(line.end || start + 2));
        const midMs = Math.min(end - 1, Math.max(start + 1, Math.round((start + end) / 2)));
        const left = { start, end: midMs, text: txt.slice(0, mid).trim() };
        const right = { start: midMs, end, text: txt.slice(mid).trim() };
        state.subtitleLines.splice(idx, 1, left, right);
        renderSubtitleEditor();
      });
      row.querySelector('[data-op="merge"]').addEventListener('click', () => {
        if (idx >= state.subtitleLines.length - 1) return;
        pushSubtitleUndo();
        const next = state.subtitleLines[idx + 1];
        state.subtitleLines.splice(idx, 2, {
          start: line.start,
          end: Math.max(line.end, next.end),
          text: `${line.text} ${next.text}`.trim(),
        });
        renderSubtitleEditor();
      });
      row.querySelector('[data-op="del"]').addEventListener('click', () => {
        if (state.subtitleLines.length <= 1) {
          toast('至少需要保留一条字幕', true);
          return;
        }
        pushSubtitleUndo();
        state.subtitleLines.splice(idx, 1);
        renderSubtitleEditor();
      });
      list.appendChild(row);
    });
  }

  async function saveSubtitleEdits() {
    if (!state.currentSubtitleFile) return;
    const payloadLines = (state.subtitleLines || [])
      .map((l) => ({
        start_ms: Math.max(0, Math.round(l.start || 0)),
        end_ms: Math.max(0, Math.round(l.end || (l.start || 0) + 100)),
        text: String(l.text || '').trim(),
      }))
      .filter((l) => l.text);
    if (!payloadLines.length) {
      toast('字幕不能为空', true);
      return;
    }
    try {
      const res = await api(`/api/subtitles/${encodeURIComponent(state.currentSubtitleFile)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lines: payloadLines }),
      });
      state.subtitleLines = (res.lines || []).map((l) => ({
        start: l.start_ms,
        end: l.end_ms,
        text: l.text,
      }));
      state.originalSubtitleLines = state.subtitleLines.map((l) => ({ ...l }));
      const preview = $('#subtitlePreview');
      if (preview) preview.dataset.text = '';
      renderSubtitleEditor();
      const synced = Object.keys(res.updated_files || {}).map((k) => k.toUpperCase()).join(' / ');
      toast(`已保存字幕并同步更新 ${synced || '当前文件'}`);
    } catch (err) {
      toast('保存字幕失败：' + err.message, true);
    }
  }

  function initSubtitleEditor() {
    const toggle = $('#subtitleEditToggle');
    const panel = $('#subtitleEditor');
    const saveBtn = $('#subtitleSaveBtn');
    const revertBtn = $('#subtitleRevertBtn');
    if (!toggle || !panel) return;
    toggle.addEventListener('click', async () => {
      if (!state.currentSubtitleFile) return;
      state.subtitleEditorOpen = true;
      panel.classList.remove('hidden');
      $('#subtitleStudioMask')?.classList.remove('hidden');
      $('#subtitleStudioModal')?.classList.remove('hidden');
      try {
        const data = await api(`/api/subtitles/${encodeURIComponent(state.currentSubtitleFile)}/lines`);
        state.subtitleLines = (data.lines || []).map((l) => ({
          start: l.start_ms,
          end: l.end_ms,
          text: l.text,
        }));
        state.originalSubtitleLines = state.subtitleLines.map((l) => ({ ...l }));
      } catch (_) {
        /* 回退使用已解析的 state.subtitleLines */
      }
      renderSubtitleEditor();
    });
    if (saveBtn) saveBtn.addEventListener('click', saveSubtitleEdits);
    if (revertBtn) {
      revertBtn.addEventListener('click', () => {
        state.subtitleLines = state.originalSubtitleLines.map((l) => ({ ...l }));
        renderSubtitleEditor();
        toast('已还原为上次保存的字幕');
      });
    }
  }

  function initHistoryTools() {
    const search = $('#historySearch');
    const filters = $('#historyFilters');
    if (search) {
      search.addEventListener('input', () => {
        clearTimeout(state.historySearchTimer);
        state.historySearchTimer = setTimeout(() => {
          state.historyQuery = search.value.trim();
          loadHistory();
        }, 200);
      });
    }
    if (filters) {
      filters.addEventListener('click', (ev) => {
        const btn = ev.target.closest('button[data-media-type]');
        if (!btn) return;
        const type = btn.dataset.mediaType || 'all';
        state.historyMediaType = type;
        $$('#historyFilters button').forEach((b) => b.classList.toggle('active', b === btn));
        loadHistory();
      });
    }
  }

  function initV24() {
    initEditorHighlight();
    initSubtitleEditor();
    initHistoryTools();
  }

  /* ============================================================
     V2.5：快捷标签栏 / 实时语法诊断 / 字幕精校工具条（偏移/替换/撤销）
     ============================================================ */
  function diagnoseControlTags(rawText) {
    const text = String(rawText || '');
    const issues = [];
    const pairs = [
      { name: '连读', open: /\[\s*连读\s*\]/g, close: /\[\s*\/\s*连读\s*\]/g },
      { name: '强调', open: /\[\s*强调\s*\]/g, close: /\[\s*\/\s*强调\s*\]/g },
    ];
    pairs.forEach(({ name, open, close }) => {
      const opens = [];
      let m;
      while ((m = open.exec(text)) !== null) opens.push(m.index);
      const closes = [];
      while ((m = close.exec(text)) !== null) closes.push(m.index);
      if (opens.length > closes.length) {
        issues.push({ pos: opens[opens.length - 1], message: `存在未闭合的 [${name}] 标签` });
      } else if (closes.length > opens.length) {
        issues.push({ pos: closes[0], message: `存在多余的 [/${name}] 标签` });
      }
    });
    return issues;
  }

  function updateTagDiagnostics() {
    const badge = $('#diagBadge');
    if (!badge || !textArea) return;
    const issues = diagnoseControlTags(textArea.value || '');
    state.lastDiagnostics = issues;
    if (!issues.length) {
      badge.classList.add('hidden');
      badge.textContent = '';
      return;
    }
    badge.classList.remove('hidden');
    badge.textContent = `⚠ ${issues.length} 处标签提示`;
    badge.title = issues.map((i) => i.message).join('；') + '（点击跳转定位）';
  }

  function initTagQuickbar() {
    const bar = $('#tagQuickbar');
    const badge = $('#diagBadge');
    if (bar && textArea) {
      bar.addEventListener('click', (ev) => {
        const btn = ev.target.closest('button');
        if (!btn) return;
        const start = textArea.selectionStart || 0;
        const end = textArea.selectionEnd || 0;
        const val = textArea.value || '';
        if (btn.dataset.insert) {
          const token = btn.dataset.insert;
          textArea.setRangeText(token, start, end, 'end');
          textArea.focus();
          textArea.dispatchEvent(new Event('input', { bubbles: true }));
        } else if (btn.dataset.wrapOpen && btn.dataset.wrapClose) {
          const selected = val.slice(start, end);
          const wrapped = `${btn.dataset.wrapOpen}${selected || '文本'}${btn.dataset.wrapClose}`;
          textArea.setRangeText(wrapped, start, end, 'end');
          textArea.focus();
          textArea.dispatchEvent(new Event('input', { bubbles: true }));
        }
      });
    }
    if (badge && textArea) {
      badge.addEventListener('click', () => {
        const first = (state.lastDiagnostics || [])[0];
        if (!first) return;
        textArea.focus();
        textArea.setSelectionRange(first.pos, first.pos);
        toast(first.message);
      });
    }
    updateTagDiagnostics();
  }

  function initSubtitleToolsV25() {
    const undoBtn = $('#subtitleUndoBtn');
    const redoBtn = $('#subtitleRedoBtn');
    const shiftBtn = $('#subShiftBtn');
    const shiftInput = $('#subShiftInput');
    const replaceBtn = $('#subReplaceBtn');
    const findInput = $('#subFindInput');
    const replaceInput = $('#subReplaceInput');

    if (undoBtn) {
      undoBtn.addEventListener('click', () => {
        if (!state.subtitleUndoStack || !state.subtitleUndoStack.length) return;
        state.subtitleRedoStack = state.subtitleRedoStack || [];
        state.subtitleRedoStack.push(cloneSubtitleLines(state.subtitleLines));
        state.subtitleLines = state.subtitleUndoStack.pop();
        renderSubtitleEditor();
      });
    }
    if (redoBtn) {
      redoBtn.addEventListener('click', () => {
        if (!state.subtitleRedoStack || !state.subtitleRedoStack.length) return;
        state.subtitleUndoStack = state.subtitleUndoStack || [];
        state.subtitleUndoStack.push(cloneSubtitleLines(state.subtitleLines));
        state.subtitleLines = state.subtitleRedoStack.pop();
        renderSubtitleEditor();
      });
    }
    if (shiftBtn && shiftInput) {
      shiftBtn.addEventListener('click', () => {
        const sec = parseFloat(shiftInput.value);
        if (!Number.isFinite(sec) || sec === 0) return;
        const deltaMs = Math.round(sec * 1000);
        pushSubtitleUndo();
        state.subtitleLines = (state.subtitleLines || []).map((l) => {
          const start = Math.max(0, Math.round((l.start || 0) + deltaMs));
          const dur = Math.max(100, Math.round((l.end || l.start + 100) - (l.start || 0)));
          return { start, end: start + dur, text: l.text };
        });
        renderSubtitleEditor();
        toast(`已整体偏移 ${sec > 0 ? '+' : ''}${sec}s`);
      });
    }
    if (replaceBtn && findInput && replaceInput) {
      replaceBtn.addEventListener('click', () => {
        const find = findInput.value;
        if (!find) return;
        const rep = replaceInput.value || '';
        let count = 0;
        const next = (state.subtitleLines || []).map((l) => {
          const txt = String(l.text || '');
          if (txt.includes(find)) {
            count += txt.split(find).length - 1;
            return { ...l, text: txt.split(find).join(rep) };
          }
          return l;
        });
        if (!count) {
          toast(`未找到「${find}」`);
          return;
        }
        pushSubtitleUndo();
        state.subtitleLines = next;
        renderSubtitleEditor();
        toast(`已替换 ${count} 处`);
      });
    }
  }

  function initV25() {
    initTagQuickbar();
    initSubtitleToolsV25();
    window.addEventListener('doc2audio:engine-changed', () => {
      checkHealth();
      loadVoices();
    });
  }

  function initV23() {
    // AI 工作台
    $('#aiRewriteBtn').addEventListener('click', openAiWorkbench);
    $('#closeAi').addEventListener('click', closeAiWorkbench);
    $('#aiMask').addEventListener('click', closeAiWorkbench);
    $('#aiSettingsToggle').addEventListener('click', () => {
      const body = $('#aiSettingsBody');
      body.classList.toggle('hidden');
      $('#aiSettingsToggle').setAttribute('aria-expanded', body.classList.contains('hidden') ? 'false' : 'true');
      if (!body.classList.contains('hidden')) loadAiSettings();
    });
    $('#aiProviderSelect').addEventListener('change', () => {
      const preset = (state.aiSettings?.presets || []).find((p) => p.id === $('#aiProviderSelect').value);
      if (preset) {
        $('#aiBaseUrlInput').value = preset.base_url || '';
        $('#aiModelInput').value = preset.model || '';
      }
    });
    $('#aiSaveBtn').addEventListener('click', saveAiSettings);
    $('#aiTestBtn').addEventListener('click', testAiSettings);
    $('#aiMinutes').addEventListener('change', updateAiBudget);
    document.querySelectorAll('[data-ai-mode]').forEach((el) => {
      el.addEventListener('click', () => setAiMode(el.dataset.aiMode));
    });
    $('#aiStartBtn').addEventListener('click', startAiRewrite);
    $('#aiRegenBtn').addEventListener('click', startAiRewrite);
    $('#aiPreviewBtn').addEventListener('click', previewAiResult);
    $('#aiApplyBtn').addEventListener('click', applyAiResult);
    $('#aiCancelBtn').addEventListener('click', closeAiWorkbench);

    // 视频导出
    $('#exportAudioMode').addEventListener('click', () => setVideoMode('audio'));
    $('#exportVideoMode').addEventListener('click', () => setVideoMode('video'));
    $('#slideImagesBtn').addEventListener('click', () => $('#slideImagesInput').click());
    $('#slideImagesInput').addEventListener('change', async (ev) => {
      state.slideImageFiles = Array.from(ev.target.files || []);
      $('#slideImagesHint').textContent = state.slideImageFiles.length
        ? `已选择 ${state.slideImageFiles.length} 张图片，下次导入 PPT 时按此顺序使用。`
        : '未上传时自动使用 PowerPoint / LibreOffice / 内置卡片渲染。';
      if (state.pptxFile) {
        try { await stagePptxForVideo(state.pptxFile); } catch (err) { toast(err.message || '图片上传失败', true); }
      }
    });

    // M4B 封面
    $('#m4bCoverBtn').addEventListener('click', () => $('#m4bCoverInput').click());
    $('#m4bCoverInput').addEventListener('change', (ev) => {
      const file = (ev.target.files || [])[0];
      if (!file) return;
      if (file.size > 10 * 1024 * 1024) {
        toast('封面图片请控制在 10MB 以内', true);
        return;
      }
      const reader = new FileReader();
      reader.onload = () => {
        state.coverDataUrl = String(reader.result || '');
        $('#m4bCoverName').textContent = '封面：' + file.name;
        updateM4bOptions();
      };
      reader.readAsDataURL(file);
    });

    loadVideoCapabilities();
  }

  /* ============================================================
     桌面版初始化：版本徽标 / 输出目录 / 关于弹窗
     ============================================================ */
  async function initDesktop() {
    try {
      const info = await api('/api/desktop/info');
      state.desktop = info;
      state.desktopReady = true;
      applyDesktopInfo(info);
    } catch (err) {
      // 老版本后端或纯静态托管：静默降级为网页模式
      $('#versionBadge').textContent = 'v3.5';
    }
    document.documentElement.classList.toggle('is-desktop-shell', Desktop.shell);
  }

  function applyDesktopInfo(info) {
    const isDesktop = !!info.frozen || Desktop.shell;
    const badge = $('#versionBadge');
    badge.textContent = isDesktop ? `v${info.app_version || '3.5'} 桌面版` : `v${info.app_version || '3.5'}`;
    badge.title = info.platform_label ? `${info.platform_label} 桌面版` : '网页版';

    const platformLabel = info.platform_label || info.platform || '未知平台';
    $('#aboutVersion').textContent = `v${info.app_version || info.version || '3.5.0'}`;
    $('#aboutRunMode').textContent = info.is_docker
      ? `${info.run_mode_label || 'Docker 容器部署'} · ${platformLabel}`
      : `${info.run_mode_label || info.run_mode || ''} · ${platformLabel}`;
    const platformEl = $('#aboutPlatform');
    if (platformEl) {
      platformEl.textContent = info.is_docker
        ? `${platformLabel} · Docker 容器模式`
        : `${platformLabel} · ${info.frozen ? '桌面版' : '源码/网页模式'}`;
      platformEl.title = `platform_id=${info.platform_id || info.platform || ''}`;
    }
    $('#aboutDataDir').textContent = info.data_dir || '—';
    $('#aboutDataDir').title = info.data_dir || '';
    $('#aboutOutputDir').textContent = info.output_dir || '—';
    $('#aboutOutputDir').title = info.output_dir || '';
    const ff = info.bundled_ffmpeg_exists
      ? '内置 ffmpeg（' + (info.bundled_ffmpeg || '') + '）'
      : `${info.ffmpeg_ok ? '可用' : '不可用'} · ${info.ffmpeg_source || ''}`;
    $('#aboutFfmpeg').textContent = ff;
    $('#aboutDoc').textContent = info.doc_supported
      ? `支持（${info.doc_engine || '未知引擎'}）`
      : '不支持（需另存为 .docx）';

    // 打开本地目录 / 定位文件：Docker 与远程访问时统一隐藏，避免误点
    const canOpen = Desktop.canOpenFolder;
    ['#openFolderBtn', '#aboutOpenLogs', '#aboutOpenData'].forEach((sel) => {
      const el = $(sel);
      if (el) el.classList.toggle('hidden', !canOpen);
    });
    const locateBtn = $('#locateBtn');
    if (locateBtn && !canOpen) locateBtn.classList.add('hidden');
    document.documentElement.classList.toggle('is-remote-deploy', !canOpen);
  }

  function openAbout() {
    $('#aboutMask').classList.remove('hidden');
    $('#aboutModal').classList.remove('hidden');
  }
  function closeAbout() {
    $('#aboutMask').classList.add('hidden');
    $('#aboutModal').classList.add('hidden');
  }

  $('#aboutBtn').addEventListener('click', openAbout);
  $('#closeAbout').addEventListener('click', closeAbout);
  $('#aboutMask').addEventListener('click', closeAbout);
  $('#openFolderBtn').addEventListener('click', () => Desktop.openFolder('outputs'));
  $('#aboutOpenLogs').addEventListener('click', () => Desktop.openFolder('logs'));
  $('#aboutOpenData').addEventListener('click', () => Desktop.openFolder('data'));

  // 桌面壳就绪后再刷新一次（pywebview 注入 api 的时机晚于首次 render）
  window.addEventListener('pywebviewready', () => {
    document.documentElement.classList.add('is-desktop-shell');
    initDesktop();
  });

  /* ============================================================
     V3.2.0：人性化工作站布局、双主题、三页签、悬浮气泡条、宽屏工作台与快捷键
     ============================================================ */
  const THEME_STORAGE_KEY = 'doc2audio_theme_v32';
  const V32_SAMPLES = {
    news: '欢迎收听今日科技早报。\n\n第一条消息：中文语音工坊全新 3.2 版本正式发布，带来更沉浸的写作画布与一键直达的音频生成体验。\n\n第二条消息：系统会自动识别标题、段落与列表，并插入自然舒适的呼吸停顿，让长文档听起来像真人播音一样流畅。',
    podcast: '[声音:晓晓] 大家好，欢迎来到今天的对谈节目！今天我们聊聊怎么把长文档做成高质量播客。\n[声音:云健] 没错，很多人以前最头疼的就是语音一顿一顿的，或者多角色切换太麻烦。\n[声音:晓晓] 现在只要写上角色标签，系统就会自动切换播音员，还在换人处留出柔和的呼吸间隙。',
    rhythm: '项目复盘核心结论[停顿 1秒]\n\n本次优化聚焦三个关键指标：[连读]首屏写作面积、核心操作路径、以及夜间护眼体验[/连读]。\n\n[语气:沉稳]最关键的一点是：[强调]所有高频功能一步直达，进阶参数按需展开。[/强调][恢复默认]',
  };

  function applyThemeV32(theme) {
    const isDark = theme === 'dark';
    document.documentElement.dataset.theme = isDark ? 'dark' : 'light';
    const sun = $('#themeToggleBtn .icon-sun');
    const moon = $('#themeToggleBtn .icon-moon');
    if (sun) sun.classList.toggle('hidden', isDark);
    if (moon) moon.classList.toggle('hidden', !isDark);
    try { localStorage.setItem(THEME_STORAGE_KEY, isDark ? 'dark' : 'light'); } catch (_) { /* ignore */ }
  }

  function switchRightTab(tabName) {
    $$('#rightTabs .right-tab').forEach((btn) => {
      const active = btn.dataset.rtab === tabName;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', String(active));
    });
    $$('.right-tab-pane').forEach((pane) => {
      pane.classList.toggle('active', pane.dataset.rp === tabName);
    });
  }

  function updateConfigSummaryV32() {
    const strip = $('#configSummaryStrip');
    if (!strip) return;
    const voiceObj = (state.voices || []).find((v) => v.id === state.voiceId)
      || (state.clonedVoices || []).find((v) => v.id === state.voiceId);
    const voiceName = voiceObj ? voiceObj.name : (state.voiceId || '晓晓');
    const rate = Number($('#rateSlider')?.value || 1).toFixed(2) + 'x';
    const fmtSel = $('#exportFormatSelect');
    const fmtMap = { mp3_128: 'MP3 128k', mp3_192: 'MP3 192k', mp3_320: 'MP3 320k', wav: 'WAV', m4a: 'M4A', m4b: 'M4B' };
    const fmtLabel = state.videoMode === 'video' ? 'MP4 视频' : (fmtMap[fmtSel?.value] || 'MP3');
    const bgmOn = !!$('#bgmEnabledToggle')?.checked;
    const subOn = !!$('#subtitleToggle')?.checked;
    const chapOn = !!$('#chapterToggle')?.checked;
    const dialOn = !!$('#dialogueToggle')?.checked;
    const autoPauseOn = !!$('#autoPauseToggle')?.checked;

    // 页签状态蓝点
    $('#tabDotAudio')?.classList.toggle('hidden', !(bgmOn || dialOn || !autoPauseOn));
    $('#tabDotExport')?.classList.toggle('hidden', !(chapOn || state.videoMode === 'video' || fmtSel?.value === 'm4b'));

    // 语速快捷按钮高亮
    const curRate = Number($('#rateSlider')?.value || 1);
    $$('#rateQuickPills button').forEach((b) => {
      b.classList.toggle('active', Math.abs(Number(b.dataset.quickRate) - curRate) < 0.01);
    });

    const pills = [
      { label: voiceName, tab: 'voice', accent: true },
      { label: rate, tab: 'voice' },
      { label: fmtLabel, tab: 'export', accent: state.videoMode === 'video' },
    ];
    if (subOn && state.videoMode !== 'video') pills.push({ label: '含字幕', tab: 'export' });
    if (bgmOn) pills.push({ label: '+BGM', tab: 'audio', accent: true });
    if (chapOn) pills.push({ label: '分章', tab: 'export', accent: true });

    strip.innerHTML = pills
      .map((p) => `<button type="button" class="summary-pill${p.accent ? ' accent' : ''}" data-jump-tab="${p.tab}">${escapeHtml(p.label)}</button>`)
      .join('');
  }

  function updateSampleBarVisibility() {
    const bar = $('#sampleTemplatesBar');
    if (!bar) return;
    const hasText = Boolean((textArea.value || '').trim());
    bar.classList.toggle('hidden', hasText);
  }

  function updateSelectionPopover() {
    const pop = $('#selectionPopover');
    if (!pop) return;
    const info = selectionInfo();
    const shouldShow = info.len >= 2 && info.len <= 800 && document.activeElement === textArea;
    pop.classList.toggle('hidden', !shouldShow);
  }

  function openStudioModal(maskSel, modalSel) {
    $(maskSel)?.classList.remove('hidden');
    $(modalSel)?.classList.remove('hidden');
  }

  function closeStudioModal(maskSel, modalSel) {
    $(maskSel)?.classList.add('hidden');
    $(modalSel)?.classList.add('hidden');
  }

  function initV32() {
    // 1. 双主题初始化与切换
    let savedTheme = 'light';
    try {
      savedTheme = localStorage.getItem(THEME_STORAGE_KEY)
        || (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    } catch (_) { /* ignore */ }
    applyThemeV32(savedTheme);
    $('#themeToggleBtn')?.addEventListener('click', () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      applyThemeV32(next);
    });

    // 2. 新增下拉菜单（顶栏更多 / 编辑器更多 / 停顿与连读）
    const extraMenus = [
      ['#topMoreMenu', '#topMoreBtn'],
      ['#editorMoreMenu', '#editorMoreBtn'],
      ['#rhythmMenu', '#rhythmMenuBtn'],
    ];
    extraMenus.forEach(([mSel, bSel]) => {
      const btn = $(bSel);
      if (!btn) return;
      btn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        const menu = $(mSel);
        if (!menu) return;
        const willOpen = menu.classList.contains('hidden');
        extraMenus.forEach(([om, ob]) => {
          $(om)?.classList.add('hidden');
          $(ob)?.setAttribute('aria-expanded', 'false');
        });
        menu.classList.toggle('hidden', !willOpen);
        btn.setAttribute('aria-expanded', String(willOpen));
      });
    });
    document.addEventListener('click', (ev) => {
      extraMenus.forEach(([mSel, bSel]) => {
        const menu = $(mSel);
        const btn = $(bSel);
        if (menu && !menu.classList.contains('hidden') && !menu.contains(ev.target) && !btn?.contains(ev.target)) {
          menu.classList.add('hidden');
          btn?.setAttribute('aria-expanded', 'false');
        }
      });
    });

    // 快捷标签栏显隐切换
    $('#toggleQuickbarBtn')?.addEventListener('click', () => {
      const qb = $('#tagQuickbar');
      if (qb) qb.classList.toggle('hidden');
      $('#editorMoreMenu')?.classList.add('hidden');
    });

    // 3. 右侧三页签 + 摘要条点击跳转 + 语速快捷刻度
    $('#rightTabs')?.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-rtab]');
      if (!btn) return;
      switchRightTab(btn.dataset.rtab);
    });
    $('#configSummaryStrip')?.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-jump-tab]');
      if (!btn) return;
      switchRightTab(btn.dataset.jumpTab);
    });
    $('#rateQuickPills')?.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-quick-rate]');
      if (!btn) return;
      const slider = $('#rateSlider');
      if (!slider) return;
      slider.value = btn.dataset.quickRate;
      slider.dispatchEvent(new Event('input', { bubbles: true }));
      updateConfigSummaryV32();
    });

    // 监听可能改变摘要条的参数控件
    [
      '#rateSlider', '#exportFormatSelect', '#bgmEnabledToggle',
      '#subtitleToggle', '#chapterToggle', '#dialogueToggle', '#autoPauseToggle',
      '#exportAudioMode', '#exportVideoMode', '#scenePresetSelect',
    ].forEach((sel) => {
      const el = $(sel);
      if (!el) return;
      el.addEventListener('change', updateConfigSummaryV32);
      el.addEventListener('input', updateConfigSummaryV32);
      el.addEventListener('click', () => setTimeout(updateConfigSummaryV32, 0));
    });
    $('#voiceGrid')?.addEventListener('click', () => setTimeout(updateConfigSummaryV32, 0));
    window.addEventListener('doc2audio:engine-changed', () => setTimeout(updateConfigSummaryV32, 200));
    updateConfigSummaryV32();

    // 4. 全画布拖拽蒙层（整个左侧区域直接拖入文件）
    const leftPanel = $('#singleLeftPanel');
    const overlay = $('#globalDropOverlay');
    if (leftPanel && overlay) {
      let dragDepth = 0;
      leftPanel.addEventListener('dragenter', (ev) => {
        if (!ev.dataTransfer || !Array.from(ev.dataTransfer.types || []).includes('Files')) return;
        ev.preventDefault();
        dragDepth += 1;
        overlay.classList.remove('hidden');
      });
      leftPanel.addEventListener('dragover', (ev) => {
        if (!ev.dataTransfer || !Array.from(ev.dataTransfer.types || []).includes('Files')) return;
        ev.preventDefault();
      });
      leftPanel.addEventListener('dragleave', () => {
        dragDepth = Math.max(0, dragDepth - 1);
        if (dragDepth === 0) overlay.classList.add('hidden');
      });
      leftPanel.addEventListener('drop', (ev) => {
        dragDepth = 0;
        overlay.classList.add('hidden');
        if (ev.target && ev.target.closest && ev.target.closest('#dropzone')) return;
        const files = ev.dataTransfer && ev.dataTransfer.files;
        if (!files || !files.length) return;
        ev.preventDefault();
        const file = files[0];
        if (file.name.toLowerCase().endsWith('.d2a')) {
          const reader = new FileReader();
          reader.onload = () => {
            try { openProjectPayload(JSON.parse(String(reader.result))); }
            catch (err) { toast('工程文件解析失败：' + err.message, true); }
          };
          reader.readAsText(file, 'utf-8');
          return;
        }
        uploadFile(file);
      });
    }

    // 5. 空态一键试玩示例
    $('#sampleTemplatesBar')?.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-sample]');
      if (!btn) return;
      const sample = V32_SAMPLES[btn.dataset.sample];
      if (!sample) return;
      textArea.value = sample;
      textArea.dispatchEvent(new Event('input', { bubbles: true }));
      updateStats();
      updateSampleBarVisibility();
      toast('已填入示例文稿，可直接点击右下角生成或划选文字试听');
    });
    textArea.addEventListener('input', updateSampleBarVisibility);
    updateSampleBarVisibility();

    // 6. 选中文字悬浮气泡工具条
    const pop = $('#selectionPopover');
    if (pop) {
      ['mouseup', 'keyup', 'select'].forEach((evName) => {
        textArea.addEventListener(evName, () => setTimeout(updateSelectionPopover, 20));
      });
      textArea.addEventListener('blur', () => {
        setTimeout(() => {
          if (!pop.contains(document.activeElement)) pop.classList.add('hidden');
        }, 120);
      });
      pop.addEventListener('mousedown', (ev) => ev.preventDefault());
      pop.addEventListener('click', (ev) => {
        const btn = ev.target.closest('button[data-sel-act]');
        if (!btn) return;
        const act = btn.dataset.selAct;
        if (act === 'preview') {
          toggleSelectionPreview();
        } else if (act === 'emphasis') {
          wrapSelection('[强调]', '[/强调]');
        } else if (act === 'flow') {
          toggleNoPause();
        } else if (act === 'slow') {
          wrapSelection('[语速 0.9x]', '[恢复语速]');
        } else if (act === 'female') {
          wrapSelection('[女声]', '[默认声音]');
        } else if (act === 'male') {
          wrapSelection('[男声]', '[默认声音]');
        }
        pop.classList.add('hidden');
      });
    }

    // 7. 专注写作模式
    $('#focusModeBtn')?.addEventListener('click', () => {
      const on = document.body.classList.toggle('focus-mode');
      toast(on ? '已进入专注写作模式（按 Esc 或 Ctrl+Shift+F 退出）' : '已退出专注写作模式');
    });

    // 8. 底部成品条与宽屏工作室弹窗接线
    $('#closeResultDockBtn')?.addEventListener('click', () => {
      $('#playerArea')?.classList.add('hidden');
      document.body.classList.remove('has-result-dock');
    });

    const studioBindings = [
      ['#closeSubtitleStudio', '#subtitleStudioMask', '#subtitleStudioModal'],
      ['#closeChapterStudio', '#chapterStudioMask', '#chapterStudioModal'],
      ['#closeSlideStudio', '#slideStudioMask', '#slideStudioModal'],
      ['#closeVideoStudio', '#videoStudioMask', '#videoStudioModal'],
      ['#closeShortcuts', '#shortcutsMask', '#shortcutsModal'],
    ];
    studioBindings.forEach(([closeSel, maskSel, modalSel]) => {
      const closeFn = () => {
        closeStudioModal(maskSel, modalSel);
        if (modalSel === '#subtitleStudioModal') state.subtitleEditorOpen = false;
      };
      $(closeSel)?.addEventListener('click', closeFn);
      $(maskSel)?.addEventListener('click', closeFn);
    });

    $('#openChapterStudioBtn')?.addEventListener('click', () => openStudioModal('#chapterStudioMask', '#chapterStudioModal'));
    $('#openSlideStudioBtn')?.addEventListener('click', () => openStudioModal('#slideStudioMask', '#slideStudioModal'));
    $('#openSlideStudioTopBtn')?.addEventListener('click', () => openStudioModal('#slideStudioMask', '#slideStudioModal'));
    $('#openVideoStudioBtn')?.addEventListener('click', () => openStudioModal('#videoStudioMask', '#videoStudioModal'));
    $('#shortcutsBtn')?.addEventListener('click', () => {
      $('#topMoreMenu')?.classList.add('hidden');
      openStudioModal('#shortcutsMask', '#shortcutsModal');
    });

    // PPT 导入后同步显示顶部「逐页讲稿」按钮
    const origPptxObserver = $('#videoModeSwitch');
    if (origPptxObserver && typeof MutationObserver !== 'undefined') {
      const mo = new MutationObserver(() => {
        const hasPptx = !origPptxObserver.classList.contains('hidden');
        $('#openSlideStudioTopBtn')?.classList.toggle('hidden', !hasPptx);
        updateConfigSummaryV32();
      });
      mo.observe(origPptxObserver, { attributes: true, attributeFilter: ['class'] });
    }

    // 9. 批量转换视图：状态筛选 + 一键重试全部失败
    let currentBatchFilter = 'all';
    function applyBatchTableFilter() {
      const tbody = $('#batchTableBody');
      if (!tbody) return;
      let failedCount = 0;
      Array.from(tbody.querySelectorAll('tr')).forEach((tr) => {
        if (tr.classList.contains('batch-empty')) return;
        const txt = tr.textContent || '';
        const isFailed = txt.includes('失败');
        const isDone = txt.includes('完成');
        if (isFailed) failedCount += 1;
        const visible = currentBatchFilter === 'all'
          || (currentBatchFilter === 'failed' && isFailed)
          || (currentBatchFilter === 'done' && isDone);
        tr.classList.toggle('hidden', !visible);
      });
      $('#batchRetryFailedBtn')?.classList.toggle('hidden', failedCount === 0);
    }
    $('#batchFilterBar')?.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-bfilter]');
      if (!btn) return;
      currentBatchFilter = btn.dataset.bfilter;
      $$('#batchFilterBar button').forEach((b) => b.classList.toggle('active', b === btn));
      applyBatchTableFilter();
    });
    $('#batchRetryFailedBtn')?.addEventListener('click', () => {
      const failedItems = (state.batchItems || []).filter((it) => it.status === 'failed');
      if (!failedItems.length) return;
      failedItems.forEach((it) => batchRetry(it));
      toast(`已重新提交 ${failedItems.length} 个失败任务`);
    });
    const batchTbody = $('#batchTableBody');
    if (batchTbody && typeof MutationObserver !== 'undefined') {
      new MutationObserver(applyBatchTableFilter).observe(batchTbody, { childList: true });
    }

    // 10. 全局效率快捷键
    document.addEventListener('keydown', (ev) => {
      const mod = ev.ctrlKey || ev.metaKey;
      if (mod && ev.key === 'Enter') {
        ev.preventDefault();
        if (state.mode === 'single') {
          if (state.videoMode === 'video') startVideoGenerate();
          else startGenerate();
        } else {
          batchStart();
        }
        return;
      }
      if (mod && !ev.shiftKey && ev.key.toLowerCase() === 's') {
        ev.preventDefault();
        saveProject();
        return;
      }
      if (mod && ev.shiftKey && ev.key.toLowerCase() === 'l') {
        ev.preventDefault();
        $('#cleanBtn')?.click();
        return;
      }
      if (mod && ev.shiftKey && ev.key.toLowerCase() === 'f') {
        ev.preventDefault();
        $('#focusModeBtn')?.click();
        return;
      }
      if (mod && ev.shiftKey && ev.key.toLowerCase() === 'h') {
        ev.preventDefault();
        const drawer = $('#historyDrawer');
        if (drawer?.classList.contains('open')) closeDrawer();
        else openDrawer();
        return;
      }
      if (!mod && ev.key === '?' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) {
        ev.preventDefault();
        openStudioModal('#shortcutsMask', '#shortcutsModal');
        return;
      }
      if (ev.key === 'Escape') {
        let closedAny = false;
        studioBindings.forEach(([, maskSel, modalSel]) => {
          const modal = $(modalSel);
          if (modal && !modal.classList.contains('hidden')) {
            closeStudioModal(maskSel, modalSel);
            if (modalSel === '#subtitleStudioModal') state.subtitleEditorOpen = false;
            closedAny = true;
          }
        });
        if (!closedAny && document.body.classList.contains('focus-mode')) {
          document.body.classList.remove('focus-mode');
        }
      }
    });
  }

  /* ============================================================
     V3.3.0：增量缓存 / 读音体检 / 母带与片头片尾 / 音效 / 声波视频 / 角色表 / 网页直采
     ============================================================ */
  async function loadCacheStatsV33() {
    const el = $('#cacheStatsText');
    if (!el) return;
    try {
      const data = await api('/api/cache/stats');
      el.textContent = `${data.count || 0} 段 · ${data.size_mb || 0} MB / ${data.max_mb || 500} MB`;
    } catch (_) {
      el.textContent = '暂不可用';
    }
  }

  async function loadJinglesV33() {
    const introSel = $('#introJingleSelect');
    const outroSel = $('#outroJingleSelect');
    if (!introSel || !outroSel) return;
    try {
      const data = await api('/api/jingles');
      const items = data.items || [];
      const curIntro = introSel.value;
      const curOutro = outroSel.value;
      const opts = items.map((it) => `<option value="${escapeHtml(it.id)}">${escapeHtml(it.name)} (${it.size_kb}KB)</option>`).join('');
      introSel.innerHTML = `<option value="">无片头</option>${opts}`;
      outroSel.innerHTML = `<option value="">无片尾</option>${opts}`;
      introSel.value = curIntro;
      outroSel.value = curOutro;
    } catch (_) { /* ignore */ }
  }

  async function openPronInspectV33() {
    const text = (textArea.value || '').trim();
    if (!text) {
      toast('请先输入或导入正文再进行读音体检', true);
      return;
    }
    openStudioModal('#pronInspectMask', '#pronInspectModal');
    const listEl = $('#pronInspectList');
    const summaryEl = $('#pronInspectSummary');
    if (listEl) listEl.innerHTML = '<p class="muted">正在扫描正文读音风险…</p>';
    try {
      const res = await api('/api/pronunciation/inspect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, use_pronunciation_dict: $('#pronEnabledToggle')?.checked ?? true }),
      });
      if (summaryEl) {
        summaryEl.textContent = `共发现 ${res.total} 项（待处理 ${res.uncovered} · 已覆盖 ${res.covered}）`;
      }
      const items = res.items || [];
      if (!items.length) {
        listEl.innerHTML = '<div class="empty-state">🎉 体检通过！未发现明显多音字、缩写或符号读音风险。</div>';
        return;
      }
      listEl.innerHTML = items.map((it, idx) => `
        <div class="inspect-card" data-inspect-idx="${idx}">
          <div class="inspect-main">
            <div class="inspect-head">
              <span class="inspect-term">${escapeHtml(it.term)}</span>
              <span class="inspect-tag${it.covered ? ' covered' : ''}">${escapeHtml(it.category_label)}${it.covered ? ' · 已生效' : ''}</span>
              <span class="muted">出现 ${it.count} 次</span>
            </div>
            <div class="inspect-desc">${escapeHtml(it.reason)}</div>
            <div class="inspect-ctx">${escapeHtml(it.context)}</div>
          </div>
          <div class="inspect-ops">
            <input type="text" class="inspect-rep-input" value="${escapeHtml(it.suggestion || '')}" placeholder="替换读法" style="width:110px;" />
            <button type="button" class="btn btn-primary btn-xs" data-add-dict="${escapeHtml(it.term)}">${it.covered ? '更新词典' : '加入词典'}</button>
          </div>
        </div>
      `).join('');
      listEl.querySelectorAll('button[data-add-dict]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const card = btn.closest('.inspect-card');
          const source = btn.dataset.addDict;
          const replacement = (card?.querySelector('.inspect-rep-input')?.value || '').trim();
          if (!replacement) {
            toast('请填写替换读法', true);
            return;
          }
          try {
            await api('/api/pronunciation/rules', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ source, replacement, category: '体检纠偏', enabled: true }),
            });
            toast(`已将「${source} → ${replacement}」加入读音词典`);
            loadPronRules();
            openPronInspectV33();
          } catch (err) {
            toast('加入词典失败：' + err.message, true);
          }
        });
      });
    } catch (err) {
      if (listEl) listEl.innerHTML = `<p class="danger-text">扫描失败：${escapeHtml(err.message || '未知错误')}</p>`;
    }
  }

  function openSegmentStudioV33() {
    const res = state.currentResult;
    const segs = (res && res.segments_preview) || [];
    if (!segs.length) {
      toast('暂无分段明细，请先完成一次音频生成', true);
      return;
    }
    const meta = $('#segmentStudioMeta');
    if (meta) {
      meta.textContent = `共 ${segs.length} 段${res.cache_hits ? ` · 本次命中缓存 ${res.cache_hits} 段` : ''}`;
    }
    const listEl = $('#segmentStudioList');
    if (listEl) {
      listEl.innerHTML = segs.map((s) => `
        <div class="inspect-card">
          <div class="inspect-main">
            <div class="inspect-head">
              <span class="inspect-term">第 ${s.index + 1} 段</span>
              <span class="inspect-tag">${escapeHtml(s.voice_id || '')}</span>
              <span class="muted">${Number(s.rate || 1).toFixed(2)}x</span>
            </div>
            <div class="inspect-desc">${escapeHtml(s.text || '')}</div>
          </div>
          <div class="inspect-ops">
            <button type="button" class="btn btn-soft btn-xs" data-seg-locate="${escapeHtml((s.text || '').slice(0, 18))}">定位正文</button>
          </div>
        </div>
      `).join('');
      listEl.querySelectorAll('button[data-seg-locate]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const needle = btn.dataset.segLocate || '';
          const pos = (textArea.value || '').indexOf(needle);
          closeStudioModal('#segmentStudioMask', '#segmentStudioModal');
          if (pos >= 0) {
            textArea.focus();
            textArea.setSelectionRange(pos, pos + needle.length);
            toast('已定位到正文对应位置，修改后再次生成将自动复用未改动段落缓存');
          }
        });
      });
    }
    openStudioModal('#segmentStudioMask', '#segmentStudioModal');
  }

  function openCastBoardV33() {
    const text = textArea.value || '';
    const matches = Array.from(text.matchAll(/[\[［【]\s*(?:声音|音色|角色|播音员|voice|speaker)\s*[：:=]?\s*([^\[\]［］【】]{1,32}?)\s*[\]］】]/gi));
    const counts = new Map();
    matches.forEach((m) => {
      const name = (m[1] || '').trim();
      if (name) counts.set(name, (counts.get(name) || 0) + 1);
    });
    const listEl = $('#castBoardList');
    if (!listEl) return;
    if (!counts.size) {
      listEl.innerHTML = '<div class="empty-state">当前正文未检测到 [声音:角色名] 标签。<br/>你可以先在工具栏点「🎭 角色」或点击空态「🎙 双人播客」示例。</div>';
    } else {
      const allVoices = [
        ...(state.voices || []).map((v) => v.name),
        ...(state.clonedVoices || []).map((v) => v.name),
      ];
      listEl.innerHTML = Array.from(counts.entries()).map(([roleName, cnt]) => `
        <div class="inspect-card" data-cast-from="${escapeHtml(roleName)}">
          <div class="inspect-main">
            <div class="inspect-head">
              <span class="inspect-term">${escapeHtml(roleName)}</span>
              <span class="inspect-tag">出现 ${cnt} 处</span>
            </div>
            <div class="inspect-desc">将该角色标签全局替换为指定音色：</div>
          </div>
          <div class="inspect-ops">
            <select class="cast-target-select">
              <option value="">保持不变</option>
              ${allVoices.map((vn) => `<option value="${escapeHtml(vn)}">${escapeHtml(vn)}</option>`).join('')}
            </select>
          </div>
        </div>
      `).join('');
    }
    openStudioModal('#castBoardMask', '#castBoardModal');
  }

  function applyCastBoardV33() {
    let text = textArea.value || '';
    let changed = 0;
    $$('#castBoardList .inspect-card').forEach((card) => {
      const from = card.dataset.castFrom || '';
      const to = card.querySelector('.cast-target-select')?.value || '';
      if (!from || !to || from === to) return;
      const re = new RegExp(`([\\[［【]\\s*(?:声音|音色|角色|播音员|voice|speaker)\\s*[：:=]?\\s*)${from.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&')}(\\s*[\\]］】])`, 'gi');
      const next = text.replace(re, `$1${to}$2`);
      if (next !== text) {
        text = next;
        changed += 1;
      }
    });
    if (changed > 0) {
      textArea.value = text;
      textArea.dispatchEvent(new Event('input', { bubbles: true }));
      updateStats();
      toast(`已全局替换 ${changed} 个角色的音色标签`);
    }
    closeStudioModal('#castBoardMask', '#castBoardModal');
  }

  function initV33() {
    // 1. 音效快捷插入
    $('#sfxQuickRow')?.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-sfx-insert]');
      if (!btn) return;
      insertAtCursor(`[音效:${btn.dataset.sfxInsert}]`);
      $('#rhythmMenu')?.classList.add('hidden');
    });

    // 2. 读音体检
    $('#pronInspectBtn')?.addEventListener('click', openPronInspectV33);
    $('#closePronInspect')?.addEventListener('click', () => closeStudioModal('#pronInspectMask', '#pronInspectModal'));
    $('#pronInspectMask')?.addEventListener('click', () => closeStudioModal('#pronInspectMask', '#pronInspectModal'));

    // 3. 分段缓存统计与清空 + 片头片尾库加载
    loadCacheStatsV33();
    loadJinglesV33();
    $('#aboutBtn')?.addEventListener('click', loadCacheStatsV33);
    $('#clearCacheBtn')?.addEventListener('click', async () => {
      try {
        const res = await api('/api/cache', { method: 'DELETE' });
        toast(`已清空分段缓存（移除 ${res.removed_files || 0} 个文件）`);
        loadCacheStatsV33();
      } catch (err) {
        toast('清空缓存失败：' + err.message, true);
      }
    });
    $('#jingleUploadBtn')?.addEventListener('click', () => $('#jingleFileInput')?.click());
    $('#jingleFileInput')?.addEventListener('change', async (ev) => {
      const file = (ev.target.files || [])[0];
      if (!file) return;
      const form = new FormData();
      form.append('file', file);
      form.append('name', file.name.replace(/\.[^.]+$/, ''));
      try {
        await api('/api/jingles/upload', { method: 'POST', body: form });
        toast('片头/片尾音频上传成功');
        loadJinglesV33();
      } catch (err) {
        toast('上传失败：' + err.message, true);
      }
      ev.target.value = '';
    });

    // 4. 分段精修工作台
    $('#openSegmentStudioBtn')?.addEventListener('click', openSegmentStudioV33);
    $('#closeSegmentStudio')?.addEventListener('click', () => closeStudioModal('#segmentStudioMask', '#segmentStudioModal'));
    $('#segmentStudioMask')?.addEventListener('click', () => closeStudioModal('#segmentStudioMask', '#segmentStudioModal'));

    // 5. 声波图文视频工作台
    const closeWave = () => closeStudioModal('#waveVideoMask', '#waveVideoModal');
    $('#openWaveVideoBtn')?.addEventListener('click', () => {
      const res = state.currentResult;
      if (!res || !res.audio_filename) {
        toast('请先生成一段音频后再导出声波视频', true);
        return;
      }
      const titleInput = $('#waveTitleInput');
      if (titleInput && !titleInput.value.trim()) {
        titleInput.value = (res.filename || res.audio_filename || '').replace(/\.[^.]+$/, '');
      }
      $('#waveVideoResult')?.classList.add('hidden');
      openStudioModal('#waveVideoMask', '#waveVideoModal');
    });
    $('#closeWaveVideo')?.addEventListener('click', closeWave);
    $('#waveVideoCancelBtn')?.addEventListener('click', closeWave);
    $('#waveVideoMask')?.addEventListener('click', closeWave);
    $('#waveVideoStartBtn')?.addEventListener('click', async () => {
      const res = state.currentResult;
      if (!res || !res.audio_filename) return;
      const btn = $('#waveVideoStartBtn');
      const box = $('#waveVideoResult');
      btn.disabled = true;
      btn.textContent = '⏳ 正在渲染 MP4…';
      try {
        const out = await api('/api/video/synthesize-waveform', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            audio_filename: res.audio_filename,
            srt_filename: (res.subtitles && res.subtitles.srt) || '',
            title: ($('#waveTitleInput')?.value || '').trim() || res.filename || '中文语音工坊',
            aspect: $('#waveAspectSelect')?.value || '16:9',
            theme: $('#waveThemeSelect')?.value || 'tech_blue',
            wave_style: $('#waveStyleSelect')?.value || 'cline',
            burn_subtitles: !!$('#waveBurnSubToggle')?.checked,
          }),
        });
        if (box) {
          box.classList.remove('hidden');
          box.innerHTML = `✅ 渲染完成！<a href="${out.download_url}" download="${escapeHtml(out.video_filename)}">⬇ 下载 ${escapeHtml(out.video_filename)}</a>`;
        }
        toast('声波图文视频渲染完成！');
      } catch (err) {
        toast('声波视频渲染失败：' + err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = '🎬 开始渲染声波视频';
      }
    });

    // 6. 角色表编排
    const closeCast = () => closeStudioModal('#castBoardMask', '#castBoardModal');
    $('#castBoardBtn')?.addEventListener('click', () => {
      $('#editorMoreMenu')?.classList.add('hidden');
      openCastBoardV33();
    });
    $('#closeCastBoard')?.addEventListener('click', closeCast);
    $('#castBoardCancelBtn')?.addEventListener('click', closeCast);
    $('#castBoardMask')?.addEventListener('click', closeCast);
    $('#castBoardApplyBtn')?.addEventListener('click', applyCastBoardV33);

    // 7. 网页链接正文直采
    const closeClip = () => closeStudioModal('#clipUrlMask', '#clipUrlModal');
    $('#clipUrlBtn')?.addEventListener('click', () => openStudioModal('#clipUrlMask', '#clipUrlModal'));
    $('#closeClipUrl')?.addEventListener('click', closeClip);
    $('#clipUrlCancelBtn')?.addEventListener('click', closeClip);
    $('#clipUrlMask')?.addEventListener('click', closeClip);
    $('#clipUrlConfirmBtn')?.addEventListener('click', async () => {
      const url = ($('#clipUrlInput')?.value || '').trim();
      if (!url) {
        toast('请输入网页链接', true);
        return;
      }
      const btn = $('#clipUrlConfirmBtn');
      btn.disabled = true;
      btn.textContent = '正在提取…';
      try {
        const data = await api('/api/clip-url', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url }),
        });
        textArea.value = data.text || '';
        textArea.dispatchEvent(new Event('input', { bubbles: true }));
        if (data.suggested_name && $('#filenameInput')) {
          $('#filenameInput').value = data.suggested_name;
        }
        updateStats();
        closeClip();
        toast(`已从网页提取 ${data.char_count || 0} 字正文`);
      } catch (err) {
        toast(err.message || '网页提取失败', true);
      } finally {
        btn.disabled = false;
        btn.textContent = '提取正文';
      }
    });
  }

  /* ============================================================
     V3.4.0：可视化波形条 / 单段热重录 / 播客发布套件 / 自动监听 / 大纲 / A/B 对比
     ============================================================ */
  function refreshOutlineV34() {
    const listEl = $('#outlineList');
    if (!listEl) return;
    const lines = (textArea.value || '').split('\n');
    const headingRe = /^(?:#{1,4}\s+.+|第\s*[一二三四五六七八九十百千0-9]+\s*[章节篇部讲节回卷].*|[一二三四五六七八九十]+[、.．]\s*.+|\d+(?:\.\d+){0,2}\s+\S.*)$/;
    const headings = [];
    let offset = 0;
    lines.forEach((line, idx) => {
      const s = line.trim();
      if (s && s.length <= 42 && headingRe.test(s)) {
        headings.push({ title: s.replace(/^#+\s*/, ''), pos: offset, line: idx + 1 });
      }
      offset += line.length + 1;
    });
    if (!headings.length) {
      listEl.innerHTML = '<p class="muted" style="padding:10px 6px;">未检测到明显标题（支持 # 标题、第X章、一、 等格式）</p>';
      return;
    }
    listEl.innerHTML = headings
      .map((h) => `<button type="button" class="outline-item" data-jump-pos="${h.pos}" title="第 ${h.line} 行：${escapeHtml(h.title)}">${escapeHtml(h.title)}</button>`)
      .join('');
    listEl.querySelectorAll('button[data-jump-pos]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const pos = Number(btn.dataset.jumpPos || 0);
        textArea.focus();
        textArea.setSelectionRange(pos, pos);
        const ratio = pos / Math.max(1, (textArea.value || '').length);
        textArea.scrollTop = Math.max(0, textArea.scrollHeight * ratio - 60);
      });
    });
  }

  async function drawWaveformV34(audioFilename) {
    const canvas = $('#waveformCanvas');
    if (!canvas || !audioFilename) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    try {
      const data = await api(`/api/audio/${encodeURIComponent(audioFilename)}/peaks?bars=200`);
      const peaks = data.peaks || [];
      const w = canvas.width;
      const h = canvas.height;
      ctx.clearRect(0, 0, w, h);
      const isDark = document.documentElement.dataset.theme === 'dark';
      ctx.fillStyle = isDark ? '#3b82f6' : '#2563eb';
      const barW = w / Math.max(1, peaks.length);
      peaks.forEach((p, i) => {
        const barH = Math.max(4, p * (h - 12));
        const x = i * barW;
        const y = (h - barH) / 2;
        ctx.fillRect(x, y, Math.max(1.5, barW - 1.2), barH);
      });
      canvas.onclick = (ev) => {
        const rect = canvas.getBoundingClientRect();
        const frac = Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width)));
        const audio = $('#player');
        if (audio && audio.duration && Number.isFinite(audio.duration)) {
          audio.currentTime = audio.duration * frac;
          audio.play().catch(() => {});
        }
      };
    } catch (_) { /* ignore */ }
  }

  async function resynthesizeSegmentV34(taskId, oldText, newText, btn) {
    if (!taskId) {
      toast('当前记录缺少任务清单，请重新点击生成一次', true);
      return;
    }
    btn.disabled = true;
    const prevLabel = btn.textContent;
    btn.textContent = '⚡ 重录中…';
    try {
      const data = await api(`/api/tasks/${encodeURIComponent(taskId)}/resynthesize-segment`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ old_text: oldText, new_text: newText }),
      });
      if (data.updated_text) {
        textArea.value = data.updated_text;
        textArea.dispatchEvent(new Event('input', { bubbles: true }));
      }
      if (data.result) {
        onComplete(data.result);
        drawWaveformV34(data.result.audio_filename);
        toast('⚡ 单段热重录完成，成品与字幕已同步更新！');
      }
    } catch (err) {
      toast('热重录失败：' + err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = prevLabel;
    }
  }

  async function openPublishKitV34() {
    const res = state.currentResult;
    if (!res || !res.audio_filename) {
      toast('请先生成一段音频后再使用播客发布套件', true);
      return;
    }
    $('#publishPackageResult')?.classList.add('hidden');
    openStudioModal('#publishKitMask', '#publishKitModal');
    const ta = $('#shownotesTextarea');
    if (ta) ta.value = '正在生成章节时间轴…';
    try {
      const data = await api('/api/publish/shownotes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: ($('#filenameInput')?.value || '').trim() || res.filename || res.audio_filename,
          artist: ($('#metaArtistInput')?.value || '').trim(),
          description: ($('#metaCommentInput')?.value || '').trim(),
          duration_label: res.duration_label || '',
          chapters: res.chapters_timeline || [],
          style: 'markdown',
        }),
      });
      if (ta) ta.value = data.shownotes || '';
    } catch (err) {
      if (ta) ta.value = '生成失败：' + (err.message || '');
    }
  }

  async function loadWatchFolderV34() {
    try {
      const [cfg, logData] = await Promise.all([api('/api/watch/config'), api('/api/watch/logs')]);
      if ($('#watchInputDir')) $('#watchInputDir').value = cfg.input_dir || '';
      if ($('#watchOutputDir')) $('#watchOutputDir').value = cfg.output_dir || '';
      if ($('#watchStatusText')) $('#watchStatusText').textContent = cfg.running ? '🟢 正在监听' : '已停止';
      const list = $('#watchLogsList');
      if (list) {
        const logs = logData.logs || [];
        list.innerHTML = logs.length
          ? logs.map((l) => `<div class="inspect-card"><div class="inspect-desc"><b>[${escapeHtml(l.time)}]</b> ${escapeHtml(l.message)}</div></div>`).join('')
          : '<p class="muted">暂无自动处理日志</p>';
      }
    } catch (_) { /* ignore */ }
  }

  function populateAbSelectsV34() {
    const all = [...(state.voices || []), ...(state.extraVoices || []), ...(state.clonedVoices || [])];
    const html = all.map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.name)}</option>`).join('');
    if ($('#abVoiceA')) $('#abVoiceA').innerHTML = html;
    if ($('#abVoiceB')) {
      $('#abVoiceB').innerHTML = html;
      if (all.length > 1) $('#abVoiceB').selectedIndex = 1;
    }
  }

  function initV34() {
    // 1. 可折叠长文大纲导航
    const sidebar = $('#outlineSidebar');
    $('#outlineToggleBtn')?.addEventListener('click', () => {
      if (!sidebar) return;
      sidebar.classList.toggle('hidden');
      if (!sidebar.classList.contains('hidden')) refreshOutlineV34();
    });
    $('#closeOutlineBtn')?.addEventListener('click', () => sidebar?.classList.add('hidden'));
    textArea.addEventListener('input', () => {
      if (sidebar && !sidebar.classList.contains('hidden')) refreshOutlineV34();
    });

    // 2. 升级分段工作台：打开时加载可视化波形 + 内联热重录按钮
    $('#openSegmentStudioBtn')?.addEventListener('click', () => {
      const res = state.currentResult;
      if (res && res.audio_filename) {
        drawWaveformV34(res.audio_filename);
        const listEl = $('#segmentStudioList');
        const segs = res.segments_preview || [];
        if (listEl && segs.length) {
          listEl.innerHTML = segs.map((s) => `
            <div class="inspect-card">
              <div class="inspect-main">
                <div class="inspect-head">
                  <span class="inspect-term">第 ${s.index + 1} 段</span>
                  <span class="inspect-tag">${escapeHtml(s.voice_id || '')}</span>
                  <span class="muted">${Number(s.rate || 1).toFixed(2)}x</span>
                </div>
                <input type="text" class="seg-edit-input" style="width:100%;margin-top:4px;" value="${escapeHtml(s.text || '')}" data-old-text="${escapeHtml(s.text || '')}" />
              </div>
              <div class="inspect-ops">
                <button type="button" class="btn btn-primary btn-xs" data-rerec-btn="1">⚡ 热重录</button>
              </div>
            </div>
          `).join('');
          listEl.querySelectorAll('button[data-rerec-btn]').forEach((btn) => {
            btn.addEventListener('click', () => {
              const card = btn.closest('.inspect-card');
              const inp = card?.querySelector('.seg-edit-input');
              if (!inp) return;
              resynthesizeSegmentV34(res.task_id || state.taskId, inp.dataset.oldText || '', inp.value || '', btn);
            });
          });
        }
      }
    });

    // 3. 播客发布套件
    const closePub = () => closeStudioModal('#publishKitMask', '#publishKitModal');
    $('#openPublishKitBtn')?.addEventListener('click', openPublishKitV34);
    $('#closePublishKit')?.addEventListener('click', closePub);
    $('#publishKitCancelBtn')?.addEventListener('click', closePub);
    $('#publishKitMask')?.addEventListener('click', closePub);
    $('#copyShownotesBtn')?.addEventListener('click', async () => {
      const val = $('#shownotesTextarea')?.value || '';
      try {
        await navigator.clipboard.writeText(val);
        toast('已复制 Shownotes 章节时间轴');
      } catch (_) {
        toast('请手动全选复制', true);
      }
    });
    $('#publishPackageBtn')?.addEventListener('click', async () => {
      const res = state.currentResult;
      if (!res || !res.audio_filename) return;
      const btn = $('#publishPackageBtn');
      btn.disabled = true;
      btn.textContent = '⏳ 正在打包…';
      try {
        const out = await api('/api/publish/package', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            audio_filename: res.audio_filename,
            title: ($('#filenameInput')?.value || '').trim() || res.filename || res.audio_filename,
            artist: ($('#metaArtistInput')?.value || '').trim(),
            album: ($('#metaAlbumInput')?.value || '').trim(),
            description: ($('#metaCommentInput')?.value || '').trim(),
            chapters: res.chapters_timeline || [],
            duration_ms: res.duration_ms || 0,
            duration_label: res.duration_label || '',
            subtitles: res.subtitles || {},
            cover_data_url: state.coverDataUrl || '',
          }),
        });
        const box = $('#publishPackageResult');
        if (box) {
          box.classList.remove('hidden');
          box.innerHTML = `✅ 发布包已生成！<a href="${out.download_url}" download="${escapeHtml(out.zip_filename)}">⬇ 下载 ${escapeHtml(out.zip_filename)}</a>`;
        }
        toast('播客单集发布包已就绪');
      } catch (err) {
        toast('打包失败：' + err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = '📦 一键导出播客单集包 (.zip)';
      }
    });

    // 4. 自动监控文件夹
    const closeWatch = () => closeStudioModal('#watchFolderMask', '#watchFolderModal');
    $('#watchFolderBtn')?.addEventListener('click', () => {
      $('#topMoreMenu')?.classList.add('hidden');
      openStudioModal('#watchFolderMask', '#watchFolderModal');
      loadWatchFolderV34();
    });
    $('#closeWatchFolder')?.addEventListener('click', closeWatch);
    $('#watchFolderMask')?.addEventListener('click', closeWatch);
    $('#watchSaveBtn')?.addEventListener('click', async () => {
      try {
        await api('/api/watch/config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            input_dir: ($('#watchInputDir')?.value || '').trim(),
            output_dir: ($('#watchOutputDir')?.value || '').trim(),
            voice_id: state.selectedVoice,
            rate: state.rate,
            export_format: $('#exportFormatSelect')?.value || 'mp3_128',
            voice_mastering: $('#masteringPresetSelect')?.value || 'raw',
          }),
        });
        toast('监听配置已保存');
        loadWatchFolderV34();
      } catch (err) {
        toast(err.message || '保存失败', true);
      }
    });
    $('#watchStartBtn')?.addEventListener('click', async () => {
      try {
        await api('/api/watch/start', { method: 'POST' });
        toast('已启动自动监听文件夹');
        loadWatchFolderV34();
      } catch (err) {
        toast(err.message || '启动失败', true);
      }
    });
    $('#watchStopBtn')?.addEventListener('click', async () => {
      try {
        await api('/api/watch/stop', { method: 'POST' });
        toast('已停止自动监听');
        loadWatchFolderV34();
      } catch (err) {
        toast(err.message || '停止失败', true);
      }
    });

    // 5. A/B 声音与母带对比实验室
    const closeAb = () => closeStudioModal('#abCompareMask', '#abCompareModal');
    const openAb = () => {
      $('#editorMoreMenu')?.classList.add('hidden');
      populateAbSelectsV34();
      const sel = selectionInfo();
      if (sel.len >= 4 && sel.len <= 100 && $('#abCompareText')) {
        $('#abCompareText').value = sel.text;
      }
      openStudioModal('#abCompareMask', '#abCompareModal');
    };
    $('#abCompareBtn')?.addEventListener('click', openAb);
    $('#abCompareQuickBtn')?.addEventListener('click', openAb);
    $('#closeAbCompare')?.addEventListener('click', closeAb);
    $('#abCompareCancelBtn')?.addEventListener('click', closeAb);
    $('#abCompareMask')?.addEventListener('click', closeAb);
    $('#abCompareRunBtn')?.addEventListener('click', async () => {
      const text = ($('#abCompareText')?.value || '').trim();
      if (!text) {
        toast('请输入试听短句', true);
        return;
      }
      const btn = $('#abCompareRunBtn');
      const box = $('#abCompareResults');
      btn.disabled = true;
      btn.textContent = '⏳ 正在合成对比…';
      if (box) box.innerHTML = '<p class="muted">正在并发合成方案 A 与方案 B…</p>';
      try {
        const data = await api('/api/ab-compare', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            text,
            candidates: [
              { label: '方案 A', voice_id: $('#abVoiceA')?.value, rate: state.rate, voice_mastering: $('#abMasterA')?.value || 'raw' },
              { label: '方案 B', voice_id: $('#abVoiceB')?.value, rate: state.rate, voice_mastering: $('#abMasterB')?.value || 'raw' },
            ],
          }),
        });
        if (box) {
          box.innerHTML = (data.items || []).map((it) => `
            <div class="inspect-card">
              <div class="inspect-main">
                <div class="inspect-head"><span class="inspect-term">${escapeHtml(it.label)}</span><span class="inspect-tag">${escapeHtml(it.voice_id)} · ${escapeHtml(it.voice_mastering)}</span></div>
                <audio controls src="${it.audio_url}" style="width:100%;height:34px;margin-top:6px;"></audio>
              </div>
              <div class="inspect-ops">
                <button type="button" class="btn btn-primary btn-xs" data-pick-voice="${escapeHtml(it.voice_id)}" data-pick-master="${escapeHtml(it.voice_mastering)}">选用此方案</button>
              </div>
            </div>
          `).join('');
          box.querySelectorAll('button[data-pick-voice]').forEach((pb) => {
            pb.addEventListener('click', () => {
              selectVoice(pb.dataset.pickVoice);
              if ($('#masteringPresetSelect')) $('#masteringPresetSelect').value = pb.dataset.pickMaster || 'raw';
              updateConfigSummaryV32();
              closeAb();
              toast('已切换为所选播音员与母带方案');
            });
          });
        }
      } catch (err) {
        if (box) box.innerHTML = `<p class="danger-text">对比失败：${escapeHtml(err.message || '')}</p>`;
      } finally {
        btn.disabled = false;
        btn.textContent = '▶ 开始并发对比试听';
      }
    });
  }

  /* ============================================================
     V3.5.0：剧本分镜双向编辑器 / ASR 录音转稿 / 一键流水线 / 连载项目空间 / 音频质检
     ============================================================ */
  let scriptBlocksV35 = [];

  function parseTextToScriptBlocksV35(rawText) {
    const lines = (rawText || '').split('\n').map((l) => l.trim()).filter(Boolean);
    if (!lines.length) {
      return [{ voice: '默认声音', text: '' }];
    }
    let currentVoice = '默认声音';
    const voiceRe = /^[\[［【]\s*(?:声音|音色|角色|voice|speaker)\s*[：:=]?\s*([^\[\]［］【】]{1,24}?)\s*[\]］】]\s*/i;
    return lines.map((line) => {
      const m = voiceRe.exec(line);
      if (m) {
        currentVoice = (m[1] || '默认声音').trim();
        return { voice: currentVoice, text: line.slice(m[0].length) };
      }
      return { voice: currentVoice, text: line };
    });
  }

  function serializeScriptBlocksV35(blocks) {
    let lastVoice = '默认声音';
    return (blocks || [])
      .map((b) => {
        const body = (b.text || '').trim();
        if (!body) return '';
        const v = (b.voice || '默认声音').trim();
        if (v !== lastVoice) {
          lastVoice = v;
          return v === '默认声音' ? `[默认声音] ${body}` : `[声音:${v}] ${body}`;
        }
        return body;
      })
      .filter(Boolean)
      .join('\n\n');
  }

  function syncScriptBlocksToTextAreaV35() {
    textArea.value = serializeScriptBlocksV35(scriptBlocksV35);
    textArea.dispatchEvent(new Event('input', { bubbles: true }));
    updateStats();
  }

  function renderScriptCardsV35() {
    const list = $('#scriptCardsList');
    if (!list) return;
    const voiceOpts = [
      '默认声音',
      ...(state.voices || []).map((v) => v.name),
      ...(state.clonedVoices || []).map((v) => v.name),
    ];
    list.innerHTML = scriptBlocksV35.map((b, idx) => `
      <div class="script-card" data-sidx="${idx}">
        <div class="script-card-head">
          <span class="inspect-tag">#${idx + 1}</span>
          <select class="script-voice-sel">
            ${voiceOpts.map((vn) => `<option value="${escapeHtml(vn)}"${vn === b.voice ? ' selected' : ''}>${escapeHtml(vn)}</option>`).join('')}
          </select>
          <span class="spacer"></span>
          <button type="button" class="btn btn-ghost btn-xs" data-sop="up" title="上移">↑</button>
          <button type="button" class="btn btn-ghost btn-xs" data-sop="down" title="下移">↓</button>
          <button type="button" class="btn btn-ghost btn-xs danger-text" data-sop="del" title="删除">✕</button>
        </div>
        <textarea class="script-line-ta" placeholder="输入台词或 [音效:叮咚]…">${escapeHtml(b.text || '')}</textarea>
      </div>
    `).join('');

    list.querySelectorAll('.script-card').forEach((card) => {
      const idx = Number(card.dataset.sidx);
      card.querySelector('.script-voice-sel')?.addEventListener('change', (ev) => {
        scriptBlocksV35[idx].voice = ev.target.value;
        syncScriptBlocksToTextAreaV35();
      });
      card.querySelector('.script-line-ta')?.addEventListener('input', (ev) => {
        scriptBlocksV35[idx].text = ev.target.value;
        syncScriptBlocksToTextAreaV35();
      });
      card.querySelectorAll('button[data-sop]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const op = btn.dataset.sop;
          if (op === 'up' && idx > 0) {
            [scriptBlocksV35[idx - 1], scriptBlocksV35[idx]] = [scriptBlocksV35[idx], scriptBlocksV35[idx - 1]];
          } else if (op === 'down' && idx < scriptBlocksV35.length - 1) {
            [scriptBlocksV35[idx + 1], scriptBlocksV35[idx]] = [scriptBlocksV35[idx], scriptBlocksV35[idx + 1]];
          } else if (op === 'del') {
            scriptBlocksV35.splice(idx, 1);
            if (!scriptBlocksV35.length) scriptBlocksV35.push({ voice: '默认声音', text: '' });
          }
          syncScriptBlocksToTextAreaV35();
          renderScriptCardsV35();
        });
      });
    });
  }

  async function loadWorkflowsV35() {
    const list = $('#workflowsList');
    if (!list) return;
    try {
      const data = await api('/api/workflows');
      const items = data.items || [];
      list.innerHTML = items.map((w) => `
        <div class="inspect-card">
          <div class="inspect-main">
            <div class="inspect-head">
              <span class="inspect-term">${escapeHtml(w.name)}</span>
              <span class="inspect-tag">${w.builtin ? '内置模板' : '自定义'}</span>
            </div>
            <div class="inspect-desc">${escapeHtml(w.desc || '')}</div>
          </div>
          <div class="inspect-ops">
            <button type="button" class="btn btn-primary btn-xs" data-run-wf="${escapeHtml(w.id)}">▶ 一键运行</button>
          </div>
        </div>
      `).join('');
      list.querySelectorAll('button[data-run-wf]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const text = (textArea.value || '').trim();
          if (!text) {
            toast('请先在编辑区输入或导入正文再运行流水线', true);
            return;
          }
          try {
            const res = await api(`/api/workflows/${encodeURIComponent(btn.dataset.runWf)}/run`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ text, filename: ($('#filenameInput')?.value || '').trim() }),
            });
            closeStudioModal('#workflowsMask', '#workflowsModal');
            state.taskId = res.task_id;
            setBusy(true);
            setProgress(5, `流水线「${res.workflow}」启动中…`);
            pollTask(res.task_id);
          } catch (err) {
            toast('流水线启动失败：' + err.message, true);
          }
        });
      });
    } catch (err) {
      list.innerHTML = `<p class="danger-text">加载失败：${escapeHtml(err.message || '')}</p>`;
    }
  }

  async function loadProjectsV35() {
    const list = $('#projectsList');
    if (!list) return;
    try {
      const data = await api('/api/projects');
      const items = data.items || [];
      if (!items.length) {
        list.innerHTML = '<div class="empty-state">还没有连载项目，可在上方新建专辑并导出标准播客 RSS。</div>';
        return;
      }
      list.innerHTML = items.map((p) => `
        <div class="inspect-card">
          <div class="inspect-main">
            <div class="inspect-head">
              <span class="inspect-term">${escapeHtml(p.name)}</span>
              <span class="inspect-tag">${(p.episode_ids || []).length} 集</span>
              <span class="muted">主播：${escapeHtml(p.author || 'Doc2Audio')}</span>
            </div>
            <div class="inspect-desc">${escapeHtml(p.base_url || '')}</div>
          </div>
          <div class="inspect-ops">
            <a class="btn btn-soft btn-xs" href="/api/projects/${encodeURIComponent(p.id)}/rss" download="${escapeHtml(p.id)}_feed.xml">📡 导出 feed.xml</a>
            <button type="button" class="btn btn-ghost btn-xs danger-text" data-del-proj="${escapeHtml(p.id)}">删除</button>
          </div>
        </div>
      `).join('');
      list.querySelectorAll('button[data-del-proj]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          try {
            await api(`/api/projects/${encodeURIComponent(btn.dataset.delProj)}`, { method: 'DELETE' });
            loadProjectsV35();
            toast('项目已删除');
          } catch (err) {
            toast('删除失败：' + err.message, true);
          }
        });
      });
    } catch (_) { /* ignore */ }
  }

  function renderQcReportV35(qc) {
    const box = $('#audioQcReport');
    if (!box) return;
    const badgeCls = qc.status === 'pass' ? ' covered' : '';
    const silHtml = (qc.long_silences || []).length
      ? `<div class="inspect-ctx">长静音区间：${qc.long_silences.map((s) => `${(s.start_ms / 1000).toFixed(1)}s~${(s.end_ms / 1000).toFixed(1)}s`).join('，')}</div>`
      : '';
    box.innerHTML = `
      <div class="inspect-card">
        <div class="inspect-main">
          <div class="inspect-head">
            <span class="inspect-term">质检结论</span>
            <span class="inspect-tag${badgeCls}">${qc.status === 'pass' ? '✅ 达标' : '⚠ 建议优化'}</span>
          </div>
          <div class="inspect-desc">${escapeHtml(qc.summary || '')}</div>
          <div class="inspect-ctx">综合响度：<b>${qc.integrated_lufs ?? '—'} LUFS</b> · 真峰值：<b>${qc.true_peak_db ?? '—'} dBTP</b> · 长静音：<b>${(qc.long_silences || []).length} 处</b></div>
          ${silHtml}
        </div>
      </div>
    `;
  }

  function initV35() {
    // 1. 文本 ↔ 剧本分镜双向切换
    $('#editorViewSwitch')?.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-eview]');
      if (!btn) return;
      const mode = btn.dataset.eview;
      $$('#editorViewSwitch button').forEach((b) => b.classList.toggle('active', b === btn));
      const isScript = mode === 'script';
      $('#editorWrap')?.classList.toggle('hidden', isScript);
      $('#scriptStudioView')?.classList.toggle('hidden', !isScript);
      if (isScript) {
        scriptBlocksV35 = parseTextToScriptBlocksV35(textArea.value);
        renderScriptCardsV35();
      }
    });
    $('#scriptAddLineBtn')?.addEventListener('click', () => {
      scriptBlocksV35.push({ voice: '默认声音', text: '' });
      renderScriptCardsV35();
    });
    $('#scriptAddSfxBtn')?.addEventListener('click', () => {
      scriptBlocksV35.push({ voice: '默认声音', text: '[音效:叮咚]' });
      syncScriptBlocksToTextAreaV35();
      renderScriptCardsV35();
    });

    // 2. ASR 录音转稿
    const closeAsr = () => closeStudioModal('#asrMask', '#asrModal');
    $('#asrImportBtn')?.addEventListener('click', async () => {
      openStudioModal('#asrMask', '#asrModal');
      try {
        const cfg = await api('/api/asr/config');
        if ($('#asrBaseUrlInput')) $('#asrBaseUrlInput').value = cfg.base_url || '';
        if ($('#asrModelInput')) $('#asrModelInput').value = cfg.model || '';
        if ($('#asrApiKeyInput')) $('#asrApiKeyInput').value = cfg.api_key || '';
        if ($('#asrRemoveFillersToggle')) $('#asrRemoveFillersToggle').checked = cfg.remove_fillers !== false;
      } catch (_) { /* ignore */ }
    });
    $('#closeAsr')?.addEventListener('click', closeAsr);
    $('#asrMask')?.addEventListener('click', closeAsr);
    $('#asrSaveBtn')?.addEventListener('click', async () => {
      try {
        await api('/api/asr/config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            base_url: ($('#asrBaseUrlInput')?.value || '').trim(),
            model: ($('#asrModelInput')?.value || '').trim(),
            api_key: ($('#asrApiKeyInput')?.value || '').trim(),
            remove_fillers: !!$('#asrRemoveFillersToggle')?.checked,
          }),
        });
        toast('ASR 接口配置已保存');
      } catch (err) {
        toast('保存失败：' + err.message, true);
      }
    });
    $('#asrStartBtn')?.addEventListener('click', async () => {
      const file = ($('#asrFileInput')?.files || [])[0];
      if (!file) {
        toast('请先选择音视频文件', true);
        return;
      }
      const btn = $('#asrStartBtn');
      btn.disabled = true;
      btn.textContent = '⏳ 正在抽音并转写…';
      const form = new FormData();
      form.append('file', file);
      try {
        const res = await api('/api/asr/transcribe', { method: 'POST', body: form });
        textArea.value = res.text || '';
        textArea.dispatchEvent(new Event('input', { bubbles: true }));
        if (res.suggested_name && $('#filenameInput')) $('#filenameInput').value = res.suggested_name;
        updateStats();
        closeAsr();
        toast(`转写完成，共 ${res.char_count || 0} 字，已载入编辑区`);
      } catch (err) {
        toast('转写失败：' + err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = '🚀 开始转写并载入编辑区';
      }
    });

    // 3. 一键工作流流水线
    const closeWf = () => closeStudioModal('#workflowsMask', '#workflowsModal');
    $('#workflowsBtn')?.addEventListener('click', () => {
      $('#topMoreMenu')?.classList.add('hidden');
      openStudioModal('#workflowsMask', '#workflowsModal');
      loadWorkflowsV35();
    });
    $('#closeWorkflows')?.addEventListener('click', closeWf);
    $('#workflowsMask')?.addEventListener('click', closeWf);

    // 4. 连载项目空间
    const closeProj = () => closeStudioModal('#projectsMask', '#projectsModal');
    $('#projectsBtn')?.addEventListener('click', () => {
      $('#topMoreMenu')?.classList.add('hidden');
      openStudioModal('#projectsMask', '#projectsModal');
      loadProjectsV35();
    });
    $('#closeProjects')?.addEventListener('click', closeProj);
    $('#projectsMask')?.addEventListener('click', closeProj);
    $('#projCreateBtn')?.addEventListener('click', async () => {
      const name = ($('#projNameInput')?.value || '').trim();
      if (!name) {
        toast('请填写项目名称', true);
        return;
      }
      try {
        await api('/api/projects', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name,
            author: ($('#projAuthorInput')?.value || '').trim(),
            base_url: ($('#projBaseUrlInput')?.value || '').trim(),
          }),
        });
        if ($('#projNameInput')) $('#projNameInput').value = '';
        loadProjectsV35();
        toast('连载项目创建成功');
      } catch (err) {
        toast('创建失败：' + err.message, true);
      }
    });

    // 5. 广播级音频质检中心
    const closeQc = () => closeStudioModal('#audioQcMask', '#audioQcModal');
    $('#openAudioQcBtn')?.addEventListener('click', async () => {
      const res = state.currentResult;
      if (!res || !res.audio_filename) {
        toast('请先生成音频后再执行质检', true);
        return;
      }
      openStudioModal('#audioQcMask', '#audioQcModal');
      if ($('#audioQcReport')) $('#audioQcReport').innerHTML = '<p class="muted">正在测量 LUFS 响度、真峰值与异常静音…</p>';
      try {
        const qc = await api(`/api/audio/${encodeURIComponent(res.audio_filename)}/qc`, { method: 'POST' });
        renderQcReportV35(qc);
      } catch (err) {
        if ($('#audioQcReport')) $('#audioQcReport').innerHTML = `<p class="danger-text">质检失败：${escapeHtml(err.message || '')}</p>`;
      }
    });
    $('#closeAudioQc')?.addEventListener('click', closeQc);
    $('#audioQcCancelBtn')?.addEventListener('click', closeQc);
    $('#audioQcMask')?.addEventListener('click', closeQc);
    $('#audioQcFixBtn')?.addEventListener('click', async () => {
      const res = state.currentResult;
      if (!res || !res.audio_filename) return;
      const btn = $('#audioQcFixBtn');
      btn.disabled = true;
      btn.textContent = '⏳ 正在修复响度…';
      try {
        const out = await api(`/api/audio/${encodeURIComponent(res.audio_filename)}/qc-fix`, { method: 'POST' });
        renderQcReportV35(out.qc);
        const player = $('#player');
        if (player && res.audio_url) {
          player.src = `${res.audio_url}?t=${Date.now()}`;
          player.load();
        }
        toast('已修复响度至 -16 LUFS 广播标准');
      } catch (err) {
        toast('修复失败：' + err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = '🔧 一键修复响度至 -16 LUFS';
      }
    });
  }

  init();
})();
