"""Create two local revisions without touching the enclosing checkout."""

import subprocess
from pathlib import Path


def make_repo(tmp):
    repo = Path(tmp) / "repo"
    paper = repo / "paper"
    paper.mkdir(parents=True)

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

    git("init", "-q")
    git("config", "user.name", "Test Author")
    git("config", "user.email", "test@example.org")
    parents = []
    for version in ("First", "Second"):
        (paper / "main.tex").write_text(version)
        git("add", "paper/main.tex")
        revision = git("commit-tree", git("write-tree"), *parents, "-m", version)
        git("update-ref", "HEAD", revision)
        parents = ["-p", revision]
    return repo
