"""Take the screenshots of Folio and the quick start from the running example apps."""
import base64
import os
from pathlib import Path

from examples.prereqs import check, chromium
check('browser')

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parent.parent
FOLIO = os.getenv('FOLIO_URL', 'http://127.0.0.1:31451')
SHOP = os.getenv('SHOP_URL', 'http://127.0.0.1:31452')
SKU = 'TT-OWR-10000'

# Outline each target and point an arrow at it from a numbered label at (x, y) in the window.
MARK = """marks => {
  const color = '#c2185b', space = 'http://www.w3.org/2000/svg'
  const layer = document.createElement('div')
  layer.popover = 'manual'
  layer.style.cssText = 'position:fixed;inset:0;width:auto;height:auto;margin:0;padding:0;border:0;background:none;overflow:visible'
  const svg = document.createElementNS(space, 'svg')
  svg.style.cssText = 'position:absolute;left:0;top:0;overflow:visible'
  layer.append(svg)
  document.body.append(layer)
  layer.showPopover()
  function draw(tag, attributes) {
    const shape = document.createElementNS(space, tag)
    for (const [name, value] of Object.entries(attributes)) shape.setAttribute(name, value)
    svg.append(shape)
  }
  marks.forEach(([target, text, x, y], i) => {
    const box = target.getBoundingClientRect(), pad = 5
    const left = box.left - pad, top = box.top - pad
    const right = left + box.width + 2 * pad, bottom = top + box.height + 2 * pad
    draw('rect', {x: left, y: top, width: right - left, height: bottom - top, rx: 9, fill: 'none', stroke: color, 'stroke-width': 3})
    const label = document.createElement('div')
    label.innerHTML = '<b style="background:#fff;color:' + color + ';border-radius:99px;min-width:22px;text-align:center"></b><span></span>'
    label.firstChild.textContent = i + 1
    label.lastChild.textContent = text
    label.style.cssText = 'position:absolute;display:flex;gap:8px;white-space:nowrap;padding:6px 13px 6px 7px;border-radius:99px;' +
      'color:#fff;background:' + color + ';font:600 15px/22px system-ui,sans-serif;box-shadow:0 2px 9px #0005'
    label.style.left = x + 'px'
    label.style.top = y + 'px'
    layer.append(label)
    const from = label.getBoundingClientRect()
    const {left: l, top: t, right: r, bottom: b} = from
    const clamp = (value, low, high) => Math.max(low, Math.min(high, value))
    let start, end
    if (l > right || r < left) {
      const side = l > right
      start = [side ? l : r, (t + b) / 2]
      end = [side ? right : left, clamp(start[1], top + 12, bottom - 12)]
      if (bottom - top < 24) end[1] = (top + bottom) / 2
    } else {
      const below = t > bottom
      start = [(l + r) / 2, below ? t : b]
      end = [clamp(start[0], left + 12, right - 12), below ? bottom : top]
      if (right - left < 24) end[0] = (left + right) / 2
    }
    const dx = end[0] - start[0], dy = end[1] - start[1], length = Math.hypot(dx, dy)
    const [ux, uy] = [dx / length, dy / length]
    const base = [end[0] - ux * 12, end[1] - uy * 12]
    draw('line', {x1: start[0], y1: start[1], x2: base[0], y2: base[1], stroke: color, 'stroke-width': 3})
    draw('path', {d: `M${end} L${base[0] - uy * 7},${base[1] + ux * 7} L${base[0] + uy * 7},${base[1] - ux * 7} Z`, fill: color})
  })
}"""

WEBP = """async data => {
  const image = new Image()
  image.src = 'data:image/png;base64,' + data
  await image.decode()
  const canvas = document.createElement('canvas')
  canvas.width = image.width
  canvas.height = image.height
  canvas.getContext('2d').drawImage(image, 0, 0)
  return canvas.toDataURL('image/webp', .82).split(',')[1]
}"""


