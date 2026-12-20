// ==UserScript==
// @name         tyut-vpn4openconnect
// @namespace    https://tyut-vpn4openconnect.local/
// @version      1.0.0
// @description  在太原理工大学 Array VPN 原登录页提交时，通知本机 OpenConnect 建立隧道。
// @match        https://vpn1.tyut.edu.cn/*
// @match        https://vpn2.tyut.edu.cn/*
// @match        https://vpn3.tyut.edu.cn/*
// @run-at       document-start
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @noframes
// ==/UserScript==

(() => {
  "use strict";

  const TYUT_VPN4OPENCONNECT_TOKEN = "__TYUT_VPN4OPENCONNECT_TOKEN__";
  const HELPER = "http://127.0.0.1:8765";
  const HOST = location.hostname.toLowerCase();
  const GATEWAYS = new Set([
    "vpn1.tyut.edu.cn",
    "vpn2.tyut.edu.cn",
    "vpn3.tyut.edu.cn",
  ]);
  if (!GATEWAYS.has(HOST)) {
    return;
  }

  let submitting = false;
  let widget = null;
  let pollTimer = null;

  function helperRequest(path, options = {}) {
    return new Promise((resolve, reject) => {
      if (typeof GM_xmlhttpRequest !== "function") {
        reject(new Error("当前用户脚本管理器不支持 GM_xmlhttpRequest"));
        return;
      }
      const headers = {
        "X-TYUT-Token": TYUT_VPN4OPENCONNECT_TOKEN,
      };
      if (options.body) {
        headers["Content-Type"] = "application/json";
      }
      GM_xmlhttpRequest({
        method: options.method || "GET",
        url: HELPER + path,
        headers,
        data: options.body ? JSON.stringify(options.body) : undefined,
        timeout: options.timeoutMs || 5000,
        onload(response) {
          let data = {};
          try {
            data = JSON.parse(response.responseText);
          } catch (_error) {
            data = {};
          }
          if (response.status >= 200 && response.status < 300) {
            resolve(data);
          } else {
            reject(
              new Error(
                data.error ||
                  data.message ||
                  `本机助手返回 HTTP ${response.status}`,
              ),
            );
          }
        },
        onerror() {
          reject(new Error("无法连接本机助手"));
        },
        ontimeout() {
          reject(new Error("本机助手响应超时"));
        },
      });
    });
  }

  function visiblePasswordField(form) {
    const inputs = Array.from(
      form.querySelectorAll('input[type="password"]'),
    );
    const visible = inputs.find((input) => {
      if (input.disabled || input.readOnly) {
        return false;
      }
      return Boolean(
        input.offsetWidth ||
          input.offsetHeight ||
          input.getClientRects().length,
      );
    });
    return (
      visible ||
      inputs.find((input) => input.name === "pwd") ||
      inputs[0] ||
      null
    );
  }

  function hasHiddenInput(form, name) {
    return Array.from(form.elements).some(
      (el) =>
        el.tagName === "INPUT" &&
        el.type === "hidden" &&
        el.name === name,
    );
  }

  function preserveSubmitter(form, submitter) {
    if (!submitter || !submitter.name) {
      return;
    }
    if (hasHiddenInput(form, submitter.name)) {
      return;
    }
    const hidden = document.createElement("input");
    hidden.type = "hidden";
    hidden.name = submitter.name;
    hidden.value = submitter.value || "";
    form.appendChild(hidden);
  }

  function onLoginSubmit(event) {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) {
      return;
    }
    if (submitting) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }

    const action = (form.getAttribute("action") || "").toLowerCase();
    if (!action.includes("/login")) {
      return;
    }

    const usernameEl = form.querySelector(
      'input[name="uname"], #username',
    );
    const passwordEl = visiblePasswordField(form);
    if (!usernameEl || !passwordEl) {
      return;
    }

    if (
      form.querySelector(
        'input[name="changepassbutton"]:not([type="submit"])',
      )
    ) {
      return;
    }
    const submitter = event.submitter;
    if (
      submitter &&
      (submitter.name === "changepassbutton" ||
        submitter.id === "chgpwd")
    ) {
      return;
    }

    const username = usernameEl.value.trim();
    const password = passwordEl.value;
    if (!username || !password) {
      return;
    }

    const methodEl = form.querySelector(
      'select[name="method"], input[name="method"]',
    );
    const method =
      methodEl && methodEl.value ? methodEl.value : "ldap_teacher";

    event.preventDefault();
    event.stopImmediatePropagation();
    submitting = true;

    let finished = false;
    let hardTimeout = null;
    const finish = () => {
      if (finished) {
        return;
      }
      finished = true;
      if (hardTimeout !== null) {
        clearTimeout(hardTimeout);
      }
      try {
        preserveSubmitter(form, submitter);
        HTMLFormElement.prototype.submit.call(form);
      } catch (_error) {
        submitting = false;
      }
    };

    hardTimeout = setTimeout(finish, 2500);
    helperRequest("/start", {
      method: "POST",
      body: {
        gateway: HOST,
        username,
        password,
        method,
      },
      timeoutMs: 5000,
    })
      .catch(() => undefined)
      .finally(finish);
  }

  document.addEventListener("submit", onLoginSubmit, true);

  function truncate(text, maxLength) {
    if (text.length <= maxLength) {
      return text;
    }
    return `${text.slice(0, maxLength - 1)}…`;
  }

  function buildWidget() {
    if (document.getElementById("tyut-vpn4openconnect-widget")) {
      return;
    }
    const host = document.createElement("div");
    host.id = "tyut-vpn4openconnect-widget";
    host.style.position = "fixed";
    host.style.right = "16px";
    host.style.bottom = "16px";
    host.style.zIndex = "2147483647";
    host.style.colorScheme = "light dark";

    const shadow = host.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = `
      .box {
        display: flex;
        align-items: center;
        gap: 8px;
        max-width: 330px;
        padding: 8px 10px;
        border: 1px solid rgba(120, 120, 120, 0.35);
        border-radius: 10px;
        background: rgba(32, 33, 36, 0.92);
        color: #f1f3f4;
        font: 12px/1.35 system-ui, -apple-system, "Segoe UI", sans-serif;
        box-shadow: 0 4px 18px rgba(0, 0, 0, 0.25);
      }
      .dot {
        flex: none;
        width: 9px;
        height: 9px;
        border-radius: 50%;
        background: #9ca3af;
      }
      .text {
        min-width: 0;
        display: flex;
        flex-direction: column;
      }
      .title {
        font-weight: 600;
        white-space: nowrap;
      }
      .detail {
        max-width: 225px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        opacity: 0.85;
      }
      button {
        flex: none;
        margin-left: auto;
        padding: 4px 8px;
        border: 1px solid rgba(255, 255, 255, 0.25);
        border-radius: 6px;
        background: transparent;
        color: inherit;
        font: inherit;
        cursor: pointer;
      }
      button:disabled {
        opacity: 0.35;
        cursor: default;
      }
    `;

    const box = document.createElement("div");
    box.className = "box";
    const dot = document.createElement("span");
    dot.className = "dot";
    const text = document.createElement("div");
    text.className = "text";
    const title = document.createElement("div");
    title.className = "title";
    title.textContent = "TYUT VPN";
    const detail = document.createElement("div");
    detail.className = "detail";
    detail.textContent = "读取状态…";
    text.append(title, detail);
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "断开";
    button.disabled = true;
    button.addEventListener("click", async () => {
      button.disabled = true;
      detail.textContent = "正在断开…";
      try {
        await helperRequest("/stop", {
          method: "POST",
          body: {},
          timeoutMs: 15000,
        });
      } catch (_error) {
        // The next status poll will show the real state.
      }
      refreshStatus();
    });
    box.append(dot, text, button);
    shadow.append(style, box);
    document.documentElement.appendChild(host);

    widget = { dot, detail, button };
  }

  function renderStatus(state, gateway, message) {
    if (!widget) {
      return;
    }
    let label;
    let color;
    if (state === "connected") {
      label = `已连接${gateway ? ` · ${gateway}` : ""}`;
      color = "#22c55e";
    } else if (state === "connecting") {
      label = "连接中…";
      color = "#f59e0b";
    } else if (state === "disconnected") {
      label = "未连接";
      color = "#9ca3af";
    } else if (state === "error") {
      label = `连接失败${message ? `：${message}` : ""}`;
      color = "#ef4444";
    } else {
      label = `本机助手不可用${message ? `：${message}` : ""}`;
      color = "#ef4444";
    }
    widget.detail.textContent = truncate(label, 120);
    widget.detail.title = label;
    widget.dot.style.background = color;
    widget.button.disabled = !(
      state === "connected" || state === "connecting"
    );
  }

  async function refreshStatus() {
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
    try {
      const result = await helperRequest("/status", {
        timeoutMs: 3000,
      });
      renderStatus(result.state, result.gateway, result.message);
    } catch (error) {
      renderStatus(
        "helper-error",
        null,
        String((error && error.message) || error),
      );
    }
    pollTimer = setTimeout(refreshStatus, 2500);
  }

  function startWidget() {
    buildWidget();
    refreshStatus();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", startWidget, {
      once: true,
    });
  } else {
    startWidget();
  }
})();
