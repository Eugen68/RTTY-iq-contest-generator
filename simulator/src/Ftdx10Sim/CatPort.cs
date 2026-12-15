using System.IO.Ports;
using System.Text;

namespace Ftdx10Sim.App;

/// <summary>
/// Portul COM al "statiei": capatul unei perechi virtuale (VSPE, com0com); programul de log / decodorul deschide
/// celalalt capat. Optional, RTS / DTR de la program (vazute aici pe CTS / DSR) comanda emisia, ca PTT-ul pe port.
/// </summary>
public sealed class CatPort : IDisposable
{
    private readonly SerialPort _port;
    private readonly Ftdx10Cat _cat;

    public CatPort(string name, int baud, Ftdx10Cat cat, bool pttOnPins)
    {
        _cat = cat;
        PttOnPins = pttOnPins;
        _port = new SerialPort(name, baud, Parity.None, 8, StopBits.One)
        {
            Encoding = Encoding.ASCII,
            Handshake = Handshake.None,
            ReadTimeout = 500,
            WriteTimeout = 500,
        };
        _port.Open();
        _port.DataReceived += OnData;
        _port.PinChanged += OnPins;
        _cat.Reply += Send;
    }

    public bool PttOnPins { get; set; }
    public string Name => _port.PortName;

    public event Action<string>? Error;

    public static string[] Names() =>
        SerialPort.GetPortNames().Distinct().OrderBy(n => n.Length).ThenBy(n => n, StringComparer.OrdinalIgnoreCase).ToArray();

    private void OnData(object sender, SerialDataReceivedEventArgs e)
    {
        try
        {
            string text = _port.ReadExisting();
            if (text.Length > 0) _cat.Receive(text);
        }
        catch (Exception ex)
        {
            Error?.Invoke(ex.Message);
        }
    }

    private void OnPins(object sender, SerialPinChangedEventArgs e)
    {
        if (!PttOnPins || (e.EventType != SerialPinChange.CtsChanged && e.EventType != SerialPinChange.DsrChanged)) return;
        try
        {
            _cat.SetTransmit(_port.CtsHolding || _port.DsrHolding);
        }
        catch (Exception ex)
        {
            Error?.Invoke(ex.Message);
        }
    }

    private void Send(string text)
    {
        try
        {
            if (_port.IsOpen) _port.Write(text);
        }
        catch (Exception ex)
        {
            Error?.Invoke(ex.Message);
        }
    }

    public void Dispose()
    {
        _cat.Reply -= Send;
        _port.DataReceived -= OnData;
        _port.PinChanged -= OnPins;
        try { _port.Close(); } catch { }
        _port.Dispose();
    }
}
