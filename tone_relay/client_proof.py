"""Selection by the client (3.2, orders 4-11; docs/studio/CLIENT-SELECTION-3.2.md): a page with numbered pictures to send, and what comes back.

    made = make(entries, options, destination, store, render, report, cancelled)        # a folder with the page and the pictures
    read = parse(text, codes)                       # what the client wrote: numbers, ranges, a mail around them
    places = locate(store.items(code), listed)      # number -> the photo, also after it was renamed

Nothing is sent anywhere: the page is a file, it asks for nothing, and its own rules forbid the browser to (`_RULES`). What the client gets has numbers,
and no path, no file name (unless wanted), no camera, place, time or author: every picture is encoded anew from its pixels. Which number is which photo
stays here, in `client-selections.sqlite3` in the data folder; never in the catalog of the edits, and never in the folder that is sent.

No Qt here."""
from base64 import b64encode
from contextlib import closing, suppress
from dataclasses import dataclass, field, replace
from hashlib import sha256
from html import escape
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import re
from secrets import choice
import shutil
import sqlite3
from threading import Lock
from time import time
import unicodedata
from uuid import uuid4

import numpy as np
from PIL import Image

from . import file_names, photo_prints
from .client_words import WORDS
from .failures import describe
from .output_finish import Watermark, apply_watermark

_LOG = logging.getLogger(__name__)
LETTERS, LENGTH = 'BCDFGHJKMNPQRTVWXY', 5        # of a code: no vowel, so that it is no word; nothing that looks like something else
SIZES = {'small': 1000, 'medium': 1400, 'large': 2000}
QUALITY = 80                            # of the pictures for the client; the export hands over QUALITY_FROM
QUALITY_FROM = 96
PIECE = 8                               # photos that are developed before their pictures are finished and their room is given back
PICTURES = 'photos'                     # the folder beside the page, which has the name of the selection: it is often sent alone
_STAGE = re.compile(r'\.huewright-proof-[0-9a-f]{32}\.part')
LANGUAGES = 'zh-Hant', 'zh-Hans', 'en'
DAMAGED = sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Options:
    title: str
    language: str = 'zh-Hant'
    long_edge: int = SIZES['medium']
    inside: bool = True                 # the pictures are in the page itself: one file, which a phone can open
    names: bool = False                 # the names of the files stand under the numbers
    watermark: Watermark | None = None
    stamp: object = None                # number -> Watermark with that number, or None: no number in the pictures


@dataclass(frozen=True)
class Entry:
    """One photo for the client. `photo`: what the export takes (batch.BatchPhoto); `version`: of a virtual copy its number, else 0."""
    photo: object
    file: Path
    version: int = 0
    name: str = ''


@dataclass(frozen=True)
class Item:
    number: int
    file: Path
    version: int
    size: int
    modified: int
    print: str


@dataclass
class Made:
    folder: Path
    page: Path
    code: str
    count: int
    bytes: int = 0                      # of the page
    failed: list = field(default_factory=list)          # (number, name, why)


# ---- which number is which photo -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Selection:
    code: str
    title: str
    made: float
    count: int


