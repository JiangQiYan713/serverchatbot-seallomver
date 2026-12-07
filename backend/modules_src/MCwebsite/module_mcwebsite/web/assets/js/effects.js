// 生日特效：页面顶部的祝福横幅 + 彩纸和烟花（canvas，约 7 秒）。系统设置了“减少动态效果”时只显示横幅。
"use strict";
import { el } from "./core.js";

const SHOWN_KEY = "mcweb-birthday-shown";
const COLORS = ["#f5c542", "#ff6b6b", "#4dabf7", "#69db7c", "#da77f2", "#ffa94d", "#ffffff"];

function banner(name) {
  document.querySelector(".birthday-banner")?.remove();
  const node = el("div", { class: "birthday-banner", role: "status" },
    el("span", { class: "birthday-cake", text: "🎂" }),
    el("span", { text: `${name}，祝你生日快乐！` }),
    el("button", { type: "button", class: "ghost small", text: "×", "aria-label": "关闭", onclick: () => node.remove() }));
  document.body.append(node);
  setTimeout(() => node.classList.add("fade"), 12000);
  setTimeout(() => node.remove(), 13000);
}

function confetti() {
  const canvas = el("canvas", { class: "birthday-canvas", "aria-hidden": "true" });
  document.body.append(canvas);
  const context = canvas.getContext("2d");
  const ratio = window.devicePixelRatio || 1;
  const resize = () => {
    canvas.width = innerWidth * ratio; canvas.height = innerHeight * ratio;
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
  };
  resize();
  addEventListener("resize", resize);
  const pieces = [];
  const sparks = [];
  for (let i = 0; i < 160; i++) {
    pieces.push({ x: Math.random() * innerWidth, y: -20 - Math.random() * innerHeight * 0.6, w: 6 + Math.random() * 6, h: 8 + Math.random() * 8,
      vx: -1 + Math.random() * 2, vy: 2 + Math.random() * 3, a: Math.random() * Math.PI, va: -0.2 + Math.random() * 0.4,
      color: COLORS[i % COLORS.length] });
  }
  const burst = () => {
    const x = innerWidth * (0.15 + Math.random() * 0.7), y = innerHeight * (0.12 + Math.random() * 0.3);
    const color = COLORS[Math.floor(Math.random() * (COLORS.length - 1))];
    for (let i = 0; i < 60; i++) {
      const angle = (Math.PI * 2 * i) / 60, speed = 2 + Math.random() * 3;
      sparks.push({ x, y, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed, life: 60 + Math.random() * 30, color });
    }
  };
  const started = performance.now();
  let nextBurst = 0;
  function frame(now) {
    const elapsed = now - started;
    context.clearRect(0, 0, innerWidth, innerHeight);
    if (elapsed < 4500 && elapsed > nextBurst) { burst(); nextBurst = elapsed + 600 + Math.random() * 500; }
    for (const p of pieces) {
      p.x += p.vx; p.y += p.vy; p.a += p.va;
      if (elapsed < 4000 && p.y > innerHeight + 20) { p.y = -20; p.x = Math.random() * innerWidth; }
      context.save(); context.translate(p.x, p.y); context.rotate(p.a);
      context.fillStyle = p.color; context.fillRect(-p.w / 2, -p.h / 2, p.w, p.h * Math.abs(Math.cos(p.a)) + 2);
      context.restore();
    }
    for (let i = sparks.length - 1; i >= 0; i--) {
      const s = sparks[i];
      s.x += s.vx; s.y += s.vy; s.vy += 0.05; s.vx *= 0.985; s.life -= 1;
      if (s.life <= 0) { sparks.splice(i, 1); continue; }
      context.globalAlpha = Math.min(1, s.life / 40);
      context.fillStyle = s.color;
      context.beginPath(); context.arc(s.x, s.y, 2.2, 0, Math.PI * 2); context.fill();
      context.globalAlpha = 1;
    }
    if (elapsed < 8000) requestAnimationFrame(frame);
    else { removeEventListener("resize", resize); canvas.remove(); }
  }
  requestAnimationFrame(frame);
}

// force：不管今天是否已经放过（组件里的“再放一次”）。
export function celebrate(name, force = false) {
  const today = new Date().toDateString();
  if (!force && localStorage.getItem(SHOWN_KEY) === `${name}|${today}`) {
    banner(name);  // 横幅每次打开都显示，彩纸一天一次
    return;
  }
  localStorage.setItem(SHOWN_KEY, `${name}|${today}`);
  banner(name);
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) confetti();
}
