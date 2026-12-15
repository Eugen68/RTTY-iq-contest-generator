using System.Globalization;

namespace Ftdx10Sim;

/// <summary>
/// Jurnalul simularii, langa WAV: "Sim_&lt;fisier&gt;_&lt;ora UTC&gt;.txt". Fiecare linie spune ora UTC (si locala) a
/// unei porniri, pauze, mutari, repetari sau QSY, cu pozitia din fisier, ca sa se poata lega jurnalul skimmer-ului
/// (care, pe cablul virtual, vede ora reala, nu pozitia din WAV) de adevarul generatorului:
/// pozitia = pos + (ora - ora ultimei linii PLAY / SEEK / LOOP), cat timp ruleaza.
/// <code>
/// # Ftdx10Sim jurnal
/// # wav  rtty_contest_...wav
/// # rate 6400  centru 14085000  durata 600.000
/// 2026-12-15T10:26:01.123Z  12:26:01.123  PLAY   pos 0.000
/// 2026-12-15T10:27:11.500Z  12:27:11.500  QSY    pos 70.377  FA 14086250 RTTY-L
/// </code>
/// </summary>
public sealed class SimLog : IDisposable
{
    private readonly StreamWriter _writer;
    private readonly object _lock = new();
    private readonly Func<DateTime> _now;

    public SimLog(string path, IqRecording rec, long centerHz, Func<DateTime>? utcNow = null)
    {
        Path = path;
        _now = utcNow ?? (() => DateTime.UtcNow);
        _writer = new StreamWriter(path, append: false) { AutoFlush = true, NewLine = "\r\n" };
        _writer.WriteLine("# Ftdx10Sim jurnal");
        _writer.WriteLine($"# wav  {System.IO.Path.GetFileName(rec.Path)}");
        _writer.WriteLine(string.Create(CultureInfo.InvariantCulture,
            $"# rate {rec.SampleRate}  centru {centerHz}  durata {rec.DurationSec:F3}"));
        if (rec.StartUtc is { } st)
            _writer.WriteLine($"# start-wav {st:yyyy-MM-ddTHH:mm:ss}Z");
    }

    public string Path { get; }

    /// <summary>Numele implicit: langa WAV, cu ora UTC de acum.</summary>
    public static string DefaultPath(string wavPath, DateTime utc) =>
        System.IO.Path.Combine(System.IO.Path.GetDirectoryName(System.IO.Path.GetFullPath(wavPath)) ?? ".",
            $"Sim_{System.IO.Path.GetFileNameWithoutExtension(wavPath)}_{utc:yyyyMMdd_HHmmss}Z.txt");

    public void Event(string kind, double positionSec, string? detail = null)
    {
        var utc = _now();
        var local = utc.ToLocalTime();
        string line = string.Create(CultureInfo.InvariantCulture,
            $"{utc:yyyy-MM-ddTHH:mm:ss.fff}Z  {local:HH:mm:ss.fff}  {kind,-6} pos {positionSec:F3}");
        if (!string.IsNullOrEmpty(detail)) line += "  " + detail;
        lock (_lock) _writer.WriteLine(line);
    }

    public void Dispose()
    {
        lock (_lock) _writer.Dispose();
    }
}
