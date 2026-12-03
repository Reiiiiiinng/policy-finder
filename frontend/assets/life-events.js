/* 家庭生活事件页（V4.0）。数据流：事件台账 CRUD → 事件确认 → 规则引擎影响分析。
   所有写操作走同源业务 API（幂等 operationId）；失败时保留用户输入，不伪造成功。 */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const state = { members: [], member: null, events: [], registry: [], sources: {}, busy: false };

  const show = (node, message, isError) => {
    node.textContent = message || '';
    node.classList.toggle('le-error', Boolean(isError));
  };

  const escapeHtml = value => String(value ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

  const fmtDate = ts => {
    if (!ts) return '';
    const date = new Date(ts);
    return isNaN(date) ? '' : date.toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric' });
  };

  async function loadMembers() {
    try {
      state.members = await window.PFBusiness.members();
    } catch (error) {
      $('memberNote').textContent = '后续服务未启用或暂不可用：' + (error.message || '请稍后重试');
      return false;
    }
    const select = $('memberSelect');
    select.innerHTML = state.members.map(member =>
      `<option value="${escapeHtml(member.id)}">${escapeHtml(member.name)}（${escapeHtml(member.relation)}）</option>`).join('');
    const preferred = new URLSearchParams(location.search).get('member');
    if (preferred && state.members.some(member => member.id === preferred)) select.value = preferred;
    state.member = select.value || null;
    return Boolean(state.member);
  }

  function paintRegistry(listing) {
    state.registry = listing.eventTypes || [];
    state.sources = listing.sources || {};
    $('eventType').innerHTML = state.registry.map(item =>
      `<option value="${escapeHtml(item.type)}">${escapeHtml(item.label)}</option>`).join('');
  }

  function eventCard(event) {
    const confirmed = event.userConfirmed
      ? '<span class="le-badge le-confirmed">已确认</span>'
      : '<span class="le-badge le-unconfirmed">待确认</span>';
    const meta = [
      event.occurredAt ? `发生时间 ${escapeHtml(event.occurredAt)}` : '',
      event.region ? `涉及地区 ${escapeHtml(event.region)}` : '',
      `来源：${escapeHtml(event.sourceLabel)}`,
      `记录于 ${fmtDate(event.createdAt)}`,
    ].filter(Boolean).join(' · ');
    const actions = event.withdrawnAt
      ? `<button type="button" class="le-btn" data-action="restore" data-id="${escapeHtml(event.id)}">恢复</button>`
      : `<button type="button" class="le-btn" data-action="confirm" data-id="${escapeHtml(event.id)}"
           aria-pressed="${event.userConfirmed}">${event.userConfirmed ? '取消确认' : '确认此事件'}</button>
         <button type="button" class="le-btn" data-action="edit" data-id="${escapeHtml(event.id)}">修改描述</button>
         <button type="button" class="le-btn le-danger" data-action="withdraw" data-id="${escapeHtml(event.id)}">撤销</button>`;
    return `<article class="le-event" data-event="${escapeHtml(event.id)}" data-revision="${Number(event.revision) || 0}">
      <div class="le-event-head">
        <span class="le-event-type">${escapeHtml(event.eventTypeLabel)}</span>
        ${event.withdrawnAt ? '<span class="le-badge">已撤销</span>' : confirmed}
      </div>
      <p class="le-event-desc">${escapeHtml(event.description)}</p>
      <p class="le-event-meta">${meta}</p>
      <div class="le-event-actions">${actions}</div>
      <div class="le-edit-slot"></div>
    </article>`;
  }

  function paintEvents() {
    const active = state.events.filter(event => !event.withdrawnAt);
    const withdrawn = state.events.filter(event => event.withdrawnAt);
    $('eventCount').textContent = `${active.length} 条有效`;
    $('eventList').innerHTML = active.map(eventCard).join('');
    $('eventEmpty').hidden = active.length > 0;
    $('withdrawnBox').hidden = withdrawn.length === 0;
    $('withdrawnList').innerHTML = withdrawn.map(eventCard).join('');
  }

  async function loadEvents() {
    if (!state.member) return;
    $('eventList').setAttribute('aria-busy', 'true');
    try {
      const query = state.member ? `v40/events?memberId=${encodeURIComponent(state.member)}` : 'v40/events';
      const listing = await window.PFBusiness.request(query);
      state.events = listing.events || [];
      paintRegistry(listing);
      paintEvents();
    } catch (error) {
      show($('formStatus'), '事件读取失败：' + (error.message || '请稍后重试'), true);
    } finally {
      $('eventList').setAttribute('aria-busy', 'false');
    }
  }

  function resetForm() {
    $('eventDesc').value = '';
    $('eventDate').value = '';
    $('eventRegion').value = '';
    $('eventType').value = state.registry[0]?.type || '';
  }

  async function submitEvent(formEvent) {
    formEvent.preventDefault();
    const description = $('eventDesc').value.trim();
    if (!description) {
      show($('formStatus'), '请先写一句话描述发生了什么。', true);
      $('eventDesc').focus();
      return;
    }
    const body = {
      memberId: state.member,
      eventType: $('eventType').value,
      description,
      source: 'user_stated',
      occurredAt: $('eventDate').value || null,
      region: $('eventRegion').value || null,
      relatedFields: (state.registry.find(item => item.type === $('eventType').value) || {}).fields || [],
    };
    $('saveEvent').disabled = true;
    show($('formStatus'), '正在保存…');
    try {
      await window.PFBusiness.write('v40/events', body);
      show($('formStatus'), '已保存。这条事件目前是「用户陈述」，需要您确认后才会用于权益分析。');
      resetForm();
      await loadEvents();
    } catch (error) {
      show($('formStatus'), '保存失败：' + (error.message || '请稍后重试'), true);
    } finally {
      $('saveEvent').disabled = false;
    }
  }

  function startEdit(article, event) {
    const slot = article.querySelector('.le-edit-slot');
    if (slot.querySelector('textarea')) { slot.innerHTML = ''; return; }
    slot.innerHTML = `<div class="le-edit-row">
      <textarea maxlength="500" aria-label="修改事件描述">${escapeHtml(event.description)}</textarea>
      <button type="button" class="le-btn" data-action="save-edit" data-id="${escapeHtml(event.id)}">保存修改</button>
      <button type="button" class="le-btn" data-action="cancel-edit">取消</button>
    </div>`;
    slot.querySelector('textarea').focus();
  }

  async function handleListClick(click) {
    const button = click.target.closest('button[data-action]');
    if (!button) return;
    const id = button.dataset.id;
    const event = state.events.find(row => row.id === id);
    const article = button.closest('.le-event');
    const action = button.dataset.action;
    if (action === 'edit') return startEdit(article, event);
    if (action === 'cancel-edit') { article.querySelector('.le-edit-slot').innerHTML = ''; return; }
    if (action === 'save-edit') {
      const text = article.querySelector('textarea').value.trim();
      if (!text) return;
      button.disabled = true;
      try {
        await window.PFBusiness.write(`v40/events/${encodeURIComponent(id)}`,
          { description: text, expectedRevision: Number(article.dataset.revision) || undefined });
        await loadEvents();
      } catch (error) {
        show($('formStatus'), '修改失败：' + (error.message || '请稍后重试'), true);
        button.disabled = false;
      }
      return;
    }
    button.disabled = true;
    try {
      if (action === 'confirm') {
        await window.PFBusiness.write(`v40/events/${encodeURIComponent(id)}/confirm`,
          { userConfirmed: !event.userConfirmed });
      } else if (action === 'withdraw') {
        await window.PFBusiness.write(`v40/events/${encodeURIComponent(id)}/withdraw`, { action: 'withdraw' });
      } else if (action === 'restore') {
        await window.PFBusiness.write(`v40/events/${encodeURIComponent(id)}/withdraw`, { action: 'restore' });
      }
      await loadEvents();
    } catch (error) {
      show($('formStatus'), '操作未完成：' + (error.message || '请稍后重试'), true);
      button.disabled = false;
    }
  }

  const TIER_CLASS = { '强相关': 'le-tier-strong', '可能相关': 'le-tier-possible', '待确认': 'le-tier-tentative' };
  const CONDITION_STATE = { met: '已满足', unmet: '不满足', unknown: '待确认' };
  const CONDITION_CLASS = { met: 'le-cond-met', unmet: 'le-cond-unmet', unknown: 'le-cond-unknown' };

  function resultCard(result) {
    const hitEvents = (result.hit_event_labels || []).filter(Boolean);
    const evidence = result.evidence || {};
    const basis = Array.isArray(evidence.profile_basis) ? evidence.profile_basis : [];
    const conditions = Array.isArray(evidence.policy_conditions) ? evidence.policy_conditions : [];
    const shownConditions = conditions.filter(item => !item.is_threshold);
    const unknownCount = shownConditions.filter(item => (item.state || 'unknown') === 'unknown').length;
    const unmetCount = shownConditions.filter(item => item.state === 'unmet').length;
    const citation = evidence.citation || {};
    const validity = result.validity || {};
    const pending = result.missing_information || [];
    const materials = Array.isArray(result.materials) ? result.materials : [];
    const validityText = validity.status === 'active'
      ? `有效（${validity.effective_from ? validity.effective_from + ' 起' : ''}${validity.expires_at ? '，至 ' + validity.expires_at : ''}）`
      : (validity.message || '时效待核验');
    const materialButtons = materials.length
      ? `<p class="le-source">所需材料：${materials.map(item => {
          const name = typeof item === 'string' ? item : (item.item || '');
          if (!name) return '';
          const ref = (typeof item === 'object' && item.source_ref)
            ? ` title="依据：${escapeHtml(item.source_ref)}"` : '';
          return `<button type="button" class="le-btn" data-add-material="${escapeHtml(name)}"
            data-material-purpose="${escapeHtml(result.policy_name)}"${ref}>+ ${escapeHtml(name)}</button>`;
        }).filter(Boolean).join(' ')}</p>`
      : '';
    const conditionRows = shownConditions.map(item => {
      const state = CONDITION_STATE[item.state || 'unknown'] || '待确认';
      const cls = CONDITION_CLASS[item.state || 'unknown'] || 'le-cond-unknown';
      const detail = [item.evidence, item.source_ref].filter(Boolean).map(escapeHtml).join(' · ');
      return `<li><span class="le-cond-state ${cls}">${state}</span>
        <span class="le-cond-body">${escapeHtml(item.label || '')}${detail ? '：' + detail : ''}</span></li>`;
    }).join('');
    const nextStep = unmetCount
      ? '存在不满足的条件：建议暂缓办理，可向主管部门咨询替代路径。'
      : unknownCount
        ? `下一步：先确认上列 ${unknownCount} 项待确认条件，再进行办理准备。`
        : '所示条件均已满足，可进入办理准备或向主管部门咨询。';
    return `<article class="le-result">
      <div class="le-result-head">
        <h3>${escapeHtml(result.policy_name)}</h3>
        <span class="le-tier ${TIER_CLASS[result.tier] || 'le-tier-tentative'}">${escapeHtml(result.tier || result.status || '')}</span>
      </div>
      <p class="le-meta">${escapeHtml(result.category || '')} · 有效状态：${escapeHtml(validityText)}</p>
      ${hitEvents.length ? `<p class="le-hit-events">关联生活事件：${hitEvents.map(escapeHtml).join('、')}</p>` : ''}
      ${(result.matched_scenes || []).length ? `<p class="le-hit-events">命中的生活场景：${result.matched_scenes.map(escapeHtml).join('、')}</p>` : ''}
      ${basis.length ? `<dl class="le-evidence"><dt>画像依据</dt><dd>${basis.map(item =>
        escapeHtml(item.label || item.text || '')).join('；')}</dd></dl>` : ''}
      ${conditionRows ? `<ul class="le-conditions">${conditionRows}</ul>` : ''}
      ${citation.quote ? `<p class="le-source">条款引用：${escapeHtml(citation.quote)}</p>` : ''}
      ${pending.length ? `<p class="le-pending">还需确认：${pending.map(escapeHtml).join('；')}</p>` : ''}
      ${materialButtons}
      <p class="le-next">${escapeHtml(nextStep)}</p>
      <p class="le-source">依据：${escapeHtml(result.source_department || '')}
        ${result.source_document_no ? escapeHtml(result.source_document_no) : ''}
        ${result.source_status === 'verified' ? '（来源已核验）' : '（来源待核验）'}
        ${result.source_official_url ? ` <a href="${escapeHtml(result.source_official_url)}" target="_blank" rel="noopener noreferrer">查看官方原文</a>` : ''}
      </p>
      <p class="le-source"><a href="policy.html?id=${encodeURIComponent(result.policy_id)}">查看政策详情与核验状态 →</a></p>
    </article>`;
  }

  async function runImpact() {
    if (!state.member) return;
    const ageRaw = $('impactAge').value.trim();
    const body = {
      memberId: state.member,
      region: $('impactRegion').value,
      scope: 'confirmed',
      age: ageRaw ? Number(ageRaw) : null,
    };
    if (body.age !== null && (!Number.isInteger(body.age) || body.age < 0 || body.age > 120)) {
      show($('impactStatus'), '年龄须为 0 至 120 的整数。', true);
      return;
    }
    $('runImpact').disabled = true;
    $('impactResults').setAttribute('aria-busy', 'true');
    show($('impactStatus'), '正在按已确认事件核对政策…');
    try {
      const response = await fetch('/api/followup/v40/events/impact', {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json', 'X-PF-Local': '1' },
        body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || '分析未完成，请稍后重试。');
      paintImpact(data);
      show($('impactStatus'), '');
    } catch (error) {
      show($('impactStatus'), error.message || '分析未完成，请稍后重试。', true);
      $('impactResults').innerHTML = '';
      $('impactScenes').innerHTML = '';
    } finally {
      $('runImpact').disabled = false;
      $('impactResults').setAttribute('aria-busy', 'false');
    }
  }

  function paintImpact(data) {
    const member = state.members.find(item => item.id === state.member);
    $('impactScenes').innerHTML = (data.scenes || []).map(scene =>
      `<span class="le-chip">${escapeHtml(scene)}</span>`).join('');
    const results = data.results || [];
    $('impactResults').innerHTML =
      (member ? `<p class="le-meta">以下推荐对象：${escapeHtml(member.name)}（仅使用该成员的已确认事件）</p>` : '')
      + results.map(resultCard).join('');
    $('impactEmpty').hidden = results.length > 0;
    if (!data.scenes || !data.scenes.length) {
      show($('impactStatus'), '还没有已确认的事件：请先在上方确认至少一条生活事件。', true);
    }
  }

  async function loadMaterials() {
    if (!state.member) return;
    $('materialList').setAttribute('aria-busy', 'true');
    try {
      const listing = await window.PFBusiness.request(
        `v40/materials?memberId=${encodeURIComponent(state.member)}`);
      const materials = listing.materials || [];
      $('materialList').innerHTML = materials.map(material => `
        <article class="le-event" data-material="${escapeHtml(material.id)}">
          <div class="le-event-head">
            <span class="le-event-type">${escapeHtml(material.name)}</span>
            <span class="le-badge ${material.prepared ? 'le-confirmed' : 'le-unconfirmed'}">
              ${material.prepared ? '已准备' : '未准备'}</span>
            ${material.needsUpdate ? '<span class="le-badge le-unconfirmed">需要更新</span>' : ''}
            ${material.taskIds.length ? `<span class="le-badge">已被 ${material.taskIds.length} 个事项引用</span>` : ''}
          </div>
          ${material.purpose ? `<p class="le-event-desc">${escapeHtml(material.purpose)}</p>` : ''}
          <div class="le-event-actions">
            <button type="button" class="le-btn" data-material-action="toggle-prepared"
              data-id="${escapeHtml(material.id)}" data-prepared="${material.prepared}">${material.prepared ? '标记未准备' : '标记已准备'}</button>
            <button type="button" class="le-btn" data-material-action="toggle-update"
              data-id="${escapeHtml(material.id)}" data-needs-update="${material.needsUpdate}">${material.needsUpdate ? '取消更新标记' : '标记需要更新'}</button>
          </div>
        </article>`).join('');
      $('materialEmpty').hidden = materials.length > 0;
    } catch (error) {
      show($('materialStatus'), '材料读取失败：' + (error.message || '请稍后重试'), true);
    } finally {
      $('materialList').setAttribute('aria-busy', 'false');
    }
  }

  async function submitMaterial(formEvent) {
    formEvent.preventDefault();
    const name = $('materialName').value.trim();
    if (!name) {
      show($('materialStatus'), '请填写材料名称。', true);
      return;
    }
    $('saveMaterial').disabled = true;
    try {
      await window.PFBusiness.write('v40/materials', {
        memberId: state.member,
        name,
        purpose: $('materialPurpose').value.trim() || null,
        prepared: false,
      });
      $('materialName').value = '';
      $('materialPurpose').value = '';
      show($('materialStatus'), '已添加。该材料属于当前成员，其他成员的事项不能引用。');
      await loadMaterials();
    } catch (error) {
      show($('materialStatus'), '添加失败：' + (error.message || '请稍后重试'), true);
    } finally {
      $('saveMaterial').disabled = false;
    }
  }

  async function handleMaterialClick(click) {
    const add = click.target.closest('button[data-add-material]');
    if (add) {
      const name = add.dataset.addMaterial;
      if (!name) return;
      add.disabled = true;
      try {
        await window.PFBusiness.write('v40/materials', {
          memberId: state.member,
          name,
          purpose: add.dataset.materialPurpose || null,
        });
        show($('materialStatus'), `已把「${name}」加入 ${state.members.find(m => m.id === state.member)?.name || ''} 的材料清单。`);
        await loadMaterials();
      } catch (error) {
        show($('materialStatus'), '加入清单失败：' + (error.message || '请稍后重试'), true);
        add.disabled = false;
      }
      return;
    }
    const button = click.target.closest('button[data-material-action]');
    if (!button) return;
    const id = button.dataset.id;
    button.disabled = true;
    try {
      if (button.dataset.materialAction === 'toggle-prepared') {
        await window.PFBusiness.write(`v40/materials/${encodeURIComponent(id)}`,
          { prepared: button.dataset.prepared !== 'true' });
      } else {
        await window.PFBusiness.write(`v40/materials/${encodeURIComponent(id)}`,
          { needsUpdate: button.dataset.needsUpdate !== 'true' });
      }
      await loadMaterials();
    } catch (error) {
      show($('materialStatus'), '操作未完成：' + (error.message || '请稍后重试'), true);
      button.disabled = false;
    }
  }

  /* 语音（渐进增强）：仅在浏览器支持相应原生能力时才显示按钮；
     不支持时保留普通输入与阅读方式，不伪装已实现。 */
  const speech = {
    synthesis: 'speechSynthesis' in window,
    recognition: !!(window.SpeechRecognition || window.webkitSpeechRecognition),
    speaking: false,
  };

  function speakResults() {
    if (!speech.synthesis) return;
    if (speech.speaking) {
      window.speechSynthesis.cancel();
      speech.speaking = false;
      $('speakResults').textContent = '朗读推荐';
      return;
    }
    const text = [...document.querySelectorAll('#impactResults article')].map(article =>
      article.innerText.replace(/\s+/g, ' ').trim()).join('。');
    if (!text) return;
    const utterance = new SpeechSynthesisUtterance(text.slice(0, 800));
    utterance.lang = 'zh-CN';
    utterance.rate = 0.92;
    utterance.onend = () => {
      speech.speaking = false;
      const button = $('speakResults');
      if (button) button.textContent = '朗读推荐';
    };
    window.speechSynthesis.speak(utterance);
    speech.speaking = true;
    $('speakResults').textContent = '停止朗读';
  }

  function startVoiceInput() {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) return;
    const recognition = new Recognition();
    recognition.lang = 'zh-CN';
    recognition.interimResults = false;
    const button = $('voiceInput');
    recognition.onresult = event => {
      const transcript = event.results[0][0].transcript || '';
      const field = $('eventDesc');
      field.value = (field.value ? field.value : '') + transcript;
      show($('formStatus'), '语音已转为文字（仍标记为「用户陈述」）。请核对后再保存。');
    };
    recognition.onerror = () => {
      show($('formStatus'), '语音识别未完成：' + (recognitionErrorText(recognition) || '请改用键盘输入。'), true);
      button.textContent = '语音输入';
      button.disabled = false;
    };
    recognition.onend = () => {
      button.textContent = '语音输入';
      button.disabled = false;
    };
    recognition.start();
    button.textContent = '正在聆听…';
    button.disabled = true;
  }

  const recognitionErrorText = recognition => ({
    'not-allowed': '浏览器未授权麦克风',
    'service-not-allowed': '语音服务不可用',
    'no-speech': '没有听到说话内容',
  }[recognition.error] || '');

  function mountSpeech() {
    if (speech.synthesis) {
      const speakButton = document.createElement('button');
      speakButton.type = 'button';
      speakButton.id = 'speakResults';
      speakButton.className = 'le-btn';
      speakButton.textContent = '朗读推荐';
      speakButton.addEventListener('click', speakResults);
      $('runImpact').insertAdjacentElement('afterend', speakButton);
    }
    if (speech.recognition) {
      const voiceButton = document.createElement('button');
      voiceButton.type = 'button';
      voiceButton.id = 'voiceInput';
      voiceButton.className = 'le-btn';
      voiceButton.textContent = '语音输入';
      voiceButton.addEventListener('click', startVoiceInput);
      $('saveEvent').insertAdjacentElement('afterend', voiceButton);
    }
  }

  async function init() {
    mountSpeech();
    $('eventForm').addEventListener('submit', submitEvent);
    $('runImpact').addEventListener('click', runImpact);
    $('materialForm').addEventListener('submit', submitMaterial);
    $('materialList').addEventListener('click', handleMaterialClick);
    $('impactResults').addEventListener('click', handleMaterialClick);
    ['eventList', 'withdrawnList'].forEach(id =>
      $(id).addEventListener('click', handleListClick));
    $('memberSelect').addEventListener('change', async () => {
      state.member = $('memberSelect').value;
      const url = new URL(location.href);
      url.searchParams.set('member', state.member);
      history.replaceState(null, '', url);
      await loadEvents();
      await loadMaterials();
    });
    if (!(await window.PFBusiness.enabled().then(() => true).catch(() => false))) {
      $('memberNote').textContent = '后续服务未启用（本地预览需 PF_FOLLOWUP_SQLITE=1），事件记录暂不可用。';
      return;
    }
    if (await loadMembers()) {
      await loadEvents();
      await loadMaterials();
    } else $('memberNote').textContent = '还没有家庭成员，请先在「我的」页面添加成员。';
  }

  init();
})();
