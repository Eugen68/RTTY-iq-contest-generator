using System.Text;
using System.Text.RegularExpressions;

namespace Ftdx10Sim;

/// <summary>
/// O inregistrare IQ incarcata in memorie: WAV stereo (I stanga, Q dreapta), PCM 16 bit sau float 32, cu centrul RF
/// din chunk-ul "auxi" (generatorul, HDSDR, SDRuno, RttyDecoder) sau din nume ("_14085000Hz", "_14085kHz").
/// 60 de minute la 6400 S/s ocupa ~180 MB.
/// </summary>
public sealed class IqRecording
{
    private IqRecording(float[] iq, int rate, long? centerHz, DateTime? startUtc, string path)
    {
        Iq = iq; SampleRate = rate; CenterHz = centerHz; StartUtc = startUtc; Path = path;
    }

    /// <summary>I, Q intercalate, pe scara -1..1.</summary>
    public float[] Iq { get; }
    public int SampleRate { get; }
    public long Pairs => Iq.Length / 2;
    public double DurationSec => (double)Pairs / SampleRate;
    /// <summary>Centrul RF (Hz), sau null daca fisierul nu il are.</summary>
    public long? CenterHz { get; }
    public DateTime? StartUtc { get; }
    public string Path { get; }

    public static IqRecording Load(string path)
    {
        using var r = new BinaryReader(File.OpenRead(path));
        if (Ascii(r, 4) != "RIFF") throw new InvalidDataException("Nu e un fisier WAV (RIFF).");
        r.ReadUInt32();
        if (Ascii(r, 4) != "WAVE") throw new InvalidDataException("Nu e un fisier WAV (WAVE).");
        int channels = 0, rate = 0, bits = 0, format = 0;
        long? center = null;
        DateTime? start = null;
        while (r.BaseStream.Position + 8 <= r.BaseStream.Length)
        {
            string id = Ascii(r, 4);
            long size = r.ReadUInt32();
            long next = r.BaseStream.Position + size + (size & 1);
            if (id == "fmt ")
            {
                format = r.ReadUInt16();
                channels = r.ReadUInt16();
                rate = r.ReadInt32();
                r.ReadInt32(); r.ReadUInt16();
                bits = r.ReadUInt16();
                if (format == 0xFFFE && size >= 26) { r.ReadUInt16(); r.ReadUInt32(); format = r.ReadUInt16(); }
            }
            else if (id == "auxi" && size >= 36)
            {
                start = SystemTime(r);
                SystemTime(r);
                uint hz = r.ReadUInt32();
                if (hz > 0) center = hz;
            }
            else if (id == "data")
            {
                if (channels != 2) throw new InvalidDataException($"IQ inseamna stereo (I si Q); fisierul are {channels} canale.");
                bool isFloat = format == 3 && bits == 32;
                if (!isFloat && !(format == 1 && bits == 16))
                    throw new InvalidDataException($"Format WAV nesuportat ({format}, {bits} biti): doar PCM 16 bit sau float 32.");
                long bytes = Math.Min(size, r.BaseStream.Length - r.BaseStream.Position);
                long values = bytes / (isFloat ? 4 : 2) / 2 * 2;
                if (values > Array.MaxLength) throw new InvalidDataException("Fisierul e prea mare pentru memorie.");
                var iq = new float[values];
                var raw = r.ReadBytes((int)Math.Min(bytes, values * (isFloat ? 4 : 2)));
                if (isFloat) Buffer.BlockCopy(raw, 0, iq, 0, raw.Length);
                else for (int i = 0; i < iq.Length; i++) iq[i] = BitConverter.ToInt16(raw, 2 * i) / 32768f;
                return new IqRecording(iq, rate, center ?? CenterFromName(path), start, path);
            }
            r.BaseStream.Position = next;
        }
        throw new InvalidDataException("Fisierul WAV nu are date.");
    }

    /// <summary>
    /// "_14085000Hz" sau "_14085kHz" / "_7025kHz" in nume (ca RttyDecoder / HDSDR). Cifrele nu au un minim (pe 160 m
    /// kHz-ii au 4 cifre); sub 10 kHz ("_440Hz") e un ton, nu o frecventa RF.
    /// </summary>
    public static long? CenterFromName(string path)
    {
        var m = Regex.Match(System.IO.Path.GetFileNameWithoutExtension(path), @"_(\d{1,10})(k?)Hz(?:_|$)", RegexOptions.IgnoreCase);
        if (!m.Success || !long.TryParse(m.Groups[1].Value, out long hz)) return null;
        if (m.Groups[2].Length > 0) hz *= 1000;
        return hz >= 10_000 ? hz : null;
    }

    /// <summary>Pentru teste: o inregistrare din memorie.</summary>
    internal static IqRecording FromSamples(float[] iq, int rate, long? centerHz) => new(iq, rate, centerHz, null, "memorie");

    private static string Ascii(BinaryReader r, int n) => Encoding.ASCII.GetString(r.ReadBytes(n));

    private static DateTime? SystemTime(BinaryReader r)
    {
        var v = new ushort[8];
        for (int i = 0; i < 8; i++) v[i] = r.ReadUInt16();
        try { return new DateTime(v[0], v[1], v[3], v[4], v[5], v[6], v[7], DateTimeKind.Utc); }
        catch (ArgumentOutOfRangeException) { return null; }
    }
}
