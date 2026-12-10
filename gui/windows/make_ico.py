"""Build a multi-resolution Windows .ico from the shared PNG logo.

Mirrors gui/macos/build.sh: both platforms derive their executable icon from
assets/icon.png so the app switcher, taskbar and tray stay consistent.
"""

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageWriter

SIZES = (16, 24, 32, 48, 64, 128, 256)


def _png_bytes(image: QImage, size: int) -> bytes:
    scaled = image.scaled(QSize(size, size), Qt.KeepAspectRatio,
                          Qt.SmoothTransformation)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    writer = QImageWriter(buffer, b"png")
    if not writer.write(scaled):
        raise SystemExit(f"cannot encode {size}px icon: {writer.errorString()}")
    return bytes(data)


def build_ico(source: Path, sizes=SIZES) -> bytes:
    image = QImage(str(source))
    if image.isNull():
        raise SystemExit(f"cannot read icon source: {source}")

    images = [(size, _png_bytes(image, size)) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)

    directory = bytearray()
    payload = bytearray()
    for size, png in images:
        edge = 0 if size >= 256 else size
        directory += struct.pack("<BBBBHHII", edge, edge, 0, 0, 1, 32,
                                 len(png), offset + len(payload))
        payload += png
    return header + bytes(directory) + bytes(payload)


def main(argv) -> int:
    if len(argv) != 3:
        print(f"usage: {argv[0]} <source.png> <output.ico>", file=sys.stderr)
        return 2
    source = Path(argv[1])
    output = Path(argv[2])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(build_ico(source))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
