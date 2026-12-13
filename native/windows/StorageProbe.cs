// StorageProbe: sustained sequential write curve (SLC-cache cliff) for storage.sustained_write.
//
// Writes one large file with FILE_FLAG_NO_BUFFERING | FILE_FLAG_WRITE_THROUGH (no OS cache, no
// lazy writer: every byte reaches the device before WriteFile returns), sequentially at queue
// depth 1 with large blocks taken from a random (incompressible) buffer, and reports the time of
// every chunk so the caller can find where the drive's SLC cache runs out.
//
// Usage: StorageProbe.exe --file <path> --total-bytes N --chunk-bytes N --block-bytes N
//                         --buffer-bytes N --max-seconds S
// Output: one JSON document on stdout. Errors: message on stderr, exit code 2.
// The test file is always deleted before exit.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace BenchSuite
{
    static class StorageProbe
    {
        const uint GENERIC_WRITE = 0x40000000;
        const uint CREATE_ALWAYS = 2;
        const uint FILE_FLAG_NO_BUFFERING = 0x20000000;
        const uint FILE_FLAG_WRITE_THROUGH = 0x80000000;
        const uint FILE_FLAG_SEQUENTIAL_SCAN = 0x08000000;
        const uint MEM_COMMIT = 0x1000;
        const uint MEM_RESERVE = 0x2000;
        const uint MEM_RELEASE = 0x8000;
        const uint PAGE_READWRITE = 0x04;
        const int SECTOR_ALIGN = 4096; // multiple of 512e and 4Kn sector sizes

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr security,
            uint disposition, uint flags, IntPtr template);

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern unsafe bool WriteFile(SafeFileHandle file, byte* buffer, uint count,
            out uint written, IntPtr overlapped);

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool FlushFileBuffers(SafeFileHandle file);

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern IntPtr VirtualAlloc(IntPtr address, UIntPtr size, uint type, uint protect);

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool VirtualFree(IntPtr address, UIntPtr size, uint type);

        static string F(double v) { return v.ToString("R", CultureInfo.InvariantCulture); }

        static string Esc(string s) { return s.Replace("\\", "\\\\").Replace("\"", "\\\""); }

        static Dictionary<string, string> ParseArgs(string[] args)
        {
            var d = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            for (int i = 0; i + 1 < args.Length; i += 2)
            {
                if (!args[i].StartsWith("--")) throw new ArgumentException("unexpected argument " + args[i]);
                d[args[i].Substring(2)] = args[i + 1];
            }
            foreach (var k in new[] { "file", "total-bytes", "chunk-bytes", "block-bytes", "buffer-bytes", "max-seconds" })
                if (!d.ContainsKey(k)) throw new ArgumentException("missing --" + k);
            return d;
        }

        static long Long(Dictionary<string, string> a, string k)
        {
            long v = long.Parse(a[k], CultureInfo.InvariantCulture);
            if (v <= 0) throw new ArgumentException("--" + k + " must be positive");
            return v;
        }

        static int Main(string[] args)
        {
            try { return Run(args); }
            catch (Exception ex)
            {
                Console.Error.WriteLine("StorageProbe error: " + ex.GetType().Name + ": " + ex.Message);
                return 2;
            }
        }

        static unsafe int Run(string[] args)
        {
            var a = ParseArgs(args);
            string file = a["file"];
            long total = Long(a, "total-bytes");
            long chunk = Long(a, "chunk-bytes");
            long block = Long(a, "block-bytes");
            long bufferSize = Long(a, "buffer-bytes");
            double maxSeconds = double.Parse(a["max-seconds"], CultureInfo.InvariantCulture);
            if (block % SECTOR_ALIGN != 0 || chunk % block != 0 || bufferSize % block != 0 || total % block != 0)
                throw new ArgumentException("block must be 4 KiB aligned and divide chunk, buffer and total");

            IntPtr buf = VirtualAlloc(IntPtr.Zero, (UIntPtr)bufferSize, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
            if (buf == IntPtr.Zero) throw new OutOfMemoryException("VirtualAlloc failed: " + Marshal.GetLastWin32Error());
            var chunkBytes = new List<long>();
            var chunkSeconds = new List<double>();
            long written = 0;
            string stopReason = "complete";
            double flushSeconds = 0, elapsed = 0;
            try
            {
                var random = new byte[bufferSize];
                new Random(20261213).NextBytes(random);
                Marshal.Copy(random, 0, buf, random.Length);
                byte* basePtr = (byte*)buf.ToPointer();

                using (var h = CreateFile(file, GENERIC_WRITE, 0, IntPtr.Zero, CREATE_ALWAYS,
                    FILE_FLAG_NO_BUFFERING | FILE_FLAG_WRITE_THROUGH | FILE_FLAG_SEQUENTIAL_SCAN, IntPtr.Zero))
                {
                    if (h.IsInvalid) throw new IOException("CreateFile failed: Win32 error " + Marshal.GetLastWin32Error());
                    var all = Stopwatch.StartNew();
                    var sw = Stopwatch.StartNew();
                    long inChunk = 0, offset = 0;
                    while (written < total)
                    {
                        uint done;
                        if (!WriteFile(h, basePtr + offset, (uint)block, out done, IntPtr.Zero) || done != block)
                            throw new IOException("WriteFile failed at byte " + written + ": Win32 error " + Marshal.GetLastWin32Error());
                        written += block;
                        inChunk += block;
                        offset = (offset + block) % bufferSize;
                        if (inChunk == chunk)
                        {
                            chunkBytes.Add(inChunk);
                            chunkSeconds.Add(sw.Elapsed.TotalSeconds);
                            sw.Restart();
                            inChunk = 0;
                            if (all.Elapsed.TotalSeconds >= maxSeconds && written < total) { stopReason = "time_limit"; break; }
                        }
                    }
                    if (inChunk > 0) { chunkBytes.Add(inChunk); chunkSeconds.Add(sw.Elapsed.TotalSeconds); }
                    var fl = Stopwatch.StartNew();
                    if (!FlushFileBuffers(h)) throw new IOException("FlushFileBuffers failed: Win32 error " + Marshal.GetLastWin32Error());
                    flushSeconds = fl.Elapsed.TotalSeconds;
                    elapsed = all.Elapsed.TotalSeconds;
                }
            }
            finally
            {
                VirtualFree(buf, UIntPtr.Zero, MEM_RELEASE);
                if (File.Exists(file)) File.Delete(file);
            }

            var sb = new StringBuilder();
            sb.Append("{\"file\":\"").Append(Esc(file)).Append("\",");
            sb.Append("\"block_bytes\":").Append(block).Append(',');
            sb.Append("\"chunk_bytes\":").Append(chunk).Append(',');
            sb.Append("\"requested_bytes\":").Append(total).Append(',');
            sb.Append("\"written_bytes\":").Append(written).Append(',');
            sb.Append("\"elapsed_s\":").Append(F(elapsed)).Append(',');
            sb.Append("\"flush_s\":").Append(F(flushSeconds)).Append(',');
            sb.Append("\"stop_reason\":\"").Append(stopReason).Append("\",");
            sb.Append("\"chunks\":[");
            for (int i = 0; i < chunkBytes.Count; i++)
            {
                if (i > 0) sb.Append(',');
                sb.Append("{\"bytes\":").Append(chunkBytes[i]).Append(",\"seconds\":").Append(F(chunkSeconds[i])).Append('}');
            }
            sb.Append("]}");
            Console.WriteLine(sb.ToString());
            return 0;
        }
    }
}
