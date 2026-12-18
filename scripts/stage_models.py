"""Prepare and validate the pinned optional weights included in the full release."""
from argparse import ArgumentParser
from pathlib import Path
import shutil
import sys
from time import sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tone_relay.model_store import FULL_PACKAGE_MODELS, ModelStore


def stage(root):
    store = ModelStore(root)
    for model in FULL_PACKAGE_MODELS:
        for attempt in range(3):
            try:
                store.install(model)
                break
            except (OSError, ValueError) as error:
                if attempt == 2:
                    raise
                print(f'{model.label}: {error}. Retrying download.', flush=True)
                sleep(2 ** (attempt + 1))
        print(f'{model.family}/{model.version}: {model.size:,} verified bytes', flush=True)


def embed(root, assets):
    store = ModelStore(root)
    for model in FULL_PACKAGE_MODELS:
        if not store.installed(model):
            raise ValueError(f'Missing or invalid packaged weight: {model.version}')
        folder = assets / 'models' / model.family / model.version
        folder.mkdir(parents=True, exist_ok=True)
        for part in model.files:
            shutil.copy2(store.directory(model) / part.name, folder / part.name)
    assembled = ModelStore(root, assets=assets)
    for model in FULL_PACKAGE_MODELS:
        if assembled.bundled_directory(model) is None:
            raise ValueError(f'Packaged weight failed verification: {model.version}')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    stage(parser.parse_args().destination.resolve())
