"""Draw images/preview-sample.png from the extension's real rows against the local fake API.

This is a drawing in the style of the Ulauncher window, not a screen capture,
and every business in it is sample data. The image says so.

    python tools/render_preview.py
"""
import os
import shutil
import sys
import tempfile
import threading
from http.server import HTTPServer

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import grades_reviews  # noqa: E402
import test_extension as t  # noqa: E402

FONT_DIRS = [r"C:\Windows\Fonts", "/usr/share/fonts/truetype/dejavu", "/Library/Fonts"]


def font(names, size):
    for folder in FONT_DIRS:
        for name in names:
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def sample_rows():
    t.STATS.update({t.A: {"total": 1234, "average_rating": 4.66}, t.B: {"total": 386, "average_rating": 4.81}})
    t.UNANSWERED.update({t.A: 3, t.B: 1})
    server = HTTPServer(("127.0.0.1", 0), t.Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cache = tempfile.mkdtemp()
    os.environ["GRADES_API_BASE"] = "http://127.0.0.1:%d/api/v1" % server.server_address[1]
    os.environ["GRADES_CACHE_DIR"] = cache
    t.Fake.scenario = "ok"
    try:
        return grades_reviews.query("", {"api_key": t.KEY})
    finally:
        server.shutdown()
        shutil.rmtree(cache, ignore_errors=True)


def draw(rows, out):
    scale = 2
    width, pad = 760 * scale, 24 * scale
    row_h, input_h = 64 * scale, 64 * scale
    height = pad * 2 + input_h + 16 * scale + row_h * len(rows) + 40 * scale
    img = Image.new("RGB", (width + pad * 2, height + pad * 2), "white")
    d = ImageDraw.Draw(img)
    regular = font(["segoeui.ttf", "DejaVuSans.ttf", "Arial.ttf"], 15 * scale)
    small = font(["segoeui.ttf", "DejaVuSans.ttf", "Arial.ttf"], 12 * scale)
    big = font(["segoeui.ttf", "DejaVuSans.ttf", "Arial.ttf"], 24 * scale)
    symbols = font(["seguisym.ttf", "DejaVuSans.ttf"], 12 * scale)
    x0, y0 = pad, pad
    d.rounded_rectangle([x0, y0, x0 + width, y0 + height], radius=10 * scale, fill="#2b2d31")
    d.rounded_rectangle([x0 + pad, y0 + pad, x0 + width - pad, y0 + pad + input_h],
                        radius=6 * scale, fill="#1f2023")
    d.text((x0 + pad * 1.6, y0 + pad + 16 * scale), "gr ", font=big, fill="#e8e8ea")
    icon = Image.open(os.path.join(ROOT, "images", "icon.png")).convert("RGBA").resize((40 * scale, 40 * scale))
    y = y0 + pad + input_h + 16 * scale
    for i, r in enumerate(rows):
        if i == 0:
            d.rounded_rectangle([x0 + pad / 2, y, x0 + width - pad / 2, y + row_h], radius=6 * scale, fill="#3d4047")
        img.paste(icon, (int(x0 + pad), int(y + 12 * scale)), icon)
        tx = x0 + pad + 56 * scale
        d.text((tx, y + 10 * scale), r["name"], font=regular, fill="#ffffff")
        desc = r["description"]
        if desc.startswith("\u2605"):
            d.text((tx, y + 36 * scale), "\u2605", font=symbols, fill="#f5b301")
            d.text((tx + 16 * scale, y + 36 * scale), desc[1:].strip(), font=small, fill="#b5b8bf")
        else:
            d.text((tx, y + 36 * scale), desc, font=small, fill="#b5b8bf")
        y += row_h
    d.text((x0 + pad, y + 12 * scale),
           "Sample drawing with sample businesses, made from the extension's real output. Not a screen capture.",
           font=small, fill="#8a8d94")
    img.save(out, optimize=True)


if __name__ == "__main__":
    target = os.path.join(ROOT, "images", "preview-sample.png")
    draw(sample_rows(), target)
    print(target)
