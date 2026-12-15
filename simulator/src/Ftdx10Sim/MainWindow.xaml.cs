using System.Collections.Concurrent;
using System.Globalization;
using System.IO;
using System.Runtime.Versioning;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;
using Microsoft.Win32;

namespace Ftdx10Sim.App;

[SupportedOSPlatform("windows")]
public partial class MainWindow : Window
{
    private const int MaxTrafficLines = 2000;
    private static readonly AudioDevice NoDevice = new("", "(fara)");
    private static readonly int[] Bauds = { 4800, 9600, 19200, 38400 };

    private readonly Settings _settings = Settings.Load();
    private readonly Ftdx10Cat _cat;
    private readonly DispatcherTimer _timer;
    private readonly ConcurrentQueue<string> _traffic = new();

    private IqRecording? _rec;
    private PlaybackClock? _clock;
    private IqOutput? _iqOut;
    private NoiseFill? _noise;
    private Receiver? _rx;
    private AudioOutput? _iqAudio, _rxAudio;
    private CatPort? _port;
    private SimLog? _simLog;
    private long _centerHz;
    private bool _updating;
    private RigState _lastLogged;

    public MainWindow()
    {
        InitializeComponent();
        var mode = Enum.TryParse<RigMode>(_settings.Mode, out var m) ? m : RigMode.RttyL;
        _cat = new Ftdx10Cat(RigState.Default(_settings.VfoAHz) with { Mode = mode });
        _lastLogged = _cat.State;
        _cat.SMeter = () => _rx?.SMeter ?? 0;
        _cat.StateChanged += s => Dispatcher.BeginInvoke(() => OnRigChanged(s));
        _cat.Traffic += OnTraffic;
        _timer = new DispatcherTimer(TimeSpan.FromMilliseconds(100), DispatcherPriority.Background, (_, _) => Tick(), Dispatcher);
    }

