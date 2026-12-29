"""3.1 (owner, 2026-12-29): the settings of a photo are in a file beside it. The files themselves: which one, what is in
it, what stays of another program's, and what is compared when a folder opens. The window is in test_beside31.py."""
from dataclasses import replace
import os
from pathlib import Path
import sqlite3
import stat
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image

from tone_relay import adobe, sidecar
from tone_relay.edit_state import CatalogMark, EditSettings, file_signature
from tone_relay.sidecar import Ledger, Record, Row, find, look, write
from tone_relay.xmp_history import XmpHistory

CRS = '{http://ns.adobe.com/camera-raw-settings/1.0/}'
LIGHTROOM = '''<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Adobe XMP Core 7.0-c000 1.000000, 0000/00/00-00:00:00        ">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/"
    xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:xmpDM="http://ns.adobe.com/xmp/1.0/DynamicMedia/"
    xmlns:lr="http://ns.adobe.com/lightroom/1.0/" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
   xmp:Rating="4" xmp:Label="Red" xmpDM:pick="1" xmpDM:good="true" photoshop:City="Taipei"
   crs:Version="17.0" crs:ProcessVersion="15.4" crs:Exposure2012="+1.00" crs:Texture="+20"
   crs:HasSettings="True" crs:AlreadyApplied="False" crs:RawFileName="DSCF0001.RAF">
   <dc:subject><rdf:Bag><rdf:li>travel</rdf:li></rdf:Bag></dc:subject>
   <lr:hierarchicalSubject><rdf:Bag><rdf:li>a|travel</rdf:li></rdf:Bag></lr:hierarchicalSubject>
   <crs:MaskGroupBasedCorrections><rdf:Seq><rdf:li crs:What="Correction"/></rdf:Seq></crs:MaskGroupBasedCorrections>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>'''.encode()


def edited(**grade):
    plain = EditSettings()
    return replace(plain, tone=40, grade=replace(plain.grade, **(grade or {'exposure': .4, 'contrast': .2})))


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        self.folder = self.top / 'photos'
        self.folder.mkdir()
        self.raw = self.photo('DSCF0001.RAF')
        self.ledger = Ledger(self.top / 'data' / 'written.sqlite3')
        self.history = XmpHistory(self.top / 'data' / 'history.sqlite3')

    def photo(self, name):
        path = self.folder / name
        if path.suffix.lower() == '.jpg':
            Image.new('RGB', (16, 12), (90, 120, 150)).save(path)
        else:
            path.write_bytes(b'not read here')
        return path

    def files(self):
        return sorted(path.name for path in self.folder.iterdir())

    def save(self, photo, state=None, mark=None, **more):
        done = write(Record(photo, state, mark, **more), self.ledger, self.history)
        if done.file is not None and done.differs is None:
            self.ledger.note({photo: Row(done.file.name, done.signature, more.get('stored', (0, 0)))})
        return done


