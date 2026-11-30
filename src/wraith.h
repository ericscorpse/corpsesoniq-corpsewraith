// wraith.h - the pitch shifter and delay engine.
//
// Modelled on the 1994 original, whose service notes give away more than its panel does.
// Three numbers from the parts list set the whole shape of this file:
//
//   MA-506 24.576 MHz crystal, divided by 768          -> 32 kHz sample rate
//   M5M44256BJ-8, one 1 Mbit DRAM                      -> 65536 samples at 16 bits
//   65536 / 32000                                      -> 2.048 s, and the longest delay
//                                                         mode on the panel stops at 2.000 s
//
// That last line is the giveaway: the delay memory is exactly one DRAM of 16-bit samples with
// nothing to spare, so this engine uses exactly that - a 65536-entry int16 buffer, written and
// read at 32 kHz, whatever rate the host is running at. The quantisation and the band limit are
// not effects added on top; they are what the hardware is.
//
// The pitch shifter is a two-tap crossfaded delay line, which is what a gate array with one
// DRAM can actually do: two read pointers drifting against the write pointer at the pitch
// ratio, half a window apart, summed under a Hann crossfade. The window length is the whole
// difference between the panel's FAST and SLOW modes - short windows track transients and
// warble on big intervals, long windows are accurate and smear. That is why the manual says
// Fast is "best used when you want to have the sound shifted only slightly".

#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>
#include <algorithm>

namespace wraith {

// ---------------------------------------------------------------- constants

static const double kEngineRate = 32000.0;   // 24.576 MHz / 768
static const int    kMemSamples = 65536;     // one M5M44256, at 16 bits a sample
static const int    kMemMask    = kMemSamples - 1;

// The analogue anti-alias and reconstruction filters. The board spends two NJM2100 duals on
// them, so they are a handful of poles and not a brick wall - the hardware does alias a little
// above 16 kHz and that is part of its voice. 8th order at 13.8 kHz is the same ballpark.
static const double kFilterHz    = 13800.0;

// Length of the crossfade at a grain wrap, in engine samples (~3 ms at 32 kHz).
#ifndef WRAITH_SPLICE
#define WRAITH_SPLICE 96.0
#endif
static const double kSpliceSamples = WRAITH_SPLICE;
static const int    kFilterPoles = 8;        // 4 biquads

// ---------------------------------------------------------------- biquad

struct Biquad
{
    double b0, b1, b2, a1, a2;
    double z1, z2;

    void reset() { z1 = z2 = 0.0; }

    // One conjugate pole pair of a Butterworth lowpass, bilinear transformed.
    // q is the pole pair's Q; for an N-pole Butterworth the pairs are at
    // Q = 1 / (2 cos(pi (2k + 1) / (2N))).
    void lowpass(double fs, double fc, double q)
    {
        const double w = 2.0 * M_PI * fc / fs;
        const double cw = std::cos(w), sw = std::sin(w);
        const double alpha = sw / (2.0 * q);
        const double a0 = 1.0 + alpha;
        b0 = ((1.0 - cw) * 0.5) / a0;
        b1 = (1.0 - cw) / a0;
        b2 = b0;
        a1 = (-2.0 * cw) / a0;
        a2 = (1.0 - alpha) / a0;
        reset();
    }

    inline float process(float x)
    {
        const double y = b0 * x + z1;
        z1 = b1 * x - a1 * y + z2;
        z2 = b2 * x - a2 * y;
        return (float)y;
    }
};

struct LowpassChain
{
    Biquad s[kFilterPoles / 2];

