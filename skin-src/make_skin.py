#!/usr/bin/env python3
"""Draws Corpsemaw's hand-made MPC skin and writes it to ../skins/.

    python3 make_skin.py [--fonts DIR] [--preview DIR]        (build_skin.sh does all of it.)

The layout lives in layout.py; this file turns it into pictures, TUI.json and Q-Links.json.
Same look and widget set as the rest of the Corpsesoniq plugins, and the same lessons from
hardware: knob film strips are drawn at their own size and never scaled, lists are drag boxes
because the MPC's pop-up menus open empty, and Image widgets are stored at half size.

Two displays: what a seed plays (32 frames, one per seed) and what each drive shape does to a
wave (4 frames). The pattern drawing repeats the rules in src/seq.h - Euclidean placement, the
per-lane home position and the chaos re-roll - so if that file changes, change this too.
"""
import argparse, json, math, os, sys
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import layout
from layout import W, H, CAP_H, VAL_H, FADER_W, FADER_H, is_bipolar
BARE = bool(getattr(layout, "BARE_KNOBS", False))
KCAP = 0 if BARE else CAP_H
KVAL = 0 if BARE else VAL_H

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "skins")

# ----------------------------------------------------------------------------- colours
# The palette is the layout's to declare, so a new pedal is a new THEME and a new page rather
# than a new drawing program. These are the Corpsesoniq defaults for a layout that names none.
_T = getattr(layout, "THEME", {})
def _c(key, default): return tuple(_T.get(key, default))

BG         = _c("bg",         (7, 11, 8))
PANEL      = _c("panel",      (14, 22, 17))
PANEL_EDGE = _c("panel_edge", (30, 52, 38))
ACCENT     = _c("accent",     (57, 255, 106))
ACCENT_DIM = _c("accent_dim", (30, 110, 56))
ACCENT_DARK = _c("accent_dark", (16, 52, 28))
MUTED      = _c("muted",      (122, 150, 131))
WHITE      = _c("white",      (232, 242, 235))
AMBER      = _c("amber",      (255, 214, 64))
KNOB_FACE  = _c("knob_face",  (26, 36, 29))
KNOB_INNER = _c("knob_inner", (18, 26, 21))
KNOB_RING  = _c("knob_ring",  (58, 84, 66))
LAMP       = _c("lamp",       (57, 255, 106))
VFD_ON     = _c("vfd_on",     (150, 255, 232))
VFD_OFF    = _c("vfd_off",    (26, 52, 48))
VFD_BG     = _c("vfd_bg",     (7, 16, 15))
# The old names are still used throughout the drawing code below.
GREEN, GREEN_DIM, GREEN_DARK = ACCENT, ACCENT_DIM, ACCENT_DARK
def argb(c, a=255): return "%02x%02x%02x%02x" % (a, c[0], c[1], c[2])
# ----------------------------------------------------------------------------- parameters
P = json.load(open(os.path.join(HERE, "..", "build", "params.json")))["params"]
BYNAME = {p["name"]: p for p in P}
def idx(name): return BYNAME[name]["index"]
INT_STEPS = layout.int_steps()
def steps(name):
    p = BYNAME[name]
    return p["choices"] if p["choices"] else INT_STEPS.get(name)

# ----------------------------------------------------------------------------- fonts
FONT_DIR = None
def font(size, weight="Regular"):
    if FONT_DIR:
        f = os.path.join(FONT_DIR, "TitilliumWeb-%s.ttf" % weight)
        if os.path.isfile(f): return ImageFont.truetype(f, size)
    return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans%s.ttf" % ("-Bold" if weight != "Regular" else ""), int(size * 0.85))

# ----------------------------------------------------------------------------- the pages
TABS = layout.tabs()

# The MPC does NOT scale a knob film strip to the control's bounds: it draws it at the strip's own
# size and crops what does not fit (found on hardware). So knobs come in four fixed sizes and a
# strip is drawn for each one that is used.
KNOB_SIZES = (72, 84, 100, 112)
KNOB_FRAMES = 64
def snap(size): return min(KNOB_SIZES, key=lambda k: abs(k - size))
for _t in TABS:
    _t["controls"] = [(c[:5] + (snap(c[5]),) + c[6:]) if c[0] == "knob" else c for c in _t["controls"]]
    for _ctl in _t["controls"]:                 # every control must sit inside one of the page's panels
        if _ctl[0] in ("knob", "fader", "radio", "drop", "box"):
            if _ctl[0] == "knob":    _w, _h = _ctl[4], CAP_H + _ctl[5] + VAL_H
            elif _ctl[0] == "fader": _w, _h = _ctl[4], CAP_H + FADER_H + VAL_H
            elif _ctl[0] == "radio":
                _n = len(_ctl[7])
                _w, _h = ((_ctl[4], _n * _ctl[5] + (_n - 1) * _ctl[6]) if _ctl[9] else (_n * _ctl[4] + (_n - 1) * _ctl[6], _ctl[5]))
            else:                  _w, _h = _ctl[4], _ctl[5]
            assert any(px <= _ctl[2] and _ctl[2] + _w <= px + pw and py <= _ctl[3] and _ctl[3] + _h <= py + ph
                       for _, (px, py, pw, ph), _ in _t["panels"]), ("control outside its panel", _t["name"], _ctl)
    assert len(_t["panels"]) <= 4 and all(len(n) <= 4 for _, _, n in _t["panels"])
    for _, _, _names in _t["panels"]:
        for _n in _names: assert _n in BYNAME, ("unknown parameter", _n)

# ----------------------------------------------------------------------------- drawing helpers
SS = 3   # supersampling for smooth lines

def rounded(d, box, r, fill=None, outline=None, width=1):
    d.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)

def vfd_strip(path, cw, ch):
    """Sixty-four frames, one per character code 0x20..0x5F - a dot-matrix display, dot by dot.

    The dots that are off are drawn too, faintly. A real fluorescent panel shows its whole grid
    whatever it is displaying, and leaving them out makes the thing look like text on a dark
    rectangle rather than a display."""
    from lcdfont import FONT5X7
    # Leave a gutter round the grid. A dot-matrix cell is mostly dots, but not edge to edge:
    # without the gap between cells the characters run into one another and stop being readable.
    pitch = min(cw / 6.4, ch / 8.6)
    rad = pitch * 0.36
    x0 = (cw - 5 * pitch) / 2.0 + pitch / 2.0
    y0 = (ch - 7 * pitch) / 2.0 + pitch / 2.0
    strip = Image.new("RGB", (cw, ch * 64), VFD_BG)
    for code in range(64):
        cols = FONT5X7.get(0x20 + code, (0, 0, 0, 0, 0))
        im = Image.new("RGBA", (cw * SS, ch * SS), VFD_BG + (255,))
        d = ImageDraw.Draw(im)
        for gx in range(5):
            for gy in range(7):
                on = (cols[gx] >> gy) & 1
                px, py = (x0 + gx * pitch) * SS, (y0 + gy * pitch) * SS
                if on:                                   # a lit dot blooms into its neighbours
                    d.ellipse((px - rad * 1.9 * SS, py - rad * 1.9 * SS,
                               px + rad * 1.9 * SS, py + rad * 1.9 * SS), fill=VFD_ON + (40,))
                d.ellipse((px - rad * SS, py - rad * SS, px + rad * SS, py + rad * SS),
                          fill=(VFD_ON if on else VFD_OFF) + (255,))
        strip.paste(im.resize((cw, ch), Image.LANCZOS).convert("RGB"), (0, code * ch))
    strip.save(path, optimize=True)


