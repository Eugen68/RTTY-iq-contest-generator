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
    /// <summary>Rezerva iesirii: cat poate intarzia firul audio fara ca Windows sa puna liniste pe cablu.</summary>
    public const int LatencyMs = 200;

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
            _out.Init(new Provider(format, read, text => { try { Glitch?.Invoke(text); } catch { } }));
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
    /// Firul audio a intarziat (Windows cere date rar) sau citirea a dat eroare (blocul a plecat ca liniste),
    /// pe firul audio. Cu asta se vede daca golurile de pe cablu vin din simulator sau din cablu.
    /// </summary>
    public event Action<string>? Glitch;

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
        private readonly Action<string> _glitch;
        private readonly System.Diagnostics.Stopwatch _clock = new();
        private double _last = double.NaN;

        public Provider(WaveFormat format, Action<float[], int, int, int, int> read, Action<string> glitch)
        {
            WaveFormat = format;
            _read = read;
            _glitch = glitch;
        }

        public WaveFormat WaveFormat { get; }

        public int Read(float[] buffer, int offset, int count)
        {
            int channels = WaveFormat.Channels;
            int frames = count / channels;
            RealTime.ForAudioThread();
            if (!_clock.IsRunning) _clock.Start();
            double now = _clock.Elapsed.TotalMilliseconds;
            if (!double.IsNaN(_last) && now - _last > LatencyMs / 2.0)
                _glitch(now - _last >= LatencyMs
                    ? $"firul audio a stat {now - _last:0} ms: rezerva s-a golit, pe cablu a plecat liniste"
                    : $"firul audio a intarziat {now - _last:0} ms (rezerva {LatencyMs} ms)");
            _last = now;
            try
            {
                _read(buffer, offset, frames, channels, WaveFormat.SampleRate);
            }
            catch (Exception e)
            {
                Array.Clear(buffer, offset, frames * channels);
                _glitch($"eroare la citire, {1000.0 * frames / WaveFormat.SampleRate:0} ms de liniste: {e.GetType().Name}: {e.Message}");
            }
            _last = _clock.Elapsed.TotalMilliseconds;
            return frames * channels;
        }
    }
}
