// AudioRtProbe: a model of a DAW's real-time audio engine on Windows (C# 5, .NET Framework 4).
//
// What it does, in order (all tunables come from the command line, set by parameters/audio.py):
//   1. DPC/ISR baseline: samples "Processor Information" % DPC Time / % Interrupt Time per CPU
//      while the machine is idle (a background thread keeps sampling during the whole run).
//   2. Timer jitter: wakes every --jitter-period-us with a high-resolution waitable timer
//      (CreateWaitableTimerExW + CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, Windows 10 1803+) and
//      records how late each wake-up is. This is the cadence an audio callback depends on.
//   3. Buffer ladder: one MMCSS "Pro Audio" thread, pinned to one P-core (highest
//      EfficiencyClass, not logical CPU 0 which takes most interrupts), wakes once per buffer
//      period (absolute schedule, like the driver's buffer-switch), processes a DSP load
//      calibrated to --load-pct of the buffer duration, and records wake lateness, processing
//      time and the completion time vs the deadline (one buffer period after the wake-up).
//      The load is calibrated on that same thread and core, before each buffer size, with
//      paced callbacks like the measured ones (a hot back-to-back loop runs at a higher clock
//      and with warmer caches than callbacks separated by sleeps, so it underestimates the
//      cost: measured 55-63% instead of 40%), and held there during the ladder by a slow
//      feedback on the windowed median processing time (the clock of a laptop core drifts by
//      +-25% within seconds). The achieved load (mean and median processing time / period)
//      is reported per buffer.
//   4. Parallel chains: like a DAW's track thread pool (one MMCSS worker per logical CPU), the
//      largest number of fixed-cost tracks whose callback completes within --budget-pct of the
//      buffer period at the 99th percentile, at each --chain-buffers size.
// Output: one JSON document on stdout. Run either as an exe (core.native.build) or in-process
// via audio_rt_probe.ps1 (Add-Type), which calls AudioRtProbe.Run(args).

