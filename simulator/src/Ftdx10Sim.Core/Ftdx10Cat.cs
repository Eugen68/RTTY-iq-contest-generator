using System.Globalization;
using System.Text;

namespace Ftdx10Sim;

/// <summary>Starea statiei simulate.</summary>
/// <param name="Split">ST: 0 oprit, 1 pornit, 2 pornit cu +5 kHz.</param>
/// <param name="TxOnSub">FT: emisia pe VFO-B (sub).</param>
public sealed record RigState(
    long VfoAHz, long VfoBHz, RigMode Mode, bool Transmitting, int Split, bool TxOnSub, bool AutoInfo, bool PowerOn)
{
    public static RigState Default(long hz) => new(hz, hz, RigMode.RttyL, false, 0, false, false, true);
}

/// <summary>
/// Partea de statie a protocolului CAT Yaesu FTDX10: comenzi ASCII terminate cu ';'. O comanda de citire ("FA;")
/// primeste raspunsul ("FA014085000;"), una de scriere ("FA014085000;") nu raspunde nimic, ca statia; cu
/// Auto Information pornit (AI1) statia anunta singura fiecare schimbare (FA, FB, MD0, TX, ST, FT), si cele venite
/// din program, si cele de la butoanele ei. O comanda necunoscuta sau gresita primeste "?;".
/// </summary>
public sealed class Ftdx10Cat
{
    /// <summary>Raspunsul la ID; (FTDX10).</summary>
    public const string RadioId = "0761";

    public const long MinHz = 30_000;
    public const long MaxHz = 75_000_000;

    private readonly object _lock = new();
    private readonly StringBuilder _buffer = new();
    private RigState _state;

    public Ftdx10Cat(RigState initial) => _state = initial;

    public RigState State { get { lock (_lock) return _state; } }

    /// <summary>Textul de trimis pe portul serial (raspunsuri si anunturi AI).</summary>
    public event Action<string>? Reply;

    /// <summary>Starea s-a schimbat (din CAT sau din butoanele simulatorului).</summary>
    public event Action<RigState>? StateChanged;

    /// <summary>Pentru jurnalul traficului: comanda primita si raspunsul (null = fara raspuns).</summary>
    public event Action<string, string?>? Traffic;

    /// <summary>Nivelul S-metrului pentru SM0; (0..255).</summary>
    public Func<int>? SMeter { get; set; }

    /// <summary>Text primit pe portul serial (poate veni in bucati; comenzile se termina cu ';').</summary>
    public void Receive(string text)
    {
        var commands = new List<string>();
        lock (_lock)
        {
            foreach (char c in text)
            {
                if (c == ';') { commands.Add(_buffer.ToString()); _buffer.Clear(); }
                else if (!char.IsWhiteSpace(c) && _buffer.Length < 64) _buffer.Append(char.ToUpperInvariant(c));
            }
        }
        foreach (var cmd in commands) Execute(cmd);
    }

    // --- butoanele simulatorului (ca butoanele statiei) ---

    public void SetVfoA(long hz) => Change(s => s with { VfoAHz = Math.Clamp(hz, MinHz, MaxHz) });

    public void SetVfoB(long hz) => Change(s => s with { VfoBHz = Math.Clamp(hz, MinHz, MaxHz) });

    public void SetMode(RigMode mode) => Change(s => s with { Mode = mode });

    /// <summary>Emisie din afara CAT-ului (PTT pe RTS / DTR, vazut de simulator pe CTS / DSR).</summary>
    public void SetTransmit(bool tx) => Change(s => s with { Transmitting = tx });

    // --- comenzile ---

    private void Execute(string cmd)
    {
        string? reply = Answer(cmd);
        Traffic?.Invoke(cmd + ";", reply);
        if (reply != null) Reply?.Invoke(reply);
    }

