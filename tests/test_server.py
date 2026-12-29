import base64
import json
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from git_fixture import make_repo

from paper_diff.server import Viewer, parse_args

SAMPLES = [Path(__file__).resolve().parents[1] / "examples" / f"sample_v{i}.pdf" for i in (1, 2)]


@contextmanager
def viewer(*args):
    with (
        tempfile.TemporaryDirectory() as tmp,
        ThreadingHTTPServer(("127.0.0.1", 0), Viewer) as server,
    ):
        server.options = parse_args([*map(str, args), "--cache-dir", tmp])
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def get(url):
    with urlopen(url, timeout=30) as response:
        return json.load(response)


class ServerTests(unittest.TestCase):
    def test_upload(self):
        with viewer() as url:
            with urlopen(url + "/") as page:
                self.assertIn(b"Compare PDFs", page.read())
            info = get(url + "/api/versions")
            self.assertEqual(info["mode"], "upload")
            self.assertEqual(info["versions"], [])
            self.assertTrue(info["demo_available"])
            body = {
                key: base64.b64encode(path.read_bytes()).decode()
                for key, path in zip(("pre_b64", "post_b64"), SAMPLES, strict=True)
            }
            result = get(
                Request(
                    url + "/api/diff-upload",
                    json.dumps(body).encode(),
                    {"Content-Type": "application/json"},
                )
            )
            self.assertEqual(result["counts"]["figure"], 1)
            self.assertEqual(result, get(url + "/api/diff?pre=demo:v1&post=demo:v2"))

    def test_pair(self):
        with viewer(*SAMPLES) as url:
            info = get(url + "/api/versions")
            self.assertEqual(info["mode"], "pair")
            result = get(url + "/api/diff?pre={pre}&post={post}".format(**info))
            self.assertEqual(result["counts"]["modified"], 3)
            with urlopen(url + "/api/page/" + result["post"]["hash"] + "/0.png") as image:
                self.assertEqual(image.headers.get_content_type(), "image/png")
            with self.assertRaises(HTTPError) as error:
                get(url + "/api/diff?pre=../other&post=pair:post")
            self.assertEqual(error.exception.code, 400)

    def test_demo(self):
        with viewer("--demo") as url:
            info = get(url + "/api/versions")
            self.assertEqual(
                (info["mode"], info["pre"], info["post"]), ("pair", "demo:v1", "demo:v2")
            )

    def test_git(self):
        with tempfile.TemporaryDirectory() as tmp, viewer("--repo", make_repo(tmp)) as url:
            info = get(url + "/api/versions")
            self.assertEqual(info["mode"], "git")
            self.assertEqual(info["versions"][0]["rev"], "WORKTREE")
            self.assertEqual(len(info["versions"]), 3)

    def test_local_only(self):
        with viewer() as url:
            for headers in ({"Origin": "https://example.org"}, {"Host": "example.org"}):
                with self.assertRaises(HTTPError) as error:
                    get(Request(url + "/api/versions", headers=headers))
                self.assertEqual(error.exception.code, 403)
