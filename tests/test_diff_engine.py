import tempfile
import unittest
from pathlib import Path

import pymupdf

from paper_diff.diff_engine import compute_pdf_diff, extract, list_versions, snapshot, text_changes
from git_fixture import make_repo


def tokens(pages):
    with pymupdf.open() as doc:
        for lines in pages:
            page = doc.new_page(width=600, height=800)
            for x, y, text in lines:
                page.insert_text((x, y), text)
        return extract(doc)[1]


class DiffTests(unittest.TestCase):
    def test_worktree_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paper = root / "draft"
            (paper / "figures").mkdir(parents=True)
            (paper / "article.tex").write_text("Example")
            fig = paper / "figures" / "plot.pdf"
            fig.write_bytes(b"first")

            def capture():
                return snapshot(root, "WORKTREE", root / "cache", "draft", "article.tex")

            first = capture()
            self.assertEqual((first / "article.tex").read_text(), "Example")
            for suffix in ("log", "aux", "pdf"):
                (paper / ("article." + suffix)).write_bytes(b"build output")
            self.assertEqual(capture(), first)
            fig.write_bytes(b"second")
            self.assertNotEqual(capture(), first)
            self.assertEqual((first / "figures" / "plot.pdf").read_bytes(), b"first")

    def test_two_columns(self):
        words = tokens(
            [
                [
                    (330, 80, "R1"),
                    (50, 100, "L2"),
                    (330, 101, "R2"),
                    (50, 80, "L1"),
                    (260, 40, "Full width heading"),
                ]
            ]
        )
        self.assertEqual([w for w, _ in words], "Full width heading L1 L2 R1 R2".split())

    def test_reflow(self):
        a = tokens([[(30, 50, "These are the first words."), (30, 70, "The rest follows here.")]])
        b = tokens(
            [
                [(30, 50, "New sentence. These are"), (30, 70, "the first")],
                [(30, 50, "words. The rest follows here.")],
            ]
        )
        changes = list(text_changes(a, b))
        self.assertEqual(
            [(c["type"], c["post_text"]) for c in changes], [("added", "New sentence.")]
        )
        self.assertEqual(len(changes[0]["post"][0]["rects"]), 1)

    def test_hyphenation(self):
        a = tokens([[(30, 50, "The inter-"), (30, 70, "action is speaker-relative.")]])
        b = tokens([[(30, 50, "The interaction is speaker-"), (30, 70, "relative.")]])
        self.assertEqual(list(text_changes(a, b)), [])

    def test_anchor_and_replacement(self):
        a = tokens([[(30, 50, "one missing two three old end")]])
        b = tokens([[(30, 50, "one two three new end")]])
        deleted, modified = text_changes(a, b)
        self.assertEqual(deleted["anchor"]["x"], b[0][1][0][1][2])
        self.assertEqual(deleted["pre_text"], "missing")
        self.assertEqual((modified["pre_text"], modified["post_text"]), ("old", "new"))
        self.assertTrue(modified["pre"] and modified["post"])

    def test_moved_vector_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [Path(tmp) / f"{i}.pdf" for i in range(3)]
            for i, path in enumerate(paths):
                with pymupdf.open() as doc:
                    p = doc.new_page()
                    x = 70 + i * 80
                    p.draw_rect((x, 60, x + 150, 170), fill=(1, 0, 0) if i < 2 else (0, 0, 1))
                    p.insert_text((x, 185), "Fig. 1. Sample")
                    doc.save(path)
            a, b, c = paths
            self.assertFalse(compute_pdf_diff(a, b, tmp)["changes"])
            result = compute_pdf_diff(b, c, tmp)
            self.assertEqual(result["counts"]["figure"], 1)
            self.assertEqual(compute_pdf_diff(b, c, tmp), result)

    def test_git_history_and_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(tmp)
            current, latest, first = list_versions(repo)
            self.assertEqual(current["rev"], "WORKTREE")
            self.assertEqual([latest["subject"], first["subject"]], ["Second", "First"])
            for version in (first, latest):
                folder = snapshot(repo, version["rev"], tmp, "paper", "main.tex")
                self.assertEqual((folder / "main.tex").read_text(), version["subject"])
            self.assertEqual((repo / "paper/main.tex").read_text(), "Second")

    def test_demo(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        with tempfile.TemporaryDirectory() as tmp:
            result = compute_pdf_diff(examples / "sample_v1.pdf", examples / "sample_v2.pdf", tmp)
        for side in ("pre", "post"):
            self.assertEqual(len(result[side]["pages"]), 2)
        self.assertEqual(result["counts"], dict(added=2, modified=3, deleted=1, figure=1))
        changes = result["changes"]
        self.assertEqual(
            [(c["pre_text"], c["post_text"]) for c in changes if c["type"] == "modified"],
            [("24%", "31%"), ("mean", "median"), ("80", "120")],
        )
        figure = next(c for c in changes if c["type"] == "figure")
        self.assertEqual(figure["post_text"], "Fig. 1")
        self.assertTrue(figure["pre"] and figure["post"])


if __name__ == "__main__":
    unittest.main()
