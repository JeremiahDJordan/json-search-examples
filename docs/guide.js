const root = document.documentElement;
try {
  root.dataset.theme = localStorage.getItem('theme') || '';
} catch {}
if (!root.dataset.theme) {
  root.dataset.theme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}
document.addEventListener('DOMContentLoaded', () => {
  const theme = document.getElementById('theme');
  const menu = document.getElementById('menu');
  const nav = document.getElementById('chapters');
  for (const image of document.querySelectorAll('main img')) {
    const frame = image.closest('picture') || image;
    const link = document.createElement('a');
    frame.replaceWith(link);
    link.append(frame);
    const update = () => { link.href = image.currentSrc; };
    image.addEventListener('load', update);
    if (image.complete) update();
  }
  function applyTheme() {
    const dark = root.dataset.theme === 'dark';
    theme.textContent = dark ? 'Light' : 'Dark';
    for (const source of document.querySelectorAll('picture source')) {
      source.media = dark ? 'all' : 'not all';
    }
  }
  applyTheme();
  theme.onclick = () => {
    root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('theme', root.dataset.theme); } catch {}
    applyTheme();
  };
  function toggleMenu(show) {
    nav.classList.toggle('open', show);
    menu.setAttribute('aria-expanded', String(show));
    if (show) nav.querySelector('a').focus();
  }
  menu.onclick = () => toggleMenu(!nav.classList.contains('open'));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && nav.classList.contains('open')) {
      toggleMenu(false);
      menu.focus();
    }
  });
  for (const type of ['click', 'focusin']) {
    document.addEventListener(type, event => {
      if (!nav.contains(event.target) && event.target !== menu) toggleMenu(false);
    });
  }
  document.querySelectorAll('#try-each-operator ~ table td:nth-child(2)').forEach((cell, i) => {
    const button = document.createElement('button');
    button.className = 'copy';
    button.textContent = 'Copy';
    button.setAttribute('aria-label', 'Copy condition ' + (i + 1));
    cell.append(button);
  });
  document.querySelectorAll('.copy').forEach(button => {
    button.onclick = async () => {
      const code = button.closest('.snippet, td').querySelector('code');
      try {
        await navigator.clipboard.writeText(code.textContent.trimEnd());
        button.textContent = 'Copied';
      } catch {
        const selection = window.getSelection();
        selection.selectAllChildren(code);
        const copied = document.execCommand('copy');
        if (copied) selection.removeAllRanges();
        button.textContent = copied ? 'Copied' : 'Press Ctrl+C';
      }
      document.getElementById('message').textContent = button.textContent;
      setTimeout(() => { button.textContent = 'Copy'; }, 1800);
    };
  });
});
