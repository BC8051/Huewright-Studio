"""File names made by a rule (3.2, `file_names`): for exports in several versions and the import from a memory card."""
from datetime import datetime
import itertools
import json
import os
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import unicodedata
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tone_relay import file_names  # noqa: E402
from tone_relay.exports import photo_stem, safe_stem  # noqa: E402
from tone_relay.file_names import DEFAULT, NameRule, Part, Subject, Taken, claim, families, stem  # noqa: E402

TAKEN = datetime(2026, 12, 15, 21, 7, 56, 250000)


def rule(*parts, **more):
    return NameRule(tuple(Part(part) if isinstance(part, str) else part for part in parts), **more)


class Names(unittest.TestCase):
    def test_every_part(self):
        subject = Subject('DSCF0278', TAKEN, role='初音', version='社群')
        whole = rule('original', 'date', 'time', Part('text', 'Tokyo'), 'role', 'number', 'version')
        self.assertEqual(stem(whole, subject, 4), 'DSCF0278_20261215_210756_Tokyo_初音_005_社群')
        self.assertEqual(stem(rule('date', 'role', Part('number', start=98, digits=2), separator='-'), subject, 4), '20261215-初音-102')
        self.assertEqual(stem(DEFAULT, subject), 'DSCF0278')

    def test_forms_of_date_and_time(self):
        for kind, form, shown in (('date', 'YYYY-MM-DD', '2026-12-15'), ('date', 'YYMMDD', '261215'), ('date', 'YYYY-MM', '2026-12'),
                                  ('date', 'MMDD', '1215'), ('time', 'HHMM', '2107'), ('time', 'HH-MM-SS', '21-07-56'), ('time', 'HHMMSSFFF', '210756250'),
                                  ('date', 'week 51', '20261215'), ('time', '', '210756'), ('date', '%Y/%m', '20261215')):
            self.assertEqual(stem(rule(Part(kind, form=form)), Subject('a', TAKEN)), shown, form)
        for kind, forms in (('date', file_names.DATE_FORMS), ('time', file_names.TIME_FORMS)):
            for form in forms:
                self.assertRegex(stem(rule(Part(kind, form=form)), Subject('a', TAKEN)), r'^[\d-]+$')

    def test_a_part_that_says_nothing_leaves_no_separator(self):
        both = rule('date', 'role', 'number')
        self.assertEqual(stem(both, Subject('a', TAKEN)), '20261215_001')
        self.assertEqual(stem(both, Subject('a', TAKEN, role='  ')), '20261215_001')
        self.assertEqual(stem(rule('date', Part('role', 'everyone')), Subject('a', TAKEN)), '20261215_everyone')
        self.assertEqual(stem(rule('role'), Subject('DSCF0278')), 'DSCF0278')               # nothing at all: its own name
        self.assertEqual(stem(rule('role'), Subject('..')), 'photo')

    def test_without_a_date(self):
        changed = datetime(2020, 1, 2, 3, 4, 5)
        self.assertEqual(stem(rule('date', 'time', 'number'), Subject('a', None, changed)), '無日期_001')
        self.assertEqual(stem(rule('date', 'time', 'number', use_changed=True), Subject('a', None, changed)), '20200102_030405_001')
        self.assertEqual(stem(rule('date', 'number', use_changed=True, undated='undated'), Subject('a')), 'undated_001')
        self.assertEqual(file_names.when(rule('date', use_changed=True), Subject('a', TAKEN, changed)), TAKEN)

    def test_what_a_file_system_refuses(self):
        for typed, shown in (('A/B:C*?"<>|\\D', 'A_B_C_______D'), ('tab\tline\n', 'tab_line_'), ('end. . ', 'end'), ('.hidden', 'hidden'), ('\u202egpj.exe', 'gpj.exe'),
                             ('zero\u200bwidth\ufeff', 'zerowidth'), ('bad\udc80byte', 'bad_byte'), ('全形空白\u3000', '全形空白')):
            self.assertEqual(stem(rule('role'), Subject('a', role=typed)), shown, ascii(typed))
        for device in ('CON', 'nul', 'Com1', 'LPT9', 'com¹', 'aux.txt', 'CON .x', 'conin$'):
            self.assertEqual(stem(DEFAULT, Subject(device)), '_' + device)
        self.assertEqual(stem(rule('role', 'number'), Subject('a', role='CON')), 'CON_001')            # (no device any more)
        self.assertEqual(stem(rule('role', 'number', separator='/'), Subject('a', role='x')), 'x_001')

    def test_accents_are_composed(self):
        apart = unicodedata.normalize('NFD', 'Café が')
        self.assertNotEqual(apart, 'Café が')
        self.assertEqual(stem(rule('role'), Subject('a', role=apart)), 'Café が')

    def test_too_long_the_words_give_way_and_whole_characters_stay(self):
        subject = Subject('角' * 80, TAKEN, role='色' * 70)
        name = stem(rule('date', 'original', 'role', 'number'), subject, 6)
        self.assertLessEqual(len(name.encode()), file_names.BYTES)
        self.assertRegex(name, '^20261215_角+_色+_007$')
        self.assertGreater(len(name.encode()), file_names.BYTES - 6)
        self.assertLess(abs(name.count('角') - name.count('色')), 3)                       # the longest first: they end up alike
        family = '👩\u200d👩\u200d👧'
        for text, whole in (('e\u0323\u0302\u0301x', None), (family, family), ('👍🏽', '👍🏽'), ('字\ufe00', '字\ufe00')):
            for before in range(80, 97):
                cut = file_names.cut('a' * before + text * 20)
                self.assertLessEqual(len(cut), 96)
                if whole:
                    self.assertEqual(cut.lstrip('a').replace(whole, ''), '', (before, ascii(cut[-8:])))
        many = stem(rule(*itertools.repeat('number', 24), separator='--------'), subject)
        self.assertLessEqual(len(many), 96)

    def test_the_default_names_a_file_as_before(self):
        for name in ('DSCF0278.RAF', 'my.photo.jpg', ' spaced .jpg', '..jpg', 'CON.jpg', 'x' * 300 + '.jpg', '字' * 120 + '.jpg', 'a  b.jpg', 'q?.jpg', '-1.jpg'):
            self.assertEqual(stem(DEFAULT, Subject(Path(name).stem)), photo_stem(name), name)

    def test_the_export_takes_every_name_as_it_is(self):
        numbers = random.Random(32)
        letters = 'aZ09 ._-/\\:*?"<>|\t\n\u3000\u00a0éß字がe\u0301\u202e\u200d👩👍🏽ẞİ\udc80$¹'
        for _ in range(4000):
            words = [''.join(numbers.choices(letters, k=numbers.choice((0, 1, 3, 9, 60, 130)))) for _ in range(3)]
            words[0] = numbers.choice((words[0], 'CON', 'nul.', 'com1 '))
            made = stem(NameRule(tuple(Part(kind) for kind in numbers.sample(file_names.KINDS, 4)), numbers.choice(('_', '', '.', ' ', '/', '...'))),
                        Subject(words[0], numbers.choice((TAKEN, None)), role=words[1], version=words[2]), numbers.randrange(5000))
            self.assertEqual(safe_stem(made), made, ascii(made))
            self.assertEqual(unicodedata.normalize('NFC', made), made)