    void design(double fs)
    {
        // Keep the corner below Nyquist of whichever rate is lower; at 32 kHz engine rate the
        // binding constraint is the engine, not the host.
        const double fc = std::min(kFilterHz, 0.45 * std::min(fs, kEngineRate));
        for (int k = 0; k < kFilterPoles / 2; ++k)
        {
            const double q = 1.0 / (2.0 * std::cos(M_PI * (2.0 * k + 1.0) / (2.0 * kFilterPoles)));
            s[k].lowpass(fs, fc, q);
        }
    }
    void reset() { for (auto& b : s) b.reset(); }
    inline float process(float x)
    {
        for (auto& b : s) x = b.process(x);
        return x;
    }
};

// ---------------------------------------------------------------- helpers

// Catmull-Rom. The hardware interpolates far more crudely than this, but its crudeness lands
// as aliasing we would then have to defend rather than as character worth keeping.
inline float cubic(float a, float b, float c, float d, float t)
{
    const float c0 = b;
    const float c1 = 0.5f * (c - a);
    const float c2 = a - 2.5f * b + 2.0f * c - 0.5f * d;
    const float c3 = 0.5f * (d - a) + 1.5f * (b - c);
    return ((c3 * t + c2) * t + c1) * t + c0;
}

inline float softClip(float x)
{
    // The loop has to run out of headroom somewhere, the way the converters do, or feedback
    // near unity turns into a square wave instead of a wash. Unity gain about zero, saturating
    // smoothly to +/-1.
    const float t = x * (27.0f + x * x) / (27.0f + 9.0f * x * x);
    return t > 1.0f ? 1.0f : (t < -1.0f ? -1.0f : t);
}

// ---------------------------------------------------------------- memory

// The DRAM. int16 is not nostalgia: a two second repeat tail quantised to 16 bits is audibly
// different from one that is not, and it is the only noise floor the delay has.
struct Memory
{
    int16_t buf[kMemSamples];
    int wp;

    void clear() { std::memset(buf, 0, sizeof(buf)); wp = 0; }

    inline void write(float x)
    {
        const float y = x * 32767.0f;
        const int q = (int)(y < 0.0f ? y - 0.5f : y + 0.5f);
        buf[wp] = (int16_t)(q > 32767 ? 32767 : (q < -32768 ? -32768 : q));
        wp = (wp + 1) & kMemMask;
    }

    // Read `d` samples behind the write pointer, d fractional and >= 1.
    inline float read(double d) const
    {
        const double pos = (double)wp - d;
        const int i = (int)std::floor(pos);
        const float t = (float)(pos - i);
        const int i0 = (i - 1) & kMemMask, i1 = i & kMemMask;
        const int i2 = (i + 1) & kMemMask, i3 = (i + 2) & kMemMask;
        const float k = 1.0f / 32768.0f;
        return cubic(buf[i0] * k, buf[i1] * k, buf[i2] * k, buf[i3] * k, t);
    }
};

// ---------------------------------------------------------------- one voice

// A two-tap crossfaded pitch shifter reading the shared memory.
//
// phase runs 0..1 across the window. The two taps sit half a window apart so that whichever one
// is about to run off the end of its window is the one being faded out. Hann gains sum to
// exactly 1, which is what keeps a steady tone steady; the power dip at the crossover is the
// warble you hear on large intervals, and the hardware has it too.
struct Voice
{
    double phase;
    double window;      // samples, the current grain - jittered around windowBase
    double windowBase;
    double base;        // the shortest delay the tap ever reaches
    bool   inverse;
    uint32_t rng;

    void reset(double win, double bas, bool inv)
    {
        phase = 0.0; windowBase = window = win; base = bas; inverse = inv;
        rng = 22222u;
    }

    // Each wrap jumps the read pointer by a whole window, which advances the output's phase by
    // whatever fraction of a cycle that distance happens to be. With a fixed window that
    // fraction is the same every time, so the jumps accumulate into a real pitch error - at a
    // 60 ms window and an octave down it measured +26 cents, and it moves with the input
    // frequency, so it cannot even be trimmed out. Jittering the window per grain scatters the
    // jumps instead of stacking them: the error averages to nothing and what is left is a
    // little extra smear, which sounds like the chorusing these shifters already have.
    inline double nextWindow()
    {
        rng = rng * 1664525u + 1013904223u;
        const double u = (double)(rng >> 8) * (1.0 / 16777216.0) - 0.5;   // -0.5 .. +0.5
        return windowBase * (1.0 + 0.22 * u);
    }

