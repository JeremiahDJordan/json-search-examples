"""Check only what the selected example needs. Installation commands target Debian 12."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def version(command):
    if not shutil.which(command):
        return 0
    result = subprocess.run([command, '--version'], text=True, capture_output=True)
    match = re.search(r'\b(?:v|javac |openjdk |java )?(\d+)\.', result.stdout)
    return int(match[1]) if match else 0


def chromium():
    if os.getenv('CHROMIUM'):
        return shutil.which(os.environ['CHROMIUM'])
    for cmd in ('chromium', 'chromium-browser', 'google-chrome'):
        if shutil.which(cmd):
            return shutil.which(cmd)
    root = Path(os.getenv('PLAYWRIGHT_BROWSERS_PATH', Path.home() / '.cache/ms-playwright'))
    for path in sorted(root.glob('chromium*/*/*'), reverse=True):
        if path.name in ('chrome-headless-shell', 'headless_shell', 'chrome') and os.access(path, os.X_OK):
            return str(path)


def check(*needs):
    missing, packages, wheels = [], [], []
    if sys.version_info < (3, 11):
        packages.extend(['python3.11', 'python3.11-venv'])
    for item, module, wheel in [('python', 'cassandra', 'cassandra-driver==3.30.1'),
                                ('site', 'markdown', 'Markdown==3.11.5'),
                                ('browser', 'playwright', 'playwright==1.66.1')]:
        if item in needs and not importlib.util.find_spec(module):
            wheels.append(wheel)
    if 'java' in needs:
        if min(version('java'), version('javac')) < 17:
            packages.append('openjdk-17-jdk')
        if not os.getenv('DRIVER_CLASSPATH') and not shutil.which('mvn'):
            packages.append('maven')
    if 'node' in needs:
        if version('node') < 18:
            packages.append('nodejs')
        if not shutil.which('npm'):
            packages.append('npm')
        if not (HERE / 'node_modules/cassandra-driver/package.json').is_file():
            missing.append('Node.js driver: npm ci --prefix "' + os.path.relpath(HERE) + '" --ignore-scripts')
    if 'browser' in needs and not chromium():
        missing.append('Chromium: unset CHROMIUM && python3 -m playwright install chromium')
    commands = []
    if packages:
        commands.append('Debian 12: sudo apt-get update && sudo apt-get install -y ' + ' '.join(packages))
    if sys.version_info < (3, 11):
        commands.append('Python 3.11+: python3.11 -m venv .venv && . .venv/bin/activate')
    if wheels:
        commands.append('Python packages: python3 -m pip install ' + ' '.join(wheels))
    if commands or missing:
        sys.exit('Missing or outdated prerequisites. Run the following commands, then retry.\n' +
                 '\n'.join(commands + missing))


if __name__ == '__main__':
    check(*(sys.argv[1:] or ['python', 'node', 'java', 'site', 'browser']))
