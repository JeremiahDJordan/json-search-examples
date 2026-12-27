"""Check the offline guide and capture reference screenshots in Chromium."""
from pathlib import Path
from urllib.parse import urlparse, unquote

from examples.prereqs import check, chromium
check('browser', 'site')

from playwright.sync_api import Error, sync_playwright

from build import SITE, ROOT

shots = ROOT / 'shots'
shots.mkdir(exist_ok=True)
chrome = chromium()
files = sorted(SITE.glob('*.html'))
if len(files) != 9:
    raise SystemExit('Missing pages. Run python3 build.py before checking the site.')
with sync_playwright() as playwright:
    try:
        browser = playwright.chromium.launch(executable_path=chrome)
    except Error as error:
        raise SystemExit('Chromium could not start. Run python3 -m playwright install --with-deps chromium '
                         'or set CHROMIUM to an installed browser. ' + str(error).splitlines()[0]) from None
    for width in (1280, 390):
        for theme in ('light', 'dark'):
            context = browser.new_context(viewport={'width': width, 'height': 900}, color_scheme=theme)
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('request', lambda req: errors.append(req.url) if not req.url.startswith('file:') else None)
            targets = []
            ids = {}
            for file in files:
                page.goto(file.as_uri())
                assert page.locator('html').get_attribute('data-theme') == theme
                assert page.locator('nav a[aria-current=page]').count() == 1
                assert page.locator('img').count() == 0
                assert page.locator('.snippet .copy').count() == page.locator('pre').count() > 0
                page.locator('.skip').focus()
                page.keyboard.press('Enter')
                assert page.evaluate("document.activeElement.id === 'main'")
                page.evaluate('window.scrollTo(0, 0)')
                bad = page.evaluate("""() => [...document.querySelectorAll('html,pre,td,main,figure,button,table')]
                    .filter(e => e.clientWidth > 0 && e.scrollWidth > e.clientWidth + 1)
                    .map(e=>[e.tagName,e.clientWidth,e.scrollWidth,e.textContent.slice(0,40)])""")
                assert not bad, (file, width, bad)
                targets.extend(page.locator('a').evaluate_all('(links) => links.map(a=>a.href)'))
                ids[file] = page.locator('[id]').evaluate_all('(els) => els.map(el=>el.id)')
                if file.stem in ('index', '03-filters', '06-vectors', '09-reference'):
                    page.screenshot(path=str(shots / f'{file.stem}-{width}-{theme}.png'))
                if width == 390 and file.stem in ('02-index', '03-filters', '09-reference'):
                    section = {'02-index': 'one-partition-per-tenant', '03-filters': 'try-each-operator',
                               '09-reference': 'diagnose-a-refusal'}[file.stem]
                    page.locator('#' + section).evaluate('(el) => el.scrollIntoView()')
                    page.screenshot(path=str(shots / f'{section}-{width}-{theme}.png'))
                page.locator('.copy').first.focus()
                page.keyboard.press('Enter')
                page.locator('.copy').filter(has_text='Copied').first.wait_for(timeout=2000)
                assert not page.evaluate('window.getSelection().toString()')
                if file.stem == '03-filters':
                    assert page.locator('td .copy').count() == 25
                    page.locator('td .copy').first.click()
                    page.locator('td .copy').filter(has_text='Copied').first.wait_for(timeout=2000)
                    assert not page.evaluate('window.getSelection().toString()')
            for link in targets:
                parsed = urlparse(link)
                target = Path(unquote(parsed.path))
                assert target.is_file() and target.is_relative_to(SITE), link
                if parsed.fragment:
                    assert parsed.fragment in ids[target], link
            if width == 390:
                page.locator('#menu').focus()
                page.keyboard.press('Enter')
                assert page.locator('nav').is_visible()
                assert page.locator('nav a').first.evaluate('(el) => document.activeElement === el')
                page.keyboard.press('Escape')
                assert not page.locator('nav').is_visible()
                assert page.evaluate("document.activeElement.id === 'menu'")
                page.keyboard.press('Enter')
                page.locator('nav a').last.focus()
                page.keyboard.press('Tab')
                assert not page.locator('nav').is_visible()
            page.locator('#theme').focus()
            page.keyboard.press('Enter')
            assert page.locator('html').get_attribute('data-theme') != theme
            assert not errors, errors
            print(width, theme, len(files), 'pages passed')
            context.close()
    browser.close()
