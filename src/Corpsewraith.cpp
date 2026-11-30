// Corpsewraith - Corpsesoniq
//
// A pitch shifter and delay after the 1994 original: eleven modes on one rotary, a balance
// control, and two knobs whose job changes with the mode. That last part is the whole design
// problem of the hardware - the box has three rows of legends printed round two knobs and ships
// with a paper mode label, because there is no way for it to tell you what it is doing. This one
// has the display, so it just says.
//
// The engine is in wraith.h. This file is the pedal round it.

#include "mpc_plugin.h"
#include "wraith.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

class Corpsewraith : public mpc::Plugin
{
public:
    static constexpr int kCols = 12;
    static constexpr int kRows = 2;
    enum { kBalance = 0, kCtl1, kCtl2, kMode, kBypass, kExpr,
           kFirstCell, kNumParams = kFirstCell + kCols * kRows };

    static mpc::PluginInfo makeInfo()
    {
        mpc::PluginInfo i;
        i.name = "Corpsewraith";
        i.vendor = "Corpsesoniq";
        i.uniqueId = MPC_FOURCC('C', 'w', 'T', 'h');
        i.version = 1000;
        i.isInstrument = false;
        i.numInputs = 2;
        i.numOutputs = 2;
        // Two seconds of memory can all still be ringing after the last note, and the original
        // is known for carrying its repeats on past the footswitch.
        i.tailSamples = 106000;
        return i;
    }

    Corpsewraith() : mpc::Plugin(makeInfo())
    {
        using namespace mpc;
        addParam(floatParam("bal",  "Balance", 0.0f, 100.0f, 50.0f, "%", 0));
        // Deliberately two general controls rather than six specific ones. On the box these are
        // two knobs that mean different things in different modes, and splitting them up would
        // put four parameters on the Q-Links that do nothing wherever the rotary happens to be.
        addParam(floatParam("c1",   "Control 1", 0.0f, 100.0f, 30.0f, "", 0));
        addParam(floatParam("c2",   "Control 2", 0.0f, 100.0f, 50.0f, "", 0));
        addParam(choiceParam("mode", "Mode",
            { "1 DELAY 32-125MS", "2 DELAY 125-500MS", "3 DELAY 0.5-2S",
              "4 DETUNE", "5 PITCH FAST", "6 PITCH SLOW", "7 PITCH INVERSE",
              "8 DUAL DET+DET", "9 DUAL DET+PITCH", "10 DUAL PITCH+PITCH",
              "11 EXPRESSION A>B" }, 4));
        addParam(choiceParam("byp",  "Pedal", { "BYPASS", "ON" }, 1));
        // The EXP jack, which on the box is a pedal and here is a Q-Link or CC 11.
        addParam(floatParam("exp",  "Expression", 0.0f, 100.0f, 0.0f, "%", 0));

        for (int i = 0; i < kCols * kRows; ++i)
        {
            char id[16], nm[16];
            std::snprintf(id, sizeof id, "c%d", i);
            std::snprintf(nm, sizeof nm, "Cell %d", i);
            addParam(intParam(id, nm, 0, 63, 0, ""));
        }
    }

    ~Corpsewraith() override
    {
        run_.store(false, std::memory_order_relaxed);
        if (worker_.joinable()) worker_.join();
    }

    void prepare(double sampleRate, int maxBlock) override
    {
        sr_ = (float)sampleRate;
        eng_.prepare(sampleRate);
        resize(std::max(maxBlock, 64));
        pushControls(true);
        active_ = getInt(kBypass) != 0 ? 1.0f : 0.0f;
        if (!worker_.joinable())
        {
            run_.store(true, std::memory_order_relaxed);
            worker_ = std::thread([this] { displayLoop(); });
        }
    }

    void reset() override
    {
        eng_.reset();
        pushControls(true);
    }

    // ---- what the two controls mean, which is the whole trick of this pedal ------------------

    enum Role { kFeedback, kTime, kCents, kSteps };

    static Role roleOf(int mode, int which)      // which: 0 = control 1, 1 = control 2
    {
        using namespace wraith;
        if (mode <= kDelay2000) return which == 0 ? kFeedback : kTime;
        if (mode <= kInverse)   return which == 0 ? kFeedback : (mode == kDetune ? kCents : kSteps);
        // The dual modes have no feedback: both knobs are pitches, so there is nothing left to
        // set it with. That is not a simplification, it is what the panel says.
        if (mode == kDualDetDet) return kCents;
        if (mode == kDualDetPs)  return which == 0 ? kCents : kSteps;
        return kSteps;
    }

    static const char* roleName(int mode, int which)
    {
        using namespace wraith;
        switch (roleOf(mode, which))
        {
            case kFeedback: return "F.BACK";
            case kTime:     return "D.TIME";
            case kCents:    return (mode >= kDualDetDet) ? (which == 0 ? "PITCH A" : "PITCH B") : "PITCH";
            default:        return (mode >= kDualDetDet) ? (which == 0 ? "PITCH A" : "PITCH B") : "PITCH";
        }
    }

