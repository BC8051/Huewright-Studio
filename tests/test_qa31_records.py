"""Deep test of the 3.1 integration (2026-12-29), records: what a user has done to a photo, here or in another program, is neither
lost nor changed nor put on another photo. Above all the .xmp files beside the photos, which the program writes on its own.

The faults these tests hold down came from the sidecar branch; the two "computers" are those of test_beside31.py."""
from dataclasses import replace
import os
from pathlib import Path
import re
from time import monotonic, time_ns
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import test_beside31 as beside31
import test_sidecar31 as sidecar31
from test_sidecar31 import CRS, LIGHTROOM, edited

from tone_relay import adobe, beside, sidecar
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature
from tone_relay.imaging import LightMask
from tone_relay.sidecar import Ledger, Row, find, joined, look

RDF = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
FULL = LIGHTROOM.replace(b' photoshop:City="Taipei"', b''' photoshop:City="Taipei" photoshop:Headline="H &amp; &lt;M&gt;"
   xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/" xmlns:stEvt="http://ns.adobe.com/xap/1.0/sType/ResourceEvent#"
   xmlns:exif="http://ns.adobe.com/exif/1.0/" xmlns:aux="http://ns.adobe.com/exif/1.0/aux/"
   xmlns:Iptc4xmpCore="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/" xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/"
   xmlns:stArea="http://ns.adobe.com/xmp/sType/Area#" xmlns:acme="http://acme.example/of/its/own/"
   xmp:CreatorTool="Adobe Photoshop Lightroom Classic 13.2 (Macintosh)" xmp:MetadataDate="2026-11-02T20:11:09+09:00"
   xmpMM:DocumentID="xmp.did:7a" exif:GPSLatitude="25,2.0N" aux:Lens="XF35mmF1.4 R" acme:note="kept"
   crs:LensProfileEnable="1" crs:Look="" crs:PointColors="1"''').replace(b'   <dc:subject>', '''   <dc:title><rdf:Alt><rdf:li
     xml:lang="x-default">夜市 &amp; 雨</rdf:li></rdf:Alt></dc:title>
   <dc:creator><rdf:Seq><rdf:li>林</rdf:li></rdf:Seq></dc:creator>
   <xmpMM:History><rdf:Seq><rdf:li rdf:parseType="Resource"><stEvt:action>saved</stEvt:action></rdf:li></rdf:Seq></xmpMM:History>
   <Iptc4xmpCore:CreatorContactInfo Iptc4xmpCore:CiEmailWork="a@example.com"/>
   <mwg-rs:Regions rdf:parseType="Resource"><mwg-rs:RegionList><rdf:Bag><rdf:li><rdf:Description mwg-rs:Name="Mei" mwg-rs:Type="Face">
     <mwg-rs:Area stArea:x="0.4" stArea:y="0.3" stArea:w="0.1"/></rdf:Description></rdf:li></rdf:Bag></mwg-rs:RegionList></mwg-rs:Regions>
   <acme:list rdf:parseType="Resource"><acme:one>1</acme:one></acme:list>
   <dc:subject>'''.encode())


def others(packet):
    """Everything in a packet that is neither ours nor rating, label or flag."""
    ours = (sidecar.RATING, sidecar.LABEL, sidecar.PICK, sidecar.GOOD, RDF + 'about')

    def shape(node):
        return node.tag, sorted(node.attrib.items()), (node.text or '').strip(), [shape(child) for child in node]
    found = []
    for desc in ET.fromstring(packet).iter(RDF + 'Description'):
        if desc.get(RDF + 'about') is None:         # (a structure inside)
            continue
        found += [(name, value) for name, value in desc.attrib.items() if name not in ours and adobe.STATE_NS not in name]
        found += [shape(child) for child in desc if child.tag not in ours and adobe.STATE_NS not in child.tag]
    return sorted(map(repr, found))


