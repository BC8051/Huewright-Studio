"""Exercise the public release policy, Qt event loop and local preferences without a network."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QWidget

from tone_relay import update_center as ui
from tone_relay.updates import (MAX_BODY, RELEASES, INTERVAL, TARGETS, latest_update, parse_release,
                                platform_id, precedence, read_feed, retry_delay)


def fixture(version='2.3.0', build=20300, target='Mac_AppleSilicon', *, compact=False, product='ToneRelay',
            base=RELEASES):
    tag = f'v{version}'
    stem = f'{product}_' + version.split('-')[0]

    def asset(name):
        return {'name': name, 'size': 15000, 'state': 'uploaded', 'digest': 'sha256:' + '1' * 64,
                'browser_download_url': f'{base}/download/{tag}/{name}'}

    assets = [asset(stem + f'_{key}.zip') for key in (*TARGETS, 'Source')] if compact else [
        asset('UPDATE_MANIFEST.json'), asset(stem + f'_{target}.zip')]
    return {'tag_name': tag, 'name': f'{product} · Build {build}', 'draft': False,
            'html_url': f'{base}/tag/{tag}', 'published_at': '2026-12-12T02:03:04Z',
            'prerelease': '-' in version, 'assets': assets,
            'body': 'Notes <a href="https://example.invalid">link</a>'}


@contextmanager
def isolated(root, *, automatic=False):
    parent = QWidget()
    parent.settings = QSettings(str(Path(root) / 'updates.ini'), QSettings.Format.IniFormat)
    with patch.object(ui, 'platform_id', return_value='Mac_AppleSilicon'), \
            patch.dict(os.environ, TONERELAY_OFFLINE='0'):
        center = ui.UpdateCenter(parent, automatic=automatic)
        try:
            yield center
        finally:
            center.stop()
            parent.settings.sync()
            parent.close()
            parent.deleteLater()


def simulate_update_check():
    """Run inside the unpacked app's own Qt runtime, including release-to-stable upgrade."""
    assert QApplication.instance()
    with TemporaryDirectory() as root, isolated(root) as center:
        center.show_center()
        center._receive(200, json.dumps([fixture('99.1.0-rc.1')]).encode(), '"test"')
        assert center.update is None
        center.channel.setCurrentIndex(1)
        assert center.update and center.update.version == '99.1.0-rc.1'
        assert '<a href=' in center.notes.toPlainText()
        assert not center.badge.isHidden()
        center.skip.click()
        assert center.badge.isHidden()
        center._receive(304)
        assert center.badge.isHidden()
        center.skip.click()
        assert not center.badge.isHidden()
        center._receive(200, json.dumps([fixture('99.1.0', 20302, compact=True)]).encode())
        assert center.update.version == '99.1.0'
        center.later.click()
        assert center.badge.isHidden()
        center.show_center()
        center.disconnect.click()
        center._check()
        assert center.offline and not center.manager and not center.manual.isEnabled()
    print('Update Center offline simulation passed', flush=True)


