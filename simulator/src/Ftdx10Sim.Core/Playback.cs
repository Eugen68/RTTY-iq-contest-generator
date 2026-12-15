namespace Ftdx10Sim;

/// <summary>
/// Ceasul redarii: pornit / oprit, pozitia in fisier, repetare. Fiecare iesire audio (IQ, receptor) isi numara
/// singura esantioanele trimise de la ultima pornire / mutare, deci pozitia o da placa de sunet, nu un timer.
/// Iesirea IQ e cea principala: pozitia afisata si pauza vin de la ea.
/// </summary>
public sealed class PlaybackClock
{
    private readonly object _lock = new();
    private double _base;
    private double _primaryPos;
    private bool _playing;
    private int _generation;

    public PlaybackClock(double durationSec) => DurationSec = durationSec;

    public double DurationSec { get; }
    public bool Loop { get; set; }

    public bool Playing { get { lock (_lock) return _playing; } }

    /// <summary>Pozitia curenta (secunde in fisier).</summary>
    public double Position { get { lock (_lock) return _playing ? _primaryPos : _base; } }

    /// <summary>Pornire, pauza, mutare, sfarsit: (eveniment, pozitia).</summary>
    public event Action<string, double>? Changed;

    public void Play()
    {
        double pos;
        lock (_lock)
        {
            if (_playing) return;
            if (_base >= DurationSec) _base = 0;
            _playing = true; _primaryPos = _base; _generation++;
            pos = _base;
        }
        Changed?.Invoke("PLAY", pos);
    }

    public void Pause()
    {
        double pos;
        lock (_lock)
        {
            if (!_playing) return;
            _base = _primaryPos; _playing = false; _generation++;
            pos = _base;
        }
        Changed?.Invoke("PAUSE", pos);
    }

    public void Stop() => Seek(0, "STOP", stop: true);

    public void Seek(double sec) => Seek(sec, "SEEK", stop: false);

    private void Seek(double sec, string what, bool stop)
    {
        lock (_lock)
        {
            _base = Math.Clamp(sec, 0, DurationSec);
            _primaryPos = _base;
            if (stop) _playing = false;
            _generation++;
        }
        Changed?.Invoke(what, Math.Clamp(sec, 0, DurationSec));
    }

    /// <summary>Starea pentru o iesire: (porneste, pozitia de start, generatia).</summary>
    internal (bool Playing, double Base, int Generation) Snapshot()
    {
        lock (_lock) return (_playing, _base, _generation);
    }

    /// <summary>Iesirea principala raporteaza unde a ajuns; la sfarsitul fisierului: repetare sau oprire.</summary>
    internal void ReportPrimary(int generation, double pos)
    {
        bool ended = false, looped = false;
        lock (_lock)
        {
            if (generation != _generation || !_playing) return;
            _primaryPos = Math.Min(pos, DurationSec);
            if (pos >= DurationSec)
            {
                _generation++;
                if (Loop) { _base = 0; _primaryPos = 0; looped = true; }
                else { _base = DurationSec; _playing = false; ended = true; }
            }
        }
        if (looped) Changed?.Invoke("LOOP", 0);
        if (ended) Changed?.Invoke("END", DurationSec);
    }
}

/// <summary>Numara esantioanele unei iesiri de la ultima schimbare a ceasului.</summary>
internal sealed class OutputCursor
{
    private readonly PlaybackClock _clock;
    private int _generation = -1;
    private double _base;
    private long _sent;

    public OutputCursor(PlaybackClock clock) => _clock = clock;

    /// <summary>Pozitia (secunde) primului cadru din blocul urmator, sau null daca redarea e oprita.</summary>
    public (double Start, int Generation)? Next(int frames, int rate)
    {
        var (playing, b, gen) = _clock.Snapshot();
        if (gen != _generation) { _generation = gen; _base = b; _sent = 0; }
        if (!playing) return null;
        double start = _base + (double)_sent / rate;
        _sent += frames;
        return (start, gen);
    }
}

/// <summary>Iesirea IQ (ca RSP1A pe iesirea RF): fisierul, la rata placii de sunet, I pe canalul 0 si Q pe 1.</summary>
public sealed class IqOutput
{
    private readonly IqRecording _rec;
    private readonly PlaybackClock _clock;
    private readonly OutputCursor _cursor;
    private readonly Interpolator _interp = new();

    public IqOutput(IqRecording rec, PlaybackClock clock, bool primary = true)
    {
        _rec = rec; _clock = clock; _cursor = new OutputCursor(clock); Primary = primary;
    }

    public bool Primary { get; }
    public float Gain { get; set; } = 1f;
    /// <summary>I si Q schimbate (spectru in oglinda), ca unele receptoare.</summary>
    public bool SwapIq { get; set; }
    /// <summary>Zgomot in afara benzii fisierului (null = liniste), cand iesirea are rata mai mare.</summary>
    public NoiseFill? Noise { get; set; }

    /// <summary>Umple <paramref name="frames"/> cadre de cate <paramref name="channels"/> valori, la <paramref name="rate"/>.</summary>
    public void Read(float[] buffer, int offset, int frames, int channels, int rate)
    {
        Array.Clear(buffer, offset, frames * channels);
        var next = _cursor.Next(frames, rate);
        if (next is not { } n) return;
        double step = (double)_rec.SampleRate / rate;
        double p = n.Start * _rec.SampleRate;
        int ci = SwapIq ? 1 : 0, cq = SwapIq ? 0 : 1;
        for (int f = 0; f < frames; f++, p += step)
        {
            int o = offset + f * channels;
            buffer[o + ci] = Gain * _interp.At(_rec.Iq, 2, 0, p);
            if (channels > 1) buffer[o + cq] = Gain * _interp.At(_rec.Iq, 2, 1, p);
        }
        Noise?.Add(buffer, offset, frames, channels, rate, Gain, SwapIq);
        if (Primary) _clock.ReportPrimary(n.Generation, n.Start + (double)frames / rate);
    }
}