class Marks(unittest.TestCase):
    """Rating, label and flag of a photo that was marked here and elsewhere (`sidecar.joined`)."""

    def join(self, mine, file, base=None, later=True, tells=True):
        contents = sidecar.Contents(rating=file[0], tag=file[1], flag=file[2], tells=tells)
        return joined(CatalogMark(*mine), contents, None if base is None else CatalogMark(*base), 100, 200 if later else 50)

    def test_nothing_is_no_answer_to_a_value_of_a_file_nobody_has_looked_at(self):
        for later in (True, False):
            self.assertEqual(self.join((0, '', 1), (4, 'Red', None), later=later), (CatalogMark(4, 'Red', 1), ''))
            self.assertEqual(self.join((3, 'Blue', 0), (0, None, -1), later=later), (CatalogMark(3, 'Blue', -1), ''))

    def test_what_was_taken_away_on_one_side_is_gone(self):
        base = 4, 'Red', 1
        for later in (True, False):
            self.assertEqual(self.join((0, '', 0), base, base, later), (CatalogMark(), ''))         # here
            self.assertEqual(self.join(base, (0, None, 0), base, later), (CatalogMark(), ''))       # there
            self.assertEqual(self.join((4, '', 1), (5, 'Red', 1), base, later), (CatalogMark(5, '', 1), ''))    # each something

    def test_the_later_one_counts_where_both_were_changed(self):
        self.assertEqual(self.join((2, 'a', 1), (5, 'b', 1), (3, '', 0)), (CatalogMark(5, 'b', 1), 'here'))
        self.assertEqual(self.join((2, 'a', 1), (5, 'b', 1), (3, '', 0), later=False), (CatalogMark(2, 'a', 1), 'there'))
        self.assertEqual(self.join((2, '', 0), (5, '', 0)), (CatalogMark(5), 'here'))

    def test_a_file_that_knows_nothing_of_ratings_takes_none_away(self):
        base = 4, 'Red', 1
        self.assertEqual(self.join(base, (None, None, None), base, tells=False), (CatalogMark(*base), ''))
        self.assertEqual(self.join(base, (None, None, None), base), (CatalogMark(0, '', 1), ''))    # (Lightroom before 13.2: no flags)


