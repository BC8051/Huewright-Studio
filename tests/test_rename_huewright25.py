"""ToneRelay became Huewright in 2.5: the visible name changes, the user's data and update path do not."""
import json
from pathlib import Path
import plistlib
import re
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np

from test_updates23 import fixture
from tone_relay.exports import write_linear_dng
from tone_relay.imaging import LINEAR_DNG_MODELS, load_photo
from tone_relay.updates import API, PACKAGES, RELEASES, REPOSITORIES, TARGETS, latest_update, parse_release, read_feed

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_desktop import embedded_runtime, rename_seed


class UserDataIsTakenOver(TestCase):
    def test_settings_and_catalog_have_the_products_name(self):
        """Until 2.8 they stayed under the former name; former_name.py takes them over (test_former_name28)."""
        source = (ROOT / 'tone_relay/desktop.py').read_text(encoding='utf-8')
        for line in ('former_name.settings()', 'former_name.data_folder()', 'app.setApplicationName(former_name.PRODUCT)',
                     'app.setOrganizationName(former_name.PRODUCT)'):
            self.assertEqual(source.count(line), 1, line)
        self.assertNotIn("'ToneRelay'", source)
        self.assertIn("setWindowTitle('拾色 RAW · Huewright')", source)

    def test_edit_namespace_is_unchanged(self):
        from tone_relay.adobe import STATE_NS
        self.assertEqual(STATE_NS, 'https://tonerelay.photo/ns/edits/1.0/')

    def test_interface_shows_only_the_new_name(self):
        text = (ROOT / 'tone_relay/ui_strings.json').read_text(encoding='utf-8')
        self.assertNotIn('ToneRelay', text)
        strings = json.loads(text)
        self.assertEqual(strings['en']['拾色 RAW · Huewright'], 'Huewright Studio')

    def test_linear_dng_from_before_and_after_the_rename_reopen_alike(self):
        image = np.random.default_rng(5).integers(0, 65535, (40, 60, 3), dtype=np.uint16)
        with TemporaryDirectory() as folder:
            new, old = Path(folder) / 'new.dng', Path(folder) / 'old.dng'
            write_linear_dng(new, image)
            data = new.read_bytes()
            self.assertIn(b'Huewright Linear sRGB', data)
            self.assertEqual(len(LINEAR_DNG_MODELS[0]), len(LINEAR_DNG_MODELS[1]))
            old.write_bytes(data.replace(b'Huewright', b'ToneRelay'))
            first, second = load_photo(new), load_photo(old)
            np.testing.assert_array_equal(first.image if hasattr(first, 'image') else first[0],
                                          second.image if hasattr(second, 'image') else second[0])


class UpdatePath(TestCase):
    def test_both_repository_and_package_names_are_accepted(self):
        for base in REPOSITORIES:
            for product in PACKAGES:
                for target in TARGETS:
                    with self.subTest(base=base, product=product, target=target):
                        entry = fixture('9.8.7', 90000, compact=True, product=product, base=base)
                        cached = read_feed(json.dumps([entry]).encode(), target)
                        found = latest_update(cached, target, '2.5.0', 20500, False)
                        self.assertEqual(found.download, f'{base}/download/v9.8.7/{product}_9.8.7_{target}.zip')
                        self.assertEqual(found.page, f'{base}/tag/v9.8.7')

    def test_names_cannot_be_mixed_and_other_owners_are_refused(self):
        new, old = REPOSITORIES
        self.assertIsNone(parse_release(fixture(base=new) | {'html_url': f'{old}/tag/v2.3.0'}, 'Mac_AppleSilicon'))
        entry = fixture('9.8.7', 90000, compact=True, product='Huewright')
        entry['assets'][0]['name'] = entry['assets'][0]['name'].replace('Huewright', 'ToneRelay')
        self.assertIsNone(parse_release(entry, 'Windows_x64'))
        self.assertIsNone(parse_release(fixture(base='https://github.com/someone/Huewright-Studio/releases'),
                                        'Mac_AppleSilicon'))

    def test_the_current_repository_is_asked_and_the_former_address_still_accepted(self):
        self.assertTrue(API.endswith('/repos/BC8051/Huewright-Studio/releases'))
        self.assertEqual(REPOSITORIES, (RELEASES, 'https://github.com/BC8051/ToneRelay-Studio/releases'))
        source = (ROOT / 'tone_relay/update_center.py').read_text(encoding='utf-8')
        self.assertIn('RedirectPolicy.SameOriginRedirectPolicy', source)


class Packages(TestCase):
    def test_mac_seed_becomes_huewright_app(self):
        with TemporaryDirectory() as folder:
            stage = Path(folder)
            contents = stage / 'ToneRelay.app/Contents'
            (contents / 'MacOS').mkdir(parents=True)
            (contents / 'Resources').mkdir()
            (contents / 'Resources/ToneRelay.icns').write_bytes(b'former')
            (contents / 'MacOS/ToneRelay').write_bytes(b'launcher')
            (contents / 'Info.plist').write_bytes((ROOT / 'release/build20009/macos/Info.plist').read_bytes())
            self.assertEqual(embedded_runtime(stage, 'Mac_Intel')[0], contents)        # published older packages
            platform = rename_seed(stage, True)
            self.assertEqual(platform, stage / 'Huewright.app/Contents')
            self.assertEqual(embedded_runtime(stage, 'Mac_Intel')[0], platform)
            info = plistlib.loads((platform / 'Info.plist').read_bytes())
            self.assertTrue((platform / 'MacOS' / info['CFBundleExecutable']).is_file())
            self.assertEqual((platform / 'Resources' / info['CFBundleIconFile']).read_bytes(),
                             (ROOT / 'release/icons/Huewright.icns').read_bytes())
            self.assertFalse((platform / 'Resources/ToneRelay.icns').exists())
            self.assertEqual((info['CFBundleExecutable'], info['CFBundleName'], info['CFBundleIdentifier']),
                             ('Huewright', 'Huewright', 'org.tonerelay.desktop'))

    def test_windows_seed_becomes_huewright_exe(self):
        with TemporaryDirectory() as folder:
            stage = Path(folder)
            (stage / 'ToneRelay/resources').mkdir(parents=True)
            (stage / 'ToneRelay/ToneRelay.exe').write_bytes(b'launcher')
            platform = rename_seed(stage, False)
            self.assertTrue((platform / 'Huewright.exe').is_file())
            self.assertEqual(embedded_runtime(stage, 'Windows_x64'), (platform, platform / 'resources'))

    def test_the_entry_script_matches_the_compiled_launchers(self):
        self.assertTrue((ROOT / 'ToneRelay.py').is_file())
        self.assertIn(b'%s/Resources/ToneRelay.py', (ROOT / 'release/build20009/macos/ToneRelay').read_bytes())

    def test_the_active_build_workflow_uses_the_new_file_names(self):
        workflow = (ROOT / '.github/workflows/beta-24.yml').read_text(encoding='utf-8')
        former = set(re.findall(r'ToneRelay_[0-9.]+', workflow))
        self.assertEqual(former, {'ToneRelay_1.8.1', 'ToneRelay_2.3.3'})      # already published files
        self.assertIn('dist/Huewright_${version}_$TR_TARGET.zip', workflow)
