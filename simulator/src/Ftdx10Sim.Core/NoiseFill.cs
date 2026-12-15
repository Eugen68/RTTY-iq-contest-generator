namespace Ftdx10Sim;

/// <summary>
/// Zgomot alb in afara benzii fisierului, la nivelul zgomotului din fisier: un SDR are zgomot pe toata banda.
/// Fara el, pe un cablu de 48 kHz cu un fisier de 12,8 kHz, skimmer-ul vede liniste de jur imprejur, isi pune scala
/// dupa ea, iar zgomotul obisnuit din banda fisierului pare un bloc saturat.
/// Sintetizat in frecventa (spectru aleator cu banda fisierului golita, trecere lina pe marginea ei), IFFT,
/// fereastra sinus si suprapunere 50%: puterea ramane constanta in timp.
/// </summary>
public sealed class NoiseFill
{
    private const int N = 4096, Hop = N / 2;

    private readonly int _fileRate;
    private readonly double _variance;      // E|x|^2 pe esantion (complex) in fisier
    private readonly Random _rng;
    private int _rate;
    private double[] _gain = Array.Empty<double>();   // amplitudinea pe bin (0 in banda fisierului)
    private readonly double[] _win = new double[N];
    private readonly double[] _re = new double[N], _im = new double[N];
    private readonly double[] _tailRe = new double[Hop], _tailIm = new double[Hop];
    private readonly float[] _outRe = new float[Hop], _outIm = new float[Hop];
    private int _outPos = Hop;

    /// <param name="variance">Puterea zgomotului din fisier, E|I + jQ|^2 pe esantion.</param>
    public NoiseFill(int fileRate, double variance, int seed = 12345)
    {
        _fileRate = fileRate;
        _variance = variance;
        _rng = new Random(seed);
        for (int i = 0; i < N; i++) _win[i] = Math.Sin(Math.PI * (i + 0.5) / N);
    }

    public double Variance => _variance;

    /// <summary>Aduna zgomotul (inmultit cu <paramref name="gain"/>) pe canalele 0 (I) si 1 (Q).</summary>
    public void Add(float[] buffer, int offset, int frames, int channels, int rate, float gain, bool swapIq = false)
    {
        if (channels < 2 || _variance <= 0 || rate <= _fileRate) return;
        if (rate != _rate) Setup(rate);
        int ci = swapIq ? 1 : 0, cq = swapIq ? 0 : 1;
        for (int f = 0; f < frames; f++)
        {
            if (_outPos == Hop) NextBlock();
            int o = offset + f * channels;
            buffer[o + ci] += gain * _outRe[_outPos];
            buffer[o + cq] += gain * _outIm[_outPos];
            _outPos++;
        }
    }

    private void Setup(int rate)
    {
        _rate = rate;
        // aceeasi densitate spectrala ca in fisier: varianta pe esantion creste cu rata
        double perSample = _variance * rate / _fileRate;
        // x = IFFT(X)/N, fereastra sinus, suprapunere 50%: E|x|^2 = E|X|^2 / N
        double binAmp = Math.Sqrt(perSample * N / 2);   // pe componenta (Re, Im)
        double edge = 0.5 * _fileRate;                  // marginea benzii fisierului
        double lo = 0.9 * edge, hi = 1.0 * edge;        // trecerea (interpolatorul taie de la ~0.95)
        _gain = new double[N];
        for (int k = 0; k < N; k++)
        {
            double f = Math.Abs((k < N / 2 ? k : k - N) * (double)rate / N);
            double g = f <= lo ? 0 : f >= hi ? 1 : Math.Sin(0.5 * Math.PI * (f - lo) / (hi - lo));
            _gain[k] = g * binAmp;
        }
        Array.Clear(_tailRe); Array.Clear(_tailIm);
        _outPos = Hop;
    }

