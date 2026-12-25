"""The source preflight reports the class of a finding without its contents."""
import unittest

from scripts.audit_sources import scan_bytes


class SourceScreening(unittest.TestCase):
    def test_reports_only_the_credential_kind(self):
        payload = b'github_' + b'pat_' + b'R' * 45
        self.assertEqual(list(scan_bytes(payload)), ['GitHub token'])

    def test_private_directory_and_nonpersonal_build_paths(self):
        for prefix in (b'/Users/', b'/home/', b'C:\\Users\\'):
            self.assertEqual(list(scan_bytes(prefix + b'example-person/photo')), ['user directory'])
        self.assertFalse(list(scan_bytes(b'/home/' + b'agent/.cache/zig')))
        self.assertFalse(list(scan_bytes(b'C:\\Users\\' + b'runneradmin\\AppData')))



class Graphs(unittest.TestCase):
    """2.8: the scene model's graph is in the program without weights; the release audit stopped at it."""

    def test_only_the_named_graph_without_weights_is_let_through(self):
        from scripts.audit_sources import ROOT, weightless_graph
        name = 'tone_relay/assets/scene_eomt.onnx'
        self.assertTrue(weightless_graph(name, (ROOT / name).stat().st_size))
        self.assertFalse(weightless_graph(name, 96_000_000))
        self.assertFalse(weightless_graph('tone_relay/assets/u2netp.onnx', 1000))


if __name__ == '__main__':
    unittest.main()
