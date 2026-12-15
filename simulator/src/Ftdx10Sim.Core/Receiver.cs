namespace Ftdx10Sim;

/// <summary>
/// Receptorul statiei: SSB pe frecventa VFO-A, din IQ, cu banda audio 150-3050 Hz si AGC lent, ca iesirea de audio
/// a statiei (USB AF OUT). Mutarea VFO-ului (QSY prin CAT sau din butoane) muta audio-ul imediat. In emisie tace.
/// </summary>
public sealed class Receiver
{
    public const double LowHz = 150, HighHz = 3050;
    private const int FirTaps = 129;

    private readonly IqRecording _rec;
    private readonly OutputCursor _cursor;
    private readonly Func<RigState> _rig;
    private readonly Interpolator _interp = new();
    private readonly float[] _lp;          // trece-jos (jumatate din latimea benzii), modulat apoi pe centrul ei
    private readonly double[] _hRe = new double[FirTaps], _hIm = new double[FirTaps];
    private double _midHz = double.NaN;
    private double[] _mixRe = Array.Empty<double>(), _mixIm = Array.Empty<double>();
    private float[] _audio = Array.Empty<float>();
    private double _env = 1e-3;
    private double _gain = 1;

    public Receiver(IqRecording rec, PlaybackClock clock, Func<RigState> rig)
    {
        _rec = rec; _cursor = new OutputCursor(clock); _rig = rig;
        _lp = LowPass(FirTaps, (HighHz - LowHz) / 2 / rec.SampleRate);
    }

    /// <summary>Centrul RF al IQ-ului (din fisier sau scris de utilizator).</summary>
    public long CenterHz { get; set; }
    public int MarkToneHz { get; set; } = 2125;
    /// <summary>Nivelul audio dupa AGC (RMS).</summary>
    public double TargetRms { get; set; } = 0.1;
    /// <summary>Puterea semnalului din banda, inainte de AGC (dBFS), pentru S-metru.</summary>
    public double LevelDb { get; private set; } = -120;

    /// <summary>S-metrul (SM0): 0 la -110 dBFS, 255 la -40 dBFS in banda.</summary>
    public int SMeter => (int)Math.Clamp((LevelDb + 110) * 255 / 70, 0, 255);

    /// <summary>Umple <paramref name="frames"/> cadre (acelasi audio pe toate canalele), la <paramref name="rate"/>.</summary>
    public void Read(float[] buffer, int offset, int frames, int channels, int rate)
    {
        Array.Clear(buffer, offset, frames * channels);
        var next = _cursor.Next(frames, rate);
        if (next is not { } n) { LevelDb = -120; return; }
        var rig = _rig();
        if (rig.Transmitting || !rig.PowerOn) { LevelDb = -120; return; }

        int fs = _rec.SampleRate;
        double p0 = n.Start * fs, step = (double)fs / rate;
        double p1 = p0 + frames * step;
        long k0 = (long)Math.Floor(p0) - Interpolator.HalfTaps, k1 = (long)Math.Ceiling(p1) + Interpolator.HalfTaps;
        int len = (int)(k1 - k0 + 1);
        if (_audio.Length < len) _audio = new float[len];

        var (offsetHz, lsb) = RigModes.Receiver(rig.Mode, MarkToneHz);
        double carrier = rig.VfoAHz + offsetHz - CenterHz;      // purtatoarea, in banda de baza
        double mid = (lsb ? -1 : 1) * (LowHz + HighHz) / 2;     // centrul benzii audio dupa mutare
        double power = Demodulate(k0, len, carrier, mid);
        LevelDb = 10 * Math.Log10(power + 1e-20);

        // audio la rata placii, cu AGC: urca in ~2 s, coboara repede la un semnal puternic
        double attack = 1 - Math.Exp(-1.0 / (0.005 * rate)), release = 1 - Math.Exp(-1.0 / (2.0 * rate));
        double p = p0;
        for (int f = 0; f < frames; f++, p += step)
        {
            float v = _interp.At(_audio, 1, 0, p - k0);
            double a = Math.Abs(v);
            _env += (a > _env ? attack : release) * (a - _env);
            _gain = Math.Min(TargetRms * 1.4 / Math.Max(_env, 1e-5), 3000);
            float y = (float)Math.Clamp(v * _gain, -1, 1);
            for (int c = 0; c < channels; c++) buffer[offset + f * channels + c] = y;
        }
    }

