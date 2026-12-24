// 登录页：游戏名 + AuthMe 密码，或游客进入。
"use strict";
import { alertDialog, api, el, me } from "./core.js";

export function showMessage(text) {
  const app = document.getElementById("app");
  app.replaceChildren(el("p", { class: "error center", text }));
}

// ------------------------------------------------------------------- login

export function renderLogin(filledName = "") {
  document.getElementById("account").hidden = true;
  const error = el("p", { class: "error", role: "alert" });
  const name = el("input", { name: "name", autocomplete: "username", placeholder: "游戏名", maxlength: "32", required: "", value: filledName });
  const password = el("input", { name: "password", type: "password", autocomplete: "current-password", placeholder: "游戏内的登录密码（AuthMe）", required: "" });
  const submit = el("button", { type: "submit", text: "登录" });
  // 2.11.0-beta.11: after failed logins for this account or from this IP, a captcha (a picture drawn by the site)
  let captchaId = "";
  const captchaImage = el("img", { class: "captcha-image", alt: "验证码图片", width: "200", height: "70" });
  const captchaInput = el("input", { name: "captcha", autocomplete: "off", placeholder: "验证码（不区分大小写）", maxlength: "10",
    autocapitalize: "characters", spellcheck: "false" });
  const imageRow = el("div", { class: "row gap" }, captchaImage,
    el("button", { type: "button", class: "ghost small", text: "换一张", onclick: () => newCaptcha() }));
  // 2.11.0-beta.12: after too many wrong answers from this IP, Cloudflare Turnstile / Google reCAPTCHA instead
  const externalBox = el("div", { class: "captcha-external", hidden: "" });
  let external = null;          // {provider, token, widget}
  const captchaBox = el("div", { class: "captcha", hidden: "" }, imageRow, captchaInput, externalBox);
  async function newCaptcha() {
    captchaBox.hidden = false;
    captchaInput.value = "";
    try {
      const result = await api("GET", "/api/captcha");
      if (result.external) { await showExternal(result.external); return; }
      external = null;
      imageRow.hidden = captchaInput.hidden = false;
      externalBox.hidden = true;
      captchaId = result.id;
      captchaImage.src = result.image;
    } catch (problem) {
      error.textContent = problem.message;
    }
  }
  async function showExternal({ provider, siteKey }) {
    imageRow.hidden = captchaInput.hidden = true;
    externalBox.hidden = false;
    const api_ = provider === "turnstile" ? "turnstile" : "grecaptcha";
    if (external && external.provider === provider && window[api_]) {   // a token is used once: a new one
      external.token = "";
      window[api_].reset(external.widget);
      return;
    }
    externalBox.replaceChildren(el("p", { class: "muted small", text: "正在加载人机验证…" }));
    const src = provider === "turnstile" ? "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"
      : "https://www.recaptcha.net/recaptcha/api.js?render=explicit";
    if (!document.querySelector(`script[src="${src}"]`)) document.head.append(el("script", { src, async: "" }));
    for (let i = 0; i < 100 && !(window[api_] && window[api_].render); i++) await new Promise((r) => setTimeout(r, 100));
    if (!(window[api_] && window[api_].render)) { externalBox.replaceChildren(el("p", { class: "error small", text: "人机验证加载失败，请检查网络后刷新页面" })); return; }
    const slot = el("div");
    externalBox.replaceChildren(el("p", { class: "muted small", text: "验证码输错次数太多，请完成下面的人机验证：" }), slot);
    external = { provider, token: "" };
    external.widget = window[api_].render(slot, { sitekey: siteKey, callback: (token) => { external.token = token; },
      "expired-callback": () => { external.token = ""; } });
  }
  const form = el("form", {
    onsubmit: async (event) => {
      event.preventDefault();
      submit.disabled = true;
      error.textContent = "";
      const body = { name: name.value.trim(), password: password.value };
      if (!captchaBox.hidden) body.captcha = external ? { token: external.token } : { id: captchaId, answer: captchaInput.value.trim() };
      try {
        await api("POST", "/api/login", body);
        location.reload();
      } catch (problem) {
        error.textContent = problem.message;
        submit.disabled = false;
        // a captcha is used up by every try: show a new one when one is needed (428) or was shown
        if (problem.status === 428 || problem.status === 401 && !captchaBox.hidden) {
          await newCaptcha();
          captchaInput.focus();
        } else if (problem.status === 401) {     // this failure may have reached the limit: ask before the next try
          const state = await api("GET", "/api/me").catch(() => ({}));
          if (state.captcha) await newCaptcha();
        }
      }
    },
  }, name, password, captchaBox, submit, error);
  if (me.captcha) newCaptcha();
  if (!me.passwordLogin) {
    for (const input of [name, password, submit]) input.disabled = true;
  }
  const box = el("section", { class: "login card" },
    el("h2", { text: "登录" }),
    me.loginNotice ? el("p", { class: "notice muted", text: me.loginNotice }) : null,
    form,
    el("p", { class: "muted small login-private", text: "如果这不是你的电脑，请按 Ctrl+Shift+N（Chrome / Edge；Firefox 是 Ctrl+Shift+P，Mac 上的 Safari 是 ⌘+Shift+N）开启无痕浏览模式再登录，用完关掉窗口即可退出。" }));
  if (me.allowRegister && me.passwordLogin) {
    box.append(el("p", { class: "muted small center" }, "还没有游戏账号？",
      el("button", { type: "button", class: "link", text: "注册新账号", onclick: () => renderRegister() })));
  }
  if (me.allowGuest) {
    box.append(el("p", { class: "or", text: "或" }), el("button", {
      type: "button", class: "ghost", style: "width:100%",
      text: "以游客身份进入",
      onclick: async () => {
        try {
          await api("POST", "/api/guest");
          location.reload();
        } catch (problem) {
          error.textContent = problem.message;
        }
      },
    }));
  }
  document.getElementById("app").replaceChildren(box);
}

