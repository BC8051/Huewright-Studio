"""The picture of the page for the client (`shoot.py` leaves it as 12-client.html in each folder), with three photos ticked, as a browser shows it.

    python client_page.py <chrome> <folder ...>"""
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from PIL import Image

TICK = "<script>[1,4,6].forEach(i => document.querySelectorAll('figure input')[i].click())</script>"


def main(chrome, *folders):
    for folder in map(Path, folders):
        source = folder / '12-client.html'
        text = source.read_text(encoding='utf-8')
        text = re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]*>', '', text).replace(' loading="lazy" decoding="async"', '').replace('</body>', TICK + '</body>')
        with TemporaryDirectory() as place:
            page, picture = Path(place) / 'page.html', Path(place) / 'page.png'
            page.write_text(text, encoding='utf-8')
            subprocess.run([chrome, '--headless', '--hide-scrollbars', '--window-size=1280,830', f'--user-data-dir={place}/profile',
                            f'--screenshot={picture}', page.as_uri()], check=True, capture_output=True, timeout=90)
            with Image.open(picture) as image:
                image.convert('RGB').save(folder / '12-client.jpg', quality=86, optimize=True, progressive=True, subsampling=0)
                print(folder.name, image.size)
        source.unlink()


if __name__ == '__main__':
    main(*sys.argv[1:])
