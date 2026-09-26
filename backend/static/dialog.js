/**
 * 全站统一的自定义弹窗组件：替代浏览器原生 prompt()/confirm()。
 *
 * 原生 prompt/confirm 样式无法定制、与产品深色玻璃质感严重不符，且在不同浏览器上
 * 表现不一致（位置、按钮文案语言等）。这里提供两个基于 Promise 的轻量封装：
 *
 *   await PlatformDialog.confirm({ title, message, confirmText, danger })
 *   await PlatformDialog.prompt({ title, message, defaultValue, placeholder, confirmText })
 *
 * 用法与原生 API 语义对齐：
 *   - confirm() 返回 Promise<boolean>，用户点击确认为 true，取消/关闭为 false。
 *   - prompt() 返回 Promise<string|null>，取消/关闭为 null，确认时返回输入框内容（可能为空字符串）。
 *
 * 依赖：需要页面已引入 theme.css（提供 .modal-card 样式）。首次调用时会自动向
 * <body> 注入弹窗 DOM 结构与样式，多次调用复用同一套 DOM。
 */
(function (global) {
    'use strict';

    let overlayEl = null;
    let cardEl = null;
    let titleEl = null;
    let messageEl = null;
    let inputWrapEl = null;
    let inputEl = null;
    let cancelBtnEl = null;
    let confirmBtnEl = null;
    let activeResolve = null;
    let escListener = null;

    function ensureStyles() {
        if (document.getElementById('platform-dialog-style')) return;
        const style = document.createElement('style');
        style.id = 'platform-dialog-style';
        style.textContent = `
            .platform-dialog-overlay {
                position: fixed;
                inset: 0;
                background: rgba(0, 0, 0, 0.6);
                display: none;
                align-items: center;
                justify-content: center;
                z-index: 9999;
                padding: 1rem;
            }
            .platform-dialog-overlay.is-open { display: flex; }
            .platform-dialog-card {
                width: 100%;
                max-width: 26rem;
                border-radius: 0.9rem;
                padding: 1.5rem;
                color: #fff;
                animation: platform-dialog-in .18s ease-out;
            }
            @keyframes platform-dialog-in {
                from { opacity: 0; transform: translateY(8px) scale(.98); }
                to { opacity: 1; transform: translateY(0) scale(1); }
            }
            .platform-dialog-title {
                font-size: 1.1rem;
                font-weight: 700;
                margin-bottom: .6rem;
                display: flex;
                align-items: center;
                gap: .5rem;
            }
            .platform-dialog-message {
                font-size: .875rem;
                color: #cbd5e1;
                line-height: 1.6;
                margin-bottom: 1rem;
                white-space: pre-line;
                max-height: 60vh;
                overflow-y: auto;
            }
            body.light-mode .platform-dialog-message { color: #4b5563; }
            .platform-dialog-input {
                width: 100%;
                border-radius: .5rem;
                border: 1px solid #4b5563;
                background: rgba(255, 255, 255, 0.06);
                color: #fff;
                padding: .55rem .75rem;
                font-size: .875rem;
                margin-bottom: 1.1rem;
                box-sizing: border-box;
            }
            .platform-dialog-input:focus {
                outline: none;
                border-color: var(--platform-cyan, #22d3ee);
                box-shadow: 0 0 0 3px rgba(34, 211, 238, .15);
            }
            body.light-mode .platform-dialog-input {
                background: #fff;
                border-color: #cbd5e1;
                color: #1f2937;
            }
            .platform-dialog-actions {
                display: flex;
                justify-content: flex-end;
                gap: .65rem;
            }
            .platform-dialog-btn {
                padding: .5rem 1.1rem;
                border-radius: .5rem;
                font-size: .875rem;
                font-weight: 500;
                border: none;
                cursor: pointer;
                transition: background-color .15s ease, opacity .15s ease;
            }
            .platform-dialog-btn-cancel {
                background: #374151;
                color: #e5e7eb;
            }
            .platform-dialog-btn-cancel:hover { background: #4b5563; }
            body.light-mode .platform-dialog-btn-cancel {
                background: #e5e7eb;
                color: #1f2937;
            }
            body.light-mode .platform-dialog-btn-cancel:hover { background: #d1d5db; }
            .platform-dialog-btn-confirm {
                background: linear-gradient(135deg, #6366f1, #4f46e5);
                color: #fff;
            }
            .platform-dialog-btn-confirm:hover { filter: brightness(1.08); }
            .platform-dialog-btn-confirm.is-danger {
                background: linear-gradient(135deg, #ef4444, #dc2626);
            }
            .platform-toast-stack {
                position: fixed;
                top: 1.25rem;
                right: 1.25rem;
                z-index: 10000;
                display: flex;
                flex-direction: column;
                gap: .6rem;
                pointer-events: none;
            }
            .platform-toast {
                min-width: 220px;
                max-width: 360px;
                padding: .7rem 1rem;
                border-radius: .6rem;
                color: #fff;
                font-size: .875rem;
                line-height: 1.5;
                box-shadow: 0 12px 28px rgba(0, 0, 0, 0.35);
                animation: platform-toast-in .18s ease-out;
            }
            @keyframes platform-toast-in {
                from { opacity: 0; transform: translateX(12px); }
                to { opacity: 1; transform: translateX(0); }
            }
            .platform-toast.is-leaving { animation: platform-toast-out .18s ease-in forwards; }
            @keyframes platform-toast-out {
                from { opacity: 1; transform: translateX(0); }
                to { opacity: 0; transform: translateX(12px); }
            }
            .platform-toast-success { background: linear-gradient(135deg, #10b981, #059669); }
            .platform-toast-error { background: linear-gradient(135deg, #ef4444, #dc2626); }
            .platform-toast-warning { background: linear-gradient(135deg, #f59e0b, #d97706); }
            .platform-toast-info { background: linear-gradient(135deg, #3b82f6, #2563eb); }
            /* 带操作按钮的 toast（如"移出主题"后的「撤销」） */
            .platform-toast.is-actionable {
                pointer-events: auto;
                display: flex;
                align-items: center;
                gap: .75rem;
            }
            .platform-toast-text { flex: 1; min-width: 0; }
            .platform-toast-action {
                flex-shrink: 0;
                background: rgba(255, 255, 255, 0.22);
                color: #fff;
                border: 1px solid rgba(255, 255, 255, 0.45);
                border-radius: .4rem;
                padding: .15rem .55rem;
                font-size: .8rem;
                cursor: pointer;
                line-height: 1.4;
            }
            .platform-toast-action:hover { background: rgba(255, 255, 255, 0.34); }
        `;
        document.head.appendChild(style);
    }

    let toastStackEl = null;
    function ensureToastStack() {
        if (toastStackEl) return toastStackEl;
        ensureStyles();
        toastStackEl = document.createElement('div');
        toastStackEl.className = 'platform-toast-stack';
        document.body.appendChild(toastStackEl);
        return toastStackEl;
    }

    /**
     * 轻量通知条，替代 alert()。全站统一使用此实现。
     *
     * 可选操作按钮（如"移出主题"后让用户直接撤销）：不传 opts 时行为与旧版完全一致，
     * 因此现有调用方无需改动。
     * @param {string} message
     * @param {'success'|'error'|'warning'|'info'} type
     * @param {{actionText?:string, onAction?:Function, duration?:number}} [opts]
     *        actionText 非空时显示按钮；点击后先执行 onAction（可返回 Promise），再关闭通知条。
     *        duration 为毫秒，带按钮时默认 8000，否则 3200。
     */
    function _toast(message, type = 'info', opts = {}) {
        const stack = ensureToastStack();
        const el = document.createElement('div');
        el.className = `platform-toast platform-toast-${type}`;
        const actionText = opts && opts.actionText;
        if (actionText) {
            el.classList.add('is-actionable');
            const textEl = document.createElement('span');
            textEl.className = 'platform-toast-text';
            textEl.textContent = message;
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'platform-toast-action';
            btn.textContent = actionText;
            btn.addEventListener('click', async () => {
                btn.disabled = true;
                try {
                    if (typeof opts.onAction === 'function') await opts.onAction();
                } catch (e) {
                    console.error('toast 操作按钮执行失败:', e);
                }
                dismiss();
            });
            el.appendChild(textEl);
            el.appendChild(btn);
        } else {
            el.textContent = message;
        }
        stack.appendChild(el);

        let removed = false;
        function dismiss() {
            if (removed) return;
            removed = true;
            clearTimeout(timer);
            el.classList.add('is-leaving');
            setTimeout(() => el.remove(), 200);
        }
        const duration = Number(opts && opts.duration) || (actionText ? 8000 : 3200);
        const timer = setTimeout(dismiss, duration);
    }

    function ensureDom() {
        if (overlayEl) return;
        ensureStyles();

        overlayEl = document.createElement('div');
        overlayEl.className = 'platform-dialog-overlay';
        overlayEl.innerHTML = `
            <div class="platform-dialog-card modal-card">
                <div class="platform-dialog-title" id="platform-dialog-title"></div>
                <div class="platform-dialog-message" id="platform-dialog-message"></div>
                <div id="platform-dialog-input-wrap">
                    <input type="text" class="platform-dialog-input" id="platform-dialog-input" />
                </div>
                <div class="platform-dialog-actions">
                    <button type="button" class="platform-dialog-btn platform-dialog-btn-cancel" id="platform-dialog-cancel">取消</button>
                    <button type="button" class="platform-dialog-btn platform-dialog-btn-confirm" id="platform-dialog-confirm">确认</button>
                </div>
            </div>
        `;
        document.body.appendChild(overlayEl);

        cardEl = overlayEl.querySelector('.platform-dialog-card');
        titleEl = overlayEl.querySelector('#platform-dialog-title');
        messageEl = overlayEl.querySelector('#platform-dialog-message');
        inputWrapEl = overlayEl.querySelector('#platform-dialog-input-wrap');
        inputEl = overlayEl.querySelector('#platform-dialog-input');
        cancelBtnEl = overlayEl.querySelector('#platform-dialog-cancel');
        confirmBtnEl = overlayEl.querySelector('#platform-dialog-confirm');

        overlayEl.addEventListener('click', (e) => {
            if (e.target === overlayEl) close(null);
        });
        cancelBtnEl.addEventListener('click', () => close(null));
        confirmBtnEl.addEventListener('click', () => {
            if (inputWrapEl.style.display !== 'none') {
                close(inputEl.value);
            } else {
                close(true);
            }
        });
        inputEl.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') { e.preventDefault(); confirmBtnEl.click(); }
        });
    }

    function open(opts) {
        ensureDom();
        const {
            title = '',
            message = '',
            isPrompt = false,
            defaultValue = '',
            placeholder = '',
            confirmText = '确认',
            cancelText = '取消',
            danger = false,
            icon = '',
        } = opts;

        titleEl.textContent = icon ? `${icon} ${title}` : title;
        messageEl.textContent = message;
        messageEl.style.display = message ? 'block' : 'none';

        if (isPrompt) {
            inputWrapEl.style.display = 'block';
            inputEl.value = defaultValue || '';
            inputEl.placeholder = placeholder || '';
        } else {
            inputWrapEl.style.display = 'none';
        }

        confirmBtnEl.textContent = confirmText;
        cancelBtnEl.textContent = cancelText;
        confirmBtnEl.classList.toggle('is-danger', !!danger);

        overlayEl.classList.add('is-open');

        // 重置消息区域滚动位置，避免上次残留
        if (messageEl) messageEl.scrollTop = 0;

        if (escListener) document.removeEventListener('keydown', escListener);
        escListener = (e) => { if (e.key === 'Escape') close(null); };
        document.addEventListener('keydown', escListener);

        if (isPrompt) {
            // 等待弹窗动画/布局稳定后再聚焦并全选，方便用户直接修改。
            requestAnimationFrame(() => { inputEl.focus(); inputEl.select(); });
        } else {
            requestAnimationFrame(() => confirmBtnEl.focus());
        }

        return new Promise((resolve) => { activeResolve = resolve; });
    }

    function close(result) {
        if (!overlayEl) return;
        overlayEl.classList.remove('is-open');
        if (escListener) { document.removeEventListener('keydown', escListener); escListener = null; }
        if (activeResolve) { const r = activeResolve; activeResolve = null; r(result); }
    }

    const PlatformDialog = {
        /**
         * @param {{title?:string, message?:string, confirmText?:string, cancelText?:string, danger?:boolean, icon?:string}} opts
         * @returns {Promise<boolean>}
         */
        confirm(opts) {
            return open(Object.assign({}, opts, { isPrompt: false }));
        },
        /**
         * @param {{title?:string, message?:string, defaultValue?:string, placeholder?:string, confirmText?:string, cancelText?:string, icon?:string}} opts
         * @returns {Promise<string|null>}
         */
        prompt(opts) {
            return open(Object.assign({}, opts, { isPrompt: true }));
        },
        /**
         * 轻量通知条，替代 alert()。
         * @param {string} message
         * @param {'success'|'error'|'warning'|'info'} [type]
         * @param {{actionText?:string, onAction?:Function, duration?:number}} [opts]
         *        传 actionText 时右侧出现一个操作按钮（如「撤销」），点击后执行 onAction 并关闭。
         */
        toast(message, type, opts) {
            _toast(message, type, opts);
        },
    };

    global.PlatformDialog = PlatformDialog;
})(window);