    inline float process(const Memory& m, double ratio)
    {
        if (window < 8.0) window = 8.0;

        // Unison with no window motion: a plain tap, no splice artefacts at all.
        if (!inverse && std::fabs(ratio - 1.0) < 1e-9)
            return m.read(base + window * 0.5);

        // One tap, not two overlapping ones.
        //
        // The obvious construction - two taps half a window apart, crossfaded by a Hann pair -
        // holds both taps at equal gain for a good part of every cycle, and because their delays
        // differ by a fixed W/2 that is a fixed comb. Measured on a 440 Hz target it put a null
        // straight through the carrier: the fundamental disappeared and left a doublet either
        // side of it. Instead the tap runs alone almost all the time and only crossfades over a
        // short splice when it wraps, so the carrier survives and the artefact is a brief
        // broadband tick at the splice rate - which is what the warble on big intervals is.
        //
        // Forward: the tap drifts against the write pointer at (1 - ratio) per sample.
        // Reverse: it retreats at (1 + ratio), which plays the slice backwards at speed `ratio`.
        const double rate = inverse ? (1.0 + ratio) : (1.0 - ratio);
        const double step = rate / window;
        phase += step;

        // The splice lasts a fixed number of samples, not a fixed fraction of the sweep.
        // As a fraction it would grow with the interval - the sweep gets quicker the further
        // the shift - and the crossfade would then occupy most of a cycle at large intervals
        // and drag the pitch sharp. Measured at a 60 ms window and an octave down, that drag
        // was +21 cents; holding the splice at 3 ms brings it inside 5.
        const double splice = std::min(0.35, std::max(1e-4, kSpliceSamples * std::fabs(step)));

        double d = base + window * phase;
        float  out;

        if (phase >= 1.0 || phase < 0.0)
        {
            phase -= (phase >= 1.0) ? 1.0 : -1.0;
            window = nextWindow();               // a new length for the grain just starting
            d = base + window * phase;
        }

        // How far into the splice are we? Measured from whichever end the tap just left.
        const double u = (step >= 0.0) ? phase : (1.0 - phase);

        if (u < splice)
        {
            // The outgoing tap is the same pointer carried on past the end of the span.
            const double dOld = d + (step >= 0.0 ? window : -window);
            const double w = u / splice;                       // 0 -> 1 across the splice
            const float gi = (float)std::sin(0.5 * M_PI * w);  // equal power, so the splice
            const float go = (float)std::cos(0.5 * M_PI * w);  // does not dip in level
            out = gi * m.read(d) + go * m.read(dOld);
        }
        else
        {
            out = m.read(d);
        }
        return out;
    }
};

// ---------------------------------------------------------------- the engine

enum Mode
{
    kDelay125 = 0, kDelay500, kDelay2000,
    kDetune, kFast, kSlow, kInverse,
    kDualDetDet, kDualDetPs, kDualPsPs,
    kExpression,
    kNumModes
};

struct ModeInfo
{
    const char* group;      // what the display calls the family
    const char* name;       // and the variant
    bool  isDelay;
    bool  dual;             // voice B is live and the outputs split
    double windowMs;        // crossfade window
    bool  inverse;
};

inline const ModeInfo& modeInfo(int m)
{
    // Window lengths are the FAST/SLOW distinction the manual describes, in the only terms a
    // delay-line shifter has. Detune barely moves its read pointer, so it can afford the
    // longest window and the cleanest result.
    static const ModeInfo t[kNumModes] = {
        { "DELAY",  "32-125MS",    true,  false,  0.0,  false },
        { "DELAY",  "125-500MS",   true,  false,  0.0,  false },
        { "DELAY",  "0.5-2.0S",    true,  false,  0.0,  false },
        { "DETUNE", "SINGLE",      false, false, 80.0,  false },
        { "PITCH",  "FAST",        false, false, 12.0,  false },
        { "PITCH",  "SLOW",        false, false, 100.0, false },
        { "PITCH",  "INVERSE",     false, false, 70.0,  true  },
        { "DUAL",   "DET + DET",   false, true,  80.0,  false },
        { "DUAL",   "DET + PITCH", false, true,  90.0,  false },
        { "DUAL",   "PITCH+PITCH", false, true,  90.0,  false },
        { "EXP",    "A>B PEDAL",   false, true,  90.0,  false },
    };
    return t[m < 0 ? 0 : (m >= kNumModes ? kNumModes - 1 : m)];
}

// The 27 positions the pitch knob clicks through: two octaves down, every semitone across an
// octave either side of unison, then two octaves up. The manual counts these as 26 steps; it is
// counting intervals across the chromatic span rather than detents, and the endpoints are the
// two octave jumps.
inline int pitchSteps() { return 27; }

inline int stepSemitones(int i)
{
    if (i <= 0)  return -24;
    if (i >= 26) return  24;
    return i - 13;               // 1 -> -12 ... 13 -> 0 ... 25 -> +12
}

struct Engine
{
    Memory mem;
    Voice  va, vb;
    LowpassChain aaL, recA, recB;

    double hostRate = 48000.0;
    double phase    = 0.0;       // host -> engine resampler accumulator
    double inc      = kEngineRate / 48000.0;

    // engine-rate history for reading back out at host rate
    float  hist[4] = { 0, 0, 0, 0 };
    float  histB[4] = { 0, 0, 0, 0 };
    float  inPrev = 0.0f;