class Kept(unittest.TestCase):
    def test_there_and_back(self):
        whole = rule(Part('date', form='YYMMDD'), Part('text', '東京'), Part('role', 'x'), Part('number', start=7, digits=4), 'version', separator='-',
                     undated='沒有日期', use_changed=True)
        self.assertEqual(NameRule.from_json(whole.to_json()), whole)
        self.assertEqual(NameRule.from_json(DEFAULT.to_json()), DEFAULT)
        self.assertIn('東京', whole.to_json())

    def test_what_a_later_version_added(self):
        """It is kept word for word, says nothing in a name, and the window can tell."""
        data = {'parts': [{'kind': 'date', 'form': 'YYYYMMDD', 'zone': 'UTC'}, {'kind': 'camera', 'short': [1, {'a': None}]}, {'kind': 'number', 'start': 1, 'digits': 3}],
                'separator': '_', 'undated': '無日期', 'use_changed': False, 'case': 'upper'}
        found = NameRule.from_data(data)
        self.assertEqual(found.unknown, ('camera',))
        self.assertEqual(stem(found, Subject('a', TAKEN)), '20261215_001')
        self.assertEqual(json.loads(found.to_json()), data)
        hash(found)

    def test_what_is_no_rule(self):
        for text in ('', 'x', '[]', '{}', '{"parts": 3}', '{"parts": []}', '{"parts": [4, null, {}, {"kind": 5}]}', '[' * 100000, None, 7, b'\xff'):
            self.assertIsNone(NameRule.from_json(text), repr(text)[:40])

    def test_wrong_values_become_the_usual_ones(self):
        found = NameRule.from_json('{"parts": [{"kind": "number", "start": "x", "digits": 1e9}, {"kind": "number", "start": -5, "digits": 99}, '
                                   '{"kind": "text", "text": 5}, 9, {"kind": "date", "form": []}], "separator": 1, "undated": null, "use_changed": "yes"}')
        self.assertEqual(found, rule(Part('number'), Part('number', start=0, digits=9), 'text', 'date'))
        self.assertEqual(stem(found, Subject('a', TAKEN)), '001_000000000_20261215')
        self.assertEqual(stem(rule(Part('number', digits=10 ** 9)), Subject('a')), '0' * 8 + '1')


