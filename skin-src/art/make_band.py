#!/usr/bin/env python3
"""Builds the pedal's graphic band from the source picture.

The source has the smoke, the drifting eyes and the purple wisps that suit this pedal, and down
the middle of it a plant and two spark plugs that do not. Rather than paint them out, the band
is built from a clean strip of the left side and its mirror image. Three things fall out of
that for free: no plant, a symmetric face, and a seam down the exact centre - which is where
the footswitch sits, so it is never seen.

The strip starts at x=60 rather than x=0 so that the big eye lands away from the seam. Mirrored
from the very edge it ends up beside its own reflection in the middle of the pedal; from 60 it
lands either side of the footswitch instead, which is what we want it to do.
"""
import os
from PIL import Image, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
STRIP = (60, 516, 330, 768)        # left, top, right, bottom in the source

src = Image.open(os.path.join(HERE, "wraith_smoke.jpg")).convert("RGB")
left = src.crop(STRIP)
band = Image.new("RGB", (left.width * 2, left.height))
band.paste(left, (0, 0))
band.paste(ImageOps.mirror(left), (left.width, 0))
band.save(os.path.join(HERE, "wraith_band.png"))
print("wraith_band.png", band.size)
