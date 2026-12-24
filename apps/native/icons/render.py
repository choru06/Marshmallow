"""Render hicolor fallbacks from the hand-drawn vectors with the app's QtSvg."""
from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

DIRECTORY = Path(__file__).resolve().parent


def raster(svg, edge):
    image = QImage(edge, edge, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(str(svg))
    if not renderer.isValid():
        raise ValueError(f"Invalid icon vector: {svg}")
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    return image


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    for svg in sorted(DIRECTORY.glob("*.svg")):
        image = raster(svg, QSvgRenderer(str(svg)).defaultSize().width())
        if not image.save(str(svg.with_suffix(".png"))):
            raise OSError(f"Cannot write PNG for {svg}")
