# paper-diff

Compare two drafts in a local browser. Read the later PDF with changes in the margins, switch to the earlier draft, or put both pages side by side. The viewer compares extracted words in reading order and checks figures separately. Scanned pages need a text layer for word-level changes.

![paper-diff demo viewer](docs/screenshot.png)

## Quickstart

From the repository root with Python 3.10 or newer, run

```sh
pip install -e .
paper-diff --demo --open
```

The demo uses two synthetic papers bundled with the package. Regenerate them with `python examples/build_demo.py`. No TeX installation or frontend build is needed for PDFs.

## Compare drafts

```sh
paper-diff v1.pdf v2.pdf
paper-diff
paper-diff --repo /path/to/repo --paper-dir paper --tex main.tex --open
```

The first PDF is the earlier draft. With no arguments, drop one file in each box and choose **Compare PDFs**. Use **Swap** to reverse the comparison.

Open <http://127.0.0.1:8765/> or add `--open` to launch your browser. Use `--port 9000` to change the port. Stop the server with Ctrl+C.

### Git and LaTeX

Install Git, pdfLaTeX and, for citations, BibTeX. The selectors show commits affecting the paper directory and **WORKTREE** for current files. Builds use separate snapshots and leave the checkout alone. Use `--paper-dir .` for a paper at the repository root. Add `--pdf-dir /path/to/drafts` to include standalone PDFs.

**Redline PDF** needs two source revisions and either `latexdiff-so` or `latexdiff` on your PATH.

## Reading a diff

- **Green** marks additions. **Orange** shows replacements with the old words struck through. **Red** marks deletions.
- Open **Changes** to filter edits or locate changed figures. Click a margin note to read the full edit.
- Press **J** or **N** for the next change, **K** or **P** for the previous one, and **Escape** to close the popover.

## Privacy and security

The server binds to IPv4 loopback (`127.0.0.1`) and checks Host and Origin. Only open trusted PDFs and compile trusted repositories, and avoid running it on untrusted multi-user machines where other local users can reach loopback ports. pdfLaTeX runs with shell escape disabled, but TeX can still read local files.

The temporary cache holds PDFs, renders and source snapshots until normal shutdown. Use `--cache-dir PATH` outside the paper directory to keep them across sessions. Highlights and notes stay in browser storage.

## Development

```sh
pip install -e ".[dev]"
python -m unittest discover -s tests -v
ruff check src examples tests
```

The tests use Git and require no TeX installation.

[MIT license](LICENSE)
