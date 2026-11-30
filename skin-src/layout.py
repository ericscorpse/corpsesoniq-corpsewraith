#!/usr/bin/env python3
"""Corpsewraith's screen: one page, laid out as the pedal is.

Four knobs in a row, a display, a footswitch. The original prints three rows of legends around
its two middle knobs - PITCH A / PITCH B, F.BACK / PITCH, F.BACK / D.TIME - because those knobs
mean different things in each of the eleven modes and the box has no way to tell you which. It
even shipped with a paper mode label to stick on. The display does that job here, so the panel
only has to name the knobs; the small grey lines under the two control knobs are kept because
they are the pedal's signature, and because they say at a glance what the knob can become.

THEME is read by make_skin.py. Everything it draws takes its colours from here, so a new pedal
is a new palette and a new page rather than a new drawing program.

Control kinds:
  ("knob",   param, x, y, cell_w, size, caption)   caption "" to leave it off
  ("frame",  text, x, y, w, h, size, colour)       a boxed word printed on the panel
  ("note",   text, x, y, size, colour, weight, anchor)
  ("bezel",  x, y, w, h)                           a recessed window for the display
  ("vfd",    first_param, x, y, cols, rows)        a character display, one parameter per cell
  ("stomp",  param, x, y, w, h)                    footswitch: one button, tap to toggle
  ("toggle", param, x, y, w, h, [off_label, on_label])    a two-position switch
"""

W, H = 1280, 628
CAP_H = 24
VAL_H = 30
FADER_W, FADER_H = 56, 160          # unused here; the skin generator expects them

# --------------------------------------------------------------------------------- the theme
# Full screen: the artwork is the panel, so there is no enclosure to draw and no silkscreen on
# it. Every label the old layout printed is now the display's job - turn a control and it names
# itself. That is the one thing this hardware has that the original did not, and once you lean
# on it the face can be left alone.
THEME = {
    "bg":         (10, 10, 11),
    "white":      (242, 244, 246),
    "muted":      (168, 172, 178),
    "accent":     (228, 231, 236),
    "accent_dim": (120, 124, 130),
    "accent_dark": (52, 54, 58),
    "amber":      (255, 214, 64),
    "lamp":       (255, 72, 64),
    # Moog-style knobs: matte black skirt, brushed aluminium disc.
    "knob_skirt_lo": (15, 15, 17),
    "knob_skirt_hi": (108, 110, 115),
    "knob_disc_lo":  (96, 99, 104),
    "knob_disc_hi":  (248, 250, 252),
    # kept so the chrome style still works if a later skin wants it
    "knob_ring_lo": (34, 36, 38), "knob_ring_hi": (242, 246, 250),
    "knob_cap_lo": (24, 25, 27),  "knob_cap_hi": (104, 108, 114),
    "arc": (206, 42, 46), "arc_dim": (44, 30, 32),
    "knob_face":  (30, 32, 31), "knob_inner": (20, 22, 21), "knob_ring": (128, 138, 130),
    "panel":      (20, 20, 22), "panel_edge": (104, 107, 112),
    "bezel_face": (56, 58, 62),
    "bezel_edge": (150, 154, 160),
    # A red LED matrix rather than the green VFD. Against a black-and-white plate the green
    # was the only colour on the panel and read as borrowed from another box; red ties the
    # display to the pilot lamp and to the artwork.
    "vfd_on":     (255, 58, 44),
    "vfd_off":    (54, 14, 11),
    "vfd_bg":     (13, 4, 3),
}

PLATE = False           # the artwork already is a plate, with its own border and screws
KNOB_STYLE = "moog"
KNOB_ARC = False        # a Moog knob has no ring; the pointer and the display carry the value
BARE_KNOBS = True

# The finished face, painted over the generator's canvas: Eric added the knob legends in
# GIMP at final size, so nothing here is resampled. The bezel is still drawn on top by the
# silkscreen pass and lands on the one he painted, which is where it was rendered from.
BACKGROUND = "art/wraith_face.png"

KNOB = 112
CELL = 140

# The art is black from about y=25 to y=300 across the full width, and the skeleton lies below
# that. Everything goes in the black, so nothing is ever placed over the drawing.
ROW_Y   = 38
VFD_COLS, VFD_ROWS = 12, 2
VFD_CW, VFD_CH = 32, 46
# What the preview puts on the display; the plugin writes the real thing at run time.
VFD_DEMO = "CORPSEWRAITH" + "PS SLOW" + " " * 2 + "M06"
VFD_W   = VFD_COLS * VFD_CW
BEZ_W   = VFD_W + 36
BEZ_X   = (W - BEZ_W) // 2
BEZ_H   = VFD_ROWS * VFD_CH + 24

# Two knobs either side of the display, mirrored about the centre line.
COL = [120, 272, W - 272 - CELL, W - 120 - CELL]

SW_W, SW_H = 146, 152
SW_X = (W - SW_W) // 2


def pedal_tab():
    t = {"name": "WRAITH", "fn": 0, "bg": "bg_pedal.png", "panels": [], "controls": []}
    c = t["controls"]

    # Both panels are Q-Link banks only. With a title they would draw an enclosure over the
    # artwork; with None nothing is drawn and the face stays as painted.
    t["panels"].append((None, (0, 0, W, H), ["Balance", "Control 1", "Control 2", "Mode"]))
    t["panels"].append((None, (0, 0, W, H), ["Pedal", "Expression"]))

    c += [("knob", "Balance",   COL[0], ROW_Y, CELL, KNOB, ""),
          ("knob", "Control 1", COL[1], ROW_Y, CELL, KNOB, ""),
          ("knob", "Control 2", COL[2], ROW_Y, CELL, KNOB, ""),
          ("knob", "Mode",      COL[3], ROW_Y, CELL, KNOB, "")]

    c.append(("bezel", BEZ_X, ROW_Y - 10, BEZ_W, BEZ_H + 12))
    c.append(("vfd", "Cell 0", BEZ_X + 18, ROW_Y + 6, VFD_COLS, VFD_ROWS))

    c.append(("stomp", "Pedal", SW_X, ROW_Y + BEZ_H + 16, SW_W, SW_H))
    return t


def tabs():
    return [pedal_tab()]


TABS = tabs()


def int_steps():
    """Mode is a choice parameter, so the generator already knows its eleven detents, and the
    pitch knobs are continuous pots whose detents live in the plugin."""
    return {}


def is_bipolar(name):
    return False
