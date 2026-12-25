"""发布前的网页排版检查（2.12.0-beta.4 起放进仓库）。

把账号能看到的每个组件按最小尺寸放进一个临时标签页，在电脑（1280 宽）和手机（390 / 360 宽）上检查：
  - 伸出组件（没有在自己的滚动区里）、组件本身出现横向滚动条、文字溢出；
  - 窄格子里一行只有几个字（“一字一行”）、表格里某一行特别高；
  - 手机上整个页面被撑宽、控制台错误。
检查完把账号原来的设置（布局）写回去。有问题时退出码为 1。

需要 Playwright（pip install playwright && playwright install chromium），对一个正在运行的网站：
    python tools/ui_audit.py --base https://127.0.0.1:18443 --user steve --password ... [--owner-token ...] [--out audit]
用测试站和测试账号：检查期间这个账号的布局会被临时换掉。--owner-token 用来让 owner 组件也一起检查（提权令牌只能用一次）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

AUDIT = r"""
(card) => {
  const body = card.querySelector('.card-body') || card;
  const br = body.getBoundingClientRect();
  const desc = (e) => { const t = (e.innerText || e.value || e.placeholder || '').trim().replace(/\s+/g, ' ').slice(0, 40);
    return `${e.tagName.toLowerCase()}${e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\s+/).join('.') : ''}「${t}」`; };
  const clipping = (e) => { for (let a = e.parentElement; a && a !== body; a = a.parentElement) {
    const s = getComputedStyle(a); if (['auto', 'scroll', 'hidden', 'clip'].includes(s.overflowX)) return a; } return null; };
  const visible = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
  const out = { hscroll: 0, sticking: [], spill: [], narrow: [], tallRows: [], innerScroll: [] };
  if (body.scrollWidth > body.clientWidth + 2) out.hscroll = body.scrollWidth - body.clientWidth;
  const all = [...body.querySelectorAll('*')].filter(visible);
  for (const e of all) {
    const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    const clip = clipping(e);
    if (r.right > br.right + 2 && !clip) {
      // deepest only
      if (![...e.children].some((c) => visible(c) && c.getBoundingClientRect().right > br.right + 2)) out.sticking.push(desc(e) + ` +${Math.round(r.right - br.right)}px`);
    }
    if (['auto', 'scroll'].includes(s.overflowX) && e.scrollWidth > e.clientWidth + 2 && e !== body) out.innerScroll.push(desc(e).slice(0, 50));
    const text = [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').trim();
    if (text && s.overflowX === 'visible' && e.scrollWidth > e.clientWidth + 2 && e.children.length === 0 && !['inline'].includes(s.display)) out.spill.push(desc(e));
    if (text.length >= 4) {
      const lh = parseFloat(s.lineHeight) || parseFloat(s.fontSize) * 1.4;
      // height of the text itself (a range), not of the box
      // only the element's own text (a badge or icon inside, e.g. an unread count on a chip, is not a line)
      const rects = [...e.childNodes].filter((n) => n.nodeType === 3 && n.textContent.trim()).flatMap((n) => {
        const range = document.createRange(); range.selectNodeContents(n); return [...range.getClientRects()]; });
      const tops = new Set(rects.map((q) => Math.round(q.top)));
      const lines = tops.size;
      const chars = [...text].length;
      if (lines >= 3 && chars / lines < 6 && r.width < 140) out.narrow.push(`${desc(e)} ${lines}行/${Math.round(r.width)}px`);
    }
  }
  const trs = [...body.querySelectorAll('tr')].filter(visible).map((tr) => tr.getBoundingClientRect().height);
  if (trs.length > 2) { const m = [...trs].sort((a, b) => a - b)[Math.floor(trs.length / 2)];
    body.querySelectorAll('tr').forEach((tr) => { const h = tr.getBoundingClientRect().height; if (h > Math.max(60, m * 2.5)) out.tallRows.push(`${desc(tr).slice(0, 50)} ${Math.round(h)}px (中位 ${Math.round(m)})`); }); }
  out.scrollH = body.scrollHeight; out.clientH = body.clientHeight; out.width = Math.round(br.width);
  out.errors = [...card.querySelectorAll('.error')].filter(visible).map((e) => e.innerText.slice(0, 60));
  out.sticking = out.sticking.slice(0, 6); out.spill = out.spill.slice(0, 6); out.narrow = out.narrow.slice(0, 6); out.innerScroll = out.innerScroll.slice(0, 3);
  return out;
}
"""


async def api(page, method: str, path: str, body=None):
    return await page.evaluate("""async ([m, p, b]) => {
        const r = await fetch(p, {method: m, credentials: 'same-origin',
            headers: {'X-Requested-With': 'mcweb', ...(b === null ? {} : {'Content-Type': 'application/json'})},
            body: b === null ? undefined : JSON.stringify(b)});
        let j = null; try { j = await r.json(); } catch (e) {}
        return [r.status, j]; }""", [method, path, body])


def pack(widgets: list[dict]) -> list[dict]:
    """Widgets at their minimum size, row by row on the 10-column grid."""
    items, x, y, row_h = [], 0, 0, 0
    for w in widgets:
        if x + w["minW"] > 10:
            x, y, row_h = 0, y + row_h, 0
        items.append({"id": w["id"], "x": x, "y": y, "w": w["minW"], "h": w["minH"], "gap": None})
        x += w["minW"]
        row_h = max(row_h, w["minH"])
    return items


async def measure(page, ids: list[str]) -> dict:
    result = {}
    for wid in ids:
        card = page.locator(f".card.widget-{wid}")
        result[wid] = await card.first.evaluate(AUDIT) if await card.count() else None
    return result


def problems(report: dict, ids: list[str]) -> list[str]:
    found = []
    for mode in ("desktop_min", "phone390", "phone360"):
        if mode not in report:
            continue
        for wid in ids:
            a = report[mode].get(wid)
            if a is None:
                continue
            bits = [f"组件横向滚动 +{a['hscroll']}px"] if a["hscroll"] else []
            for key, name in (("sticking", "伸出组件"), ("spill", "文字溢出"), ("narrow", "一字一行"), ("tallRows", "表格行过高")):
                if a[key]:
                    bits.append(f"{name}: {'; '.join(a[key][:3])}")
            if bits:
                found.append(f"[{mode}] {wid}（{a['width']}px）" + " | ".join(bits))
    for vw in (390, 360):
        if f"phone{vw}" in report and report[f"phone{vw}_page_overflow"] > 0:
            found.append(f"[phone{vw}] 整个页面被撑宽 {report[f'phone{vw}_page_overflow']}px")
    for key in ("desktop_min_errors", "phone390_errors", "phone360_errors"):
        if report.get(key):
            found.append(f"[{key}] 脚本错误: " + "; ".join(report[key][:5]))
    return found


async def run(args) -> int:
    from playwright.async_api import async_playwright

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report: dict = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(ignore_https_errors=args.insecure, viewport={"width": 1280, "height": 900}, locale="zh-CN")
        page = await ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
        failed: set[str] = set()      # requests that failed (missing skins, a map that is not running…): warnings only
        page.on("response", lambda r: failed.add(f"{r.status} {r.request.method} {r.url.split('?')[0]}") if r.status >= 400 else None)
        await page.goto(args.base + "/")
        status, data = await api(page, "POST", "/api/login", {"name": args.user, "password": args.password})
        if status != 200:
            print(f"登录失败：{status} {data}", file=sys.stderr)
            return 2
        if args.owner_token:
            await api(page, "POST", "/api/owner/elevate", {"token": args.owner_token})
        _, me = await api(page, "GET", "/api/me")
        saved = me["settings"]
        widgets = [w for w in me["widgets"] if not args.only or w["id"] in args.only]
        ids = [w["id"] for w in widgets]
        try:
            settings = json.loads(json.dumps(saved))
            settings["layout"] = {"tabs": [{"id": "uiaudit", "name": "排版检查", "hidden": False, "widgets": pack(widgets)}],
                                  "gap": True, "share": {"hidden": True}}
            status, data = await api(page, "PUT", "/api/settings", settings)
            if status != 200:
                print(f"保存临时布局失败：{status} {data}", file=sys.stderr)
                return 2
            sizes = [("desktop_min", (args.desktop_width, 900))]
            if not (args.try_columns or args.try_rows):
                sizes += [("phone390", (390, 800)), ("phone360", (360, 800))]
            for name, size in sizes:
                errors.clear()
                await page.set_viewport_size({"width": size[0], "height": size[1]})
                await page.goto(args.base + "/#tab=uiaudit")
                await page.reload()
                await page.wait_for_timeout(args.wait * 1000)
                if (args.try_columns or args.try_rows) and name == "desktop_min":
                    # 试一个更小的最小宽度：只在页面里把每个组件改成 N 格宽（保存的布局会被夹到现有最小宽度）
                    await page.evaluate("""([n, tall, less]) => {
                        const cards = [...document.querySelectorAll('.board > .card')];
                        cards.forEach((c, i) => {
                          const m = c.style.gridColumn.match(/(\\d+) \\/ span (\\d+)/);
                          const r = c.style.gridRow.match(/(\\d+) \\/ span (\\d+)/);
                          const w = n || (m ? +m[2] : 3);     // 0: keep each widget's own width
                          if (less && r) c.style.gridRow = `${r[1]} / span ${Math.max(1, +r[2] - less)}`;
                          if (tall) {   // each card alone in a 40-row band, so nothing overlaps
                            c.style.gridColumn = `1 / span ${w}`; c.style.gridRow = `${1 + i * 40} / span 40`;
                          } else if (m) c.style.gridColumn = `${m[1]} / span ${w}`;
                        });
                        if (tall) document.querySelector('.board').style.setProperty('--rows', String(cards.length * 40));
                    }""",
                                        [args.try_columns, args.tall, args.try_rows])
                    await page.wait_for_timeout(2000)
                report[name] = await measure(page, ids)
                report[f"{name}_errors"] = errors[:]
                if name != "desktop_min":
                    report[f"{name}_page_overflow"] = await page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
                for wid in ids:
                    card = page.locator(f".card.widget-{wid}")
                    if await card.count():
                        await card.first.screenshot(path=str(out / f"{name}_{wid}.png"))
        finally:
            await api(page, "PUT", "/api/settings", saved)
        await browser.close()
    report["failed_requests"] = sorted(failed)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    found = problems(report, ids)
    what = "电脑最小尺寸、手机 390 / 360 宽"
    if args.try_columns or args.try_rows:
        what = f"电脑 {args.desktop_width} 宽" + (f"、每个组件 {args.try_columns} 格宽" if args.try_columns else "") + \
            (f"、比最小高度矮 {args.try_rows} 格" if args.try_rows else "")
    print(f"检查了 {len(ids)} 个组件（{what}），截图和 report.json 在 {out}/")
    for line in found:
        print(line)
    if report["failed_requests"]:
        print("提示（不算问题）：这些请求失败了，通常是测试站没有对应的插件或数据：")
        for line in report["failed_requests"][:20]:
            print("  " + line)
    print("没有发现问题。" if not found else f"发现 {len(found)} 处问题。")
    return 1 if found else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="网页排版检查：每个组件按最小尺寸、在手机宽度下检查溢出和一字一行")
    parser.add_argument("--base", required=True, help="网站地址，例如 https://127.0.0.1:18443")
    parser.add_argument("--user", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--owner-token", default="", help="owner 提权令牌（可选，一并检查 owner 组件）")
    parser.add_argument("--only", nargs="*", help="只检查这些组件 ID")
    parser.add_argument("--out", default="audit")
    parser.add_argument("--try-columns", type=int, default=0, metavar="N",
                        help="只在电脑上检查，把每个组件改成 N 格宽（看能不能把最小宽度改成 N）")
    parser.add_argument("--try-rows", type=int, default=0, metavar="N",
                        help="只在电脑上检查，把每个组件改成比最小高度矮 N 格（看能不能把最小高度改小）")
    parser.add_argument("--tall", action="store_true", help="和 --try-columns 一起用：组件改得很高，截图里能看到全部内容")
    parser.add_argument("--desktop-width", type=int, default=1280, help="电脑窗口宽度（默认 1280）")
    parser.add_argument("--wait", type=int, default=9, help="每次打开页面后等组件加载的秒数")
    parser.add_argument("--insecure", action="store_true", help="接受自签名证书（本地测试站）")
    sys.exit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()