class Files(Folder):
    def test_each_photo_has_a_file_of_its_own_and_the_photo_is_not_touched(self):
        jpeg, heif, dng, other = (self.photo(name) for name in ('DSCF0001.JPG', 'DSCF0001.HIF', 'DSCF0001.DNG', 'DSCF0001.NEF'))
        before = {path: (path.read_bytes(), file_signature(path)) for path in (self.raw, jpeg, heif, dng, other)}
        states = {}
        for number, path in enumerate(before):
            states[path] = edited(exposure=.1 * (number + 1))
            done = self.save(path, states[path], CatalogMark(number, f'tag {number}', number % 2))
            self.assertTrue(done.created)
        self.assertEqual({'DSCF0001.xmp', 'DSCF0001.JPG.xmp', 'DSCF0001.HIF.xmp', 'DSCF0001.DNG.xmp', 'DSCF0001.NEF.xmp'},
                         {name for name in self.files() if name.endswith('.xmp')})
        for number, path in enumerate(before):
            contents = find(path).contents
            self.assertTrue(contents.says(states[path], CatalogMark(number, f'tag {number}', number % 2)), path.name)
            self.assertTrue(states[path].says_the_same(adobe.read_photo_settings(path)), path.name)
            self.assertEqual((path.read_bytes(), file_signature(path)), before[path])

    def test_the_file_of_a_raw_has_the_settings_for_camera_raw_and_the_others_have_not(self):
        self.save(self.raw, edited())
        self.save(self.photo('b.JPG'), edited())
        self.assertIn(b'Exposure2012="0.4"', (self.folder / 'DSCF0001.xmp').read_bytes())
        self.assertNotIn(b'camera-raw', (self.folder / 'b.JPG.xmp').read_bytes())

    def test_no_file_for_a_photo_nobody_has_touched_and_one_that_is_there_follows(self):
        self.assertIsNone(self.save(self.raw, EditSettings(), plain=True).file)
        self.assertEqual(self.files(), ['DSCF0001.RAF'])
        self.save(self.raw, edited())
        done = self.save(self.raw, EditSettings(), plain=True)          # (taken back)
        self.assertFalse(done.created)
        self.assertTrue(EditSettings().says_the_same(find(self.raw).contents.state))

    def test_a_reset_photo_with_settings_inside_keeps_the_reset_beside_it(self):
        photo = self.photo('a.jpg')
        with patch.object(sidecar, 'embedded_settings', return_value=edited()):
            self.assertTrue(self.save(photo, EditSettings(), plain=True).created)
        self.assertTrue(EditSettings().says_the_same(adobe.read_photo_settings(photo)))

    def test_only_a_rating(self):
        self.save(self.raw, None, CatalogMark(3))
        contents = find(self.raw).contents
        self.assertEqual((contents.state, contents.rating, contents.tag, contents.flag), (None, 3, None, None))
        self.assertIsNone(adobe.read_photo_settings(self.raw))
        self.save(self.raw, edited())                                   # the settings later: the rating stays
        self.assertTrue(find(self.raw).contents.says(edited(), CatalogMark(3)))
        self.save(self.raw, None, CatalogMark(0, 'x', -1))              # and the other way round
        self.assertTrue(find(self.raw).contents.says(edited(), CatalogMark(0, 'x', -1)))
        self.save(self.raw, None, CatalogMark())
        self.assertEqual(find(self.raw).contents.mark(CatalogMark(5, 'y', 1)), CatalogMark(0, 'y', 0))

    def test_what_is_there_already_is_not_written_again(self):
        self.save(self.raw, edited(), CatalogMark(2))
        file = self.folder / 'DSCF0001.xmp'
        os.utime(file, ns=(10**18, 10**18))
        self.save(self.raw, edited(), CatalogMark(2))
        self.assertEqual(file.stat().st_mtime_ns, 10**18)

    def test_the_file_of_the_other_raw_is_not_taken(self):
        other = self.photo('DSCF0001.NEF')
        self.save(self.raw, edited(exposure=.4))
        self.assertIsNone(find(other))
        self.assertIsNone(adobe.read_photo_settings(other))
        self.save(other, edited(exposure=.8))
        self.assertEqual(find(other).file.name, 'DSCF0001.NEF.xmp')
        self.assertEqual(find(self.raw).contents.state.grade.exposure, .4)
        self.assertEqual(sidecar.companions(self.raw), [])              # (Lightroom's file is of both)
        self.assertEqual([path.name for path in sidecar.companions(other)], ['DSCF0001.NEF.xmp'])

    def test_a_pair_that_was_renamed_or_moved_together_keeps_its_settings(self):
        self.save(self.raw, edited(), CatalogMark(5))
        new = self.top / 'elsewhere' / 'Taipei-001.RAF'
        new.parent.mkdir()
        os.rename(self.raw, new)
        os.rename(self.folder / 'DSCF0001.xmp', new.with_suffix('.xmp'))
        self.assertTrue(find(new).contents.says(edited(), CatalogMark(5)))
        self.photo('DSCF0001.RAF')                                      # (the name was given away again)
        self.assertTrue(find(new).contents.says(edited(), CatalogMark(5)))

    def test_companions_of_a_photo_alone(self):
        jpeg = self.photo('DSCF0001.JPG')
        self.save(self.raw, edited())
        self.save(jpeg, edited())
        self.assertEqual([path.name for path in sidecar.companions(self.raw)], ['DSCF0001.xmp'])
        self.assertEqual([path.name for path in sidecar.companions(jpeg)], ['DSCF0001.JPG.xmp'])

    def test_others_can_read_it_as_they_can_read_the_photo(self):
        os.chmod(self.raw, 0o644)
        file = self.save(self.raw, edited()).file
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o644)
        os.chmod(file, 0o664)
        self.save(self.raw, edited(exposure=1.))
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o664)

    def test_a_folder_that_may_not_be_written_to(self):
        os.chmod(self.folder, 0o555)
        self.addCleanup(os.chmod, self.folder, 0o755)
        with self.assertRaises(OSError):
            self.save(self.raw, edited())

    def test_nothing_is_left_of_a_save_that_failed(self):
        with patch.object(sidecar.os, 'fsync', side_effect=OSError(28, 'No space left on device')):
            with self.assertRaises(OSError):
                self.save(self.raw, edited())
        self.assertEqual(self.files(), ['DSCF0001.RAF'])