    // Knob position -> semitone step. 27 detents: two octaves down, every semitone across an
    // octave either side of unison, then two octaves up.
    static int stepOf(float v01)
    {
        int i = (int)std::lround(v01 * (wraith::pitchSteps() - 1));
        i = i < 0 ? 0 : (i > wraith::pitchSteps() - 1 ? wraith::pitchSteps() - 1 : i);
        return wraith::stepSemitones(i);
    }

    static double centsOf(float v01) { return (double)(v01 * 60.0f - 30.0f); }   // -30 .. +30

    static void delayRange(int mode, double& lo, double& hi)
    {
        using namespace wraith;
        if (mode == kDelay125)      { lo =   32.0; hi =  125.0; }
        else if (mode == kDelay500) { lo =  125.0; hi =  500.0; }
        else                        { lo =  500.0; hi = 2000.0; }
    }

    bool formatValue(int index, float plainValue, std::string& out) override
    {
        char buf[32];
        const int m = getInt(kMode);
        if (index != kCtl1 && index != kCtl2) return false;
        const int which = (index == kCtl1) ? 0 : 1;
        const float v = plainValue * 0.01f;
        switch (roleOf(m, which))
        {
            case kFeedback: std::snprintf(buf, sizeof buf, "%.0f%%", plainValue); break;
            case kTime:
            {
                double lo, hi; delayRange(m, lo, hi);
                const double ms = lo + (hi - lo) * v;
                if (ms >= 1000.0) std::snprintf(buf, sizeof buf, "%.2f s", ms * 0.001);
                else              std::snprintf(buf, sizeof buf, "%.0f ms", ms);
                break;
            }
            case kCents: std::snprintf(buf, sizeof buf, "%+.0f cent", centsOf(v)); break;
            default:
            {
                const int st = stepOf(v);
                if (st == 0)            std::snprintf(buf, sizeof buf, "unison");
                else if (st % 12 == 0)  std::snprintf(buf, sizeof buf, "%+d oct", st / 12);
                else                    std::snprintf(buf, sizeof buf, "%+d st", st);
                break;
            }
        }
        out = buf;
        return true;
    }

    void process(mpc::ProcessContext& ctx) override
    {
        const int n = ctx.numFrames;
        if (n <= 0) return;
        if ((int)wetA_.size() < n) resize(n);

        // The EXP jack. CC 11 is the one an expression pedal sends, so it is the one we take.
        for (int e = 0; e < ctx.numMidiEvents; ++e)
        {
            const uint8_t* d = ctx.midi[e].data;
            if ((d[0] & 0xf0) == 0xb0 && (d[1] & 127) == 11)
            {
                set(kExpr, (d[2] & 127) * (100.0f / 127.0f));
                notifyHostParameterChanged(kExpr);
            }
        }

        pushControls(false);

        const float* inL = ctx.inputs != nullptr && ctx.numInputs > 0 ? ctx.inputs[0] : nullptr;
        const float* inR = ctx.inputs != nullptr && ctx.numInputs > 1 ? ctx.inputs[1] : inL;
        float* outL = ctx.outputs[0];
        float* outR = ctx.numOutputs > 1 ? ctx.outputs[1] : ctx.outputs[0];

        const float target = getInt(kBypass) != 0 ? 1.0f : 0.0f;
        const float step = 1.0f / (0.008f * sr_);
        const float bal = get(kBalance) * 0.01f;
        const float dir = 1.0f - bal, efx = bal;

        // The box is mono in and stereo out. Keeping the dry in stereo and summing only what
        // goes into the memory means a stereo source does not collapse just by having this in
        // the chain, while the wet behaves the way the hardware's does.
        for (int i = 0; i < n; ++i)
        {
            const float l = inL != nullptr ? inL[i] : 0.0f;
            const float r = inR != nullptr ? inR[i] : l;
            tmpL_[i] = l;
            tmpR_[i] = r;
            mono_[i] = 0.5f * (l + r);
        }

        // Bypass does not stop the engine, it stops feeding it. The repeats already in memory
        // carry on decaying through the loop - the trail the original is liked for.
        float a = active_;
        for (int i = 0; i < n; ++i)
        {
            a += std::min(std::max(target - a, -step), step);
            mono_[i] *= a;
        }

        eng_.process(mono_.data(), wetA_.data(), wetB_.data(), n);

        a = active_;
        for (int i = 0; i < n; ++i)
        {
            a += std::min(std::max(target - a, -step), step);
            // Dry goes to unity as the pedal switches out; wet stays mixed so the tail rings.
            const float dg = 1.0f - (1.0f - dir) * a;
            outL[i] = tmpL_[i] * dg + wetA_[i] * efx;
            outR[i] = tmpR_[i] * dg + wetB_[i] * efx;
        }
        active_ = a;
    }

private:
    void resize(int n)
    {
        const size_t k = (size_t)n + 64;
        wetA_.assign(k, 0.0f); wetB_.assign(k, 0.0f);
        mono_.assign(k, 0.0f); tmpL_.assign(k, 0.0f); tmpR_.assign(k, 0.0f);
    }

