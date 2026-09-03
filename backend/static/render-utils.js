/*
 * 前端公共渲染/文本工具函数。
 *
 * 背景：conferences.html / phenomena.html / solutions.html / theme_detail.html
 * 等页面此前各自维护一份 `renderMarkdownWithMath` / `escapeHtml`，实现细节
 * 互不一致（占位符命名、是否支持 \(...\)\[...\] LaTeX 语法、marked 配置项等），
 * 导致同一段总结文本在不同页面渲染效果不同。现统一为一份实现，功能取各页面
 * 实现的并集，任何页面都不会因为迁移到公共版本而丢失原有能力。
 *
 * 依赖：使用前需确保页面已通过 <script> 引入全局 `marked` 与 `katex`
 * （CDN 版本不强制统一，只要暴露标准的 marked.parse / katex.renderToString 即可）。
 *
 * 用法：
 *   <script src="render-utils.js"></script>
 *   RenderUtils.renderMarkdownWithMath(text)
 *   RenderUtils.escapeHtml(text)
 */
(function (global) {
    /**
     * 将文本中的数学公式（LaTeX 与 $ 语法）保护起来，避免被 Markdown 解析器破坏，
     * 再用 marked 渲染 Markdown，最后用 KaTeX 把公式渲染为最终 HTML。
     *
     * 支持的公式语法：
     *   - 块级：$$...$$ 、 \[...\]
     *   - 行内：$...$ 、 \(...\)
     * 行内 $ 语法会跳过形如 "$5" 这种看起来像货币金额的片段，避免误判。
     *
     * @param {string} text 原始 Markdown 文本
     * @param {{breaks?: boolean}} [options] marked 渲染选项；breaks 控制单个换行是否
     *   转成 <br>（长段落总结类文本一般关闭，聊天气泡类文本一般开启），默认 true。
     * @returns {string} 渲染后的 HTML 字符串
     */
    function renderMarkdownWithMath(text, options) {
        if (!text) return '';
        const breaks = options && typeof options.breaks === 'boolean' ? options.breaks : true;

        const mathPlaceholders = [];
        let placeholderIndex = 0;

        const pushPlaceholder = (formula, display) => {
            const tag = display ? 'BLOCK' : 'INLINE';
            const placeholder = `%%MATH_${tag}_${placeholderIndex++}%%`;
            mathPlaceholders.push({ placeholder, formula: formula.trim(), display });
            return placeholder;
        };

        // 1. 保护 LaTeX 块级公式 \[...\]
        text = text.replace(/\\\[([\s\S]*?)\\\]/g, (match, formula) => pushPlaceholder(formula, true));

        // 2. 保护块级公式 $$...$$
        text = text.replace(/\$\$([\s\S]*?)\$\$/g, (match, formula) => pushPlaceholder(formula, true));

        // 3. 保护 LaTeX 行内公式 \(...\)
        text = text.replace(/\\\(([\s\S]*?)\\\)/g, (match, formula) => pushPlaceholder(formula, false));

        // 4. 保护行内公式 $...$（排除看起来像货币金额的情况，如 "$5 元"）
        text = text.replace(/\$([^$\n]+?)\$/g, (match, formula) => {
            if (/^\d/.test(formula.trim())) return match;
            return pushPlaceholder(formula, false);
        });

        // 用 marked 解析 Markdown；开启 GFM（表格、删除线等）
        let html = '';
        try {
            html = global.marked && typeof global.marked.parse === 'function'
                ? global.marked.parse(text, { gfm: true, breaks: breaks })
                : text;
        } catch (e) {
            console.error('Markdown 解析失败:', e);
            html = text;
        }

        // 恢复数学公式并用 KaTeX 渲染
        mathPlaceholders.forEach(({ placeholder, formula, display }) => {
            let rendered;
            try {
                rendered = global.katex && typeof global.katex.renderToString === 'function'
                    ? global.katex.renderToString(formula, {
                        displayMode: display,
                        throwOnError: false,
                        trust: true,
                    })
                    : (display ? `$$${formula}$$` : `$${formula}$`);
            } catch (e) {
                rendered = display ? `$$${formula}$$` : `$${formula}$`;
            }
            html = html.replace(placeholder, rendered);
        });

        return html;
    }

    /**
     * 转义 HTML 特殊字符，防止 XSS 或破坏页面结构。
     * @param {*} value 任意值，会先转换为字符串
     * @returns {string} 转义后的安全字符串
     */
    function escapeHtml(value) {
        const div = document.createElement('div');
        div.textContent = value === undefined || value === null ? '' : String(value);
        return div.innerHTML;
    }

    /**
     * 生成防抖函数：连续调用时只有最后一次会在 delay 毫秒后真正执行。
     * @param {Function} fn 需要防抖的函数
     * @param {number} delay 防抖间隔（毫秒），默认 300ms
     * @returns {Function} 防抖后的函数
     */
    function debounce(fn, delay) {
        let timer = null;
        return function debounced(...args) {
            clearTimeout(timer);
            timer = setTimeout(() => fn.apply(this, args), delay === undefined ? 300 : delay);
        };
    }

    global.RenderUtils = {
        renderMarkdownWithMath,
        escapeHtml,
        debounce,
    };
})(window);
