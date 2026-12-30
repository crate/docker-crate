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

    def run_main(self, *args: str, stdin: str = '') -> str:
        """ Runs update.py with the given arguments and stdin, and returns the rendered Dockerfile """
        stdout = io.StringIO()
        with mock.patch.object(sys, 'argv', ['update.py', *args]), \
                mock.patch.object(sys, 'stdin', io.StringIO(stdin)), \
                redirect_stdout(stdout):
            update.main()
        return stdout.getvalue()

    def test_renders_nightly_dockerfile_ee(self):
        expected_url = ('x86_64)  echo "https://foobar.com/api/packages/cratedb/generic/cratedb-ee/'
                           '6.6.0-2026-12-31-00-01-71c4c46/crate-ee-6.6.0-2026-12-31-00-01-71c4c46-x64_linux.tar.gz" ;;')

        dockerfile = self.run_main('--cratedb-tarball', 'crate-ee-6.6.0-2026-12-31-00-01-71c4c46.tar.gz',
                                   '--crash-version', '0.31.5',
                                   '--ee-release-host', 'foobar.com',
                                   '--ee-token', stdin='xyz')
        self.assertIn(expected_url, dockerfile)

        # Token handling
        self.assertIn('RUN --mount=type=secret,id=crate_ee_token,required=true ', dockerfile)
        auth = r'''printf 'header = "Authorization: token %s"\n' "$(cat /run/secrets/crate_ee_token)" | curl --config - '''
        self.assertIn(auth + '-fSL -o crate-6.6.0-2026-12-31-00-01-71c4c46.tar.gz "${CRATE_URL}"', dockerfile)
        self.assertIn(auth + '-fSL -o crate-6.6.0-2026-12-31-00-01-71c4c46.tar.gz.asc "${CRATE_URL}.asc"', dockerfile)
        # The token is a build secret, never part of the Dockerfile
        self.assertNotIn('xyz', dockerfile)