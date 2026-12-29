"""Local-only HTTP interface to paper-diff."""

import argparse
import base64
import json
import re
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .diff_engine import build_latexdiff_pdf, compile_version, compute_pdf_diff, list_versions

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"
if not EXAMPLES.is_dir() and ROOT.parent.name == "src":
    EXAMPLES = ROOT.parents[1] / "examples"
DEMO = {f"demo:v{i}": EXAMPLES / f"sample_v{i}.pdf" for i in (1, 2)}


def pdf_files(opts):
    files = {}
    if opts.pdfs:
        files.update(zip(("pair:pre", "pair:post"), opts.pdfs, strict=True))
    elif opts.pdf_dir:

        def natural_key(path):
            return [
                int(part) if part.isdigit() else part.casefold()
                for part in re.split(r"(\d+)", path.name)
            ]

        for path in sorted(opts.pdf_dir.iterdir(), key=natural_key, reverse=True):
            if path.suffix.lower() == ".pdf" and path.is_file() and not path.is_symlink():
                files["pdf:" + path.name] = path
    if all(path.is_file() for path in DEMO.values()):
        files.update(DEMO)
    return files


def version_info(opts):
    files = pdf_files(opts)
    versions = [
        dict(rev=rev, subject=file.name, short_rev="PDF", date="", tags=[])
        for rev, file in files.items()
        if not rev.startswith("demo:") or opts.demo
    ]
    pre = post = None
    if opts.repo:
        mode = "git"
        history = list_versions(opts.repo, opts.paper_dir)
        pdfs = versions
        versions = pdfs + history
        pre = history[min(2, len(history) - 1)]["rev"]
        post = history[1 if len(history) > 2 else 0]["rev"]
        if pdfs:
            pre = pdfs[1]["rev"] if len(pdfs) > 1 else post
            post = pdfs[0]["rev"]
    elif opts.pdfs or opts.demo:
        mode = "pair"
        pre, post = (v["rev"] for v in versions)
    else:
        mode = "upload"
    return dict(
        mode=mode,
        demo_available=DEMO.keys() <= files.keys(),
        versions=versions,
        pre=pre,
        post=post,
        repo=str(opts.repo) if opts.repo else None,
        paper_dir=opts.paper_dir,
        tex=opts.tex,
    )


# PyMuPDF cannot safely be called from multiple threads at once.
engine_lock = threading.Lock()
upload_sem = threading.BoundedSemaphore(2)
STATIC_MIMES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".png": "image/png",
    ".pdf": "application/pdf",
}


class Viewer(BaseHTTPRequestHandler):
    timeout = 30

    def send(self, data, mime="application/json; charset=utf-8", status=200):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if mime == "application/pdf":
            self.send_header("Content-Disposition", "inline")
        self.end_headers()
        self.wfile.write(data)

    def serve(self, path):
        if path.is_file():
            mime = STATIC_MIMES.get(path.suffix.lower(), "application/octet-stream")
            return self.send(path.read_bytes(), mime)
        self.send({"error": "File not found"}, status=404)

    def dispatch(self):
        opts = self.server.options
        cache = opts.cache_dir
        host = self.headers.get("Host", "")
        port = self.server.server_port
        suffix = "" if port == 80 else f":{port}"
        if host not in {"localhost" + suffix, "127.0.0.1" + suffix} or (
            self.headers.get("Origin") not in (None, "http://" + host)
        ):
            return self.send({"error": "Local requests only"}, status=403)
        url = urlsplit(self.path)
        path = url.path
        if self.command == "POST":
            if path != "/api/diff-upload" or self.headers.get_content_type() != "application/json":
                raise ValueError("Expected JSON at /api/diff-upload")
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 512 * 1024**2:
                raise ValueError("Upload must be within 512 MiB including base64 encoding.")
            with upload_sem:
                payload = json.loads(self.rfile.read(size))
                with tempfile.TemporaryDirectory(dir=cache) as tmp:
                    files = []
                    for key in ("pre", "post"):
                        file = Path(tmp) / (key + ".pdf")
                        file.write_bytes(base64.b64decode(payload[key + "_b64"], validate=True))
                        files.append(file)
                    with engine_lock:
                        result = compute_pdf_diff(*files, cache)
                    return self.send(result)
        if path in ("/", "/style.css", "/app.js", "/index.html"):
            return self.serve(ROOT / "web" / (path[1:] or "index.html"))
        match = re.fullmatch(r"/api/page/([a-f0-9]{16})/(\d+)\.png", path)
        if match:
            return self.serve(cache / "renders" / match[1] / f"page_{match[2]}.png")
        match = re.fullmatch(r"/api/pdf/([a-f0-9]{16})\.pdf", path)
        if match:
            return self.serve(cache / "renders" / match[1] / "source.pdf")
        if path == "/api/versions":
            return self.send(version_info(opts))
        if path in ("/api/diff", "/api/latexdiff"):
            query = parse_qs(url.query)
            revs = [query.get(k, [""])[0] for k in ("pre", "post")]
            files = pdf_files(opts)
            git_revs = set(revs) - files.keys()
            if git_revs and (
                not opts.repo
                or not git_revs.issubset(v["rev"] for v in list_versions(opts.repo, opts.paper_dir))
            ):
                raise ValueError("Choose two listed versions.")
            with engine_lock:
                if path.endswith("latexdiff"):
                    if any(r in files for r in revs):
                        raise ValueError("Redline PDF requires two Git/LaTeX versions.")
                    file = build_latexdiff_pdf(opts.repo, *revs, cache, opts.paper_dir, opts.tex)
                    result = file.read_bytes()
                else:
                    paths = [
                        files[r]
                        if r in files
                        else compile_version(opts.repo, r, cache, opts.paper_dir, opts.tex)[0]
                        for r in revs
                    ]
                    result = compute_pdf_diff(*paths, cache)
            return (
                self.send(result, "application/pdf")
                if isinstance(result, bytes)
                else self.send(result)
            )
        self.send({"error": "Not found"}, status=404)

    def do_GET(self):
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as exc:
            self.send({"error": str(exc)}, status=400)

    do_POST = do_GET