class Files(sidecar31.Folder):
    def setUp(self):
        super().setUp()
        self.file = self.folder / 'DSCF0001.xmp'

    def test_a_mark_does_not_replace_those_of_a_file_nobody_has_looked_at(self):
        for state, mark in ((None, CatalogMark(0, '', 1)), (None, CatalogMark(3)), (edited(), None)):
            self.file.write_bytes(LIGHTROOM)
            done = self.save(self.raw, state, mark, stored=(5, 5))
            self.assertIsNotNone(done.differs)
            self.assertEqual(self.file.read_bytes(), LIGHTROOM)

    def test_everything_else_in_the_file_of_another_program_stays(self):
        for name in ('DSCF0001.RAF', 'DSCF0002.JPG'):
            photo = self.photo(name)
            file = sidecar.new_place(photo)
            for packet in (FULL, FULL.replace(b'\n', b'\r\n'), b'\xef\xbb\xbf' + FULL, FULL.replace(b'rdf:about=""', b'rdf:about="uuid:7a"')):
                file.write_bytes(packet)
                before = others(packet)
                self.assertGreater(len(before), 25)
                for step, (state, mark) in enumerate(((edited(), None), (None, CatalogMark(2, 'x', -1)), (edited(exposure=.9), CatalogMark()))):
                    self.save(photo, state, mark, stored=(step, step), over=file_signature(file))
                    self.assertEqual(others(file.read_bytes()), before)
            self.assertEqual(find(photo).contents.mark(), CatalogMark())       # (taken away by the user)
            file.unlink()

    def test_the_ledger_keeps_the_mark_both_sides_had(self):
        self.save(self.raw, None, CatalogMark(4, '紅\x0b', -1), stored=(0, 7))
        done = self.save(self.raw, None, CatalogMark(4, 'Red', -1), stored=(0, 8))
        self.ledger.note({self.raw: Row(done.file.name, done.signature, (0, 8), done.mark)})
        again = Ledger(self.ledger.location)
        row = again.rows([self.raw])[self.raw]
        self.assertEqual((row.mark, row.stored), (CatalogMark(4, 'Red', -1), (0, 8)))
        self.assertEqual(row.base(CatalogMark(1), (0, 9)), CatalogMark(4, 'Red', -1))
        again.note({self.raw: None})
        self.assertEqual(again.rows([self.raw]), {})

    def test_a_rating_changed_elsewhere_a_quarter_of_an_hour_later_is_seen(self):
        """The size of the file stays, and with times of two seconds (a card, some network drives) a shift by whole quarters
        of an hour comes by chance: for a photo it means summer time."""
        jpeg = self.photo('b.jpg')
        done = self.save(jpeg, None, CatalogMark(4), stored=(0, 5))
        text = done.file.read_bytes()
        done.file.write_bytes(text.replace(b'Rating="4"', b'Rating="2"'))
        os.utime(done.file, ns=(done.signature[1] + 900 * 10**9,) * 2)
        found, _ = look(self.ledger, {jpeg: (0, 5)})
        self.assertEqual([item.contents.rating for item in found], [2])

    def test_one_file_nobody_foresaw_does_not_hide_those_of_the_folder(self):
        photos = [self.photo(f'{i}.jpg') for i in range(30)]
        for photo in photos:
            self.save(photo, None, CatalogMark(4))
        real = sidecar.read

        def read(packet, photo):
            if photo == photos[3]:
                raise RecursionError
            return real(packet, photo)
        with patch.object(sidecar, 'read', read):
            found, left = look(Ledger(self.top / 'another.sqlite3'), {photo: (0, 0) for photo in photos})
        self.assertEqual((len(found), left), (29, []))

    def later_save_of_3_0_1(self, state):
        """The command of 3.0.1 over the file: the attributes it does not know stay in it."""
        old = self.file.read_bytes()
        self.file.write_bytes(adobe.editable_packet(state, adobe.adobe_look(state, 'Huewright · DSCF0001'), old))

    def test_a_file_3_0_1_has_saved_over_is_ours_and_a_change_made_elsewhere(self):
        masks = replace(edited(), optics=replace(EditSettings().optics, masks=(LightMask('radial', (.5, .5), (.7, .5), 1.),)))
        for start in (b'', LIGHTROOM):
            for state in (edited(exposure=1.2), masks):
                self.file.unlink(missing_ok=True)
                if start:
                    self.file.write_bytes(start)
                self.save(self.raw, edited(), CatalogMark(3), stored=(100, 100), over=file_signature(self.file) if start else None)
                self.assertEqual(find(self.raw).contents.against(self.ledger.identity, (100, 100)), -1)
                self.later_save_of_3_0_1(state)
                contents = find(self.raw).contents
                self.assertTrue(contents.state.says_the_same(state))
                self.assertFalse(contents.foreign)          # (or its settings for Camera Raw would stay as they are for good)
                self.assertEqual(contents.against(self.ledger.identity, (100, 100)), 0)     # (no earlier state of our own)

    def test_a_character_xml_has_no_place_for_does_not_break_the_file(self):
        """A label pasted from Word has vertical tabs. One in the file, and Lightroom could not read its own edits there."""
        self.file.write_bytes(LIGHTROOM)
        self.save(self.raw, edited(), CatalogMark(2, '第一\x0b第二\ufffe\ud83d', 0), over=file_signature(self.file))
        self.assertEqual(find(self.raw).contents.mark(), CatalogMark(2, '第一第二', 0))
        with self.assertRaises((ValueError, SyntaxError)):
            adobe._packet(ET.Element('a', {'b': '\x0b'}))
        with patch.object(sidecar, 'xml_text', str), self.assertRaises((ValueError, SyntaxError)):
            self.save(self.raw, None, CatalogMark(2, 'a\x0bb'))
        self.assertEqual(find(self.raw).contents.tag, '第一第二')

    def test_a_name_that_is_not_unicode_does_not_stop_the_notes_of_the_others(self):
        odd = self.folder / 'caf\udce9.JPG'
        self.ledger.note({odd: Row(odd.name + '.xmp', (1, 2), (3, 4)), self.raw: Row('DSCF0001.xmp', (1, 2), (3, 4))})
        self.assertEqual(len(self.ledger.rows([odd, self.raw])), 2)
        self.assertIsNotNone(sidecar.packet_for(odd, edited(), CatalogMark(1), adobe=False))

    def test_settings_nobody_can_read_are_kept_before_they_are_replaced(self):
        jpeg = self.photo('b.jpg')
        done = self.save(jpeg, edited(), CatalogMark(1))
        text = done.file.read_bytes()
        broken = re.sub(rb'(tr:Edits="[^"]{60})[^"]*', rb'\1', text)
        done.file.write_bytes(broken)
        contents = find(jpeg).contents
        self.assertTrue(contents.unread and contents.state is None and contents.rating == 1)
        again = Ledger(self.top / 'data' / 'another.sqlite3')
        sidecar.write(sidecar.Record(jpeg, edited(exposure=1.), CatalogMark(1)), again, self.history)
        self.assertIn(broken, [self.history.packet(done.file, version.saved) for version in self.history.versions(done.file)])


