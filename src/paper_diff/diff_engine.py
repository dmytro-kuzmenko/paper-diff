"""Read-only Git snapshots, isolated LaTeX builds and page-aware PDF comparisons."""

import difflib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops

ENGINE_VERSION = "3"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(args, cwd, env=None):
    proc = subprocess.run(
        args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=180
    )
    if proc.returncode:
        log = (proc.stdout + proc.stderr).decode("utf8", "replace")
        errors = re.findall(r"^!.*(?:\n.*){0,4}", log, re.M)
        raise RuntimeError(f"{args[0]} failed in {cwd}\n" + ("\n".join(errors[:4]) or log[-1800:]))
    return proc.stdout


def git(repo, *args):
    return run(["git", "--no-optional-locks", "--literal-pathspecs", *args], repo)


def list_versions(repo_path, paper_dir="paper"):
    versions = [
        dict(
            rev="WORKTREE", short_rev="WORKTREE", date="", subject="Current files on disk", tags=[]
        )
    ]
    lines = (
        git(repo_path, "log", "--format=%H%x09%h%x09%cs%x09%D%x09%s", "--", paper_dir)
        .decode()
        .splitlines()
    )
    for line in lines:
        rev, short, date, refs, subject = line.split("\t", 4)
        versions.append(
            dict(
                rev=rev,
                short_rev=short,
                date=date,
                subject=subject,
                tags=re.findall(r"tag: ([^,]+)", refs),
            )
        )
    return versions


def snapshot(repo, rev, cache, paper, tex):
    repo = Path(repo).resolve()
    src = (repo / paper).resolve()
    paper = src.relative_to(repo).as_posix()
    if (
        Path(cache).resolve().is_relative_to(src)
        or Path(tex).anchor
        or ".." in Path(tex).parts
        or tex.startswith("-")
        or Path(tex).suffix.lower() != ".tex"
    ):
        raise ValueError("Use a relative TeX path and a cache outside the paper directory.")
    files = []
    if rev == "WORKTREE":
        h = hashlib.sha256()
        has_bib = any(f.suffix.lower() == ".bib" and f.is_file() for f in src.rglob("*.bib"))
        skip_suffixes = set(".aux .log .blg .out .toc .fls .fdb_latexmk .lof .lot".split())
        if has_bib:
            skip_suffixes.add(".bbl")
        for f in sorted(src.rglob("*")):
            rel = f.relative_to(src)
            if (
                ".git" in rel.parts
                or f.is_symlink()
                or not f.is_file()
                or not f.resolve().is_relative_to(src)
                or f.suffix.lower() in skip_suffixes
                or f.name.endswith(".synctex.gz")
                or rel == Path(tex).with_suffix(".pdf")
                or (f.suffix.lower() == ".pdf" and f.with_suffix(".tex").is_file())
            ):
                continue
            data = f.read_bytes()
            files.append((rel, data))
            h.update(json.dumps([rel.as_posix(), digest(data)]).encode())
        tree = h.hexdigest()
    else:
        commit = (
            git(repo, "rev-parse", "--verify", "--end-of-options", rev + "^{commit}")
            .decode()
            .strip()
        )
        tree = git(repo, "rev-parse", f"{commit}:{'' if paper == '.' else paper}").decode().strip()
    key = digest((tree + ":" + tex).encode())[:20]
    folder = Path(cache).resolve() / "sources" / key
    if not folder.exists():
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
            root = Path(tmp) / "src"
            root.mkdir()
            if rev == "WORKTREE":
                for rel, data in files:
                    (root / rel).parent.mkdir(parents=True, exist_ok=True)
                    (root / rel).write_bytes(data)
            else:
                raw = git(repo, "archive", "--format=tar", commit, "--", paper)
                with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                    for member in archive:
                        if not member.isfile():
                            continue
                        target = (root / member.name).resolve()
                        target.relative_to(root.resolve())
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(archive.extractfile(member).read())
            (root if rev == "WORKTREE" else root / paper).rename(folder)
    return folder


def compile_tex(folder, tex):
    path = folder / tex
    if not path.is_file():
        raise ValueError(f"Missing TeX source: {tex}")
    cmd = ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", tex]
    run(cmd, folder)
    stem = path.stem
    aux_bytes = (folder / (stem + ".aux")).read_bytes()
    if b"\\bibdata" in aux_bytes:
        run(["bibtex", stem], folder)
    run(cmd, folder)
    log = run(cmd, folder).decode("utf8", "replace")
    pdf = folder / (stem + ".pdf")
    with pymupdf.open(pdf) as doc:
        return dict(
            pages=len(doc),
            log_summary="\n".join(
                line for line in log.splitlines() if "Warning:" in line or "Output written" in line
            ),
        )


