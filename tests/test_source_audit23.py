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


if __name__ == '__main__':
    unittest.main()
