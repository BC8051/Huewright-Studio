"""What went wrong with a file, in words a photographer can act on.

QA 2026-12-25: the text of an exception went to the user as it was, so a damaged photo said
"b'Input/output error'" or "not a TIFF file b'<htm'", and a full disk "131328 requested and 976 written".
`describe` words what can happen to any file operation; `unreadable` words why a photo cannot be opened. A text
that already is one of the application's own messages is passed on unchanged.
"""
import errno
from pathlib import Path
import re
import sqlite3

_FULL = '磁碟空間不足，檔案沒有寫入。請清出空間，或換一個資料夾。'
_NO_WRITE = '應用程式的資料夾無法寫入。'
HAN = re.compile('[\u3400-\u9fff]')
# NumPy writes TIFF and PSD samples itself; a short write has no error number (ndarray.tofile).
_SHORT_WRITE = re.compile(r'\d+ requested and \d+ written')
_NO_SPACE = {errno.ENOSPC, getattr(errno, 'EDQUOT', errno.ENOSPC)}
_CONNECTION = {getattr(errno, name) for name in ('EIO', 'ETIMEDOUT', 'ENETDOWN', 'ENETUNREACH', 'EHOSTDOWN', 'EHOSTUNREACH',
                                                 'ENOTCONN', 'ECONNRESET', 'ESTALE', 'ENXIO', 'ENODEV') if hasattr(errno, name)}
# Windows: device not ready, network path or name gone, a login the network folder asks for ...
_WINDOWS_CONNECTION = {21, 53, 55, 59, 64, 67, 121, 1167, 1219, 1231, 1232, 1326}
_WINDOWS_FULL, _WINDOWS_LONG = {39, 112}, {111, 206}     # (206 comes with the number of a file that is not there)
# What the first bytes of a file say it is, and the ending it should have.
_KINDS = ((b'\xff\xd8\xff', 'JPEG', '.jpg'), (b'\x89PNG\r\n', 'PNG', '.png'), (b'FUJIFILMCCD-RAW', 'FUJIFILM RAF', '.raf'),
          (b'GIF8', 'GIF', '.gif'), (b'%PDF', 'PDF', '.pdf'), (b'8BPS', 'PSD', '.psd'), (b'PK\x03\x04', 'ZIP', '.zip'))
_HEIF_BRANDS = (b'heic', b'heix', b'hevc', b'hevx', b'heim', b'heis', b'mif1', b'msf1')


def _ours(error):
    """Whether the text is a message of this application: Chinese, and not only in a file's name."""
    return not getattr(error, 'errno', None) and bool(HAN.search(re.sub("'.*'", '', str(error))))


def _file(error, path=None):
    name = path if path is not None else getattr(error, 'filename2', None) or getattr(error, 'filename', None)
    if isinstance(name, bytes):
        name = name.decode('utf-8', 'replace')
    return Path(name).name if isinstance(name, (str, Path)) else ''


def describe(error, path=None):
    """One sentence for an exception of a file operation (a load, a save, an export), or its own text."""
    text = str(error).strip()
    if _ours(error):
        return text
    if isinstance(error, MemoryError) or 'Insufficient memory' in text:
        return '記憶體不足，無法完成。請關閉其他程式，或減少同時處理的張數。'
    if isinstance(error, sqlite3.OperationalError):         # the catalog
        for part, message in (('locked', '照片設定資料庫正被另一個程式使用。'), ('full', _FULL),
                              ('readonly', _NO_WRITE), ('unable to open', _NO_WRITE)):
            if part in text:
                return message
    if not isinstance(error, OSError):
        return text or type(error).__name__
    code, name, windows = error.errno, _file(error, path), getattr(error, 'winerror', None)
    if windows in _WINDOWS_CONNECTION:
        return f'讀寫「{name}」時中斷。請檢查磁碟、讀卡機或網路連線。'
    if code in _NO_SPACE or windows in _WINDOWS_FULL or _SHORT_WRITE.search(text):
        return _FULL
    if code == errno.EEXIST:
        return '同名檔案已存在。請更換匯出檔名，原檔仍保留。'
    if code == errno.ENAMETOOLONG or windows in _WINDOWS_LONG:
        return '檔名或資料夾路徑太長。請縮短檔名，或換一個資料夾。'
    if code == errno.ENOENT:
        return f'找不到「{name}」。它可能已被移動、改名或刪除，或所在的磁碟沒有連接。'
    if code in (errno.EACCES, errno.EPERM):
        return f'沒有存取「{name}」的權限，或它正被其他程式使用。'
    if code == errno.EROFS:
        return '這個位置是唯讀的，無法寫入。請換一個資料夾。'
    if code in _CONNECTION:
        return f'讀寫「{name}」時中斷。請檢查磁碟、讀卡機或網路連線。'
    return text or type(error).__name__