class OtherPrograms(Folder):
    def setUp(self):
        super().setUp()
        self.file = self.folder / 'DSCF0001.xmp'

    def attributes(self):
        return adobe._description(ET.fromstring(self.file.read_bytes()))

    def test_lightrooms_edits_stay_and_ours_stand_beside_them(self):
        self.file.write_bytes(LIGHTROOM)
        contents = find(self.raw).contents
        self.assertTrue(contents.foreign and not contents.ours and contents.state is None)
        self.assertEqual(contents.mark(), CatalogMark(4, 'Red', 1))
        self.save(self.raw, edited(exposure=.3), CatalogMark(2, 'mine', -1), over=file_signature(self.file))
        desc = self.attributes()
        self.assertEqual((desc.get(CRS + 'Exposure2012'), desc.get(CRS + 'Texture'), desc.get(CRS + 'Version')),
                         ('+1.00', '+20', '17.0'))
        self.assertIsNotNone(desc.find(CRS + 'MaskGroupBasedCorrections'))
        text = self.file.read_bytes()
        for kept in (b'photoshop:City="Taipei"', b'<dc:subject>', b'travel', b'lr:hierarchicalSubject'):
            self.assertIn(kept, text)
        self.assertNotIn(b'ns0:', text)
        contents = find(self.raw).contents
        self.assertTrue(contents.says(edited(exposure=.3), CatalogMark(2, 'mine', -1)) and contents.foreign)
        self.assertEqual(adobe.read_photo_settings(self.raw).grade.exposure, .3)     # not mixed with Lightroom's
        # What Lightroom changes there later is its own affair; ours stay as they are.
        self.file.write_bytes(text.replace(b'Exposure2012="+1.00"', b'Exposure2012="-2.00"'))
        self.assertEqual(find(self.raw).contents.state.grade.exposure, .3)
        self.save(self.raw, edited(exposure=.6), over=file_signature(self.file))
        self.assertEqual(self.attributes().get(CRS + 'Exposure2012'), '-2.00')

    def test_version_3_0_1_sees_lightrooms_settings_there_as_before(self):
        """It does not know the name of our record in such a file, and must not mix the two."""
        self.file.write_bytes(LIGHTROOM)
        self.save(self.raw, edited(exposure=.3), over=file_signature(self.file))
        desc = self.attributes()
        self.assertIsNone(desc.get(sidecar.STATE))
        self.assertIsNotNone(desc.get(sidecar.EDITS))

    def test_the_command_replaces_them_and_from_then_on_the_file_is_ours(self):
        self.file.write_bytes(LIGHTROOM)
        self.save(self.raw, edited(exposure=.3), over=file_signature(self.file))
        adobe.save_raw_sidecar(self.raw, edited(exposure=.3), self.history)
        desc = self.attributes()
        self.assertEqual(desc.get(CRS + 'Exposure2012'), '0.3')
        self.assertIsNone(desc.get(CRS + 'Texture'))
        self.assertIsNone(desc.get(sidecar.EDITS))
        self.assertFalse(find(self.raw).contents.foreign)
        self.assertEqual(find(self.raw).contents.mark(), CatalogMark(4, 'Red', 1))
        self.save(self.raw, edited(exposure=.5), over=file_signature(self.file))
        self.assertEqual(self.attributes().get(CRS + 'Exposure2012'), '0.5')
        self.assertTrue(any(b'Texture' in self.history.packet(self.file, version.saved)
                            for version in self.history.versions(self.file)))

    def test_a_file_of_ours_that_lightroom_has_changed(self):
        self.save(self.raw, edited(exposure=.3, contrast=.123456))
        text = self.file.read_bytes()
        # Lightroom writes its own steps: the same values are no change.
        self.file.write_bytes(text.replace(b'Contrast2012="12.346"', b'Contrast2012="+12"')
                              .replace(b'Exposure2012="0.3"', b'Exposure2012="+0.30"'))
        self.assertTrue(find(self.raw).contents.state.says_the_same(edited(exposure=.3, contrast=.123456)))
        # A slider that was moved there is read, and the rest of what it says is not written over afterwards.
        self.file.write_bytes(text.replace(b'Exposure2012="0.3"', b'Exposure2012="+0.90" crs:Texture="+33"'))
        contents = find(self.raw).contents
        self.assertTrue(contents.foreign and contents.ours)
        self.assertEqual(contents.state.grade.exposure, .9)
        self.save(self.raw, edited(exposure=1.1), over=file_signature(self.file))
        self.assertEqual((self.attributes().get(CRS + 'Texture'), find(self.raw).contents.state.grade.exposure), ('+33', 1.1))

    def test_a_file_the_command_of_3_0_1_wrote_is_ours(self):
        packet = adobe.editable_packet(edited(), adobe.adobe_look(edited(), 'DSCF0001'))
        self.file.write_bytes(packet)
        contents = find(self.raw).contents
        self.assertTrue(contents.ours and not contents.foreign and contents.says(edited(), None))
        self.save(self.raw, edited(exposure=.7), over=file_signature(self.file))
        self.assertEqual(self.attributes().get(CRS + 'Exposure2012'), '0.7')

    def test_a_file_exiftool_has_written_anew(self):
        """One description for every namespace, and the values as elements."""
        self.save(self.raw, edited(), CatalogMark(3, 'Blau', 1))
        root = ET.fromstring(self.file.read_bytes())
        rdf = root.find(sidecar.ns(sidecar.RDF, 'RDF'))
        whole = rdf[0]
        parts = {}
        for name, value in whole.attrib.items():
            space = name[1:].split('}')[0]
            if name == sidecar.ns(sidecar.RDF, 'about'):
                continue
            part = parts.setdefault(space, ET.SubElement(rdf, whole.tag, {sidecar.ns(sidecar.RDF, 'about'): ''}))
            ET.SubElement(part, name).text = value
        for child in list(whole):
            parts[child.tag[1:].split('}')[0]].append(child)
        rdf.remove(whole)
        self.file.write_bytes(ET.tostring(root))
        contents = find(self.raw).contents
        self.assertTrue(contents.says(edited(), CatalogMark(3, 'Blau', 1)) and contents.ours)
        self.assertFalse(contents.foreign)
        self.save(self.raw, edited(exposure=1.), CatalogMark(1), over=file_signature(self.file))
        self.assertTrue(find(self.raw).contents.says(edited(exposure=1.), CatalogMark(1)))
        self.assertEqual(self.file.read_bytes().count(b'tr:State'), 1)

    def test_darktables_file_beside_a_raw_is_left_alone(self):
        theirs = self.folder / 'DSCF0001.RAF.xmp'
        theirs.write_bytes(LIGHTROOM.replace(b'xmp:Rating="4"', b'xmp:Rating="1"'))
        before = theirs.read_bytes()
        self.save(self.raw, edited(), CatalogMark(5))
        self.assertEqual((theirs.read_bytes(), find(self.raw).file.name), (before, 'DSCF0001.xmp'))

    def test_a_damaged_file_is_neither_read_nor_replaced(self):
        self.file.write_bytes(b'<broken')
        self.assertTrue(find(self.raw).contents.damaged)
        with self.assertRaisesRegex(ValueError, '已損壞'):
            self.save(self.raw, edited())
        self.assertEqual(self.file.read_bytes(), b'<broken')

    def test_a_photo_bridge_has_rejected(self):
        self.file.write_bytes(LIGHTROOM.replace(b'xmp:Rating="4"', b'xmp:Rating="-1"')
                              .replace(b'xmpDM:pick="1" xmpDM:good="true"', b''))
        self.assertEqual(find(self.raw).contents.mark(), CatalogMark(0, 'Red', -1))


