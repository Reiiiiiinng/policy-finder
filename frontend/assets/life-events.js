/* 家庭生活事件页（V4.0）。数据流：事件台账 CRUD → 事件确认 → 规则引擎影响分析。
   所有写操作走同源业务 API（幂等 operationId）；失败时保留用户输入，不伪造成功。 */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const state = { members: [], member: null, events: [], registry: [], sources: {}, busy: false, impactSeq: 0, eventQuery: null, valid: null, pending: null };

  const show = (node, message, isError) => {
    node.textContent = message || '';
    node.classList.toggle('le-error', Boolean(isError));
  };

  const inputs = () => ({
    memberId: state.member, region: $('impactRegion').value,
    age: $('impactAge').value === '' ? null : Number($('impactAge').value),
  });
  const matches = result => result && Object.entries(inputs()).every(([k,v]) => result[k] === v)
    && !$('impactAge').validity.badInput;
  const dirtyMessage = '分析条件已变更，请重新分析';
  const pendingInvalidations = new Map();

  function revoke({memberId, queryId}) {
    const existing = pendingInvalidations.get(queryId);
    if (existing?.request) return existing.request;
    const entry = {memberId, queryId};
    pendingInvalidations.set(queryId, entry);
    entry.request = syncInvalidation(entry);
    return entry.request;
  }

  async function syncInvalidation(entry) {
    const {memberId, queryId} = entry;
    try {
      await PFBusiness.request('event-queries/invalidate', {memberId, queryId});
      pendingInvalidations.delete(queryId);
    } catch {
      entry.request = null;
      if (memberId === state.member && pendingInvalidations.has(queryId))
        show($('impactStatus'), dirtyMessage + '。旧查询停用未同步，请联网后重试。', true);
    }
  }

  function changed() {
    const source = state.pending || state.valid || state.eventQuery;
    if (!source) {
      if (new URL(location.href).searchParams.has('query')) {
        clearImpact();
        show($('impactStatus'), dirtyMessage, true);
      }
      return;
    }
    if (matches(source)) return;
    if (state.pending) {
      revoke(state.pending);
      state.eventQuery = null; // 未知是否已写入新版本，下次独立查询
    }
    if (state.valid) revoke(state.valid);
    clearImpact();
    show($('impactStatus'), dirtyMessage, true);
  }

  function activate(data) {
    state.eventQuery = state.valid = {...inputs(), queryId: data.queryId,
      rootId: data.rootId, queryVersion: data.version, eventRefs: data.eventRefs};
    paintImpact(data);
  }

  const clearImpact = (forgetQuery = false) => {
    if (speech.speaking) speakResults();
    state.valid = state.pending = null;
    const url = new URL(location.href);
    url.searchParams.delete('query');
    history.replaceState(null, '', url);
    for (const link of $('impactResults').querySelectorAll('a')) link.removeAttribute('href');
    if (forgetQuery) state.eventQuery = null;
    state.impactSeq += 1;
    $('impactResults').innerHTML = '';
    $('impactScenes').innerHTML = '';
    $('sceneReview').innerHTML = '';
    $('impactEmpty').hidden = true;
    $('runImpact').disabled = false;
    $('impactResults').setAttribute('aria-busy', 'false');
    show($('impactStatus'), '');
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
    $('impactHistory').href = 'query-history.html' + (state.member ? '?member=' + encodeURIComponent(state.member) : '');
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
      const query = state.member
        ? `v40/events?memberId=${encodeURIComponent(state.member)}&includeWithdrawn=1`
        : 'v40/events?includeWithdrawn=1';
      const member = state.member;
      const listing = await window.PFBusiness.request(query);
      if (member !== state.member) return;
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
      clearImpact();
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
        const result = await window.PFBusiness.write(`v40/events/${encodeURIComponent(id)}`,
          { description: text, expectedRevision: Number(article.dataset.revision) || undefined });
        show($('formStatus'), result.message || '内容无实质变化，原确认状态保持有效。');
        clearImpact();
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
      clearImpact();
      await loadEvents();
    } catch (error) {
      show($('formStatus'), '操作未完成：' + (error.message || '请稍后重试'), true);
      button.disabled = false;
    }
  }

  const TIER_CLASS = { '强相关': 'le-tier-strong', '可能相关': 'le-tier-possible', '待确认': 'le-tier-tentative' };
  const CONDITION_STATE = { met: '已满足', unmet: '不满足', failed: '不满足', unknown: '待确认' };
  const CONDITION_CLASS = { met: 'le-cond-met', unmet: 'le-cond-unmet', failed: 'le-cond-unmet', unknown: 'le-cond-unknown' };

  function eventPolicyLink(policyId) {
    const queryId = state.valid?.queryId;
    const from = new URLSearchParams({member: state.member, ...(queryId ? {query: queryId} : {})});
    return 'policy.html?' + new URLSearchParams({id: policyId,
      ...(queryId ? {query: queryId} : {}), member: state.member,
      from: 'life-events.html?' + from.toString()}).toString();
  }

  function resultCard(result) {
    const hitEvents = (result.hit_event_labels || []).filter(Boolean);
    const evidence = result.evidence || {};
    const basis = Array.isArray(evidence.profile_basis) ? evidence.profile_basis : [];
    const conditions = Array.isArray(evidence.policy_conditions) ? evidence.policy_conditions : [];
    const shownConditions = conditions.filter(item => !item.is_threshold);
    const citation = evidence.citation || {};
    const validity = result.validity || {};
    const pending = result.pending_evidence || evidence.pending_evidence || {};
    const userPending = Array.isArray(pending.user_facts) ? pending.user_facts : [];
    const conditionPending = Array.isArray(pending.policy_conditions) ? pending.policy_conditions : [];
    const officialPending = Array.isArray(pending.official_sources) ? pending.official_sources : [];
    const materials = Array.isArray(result.materials) ? result.materials : [];
    const validityText = validity.status === 'active'
      ? `有效（${validity.effective_from ? validity.effective_from + ' 起' : ''}${validity.expires_at ? '，至 ' + validity.expires_at : ''}）`
      : (validity.message || '效力待核验');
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
      const requirement = item.requirement || item.label || '';
      const conditionText = item.label && item.requirement && item.label !== item.requirement
        ? `${item.label}：${item.requirement}` : requirement;
      return `<li><span class="le-cond-state ${cls}">${state}</span>
        <span class="le-cond-body">${escapeHtml(conditionText)}${detail ? '：' + detail : ''}</span></li>`;
    }).join('');
    const pendingList = (title, items, className) => items.length
      ? `<div class="le-pending-group ${className}"><h4>${title}（${items.length} 项）</h4><ul>${items.map(item =>
          `<li>${escapeHtml(item.text || item.label || '')}</li>`).join('')}</ul></div>` : '';
    const fallbackPending = (result.missing_information || []).length + shownConditions.filter(item =>
      ['unknown', 'unmet', 'failed'].includes(item.state || 'unknown')).length;
    const nextStep = result.next_step || (fallbackPending
      ? '仍有用户信息或政策资格条件需要确认，请先完成核对。'
      : '请向主管部门确认适用条件；当前不能据此认定资格。');
    return `<article class="le-result" data-policy-id="${escapeHtml(result.policy_id)}">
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
      ${pendingList('需要您补充或确认', userPending, 'le-user-pending')}
      ${pendingList('政策资格条件待确认', conditionPending, 'le-condition-pending')}
      ${pendingList('政策官方来源待核验', officialPending, 'le-official-pending')}
      ${materialButtons}
      <p class="le-next">${escapeHtml(nextStep)}</p>
      <p class="le-source">依据：${escapeHtml(result.source_department || '')}
        ${result.source_document_no ? escapeHtml(result.source_document_no) : ''}
        ${result.source_status === 'verified' ? '（来源已核验）' : '（来源待核验）'}
        ${result.source_official_url ? ` <a href="${escapeHtml(result.source_official_url)}" target="_blank" rel="noopener noreferrer">查看官方原文</a>` : ''}
      </p>
      <p class="le-source"><a href="${escapeHtml(eventPolicyLink(result.policy_id))}">查看政策详情与核验状态 →</a></p>
    </article>`;
  }

  async function runImpact() {
    if (!state.member) return;
    if (state.pending) return;
    if (state.valid) revoke(state.valid);
    clearImpact();
    const memberId = state.member;
    const seq = state.impactSeq;
    const body = {
      ...inputs(), queryId: crypto.randomUUID(), scope: 'confirmed', eventOnly: true,
    };
    if (!matches(body) || body.age !== null && (!Number.isInteger(body.age) || body.age < 0 || body.age > 120)) {
      show($('impactStatus'), '年龄须为 0 至 120 的整数。', true);
      return;
    }
    if (state.eventQuery?.memberId === memberId) {
      body.previousQueryId = state.eventQuery.queryId;
      body.expectedVersion = state.eventQuery.queryVersion;
    }
    state.pending = body;
    $('runImpact').disabled = true;
    $('impactResults').setAttribute('aria-busy', 'true');
    show($('impactStatus'), '正在按已确认事件核对政策…');
    try {
      const outstanding = [...pendingInvalidations.values()].filter(row => row.memberId === memberId);
      await Promise.all(outstanding.map(revoke));
      if (seq !== state.impactSeq) return;
      if (outstanding.some(row => pendingInvalidations.has(row.queryId))) throw Error('旧查询停用未同步，请联网后重试。');
      const data = await window.PFBusiness.write('event-queries', body);
      if (seq !== state.impactSeq) return;
      if (!matches(body) || data.memberId !== memberId || data.queryId !== body.queryId ||
          data.region !== body.region || (data.profile.age ?? null) !== body.age ||
          !Number.isInteger(data.version) || !Array.isArray(data.eventRefs)) {
        throw Error(dirtyMessage);
      }
      // 分析响应可能在途中被事件修订、其他标签页或新版本淘汰。
      const current = await PFBusiness.query(data.queryId, memberId);
      if (seq !== state.impactSeq) return;
      if (!matches(body) || current.queryId !== data.queryId || current.memberId !== memberId ||
          current.version !== data.version || !current.sourceFreshness?.fresh ||
          current.analysisKind !== 'life_event') throw Error(dirtyMessage);
      activate(data);
      const url = new URL(location.href);
      url.searchParams.set('query', data.queryId);
      history.replaceState(null, '', url);
    } catch (error) {
      if (seq !== state.impactSeq) return;
      revoke(body);
      clearImpact(true);
      show($('impactStatus'), error.message || '分析未完成，请稍后重试。', true);
    } finally {
      if (seq === state.impactSeq) {
        state.pending = null;
        $('runImpact').disabled = false;
        $('impactResults').setAttribute('aria-busy', 'false');
      }
    }
  }

  function paintImpact(data) {
    const member = state.members.find(item => item.id === data.memberId);
    $('impactScenes').innerHTML = (data.scenes || []).map(scene =>
      `<span class="le-chip">${escapeHtml(scene)}</span>`).join('') +
      (data.negatedScenes || []).map(scene => `<span class="le-chip le-negated">已排除：${escapeHtml(scene)}</span>`).join('');
    const review = data.sceneReview || [];
    $('sceneReview').innerHTML = review.length ? `<section class="le-inference-box">
      <h3>系统推断，需要逐项核对</h3><p>这些场景不是已确认事实；确认前不会参与推荐。</p>
      ${review.map(item => `<article class="le-inference" data-scene="${escapeHtml(item.scene)}">
        <strong>${escapeHtml(item.scene)}</strong><span>系统推断 · ${escapeHtml(item.provenance?.ruleVersion || '')}</span>
        <div class="le-event-actions">
          ${item.decision !== 'confirmed' ? `<button type="button" class="le-btn" data-scene-decision="confirmed"
            data-event-id="${escapeHtml(item.eventId)}" data-region="${escapeHtml(item.region)}"
            data-scene-name="${escapeHtml(item.scene)}" data-revision="${item.revision}">符合，确认此项</button>` : ''}
          ${item.decision !== 'rejected' ? `<button type="button" class="le-btn" data-scene-decision="rejected"
            data-event-id="${escapeHtml(item.eventId)}" data-region="${escapeHtml(item.region)}"
            data-scene-name="${escapeHtml(item.scene)}" data-revision="${item.revision}">不符合</button>` : ''}
          ${item.decision !== 'pending' ? `<button type="button" class="le-btn" data-scene-decision="pending"
            data-event-id="${escapeHtml(item.eventId)}" data-region="${escapeHtml(item.region)}"
            data-scene-name="${escapeHtml(item.scene)}" data-revision="${item.revision}">撤回此项决定</button>` : ''}
          <span class="le-badge">当前：${escapeHtml({pending:'待确认',confirmed:'已确认',rejected:'已排除'}[item.decision] || '待确认')}</span>
        </div></article>`).join('')}</section>` : '';
    const results = data.results || [];
    const identity = data.queryId ? `<p class="le-meta" data-event-query="${escapeHtml(data.queryId)}"
      data-root-id="${escapeHtml(data.rootId)}" data-version="${Number(data.version)}">已保存事件分析 · 版本 ${Number(data.version)} · 政策目录 ${escapeHtml(data.catalogueVersion || '')}</p>` : '';
    $('impactResults').innerHTML =
      (member ? `<p class="le-meta">以下推荐对象：${escapeHtml(member.name)}（仅使用该成员的已确认有效事件）</p>` : '')
      + identity + results.map(resultCard).join('');
    $('impactEmpty').hidden = results.length > 0;
    const messages = {
      no_confirmed_events: '还没有已确认的有效事件：请先确认至少一条生活事件。',
      scene_conflict: '不同事件对同一场景存在正负冲突，请核对并修改后再分析。',
      scene_confirmation_required: '有系统推断待逐项确认；确认前不会用于推荐。',
      negated_scenes_excluded: '事件已确认；明确否定的内容已排除，当前没有其他可用于推荐的场景。',
      no_confirmed_scenes: '已确认事件暂无可直接关联的政策场景，可修改描述或记录其他变化。',
      no_matching_policies: '根据当前已确认事实，没有匹配到已收录政策。',
    };
    $('impactEmpty').textContent = messages[data.emptyReason] || '没有匹配到已收录政策。';
    if (data.emptyReason) show($('impactStatus'), messages[data.emptyReason], data.emptyReason === 'no_confirmed_events' || data.emptyReason === 'scene_conflict');
    else show($('impactStatus'), `分析完成：共 ${results.length} 条事件驱动提示，资格仍需主管部门核定。`);
  }

  async function restoreEventQuery() {
    const queryId = new URLSearchParams(location.search).get('query');
    if (!queryId || !state.member) return;
    const seq = state.impactSeq;
    let saved;
    try {
      saved = await window.PFBusiness.history(queryId, null, state.member);
    } catch (error) {
      if (seq === state.impactSeq) throw error;
      return;
    }
    if (seq !== state.impactSeq) return;
    const head = saved.versions?.[0];
    if (saved.analysisKind !== 'life_event' || saved.memberId !== state.member || !saved.result) {
      throw new Error('这条历史不是当前成员可恢复的事件分析。');
    }
    $('impactAge').value = saved.profile?.age ?? '';
    $('impactRegion').value = saved.region;
    if (!saved.sourceFreshness?.fresh || head?.queryId !== queryId || pendingInvalidations.has(queryId)) {
      if (head) state.eventQuery = {...inputs(), queryId: head.queryId, queryVersion: head.version};
      const names = saved.result.results.map(row => escapeHtml(row.policy_name));
      $('impactResults').innerHTML = names.length
        ? '<details><summary>查看历史推荐（仅供参考）</summary><ul><li>' + names.join('</li><li>') + '</li></ul></details>'
        : '<p>该历史版本没有匹配项。</p>';
      show($('impactStatus'), '历史版本 ' + saved.version + ' 仅供查看。' +
        (saved.sourceFreshness?.reasons.includes('conditions_changed') ? dirtyMessage : '来源已失效，请重新分析。'), true);
      return;
    }
    activate({...saved.result, queryId: saved.queryId, rootId: saved.rootId,
      version: saved.version, catalogueVersion: saved.catalogue?.version});
    show($('impactStatus'), `已恢复事件分析版本 ${saved.version}；事件变化后可再次分析生成新版本。`);
  }

  async function handleSceneClick(click) {
    const button = click.target.closest('button[data-scene-decision]');
    if (!button || !matches(state.valid)) return;
    button.disabled = true;
    const seq = state.impactSeq;
    try {
      await window.PFBusiness.write(`v40/events/${encodeURIComponent(button.dataset.eventId)}/scenes`, {
        region: button.dataset.region, scene: button.dataset.sceneName,
        decision: button.dataset.sceneDecision, expectedRevision: Number(button.dataset.revision),
      });
      await loadEvents();
      if (seq === state.impactSeq) await runImpact();
    } catch (error) {
      if (seq !== state.impactSeq) return;
      show($('impactStatus'), error.message || '场景确认未完成，请稍后重试。', true);
      button.disabled = false;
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
      // 家庭材料为次级折叠入口：从推荐卡添加材料时自动展开，确保状态提示可见
      const materialsBox = document.getElementById('materialsDetails');
      if (materialsBox) materialsBox.open = true;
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
    for (const id of ['impactAge','impactRegion']) {
      for (const event of ['input','change']) $(id).addEventListener(event, changed);
    }
    window.addEventListener('pageshow', event => {
      if (event.persisted && state.valid) {
        if (!matches(state.valid)) changed();
        else location.reload();
      }
    });
    $('impactResults').addEventListener('click', event => {
      if (!event.target.closest('a,button')) return;
      if (matches(state.valid)) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      changed();
    }, true);
    $('runImpact').addEventListener('click', runImpact);
    $('materialForm').addEventListener('submit', submitMaterial);
    $('materialList').addEventListener('click', handleMaterialClick);
    $('impactResults').addEventListener('click', handleMaterialClick);
    $('sceneReview').addEventListener('click', handleSceneClick);
    ['eventList', 'withdrawnList'].forEach(id =>
      $(id).addEventListener('click', handleListClick));
    $('memberSelect').addEventListener('change', async () => {
      if (state.pending) revoke(state.pending);
      state.member = $('memberSelect').value;
      $('impactHistory').href = 'query-history.html?member=' + encodeURIComponent(state.member);
      const url = new URL(location.href);
      url.searchParams.set('member', state.member);
      url.searchParams.delete('query');
      history.replaceState(null, '', url);
      clearImpact(true);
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
      if (state.impactSeq === 0) await restoreEventQuery().catch(error => show($('impactStatus'), '历史恢复失败：' + error.message, true));
    } else $('memberNote').textContent = '还没有家庭成员，请先在「我的」页面添加成员。';
  }

  init();
})();
