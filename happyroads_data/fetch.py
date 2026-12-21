"""Download one country's files for its build job, and say where they are:
python -m happyroads_data.fetch --entry '<one matrix entry>' --dir extracts

Writes <dir>/fetched.json, which `build --fetched` reads. In Python rather
than the workflow's shell, so that what a job downloads is tested."""

import argparse
import json
import subprocess
import time
from pathlib import Path


# Seconds between one attempt and the next: about nineteen minutes in all. A
# server turning requests away needs longer than a moment, and a country that
# gives up waits a month for its next chance.
_WAITS = (10, 30, 60, 120, 300, 600)

# How many times a machine that has never been let in asks before it gives up.
_KNOCKS = 3

# curl's exit codes: no address found, connection refused, no answer in time.
_NO_CONNECTION = (6, 7, 28)
_CANNOT_RESUME = 33  # the server ignores ranges


class DownloadFailed(Exception):
    pass


def _curl(url, path):
    """One attempt, going on from what [path] already holds: curl's exit code,
    the HTTP status, and the address the redirects led to."""
    done = subprocess.run(
        ['curl', '-fsSL', '-C', '-', '--connect-timeout', '30',
         # A connection that has gone quiet is dropped and asked for again;
         # curl alone would sit on it until the job's time ran out.
         '--speed-limit', '1000', '--speed-time', '120',
         '-w', '%{http_code} %{url_effective}', '-o', str(path), url],
        stdout=subprocess.PIPE, encoding='utf-8')
    status, _, reached = done.stdout.partition(' ')
    return done.returncode, status, reached


class Downloader:
    """A url into a path, asked for again however it fails.

    Not left to `curl --retry`, which passes over a refused connection, a 403
    and a file cut off part way. On 2026-12-04 twenty-one countries lost their
    month to failures it did not ask about again.

    One serves all of a job's files, because it remembers whether this machine
    was ever let in. GitHub's machines share their addresses with everybody,
    and one that is never let in is not let in nineteen minutes later either
    (2026-12-21). It gives up early, and the workflow's next round asks from
    another machine."""

    def __init__(self, waits=_WAITS, sleep=time.sleep):
        self._waits = waits
        self._sleep = sleep
        self._let_in = False

    def __call__(self, url, path):
        """Geofabrik's "-latest" address leads to a file with its day in the
        name. What has arrived is only added to from that dated address,
        because "-latest" may lead to another day's file by the next attempt,
        and two halves of different days would join into one broken file."""
        source = url
        for attempt, wait in enumerate((*self._waits, None), start=1):
            if source == url:
                path.unlink(missing_ok=True)
            code, status, reached = _curl(source, path)
            if code not in _NO_CONNECTION or status != '000':
                self._let_in = True
            if code == 0:
                return

            if status == '404' and reached == url:
                raise DownloadFailed(f'{url}: 404, no such file')
            if status in ('404', '416') or code == _CANNOT_RESUME:
                # The dated file is gone, or cannot be gone on with.
                source = url
            else:
                source = reached or source

            problem = f'{url}: curl exit {code}, HTTP {status}'
            shut_out = not self._let_in and attempt == _KNOCKS
            if wait is None or shut_out:
                raise DownloadFailed(f'{problem}, after {attempt} attempts')
            print(f'{problem}; trying again in {wait} s', flush=True)
            self._sleep(wait)


def fetch(entry, folder, download=None):
    download = download or Downloader()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)

    def get(url):
        path = folder / url.rsplit('/', 1)[-1]
        download(url, path)
        return str(path)

    fetched = {
        'name': entry.get('name'),
        'extracts': [get(url) for url in entry.get('extracts', [])],
        'outlines': [get(url) for url in entry.get('outlines', [])],
        'parts': [{'id': part['id'], 'name': part['name'], 'code': part.get('code'),
                   'pbf': get(part['pbf']), 'poly': get(part['poly'])}
                  for part in entry.get('parts', [])],
    }
    (folder / 'fetched.json').write_text(json.dumps(fetched), encoding='utf-8')
    return fetched


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--entry', required=True, help='one matrix entry, as JSON')
    parser.add_argument('--dir', required=True)
    args = parser.parse_args(argv)
    fetch(json.loads(args.entry), args.dir)


if __name__ == '__main__':
    main()