class Conflicts(unittest.TestCase):
    def test_a_name_that_is_taken_gets_a_number(self):
        taken = Taken(['x.jpg', 'x_02.JPG'])
        self.assertEqual([claim('x', ('.jpg',), taken) for _ in range(3)], ['x_03', 'x_04', 'x_05'])
        self.assertEqual(claim('y', ('.jpg',), taken), 'y')

    def test_large_and_small_letters_and_accents(self):
        taken = Taken([unicodedata.normalize('NFD', 'Café.JPG'), 'STRASSE.jpg'])
        self.assertEqual(claim('café', ('.jpg',), taken), 'café_02')
        self.assertEqual(claim('straße', ('.jpg',), taken), 'straße_02')
        self.assertIn(unicodedata.normalize('NFD', 'CAFÉ.jpg'), taken)

    def test_a_copied_raw_does_not_become_the_partner_of_a_photo_that_was_there(self):
        self.assertEqual(claim('x', ('.RAF',), Taken(['x.jpg'])), 'x_02')
        self.assertEqual(claim('x', ('.RAF',), Taken(['x.JPG.xmp'])), 'x_02')
        # an export may stand beside its photo
        self.assertEqual(claim('x', ('.jpg', '.tif'), Taken(['x.RAF', 'x.xmp']), whole=False), 'x')
        self.assertEqual(claim('x', ('.jpg', '.tif'), Taken(['x.RAF', 'x.TIF']), whole=False), 'x_02')     # one is enough
        taken = Taken()
        self.assertEqual([claim('x', ('_Rendered.jpg',), taken, whole=False), claim('x', ('_Rendered.tif',), taken, whole=False),
                          claim('x', ('_Rendered.jpg',), taken, whole=False)], ['x', 'x', 'x_02'])

    def test_a_long_name_keeps_its_number(self):
        taken = Taken()
        names = [claim('字' * 66, ('.RAF',), taken) for _ in range(120)]
        self.assertEqual(len(set(names)), 120)
        self.assertTrue(names[-1].endswith('字_120'))
        self.assertLessEqual(max(len(name.encode()) for name in names), file_names.BYTES)
        self.assertEqual([safe_stem(name) for name in names], names)

    def test_a_card_full_of_one_name(self):
        began, taken = perf_counter(), Taken(f'{number}.jpg' for number in range(5000))
        names = [claim('same', ('.RAF', '.JPG'), taken) for _ in range(5000)]
        self.assertEqual(len(set(names)), 5000)
        self.assertLess(perf_counter() - began, 5)

    def test_no_two_files_ever_share_a_name(self):
        """Every name given out can be made on this disk with a call that refuses to write over a file."""
        numbers = random.Random(7)
        with TemporaryDirectory() as folder:
            folder = Path(folder)
            for name in ('A.jpg', 'a_02.raf', 'B.JPG.xmp', 'é.jpg'):
                (folder / name).write_bytes(b'mine')
            taken = Taken(os.listdir(folder))
            for _ in range(600):
                name = numbers.choice(('a', 'A', 'b', 'B', 'é', 'e\u0301', 'a_02', 'a_03', 'c.d'))
                tails = numbers.choice((('.RAF',), ('.RAF', '.JPG', '.xmp'), ('.jpg', '.jpg.xmp')))
                name = claim(name, tails, taken)
                for tail in tails:
                    with open(folder / (name + tail), 'xb'):
                        pass
            found = [file_names.folded(entry) for entry in os.listdir(folder)]
            self.assertEqual(len(set(found)), len(found))
            self.assertEqual((folder / 'A.jpg').read_bytes(), b'mine')


