namespace Ftdx10Sim.Tests;

public class CatTests
{
    private static (Ftdx10Cat Cat, List<string> Out) Rig(long hz = 14_085_000)
    {
        var cat = new Ftdx10Cat(RigState.Default(hz));
        var output = new List<string>();
        cat.Reply += output.Add;
        return (cat, output);
    }

    [Fact]
    public void HamRigConnectSequence()
    {
        var (cat, output) = Rig();
        cat.Receive("AI1;FA;MD0;TX;FB;FT;ST;");
        Assert.Equal(new[] { "FA014085000;", "MD06;", "TX0;", "FB014085000;", "FT0;", "ST0;" }, output);
        Assert.True(cat.State.AutoInfo);
    }

    [Fact]
    public void SetCommandsAreSilentButAutoInfoReports()
    {
        var (cat, output) = Rig();
        cat.Receive("FA014090500;FA;");
        Assert.Equal(new[] { "FA014090500;" }, output);   // doar raspunsul la citire (AI e oprit)
        output.Clear();
        cat.Receive("AI1;");
        cat.Receive("FA014085000;");
        Assert.Equal(new[] { "FA014085000;" }, output);   // anuntul AI
        output.Clear();
        cat.Receive("MD09;TX1;");
        Assert.Equal(new[] { "MD09;", "TX1;" }, output);
        Assert.Equal(RigMode.RttyU, cat.State.Mode);
        Assert.True(cat.State.Transmitting);
    }

    [Fact]
    public void ButtonsReportWithAutoInfo()
    {
        var (cat, output) = Rig();
        cat.Receive("AI1;");
        cat.SetVfoA(14_080_010);
        cat.SetMode(RigMode.Usb);
        cat.SetVfoA(14_080_010);          // fara schimbare: nimic
        Assert.Equal(new[] { "FA014080010;", "MD02;" }, output);
    }

    [Fact]
    public void CommandsCanArriveInPieces()
    {
        var (cat, output) = Rig();
        cat.Receive("F");
        cat.Receive("A");
        Assert.Empty(output);
        cat.Receive(";i");
        cat.Receive("d;");
        Assert.Equal(new[] { "FA014085000;", "ID0761;" }, output);
    }

    [Theory]
    [InlineData("XX;")]
    [InlineData("FA123;")]
    [InlineData("FA000001000;")]   // sub 30 kHz
    [InlineData("MD0Z;")]
    [InlineData("TX5;")]
    [InlineData("SM1;")]
    [InlineData(";")]
    public void BadCommandsGetQuestionMark(string cmd)
    {
        var (cat, output) = Rig();
        cat.Receive(cmd);
        Assert.Equal(new[] { "?;" }, output);
        Assert.Equal(14_085_000, cat.State.VfoAHz);
    }

    [Fact]
    public void InformationAnswer()
    {
        var (cat, output) = Rig();
        cat.Receive("IF;");
        string s = Assert.Single(output);
        Assert.Equal(28, s.Length);
        Assert.Equal("IF000014085000+0000006", s[..22]);   // ... clarifier oprit, mod 6 (RTTY-L)
        Assert.EndsWith("00000;", s);
    }

    [Fact]
    public void SMeterUsesCallback()
    {
        var (cat, output) = Rig();
        cat.SMeter = () => 77;
        cat.Receive("SM0;");
        Assert.Equal(new[] { "SM0077;" }, output);
    }

    [Fact]
    public void AllModeCodesRoundTrip()
    {
        foreach (var m in RigModes.All)
        {
            var (cat, output) = Rig();
            cat.Receive($"MD0{RigModes.Code(m)};MD0;");
            Assert.Equal($"MD0{RigModes.Code(m)};", Assert.Single(output));
            Assert.Equal(m, cat.State.Mode);
        }
    }

    [Fact]
    public void TrafficSeesEveryCommand()
    {
        var (cat, _) = Rig();
        var log = new List<(string, string?)>();
        cat.Traffic += (c, r) => log.Add((c, r));
        cat.Receive("FA;FA014085100;");
        Assert.Equal(new (string, string?)[] { ("FA;", "FA014085000;"), ("FA014085100;", null) }, log);
    }
}