def toggle_images(path, w, h, labels, style="slide", art=None):
    """A two-position switch, in one of three dresses.

    bat    - a mini toggle on a hex nut, which is what a real pedal with a clipping mod wears.
             The words go on the panel either side, not on the switch.
    lamps  - two round buttons, the chosen one lit.
    slide  - a nickel slider over the chosen half, words on the switch.

    The firmware draws the image at its native size inside the entry's bounds, so the bounds can
    be larger than the picture: a small switch can still have a finger-sized target.
    """
    if style == "art":
        # A ready-made strip, used at its own size - the firmware centres a button's image inside
        # the entry's bounds, so the bounds stay finger-sized while the switch stays as small as a
        # real one.
        #
        # Two corrections first. A switch's frames are rarely registered to each other: drawn
        # separately, the body ends up a few pixels apart between them, so the whole switch hops
        # sideways when it is flipped and cannot be on the centre line in both states. The frames
        # are therefore aligned to each other on whatever does not move between them - the bezel -
        # by sliding one over the other and taking the offset with the most overlap. Then the pair
        # is shifted together so that stationary part lands dead centre, which is the thing the eye
        # reads as the position of a switch. The canvas is grown first so nothing slides off it.
        src = Image.open(os.path.join(HERE, art)).convert("RGBA")
        fh = src.height // 2
        fr = [src.crop((0, 0, src.width, fh)), src.crop((0, fh, src.width, src.height))]
        # SWITCH_SCALE enlarges a small downloaded switch. The firmware never scales an image,
        # so the only alternatives are to re-render the source bigger or to do it here; this is
        # the cheap one, and past about 1.8x it starts to look soft.
        k = float(getattr(layout, "SWITCH_SCALE", 1.0))
        if k != 1.0:
            fr = [f.resize((max(1, int(round(f.width * k))), max(1, int(round(f.height * k)))),
                           Image.LANCZOS) for f in fr]
        msk = [f.getchannel("A").point(lambda v: 255 if v > 60 else 0) for f in fr]

        def overlap(dx, dy):
            a = ImageChops.offset(msk[0], dx, dy)
            return sum(ImageChops.darker(a, msk[1]).point(lambda v: 1 if v else 0)
                       .getdata())

        best = max(((overlap(dx, dy), dx, dy) for dx in range(-10, 11) for dy in range(-10, 11)),
                   key=lambda t: t[0])
        _, bdx, bdy = best

        # Composed onto a canvas exactly the size of the entry's bounds, with the bezel at its
        # centre. The footswitch has always landed dead on the centre line and this switch did
        # not, and the difference between them was that the footswitch's image is the same size
        # as its bounds while this one's was smaller: where the image is smaller, the real
        # renderer does not put it where a centred composite would. Making the canvas match the
        # bounds removes the question - wherever it anchors, the result is the same.
        big = [Image.new("RGBA", (fr[0].width + 48, fr[0].height + 48), (0, 0, 0, 0)) for _ in fr]
        for i, f in enumerate(fr):
            big[i].paste(f, (24 + (bdx if i == 0 else 0), 24 + (bdy if i == 0 else 0)))
        # Centred on the bright metal, taken across both frames together. Not on the alpha
        # bounding box, which includes the drop shadow and sits the switch too low, and not on
        # the bezel alone, which is not what the eye picks out. The union over both frames is
        # the area the switch sweeps, and its centre is the pivot - so the switch rocks in place
        # instead of shifting when it is flipped.
        def chrome_bbox(img):
            px2 = img.load()
            pts = [(x, y) for y in range(img.height) for x in range(img.width)
                   if px2[x, y][3] > 60 and sum(px2[x, y][:3]) / 3.0 > 88]
            xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
            return min(xs), min(ys), max(xs), max(ys)

        bbs = [chrome_bbox(o) for o in big]
        bb = (min(b2[0] for b2 in bbs), min(b2[1] for b2 in bbs),
              max(b2[2] for b2 in bbs), max(b2[3] for b2 in bbs))
        cx, cy = (bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0

        # Optionally a backing, so a small chrome switch does not disappear into busy artwork.
        # vignette: the art behind simply darkens towards the switch, which reads as shading
        # rather than as an added object. plate: a sub-panel, the way a switch mounted through
        # a separate escutcheon looks on real hardware.
        backing = getattr(layout, "SWITCH_BACKING", None)
        back = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        SS2 = 4
        bw, bh = w * SS2, h * SS2
        big_back = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        bd = ImageDraw.Draw(big_back)
        ccx, ccy = bw // 2, bh // 2

        if backing == "vignette":
            # tight and dense: reads as airbrushed shading right around the bushing
            rings = 64
            r0 = 54 * SS2
            for i in range(rings, 0, -1):
                t = i / float(rings)
                a2 = int(252 * (1.0 - t) ** 2.6)
                rr = int(r0 * t)
                bd.ellipse((ccx - rr, ccy - rr, ccx + rr, ccy + rr), fill=(8, 8, 10, a2))

        elif backing == "washer":
            # a dress washer, the way a mini toggle is actually mounted through a face
            ro = 38 * SS2
            bd.ellipse((ccx - ro - 3 * SS2, ccy - ro + 2 * SS2,
                        ccx + ro + 3 * SS2, ccy + ro + 6 * SS2), fill=(0, 0, 0, 170))
            bd.ellipse((ccx - ro, ccy - ro, ccx + ro, ccy + ro),
                       fill=(16, 16, 18, 255), outline=(126, 129, 134, 255), width=2 * SS2)
            ri = ro - 5 * SS2
            bd.arc((ccx - ri, ccy - ri, ccx + ri, ccy + ri), 185, 355,
                   fill=(168, 171, 176, 255), width=2 * SS2)
            bd.arc((ccx - ri, ccy - ri, ccx + ri, ccy + ri), 5, 175,
                   fill=(52, 53, 57, 255), width=2 * SS2)

        elif backing == "plate":
            pw, ph = 112 * SS2, 56 * SS2
            x0, y0 = (bw - pw) // 2, (bh - ph) // 2
            bd.rounded_rectangle((x0 + 3 * SS2, y0 + 5 * SS2, x0 + pw + 3 * SS2, y0 + ph + 5 * SS2),
                                 10 * SS2, fill=(0, 0, 0, 150))
            bd.rounded_rectangle((x0, y0, x0 + pw, y0 + ph), 10 * SS2, fill=(38, 38, 41, 255),
                                 outline=(96, 98, 103, 255), width=2 * SS2)
            bd.line((x0 + 8 * SS2, y0 + 2 * SS2, x0 + pw - 8 * SS2, y0 + 2 * SS2),
                    fill=(142, 145, 150, 255), width=SS2)
            for sx2 in (x0 + 12 * SS2, x0 + pw - 12 * SS2):
                bd.ellipse((sx2 - 4 * SS2, ccy - 4 * SS2, sx2 + 4 * SS2, ccy + 4 * SS2),
                           fill=(22, 22, 24), outline=(120, 123, 128), width=SS2)

        if backing:
            back = big_back.resize((w, h), Image.LANCZOS)

        out = []
        for o in big:
            c = back.copy()
            c.alpha_composite(o, (int(round(w / 2.0 - cx)), int(round(h / 2.0 - cy))))
            out.append(c)

        out[1].save(path % "off")        # leans left  -> SILICON
        out[0].save(path % "on")         # leans right -> LED
        print("  switch art: frames registered by (%+d,%+d); bezel centred on a %dx%d canvas "
              "that matches the entry bounds" % (bdx, bdy, w, h))
        return

    for on in (False, True):
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)

        if style == "bat":
            cx, base = w * SS // 2, int(h * SS * 0.72)
            nut = int(h * SS * 0.23)
            # A shadow under the body, then the nut: dark metal with the light catching only its
            # upper-left facets. Drawn small - on a real switch the nut is a detail, the lever is
            # the thing you see.
            d.ellipse((cx - nut * 1.5, base + nut * 0.35, cx + nut * 1.5, base + nut * 1.25),
                      fill=(12, 12, 14, 170))
            pts = [(cx + nut * math.cos(math.radians(a2 - 90)),
                    base + nut * 0.80 * math.sin(math.radians(a2 - 90))) for a2 in range(0, 360, 60)]
            d.polygon(pts, fill=(58, 60, 64), outline=(96, 99, 104))
            d.line([pts[3], pts[4], pts[5], pts[0]], fill=(142, 146, 152), width=max(1, int(SS * 0.8)))
            # the bushing the lever comes out of
            d.ellipse((cx - nut * 0.52, base - nut * 0.72, cx + nut * 0.52, base - nut * 0.04),
                      fill=(78, 81, 86), outline=(128, 132, 138))

            ang = math.radians(-54 if on else -126)
            L = h * SS * 0.60
            tx, ty = cx + L * math.cos(ang), base + L * math.sin(ang)
            # the lever, built up from a dark core to a bright centre line
            for frac, col in ((0.118, (36, 38, 41)), (0.096, (128, 132, 138)),
                              (0.060, (198, 202, 208)), (0.024, (248, 250, 254))):
                r2 = h * SS * frac / 2.0
                d.line((cx, base - nut * 0.3, tx, ty), fill=col, width=int(h * SS * frac))
                d.ellipse((tx - r2, ty - r2, tx + r2, ty + r2), fill=col)
            r3 = h * SS * 0.085
            d.ellipse((tx - r3, ty - r3, tx + r3, ty + r3), fill=(214, 218, 224),
                      outline=(246, 248, 252), width=max(1, int(SS * 0.7)))
            d.ellipse((tx - r3 * 0.5, ty - r3 * 0.85, tx + r3 * 0.05, ty - r3 * 0.15),
                      fill=(255, 255, 255))

        elif style == "lamps":
            r = int(h * SS * 0.30)
            gap = int(w * SS * 0.085)
            f = font(int(15 * SS), "Bold")
            for i in range(2):
                cx = w * SS // 2 + (i * 2 - 1) * (r + gap // 2)
                cy = int(h * SS * 0.37)
                lit = (i == 1) == on
                for k in range(int(5 * SS), 0, -1):
                    g = int(118 + 96 * (k / (5.0 * SS)))
                    d.ellipse((cx - r - k, cy - r - k, cx + r + k, cy + r + k), outline=(g, g + 3, g))
                d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(84, 88, 92) if lit else (44, 46, 49),
                          outline=(192, 195, 200), width=SS)
                ir = int(r * 0.42)
                if lit:
                    for k in range(int(7 * SS), 0, -1):
                        a = int(16 * (1.0 - k / (7.0 * SS)))
                        d.ellipse((cx - ir - k, cy - ir - k, cx + ir + k, cy + ir + k), fill=LAMP + (a,))
                d.ellipse((cx - ir, cy - ir, cx + ir, cy + ir), fill=LAMP if lit else (22, 24, 26))
                d.text((cx, int(h * SS * 0.86)), labels[i], font=f, anchor="mm",
                       fill=(WHITE if lit else MUTED) + (255,))

        else:
            r = int(h * SS * 0.46)
            rounded(d, (0, 0, w * SS - 1, h * SS - 1), r, fill=(16, 16, 18, 255),
                    outline=KNOB_RING + (255,), width=max(1, SS))
            half = w * SS // 2
            sx = half if on else 0
            pad = int(4 * SS)
            for i in range(int(6 * SS), 0, -1):
                g = int(130 + 90 * (i / (6.0 * SS)))
                rounded(d, (sx + pad - i, pad - i, sx + half - pad + i, h * SS - pad + i),
                        r, outline=(g, g + 3, g, 255), width=max(1, SS))
            rounded(d, (sx + pad, pad, sx + half - pad, h * SS - pad), r,
                    fill=(206, 209, 214, 255), outline=(240, 242, 246, 255), width=max(1, SS))
            f = font(int(16 * SS), "Bold")
            for i, lab in enumerate(labels[:2]):
                lit = (i == 1) == on
                d.text((i * half + half // 2, h * SS // 2), lab, font=f, anchor="mm",
                       fill=((26, 26, 28, 255) if lit else MUTED + (255,)))

        im.resize((w, h), Image.LANCZOS).save(path % ("on" if on else "off"))


def stomp_images(path, w, h):
    """A footswitch, drawn twice: lamp dark and lamp lit.

    Both are in one picture because the firmware draws a button's image at its native size and
    centres it, so the simplest way to have the lamp follow the switch is for them to be the same
    picture. The geometry is derived from the canvas rather than guessed: the ring is built
    outwards from its radius, so the canvas has to allow for radius + buildout + a margin, and the
    lamp has to clear the top of that ring or the two touch.
    """
    RING_OUT = int(7 * SS)                      # how far the nickel ring is built outwards
    sr = int(w * SS * 0.32)                     # the switch cap
    outer = sr + RING_OUT
    margin = int(5 * SS)
    cx = w * SS // 2
    sy = h * SS - outer - margin                # sits as low as it can without being clipped
    lr = int(w * SS * 0.067)
    ly = int(10 * SS) + lr                      # and the lamp as high as it can
    assert sy - outer > ly + lr + int(6 * SS), "lamp and switch would touch"

    for lit in (False, True):
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        if lit:
            for i in range(int(7 * SS), 0, -1):         # a soft bloom around a lit lamp
                a2 = int(16 * (1.0 - i / (7.0 * SS)))
                d.ellipse((cx - lr - i, ly - lr - i, cx + lr + i, ly + lr + i), fill=LAMP + (a2,))
        d.ellipse((cx - lr, ly - lr, cx + lr, ly + lr),
                  fill=(LAMP if lit else (20, 22, 24)), outline=(70, 90, 78), width=SS)
        if lit:
            d.ellipse((cx - lr // 3, ly - lr // 2, cx + lr // 4, ly), fill=(210, 255, 220, 220))

        for i in range(RING_OUT, 0, -1):                # the ring, shaded light at the top
            t = i / float(RING_OUT)
            g = int(120 + 95 * t)
            d.ellipse((cx - sr - i, sy - sr - i, cx + sr + i, sy + sr + i),
                      outline=(g, g + 4, g), width=SS)
        d.ellipse((cx - sr, sy - sr, cx + sr, sy + sr), fill=(28, 30, 29),
                  outline=(150, 154, 151), width=SS)
        inner = int(sr * 0.62)
        d.ellipse((cx - inner, sy - inner, cx + inner, sy + inner), fill=(44, 47, 45))
        d.arc((cx - inner, sy - inner, cx + inner, sy + inner), 200, 340,
              fill=(96, 100, 97), width=2 * SS)
        im.resize((w, h), Image.LANCZOS).save(path % ("on" if lit else "off"))


def shape_points(kind, w, h, n=64):
    """A small waveform icon as a list of points in a w x h box."""
    pts = []
    for i in range(n + 1):
        p = i / n
        if kind == "sine": v = math.sin(2 * math.pi * p)
        elif kind == "tri": v = 1 - 4 * abs(((p + 0.25) % 1.0) - 0.5)
        elif kind == "saw": v = 2 * ((p + 0.5) % 1.0) - 1
        elif kind == "sawdown": v = 1 - 2 * p
        elif kind == "square": v = 1 if p < 0.5 else -1
        elif kind == "digi": v = math.floor((1 - 2 * p) * 2.0 + 0.5) / 2.0   # a ramp cut into steps
        else: v = (0.55, -0.7, 0.9, -0.15, 0.3)[min(4, int(p * 5))]      # sample & hold
        pts.append((p * w, h / 2 - v * h / 2))
    if kind in ("square", "sh", "saw", "sawdown", "digi"):  # make the jumps vertical
        out = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            if abs(b[1] - a[1]) > h * 0.2: out.append((b[0], a[1]))
            out.append(b)
        pts = out
    return pts

def draw_icon(img, kind, box, colour, width=2):
    x0, y0, x1, y1 = box
    big = Image.new("RGBA", ((x1 - x0) * SS, (y1 - y0) * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    pts = [(x * SS, y * SS) for x, y in shape_points(kind, x1 - x0, y1 - y0)]
    d.line(pts, fill=colour + (255,), width=width * SS, joint="curve")
    img.alpha_composite(big.resize((x1 - x0, y1 - y0), Image.LANCZOS), (x0, y0))

def text(d, xy, s, size, colour, weight="Regular", anchor="la"):
    d.text(xy, s, font=font(size, weight), fill=colour, anchor=anchor)

# ----------------------------------------------------------------------------- film strips
def _moog_body(S, theme):
    """A Moog-style knob: matte black skirt, brushed aluminium cap, pointer on the skirt.

    The opposite construction to the chrome one. There the bright ring is on the outside and
    the cap is dark; here the skirt is dark and the metal is the disc in the middle. What sells
    the cap is the brushing - fine radial streaks under a two-lobe sheen - because a plain
    gradient reads as plastic however bright you make it.
    """
    import numpy as np
    y, x = np.mgrid[0:S, 0:S].astype(np.float64)
    cx = cy = (S - 1) / 2.0
    x = (x - cx) / (S / 2.0)
    y = (y - cy) / (S / 2.0)
    r = np.sqrt(x * x + y * y)
    a = np.arctan2(y, x)

    R_OUT, R_CAP = 0.90, 0.515
    img = np.zeros((S, S, 4), np.float64)

    sh = np.clip(1.0 - (np.sqrt(x * x + (y - 0.06) ** 2) - R_OUT) / 0.13, 0.0, 1.0)
    img[..., 3] = sh * 0.62

    # Skirt: a shallow cone, so the light grazes the top edge and dies at the bottom.
    skirt_lo = np.array(theme["skirt_lo"], np.float64) / 255.0
    skirt_hi = np.array(theme["skirt_hi"], np.float64) / 255.0
    graze = np.clip(0.5 - 0.5 * np.sin(a), 0.0, 1.0) ** 1.6
    edge = np.clip(1.0 - np.abs(r - R_OUT * 0.97) / 0.10, 0.0, 1.0) ** 2
    slum = 0.18 + 0.42 * graze + 0.55 * edge * graze
    scol = skirt_lo[None, None, :] + (skirt_hi - skirt_lo)[None, None, :] * np.clip(slum, 0, 1)[..., None]
    skirt = np.clip((R_OUT - r) / (1.5 / S) + 1.0, 0.0, 1.0)
    for c in range(3):
        img[..., c] = np.where(skirt > 0, scol[..., c], img[..., c])
    img[..., 3] = np.maximum(img[..., 3], skirt)

    # Cap: brushed aluminium. Streaks are one-dimensional in the angle and then smoothed, which
    # is what a lathe-turned face actually looks like.
    rng = np.random.default_rng(11)
    N = 1024
    noise = rng.random(N)
    k = np.ones(9) / 9.0
    noise = np.convolve(np.r_[noise[-8:], noise, noise[:8]], k, mode="same")[8:-8]
    idx = ((a + np.pi) / (2 * np.pi) * (N - 1)).astype(np.int32) % N
    streak = noise[idx]
    sheen = 0.42 + 0.58 * np.abs(np.cos(a - np.radians(48.0))) ** 1.3
    dome = np.sqrt(np.clip(1.0 - (r / R_CAP) ** 2, 0.0, 1.0))
    clum = np.clip(sheen * (0.80 + 0.30 * (streak - 0.5)) * (0.72 + 0.34 * dome), 0.0, 1.0)
    cap_lo = np.array(theme["cap_lo"], np.float64) / 255.0
    cap_hi = np.array(theme["cap_hi"], np.float64) / 255.0
    ccol = cap_lo[None, None, :] + (cap_hi - cap_lo)[None, None, :] * clum[..., None]
    # a thin dark seat where the disc meets the skirt
    seat = np.clip(1.0 - np.abs(r - R_CAP) / 0.035, 0.0, 1.0)
    ccol = ccol * (1.0 - 0.75 * seat[..., None])
    cap = np.clip((R_CAP - r) / (1.5 / S) + 1.0, 0.0, 1.0)
    for c in range(3):
        img[..., c] = img[..., c] * (1 - cap) + np.clip(ccol[..., c], 0, 1) * cap
    img[..., 3] = np.maximum(img[..., 3], cap)

    return Image.fromarray((np.clip(img, 0, 1) * 255).astype("uint8"), "RGBA"), R_OUT, R_CAP


def _knob_body(S, theme):
    """The static part of a hardware knob: drop shadow, chrome bezel, domed cap.

    Built once per size and reused for every frame, because only the pointer and the value arc
    move. Shaded numerically rather than drawn, because a bezel is a curved metal surface and
    the thing that makes it read as metal is the two bright quadrants and two dark ones you get
    from a circular brush under a single light - which is a cosine in the angle, not something
    you can draw with arcs.
    """
    import numpy as np
    y, x = np.mgrid[0:S, 0:S].astype(np.float64)
    cx = cy = (S - 1) / 2.0
    x = (x - cx) / (S / 2.0)
    y = (y - cy) / (S / 2.0)
    r = np.sqrt(x * x + y * y)
    a = np.arctan2(y, x)

    R_OUT, R_IN, R_CAP = 0.80, 0.655, 0.625
    img = np.zeros((S, S, 4), np.float64)

    # Drop shadow, offset down and slightly out.
    sh = np.clip(1.0 - (np.sqrt(x * x + (y - 0.055) ** 2) - R_OUT) / 0.12, 0.0, 1.0)
    img[..., 3] = sh * 0.55

    # Chrome bezel. Two bright quadrants on the 135/315 axis, and a convex cross-section so the
    # middle of the ring catches more light than either edge.
    t = np.clip((r - R_IN) / (R_OUT - R_IN), 0.0, 1.0)
    bevel = np.sin(np.pi * np.clip(t, 0.0, 1.0))
    sweep = 0.5 + 0.5 * np.cos(2.0 * (a - np.radians(135.0)))
    lum = 0.20 + 0.80 * (sweep ** 1.4)
    lum = np.clip(lum * (0.45 + 0.80 * bevel), 0.0, 1.0)
    ring = np.clip((R_OUT - r) / (1.5 / S) + 1.0, 0.0, 1.0) * np.clip((r - R_IN) / (1.5 / S) + 1.0, 0.0, 1.0)
    base = np.array(theme["ring_lo"], np.float64) / 255.0
    tip  = np.array(theme["ring_hi"], np.float64) / 255.0
    col = base[None, None, :] + (tip - base)[None, None, :] * lum[..., None]
    for c in range(3):
        img[..., c] = np.where(ring > 0, col[..., c], img[..., c])
    img[..., 3] = np.maximum(img[..., 3], ring)

    # The cap: a shallow dome, lit from the top left, with a tight specular.
    rc = np.clip(r / R_CAP, 0.0, 1.0)
    z = np.sqrt(np.clip(1.0 - rc * rc, 0.0, 1.0))
    DOME = 0.42
    nx, ny, nz = x / R_CAP * DOME, y / R_CAP * DOME, z
    n = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-12
    nx, ny, nz = nx / n, ny / n, nz / n
    L = np.array([-0.46, -0.62, 0.64]); L = L / np.linalg.norm(L)
    diff = np.clip(nx * L[0] + ny * L[1] + nz * L[2], 0.0, 1.0)
    spec = np.clip(diff, 0.0, 1.0) ** 26.0
    face = np.array(theme["cap_lo"], np.float64) / 255.0
    hi   = np.array(theme["cap_hi"], np.float64) / 255.0
    capcol = face[None, None, :] + (hi - face)[None, None, :] * (0.25 + 0.75 * diff)[..., None]
    capcol = np.clip(capcol + spec[..., None] * 0.55, 0.0, 1.0)
    cap = np.clip((R_CAP - r) / (1.5 / S) + 1.0, 0.0, 1.0)
    for c in range(3):
        img[..., c] = img[..., c] * (1 - cap) + capcol[..., c] * cap
    img[..., 3] = np.maximum(img[..., 3], cap)

    return Image.fromarray((np.clip(img, 0, 1) * 255).astype("uint8"), "RGBA")


def knob_strip(path, size, frames, bipolar):
    style = getattr(layout, "KNOB_STYLE", "flat")
    if style == "moog":
        return _knob_strip_moog(path, size, frames, bipolar)
    if style != "chrome":
        return _knob_strip_flat(path, size, frames, bipolar)

    th = {"ring_lo": _c("knob_ring_lo", (38, 40, 42)), "ring_hi": _c("knob_ring_hi", (236, 240, 244)),
          "cap_lo":  _c("knob_cap_lo",  (26, 27, 29)),  "cap_hi":  _c("knob_cap_hi",  (96, 100, 106))}
    S = size * SS
    body = _knob_body(S, th)
    strip = Image.new("RGBA", (size, size * frames), (0, 0, 0, 0))
    a0, a1 = 135, 405
    for f in range(frames):
        v = f / (frames - 1)
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        # The value arc sits outside the bezel, so the metal is never painted over.
        m = int(S * 0.014)
        box = (m, m, S - m, S - m)
        wdt = int(S * 0.044)
        d.arc(box, a0, a1, fill=_c("arc_dim", (46, 30, 32)) + (255,), width=wdt)
        av = a0 + (a1 - a0) * v
        if bipolar:
            mid = (a0 + a1) / 2
            lo, hi = (av, mid) if av < mid else (mid, av)
            if hi - lo > 0.5: d.arc(box, lo, hi, fill=_c("arc", (206, 42, 46)) + (255,), width=wdt)
            d.arc(box, mid - 1.2, mid + 1.2, fill=_c("white", (238, 240, 243)) + (255,), width=wdt)
        elif v > 0.002:
            d.arc(box, a0, av, fill=_c("arc", (206, 42, 46)) + (255,), width=wdt)

        im.alpha_composite(body)

        # The pointer is cut into the cap rather than laid on it: a dark groove with a light
        # edge above it reads as moulded, where a plain white line reads as printed.
        ang = math.radians(av)
        ca, sa = math.cos(ang), math.sin(ang)
        c0, c1 = S / 2 + ca * S * 0.115, S / 2 + sa * S * 0.115
        e0, e1 = S / 2 + ca * S * 0.285, S / 2 + sa * S * 0.285
        nx, ny = -sa, ca
        g = S * 0.010
        d2 = ImageDraw.Draw(im)
        d2.line((c0, c1, e0, e1), fill=_c("white", (238, 240, 243)) + (255,),
                width=max(1, int(S * 0.034)))
        strip.paste(im.resize((size, size), Image.LANCZOS), (0, f * size))
    strip.save(path, optimize=True)


def _knob_strip_moog(path, size, frames, bipolar):
    th = {"skirt_lo": _c("knob_skirt_lo", (16, 16, 18)), "skirt_hi": _c("knob_skirt_hi", (104, 106, 111)),
          "cap_lo":   _c("knob_disc_lo",  (96, 99, 104)), "cap_hi":   _c("knob_disc_hi",  (248, 250, 252))}
    S = size * SS
    body, R_OUT, R_CAP = _moog_body(S, th)
    strip = Image.new("RGBA", (size, size * frames), (0, 0, 0, 0))
    a0, a1 = 135, 405
    want_arc = bool(getattr(layout, "KNOB_ARC", False))
    for f in range(frames):
        v = f / (frames - 1)
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        av = a0 + (a1 - a0) * v
        if want_arc:
            d = ImageDraw.Draw(im)
            m = int(S * 0.012); box = (m, m, S - m, S - m); wdt = int(S * 0.040)
            d.arc(box, a0, a1, fill=_c("arc_dim", (44, 30, 32)) + (255,), width=wdt)
            if v > 0.002:
                d.arc(box, a0, av, fill=_c("arc", (206, 42, 46)) + (255,), width=wdt)
        im.alpha_composite(body)
        # The pointer belongs on the skirt, between the metal disc and the rim.
        ang = math.radians(av)
        ca, sa = math.cos(ang), math.sin(ang)
        h = S / 2.0
        d2 = ImageDraw.Draw(im)
        d2.line((h + ca * h * (R_CAP + 0.05), h + sa * h * (R_CAP + 0.05),
                 h + ca * h * (R_OUT - 0.07), h + sa * h * (R_OUT - 0.07)),
                fill=_c("white", (240, 242, 245)) + (255,), width=max(1, int(S * 0.036)))
        strip.paste(im.resize((size, size), Image.LANCZOS), (0, f * size))
    strip.save(path, optimize=True)


def _knob_strip_flat(path, size, frames, bipolar):
    strip = Image.new("RGBA", (size, size * frames), (0, 0, 0, 0))
    S = size * SS
    for f in range(frames):
        v = f / (frames - 1)
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        m = int(S * 0.05)
        box = (m, m, S - m, S - m)
        a0, a1 = 135, 405                                    # 270 degree sweep, gap at the bottom
        d.arc(box, a0, a1, fill=GREEN_DARK + (255,), width=int(S * 0.075))
        av = a0 + (a1 - a0) * v
        if bipolar:
            mid = (a0 + a1) / 2
            lo, hi = (av, mid) if av < mid else (mid, av)
            if hi - lo > 0.5: d.arc(box, lo, hi, fill=GREEN + (255,), width=int(S * 0.075))
            d.arc(box, mid - 1.2, mid + 1.2, fill=WHITE + (255,), width=int(S * 0.075))
        elif v > 0.002:
            d.arc(box, a0, av, fill=GREEN + (255,), width=int(S * 0.075))
        r = S * 0.33
        cx = cy = S / 2
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=KNOB_FACE + (255,), outline=KNOB_RING + (255,), width=max(1, int(S * 0.012)))
        d.ellipse((cx - r * 0.82, cy - r * 0.82, cx + r * 0.82, cy + r * 0.82), fill=KNOB_INNER + (255,))
        ang = math.radians(av)
        d.line((cx + math.cos(ang) * r * 0.30, cy + math.sin(ang) * r * 0.30, cx + math.cos(ang) * r * 0.92, cy + math.sin(ang) * r * 0.92),
               fill=WHITE + (255,), width=int(S * 0.045))
        strip.paste(im.resize((size, size), Image.LANCZOS), (0, f * size))
    strip.save(path, optimize=True)

def fader_strip(path, w, h, frames):
    strip = Image.new("RGBA", (w, h * frames), (0, 0, 0, 0))
    for f in range(frames):
        v = f / (frames - 1)
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        cx = w * SS // 2
        top, bot = 12 * SS, (h - 12) * SS
        tw = 5 * SS
        rounded(d, (cx - tw, top, cx + tw, bot), tw, fill=GREEN_DARK + (255,))
        y = bot - (bot - top) * v
        if v > 0.003: rounded(d, (cx - tw, y, cx + tw, bot), tw, fill=GREEN + (255,))
        cw, ch = 22 * SS, 9 * SS
        rounded(d, (cx - cw, y - ch, cx + cw, y + ch), 4 * SS, fill=(30, 42, 34, 255), outline=(90, 120, 100, 255), width=SS)
        d.line((cx - cw + 5 * SS, y, cx + cw - 5 * SS, y), fill=WHITE + (255,), width=2 * SS)
        strip.paste(im.resize((w, h), Image.LANCZOS), (0, f * h))
    strip.save(path, optimize=True)

def button_images(prefix, bw, bh, label):
    for state in ("off", "on"):
        im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        on = state == "on"
        rounded(d, (0, 0, bw - 1, bh - 1), 7, fill=(GREEN_DARK if on else BOX) + (255,), outline=(GREEN if on else BOX_EDGE) + (255,), width=2 if on else 1)
        col = GREEN if on else MUTED
        if label.startswith("~"): draw_icon(im, label[1:], (bw // 2 - 14, bh // 2 - 9, bw // 2 + 14, bh // 2 + 9), col, 2)
        else: text(d, (bw / 2, bh / 2 - 1), label, 19, col, "SemiBold", "mm")
        im.save("%s_%s.png" % (prefix, state), optimize=True)
# ----------------------------------------------------------------------------- displays
DISP_W, DISP_H = 240, 120          # drawn at half size; the MPC scales it up

# --- the hash and the rules, copied from src/pattern.h and src/seq.h (keep them in step) ---
def mix32(x):
    x &= 0xffffffff
    x ^= x >> 16; x = (x * 0x7feb352d) & 0xffffffff
    x ^= x >> 15; x = (x * 0x846ca68b) & 0xffffffff
    x ^= x >> 16
    return x
def cell(pattern, lane, step, gen=0):
    return (mix32(pattern * 7919 + lane * 104729 + step * 1299721 + gen * 15485863 + 12345) >> 8) / 16777216.0
def cell_of(seed, lane, step, bar, gen, chaos):
    """events.h cellOf(): the cell, with Chaos re-rolling a share of the steps every bar."""
    base = cell(seed, lane, step, gen)
    if chaos <= 0.001: return base
    if cell(seed + 991, lane, step, 0) >= chaos: return base
    return cell(seed + 7717, lane, step + bar * 131, gen)

# events.h kStepBias: where an edit is likely to land.
STEP_BIAS = [0.40, 0.55, 0.75, 0.85, 0.45, 0.60, 0.80, 0.90,
             0.50, 0.60, 0.80, 0.85, 0.55, 0.70, 0.95, 1.00]

def fires(seed, lane, step, bar, lane_amount, amount, density, chaos, gen=0):
    a = max(0.0, min(1.0, lane_amount)) * max(0.0, min(1.0, amount))
    if a <= 0.0001: return False
    v = cell_of(seed, lane, step, bar, gen, chaos)
    th = 1.0 - a * (0.35 + 1.3 * density) * STEP_BIAS[step & 15]
    return v > max(0.08, min(0.999, th))

def pick_gesture(seed, step, bar, chaos, weights):
    total = sum(weights)
    if total <= 0.0001: return 1
    u = cell_of(seed, LN_PICK, step, bar, 0, chaos) * total
    acc = 0.0
    for g, w in enumerate(weights):
        acc += w
        if u < acc: return g + 1
    return 1

def pick_depth(seed, step, bar, chaos, amount):
    u = cell_of(seed, LN_DEPTH, step, bar, 0, chaos)
    return max(0.0, min(1.0, 0.45 + 0.55 * u)) * max(0.0, min(1.0, 0.3 + 0.7 * amount))

# events.h Lane order, and the lanes the grid shows.
LN_MAW, LN_CRUSH, LN_FILTER, LN_THROW, LN_PAN, LN_PICK, LN_DEPTH, LN_LEN = range(8)
LANE_NAMES = ["MAW", "CRUSH", "FILTER", "THROW", "PAN"]
LANE_IDS = [LN_MAW, LN_CRUSH, LN_FILTER, LN_THROW, LN_PAN]
GRID_STEPS = 32

def grid_strip(path):
    """One frame per seed: the five lanes over two bars, every lane open, at the
    Amount and Density the plugin starts with. The MAW lane is drawn tall when the
    gesture it picked bites hard."""
    amount, density, chaos = 0.55, 0.45, 0.10
    lane_amount = [1.0, 0.6, 0.6, 0.6, 0.6]
    weights = [80.0, 45.0, 20.0, 25.0, 35.0, 30.0, 15.0, 25.0]      # the default gesture knobs
    strip = Image.new("RGB", (DISP_W, DISP_H * 32), BOX)
    for seed in range(32):
        im = Image.new("RGBA", (DISP_W * SS, DISP_H * SS), BOX + (255,))
        d = ImageDraw.Draw(im)
        x0, x1, top = 50, DISP_W - 6, 10
        rowh = (DISP_H - top - 10) / 5.0
        cw = (x1 - x0) / float(GRID_STEPS)
        for st in range(0, GRID_STEPS + 1, 4):
            xx = (x0 + st * cw) * SS
            d.line((xx, top * SS, xx, (DISP_H - 10) * SS),
                   fill=((26, 46, 32, 255) if st % 16 else (40, 70, 48, 255)), width=1)
        for l, lane in enumerate(LANE_IDS):
            y = top + rowh * (l + 0.5)
            d.line((x0 * SS, y * SS, x1 * SS, y * SS), fill=(16, 30, 20, 255), width=1)
            for st in range(GRID_STEPS):
                bar, step = st // 16, st % 16
                if not fires(seed + 1, lane, step, bar, lane_amount[l], amount, density, chaos):
                    continue
                v = pick_depth(seed + 1, step, bar, chaos, amount) if lane == LN_MAW else 0.7
                h = rowh * (0.18 + 0.26 * min(1.0, v))
                xx = (x0 + (st + 0.5) * cw) * SS
                col = WHITE if (lane == LN_MAW and v > 0.72) else GREEN
                d.line((xx, (y - h) * SS, xx, (y + h) * SS), fill=col + (255,), width=int(2.0 * SS))
        out = im.resize((DISP_W, DISP_H), Image.LANCZOS).convert("RGB")
        dd = ImageDraw.Draw(out)
        for l in range(5):
            dd.text((3, top + rowh * (l + 0.5) - 5), LANE_NAMES[l], font=font(9, "SemiBold"), fill=MUTED)
        strip.paste(out, (0, seed * DISP_H))
    strip.save(path, optimize=True)

def drive_curve(x, kind, amount=0.5):
    g = 1.0 + amount * amount * 24.0
    comp = 1.0 / (1.0 + amount * 1.8)
    d = x * g
    if kind == 1:                                              # fuzz
        return (math.tanh(d * 1.3) if d > 0 else math.tanh(d * 0.55) * 1.25) * comp * 1.25
    if kind == 2:                                              # fold
        t = d * 0.25 + 0.25
        t -= math.floor(t)
        return (1.0 - 4.0 * abs(t - 0.5)) * comp * 0.9
    if kind == 3:                                              # clip
        return max(-1.0, min(1.0, d)) * comp * 1.3
    return math.tanh(d) * comp * 1.2

def curve_strip(path):
    """One frame per drive shape: what it does to a wave on its way through."""
    names = ["SOFT", "FUZZ", "FOLD", "CLIP"]
    strip = Image.new("RGB", (DISP_W, DISP_H * 4), BOX)
    for k in range(4):
        im = Image.new("RGBA", (DISP_W * SS, DISP_H * SS), BOX + (255,))
        d = ImageDraw.Draw(im)
        d.line((DISP_W * SS // 2, 0, DISP_W * SS // 2, DISP_H * SS), fill=(18, 34, 24, 255), width=1)
        d.line((0, DISP_H * SS // 2, DISP_W * SS, DISP_H * SS // 2), fill=(18, 34, 24, 255), width=1)
        pts = []
        for i in range(DISP_W + 1):
            x = (i / DISP_W) * 2.0 - 1.0
            y = max(-1.3, min(1.3, drive_curve(x, k)))
            pts.append((i * SS, (DISP_H * 0.5 - y * DISP_H * 0.40) * SS))
        d.line(pts, fill=GREEN + (255,), width=int(2.2 * SS), joint="curve")
        out = im.resize((DISP_W, DISP_H), Image.LANCZOS).convert("RGB")
        dd = ImageDraw.Draw(out)
        text(dd, (6, 4), names[k], 13, GREEN, "Bold", "la")
        text(dd, (DISP_W - 6, DISP_H - 3), "in / out", 11, MUTED, "Regular", "rs")
        strip.paste(out, (0, k * DISP_H))
    strip.save(path, optimize=True)

# ----------------------------------------------------------------------------- backgrounds
COLOURS = {"WHITE": WHITE, "MUTED": MUTED, "AMBER": AMBER, "GREEN": ACCENT, "ACCENT": ACCENT}
def control_caption_pos(ctl):
    if ctl[0] in ("frame", "stomp", "note", "bezel", "vfd", "toggle"): return None, None, None
    kind = ctl[0]
    if kind == "knob": return ctl[6], (ctl[2] + ctl[4] / 2, ctl[3] + 2), "ma"
    if kind == "fader": return ctl[5], (ctl[2] + ctl[4] / 2, ctl[3] + 2), "ma"
    if kind in ("drop", "box"): return ctl[6], (ctl[2] + 2, ctl[3] - CAP_H), "la"
    if kind == "radio":
        n = len(ctl[7])
        w = ctl[4] if ctl[9] else n * ctl[4] + (n - 1) * ctl[6]
        return ctl[8], (ctl[2] + w / 2, ctl[3] - CAP_H - 2), "ma"
    return None, None, None

def backdrop():
    """An artwork behind the whole page, if the theme names one.

    Scaled to cover 1280x628 and cropped, then blended back towards the background colour: at
    full strength white line art competes with the white silkscreen and the knob pointers, and
    the controls stop reading at a glance. backdrop_y picks which band of a tall image survives
    the crop, 0 being the top.
    """
    name = _T.get("backdrop")
    if not name: return None
    src = Image.open(os.path.join(HERE, name)).convert("RGB")
    sc = max(W / src.width, H / src.height)
    src = src.resize((round(src.width * sc), round(src.height * sc)), Image.LANCZOS)
    ox = (src.width - W) // 2
    oy = int((src.height - H) * float(_T.get("backdrop_y", 0.5)))
    src = src.crop((ox, oy, ox + W, oy + H))
    return Image.blend(Image.new("RGB", (W, H), BG), src, float(_T.get("backdrop_dim", 0.35)))


def face_art(im):
    """Drop a picture into a rectangle of the enclosure.

    Different from BACKGROUND, which hands the whole face over to a finished image. This keeps
    the generated panel and fills one region - the way a pedal has a printed graphic over part
    of the box. cover-fits the source, so the rectangle is always filled and never letterboxed.

    FACE_ART = { "file": path, "rect": (x0, y0, x1, y1),
                 "crop": (l, t, r, b) or None,   # taken from the source first
                 "pan": (dx, dy), "dim": 0..1, "fade": top feather in pixels }
    """
    spec = getattr(layout, "FACE_ART", None)
    if not spec:
        return im
    x0, y0, x1, y1 = spec["rect"]
    w, h = x1 - x0, y1 - y0
    art = Image.open(os.path.join(HERE, spec["file"])).convert("RGB")
    if spec.get("crop"):
        art = art.crop(spec["crop"])
    k = max(w / float(art.width), h / float(art.height))
    art = art.resize((max(1, int(round(art.width * k))), max(1, int(round(art.height * k)))),
                     Image.LANCZOS)
    dx, dy = spec.get("pan", (0, 0))
    ox = max(0, min(art.width - w, (art.width - w) // 2 + dx))
    oy = max(0, min(art.height - h, (art.height - h) // 2 + dy))
    art = art.crop((ox, oy, ox + w, oy + h))
    dim = float(spec.get("dim", 1.0))
    if dim != 1.0:
        art = Image.blend(Image.new("RGB", (w, h), (0, 0, 0)), art, dim)
    out = art.convert("RGBA")
    fade = int(spec.get("fade", 0))
    if fade > 0:
        mask = Image.new("L", (w, h), 255)
        md = ImageDraw.Draw(mask)
        for i in range(fade):
            md.line((0, i, w, i), fill=int(255 * i / fade))
        out.putalpha(mask)
    im.paste(out, (x0, y0), out)
    return im


def screw(d, cx, cy, r):
    """A pan-head screw. Four of these at the corners do more for "this is a real box" than
    any amount of texture, because they imply the plate is fastened to something."""
    d.ellipse((cx - r - 1, cy - r + 1, cx + r + 1, cy + r + 3), fill=(0, 0, 0, 120))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(62, 64, 68), outline=(156, 160, 166), width=1)
    d.arc((cx - r, cy - r, cx + r, cy + r), 160, 340, fill=(28, 29, 31))
    ox, oy = r * 0.56, r * 0.26
    d.line((cx - ox, cy - oy, cx + ox, cy + oy), fill=(22, 22, 24), width=max(1, int(r * 0.38)))


def plate(im, box, radius=10):
    """An aged metal plate, in place of a flat filled rectangle.

    Three things, in order of how much they matter: a vignette, so the panel is not one value
    across its whole face; large-scale mottling, so it looks like a surface rather than a fill;
    and fine grain, which is what stops a big dark area from banding on a 7 inch screen.
    """
    import numpy as np
    x, y, w, h = box
    if w < 4 or h < 4:
        return
    lo = np.array(_c("plate_lo", (19, 19, 21)), float)
    hi = np.array(_c("plate_hi", (46, 47, 50)), float)
    yy, xx = np.mgrid[0:h, 0:w].astype(float)
    v = yy / float(max(1, h - 1))
    img = lo[None, None, :] + (hi - lo)[None, None, :] * ((1.0 - v) ** 1.3)[..., None]

    rng = np.random.default_rng(_c("plate_seed", (7,))[0] if "plate_seed" in _T else 7)
    small = rng.random((max(2, h // 18), max(2, w // 18)))
    mott = np.asarray(Image.fromarray((small * 255).astype("uint8")).resize((w, h), Image.BICUBIC),
                      dtype=float) / 255.0
    img += (mott[..., None] - 0.5) * 30.0
    img += rng.normal(0.0, 2.6, (h, w, 1))

    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    rr = np.sqrt(((xx - cx) / cx) ** 2 + ((yy - cy) / cy) ** 2)
    img *= (1.0 - 0.42 * np.clip(rr - 0.5, 0.0, None))[..., None]

    tile = Image.fromarray(np.clip(img, 0, 255).astype("uint8"), "RGB").convert("RGBA")
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=255)
    tile.putalpha(mask)
    im.alpha_composite(tile, (x, y))

    d = ImageDraw.Draw(im)
    d.rounded_rectangle((x, y, x + w - 1, y + h - 1), radius,
                        outline=_c("plate_edge", (104, 107, 112)), width=2)
    d.line((x + radius, y + 2, x + w - radius, y + 2), fill=(126, 130, 136))


def plate_screws(d, tab):
    """Drawn last, after any artwork. A graphic dropped over the lower half of the plate was
    burying the bottom pair, which made the box look like it was only fixed at the top."""
    if not getattr(layout, "PLATE", False):
        return
    inset = int(getattr(layout, "PLATE_SCREW_INSET", 20))
    sr = int(getattr(layout, "PLATE_SCREW_R", 7))
    if sr <= 0:
        return
    for title, (x, y, w, h), _ in tab["panels"]:
        if title is None:
            continue
        for sx in (x + inset, x + w - inset):
            for sy in (y + inset, y + h - inset):
                screw(d, sx, sy, sr)


def silkscreen(d, tab):
    """The printing on the enclosure: boxed words and loose notes.

    Kept separate so a hand-painted face can have it drawn on top, which keeps every
    marking tied to the control it belongs to rather than baked into the paint.
    """
    for ctl in tab["controls"]:
        if ctl[0] == "note":
            _, s, x, y, size, col, weight, anchor = ctl
            text(d, (x, y), s, size, COLOURS[col], weight, anchor)
        elif ctl[0] == "bezel":
            # Drawn here, not only in the panel pass: a face supplied as a finished image skips
            # that pass entirely, and the display was coming out as a hole in the artwork.
            _, x, y, w, h = ctl
            d.rounded_rectangle((x, y, x + w - 1, y + h - 1), 9, fill=_c("bezel_face", (56, 58, 62)),
                                outline=_c("bezel_edge", (148, 152, 158)), width=2)
            d.line((x + 9, y + 2, x + w - 10, y + 2), fill=(184, 188, 194))
            d.line((x + 9, y + h - 3, x + w - 10, y + h - 3), fill=(24, 25, 27))
            i = 7
            d.rounded_rectangle((x + i, y + i, x + w - 1 - i, y + h - 1 - i), 5,
                                fill=_c("vfd_bg", (7, 16, 15)), outline=(0, 0, 0), width=2)
        elif ctl[0] == "badge":
            _, l1, l2, x, y, w, h = ctl
            d.rounded_rectangle((x + 3, y + 4, x + w + 2, y + h + 3), 3, fill=(0, 0, 0, 120))
            d.rounded_rectangle((x, y, x + w - 1, y + h - 1), 3,
                                fill=(236, 236, 231), outline=(18, 18, 18), width=3)
            text(d, (x + w / 2, y + h * 0.37), l1, int(h * 0.36), (16, 16, 16), "Bold", "mm")
            text(d, (x + w / 2, y + h * 0.75), l2, int(h * 0.17), (16, 16, 16), "SemiBold", "mm")
        elif ctl[0] == "frame":
            _, s, x, y, w, h, size, col = ctl
            d.rectangle((x, y, x + w - 1, y + h - 1), outline=COLOURS[col], width=2)
            text(d, (x + w / 2, y + h / 2 + 1), s, size, COLOURS[col], "Bold", "mm")
    plate_screws(d, tab)


def shift_art(im):
    """Pan the painted artwork inside the pedal face.

    A hand-painted face is one flat image, so a control can land on the worst possible
    part of it - here the toggle sat exactly on the rat's eye and vanished. Rather than
    cover the art with a plate, move the art. The art is zoomed by just enough that it
    still bleeds to every edge after the pan, so no black strip opens up at the side.
    BG_ART_RECT = (x0, y0, x1, y1) is the painted area, BG_ART_PAN = (dx, dy) the move.
    """
    rect = getattr(layout, "BG_ART_RECT", None)
    dx, dy = getattr(layout, "BG_ART_PAN", (0, 0))
    if not rect or (dx == 0 and dy == 0):
        return im
    x0, y0, x1, y1 = rect
    w, h = x1 - x0, y1 - y0
    k = max((w + abs(dx)) / float(w), (h + abs(dy)) / float(h))
    bw, bh = int(round(w * k)), int(round(h * k))
    big = im.crop(rect).resize((bw, bh), Image.LANCZOS)
    # centre the zoom, then pan: dx < 0 moves the picture left, so the window moves right
    ox = (bw - w) // 2 - dx
    oy = (bh - h) // 2 - dy
    ox = max(0, min(bw - w, ox))
    oy = max(0, min(bh - h, oy))
    im.paste(big.crop((ox, oy, ox + w, oy + h)), (x0, y0))
    return im


def face_shadow(im):
    """Darken a horizontal strip of the pedal face.

    The toggle sits in the band between the display and the footswitch, which on a
    painted face is the busiest part of the artwork. A soft gradient there reads as
    the display bezel casting a shadow onto the face - it is symmetric, full width,
    and it leaves the artwork intact rather than covering it with a plate.
    FACE_SHADOW = (y0, y1, strength) in layout.py, or None.
    """
    band = getattr(layout, "FACE_SHADOW", None)
    if not band:
        return im
    y0, y1, strength = band
    feather_top, feather_bot = 14, 46
    col = Image.new("L", (1, H), 0)
    px = col.load()
    for y in range(H):
        if y < y0 - feather_top or y > y1 + feather_bot:
            a = 0.0
        elif y < y0:
            a = (y - (y0 - feather_top)) / float(feather_top)
        elif y <= y1:
            a = 1.0
        else:
            a = 1.0 - (y - y1) / float(feather_bot)
        px[0, y] = int(255 * strength * max(0.0, min(1.0, a)) ** 1.4)
    im.paste(Image.new("RGBA", (W, H), (4, 4, 6, 255)), (0, 0), col.resize((W, H)))
    return im


def draw_background(tab):
    # A finished background can be supplied instead of drawn - handy for trying a hand-painted
    # face without unpicking the generator. The controls still go on top at their real places,
    # which is the only way to judge one.
    override = os.environ.get("SKIN_BG") or getattr(layout, "BACKGROUND", None)
    if override and not os.path.isabs(override):
        cand = os.path.join(os.path.dirname(os.path.abspath(__file__)), override)
        if os.path.exists(cand): override = cand
    if override:
        im = face_shadow(shift_art(Image.open(override).convert("RGBA").resize((W, H), Image.LANCZOS)))
        # The painted file supplies the enclosure and the artwork; the generator still owns the
        # screen printing, so moving a control in layout.py moves its marking with it instead
        # of stranding it where it was painted.
        im = face_art(im)
        silkscreen(ImageDraw.Draw(im), tab)
        im.convert("RGB").save(os.path.join(OUT, tab["bg"]), optimize=True)
        return im
    im = Image.new("RGBA", (W, H), BG + (255,))
    art = backdrop()
    if art is not None: im.paste(art, (0, 0))
    d = ImageDraw.Draw(im)
    for title, (x, y, w, h), _ in tab["panels"]:
        if title is None: continue      # a Q-Link grouping only; nothing is drawn for it
        if getattr(layout, "PLATE", False):
            plate(im, (x, y, w, h))
            d = ImageDraw.Draw(im)
        else:
            rounded(d, (x, y, x + w - 1, y + h - 1), 10, fill=PANEL, outline=PANEL_EDGE, width=1)
        head, _, tail = title.partition("   ")
        text(d, (x + 46, y + 12), head, 28, GREEN, "Bold")      # x + 46: clear of the "Q" badge the MPC draws in the corner
        if tail:
            tw = d.textlength(head, font=font(28, "Bold"))
            text(d, (x + 46 + tw + 14, y + 20), tail, 19, MUTED)
    for ctl in tab["controls"]:
        kind = ctl[0]
        if kind == "note":
            _, s, x, y, size, col, weight, anchor = ctl
            text(d, (x, y), s, size, COLOURS[col], weight, anchor)
            continue
        if kind == "frame":
            _, s, x, y, w, h, size, col = ctl
            d.rectangle((x, y, x + w - 1, y + h - 1), outline=COLOURS[col], width=2)
            text(d, (x + w / 2, y + h / 2 + 1), s, size, COLOURS[col], "Bold", "mm")
            continue
        if kind in ("stomp", "toggle", "vfd"):
            continue
        if kind == "bezel":
            _, x, y, w, h = ctl
            # A metal surround round the glass. Against a dark painted face a plain recess is
            # invisible, and the display then reads as a hole rather than as a fitted window.
            fr = _c("bezel_face", (56, 58, 62))
            rounded(d, (x, y, x + w - 1, y + h - 1), 9, fill=fr,
                    outline=_c("bezel_edge", (148, 152, 158)), width=2)
            d.line((x + 9, y + 2, x + w - 10, y + 2), fill=(184, 188, 194))   # lit top edge
            d.line((x + 9, y + h - 3, x + w - 10, y + h - 3), fill=(24, 25, 27))
            i = 7
            rounded(d, (x + i, y + i, x + w - 1 - i, y + h - 1 - i), 5,
                    fill=VFD_BG, outline=(0, 0, 0), width=2)
            continue
        cap, pos, anchor = control_caption_pos(ctl)
        if cap: text(d, pos, cap, 17, MUTED, "SemiBold", anchor)
        if kind == "drop":
            _, _, x, y, w, h, _ = ctl
            rounded(d, (x, y, x + w - 1, y + h - 1), 7, fill=BOX, outline=BOX_EDGE, width=1)
            cx = x + w - 18
            d.polygon([(cx - 7, y + h / 2 - 5), (cx + 7, y + h / 2 - 5), (cx, y + h / 2 - 14)], fill=GREEN)
            d.polygon([(cx - 7, y + h / 2 + 5), (cx + 7, y + h / 2 + 5), (cx, y + h / 2 + 14)], fill=GREEN)
        elif kind == "box":
            _, _, x, y, w, h, _ = ctl
            rounded(d, (x, y, x + w - 1, y + h - 1), 7, fill=BOX, outline=BOX_EDGE, width=1)
            cx = x + w - 16
            d.polygon([(cx - 6, y + h / 2 - 5), (cx + 6, y + h / 2 - 5), (cx, y + h / 2 - 13)], fill=GREEN_DIM)
            d.polygon([(cx - 6, y + h / 2 + 5), (cx + 6, y + h / 2 + 5), (cx, y + h / 2 + 13)], fill=GREEN_DIM)
        elif kind in ("mat", "seed"):
            x, y, w, h = ctl[-4:]
            rounded(d, (x - 3, y - 3, x + w + 2, y + h + 2), 6, fill=BOX, outline=BOX_EDGE, width=1)
    im = face_shadow(shift_art(im))
    if getattr(layout, "FACE_ART", None):
        # The art goes down after the panel is drawn, so anything printed under it has to be
        # printed again - the same rule as a hand-painted face: a marking belongs to its
        # control, not to the paint.
        im = face_art(im)
        silkscreen(ImageDraw.Draw(im), tab)
    im.convert("RGB").save(os.path.join(OUT, tab["bg"]), optimize=True)
    return im

# ----------------------------------------------------------------------------- TUI.json
def obj(*pairs): return dict(pairs)
TRANSPARENT = obj(("version", 1), ("focussed", obj(("version", 1), ("colour", "00000000"), ("image", ""))),
                  ("unfocussed", obj(("version", 1), ("colour", "00000000"), ("image", ""))))

def bounds(rect, focus="No", show="Show", when="Always", invalid=None):
    b = obj(("version", 2 if invalid else 1), ("acceptsHWFocus", focus), ("showWhenDataModelInvalid", show),
            ("whenVisible", when), ("boundsType", "Absolute"), ("bounds", "%d %d %d %d" % tuple(rect)))
    if invalid: b["additionalInvalidatingHandles"] = invalid
    return b

def entry(name, typ, data, rect, remap=(), **kw):
    return obj(("version", 2),
               ("componentData", obj(("version", 1), ("name", name), ("type", typ), ("data", data))),
               ("handle remapping", obj(("version", 1), ("map", [obj(("key", k), ("value", v)) for k, v in remap]))),
               ("bounds", bounds(rect, **kw)))

def action(on, handler, extra=""):
    return obj(("version", 1), ("onAction", on), ("handler", handler), ("handleName", "Data"), ("additionalData", extra))

def style(size, colour, just, weight="Regular"):
    return obj(("version", 1), ("font", obj(("version", 1), ("name", "Titillium Web"), ("style", weight), ("height", float(size)))),
               ("colour", argb(colour)), ("justification", just), ("case", "Original"))

def focus_entry(w, h):
    return entry("focus", "Focus", obj(("version", 1), ("backgroundColour", "19ffffff"), ("outlineColour", argb(GREEN)),
                                       ("backgroundInset", 2.0), ("outlineThickness", 1.0)), (0, 0, w, h), when="WhenFocussed")

def component(actions, children):
    return obj(("version", 2), ("actions", actions), ("backgroundData", TRANSPARENT), ("ignoreMousePresses", False),
               ("disableCoarseDataWheel", False), ("componentsData", children))

SAMPLE_FILES = []
DEFS = {}       # component name -> definition (made on demand, one per distinct size)
def use(name, make):
    if name not in DEFS: DEFS[name] = make()
    return name

def value_label(rect, size=29, just="horizontallyCentred verticallyCentred"):
    return entry("value", "Label", obj(("version", 1), ("textStyle", style(size, WHITE, just)), ("type", "Value"), ("handleName", "Data")), rect)
def knob_comp(cw, size, bipolar):
    """A knob. BARE_KNOBS drops the caption strip and the numeric readout.

    A pedal has neither: the marking is silkscreened on the enclosure and the setting is
    read off the pointer. Here the display names the control and shows its value while it
    is being turned, so the numbers under the dial were saying it twice - and the strip
    they occupied is what the top-mounted toggle needed.
    """
    ov = "knob overlay bipolar" if bipolar else "knob overlay"
    cap = 0 if BARE else CAP_H
    h = cap + size + (0 if BARE else VAL_H)
    items = [focus_entry(cw, h),
             entry("knob", "Knob", obj(("version", 2), ("knobType", "FilmStrip"),
                                       ("filmStrip", "knob_%s_%d.png" % ("bi" if bipolar else "uni", size)),
                                       ("numFrames", KNOB_FRAMES), ("invert", False), ("handleName", "Data")),
                   ((cw - size) // 2, cap, size, size))]
    if not BARE:
        items.append(value_label((0, cap + size, cw, VAL_H)))
    return use("knob%s%s_%d_%d" % ("Bare" if BARE else "", "Bi" if bipolar else "", cw, size),
               lambda: component([action("Mouse Down", "Q-Link"),
                                  action("Double Click", "Show Overlay", ov),
                                  action("Enter Pressed", "Show Overlay", ov)], items))

def fader_comp(cw):
    h = CAP_H + FADER_H + VAL_H
    return use("fader_%d" % cw, lambda: component(
        [action("Mouse Down", "Q-Link"), action("Double Click", "Show Overlay", "knob overlay"), action("Enter Pressed", "Show Overlay", "knob overlay")],
        [focus_entry(cw, h),
         entry("fader", "Knob", obj(("version", 2), ("knobType", "FilmStrip"), ("filmStrip", ""), ("numFrames", 127),
                                    ("invert", False), ("handleName", "Data")), ((cw - FADER_W) // 2, CAP_H, FADER_W, FADER_H)),
         value_label((0, CAP_H + FADER_H, cw, VAL_H))]))

def drop_comp(w, h):
    # A list selector. The MPC's MenuOverlay opens with an empty list for these parameters on
    # hardware (title right, no entries), so there is no pop-up: the box shows the current name
    # and is dragged up / down, or stepped with the data wheel or its Q-Link knob. Same widget
    # as the number boxes, which is known to work.
    return use("drop_%d_%d" % (w, h), lambda: component(
        [action("Mouse Down", "Q-Link")],
        [focus_entry(w, h),
         entry("name", "Knob", obj(("version", 4), ("knobType", "ValueSlider"),
                                   ("textStyle", style(31, WHITE, "horizontallyCentred verticallyCentred")),
                                   ("dragOrientation", "Vertical"), ("handleName", "Data")), (0, 0, w - 30, h))]))

def box_comp(w, h, discrete):
    acts = [action("Mouse Down", "Q-Link")]
    if not discrete: acts += [action("Double Click", "Show Overlay", "knob overlay bipolar"), action("Enter Pressed", "Show Overlay", "knob overlay bipolar")]
    return use("box%s_%d_%d" % ("D" if discrete else "", w, h), lambda: component(
        acts,
        [focus_entry(w, h),
         entry("number", "Knob", obj(("version", 4), ("knobType", "ValueSlider"),
                                     ("textStyle", style(min(40, h - 22), WHITE, "horizontallyCentred verticallyCentred", "SemiBold")),
                                     ("dragOrientation", "Vertical"), ("handleName", "Data")), (0, 0, w - 26, h))]))

def radio_comp(key, n, bw, bh, gap, vertical):
    def make():
        kids = [focus_entry(*((bw, n * bh + (n - 1) * gap) if vertical else (n * bw + (n - 1) * gap, bh)))]
        for i in range(n):
            x, y = (0, i * (bh + gap)) if vertical else (i * (bw + gap), 0)
            kids.append(entry("button %d" % i, "Button", obj(("version", 2), ("onImage", "btn_%s_%d_on.png" % (key, i)), ("offImage", "btn_%s_%d_off.png" % (key, i)),
                                                              ("buttonId", i), ("numButtonsInGroup", n), ("handleName", "Data"), ("gestureBehaviour", "Instant")), (x, y, bw, bh)))
        return component([action("Mouse Down", "Q-Link")], kids)
    return use("radio_" + key, make)

def radio_key(param):
    k = param.lower().replace(" ", "_").replace(">", "_")
    if k.endswith("_shape") and k.startswith("o"): k = "wave"     # the two oscillators share their buttons
    return k

def slot(param, comp, rect):
    return entry(param, comp, obj(("version", 1), ("handleName", "Data")), rect, remap=[("Data", "Parameter %d" % idx(param))], focus="Yes", show="Hide")

def tab_entries(tab):
    out = [entry("background", "Image", obj(("version", 2), ("imageType", "Regular"), ("colour", "0"), ("image", tab["bg"])), (0, 0, W, H))]
    for c in tab["controls"]:
        kind = c[0]
        if kind == "knob":
            _, p, x, y, cw, size, _ = c
            out.append(slot(p, knob_comp(cw, size, is_bipolar(p)), (x, y, cw, KCAP + size + KVAL)))
        elif kind == "fader":
            _, p, x, y, cw, _ = c
            out.append(slot(p, fader_comp(cw), (x, y, cw, CAP_H + FADER_H + VAL_H)))
        elif kind == "drop":
            _, p, x, y, w, h, _ = c
            out.append(slot(p, drop_comp(w, h), (x, y, w, h)))
        elif kind == "box":
            _, p, x, y, w, h, _ = c
            out.append(slot(p, box_comp(w, h, steps(p) is not None), (x, y, w, h)))
        elif kind == "radio":
            _, p, x, y, bw, bh, gap, labels, _, vertical = c
            n = len(labels)
            size = (bw, n * bh + (n - 1) * gap) if vertical else (n * bw + (n - 1) * gap, bh)
            out.append(slot(p, radio_comp(radio_key(p), n, bw, bh, gap, vertical), (x, y) + size))
        elif kind == "vfd":
            # One film strip per character cell, each holding a glyph index. ui-reference 6.5.
            _, _, x, y, cols, rows = c
            for r in range(rows):
                for col in range(cols):
                    i = r * cols + col
                    out.append(entry("cell%d" % i, "Image",
                                     obj(("version", 2), ("imageType", "FilmStrip"), ("colour", "0"),
                                         ("image", "vfd.png"), ("numFrames", 64),
                                         ("handleName", "Parameter %d" % idx("Cell %d" % i))),
                                     (x + col * layout.VFD_CW, y + r * layout.VFD_CH,
                                      layout.VFD_CW, layout.VFD_CH)))
        elif kind == "toggle":
            _, p, x, y, w, h, _labels = c[:7]
            out.append(entry("toggle", "Button",
                             obj(("version", 2), ("onImage", "toggle_on.png"), ("offImage", "toggle_off.png"),
                                 ("buttonId", 1), ("numButtonsInGroup", 1),
                                 ("handleName", "Parameter %d" % idx(p)), ("gestureBehaviour", "Instant")),
                             (x, y, w, h), focus="Yes"))
        elif kind == "stomp":
            # One button, numButtonsInGroup 1 and buttonId 1: a tap flips the parameter between
            # its ends and the lit image shows while it is on. ui-reference 6.4.
            _, p, x, y, w, h = c
            out.append(entry("stomp", "Button",
                             obj(("version", 2), ("onImage", "stomp_on.png"), ("offImage", "stomp_off.png"),
                                 ("buttonId", 1), ("numButtonsInGroup", 1),
                                 ("handleName", "Parameter %d" % idx(p)), ("gestureBehaviour", "Instant")),
                             (x, y, w, h), focus="Yes"))
        elif kind in ("curve", "grid"):
            _, p, x, y, w, h = c
            frames = 4 if kind == "curve" else 32
            img = "curves.png" if kind == "curve" else "grids.png"
            out.append(entry(kind, "Image", obj(("version", 2), ("imageType", "FilmStrip"), ("colour", "0"), ("image", img),
                                                ("numFrames", frames), ("handleName", "Parameter %d" % idx(p))), (x, y, w, h)))
    return out

# The three overlay definitions follow docs/ui-reference.md 6.9 - 6.11 to the letter: transparent
# backdrop ("0") and an overlay child that accepts focus. (An opaque backdrop / non-focusable child
# gave a blank menu on hardware.) They need two "version" keys in a row, which json.dumps cannot write.
def overlay(typ, first_version, extra, bg):
    return ('{"version": 2, "actions": [], "backgroundData": {"version": 1, "focussed": {"version": 1, "colour": "%s", "image": ""}, '
            '"unfocussed": {"version": 1, "colour": "%s", "image": ""}}, "ignoreMousePresses": true, "disableCoarseDataWheel": false, '
            '"componentsData": [{"version": 2, "componentData": {"version": 1, "name": "overlay", "type": "%s", "data": {"version": %d, "version": 1, '
            '"actions": [{"version": 1, "onAction": "Focus Lost", "handler": "Focus Lost", "handleName": "Focus Lost", "additionalData": ""}], %s"handleName": "Data"}}, '
            '"handle remapping": {"version": 1, "map": []}, "bounds": {"version": 1, "acceptsHWFocus": "Yes", "showWhenDataModelInvalid": "Show", '
            '"whenVisible": "Always", "boundsType": "Absolute", "bounds": "0 0 1280 800"}}]}') % (bg, bg, typ, first_version, extra)

def write_tui():
    tabs = []
    for tab in TABS:
        root = obj(("version", 2), ("actions", []),
                   ("backgroundData", obj(("version", 1), ("focussed", obj(("version", 1), ("colour", argb(BG)), ("image", ""))),
                                          ("unfocussed", obj(("version", 1), ("colour", argb(BG)), ("image", ""))))),
                   ("ignoreMousePresses", False), ("disableCoarseDataWheel", False), ("componentsData", tab_entries(tab)))
        tabs.append(obj(("version", 1), ("tabName", tab["name"]), ("fnKeyIndex", tab["fn"]), ("fnKeySubIndex", 0), ("componentDefinition", root),
                        ("qlinkBoundsData", ["%d %d %d %d" % r for _, r, _ in tab["panels"]])))
    knob_extra = '"overlayType": "Knob With Header", "scaleType": "Linear", "polarityType": "%s", "showMinusSign": true, '
    raw = {"@@KNOB@@": overlay("KnobOverlay", 2, knob_extra % "Unipolar", "0"),
           "@@KNOBBI@@": overlay("KnobOverlay", 2, knob_extra % "Bipolar", "0"),
           }
    defs = [obj(("key", k), ("value", v)) for k, v in DEFS.items()]
    defs += [obj(("key", "knob overlay"), ("value", "@@KNOB@@")), obj(("key", "knob overlay bipolar"), ("value", "@@KNOBBI@@"))]
    repl = [obj(("key", "Parameter %d" % p["index"]), ("value", steps(p["name"]))) for p in P if steps(p["name"])]
    page = obj(("pageData", obj(("version", 1),
                                ("componentDefinitions", obj(("version", 2), ("importFiles", []), ("localComponentDefinitions", defs))),
                                ("replacementStrings", repl),
                                ("info", obj(("version", 1), ("type", "CompleteDescription"))),
                                ("tabs", tabs))))
    s = json.dumps(page, indent=1)
    for k, v in raw.items():
        assert s.count('"%s"' % k) == 1
        s = s.replace('"%s"' % k, v)
    open(os.path.join(OUT, "TUI.json"), "w").write(s + "\n")
def write_qlinks():
    maps = []
    for tab in TABS:
        q = {n: -1 for n in range(1, 17)}
        for c, (_, _, names) in enumerate(tab["panels"]):          # panel c = knob column c, top to bottom
            for r, name in enumerate(names): q[13 + c - 4 * r] = idx(name)
        maps.append(obj(("Tab", tab["fn"] + 1), ("SubTab", 1), ("Bank Direction", "Column"),
                        ("Q-Links", obj(*[("Q-Link %d" % n, q[n]) for n in range(1, 17)]))))
    # Program-mode knobs: the pedal has four controls, so they take the first column and the
    # rest of the bank stays empty rather than being padded with something invented.
    prog = [n for _, _, names in TABS[0]["panels"] for n in names]
    pq = {n: -1 for n in range(1, 17)}
    for i, name in enumerate(prog[:16]): pq[13 + (i // 4) - 4 * (i % 4)] = idx(name)
    doc = obj(("version", 4), ("info", obj(("version", 1), ("type", "CompleteDescription"))),
              ("Screen Mode Q-Links", obj(("version", 4), ("map", maps))),
              ("Program Mode Q-Links", obj(*[("Q-Link %d" % n, pq[n]) for n in range(1, 17)])))
    json.dump(doc, open(os.path.join(OUT, "Q-Links.json"), "w"), indent=1)

# ----------------------------------------------------------------------------- preview
def preview(tab, bg, out_dir):
    """Roughly what the MPC should draw for this page with every parameter at its default."""
    im = bg.copy()
    d = ImageDraw.Draw(im)
    strips = {n: Image.open(os.path.join(OUT, n)).convert("RGBA") for n in os.listdir(OUT) if n.startswith(("knob_", "fader_"))}
    def shown(p):
        st = steps(p)
        pp = BYNAME[p]
        return st[int(round(pp["default"] * (len(st) - 1)))] if st else pp["display"]
    for c in tab["controls"]:
        kind, p = c[0], c[1]
        if kind in ("note", "frame", "bezel", "badge"): continue
        v = BYNAME[p]["default"]
        if kind == "knob":
            _, _, x, y, cw, size, _ = c
            s = strips["knob_%s_%d.png" % ("bi" if is_bipolar(p) else "uni", size)]
            f = int(round(v * (KNOB_FRAMES - 1))); fw = s.width
            im.alpha_composite(s.crop((0, f * fw, fw, f * fw + fw)), (x + (cw - size) // 2, y + KCAP))
            if not BARE:
                text(d, (x + cw / 2, y + KCAP + size + VAL_H / 2), shown(p), 24 if cw >= 140 else 20, WHITE, "Regular", "mm")
        elif kind == "fader":
            _, _, x, y, cw, _ = c
            f = int(round(v * 126))
            im.alpha_composite(strips["fader_v.png"].crop((0, f * FADER_H, FADER_W, (f + 1) * FADER_H)), (x + (cw - FADER_W) // 2, y + CAP_H))
            text(d, (x + cw / 2, y + CAP_H + FADER_H + VAL_H / 2), shown(p), 24, WHITE, "Regular", "mm")
        elif kind == "drop":
            _, _, x, y, w, h, _ = c
            text(d, (x + (w - 30) / 2, y + h / 2), shown(p), 26, WHITE, "Regular", "mm")
        elif kind == "box":
            _, _, x, y, w, h, _ = c
            text(d, (x + (w - 26) / 2, y + h / 2), shown(p), min(40, h - 22), WHITE, "SemiBold", "mm")
        elif kind == "radio":
            _, _, x, y, bw, bh, gap, labels, _, vertical = c
            sel = int(round(v * (len(labels) - 1)))
            for i in range(len(labels)):
                b = Image.open(os.path.join(OUT, "btn_%s_%d_%s.png" % (radio_key(p), i, "on" if i == sel else "off"))).convert("RGBA")
                im.alpha_composite(b, (x, y + i * (bh + gap)) if vertical else (x + i * (bw + gap), y))
        elif kind == "vfd":
            _, _, x, y, cols, rows = c
            strip = Image.open(os.path.join(OUT, "vfd.png")).convert("RGBA")
            # What the preview shows in the display. Per-pedal, so a new skin does not
            # advertise the last one's name.
            demo = getattr(layout, "VFD_DEMO", "")
            demo = demo.ljust(cols * rows)
            for r in range(rows):
                for col in range(cols):
                    ch = demo[r * cols + col] if r * cols + col < len(demo) else " "
                    g = max(0, min(63, ord(ch) - 0x20))
                    im.alpha_composite(strip.crop((0, g * layout.VFD_CH, layout.VFD_CW,
                                                   (g + 1) * layout.VFD_CH)),
                                       (x + col * layout.VFD_CW, y + r * layout.VFD_CH))
        elif kind == "toggle":
            _, _, x, y, w, h, _l = c[:7]
            b = Image.open(os.path.join(OUT, "toggle_%s.png" % ("on" if v >= 0.5 else "off"))).convert("RGBA")
            im.alpha_composite(b, (x + (w - b.width) // 2, y + (h - b.height) // 2))
        elif kind == "stomp":
            _, _, x, y, w, h = c
            b = Image.open(os.path.join(OUT, "stomp_%s.png" % ("on" if v >= 0.5 else "off"))).convert("RGBA")
            im.alpha_composite(b, (x, y))
        elif kind in ("curve", "grid"):
            _, p, x, y, w, h = c
            pp = BYNAME[p]
            n = len(pp["choices"]) if pp["choices"] else len(INT_STEPS.get(p, [1]))
            fr = int(round(pp["default"] * (n - 1)))
            img = Image.open(os.path.join(OUT, "curves.png" if kind == "curve" else "grids.png")).convert("RGBA")
            im.alpha_composite(img.crop((0, fr * DISP_H, DISP_W, (fr + 1) * DISP_H)).resize((w, h), Image.BILINEAR), (x, y))
    _, (x, y, w, h), _ = tab["panels"][0]                    # the Q-Link focus box, as the MPC draws it
    d.rounded_rectangle((x, y, x + w - 1, y + h - 1), radius=4, outline=(255, 150, 40), width=1)
    im.convert("RGB").save(os.path.join(out_dir, "preview_%d_%s.png" % (tab["fn"] + 1, tab["name"].lower())))

# ----------------------------------------------------------------------------- main
def main():
    global FONT_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts")
    ap.add_argument("--preview")
    a = ap.parse_args()
    FONT_DIR = a.fonts
    os.makedirs(OUT, exist_ok=True)
    for f in os.listdir(OUT):
        if f.endswith((".png", ".json")): os.remove(os.path.join(OUT, f))
    for size, bi in sorted({(c[5], is_bipolar(c[1])) for t in TABS for c in t["controls"] if c[0] == "knob"}):
        knob_strip(os.path.join(OUT, "knob_%s_%d.png" % ("bi" if bi else "uni", size)), size, KNOB_FRAMES, bi)
    # No faders on this one, so no film strip for them: it would be 178 KB of nothing.
    for t in TABS:
        for c in t["controls"]:
            if c[0] == "stomp":
                stomp_images(os.path.join(OUT, "stomp_%s.png"), c[4], c[5])
            if c[0] == "toggle":
                toggle_images(os.path.join(OUT, "toggle_%s.png"), c[4], c[5], c[6],
                              c[7] if len(c) > 7 else "slide", c[8] if len(c) > 8 else None)
            if c[0] == "vfd":
                vfd_strip(os.path.join(OUT, "vfd.png"), layout.VFD_CW, layout.VFD_CH)
    done = set()
    for tab in TABS:
        for c in tab["controls"]:
            if c[0] == "radio" and radio_key(c[1]) not in done:
                done.add(radio_key(c[1]))
                for i, lab in enumerate(c[7]): button_images(os.path.join(OUT, "btn_%s_%d" % (radio_key(c[1]), i)), c[4], c[5], lab)
    bgs = [draw_background(t) for t in TABS]
    write_tui()           # (fills DEFS as it goes, so the pages are built before the definitions are written)
    write_qlinks()
    if a.preview:
        os.makedirs(a.preview, exist_ok=True)
        for t, bg in zip(TABS, bgs): preview(t, bg, a.preview)
    total = sum(os.path.getsize(os.path.join(OUT, f)) for f in os.listdir(OUT))
    print("skin written: %d files, %.1f MB on disk, %d component definitions" % (len(os.listdir(OUT)), total / 1e6, len(DEFS)))

if __name__ == "__main__":
    main()