class Selections:
    """The small database. One question, one connection: any thread may ask. A damaged one is put aside, and what can still be read of it goes
    into a new one: it alone knows which number is which photo."""

    def __init__(self, file):
        self.file = Path(file)
        self._repairs = Lock()

    def _connect(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.file, timeout=5)
        db.text_factory = lambda text: text.decode('utf-8', 'replace')          # (a damaged letter is no reason to know nothing)
        db.executescript('CREATE TABLE IF NOT EXISTS selection (code TEXT PRIMARY KEY, title TEXT, made REAL, count INTEGER);'
                         'CREATE TABLE IF NOT EXISTS item (code TEXT, number INTEGER, file TEXT, version INTEGER, size INTEGER, modified INTEGER,'
                         ' print TEXT, PRIMARY KEY (code, number)) WITHOUT ROWID;')
        return db

    def _ask(self, work):
        for attempt in range(2):
            try:
                with closing(self._connect()) as db, db:
                    return work(db)
            except (sqlite3.DatabaseError, UnicodeDecodeError) as error:
                if attempt or not (isinstance(error, UnicodeDecodeError) or (getattr(error, 'sqlite_errorcode', 0) or 0) & 0xff in DAMAGED):
                    raise
                with self._repairs:
                    self._repair()
                _LOG.error('The selections of the clients were damaged; what can be read of them is kept: %s', error)

    def _repair(self):
        aside = self.file.with_name(f'{self.file.stem}.damaged-{uuid4().hex[:8]}{self.file.suffix}')
        os.replace(self.file, aside)
        for ending in ('-journal', '-wal', '-shm'):
            if os.path.exists(f'{self.file}{ending}'):
                os.replace(f'{self.file}{ending}', f'{aside}{ending}')
        with closing(self._connect()) as db, db:
            for table, columns in (('selection', 4), ('item', 7)):
                for order in ('', ' ORDER BY code DESC, number DESC' if table == 'item' else ' ORDER BY rowid DESC'):     # (from both sides of what is damaged)
                    try:
                        with closing(sqlite3.connect(aside, timeout=5)) as old:
                            old.text_factory = lambda text: text.decode('utf-8', 'replace')
                            for row in old.execute(f'SELECT * FROM {table}{order}'):
                                with suppress(sqlite3.IntegrityError, sqlite3.InterfaceError):
                                    db.execute(f'INSERT OR IGNORE INTO {table} VALUES ({", ".join("?" * columns)})', row)
                    except (sqlite3.DatabaseError, UnicodeDecodeError):
                        continue

    def new_code(self):
        used = {selection.code for selection in self.all()}
        while (code := ''.join(choice(LETTERS) for _ in range(LENGTH))) in used:
            pass
        return code

    def add(self, code, title, items):
        def add(db):
            db.execute('INSERT INTO selection VALUES (?, ?, ?, ?)', (code, title, time(), len(items)))
            db.executemany('INSERT INTO item VALUES (?, ?, ?, ?, ?, ?, ?)',
                           [(code, item.number, _text(item.file), item.version, item.size, item.modified, item.print) for item in items])
        self._ask(add)

    def drop(self, code):
        self._ask(lambda db: [db.execute(f'DELETE FROM {table} WHERE code = ?', (code,)) for table in ('selection', 'item')])

    def all(self):
        """The selections, the last one first."""
        if not self.file.exists():
            return []
        return self._ask(lambda db: [Selection(*row) for row in db.execute('SELECT code, title, made, count FROM selection ORDER BY made DESC, rowid DESC')])

    def items(self, code):
        return self._ask(lambda db: [Item(number, Path(file), *rest) for number, file, *rest in db.execute(
            'SELECT number, file, version, size, modified, print FROM item WHERE code = ? ORDER BY number', (code,))])


def _text(path):
    return str(path).encode('utf-8', 'replace').decode('utf-8')


# ---- the page ------------------------------------------------------------------------------------------------------------------

STYLE = '''
:root{color-scheme:dark}*{box-sizing:border-box}
body{margin:0;background:#17181a;color:#ecebe8;font:16px/1.5 system-ui,-apple-system,"PingFang TC","Microsoft JhengHei","Noto Sans CJK TC",sans-serif;padding-bottom:150px}
header{padding:20px 16px 8px;max-width:1500px;margin:auto}h1{font-size:21px;margin:0 0 4px;overflow-wrap:anywhere}p{margin:2px 0;color:#b9b8b4}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;padding:10px 16px;max-width:1500px;margin:auto}
@media(min-width:760px){main{grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:14px}}
figure{margin:0;background:#222427;border:2px solid transparent;border-radius:8px;overflow:hidden;display:flex;flex-direction:column}
figure.on{border-color:#e7b678;background:#33291f}
.see{appearance:none;border:0;background:#101113;padding:0;margin:0;cursor:zoom-in;display:block;position:relative;width:100%;aspect-ratio:1}
.see img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
label{display:flex;align-items:center;gap:10px;padding:10px 12px;cursor:pointer;min-height:46px;overflow-wrap:anywhere}
input[type=checkbox]{width:22px;height:22px;flex:none;accent-color:#e7b678;margin:0}
b{font-size:18px}small{color:#a4a39f}
#bar{position:fixed;left:0;right:0;bottom:0;background:#222427;border-top:1px solid #3a3d40;padding:10px 16px calc(10px + env(safe-area-inset-bottom));display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:center;z-index:2}
#bar span{min-width:8em;text-align:center}
@media(max-width:560px){#bar span{flex-basis:100%}#bar .b{flex:1;padding:9px 6px}}
#told{flex-basis:100%;text-align:center;color:#e7b678}#told:empty{display:none}
.b{appearance:none;font:inherit;color:#ecebe8;background:#33363a;border:1px solid #4a4e52;border-radius:8px;padding:9px 15px;min-height:44px;cursor:pointer}
.b.main{background:#e7b678;border-color:#e7b678;color:#221b14;font-weight:700}
:focus-visible{outline:3px solid #8ab4f8;outline-offset:2px}
#sent{flex:0 1 760px}#sent label{padding:0;min-height:30px}textarea{width:100%;font:inherit;background:#101113;color:#ecebe8;border:1px solid #4a4e52;border-radius:8px;padding:10px;height:76px;resize:none}
#big{position:fixed;inset:0;background:#0b0c0d;display:flex;flex-direction:column;z-index:3}
#big .stage{flex:1;min-height:0;display:flex;align-items:center;justify-content:center;touch-action:pan-y pinch-zoom}#big img{max-width:100%;max-height:100%;object-fit:contain}
#big .row{display:flex;gap:10px;align-items:center;justify-content:center;flex-wrap:wrap;padding:10px 12px calc(10px + env(safe-area-inset-bottom));background:#17181a}
#big label{background:#33363a;border-radius:8px;padding:6px 16px;min-height:44px}#big.on label{background:#e7b678;color:#221b14}
[hidden],.js{display:none!important}
'''

