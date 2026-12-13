// CSS inside a Shadow DOM: a stylesheet written for the whole page applies to one element only.
// Used by the 预览 buttons of the CSS library (each drawn with its own CSS) and by
// module_social's profiles shown with their owner's CSS slot (主页外观).
"use strict";

// :root → :host, and :root[attr]:not(…) → :host([attr]:not(…)) (a compound on the host must be inside :host(…));
// @import is dropped (a shadow root's constructed sheets cannot load others).
export function scopeCss(css) {
  return css.replace(/:root((?:\[[^\]]*\]|:not\([^)]*\))*)/g, (_, rest) => (rest ? `:host(${rest})` : ":host"))
    .replace(/@import[^;]*;/g, "");
}

export function scopedSheet(css) {
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(scopeCss(css));
  return sheet;
}

const loaded = new Map();
// A stylesheet of the site (e.g. /assets/style.css), fetched once and scoped.
export function siteSheet(url) {
  if (!loaded.has(url)) {
    loaded.set(url, fetch(url, { credentials: "same-origin" }).then((r) => r.text()).then(scopedSheet)
      .catch((error) => { loaded.delete(url); throw error; }));
  }
  return loaded.get(url);
}