def compile_version(repo_path, rev, cache_dir, paper_dir="paper", main_tex="main.tex"):
    src = snapshot(repo_path, rev, cache_dir, paper_dir, main_tex)
    folder = src.parents[1] / "build" / src.name
    pdf = folder / (Path(main_tex).stem + ".pdf")
    meta = folder / "compile.json"
    if not (pdf.exists() and meta.exists()):
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            build = Path(tmp)
            shutil.copytree(src, build, dirs_exist_ok=True)
            summary = compile_tex(build, main_tex)
            (build / pdf.name).replace(pdf)
            meta.write_text(json.dumps(summary))
    return pdf, json.loads(meta.read_text())


def build_latexdiff_pdf(
    repo_path, pre_rev, post_rev, cache_dir, paper_dir="paper", main_tex="main.tex"
):
    a, b = [snapshot(repo_path, rev, cache_dir, paper_dir, main_tex) for rev in (pre_rev, post_rev)]
    folder = b.parents[1] / "redlines" / (a.name + "-" + b.name)
    pdf = folder / "redline.pdf"
    meta = folder / "redline.json"
    if pdf.exists() and meta.exists():
        return pdf
    folder.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    if os.name == "nt" and not shutil.which("perl") and shutil.which("git"):
        env["PATH"] += os.pathsep + str(Path(shutil.which("git")).parents[1] / "usr/bin")
    exe = shutil.which("latexdiff-so") or "latexdiff"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        pre_dir = work / "pre"
        post_dir = work / "post"
        shutil.copytree(a, pre_dir)
        shutil.copytree(b, post_dir)
        raw = run(
            [
                exe,
                "--flatten",
                "--encoding=utf8",
                "--graphics-markup=none",
                str(pre_dir / main_tex),
                str(post_dir / main_tex),
            ],
            work,
            env,
        )
        style = rb"""
\definecolor{diffgreen}{rgb}{0.04,0.48,0.20}
\definecolor{diffred}{rgb}{0.73,0.09,0.09}
\renewcommand{\DIFadd}[1]{{\protect\color{diffgreen}#1}}
\renewcommand{\DIFdel}[1]{{\protect\color{diffred}\sout{#1}}}
"""
        redline_name = "paper_diff_redline.tex"
        (post_dir / redline_name).write_bytes(
            raw.replace(rb"\begin{document}", style + rb"\begin{document}", 1)
        )
        summary = compile_tex(post_dir, redline_name)
        (post_dir / Path(redline_name).with_suffix(".pdf")).replace(pdf)
        meta.write_text(json.dumps(summary), encoding="utf8")
    return pdf


def normalized(rect, page):
    box = pymupdf.Rect(rect) * page.rotation_matrix
    return [
        round(max(0, min(1, v / dim)), 6)
        for v, dim in zip(box, (page.rect.width, page.rect.height) * 2, strict=True)
    ]


def figure_regions(page):
    bounds = page.rect * page.derotation_matrix
    regions = []
    for rect in list(page.cluster_drawings(x_tolerance=6, y_tolerance=6)) + [
        pymupdf.Rect(i["bbox"]) for i in page.get_image_info()
    ]:
        rect = rect & bounds
        if rect.width < 24 or rect.height < 20:
            continue
        for other in regions[:]:
            if rect.intersects(other):
                rect |= other
                regions.remove(other)
        regions.append(rect)
    captions = []
    for block in page.get_text("blocks"):
        match = re.match(r"\s*Fig(?:ure)?\.?\s*(\d+)\b", block[4], re.I)
        if match:
            captions.append((block[0], block[1], "Fig. " + match[1]))
    for r in sorted(regions, key=lambda r: (r.y0, r.x0)):
        label = next(
            (name for x, y, name in captions if -2 <= y - r.y1 <= 36 and r.x0 - 100 <= x < r.x1), ""
        )
        yield r, label


def ordered_lines(page, regions):
    """Split at spanning lines, then read each band down the left and right."""
    mid = (page.rect * page.derotation_matrix).width / 2
    groups = defaultdict(list)
    for w in page.get_text("words"):
        groups[w[5:7]].append(w)
    lines = []
    graphics = []
    for words in groups.values():
        words.sort(key=lambda w: w[0])
        x, y = words[0][:2]
        if any(pymupdf.Point(x + 1, (y + words[0][3]) / 2) in r for r, _ in regions):
            graphics.append(words)
        else:
            lines.append((y, x, max(w[2] for w in words), words))
    lines.sort(key=lambda row: row[:2])
    left = sum(end < mid for _, _, end, _ in lines)
    right = sum(x > mid for _, x, _, _ in lines)
    two = min(left, right) > 0 and left + right >= len(lines) * 0.45
    pending = []
    for _, x, end, words in lines:
        if two and x < mid - 3 and end > mid + 3:
            yield from pending
            pending.clear()
        if two and x >= mid:
            pending.append(words)
        else:
            yield words
    yield from pending
    yield from graphics


