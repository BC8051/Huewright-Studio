"""Materialize the original SHA-256 locked U²-Net-P fixture for clean CI checkouts."""
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil

from tone_relay.model_store import ModelStore, SUBJECT


def main():
    original = SUBJECT.files[0]
    destination = Path(__file__).resolve().parents[1] / 'tone_relay/assets' / SUBJECT.bundled
    with TemporaryDirectory(prefix='tonerelay-ci-subject-') as folder:
        models = ModelStore(folder)
        models.install(SUBJECT)
        path = models.model_path(SUBJECT.family)
        if path is None:
            raise RuntimeError('Bundled subject fixture failed verification')
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    print(f'Verified {original.name} ({original.size} bytes) against {original.sha256}')


if __name__ == '__main__':
    main()
