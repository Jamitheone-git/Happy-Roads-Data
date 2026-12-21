"""The download, against a real curl and a server that misbehaves the way
Geofabrik's did on 2026-12-04: sixteen countries refused within a second and
five cut off part way, none of which `curl --retry` tries again."""

import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from happyroads_data import fetch
from happyroads_data.fetch import DownloadFailed, Downloader

LATEST = '/x-latest.osm.pbf'
MONDAY = bytes(range(256)) * 40
TUESDAY = bytes(reversed(MONDAY))


class Geofabrik:
    """Answers each request with the next step of [script], and goes on with
    the last one. A step takes the handler and answers it."""

    def __init__(self):
        self.script = []
        self.asked = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.asked.append((self.path, self.headers.get('Range')))
                step = outer.script.pop(0) if len(outer.script) > 1 else outer.script[0]
                step(self)
                self.close_connection = True

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever,
                         kwargs={'poll_interval': 0.05}, daemon=True).start()


def hang_up(handler):
    pass


def status(code):
    def step(handler):
        handler.send_response(code)
        handler.send_header('Content-Length', '0')
        handler.end_headers()
    return step


def to(path):
    def step(handler):
        handler.send_response(307)
        handler.send_header('Location', path)
        handler.send_header('Content-Length', '0')
        handler.end_headers()
    return step


def body(whole, stop=None, ranges=True):
    """[whole] from wherever it is asked, cut off at byte [stop]."""
    def step(handler):
        start = 0
        asked = handler.headers.get('Range')
        if asked and ranges:
            start = int(asked.removeprefix('bytes=').split('-')[0])
            handler.send_response(206)
            handler.send_header('Content-Range',
                                f'bytes {start}-{len(whole) - 1}/{len(whole)}')
        else:
            handler.send_response(200)
        handler.send_header('Content-Length', str(len(whole) - start))
        handler.end_headers()
        handler.wfile.write(whole[start:stop])
    return step


@pytest.fixture
def geofabrik():
    server = Geofabrik()
    yield server
    server.server.shutdown()
    server.server.server_close()


def download(geofabrik, tmp_path, waits=(1, 2, 3)):
    slept = []
    path = tmp_path / 'x.osm.pbf'
    Downloader(waits=waits, sleep=slept.append)(geofabrik.url + LATEST, path)
    return path.read_bytes(), slept


def test_a_file_that_arrives_is_asked_for_once(geofabrik, tmp_path):
    geofabrik.script = [to('/x-monday'), body(MONDAY)]

    assert download(geofabrik, tmp_path) == (MONDAY, [])


@pytest.mark.parametrize('refusal', [hang_up, status(403), status(429), status(503)])
def test_a_refusal_is_asked_again_after_a_growing_wait(geofabrik, tmp_path, refusal):
    geofabrik.script = [refusal, refusal, to('/x-monday'), body(MONDAY)]

    assert download(geofabrik, tmp_path) == (MONDAY, [1, 2])


def test_a_file_cut_off_goes_on_from_where_it_stopped(geofabrik, tmp_path):
    geofabrik.script = [to('/x-monday'), body(MONDAY, stop=4000), body(MONDAY)]

    assert download(geofabrik, tmp_path) == (MONDAY, [1])
    assert geofabrik.asked[-1] == ('/x-monday', 'bytes=4000-')


def test_a_refusal_between_does_not_lose_what_had_arrived(geofabrik, tmp_path):
    geofabrik.script = [to('/x-monday'), body(MONDAY, stop=4000), hang_up, status(503),
                        body(MONDAY)]

    assert download(geofabrik, tmp_path) == (MONDAY, [1, 2, 3])
    assert geofabrik.asked[-1] == ('/x-monday', 'bytes=4000-')


def test_two_days_files_are_never_joined(geofabrik, tmp_path):
    # Monday's file is taken away while its second half is still owed.
    geofabrik.script = [to('/x-monday'), body(MONDAY, stop=4000), status(404),
                        to('/x-tuesday'), body(TUESDAY)]

    assert download(geofabrik, tmp_path) == (TUESDAY, [1, 2])


def test_a_file_with_no_day_in_its_address_starts_again_from_nothing(geofabrik, tmp_path):
    # Without a redirect there is no telling whether it is still the same file.
    geofabrik.script = [body(MONDAY, stop=4000), body(TUESDAY)]

    assert download(geofabrik, tmp_path) == (TUESDAY, [1])


def test_a_server_that_cannot_go_on_part_way_is_asked_for_the_whole(geofabrik, tmp_path):
    geofabrik.script = [to('/x-monday'), body(MONDAY, stop=4000),
                        body(MONDAY, ranges=False), to('/x-monday'), body(MONDAY)]

    assert download(geofabrik, tmp_path) == (MONDAY, [1, 2])


def test_a_file_that_does_not_exist_is_not_waited_for(geofabrik, tmp_path):
    geofabrik.script = [status(404)]

    with pytest.raises(DownloadFailed, match='404'):
        download(geofabrik, tmp_path)
    assert len(geofabrik.asked) == 1


def test_a_server_that_never_answers_fails_the_job_and_names_the_file(geofabrik, tmp_path):
    geofabrik.script = [hang_up]

    with pytest.raises(DownloadFailed, match='x-latest.osm.pbf'):
        download(geofabrik, tmp_path, waits=(1, 2))
    assert len(geofabrik.asked) == 3


def test_a_machine_that_is_not_let_in_gives_up_early(tmp_path):
    # On 2026-12-21 two machines were refused every connection for nineteen
    # minutes while the others downloaded. Only another machine helps there.
    with socket.socket() as closed:
        closed.bind(('127.0.0.1', 0))
        port = closed.getsockname()[1]
    slept = []

    with pytest.raises(DownloadFailed, match='curl exit 7'):
        Downloader(waits=(1, 2, 3, 4, 5, 6), sleep=slept.append)(
            f'http://127.0.0.1:{port}{LATEST}', tmp_path / 'x.osm.pbf')
    assert slept == [1, 2]


def test_a_machine_that_was_let_in_before_waits_the_server_out(monkeypatch, tmp_path):
    # Thirty files into the United States a refusal is the server's trouble,
    # and giving up would throw the thirty away.
    answers = [(0, '200', 'https://x/a')] + [(7, '000', 'https://x/b')] * 5 + [
        (0, '200', 'https://x/b')]
    monkeypatch.setattr(fetch, '_curl', lambda url, path: answers.pop(0))
    slept = []
    download = Downloader(waits=(1, 2, 3, 4, 5, 6), sleep=slept.append)

    download('https://x/a', tmp_path / 'a')
    download('https://x/b', tmp_path / 'b')

    assert slept == [1, 2, 3, 4, 5]
