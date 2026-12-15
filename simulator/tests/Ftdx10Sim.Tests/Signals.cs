namespace Ftdx10Sim.Tests;

internal static class Signals
{
    /// <summary>IQ (I, Q intercalate) cu tonuri complexe (frecventa in banda de baza, amplitudine).</summary>
    public static float[] Tones(int rate, double seconds, params (double Hz, double Amp)[] tones)
    {
        int n = (int)(rate * seconds);
        var iq = new float[2 * n];
        for (int k = 0; k < n; k++)
            foreach (var (hz, amp) in tones)
            {
                double ph = 2 * Math.PI * hz * k / rate;
                iq[2 * k] += (float)(amp * Math.Cos(ph));
                iq[2 * k + 1] += (float)(amp * Math.Sin(ph));
            }
        return iq;
    }

    /// <summary>Amplitudinea componentei complexe <paramref name="hz"/> (poate fi negativa) din I + jQ.</summary>
    public static double ComplexAmp(float[] buf, int channels, int rate, double hz, int skip = 0)
    {
        int n = buf.Length / channels - skip;
        double re = 0, im = 0;
        for (int k = 0; k < n; k++)
        {
            int o = (k + skip) * channels;
            double ph = -2 * Math.PI * hz * k / rate;
            double i = buf[o], q = buf[o + 1];
            re += i * Math.Cos(ph) - q * Math.Sin(ph);
            im += i * Math.Sin(ph) + q * Math.Cos(ph);
        }
        return Math.Sqrt(re * re + im * im) / n;
    }

    /// <summary>Amplitudinea tonului real <paramref name="hz"/> pe canalul 0.</summary>
    public static double RealAmp(float[] buf, int channels, int rate, double hz, int skip = 0)
    {
        int n = buf.Length / channels - skip;
        double re = 0, im = 0;
        for (int k = 0; k < n; k++)
        {
            double v = buf[(k + skip) * channels];
            double ph = 2 * Math.PI * hz * k / rate;
            re += v * Math.Cos(ph);
            im += v * Math.Sin(ph);
        }
        return 2 * Math.Sqrt(re * re + im * im) / n;
    }

    /// <summary>Citeste <paramref name="seconds"/> secunde in blocuri de cate 480 de cadre, ca placa de sunet.</summary>
    public static float[] Pull(Action<float[], int, int, int, int> read, int rate, int channels, double seconds, int block = 480)
    {
        int frames = (int)(rate * seconds) / block * block;
        var buf = new float[frames * channels];
        for (int f = 0; f < frames; f += block) read(buf, f * channels, block, channels, rate);
        return buf;
    }

    public static double Db(double a, double b) => 20 * Math.Log10(a / b);
}