# `said` is what goes back: tests/test_client_proof32.py runs it by itself.
SCRIPT = '''
"use strict";
function said(code, numbers) { return code + ": " + numbers.join(", ") + " (" + numbers.length + ")"; }
(function () {
  if (typeof document === "undefined") { return; }
  var data = JSON.parse(document.getElementById("data").textContent), words = data.words, key = "huewright-selection-" + data.code;
  var find = function (id) { return document.getElementById(id); };
  var cards = Array.prototype.slice.call(document.querySelectorAll("figure")), chosen = {}, only = false, at = -1, keeps = false;
  try {
    localStorage.setItem(key + "-test", "1"); localStorage.removeItem(key + "-test"); keeps = true;
    (JSON.parse(localStorage.getItem(key) || "[]") || []).forEach(function (n) { chosen[n] = true; });
  } catch (problem) { keeps = false; }
  var number = function (card) { return Number(card.dataset.n); };
  var list = function () { return cards.map(number).filter(function (n) { return chosen[n]; }); };
  var shown = function () { return cards.filter(function (card) { return !card.hidden; }); };
  function draw() {
    var numbers = list();
    cards.forEach(function (card) {
      var on = !!chosen[number(card)];
      card.classList.toggle("on", on); card.querySelector("input").checked = on; card.hidden = only && !on;
    });
    find("count").textContent = words.chosen.replace("{n}", numbers.length).replace("{all}", cards.length);
    find("only").textContent = only ? words.every : words.only;
    find("text").value = numbers.length ? said(data.code, numbers) : "";
    find("sent").hidden = true; tell("");
    if (at >= 0) {
      var n = number(cards[at]); find("big").classList.toggle("on", !!chosen[n]); find("take").checked = !!chosen[n];
      find("which").textContent = n;
    }
  }
  function set(n, on) {
    if (on) { chosen[n] = true; } else { delete chosen[n]; }
    try { if (keeps) { localStorage.setItem(key, JSON.stringify(list())); } } catch (problem) { keeps = false; note(words.lose); }
    draw();
  }
  function note(text) { find("note").textContent = text; }
  function tell(text) { find("told").textContent = text; }
  function open(index) {
    at = index;
    var image = cards[at].querySelector("img"), big = find("picture"); big.src = image.src; big.alt = image.alt;
    find("big").hidden = false; document.body.style.overflow = "hidden"; draw(); find("take").focus();
  }
  function close() {
    var card = cards[at]; at = -1; find("big").hidden = true; document.body.style.overflow = "";
    if (card && !card.hidden) { card.querySelector("button").focus(); }
  }
  function step(way) {
    for (var next = at + way; next >= 0 && next < cards.length; next += way) { if (!only || chosen[number(cards[next])]) { open(next); return; } }
  }
  function copy() {
    var box = find("text"), numbers = list();
    if (!numbers.length) { tell(words.none); return; }
    find("sent").hidden = false; box.focus(); box.select(); box.setSelectionRange(0, box.value.length);
    var by_hand = function () { var done = false; try { done = document.execCommand("copy"); } catch (problem) { done = false; } tell(done ? words.copied : words.by_hand); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(box.value).then(function () { tell(words.copied); }, by_hand);
    } else { by_hand(); }
  }
  cards.forEach(function (card, index) {
    card.querySelector("input").addEventListener("change", function (event) { set(number(card), event.target.checked); });
    card.querySelector("button").addEventListener("click", function () { open(index); });
  });
  find("only").addEventListener("click", function () { only = !only; draw(); });
  find("clear").addEventListener("click", function () { if (list().length && confirm(words.sure)) { chosen = {}; set(0, false); } });
  find("copy").addEventListener("click", copy);
  find("take").addEventListener("change", function (event) { set(number(cards[at]), event.target.checked); });
  find("close").addEventListener("click", close);
  find("before").addEventListener("click", function () { step(-1); });
  find("after").addEventListener("click", function () { step(1); });
  document.addEventListener("keydown", function (event) {
    if (event.ctrlKey || event.metaKey || event.altKey) { return; }
    if (at >= 0) {
      if (event.key === "Escape") { close(); } else if (event.key === "ArrowLeft") { step(-1); } else if (event.key === "ArrowRight") { step(1); }
      else if (event.key === " " || event.key === "Enter") {
        if (event.target.tagName === "BUTTON") { return; }
        set(number(cards[at]), !chosen[number(cards[at])]);
      } else { return; }
      event.preventDefault();
      return;
    }
    var row = shown(), here = row.indexOf(document.activeElement && document.activeElement.closest ? document.activeElement.closest("figure") : null);
    var wide = row.filter(function (card) { return card.offsetTop === row[0].offsetTop; }).length;
    var way = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -wide, ArrowDown: wide}[event.key];
    if (way && here >= 0 && row[here + way]) { row[here + way].querySelector("button").focus(); event.preventDefault(); }
  });
  var from = null;
  find("stage").addEventListener("touchstart", function (event) { from = event.touches.length === 1 ? event.touches[0].clientX : null; }, {passive: true});
  find("stage").addEventListener("touchend", function (event) {
    if (from === null || event.touches.length) { from = null; return; }
    var moved = event.changedTouches[0].clientX - from; from = null;
    if (Math.abs(moved) > 45) { step(moved < 0 ? 1 : -1); }
  }, {passive: true});
  Array.prototype.forEach.call(document.querySelectorAll(".js"), function (part) { part.classList.remove("js"); });
  find("plain").hidden = true;
  note(keeps ? words.keep : words.lose);
  draw();
})();
'''


