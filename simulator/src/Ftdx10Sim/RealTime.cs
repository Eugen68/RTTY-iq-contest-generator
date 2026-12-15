using System.Diagnostics;
using System.Runtime;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;

namespace Ftdx10Sim.App;

/// <summary>
/// Simulatorul e un program audio: firele lui de redare nu au voie sa stea. Windows 11 franeaza programele din
/// fundal (EcoQoS / "efficiency mode") si un fir audio obisnuit poate sta 250 ms - pe cablu pleaca liniste.
/// Aici: procesul nu se franeaza, are prioritate peste normal, iar firele audio se inscriu la MMCSS ("Pro Audio"),
/// ca firele programelor audio adevarate.
/// </summary>
[SupportedOSPlatform("windows")]
internal static class RealTime
{
    /// <summary>La pornire: procesul fara franare, prioritate peste normal, GC fara pauze lungi.</summary>
    public static void ForProcess()
    {
        try
        {
            var state = new PowerThrottlingState
            {
                Version = 1,
                ControlMask = ExecutionSpeed | IgnoreTimerResolution,
                StateMask = 0,   // franarea oprita
            };
            SetProcessInformation(GetCurrentProcess(), ProcessPowerThrottling, ref state, Marshal.SizeOf<PowerThrottlingState>());
        }
        catch { /* Windows mai vechi: nu are franare */ }
        try { Process.GetCurrentProcess().PriorityClass = ProcessPriorityClass.AboveNormal; } catch { }
        try { GCSettings.LatencyMode = GCLatencyMode.SustainedLowLatency; } catch { }
    }

    [ThreadStatic] private static bool _registered;

    /// <summary>Pe firul audio, la primul apel: MMCSS "Pro Audio" si prioritate mare.</summary>
    public static void ForAudioThread()
    {
        if (_registered) return;
        _registered = true;
        try
        {
            int task = 0;
            AvSetMmThreadCharacteristics("Pro Audio", ref task);
        }
        catch { }
        try { Thread.CurrentThread.Priority = ThreadPriority.Highest; } catch { }
    }

    private const int ProcessPowerThrottling = 4;
    private const uint ExecutionSpeed = 0x1, IgnoreTimerResolution = 0x4;

    [StructLayout(LayoutKind.Sequential)]
    private struct PowerThrottlingState
    {
        public uint Version;
        public uint ControlMask;
        public uint StateMask;
    }

    [DllImport("kernel32.dll")]
    private static extern IntPtr GetCurrentProcess();

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetProcessInformation(IntPtr process, int infoClass, ref PowerThrottlingState info, int size);

    [DllImport("avrt.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr AvSetMmThreadCharacteristics(string taskName, ref int taskIndex);
}