class ChangedElsewhere(Folder):
    def test_a_file_that_was_changed_elsewhere_is_not_written_over(self):
        self.save(self.raw, edited(exposure=.1))
        there = Ledger(self.top / 'other computer.sqlite3')
        write(Record(self.raw, edited(exposure=2.), over=find(self.raw).signature), there)
        done = self.save(self.raw, edited(exposure=.2))
        self.assertEqual(done.differs.state.grade.exposure, 2.)
        self.assertEqual(find(self.raw).contents.state.grade.exposure, 2.)
        done = self.save(self.raw, edited(exposure=.2), over=done.signature)        # (the user has decided)
        self.assertIsNone(done.differs)
        self.assertEqual(find(self.raw).contents.state.grade.exposure, .2)

    def test_one_earlier_version_for_a_session(self):
        for number in range(6):
            self.save(self.raw, edited(exposure=.1 * number))
        file = self.folder / 'DSCF0001.xmp'
        self.assertEqual(self.history.versions(file), [])
        self.ledger = Ledger(self.ledger.location)                      # (the next session)
        for number in range(6):
            self.save(self.raw, edited(exposure=1 + .1 * number))
        kept = self.history.versions(file)
        self.assertEqual(len(kept), 1)
        self.assertLess(kept[0].size, 8000)                             # (without the table for Camera Raw)
        self.assertEqual(adobe.packet_settings(self.history.packet(file, kept[0].saved)).grade.exposure, .5)


