"""Public GitHub release discovery. Never downloads or executes an installer."""
from dataclasses import dataclass
from datetime import datetime
import json
import platform
import re

# The product was called ToneRelay up to 2.4. The former repository address works before and after GitHub renames
# the repository (it then redirects); the current address works only afterwards. Never reuse the former name for
# another repository: that would switch the redirect off.
API = 'https://api.github.com/repos/BC8051/ToneRelay-Studio/releases'
RELEASES = 'https://github.com/BC8051/ToneRelay-Studio/releases'
REPOSITORIES = ('https://github.com/BC8051/Huewright-Studio/releases', RELEASES)
PACKAGES = ('Huewright', 'ToneRelay')
INTERVAL = 12 * 3600
MAX_BODY = 2 * 1024 * 1024
TARGETS = {'Mac_AppleSilicon': 'macOS · Apple Silicon',
           'Mac_Intel': 'macOS · Intel', 'Windows_x64': 'Windows · x64'}
_SEMVER = re.compile(
    r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'
    r'(?:-([a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*))?'
    r'(?:\+[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*)?')
_BUILD = re.compile(r'\bbuild\s+#?([1-9][0-9]{0,8})\b', re.IGNORECASE)


def platform_id(system=None, machine=None):
    system = system or platform.system()
    machine = (machine or platform.machine()).lower()
    if system == 'Darwin' and machine in ('arm64', 'aarch64'):
        return 'Mac_AppleSilicon'
    if machine in ('x86_64', 'amd64'):
        return {'Darwin': 'Mac_Intel', 'Windows': 'Windows_x64'}.get(system)
    return None


def precedence(version, build):
    """SemVer 2 precedence. Break ties with the separate Studio build number."""
    match = _SEMVER.fullmatch(version) if isinstance(version, str) and len(version) <= 100 else None
    if not match or type(build) is not int or not 0 < build < 10**9:
        raise ValueError('Invalid version or build')
    major, minor, patch, prerelease = match.groups()
    identifiers = []
    if prerelease:
        for part in prerelease.split('.'):
            if part.isdecimal() and part.startswith('0') and len(part) > 1:
                raise ValueError('Leading zero in prerelease number')
            identifiers.append((0, int(part)) if part.isdecimal() else (1, part))
    return int(major), int(minor), int(patch), not prerelease, tuple(identifiers), build


@dataclass(frozen=True)
class Release:
    version: str
    build: int
    published: str
    notes: str
    target: str
    size: int
    sha256: str
    base: str = RELEASES
    package: str = PACKAGES[0]

    @property
    def rank(self):
        return precedence(self.version, self.build)

    @property
    def key(self):
        return f'{self.version}/{self.build}'

    @property
    def page(self):
        return f'{self.base}/tag/v{self.version}'

    @property
    def download(self):
        return f'{self.base}/download/v{self.version}/{_package(self.version, self.target, self.package)}'


def _package(version, target, product=PACKAGES[0]):
    core = version.partition('+')[0].partition('-')[0]
    return f'{product}_{core}_{target}.zip'


def _asset(assets, base, tag, name):
    files = [obj for obj in assets if isinstance(obj, dict) and obj.get('name') == name]
    if len(files) != 1:
        return None
    file = files[0]
    if (file.get('state') == 'uploaded' and type(file.get('size')) is int and 0 < file['size'] < 2**31
            and file.get('browser_download_url') == f'{base}/download/{tag}/{name}'
            and re.fullmatch('sha256:[0-9a-f]{64}', str(file.get('digest')))):
        return file
    return None


def _verified_assets(assets, base, tag, version, target):
    product = next((p for p in PACKAGES if _asset(assets, base, tag, _package(version, target, p))), None)
    if product is None:
        return ()
    package = _asset(assets, base, tag, _package(version, target, product))
    manifest = _asset(assets, base, tag, 'UPDATE_MANIFEST.json')
    if manifest:
        # Historical settings saved only the manifest and the current platform.
        return (package, manifest)
    if len(assets) != len(TARGETS) + 1:
        return ()
    others = tuple(_asset(assets, base, tag, _package(version, item, product))
                   for item in (*TARGETS, 'Source') if item != target)
    return (package, *others) if all(others) else ()


def parse_release(entry, target):
    """Require trusted asset metadata for a published compact or legacy release."""
    if not isinstance(entry, dict) or entry.get('draft') is not False or target not in TARGETS:
        return None
    tag, name, date = (entry.get(key) for key in ('tag_name', 'name', 'published_at'))
    if not all(isinstance(s, str) for s in (tag, name, date)) or not tag.startswith('v'):
        return None
    version = tag[1:]
    builds = _BUILD.findall(name)
    if len(builds) != 1:
        return None
    build = int(builds[0])
    try:
        rank = precedence(version, build)
        published = datetime.fromisoformat(date)
    except ValueError:
        return None
    if published.tzinfo is None or entry.get('prerelease') is not (not rank[3]):
        return None
    if not rank[3] and rank[4][0][1] not in ('rc', 'beta'):
        return None
    assets = entry.get('assets')
    base = next((b for b in REPOSITORIES if entry.get('html_url') == f'{b}/tag/{tag}'), None)
    if base is None or not isinstance(assets, list):
        return None
    verified = _verified_assets(assets, base, tag, version, target)
    if not verified:
        return None
    package = verified[0]
    body = entry.get('body') or ''
    if not isinstance(body, str):
        return None
    return Release(version, build, published.date().isoformat(), body[:4000].strip(),
                   target, package['size'], package['digest'][7:], base, package['name'].partition('_')[0])


def read_feed(payload, target):
    """Bound memory and keep only the best release per channel in local settings."""
    if len(payload) > MAX_BODY:
        raise ValueError('Oversized feed')
    entries = json.loads(payload.decode('utf-8'))
    if not isinstance(entries, list) or not all(isinstance(d, dict) for d in entries):
        raise ValueError('Invalid release listing')
    latest = {}
    for entry in entries:
        release = parse_release(entry, target)
        if release:
            stable = release.rank[3]
            if stable not in latest or release.rank > latest[stable][0]:
                # Re-validate the cache via parse_release, just like a fresh response.
                data = {key: entry[key] for key in ('tag_name', 'name', 'published_at', 'draft',
                                                    'prerelease', 'html_url')}
                data['body'] = release.notes
                verified = _verified_assets(entry['assets'], release.base, entry['tag_name'], release.version, target)
                data['assets'] = [{k: asset[k] for k in ('name', 'digest', 'state', 'size', 'browser_download_url')}
                                  for asset in verified]
                latest[stable] = release.rank, data
    return [value[1] for value in latest.values()]


def latest_update(feed, target, current, build, previews):
    releases = (parse_release(entry, target) for entry in feed)
    minimum = precedence(current, build)
    return max((r for r in releases if r and (previews or r.rank[3]) and r.rank > minimum),
               key=lambda r: r.rank, default=None)


def retry_delay(status, failures, now, retry_after='', rate_reset=''):
    """Respect real GitHub rate limits across restarts. Back off transient failures."""
    delay = min(INTERVAL, 60 * (2**max(0, min(10, failures - 1))))
    if status == 404:
        delay = INTERVAL
    if status in (403, 429, 503):
        if re.fullmatch('[0-9]{1,10}', retry_after):
            delay = max(delay, int(retry_after))
        if re.fullmatch('[0-9]{1,12}', rate_reset):
            delay = max(delay, int(rate_reset) - now)
    return min(delay, 86400)
