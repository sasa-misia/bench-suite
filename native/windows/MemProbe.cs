// MemProbe: memory latency ladder and read bandwidth for bench-suite (domain `memory`).
//
// Latency: pointer chase over 64-byte nodes (one per cache line) linked in a single random
// cycle (Sattolo's algorithm), so every load depends on the previous one and hardware
// prefetchers cannot guess the next line. Normal 4 KB pages (no large pages): DRAM figures
// include TLB misses, as real applications with big working sets see them.
// The measuring thread is pinned to a core of the highest efficiency class (a P-core on
// hybrid CPUs), and the caches of that core are reported from GetLogicalProcessorInformationEx.
// Bandwidth: sequential scalar 64-bit reads (8 independent accumulators; the .NET Framework JIT
// does not vectorise) of a buffer of --bw-mb x 10^6 bytes, 1 thread (the pinned main thread)
// and one thread per logical CPU. One warm-up pass, then each pass is timed from the earliest
// thread start to the latest thread end, every thread timing its own loop after all threads
// exist. native/portable/memprobe.c runs the same workload on Linux/macOS.
//
// Built by benchsuite.core.native (csc.exe of .NET Framework 4.x: C# 5, /unsafe).
// stdout is exactly one JSON document; errors go to stderr with exit code 1.
//
// Args: --min-kb N --max-kb N --steps N --min-ms N --runs N --bw-mb N --bw-runs N
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace BenchSuite
{
    static unsafe class MemProbe
    {
        const int NodeBytes = 64;
        const int ChunkSteps = 1 << 16;      // accesses between two clock reads
        const int WarmSteps = 1 << 20;       // accesses before timing a ladder point
        const uint MemCommitReserve = 0x3000;
        const uint MemRelease = 0x8000;
        const uint PageReadWrite = 0x04;
        const int RelationProcessorCore = 0;
        const int RelationCache = 2;
        const int RelationAll = 0xffff;

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool GetLogicalProcessorInformationEx(int relation, IntPtr buffer, ref uint length);
        [DllImport("kernel32.dll")]
        static extern IntPtr GetCurrentThread();
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern UIntPtr SetThreadAffinityMask(IntPtr thread, UIntPtr mask);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern IntPtr VirtualAlloc(IntPtr address, UIntPtr size, uint type, uint protect);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool VirtualFree(IntPtr address, UIntPtr size, uint type);

        static long sink;

        class Core { public int EfficiencyClass; public int Group; public ulong Mask; }
        class Cache { public int Level; public int Type; public long SizeBytes; public int Line; public int Assoc; public int Group; public ulong Mask; }

        static string F(double v) { return v.ToString("0.###", CultureInfo.InvariantCulture); }

        static int Popcount(ulong v) { int n = 0; while (v != 0) { v &= v - 1; n++; } return n; }

        static int LowestBit(ulong v) { int i = 0; while ((v & 1UL) == 0) { v >>= 1; i++; } return i; }

        // ---- topology ----------------------------------------------------------------------

        static void ReadTopology(List<Core> cores, List<Cache> caches)
        {
            uint len = 0;
            GetLogicalProcessorInformationEx(RelationAll, IntPtr.Zero, ref len);
            if (len == 0) throw new InvalidOperationException("GetLogicalProcessorInformationEx size query failed: " + Marshal.GetLastWin32Error());
            IntPtr buf = Marshal.AllocHGlobal((int)len);
            try
            {
                if (!GetLogicalProcessorInformationEx(RelationAll, buf, ref len))
                    throw new InvalidOperationException("GetLogicalProcessorInformationEx failed: " + Marshal.GetLastWin32Error());
                long offset = 0;
                while (offset < len)
                {
                    byte* rec = (byte*)buf + offset;
                    int relation = *(int*)rec;
                    int size = *(int*)(rec + 4);
                    if (relation == RelationProcessorCore)
                    {
                        // PROCESSOR_RELATIONSHIP: Flags@8, EfficiencyClass@9, GroupCount@30, GroupMask[0]@32
                        var c = new Core();
                        c.EfficiencyClass = rec[9];
                        c.Mask = *(ulong*)(rec + 32);
                        c.Group = *(ushort*)(rec + 40);
                        cores.Add(c);
                    }
                    else if (relation == RelationCache)
                    {
                        // CACHE_RELATIONSHIP: Level@8, Associativity@9, LineSize@10, CacheSize@12, Type@16, GroupMask@40
                        var k = new Cache();
                        k.Level = rec[8];
                        k.Assoc = rec[9];
                        k.Line = *(ushort*)(rec + 10);
                        k.SizeBytes = *(uint*)(rec + 12);
                        k.Type = *(int*)(rec + 16);
                        k.Mask = *(ulong*)(rec + 40);
                        k.Group = *(ushort*)(rec + 48);
                        caches.Add(k);
                    }
                    if (size <= 0) break;
                    offset += size;
                }
            }
            finally { Marshal.FreeHGlobal(buf); }
        }

        // Pick a core of the highest efficiency class (P-core), not the first one if possible
        // (logical CPU 0 handles most interrupts); return its lowest logical CPU in group 0.
        static int ChooseCpu(List<Core> cores, out int efficiencyClass)
        {
            int best = -1;
            foreach (var c in cores) if (c.Group == 0 && c.EfficiencyClass > best) best = c.EfficiencyClass;
            efficiencyClass = best;
            var candidates = new List<Core>();
            foreach (var c in cores) if (c.Group == 0 && c.EfficiencyClass == best) candidates.Add(c);
            if (candidates.Count == 0) return -1;
            var chosen = candidates.Count > 1 ? candidates[1] : candidates[0];
            return LowestBit(chosen.Mask);
        }

        static string CacheType(int t) { return t == 0 ? "unified" : t == 1 ? "instruction" : t == 2 ? "data" : "trace"; }

        // ---- latency -----------------------------------------------------------------------

        static ulong rngState = 0x9E3779B97F4A7C15UL;
        static ulong NextRandom()
        {
            ulong x = rngState;
            x ^= x << 13; x ^= x >> 7; x ^= x << 17;
            rngState = x;
            return x;
        }

        // Link `nodes` cache-line nodes of `buf` into one random cycle (Sattolo's algorithm).
        static void BuildChain(byte* buf, int nodes)
        {
            var perm = new int[nodes];
            for (int i = 0; i < nodes; i++) perm[i] = i;
            for (int i = nodes - 1; i > 0; i--)
            {
                int j = (int)(NextRandom() % (ulong)i);   // j in [0, i): single cycle
                int t = perm[i]; perm[i] = perm[j]; perm[j] = t;
            }
            for (int i = 0; i < nodes; i++)
                *(byte**)(buf + (long)i * NodeBytes) = buf + (long)perm[i] * NodeBytes;
        }

        static byte* Chase(byte* p, long steps)
        {
            for (long i = 0; i < steps; i += 16)
            {
                p = *(byte**)p; p = *(byte**)p; p = *(byte**)p; p = *(byte**)p;
                p = *(byte**)p; p = *(byte**)p; p = *(byte**)p; p = *(byte**)p;
                p = *(byte**)p; p = *(byte**)p; p = *(byte**)p; p = *(byte**)p;
                p = *(byte**)p; p = *(byte**)p; p = *(byte**)p; p = *(byte**)p;
            }
            return p;
        }

        static double MeasureNs(byte* buf, double minMs)
        {
            byte* p = buf;
            long steps = 0;
            var sw = Stopwatch.StartNew();
            while (sw.Elapsed.TotalMilliseconds < minMs)
            {
                p = Chase(p, ChunkSteps);
                steps += ChunkSteps;
            }
            sw.Stop();
            sink += (long)p;
            return sw.Elapsed.TotalMilliseconds * 1e6 / steps;
        }

        static List<long> LadderSizes(long minKb, long maxKb, int steps)
        {
            var sizes = new List<long>();
            for (int k = 0; ; k++)
            {
                double kb = minKb * Math.Pow(2.0, (double)k / steps);
                long bytes = ((long)Math.Round(kb * 1024.0) / NodeBytes) * NodeBytes;
                if (bytes > maxKb * 1024L) break;
                if (sizes.Count == 0 || sizes[sizes.Count - 1] != bytes) sizes.Add(bytes);
            }
            return sizes;
        }

        // ---- bandwidth ---------------------------------------------------------------------

        static long SumRange(long* data, long count)
        {
            long s0 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, s5 = 0, s6 = 0, s7 = 0;
            long i = 0;
            for (; i + 8 <= count; i += 8)
            {
                s0 += data[i]; s1 += data[i + 1]; s2 += data[i + 2]; s3 += data[i + 3];
                s4 += data[i + 4]; s5 += data[i + 5]; s6 += data[i + 6]; s7 += data[i + 7];
            }
            for (; i < count; i++) s0 += data[i];
            return s0 + s1 + s2 + s3 + s4 + s5 + s6 + s7;
        }

        static double ReadPass(long* data, long count, int threads)
        {
            if (threads == 1)
            {
                var sw1 = Stopwatch.StartNew();
                sink += SumRange(data, count);
                return count * 8.0 / sw1.Elapsed.TotalSeconds / 1e9;
            }
            var start = new Barrier(threads);
            var workers = new Thread[threads];
            long[] partial = new long[threads * 8];  // one cache line per thread
            long[] begin = new long[threads];
            long[] end = new long[threads];
            for (int t = 0; t < threads; t++)
            {
                int id = t;
                workers[t] = new Thread(() =>
                {
                    long lo = count * id / threads, hi = count * (id + 1) / threads;
                    start.SignalAndWait();
                    long t0 = Stopwatch.GetTimestamp();
                    long sum = SumRange(data + lo, hi - lo);
                    end[id] = Stopwatch.GetTimestamp();
                    begin[id] = t0;
                    partial[id * 8] = sum;
                });
                workers[t].IsBackground = true;
                workers[t].Start();
            }
            foreach (var w in workers) w.Join();
            long first = begin[0], last = end[0];
            for (int t = 0; t < threads; t++)
            {
                if (begin[t] < first) first = begin[t];
                if (end[t] > last) last = end[t];
                sink += partial[t * 8];
            }
            double seconds = (double)(last - first) / Stopwatch.Frequency;
            return count * 8.0 / seconds / 1e9;
        }

        static string Series(List<double> values)
        {
            var parts = new List<string>();
            foreach (var v in values) parts.Add(F(v));
            return "[" + string.Join(",", parts) + "]";
        }

        static List<double> ReadBandwidth(long* data, long count, int threads, int runs)
        {
            ReadPass(data, count, threads);  // warm-up
            var values = new List<double>();
            for (int r = 0; r < runs; r++) values.Add(ReadPass(data, count, threads));
            return values;
        }

        // ---- main --------------------------------------------------------------------------

        static long Arg(string[] args, string name, long fallback)
        {
            for (int i = 0; i + 1 < args.Length; i++)
                if (args[i] == name) return long.Parse(args[i + 1], CultureInfo.InvariantCulture);
            return fallback;
        }

        static IntPtr Alloc(long bytes)
        {
            IntPtr p = VirtualAlloc(IntPtr.Zero, (UIntPtr)(ulong)bytes, MemCommitReserve, PageReadWrite);
            if (p == IntPtr.Zero) throw new OutOfMemoryException("VirtualAlloc of " + bytes + " bytes failed: " + Marshal.GetLastWin32Error());
            return p;
        }

        static int Main(string[] args)
        {
            try { return Run(args); }
            catch (Exception ex)
            {
                Console.Error.WriteLine("MemProbe error: " + ex);
                return 1;
            }
        }

        static int Run(string[] args)
        {
            long minKb = Arg(args, "--min-kb", 16);
            long maxKb = Arg(args, "--max-kb", 512 * 1024);
            int steps = (int)Arg(args, "--steps", 2);
            double minMs = Arg(args, "--min-ms", 100);
            int runs = (int)Arg(args, "--runs", 3);
            long bwMb = Arg(args, "--bw-mb", 256);
            int bwRuns = (int)Arg(args, "--bw-runs", 3);
            if (minKb < 1 || maxKb < minKb || steps < 1 || runs < 1 || bwMb < 1 || bwRuns < 1)
                throw new ArgumentException("invalid arguments");

            // The class of the process (High) is given by who starts it: core/scheduling.py.
            Thread.CurrentThread.Priority = ThreadPriority.Highest;
            Thread.BeginThreadAffinity();

            var cores = new List<Core>();
            var caches = new List<Cache>();
            ReadTopology(cores, caches);
            int effClass;
            int cpu = ChooseCpu(cores, out effClass);
            bool pinned = false;
            if (cpu >= 0)
                pinned = SetThreadAffinityMask(GetCurrentThread(), (UIntPtr)(1UL << cpu)) != UIntPtr.Zero;

            var json = new StringBuilder();
            json.Append("{\"probe\":\"MemProbe\",\"version\":3,\"node_bytes\":").Append(NodeBytes);
            json.Append(",\"cpu\":{\"logical\":").Append(Environment.ProcessorCount)
                .Append(",\"cores\":").Append(cores.Count)
                .Append(",\"pinned_cpu\":").Append(cpu)
                .Append(",\"efficiency_class\":").Append(effClass)
                .Append(",\"pinned\":").Append(pinned ? "true" : "false").Append("}");

            json.Append(",\"caches\":[");
            bool first = true;
            foreach (var k in caches)
            {
                if (cpu < 0 || k.Group != 0 || (k.Mask & (1UL << cpu)) == 0) continue;
                if (!first) json.Append(",");
                first = false;
                json.Append("{\"level\":").Append(k.Level)
                    .Append(",\"type\":\"").Append(CacheType(k.Type)).Append("\"")
                    .Append(",\"size_kb\":").Append(k.SizeBytes / 1024)
                    .Append(",\"line\":").Append(k.Line)
                    .Append(",\"assoc\":").Append(k.Assoc)
                    .Append(",\"shared_cpus\":").Append(Popcount(k.Mask)).Append("}");
            }
            json.Append("]");

            var sizes = LadderSizes(minKb, maxKb, steps);
            long maxBytes = sizes[sizes.Count - 1];
            IntPtr chain = Alloc(maxBytes);
            json.Append(",\"ladder\":[");
            try
            {
                for (int s = 0; s < sizes.Count; s++)
                {
                    byte* buf = (byte*)chain;
                    int nodes = (int)(sizes[s] / NodeBytes);
                    BuildChain(buf, nodes);
                    sink += (long)Chase(buf, Math.Min((long)nodes, WarmSteps));
                    var ns = new List<double>();
                    for (int r = 0; r < runs; r++) ns.Add(MeasureNs(buf, minMs));
                    if (s > 0) json.Append(",");
                    json.Append("{\"bytes\":").Append(sizes[s]).Append(",\"ns\":").Append(Series(ns)).Append("}");
                }
            }
            finally { VirtualFree(chain, UIntPtr.Zero, MemRelease); }
            json.Append("]");

            long bwBytes = bwMb * 1000L * 1000L;
            long count = bwBytes / 8;
            IntPtr bw = Alloc(count * 8);
            try
            {
                long* data = (long*)bw;
                for (long i = 0; i < count; i++) data[i] = i;
                int threads = Environment.ProcessorCount;
                var one = ReadBandwidth(data, count, 1, bwRuns);
                var all = ReadBandwidth(data, count, threads, bwRuns);
                json.Append(",\"read_bw\":{\"buffer_mb\":").Append(bwMb)
                    .Append(",\"gbs_1t\":").Append(Series(one))
                    .Append(",\"threads_nt\":").Append(threads)
                    .Append(",\"gbs_nt\":").Append(Series(all)).Append("}");
            }
            finally { VirtualFree(bw, UIntPtr.Zero, MemRelease); }

            json.Append(",\"checksum\":").Append(sink & 0xffff).Append("}");
            Console.WriteLine(json.ToString());
            return 0;
        }
    }
}