// ------------------------------------------------------------------- register

// 先学会 AuthMe 的三个命令（答对三道题），再填游戏名和两次密码；限制按服务器 AuthMe 的配置。
export async function renderRegister() {
  document.getElementById("account").hidden = true;
  const app = document.getElementById("app");
  const box = el("section", { class: "login register card" }, el("h2", { text: "注册新账号" }), el("p", { class: "muted", text: "加载中…" }));
  app.replaceChildren(box);
  const back = el("button", { type: "button", class: "ghost", text: "← 返回登录", onclick: () => renderLogin() });
  let info;
  try {
    info = await api("GET", "/api/register");
  } catch (problem) {
    box.replaceChildren(el("h2", { text: "注册新账号" }), el("p", { class: "error", text: problem.message }), back);
    return;
  }
  if (!info.enabled) {
    box.replaceChildren(el("h2", { text: "注册新账号" }), el("p", { class: "error", text: info.reason || "服务器没有开放注册" }), back);
    return;
  }
  const c = info.commands;
  const lesson = el("div", { class: "register-lesson" },
    el("p", { text: `在网页注册的账号就是 ${info.server} 的游戏账号（AuthMe）。进服务器后还要用下面的命令，请先记住：` }),
    el("dl", {},
      el("dt", {}, el("code", { text: c.register })), el("dd", { text: "注册：第一次进服务器、还没有账号时用（在网页注册过就不用再注册）。" }),
      el("dt", {}, el("code", { text: c.login })), el("dd", { text: "登录：以后每次进服务器都要输入，密码就是这里设置的密码。" }),
      el("dt", {}, el("code", { text: c.changepassword })), el("dd", { text: "修改密码：在游戏里随时可以改；网页“账号安全”组件里也能改。" })),
    el("p", { class: "muted small", text: "命令都在聊天栏（按 T）里输入；密码不要告诉任何人，管理员也不会向你要密码。" }));
  const answers = {};
  const quiz = el("ol", { class: "register-quiz" }, ...info.questions.map((question) => {
    const name = "q-" + question.id;
    const options = [...question.options].sort(() => Math.random() - 0.5);
    const mark = el("span", { class: "small" });
    return el("li", {}, el("p", { text: question.text }), ...options.map((option) => el("label", { class: "register-option" },
      el("input", { type: "radio", name, value: option.value, onchange: () => {
        answers[question.id] = option.value;
        const right = option.value === question.answer;
        mark.textContent = right ? "✔ 正确" : "✘ 不对，再看看上面的说明";
        mark.className = "small " + (right ? "ok" : "error");
        check();
      } }), " ", el("code", { text: option.text }))), mark);
  }));
  const rules = info.rules;
  const name = el("input", { autocomplete: "username", placeholder: "游戏名", maxlength: String(rules.maxName || 16), required: "" });
  const password = el("input", { type: "password", autocomplete: "new-password", placeholder: "密码", maxlength: String(rules.maxPassword || 30), required: "" });
  const confirm = el("input", { type: "password", autocomplete: "new-password", placeholder: "再输入一次密码", maxlength: String(rules.maxPassword || 30), required: "" });
  const error = el("p", { class: "error", role: "alert" });
  const submit = el("button", { type: "submit", text: "注册", disabled: "" });
  const hint = el("p", { class: "muted small", text: `游戏名 ${rules.minName}–${rules.maxName} 个字符；密码 ${rules.minPassword}–${rules.maxPassword} 个字符` +
    (rules.maxPerIp ? `；同一 IP 最多注册 ${rules.maxPerIp} 个账号` : "") + "。" });
  const fields = el("fieldset", { disabled: "" }, el("legend", { text: "答对上面三道题后填写" }), name, password, confirm, hint);
  function check() {
    const done = info.questions.every((q) => answers[q.id] === q.answer);
    fields.disabled = !done;
    submit.disabled = !done;
  }
  const form = el("form", {
    onsubmit: async (event) => {
      event.preventDefault();
      error.textContent = "";
      if (password.value !== confirm.value) { error.textContent = "两次输入的密码不一致"; return; }
      submit.disabled = true;
      try {
        const result = await api("POST", "/api/register", { name: name.value.trim(), password: password.value, confirm: confirm.value, answers });
        await alertDialog(`注册成功！你的游戏名是 ${result.name}。\n\n请务必牢记密码：进服务器后用 /login <密码> 登录，网页也用这个密码登录。密码忘了只能找管理员重置。`);
        renderLogin(result.name);
      } catch (problem) {
        error.textContent = problem.message;
        submit.disabled = false;
      }
    },
  }, el("h3", { text: "小测验" }), quiz, fields, submit, error);
  box.replaceChildren(el("h2", { text: "注册新账号" }), lesson, form, back);
}
