// 全站通用 Alpine.js 组件：头像上传 / 图片上传 等。
// 调用方式：<div x-data="avatarUpload({ initial: '...' })">...</div>

document.addEventListener("alpine:init", () => {
    // 头像上传组件：带预览 + 上传到 /api/v1/uploads?category=avatar
    Alpine.data("avatarUpload", ({ initial = "", category = "avatar" } = {}) => ({
        url: initial,
        status: "",
        error: false,

        async upload(event) {
            const file = event.target.files?.[0];
            if (!file) return;

            // 前端粗校验，服务端二次校验才是真闸
            const maxMb = 5;
            if (file.size > maxMb * 1024 * 1024) {
                this.status = `文件过大（上限 ${maxMb}MB）`;
                this.error = true;
                return;
            }

            this.status = "上传中 …";
            this.error = false;

            const form = new FormData();
            form.append("file", file);
            form.append("category", category);

            try {
                const resp = await fetch("/api/v1/uploads", {
                    method: "POST",
                    body: form,
                    credentials: "include",  // 携带 HttpOnly cookie
                });
                if (!resp.ok) {
                    const body = await resp.json().catch(() => ({}));
                    throw new Error(body.detail || `HTTP ${resp.status}`);
                }
                const data = await resp.json();
                this.url = data.url;
                this.status = "上传成功，保存表单即可生效";
                this.error = false;
            } catch (err) {
                this.status = `上传失败：${err.message}`;
                this.error = true;
            }
        },
    }));

    // Markdown 编辑器组件：textarea + 实时 HTML 预览。
    // 依赖：static/vendor/marked.min.js 必须在本脚本之前 / 并行加载好。
    // 用法：
    //     <div x-data="markdownEditor({ initial: '...' })">
    //         <textarea name="content" x-model="value" x-on:input="onInput"></textarea>
    //         <div class="prose" x-html="preview"></div>
    //     </div>
    Alpine.data("markdownEditor", ({ initial = "" } = {}) => ({
        value: initial,
        preview: "",
        mode: "edit",  // edit | preview | split
        init() {
            this.updatePreview();
        },
        onInput() {
            this.updatePreview();
        },
        updatePreview() {
            if (typeof window.marked === "undefined") {
                this.preview = "<em>marked.js 未加载，请刷新页面</em>";
                return;
            }
            // 基础安全：关掉 marked 的 pedantic，保持默认 XSS 防护
            // （marked 自身不会执行脚本；落库后服务端展示前仍建议 bleach 过滤）
            window.marked.setOptions({ breaks: true, gfm: true });
            this.preview = window.marked.parse(this.value || "");
        },
        toggle(next) {
            this.mode = next;
            if (next !== "edit") this.updatePreview();
        },
    }));

    // C 端顶栏消息徽章：SSE 长连接 + 未读数刷新。
    // 放在这里是因为 admin-components.js 两端都加载；admin 登录不触发（没有 /api/messages/unread 接口权限）。
    Alpine.data("inboxBadge", () => ({
        count: 0,
        _es: null,

        async refresh() {
            try {
                const res = await fetch("/api/messages/unread", { credentials: "same-origin" });
                if (!res.ok) return;
                const data = await res.json();
                this.count = data.count || 0;
            } catch (_e) {
                // 静默：未登录或 /messages 接口不可达就不显示徽章
            }
        },

        init() {
            this.refresh();
            if (typeof EventSource === "undefined") return;
            try {
                this._es = new EventSource("/messages/stream", { withCredentials: true });
                this._es.addEventListener("message", (evt) => {
                    this.count += 1;
                    // 可选：弹 toast
                    try {
                        const data = JSON.parse(evt.data);
                        this._toast(data);
                    } catch (_e) {}
                });
                this._es.onerror = () => {
                    // 浏览器会自动重连；只有手动 close 时才真的停止
                };
            } catch (_e) {}
        },

        _toast(data) {
            const wrap = document.createElement("div");
            const level = data.level || "info";
            const palette = {
                info: "bg-blue-50 border-blue-200 text-blue-800",
                success: "bg-emerald-50 border-emerald-200 text-emerald-800",
                warning: "bg-amber-50 border-amber-200 text-amber-800",
                error: "bg-red-50 border-red-200 text-red-800",
            }[level] || "bg-slate-50 border-slate-200 text-slate-800";
            wrap.className = `fixed top-4 right-4 z-50 rounded-lg border ${palette} px-4 py-3 text-sm shadow-lg`;
            wrap.innerHTML = `<div class="font-medium">${data.title || "新消息"}</div>`;
            document.body.appendChild(wrap);
            setTimeout(() => wrap.remove(), 4000);
        },
    }));

    // 列表页批量操作：全选 / 单选 / 计数 / action。
    // 用法：<form x-data="bulkSelect()"> ... 行内 <input name="ids" class="row-check" @change="onRowChange">
    Alpine.data("bulkSelect", () => ({
        count: 0,
        action: "",

        _rows() {
            return this.$el.querySelectorAll(".row-check");
        },
        _sync() {
            this.count = Array.from(this._rows()).filter((c) => c.checked).length;
        },
        toggleAll(event) {
            const checked = event.target.checked;
            this._rows().forEach((c) => { c.checked = checked; });
            this._sync();
        },
        onRowChange() {
            this._sync();
        },
    }));
});