    void pushControls(bool force)
    {
        using namespace wraith;
        const float bal = get(kBalance), c1 = get(kCtl1), c2 = get(kCtl2), ex = get(kExpr);
        const int m = getInt(kMode), b = getInt(kBypass);

        int t = -1;
        if (!force)
        {
            if (c1 != last1_)      t = kCtl1;
            else if (c2 != last2_) t = kCtl2;
            else if (m != lastM_)  t = kMode;
            else if (bal != lastBal_) t = kBalance;
            else if (b != lastB_)  t = kBypass;
            else if (ex != lastE_) t = kExpr;
        }
        if (t >= 0) { touched_.store(t, std::memory_order_relaxed); seq_.fetch_add(1, std::memory_order_release); }

        if (m != lastM_ || force) eng_.setMode(m);

        const float v1 = c1 * 0.01f, v2 = c2 * 0.01f;

        // Feedback, where the mode has any.
        eng_.feedback = (roleOf(m, 0) == kFeedback) ? v1 * 0.995f : 0.0f;

        if (m <= kDelay2000)
        {
            double lo, hi; delayRange(m, lo, hi);
            eng_.setDelayMs(lo + (hi - lo) * v2);
            eng_.ratioA = eng_.ratioB = 1.0;
        }
        else if (m == kExpression)
        {
            // The pedal sweeps between the two settings. Interpolating in semitones rather than
            // in ratio is what makes the sweep sound even end to end.
            const double sa = stepOf(v1), sb = stepOf(v2);
            const double x = ex * 0.01;
            const double s = sa + (sb - sa) * x;
            eng_.ratioA = eng_.ratioB = std::pow(2.0, s / 12.0);
        }
        else
        {
            auto ratioFor = [&](int which, float v) -> double
            {
                return (roleOf(m, which) == kCents) ? std::pow(2.0, centsOf(v) / 1200.0)
                                                    : std::pow(2.0, stepOf(v) / 12.0);
            };
            eng_.ratioA = ratioFor(0, modeInfo(m).dual ? v1 : v2);
            eng_.ratioB = modeInfo(m).dual ? ratioFor(1, v2) : eng_.ratioA;
        }

        last1_ = c1; last2_ = c2; lastM_ = m; lastBal_ = bal; lastB_ = b; lastE_ = ex;
    }

    // ---- the display -------------------------------------------------------------------------
    void displayLoop()
    {
        using clock = std::chrono::steady_clock;
        auto lastChange = clock::now();
        unsigned seen = seq_.load(std::memory_order_acquire);

        while (run_.load(std::memory_order_relaxed))
        {
            const unsigned now = seq_.load(std::memory_order_acquire);
            if (now != seen) { seen = now; lastChange = clock::now(); }
            const bool idle = clock::now() - lastChange > std::chrono::milliseconds(2500);

            const bool egg = eggOn();
            eggTick_ = egg ? eggTick_ + 1 : 0;

            char line[kRows][kCols + 1];
            compose(line[0], line[1], idle, egg);

            for (int r = 0; r < kRows; ++r)
                for (int c = 0; c < kCols; ++c)
                {
                    int g = (unsigned char)line[r][c] - 0x20;
                    if (g < 0 || g > 63) g = 0;
                    const int i = kFirstCell + r * kCols + c;
                    if (cell_[r * kCols + c] == g) continue;
                    cell_[r * kCols + c] = g;
                    set(i, (float)g);
                    notifyHostParameterChanged(i);
                }
            std::this_thread::sleep_for(std::chrono::milliseconds(60));
        }
    }

    // Every knob hard right. Mode counts, so its last position - the expression mode - is part
    // of it; cranking the three continuous controls is something you might do by accident,
    // all four is a decision.
    bool eggOn()
    {
        return get(kBalance) >= 99.5f && get(kCtl1) >= 99.5f && get(kCtl2) >= 99.5f
            && getInt(kMode) == wraith::kNumModes - 1;
    }

