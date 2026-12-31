"""Build a static site from the guide and the example app READMEs."""
import re
import shutil
import zipfile
from pathlib import Path

from examples.prereqs import check
check('site')

import markdown
from examples.render import sync

ROOT = Path(__file__).resolve().parent
SITE = ROOT / 'site'
REPO = ROOT.parent
GITHUB = 'https://github.com/JeremiahDJordan/json-search-examples'
CHAPTERS = sorted(ROOT.glob('[0-9]*.md'))
APPS = {
    REPO / 'README.md': ('setup.html', 'Build and start'),
    REPO / 'apps/rag/README.md': ('folio.html', 'Folio'),
    REPO / 'apps/store/README.md': ('shop.html', 'Tarn &amp; Timber'),
}
PAGES = CHAPTERS + list(APPS)
NAV = ['Quickstart', 'Index options', 'Filters', 'Sorting and paging', 'Text search',
       'Vector search', 'Recipes', 'Dynamic expr', 'OpenSearch', 'Data API',
       'Drivers', 'Reference']
NAV.extend(label for _, label in APPS.values())
REDIRECTS = {
    '08-drivers.html': '11-drivers.html',
    '09-reference.html': '12-reference.html',
}


def url(page):
    if page in APPS:
        return APPS[page][0]
    return 'index.html' if page == PAGES[0] else page.stem + '.html'


def link(page, href):
    if href == 'https://jeremiahdjordan.github.io/json-search-examples/':
        return 'index.html'
    if href.startswith(('#', 'https://', 'http://')):
        return href
    path, _, fragment = href.partition('#')
    target = (page.parent / path).resolve()
    if target.is_dir() and target != page.parent and target / 'README.md' in APPS:
        target /= 'README.md'
    if target in PAGES:
        path = url(target)
    elif page in APPS:
        kind = 'tree' if target.is_dir() else 'blob'
        path = f'{GITHUB}/{kind}/main/{target.relative_to(REPO)}'
    return path + ('#' + fragment if fragment else '')


def screenshot(page, match):
    source = (page.parent / match[2]).resolve()
    destination = SITE / source.relative_to(REPO)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(source, destination)
    return f'{match[1]}="{destination.relative_to(SITE)}"'


def code_block(match):
    language, code = match.groups()
    if language == 'cql':
        code = re.sub(r'\b(SELECT|WHERE|CREATE|FROM|CUSTOM|INDEX|ON|AND|OR|NOT|IN|BETWEEN|'
                      r'IS NOT NULL|IS NULL|IS NOT MISSING|IS MISSING|NOT CONTAINS|CONTAINS|'
                      r'NOT LIKE|LIKE|ESCAPE|TOKEN_LIKE|TOKEN_REGEX|TOKEN_RLIKE|TOKEN_FUZZY|'
                      r'REGEX|RLIKE|FUZZY|ORDER BY|ASC|DESC|NULLS FIRST|NULLS LAST|BM25 OF|ANN OF|'
                      r'PRIMARY KEY|WITH OPTIONS|WITH|IF NOT EXISTS|USING|LIMIT|OFFSET|KEYSPACE|'
                      r'TABLE|INSERT INTO|VALUES|UPDATE|SET|DELETE)\b',
                      r'<b>\1</b>', code)
    title = 'Result' if language == 'text' else language
    return (f'<div class="snippet {language}"><div class="bar"><span>{title}</span>'
            f'<button class="copy" aria-label="Copy {title}">Copy</button></div>'
            f'<pre><code>{code}</code></pre></div>')


