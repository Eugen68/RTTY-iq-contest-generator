using System.Windows;
using System.Windows.Threading;

namespace Ftdx10Sim.App;

public partial class App : Application
{
    private void OnUnhandled(object sender, DispatcherUnhandledExceptionEventArgs e)
    {
        MessageBox.Show(e.Exception.Message, "FTDX10 Simulator - eroare", MessageBoxButton.OK, MessageBoxImage.Error);
        e.Handled = true;
    }
}
