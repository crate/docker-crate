#!/usr/bin/env python3

import argparse
import json
import os
import re
import sys
import datetime as dt
from jinja2 import Environment, FileSystemLoader
from typing import NamedTuple, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.request import urlopen, Request
from urllib.parse import urljoin

RELEASE_URL = 'https://cdn.crate.io/downloads/releases/'
CRATEDB_RELEASE_URL = 'https://cdn.crate.io/downloads/releases/cratedb'
CRATEDB_NIGHTLY_URL = 'https://cdn.crate.io/downloads/releases/nightly'


class Version(NamedTuple):
    major: int
    minor: int
    hotfix: int
    snapshot: str = None

    @classmethod
    def parse(cls, s: str):
        if not s:
            return None
        parts = s.split('.', maxsplit=2)
        snapshot_parts = parts[2].split('-', maxsplit=1)
        if len(snapshot_parts) > 1:
            return Version(int(parts[0]), int(parts[1]), int(snapshot_parts[0]), snapshot_parts[1])
        return Version(*map(int, parts))

    def __str__(self) -> str:
        if self.snapshot is None:
            return f'{self.major}.{self.minor}.{self.hotfix}'
        return f'{self.major}.{self.minor}.{self.hotfix}-{self.snapshot}'



def latest_crash() -> Version:
    with urlopen('https://crate.io/versions.json') as r:
        d = json.load(r)
        return Version.parse(d['crash'])


def url_exists(url: str, token: Optional[str]) -> bool:
    request = Request(url, method='HEAD')
    if token is not None:
        # Unredirected, so the token isn't sent along if the server redirects, e.g. to its storage
        request.add_unredirected_header('Authorization', f'token {token}')
    try:
        with urlopen(request):
            return True
    except HTTPError as e:
        if token is not None and e.code in (401, 403):
            raise ValueError(f'Token rejected (HTTP {e.code}) for {url}') from e
        return False
    except URLError:
        return False


def ensure_existing_crash_release(version: Optional[Version]) -> Tuple[Version, str]:
    if not version:
        version = latest_crash()
    url = f"https://files.pythonhosted.org/packages/source/c/crash/crash-{version}.tar.gz"
    if url_exists(url, token=None):
        return version, url
    else:
        raise ValueError(f'No release found for crash {version}')


def ensure_existing_cratedb_release(cratedb_version: Version, platform: str, ee_release_host: Optional[str], ee_token: Optional[str]) -> str:
    cratedb_tarball = f'crate-{cratedb_version}.tar.gz'
    if ee_release_host is not None:
        x64_url, aarch64_url = nightly_urls(cratedb_version, ee_release_host)
        # The image build downloads the tarballs of both architectures
        for url in (x64_url, aarch64_url):
            if not url_exists(url, ee_token):
                raise ValueError(f'No CrateDB EE nightly build found at {url}')
        return aarch64_url if platform == 'aarch64_linux' else x64_url
    if isinstance(cratedb_version, tuple):
        if cratedb_version >= (4, 2, 0):
            url = urljoin(urljoin(CRATEDB_RELEASE_URL + '/', platform + '/'), cratedb_tarball)
        else:
            url = urljoin(RELEASE_URL, cratedb_tarball)
    else:
        url = urljoin(RELEASE_URL, cratedb_version)
    if url_exists(url, token=None):
        return url
    else:
        raise ValueError(f'No release found for CrateDB {cratedb_tarball} at {url}')


def version_from_url(url: str) -> Optional[Version]:
    pattern = re.compile(r"(.*/)?crate-(?:ee-)?(\d+.\d+.\d+(?:-.*)?).tar.gz")
    matches = pattern.match(url)
    if matches:
        return Version.parse(matches.group(2))
    return None


def nightly_urls(version: Version, ee_release_host: Optional[str]) -> Tuple[str, str]:
    """ URLs of the x86_64 and aarch64 Linux tarballs of a nightly build.
    EE builds come from the EE package registry on ee_release_host, OSS builds from the CDN. """
    if ee_release_host is not None:
        base = f'https://{ee_release_host}/api/packages/cratedb/generic/cratedb-ee/{version}/crate-ee-{version}'
        return f'{base}-x64_linux.tar.gz', f'{base}-aarch64_linux.tar.gz'
    tarball = f'crate-{version}.tar.gz'
    return f'{CRATEDB_NIGHTLY_URL}/{tarball}', f'{CRATEDB_NIGHTLY_URL}/aarch64_linux/{tarball}'