    private void NextBlock()
    {
        for (int k = 0; k < N; k++)
        {
            _re[k] = _gain[k] * Gauss();
            _im[k] = _gain[k] * Gauss();
        }
        Fft.Transform(_re, _im, inverse: true);
        for (int i = 0; i < Hop; i++)
        {
            _outRe[i] = (float)(_tailRe[i] + _re[i] * _win[i] / N);
            _outIm[i] = (float)(_tailIm[i] + _im[i] * _win[i] / N);
            _tailRe[i] = _re[i + Hop] * _win[i + Hop] / N;
            _tailIm[i] = _im[i + Hop] * _win[i + Hop] / N;
        }
        _outPos = 0;
    }

    private double Gauss()
    {
        double u1 = 1.0 - _rng.NextDouble(), u2 = _rng.NextDouble();
        return Math.Sqrt(-2 * Math.Log(u1)) * Math.Cos(2 * Math.PI * u2);
    }

    /// <summary>
    /// Puterea zgomotului din fisier (E|x|^2 pe esantion): spectrul a 64 de bucati din tot fisierul, pe fiecare bin
    /// mediana in timp (statiile vin si pleaca), apoi percentila 25 intre binuri (statiile ocupa o parte din banda).
    /// </summary>
    public static double EstimateNoise(IqRecording rec)
    {
        const int n = 1024, blocks = 64;
        long pairs = rec.Pairs;
        if (pairs < n) return 0;
        var w = new double[n];
        double w2 = 0;
        for (int i = 0; i < n; i++) { w[i] = 0.5 - 0.5 * Math.Cos(2 * Math.PI * i / n); w2 += w[i] * w[i]; }
        var p = new double[n, blocks];
        var re = new double[n];
        var im = new double[n];
        for (int b = 0; b < blocks; b++)
        {
            long s0 = (pairs - n) * b / Math.Max(blocks - 1, 1);
            for (int i = 0; i < n; i++)
            {
                re[i] = rec.Iq[2 * (s0 + i)] * w[i];
                im[i] = rec.Iq[2 * (s0 + i) + 1] * w[i];
            }
            Fft.Transform(re, im, inverse: false);
            for (int k = 0; k < n; k++) p[k, b] = re[k] * re[k] + im[k] * im[k];
        }
        var perBin = new List<double>();
        var col = new double[blocks];
        // fara marginile benzii (filtrele generatorului / receptorului)
        for (int k = 0; k < n; k++)
        {
            int kk = k < n / 2 ? k : k - n;
            if (Math.Abs(kk) > n * 0.45 || Math.Abs(kk) < 2) continue;
            for (int b = 0; b < blocks; b++) col[b] = p[k, b];
            Array.Sort(col);
            perBin.Add(col[blocks / 2]);
        }
        perBin.Sort();
        double binPower = perBin[perBin.Count / 4];
        // mediana unei puteri exponentiale = ln2 * media
        return binPower / Math.Log(2) / w2;
    }
}

/// <summary>FFT complex radix 2, pe loc.</summary>
internal static class Fft
{
    public static void Transform(double[] re, double[] im, bool inverse)
    {
        int n = re.Length;
        for (int i = 1, j = 0; i < n; i++)
        {
            int bit = n >> 1;
            for (; (j & bit) != 0; bit >>= 1) j ^= bit;
            j ^= bit;
            if (i < j) { (re[i], re[j]) = (re[j], re[i]); (im[i], im[j]) = (im[j], im[i]); }
        }
        for (int len = 2; len <= n; len <<= 1)
        {
            double ang = 2 * Math.PI / len * (inverse ? 1 : -1);
            double wr = Math.Cos(ang), wi = Math.Sin(ang);
            for (int i = 0; i < n; i += len)
            {
                double cr = 1, ci = 0;
                for (int k = 0; k < len / 2; k++)
                {
                    int a = i + k, b = a + len / 2;
                    double xr = re[b] * cr - im[b] * ci, xi = re[b] * ci + im[b] * cr;
                    re[b] = re[a] - xr; im[b] = im[a] - xi;
                    re[a] += xr; im[a] += xi;
                    double t = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = t;
                }
            }
        }
    }
}
