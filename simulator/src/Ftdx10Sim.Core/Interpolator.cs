namespace Ftdx10Sim;

/// <summary>
/// Valoarea unui semnal esantionat intre esantioane: sinc cu fereastra Kaiser, tabelat pe 256 de faze.
/// Trece-jos la <c>cutoff</c> din frecventa Nyquist a sursei (0.95 = 3040 Hz la 6400 S/s), deci la cresterea ratei
/// (6400 -> 48000) nu apar imagini ale benzii.
/// </summary>
public sealed class Interpolator
{
    public const int HalfTaps = 24;
    private const int Phases = 256;
    private readonly float[] _table;   // [faza][2 * HalfTaps]

    public Interpolator(double cutoff = 0.95, double beta = 8.0)
    {
        int taps = 2 * HalfTaps;
        _table = new float[(Phases + 1) * taps];
        double i0b = BesselI0(beta);
        for (int ph = 0; ph <= Phases; ph++)
        {
            double frac = (double)ph / Phases;
            double sum = 0;
            for (int k = 0; k < taps; k++)
            {
                double x = k - (HalfTaps - 1) - frac;          // distanta de la esantionul k la punctul cerut
                double w = x / HalfTaps;
                double win = Math.Abs(w) >= 1 ? 0 : BesselI0(beta * Math.Sqrt(1 - w * w)) / i0b;
                double v = cutoff * Sinc(cutoff * x) * win;
                _table[ph * taps + k] = (float)v;
                sum += v;
            }
            for (int k = 0; k < taps; k++) _table[ph * taps + k] = (float)(_table[ph * taps + k] / sum);   // castig 1 la DC
        }
    }

    /// <summary>Valorile de pe canalul <paramref name="channel"/> din <paramref name="data"/> (cu <paramref name="stride"/>
    /// canale intercalate) la pozitia <paramref name="pos"/> (in esantioane). In afara datelor: zero.</summary>
    public float At(float[] data, int stride, int channel, double pos)
    {
        long n = data.Length / stride;
        long i0 = (long)Math.Floor(pos);
        // faza fractionara: interpolare liniara intre doua randuri din tabel (cu faza cea mai apropiata,
        // eroarea de timp de 1/512 esantioane lasa imagini la ~-45 dB langa marginea benzii)
        double fp = (pos - i0) * Phases;
        int ph = Math.Min((int)fp, Phases - 1);
        double w1 = fp - ph, w0 = 1 - w1;
        int taps = 2 * HalfTaps;
        int t0 = ph * taps, t1 = t0 + taps;
        long first = i0 - (HalfTaps - 1);
        double acc = 0;
        if (first >= 0 && first + taps <= n)
        {
            long idx = first * stride + channel;
            for (int k = 0; k < taps; k++, idx += stride) acc += (w0 * _table[t0 + k] + w1 * _table[t1 + k]) * data[idx];
        }
        else
        {
            for (int k = 0; k < taps; k++)
            {
                long j = first + k;
                if (j >= 0 && j < n) acc += (w0 * _table[t0 + k] + w1 * _table[t1 + k]) * data[j * stride + channel];
            }
        }
        return (float)acc;
    }

    private static double Sinc(double x) => Math.Abs(x) < 1e-12 ? 1.0 : Math.Sin(Math.PI * x) / (Math.PI * x);

    private static double BesselI0(double x)
    {
        double sum = 1, term = 1, q = x * x / 4;
        for (int k = 1; k < 50; k++) { term *= q / (k * k); sum += term; if (term < 1e-12 * sum) break; }
        return sum;
    }
}
