using System.IO;
using System.Text.Json;

namespace Ftdx10Sim.App;

/// <summary>Setarile, in %APPDATA%\YO9VA\Ftdx10Sim\settings.json.</summary>
public sealed class Settings
{
    public string? WavPath { get; set; }
    public string? IqDeviceId { get; set; }
    public string? RxDeviceId { get; set; }
    public string? ComPort { get; set; }
    public int Baud { get; set; } = 38400;
    public bool PttOnPins { get; set; }
    public int MarkToneHz { get; set; } = 2125;
    public double IqGainDb { get; set; }
    public bool SwapIq { get; set; }
    public bool FillNoise { get; set; } = true;
    public bool Loop { get; set; }
    public bool WriteSimLog { get; set; } = true;
    public bool HidePolls { get; set; } = true;
    public long VfoAHz { get; set; } = 14_085_000;
    public string Mode { get; set; } = "RttyL";

    private static string FilePath => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "YO9VA", "Ftdx10Sim", "settings.json");

    public static Settings Load()
    {
        try
        {
            if (File.Exists(FilePath)) return JsonSerializer.Deserialize<Settings>(File.ReadAllText(FilePath)) ?? new();
        }
        catch
        {
            // setari stricate: de la zero
        }
        return new();
    }

    public void Save()
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(FilePath)!);
            File.WriteAllText(FilePath, JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
        }
        catch
        {
            // fara setari salvate
        }
    }
}
