"""Validate a plugin archive and upload it using QGIS's XML-RPC API.

Only the plugin of FilterMate Cloud is published (``scripts/prepare_plugin_zip.sh --cloud``): the zip of the whole
repository, with the texts of the agent in words and the other providers, is refused here.
"""

import argparse
import ast
import base64
import configparser
import fnmatch
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess  # nosec B404 - argument lists, never a shell
import sys
import tempfile
import xmlrpc.client
import zipfile


# What plugins.qgis.org refuses or flags (and what has no business in a release archive).
FORBIDDEN_EXTENSIONS = ('.pyc', '.pyo', '.pyd', '.log', '.so', '.dll', '.dylib', '.exe')
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024          # the repository accepts 25 MB; keep a margin
MAX_UNPACKED_BYTES = 100 * 1024 * 1024
MAX_ENTRY_BYTES = 25 * 1024 * 1024            # one file (a stray database or video)
REQUIRED_METADATA = ('name', 'qgisMinimumVersion', 'description', 'about', 'version', 'author', 'email',
                     'repository', 'tracker', 'icon')
PLUGIN_FOLDER = 'filter_mate'
# Words of the inside: nobody outside has a use for them, and what is published once cannot be taken back.
PRIVATE_WORDS = re.compile(
    r'filter_mate-private|filtermate-internal|(?:imagodata|\.\.|~|/opt)/filtermate-cloud'
    r'|private\s+(?:git\s+)?(?:repositor(?:y|ies)|clone)|(?:dépôt|clone)s?\s+privés?'
    r'|filtermate_cloud/[\w/]*\.(?:py|json)'
    r'|CLOUD_SERVICE_(?:REPOSITORY|TOKEN)|OSGEO_(?:USERNAME|PASSWORD)|hostinger|/home/simon|Users[\\/]+Simon'
    r'|sk_live_\w{6,}|whsec_\w{6,}|sk-ant-[\w-]{12,}|-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----'
    r'|<!--\s*/?private\s*-->', re.IGNORECASE)
ADDRESS = re.compile(r'(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w.]*\d)')
PICTURES = ('.png', '.ttf', '.qm', '.ico', '.jpg', '.gif')


def _load_qt_enum_scan():
    """scripts/qt_enum_scan.py: the detector the unit tests use, run here on the archive content."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import qt_enum_scan
    return qt_enum_scan


def _load_served_stubs():
    """scripts/served_stubs.py: what the plugin of FilterMate Cloud holds, and what stays in the repository."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import served_stubs
    return served_stubs


def check_cloud_copy(archive):
    """The zip is the plugin of FilterMate Cloud, by the names of its files. ``check_agent_texts`` reads what they hold."""
    stubs = _load_served_stubs()
    names = archive.namelist()
    if f'{PLUGIN_FOLDER}/{stubs.SIZES.as_posix()}' not in names:
        return ['not the plugin of FilterMate Cloud, its agent has its texts in words: build it with '
                'scripts/prepare_plugin_zip.sh --cloud --served <agent_texts.json>']
    return [f'stays in the repository, out of the plugin of FilterMate Cloud: {name}' for name in names
            if any(fnmatch.fnmatchcase(name, f'{PLUGIN_FOLDER}/{pattern}')
                   or fnmatch.fnmatchcase(name, f'{PLUGIN_FOLDER}/{pattern}/*') for pattern in stubs.OUT_OF_CLOUD)]


def check_agent_texts(archive):
    """None of the texts of the agent is in words in the zip, and its requests are those of this repository: the checks of
    the build (``served_stubs.check``) on the files of the zip itself, whatever built it. What is published once cannot be
    taken back. Run from a copy that holds the texts, never from the published plugin."""
    with tempfile.TemporaryDirectory() as work:
        archive.extractall(work)
        return _load_served_stubs().check(Path(work).resolve() / PLUGIN_FOLDER, None)


def _a_server(address):
    """Whether ``address`` may be the one of a machine of ours: public, and no version number (2.3.9.3)."""
    try:
        return ipaddress.ip_address(address).is_global and max(map(int, address.split('.'))) > 30
    except ValueError:
        return False


def private_words(name, content):
    """The words of the inside a published file holds, with their line; on two lines too."""
    if name.lower().endswith(PICTURES):
        return []
    text = content.decode('utf-8', 'replace')
    found = [(match.start(), ' '.join(match.group(0).split())) for match in PRIVATE_WORDS.finditer(text)]
    if not name.lower().endswith('.svg'):  # the numbers of a path are written without a space
        found += [(match.start(), match.group(0)) for match in ADDRESS.finditer(text) if _a_server(match.group(0))]
    return [f'{name}:{text.count(chr(10), 0, start) + 1} says {words}' for start, words in sorted(found)]


def check_private_words(archive):
    return [problem for info in archive.infolist() if not info.is_dir()
            for problem in private_words(info.filename, archive.read(info))]


