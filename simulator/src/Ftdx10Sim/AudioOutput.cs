using System.Runtime.Versioning;
using NAudio.CoreAudioApi;
using NAudio.Wave;

namespace Ftdx10Sim.App;

public sealed record AudioDevice(string Id, string Name)
{
    public override string ToString() => Name;
}

/// <summary>
/// O iesire WASAPI shared, in formatul mixerului Windows (rata si canalele placii / cablului, fara reesantionare in
/// Windows: conversia o face simulatorul). Ruleaza continuu; cand redarea e oprita trimite liniste.
/// </summary>
[SupportedOSPlatform("windows")]
public sealed class AudioOutput : IDisposable
{
    public const int LatencyMs = 80;

    private readonly MMDevice _device;
    private readonly WasapiOut _out;
    private volatile bool _disposing;

    /// <param name="read">(buffer, offset, cadre, canale, rata).</param>
    public AudioOutput(string deviceId, Action<float[], int, int, int, int> read)
    {
        using var en = new MMDeviceEnumerator();
        _device = en.GetDevice(deviceId);
        try
        {
            var mix = _device.AudioClient.MixFormat;
            var format = WaveFormat.CreateIeeeFloatWaveFormat(mix.SampleRate, Math.Clamp(mix.Channels, 1, 8));
            SampleRate = format.SampleRate;
            Channels = format.Channels;
            Name = _device.FriendlyName;
            _out = new WasapiOut(_device, AudioClientShareMode.Shared, true, LatencyMs);
            _out.PlaybackStopped += (_, e) => { if (!_disposing && e.Exception != null) Failed?.Invoke(e.Exception); };
            _out.Init(new Provider(format, read));
            _out.Play();
        }
        catch
        {
            _device.Dispose();
            throw;
        }
    }

    public string Name { get; }
    public int SampleRate { get; }
    public int Channels { get; }

    public event Action<Exception>? Failed;

    /// <summary>
    /// Capatul de inregistrare al aceluiasi cablu virtual ("CABLE-C Input" -> "CABLE-C Output", "Line 1" -> "Line 1"),
    /// cu rata lui din Windows; null daca nu se gaseste.
    /// </summary>
    public static (string Name, int Rate)? PairedCapture(string renderName)
    {
        string swapped = renderName.Replace("Input", "Output", StringComparison.OrdinalIgnoreCase);
        try
        {
            using var en = new MMDeviceEnumerator();
            foreach (var d in en.EnumerateAudioEndPoints(DataFlow.Capture, DeviceState.Active))
                using (d)
                {
                    if (!string.Equals(d.FriendlyName, swapped, StringComparison.OrdinalIgnoreCase) &&
                        !string.Equals(d.FriendlyName, renderName, StringComparison.OrdinalIgnoreCase)) continue;
                    return (d.FriendlyName, d.AudioClient.MixFormat.SampleRate);
                }
        }
        catch
        {
            // fara verificare
        }
        return null;
    }

    public static IReadOnlyList<AudioDevice> ListDevices()
    {
        using var en = new MMDeviceEnumerator();
        var list = new List<AudioDevice>();
        foreach (var d in en.EnumerateAudioEndPoints(DataFlow.Render, DeviceState.Active))
            using (d) list.Add(new AudioDevice(d.ID, d.FriendlyName));
        return list;
    }

    public void Dispose()
    {
        _disposing = true;
        try { _out.Stop(); } catch { }
        _out.Dispose();
        _device.Dispose();
    }

    private sealed class Provider : ISampleProvider
    {
        private readonly Action<float[], int, int, int, int> _read;

        public Provider(WaveFormat format, Action<float[], int, int, int, int> read)
        {
            WaveFormat = format;
            _read = read;
        }

        public WaveFormat WaveFormat { get; }

        public int Read(float[] buffer, int offset, int count)
        {
            int channels = WaveFormat.Channels;
            int frames = count / channels;
            try
            {
                _read(buffer, offset, frames, channels, WaveFormat.SampleRate);
            }
            catch
            {
                Array.Clear(buffer, offset, frames * channels);
            }
            return frames * channels;
        }
    }
}