def parse_args(argv=None):
    parser = argparse.ArgumentParser(prog="paper-diff", description=__doc__)
    parser.add_argument(
        "pdfs",
        nargs="*",
        type=Path,
        metavar="PDF",
        help="earlier and later PDFs (omit both for uploads)",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--demo", action="store_true", help="compare the two example papers")
    group.add_argument("--repo", type=Path, help="Git repository containing LaTeX sources")
    parser.add_argument(
        "--paper-dir", default="paper", help="source directory relative to repo (paper)"
    )
    parser.add_argument(
        "--tex", default="main.tex", help="entry file relative to paper directory (main.tex)"
    )
    parser.add_argument("--pdf-dir", type=Path, help="also list PDFs in this directory with --repo")
    parser.add_argument(
        "--cache-dir", type=Path, help="retain builds and PDFs here between sessions"
    )
    parser.add_argument(
        "--port", type=int, default=8765, help="loopback port (8765, or 0 for automatic)"
    )
    parser.add_argument("--open", action="store_true", help="open the default browser")
    opts = parser.parse_args(argv)
    if opts.pdfs and (len(opts.pdfs) != 2 or opts.repo or opts.demo):
        parser.error("provide exactly two PDFs without --demo or --repo")
    if any(not p.is_file() for p in opts.pdfs):
        parser.error("both PDF files must exist")
    if opts.demo and not all(p.is_file() for p in DEMO.values()):
        parser.error("missing demo files, run python examples/build_demo.py")
    if opts.pdf_dir and (not opts.repo or not opts.pdf_dir.is_dir()):
        parser.error("--pdf-dir requires --repo and an existing directory")
    if opts.repo:
        opts.repo = opts.repo.resolve()
        if (
            not opts.repo.is_dir()
            or Path(opts.paper_dir).anchor
            or not (opts.repo / opts.paper_dir).resolve().is_relative_to(opts.repo)
        ):
            parser.error("choose a repository and a relative paper directory within it")
        tex = Path(opts.tex)
        if (
            tex.anchor
            or ".." in tex.parts
            or opts.tex.startswith("-")
            or tex.suffix.lower() != ".tex"
        ):
            parser.error("choose a relative .tex file within the paper directory")
    if not 0 <= opts.port <= 65535:
        parser.error("port must be between 0 and 65535")
    return opts


def main(argv=None):
    opts = parse_args(argv)
    with (
        tempfile.TemporaryDirectory(prefix="paper-diff-") as tmp,
        ThreadingHTTPServer(("127.0.0.1", opts.port), Viewer) as server,
    ):
        opts.cache_dir = opts.cache_dir or Path(tmp)
        opts.cache_dir.mkdir(parents=True, exist_ok=True)
        server.options = opts
        url = f"http://127.0.0.1:{server.server_port}/"
        print("paper-diff running at", url, flush=True)
        if opts.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