    private string? Answer(string cmd)
    {
        if (cmd.Length < 2) return "?;";
        string p = cmd[..2], a = cmd[2..];
        var s = State;
        switch (p)
        {
            case "FA":
            case "FB":
                if (a.Length == 0) return Freq(p, p == "FA" ? s.VfoAHz : s.VfoBHz);
                if (a.Length != 9 || !a.All(char.IsAsciiDigit)) return "?;";
                long hz = long.Parse(a, CultureInfo.InvariantCulture);
                if (hz < MinHz || hz > MaxHz) return "?;";
                Change(x => p == "FA" ? x with { VfoAHz = hz } : x with { VfoBHz = hz });
                return null;
            case "MD":
                if (a == "0") return $"MD0{RigModes.Code(s.Mode)};";
                if (a.Length == 2 && a[0] == '0' && RigModes.FromCode(a[1]) is { } m) { Change(x => x with { Mode = m }); return null; }
                return "?;";
            case "TX":
                if (a.Length == 0) return s.Transmitting ? "TX1;" : "TX0;";
                if (a is "0" or "1" or "2") { Change(x => x with { Transmitting = a != "0" }); return null; }
                return "?;";
            case "AI":
                if (a.Length == 0) return s.AutoInfo ? "AI1;" : "AI0;";
                if (a is "0" or "1") { Change(x => x with { AutoInfo = a == "1" }); return null; }
                return "?;";
            case "ST":
                if (a.Length == 0) return $"ST{s.Split};";
                if (a is "0" or "1" or "2") { Change(x => x with { Split = a[0] - '0' }); return null; }
                return "?;";
            case "FT":
                if (a.Length == 0) return s.TxOnSub ? "FT1;" : "FT0;";
                // FT0 / FT2 = emisia pe main, FT1 / FT3 = pe sub
                if (a is "0" or "1" or "2" or "3") { Change(x => x with { TxOnSub = a is "1" or "3" }); return null; }
                return "?;";
            case "VS":
                if (a.Length == 0) return "VS0;";
                return a is "0" or "1" ? null : "?;";
            case "ID":
                return a.Length == 0 ? $"ID{RadioId};" : "?;";
            case "PS":
                if (a.Length == 0) return s.PowerOn ? "PS1;" : "PS0;";
                if (a is "0" or "1") { Change(x => x with { PowerOn = a == "1" }); return null; }
                return "?;";
            case "IF":
                return a.Length == 0 ? Info("IF", s.VfoAHz, s.Mode) : "?;";
            case "OI":
                return a.Length == 0 ? Info("OI", s.VfoBHz, s.Mode) : "?;";
            case "SM":
                if (a != "0") return "?;";
                int level = Math.Clamp(SMeter?.Invoke() ?? 0, 0, 255);
                return $"SM0{level:D3};";
            default:
                return "?;";
        }
    }

    private static string Freq(string p, long hz) => p + hz.ToString("D9", CultureInfo.InvariantCulture) + ";";

    /// <summary>
    /// IF / OI: canal de memorie (3), frecventa (9), clarifier (+0000), RX clar, TX clar, mod, VFO/memorie, CTCSS,
    /// 00, shift repetor.
    /// </summary>
    internal static string Info(string p, long hz, RigMode mode) =>
        $"{p}000{hz.ToString("D9", CultureInfo.InvariantCulture)}+000000{RigModes.Code(mode)}00000;";

    private void Change(Func<RigState, RigState> change)
    {
        RigState old, next;
        lock (_lock)
        {
            old = _state;
            next = change(old);
            if (next == old) return;
            _state = next;
        }
        StateChanged?.Invoke(next);
        if (!next.AutoInfo) return;
        // Auto Information: ce s-a schimbat
        var sb = new StringBuilder();
        if (next.VfoAHz != old.VfoAHz) sb.Append(Freq("FA", next.VfoAHz));
        if (next.VfoBHz != old.VfoBHz) sb.Append(Freq("FB", next.VfoBHz));
        if (next.Mode != old.Mode) sb.Append($"MD0{RigModes.Code(next.Mode)};");
        if (next.Transmitting != old.Transmitting) sb.Append(next.Transmitting ? "TX1;" : "TX0;");
        if (next.Split != old.Split) sb.Append($"ST{next.Split};");
        if (next.TxOnSub != old.TxOnSub) sb.Append(next.TxOnSub ? "FT1;" : "FT0;");
        if (sb.Length > 0) Reply?.Invoke(sb.ToString());
    }
}
