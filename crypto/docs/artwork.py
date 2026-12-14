"""Build the original Keyframe application icon and README banner."""

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
INK = (126, 240, 252)
MINT = (167, 241, 191)
LAV = (150, 155, 255)
WHITE = (235, 241, 255)
MUTED = (154, 170, 198)
MENLO = "/System/Library/Fonts/Menlo.ttc"
SANS = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"


def mark(draw, x, y, size):
    def pt(a, b):
        return (x + a * size, y + b * size)

    def path(points, color, width=0.052):
        draw.line(
            [pt(*p) for p in points],
            fill=color,
            width=round(size * width),
            joint="curve",
        )

    path([(0.29, 0.16), (0.15, 0.16), (0.15, 0.84), (0.29, 0.84)], LAV, 0.035)
    path([(0.71, 0.16), (0.85, 0.16), (0.85, 0.84), (0.71, 0.84)], LAV, 0.035)
    path([(0.34, 0.72), (0.34, 0.28)], WHITE, 0.065)
    path([(0.64, 0.25), (0.39, 0.49), (0.68, 0.74)], INK, 0.076)
    for a, b, c in [(0.64, 0.25, INK), (0.68, 0.74, MINT), (0.39, 0.49, WHITE)]:
        draw.ellipse([pt(a - 0.043, b - 0.043), pt(a + 0.043, b + 0.043)], fill=c)


icon = Image.new("RGBA", (1024, 1024))
layer = Image.new("RGB", icon.size)
for y in range(1024):
    color = (int(22 - y / 115), int(30 - y / 100), int(55 - y / 68))
    ImageDraw.Draw(layer).line((0, y, 1024, y), fill=color)
mask = Image.new("L", icon.size)
ImageDraw.Draw(mask).rounded_rectangle((76, 76, 948, 948), radius=194, fill=255)
icon.paste(layer, (0, 0), mask)
mark(ImageDraw.Draw(icon), 168, 168, 688)
icon.save(HERE / "icon.png")

banner = Image.new("RGB", (1500, 480), (14, 20, 36))
d = ImageDraw.Draw(banner)
for x in range(1500):
    v = x / 1500
    d.line((x, 0, x, 480), fill=(int(13 + 12 * v), int(20 + 9 * v), int(34 + 24 * v)))
for x in range(34, 1500, 42):
    d.line((x, 0, x, 480), fill=(29, 37, 57))
for y in range(18, 480, 42):
    d.line((0, y, 1500, y), fill=(29, 37, 57))
d.rounded_rectangle(
    (70, 83, 221, 234), radius=31, fill=(26, 35, 57), outline=(66, 77, 120), width=2
)
mark(d, 77, 90, 137)
d.text((251, 88), "Keyframe", font=ImageFont.truetype(SANS, 119), fill=WHITE)
d.text(
    (79, 284),
    "CRYPTO NEWS & CHARTS",
    font=ImageFont.truetype(MENLO, 26, index=1),
    fill=INK,
)
d.text(
    (79, 341),
    "Market catalysts  /  Exchange & on-chain candles",
    font=ImageFont.truetype(MENLO, 17),
    fill=MUTED,
)
closes = [
    145,
    155,
    140,
    181,
    176,
    207,
    191,
    230,
    225,
    256,
    251,
    241,
    272,
    288,
    280,
    310,
    286,
    320,
]
for i, close in enumerate(closes):
    x = 849 + i * 32
    prev = closes[i - 1] if i else 153
    y1, y2 = 415 - prev, 415 - close
    color = (74, 202, 167) if close >= prev else (214, 117, 154)
    if i >= 14:
        color = (136, 146, 174)
    d.line((x, min(y1, y2) - 9, x, max(y1, y2) + 14), fill=color, width=2)
    d.rectangle((x - 7, min(y1, y2), x + 7, max(y1, y2) + 2), fill=color)
d.line((1280, 72, 1280, 348), fill=(117, 126, 166), width=2)
d.text((1290, 59), "OUTLOOK", font=ImageFont.truetype(MENLO, 14), fill=MUTED)
d.rounded_rectangle((1, 1, 1498, 478), radius=24, outline=(65, 78, 119), width=2)
banner.save(HERE / "banner.png", optimize=True)
