using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Management;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace AsistenteIALocalSetup
{
    internal static class Program
    {
        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        [STAThread]
        private static void Main(string[] args)
        {
            try { SetProcessDPIAware(); } catch { }
            // TLS 1.2 + TLS 1.3 para GitHub, Python.org y Ollama.com
            try { ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072 | (SecurityProtocolType)12288 | SecurityProtocolType.Tls12; }
            catch { ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12; }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            // Soporte de auto-verificacion rapida en CI/tests (--self-test)
            foreach (string a in args)
            {
                if (string.Equals(a, "--self-test", StringComparison.OrdinalIgnoreCase))
                {
                    HardwareProfile hw = InstallerEngine.DetectHardware();
                    Console.WriteLine("SELF_TEST_OK|" + hw.Summary + "|recommended=" + hw.RecommendedKey);
                    return;
                }
            }

            Application.Run(new SetupForm());
        }
    }

    internal sealed class HardwareProfile
    {
        public bool HasNvidiaGpu;
        public string GpuName = "";
        public int CpuCores;
        public int RamGb;
        public string RecommendedKey = "laptop_fast";
        public string Summary = "";
    }

    internal sealed class InstallOptions
    {
        public string InstallDir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "AsistenteIALocal"
        );
        public string ModelTag = "qwen3:1.7b";
        public string ProfileKey = "laptop_fast"; // laptop_fast | gpu_nvidia | laptop_google
        public bool DownloadVoices = true;
        public bool InstallNodeJs = false;
        public bool CreateShortcuts = true;
        public bool LaunchWhenDone = true;
    }

    internal static class InstallerEngine
    {
        public const string RepoZipUrl = "https://github.com/WarMachine027/jarvis-agent/archive/refs/heads/main.zip";
        public const string PythonFallbackUrl = "https://www.python.org/ftp/python/3.13.3/python-3.13.3-amd64.exe";
        public const string OllamaFallbackUrl = "https://ollama.com/download/OllamaSetup.exe";

        public static HardwareProfile DetectHardware()
        {
            var hw = new HardwareProfile();
            hw.CpuCores = Environment.ProcessorCount;
            hw.RamGb = GetTotalRamGb();

            // Detectar NVIDIA GPU de forma segura y silenciosa
            try
            {
                var psi = new ProcessStartInfo("nvidia-smi", "--query-gpu=name,memory.total --format=csv,noheader,nounits")
                {
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    CreateNoWindow = true
                };
                using (var p = Process.Start(psi))
                {
                    if (p != null && p.WaitForExit(3500) && p.ExitCode == 0)
                    {
                        string line = (p.StandardOutput.ReadLine() ?? "").Trim();
                        if (!string.IsNullOrEmpty(line))
                        {
                            string[] parts = line.Split(',');
                            hw.HasNvidiaGpu = true;
                            hw.GpuName = parts[0].Trim();
                            if (parts.Length >= 2)
                            {
                                double mb;
                                if (double.TryParse(parts[1].Trim(), System.Globalization.NumberStyles.Any, System.Globalization.CultureInfo.InvariantCulture, out mb))
                                {
                                    int gb = (int)Math.Round(mb / 1024.0);
                                    hw.GpuName += " (" + gb + " GB VRAM)";
                                }
                            }
                        }
                    }
                }
            }
            catch { }

            if (hw.HasNvidiaGpu)
            {
                hw.RecommendedKey = "gpu_nvidia";
                hw.Summary = "GPU NVIDIA detectada: " + hw.GpuName + " · " + hw.RamGb + " GB RAM · " + hw.CpuCores + " hilos";
            }
            else
            {
                hw.RecommendedKey = "laptop_fast";
                hw.Summary = "Portátil / PC sin GPU NVIDIA · " + hw.RamGb + " GB RAM · " + hw.CpuCores + " hilos";
            }
            return hw;
        }

        private static int GetTotalRamGb()
        {
            try
            {
                using (var searcher = new ManagementObjectSearcher("SELECT TotalPhysicalMemory FROM Win32_ComputerSystem"))
                {
                    foreach (ManagementObject obj in searcher.Get())
                    {
                        ulong bytes = Convert.ToUInt64(obj["TotalPhysicalMemory"]);
                        return (int)Math.Round(bytes / (1024.0 * 1024.0 * 1024.0));
                    }
                }
            }
            catch { }
            return 16;
        }

        public static async Task RunInstallAsync(
            InstallOptions opts,
            Action<int, string> reportProgress,
            Action<string> appendLog,
            CancellationToken ct)
        {
            Directory.CreateDirectory(opts.InstallDir);

            // Detener instancias previas si ya existia una instalacion en esa carpeta
            reportProgress(3, "Paso 1/7: Preparando carpeta de instalación...");
            appendLog("Carpeta destino: " + opts.InstallDir);
            StopRunningAssistant(appendLog);

            // Paso 1: Descargar y extraer ultima version desde GitHub conservando datos del usuario
            reportProgress(8, "Paso 1/7: Descargando Asistente de IA Local desde GitHub...");
            await DownloadAndSyncRepoAsync(opts.InstallDir, (pct, msg) =>
            {
                int mapped = 8 + (int)(pct * 0.14);
                reportProgress(mapped, "Paso 1/7: " + msg);
            }, appendLog, ct);

            // Paso 2: Asegurar Python 3.11-3.13
            ct.ThrowIfCancellationRequested();
            reportProgress(24, "Paso 2/7: Verificando Python 3.11–3.13...");
            string pyExe = await EnsurePythonAsync(appendLog, msg => reportProgress(28, "Paso 2/7: " + msg), ct);
            appendLog("Python listo: " + pyExe);

            // Paso 3: Asegurar Ollama
            ct.ThrowIfCancellationRequested();
            reportProgress(36, "Paso 3/7: Verificando motor de IA local (Ollama)...");
            string ollamaExe = await EnsureOllamaAsync(appendLog, msg => reportProgress(40, "Paso 3/7: " + msg), ct);
            appendLog("Ollama listo: " + ollamaExe);

            // Paso 4: Crear .venv e instalar librerias con python.exe -m pip
            ct.ThrowIfCancellationRequested();
            reportProgress(46, "Paso 4/7: Instalando entorno y dependencias (puede tardar 2–4 min)...");
            string venvPy = Path.Combine(opts.InstallDir, ".venv", "Scripts", "python.exe");
            if (!File.Exists(venvPy))
            {
                appendLog("Creando entorno virtual .venv...");
                int rcVenv = await RunProcessAsync(pyExe, "-m venv \"" + Path.Combine(opts.InstallDir, ".venv") + "\"", opts.InstallDir, null, appendLog, ct);
                if (rcVenv != 0 || !File.Exists(venvPy))
                    throw new Exception("No se pudo crear el entorno virtual .venv (código " + rcVenv + ").");
            }
            var pipEnv = new Dictionary<string, string>
            {
                { "PYTHONIOENCODING", "utf-8" },
                { "PIP_DISABLE_PIP_VERSION_CHECK", "1" }
            };
            await RunProcessAsync(venvPy, "-m pip install --upgrade pip wheel setuptools", opts.InstallDir, pipEnv, appendLog, ct);
            reportProgress(54, "Paso 4/7: Instalando librerías de IA, voz y control de Windows...");
            int rcReq = await RunProcessAsync(venvPy, "-m pip install -r requirements.txt", opts.InstallDir, pipEnv, appendLog, ct);
            if (rcReq != 0)
                throw new Exception("Falló la instalación de requirements.txt (código " + rcReq + "). Revisa tu conexión a internet.");
            int rcOww = await RunProcessAsync(venvPy, "-m pip install openwakeword --no-deps", opts.InstallDir, pipEnv, appendLog, ct);
            if (rcOww != 0)
                appendLog("[AVISO] openwakeword --no-deps devolvió código " + rcOww + ".");

            // Paso 5: Descargar modelos locales de voz (opcional, activo por defecto)
            ct.ThrowIfCancellationRequested();
            if (opts.DownloadVoices)
            {
                reportProgress(68, "Paso 5/7: Descargando voces locales y reconocimiento de voz...");
                var voiceEnv = new Dictionary<string, string>
                {
                    { "HF_HUB_DISABLE_XET", "1" },
                    { "HF_HUB_DISABLE_SYMLINKS_WARNING", "1" },
                    { "PYTHONIOENCODING", "utf-8" }
                };
                int rcModels = await RunProcessAsync(venvPy, "scripts\\download_models.py", opts.InstallDir, voiceEnv, appendLog, ct);
                if (rcModels != 0)
                    appendLog("[AVISO] Algunos modelos de voz devolvieron código " + rcModels + ". Podrás instalarlos luego desde la pestaña Voz.");
            }
            else
            {
                appendLog("Paso 5/7 omitido por el usuario (se usará voz SAPI5 de Windows hasta que instales voces).");
            }

            // Paso 6: Iniciar Ollama y descargar el modelo elegido
            ct.ThrowIfCancellationRequested();
            reportProgress(80, "Paso 6/7: Descargando el modelo de IA '" + opts.ModelTag + "'...");
            EnsureOllamaServerRunning(ollamaExe, appendLog);
            int rcPull = await RunProcessAsync(ollamaExe, "pull " + opts.ModelTag, opts.InstallDir, null, line =>
            {
                appendLog(line);
                if (line.Contains("%"))
                    reportProgress(86, "Paso 6/7: Descargando " + opts.ModelTag + " — " + TrimProgressLine(line));
            }, ct);
            if (rcPull != 0)
                appendLog("[AVISO] ollama pull devolvió código " + rcPull + ". Podrás descargarlo luego desde la pestaña Modelo.");

            if (opts.InstallNodeJs)
            {
                ct.ThrowIfCancellationRequested();
                reportProgress(90, "Paso 6b/7: Instalando Node.js LTS (opcional para MCPs como Canva/Figma)...");
                await EnsureNodeJsOptionalAsync(appendLog, ct);
            }

            // Paso 7: Perfil inicial, config.yaml optimizado, acceso directo en Escritorio y registro de desinstalación
            ct.ThrowIfCancellationRequested();
            reportProgress(94, "Paso 7/7: Creando configuración y acceso directo en tu Escritorio...");

            string memDir = Path.Combine(opts.InstallDir, "data", "memory");
            Directory.CreateDirectory(memDir);
            string profPath = Path.Combine(memDir, "user_profile.md");
            string profExample = Path.Combine(memDir, "user_profile.example.md");
            if (!File.Exists(profPath) && File.Exists(profExample))
                File.Copy(profExample, profPath, false);

            string cfgPath = Path.Combine(opts.InstallDir, "config.yaml");
            if (!File.Exists(cfgPath))
            {
                string sttSize = opts.ProfileKey == "gpu_nvidia" ? "small" : "base";
                int numCtx = opts.ProfileKey == "gpu_nvidia" ? 12288 : (opts.ProfileKey == "laptop_google" ? 8192 : 4096);
                int beam = opts.ProfileKey == "gpu_nvidia" ? 3 : 1;
                string keepAlive = opts.ProfileKey == "gpu_nvidia" ? "90s" : "25m";
                string pyInitCfg =
                    "from jarvis.config import JarvisConfig, save_config; " +
                    "c = JarvisConfig(); " +
                    "c.llm.model = '" + opts.ModelTag + "'; " +
                    "c.llm.num_ctx = " + numCtx + "; " +
                    "c.llm.think = False; " +
                    "c.llm.keep_alive = '" + keepAlive + "'; " +
                    "c.voice.stt.model_size = '" + sttSize + "'; " +
                    "c.voice.stt.wake_model_size = 'tiny'; " +
                    "c.voice.stt.beam_size = " + beam + "; " +
                    "save_config(c, 'config.yaml')";
                await RunProcessAsync(venvPy, "-c \"" + pyInitCfg + "\"", opts.InstallDir, pipEnv, appendLog, ct);
            }

            if (opts.CreateShortcuts)
            {
                await RunProcessAsync(venvPy, "scripts\\setup_shortcuts.py", opts.InstallDir, pipEnv, appendLog, ct);
                CreateStartMenuShortcut(opts.InstallDir, appendLog);
            }
            RegisterWindowsUninstaller(opts.InstallDir, appendLog);

            reportProgress(100, "¡Instalación completada! Tu Asistente de IA Local está listo.");
            appendLog("=== INSTALACION COMPLETADA CON EXITO ===");

            if (opts.LaunchWhenDone)
            {
                string vbs = Path.Combine(opts.InstallDir, "start_jarvis_chat.vbs");
                if (File.Exists(vbs))
                {
                    Process.Start(new ProcessStartInfo("wscript.exe", "\"" + vbs + "\"")
                    {
                        WorkingDirectory = opts.InstallDir,
                        UseShellExecute = true
                    });
                }
            }
        }

        private static string TrimProgressLine(string line)
        {
            string clean = line.Trim();
            return clean.Length > 48 ? clean.Substring(0, 48) + "..." : clean;
        }

        private static void StopRunningAssistant(Action<string> log)
        {
            try
            {
                var psi = new ProcessStartInfo("powershell.exe",
                    "-NoProfile -Command \"Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'run_jarvis\\.py' -or $_.Name -eq 'AsistenteIALocal-UI.exe' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }\"")
                {
                    UseShellExecute = false,
                    CreateNoWindow = true
                };
                using (var p = Process.Start(psi))
                {
                    if (p != null) p.WaitForExit(5000);
                }
            }
            catch { }
        }

        private static async Task DownloadAndSyncRepoAsync(
            string installDir,
            Action<int, string> progress,
            Action<string> log,
            CancellationToken ct)
        {
            string tmpDir = Path.Combine(Path.GetTempPath(), "jarvis_setup_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(tmpDir);
            string zipPath = Path.Combine(tmpDir, "main.zip");
            try
            {
                await DownloadFileAsync(RepoZipUrl, zipPath, pct =>
                {
                    progress(pct, "Descargando código (" + pct + "%)...");
                }, ct);

                progress(85, "Descomprimiendo archivos...");
                ZipFile.ExtractToDirectory(zipPath, tmpDir);
                string extracted = Path.Combine(tmpDir, "jarvis-agent-main");
                if (!Directory.Exists(extracted))
                    throw new Exception("No se encontró la carpeta jarvis-agent-main en el paquete descargado.");

                progress(92, "Instalando archivos (protegiendo tus datos y modelos)...");
                var excludeDirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { ".venv", ".git", "models", "data", "logs" };
                var excludeFiles = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { "config.yaml", "config.yaml.bak" };
                CopyDirectorySafe(extracted, installDir, excludeDirs, excludeFiles, true);

                // Copiar plantilla data\memory\user_profile.example.md si no existe en destino
                string srcData = Path.Combine(extracted, "data");
                string dstData = Path.Combine(installDir, "data");
                if (Directory.Exists(srcData))
                {
                    CopyMissingFilesOnly(srcData, dstData);
                }
                log("Código fuente sincronizado correctamente.");
            }
            finally
            {
                try { Directory.Delete(tmpDir, true); } catch { }
            }
        }

        private static void CopyDirectorySafe(
            string src,
            string dst,
            HashSet<string> excludeTopDirs,
            HashSet<string> excludeTopFiles,
            bool isRoot)
        {
            Directory.CreateDirectory(dst);
            foreach (string file in Directory.GetFiles(src))
            {
                string name = Path.GetFileName(file);
                if (isRoot && excludeTopFiles.Contains(name)) continue;
                File.Copy(file, Path.Combine(dst, name), true);
            }
            foreach (string dir in Directory.GetDirectories(src))
            {
                string name = Path.GetFileName(dir);
                if (isRoot && excludeTopDirs.Contains(name)) continue;
                CopyDirectorySafe(dir, Path.Combine(dst, name), excludeTopDirs, excludeTopFiles, false);
            }
        }

        private static void CopyMissingFilesOnly(string src, string dst)
        {
            Directory.CreateDirectory(dst);
            foreach (string file in Directory.GetFiles(src))
            {
                string target = Path.Combine(dst, Path.GetFileName(file));
                if (!File.Exists(target)) File.Copy(file, target, false);
            }
            foreach (string dir in Directory.GetDirectories(src))
            {
                CopyMissingFilesOnly(dir, Path.Combine(dst, Path.GetFileName(dir)));
            }
        }

        private static async Task DownloadFileAsync(string url, string destPath, Action<int> onPercent, CancellationToken ct)
        {
            using (var wc = new WebClient())
            {
                wc.Headers.Add("User-Agent", "AsistenteIALocalSetup/1.0");
                int lastPct = -1;
                wc.DownloadProgressChanged += (s, e) =>
                {
                    if (e.ProgressPercentage != lastPct)
                    {
                        lastPct = e.ProgressPercentage;
                        onPercent(e.ProgressPercentage);
                    }
                };
                using (ct.Register(() => wc.CancelAsync()))
                {
                    await wc.DownloadFileTaskAsync(new Uri(url), destPath);
                }
            }
        }

        private static string FindValidPython()
        {
            string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string[] directCandidates =
            {
                Path.Combine(localApp, "Programs", "Python", "Python313", "python.exe"),
                Path.Combine(localApp, "Programs", "Python", "Python312", "python.exe"),
                Path.Combine(localApp, "Programs", "Python", "Python311", "python.exe"),
                @"C:\Program Files\Python313\python.exe",
                @"C:\Program Files\Python312\python.exe",
                @"C:\Program Files\Python311\python.exe"
            };
            foreach (string c in directCandidates)
            {
                if (File.Exists(c) && IsPython311To313(c)) return c;
            }
            // Probar py launcher
            foreach (string ver in new[] { "-3.13", "-3.12", "-3.11" })
            {
                string resolved = ResolvePythonExe("py", ver + " -c \"import sys; print(sys.executable)\"");
                if (!string.IsNullOrEmpty(resolved) && File.Exists(resolved) && !resolved.ToLowerInvariant().Contains("windowsapps"))
                    return resolved;
            }
            // Probar python en PATH (evitando WindowsApps stub e Inkscape/Blender)
            string pathPy = ResolvePythonExe("python", "-c \"import sys; print(sys.executable if (3,11)<=sys.version_info[:2]<=(3,13) else '')\"");
            if (!string.IsNullOrEmpty(pathPy) && File.Exists(pathPy))
            {
                string low = pathPy.ToLowerInvariant();
                if (!low.Contains("windowsapps") && !low.Contains("inkscape") && !low.Contains("blender"))
                    return pathPy;
            }
            return "";
        }

        private static bool IsPython311To313(string exe)
        {
            string outp = ResolvePythonExe(exe, "-c \"import sys; print('OK' if (3,11)<=sys.version_info[:2]<=(3,13) else '')\"");
            return outp == "OK";
        }

        private static string ResolvePythonExe(string fileName, string args)
        {
            try
            {
                var psi = new ProcessStartInfo(fileName, args)
                {
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    CreateNoWindow = true
                };
                using (var p = Process.Start(psi))
                {
                    if (p != null && p.WaitForExit(4000) && p.ExitCode == 0)
                        return (p.StandardOutput.ReadLine() ?? "").Trim();
                }
            }
            catch { }
            return "";
        }

        private static async Task<string> EnsurePythonAsync(Action<string> log, Action<string> status, CancellationToken ct)
        {
            string found = FindValidPython();
            if (!string.IsNullOrEmpty(found)) return found;

            status("Instalando Python 3.13 automáticamente...");
            log("Python 3.11–3.13 no detectado. Intentando instalar con winget...");
            int rcWg = await RunProcessAsync("winget", "install --id Python.Python.3.13 -e --accept-package-agreements --accept-source-agreements --silent", Environment.CurrentDirectory, null, log, ct);
            found = FindValidPython();
            if (!string.IsNullOrEmpty(found)) return found;

            // Respaldo directo: descargar instalador oficial python.org sin depender de winget
            status("Descargando instalador oficial de Python 3.13...");
            log("winget no instaló Python (código " + rcWg + "). Descargando instalador oficial de python.org...");
            string tmpPy = Path.Combine(Path.GetTempPath(), "python-3.13.3-amd64.exe");
            await DownloadFileAsync(PythonFallbackUrl, tmpPy, pct => status("Descargando Python 3.13 (" + pct + "%)..."), ct);
            status("Instalando Python 3.13 silenciosamente (espera ~30 s)...");
            await RunProcessAsync(tmpPy, "/quiet InstallAllUsers=0 PrependPath=1 Include_test=0", Path.GetTempPath(), null, log, ct);
            try { File.Delete(tmpPy); } catch { }

            found = FindValidPython();
            if (string.IsNullOrEmpty(found))
                throw new Exception("No se pudo detectar Python 3.13 después de instalarlo. Reinicia el equipo y ejecuta este instalador de nuevo.");
            return found;
        }

        private static string FindOllama()
        {
            string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string cand = Path.Combine(localApp, "Programs", "Ollama", "ollama.exe");
            if (File.Exists(cand)) return cand;
            try
            {
                var psi = new ProcessStartInfo("where.exe", "ollama")
                {
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    CreateNoWindow = true
                };
                using (var p = Process.Start(psi))
                {
                    if (p != null && p.WaitForExit(3000) && p.ExitCode == 0)
                    {
                        string line = (p.StandardOutput.ReadLine() ?? "").Trim();
                        if (File.Exists(line)) return line;
                    }
                }
            }
            catch { }
            return "";
        }

        private static async Task<string> EnsureOllamaAsync(Action<string> log, Action<string> status, CancellationToken ct)
        {
            string found = FindOllama();
            if (!string.IsNullOrEmpty(found)) return found;

            status("Instalando Ollama automáticamente...");
            log("Ollama no detectado. Instalando con winget...");
            await RunProcessAsync("winget", "install --id Ollama.Ollama -e --accept-package-agreements --accept-source-agreements --silent", Environment.CurrentDirectory, null, log, ct);
            found = FindOllama();
            if (!string.IsNullOrEmpty(found)) return found;

            status("Descargando instalador oficial de Ollama...");
            log("Descargando OllamaSetup.exe desde ollama.com...");
            string tmpOl = Path.Combine(Path.GetTempPath(), "OllamaSetup.exe");
            await DownloadFileAsync(OllamaFallbackUrl, tmpOl, pct => status("Descargando Ollama (" + pct + "%)..."), ct);
            status("Instalando Ollama silenciosamente...");
            await RunProcessAsync(tmpOl, "/VERYSILENT /NORESTART", Path.GetTempPath(), null, log, ct);
            try { File.Delete(tmpOl); } catch { }

            found = FindOllama();
            if (string.IsNullOrEmpty(found))
                throw new Exception("No se pudo instalar Ollama automáticamente. Instálalo desde https://ollama.com/download y vuelve a ejecutar este instalador.");
            return found;
        }

        private static void EnsureOllamaServerRunning(string ollamaExe, Action<string> log)
        {
            if (IsOllamaResponding()) return;
            log("Iniciando servicio local Ollama en segundo plano...");
            try
            {
                Process.Start(new ProcessStartInfo(ollamaExe, "serve")
                {
                    UseShellExecute = false,
                    CreateNoWindow = true
                });
            }
            catch { }
            for (int i = 0; i < 20; i++)
            {
                Thread.Sleep(700);
                if (IsOllamaResponding()) return;
            }
        }

        private static bool IsOllamaResponding()
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:11434/api/tags");
                req.Timeout = 1500;
                using (var resp = (HttpWebResponse)req.GetResponse())
                    return resp.StatusCode == HttpStatusCode.OK;
            }
            catch { return false; }
        }

        private static Task<int> RunProcessAsync(
            string fileName,
            string arguments,
            string workingDir,
            Dictionary<string, string> extraEnv,
            Action<string> onOutput,
            CancellationToken ct)
        {
            return Task.Run(() =>
            {
                try
                {
                    var psi = new ProcessStartInfo(fileName, arguments)
                    {
                        WorkingDirectory = Directory.Exists(workingDir) ? workingDir : Environment.CurrentDirectory,
                        UseShellExecute = false,
                        RedirectStandardOutput = true,
                        RedirectStandardError = true,
                        CreateNoWindow = true,
                        StandardOutputEncoding = Encoding.UTF8,
                        StandardErrorEncoding = Encoding.UTF8
                    };
                    if (extraEnv != null)
                    {
                        foreach (var kv in extraEnv)
                            psi.EnvironmentVariables[kv.Key] = kv.Value;
                    }
                    using (var proc = new Process { StartInfo = psi })
                    {
                        proc.OutputDataReceived += (s, e) => { if (!string.IsNullOrWhiteSpace(e.Data)) onOutput(e.Data); };
                        proc.ErrorDataReceived += (s, e) => { if (!string.IsNullOrWhiteSpace(e.Data)) onOutput(e.Data); };
                        proc.Start();
                        proc.BeginOutputReadLine();
                        proc.BeginErrorReadLine();
                        while (!proc.WaitForExit(250))
                        {
                            if (ct.IsCancellationRequested)
                            {
                                try
                                {
                                    using (var tk = Process.Start(new ProcessStartInfo("taskkill.exe", "/T /F /PID " + proc.Id)
                                    {
                                        UseShellExecute = false,
                                        CreateNoWindow = true
                                    }))
                                    {
                                        if (tk != null) tk.WaitForExit(3000);
                                    }
                                }
                                catch
                                {
                                    try { proc.Kill(); } catch { }
                                }
                                ct.ThrowIfCancellationRequested();
                            }
                        }
                        proc.WaitForExit();
                        return proc.ExitCode;
                    }
                }
                catch (OperationCanceledException) { throw; }
                catch (Exception ex)
                {
                    onOutput("[WARN] " + fileName + ": " + ex.Message);
                    return -1;
                }
            }, ct);
        }

        private static void CreateStartMenuShortcut(string installDir, Action<string> log)
        {
            try
            {
                string startMenu = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                    "Asistente de IA Local.lnk"
                );
                string vbs = Path.Combine(installDir, "start_jarvis_chat.vbs");
                string ico = Path.Combine(installDir, "jarvis", "ui", "jarvis_mandala_themed.ico");
                string ps =
                    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut('" + startMenu.Replace("'", "''") + "'); " +
                    "$s.TargetPath = 'wscript.exe'; " +
                    "$s.Arguments = '\"' + '" + vbs.Replace("'", "''") + "' + '\"'; " +
                    "$s.WorkingDirectory = '" + installDir.Replace("'", "''") + "'; " +
                    (File.Exists(ico) ? "$s.IconLocation = '" + ico.Replace("'", "''") + ",0'; " : "") +
                    "$s.Description = 'Asistente de IA Local (Studio + Voz 24/7)'; " +
                    "$s.Save()";
                var psi = new ProcessStartInfo("powershell.exe", "-NoProfile -Command \"" + ps.Replace("\"", "\\\"") + "\"")
                {
                    UseShellExecute = false,
                    CreateNoWindow = true
                };
                using (var p = Process.Start(psi))
                {
                    if (p != null) p.WaitForExit(5000);
                }
                log("Acceso directo añadido al Menú Inicio.");
            }
            catch { }
        }

        private static async Task EnsureNodeJsOptionalAsync(Action<string> log, CancellationToken ct)
        {
            string nodeExe = @"C:\Program Files\nodejs\node.exe";
            if (File.Exists(nodeExe))
            {
                log("Node.js ya está instalado en " + nodeExe);
                return;
            }
            try
            {
                log("Instalando Node.js LTS vía winget (opcional para MCPs)...");
                int rc = await RunProcessAsync(
                    "winget",
                    "install --id OpenJS.NodeJS.LTS -e --accept-package-agreements --accept-source-agreements --silent",
                    Environment.CurrentDirectory,
                    null,
                    log,
                    ct);
                if (rc == 0 || File.Exists(nodeExe))
                    log("Node.js LTS instalado correctamente.");
                else
                    log("[AVISO] Node.js devolvió código " + rc + ". Podrás instalarlo luego desde Skills & MCP.");
            }
            catch (Exception ex)
            {
                log("[AVISO] No se pudo instalar Node.js automáticamente: " + ex.Message);
            }
        }

        private static void RegisterWindowsUninstaller(string installDir, Action<string> log)
        {
            try
            {
                const string keyPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\AsistenteIALocal";
                using (RegistryKey key = Registry.CurrentUser.CreateSubKey(keyPath))
                {
                    if (key == null) return;
                    key.SetValue("DisplayName", "Asistente de IA Local");
                    key.SetValue("DisplayVersion", "1.0");
                    key.SetValue("Publisher", "WarMachine027 (Open Source)");
                    key.SetValue("InstallLocation", installDir);
                    string ico = Path.Combine(installDir, "jarvis", "ui", "jarvis_mandala_themed.ico");
                    if (File.Exists(ico)) key.SetValue("DisplayIcon", ico);
                    key.SetValue("UninstallString", "\"" + Path.Combine(installDir, "uninstall_jarvis.bat") + "\"");
                    key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                    key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                }
                log("Registrado en Configuración → Aplicaciones instaladas de Windows.");
            }
            catch { }
        }
    }

    internal sealed class SetupForm : Form
    {
        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

        private readonly Color BgMain = Color.FromArgb(11, 15, 25);
        private readonly Color BgCard = Color.FromArgb(19, 27, 43);
        private readonly Color BorderCol = Color.FromArgb(40, 56, 84);
        private readonly Color Accent = Color.FromArgb(56, 189, 248);
        private readonly Color FgMain = Color.FromArgb(241, 245, 249);
        private readonly Color FgMuted = Color.FromArgb(148, 163, 184);

        private readonly HardwareProfile _hw;
        private RadioButton _rbFast;
        private RadioButton _rbGpu;
        private RadioButton _rbGoogle;
        private TextBox _txtDir;
        private CheckBox _chkVoices;
        private CheckBox _chkNodeJs;
        private CheckBox _chkShortcuts;
        private CheckBox _chkLaunch;
        private ProgressBar _progress;
        private Label _lblStatus;
        private TextBox _txtLog;
        private Button _btnInstall;
        private Button _btnCancel;
        private Button _btnToggleLog;
        private CancellationTokenSource _cts;
        private bool _installing;

        public SetupForm()
        {
            _hw = InstallerEngine.DetectHardware();
            Text = "Asistente de IA Local — Instalador en 1 Clic";
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            ClientSize = new Size(580, 542);
            BackColor = BgMain;
            ForeColor = FgMain;
            Font = new Font("Segoe UI", 9.5f);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            BuildUi();
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            try
            {
                int dark = 1;
                DwmSetWindowAttribute(Handle, 20, ref dark, sizeof(int));
            }
            catch { }
        }

        private void BuildUi()
        {
            int pad = 20;

            var lblTitle = new Label
            {
                Text = "Asistente de IA Local",
                Font = new Font("Segoe UI", 16f, FontStyle.Bold),
                ForeColor = FgMain,
                Location = new Point(pad, 16),
                AutoSize = true
            };
            Controls.Add(lblTitle);

            var lblSub = new Label
            {
                Text = "Instalador automático en 1 clic · 100% local · Sin comandos ni Git",
                ForeColor = Accent,
                Location = new Point(pad, 46),
                AutoSize = true
            };
            Controls.Add(lblSub);

            var lblHw = new Label
            {
                Text = "Equipo detectado: " + _hw.Summary,
                ForeColor = FgMuted,
                Location = new Point(pad, 70),
                Size = new Size(540, 20)
            };
            Controls.Add(lblHw);

            // Tarjeta de eleccion de modelo
            var pnlModel = new Panel
            {
                BackColor = BgCard,
                Location = new Point(pad, 98),
                Size = new Size(540, 128),
                BorderStyle = BorderStyle.FixedSingle
            };
            var lblModHdr = new Label
            {
                Text = "1. ELIGE EL CEREBRO INICIAL DE TU ASISTENTE (luego podrás cambiarlo en 1 clic)",
                Font = new Font("Segoe UI", 8.5f, FontStyle.Bold),
                ForeColor = Accent,
                Location = new Point(12, 10),
                AutoSize = true
            };
            pnlModel.Controls.Add(lblModHdr);

            _rbFast = new RadioButton
            {
                Text = "Portátil / PC normal — qwen3:1.7b (ultrarrápido, ~1.4 GB)" + (_hw.RecommendedKey == "laptop_fast" ? "  ★ Recomendado" : ""),
                ForeColor = FgMain,
                Location = new Point(14, 34),
                Size = new Size(510, 24),
                Checked = _hw.RecommendedKey == "laptop_fast"
            };
            _rbGpu = new RadioButton
            {
                Text = "PC potente con NVIDIA — gemma4:e4b (máxima calidad y visión, ~6.6 GB)" + (_hw.RecommendedKey == "gpu_nvidia" ? "  ★ Recomendado" : ""),
                ForeColor = FgMain,
                Location = new Point(14, 62),
                Size = new Size(510, 24),
                Checked = _hw.RecommendedKey == "gpu_nvidia"
            };
            _rbGoogle = new RadioButton
            {
                Text = "Portátil equilibrado (Google) — gemma4:e2b (visión + herramientas, ~4.6 GB)",
                ForeColor = FgMain,
                Location = new Point(14, 90),
                Size = new Size(510, 24)
            };
            pnlModel.Controls.Add(_rbFast);
            pnlModel.Controls.Add(_rbGpu);
            pnlModel.Controls.Add(_rbGoogle);
            Controls.Add(pnlModel);

            // Carpeta de instalacion
            var lblDir = new Label
            {
                Text = "2. CARPETA DE INSTALACIÓN (no requiere permisos de Administrador)",
                Font = new Font("Segoe UI", 8.5f, FontStyle.Bold),
                ForeColor = FgMuted,
                Location = new Point(pad, 238),
                AutoSize = true
            };
            Controls.Add(lblDir);

            _txtDir = new TextBox
            {
                Text = new InstallOptions().InstallDir,
                BackColor = BgCard,
                ForeColor = FgMain,
                BorderStyle = BorderStyle.FixedSingle,
                Location = new Point(pad, 260),
                Size = new Size(444, 26)
            };
            Controls.Add(_txtDir);

            var btnBrowse = new Button
            {
                Text = "Cambiar...",
                BackColor = BgCard,
                ForeColor = FgMain,
                FlatStyle = FlatStyle.Flat,
                Location = new Point(472, 259),
                Size = new Size(88, 26)
            };
            btnBrowse.FlatAppearance.BorderColor = BorderCol;
            btnBrowse.Click += (s, e) =>
            {
                using (var fbd = new FolderBrowserDialog { SelectedPath = _txtDir.Text })
                {
                    if (fbd.ShowDialog() == DialogResult.OK && !string.IsNullOrWhiteSpace(fbd.SelectedPath))
                        _txtDir.Text = fbd.SelectedPath;
                }
            };
            Controls.Add(btnBrowse);

            // Opciones rapidas
            _chkVoices = new CheckBox
            {
                Text = "Descargar voces offline en español y reconocimiento de voz (recomendado)",
                Checked = true,
                ForeColor = FgMain,
                Location = new Point(pad, 298),
                AutoSize = true
            };
            _chkNodeJs = new CheckBox
            {
                Text = "Instalar Node.js LTS (opcional — necesario para MCPs como Canva, Figma, Notion)",
                Checked = false,
                ForeColor = FgMuted,
                Location = new Point(pad, 324),
                AutoSize = true
            };
            _chkShortcuts = new CheckBox
            {
                Text = "Crear acceso directo 'Asistente de IA Local' en el Escritorio y Menú Inicio",
                Checked = true,
                ForeColor = FgMain,
                Location = new Point(pad, 350),
                AutoSize = true
            };
            _chkLaunch = new CheckBox
            {
                Text = "Abrir el asistente automáticamente al terminar",
                Checked = true,
                ForeColor = FgMain,
                Location = new Point(pad, 376),
                AutoSize = true
            };
            Controls.Add(_chkVoices);
            Controls.Add(_chkNodeJs);
            Controls.Add(_chkShortcuts);
            Controls.Add(_chkLaunch);

            // Progreso y estado
            _lblStatus = new Label
            {
                Text = "Listo para instalar. Solo pulsa el botón azul y espera unos minutos.",
                ForeColor = FgMuted,
                Location = new Point(pad, 412),
                Size = new Size(540, 22)
            };
            Controls.Add(_lblStatus);

            _progress = new ProgressBar
            {
                Location = new Point(pad, 438),
                Size = new Size(540, 18),
                Minimum = 0,
                Maximum = 100,
                Style = ProgressBarStyle.Continuous
            };
            Controls.Add(_progress);

            // Botones inferiores
            _btnToggleLog = new Button
            {
                Text = "Ver detalles ▾",
                BackColor = BgCard,
                ForeColor = FgMuted,
                FlatStyle = FlatStyle.Flat,
                Location = new Point(pad, 478),
                Size = new Size(118, 38)
            };
            _btnToggleLog.FlatAppearance.BorderColor = BorderCol;
            _btnToggleLog.Click += (s, e) => ToggleLogPanel();
            Controls.Add(_btnToggleLog);

            _btnCancel = new Button
            {
                Text = "Salir",
                BackColor = BgCard,
                ForeColor = FgMain,
                FlatStyle = FlatStyle.Flat,
                Location = new Point(316, 478),
                Size = new Size(92, 38)
            };
            _btnCancel.FlatAppearance.BorderColor = BorderCol;
            _btnCancel.Click += (s, e) =>
            {
                if (_installing && _cts != null)
                {
                    _cts.Cancel();
                    _lblStatus.Text = "Cancelando instalación...";
                }
                else
                {
                    Close();
                }
            };
            Controls.Add(_btnCancel);

            _btnInstall = new Button
            {
                Text = "Instalar en 1 Clic",
                Font = new Font("Segoe UI", 10f, FontStyle.Bold),
                BackColor = Accent,
                ForeColor = Color.FromArgb(7, 11, 18),
                FlatStyle = FlatStyle.Flat,
                Location = new Point(416, 478),
                Size = new Size(144, 38)
            };
            _btnInstall.FlatAppearance.BorderSize = 0;
            _btnInstall.Click += async (s, e) => await StartInstallAsync();
            Controls.Add(_btnInstall);

            // Consola de detalles (oculta por defecto para no asustar a usuarios novatos)
            _txtLog = new TextBox
            {
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                BackColor = Color.FromArgb(7, 10, 16),
                ForeColor = Color.FromArgb(186, 230, 253),
                BorderStyle = BorderStyle.FixedSingle,
                Font = new Font("Consolas", 8.5f),
                Location = new Point(pad, 532),
                Size = new Size(540, 155),
                Visible = false
            };
            Controls.Add(_txtLog);
        }

        private void ToggleLogPanel()
        {
            bool show = !_txtLog.Visible;
            _txtLog.Visible = show;
            ClientSize = new Size(580, show ? 703 : 542);
            _btnToggleLog.Text = show ? "Ocultar detalles ▴" : "Ver detalles ▾";
        }

        private void AppendLog(string line)
        {
            if (IsDisposed) return;
            if (InvokeRequired)
            {
                try { BeginInvoke(new Action<string>(AppendLog), line); } catch { }
                return;
            }
            _txtLog.AppendText(line + Environment.NewLine);
        }

        private void SetProgress(int pct, string msg)
        {
            if (IsDisposed) return;
            if (InvokeRequired)
            {
                try { BeginInvoke(new Action<int, string>(SetProgress), pct, msg); } catch { }
                return;
            }
            _progress.Value = Math.Max(0, Math.Min(100, pct));
            _lblStatus.Text = msg;
        }

        private async Task StartInstallAsync()
        {
            if (_installing) return;
            _installing = true;
            _cts = new CancellationTokenSource();
            SetControlsEnabled(false);
            _btnCancel.Text = "Cancelar";
            _lblStatus.ForeColor = FgMain;

            var opts = new InstallOptions
            {
                InstallDir = _txtDir.Text.Trim(),
                DownloadVoices = _chkVoices.Checked,
                InstallNodeJs = _chkNodeJs.Checked,
                CreateShortcuts = _chkShortcuts.Checked,
                LaunchWhenDone = _chkLaunch.Checked
            };
            if (_rbGpu.Checked) { opts.ModelTag = "gemma4:e4b"; opts.ProfileKey = "gpu_nvidia"; }
            else if (_rbGoogle.Checked) { opts.ModelTag = "gemma4:e2b"; opts.ProfileKey = "laptop_google"; }
            else { opts.ModelTag = "qwen3:1.7b"; opts.ProfileKey = "laptop_fast"; }

            try
            {
                await InstallerEngine.RunInstallAsync(opts, SetProgress, AppendLog, _cts.Token);
                _lblStatus.ForeColor = Color.FromArgb(74, 222, 128);
                MessageBox.Show(
                    "¡Instalación completada con éxito!\n\nYa tienes el acceso directo 'Asistente de IA Local' en tu Escritorio.",
                    "Asistente de IA Local",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information
                );
                Close();
            }
            catch (OperationCanceledException)
            {
                SetProgress(0, "Instalación cancelada por el usuario.");
                _lblStatus.ForeColor = Color.FromArgb(251, 191, 36);
            }
            catch (Exception ex)
            {
                AppendLog("ERROR: " + ex);
                SetProgress(_progress.Value, "Ocurrió un problema: " + ex.Message);
                _lblStatus.ForeColor = Color.FromArgb(248, 113, 113);
                if (!_txtLog.Visible) ToggleLogPanel();
                MessageBox.Show(
                    "No se pudo completar la instalación:\n\n" + ex.Message + "\n\nRevisa el panel 'Detalles' abajo para más información.",
                    "Error de instalación",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
            finally
            {
                _installing = false;
                SetControlsEnabled(true);
                _btnCancel.Text = "Salir";
                if (_cts != null) { _cts.Dispose(); _cts = null; }
            }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (_installing)
            {
                var res = MessageBox.Show(
                    "La instalación todavía está en curso. ¿Seguro que deseas cancelarla y salir?",
                    "Asistente de IA Local",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning
                );
                if (res != DialogResult.Yes)
                {
                    e.Cancel = true;
                    return;
                }
                if (_cts != null) { _cts.Cancel(); }
            }
            base.OnFormClosing(e);
        }

        private void SetControlsEnabled(bool enabled)
        {
            _rbFast.Enabled = enabled;
            _rbGpu.Enabled = enabled;
            _rbGoogle.Enabled = enabled;
            _txtDir.Enabled = enabled;
            _chkVoices.Enabled = enabled;
            _chkNodeJs.Enabled = enabled;
            _chkShortcuts.Enabled = enabled;
            _chkLaunch.Enabled = enabled;
            _btnInstall.Enabled = enabled;
        }
    }
}