    // The message runs along the top line and again along the bottom, a few columns behind.
    // The lower line is the upper one delayed - which is the only joke this pedal is equipped
    // to tell, and it tells it with the same mechanism it uses on audio.
    void eggText(char* row0, char* row1)
    {
        static const char kMsg[] = "EVERYTHING IS JUST A COPY OF A COPY OF A COPY";
        const int n = (int)sizeof(kMsg) - 1;
        const int L = n + kCols;              // a clear window between passes
        const int p = (eggTick_ / 2) % L;     // one column every other tick, about 120 ms
        const int lag = 5;
        auto at = [&](int i) -> char {
            const int k = ((i % L) + L) % L;
            return k < n ? kMsg[k] : ' ';
        };
        for (int c = 0; c < kCols; ++c)
        {
            row0[c] = at(p + c);
            row1[c] = at(p + c - lag);
        }
        row0[kCols] = row1[kCols] = 0;
    }

    static void pad(char* dst, const char* src)
    {
        std::memset(dst, ' ', kCols); dst[kCols] = 0;
        const int n = (int)std::strlen(src);
        std::memcpy(dst, src, (size_t)(n > kCols ? kCols : n));
    }

    static void putRight(char* dst, const char* src)
    {
        int n = (int)std::strlen(src);
        if (n > kCols) n = kCols;
        std::memcpy(dst + (kCols - n), src, (size_t)n);
    }

    static const char* shortMode(int m)
    {
        using namespace wraith;
        static const char* s[kNumModes] = {
            "DLY125MS", "DLY500MS", "DLY 2SEC", "DETUNE", "PS FAST", "PS SLOW",
            "PS REV", "DET+DET", "DET+PS", "PS + PS", "EXP A>B" };
        return s[m < 0 ? 0 : (m >= kNumModes ? kNumModes - 1 : m)];
    }

    void valueText(int which, char* out, size_t cap)
    {
        const int m = getInt(kMode);
        const float v = get(which == 0 ? kCtl1 : kCtl2) * 0.01f;
        switch (roleOf(m, which))
        {
            case kFeedback: std::snprintf(out, cap, "%.0f%%", v * 100.0f); break;
            case kTime:
            {
                double lo, hi; delayRange(m, lo, hi);
                const double ms = lo + (hi - lo) * v;
                if (ms >= 1000.0) std::snprintf(out, cap, "%.2fS", ms * 0.001);
                else              std::snprintf(out, cap, "%.0fMS", ms);
                break;
            }
            case kCents: std::snprintf(out, cap, "%+.0fCT", centsOf(v)); break;
            default:
            {
                const int st = stepOf(v);
                if (st == 0)           std::snprintf(out, cap, "UNISON");
                else if (st % 12 == 0) std::snprintf(out, cap, "%+dOCT", st / 12);
                else                   std::snprintf(out, cap, "%+dST", st);
                break;
            }
        }
    }

    void compose(char* row0, char* row1, bool idle, bool egg)
    {
        if (egg) { eggText(row0, row1); return; }
        char tag[8];
        std::snprintf(tag, sizeof tag, "M%02d", getInt(kMode) + 1);   // two digits, so the tag does not jitter between M9 and M10

        if (idle)
        {
            pad(row0, "CORPSEWRAITH");
            pad(row1, shortMode(getInt(kMode)));
            putRight(row1, tag);
            return;
        }

        char val[20] = { 0 };
        const int t = touched_.load(std::memory_order_relaxed);
        switch (t)
        {
            case kCtl1:    pad(row0, roleName(getInt(kMode), 0)); valueText(0, val, sizeof val); break;
            case kCtl2:    pad(row0, roleName(getInt(kMode), 1)); valueText(1, val, sizeof val); break;
            case kBalance:
                pad(row0, "BALANCE");
                // Twelve cells will not hold both sides, and the effect side is the one
                // being set; the direct side is its complement.
                std::snprintf(val, sizeof val, "EFX %.0f%%", get(kBalance));
                break;
            case kBypass:  pad(row0, "PEDAL");  std::snprintf(val, sizeof val, "%s", getInt(kBypass) ? "ON" : "OUT"); break;
            case kExpr:    pad(row0, "EXP PEDAL"); std::snprintf(val, sizeof val, "%.0f%%", get(kExpr)); break;
            default:       pad(row0, "MODE");   std::snprintf(val, sizeof val, "%s", shortMode(getInt(kMode))); break;
        }
        pad(row1, val);
        putRight(row1, tag);
    }

    wraith::Engine eng_;
    std::vector<float> wetA_, wetB_, mono_, tmpL_, tmpR_;
    float sr_ = 44100.0f;
    float active_ = 1.0f;
    float last1_ = -1.f, last2_ = -1.f, lastBal_ = -1.f, lastE_ = -1.f;
    int lastM_ = -1, lastB_ = -1;

    std::thread worker_;
    std::atomic<bool> run_{ false };
    std::atomic<int> touched_{ -1 };
    std::atomic<unsigned> seq_{ 0 };
    int cell_[kCols * kRows] = { 0 };
    unsigned eggTick_ = 0;     // worker thread only
};

MPC_PLUGIN_ENTRY(Corpsewraith)
