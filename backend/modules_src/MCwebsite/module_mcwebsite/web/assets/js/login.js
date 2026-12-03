// 登录页：游戏名 + AuthMe 密码，或游客进入。
"use strict";
import { api, el, me } from "./core.js";

export function showMessage(text) {
  const app = document.getElementById("app");
  app.replaceChildren(el("p", { class: "error center", text }));
}

// ------------------------------------------------------------------- login

export function renderLogin() {
  document.getElementById("account").hidden = true;
  const error = el("p", { class: "error", role: "alert" });
  const name = el("input", { name: "name", autocomplete: "username", placeholder: "游戏名", maxlength: "32", required: "" });
  const password = el("input", { name: "password", type: "password", autocomplete: "current-password", placeholder: "游戏内的登录密码（AuthMe）", required: "" });
  const submit = el("button", { type: "submit", text: "登录" });
  const form = el("form", {
    onsubmit: async (event) => {
      event.preventDefault();
      submit.disabled = true;
      error.textContent = "";
      try {
        await api("POST", "/api/login", { name: name.value.trim(), password: password.value });
        location.reload();
      } catch (problem) {
        error.textContent = problem.message;
        submit.disabled = false;
      }
    },
  }, name, password, submit, error);
  if (!me.passwordLogin) {
    for (const input of [name, password, submit]) input.disabled = true;
  }
  const box = el("section", { class: "login card" },
    el("h2", { text: "登录" }),
    me.loginNotice ? el("p", { class: "notice muted", text: me.loginNotice }) : null,
    form);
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
