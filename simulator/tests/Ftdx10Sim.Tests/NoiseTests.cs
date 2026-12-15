namespace Ftdx10Sim.Tests;

public class NoiseTests
{
    private static float[] WhiteNoise(int pairs, double variance, int seed, params (double Hz, double Amp)[] tones)
    {
        var rng = new Random(seed);
        double sd = Math.Sqrt(variance / 2);
        var iq = tones.Length > 0 ? Signals.Tones(12800, pairs / 12800.0, tones) : new float[2 * pairs];
        for (int i = 0; i < iq.Length; i++)
        {
            double u1 = 1.0 - rng.NextDouble(), u2 = rng.NextDouble();
            iq[i] += (float)(sd * Math.Sqrt(-2 * Math.Log(u1)) * Math.Cos(2 * Math.PI * u2));
        }
        return iq;
    }

    [Fact]
    public void EstimatesNoiseUnderStations()
    {
        double v = 2 * 0.02 * 0.02;   // ca generatorul: 0.02 pe componenta
        var tones = Enumerable.Range(0, 20).Select(i => (-5000.0 + i * 500, 0.05)).ToArray();
        var rec = IqRecording.FromSamples(WhiteNoise(12800 * 20, v, 1, tones), 12800, 14_085_000);
        double est = NoiseFill.EstimateNoise(rec);
        Assert.InRange(10 * Math.Log10(est / v), -1.0, 1.0);
    }

    [Fact]
    public void FillsOutsideTheBandAtTheSameLevel()
    {
        double v = 8e-4;
        var rec = IqRecording.FromSamples(WhiteNoise(12800 * 6, v, 2), 12800, 14_085_000);
        var clock = new PlaybackClock(rec.DurationSec);
        var withNoise = new IqOutput(rec, clock) { Noise = new NoiseFill(12800, NoiseFill.EstimateNoise(rec)) };
        clock.Play();
        var buf = Signals.Pull(withNoise.Read, 48000, 2, 4.0);
        double inBand = BandPower(buf, -4000, 4000), outBand = BandPower(buf, 8000, 20000), lowOut = BandPower(buf, -20000, -8000);
        Assert.InRange(10 * Math.Log10(outBand / inBand), -1.0, 1.0);
        Assert.InRange(10 * Math.Log10(lowOut / inBand), -1.0, 1.0);
        // marginea benzii: fara gaura si fara cocoasa mai mari de 3 dB
        Assert.InRange(10 * Math.Log10(BandPower(buf, 5800, 7000) / inBand), -3.0, 3.0);
    }

    [Fact]
    public void FillLeavesTheBandAlone()
    {
        // fisier cu un ton si fara zgomot: in banda ramane doar tonul
        var rec = IqRecording.FromSamples(Signals.Tones(12800, 3, (1000, 0.1)), 12800, 14_085_000);
        var clock = new PlaybackClock(rec.DurationSec);
        var o = new IqOutput(rec, clock) { Noise = new NoiseFill(12800, 1e-3) };
        clock.Play();
        var buf = Signals.Pull(o.Read, 48000, 2, 2.0);
        Assert.True(BandPower(buf, 2000, 5000) < 1e-3 * BandPower(buf, 9000, 12000));
    }

    /// <summary>Puterea medie pe bin intre doua frecvente (periodograma medie, blocuri de 4096).</summary>
    private static double BandPower(float[] buf, double lo, double hi)
    {
        const int n = 4096;
        int frames = buf.Length / 2, blocks = frames / n;
        double sum = 0;
        int count = 0;
        for (int b = 0; b < blocks; b++)
        {
            var re = new double[n];
            var im = new double[n];
            for (int i = 0; i < n; i++)
            {
                double w = 0.5 - 0.5 * Math.Cos(2 * Math.PI * i / n);
                re[i] = buf[2 * (b * n + i)] * w;
                im[i] = buf[2 * (b * n + i) + 1] * w;
            }
            Fft.Transform(re, im, inverse: false);
            for (int k = 0; k < n; k++)
            {
                double f = (k < n / 2 ? k : k - n) * 48000.0 / n;
                if (f < lo || f >= hi) continue;
                sum += re[k] * re[k] + im[k] * im[k];
                count++;
            }
        }
        return sum / count;
    }
}