def floating_blocks(page):
    """Keep independently flowing material out of the body sequence."""
    blocks = page.get_text("blocks")
    width = (page.rect * page.derotation_matrix).width
    labels = {}
    tables = []
    for x, y, u, _v, text, num, *_ in blocks:
        caption = re.match(r"^Fig(?:ure)?\.?\s*(\d+)\.", text, re.I)
        if caption:
            labels[num] = "caption" + caption[1]
        elif y > 0.8 * page.cropbox.height and re.match(r"^\d+[A-Z][a-z]", text):
            labels[num] = "footnotes"
        elif table := re.match(r"^TABLE\s+([IVXLCDM]+|\d+)\b", text):
            tables.append(((x + u) / 2, y, "table" + table[1]))
    if tables:
        rules = [
            d["rect"]
            for d in page.get_drawings()
            if d["rect"].width > width * 0.2 and d["rect"].height < 2
        ]
        for center, top, label in tables:
            stop = min(
                (y for cx, y, _ in tables if abs(cx - center) < width * 0.2 and y > top),
                default=page.cropbox.height,
            )
            lines = [r.y1 for r in rules if r.x0 < center < r.x1 and top < r.y1 < stop]
            if len(lines) >= 2:
                for x, y, u, _v, _, num, *_ in blocks:
                    if top - 1 <= y < max(lines) and abs((x + u) / 2 - center) < width * 0.21:
                        labels[num] = label
    return labels


def extract(doc, streams=None):
    pages, tokens, figures = [], [], []
    for p in doc:
        regions = list(figure_regions(p))
        floats = floating_blocks(p) if streams is not None else {}
        figures.extend(dict(page=p.number, box=normalized(r, p), label=name) for r, name in regions)
        spans = []
        pages.append(dict(width=p.rect.width, height=p.rect.height, words=spans))
        for line in ordered_lines(p, regions):
            label = floats.get(line[0][5])
            seq = streams[label] if label else tokens
            for i, word in enumerate(line):
                x, y, x1, y1 = box = normalized(word[:4], p)
                t = word[4]
                spans.append(dict(t=t, x=x, y=y, w=round(x1 - x, 6), h=round(y1 - y, 6)))
                if any(
                    pymupdf.Point(word[0] + 1, (word[1] + word[3]) / 2) in r for r, _ in regions
                ):
                    continue
                part = (p.number, box)
                if i == 0 and seq and seq[-1][0].endswith(("-", "‐", "\xad")) and t[0].isalpha():
                    prev, boxes = seq.pop()
                    seq.append((prev[:-1] + t, boxes + [part]))
                else:
                    seq.append((t, [part]))
    return pages, tokens, figures


def merge(tokens):
    result = []
    for _, parts in tokens:
        for page, box in parts:
            if not result or page != result[-1]["page"]:
                result.append(dict(page=page, rects=[]))
            lines = result[-1]["rects"]
            if lines:
                a, b, c, d = lines[-1]
                x, y, u, v = box
                if -0.003 <= x - c < 0.016 and abs(y + v - b - d) < 0.75 * max(d - b, v - y):
                    lines[-1] = [a, min(b, y), max(c, u), max(d, v)]
                    continue
            lines.append(box)
    return result


def text_changes(before, after):
    def keys(seq):
        for text, _ in seq:
            key = unicodedata.normalize("NFKC", text).replace("\xad", "")
            yield re.sub(r"(?<=\w)[‐-](?=\w)", "", key)

    matcher = difflib.SequenceMatcher(None, list(keys(before)), list(keys(after)), autojunk=False)
    for op, i, j, k, end in matcher.get_opcodes():
        if op == "equal":
            continue
        a, b = before[i:j], after[k:end]
        change = dict(
            type={"insert": "added", "replace": "modified", "delete": "deleted"}[op],
            pre=merge(a),
            post=merge(b),
            pre_text=" ".join(t for t, _ in a),
            post_text=" ".join(t for t, _ in b),
        )
        if op == "delete":
            if k:
                page, box = after[k - 1][1][-1]
                x, y = box[2], box[1]
            elif after:
                page, box = after[0][1][0]
                x, y = box[:2]
            else:
                page, x, y = 0, 0.05, 0.05
            change["anchor"] = dict(page=page, x=x, y=y)
        yield change