    float  fbState = 0.0f;
    float  dcx = 0.0f, dcy = 0.0f;

    int    mode = kDelay125;
    double ratioA = 1.0, ratioB = 1.0;
    double delaySamples = 1024.0;
    double smDelay = 1024.0;
    float  feedback = 0.0f;

    void prepare(double sr)
    {
        hostRate = sr > 1.0 ? sr : 48000.0;
        inc = kEngineRate / hostRate;
        aaL.design(hostRate);
        recA.design(hostRate);
        recB.design(hostRate);
        reset();
    }

    void reset()
    {
        mem.clear();
        setMode(mode);
        aaL.reset(); recA.reset(); recB.reset();
        phase = 0.0;
        std::memset(hist, 0, sizeof(hist));
        std::memset(histB, 0, sizeof(histB));
        inPrev = 0.0f;
        fbState = 0.0f; dcx = dcy = 0.0f;
        smDelay = delaySamples;
    }

    void setMode(int m)
    {
        mode = m;
        const ModeInfo& mi = modeInfo(m);
        const double win = mi.windowMs * 0.001 * kEngineRate;
        // A small floor under the taps keeps a read pointer from crossing the write pointer and
        // reading samples that have not been written yet.
        va.reset(win, 64.0, mi.inverse);
        vb.reset(win, 64.0, mi.inverse);
    }

    // delay time in ms for the delay modes
    void setDelayMs(double ms)
    {
        double s = ms * 0.001 * kEngineRate;
        const double maxS = (double)kMemSamples - 8.0;
        delaySamples = s < 32.0 ? 32.0 : (s > maxS ? maxS : s);
    }

    inline void tick(float in, float& outA, float& outB)
    {
        const ModeInfo& mi = modeInfo(mode);

        // One pole of smoothing on delay time, so turning the knob pitches the repeats the way
        // a bucket brigade would rather than clicking between taps.
        smDelay += (delaySamples - smDelay) * 0.0006;

        float a, b;
        if (mi.isDelay)
        {
            a = mem.read(smDelay);
            b = a;
        }
        else
        {
            a = va.process(mem, ratioA);
            b = mi.dual ? vb.process(mem, ratioB) : a;
        }

        // Feedback is taken from voice A, which is what makes the single pitch modes cascade:
        // every pass through the memory is shifted again, so the repeats climb or fall away.
        // The dual modes have no feedback at all - on the panel both knobs are pitches there,
        // so there is nothing left to set it with.
        const float amount = mi.dual ? 0.0f : feedback;
        float fb = softClip(a * amount);

        // A DC blocker in the loop; without one, inverse grains and large downshifts walk the
        // buffer towards a rail over a long tail.
        const float hp = fb - dcx + 0.9995f * dcy;
        dcx = fb; dcy = hp;

        mem.write(in + hp);

        outA = a;
        outB = b;
    }

    // Runs a host-rate block. The dry path is the caller's business; wetA/wetB come back at
    // host rate, already reconstructed.
    //
    // Asynchronous rate conversion in both directions: `phase` accumulates engine samples per
    // host sample (32/48 or 32/44.1, so most host samples advance the engine and some do not).
    // The engine's input is interpolated to the exact instant each tick falls on, and its
    // output is read back by interpolating the last four engine samples. Band limiting in both
    // directions is done by the anti-alias and reconstruction filters, which the hardware has
    // for exactly this reason.
    void process(const float* inMono, float* wetA, float* wetB, int n)
    {
        for (int i = 0; i < n; ++i)
        {
            const float x = aaL.process(inMono[i]);

            phase += inc;
            while (phase >= 1.0)
            {
                phase -= 1.0;
                // The tick falls between the previous host sample and this one, at (1 - phase).
                const float xi = inPrev + (x - inPrev) * (float)(1.0 - phase);
                float a, b;
                tick(xi, a, b);
                hist[0] = hist[1]; hist[1] = hist[2]; hist[2] = hist[3]; hist[3] = a;
                histB[0] = histB[1]; histB[1] = histB[2]; histB[2] = histB[3]; histB[3] = b;
            }
            inPrev = x;

            // Read back between hist[1] and hist[2], which costs two engine samples of latency
            // (62 us) and buys a centred cubic instead of an extrapolated one.
            const float t = (float)phase;
            wetA[i] = recA.process(cubic(hist[0], hist[1], hist[2], hist[3], t));
            wetB[i] = recB.process(cubic(histB[0], histB[1], histB[2], histB[3], t));
        }
    }
};

} // namespace wraith
