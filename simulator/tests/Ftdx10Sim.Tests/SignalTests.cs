namespace Ftdx10Sim.Tests;

public class SignalTests
{
    private const long Center = 14_085_000;

    [Fact]
    public void IqOutputResamplesWithoutImages()
    {
        var rec = IqRecording.FromSamples(Signals.Tones(6400, 3, (1000, 0.5)), 6400, Center);
        var clock = new PlaybackClock(rec.DurationSec);
        var iq = new IqOutput(rec, clock);
        clock.Play();
        var buf = Signals.Pull(iq.Read, 48000, 2, 1.0);
        double main = Signals.ComplexAmp(buf, 2, 48000, 1000);
        Assert.InRange(main, 0.48, 0.52);
        Assert.True(Signals.Db(main, Signals.ComplexAmp(buf, 2, 48000, -1000)) > 60, "oglinda");
        Assert.True(Signals.Db(main, Signals.ComplexAmp(buf, 2, 48000, 7400)) > 80, "imaginea 6400 + 1000");
        Assert.True(Signals.Db(main, Signals.ComplexAmp(buf, 2, 48000, -5400)) > 80, "imaginea -6400 + 1000");
    }

    [Fact]
    public void ToneNearBandEdgeHasNoImages()
    {
        // 2800 Hz la 6400 S/s: imaginile pe -3600 si 9200 (cu faza cea mai apropiata din tabel ieseau la ~-45 dB)
        var rec = IqRecording.FromSamples(Signals.Tones(6400, 3, (2800, 0.5)), 6400, Center);
        var clock = new PlaybackClock(rec.DurationSec);
        var iq = new IqOutput(rec, clock);
        clock.Play();
        var buf = Signals.Pull(iq.Read, 48000, 2, 1.0);
        double main = Signals.ComplexAmp(buf, 2, 48000, 2800);
        Assert.InRange(main, 0.45, 0.55);
        Assert.True(Signals.Db(main, Signals.ComplexAmp(buf, 2, 48000, -3600)) > 70, "imaginea -6400 + 2800");
        Assert.True(Signals.Db(main, Signals.ComplexAmp(buf, 2, 48000, 9200)) > 70, "imaginea 6400 + 2800");
    }

    [Fact]
    public void IqOutputSwapMirrorsSpectrum()
    {
        var rec = IqRecording.FromSamples(Signals.Tones(6400, 2, (1000, 0.5)), 6400, Center);
        var clock = new PlaybackClock(rec.DurationSec);
        var iq = new IqOutput(rec, clock) { SwapIq = true };
        clock.Play();
        var buf = Signals.Pull(iq.Read, 48000, 2, 1.0);
        Assert.True(Signals.ComplexAmp(buf, 2, 48000, -1000) > 100 * Signals.ComplexAmp(buf, 2, 48000, 1000));
    }

    private static float[] Listen(float[] iq, RigState state, double seconds = 2.0, int rate = 48000, Ftdx10Cat? cat = null)
    {
        var rec = IqRecording.FromSamples(iq, 6400, Center);
        var clock = new PlaybackClock(rec.DurationSec);
        cat ??= new Ftdx10Cat(state);
        var rx = new Receiver(rec, clock, () => cat.State) { CenterHz = Center };
        clock.Play();
        return Signals.Pull(rx.Read, rate, 2, seconds);
    }

    [Fact]
    public void RttyLMarkAt2125SpaceAt2295()
    {
        // mark pe 14086000 (+1000 in banda de baza), space 170 Hz mai jos
        var state = RigState.Default(14_086_000);
        var mark = Listen(Signals.Tones(6400, 3, (1000, 0.1)), state);
        var space = Listen(Signals.Tones(6400, 3, (830, 0.1)), state);
        int skip = 48000 / 2;   // dupa ce s-a asezat AGC-ul
        Assert.True(Signals.Db(Signals.RealAmp(mark, 2, 48000, 2125, skip), Signals.RealAmp(mark, 2, 48000, 2295, skip)) > 40);
        Assert.True(Signals.Db(Signals.RealAmp(space, 2, 48000, 2295, skip), Signals.RealAmp(space, 2, 48000, 2125, skip)) > 40);
        Assert.InRange(Signals.RealAmp(mark, 2, 48000, 2125, skip), 0.05, 0.3);   // AGC: ~0.14
    }

    [Fact]
    public void RttyUMarkAt2125()
    {
        var state = RigState.Default(14_086_000) with { Mode = RigMode.RttyU };
        var mark = Listen(Signals.Tones(6400, 3, (1000, 0.1)), state);
        var space = Listen(Signals.Tones(6400, 3, (830, 0.1)), state);
        int skip = 24000;
        Assert.True(Signals.Db(Signals.RealAmp(mark, 2, 48000, 2125, skip), Signals.RealAmp(mark, 2, 48000, 1955, skip)) > 40);
        Assert.True(Signals.Db(Signals.RealAmp(space, 2, 48000, 1955, skip), Signals.RealAmp(space, 2, 48000, 2125, skip)) > 40);
    }