def _hash(text):
    return "'sha256-" + b64encode(sha256(text.encode('utf-8')).digest()).decode('ascii') + "'"


def _json(value):
    """JSON that stands in a page: nothing in it can end the element it is in."""
    return json.dumps(value, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026') \
        .replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


def page(code, title, language, pictures, names=False):
    """The parts of the page, one after the other. `pictures`: [(number, address, width, height, name), ...]; the address is the picture itself
    (`data:`) or its place beside the page."""
    words = WORDS[language if language in WORDS else 'zh-Hant']
    title = escape(title.strip() or words['photo'].replace('{n}', '').strip())
    # What the page may do, said to the browser: its own style and script and no other, pictures from itself, and no connection at all.
    rules = (f"default-src 'none'; style-src {_hash(STYLE)}; script-src {_hash(SCRIPT)}; img-src data: 'self' file: content:; "
             "connect-src 'none'; form-action 'none'; base-uri 'none'")
    yield (f'<!DOCTYPE html>\n<html lang="{language}">\n<head>\n<meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="{rules}">\n'
           '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n<meta name="referrer" content="no-referrer">\n'
           f'<meta name="robots" content="noindex">\n<title>{title}</title>\n<style>{STYLE}</style>\n</head>\n<body>\n<header><h1>{title}</h1>\n'
           f'<p class="js">{escape(words["ask"])}</p>\n<p id="plain">{escape(words["plain"])}</p>\n<p id="note" role="status"></p></header>\n'
           '<main>\n')
    for number, address, width, height, name in pictures:
        alt = escape(words['photo'].replace('{n}', str(number)))
        caption = f'<small>{escape(name)}</small>' if names and name else ''
        yield (f'<figure data-n="{number}"><button class="see" type="button" aria-label="{alt}"><img src="{address}" width="{width}" height="{height}" '
               f'alt="{alt}" loading="lazy" decoding="async"></button><label><input class="js" type="checkbox"><b>{number}</b>{caption}</label></figure>\n')
    yield (f'</main>\n<div id="bar" class="js"><div id="sent" hidden><label for="text">{escape(words["text"])}</label><textarea id="text" readonly></textarea></div>'
           f'<p id="told" role="status"></p><span id="count" aria-live="polite"></span><button id="only" class="b" type="button"></button>'
           f'<button id="clear" class="b" type="button">{escape(words["clear"])}</button><button id="copy" class="b main" type="button">{escape(words["copy"])}</button></div>\n'
           f'<div id="big" role="dialog" aria-modal="true" hidden><div id="stage" class="stage"><img id="picture" alt=""></div><div class="row">'
           f'<button id="before" class="b" type="button" aria-label="{escape(words["before"])}">‹</button>'
           f'<label><input id="take" type="checkbox"><b id="which"></b> {escape(words["take"])}</label>'
           f'<button id="after" class="b" type="button" aria-label="{escape(words["after"])}">›</button>'
           f'<button id="close" class="b" type="button">{escape(words["close"])}</button></div></div>\n'
           f'<script type="application/json" id="data">{_json({"code": code, "words": words})}</script>\n<script>{SCRIPT}</script>\n</body>\n</html>\n')


# ---- making it -----------------------------------------------------------------------------------------------------------------

def picture(file, stamp=None):
    """(JPEG, width, height) of a picture the export has written: its pixels and nothing else, encoded anew. `stamp`: a `Watermark` with its number."""
    with Image.open(file) as image:
        pixels = np.asarray(image.convert('RGB'))
    if stamp is not None:
        pixels = (apply_watermark(pixels.astype(np.uint16) * 257, stamp) >> 8).astype(np.uint8)
    data = BytesIO()
    Image.fromarray(pixels).save(data, 'JPEG', quality=QUALITY, subsampling=2, optimize=True, progressive=True)
    return data.getvalue(), pixels.shape[1], pixels.shape[0]


def _left_overs(destination, age=24 * 3600):
    """What a program that was ended has left of its own, a day ago and more."""
    try:
        for path in Path(destination).iterdir():
            if _STAGE.fullmatch(path.name) and path.is_dir() and time() - path.stat().st_mtime > age:
                shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


def free_folder(destination, title):
    """A folder that is not there yet: never one with something in it."""
    name = file_names.stem(file_names.NameRule((file_names.Part('text', title),)), file_names.Subject('selection'))
    path, serial = Path(destination, name), 2
    while os.path.lexists(path):
        path, serial = Path(destination, f'{name}_{serial:02d}'), serial + 1
    return path


def make(entries, options, destination, store, render, report=lambda done, count: None, cancelled=lambda: False):
    """Write the folder. `render(photos, folder)` is the export: it gives of each photo (its files, its problems). Everything is made in a folder with
    a temporary name and gets its own in one step at the end: what looks complete is. Raises `Cancelled`, OSError, ValueError; then nothing is left."""
    destination, entries = Path(destination), list(entries)
    if not entries:
        raise ValueError('沒有照片。')
    if not destination.is_dir():
        raise ValueError('找不到輸出的資料夾。')
    _left_overs(destination)
    stage = destination / f'.huewright-proof-{uuid4().hex}.part'
    code, items, failed, there = store.new_code(), [], [], []
    try:
        for folder in (stage, stage / 'work', stage / PICTURES):
            folder.mkdir()
        digits = max(3, len(str(len(entries))))
        numbered = list(enumerate(entries, start=1))
        for start in range(0, len(numbered), PIECE):
            part = numbered[start:start + PIECE]
            if cancelled():
                raise Cancelled
            results = render([entry.photo for _, entry in part], stage / 'work')
            if cancelled() or len(results) < len(part):
                raise Cancelled
            for (number, entry), (files, problems) in zip(part, results):
                file = next((Path(file) for file in files if Path(file).suffix.lower() in ('.jpg', '.jpeg')), None)
                if file is None:
                    failed.append((number, entry.name, '\n'.join(map(str, problems)) or '沒有輸出圖片。'))
                    continue
                data, width, height = picture(file, options.stamp(number) if options.stamp is not None else None)
                name = f'{number:0{digits}}.jpg'
                (stage / PICTURES / name).write_bytes(data)
                there.append((number, name, width, height, entry.name))
                state = entry.file.stat()
                items.append(Item(number, entry.file, entry.version, state.st_size, state.st_mtime_ns, photo_prints.fingerprint(entry.file, state.st_size)))
                file.unlink()
                report(number, len(entries))
        if not there:
            raise ValueError(failed[0][2])
        shutil.rmtree(stage / 'work')

        def pictures():
            for number, name, width, height, title in there:
                if cancelled():
                    raise Cancelled
                address = f'{PICTURES}/{name}'
                if options.inside:
                    address = 'data:image/jpeg;base64,' + b64encode((stage / PICTURES / name).read_bytes()).decode('ascii')
                yield number, address, width, height, title
        with open(stage / 'work.html', 'x', encoding='utf-8', newline='\n') as file:
            for text in page(code, options.title, options.language, pictures(), options.names):
                file.write(text)
            file.flush()
            os.fsync(file.fileno())
        size = (stage / 'work.html').stat().st_size
        store.add(code, options.title, items)
        try:
            while True:
                folder = free_folder(destination, options.title)
                page_ = next(stage.glob('*.html')).rename(stage / f'{folder.name}.html')
                try:
                    os.rename(stage, folder)
                    break
                except OSError:
                    if not os.path.lexists(folder):         # (else somebody was faster with that name: the next one)
                        raise
        except BaseException:
            store.drop(code)
            raise
        return Made(folder, folder / page_.name, code, len(items), size, failed)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


# ---- what comes back ---------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Reading:
    """What a text says about one selection. `numbers`: once each, in order. `extra`: numbers that stand outside of what was copied from the page.
    `odd`: pieces with digits that are no numbers of photos (dates, prices, "3 張"). `promised`: how many the page had counted, or None."""
    code: str | None
    numbers: tuple = ()
    repeated: tuple = ()
    extra: tuple = ()
    odd: tuple = ()
    promised: int | None = None


_DASH = r'[-~‐‑‒–—―−]|\.\.+|到|至|to'
_LIST = re.compile(r'(?:[\d\s,、;,.#>|/+&*·•・\-~‐‑‒–—―−]|到|至|和|及|跟|and|to)*')
# In a text written by hand: digits that are something else. What they look like is given back, not guessed at. (No repeat may begin at every
# letter of a long run: somebody pastes a whole mail with its history, and the window waits for this.)
_ODD = re.compile(r'''
    (?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+ | (?:https?:|www\.)\S+          # an address
    | (?<!\d)(?:19|20)\d\d\s*[-/.年]\s*\d{1,2}(?:\s*[-/.月]\s*\d{1,2}\s*[日號号]?)?(?!\d)      # 2026/12/30, 2026年12月
    | (?<!\d)\d{1,2}\s*(?:/\s*\d{1,2}(?!\d) | 月\s*(?:\d{1,2}\s*[日號号]?)?)                    # 12/30, 12月30日
    | (?<!\d)\d{1,2}[:：]\d\d(?!\d)                                                          # 14:30
    | \+\d[\d\- ]{6,}\d | (?<!\d)0\d{1,3}[- ]\d{3,4}[- ]?\d{3,4}(?!\d) | \d{6,}               # a telephone
    | (?:NT\$|US\$|[$€£¥])\s*\d+(?:,\d{3}){0,4}(?:\.\d+)?                                     # money
    | \d+(?:,\d{3}){0,4}(?:\.\d+)?\s*(?:元|塊|块|%|％|px|mm|cm|吋|寸|点|點)                      # money, a size
    | \d+\s*[x×]\s*\d+                                                                        # 10x15
    | (?<![第\d])\d+\s*(?:張|张|组|組|套|份|本|頁|页|位|個|个|photos?\b|pictures?\b|copies\b|pcs\b)   # how many, not which
    | (?<![A-Za-z_])[A-Za-z_]+\d+\w* | \d+[A-Za-z_]\w*                                                      # DSCF0278, 3rd
    | (?:(?<=[\s,、第#])|^)[一二三四五六七八九十百兩两]{1,6}(?=\s*(?:[,、張张號号]|$))                 # written as words
    ''', re.VERBOSE | re.IGNORECASE | re.MULTILINE)


def _plain(text):
    """Full-width digits and signs as ordinary ones, invisible marks gone."""
    text = re.sub('[\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]', '', str(text))
    return unicodedata.normalize('NFKC', text)[:200_000]


def _numbers(text, highest):
    """Every number and range of a text, as they stand there."""
    found = []
    for first, last in re.findall(rf'(\d+)(?:\s*(?:{_DASH})\s*#?(\d+))?', text):
        one, other = int(first[-9:]), int(last[-9:]) if last else None
        if other is None:
            found.append(one)
        elif abs(other - one) <= max(highest, 1):
            found += range(one, other + 1) if one <= other else range(other, one + 1)
        else:
            found += [one, other]
    return found


def _once(numbers):
    counted = {}
    for number in numbers:
        counted[number] = counted.get(number, 0) + 1
    return tuple(sorted(counted)), tuple(sorted(number for number, count in counted.items() if count > 1))


def codes_in(text, codes):
    """The codes of `codes` that stand in a text, in their order there, once each."""
    known = {code.upper() for code in codes}
    return list(dict.fromkeys(found.upper() for found in re.findall(rf'(?<![A-Za-z])[A-Za-z]{{{LENGTH}}}(?![A-Za-z])', _plain(text)) if found.upper() in known))


def parse(text, codes=(), highest=9999):
    """[`Reading`, ...]: one for each selection the text has the code of, else one without a code. `highest`: the last number there is."""
    text, readings = _plain(text), []
    copied = [match for match in re.finditer(rf'(?<![A-Za-z])([A-Za-z]{{{LENGTH}}})\s*:', text) if match[1].upper() in {code.upper() for code in codes}]
    rest, lists = text, {}
    for match in reversed(copied):
        body = _LIST.match(text, match.end())
        count = re.compile(r'\s*\(\s*(\d+)\s*\)').match(text, body.end())
        lists.setdefault(match[1].upper(), []).insert(0, (_numbers(body[0], highest), int(count[1]) if count else None))
        rest = rest[:match.start()] + '\n' + rest[count.end() if count else body.end():]
    odd = [found[0].strip() for found in _ODD.finditer(rest)]
    loose = _numbers(re.sub(r'(?<=\d)\s*[號号]', ' ', _ODD.sub(' ', rest)), highest)
    if not lists:
        numbers, repeated = _once(loose)
        return [Reading(next(iter(codes_in(text, codes)), None), numbers, repeated, (), tuple(dict.fromkeys(odd)))]
    for code in dict.fromkeys(match[1].upper() for match in copied):
        # (The same selection copied twice: the client has changed his mind, or a mail quotes the last one. The first is the newest in a mail.)
        numbers, promised = lists[code][0]
        chosen, repeated = _once(numbers)
        readings.append(Reading(code, chosen, repeated, tuple(sorted(set(loose) - set(chosen))), tuple(dict.fromkeys(odd)), promised))
    return readings


def locate(items, listed):
    """(number -> the file that is this photo now, or None; the numbers that were found by their name alone). `listed`: path -> (size, time) of the
    photos of the window. By the content, a few small reads of each: a renamed photo is found, and one that has another one's name is not taken for
    it. Only when nothing has the content the name counts: another program may have saved the file anew. It may be another photo as well, so
    that is told."""
    sizes, prints, places, named = {}, {}, {}, set()
    for path, signature in listed.items():
        if signature is not None:
            sizes.setdefault(signature[0], []).append(path)

    def print_of(path):
        if path not in prints:
            try:
                prints[path] = photo_prints.fingerprint(path, path.stat().st_size)
            except OSError:
                prints[path] = ''
        return prints[path]
    for item in items:
        near = sizes.get(item.size, ())
        near = [item.file, *(path for path in near if path != item.file)] if item.file in near else near
        place = next((path for path in near if print_of(path) and photo_prints.same_picture(print_of(path), item.print)), None)
        if place is None and item.file in listed and item.file.is_file():
            place = item.file
            named.add(item.number)
        places[item.number] = place
    return places, named
