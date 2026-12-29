"""Compare paper drafts locally."""

from .diff_engine import (
    build_latexdiff_pdf,
    compile_version,
    compute_pdf_diff,
    list_versions,
    snapshot,
)

__version__ = "0.1.0"
__all__ = [
    "build_latexdiff_pdf",
    "compile_version",
    "compute_pdf_diff",
    "list_versions",
    "snapshot",
]