    [Theory]
    [InlineData(RigMode.Usb, 14_084_000, 1000.0, 2000.0)]      // +2000 Hz peste purtatoare
    [InlineData(RigMode.Lsb, 14_087_500, 1000.0, 1500.0)]      // -1500 Hz sub purtatoare
    [InlineData(RigMode.DataU, 14_083_500, -500.0, 1000.0)]
    [InlineData(RigMode.CwU, 14_086_000, 1000.0, 700.0)]
    public void SidebandsAndPitch(RigMode mode, long vfo, double toneBb, double audioHz)
    {
        var state = RigState.Default(vfo) with { Mode = mode };
        var buf = Listen(Signals.Tones(6400, 3, (toneBb, 0.1)), state);
        double a = Signals.RealAmp(buf, 2, 48000, audioHz, 24000);
        Assert.InRange(a, 0.05, 0.3);
    }

    [Fact]
    public void OppositeSidebandIsRejected()
    {
        // purtatoarea pe 14084000 (-1000 in banda de baza); tonul puternic e cu 2000 Hz SUB ea, unul slab cu 2000 Hz peste
        var usb = RigState.Default(14_084_000) with { Mode = RigMode.Usb };
        var both = Listen(Signals.Tones(6400, 3, (-3000, 0.1), (1000, 0.001)), usb);
        var strong = Listen(Signals.Tones(6400, 3, (-3000, 0.1)), usb);
        var lsb = Listen(Signals.Tones(6400, 3, (-3000, 0.1)), usb with { Mode = RigMode.Lsb });
        // in USB se aude doar tonul slab, nu imaginea celui puternic (amandoua ar iesi pe 2000 Hz)
        Assert.InRange(Signals.RealAmp(both, 2, 48000, 2000, 24000), 0.05, 0.3);
        double heard = Signals.RealAmp(lsb, 2, 48000, 2000, 24000);
        double rejected = Signals.RealAmp(strong, 2, 48000, 2000, 24000) / 3000;   // fara AGC (castigul maxim)
        Assert.True(heard > 0.05, $"auzit pe LSB {heard}");
        Assert.True(Signals.Db(0.1, rejected + 1e-12) > 60, $"respingere {Signals.Db(0.1, rejected + 1e-12):F1} dB");
    }

    [Fact]
    public void TransmitMutesReceiver()
    {
        var state = RigState.Default(14_086_000) with { Transmitting = true };
        var buf = Listen(Signals.Tones(6400, 3, (1000, 0.1)), state);
        Assert.All(buf, v => Assert.Equal(0f, v));
    }

    [Fact]
    public void QsyMovesAudioImmediately()
    {
        var iq = Signals.Tones(6400, 4, (1000, 0.1));
        var rec = IqRecording.FromSamples(iq, 6400, Center);
        var clock = new PlaybackClock(rec.DurationSec);
        var cat = new Ftdx10Cat(RigState.Default(14_086_000));
        var rx = new Receiver(rec, clock, () => cat.State) { CenterHz = Center };
        clock.Play();
        Signals.Pull(rx.Read, 48000, 2, 1.0);
        cat.Receive("FA014086100;");   // mark 100 Hz mai sus: 2125 -> 2025 in RTTY-L (purtatoarea urca)
        var after = Signals.Pull(rx.Read, 48000, 2, 1.0);
        Assert.True(Signals.Db(Signals.RealAmp(after, 2, 48000, 2225, 4800), Signals.RealAmp(after, 2, 48000, 2125, 4800)) > 30);
    }

    [Fact]
    public void SMeterFollowsSignal()
    {
        var rec = IqRecording.FromSamples(Signals.Tones(6400, 2, (1000, 0.1)), 6400, Center);
        var clock = new PlaybackClock(rec.DurationSec);
        var on = new Receiver(rec, clock, () => RigState.Default(14_086_000)) { CenterHz = Center };
        var off = new Receiver(rec, clock, () => RigState.Default(14_075_000)) { CenterHz = Center };
        clock.Play();
        Signals.Pull(on.Read, 48000, 2, 0.5);
        Signals.Pull(off.Read, 48000, 2, 0.5);
        Assert.InRange(on.LevelDb, -24, -16);   // 0.1 -> -20 dBFS
        Assert.True(on.SMeter > 200);
        Assert.Equal(0, off.SMeter);
    }
}
