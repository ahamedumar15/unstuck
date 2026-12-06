"""Pixel comparison of two screenshot folders (AC-7).

Usage: python compare.py <baseline_dir> <candidate_dir> [<diff_dir>]
A pixel "differs" when any channel differs by more than TOL (anti-aliasing noise). For each image prints the
count and the bounding box of differing pixels, and writes a diff image (differing pixels in magenta).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402

TOL = 8


def load(path: Path) -> np.ndarray:
    img = QImage(str(path)).convertToFormat(QImage.Format.Format_RGBA8888)
    ptr = img.constBits()
    return np.frombuffer(ptr, np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)[:, : img.width()].copy()


def main() -> int:
    QGuiApplication(sys.argv)
    base, cand = Path(sys.argv[1]), Path(sys.argv[2])
    diff_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    if diff_dir:
        diff_dir.mkdir(parents=True, exist_ok=True)
    worst = 0
    for b in sorted(base.glob("*.png")):
        c = cand / b.name
        if not c.exists():
            print(f"{b.name:24s} MISSING in candidate")
            worst = max(worst, 10**9)
            continue
        a, d = load(b), load(c)
        if a.shape != d.shape:
            print(f"{b.name:24s} SIZE {a.shape[:2]} vs {d.shape[:2]}")
            worst = max(worst, 10**9)
            continue
        mask = (np.abs(a.astype(int) - d.astype(int)) > TOL).any(axis=2)
        n = int(mask.sum())
        worst = max(worst, n)
        box = ""
        if n:
            ys, xs = np.nonzero(mask)
            box = f" box x{xs.min()}-{xs.max()} y{ys.min()}-{ys.max()}"
            if diff_dir:
                out = d.copy()
                out[mask] = (255, 0, 255, 255)
                QImage(out.data, out.shape[1], out.shape[0], out.shape[1] * 4,
                       QImage.Format.Format_RGBA8888).save(str(diff_dir / b.name))
        print(f"{b.name:24s} {n:8d} px differ ({n / mask.size:.4%}){box}")
    return 0 if worst == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
