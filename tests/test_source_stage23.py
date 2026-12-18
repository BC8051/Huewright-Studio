"""Regression checks for the exact Git-tree source archive, without model downloads."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'scripts'), *sys.path]):
    from build_desktop import stage_commit, stage_unpacked


class SourceStage(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git = self.root / 'repo'
        self.git.mkdir()
        run = ['git', '-C', str(self.git), '-c', 'core.autocrlf=false']
        subprocess.run([*run, 'init', '-q'], check=True)
        for name in ('HANDOFF.md', 'TASK_STATUS.json', 'DEVELOPMENT_PROGRESS.md', 'new/code.py'):
            file = self.git / name
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(name.encode())
        subprocess.run([*run, 'add', '.'], check=True)
        subprocess.run([*run, '-c', 'user.name=Validation', '-c', 'user.email=validation@example.invalid',
                        '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Fixture'], check=True)
        self.sha = subprocess.check_output([*run, 'rev-parse', 'HEAD'], text=True).strip()
        (self.git / 'local.env').write_text('Private', encoding='ascii')

    def test_exact_tree_and_unpacked_round_trip(self):
        project = self.root / 'stage'
        files = stage_commit(self.git, project, self.sha)
        self.assertEqual(set(files), {'HANDOFF.md', 'TASK_STATUS.json', 'DEVELOPMENT_PROGRESS.md', 'new/code.py'})
        self.assertFalse((project / 'local.env').exists())
        info = {'commit': self.sha, 'source_files': files}
        (project / 'BUILD_INFO.json').write_text(json.dumps(info), encoding='utf-8')
        self.assertEqual(stage_unpacked(project, self.root / 'next', self.sha), files)
        (project / 'HANDOFF.md').write_text('changed', encoding='ascii')
        with self.assertRaisesRegex(ValueError, 'Changed unpacked'):
            stage_unpacked(project, self.root / 'modified', self.sha)

    def test_wrong_revision_and_dirty_tracked_file_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'clean checkout'):
            stage_commit(self.git, self.root / 'stage', '0' * 40)
        (self.git / 'TASK_STATUS.json').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'clean checkout'):
            stage_commit(self.git, self.root / 'stage', self.sha)

    def test_unsafe_manifest_entry_is_rejected(self):
        info = {'commit': self.sha, 'source_files': {'../outside': '0' * 64}}
        (self.git / 'BUILD_INFO.json').write_text(json.dumps(info), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Invalid source'):
            stage_unpacked(self.git, self.root / 'stage', self.sha)