class ReleasePolicy(TestCase):
    def test_compact_release_next_update_on_every_platform_with_cache(self):
        for target in TARGETS:
            with self.subTest(target=target):
                published = fixture('2.3.2', 20302, compact=True)
                beta = fixture('2.3.3-beta.2', 20303, compact=True)
                legacy = fixture('2.3.0-rc.1', 20300, target)
                cached = read_feed(json.dumps([published, beta, legacy]).encode(), target)
                self.assertEqual([len(row['assets']) for row in cached], [4, 4])
                stable = latest_update(cached, target, '2.3.1', 20301, False)
                self.assertEqual(stable.version, '2.3.2')
                self.assertTrue(stable.download.endswith(f'ToneRelay_2.3.2_{target}.zip'))
                self.assertEqual(latest_update(cached, target, '2.3.1', 20301, True).version,
                                 '2.3.3-beta.2')

    def test_compact_rejects_incomplete_or_corrupt_release_even_for_another_platform(self):
        target = 'Windows_x64'
        for bad in (dict(state='new'), dict(digest='sha256:' + 'g' * 64),
                    dict(size=2**31), dict(size=True), dict(size=0),
                    dict(browser_download_url='https://example.invalid/installer.zip')):
            with self.subTest(bad=bad):
                release = fixture('2.3.2', 20302, compact=True)
                release['assets'][0].update(bad)
                self.assertIsNone(parse_release(release, target))
        release = fixture('2.3.2', 20302, compact=True)
        files = release['assets']
        for invalid in (files[1:], files[:-1], [*files, files[0]],
                        [*files[:-1], files[0]], [*files, {'name': 'QA.txt'}]):
            self.assertIsNone(parse_release(release | {'assets': invalid}, target))
        self.assertIsNone(parse_release(release | {'draft': True}, target))

    def test_supported_platforms_and_exact_asset(self):
        self.assertEqual(platform_id('Darwin', 'arm64'), 'Mac_AppleSilicon')
        self.assertEqual(platform_id('Darwin', 'x86_64'), 'Mac_Intel')
        self.assertEqual(platform_id('Windows', 'AMD64'), 'Windows_x64')
        self.assertIsNone(platform_id('Windows', 'ARM64'))
        self.assertIsNone(platform_id('Linux', 'x86_64'))
        for target in TARGETS:
            row = fixture(target=target)
            self.assertEqual(parse_release(row, target).download, row['assets'][1]['browser_download_url'])
            self.assertIsNone(parse_release(row, None))
        self.assertIsNone(parse_release(fixture(), 'Windows_x64'))

    def test_precedence(self):
        order = ['2.3.0-alpha', '2.3.0-beta', '2.3.0-beta.2', '2.3.0-rc.1',
                 '2.3.0-rc.2', '2.3.0-rc.10', '2.3.0', '2.3.1-rc.1']
        self.assertEqual(order, sorted(reversed(order), key=lambda v: precedence(v, 300)))
        self.assertEqual(precedence('2.3.0+test.1', 300), precedence('2.3.0', 300))
        for bad in ('v2.3.0', '2.3', '2.03.0', '2.3.0-rc.02', '2.3.0-rc.', '2.3.0..', '2.3.0/..'):
            self.assertRaises(ValueError, precedence, bad, 123)

    def test_channel_build_and_downgrade(self):
        def best(rows, current='2.3.0-rc.1', beta=False):
            return latest_update(rows, 'Mac_AppleSilicon', current, 20300, beta)
        self.assertIsNone(best([fixture('2.2.0', 99999), fixture('2.3.0-rc.1')], beta=True))
        self.assertIsNone(best([fixture('2.3.0-rc.2')]))
        self.assertEqual(best([fixture('2.3.0-rc.2'), fixture('2.3.0-rc.10')], beta=True).version, '2.3.0-rc.10')
        self.assertEqual(best([fixture('2.3.0-rc.10'), fixture()], beta=True).version, '2.3.0')
        self.assertEqual(best([fixture()]).version, '2.3.0')
        self.assertIsNone(best([fixture()], '2.3.0'))
        self.assertEqual(best([fixture(build=20301)], '2.3.0').build, 20301)
        self.assertIsNone(best([fixture('2.4.0-alpha')], beta=True))

    def test_reject_unpublished_and_untrusted(self):
        for bad in (dict(draft=True), dict(name='No build'), dict(tag_name='v2.3.0/..'), dict(assets=[]),
                    dict(published_at=None), dict(prerelease=True), dict(html_url='https://example.invalid')):
            self.assertIsNone(parse_release(fixture() | bad, 'Mac_AppleSilicon'))
        for bad in (dict(digest=''), dict(size='123'), dict(state='failed'),
                    dict(browser_download_url='https://github.com.example.invalid/a.zip'),
                    dict(browser_download_url='https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0/other.zip')):
            row = fixture()
            row['assets'][1].update(bad)
            self.assertIsNone(parse_release(row, 'Mac_AppleSilicon'))
        self.assertIsNone(parse_release(fixture() | dict(assets=fixture()['assets'][1:]), 'Mac_AppleSilicon'))

    def test_malformed_json_and_size(self):
        for bad in (b'[]x', b'{}', b'[null]', b'\xff', b' ' * (MAX_BODY + 1)):
            self.assertRaises(ValueError, read_feed, bad, 'Windows_x64')

    def test_backoff(self):
        self.assertEqual(retry_delay(403, 1, 900, '', '1200'), 300)
        self.assertEqual(retry_delay(429, 1, 900, '720'), 720)
        self.assertEqual(retry_delay(404, 1, 900), INTERVAL)
        self.assertEqual(retry_delay(0, 2, 900), 120)
        self.assertEqual(retry_delay(0, 99, 900), INTERVAL)