def check_archive_content(archive):
    """Refuse forbidden file types, oversized archives and entries. Returns the list of problems."""
    problems = []
    infos = [info for info in archive.infolist() if not info.is_dir()]
    for info in infos:
        if info.filename.lower().endswith(FORBIDDEN_EXTENSIONS):
            problems.append(f'forbidden file type: {info.filename}')
        if info.file_size > MAX_ENTRY_BYTES:
            problems.append(f'file larger than {MAX_ENTRY_BYTES // 2**20} MB: {info.filename}')
    unpacked = sum(info.file_size for info in infos)
    if unpacked > MAX_UNPACKED_BYTES:
        problems.append(f'unpacked size {unpacked // 2**20} MB exceeds {MAX_UNPACKED_BYTES // 2**20} MB')
    return problems


def check_metadata(metadata, archive):
    """Mandatory plugins.qgis.org keys, present and not empty; the icon file must be shipped."""
    problems = []
    if not metadata.has_section('general'):
        return ['metadata.txt has no [general] section']
    general = metadata['general']
    for key in REQUIRED_METADATA:
        if not general.get(key, '').strip():
            problems.append(f'metadata.txt: missing or empty "{key}"')
    icon = general.get('icon', '').strip()
    if icon and f'{PLUGIN_FOLDER}/{icon}' not in archive.namelist():
        problems.append(f'metadata.txt: icon "{icon}" is not in the archive')
    return problems


def check_python_sources(archive):
    """Python 3.8 grammar (QGIS 3.22) and no unscoped Qt enum (Qt6 check of the repository)."""
    scan = _load_qt_enum_scan()
    problems = []
    for name in archive.namelist():
        if not name.endswith('.py'):
            continue
        try:
            source = archive.read(name).decode('utf-8')
            ast.parse(source, filename=name, feature_version=(3, 8))
            offences = scan.scan_source(source, name)
        except (SyntaxError, UnicodeDecodeError, ValueError) as exc:
            problems.append(f'{name}: {exc}')
            continue
        problems.extend(f'{name}:{lineno} unscoped Qt enum {spelling}' for lineno, spelling in offences)
    return problems


def _scanner_command(module, uvx_args, tools_dir):
    """argv prefix running a scanner: the installed module, else uvx, else pip into ``tools_dir``."""
    if importlib.util.find_spec(module):
        return [sys.executable, '-m', module], None
    if shutil.which('uvx'):
        return ['uvx'] + uvx_args, None
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--quiet', '--target', str(tools_dir), uvx_args[-1]],  # nosec B603 - fixed argv
                   check=True, capture_output=True, timeout=300)
    return [sys.executable, '-m', module], {**os.environ, 'PYTHONPATH': str(tools_dir)}


def bandit_problems(report):
    """Findings of a ``bandit -f json`` report as readable problems (B404, ``import subprocess``, is ignored
    by the repository, which flags everything else whatever its severity)."""
    return [f"Bandit {item['test_id']} {item['filename']}:{item['line_number']} {item['issue_text']}"
            for item in report.get('results', []) if item.get('test_id') != 'B404']


def secrets_problems(report):
    """Findings of a ``detect-secrets scan`` report."""
    return [f'detect-secrets {item.get("type")} {name}:{item.get("line_number")}'
            for name, items in report.get('results', {}).items() for item in items]


# plugins.qgis.org runs flake8 on the archive without the repository's .flake8; these are the repository's own
# ignores (.flake8), so what is left is what the site would report (E731, F401...).
FLAKE8_ARGS = ['--isolated', '--max-line-length=200',
               '--ignore=E701,E702,E704,E402,E117,E123,E125,E127,E128,W503,W504,F824,E241,E261',
               '--per-file-ignores=__init__.py:F401 filter_mate.py:F403']


def flake8_problems(output):
    """Lines of a default-format flake8 report (``path:line:col: CODE message``) as problems."""
    return [f'flake8 {line}' for line in output.splitlines() if line.strip()]


def _run_scanner(command, env, root, label, findings_exit=False):
    """Only a completed scanner can attest to the archive; exit 1 can mean findings for Bandit/flake8."""
    try:
        run = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=600)  # nosec B603 - fixed scanner argv
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f'{label} could not complete: {exc}') from None
    if run.returncode not in ((0, 1) if findings_exit else (0,)):
        raise ValueError(f'{label} failed (exit {run.returncode}): {run.stderr.strip()[:1000]}')
    return run


def _scanner_report(run, label, results_type):
    """Empty stdout or an incomplete JSON document is no clean security report."""
    try:
        report = json.loads(run.stdout)
    except (ValueError, TypeError):
        raise ValueError(f'{label} returned an invalid JSON report.') from None
    if not isinstance(report, dict) or not isinstance(report.get('results'), results_type):
        raise ValueError(f'{label} returned an incomplete report.')
    if report.get('errors'):
        raise ValueError(f'{label} could not complete its scan: the report contains errors.')
    if run.returncode == 1 and not report['results']:
        raise ValueError(f'{label} failed without reporting findings.')
    return report