class Looking(Folder):
    def found(self, stored=(0, 0), photo=None):
        found, left = look(self.ledger, {photo or self.raw: stored})
        self.assertEqual(left, [])
        return found[0] if found else None

    def test_what_needs_attention(self):
        self.assertIsNone(self.found())                                 # nothing anywhere
        item = self.found((5, 0))                                       # edits of before 3.1
        self.assertEqual((item.file, item.row), (None, None))
        self.save(self.raw, edited(), stored=(5, 0))
        self.assertIsNone(self.found((5, 0)))                           # in step
        with patch.object(Path, 'read_bytes', side_effect=AssertionError('opened')):
            self.assertIsNone(self.found((5, 0)))                       # (and known without opening the file)
            item = self.found((9, 0))                                   # the catalog is ahead
        self.assertIsNone(item.contents)
        self.assertEqual(item.file.name, 'DSCF0001.xmp')
        item = self.found((0, 0))                                       # another catalog, or a new one
        self.assertTrue(item.contents.says(edited(), None))
        item = self.found((3, 0))                                       # a catalog of before (a backup)
        self.assertTrue(item.contents.says(edited(), None))
        file = self.folder / 'DSCF0001.xmp'
        file.write_bytes(file.read_bytes().replace(b'Exposure2012="0.4"', b'Exposure2012="0.90"'))
        self.assertEqual(self.found((5, 0)).contents.state.grade.exposure, .9)      # changed elsewhere
        file.unlink()
        item = self.found((5, 0))
        self.assertTrue(item.file is None and item.row is not None)     # gone

    def test_a_large_folder_opens_only_what_is_new(self):
        photos = [self.photo(f'P{number:04}.RAF') for number in range(300)]
        for photo in photos:
            photo.with_suffix('.xmp').write_bytes(LIGHTROOM.replace(b'DSCF0001.RAF', photo.name.encode()))
        found, left = look(self.ledger, dict.fromkeys(photos, (0, 0)))
        self.assertEqual((len(found), left), (300, []))
        self.ledger.note({item.photo: Row(item.file.name, item.signature, (0, 0)) for item in found})
        self.assertEqual(look(self.ledger, dict.fromkeys(photos, (0, 0))), ([], []))
        found, left = look(self.ledger, dict.fromkeys(photos, (1, 0)), until=monotonic() - 1)
        self.assertEqual((found, len(left)), ([], 300))

    def test_no_file_for_a_photo_that_is_gone(self):
        self.raw.unlink()
        self.assertIsNone(self.save(self.raw, edited()).file)
        self.assertEqual(self.files(), [])

    def test_names_that_differ_in_the_way_they_are_written(self):
        """macOS and Windows find the file under both; a folder's list has one of them."""
        names = sidecar.Names(['CAFE\u0301.JPG.xmp', 'b.xmp'])
        with patch.object(sidecar.os.path, 'isfile', return_value=True):
            self.assertTrue(names.have(self.folder / 'caf\u00e9.jpg.xmp'))
            self.assertFalse(names.have(self.folder / 'cafe.jpg.xmp'))
        with patch.object(sidecar.os.path, 'isfile', return_value=False):
            self.assertFalse(names.have(self.folder / 'caf\u00e9.jpg.xmp'))      # (Linux: another photo's)
            self.assertTrue(names.have(self.folder / 'b.xmp'))

    def test_a_ledger_that_is_damaged_is_made_again(self):
        self.save(self.raw, edited(), stored=(5, 0))
        self.ledger.location.write_bytes(b'no database at all' * 100)
        item = self.found((5, 0))
        self.assertTrue(item.contents.says(edited(), None))
        self.ledger.note({self.raw: Row(item.file.name, item.signature, (5, 0))})
        self.assertIsNone(self.found((5, 0)))
        with patch.object(sidecar.sqlite3, 'connect', side_effect=sqlite3.OperationalError('locked')):
            self.assertEqual(self.ledger.rows([self.raw]), {})
            self.ledger.note({self.raw: None})


# Not there, rather than skipped: the run of the whole suite takes a skipped test for one that did not pass.
if os.name == 'nt':
    del Files.test_others_can_read_it_as_they_can_read_the_photo        # (it is about POSIX permissions)
if os.name == 'nt' or os.geteuid() == 0:
    del Files.test_a_folder_that_may_not_be_written_to                  # (it needs a folder this user may not write to)


if __name__ == '__main__':
    unittest.main()
