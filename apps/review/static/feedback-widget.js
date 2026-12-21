// Embeddable ecosystem feedback widget for Glyph Atlas and sibling sites (*.glyphatlas.org, *.mkpo.li).
// Posts structured feedback to https://glyphatlas.org/api/contact -> Matrix Inbox -> 大肥魚 issue desk.
(() => {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  if (window.GlyphAtlasFeedback) return;

  const currentScript = document.currentScript;
  const DEFAULT_ENDPOINT = 'https://glyphatlas.org/api/contact';
  const endpoint = currentScript?.getAttribute('data-endpoint') || DEFAULT_ENDPOINT;
  const defaultSite = (currentScript?.getAttribute('data-site') || location.hostname || 'unknown').trim().toLowerCase();

  const COPY = {
    en: {
      fab: 'Feedback',
      title: 'Send feedback',
      close: 'Close',
      kindLegend: 'Category',
      kinds: { bug: 'Bug', data: 'Data / Glyph', suggestion: 'Idea', other: 'Other' },
      context: 'About',
      message: 'Message',
      messagePlaceholder: 'Describe what looks wrong or what could be better…',
      reply: 'Reply contact (optional)',
      replyPlaceholder: 'Email, Matrix, or handle',
      send: 'Send feedback',
      sending: 'Sending…',
      sent: 'Sent! Thank you — your feedback is in our inbox.',
      busy: 'Too many messages at once. Wait a minute and try again.',
      failed: 'Could not send right now. Please try again later.',
      required: 'Please write a short message.',
    },
    ja: {
      fab: 'フィードバック',
      title: 'フィードバックを送る',
      close: '閉じる',
      kindLegend: '種別',
      kinds: { bug: '不具合', data: 'データ・字形', suggestion: '提案', other: 'その他' },
      context: '対象',
      message: '内容',
      messagePlaceholder: 'お気づきの点や改善案をご記入ください…',
      reply: '返信先（任意）',
      replyPlaceholder: 'メール・Matrix・ハンドル名など',
      send: '送信する',
      sending: '送信中…',
      sent: '送信しました。フィードバックありがとうございます。',
      busy: '送信が集中しています。少し待ってからもう一度お試しください。',
      failed: '送信できませんでした。時間をおいて再度お試しください。',
      required: '内容を入力してください。',
    },
    'zh-Hant': {
      fab: '意見回饋',
      title: '傳送意見回饋',
      close: '關閉',
      kindLegend: '類型',
      kinds: { bug: '錯誤', data: '資料・字形', suggestion: '建議', other: '其他' },
      context: '對象',
      message: '內容',
      messagePlaceholder: '請描述問題或改進建議…',
      reply: '聯絡方式（選填）',
      replyPlaceholder: 'Email、Matrix 或帳號',
      send: '送出回饋',
      sending: '傳送中…',
      sent: '已送出！感謝你的回饋。',
      busy: '短時間內傳送過多次，請稍候再試。',
      failed: '目前無法傳送，請稍後再試。',
      required: '請輸入內容。',
    },
    'zh-Hans': {
      fab: '意见反馈',
      title: '发送意见反馈',
      close: '关闭',
      kindLegend: '类型',
      kinds: { bug: '错误', data: '数据・字形', suggestion: '建议', other: '其他' },
      context: '对象',
      message: '内容',
      messagePlaceholder: '请描述问题或改进建议…',
      reply: '联系方式（选填）',
      replyPlaceholder: 'Email、Matrix 或账号',
      send: '提交反馈',
      sending: '发送中…',
      sent: '已提交！感谢你的反馈。',
      busy: '短时间内发送过多，请稍候再试。',
      failed: '目前无法发送，请稍后再试。',
      required: '请输入内容。',
    },
    ko: {
      fab: '피드백',
      title: '피드백 보내기',
      close: '닫기',
      kindLegend: '분류',
      kinds: { bug: '오류', data: '자료·자형', suggestion: '제안', other: '기타' },
      context: '대상',
      message: '내용',
      messagePlaceholder: '문제점이나 개선 의견을 적어 주세요…',
      reply: '회신 연락처 (선택)',
      replyPlaceholder: '이메일, Matrix 또는 닉네임',
      send: '보내기',
      sending: '보내는 중…',
      sent: '전송되었습니다. 피드백 감사합니다.',
      busy: '요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.',
      failed: '지금 전송할 수 없습니다. 나중에 다시 시도해 주세요.',
      required: '내용을 입력해 주세요.',
    },
    vi: {
      fab: 'Góp ý',
      title: 'Gửi góp ý',
      close: 'Đóng',
      kindLegend: 'Phân loại',
      kinds: { bug: 'Lỗi', data: 'Dữ liệu / Tự hình', suggestion: 'Đề xuất', other: 'Khác' },
      context: 'Mục',
      message: 'Nội dung',
      messagePlaceholder: 'Mô tả lỗi hoặc đề xuất cải thiện…',
      reply: 'Liên hệ phản hồi (tùy chọn)',
      replyPlaceholder: 'Email, Matrix hoặc tên tài khoản',
      send: 'Gửi góp ý',
      sending: 'Đang gửi…',
      sent: 'Đã gửi! Cảm ơn bạn đã góp ý.',
      busy: 'Gửi quá nhiều lần liên tiếp. Vui lòng thử lại sau một phút.',
      failed: 'Không thể gửi lúc này. Vui lòng thử lại sau.',
      required: 'Vui lòng nhập nội dung.',
    },
  };

  function resolveLocale() {
    const raw = (document.documentElement.lang || navigator.language || 'en').trim();
    const lower = raw.toLowerCase();
    if (lower.startsWith('ja')) return 'ja';
    if (lower.startsWith('ko')) return 'ko';
    if (lower.startsWith('vi')) return 'vi';
    if (lower.startsWith('zh')) {
      if (lower.includes('hans') || lower.includes('cn') || lower.includes('sg')) return 'zh-Hans';
      return 'zh-Hant';
    }
    if (lower === 'lzh' || lower === 'yue') return 'zh-Hant';
    return 'en';
  }

  function detectDark() {
    const root = document.documentElement;
    const explicit = (
      root.dataset.theme
      || root.dataset.uiTheme
      || root.dataset.scheme
      || root.getAttribute('data-color-scheme')
      || ''
    ).toLowerCase();
    if (explicit === 'dark') return true;
    if (explicit === 'light') return false;
    if (root.classList.contains('dark')) return true;
    if (root.classList.contains('light')) return false;
    const cs = (getComputedStyle(root).colorScheme || '').toLowerCase();
    if (cs === 'dark') return true;
    if (cs === 'light') return false;
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false;
  }

  let host = null;
  let shadow = null;
  let dialog = null;
  let form = null;
  let messageEl = null;
  let replyEl = null;
  let websiteEl = null;
  let contextRow = null;
  let contextValue = null;
  let statusEl = null;
  let submitBtn = null;
  let activeContext = { site: defaultSite, page: '', subject: '', kind: 'bug' };
  let sending = false;

  const STYLES = `
    :host {
      --gaf-bg: var(--surface, var(--ui-color-surface, var(--paper, var(--canvas, #fdfcf9))));
      --gaf-input-bg: var(--paper, var(--ui-color-bg, var(--ui-color-surface-sunken, var(--canvas, var(--surface, #fafafa)))));
      --gaf-surface: var(--surface-subtle, var(--surface-sunken, var(--ui-color-surface-sunken, var(--sunken, #f4f2ec))));
      --gaf-fg: var(--ink, var(--ui-color-ink, #19191c));
      --gaf-muted: var(--muted, var(--ui-color-ink-muted, var(--soft, #6a655c)));
      --gaf-border: var(--line, var(--ui-color-border, #dfddd5));
      --gaf-accent: var(--accent-solid, var(--accent, var(--ui-color-accent, var(--a, #6356e5))));
      --gaf-accent-tint: var(--accent-light, var(--ui-color-accent-soft, color-mix(in srgb, var(--gaf-accent) 12%, transparent)));
      --gaf-accent-fg: var(--on-color, var(--ui-color-on-accent, var(--on-a, #ffffff)));
      --gaf-danger: var(--wrong, var(--ui-color-danger, #be3d49));
      --gaf-ok: var(--good, #458665);
      --gaf-backdrop: var(--backdrop, rgba(23, 23, 27, 0.42));
      --gaf-shadow: 0 30px 90px var(--shadow, rgba(0, 0, 0, 0.22));
      color-scheme: inherit;
      font-family: var(--ga-font-ui, var(--ui-font-sans, var(--text, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif)));
    }
    :host([data-dark="true"]) {
      --gaf-bg: var(--surface, var(--ui-color-surface, var(--paper, var(--canvas, #1b1b1f))));
      --gaf-input-bg: var(--paper, var(--ui-color-bg, var(--ui-color-surface-sunken, var(--canvas, var(--surface, #121215)))));
      --gaf-surface: var(--surface-subtle, var(--surface-sunken, var(--ui-color-surface-sunken, var(--sunken, #232329))));
      --gaf-fg: var(--ink, var(--ui-color-ink, #e6e6ea));
      --gaf-muted: var(--muted, var(--ui-color-ink-muted, var(--soft, #9d9da6)));
      --gaf-border: var(--line, var(--ui-color-border, #2e2e35));
      --gaf-accent: var(--accent-solid, var(--accent, var(--ui-color-accent, var(--a, #9c92ff))));
      --gaf-accent-tint: var(--accent-light, var(--ui-color-accent-soft, color-mix(in srgb, var(--gaf-accent) 16%, transparent)));
      --gaf-accent-fg: var(--on-color, var(--ui-color-on-accent, var(--on-a, #121215)));
      --gaf-danger: var(--wrong, var(--ui-color-danger, #ff929f));
      --gaf-ok: var(--good, #82cda3);
      --gaf-backdrop: var(--backdrop, rgba(0, 0, 0, 0.65));
      --gaf-shadow: 0 30px 90px var(--shadow, rgba(0, 0, 0, 0.5));
      color-scheme: dark;
    }
    button:focus-visible, textarea:focus-visible, input:focus-visible {
      outline: 2px solid var(--focus-ring, var(--gaf-accent));
      outline-offset: 2px;
    }
    dialog {
      margin: auto;
      padding: 0;
      width: min(440px, calc(100vw - 32px));
      max-height: calc(100dvh - 32px);
      border: 1px solid var(--gaf-border);
      border-radius: 16px;
      background: var(--gaf-bg);
      color: var(--gaf-fg);
      box-shadow: var(--gaf-shadow);
      overflow: auto;
    }
    dialog[open] {
      animation: gaf-arrive 0.28s cubic-bezier(0.2, 0.8, 0.2, 1);
    }
    dialog::backdrop {
      background: var(--gaf-backdrop);
      backdrop-filter: blur(6px);
      animation: gaf-fade 0.22s ease;
    }
    @keyframes gaf-arrive {
      from { opacity: 0; transform: translateY(12px) scale(0.985); }
    }
    @keyframes gaf-fade {
      from { opacity: 0; }
    }
    @media (prefers-reduced-motion: reduce) {
      dialog[open], dialog::backdrop { animation: none; }
    }
    .head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 0.75rem;
      padding: 1rem 1.25rem 0.75rem;
      border-bottom: 1px solid var(--gaf-border);
    }
    .head h2 {
      margin: 0;
      font-family: var(--display, inherit);
      font-size: 1.0625rem;
      font-weight: 600;
      line-height: 1.3;
      letter-spacing: -0.01em;
    }
    .close {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 34px;
      height: 34px;
      border: 0;
      border-radius: 8px;
      background: transparent;
      color: var(--gaf-muted);
      font: inherit;
      font-size: 1.25rem;
      cursor: pointer;
    }
    .close:hover { background: var(--gaf-surface); color: var(--gaf-fg); }
    form {
      display: flex;
      flex-direction: column;
      gap: 0.9rem;
      padding: 1rem 1.25rem 1.25rem;
    }
    .context {
      display: flex;
      align-items: baseline;
      gap: 0.5rem;
      padding: 0.5rem 0.75rem;
      border: 1px solid var(--gaf-border);
      border-radius: 8px;
      background: var(--gaf-surface);
      font-size: 0.8rem;
      color: var(--gaf-muted);
      overflow-wrap: anywhere;
    }
    .context strong { color: var(--gaf-fg); font-weight: 600; flex-shrink: 0; }
    fieldset { border: 0; margin: 0; padding: 0; }
    legend {
      font-size: 0.78rem;
      font-weight: 600;
      margin-block-end: 0.45rem;
      color: var(--gaf-muted);
    }
    .kinds {
      display: flex;
      flex-wrap: wrap;
      gap: 0.4rem;
    }
    .kind-opt {
      display: inline-flex;
      align-items: center;
      gap: 0.35rem;
      min-height: 34px;
      padding: 0.25rem 0.7rem;
      border: 1px solid var(--gaf-border);
      border-radius: 999px;
      background: var(--gaf-input-bg);
      color: var(--gaf-fg);
      font-size: 0.84rem;
      cursor: pointer;
      transition: border-color 120ms ease, background 120ms ease;
    }
    .kind-opt:has(input:checked) {
      border-color: var(--gaf-accent);
      background: var(--gaf-accent-tint);
      font-weight: 500;
    }
    .kind-opt input { accent-color: var(--gaf-accent); margin: 0; }
    .field {
      display: flex;
      flex-direction: column;
      gap: 0.35rem;
    }
    .field label {
      font-size: 0.78rem;
      font-weight: 600;
      color: var(--gaf-muted);
    }
    textarea, input[type="text"] {
      width: 100%;
      box-sizing: border-box;
      padding: 0.6rem 0.75rem;
      border: 1px solid var(--gaf-border);
      border-radius: 8px;
      background: var(--gaf-input-bg);
      color: var(--gaf-fg);
      font: inherit;
      font-size: max(1rem, 1em);
      line-height: 1.45;
    }
    textarea { min-height: 6.25rem; resize: vertical; }
    input[type="text"] { min-height: 44px; }
    textarea:user-invalid, input:user-invalid { border-color: var(--gaf-danger); }
    .visually-hidden {
      position: absolute;
      clip-path: inset(50%);
      overflow: hidden;
      width: 1px;
      height: 1px;
      margin: -1px;
      padding: 0;
      border: 0;
      white-space: nowrap;
    }
    .actions {
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 0.6rem;
    }
    .submit {
      min-height: 40px;
      padding: 0 1.15rem;
      border: 0;
      border-radius: 8px;
      background: var(--gaf-accent);
      color: var(--gaf-accent-fg);
      font: inherit;
      font-size: 0.9rem;
      font-weight: 600;
      cursor: pointer;
    }
    .submit:disabled { opacity: 0.65; cursor: progress; }
    .status {
      margin: 0;
      font-size: 0.84rem;
      line-height: 1.4;
      min-height: 1.2em;
    }
    .status[data-tone="ok"] { color: var(--gaf-ok); }
    .status[data-tone="error"] { color: var(--gaf-danger); }
    @media print { dialog { display: none !important; } }
  `;

  function syncTheme() {
    if (host) host.setAttribute('data-dark', detectDark() ? 'true' : 'false');
  }

  function ensureMounted() {
    if (host) return;
    const loc = resolveLocale();
    const copy = COPY[loc] || COPY.en;

    host = document.createElement('div');
    host.id = 'glyph-atlas-feedback-root';
    syncTheme();
    shadow = host.attachShadow({ mode: 'open' });

    const style = document.createElement('style');
    style.textContent = STYLES;
    shadow.appendChild(style);

    dialog = document.createElement('dialog');
    dialog.setAttribute('closedby', 'any');
    dialog.setAttribute('aria-labelledby', 'gaf-title');

    // Mandatory fallback for browsers without native <dialog closedby="any"> (e.g. Safari).
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      dialog.addEventListener('click', (event) => {
        if (event.target !== dialog) return;
        const rect = dialog.getBoundingClientRect();
        const inside = rect.top <= event.clientY && event.clientY <= rect.top + rect.height
          && rect.left <= event.clientX && event.clientX <= rect.left + rect.width;
        if (!inside) dialog.close();
      });
    }

    const head = document.createElement('div');
    head.className = 'head';
    const heading = document.createElement('h2');
    heading.id = 'gaf-title';
    heading.textContent = copy.title;
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'close';
    closeBtn.setAttribute('aria-label', copy.close);
    closeBtn.textContent = '×';
    closeBtn.addEventListener('click', () => dialog.close());
    head.append(heading, closeBtn);

    form = document.createElement('form');
    form.setAttribute('aria-labelledby', 'gaf-title');
    form.noValidate = false;

    contextRow = document.createElement('div');
    contextRow.className = 'context';
    const contextLabel = document.createElement('strong');
    contextLabel.textContent = copy.context;
    contextValue = document.createElement('span');
    contextRow.append(contextLabel, contextValue);

    const fieldset = document.createElement('fieldset');
    const legend = document.createElement('legend');
    legend.textContent = copy.kindLegend;
    const kindsWrap = document.createElement('div');
    kindsWrap.className = 'kinds';
    for (const key of ['bug', 'data', 'suggestion', 'other']) {
      const lbl = document.createElement('label');
      lbl.className = 'kind-opt';
      const radio = document.createElement('input');
      radio.type = 'radio';
      radio.name = 'kind';
      radio.value = key;
      if (key === 'bug') radio.checked = true;
      const textSpan = document.createElement('span');
      textSpan.textContent = copy.kinds[key];
      lbl.append(radio, textSpan);
      kindsWrap.appendChild(lbl);
    }
    fieldset.append(legend, kindsWrap);

    const msgField = document.createElement('div');
    msgField.className = 'field';
    const msgLabel = document.createElement('label');
    msgLabel.setAttribute('for', 'gaf-message');
    msgLabel.textContent = copy.message;
    messageEl = document.createElement('textarea');
    messageEl.id = 'gaf-message';
    messageEl.name = 'message';
    messageEl.required = true;
    messageEl.maxLength = 4000;
    messageEl.placeholder = copy.messagePlaceholder;
    messageEl.addEventListener('input', () => messageEl.setCustomValidity(''));
    msgField.append(msgLabel, messageEl);

    const replyField = document.createElement('div');
    replyField.className = 'field';
    const replyLabel = document.createElement('label');
    replyLabel.setAttribute('for', 'gaf-reply');
    replyLabel.textContent = copy.reply;
    replyEl = document.createElement('input');
    replyEl.type = 'text';
    replyEl.id = 'gaf-reply';
    replyEl.name = 'reply';
    replyEl.maxLength = 200;
    replyEl.placeholder = copy.replyPlaceholder;
    replyEl.setAttribute('autocorrect', 'off');
    replyEl.setAttribute('autocapitalize', 'none');
    replyEl.spellcheck = false;
    replyField.append(replyLabel, replyEl);

    websiteEl = document.createElement('input');
    websiteEl.type = 'text';
    websiteEl.name = 'website';
    websiteEl.tabIndex = -1;
    websiteEl.autocomplete = 'off';
    websiteEl.setAttribute('aria-hidden', 'true');
    websiteEl.className = 'visually-hidden';

    statusEl = document.createElement('p');
    statusEl.className = 'status';
    statusEl.setAttribute('role', 'status');
    statusEl.setAttribute('aria-live', 'polite');

    const actions = document.createElement('div');
    actions.className = 'actions';
    submitBtn = document.createElement('button');
    submitBtn.type = 'submit';
    submitBtn.className = 'submit';
    submitBtn.textContent = copy.send;
    actions.appendChild(submitBtn);

    form.append(contextRow, fieldset, msgField, replyField, websiteEl, statusEl, actions);
    dialog.append(head, form);
    shadow.appendChild(dialog);
    document.body.appendChild(host);

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (sending) return;
      const locNow = resolveLocale();
      const t = COPY[locNow] || COPY.en;
      if (!messageEl.value.trim()) {
        messageEl.setCustomValidity(t.required);
        messageEl.reportValidity();
        messageEl.focus();
        return;
      }
      sending = true;
      submitBtn.disabled = true;
      submitBtn.textContent = t.sending;
      statusEl.textContent = '';
      statusEl.removeAttribute('data-tone');
      const checkedKind = form.querySelector('input[name="kind"]:checked')?.value || activeContext.kind || 'other';
      try {
        const res = await fetch(endpoint, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({
            message: messageEl.value.trim(),
            reply: replyEl.value.trim() || undefined,
            website: websiteEl.value || undefined,
            locale: document.documentElement.lang || locNow,
            site: activeContext.site || defaultSite,
            page: activeContext.page || location.href,
            subject: activeContext.subject || document.title || undefined,
            kind: checkedKind,
          }),
        });
        if (res.ok) {
          messageEl.value = '';
          statusEl.dataset.tone = 'ok';
          statusEl.textContent = t.sent;
        } else {
          statusEl.dataset.tone = 'error';
          statusEl.textContent = res.status === 429 ? t.busy : t.failed;
        }
      } catch {
        statusEl.dataset.tone = 'error';
        statusEl.textContent = t.failed;
      } finally {
        sending = false;
        submitBtn.disabled = false;
        submitBtn.textContent = t.send;
      }
    });

    const themeObs = new MutationObserver(syncTheme);
    themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-ui-theme', 'data-scheme', 'class', 'data-color-scheme', 'style'] });
    window.matchMedia?.('(prefers-color-scheme: dark)').addEventListener?.('change', syncTheme);
  }

  function open(opts = {}) {
    ensureMounted();
    syncTheme();
    activeContext = {
      site: opts.site || defaultSite,
      page: opts.page || location.href,
      subject: opts.subject || document.title || location.pathname,
      kind: opts.kind || 'bug',
    };
    contextValue.textContent = activeContext.subject || activeContext.page;
    const radio = form.querySelector(`input[name="kind"][value="${activeContext.kind}"]`);
    if (radio) radio.checked = true;
    if (typeof opts.reply === 'string' && !replyEl.value) replyEl.value = opts.reply;
    if (typeof opts.message === 'string') messageEl.value = opts.message;
    statusEl.textContent = '';
    statusEl.removeAttribute('data-tone');
    if (!dialog.open) dialog.showModal();
    messageEl.focus();
  }

  document.addEventListener('click', (event) => {
    const trigger = event.target?.closest?.('[data-feedback-subject], [data-feedback-open]');
    if (!trigger) return;
    event.preventDefault();
    open({
      subject: trigger.getAttribute('data-feedback-subject') || undefined,
      kind: trigger.getAttribute('data-feedback-kind') || undefined,
      page: trigger.getAttribute('data-feedback-page') || undefined,
      site: trigger.getAttribute('data-feedback-site') || undefined,
    });
  });

  function localizeTriggers() {
    const label = (COPY[resolveLocale()] || COPY.en).fab;
    for (const el of document.querySelectorAll('[data-feedback-label]')) {
      el.textContent = label;
    }
  }

  window.GlyphAtlasFeedback = { open };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', localizeTriggers, { once: true });
  } else {
    localizeTriggers();
  }
})();