using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace BenchSuite
{
    public static class AudioRtProbe
    {
        const uint CREATE_WAITABLE_TIMER_HIGH_RESOLUTION = 0x2;
        const uint TIMER_ALL_ACCESS = 0x1F0003;
        const uint INFINITE = 0xFFFFFFFF;

        [DllImport("winmm.dll")] static extern uint timeBeginPeriod(uint uPeriod);
        [DllImport("winmm.dll")] static extern uint timeEndPeriod(uint uPeriod);
        [DllImport("avrt.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern IntPtr AvSetMmThreadCharacteristicsW(string taskName, out uint taskIndex);
        [DllImport("avrt.dll", SetLastError = true)]
        static extern bool AvRevertMmThreadCharacteristics(IntPtr handle);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern IntPtr CreateWaitableTimerExW(IntPtr attrs, string name, uint flags, uint access);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool SetWaitableTimer(IntPtr timer, ref long dueTime, int period, IntPtr completion, IntPtr arg, bool resume);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern uint WaitForSingleObject(IntPtr handle, uint ms);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool CloseHandle(IntPtr handle);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool GetLogicalProcessorInformationEx(int relation, IntPtr buffer, ref uint length);
        [DllImport("kernel32.dll")]
        static extern IntPtr GetCurrentThread();
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern UIntPtr SetThreadAffinityMask(IntPtr thread, UIntPtr mask);

        const int RelationProcessorCore = 0;

        // ---------------------------------------------------------------- configuration
        sealed class Config
        {
            public int Rate = 48000;
            public int[] Buffers = { 32, 64, 128, 256, 512, 1024 };
            public double LadderSeconds = 2.0;
            public int LadderMinCallbacks = 200;
            public double LoadPct = 50.0;
            public int[] ChainBuffers = { 64, 128, 256 };
            public double ChainSeconds = 0.4;
            public int ChainMinCallbacks = 100;
            public double BudgetPct = 80.0;
            public int TrackIters = 32;
            public int MaxTracks = 16384;
            public double SearchResolutionPct = 5.0;
            public int JitterPeriodUs = 1000;
            public int JitterCount = 1000;
            public double DpcBaselineSeconds = 3.0;
            public int DpcIntervalMs = 250;
            public int Runs = 1;
            public int CalibReps = 20;
            public double LadderCalibSeconds = 0.3;
            public int LadderCalibMinCallbacks = 30;
            public int LadderCalibRounds = 3;
            public int LadderTrackWindow = 50;
            public double LadderTrackMaxStep = 1.1;

            public static Config Parse(string[] args)
            {
                var c = new Config();
                for (int i = 0; i + 1 < args.Length; i += 2)
                {
                    string k = args[i].TrimStart('-'), v = args[i + 1];
                    switch (k)
                    {
                        case "rate": c.Rate = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "buffers": c.Buffers = Ints(v); break;
                        case "ladder-seconds": c.LadderSeconds = D(v); break;
                        case "ladder-min-callbacks": c.LadderMinCallbacks = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "load-pct": c.LoadPct = D(v); break;
                        case "chain-buffers": c.ChainBuffers = Ints(v); break;
                        case "chain-seconds": c.ChainSeconds = D(v); break;
                        case "chain-min-callbacks": c.ChainMinCallbacks = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "budget-pct": c.BudgetPct = D(v); break;
                        case "track-iters": c.TrackIters = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "max-tracks": c.MaxTracks = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "search-resolution-pct": c.SearchResolutionPct = D(v); break;
                        case "jitter-period-us": c.JitterPeriodUs = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "jitter-count": c.JitterCount = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "dpc-baseline-seconds": c.DpcBaselineSeconds = D(v); break;
                        case "dpc-interval-ms": c.DpcIntervalMs = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "runs": c.Runs = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "calib-reps": c.CalibReps = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "ladder-calib-seconds": c.LadderCalibSeconds = D(v); break;
                        case "ladder-calib-min-callbacks": c.LadderCalibMinCallbacks = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "ladder-calib-rounds": c.LadderCalibRounds = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "ladder-track-window": c.LadderTrackWindow = int.Parse(v, CultureInfo.InvariantCulture); break;
                        case "ladder-track-max-step": c.LadderTrackMaxStep = D(v); break;
                        default: throw new ArgumentException("unknown option --" + k);
                    }
                }
                return c;
            }

            static double D(string v) { return double.Parse(v, CultureInfo.InvariantCulture); }

            static int[] Ints(string v)
            {
                string[] parts = v.Split(',');
                var r = new int[parts.Length];
                for (int i = 0; i < parts.Length; i++) r[i] = int.Parse(parts[i], CultureInfo.InvariantCulture);
                return r;
            }
        }

        // ---------------------------------------------------------------- timing helpers
        static double TicksToUs(long ticks) { return ticks * 1e6 / Stopwatch.Frequency; }
        static long UsToTicks(double us) { return (long)(us * Stopwatch.Frequency / 1e6); }

        sealed class Pacer : IDisposable
        {
            readonly IntPtr handle;
            public readonly bool HighResolution;

            public Pacer()
            {
                handle = CreateWaitableTimerExW(IntPtr.Zero, null, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
                HighResolution = handle != IntPtr.Zero;
                if (!HighResolution) handle = CreateWaitableTimerExW(IntPtr.Zero, null, 0, TIMER_ALL_ACCESS);
                if (handle == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error(), "CreateWaitableTimerExW");
            }

            /// Sleeps until the Stopwatch timestamp `target`; returns the wake-up lateness in µs.
            public double WaitUntil(long target)
            {
                long remaining = target - Stopwatch.GetTimestamp();
                long due = -(remaining * 10000000L / Stopwatch.Frequency); // relative, 100 ns units
                if (due < 0)
                {
                    if (!SetWaitableTimer(handle, ref due, 0, IntPtr.Zero, IntPtr.Zero, false))
                        throw new Win32Exception(Marshal.GetLastWin32Error(), "SetWaitableTimer");
                    WaitForSingleObject(handle, INFINITE);
                }
                return TicksToUs(Stopwatch.GetTimestamp() - target);
            }

            public void Dispose() { CloseHandle(handle); }
        }

        static IntPtr JoinMmcss(out uint taskIndex)
        {
            return AvSetMmThreadCharacteristicsW("Pro Audio", out taskIndex);
        }

        // ---------------------------------------------------------------- DSP kernel
        // A cascade of `iters` biquad low-pass + soft-clip stages per sample: the inner loop of
        // EQ/saturator/oversampled plug-ins. Serial dependency chain, so it cannot be vectorised away.
        static double Process(double[] st, int frames, int iters)
        {
            double x1 = st[0], x2 = st[1], y1 = st[2], y2 = st[3], ph = st[4], acc = 0.0;
            for (int s = 0; s < frames; s++)
            {
                double inp = Math.Sin(ph);
                ph += 0.0575;
                if (ph > 6.283185307179586) ph -= 6.283185307179586;
                for (int k = 0; k < iters; k++)
                {
                    double y = 0.018 * inp + 0.036 * x1 + 0.018 * x2 + 1.65 * y1 - 0.72 * y2;
                    x2 = x1; x1 = inp; y2 = y1; y1 = y;
                    inp = y / (1.0 + Math.Abs(y));
                    acc += inp;
                }
            }
            st[0] = x1; st[1] = x2; st[2] = y1; st[3] = y2; st[4] = ph;
            return acc;
        }

        static double sink;

        /// Nanoseconds per (sample x stage) on this thread: median of `reps` timed runs (the median,
        /// not the minimum, so the calibrated load matches the typical clock, not the best boost).
        static double Calibrate(int reps)
        {
            var st = new double[5];
            const int frames = 1024, iters = 64;
            sink += Process(st, frames, iters); // JIT + caches
            var times = new List<double>(reps);
            for (int r = 0; r < reps; r++)
            {
                long t0 = Stopwatch.GetTimestamp();
                sink += Process(st, frames, iters);
                times.Add(TicksToUs(Stopwatch.GetTimestamp() - t0));
            }
            times.Sort();
            return Pct(times, 50.0) * 1000.0 / ((double)frames * iters);
        }

        // ---------------------------------------------------------------- statistics
        static double Pct(List<double> sorted, double p)
        {
            double pos = p / 100.0 * (sorted.Count - 1);
            int lo = (int)Math.Floor(pos), hi = (int)Math.Ceiling(pos);
            return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
        }

        static double Mean(List<double> v)
        {
            double s = 0; foreach (double x in v) s += x; return s / v.Count;
        }

        static void Dist(Json j, string prefix, List<double> values)
        {
            var s = new List<double>(values); s.Sort();
            j.Num(prefix + "avg", Mean(s)).Num(prefix + "p99", Pct(s, 99.0))
             .Num(prefix + "p999", Pct(s, 99.9)).Num(prefix + "max", s[s.Count - 1]);
        }

        // ---------------------------------------------------------------- 2. timer jitter
        static Json TimerJitter(Config c)
        {
            var late = new List<double>(c.JitterCount);
            using (var pacer = new Pacer())
            {
                long period = UsToTicks(c.JitterPeriodUs), next = Stopwatch.GetTimestamp() + period;
                for (int i = 0; i < c.JitterCount; i++)
                {
                    late.Add(pacer.WaitUntil(next));
                    next += period;
                    long now = Stopwatch.GetTimestamp();
                    if (now > next) next = now + period; // resynchronise after a long stall
                }
            }
            var j = new Json().Num("period_us", c.JitterPeriodUs).Num("count", late.Count);
            Dist(j, "late_us_", late);
            return j;
        }

        // ---------------------------------------------------------------- 3. buffer ladder
        /// Median processing time (µs) of `callbacks` paced callbacks of `iters` stages per sample.
        static double PacedMedianUs(Pacer pacer, double[] st, int buffer, int iters, double periodUs, int callbacks)
        {
            var proc = new List<double>(callbacks);
            long period = UsToTicks(periodUs), next = Stopwatch.GetTimestamp() + period;
            for (int i = 0; i < callbacks; i++)
            {
                pacer.WaitUntil(next);
                long t0 = Stopwatch.GetTimestamp();
                sink += Process(st, buffer, iters);
                long t1 = Stopwatch.GetTimestamp();
                proc.Add(TicksToUs(t1 - t0));
                next += period;
                if (t1 > next + period) next = t1 + period;
            }
            proc.Sort();
            return Pct(proc, 50.0);
        }

        /// Stages per sample giving --load-pct of the period at this buffer size, on this thread
        /// and core, under the same paced wake-ups as the ladder. Starts from the hot estimate
        /// and corrects proportionally (the cost is linear in the stage count).
        static int CalibrateLadder(Config c, int buffer, int initialIters)
        {
            double periodUs = buffer * 1e6 / c.Rate, targetUs = c.LoadPct / 100.0 * periodUs;
            int callbacks = Math.Max(c.LadderCalibMinCallbacks, (int)(c.LadderCalibSeconds * 1e6 / periodUs));
            int iters = initialIters;
            var st = new double[5];
            using (var pacer = new Pacer())
            {
                for (int round = 0; round < c.LadderCalibRounds; round++)
                {
                    double medianUs = PacedMedianUs(pacer, st, buffer, iters, periodUs, callbacks);
                    if (medianUs <= 0) break;
                    iters = Math.Max(1, (int)Math.Round(iters * targetUs / medianUs));
                }
            }
            return iters;
        }

        static Json Ladder(Config c, int buffer, int itersPerSample)
        {
            double periodUs = buffer * 1e6 / c.Rate;
            int callbacks = Math.Max(c.LadderMinCallbacks, (int)(c.LadderSeconds * 1e6 / periodUs));
            var proc = new List<double>(callbacks);
            var late = new List<double>(callbacks);
            var done = new List<double>(callbacks);
            int misses = 0, iters = itersPerSample, minIters = iters, maxIters = iters;
            double targetUs = c.LoadPct / 100.0 * periodUs;
            var window = new List<double>(c.LadderTrackWindow);
            var st = new double[5];
            using (var pacer = new Pacer())
            {
                long period = UsToTicks(periodUs), next = Stopwatch.GetTimestamp() + period;
                for (int i = 0; i < callbacks; i++)
                {
                    double l = pacer.WaitUntil(next);
                    long t0 = Stopwatch.GetTimestamp();
                    sink += Process(st, buffer, iters);
                    long t1 = Stopwatch.GetTimestamp();
                    double p = TicksToUs(t1 - t0), d = TicksToUs(t1 - next);
                    proc.Add(p); late.Add(l); done.Add(d * 100.0 / periodUs);
                    if (d > periodUs) misses++;
                    next += period;
                    if (t1 > next + period) next = t1 + period; // a glitch: the driver restarts the cadence
                    // Load tracking: the clock of a laptop core moves by +-25% within seconds
                    // (measured), so a fixed stage count drifts off the target. The median of a
                    // window (not the mean: preemption spikes are what is measured, not cost)
                    // corrects the stage count by at most LadderTrackMaxStep per window.
                    window.Add(p);
                    if (window.Count == c.LadderTrackWindow)
                    {
                        window.Sort();
                        double ratio = targetUs / Pct(window, 50.0);
                        ratio = Math.Max(1.0 / c.LadderTrackMaxStep, Math.Min(c.LadderTrackMaxStep, ratio));
                        iters = Math.Max(1, (int)Math.Round(iters * ratio));
                        minIters = Math.Min(minIters, iters); maxIters = Math.Max(maxIters, iters);
                        window.Clear();
                    }
                }
            }
            var j = new Json().Num("buffer", buffer).Num("period_us", periodUs).Num("callbacks", callbacks)
                .Num("stages_per_sample", itersPerSample).Num("stages_per_sample_min", minIters)
                .Num("stages_per_sample_max", maxIters).Num("load_avg_pct", Mean(proc) * 100.0 / periodUs);
            var sortedProc = new List<double>(proc); sortedProc.Sort();
            j.Num("load_p50_pct", Pct(sortedProc, 50.0) * 100.0 / periodUs);
            Dist(j, "proc_us_", proc);
            Dist(j, "late_us_", late);
            Dist(j, "done_pct_", done);
            return j.Num("misses", misses);
        }

        // ---------------------------------------------------------------- P-core pinning
        // The ladder thread runs on one fixed P-core so that the calibration and the measured
        // callbacks see the same core (on hybrid CPUs an E-core is ~2x slower). Safe code only
        // (Marshal reads): the probe also compiles in-process via Add-Type without /unsafe.
        sealed class Core { public int EfficiencyClass; public int Group; public ulong Mask; }

        static List<Core> ReadCores()
        {
            var cores = new List<Core>();
            uint len = 0;
            GetLogicalProcessorInformationEx(RelationProcessorCore, IntPtr.Zero, ref len);
            if (len == 0) throw new Win32Exception(Marshal.GetLastWin32Error(), "GetLogicalProcessorInformationEx size");
            IntPtr buf = Marshal.AllocHGlobal((int)len);
            try
            {
                if (!GetLogicalProcessorInformationEx(RelationProcessorCore, buf, ref len))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "GetLogicalProcessorInformationEx");
                long offset = 0;
                while (offset < len)
                {
                    IntPtr rec = new IntPtr(buf.ToInt64() + offset);
                    int relation = Marshal.ReadInt32(rec, 0), size = Marshal.ReadInt32(rec, 4);
                    if (relation == RelationProcessorCore)
                    {
                        // PROCESSOR_RELATIONSHIP: EfficiencyClass@9, GroupMask[0]: Mask@32, Group@40
                        var c = new Core();
                        c.EfficiencyClass = Marshal.ReadByte(rec, 9);
                        c.Mask = (ulong)Marshal.ReadInt64(rec, 32);
                        c.Group = Marshal.ReadInt16(rec, 40);
                        cores.Add(c);
                    }
                    if (size <= 0) break;
                    offset += size;
                }
            }
            finally { Marshal.FreeHGlobal(buf); }
            return cores;
        }

        static int LowestBit(ulong v) { int i = 0; while ((v & 1UL) == 0) { v >>= 1; i++; } return i; }

        /// Lowest logical CPU of a highest-EfficiencyClass core in group 0, the second such core
        /// when there is one (logical CPU 0 handles most interrupts); -1 when none is found.
        static int ChooseCpu(List<Core> cores, out int efficiencyClass)
        {
            int best = -1;
            foreach (var c in cores) if (c.Group == 0 && c.Mask != 0 && c.EfficiencyClass > best) best = c.EfficiencyClass;
            efficiencyClass = best;
            var candidates = new List<Core>();
            foreach (var c in cores) if (c.Group == 0 && c.Mask != 0 && c.EfficiencyClass == best) candidates.Add(c);
            if (candidates.Count == 0) return -1;
            var chosen = candidates.Count > 1 ? candidates[1] : candidates[0];
            return LowestBit(chosen.Mask);
        }

        // ---------------------------------------------------------------- 4. parallel chains
        sealed class TrackPool : IDisposable
        {
            readonly int trackIters;
            readonly Thread[] workers;
            readonly AutoResetEvent[] go;
            volatile bool stop;
            int next, completed, tracks, frames;
            double[][] states = new double[0][];

            public TrackPool(int threads, int trackIters)
            {
                this.trackIters = trackIters;
                workers = new Thread[threads - 1];
                go = new AutoResetEvent[threads - 1];
                for (int w = 0; w < workers.Length; w++)
                {
                    var ev = new AutoResetEvent(false);
                    go[w] = ev;
                    workers[w] = new Thread(() => WorkerLoop(ev)) { IsBackground = true, Priority = ThreadPriority.Highest };
                    workers[w].Start();
                }
            }

            void WorkerLoop(AutoResetEvent ev)
            {
                uint idx;
                IntPtr h = JoinMmcss(out idx);
                try
                {
                    while (true)
                    {
                        ev.WaitOne();
                        if (stop) return;
                        Steal();
                    }
                }
                finally { if (h != IntPtr.Zero) AvRevertMmThreadCharacteristics(h); }
            }

            void Steal()
            {
                int n = Volatile.Read(ref tracks);
                double local = 0;
                while (true)
                {
                    int t = Interlocked.Increment(ref next) - 1;
                    if (t >= n) break;
                    local += Process(states[t], frames, trackIters);
                    Interlocked.Increment(ref completed);
                }
                if (local == double.MinValue) sink += local;
            }

            public void Prepare(int trackCount, int bufferFrames)
            {
                states = new double[trackCount][];
                for (int t = 0; t < trackCount; t++) states[t] = new double[5];
                tracks = trackCount;
                frames = bufferFrames;
            }

            /// One audio callback: all tracks processed by the pool (the caller works too).
            public void Callback()
            {
                Volatile.Write(ref completed, 0);
                Volatile.Write(ref next, 0);
                foreach (var ev in go) ev.Set();
                Steal();
                // Pure spin (no Sleep/Yield like SpinWait.SpinOnce): a 1 ms sleep would be a glitch.
                while (Volatile.Read(ref completed) < tracks) Thread.SpinWait(16);
            }

            public void Dispose()
            {
                stop = true;
                foreach (var ev in go) ev.Set();
                foreach (var w in workers) w.Join();
            }
        }

        /// 99th percentile of the callback completion time, % of the buffer period.
        static double TrialP99(Config c, TrackPool pool, int buffer, int trackCount)
        {
            double periodUs = buffer * 1e6 / c.Rate;
            int callbacks = Math.Max(c.ChainMinCallbacks, (int)(c.ChainSeconds * 1e6 / periodUs));
            pool.Prepare(trackCount, buffer);
            var done = new List<double>(callbacks);
            using (var pacer = new Pacer())
            {
                long period = UsToTicks(periodUs), next = Stopwatch.GetTimestamp() + period;
                for (int i = 0; i < callbacks; i++)
                {
                    pacer.WaitUntil(next);
                    pool.Callback();
                    long t1 = Stopwatch.GetTimestamp();
                    done.Add(TicksToUs(t1 - next) * 100.0 / periodUs);
                    next += period;
                    if (t1 > next + period) next = t1 + period;
                }
            }
            done.Sort();
            return Pct(done, 99.0);
        }

        static Json MaxTracks(Config c, TrackPool pool, int buffer)
        {
            int trials = 0, lo = 0, hi = -1, n = Environment.ProcessorCount;
            double loP99 = double.NaN;
            while (hi < 0)
            {
                trials++;
                double p99 = TrialP99(c, pool, buffer, n);
                if (p99 <= c.BudgetPct) { lo = n; loP99 = p99; if (n >= c.MaxTracks) break; n = Math.Min(c.MaxTracks, n * 2); }
                else if (lo > 0 || n == 1) hi = n;
                else n = Math.Max(1, n / 2);
            }
            while (hi > 0 && hi - lo > Math.Max(1, (int)(lo * c.SearchResolutionPct / 100.0)))
            {
                int mid = (lo + hi) / 2;
                trials++;
                double p99 = TrialP99(c, pool, buffer, mid);
                if (p99 <= c.BudgetPct) { lo = mid; loP99 = p99; } else hi = mid;
            }
            var j = new Json().Num("buffer", buffer).Num("tracks", lo).Num("trials", trials);
            if (!double.IsNaN(loP99)) j.Num("done_p99_pct", loP99);
            return j;
        }

        // ---------------------------------------------------------------- 1. DPC / ISR sampler
        sealed class PhaseStats
        {
            public int Samples;
            public double DpcTotalSum, DpcTotalMax, IsrTotalSum, IsrTotalMax, QueuedSum;
            public double DpcCpuMax = -1, IsrCpuMax = -1;
            public string DpcCpu = "", IsrCpu = "";

            public Json ToJson()
            {
                var j = new Json().Num("samples", Samples);
                if (Samples == 0) return j;
                return j.Num("dpc_total_avg_pct", DpcTotalSum / Samples).Num("dpc_total_max_pct", DpcTotalMax)
                    .Num("dpc_cpu_max_pct", DpcCpuMax).Str("dpc_cpu_max_instance", DpcCpu)
                    .Num("isr_total_avg_pct", IsrTotalSum / Samples).Num("isr_total_max_pct", IsrTotalMax)
                    .Num("isr_cpu_max_pct", IsrCpuMax).Str("isr_cpu_max_instance", IsrCpu)
                    .Num("dpcs_queued_per_s_avg", QueuedSum / Samples);
            }
        }

        sealed class DpcSampler : IDisposable
        {
            const string Category = "Processor Information";
            readonly List<PerformanceCounter> dpc = new List<PerformanceCounter>(), isr = new List<PerformanceCounter>();
            readonly PerformanceCounter dpcTotal, isrTotal, queued;
            readonly Thread thread;
            readonly int intervalMs;
            volatile bool stop;
            public readonly PhaseStats[] Phases = { new PhaseStats(), new PhaseStats() };
            public volatile int Phase;
            public string Error = "";

            public DpcSampler(int intervalMs)
            {
                this.intervalMs = intervalMs;
                var instances = new PerformanceCounterCategory(Category).GetInstanceNames();
                Array.Sort(instances, StringComparer.Ordinal);
                foreach (string inst in instances)
                {
                    if (inst.Contains("_Total")) continue;
                    dpc.Add(new PerformanceCounter(Category, "% DPC Time", inst, true));
                    isr.Add(new PerformanceCounter(Category, "% Interrupt Time", inst, true));
                }
                dpcTotal = new PerformanceCounter(Category, "% DPC Time", "_Total", true);
                isrTotal = new PerformanceCounter(Category, "% Interrupt Time", "_Total", true);
                queued = new PerformanceCounter(Category, "DPCs Queued/sec", "_Total", true);
                thread = new Thread(Loop) { IsBackground = true };
                thread.Start();
            }

            void Loop()
            {
                try
                {
                    Read(null); // the first read of a rate counter is always 0
                    while (!stop)
                    {
                        Thread.Sleep(intervalMs);
                        Read(Phases[Phase]);
                    }
                }
                catch (Exception e) { Error = e.GetType().Name + ": " + e.Message; }
            }

            void Read(PhaseStats ps)
            {
                double dt = dpcTotal.NextValue(), it = isrTotal.NextValue(), q = queued.NextValue();
                var dv = new double[dpc.Count];
                var iv = new double[isr.Count];
                for (int i = 0; i < dpc.Count; i++) { dv[i] = dpc[i].NextValue(); iv[i] = isr[i].NextValue(); }
                if (ps == null) return;
                lock (ps)
                {
                    ps.Samples++;
                    ps.DpcTotalSum += dt; ps.DpcTotalMax = Math.Max(ps.DpcTotalMax, dt);
                    ps.IsrTotalSum += it; ps.IsrTotalMax = Math.Max(ps.IsrTotalMax, it);
                    ps.QueuedSum += q;
                    for (int i = 0; i < dv.Length; i++)
                    {
                        if (dv[i] > ps.DpcCpuMax) { ps.DpcCpuMax = dv[i]; ps.DpcCpu = dpc[i].InstanceName; }
                        if (iv[i] > ps.IsrCpuMax) { ps.IsrCpuMax = iv[i]; ps.IsrCpu = isr[i].InstanceName; }
                    }
                }
            }

            public void Dispose() { stop = true; thread.Join(); }
        }

        // ---------------------------------------------------------------- main
        static int Main(string[] args)
        {
            Console.Out.Write(Run(args));
            return 0;
        }

        public static string Run(string[] args)
        {
            var c = Config.Parse(args);
            var root = new Json().Num("probe_version", 3).Num("rate", c.Rate)
                .Num("logical_cpus", Environment.ProcessorCount).Num("load_pct", c.LoadPct)
                .Num("budget_pct", c.BudgetPct).Num("track_iters", c.TrackIters);
            timeBeginPeriod(1);
            uint taskIndex;
            IntPtr mmcss = JoinMmcss(out taskIndex);
            root.Bool("mmcss", mmcss != IntPtr.Zero);
            Thread.CurrentThread.Priority = ThreadPriority.Highest;
            DpcSampler dpc = null;
            Thread.BeginThreadAffinity(); // the OS thread must stay the same while pinned
            UIntPtr previousMask = UIntPtr.Zero;
            try
            {
                try { dpc = new DpcSampler(c.DpcIntervalMs); }
                catch (Exception e) { root.Str("dpc_error", e.GetType().Name + ": " + e.Message); }
                Thread.Sleep((int)(c.DpcBaselineSeconds * 1000));
                if (dpc != null) dpc.Phase = 1;

                using (var p = new Pacer()) root.Bool("high_res_timer", p.HighResolution);
                root.Obj("timer", TimerJitter(c));

                int effClass;
                int cpu = ChooseCpu(ReadCores(), out effClass);
                if (cpu > 63) cpu = -1; // affinity masks of group 0 hold 64 CPUs
                root.Num("ladder_cpu", cpu).Num("ladder_cpu_efficiency_class", effClass);
                if (cpu >= 0)
                {
                    previousMask = SetThreadAffinityMask(GetCurrentThread(), (UIntPtr)(1UL << cpu));
                    if (previousMask == UIntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error(), "SetThreadAffinityMask");
                }
                root.Bool("ladder_pinned", cpu >= 0);
                double nsPerIter = Calibrate(c.CalibReps);
                int hotIters = Math.Max(1, (int)Math.Round(c.LoadPct / 100.0 * 1e9 / c.Rate / nsPerIter));
                root.Obj("calibration", new Json().Num("ns_per_stage_sample", nsPerIter).Num("hot_stages_per_sample", hotIters)
                    .Num("ladder_calib_rounds", c.LadderCalibRounds));
                if (previousMask != UIntPtr.Zero) SetThreadAffinityMask(GetCurrentThread(), previousMask);

                var runs = new List<Json>();
                using (var pool = new TrackPool(Environment.ProcessorCount, c.TrackIters))
                {
                    for (int r = 0; r < c.Runs; r++)
                    {
                        var ladder = new List<Json>();
                        if (cpu >= 0) SetThreadAffinityMask(GetCurrentThread(), (UIntPtr)(1UL << cpu));
                        foreach (int b in c.Buffers) ladder.Add(Ladder(c, b, CalibrateLadder(c, b, hotIters)));
                        // the chain search uses every core: the caller thread floats again
                        if (previousMask != UIntPtr.Zero) SetThreadAffinityMask(GetCurrentThread(), previousMask);
                        var chains = new List<Json>();
                        foreach (int b in c.ChainBuffers) chains.Add(MaxTracks(c, pool, b));
                        runs.Add(new Json().Arr("ladder", ladder).Arr("chains", chains));
                    }
                }
                root.Arr("runs", runs);
            }
            finally
            {
                if (dpc != null)
                {
                    dpc.Dispose();
                    if (dpc.Error.Length > 0) root.Str("dpc_error", dpc.Error);
                    else root.Obj("dpc", new Json().Obj("baseline", dpc.Phases[0].ToJson()).Obj("load", dpc.Phases[1].ToJson()));
                }
                if (previousMask != UIntPtr.Zero) SetThreadAffinityMask(GetCurrentThread(), previousMask);
                if (mmcss != IntPtr.Zero) AvRevertMmThreadCharacteristics(mmcss);
                Thread.EndThreadAffinity();
                timeEndPeriod(1);
            }
            if (sink == double.MinValue) root.Num("sink", sink);
            return root.ToString();
        }

        // ---------------------------------------------------------------- minimal JSON writer
        sealed class Json
        {
            readonly List<string> parts = new List<string>();

            static string Q(string s)
            {
                var sb = new StringBuilder("\"");
                foreach (char ch in s)
                {
                    if (ch == '"' || ch == '\\') sb.Append('\\').Append(ch);
                    else if (ch < ' ') sb.Append("\\u").Append(((int)ch).ToString("x4"));
                    else sb.Append(ch);
                }
                return sb.Append('"').ToString();
            }

            public Json Num(string k, double v)
            {
                string text = double.IsNaN(v) || double.IsInfinity(v) ? "null" : v.ToString("R", CultureInfo.InvariantCulture);
                parts.Add(Q(k) + ":" + text); return this;
            }
            public Json Str(string k, string v) { parts.Add(Q(k) + ":" + Q(v)); return this; }
            public Json Bool(string k, bool v) { parts.Add(Q(k) + ":" + (v ? "true" : "false")); return this; }
            public Json Obj(string k, Json v) { parts.Add(Q(k) + ":" + v); return this; }
            public Json Arr(string k, List<Json> items)
            {
                var texts = new List<string>();
                foreach (var i in items) texts.Add(i.ToString());
                parts.Add(Q(k) + ":[" + string.Join(",", texts) + "]"); return this;
            }
            public override string ToString() { return "{" + string.Join(",", parts) + "}"; }
        }
    }
}
