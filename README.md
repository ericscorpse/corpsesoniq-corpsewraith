# Corpsewraith

A pitch shifter and delay for the Akai MPC, after the 1994 compact that put both in one box.
Eleven modes on one rotary, a balance control, and two knobs whose job changes with the mode.

![Corpsewraith on an MPC One](docs/on-hardware.png)

Running on an MPC One, with the easter egg part way through its scroll.


Built with the MPC Plugin Builder SDK. 32-bit and 64-bit ARM, so it runs on an MPC One as well
as on the Gen 2 machines.

---

## Three numbers from the service notes

The 1994 service notes give away more than the panel does, and three lines of the parts list
set the shape of the whole engine:

| part | what it means |
| --- | --- |
| MA-506 24.576 MHz crystal | divided by 768, a **32 kHz** sample rate |
| M5M44256BJ-8, one 1 Mbit DRAM | **65536 samples** at 16 bits, and not one more |
| 65536 / 32000 | **2.048 s** — and the longest delay mode on the panel stops at 2.000 s |

That last line is the giveaway. The delay memory is exactly one DRAM of 16-bit samples with
nothing to spare, which is why the longest mode stops where it does. This engine uses exactly
that: a 65536-entry `int16` buffer written and read at 32 kHz whatever rate the host runs at.
The quantisation and the band limit are not effects layered on top, they are what the hardware
is. Two NJM2100 duals do the anti-alias and reconstruction filtering on the real board, so it is
a handful of poles rather than a brick wall — it does alias a little above 16 kHz, and that is
part of its voice.

Measured, host at 48 kHz: flat to 5 kHz, −3 dB at 10 kHz, −32 dB at 15 kHz, −69 dB at 19 kHz.

---

## The modes

| # | mode | Control 1 | Control 2 |
| --- | --- | --- | --- |
| 1 | Delay 32–125 ms | F.BACK | D.TIME |
| 2 | Delay 125–500 ms | F.BACK | D.TIME |
| 3 | Delay 0.5–2.0 s | F.BACK | D.TIME |
| 4 | Detune | F.BACK | PITCH, ±30 cents |
| 5 | Pitch ±2 oct, fast | F.BACK | PITCH |
| 6 | Pitch ±2 oct, slow | F.BACK | PITCH |
| 7 | Pitch ±2 oct, inverse | F.BACK | PITCH |
| 8 | Dual: detune + detune | PITCH A | PITCH B |
| 9 | Dual: detune + pitch | PITCH A | PITCH B |
| 10 | Dual: pitch + pitch | PITCH A | PITCH B |
| 11 | Expression, A → B | PITCH A | PITCH B |

The original prints three rows of legends around those two knobs and shipped with a paper mode
label to stick on the enclosure, because there is no other way for it to tell you which row is
live. The display does that job here: turn a knob and it names what that knob currently is.

**Feedback runs into the shifter**, not just the delay, which is the whole character of this
pedal: in modes 4–7 every repeat is shifted again, so the echoes climb or fall away from the
note. That is the cascade people buy these for. The dual modes have no feedback at all — on the
panel both knobs are pitches there, so there is nothing left to set it with. That is not a
simplification, it is what the panel says.

**The outputs are not the same signal.** In modes 8–11 voice A goes to output A and voice B to
output B; everywhere else both carry the same mix. Here that is left and right.

The pitch knob clicks through 27 positions: two octaves down, every semitone across an octave
either side of unison, then two octaves up. The manual calls these 26 steps, counting intervals
across the chromatic span rather than detents, with the two octave jumps as the endpoints.

---

## How the shifting is done

A two-tap crossfaded delay line, which is what a gate array with one DRAM can actually do: a
read pointer drifting against the write pointer at the pitch ratio, wrapping when it reaches the
end of its window.

Two things had to be got right, and both were found by measuring rather than by reasoning.

**One tap, not two overlapping.** The obvious construction holds two taps half a window apart
under a Hann crossfade. Because their delays differ by a fixed half window that is a fixed comb,
and measured on a 440 Hz target the null landed straight through the carrier: the shifted
fundamental disappeared and left a doublet either side of it. The tap now runs alone almost all
the time and crossfades only over a short splice when it wraps.

**The grain length is jittered.** Each wrap jumps the read pointer by a whole window, which
advances the output's phase by whatever fraction of a cycle that distance happens to be. With a
fixed window it is the same fraction every time, so the jumps accumulate into a real pitch
error — +26 cents at an octave down — and because it moves with the input frequency it cannot
even be trimmed out. Jittering the window per grain scatters the jumps instead of stacking them.

Measured through the finished plugin, 220 Hz in, mode 6:

| interval | error | | interval | error |
| --- | --- | --- | --- | --- |
| −24 st | +7.9 ¢ | | +4 st | +6.4 ¢ |
| −12 st | −9.3 ¢ | | +7 st | +9.5 ¢ |
| −7 st | −11.1 ¢ | | +12 st | +17.6 ¢ |
| −5 st | +12.5 ¢ | | +24 st | +0.9 ¢ |
| unison | +0.1 ¢ | | | |