def save(page, name, theme, clip, *marks):
    x, y, width, height = clip
    page.evaluate(MARK, [[page.locator(target).first.element_handle(), *rest] for target, *rest in marks])
    png = page.screenshot(clip={'x': x, 'y': y, 'width': width, 'height': height})
    blank = page.context.new_page()
    webp = blank.evaluate(WEBP, base64.b64encode(png).decode())
    blank.close()
    path = REPO / 'apps' / f'{name}-{theme}.webp'
    path.write_bytes(base64.b64decode(webp))
    print(path.relative_to(REPO), path.stat().st_size // 1024, 'KiB')


def ask(page, question, width):
    page.set_viewport_size({'width': width, 'height': 1295})
    page.goto(FOLIO)
    page.locator('#submit:enabled').wait_for()
    page.locator('#question').fill(question)
    page.locator('#submit').click()
    page.locator('#submit:enabled').wait_for(timeout=60000)


def answer(page, theme):
    ask(page, 'How do I list snapshots?', 1280)
    save(page, 'rag/images/answer', theme, (0, 0, 1280, 1295))


def folio(page, theme):
    ask(page, 'How does compaction work?', 1400)
    page.locator('#answer a').first.click()
    page.locator('#steps summary').first.click()
    page.evaluate('scrollTo(0, 0)')
    save(page, 'rag/images/quickstart', theme, (190, 290, 1210, 905),
         ('#question', 'Ask', 1225, 352),
         ('#answer a', 'Click a citation', 610, 757),
         ('.passage[open] p', 'Read the passage', 610, 866),
         ('.passage[open] small a', 'Open the original page', 330, 1150),
         ('#steps summary', 'Open a search', 1225, 675),
         ('#steps pre', 'CQL', 1225, 740),
         ('#steps small + pre', 'Bound JSON', 1225, 935))


def search(page, theme):
    page.goto(SHOP + '/?q=Kestrel+parkas')
    page.locator('.product-card').first.wait_for()
    save(page, 'store/images/quickstart-search', theme, (0, 30, 1180, 730),
         ('#global-search-input', 'Search for Kestrel parkas', 300, 138),
         ('#open-trace-btn', 'Open How made', 840, 138))
    page.reload()
    page.locator('.product-card').first.wait_for()
    page.locator('#open-trace-btn').click()
    card = page.locator('.trace-card', has=page.locator('summary', has_text='top ·')).first
    card.evaluate("card => { card.id = 'shown' }")
    page.locator('#shown').evaluate("card => card.scrollIntoView({block: 'center'})")
    save(page, 'store/images/quickstart-queries', theme, (300, 0, 880, 900),
         ('#shown summary', 'The product search', 370, 180),
         ('#shown pre', 'Read the CQL and JSON', 340, 340))


def admin(page, theme):
    page.goto(f'{SHOP}/admin?sku={SKU}')
    stock = page.locator('#edit-stock')
    before = stock.input_value()
    stock.fill('25')
    page.locator('#admin-save-btn').click()
    page.locator('#saved.notice-banner').wait_for()
    save(page, 'store/images/quickstart-admin', theme, (0, 30, 1180, 560),
         ('#admin-edit-form .split', 'Change the price or stock', 120, 420),
         ('#admin-save-btn', 'Save', 300, 496),
         ('#saved', 'A search found the change', 900, 300))
    page.reload()
    stock.fill(before)
    page.locator('#admin-save-btn').click()
    page.locator('#saved.notice-banner').wait_for()


themes = ('light', 'dark')
if __name__ == '__main__':
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium())
        for theme in themes:
            context = browser.new_context(viewport={'width': 1180, 'height': 900}, color_scheme=theme, device_scale_factor=1.5)
            for take in (answer, folio, search, admin):
                page = context.new_page()
                take(page, theme)
                page.close()
            context.close()
        browser.close()
