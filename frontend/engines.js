/* ============================================================
   V3.0：可插拔语音引擎设置中心 & 真人声音克隆工作台
   独立零构建模块（通过 <script src="/engines.js?v=3.0.0" defer> 加载）
   ============================================================ */
(function () {
  'use strict';

  const $ = (sel) => document.querySelector(sel);
  const esc = (s) =>
    String(s ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');

  const engineState = {
    activeEngine: 'edge',
    engines: [],
    selectedId: 'edge',
    clonedVoices: [],
  };

  async function requestJson(url, options) {
    const resp = await fetch(url, options);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || `请求失败（${resp.status}）`);
    }
    return data;
  }

  function notifyEngineChanged() {
    window.dispatchEvent(new CustomEvent('doc2audio:engine-changed', {
      detail: { activeEngine: engineState.activeEngine },
    }));
  }

  function showNotice(text, isError) {
    const el = $('#engineNotice');
    if (!el) return;
    el.textContent = text || '';
    el.classList.toggle('is-error', Boolean(isError));
    el.classList.toggle('hidden', !text);
  }

  function updateEnginePill() {
    const label = $('#enginePillLabel');
    if (!label) return;
    const active = engineState.engines.find((e) => e.id === engineState.activeEngine);
    if (!active) {
      label.textContent = '⚙ 引擎';
      return;
    }
    const shortName =
      active.id === 'edge'
        ? 'Edge 神经语音'
        : active.id === 'openai_compat'
          ? 'OpenAI 兼容'
          : '本地 HTTP';
    label.textContent = `⚙ ${shortName}`;
  }

  function renderEngineList() {
    const list = $('#engineList');
    if (!list) return;
    list.innerHTML = '';
    engineState.engines.forEach((eng) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'engine-item' + (eng.id === engineState.selectedId ? ' active' : '');
      const cap = eng.capabilities || {};
      const badge = eng.active ? '<span class="engine-badge">当前</span>' : '';
      const modeTag = cap.offline ? '离线/内网' : '在线';
      btn.innerHTML = `
        <div class="engine-item-top">
          <strong>${esc(eng.name)}</strong>${badge}
        </div>
        <div class="engine-item-sub">${esc(modeTag)} · ${cap.supports_voice_cloning ? '支持克隆' : '预置音色'}</div>`;
      btn.addEventListener('click', () => {
        engineState.selectedId = eng.id;
        renderEngineList();
        renderEngineDetail();
      });
      list.appendChild(btn);
    });
  }

  function renderEngineDetail() {
    const box = $('#engineDetail');
    if (!box) return;
    const eng = engineState.engines.find((e) => e.id === engineState.selectedId);
    if (!eng) {
      box.innerHTML = '<div class="empty-state">请选择左侧语音引擎</div>';
      return;
    }
    const cfg = eng.config || {};
    const cap = eng.capabilities || {};
    const isEdge = eng.id === 'edge';
    const isOpenAI = eng.id === 'openai_compat';
    const isLocal = eng.id === 'local_http';

    box.innerHTML = `
      <div class="engine-detail-head">
        <div>
          <h4>${esc(eng.name)}</h4>
          <p class="muted">${esc(eng.description || '')}</p>
        </div>
        <button class="btn btn-primary btn-sm" id="engineActivateBtn" type="button" ${eng.active ? 'disabled' : ''}>
          ${eng.active ? '✓ 当前生效' : '切换为此引擎'}
        </button>
      </div>
      <div class="engine-caps">
        <span class="format-badge">${cap.offline ? '支持离线' : '需联网'}</span>
        <span class="format-badge">${cap.supports_word_boundary ? '原生词级时间戳' : '自动句级对齐'}</span>
        <span class="format-badge">${cap.supports_voice_cloning ? '支持声音克隆' : '标准音色'}</span>
        <span class="format-badge">${cap.supports_pitch ? '支持音高/音量' : '仅语速'}</span>
      </div>
      <div class="engine-form">
        ${isEdge ? '' : `
          <label class="engine-field">
            <span>服务地址 (Base URL)</span>
            <input type="text" id="engBaseUrl" value="${esc(cfg.base_url || '')}" placeholder="http://127.0.0.1:9880" />
          </label>
        `}
        ${isOpenAI ? `
          <label class="engine-field">
            <span>模型名 (Model)</span>
            <input type="text" id="engModel" value="${esc(cfg.model || 'kokoro')}" />
          </label>
          <label class="engine-field">
            <span>默认音色 (Voice)</span>
            <input type="text" id="engDefaultVoice" value="${esc(cfg.default_voice || 'zf_xiaoxiao')}" />
          </label>
        ` : ''}
        ${isLocal ? `
          <label class="engine-field">
            <span>协议预设</span>
            <select id="engPreset">
              <option value="indextts"${cfg.preset === 'indextts' ? ' selected' : ''}>IndexTTS API</option>
              <option value="cosyvoice"${cfg.preset === 'cosyvoice' ? ' selected' : ''}>CosyVoice API</option>
              <option value="custom"${cfg.preset === 'custom' ? ' selected' : ''}>自定义 JSON</option>
            </select>
          </label>
          <label class="engine-field">
            <span>接口路径 (Endpoint)</span>
            <input type="text" id="engEndpoint" value="${esc(cfg.endpoint || '/tts')}" />
          </label>
          <label class="engine-field" id="engBodyTemplateWrap" style="grid-column: 1 / -1;${cfg.preset === 'custom' ? '' : ' display:none;'}">
            <span>自定义 JSON 请求模板（支持 {text} / {voice} / {speed} / {reference_audio} / {reference_text}）</span>
            <textarea id="engBodyTemplate" rows="3" placeholder='{"text":"{text}","voice":"{voice}","speed":"{speed}"}'>${esc(cfg.body_template || '')}</textarea>
          </label>
        ` : ''}
        ${isEdge ? '' : `
          <label class="engine-field">
            <span>API Key（可选，仅存本机）</span>
            <input type="password" id="engApiKey" value="" placeholder="${cfg.has_api_key ? esc(cfg.api_key_masked || '已保存') : '留空表示无需密钥'}" />
          </label>
        `}
        <label class="engine-field">
          <span>并发数（本地 GPU 建议 1~2）</span>
          <input type="number" id="engConcurrency" min="1" max="16" value="${Number(cfg.concurrency || cap.max_concurrency || 2)}" />
        </label>
      </div>
      <div class="engine-actions">
        <button class="btn btn-ghost btn-sm" id="enginePreviewBtn" type="button">🔊 试听一句</button>
        <button class="btn btn-ghost btn-sm" id="engineTestBtn" type="button">🔌 测试连接</button>
        <button class="btn btn-primary btn-sm" id="engineSaveBtn" type="button">💾 保存配置</button>
      </div>`;

    $('#engPreset')?.addEventListener('change', (ev) => {
      const wrap = $('#engBodyTemplateWrap');
      if (wrap) wrap.style.display = ev.target.value === 'custom' ? '' : 'none';
    });

    const activateBtn = $('#engineActivateBtn');
    if (activateBtn && !eng.active) {
      activateBtn.addEventListener('click', async () => {
        try {
          const data = await requestJson('/api/engines/active', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ engine_id: eng.id }),
          });
          applyEnginesState(data);
          notifyEngineChanged();
          showNotice(`已切换为「${eng.name}」`);
        } catch (err) {
          showNotice(err.message, true);
        }
      });
    }

    $('#enginePreviewBtn')?.addEventListener('click', async () => {
      showNotice('正在生成试听音频…');
      try {
        const resp = await fetch(`/api/engines/${encodeURIComponent(eng.id)}/preview`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: '你好，这是一段语音引擎试听。' }),
        });
        if (!resp.ok) {
          const errData = await resp.json().catch(() => ({}));
          throw new Error(errData.detail || `试听失败（${resp.status}）`);
        }
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        audio.onended = () => URL.revokeObjectURL(url);
        await audio.play();
        showNotice(`正在试听「${eng.name}」`);
      } catch (err) {
        showNotice(err.message, true);
      }
    });

    $('#engineSaveBtn')?.addEventListener('click', async () => {
      const payload = {
        concurrency: Number($('#engConcurrency')?.value || 2),
      };
      if ($('#engBaseUrl')) payload.base_url = $('#engBaseUrl').value.trim();
      if ($('#engModel')) payload.model = $('#engModel').value.trim();
      if ($('#engDefaultVoice')) payload.default_voice = $('#engDefaultVoice').value.trim();
      if ($('#engPreset')) payload.preset = $('#engPreset').value;
      if ($('#engEndpoint')) payload.endpoint = $('#engEndpoint').value.trim();
      if ($('#engBodyTemplate')) payload.body_template = $('#engBodyTemplate').value.trim();
      const rawKey = $('#engApiKey')?.value;
      if (rawKey) payload.api_key = rawKey.trim();
      try {
        const res = await requestJson(`/api/engines/${encodeURIComponent(eng.id)}/config`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        applyEnginesState(res.state);
        notifyEngineChanged();
        showNotice(`已保存「${eng.name}」配置`);
      } catch (err) {
        showNotice(err.message, true);
      }
    });

    $('#engineTestBtn')?.addEventListener('click', async () => {
      showNotice('正在检测连接…');
      try {
        const res = await requestJson(`/api/engines/${encodeURIComponent(eng.id)}/health`, {
          method: 'POST',
        });
        if (res.ok) {
          showNotice(`连接正常 · 延迟 ${res.latency_ms ?? 0} ms`);
        } else {
          showNotice(res.error || '连接不可用', true);
        }
      } catch (err) {
        showNotice(err.message, true);
      }
    });
  }

  function renderClonedVoices() {
    const list = $('#clonedVoicesList');
    if (!list) return;
    if (!engineState.clonedVoices.length) {
      list.innerHTML = '<div class="empty-state" style="padding:12px;">暂无克隆声音，上传 6~15 秒干净人声即可添加。</div>';
      return;
    }
    list.innerHTML = '';
    engineState.clonedVoices.forEach((v) => {
      const row = document.createElement('div');
      row.className = 'cloned-item';
      const durSec = ((v.duration_ms || 0) / 1000).toFixed(1);
      row.innerHTML = `
        <div class="cloned-meta">
          <strong>${esc(v.name)}</strong>
          <span class="muted">${esc(v.gender_label || '克隆')} · ${durSec}s</span>
        </div>
        <div class="cloned-ops">
          <audio controls preload="none" src="${esc(v.sample_url)}"></audio>
          <button class="btn btn-chip danger-text" data-del="${esc(v.id)}" type="button">删除</button>
        </div>`;
      row.querySelector('[data-del]')?.addEventListener('click', async () => {
        try {
          await requestJson(`/api/cloned-voices/${encodeURIComponent(v.id)}`, { method: 'DELETE' });
          await loadClonedVoices();
          notifyEngineChanged();
          showNotice(`已删除「${v.name}」`);
        } catch (err) {
          showNotice(err.message, true);
        }
      });
      list.appendChild(row);
    });
  }

  function applyEnginesState(data) {
    if (!data) return;
    engineState.activeEngine = data.active_engine || 'edge';
    engineState.engines = Array.isArray(data.engines) ? data.engines : [];
    if (!engineState.engines.some((e) => e.id === engineState.selectedId)) {
      engineState.selectedId = engineState.activeEngine;
    }
    updateEnginePill();
    renderEngineList();
    renderEngineDetail();
  }

  async function loadEngines() {
    try {
      const data = await requestJson('/api/engines');
      applyEnginesState(data);
    } catch (_) {
      /* 静默降级 */
    }
  }

  async function loadClonedVoices() {
    try {
      const data = await requestJson('/api/cloned-voices');
      engineState.clonedVoices = Array.isArray(data.voices) ? data.voices : [];
      renderClonedVoices();
    } catch (_) {
      /* 静默降级 */
    }
  }

  function openModal() {
    $('#engineMask')?.classList.remove('hidden');
    $('#engineModal')?.classList.remove('hidden');
    showNotice('');
    loadEngines();
    loadClonedVoices();
  }

  function closeModal() {
    $('#engineMask')?.classList.add('hidden');
    $('#engineModal')?.classList.add('hidden');
  }

  function init() {
    const pill = $('#enginePillBtn');
    if (!pill) return;
    pill.addEventListener('click', openModal);
    $('#closeEngineModal')?.addEventListener('click', closeModal);
    $('#engineMask')?.addEventListener('click', closeModal);

    $('#cloneUploadForm')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fileInput = $('#cloneFileInput');
      const nameInput = $('#cloneNameInput');
      const file = fileInput?.files?.[0];
      const name = (nameInput?.value || '').trim();
      if (!file || !name) {
        showNotice('请填写声音名称并选择参考音频文件', true);
        return;
      }
      const form = new FormData();
      form.append('file', file);
      form.append('name', name);
      form.append('gender', $('#cloneGenderSelect')?.value || 'neutral');
      form.append('prompt_text', ($('#clonePromptInput')?.value || '').trim());
      try {
        await requestJson('/api/cloned-voices', { method: 'POST', body: form });
        fileInput.value = '';
        nameInput.value = '';
        if ($('#clonePromptInput')) $('#clonePromptInput').value = '';
        await loadClonedVoices();
        notifyEngineChanged();
        showNotice(`已添加克隆声音「${name}」`);
      } catch (err) {
        showNotice(err.message, true);
      }
    });

    loadEngines();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
