using System.Windows;
using System.Windows.Threading;

namespace Ftdx10Sim.App;

public partial class App : Application
{
    protected override void OnStartup(StartupEventArgs e)
    {
        // un program audio: fara franarea Windows pentru fundal (altfel firul audio sta si pe cablu pleaca liniste)
        RealTime.ForProcess();
        base.OnStartup(e);
    }

    private void OnUnhandled(object sender, DispatcherUnhandledExceptionEventArgs e)
    {
        MessageBox.Show(e.Exception.Message, "FTDX10 Simulator - eroare", MessageBoxButton.OK, MessageBoxImage.Error);
        e.Handled = true;
    }
}