def check_security(archive):
    """What plugins.qgis.org runs on an upload and blocks the version for, whatever the severity: Bandit,
    detect-secrets and flake8 on the unpacked archive. A ``# nosec Bxxx`` or ``# pragma: allowlist secret`` comment
    with its reason is the way to accept a false positive."""
    with tempfile.TemporaryDirectory() as work:
        root = Path(work) / 'src'
        archive.extractall(root)
        tools = Path(work) / 'tools'
        problems = []
        bandit, env = _scanner_command('bandit', ['bandit'], tools)
        run = _run_scanner(bandit + ['-r', PLUGIN_FOLDER, '-f', 'json', '-q'], env, root, 'Bandit', findings_exit=True)
        problems += bandit_problems(_scanner_report(run, 'Bandit', list))
        secrets, env = _scanner_command('detect_secrets', ['--from', 'detect-secrets', 'detect-secrets'], tools)
        run = _run_scanner(secrets + ['scan', '--all-files', PLUGIN_FOLDER], env, root, 'detect-secrets')
        problems += secrets_problems(_scanner_report(run, 'detect-secrets', dict))
        flake8, env = _scanner_command('flake8', ['flake8'], tools)
        run = _run_scanner(flake8 + FLAKE8_ARGS + [PLUGIN_FOLDER], env, root, 'flake8', findings_exit=True)
        if run.returncode == 1 and not run.stdout.strip():
            raise ValueError('flake8 failed without reporting findings.')
        problems += flake8_problems(run.stdout)
    return problems


def validate(path, security=False, agent=False):
    path = Path(path)
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError(f'Archive larger than {MAX_ARCHIVE_BYTES // 2**20} MB')
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError('Corrupt ZIP archive')
        for name in archive.namelist():
            parts = Path(name).parts
            if not parts or parts[0] != PLUGIN_FOLDER or '..' in parts:
                raise ValueError('Unexpected archive path')
        metadata = configparser.ConfigParser()
        metadata.read_string(archive.read(f'{PLUGIN_FOLDER}/metadata.txt').decode('utf-8'))
        for section in metadata.sections():
            for key in metadata[section]:
                metadata.get(section, key)
        entry = ast.parse(archive.read(f'{PLUGIN_FOLDER}/__init__.py'))
        if not any(isinstance(node, ast.FunctionDef) and node.name == 'classFactory'
                   for node in entry.body):
            raise ValueError('Missing classFactory entry point')
        archive.getinfo(f'{PLUGIN_FOLDER}/filter_mate.py')
        problems = (check_cloud_copy(archive) + check_private_words(archive) + check_archive_content(archive) + check_metadata(metadata, archive)
                    + check_python_sources(archive))
        if agent and not problems:  # it runs the agent of the archive, so only once the archive has its shape
            problems += check_agent_texts(archive)
        if security:
            problems += check_security(archive)
        if problems:
            shown = '\n  '.join(problems[:50])
            more = f'\n  ... and {len(problems) - 50} more' if len(problems) > 50 else ''
            raise ValueError(f'Archive rejected ({len(problems)} problem(s)):\n  {shown}{more}')
        return metadata.get('general', 'version')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--validate-only', action='store_true')
    parser.add_argument('--skip-security-scan', action='store_true',
                        help='do not run Bandit and detect-secrets (the repository runs them on every upload)')
    args = parser.parse_args()
    version = validate(args.archive, security=not args.skip_security_scan, agent=True)
    print(f'Validated FilterMate {version}: plugin of FilterMate Cloud without the texts of its agent, ZIP structure, '
          'entry point, metadata keys, file types, size, Python 3.8 syntax and Qt enums' + ('' if args.skip_security_scan else ', Bandit, detect-secrets and flake8'))
    if args.validate_only:
        return
    username = os.environ.get('OSGEO_USERNAME', '')
    password = os.environ.get('OSGEO_PASSWORD', '')
    if not username or not password:
        raise ValueError('OSGEO_USERNAME and OSGEO_PASSWORD are required')
    authorization = base64.b64encode(f'{username}:{password}'.encode()).decode()
    # Keep credentials out of URLs and exception representations.
    with xmlrpc.client.ServerProxy(
        'https://plugins.qgis.org/plugins/RPC2/',
        headers=[('Authorization', f'Basic {authorization}')],
    ) as server:
        try:
            result = server.plugin.upload(xmlrpc.client.Binary(args.archive.read_bytes()))
        except xmlrpc.client.Fault as exc:
            message = exc.faultString.replace(password, '[redacted]').replace(username, '[redacted]')
            raise RuntimeError(f'QGIS upload rejected ({exc.faultCode}): {message}') from None
    print(f'QGIS accepted upload for {version}: {result}. Publication may require approval.')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