Window length is the whole difference between the panel's **fast** and **slow**: 12 ms against
100 ms. Short windows track transients and warble on big intervals, long windows are accurate
and smear. It is why the manual says fast is "best used when you want to have the sound shifted
only slightly", and why turning mode 5 up to a large interval gives the ring-modulated sound the
manual suggests as a trick. **Inverse** retreats the tap at (1 + ratio) instead, which plays
each grain backwards at the shift speed.

Delay times are exact at every setting. Turning D.TIME glides rather than jumping, so the
repeats bend the way a delay with a moving read pointer should.

---

## Trails, and the footswitch

Switching the pedal out does not stop the engine, it stops feeding it: whatever is already in
memory carries on decaying through the loop. The original is liked for exactly this, and it is
the reason the plugin declares a tail to the host.

## The expression jack

Mode 11 sweeps between the Pitch A and Pitch B settings. There is no jack to plug a pedal into
here, so it is a parameter — reachable from a Q-Link, and it also answers **MIDI CC 11**, which
is what an expression pedal sends. The sweep interpolates in semitones rather than in ratio,
which is what makes it sound even end to end.

## Cost

0.64% of one desktop core, stereo, at a 256-frame block — about a quarter of what Corpsegnawer
costs, and comfortably inside one MPC One core.

---

## What is not modelled

- The CHECK indicator's battery-check duty. There is no battery.
- The input impedance and the buffered bypass. A plugin has neither.
- The exact curve of the dual-gang balance pot; it crossfades linearly here.
- The gate array itself. `TC25SC080AU-104` is undocumented, so the shifter is built from what
  that hardware could plausibly do with one DRAM, not from its actual microcode.

## Known inference

The service notes do not say what each knob does in each mode, and the owner's manual pages
that would settle it are not legible in the scan. The panel has three legend rows around two
knobs and the mode chart underneath has three groups, which maps them one to one — and the
PS-2's documentation describes its F.Back knob as controlling repeats *or* warping the octave
depending on mode. Feedback in the single pitch modes follows from that. It matches how these
pedals are described in use, but it is an inference, and worth checking against a real unit.

## The face

The graphic on the lower half is built from a supplied picture by `skin-src/art/make_band.py`.
The source has the smoke, the drifting eyes and the purple wisps that suit this pedal, and down
the middle of it a plant and two spark plugs that do not. Rather than paint those out, the band
is a clean strip of the left side and its mirror image, which gets three things at once: no
plant, a symmetric face, and a seam down the exact centre - where the footswitch sits, so it is
never seen. The strip starts 60 px in rather than at the edge so the big eye lands either side
of the footswitch instead of beside its own reflection in the middle.

`FACE_ART` in the layout drops an image into any rectangle of the enclosure, cover-fitting it
so the rectangle is always filled, with an optional dim and a feathered top edge. It is not the
same as `BACKGROUND`, which hands the whole face over to a finished image the way Corpsegnawer's
hand-painted one does. Either way the generator prints the silkscreen on top afterwards, so a
marking stays with its control rather than being stranded where it was painted.

## Installing

Copy the plugin folder into a `VST2 Plugins` folder on a drive. The zip attached to each release
contains both arm32 and arm64 builds, so it runs on Gen1 and Gen2 hardware.

Needs MPC OS 3.10.1 or later, with External plugin support switched on under
Preferences → Enhancements (Beta).

## Building

This is a plugin for [Akai's MPC Plugin SDK](https://github.com/akaipro/mpc-plugin-builder-sdk).
The SDK holds the build scripts; this repository holds only the plugin. To build it, put this
folder inside a checkout of the SDK and build from the SDK's root:

```
git clone https://github.com/akaipro/mpc-plugin-builder-sdk
git clone https://github.com/ericscorpse/corpsesoniq-corpsewraith mpc-plugin-builder-sdk/plugins/Corpsewraith
cd mpc-plugin-builder-sdk
python3 tools/build.py plugins/Corpsewraith
python3 tools/package.py plugins/Corpsewraith
```

`build.py` compiles for both arm32 and arm64 and `package.py` writes the installable zip to
`plugins/Corpsewraith/dist/`. A prebuilt zip is attached to every release here, so building is
only needed to change something.

The skin is generated: edit `skin-src/layout.py`, then run `skin-src/build_skin.sh`, then build.
`skin-src/make_skin.py` is shared with Corpsegnawer and reads its palette and geometry from
`THEME` in the layout, so a different pedal is a different palette and a different page rather
than a different drawing program.

## The one undocumented thing

Turn every knob hard right - balance, both controls, and mode to its last position - and the
display gives up and scrolls `EVERYTHING IS JUST A COPY OF A COPY OF A COPY` across both lines,
the lower one running five columns behind the upper. It is the only joke the hardware is
equipped to tell, and it tells it with the same mechanism it uses on audio.

Mode counts towards the trigger on purpose. Cranking the three continuous controls is something
you might do by accident; all four is a decision.

## Credits

Modelled from the BOSS PS-3 service notes (Roland, March 1994) and the published mode chart.
Corpsewraith is its own name and its own artwork; nothing of the original's branding is used,
and no part of its firmware or its gate array is reproduced here.

## License

MIT, see `LICENSE`. The name and the artwork are ours;
the code is yours to reuse.
