import io
import unittest
import update
import sys

from unittest import mock
from contextlib import redirect_stdout, redirect_stderr


class UpdateTest(unittest.TestCase):

    def setUp(self):
        # Keep the tests offline: every URL "exists"
        patcher = mock.patch('update.url_exists', return_value=True)
        self.url_exists = patcher.start()
        self.addCleanup(patcher.stop)

    def run_main(self, *args: str) -> str:
        """ Runs update.py with the given arguments and returns the rendered Dockerfile """
        stdout = io.StringIO()
        with mock.patch.object(sys, 'argv', ['update.py', *args]), redirect_stdout(stdout):
            update.main()
        return stdout.getvalue()

    def test_renders_release_dockerfile_nightly(self):
        expected_export = 'export CRATE_URL=https://cdn.crate.io/downloads/releases/nightly/${PLATFORM}/crate-6.6.0-2026-12-29-00-02-f6a48b8.tar.gz'

        dockerfile = self.run_main('--cratedb-tarball', 'nightly/crate-6.6.0-2026-12-29-00-02-f6a48b8.tar.gz',
                                   '--crash-version', '0.31.5')
        self.assertIn(expected_export, dockerfile)

    def test_renders_release_dockerfile_6_5(self):
        expected_export = 'export CRATE_URL=https://cdn.crate.io/downloads/releases/cratedb/${PLATFORM}/crate-6.5.0.tar.gz'

        dockerfile = self.run_main('--cratedb-version', '6.5.0', '--crash-version', '0.31.5')
        self.assertIn(expected_export, dockerfile)

        dockerfile = self.run_main('--cratedb-tarball', 'crate-6.5.0.tar.gz', '--crash-version', '0.31.5')
        self.assertIn(expected_export, dockerfile)

    def test_rendering_dockerfile_fails_for_4_1(self):
        stderr = io.StringIO()

        with redirect_stderr(stderr), self.assertRaises(SystemExit):
            self.run_main('--cratedb-version', '4.1.8', '--crash-version', '0.31.5')
        self.assertIn('CrateDB < 4.2 is not supported', stderr.getvalue())

        with redirect_stderr(stderr), self.assertRaises(SystemExit):
            self.run_main('--cratedb-tarball', 'crate-4.1.8.tar.gz', '--crash-version', '0.31.5')
        self.assertIn('CrateDB < 4.2 is not supported', stderr.getvalue())

    def test_url_not_found(self):
        self.url_exists.return_value = False

        with self.assertRaisesRegex(ValueError, 'No release found for CrateDB crate-123.45.6.tar.gz'):
            self.run_main('--cratedb-version', '123.45.6', '--crash-version', '0.31.5')