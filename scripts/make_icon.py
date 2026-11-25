"""Generate the Unstuck app icon (assets/unstuck.ico + assets/unstuck.png).

The mark: a bold "U" whose right arm rises into an arrow (Unstuck: getting things moving again),
with a small AI spark, in white on a rounded tile with
the accent → violet gradient. Each size is rendered separately (no blurry downscaling) and packed
into one multi-size Windows .ico with PNG entries (supported since Windows Vista).

    .venv\\Scripts\\python.exe scripts\\make_icon.py
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.ui.styles.theme import PALETTE  # noqa: E402

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def render(size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    inset = 0 if size <= 24 else size * 0.04  # tiny sizes use the full square for legibility
    tile = QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
    gradient = QLinearGradient(tile.topLeft(), tile.bottomRight())
    gradient.setColorAt(0.0, QColor(PALETTE.accent))
    gradient.setColorAt(1.0, QColor(PALETTE.violet))
    path = QPainterPath()
    radius = tile.width() * 0.24
    path.addRoundedRect(tile, radius, radius)
    p.fillPath(path, gradient)
    # subtle top highlight for depth at larger sizes
    if size >= 48:
        shine = QLinearGradient(tile.topLeft(), QPointF(tile.left(), tile.center().y()))
        shine.setColorAt(0.0, QColor(255, 255, 255, 40))
        shine.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(path, shine)
    draw_mark(p, tile, size)
    p.end()
    return image


def draw_mark(p: QPainter, tile: QRectF, size: int) -> None:
    """The Unstuck mark: a bold "U" whose right arm rises into an arrow (getting unstuck, moving
    again), with a small spark for the AI assistant at sizes where it stays legible."""
    w, x0, y0 = tile.width(), tile.left(), tile.top()

    def pt(fx: float, fy: float) -> QPointF:
        return QPointF(x0 + fx * w, y0 + (fy + 0.045) * w)  # +0.045: optically centred in the tile

    white = QColor("#ffffff")
    stroke = w * (0.15 if size <= 24 else 0.13)
    left, right, top, bottom = 0.31, 0.66, 0.34, 0.70
    radius = (right - left) / 2
    path = QPainterPath(pt(left, top))
    path.lineTo(pt(left, bottom - radius))
    path.arcTo(QRectF(pt(left, bottom - 2 * radius), pt(right, bottom)), 180, 180)
    path.lineTo(pt(right, 0.36))
    pen = QPen(white, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.strokePath(path, pen)
    # arrowhead on the right arm
    head = QPainterPath(pt(right, 0.13))
    half = 0.15 if size <= 24 else 0.135
    head.lineTo(pt(right + half, 0.33))
    head.lineTo(pt(right - half, 0.33))
    head.closeSubpath()
    p.setPen(QPen(white, w * 0.03, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(white)
    p.drawPath(head)
    if size >= 32:  # the AI spark: a small four-point star above the left arm
        cx, cy, r = 0.31, 0.19, 0.085
        spark = QPainterPath(pt(cx, cy - r))
        for ax, ay, bx, by in ((0.22, -0.22, r, 0), (0.22, 0.22, 0, r), (-0.22, 0.22, -r, 0),
                               (-0.22, -0.22, 0, -r)):
            spark.quadTo(pt(cx + ax * r, cy + ay * r), pt(cx + bx, cy + by))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawPath(spark)


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def write_ico(path: Path, images: dict[int, bytes]) -> None:
    header = struct.pack("<HHH", 0, 1, len(images))
    entries, blobs = b"", b""
    offset = 6 + 16 * len(images)
    for size, blob in sorted(images.items()):
        dim = 0 if size >= 256 else size  # 0 means 256 in the ICO format
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
        blobs += blob
        offset += len(blob)
    path.write_bytes(header + entries + blobs)


def main() -> None:
    app = QApplication(sys.argv)  # noqa: F841 — painting needs a Qt application
    images = {size: png_bytes(render(size)) for size in SIZES}
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    write_ico(assets / "unstuck.ico", images)
    (assets / "unstuck.png").write_bytes(images[256])
    print(f"wrote {assets / 'unstuck.ico'} ({len(images)} sizes) and {assets / 'unstuck.png'}")


if __name__ == "__main__":
    main()
