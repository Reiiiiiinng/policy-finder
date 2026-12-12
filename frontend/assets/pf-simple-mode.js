/* 简明模式开关（V4.0 / V4.1 P1-08）。状态存 localStorage，页面加载时提前应用避免闪烁。
    只允许初始化一次：重复引入脚本时直接返回既有实例，不重复绑定监听。
    简明模式不删除政策依据、风险提示与待核验信息，只放大关键文字，
    并把「非当前任务」（如家庭材料清单）折叠为次级入口，从而真正降低操作复杂度。 */
window.PFSimpleMode = (() => {
  'use strict';
  if (window.PFSimpleMode) return window.PFSimpleMode;
  const KEY = 'pf_simple_mode';
  const apply = enabled => {
    document.documentElement.classList.toggle('pf-simple', enabled);
    const button = document.getElementById('simpleModeToggle');
    if (button) {
      button.setAttribute('aria-pressed', String(enabled));
      button.textContent = enabled ? '退出简明模式' : '简明模式';
    }
    // 「当前任务优先」：普通模式默认展开家庭材料；简明模式收起为次级入口（内容仍可随时展开）。
    const materials = document.getElementById('materialsDetails');
    if (materials) materials.open = !enabled;
  };
  const enabled = () => {
    try { return localStorage.getItem(KEY) === '1'; } catch { return false; }
  };
  const toggle = () => {
    const next = !enabled();
    try { localStorage.setItem(KEY, next ? '1' : '0'); } catch { /* 无法持久化时仅在本次生效 */ }
    apply(next);
    return next;
  };
  /* 绑定切换按钮：DOMContentLoaded 后按钮已存在；脚本在 body 末尾执行时立即绑定。
     data-pf-simple-wired 防止同一按钮被重复绑定。 */
  const wire = () => {
    apply(enabled());
    const button = document.getElementById('simpleModeToggle');
    if (button && !button.dataset.pfSimpleWired) {
      button.dataset.pfSimpleWired = '1';
      button.addEventListener('click', toggle);
    }
  };
  apply(enabled());
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wire);
  } else {
    wire();
  }
  return { enabled, toggle };
})();
