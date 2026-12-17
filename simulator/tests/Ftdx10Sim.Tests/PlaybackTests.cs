using System.Text;

namespace Ftdx10Sim.Tests;

public class PlaybackTests
{
    private static (PlaybackClock Clock, IqOutput Out, List<string> Events) Setup(double seconds)
    {
        var rec = IqRecording.FromSamples(new float[(int)(6400 * seconds) * 2], 6400, 14_085_000);
        var clock = new PlaybackClock(rec.DurationSec);
        var events = new List<string>();
        clock.Changed += (e, p) => events.Add($"{e} {p:F1}");
        return (clock, new IqOutput(rec, clock), events);
    }

    [Fact]
    public void PositionFollowsPrimaryOutput()
    {
        var (clock, iq, events) = Setup(10);
        var buf = new float[960];
        iq.Read(buf, 0, 480, 2, 48000);
        Assert.Equal(0, clock.Position);   // oprit
        clock.Play();
        for (int i = 0; i < 100; i++) iq.Read(buf, 0, 480, 2, 48000);
        Assert.Equal(1.0, clock.Position, 6);
        clock.Pause();
        iq.Read(buf, 0, 480, 2, 48000);
        Assert.Equal(1.0, clock.Position, 6);
        clock.Seek(5);
        clock.Play();
        for (int i = 0; i < 50; i++) iq.Read(buf, 0, 480, 2, 48000);
        Assert.Equal(5.5, clock.Position, 6);
        clock.Stop();
        Assert.Equal(0, clock.Position);
        Assert.Equal(new[] { "PLAY 0.0", "PAUSE 1.0", "SEEK 5.0", "PLAY 5.0", "STOP 0.0" }, events);
    }

    [Fact]
    public void EndStopsOrLoops()
    {
        var (clock, iq, events) = Setup(1);
        var buf = new float[960];
        clock.Play();
        for (int i = 0; i < 110; i++) iq.Read(buf, 0, 480, 2, 48000);
        Assert.False(clock.Playing);
        Assert.Contains("END 1.0", events);
        clock.Loop = true;
        clock.Play();                      // de la capat, de la 0
        for (int i = 0; i < 150; i++) iq.Read(buf, 0, 480, 2, 48000);
        Assert.True(clock.Playing);
        Assert.Contains("LOOP 0.0", events);
        Assert.InRange(clock.Position, 0.4, 0.6);
    }

    [Fact]
    public void LoadsGeneratorWav()
    {
        string dir = Directory.CreateTempSubdirectory().FullName;
        string path = Path.Combine(dir, "rtty_contest_10st_1min_6400sps_14085000Hz_seed1.wav");
        var start = new DateTime(2026, 2, 14, 0, 0, 0);
        WriteWav(path, 6400, new short[] { 1000, -1000, 32767, -32768 }, 14_090_000, start);
        var rec = IqRecording.Load(path);
        Assert.Equal(6400, rec.SampleRate);
        Assert.Equal(2, rec.Pairs);
        Assert.Equal(14_090_000, rec.CenterHz);   // auxi are prioritate fata de nume
        Assert.Equal(start, rec.StartUtc);
        Assert.Equal(1000 / 32768f, rec.Iq[0]);
        Assert.Equal(-1f, rec.Iq[3]);

        string bare = Path.Combine(dir, "x_14085kHz.wav");
        WriteWav(bare, 9600, new short[] { 0, 0 }, null, start);
        Assert.Equal(14_085_000, IqRecording.Load(bare).CenterHz);
    }

    [Theory]
    [InlineData("rtty_contest_25st_10min_6400sps_14085000Hz_seed1.wav", 14_085_000L)]
    [InlineData("HDSDR_20260214_000000Z_14085kHz_RF.wav", 14_085_000L)]
    [InlineData("HDSDR_20260214_000000Z_7025kHz_RF.wav", 7_025_000L)]
    [InlineData("HDSDR_20260214_000000Z_3580kHz_RF.wav", 3_580_000L)]
    [InlineData("HDSDR_20260214_000000Z_1838kHz_RF.wav", 1_838_000L)]
    [InlineData("ton_440Hz.wav", null)]
    [InlineData("rec_6400sps.wav", null)]
    public void CenterFromName(string name, long? hz) => Assert.Equal(hz, IqRecording.CenterFromName(name));

    [Fact]
    public void SimLogLines()
    {
        string dir = Directory.CreateTempSubdirectory().FullName;
        var rec = IqRecording.FromSamples(new float[12800], 6400, 14_085_000);
        string path = SimLog.DefaultPath(Path.Combine(dir, "a.wav"), new DateTime(2026, 12, 15, 10, 26, 1, DateTimeKind.Utc));
        Assert.EndsWith("Sim_a_20261215_102601Z.txt", path);
        var t = new DateTime(2026, 12, 15, 10, 26, 1, 123, DateTimeKind.Utc);
        using (var log = new SimLog(path, rec, 14_085_000, () => t))
        {
            log.Event("PLAY", 0);
            log.Event("QSY", 70.3771, "FA 14086250 RTTY-L");
        }
        var lines = File.ReadAllLines(path);
        Assert.Equal("# rate 6400  centru 14085000  durata 1.000", lines[2]);
        Assert.StartsWith("2026-12-15T10:26:01.123Z  ", lines[3]);
        Assert.EndsWith("PLAY   pos 0.000", lines[3]);
        Assert.EndsWith("QSY    pos 70.377  FA 14086250 RTTY-L", lines[4]);
    }

    private static void WriteWav(string path, int rate, short[] samples, long? center, DateTime start)
    {
        using var w = new BinaryWriter(File.Create(path));
        int data = samples.Length * 2;
        int auxi = center is null ? 0 : 8 + 68;
        w.Write(Encoding.ASCII.GetBytes("RIFF")); w.Write(36 + auxi + 8 + data); w.Write(Encoding.ASCII.GetBytes("WAVE"));
        w.Write(Encoding.ASCII.GetBytes("fmt ")); w.Write(16); w.Write((short)1); w.Write((short)2);
        w.Write(rate); w.Write(rate * 4); w.Write((short)4); w.Write((short)16);
        if (center is { } c)
        {
            w.Write(Encoding.ASCII.GetBytes("auxi")); w.Write(68);
            foreach (var t in new[] { start, start.AddMinutes(1) })
            {
                w.Write((short)t.Year); w.Write((short)t.Month); w.Write((short)t.DayOfWeek); w.Write((short)t.Day);
                w.Write((short)t.Hour); w.Write((short)t.Minute); w.Write((short)t.Second); w.Write((short)0);
            }
            w.Write((uint)c); w.Write(rate); w.Write(0); w.Write(rate); w.Write(0); w.Write(new byte[16]);
        }
        w.Write(Encoding.ASCII.GetBytes("data")); w.Write(data);
        foreach (var s in samples) w.Write(s);
    }
}