    // --- pornire / oprire ---

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        _updating = true;
        foreach (var mode in RigModes.All) Mode.Items.Add(RigModes.Name(mode));
        foreach (var b in Bauds) Baud.Items.Add(b);
        Baud.SelectedItem = Bauds.Contains(_settings.Baud) ? _settings.Baud : 38400;
        PttPins.IsChecked = _settings.PttOnPins;
        MarkTone.Text = _settings.MarkToneHz.ToString(CultureInfo.InvariantCulture);
        IqGain.Text = _settings.IqGainDb.ToString("0.#", CultureInfo.InvariantCulture);
        SwapIq.IsChecked = _settings.SwapIq;
        FillNoise.IsChecked = _settings.FillNoise;
        Loop.IsChecked = _settings.Loop;
        SimLogOn.IsChecked = _settings.WriteSimLog;
        HidePolls.IsChecked = _settings.HidePolls;
        FillDevices();
        FillPorts();
        _updating = false;
        OnRigChanged(_cat.State);
        UpdateButtons();
        _timer.Start();
        if (_settings.WavPath is { } p && File.Exists(p)) _ = LoadWav(p);
    }

    private void OnClosing(object? sender, System.ComponentModel.CancelEventArgs e)
    {
        _timer.Stop();
        SaveSettings();
        StopAudio();
        _port?.Dispose();
        _simLog?.Dispose();
    }

    private void SaveSettings()
    {
        var s = _cat.State;
        _settings.VfoAHz = s.VfoAHz;
        _settings.Mode = s.Mode.ToString();
        _settings.IqDeviceId = (IqDevice.SelectedItem as AudioDevice)?.Id;
        _settings.RxDeviceId = (RxDevice.SelectedItem as AudioDevice)?.Id;
        _settings.ComPort = ComPort.SelectedItem as string ?? _settings.ComPort;
        _settings.Baud = Baud.SelectedItem is int b ? b : 38400;
        _settings.PttOnPins = PttPins.IsChecked == true;
        _settings.Loop = Loop.IsChecked == true;
        _settings.WriteSimLog = SimLogOn.IsChecked == true;
        _settings.HidePolls = HidePolls.IsChecked == true;
        _settings.SwapIq = SwapIq.IsChecked == true;
        _settings.FillNoise = FillNoise.IsChecked == true;
        _settings.Save();
    }

    private void FillDevices()
    {
        IReadOnlyList<AudioDevice> devices;
        try { devices = AudioOutput.ListDevices(); }
        catch (Exception ex) { devices = Array.Empty<AudioDevice>(); SetStatus("Placile audio nu se pot citi: " + ex.Message); }
        bool was = _updating;
        _updating = true;
        string? iq = (IqDevice.SelectedItem as AudioDevice)?.Id ?? _settings.IqDeviceId;
        string? rx = (RxDevice.SelectedItem as AudioDevice)?.Id ?? _settings.RxDeviceId;
        IqDevice.Items.Clear();
        RxDevice.Items.Clear();
        IqDevice.Items.Add(NoDevice);
        RxDevice.Items.Add(NoDevice);
        foreach (var d in devices) { IqDevice.Items.Add(d); RxDevice.Items.Add(d); }
        IqDevice.SelectedItem = devices.FirstOrDefault(d => d.Id == iq) ?? NoDevice;
        RxDevice.SelectedItem = devices.FirstOrDefault(d => d.Id == rx) ?? NoDevice;
        _updating = was;
    }

    private void FillPorts()
    {
        string? current = ComPort.SelectedItem as string ?? _settings.ComPort;
        ComPort.Items.Clear();
        foreach (var n in CatPort.Names()) ComPort.Items.Add(n);
        if (current != null && ComPort.Items.Contains(current)) ComPort.SelectedItem = current;
        else if (ComPort.Items.Count > 0) ComPort.SelectedIndex = 0;
    }

    private void OnRefresh(object sender, RoutedEventArgs e)
    {
        FillDevices();
        if (_port == null) FillPorts();
        RestartAudio();
    }

    private void OnPortsOpen(object? sender, EventArgs e)
    {
        if (_port == null) FillPorts();
    }

    // --- fisierul ---

    private void OnOpen(object sender, RoutedEventArgs e)
    {
        var dlg = new OpenFileDialog { Filter = "WAV IQ (*.wav)|*.wav|Toate fisierele|*.*", Title = "Fisierul IQ" };
        if (_settings.WavPath is { } p && Directory.Exists(Path.GetDirectoryName(p))) dlg.InitialDirectory = Path.GetDirectoryName(p);
        if (dlg.ShowDialog(this) == true) _ = LoadWav(dlg.FileName);
    }

    private async Task LoadWav(string path)
    {
        SetStatus("Se incarca " + Path.GetFileName(path) + " ...");
        Cursor = Cursors.Wait;
        try
        {
            var (rec, noise) = await Task.Run(() =>
            {
                var r = IqRecording.Load(path);
                return (r, NoiseFill.EstimateNoise(r));
            });
            StopAudio();
            _clock?.Pause();
            _simLog?.Dispose();
            _simLog = null;
            _rec = rec;
            _clock = new PlaybackClock(rec.DurationSec) { Loop = Loop.IsChecked == true };
            _clock.Changed += (what, pos) => Dispatcher.BeginInvoke(() => OnClock(what, pos));
            _noise = new NoiseFill(rec.SampleRate, noise);
            _iqOut = new IqOutput(rec, _clock) { SwapIq = SwapIq.IsChecked == true, Noise = FillNoise.IsChecked == true ? _noise : null };
            ApplyIqGain();
            _rx = new Receiver(rec, _clock, () => _cat.State) { MarkToneHz = _settings.MarkToneHz };
            SetCenter(rec.CenterHz ?? (_centerHz > 0 ? _centerHz : 14_085_000));
            // VFO-ul in banda fisierului
            if (Math.Abs(_cat.State.VfoAHz - _centerHz) > rec.SampleRate / 2) _cat.SetVfoA(_centerHz);
            _settings.WavPath = path;
            WavPath.Text = path;
            string noiseText = noise > 0 ? FormattableString.Invariant($", zgomot {10 * Math.Log10(noise):F0} dBFS") : "";
            string center = rec.CenterHz is { } c ? FormattableString.Invariant($"{c / 1000.0:F3} kHz") : "necunoscut (scrie-l mai jos)";
            WavInfo.Text = FormattableString.Invariant($"{rec.SampleRate} S/s, {FormatTime(rec.DurationSec)}, centru {center}{noiseText}") +
                (rec.StartUtc is { } st ? FormattableString.Invariant($", start {st:yyyy-MM-dd HH:mm:ss}Z") : "") +
                (rec.SampleRate % 3200 != 0 ? "   ATENTIE: skimmer-ul cere o rata multiplu de 3200" : "");
            Position.Maximum = Math.Max(rec.DurationSec, 0.1);
            Position.Value = 0;
            RestartAudio();
            SetStatus("Incarcat: " + Path.GetFileName(path));
        }
        catch (Exception ex)
        {
            SetStatus("Fisierul nu se poate citi: " + ex.Message);
            MessageBox.Show(this, ex.Message, "Fisierul IQ", MessageBoxButton.OK, MessageBoxImage.Warning);
        }
        finally
        {
            Cursor = null;
            UpdateButtons();
        }
    }

    private void SetCenter(long hz)
    {
        _centerHz = hz;
        if (_rx != null) _rx.CenterHz = hz;
        CenterKhz.Text = (hz / 1000.0).ToString("0.###", CultureInfo.InvariantCulture);
        UpdateBand();
    }

    private void OnCenter(object sender, RoutedEventArgs e)
    {
        if (double.TryParse(CenterKhz.Text.Replace(',', '.'), NumberStyles.Float, CultureInfo.InvariantCulture, out double khz) && khz >= 30 && khz <= 75_000)
            SetCenter((long)Math.Round(khz * 1000));
        else SetCenter(_centerHz);
    }

    // --- audio ---

    private void OnDeviceChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_updating) RestartAudio();
    }

    private void StopAudio()
    {
        _iqAudio?.Dispose();
        _iqAudio = null;
        _rxAudio?.Dispose();
        _rxAudio = null;
    }

    private void RestartAudio()
    {
        StopAudio();
        if (_rec == null || _iqOut == null || _rx == null) return;
        var iq = IqDevice.SelectedItem as AudioDevice;
        var rx = RxDevice.SelectedItem as AudioDevice;
        var notes = new List<string>();
        if (iq != null && iq != NoDevice)
        {
            try
            {
                _iqAudio = new AudioOutput(iq.Id, _iqOut.Read);
                _iqAudio.Failed += ex => Dispatcher.BeginInvoke(() => SetStatus("Iesirea IQ s-a oprit: " + ex.Message));
                _iqAudio.Glitch += text => Dispatcher.BeginInvoke(() => OnGlitch("IQ", text));
                notes.Add($"IQ: {_iqAudio.Name} {_iqAudio.SampleRate} Hz" +
                          (AudioOutput.PairedCapture(_iqAudio.Name) is { } pc ? $" -> {pc.Name} {pc.Rate} Hz" : "") + (_iqAudio.Channels < 2 ? " - ATENTIE: un singur canal, IQ cere stereo" : ""));
                if (_iqAudio.SampleRate % 3200 != 0) notes.Add("ATENTIE: rata cablului IQ nu e multiplu de 3200 (pune 48000 Hz in Windows)");
                if (AudioOutput.PairedCapture(_iqAudio.Name) is { } cap && cap.Rate != _iqAudio.SampleRate)
                {
                    string warn = $"ATENTIE: {_iqAudio.Name} e pe {_iqAudio.SampleRate} Hz, dar {cap.Name} (intrarea skimmer-ului) pe {cap.Rate} Hz. " +
                                  "Frecventele ar iesi inmultite cu " + (cap.Rate / (double)_iqAudio.SampleRate).ToString("0.##", CultureInfo.InvariantCulture) +
                                  ". Pune aceeasi rata la ambele capete (Windows: Sunet > Properties > Advanced) si apasa Reimprospateaza.";
                    notes.Add(warn);
                    MessageBox.Show(this, warn, "Rata cablului IQ", MessageBoxButton.OK, MessageBoxImage.Warning);
                }
                if (_iqAudio.SampleRate < _rec.SampleRate) notes.Add("ATENTIE: rata cablului e mai mica decat a fisierului");
            }
            catch (Exception ex) { notes.Add("IQ: " + ex.Message); }
        }
        if (rx != null && rx != NoDevice)
        {
            if (iq != null && rx.Id == iq.Id) notes.Add("Receptorul nu poate merge pe acelasi cablu cu IQ-ul");
            else
            {
                try
                {
                    _rxAudio = new AudioOutput(rx.Id, _rx.Read);
                    _rxAudio.Failed += ex => Dispatcher.BeginInvoke(() => SetStatus("Iesirea receptorului s-a oprit: " + ex.Message));
                    _rxAudio.Glitch += text => Dispatcher.BeginInvoke(() => OnGlitch("RX", text));
                    notes.Add($"RX: {_rxAudio.Name} {_rxAudio.SampleRate} Hz");
                }
                catch (Exception ex) { notes.Add("RX: " + ex.Message); }
            }
        }
        SetStatus(notes.Count > 0 ? string.Join("   |   ", notes) : "Alege cablul pentru IQ");
        UpdateButtons();
    }

    private void OnIqOptions(object sender, RoutedEventArgs e)
    {
        if (_updating) return;
        if (_iqOut != null)
        {
            _iqOut.SwapIq = SwapIq.IsChecked == true;
            _iqOut.Noise = FillNoise.IsChecked == true ? _noise : null;
        }
        ApplyIqGain();
    }

    private void ApplyIqGain()
    {
        if (!double.TryParse(IqGain.Text.Replace(',', '.'), NumberStyles.Float, CultureInfo.InvariantCulture, out double db)) db = 0;
        db = Math.Clamp(db, -40, 20);
        _settings.IqGainDb = db;
        IqGain.Text = db.ToString("0.#", CultureInfo.InvariantCulture);
        if (_iqOut != null) _iqOut.Gain = (float)Math.Pow(10, db / 20);
    }

    private void OnMarkTone(object sender, RoutedEventArgs e)
    {
        if (int.TryParse(MarkTone.Text, NumberStyles.Integer, CultureInfo.InvariantCulture, out int hz) && hz >= 300 && hz <= 2800)
            _settings.MarkToneHz = hz;
        MarkTone.Text = _settings.MarkToneHz.ToString(CultureInfo.InvariantCulture);
        if (_rx != null) _rx.MarkToneHz = _settings.MarkToneHz;
    }

    // --- redarea ---

    private void OnPlay(object sender, RoutedEventArgs e)
    {
        if (_clock == null || _rec == null) return;
        if (_iqAudio == null)
        {
            SetStatus("Alege intai cablul pentru IQ: el da ritmul redarii");
            return;
        }
        if (_simLog == null && SimLogOn.IsChecked == true)
        {
            try
            {
                _simLog = new SimLog(SimLog.DefaultPath(_rec.Path, DateTime.UtcNow), _rec, _centerHz);
                _lastLogged = _cat.State;
                _simLog.Event("RIG", _clock.Position, RigText(_lastLogged));
            }
            catch (Exception ex) { SetStatus("Jurnalul nu se poate scrie: " + ex.Message); }
        }
        _clock.Play();
        UpdateButtons();
    }

    private void OnPause(object sender, RoutedEventArgs e)
    {
        _clock?.Pause();
        UpdateButtons();
    }

    private void OnStop(object sender, RoutedEventArgs e)
    {
        _clock?.Stop();
        UpdateButtons();
    }

    private void OnSeek(object sender, RoutedEventArgs e)
    {
        if (_clock != null && Math.Abs(Position.Value - _clock.Position) > 0.5) _clock.Seek(Position.Value);
    }

    private void OnLoop(object sender, RoutedEventArgs e)
    {
        if (_clock != null) _clock.Loop = Loop.IsChecked == true;
    }

    private void OnClock(string what, double pos)
    {
        _simLog?.Event(what, pos);
        UpdateButtons();
        if (what == "END") SetStatus("Sfarsitul fisierului");
    }

    private void UpdateButtons()
    {
        bool loaded = _clock != null;
        bool playing = _clock?.Playing == true;
        PlayBtn.IsEnabled = loaded && !playing;
        PauseBtn.IsEnabled = playing;
        StopBtn.IsEnabled = loaded;
        Position.IsEnabled = loaded;
    }

    private void Tick()
    {
        if (_clock != null)
        {
            double pos = _clock.Position;
            if (!Position.IsMouseCaptureWithin) Position.Value = pos;
            Time.Text = $"{FormatTime(pos)} / {FormatTime(_clock.DurationSec)}";
            if (PlayBtn.IsEnabled == _clock.Playing) UpdateButtons();
        }
        if (_rx != null)
        {
            int s = _clock?.Playing == true ? _rx.SMeter : 0;
            SBar.Value = s;
            SText.Text = _clock?.Playing == true ? $"S {SUnits(s)}   ({_rx.LevelDb:F0} dBFS)" : "S";
        }
        DrainTraffic();
    }

    private static string SUnits(int sm)
    {
        // SM0: 0..255, ca la statie aproximativ S9 la 120
        if (sm <= 120) return "S" + Math.Clamp(sm * 9 / 120, 0, 9);
        return $"S9+{(sm - 120) * 60 / 135}";
    }

    private static string FormatTime(double sec)
    {
        var t = TimeSpan.FromSeconds(Math.Max(sec, 0));
        return t.TotalHours >= 1 ? t.ToString(@"h\:mm\:ss") : t.ToString(@"mm\:ss");
    }

    // --- CAT ---

    private void OnConnect(object sender, RoutedEventArgs e)
    {
        if (_port != null)
        {
            _port.Dispose();
            _port = null;
            SetStatus("Port CAT inchis");
        }
        else if (ComPort.SelectedItem is string name)
        {
            try
            {
                _port = new CatPort(name, Baud.SelectedItem is int b ? b : 38400, _cat, PttPins.IsChecked == true);
                _port.Error += msg => Dispatcher.BeginInvoke(() => SetStatus("CAT: " + msg));
                SetStatus($"CAT pe {name}: programul se conecteaza pe celalalt capat al perechii");
            }
            catch (Exception ex)
            {
                SetStatus($"{name} nu se poate deschide: {ex.Message}");
            }
        }
        else SetStatus("Niciun port COM (creeaza o pereche in VSPE)");
        Connect.IsChecked = _port != null;
        Connect.Content = _port != null ? "Deconecteaza" : "Conecteaza";
        ComPort.IsEnabled = Baud.IsEnabled = _port == null;
    }

    private void OnPttPins(object sender, RoutedEventArgs e)
    {
        if (_port != null) _port.PttOnPins = PttPins.IsChecked == true;
    }

    private void OnTraffic(string command, string? reply)
    {
        bool isRead = reply != null && reply != "?;";
        if (isRead && _hidePolls) return;
        string line = $"{DateTime.Now:HH:mm:ss.fff}  > {command,-16}" + (reply != null ? $"  < {reply}" : "");
        _traffic.Enqueue(line);
    }

    private volatile bool _hidePolls = true;

    private void DrainTraffic()
    {
        _hidePolls = HidePolls.IsChecked == true;
        if (_traffic.IsEmpty) return;
        bool atEnd = Traffic.Items.Count == 0 || Traffic.SelectedIndex < 0;
        while (_traffic.TryDequeue(out var line)) Traffic.Items.Add(line);
        while (Traffic.Items.Count > MaxTrafficLines) Traffic.Items.RemoveAt(0);
        if (atEnd && Traffic.Items.Count > 0) Traffic.ScrollIntoView(Traffic.Items[^1]);
    }

    private void OnClearLog(object sender, RoutedEventArgs e) => Traffic.Items.Clear();

    // --- statia ---

    private void OnRigChanged(RigState s)
    {
        _updating = true;
        VfoA.Text = FormatHz(s.VfoAHz);
        VfoB.Text = FormatHz(s.VfoBHz);
        Mode.SelectedIndex = (int)s.Mode;
        Led(TxLed, s.Transmitting, "#D32F2F");
        Led(SplitLed, s.Split != 0 || s.TxOnSub, "#F9A825");
        Led(AiLed, s.AutoInfo, "#00897B");
        _updating = false;
        UpdateBand();
        if (_simLog != null && _clock != null)
        {
            var o = _lastLogged;
            if (s.VfoAHz != o.VfoAHz || s.Mode != o.Mode) _simLog.Event("QSY", _clock.Position, RigText(s));
            if (s.Transmitting != o.Transmitting) _simLog.Event(s.Transmitting ? "TX" : "RX", _clock.Position);
        }
        _lastLogged = s;
    }

    private static string RigText(RigState s) =>
        string.Create(CultureInfo.InvariantCulture, $"FA {s.VfoAHz} {RigModes.Name(s.Mode)}");

    private static void Led(TextBlock led, bool on, string color)
    {
        led.Background = on ? (Brush)new BrushConverter().ConvertFromString(color)! : new SolidColorBrush(Color.FromRgb(0x33, 0x33, 0x33));
        led.Foreground = on ? Brushes.White : new SolidColorBrush(Color.FromRgb(0x66, 0x66, 0x66));
    }

    private void UpdateBand()
    {
        if (_rec == null) { Band.Text = ""; return; }
        double lo = (_centerHz - _rec.SampleRate / 2) / 1000.0, hi = (_centerHz + _rec.SampleRate / 2) / 1000.0;
        long vfo = _cat.State.VfoAHz;
        bool inside = Math.Abs(vfo - _centerHz) < _rec.SampleRate / 2;
        Band.Text = FormattableString.Invariant($"IQ {lo:F3} - {hi:F3} kHz") + (inside ? "" : "   VFO in afara benzii!");
        Band.Foreground = inside ? (Brush)FindResource("Muted") : Brushes.OrangeRed;
    }

    private static string FormatHz(long hz)
    {
        string s = hz.ToString("D", CultureInfo.InvariantCulture).PadLeft(7, '0');
        // 14.085.000
        var parts = new List<string>();
        while (s.Length > 3) { parts.Insert(0, s[^3..]); s = s[..^3]; }
        parts.Insert(0, s);
        return string.Join(".", parts);
    }

    private void OnVfoWheel(object sender, MouseWheelEventArgs e)
    {
        long step = Keyboard.Modifiers.HasFlag(ModifierKeys.Control) ? 1000 : Keyboard.Modifiers.HasFlag(ModifierKeys.Shift) ? 100 : 10;
        long vfo = _cat.State.VfoAHz;
        vfo = (vfo / step + Math.Sign(e.Delta)) * step;
        _cat.SetVfoA(vfo);
        e.Handled = true;
    }

    private void OnVfoClick(object sender, MouseButtonEventArgs e)
    {
        if (e.ClickCount != 2) return;
        var box = new TextBox { Text = (_cat.State.VfoAHz / 1000.0).ToString("0.000", CultureInfo.InvariantCulture), Width = 160, FontSize = 16 };
        var ok = new Button { Content = "OK", IsDefault = true, Width = 70 };
        var w = new Window
        {
            Title = "VFO-A (kHz)", Owner = this, SizeToContent = SizeToContent.WidthAndHeight, ResizeMode = ResizeMode.NoResize,
            WindowStartupLocation = WindowStartupLocation.CenterOwner, Background = (Brush)FindResource("Back"),
            Content = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(10), Children = { box, ok } },
        };
        ok.Click += (_, _) => w.DialogResult = true;
        w.Loaded += (_, _) => { box.Focus(); box.SelectAll(); };
        if (w.ShowDialog() == true &&
            double.TryParse(box.Text.Replace(',', '.'), NumberStyles.Float, CultureInfo.InvariantCulture, out double khz))
            _cat.SetVfoA((long)Math.Round(khz * 1000));
    }

    private void OnMode(object sender, SelectionChangedEventArgs e)
    {
        if (!_updating && Mode.SelectedIndex >= 0) _cat.SetMode((RigMode)Mode.SelectedIndex);
    }

    private void OnTxClick(object sender, MouseButtonEventArgs e) => _cat.SetTransmit(!_cat.State.Transmitting);

    private void OnAeqB(object sender, RoutedEventArgs e) => _cat.SetVfoB(_cat.State.VfoAHz);

    private void SetStatus(string text) => Status.Text = text;

    private int _glitches;

    /// <summary>O iesire audio a sarit: pe linia de stare (cu ora si cate de la pornire) si in jurnalul redarii.</summary>
    private void OnGlitch(string output, string text)
    {
        _glitches++;
        SetStatus($"{DateTime.Now:HH:mm:ss} {output}: {text} (probleme: {_glitches})");
        _simLog?.Event("GLITCH", _clock?.Position ?? 0, $"{output}: {text}");
    }
}