    /// <summary>
    /// _audio[i] = partea reala a semnalului mutat cu -<paramref name="carrier"/> si trecut prin filtrul complex
    /// centrat pe <paramref name="mid"/>, pentru esantioanele k0 .. k0+len-1. Intoarce puterea medie din banda.
    /// </summary>
    private double Demodulate(long k0, int len, double carrier, double mid)
    {
        int fs = _rec.SampleRate, half = FirTaps / 2;
        if (mid != _midHz) BuildFilter(mid);
        long n = _rec.Pairs;
        float[] iq = _rec.Iq;
        int span = len + FirTaps - 1;
        if (_mixRe.Length < span) { _mixRe = new double[span]; _mixIm = new double[span]; }
        double w = 2 * Math.PI * carrier / fs;
        long s0 = k0 - half;
        for (int i = 0; i < span; i++)
        {
            long s = s0 + i;
            if (s < 0 || s >= n) { _mixRe[i] = 0; _mixIm[i] = 0; continue; }
            // faza calculata din indexul absolut: blocurile se leaga fara salt de faza
            double ph = -w * s % (2 * Math.PI);
            double c = Math.Cos(ph), sn = Math.Sin(ph);
            double xr = iq[2 * s], xi = iq[2 * s + 1];
            _mixRe[i] = xr * c - xi * sn;
            _mixIm[i] = xr * sn + xi * c;
        }
        double power = 0;
        for (int i = 0; i < len; i++)
        {
            double accRe = 0, accIm = 0;
            // y[k] = sum_j h[j] x[k + half - j]; x[k + half - j] = mix[i + FirTaps - 1 - j]
            int b = i + FirTaps - 1;
            for (int j = 0; j < FirTaps; j++)
            {
                double mr = _mixRe[b - j], mi = _mixIm[b - j];
                double hr = _hRe[j], hi = _hIm[j];
                accRe += mr * hr - mi * hi;
                accIm += mr * hi + mi * hr;
            }
            _audio[i] = (float)accRe;
            power += accRe * accRe + accIm * accIm;
        }
        return power / Math.Max(len, 1);
    }

    private void BuildFilter(double mid)
    {
        int half = FirTaps / 2;
        double wm = 2 * Math.PI * mid / _rec.SampleRate;
        for (int j = 0; j < FirTaps; j++)
        {
            double hp = wm * (j - half);   // g[m] = lp[m] e^(i wm m), m = j - half
            _hRe[j] = _lp[j] * Math.Cos(hp);
            _hIm[j] = _lp[j] * Math.Sin(hp);
        }
        _midHz = mid;
    }

    /// <summary>Trece-jos FIR (fereastra Hamming), <paramref name="cutoff"/> = frecventa / rata.</summary>
    internal static float[] LowPass(int taps, double cutoff)
    {
        var h = new float[taps];
        int m = taps - 1;
        double sum = 0;
        for (int i = 0; i < taps; i++)
        {
            double x = i - m / 2.0;
            double s = Math.Abs(x) < 1e-12 ? 2 * cutoff : Math.Sin(2 * Math.PI * cutoff * x) / (Math.PI * x);
            double v = s * (0.54 - 0.46 * Math.Cos(2 * Math.PI * i / m));
            h[i] = (float)v;
            sum += v;
        }
        for (int i = 0; i < taps; i++) h[i] = (float)(h[i] / sum);
        return h;
    }
}