def page_html(page, index):
    md = markdown.Markdown(extensions=['fenced_code', 'tables', 'toc', 'sane_lists'])
    body = md.convert(page.read_text())
    title = md.toc_tokens[0]['name']
    sections = md.toc_tokens[0]['children']
    body = re.sub(r'<pre><code class="language-(\w+)">(.*?)</code></pre>', code_block, body, flags=re.S)
    body = re.sub(r'href="([^"]+)"', lambda m: f'href="{link(page, m[1])}"', body)
    if page in APPS:
        body = re.sub(r'(src|srcset)="([^"]+\.webp)"', lambda m: screenshot(page, m), body)

    def inline(match):
        return '<figure>' + (ROOT / match[1]).read_text() + '</figure>'
    body = re.sub(r'<p><img alt="[^"]*" src="([-a-z]+\.svg)" /></p>', inline, body)
    links = ''
    for n, item in enumerate(PAGES):
        current = ' aria-current="page"' if item == page else ''
        if n == len(CHAPTERS):
            links += '<div class="label">Example apps</div>'
        number = f'<span>{n + 1:02}</span>' if item in CHAPTERS else ''
        links += f'<a href="{url(item)}"{current}>{number}{NAV[n]}</a>'
    category = 'apps' if page in APPS else 'guide'
    group = 'Example apps' if page in APPS else f'Chapter {index+1:02}'
    contents = ''
    for section in sections:
        contents += f'<a href="#{section["id"]}">{section["name"]}</a>'
        if page in APPS:
            for child in section['children']:
                contents += f'<a class="sub" href="#{child["id"]}">{child["name"]}</a>'
    if page in APPS:
        menu = f'<details class="sections"><summary>On this page</summary>{contents}</details>'
        body = body.replace('</h1>', '</h1>' + menu, 1)
    prev = f'<a href="{url(PAGES[index-1])}">← {NAV[index-1]}</a>' if index else ''
    following = f'<a href="{url(PAGES[index+1])}">{NAV[index+1]} →</a>' if index+1 < len(PAGES) else ''
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Cassandra JSON search</title>
<link rel="icon" href="icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="guide.css">
<script src="guide.js"></script></head>
<body><a class="skip" href="#main">Skip to article</a>
<header><div class="top">
<a class="brand" href="index.html">
<svg viewBox="0 0 36 36" width="34" height="34" aria-hidden="true"><rect width="36" height="36" rx="9" fill="currentColor"/>
<g fill="none" stroke="var(--paper)" stroke-width="2.3" stroke-linecap="round"><path d="M11 8q-3 0-3 3v4l-2 3 2 3v4q0 3 3 3M25 8q3 0 3 3v4l2 3-2 3v4q0 3-3 3"/><circle cx="17" cy="16" r="4.5"/><path d="m20.5 19.5 3.5 4"/></g></svg>
JSON search</a><span class="product">Cassandra 5.0</span>
<button id="menu" aria-controls="chapters" aria-expanded="false">Chapters</button>
<button id="theme" aria-label="Switch theme">Theme</button></div></header>
<div class="grid"><nav id="chapters" aria-label="Chapters"><div class="label">User guide</div>{links}
<a class="download" href="examples.zip">Guide examples (.zip) ↓</a></nav>
<main id="main" class="{category}" tabindex="-1"><div class="eyebrow">{group} <i></i> {NAV[index]}</div>
{body}<footer>{prev}<span></span>{following}</footer></main>
<aside><div class="label">On this page</div>{contents}</aside></div>
<div id="message" role="status"></div></body></html>"""


def redirect_html(target):
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="0; url={target}">
<link rel="icon" href="icon.svg" type="image/svg+xml">
<link rel="canonical" href="{target}">
<title>Moved · Cassandra JSON search</title>
<script>location.replace({target!r} + location.hash);</script></head>
<body><p>This page has moved to <a href="{target}">{target}</a>.</p></body></html>"""


def build():
    sync()
    SITE.mkdir(exist_ok=True)
    examples = SITE / 'examples'
    examples.mkdir(exist_ok=True)
    for file in (ROOT / 'examples').iterdir():
        if file.is_file() and file.name not in ('render.py', 'expected.json'):
            shutil.copy(file, examples)
    with zipfile.ZipFile(SITE / 'examples.zip', 'w') as archive:
        for file in sorted(examples.iterdir()):
            entry = zipfile.ZipInfo('examples/' + file.name)
            entry.external_attr = (0o100755 if file.suffix == '.sh' else 0o100644) << 16
            archive.writestr(entry, file.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    for asset in ['guide.css', 'guide.js', 'icon.svg']:
        shutil.copy(ROOT / asset, SITE)
    for index, page in enumerate(PAGES):
        (SITE / url(page)).write_text(page_html(page, index))
    for old, target in REDIRECTS.items():
        (SITE / old).write_text(redirect_html(target))
    print(f'Built {len(PAGES)} pages and {len(REDIRECTS)} redirects in site/')


if __name__ == '__main__':
    build()