def find_template_for_version(cratedb_version: Version) -> str:
    v = cratedb_version
    if v.snapshot is not None:
        template = 'Dockerfile_nightly.j2'
        versioned_template = f'Dockerfile_{v.major}.{v.minor}_nightly.j2'
    else:
        template = 'Dockerfile.j2'
        versioned_template = f'Dockerfile_{v.major}.{v.minor}.j2'
    return versioned_template if os.path.exists(versioned_template) else template


def get_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    cratedb = parser.add_mutually_exclusive_group(required=True)
    cratedb.add_argument('--cratedb-version', type=Version.parse)
    cratedb.add_argument('--cratedb-tarball', type=str)
    parser.add_argument(
        '--platform',
        type=str,
        default="x64_linux",
        choices=['x64_linux', 'aarch64_linux'],
        help='The target system architecture.')
    parser.add_argument('--crash-version', type=Version.parse)
    parser.add_argument('--template', type=str)
    parser.add_argument(
        '--ee-release-host',
        type=str,
        help='Host of the CrateDB EE package registry, required for CrateDB EE tarballs.')
    # The token comes from stdin, so it doesn't show up in the process list or the shell history
    parser.add_argument(
        '--ee-token',
        action='store_true',
        help='Read the CrateDB EE package registry token from stdin, required for CrateDB EE tarballs.')
    return parser


def main():
    parser = get_parser()
    args = parser.parse_args()

    platform = args.platform
    ee_release_host = None
    if args.cratedb_version:
        cratedb_version = args.cratedb_version
        cratedb_url = ensure_existing_cratedb_release(cratedb_version, platform, ee_release_host=None, ee_token=None)
    if args.cratedb_tarball:
        cratedb_version = version_from_url(args.cratedb_tarball)
        if os.path.basename(args.cratedb_tarball).startswith('crate-ee-'):
            if not cratedb_version or cratedb_version.snapshot is None:
                parser.error('CrateDB EE images can only be built from nightly tarballs')
            if not args.ee_release_host:
                parser.error('--ee-release-host is required for a CrateDB EE tarball')
            if not args.ee_token:
                parser.error('--ee-token is required for a CrateDB EE tarball')
            ee_token = sys.stdin.read().strip()
            if not ee_token:
                parser.error('--ee-token: no token on stdin')
            ee_release_host = args.ee_release_host
            cratedb_url = ensure_existing_cratedb_release(cratedb_version, platform, ee_release_host, ee_token)
        else:
            cratedb_url = ensure_existing_cratedb_release(args.cratedb_tarball, platform, ee_release_host=None, ee_token=None)

    assert cratedb_version and cratedb_url

    crash_version, crash_url = ensure_existing_crash_release(args.crash_version)
    template = args.template or find_template_for_version(cratedb_version)
    if cratedb_version.snapshot is not None:
        crate_url_x86_64, crate_url_aarch64 = nightly_urls(cratedb_version, ee_release_host)
    else:
        crate_url_x86_64, crate_url_aarch64 = None, None

    env = Environment(loader=FileSystemLoader(os.path.dirname(__file__)))
    template = env.get_template(template)
    print(template.render(
        CRATE_VERSION=cratedb_version,
        CRATE_RELEASE_URL=CRATEDB_RELEASE_URL if cratedb_version.snapshot is None else CRATEDB_NIGHTLY_URL,
        CRATE_URL_X86_64=crate_url_x86_64,
        CRATE_URL_AARCH64=crate_url_aarch64,
        CRATE_EE=ee_release_host is not None,
        CRATE_URL=cratedb_url, # for versions < 4.2
        CRASH_VERSION=crash_version,
        CRASH_URL=crash_url,
        BUILD_TIMESTAMP=dt.datetime.now(dt.UTC).isoformat()
    ))


if __name__ == "__main__":
    main()
