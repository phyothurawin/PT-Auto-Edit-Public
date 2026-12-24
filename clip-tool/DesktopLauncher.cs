using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class DesktopLauncher
{
    const string Title = "Livestream Clip Tool";

    static void InstallShortcut(string executable)
    {
        string programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
        string path = Path.Combine(programs, Title + ".lnk");
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
        dynamic shortcut = shell.CreateShortcut(path);
        if (File.Exists(path) && String.Equals((string)shortcut.TargetPath, executable,
                                               StringComparison.OrdinalIgnoreCase)) return;
        shortcut.TargetPath = executable;
        shortcut.WorkingDirectory = Path.GetDirectoryName(executable);
        shortcut.Description = "Open Livestream Clip Tool";
        shortcut.IconLocation = executable + ",0";
        shortcut.Save();
    }

    [STAThread]
    static int Main(string[] args)
    {
        try
        {
            string executable = Application.ExecutablePath;
            string folder = Path.Combine(Path.GetDirectoryName(executable), "clip-tool");
            if (!File.Exists(Path.Combine(folder, "desktop.py")))
                throw new FileNotFoundException("Keep the app beside the clip-tool folder inside PT-Auto-Edit.");
            bool installOnly = args.Length == 1 && args[0] == "--install-shortcut";
            try { InstallShortcut(executable); }
            catch (Exception) { if (installOnly) throw; }
            if (installOnly) return 0;
            Process.Start(new ProcessStartInfo("python.exe", "desktop.py") {
                WorkingDirectory = folder, UseShellExecute = false, CreateNoWindow = true
            });
            return 0;
        }
        catch (Exception error)
        {
            if (args.Length == 0)
                MessageBox.Show(error.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
