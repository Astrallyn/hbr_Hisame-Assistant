using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("绯雨小助手")]
[assembly: AssemblyProduct("绯雨小助手")]
[assembly: AssemblyDescription("绯雨小助手 · 源码启动器")]

internal static class Launcher
{
    private static string FindPython(string folder)
    {
        string runtime = Path.Combine(folder, "runtime");
        if (Directory.Exists(runtime))
        {
            string bundled = Path.Combine(runtime, "pythonw.exe");
            if (File.Exists(bundled)) return bundled;
            throw new FileNotFoundException("免安装运行库不完整。请从同版本完整目录恢复 runtime 文件夹。");
        }
        string local = Path.Combine(folder, ".venv", "Scripts", "pythonw.exe");
        if (File.Exists(local)) return local;

        // 不从调用者的工作目录搜索，避免从快捷方式启动时选错解释器。
        string path = Environment.GetEnvironmentVariable("PATH") ?? "";
        foreach (string part in path.Split(Path.PathSeparator))
        {
            string dir = Environment.ExpandEnvironmentVariables(part.Trim().Trim('"'));
            if (dir.Length == 0 || dir.IndexOfAny(Path.GetInvalidPathChars()) >= 0)
                continue;
            if (Path.GetPathRoot(dir).Length < 3) continue;
            string candidate = Path.Combine(dir, "pythonw.exe");
            if (File.Exists(candidate)) return candidate;
        }
        throw new FileNotFoundException(
            "未找到运行环境。请使用包含 runtime 的免安装完整目录，或为源码版配置 Python。");
    }

    [STAThread]
    private static int Main()
    {
        try
        {
            string folder = AppDomain.CurrentDomain.BaseDirectory;
            string entry = Path.Combine(folder, "main.pyw");
            if (!File.Exists(entry) || !File.Exists(Path.Combine(folder, "hbr", "app.py")))
                throw new FileNotFoundException(
                    "找不到 main.pyw 或 hbr\\app.py，请将启动器放在助手项目根目录。\n\n" + folder);

            var start = new ProcessStartInfo
            {
                FileName = FindPython(folder),
                Arguments = "-B \"" + entry + "\"",
                WorkingDirectory = folder,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            if (Directory.Exists(Path.Combine(folder, "runtime")))
            {
                start.EnvironmentVariables.Remove("PYTHONHOME");
                start.EnvironmentVariables.Remove("PYTHONPATH");
                start.EnvironmentVariables["TCL_LIBRARY"] = Path.Combine(folder, "runtime", "tcl", "tcl8.6");
                start.EnvironmentVariables["TK_LIBRARY"] = Path.Combine(folder, "runtime", "tcl", "tk8.6");
            }
            using (Process app = Process.Start(start))
            {
                // 只检查启动阶段的错误，不常驻，也不接管助手的退出和关机逻辑。
                if (app.WaitForExit(2500) && app.ExitCode != 0)
                    throw new InvalidOperationException(
                        "助手启动失败，请检查 requirements.txt 中的依赖和 run.log。\n\n" +
                        "当前解释器  " + start.FileName + "\n退出码  " + app.ExitCode);
            }
            return 0;
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "绯雨小助手 · 启动失败",
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
