namespace Ftdx10Sim;

/// <summary>Modurile FTDX10, cu codul lor CAT (MD0x).</summary>
public enum RigMode
{
    Lsb, Usb, CwU, Fm, Am, RttyL, CwL, DataL, RttyU, DataFm, FmN, DataU, AmN, Psk, DataFmN,
}

/// <summary>Codurile CAT, numele afisate si cum se aude fiecare mod in receptorul simulat.</summary>
public static class RigModes
{
    private const string Codes = "123456789ABCDEF";

    private static readonly string[] Names =
    {
        "LSB", "USB", "CW-U", "FM", "AM", "RTTY-L", "CW-L", "DATA-L", "RTTY-U", "DATA-FM", "FM-N", "DATA-U", "AM-N",
        "PSK", "DATA-FM-N",
    };

    public static IReadOnlyList<RigMode> All { get; } = Enum.GetValues<RigMode>();

    public static char Code(RigMode mode) => Codes[(int)mode];

    public static RigMode? FromCode(char code)
    {
        int i = Codes.IndexOf(char.ToUpperInvariant(code));
        return i < 0 ? null : (RigMode)i;
    }

    public static string Name(RigMode mode) => Names[(int)mode];

    /// <summary>
    /// Purtatoarea SSB fata de frecventa afisata si banda laterala. In RTTY afisajul arata Mark-ul: in RTTY-L
    /// purtatoarea e cu tonul Mark peste el, deci Mark-ul iese pe <paramref name="markToneHz"/> si Space-ul (cu 170 Hz
    /// mai jos pe RF) cu 170 Hz mai sus in audio, ca la statie (2125 / 2295). In CW afisajul e semnalul, tonul 700 Hz.
    /// AM / FM se aud aici ca USB (receptorul simulat e doar SSB).
    /// </summary>
    public static (long CarrierOffsetHz, bool Lsb) Receiver(RigMode mode, int markToneHz = 2125, int cwPitchHz = 700) => mode switch
    {
        RigMode.Lsb or RigMode.DataL => (0, true),
        RigMode.RttyL => (markToneHz, true),
        RigMode.RttyU => (-markToneHz, false),
        RigMode.CwL => (cwPitchHz, true),
        RigMode.CwU => (-cwPitchHz, false),
        _ => (0, false),
    };
}