MAX_PAGES = 200
MAX_PAGE_PIXELS = 40_000_000


def render(path_or_bytes, cache, dpi):
    raw = path_or_bytes if isinstance(path_or_bytes, bytes) else Path(path_or_bytes).read_bytes()
    key = digest(raw if dpi == 170 else str(dpi).encode() + raw)[:16]
    folder = cache / "renders" / key
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "source.pdf"
    with pymupdf.open(stream=raw, filetype="pdf") as doc:
        if not doc.is_pdf or doc.needs_pass or not len(doc):
            raise ValueError("Please choose a valid, unlocked PDF with at least one page.")
        if len(doc) > MAX_PAGES:
            raise ValueError(f"PDF exceeds the {MAX_PAGES}-page rendering limit.")
        scale = dpi / 72.0
        for page in doc:
            pixels = (page.rect.width * scale) * (page.rect.height * scale)
            if pixels > MAX_PAGE_PIXELS:
                raise ValueError("PDF page dimensions exceed the rendering memory limit.")
        if not file.exists():
            file.write_bytes(raw)
        for page in doc:
            png = folder / f"page_{page.number}.png"
            if not png.exists():
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                temp = png.with_suffix(".tmp")
                temp.write_bytes(pix.tobytes("png"))
                temp.replace(png)
        streams = defaultdict(list)
        pages, streams["body"], figures = extract(doc, streams)
    return dict(hash=key, pages=pages), streams, figures


def figure_changes(cache, pre, post, old, new):
    def crop(side, fig):
        # Translate before rasterization so moves don't introduce pixel offsets.
        with pymupdf.open(cache / "renders" / side["hash"] / "source.pdf") as doc:
            page = doc[fig["page"]]
            dims = (page.rect.width, page.rect.height) * 2
            r = pymupdf.Rect(*(v * d for v, d in zip(fig["box"], dims, strict=True)))
            sx, sy = 960 / r.width, 480 / r.height
            matrix = pymupdf.Matrix(sx, 0, 0, sy, -r.x0 * sx, -r.y0 * sy)
            pix = page.get_pixmap(matrix=matrix, clip=r)
            region = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            return region.crop((-pix.x, -pix.y, 960 - pix.x, 480 - pix.y)).resize(
                (480, 240), Image.Resampling.LANCZOS
            )

    remaining = list(old)
    for n, b in enumerate(new):
        a = next((f for f in remaining if b["label"] and f["label"] == b["label"]), None)
        if not a:
            a = next((f for f in remaining if not (b["label"] and f["label"])), None)
        if a:
            remaining.remove(a)
            diff = ImageChops.difference(crop(pre, a), crop(post, b)).convert("L")
            if sum(diff.histogram()[32:]) < 480:
                continue
        yield figure_item(a, b, n)
    for n, a in enumerate(remaining):
        yield figure_item(a, None, n)


def figure_item(a, b, n):
    def location(fig):
        return [dict(page=fig["page"], rects=[fig["box"]])] if fig else []

    name = (b or a)["label"] or f"Graphic {n + 1}"
    return dict(
        type="figure",
        pre=location(a),
        post=location(b),
        pre_text=name if a else "",
        post_text=name if b else "",
    )


def compute_pdf_diff(pre_pdf_path, post_pdf_path, cache_dir, dpi=170):
    cache = Path(cache_dir)
    raws = [Path(p).read_bytes() for p in (pre_pdf_path, post_pdf_path)]
    hashes = [digest(raw) for raw in raws]
    target = cache / "diffs" / f"{hashes[0]}-{hashes[1]}-{ENGINE_VERSION}-{dpi}.json"
    if target.exists():
        data = json.loads(target.read_bytes())
        if all(
            (cache / "renders" / side["hash"] / name).exists()
            for side in (data["pre"], data["post"])
            for name in ["source.pdf"] + [f"page_{i}.png" for i in range(len(side["pages"]))]
        ):
            return data
    pre, a, fa = render(raws[0], cache, dpi)
    post, b, fb = render(raws[1], cache, dpi)
    changes = [
        change for key in sorted(a.keys() | b.keys()) for change in text_changes(a[key], b[key])
    ]
    changes.extend(figure_changes(cache, pre, post, fa, fb))
    for i, change in enumerate(changes):
        change["id"] = i + 1
    counts = Counter(c["type"] for c in changes)
    data = dict(
        pre=pre,
        post=post,
        changes=changes,
        counts={t: counts[t] for t in ("added", "modified", "deleted", "figure")},
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf8")
    temp.replace(target)
    return data
