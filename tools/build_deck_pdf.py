#!/usr/bin/env python3
"""Build a landscape PDF companion from the verified slide PNG previews."""

from __future__ import annotations

import argparse
from pathlib import Path

from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("render_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    slides = sorted(args.render_dir.glob("slide-*.png"))
    if len(slides) != 12:
        raise SystemExit(f"Expected 12 rendered slides, found {len(slides)}")
    args.output.parent.mkdir(parents=True, exist_ok=True)

    page_width = 13.333333 * 72
    page_height = 7.5 * 72
    document = canvas.Canvas(
        str(args.output),
        pagesize=(page_width, page_height),
        pageCompression=1,
    )
    document.setTitle("Go2 导航载荷的边缘 AIOS 资源管控层汇报稿")
    document.setAuthor("参赛队伍")
    for slide in slides:
        image = ImageReader(str(slide))
        width, height = image.getSize()
        scale = min(page_width / width, page_height / height)
        draw_width = width * scale
        draw_height = height * scale
        x = (page_width - draw_width) / 2
        y = (page_height - draw_height) / 2
        document.drawImage(image, x, y, width=draw_width, height=draw_height)
        document.showPage()
    document.save()
    print(f"Wrote {args.output} with {len(slides)} pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