class UpdateInteraction(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_packaged_simulation(self):
        simulate_update_check()

    def test_compact_cache_restores_after_legacy_preferences_and_network_error(self):
        with TemporaryDirectory() as root:
            with isolated(root) as c:
                c.show_center()
                c._receive(200, json.dumps([fixture('2.3.0-rc.1')]).encode())
                c.channel.setCurrentIndex(1)
            with isolated(root) as c:
                c.show_center()
                self.assertEqual(c.channel.currentIndex(), 1)
                c._receive(200, json.dumps([fixture('9.0.1', 90001, compact=True)]).encode(), '"compact"')
                self.assertEqual(c.update.version, '9.0.1')
            with isolated(root) as c:
                c._receive(304)
                self.assertEqual(c.update.version, '9.0.1')
                c._receive(0)
                self.assertEqual(c.update.version, '9.0.1')
                self.assertTrue(c.error)

    def test_restart_etag_offline_skip_and_timeout(self):
        with TemporaryDirectory() as root:
            with isolated(root, automatic=True) as center:
                self.assertTrue(center.timer.isActive())
                center.show_center()
                center._receive(200, json.dumps([fixture('9.8.7')]).encode(), '"test"')
                center.skip.click()
                center.auto.click()
                self.assertFalse(center.timer.isActive())
            with isolated(root, automatic=True) as center:
                self.assertFalse(center.timer.isActive())
                center.show_center()
                center._receive(304)
                self.assertEqual(center.update.version, '9.8.7')
                self.assertTrue(center.badge.isHidden())
                center.auto.click()
                center.skip.click()
                self.assertFalse(center.badge.isHidden())
                with patch.object(ui, 'QNetworkAccessManager') as manager:
                    center.manual.click()
                    request = manager.return_value.get.call_args.args[0]
                    self.assertEqual(bytes(request.rawHeader('If-None-Match')), b'"test"')
                    self.assertEqual(request.url().toString(), ui.API)
                    self.assertEqual(request.transferTimeout(), 15000)
                    self.assertFalse(center.manual.isEnabled())
                    center._timeout()
                    self.assertIsNone(center.reply)
                    self.assertTrue(center.error)
                    self.assertTrue(center.timer.isActive())
                    self.assertTrue(center.manual.isEnabled())
                    center.manual.click()
                    center.disconnect.click()
                    self.assertIsNone(center.reply)
                    self.assertFalse(center.timer.isActive())
            with isolated(root, automatic=True) as center:
                self.assertFalse(center.timer.isActive())
                self.assertTrue(center.offline)
                center._check()
                self.assertIsNone(center.manager)

    def test_http_failure_keeps_previous_feed_and_respects_rate_limit(self):
        with TemporaryDirectory() as root, isolated(root) as c:
            c._receive(304)
            self.assertTrue(c.error)
            c._receive(200, json.dumps([fixture('9.8.7')]).encode())
            for status in [404, 408, 200, 403, 429]:
                c._receive(status, b'broken')
                self.assertEqual(c.update.version, '9.8.7')
                self.assertTrue(c.error)
                if status in (403, 429):
                    c._check()
                    self.assertIsNone(c.manager)

    def test_user_initiated_download_only_and_bound_url(self):
        with TemporaryDirectory() as root, isolated(root) as c, patch.object(ui, 'QDesktopServices') as desktop:
            c.show_center()
            c._receive(200, json.dumps([fixture('9.8.7')]).encode())
            desktop.openUrl.assert_not_called()
            c.download.click()
            self.assertEqual(desktop.openUrl.call_args.args[0].toString(),
                             f'{RELEASES}/download/v9.8.7/ToneRelay_9.8.7_Mac_AppleSilicon.zip')
            c.history.click()
            self.assertEqual(desktop.openUrl.call_args.args[0].toString(), f'{RELEASES}/tag/v9.8.7')
            c.disconnect.click()
            c.download.click()
            c.history.click()
            self.assertEqual(desktop.openUrl.call_count, 2)

    def test_dismissal_is_version_specific_and_reminder_expires(self):
        with TemporaryDirectory() as root, isolated(root) as c:
            c.show_center()
            c._receive(200, json.dumps([fixture('9.8.7')]).encode())
            c.later.click()
            self.assertTrue(c.badge.isHidden())
            with patch.object(ui.time, 'time', return_value=c._get('reminder', 0) + 1):
                c._receive(304)
                self.assertFalse(c.badge.isHidden())
                c.show_center()
                c.skip.click()
                self.assertTrue(c.badge.isHidden())
                c._receive(200, json.dumps([fixture('9.8.7', build=99999)]).encode())
                self.assertFalse(c.badge.isHidden())
