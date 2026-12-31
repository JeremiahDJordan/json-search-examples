"""Check the offline guide and capture reference screenshots in Chromium."""
import json
from pathlib import Path
from urllib.parse import urlparse, unquote

from examples.prereqs import check, chromium
check('browser', 'site')

from playwright.sync_api import Error, sync_playwright

from build import GITHUB, PAGES, REDIRECTS, REPO, SITE, ROOT, url
from examples.render import filters

shots = ROOT / 'shots'
shots.mkdir(exist_ok=True)
chrome = chromium()
page_names = {url(page) for page in PAGES}
expected_files = page_names | set(REDIRECTS)
all_html = sorted(SITE.glob('*.html'))
if {file.name for file in all_html} != expected_files:
    raise SystemExit('Missing or extra pages. Run python3 build.py before checking the site.')
files = [SITE / url(page) for page in PAGES]
screenshots = {'setup': 6, 'folio': 1, 'shop': 3}


def check_images(page, theme):
    page.wait_for_function("""theme => [...document.images].every(image =>
        image.complete && image.naturalWidth && image.closest('a').href === image.currentSrc &&
        (!image.closest('picture') || image.currentSrc.endsWith('-' + theme + '.webp')))""",
                           arg=theme, timeout=3000)


def check_link(link, ids):
    parsed = urlparse(link)
    if link.startswith(GITHUB + '/'):
        kind, branch, path = link[len(GITHUB) + 1:].split('/', 2)
        assert branch == 'main' and kind in ('blob', 'tree'), link
        target = REPO / unquote(path)
        assert target.is_file() if kind == 'blob' else target.is_dir(), link
    elif parsed.scheme == 'https':
        assert parsed.hostname in ('cassandra.apache.org', 'github.com', 'huggingface.co', 'developer.apple.com'), link
    elif parsed.scheme == 'http':
        assert parsed.hostname == '127.0.0.1' and parsed.port in (31431, 31432, 31451, 31452), link
    else:
        target = Path(unquote(parsed.path))
        assert parsed.scheme == 'file' and target.is_file() and target.is_relative_to(SITE), link
        if parsed.fragment:
            assert parsed.fragment in ids[target], link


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
                assert page.locator('img').count() == screenshots.get(file.stem, 0)
                if file.stem in screenshots:
                    check_images(page, theme)
                    page.locator('#theme').click()
                    check_images(page, 'light' if theme == 'dark' else 'dark')
                    page.locator('#theme').click()
                    check_images(page, theme)
                    if width == 390:
                        page.locator('.sections summary').click()
                        assert page.locator('.sections a').first.is_visible()
                        page.locator('.sections summary').click()
                if file.stem in ('folio', 'shop'):
                    queries = page.locator('.snippet.json code').all_text_contents()
                    assert len(queries) == 2
                    for query in queries:
                        assert 'query' in json.loads(query)
                    assert page.locator('.snippet.cql').filter(has_text='ORDER BY embedding ANN OF ?').count() == 1
                if file.stem == 'folio':
                    assert page.locator('#on-a-mac').count() == 1
                    assert page.locator('.snippet.cql').count() == 2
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
                if file.stem in screenshots or file.stem in ('index', '03-filters', '06-vectors', '08-expr', '09-opensearch', '10-data-api', '12-reference'):
                    page.screenshot(path=str(shots / f'{file.stem}-{width}-{theme}.png'))
                if width == 390 and file.stem in ('02-index', '03-filters', '12-reference'):
                    section = {'02-index': 'one-partition-per-tenant', '03-filters': 'try-each-operator',
                               '12-reference': 'diagnose-a-refusal'}[file.stem]
                    page.locator('#' + section).evaluate('(el) => el.scrollIntoView()')
                    page.screenshot(path=str(shots / f'{section}-{width}-{theme}.png'))
                page.locator('.copy').first.focus()
                page.keyboard.press('Enter')
                page.locator('.copy').filter(has_text='Copied').first.wait_for(timeout=2000)
                assert not page.evaluate('window.getSelection().toString()')
                if file.stem == '03-filters':
                    assert page.locator('td .copy').count() == len(filters)
                    page.locator('td .copy').first.click()
                    page.locator('td .copy').filter(has_text='Copied').first.wait_for(timeout=2000)
                    assert not page.evaluate('window.getSelection().toString()')
            for link in targets:
                check_link(link, ids)
            for old, target in REDIRECTS.items():
                page.goto((SITE / old).as_uri())
                page.wait_for_url(f'**/{target}', timeout=3000)
            if width == 390:
                page.goto(files[0].as_uri())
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
            page.goto(files[0].as_uri())
            page.locator('#theme').focus()
            page.keyboard.press('Enter')
            assert page.locator('html').get_attribute('data-theme') != theme
            assert not errors, errors
            print(width, theme, len(files), 'pages and', len(REDIRECTS), 'redirects passed')
            context.close()
    browser.close()