class Beside(beside31.Window):
    def raw(self, mark=None, at=None):
        """A RAW with Lightroom's file, and in the catalog of 3.0 a mark."""
        raw = self.folder / 'DSCF0001.RAF'
        raw.write_bytes(b'x' * 4000)
        raw.with_suffix('.xmp').write_bytes(LIGHTROOM)
        if mark is not None:
            (self.top / 'here').mkdir()
            EditStore(self.top / 'here' / 'photo-edits.sqlite3').save_many(
                (), marks=[(raw, file_signature(raw), at or time_ns() - 10**15, mark)])
        return raw

    def mark(self, w, name):
        return w.photo_index[self.folder / name].catalog_mark

    def test_opening_a_folder_leaves_lightrooms_rating_alone(self):
        """A photo with a flag of 3.0: with it the stars and the label Lightroom had given were taken away."""
        raw = self.raw(CatalogMark(0, '', 1))
        file = raw.with_suffix('.xmp')
        before = file_signature(file)
        w = self.window()
        self.assertEqual(self.mark(w, raw.name), CatalogMark(4, 'Red', 1))
        self.close(w)
        self.assertEqual(self.mark(self.window(), raw.name), CatalogMark(4, 'Red', 1))
        self.assertEqual((file.read_bytes(), file_signature(file)), (LIGHTROOM, before))

    def test_of_two_ratings_the_later_one_stays_and_the_other_can_be_found(self):
        for later, stays, kept in ((-1, 4, b'Rating="2"'), (1, 2, b'Rating="4"')):
            with self.subTest(later=later):
                raw = self.raw(CatalogMark(2), time_ns() + later * 10**13)
                w = self.window()
                self.assertEqual(self.mark(w, raw.name), CatalogMark(stays, 'Red', 1))
                self.assertEqual(find(raw).contents.mark(), CatalogMark(stays, 'Red', 1))
                versions = w.xmp_history.versions(raw.with_suffix('.xmp'))
                self.assertEqual([kept in w.xmp_history.packet(raw.with_suffix('.xmp'), version.saved) for version in versions], [True])
                self.close(w)
                for path in sorted((self.top / 'here').rglob('*'), reverse=True):
                    path.rmdir() if path.is_dir() else path.unlink()
                (self.top / 'here').rmdir()

    def test_a_rating_before_the_file_was_looked_at(self):
        """The first photos of a large folder are rated while the files of the others are still being read."""
        from tone_relay import desktop
        self.photo('a.jpg')
        there = self.window('there')
        self.edit(there, 'a.jpg', .5)
        there._set_photo_mark(rating=2, tag='Red', flag=1)
        self.quiet(there)
        self.close(there)
        with patch.object(desktop, 'SCAN', -1.), patch.object(desktop.MainWindow, '_look_later', lambda w, paths: None):
            w = self.window()
            self.assertEqual(self.mark(w, 'a.jpg'), CatalogMark())
            w._set_gallery(True)
            w.list.setCurrentItem(w.photo_index[self.folder / 'a.jpg'].entry)
            w._set_photo_mark(rating=3)
            self.quiet(w)
        self.assertEqual(self.mark(w, 'a.jpg'), CatalogMark(3, 'Red', 1))
        self.assertEqual(self.beside('a.jpg').mark(), CatalogMark(3, 'Red', 1))
        self.assertEqual(beside31.exposure(w.photo_index[self.folder / 'a.jpg']), .5)

    def test_what_the_user_takes_away_is_gone_on_both_sides(self):
        self.photo('a.jpg')
        here = self.window()
        self.select(here, 'a.jpg')
        here._set_photo_mark(rating=4, tag='Red', flag=1)
        self.quiet(here)
        there = self.window('there')
        self.select(there, 'a.jpg')
        there._set_photo_mark(rating=0, tag='')         # there: rating and label; and here, before the file is read again,
        self.quiet(there)
        here._set_photo_mark(flag=0)                    # the flag
        self.quiet(here)
        self.assertEqual(self.mark(here, 'a.jpg'), CatalogMark())
        self.assertEqual(self.beside('a.jpg').mark(), CatalogMark())
        self.open(there)
        self.assertEqual(self.mark(there, 'a.jpg'), CatalogMark())

    def test_the_rating_comes_in_although_the_edits_are_asked_about(self):
        for answer in (True, False):
            with self.subTest(use_the_file=answer):
                name = f'{answer}.jpg'
                self.photo(name)
                here, there = self.window(f'here {answer}'), self.window(f'there {answer}')
                self.edit(here, name, .1)
                self.open(there)
                self.edit(there, name, .8)
                there._set_photo_mark(rating=5, flag=1)
                self.quiet(there)
                here.settings.setValue(beside.SETTING, False)
                self.edit(here, name, .3)
                here.settings.setValue(beside.SETTING, True)
                self.answer = answer
                self.open(here)
                self.assertEqual((self.mark(here, name), self.beside(name).mark()), (CatalogMark(5, '', 1),) * 2)
                shot = self.select(here, name)
                self.quiet(here)
                self.assertEqual(self.asked[-1:], [name])
                self.assertEqual((beside31.exposure(shot), round(self.beside(name).state.grade.exposure, 6)), (.8 if answer else .3,) * 2)
                self.assertEqual((self.mark(here, name), self.beside(name).mark()), (CatalogMark(5, '', 1),) * 2)
                self.close(here)
                self.close(there)

    def test_the_command_leaves_lightrooms_rating_too(self):
        raw = self.raw(CatalogMark(0, '', 1))
        w = self.window(folder=False)
        w.settings.setValue(beside.SETTING, False)
        self.open(w)
        w._set_gallery(True)
        w.list.setCurrentItem(w.photo_index[raw].entry)
        w._save_selected_sidecars()
        self.wait(lambda: w.export_job is None, 'saved')
        contents = find(raw).contents
        self.assertEqual((contents.mark(), contents.foreign), (CatalogMark(4, 'Red', 1), False))

    def test_a_photo_renamed_with_its_file_and_then_without_it(self):
        """Two names of one photo in the catalog: until 2026-12-29 "cannot be told apart", and it opened without its edits."""
        self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        w._set_photo_mark(rating=3)
        self.quiet(w)
        for name in ('a.jpg', 'a.jpg.xmp'):
            (self.folder / name).rename(self.folder / name.replace('a.', 'b.'))
        self.open(w)
        self.assertEqual(self.mark(w, 'b.jpg'), CatalogMark(3))
        self.quiet(w)
        self.close(w)
        (self.folder / 'b.jpg').rename(self.folder / 'c.jpg')
        from tone_relay import desktop
        with patch.object(desktop.MainWindow, '_ask_moved', lambda w, *_: True), \
                patch.object(desktop.MainWindow, '_tell_unsure', lambda w, count: self.fail('cannot be told apart')):
            w = self.window()
            self.wait(lambda: self.mark(w, 'c.jpg') == CatalogMark(3), 'the rating is there')
            self.quiet(w)
        self.assertEqual(beside31.exposure(w.photo_index[self.folder / 'c.jpg']), .5)
        self.assertEqual(self.names(), ['c.jpg.xmp'])

    def test_edits_later_than_the_file_that_was_moved_with_the_photo(self):
        """The folder was renamed while the photo was open, or moved after edits that could not be written beside it: the older
        file came along, and the later edits were in the catalog under the former path without a word."""
        from tone_relay import desktop
        for case in ('open', 'switched off', 'edited elsewhere since'):
            with self.subTest(case):
                self.photo('a.jpg')
                w = self.window(case)
                shot = self.edit(w, 'a.jpg', .3)
                former, there = self.folder, None
                if case != 'open':
                    w.settings.setValue(beside.SETTING, False)
                    self.edit(w, 'a.jpg', .7)
                    w._set_photo_mark(rating=4)
                    self.quiet(w)
                    w.settings.setValue(beside.SETTING, True)
                self.folder = self.top / f'moved {case}'
                former.rename(self.folder)
                if case == 'open':
                    self.assertTrue(w._change_photo('曝光', grade=replace(shot.grade, exposure=.7)))
                    w._set_photo_mark(rating=4)
                    self.quiet(w)
                elif case != 'switched off':
                    there = self.window('there')
                    self.edit(there, 'a.jpg', .9)
                    there._set_photo_mark(flag=1)
                    self.quiet(there)
                asked = []
                with patch.object(desktop.MainWindow, '_ask_moved', lambda w, found, doubt: (asked.append(len(found)), there is None)[1]):
                    self.open(w)
                    end = monotonic() + 1.
                    while monotonic() < end:
                        self.app.processEvents()
                    self.quiet(w)
                shot = w.photo_index[self.folder / 'a.jpg']
                expected = (.9, CatalogMark(0, '', 1)) if there else (.7, CatalogMark(4))
                self.assertEqual((beside31.exposure(shot), shot.catalog_mark), expected)
                self.assertEqual(asked, [1])
                self.assertEqual((round(self.beside('a.jpg').state.grade.exposure, 6), self.beside('a.jpg').mark()), expected)
                for window in (w, there):
                    if window is not None:
                        self.close(window)
                self.folder.rename(self.top / f'done {case}')
                self.folder = former
                former.mkdir()

    def test_undo_does_not_reach_the_picture_that_took_the_place_of_another(self):
        from tone_relay import desktop
        self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .3)
        w._set_photo_mark(rating=4)
        self.quiet(w)
        self.photo('a.jpg', 99, (140, 190))             # (another picture under the name)
        with patch.object(desktop.MainWindow, '_ask_changed', lambda w, text: False):
            self.open(w)
            self.select(w, 'a.jpg')
            before = self.beside('a.jpg')
            w._undo()                                   # the rating of the former picture
            self.quiet(w)
            after = self.beside('a.jpg')
        self.assertEqual((after.mark(), after.saved), (before.mark(), before.saved))
        self.assertEqual(w.catalog.read_marks([self.folder / 'a.jpg']), {})
        self.assertEqual(w.catalog.read_changed_marks([self.folder / 'a.jpg']), {self.folder / 'a.jpg': CatalogMark(4)})

    def test_edits_beside_a_photo_that_cannot_be_read_are_said_and_kept(self):
        self.photo('a.jpg')
        there = self.window('there')
        self.edit(there, 'a.jpg', .5)
        self.close(there)
        file = self.folder / 'a.jpg.xmp'
        file.write_bytes(re.sub(rb'(tr:Edits="[^"]{60})[^"]*', rb'\1', file.read_bytes()))
        broken = file.read_bytes()
        w = self.window()
        self.assertEqual([title for title, _ in self.said], ['照片先前的編輯'])
        self.assertEqual(file.read_bytes(), broken)
        self.edit(w, 'a.jpg', .2)
        self.assertIn(broken, [w.xmp_history.packet(file, version.saved) for version in w.xmp_history.versions(file)])


if __name__ == '__main__':
    unittest.main()