class Shots(unittest.TestCase):
    def test_the_files_of_one_shot(self):
        paths = [Path('card/100') / name for name in ('DSCF1.JPG', 'DSCF1.RAF', 'DSCF2.RAF', 'DSCF1.xmp', 'DSCF1.JPG.xmp', 'dscf2.jpg', 'DSCF2.RAF.pp3', 'my.photo.RAF', 'my.photo.xmp',
                                                      '.jpg', 'notes.v2.txt')]
        found = families([*paths, Path('card/101/DSCF1.JPG')])
        self.assertEqual([(family.stem, len(family.paths)) for family in found], [('DSCF1', 4), ('DSCF2', 3), ('my.photo', 2), ('.jpg', 1), ('notes.v2', 1), ('DSCF1', 1)])
        self.assertEqual([new for _, new in found[0].renamed('x')], ['x.JPG', 'x.RAF', 'x.xmp', 'x.JPG.xmp'])
        self.assertEqual([new for _, new in found[1].renamed('y')], ['y.RAF', 'y.jpg', 'y.RAF.pp3'])
        self.assertEqual([new for _, new in found[2].renamed('z')], ['z.RAF', 'z.xmp'])
        self.assertEqual(sorted(path for family in found[:-1] for path, _ in family.renamed('x')), sorted(paths))

    def test_two_that_would_fall_together_stay_apart(self):
        found = families([Path('A.JPG'), Path('a.JPG'), Path('a.RAF')])
        self.assertEqual([(family.stem, family.tails) for family in found], [('A', ('.JPG',)), ('a', ('.JPG', '.RAF'))])

    def test_a_whole_card(self):
        """What the module's text shows: date, role and number; the folder has files of an earlier day."""
        rule_ = rule('date', 'role', 'number')
        taken = Taken(['20261215_Miku_002.JPG'])
        made = []
        for index, family in enumerate(families([Path(f'DSCF{number}{tail}') for number in (7, 8, 9) for tail in ('.RAF', '.JPG')])):
            name = claim(stem(rule_, Subject(family.stem, TAKEN, role='Miku'), index), family.tails, taken)
            made += [new for _, new in family.renamed(name)]
        self.assertEqual(made, ['20261215_Miku_001.RAF', '20261215_Miku_001.JPG', '20261215_Miku_002_02.RAF', '20261215_Miku_002_02.JPG',
                                '20261215_Miku_003.RAF', '20261215_Miku_003.JPG'])


if __name__ == '__main__':
    unittest.main()
