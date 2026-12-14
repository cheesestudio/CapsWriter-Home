"""Graphite voice badge. All artwork uses logical pixels at 96 DPI."""
from functools import lru_cache
import math

from PIL import Image, ImageDraw, ImageFilter


# The visible pill is 118 x 36. Leave room for its filtered shadow.
WIDTH, HEIGHT = 142, 60
LEFT, TOP = 12, 8
S = 4
WHITE = "#f9fcff"
LIME = "#bcff69"
SKY = "#76dcff"
CORAL = "#ff936f"


def _box(x0, y0, x1, y1):
    return (round((LEFT + x0) * S), round((TOP + y0) * S),
            round((LEFT + x1) * S) - 1, round((TOP + y1) * S) - 1)


def _path(draw, points, color, weight):
    coords = [(round((LEFT + x) * S), round((TOP + y) * S)) for x, y in points]
    draw.line(coords, fill=color, width=round(weight * S), joint="curve")
    r = weight / 2
    for x, y in (points[0], points[-1]):
        draw.ellipse(_box(x - r, y - r, x + r, y + r), fill=color)


@lru_cache(maxsize=1)
def _shell():
    size = (WIDTH * S, HEIGHT * S)
    image = Image.new("RGBA", size)
    for offset, inset, blur, opacity in ((7, 4, 5, 72), (2, 1, 2, 60), (1, 0, .7, 64)):
        shadow = Image.new("RGBA", size)
        ImageDraw.Draw(shadow).rounded_rectangle(
            _box(inset, offset + inset, 118 - inset, 36 + offset - inset),
            radius=(18 - inset) * S, fill=(8, 12, 20, opacity))
        image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(blur * S)))

    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(_box(0, 0, 118, 36), radius=18*S, fill="#101114")
    draw.rounded_rectangle(_box(.6, .6, 117.4, 35.4), radius=17.4*S, fill="#45464b")
    mask = Image.new("L", size)
    ImageDraw.Draw(mask).rounded_rectangle(_box(.9, 1.2, 117.1, 35), 17*S, fill=255)
    # Slanted graphite gradient with a narrow highlight on the top lip.
    gradient = Image.new("RGBA", (1, 256))
    for i in range(256):
        x = i / 255
        v = round(44 - 27*x/.59 if x < .59 else 17 + 7*(x-.59)/.41)
        gradient.putpixel((0, i), (v, v + 1, v + 4, 255))
    slope = math.tan(math.radians(8))
    k = 255 / (S * (36 + 118 * slope))
    gradient = gradient.transform(size, Image.Transform.AFFINE,
                                  (0, 0, .5, slope*k, k, -S*k*(TOP + slope*LEFT)))
    image.paste(gradient, mask=mask)
    draw.line(_box(28, .86, 90, 1.1), fill="#77787b", width=2)
    return image


@lru_cache(maxsize=8)
def _base(desktop, signal):
    image = _shell().copy()
    draw = ImageDraw.Draw(image)
    if desktop:
        draw.rounded_rectangle(_box(11.8, 11.6, 27.2, 23.1), 2*S, outline=WHITE, width=6)
        _path(draw, [(19.5, 23), (19.5, 25)], WHITE, 1.45)
        _path(draw, [(16.5, 25), (22.5, 25)], WHITE, 1.45)
        for x, h in ((16.6, 1), (19.5, 2.1), (22.4, 1)):
            _path(draw, [(x, 17.3-h), (x, 17.3+h)], WHITE, 1.25)
    else:
        draw.rounded_rectangle(_box(16.3, 10.2, 22.7, 20.7), 3.2*S, outline=WHITE, width=6)
        draw.arc(_box(13.8, 11.7, 25.2, 23.3), 0, 180, fill=WHITE, width=6)
        _path(draw, [(19.5, 23), (19.5, 25.2)], WHITE, 1.5)
        _path(draw, [(17.2, 25.2), (21.8, 25.2)], WHITE, 1.5)
    glow = Image.new("RGBA", image.size, signal)
    mask = Image.new("L", image.size)
    ImageDraw.Draw(mask).ellipse(_box(100, 14.5, 107, 21.5), fill=220)
    glow.putalpha(mask.filter(ImageFilter.GaussianBlur(3.8 * S)))
    image.alpha_composite(glow)
    draw.ellipse(_box(101, 15.5, 106, 20.5), fill=signal)
    return image


def frame(kind, phase, t, level, width=WIDTH, height=HEIGHT):
    desktop = kind == "home"
    signal = {"listen": SKY if desktop else LIME, "busy": WHITE,
              "done": LIME, "empty": CORAL}.get(phase, CORAL)
    image = _base(desktop, signal).copy()
    draw = ImageDraw.Draw(image)
    if phase in ("listen", "busy"):
        volume = math.sqrt(max(0, min(1, level)))
        for i in range(17):
            envelope = math.sin(i * math.pi / 16)
            if phase == "listen":
                wave = .1 + .9 * math.sin(i * .56 - t * 4.8) ** 2
                h = 2.2 + (1 + 19 * volume) * envelope ** .7 * wave
            else:
                h = 2 + 4 * max(0, math.cos(i * .38 - t * 6)) ** 6
            x = 36.2 + i * 3.37
            value = round(155 + 100 * envelope)
            draw.rounded_rectangle(_box(x, 18-h/2, x+2.28, 18+h/2), 1.14*S,
                                   fill=(value, value, value, 255))
    elif phase == "done":
        _path(draw, [(56, 18), (61.35, 23.2), (72, 12.4)], LIME, 2.4)
    else:
        _path(draw, [(58.3, 12.3), (69.7, 23.7)], CORAL, 2.4)
        _path(draw, [(58.3, 23.7), (69.7, 12.3)], CORAL, 2.4)
    return image.resize((width, height), Image.Resampling.LANCZOS)