def kind_of(path):
    """(name, usual ending) of what a file is by its first bytes, or None when they say nothing."""
    try:
        with open(path, 'rb') as file:
            head = file.read(32)
    except OSError:
        return None
    for magic, name, ending in _KINDS:
        if head.startswith(magic):
            return name, ending
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'WebP', '.webp'
    if head[4:8] == b'ftyp' and head[8:12] in _HEIF_BRANDS:
        return 'HEIF', '.heic'
    return None


_SAME = {'.jpeg': '.jpg', '.heif': '.heic', '.hif': '.heic'}


def unreadable(path, error):
    """Why a photo could not be opened."""
    path = Path(path)
    text = str(error)
    if _ours(error):
        return text
    if getattr(error, 'errno', None) or isinstance(error, MemoryError):
        return describe(error, path)
    try:
        if not path.stat().st_size:
            return f'「{path.name}」是空的檔案，可能是複製或下載沒有完成。'
    except OSError as gone:
        return describe(gone, path)
    found, suffix = kind_of(path), path.suffix.lower()
    if found is not None and found[1] != _SAME.get(suffix, suffix):
        return f'「{path.name}」的內容是 {found[0]}，和副檔名不符。請把副檔名改成 {found[1]} 再開啟。'
    if type(error).__name__ == 'DecompressionBombError':
        return f'「{path.name}」的像素超過 5 億，無法開啟。'
    if text.startswith("b'"):               # LibRaw's texts are bytes
        text = text[2:-1]
    detail = re.sub(r"b?'.*", '', text)     # (without the path or the first bytes of the file that some end in)
    detail = ' '.join(detail.split())[:160] or type(error).__name__
    return f'「{path.name}」無法讀取：檔案不完整、已損壞，或是不支援的格式。（{detail}）'


class UnreadablePhoto(ValueError):
    """A photo that could not be decoded; its text is `unreadable`'s."""


class UnsupportedRaw(UnreadablePhoto):
    """A RAW file that is whole, as far as it says, and that this version's decoder cannot unpack; its text is
    `undecodable`'s. The camera's own JPEG inside it can still be shown (`imaging.quick_preview`)."""


# (3.0.1) What the cameras call the packings of `raw_container.packing`.
PACKINGS = {'sony-hq': 'Sony Compressed / Compressed HQ', 'nikon-he': 'Nikon HE / HE*'}


def undecodable(path, *, mismatch=False):
    """Why the decoder does not open a RAW file that is not damaged, or '' when nothing says that it is not.

    Up to 3.0.0 such a file was called incomplete or damaged first, which sends a photographer to his memory card
    and not to his camera's settings. `mismatch`: the decoder did unpack it, and into something else than the
    camera's JPEG shows (`cameras.agreement`)."""
    from . import cameras, raw_container, raw_unpack
    path = Path(path)
    whole = raw_container.whole(path)
    if whole is False:
        return ''                           # its own directory names data beyond its end
    packing = PACKINGS.get(raw_container.packing(path))
    if packing and raw_unpack.available():      # it was tried, and its data are not what that camera writes
        return (f'解不開「{path.name}」的壓縮格式（{packing}）：檔案可能已損壞，或這台相機比這一版新。'
                '可以先用 Adobe DNG Converter 轉成 DNG 再開啟，或在相機改用無失真壓縮。')
    if packing:
        return (f'「{path.name}」是完整的，但這一版還不能解開它的壓縮格式（{packing}）。'
                '可以先用 Adobe DNG Converter 轉成 DNG 再開啟，或在相機改用無失真壓縮。')
    make, model = raw_container.identity(path)
    if mismatch:
        return (f'這一版還不認得這台相機（{model}），「{path.name}」解開後和相機的照片對不上，所以沒有顯示。'
                '可以先用 Adobe DNG Converter 轉成 DNG 再開啟。')
    if cameras.known(make, model) or cameras.entry_of(make, model) is not None:
        return ''                           # a camera whose files open: this one is more likely damaged
    if whole:
        return (f'「{path.name}」是完整的，但這一版還不認得這台相機（{model}），解不開它的 RAW。'
                '可以先用 Adobe DNG Converter 轉成 DNG 再開啟。')
    return (f'這一版還不認得這台相機（{model}），解不開「{path.name}」。'
            '可以先用 Adobe DNG Converter 轉成 DNG 再開啟；如果轉檔也失敗，檔案可能沒有複製完整。')
