// 梦幻西游实用工具箱 · 桌面宿主（WebView2）
// 编译：build\make_exe.py（csc /target:winexe /platform:x64）
// 说明：页面与 HTML 版逐字节一致；本文件只负责开窗、提供 https 源、解包内嵌资源。
//
// 重要：入口 Boot.Main 里**不能出现任何 WebView2 类型**。
// 因为 JIT 编译 Main 时会解析它引用的类型，那时内嵌 DLL 的 AssemblyResolve 钩子还没装上，
// 会直接以 0xe0434352 崩掉。所以真正启动放在 AppRunner.Run()，通过 NoInlining 隔开。

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace MzToolbox
{
    internal static class Boot
    {
        internal const string AppTitle = "小建哥的工具箱";
        internal const string HostName = "mztool.local";
        internal const int WmShowWindow = 0x8001;   // 第二个实例叫回已缩到托盘的窗口
        internal static string RootDir;
        internal static string BinDir;
        internal static string DataDir;

        private static Mutex appMutex;

        [STAThread]
        [MethodImpl(MethodImplOptions.NoInlining)]
        private static int Main(string[] args)
        {
            EnableDpi();

            // 数据目录：默认 <exe 同级>\data（绿色便携，不写 C 盘）；MZ_HOME 可覆盖。
            // 若 exe 所在目录不可写（Program Files、只读介质、沙箱），按顺序退到 %TEMP%\MzToolbox、
            // 最后才用 %LOCALAPPDATA%\MzToolbox —— 每一档都实测能建目录才采用。
            string home = Environment.GetEnvironmentVariable("MZ_HOME");
            List<string> candidates = new List<string>();
            if (!string.IsNullOrEmpty(home)) candidates.Add(home);
            string exeDir = ExeDir();
            if (!string.IsNullOrEmpty(exeDir)) candidates.Add(Path.Combine(exeDir, "MzToolbox"));
            try { candidates.Add(Path.Combine(Path.GetTempPath(), "MzToolbox")); } catch { }
            try
            {
                candidates.Add(Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MzToolbox"));
            }
            catch { }

            Exception lastError = null;
            foreach (string candidate in candidates)
            {
                if (string.IsNullOrEmpty(candidate)) continue;
                string bin = Path.Combine(candidate, "bin");
                string data = Path.Combine(candidate, "data");
                try
                {
                    Directory.CreateDirectory(bin);
                    Directory.CreateDirectory(data);
                    RootDir = candidate;
                    BinDir = bin;
                    DataDir = data;
                    lastError = null;
                    break;
                }
                catch (Exception ex)
                {
                    lastError = ex;
                }
            }

            if (RootDir != null && (Environment.GetEnvironmentVariable("MZ_STARTUP_LOG") == "1" ||
                Array.IndexOf(args, "--startup-log") >= 0))
            {
                StartupLogPath = Path.Combine(RootDir, "startup.log");
                try { File.WriteAllText(StartupLogPath, "", Encoding.UTF8); } catch { StartupLogPath = null; }
            }
            Mark("boot: data dir");

            if (RootDir == null)
            {
                CrashLog(lastError);
                try
                {
                    MessageBox.Show("无法创建数据目录，以下位置都不可写：\n" + string.Join("\n", candidates) +
                        "\n\n" + (lastError == null ? "" : lastError.Message),
                        AppTitle, MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
                catch { }
                return 3;
            }

            // 1) 装内嵌程序集钩子 + 解出原生装载器（必须在任何 WebView2 类型被 JIT 之前）
            AppDomain.CurrentDomain.AssemblyResolve += ResolveManagedDll;
            TryExtract("WebView2Loader.dll", Path.Combine(BinDir, "WebView2Loader.dll"));
            Mark("boot: loader extracted");
            SetDllDirectory(BinDir);

            try
            {
                return AppRunner.Run(args, ref appMutex);
            }
            catch (Exception ex)
            {
                CrashLog(ex);
                return 4;
            }
        }

        private static void EnableDpi()
        {
            try { SetProcessDpiAwarenessContext(new IntPtr(-4)); return; } catch { }
            try { SetProcessDPIAware(); } catch { }
        }

        // exe 所在目录（便携数据目录的基准）。注意不能引用 WebView2 类型。
        internal static string ExeDir()
        {
            try
            {
                string path = Application.ExecutablePath;
                if (!string.IsNullOrEmpty(path)) return Path.GetDirectoryName(path);
            }
            catch { }
            try
            {
                Assembly asm = Assembly.GetExecutingAssembly();
                if (!string.IsNullOrEmpty(asm.Location)) return Path.GetDirectoryName(asm.Location);
            }
            catch { }
            return null;
        }

        private delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
        [DllImport("user32.dll")]
        private static extern bool EnumWindows(EnumWindowsProc proc, IntPtr lParam);
        [DllImport("user32.dll")]
        private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int GetClassName(IntPtr hWnd, StringBuilder buffer, int size);

        // 缩到托盘的窗口是隐藏状态，Process.MainWindowHandle 会是 0，这里按进程枚举顶层窗口。
        // WinForms 还会有几个同类的隐藏辅助窗口，所以全部返回，让消息发到每一个。
        private static List<IntPtr> FindAppWindows(int pid)
        {
            List<IntPtr> found = new List<IntPtr>();
            try
            {
                EnumWindows(delegate (IntPtr h, IntPtr l)
                {
                    uint owner;
                    GetWindowThreadProcessId(h, out owner);
                    if (owner != (uint)pid) return true;
                    StringBuilder cls = new StringBuilder(256);
                    GetClassName(h, cls, cls.Capacity);
                    if (cls.ToString().StartsWith("WindowsForms10.Window", StringComparison.Ordinal))
                        found.Add(h);
                    return true;
                }, IntPtr.Zero);
            }
            catch { }
            return found;
        }

        internal static void ActivateExisting()
        {
            try
            {
                Process cur = Process.GetCurrentProcess();
                foreach (Process p in Process.GetProcessesByName(cur.ProcessName))
                {
                    if (p.Id == cur.Id) continue;
                    // 窗口可能正缩在托盘里（Hide 之后 ShowWindow 叫不回来），让它自己恢复并重建页面
                    foreach (IntPtr h in FindAppWindows(p.Id))
                        PostMessage(h, WmShowWindow, IntPtr.Zero, IntPtr.Zero);
                }
            }
            catch { }
        }

        private static Assembly ResolveManagedDll(object sender, ResolveEventArgs e)
        {
            string simple = new AssemblyName(e.Name).Name;
            if (simple == "Microsoft.Web.WebView2.Core") return LoadEmbeddedAssembly("WebView2Core.dll");
            if (simple == "Microsoft.Web.WebView2.WinForms") return LoadEmbeddedAssembly("WebView2WinForms.dll");
            return null;
        }

        private static Assembly LoadEmbeddedAssembly(string res)
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(res))
            {
                if (s == null) return null;
                byte[] buf = new byte[s.Length];
                int off = 0;
                while (off < buf.Length) off += s.Read(buf, off, buf.Length - off);
                return Assembly.Load(buf);
            }
        }

        private static void TryExtract(string res, string dest)
        {
            try
            {
                using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(res))
                {
                    if (s == null) throw new InvalidOperationException("缺少内嵌资源: " + res);
                    byte[] buf = new byte[s.Length];
                    int off = 0;
                    while (off < buf.Length) off += s.Read(buf, off, buf.Length - off);
                    if (File.Exists(dest) && SameBytes(dest, buf)) return;
                    if (File.Exists(dest)) File.SetAttributes(dest, FileAttributes.Normal);
                    File.WriteAllBytes(dest, buf);
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        // 内置 OCR：页面从 https://mztool.local/ocr/<file> 取引擎/模型，
        // 这里从 exe 嵌入资源直接回字节，全程不落盘、不联网。
        // 资源名与 make_exe.py 的 OCR_RESOURCES 对应。
        internal static byte[] ReadOcrResource(string file)
        {
            string res;
            switch (file)
            {
                case "tesseract.min.js":                res = "ocr_tesseract.js"; break;
                case "worker.min.js":                   res = "ocr_worker.js"; break;
                case "tesseract-core-simd-lstm.wasm.js": res = "ocr_core.wasm.js"; break;
                case "chi_sim.traineddata.gz":          res = "ocr_chi_sim.gz"; break;
                default:
                    // r209：全量版 RapidOCR 已整体剔除，只认上面 4 个 tesseract 资源
                    return null;
            }
            try
            {
                using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(res))
                {
                    if (s == null) return null;
                    byte[] buf = new byte[s.Length];
                    int off = 0;
                    while (off < buf.Length) off += s.Read(buf, off, buf.Length - off);
                    return buf;
                }
            }
            catch { return null; }
        }

        private static bool SameBytes(string path, byte[] buf)
        {
            try
            {
                FileInfo fi = new FileInfo(path);
                if (fi.Length != buf.Length) return false;
                byte[] old = File.ReadAllBytes(path);
                for (int i = 0; i < buf.Length; i++) if (old[i] != buf[i]) return false;
                return true;
            }
            catch { return false; }
        }

        internal static readonly Stopwatch Clock = Stopwatch.StartNew();
        internal static string StartupLogPath;

        // 启动耗时打点：只在 MZ_STARTUP_LOG=1 时写，默认不产生文件
        internal static void Mark(string stage)
        {
            if (StartupLogPath == null) return;
            try
            {
                long sinceProcess = -1;
                try { sinceProcess = (long)(DateTime.Now - Process.GetCurrentProcess().StartTime).TotalMilliseconds; } catch { }
                string line = string.Format("{0:HH:mm:ss.fff}\t{1,6}\t{2,6}\t{3}",
                    DateTime.Now, (long)Clock.Elapsed.TotalMilliseconds, sinceProcess, stage);
                File.AppendAllText(StartupLogPath, line + Environment.NewLine, Encoding.UTF8);
            }
            catch { }
        }

        private static byte[] cachedPage;

        // 页面从内存喂给 WebView2，不落盘。
        // 顺序：MZ_HTML 环境变量 > exe 同级的 index.html（热更）> 内嵌资源（单文件发布）。
        internal static byte[] PageBytes()
        {
            if (cachedPage != null) return cachedPage;

            try
            {
                string overridePath = Environment.GetEnvironmentVariable("MZ_HTML");
                if (!string.IsNullOrEmpty(overridePath) && File.Exists(overridePath))
                {
                    cachedPage = File.ReadAllBytes(overridePath);
                    return cachedPage;
                }
            }
            catch { }

            try
            {
                string dir = ExeDir();
                if (!string.IsNullOrEmpty(dir))
                {
                    string externalHtml = Path.Combine(dir, "index.html");
                    if (File.Exists(externalHtml))
                    {
                        cachedPage = File.ReadAllBytes(externalHtml);
                        return cachedPage;
                    }
                }
            }
            catch { }

            try
            {
                using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("index.html"))
                {
                    if (s != null)
                    {
                        byte[] buf = new byte[s.Length];
                        int off = 0;
                        while (off < buf.Length) off += s.Read(buf, off, buf.Length - off);
                        cachedPage = buf;
                        return cachedPage;
                    }
                }
            }
            catch { }
            return null;
        }

        internal static void CrashLog(Exception ex)
        {
            try
            {
                string dir = RootDir ?? Path.GetTempPath();
                StringBuilder sb = new StringBuilder();
                sb.AppendLine(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss"));
                try { sb.AppendLine(ex.GetType().FullName); } catch { }
                try { sb.AppendLine(ex.Message); } catch { }
                try { sb.AppendLine(ex.StackTrace); } catch { }
                File.AppendAllText(Path.Combine(dir, "crash.log"), sb.ToString(), Encoding.UTF8);
            }
            catch { }
        }

        [DllImport("user32.dll")]
        private static extern bool SetProcessDpiAwarenessContext(IntPtr value);
        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        private static extern bool SetDllDirectory(string path);
        [DllImport("user32.dll")]
        private static extern bool SetForegroundWindow(IntPtr h);
        [DllImport("user32.dll")]
        private static extern bool ShowWindow(IntPtr h, int cmd);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern bool PostMessage(IntPtr h, int msg, IntPtr wParam, IntPtr lParam);
    }

    internal static class AppRunner
    {
        [MethodImpl(MethodImplOptions.NoInlining)]
        internal static int Run(string[] args, ref Mutex appMutex)
        {
            bool selftest = false;
            bool ocrcheck = false;
            bool rulecheck = false;
            string jsonOut = null;
            string shot = null;
            string shotTab = null;
            string shotScroll = null;
            int debugPort = 0;
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                if (a == "--selftest") { selftest = true; jsonOut = Next(args, ref i); }
                else if (a == "--ocrcheck") { selftest = true; ocrcheck = true; jsonOut = Next(args, ref i); }
                else if (a == "--rulecheck") { selftest = true; rulecheck = true; jsonOut = Next(args, ref i); }
                else if (a == "--shot") { shot = Next(args, ref i); }
                else if (a == "--tab") { shotTab = Next(args, ref i); }
                else if (a == "--scroll") { shotScroll = Next(args, ref i); }
                else if (a == "--debug-port") { int.TryParse(Next(args, ref i), out debugPort); }
            }

            if (!selftest)
            {
                bool isNew;
                appMutex = new Mutex(true, "MzToolbox_SingleInstance_v1", out isNew);
                if (!isNew)
                {
                    Thread.Sleep(600);
                    Boot.ActivateExisting();
                    return 0;
                }
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            MainForm frm = new MainForm(selftest, ocrcheck, rulecheck, jsonOut, shot, debugPort, shotTab, shotScroll);
            Application.Run(frm);
            return frm.ExitCode;
        }

        private static string Next(string[] args, ref int i)
        {
            if (i + 1 < args.Length) { i++; return args[i]; }
            return null;
        }
    }

    internal sealed class MainForm : Form
    {
        private const string SelftestJs = @"
(function(){
  if (!window.chrome || !chrome.webview) return;
  window.__errs = [];
  addEventListener('error', function(e){
    try { window.__errs.push(String(e.message) + ' @' + (e.filename||'') + ':' + (e.lineno||0)); } catch(_){}
  });
  addEventListener('unhandledrejection', function(e){
    try { window.__errs.push('rejection: ' + String((e.reason && e.reason.message) || e.reason)); } catch(_){}
  });
  function run(){
    try {
      var btns = [].slice.call(document.querySelectorAll('#tabs button'));
      var rows = [];
      var winHeights = [];
      for (var i = 0; i < btns.length; i++) {
        btns[i].click();
        var on = document.querySelector('section.on');
        try {
          var winEl = document.querySelector('.win');
          if (winEl) winHeights.push(Math.round(winEl.getBoundingClientRect().height));
        } catch (_) {}
        var txt = on ? (on.innerText || '').replace(/\s+/g, '') : '';
        rows.push(btns[i].getAttribute('data-t') + ':' + (on ? on.id : 'null') + ':' + txt.length + ':' +
          (on && on.querySelector('iframe') ? '1' : '0'));
      }
      if (btns.length) btns[0].click();

      /* r90：模拟加点已从 data: iframe 内联进页面，这里做一次交互回归：
         页签能切、保存写进 localStorage、清空能删掉。 */
      try {
        var jd = document.getElementById('jiadian');
        if (!jd) window.__errs.push('jiadian 容器不存在');
        else {
          var jt = jd.querySelectorAll('.tab');
          if (jt.length !== 2) window.__errs.push('jiadian 页签数=' + jt.length);
          else {
            jt[1].click();
            var cmp = (jd.querySelector('.layout') || {}).className || '';
            jt[0].click();
            if (cmp.indexOf('cmp') < 0) window.__errs.push('jiadian 对比页签没切换');
          }
          var qsInput = jd.querySelector('#qs');
          if (!qsInput) window.__errs.push('jiadian 缺 #qs 输入框');
          else {
            qsInput.value = '42';
            jd.querySelector('#mz-save').click();
            var savedRaw = localStorage.getItem('mz.common.v1') || '';
            if (savedRaw.indexOf(""42"") < 0) window.__errs.push('jiadian 保存没写进 localStorage');
            jd.querySelector('#mz-clear').click();
            if (localStorage.getItem('mz.common.v1') !== null) window.__errs.push('jiadian 清空没删掉 localStorage');
          }
        }
      } catch (e) { window.__errs.push('jiadian 自检异常: ' + e.message); }

      /* r91：切页签时外壳高度必须不变，否则就是又回到「窗口伸缩」 */
      if (winHeights.length > 1) {
        var hmin = Math.min.apply(null, winHeights), hmax = Math.max.apply(null, winHeights);
        if (hmax - hmin > 1) window.__errs.push('切页签时外壳高度在变: ' + hmin + '~' + hmax);
      }

      var lsOk = false;
      try { localStorage.setItem('__st', '1'); lsOk = localStorage.getItem('__st') === '1'; localStorage.removeItem('__st'); } catch(e) {}
      var ifr = document.querySelector('#jiadian .layout') || document.querySelector('#jiadian #mz-save');
      var tabs = btns.map(function(b){ return b.getAttribute('data-t'); }).join(',');
      var secs = [].slice.call(document.querySelectorAll('section')).map(function(s){ return s.id; }).join(',');
      var payload = ['ST',
        location.origin,
        ((document.querySelector('.ver') || {}).textContent || ''),
        tabs, secs,
        lsOk ? '1' : '0',
        typeof ((navigator.mediaDevices || {}).getDisplayMedia),
        ifr ? '1' : '0',
        (window.__errs || []).join(' ;; '),
        rows.join(' ;; '),
        String(document.querySelectorAll('.pc').length),
        String(document.querySelectorAll('.cg').length)
      ].join('|');
      chrome.webview.postMessage(payload);
    } catch (err) {
      try { chrome.webview.postMessage('ST|ERR||' + String(err)); } catch(_){}
    }
  }
  if (document.readyState === 'complete') setTimeout(run, 900);
  else addEventListener('load', function(){ setTimeout(run, 900); });
})();
";

        // r179 规则自检：只在独立 MZ_HOME 里放一条过期在售，等宿主 60 秒定时补算回报。
        private const string RuleCheckJs = @"
(function(){
  try{
    if(!localStorage.getItem('mz3:cbg')){
      localStorage.setItem('mz3:cbg', JSON.stringify({v:3, at:Date.now(), data:{
        listings:[{id:'cbg_rulecheck', kind:'coin', name:'规则自检币', listedAt:'2020-01-01',
          listedDays:14, status:'listed', listPrice:100, cost:0, accountId:'rulecheck'}],
        seq:2, rules:{}}
      }));
    }
  }catch(e){}
})();
";

        // r177 内置 OCR 自检：在真实 WebView2 里验证 /ocr/* 拦截 + tesseract worker 能离线跑起来。
        // 全部走同源 /ocr/，外部 CDN 一个都不碰；结果走 OC| 前缀回传。
        private const string OcrCheckJs = @"
(function(){
  if (!window.chrome || !chrome.webview) return;
  function send(o){ try { chrome.webview.postMessage('OC|' + JSON.stringify(o)); } catch(_){} }
  async function run(){
    var out = { ok:true, origin:location.origin, assets:{}, worker:'', recognize:'', error:'' };
    try {
      // 只校验状态与字节数，不解码二进制（wasm/onnx 用 TextDecoder 会极慢）
      var files = [
        ['tesseract.min.js', 20000],
        ['worker.min.js', 50000],
        ['tesseract-core-simd-lstm.wasm.js', 1000000],
        ['chi_sim.traineddata.gz', 1000000]
      ];
      for (var i=0;i<files.length;i++){
        var name=files[i][0], min=files[i][1];
        try {
          var r = await fetch('https://' + location.host + '/ocr/' + name, {cache:'no-store'});
          var b = await r.arrayBuffer();
          out.assets[name] = { status:r.status, size:b.byteLength, ok:(r.status===200 && b.byteLength>=min) };
          if (!out.assets[name].ok) out.ok=false;
        } catch(e){ out.assets[name]={ok:false,error:String(e)}; out.ok=false; }
      }
      // 等页面脚本把 getOcrWorker 挂到 window（document-created 注入可能早于页面脚本）
      for (var k=0; k<60 && typeof window.getOcrWorker !== 'function'; k++) await new Promise(function(r){setTimeout(r,500);});
      if (typeof window.getOcrWorker !== 'function') throw new Error('getOcrWorker 未就绪');
      try {
        var w = await window.getOcrWorker();
        out.worker = w ? 'tesseract' : 'null';
        if (!w) out.ok=false;
        else {
          var cv=document.createElement('canvas'); cv.width=320; cv.height=80;
          var g=cv.getContext('2d'); g.fillStyle='#fff'; g.fillRect(0,0,320,80);
          g.fillStyle='#000'; g.font='28px sans-serif'; g.fillText('1234567890',10,50);
          var rr = await w.recognize(cv.toDataURL('image/png'));
          out.recognize = ((rr && rr.data && rr.data.text)||'').trim();
          if (!rr || !rr.data) out.ok=false;
        }
      } catch(e){ out.error='worker: '+String(e && e.message || e); out.ok=false; }
    } catch(e){ out.error=String(e && e.message || e); out.ok=false; }
    send(out);
  }
  if (document.readyState === 'complete') setTimeout(run, 600);
  else addEventListener('load', function(){ setTimeout(run, 600); });
})();
";

        private WebView2 web;
        private Label splash;
        private NotifyIcon tray;
        private bool webBuilt;
        private bool exiting;
        private readonly bool selftest;
        private readonly bool ocrcheck;
        private readonly bool rulecheck;
        private int ruleAcks;
        private int ruleLogs;
        private readonly string jsonPath;
        private readonly string shotPath;
        private readonly string shotTab;
        private readonly string shotScroll;
        private readonly int debugPort;
        private readonly TaskCompletionSource<string> result = new TaskCompletionSource<string>();
        private bool handled;

        public int ExitCode { get; set; }

        public MainForm(bool selftest, bool ocrcheck, bool rulecheck, string jsonPath, string shotPath, int debugPort, string shotTab, string shotScroll)
        {
            this.selftest = selftest;
            this.ocrcheck = ocrcheck;
            this.rulecheck = rulecheck;
            this.jsonPath = jsonPath;
            this.shotPath = shotPath;
            this.shotTab = shotTab;
            this.shotScroll = shotScroll;
            this.debugPort = debugPort;

            Text = Boot.AppTitle;
            if (selftest)
            {
                // 自检跑在后台：移出屏幕、透明、不进任务栏、不抢焦点。
                // WebView2 仍拿到真实句柄，NavigationCompleted / CapturePreview 都照常工作。
                StartPosition = FormStartPosition.Manual;
                Location = new Point(-32000, -32000);
                ShowInTaskbar = false;
                Opacity = 0;
            }
            else
            {
                StartPosition = FormStartPosition.CenterScreen;
            }
            AutoScaleMode = AutoScaleMode.Dpi;
            BackColor = Color.White;
            Icon = LoadAppIcon();
            DoubleBuffered = true;

            Rectangle wa = Screen.PrimaryScreen.WorkingArea;
            // r199：窗口加宽，配合页面 .wrap 1800px，让体活统计 16 列表不再靠左右滚动
            ClientSize = new Size(Math.Min(1900, (int)(wa.Width * 0.96)), Math.Min(900, (int)(wa.Height * 0.94)));
            MinimumSize = new Size(980, 620);

            Boot.Mark("form: ctor start");
            if (!selftest) ShowSplash();   // 自检无需启动画面
            if (!selftest) SetupTray();

            Load += OnLoadedForm;
            FormClosing += OnClosing;
            Shown += OnShownForm;
            Resize += OnResizeForm;
            Boot.Mark("form: ctor done");
        }

        private static Icon LoadAppIcon()
        {
            try
            {
                using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("app.ico"))
                {
                    if (s != null) return new Icon(s);
                }
            }
            catch { }
            return null;
        }

        private async void OnLoadedForm(object sender, EventArgs e)
        {
            await AttachWebViewAsync();
        }

        private async Task AttachWebViewAsync()
        {
            try
            {
                web = new WebView2();
                web.Dock = DockStyle.Fill;
                Controls.Add(web);
                if (splash != null) splash.BringToFront();

                // 页面全在本地（内存 + https://mztool.local 拦截），不需要 SmartScreen 信誉查询；
                // 开着它首次导航会去查网络，实测会多等 ~2 秒。
                string extra = "--disable-features=msSmartScreenProtection,msWebOOUI,msPdfOOUI " +
                    (debugPort > 0 ? "--remote-debugging-port=" + debugPort + " " : "") +
                    (Environment.GetEnvironmentVariable("MZ_BROWSER_ARGS") ?? "");
                CoreWebView2EnvironmentOptions opts = new CoreWebView2EnvironmentOptions(extra);
                Boot.Mark("webview: env create begin");
                CoreWebView2Environment env = await CoreWebView2Environment.CreateAsync(null, Boot.DataDir, opts);
                Boot.Mark("webview: env created");
                await web.EnsureCoreWebView2Async(env);
                Boot.Mark("webview: controller ready");

                CoreWebView2 core = web.CoreWebView2;
                core.Settings.IsStatusBarEnabled = false;
                core.Settings.AreDefaultContextMenusEnabled = true;
                core.Settings.AreDevToolsEnabled = true;
                core.Settings.AreBrowserAcceleratorKeysEnabled = true;
                core.Settings.IsSwipeNavigationEnabled = false;
                core.Settings.IsPinchZoomEnabled = false;
                core.Settings.IsGeneralAutofillEnabled = false;
                core.Settings.IsPasswordAutosaveEnabled = false;

                // 页面直接从内存提供，不再从磁盘目录映射（省掉 www\index.html 的落地和「读到旧页面」的坑）
                string origin = "https://" + Boot.HostName;
                core.AddWebResourceRequestedFilter(origin + "/*", CoreWebView2WebResourceContext.All);
                core.WebResourceRequested += delegate (object handlerSender, CoreWebView2WebResourceRequestedEventArgs args)
                {
                    try
                    {
                        string path = args.Request.Uri;
                        if (path.StartsWith(origin, StringComparison.OrdinalIgnoreCase)) path = path.Substring(origin.Length);
                        int question = path.IndexOf('?');
                        if (question >= 0) path = path.Substring(0, question);

                        if (path.Length == 0 || path == "/" || path == "/index.html")
                        {
                            byte[] page = Boot.PageBytes();
                            if (page != null)
                            {
                                // 主文档带 COOP/COEP 头：历史上给 threaded wasm 用（RapidOCR 已剔除），
                                // 现在不依赖 SharedArrayBuffer，但保留头对页面无副作用，别顺手删。
                                string htmlHeaders = "Content-Type: text/html; charset=utf-8\r\n" +
                                    "Cross-Origin-Opener-Policy: same-origin\r\n" +
                                    "Cross-Origin-Embedder-Policy: unsafe-none";
                                args.Response = env.CreateWebResourceResponse(
                                    new MemoryStream(page, false), 200, "OK", htmlHeaders);
                                return;
                            }
                        }
                        if (path == "/board.json")
                        {
                            // 页面启动时拉这个地址做自动同步；每次现读，agent 改完 JSON 下次开 app 就生效
                            try
                            {
                                string dir = Boot.ExeDir();
                                if (string.IsNullOrEmpty(dir)) dir = Boot.RootDir;
                                string board = Path.Combine(dir, "任务板.json");
                                if (File.Exists(board))
                                {
                                    byte[] b = File.ReadAllBytes(board);
                                    args.Response = env.CreateWebResourceResponse(
                                        new MemoryStream(b, false), 200, "OK", "application/json; charset=utf-8");
                                    return;
                                }
                            }
                            catch { }
                        }
                        // 内置 OCR 资源：tesseract 引擎/worker/core/简体中文训练数据全从 exe 嵌入资源回。
                        // 不设 Content-Encoding: gzip —— tesseract 传了 gzip:true 自己解压，
                        // 若 Chromium 再解一层会导致二次解压失败。
                        if (path.StartsWith("/ocr/", StringComparison.OrdinalIgnoreCase))
                        {
                            string file = path.Substring("/ocr/".Length);
                            byte[] ocr = Boot.ReadOcrResource(file);
                            if (ocr != null)
                            {
                                string ct = "application/octet-stream";
                                if (file.EndsWith(".wasm", StringComparison.OrdinalIgnoreCase))
                                    ct = "application/wasm";
                                else if (file.EndsWith(".js", StringComparison.OrdinalIgnoreCase))
                                    ct = "text/javascript; charset=utf-8";
                                else if (file.EndsWith(".txt", StringComparison.OrdinalIgnoreCase))
                                    ct = "text/plain; charset=utf-8";
                                string ocrHeaders = "Content-Type: " + ct + "\r\n" +
                                    "Cross-Origin-Resource-Policy: cross-origin";
                                args.Response = env.CreateWebResourceResponse(
                                    new MemoryStream(ocr, false), 200, "OK", ocrHeaders);
                                return;
                            }
                        }
                        args.Response = env.CreateWebResourceResponse(
                            new MemoryStream(new byte[0], false), 404, "Not Found", "Content-Type: text/plain");
                    }
                    catch { }
                };
                core.PermissionRequested += OnPermissionRequested;
                core.NewWindowRequested += OnNewWindow;
                core.WebMessageReceived += OnWebMessage;
                core.NavigationCompleted += OnNavigationCompleted;

                if (selftest) await core.AddScriptToExecuteOnDocumentCreatedAsync(
                    ocrcheck ? OcrCheckJs : (rulecheck ? RuleCheckJs : SelftestJs));

                core.Navigate("https://" + Boot.HostName + "/index.html");
                Boot.Mark("webview: navigate called");
                webBuilt = true;
                if (!ocrcheck) StartRuleTimer();   // r179：开着不切页也每 60 秒补算一次
            }
            catch (Exception ex)
            {
                FailStartup(ex);
            }
        }

        private void FailStartup(Exception ex)
        {
            ExitCode = 2;
            Boot.CrashLog(ex);
            if (selftest && jsonPath != null)
            {
                WriteFile(jsonPath, "{\"ok\":false,\"error\":" + Quote(ex.GetType().Name + ": " + ex.Message) + "}\n");
                Close();
                return;
            }
            MessageBox.Show(this,
                "界面引擎（Microsoft Edge WebView2）启动失败。\n\n" + ex.Message +
                "\n\n可安装「Microsoft Edge WebView2 Runtime」后重试。",
                Boot.AppTitle, MessageBoxButtons.OK, MessageBoxIcon.Error);
            Close();
        }

        private void OnPermissionRequested(object sender, CoreWebView2PermissionRequestedEventArgs e)
        {
            try
            {
                if (e.PermissionKind == CoreWebView2PermissionKind.ClipboardRead)
                {
                    e.State = CoreWebView2PermissionState.Allow;
                    e.SavesInProfile = true;
                }
            }
            catch { }
        }

        private void OnNewWindow(object sender, CoreWebView2NewWindowRequestedEventArgs e)
        {
            e.Handled = true;
            try { Process.Start(e.Uri); } catch { }
        }

        private void OnWebMessage(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            string msg = null;
            try { msg = e.TryGetWebMessageAsString(); } catch { }
            if (msg == null) return;
            /* 前缀分派集中在这里；新增桥消息只改这一处 switch。 */
            string prefix = PrefixOf(msg);
            switch (prefix)
            {
                case "ST|":     result.TrySetResult(msg); break;
                case "OC|":     result.TrySetResult(msg); break;
                case "SD|":     HandleScheduledAction(msg); break;
                case "RM|":     HandleRuleMessage(msg); break;
                case "TB|save|":  SaveTaskBoard(msg.Substring(8), false); break;
                case "TBA|save|": SaveTaskBoard(msg.Substring(9), true); break;
                case "LG|save|":  SaveLedgerFile(msg.Substring(8)); break;
                case "SY|save|":  SaveSyncFile(msg.Substring(8)); break;
                case "SY|pull|":  PullSyncFile(msg.Substring(8)); break;
                case "SY|ping|":  PingPeer(msg.Substring(8)); break;
                default: break;
            }
        }

        /* 按已知前缀长度倒序匹配，避免 "TB|save|" 被 "TB|" 抢先命中。 */
        private static readonly string[] MsgPrefixes = {
            "TBA|save|", "TB|save|", "LG|save|", "SY|save|", "SY|pull|", "SY|ping|",
            "SD|", "RM|", "ST|", "OC|"
        };
        private static string PrefixOf(string msg)
        {
            for (int i = 0; i < MsgPrefixes.Length; i++)
                if (msg.StartsWith(MsgPrefixes[i], StringComparison.Ordinal)) return MsgPrefixes[i];
            return "";
        }

        // 页面「定时关机」发来的动作：SD|<pc|game|cancel|monitor>|<force 0/1>
        private void HandleScheduledAction(string msg)
        {
            string[] f = msg.Split('|');
            string action = f.Length > 1 ? f[1] : "";
            bool force = f.Length > 2 && f[2] == "1";
            Boot.Mark("schedule: " + action + " force=" + force);

            switch (action)
            {
                case "schedule":
                    {
                        // SD|schedule|<action>|<force>|<unix_ms>
                        string what = f.Length > 2 ? f[2] : "pc";
                        bool frc = f.Length > 3 && f[3] == "1";
                        long when;
                        long.TryParse(f.Length > 4 ? f[4] : "0", out when);
                        StartSchedule(when, what, frc);
                        long mins = Math.Max(0, (when - DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()) / 60000);
                        string label = what == "pc" ? "关机" : "关闭游戏";
                        NotifyTray("已排定：约 " + mins + " 分钟后" + label +
                            (frc ? "（强制）" : "") + "；可在梦幻时钟页点「停止」取消");
                        NotifyPage("SDOK|已排定：约 " + mins + " 分钟后" + label);
                        break;
                    }
                case "abort":
                    AbortSchedule(true);
                    NotifyTray("定时已停止");
                    break;
                case "status":
                    if (scheduleDeadline > 0)
                        NotifyPage("SDREMAIN|" + (scheduleDeadline - DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()) + "|" + scheduleAction);
                    else
                        NotifyPage("SDOK|未启动");
                    break;
                case "pc":
                    RunShutdown(true, force);
                    NotifyPage("SDOK|关机命令已发出（10 秒后关机，这期间点「停止」可取消）");
                    break;
                case "cancel":
                    RunShutdown(false, false);
                    NotifyPage("SDOK|已取消待执行的关机");
                    break;
                case "game":
                    {
                        int closed = CloseGameProcesses();
                        NotifyPage(closed > 0 ? ("SDOK|已关闭游戏（" + closed + " 个进程）") : "SDOK|没找到在跑的游戏进程");
                        break;
                    }
                case "monitor":
                    TurnOffMonitor();
                    NotifyPage("SDOK|显示器已关闭");
                    break;
                default:
                    NotifyPage("SDERR|未知动作");
                    break;
            }
        }

        private System.Windows.Forms.Timer scheduleTimer;
        private long scheduleDeadline;
        private string scheduleAction = "pc";
        private bool scheduleForce;
        /* r215：结算提前 30 秒触发，真正动作时刻不变——给 mz3-sync.json 落盘留足缓冲。
           宁可少算这 30 秒时长，也不能让数据留在内存里随断电丢失。 */
        private const long SETTLE_LEAD_MS = 30000;
        private bool settleFired;        // 本轮排程是否已结算过，防重复
        private volatile bool scheduleAborted;  // 结算后到动作时刻之间被用户点「停止」
        /* r179 阶段四：规则补算定时器（60 秒），缩到托盘也继续走 */
        private System.Threading.Timer ruleTimer;

        // 计时放在宿主里：页面缩到托盘会被销毁，但这里的 Timer 照样走
        private void StartSchedule(long deadlineMs, string action, bool force)
        {
            scheduleDeadline = deadlineMs;
            scheduleAction = action;
            scheduleForce = force;
            settleFired = false;
            scheduleAborted = false;
            if (scheduleTimer == null)
            {
                scheduleTimer = new System.Windows.Forms.Timer();
                scheduleTimer.Interval = 500;
                scheduleTimer.Tick += ScheduleTick;
            }
            scheduleTimer.Start();
            Boot.Mark("schedule: armed " + action + " force=" + force + " in " + (deadlineMs - DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()) + "ms");
        }

        private void AbortSchedule(bool notify)
        {
            if (scheduleTimer != null) scheduleTimer.Stop();
            scheduleDeadline = 0;
            settleFired = false;
            scheduleAborted = true;             // 让已结算、等待关机窗口的排程不再动作
            RunShutdown(false, false);          // 顺手取消已经排进系统的那 10 秒关机
            Boot.Mark("schedule: aborted");
            if (notify) NotifyPage("SDOK|已停止");
        }

        private async void ScheduleTick(object sender, EventArgs e)
        {
            if (scheduleDeadline <= 0 || settleFired) return;
            long now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            /* r215：提前 30 秒结算落盘。真正动作时刻仍是 scheduleDeadline，
               把 30 秒补进关机延迟 / 关游戏等待，用户感知的关机时间不变。 */
            if (now < scheduleDeadline - SETTLE_LEAD_MS) return;

            settleFired = true;
            long waitMs = Math.Max(0, scheduleDeadline - DateTimeOffset.UtcNow.ToUnixTimeMilliseconds());
            string action = scheduleAction;
            bool force = scheduleForce;
            if (scheduleTimer != null) scheduleTimer.Stop();
            Boot.Mark("schedule: SETTLE " + action + " (lead 30s, wait " + waitMs + "ms)");

            NotifyTray("时间到：正在结算并落盘数据（" + Math.Round(waitMs / 1000.0, 0) + " 秒后" +
                       (action == "pc" ? "关机" : "关闭游戏") + "）");
            // 结算 + 强制落盘（页面侧 flushNow 不再等 2 秒 debounce），数据先落到 mz3-sync.json
            await SettleTimersBeforeShutdown();
            NotifyPage("SDOK|数据已结算落盘，" + Math.Round(waitMs / 1000.0, 0) + " 秒后" +
                       (action == "pc" ? "关机" : "关闭游戏") + "（这期间点「停止」可取消）");

            if (scheduleAborted) return;
            if (waitMs > 0) await Task.Delay((int)waitMs);
            if (scheduleAborted || scheduleDeadline <= 0) return;   // 等待窗口里被取消

            if (action == "pc")
            {
                RunShutdown(true, force);
                NotifyPage("SDOK|关机命令已发出（10 秒后关机）");
            }
            else
            {
                NotifyPage("SDOK|正在关闭游戏…");
                ThreadPool.QueueUserWorkItem(delegate
                {
                    int n = CloseGameProcesses();
                    PostUi(delegate { NotifyPage("SDOK|已关闭游戏（" + n + " 个进程）"); });
                });
            }
        }

        /* r213：定时关机 / 定时关游戏共用——到点先让页面结算正在跑的计时轮次。
           页面缩到托盘被挂起时 CoreWebView2 仍可执行脚本；失败不影响后续关机/关进程。 */
        private async Task SettleTimersBeforeShutdown()
        {
            try
            {
                if (web != null && web.CoreWebView2 != null)
                    await web.CoreWebView2.ExecuteScriptAsync(
                        "(function(){try{return window.MZTimerSettleOnShutdown?window.MZTimerSettleOnShutdown():'none'}catch(e){return 'err:'+e}})()");
            }
            catch { }
        }

        private void PostUi(Action action)
        {
            try { if (IsHandleCreated) BeginInvoke(action); } catch { }
        }

        // 任务板双写：除了页面里的 localStorage，再落一份 JSON 到 exe 目录，agent 可以直接读
        private void SaveTaskBoard(string json, bool quiet)
        {
            try
            {
                string dir = Boot.ExeDir();
                if (string.IsNullOrEmpty(dir)) dir = Boot.RootDir;
                string path = Path.Combine(dir, "任务板.json");
                File.WriteAllText(path, json, new UTF8Encoding(false));
                if (!quiet) NotifyPage("TBOK|已保存到 " + path);
            }
            catch (Exception ex)
            {
                NotifyPage("TBERR|保存失败：" + ex.Message);
            }
        }

        // 双机同步：本机快照写到 exe 旁的 mz3-sync.json（对方从共享文件夹读）
        private void SaveSyncFile(string json)
        {
            try
            {
                string dir = Boot.ExeDir();
                if (string.IsNullOrEmpty(dir)) dir = Boot.RootDir;
                string path = Path.Combine(dir, "mz3-sync.json");
                // 先写临时文件再替换，避免对方读到半截 JSON
                string tmp = path + ".tmp";
                File.WriteAllText(tmp, json, new UTF8Encoding(false));
                File.Copy(tmp, path, true);
                File.Delete(tmp);
                NotifyPage("SYOK|已写入 " + path);
            }
            catch (Exception ex)
            {
                NotifyPage("SYERR|同步文件写入失败：" + ex.Message);
            }
        }

        // 探测主机是否可达：Ping 3 秒超时。UNC 路径自动提取主机名，也可直接传 IP/机器名。
        private bool PeerAlive(string hostName)
        {
            if (string.IsNullOrEmpty(hostName)) return true;   // 本机路径无需探测
            try
            {
                using (var ping = new System.Net.NetworkInformation.Ping())
                {
                    var reply = ping.Send(hostName, 3000);
                    return (reply != null && reply.Status == System.Net.NetworkInformation.IPStatus.Success);
                }
            }
            catch { return false; }
        }
        private static string HostOfPath(string path)
        {
            if (string.IsNullOrEmpty(path) || !path.StartsWith("\\\\", StringComparison.Ordinal)) return null;
            string rest = path.Substring(2);
            int slash = rest.IndexOfAny(new char[] { '\\', '/' });
            return slash > 0 ? rest.Substring(0, slash) : rest;
        }

        // 页面「检测开机」按钮：只 ping，不读文件
        private void PingPeer(string host)
        {
            host = (host ?? "").Trim();
            if (string.IsNullOrEmpty(host)) { NotifyPage("SYPING|0|未填对方 IP/主机名"); return; }
            bool alive = PeerAlive(host);
            NotifyPage(alive ? ("SYPING|1|" + host + " 在线")
                             : ("SYPING|0|" + host + " 未开机或 IP 输入错误"));
        }

        // 双机同步：读对方共享路径的 mz3-sync.json，回传页面合并。
        // 对方没开机时 UNC 的 File.Exists/ReadAllText 会阻塞到 SMB 超时（可达 20s+），
        // 先 ping 判定，再放后台线程 + 8 秒硬超时，界面不卡死。
        private void PullSyncFile(string path)
        {
            path = (path ?? "").Trim();
            if (string.IsNullOrEmpty(path)) { NotifyPage("SYERR|未设置对方同步文件路径"); return; }
            // r217：容错——传文件夹/exe 路径也能定位到 mz3-sync.json（网页侧已归一化，这里是兜底）
            if (!path.EndsWith("mz3-sync.json", StringComparison.OrdinalIgnoreCase))
            {
                if (path.EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
                    path = Path.Combine(Path.GetDirectoryName(path) ?? "", "mz3-sync.json");
                else
                    path = Path.Combine(path.TrimEnd('\\', '/'), "mz3-sync.json");
            }

            string hostName = HostOfPath(path);
            if (!string.IsNullOrEmpty(hostName) && !PeerAlive(hostName))
            {
                NotifyPage("SYERR|对方电脑未开机或网络不可达（" + hostName + "），请等对方开机后再拉取");
                return;
            }

            // 主机可达但文件读取仍可能慢（共享未起来/路径错）：后台线程 + 8 秒硬超时，界面不卡死。
            // 用请求序号防串：旧请求的回传/超时若发现序号已变，就丢弃，避免多次点击互相干扰。
            long seq = System.Threading.Interlocked.Increment(ref syncPullSeq);
            syncPullDone = false;
            Task.Run(() =>
            {
                string result = null;
                try
                {
                    if (!File.Exists(path))
                        result = "SYERR|对方同步文件不存在：" + path;
                    else
                    {
                        var fi = new FileInfo(path);
                        if (fi.Length > 10 * 1024 * 1024)
                            result = "SYERR|同步文件超过 10MB，拒绝读取";
                        else
                            result = "SYDATA|" + File.ReadAllText(path, Encoding.UTF8);
                    }
                }
                catch (Exception ex)
                {
                    result = "SYERR|对方同步文件读取失败：" + ex.Message;
                }
                string final = result;
                PostUi(delegate
                {
                    if (seq == syncPullSeq && final != null)
                    {
                        syncPullDone = true;           // 先置完成，超时任务就不再回传
                        NotifyPage(final);
                    }
                });
            });
            Task.Run(async () =>
            {
                await Task.Delay(8000);
                PostUi(delegate
                {
                    if (seq == syncPullSeq && !syncPullDone)
                        NotifyPage("SYERR|读取对方文件超时，请确认共享文件夹已开启、路径正确");
                });
            });
        }
        private long syncPullSeq = 0;
        private volatile bool syncPullDone = false;

        // 收支记账导出：写到 exe 旁边的 JSON
        private void SaveLedgerFile(string json)
        {
            try
            {
                string dir = Boot.ExeDir();
                if (string.IsNullOrEmpty(dir)) dir = Boot.RootDir;
                string path = Path.Combine(dir, "收支记账.json");
                File.WriteAllText(path, json, new UTF8Encoding(false));
                NotifyPage("LGOK|已导出到 " + path);
            }
            catch (Exception ex)
            {
                NotifyPage("LGERR|导出失败：" + ex.Message);
            }
        }

        private void NotifyTray(string text)
        {
            try { if (tray != null) tray.ShowBalloonTip(2000, Boot.AppTitle, text, ToolTipIcon.Info); }
            catch { }
        }

        private void NotifyPage(string text)
        {
            try { if (web != null && web.CoreWebView2 != null) web.CoreWebView2.PostWebMessageAsString(text); }
            catch { }
        }

        /* r179 阶段四：页面重算后回报 RM|LOG|明细|条数|新增数，只写日志，不弹窗不抢焦点 */
        private void HandleRuleMessage(string msg)
        {
            string[] f = msg.Split('|');
            if (f.Length < 2) return;
            if (f[1] == "ACK")
            {
                ruleAcks++;
                Boot.Mark("rules: ack " + (f.Length > 2 ? f[2] : "") + " count=" + (f.Length > 3 ? f[3] : "?"));
                return;
            }
            if (f[1] != "LOG" || f.Length < 5) return;
            ruleLogs++;

            string dir = Boot.RootDir;
            if (string.IsNullOrEmpty(dir)) return;
            string path = Path.Combine(dir, "reminders.log");
            string added = f[4] == "0" ? "" : "，新增 " + f[4];
            string line = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") +
                "  该上号 " + f[3] + "  (" + f[2] + added + ")";
            try
            {
                File.AppendAllText(path, line + Environment.NewLine, new UTF8Encoding(false));
            }
            catch { }
            try
            {
                var fi = new FileInfo(path);
                if (fi.Exists && fi.Length > 524288)
                {
                    string text = File.ReadAllText(path, Encoding.UTF8);
                    File.WriteAllText(path, text.Substring(Math.Max(0, text.Length - 262144)), new UTF8Encoding(false));
                }
            }
            catch { }
            Boot.Mark("rules: log " + f[2] + " count=" + f[3]);
        }

        private void StartRuleTimer()
        {
            if (ruleTimer != null) return;
            ruleTimer = new System.Threading.Timer(delegate(object state)
            {
                PostUi(delegate
                {
                    try
                    {
                        if (web != null && web.CoreWebView2 != null)
                            web.CoreWebView2.PostWebMessageAsString("RM|CHECK");
                    }
                    catch { }
                });
            }, null, 60000, 60000);
            Boot.Mark("rules: timer armed 60s");
        }

        private void StopRuleTimer()
        {
            System.Threading.Timer t = ruleTimer;
            ruleTimer = null;
            try { if (t != null) { t.Change(Timeout.Infinite, Timeout.Infinite); t.Dispose(); } }
            catch { }
        }

        // 关机只走命令行，不调用 ExitWindowsEx 之类的系统函数
        private static void RunShutdown(bool start, bool force)
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo("shutdown.exe",
                    start ? ("-s -t 10" + (force ? " -f" : "")) : "-a");
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                using (Process p = Process.Start(psi))
                {
                    if (p != null) p.WaitForExit(5000);
                }
            }
            catch (Exception ex) { Boot.CrashLog(ex); }
        }

        private static readonly string[] GameProcessNames = { "mhmain", "mhrender", "mhtab", "xyqsvc" };

        // 先请窗口正常关，2.5 秒后还在的强制结束
        private static int CloseGameProcesses()
        {
            int closed = 0;
            foreach (string name in GameProcessNames)
            {
                Process[] list;
                try { list = Process.GetProcessesByName(name); } catch { continue; }
                foreach (Process p in list)
                {
                    try { if (p.MainWindowHandle != IntPtr.Zero) p.CloseMainWindow(); } catch { }
                    p.Dispose();
                }
            }
            Thread.Sleep(2500);
            foreach (string name in GameProcessNames)
            {
                Process[] list;
                try { list = Process.GetProcessesByName(name); } catch { continue; }
                foreach (Process p in list)
                {
                    try { p.Kill(); closed++; } catch { }
                    p.Dispose();
                }
            }
            return closed;
        }

        [DllImport("user32.dll")]
        private static extern IntPtr SendMessage(IntPtr hWnd, int msg, IntPtr wParam, IntPtr lParam);

        private void TurnOffMonitor()
        {
            try { SendMessage(new IntPtr(0xFFFF), 0x0112, new IntPtr(0xF170), new IntPtr(2)); }
            catch { }
        }

        private async void OnNavigationCompleted(object sender, CoreWebView2NavigationCompletedEventArgs e)
        {
            Boot.Mark("webview: navigation completed");
            try
            {
                string timing = await web.CoreWebView2.ExecuteScriptAsync(
                    "(function(){var t=performance.timing;return (t.domContentLoadedEventEnd-t.navigationStart)+'/'+(t.loadEventEnd-t.navigationStart);})()");
                Boot.Mark("page: dcl/load " + timing);
            }
            catch { }
            Boot.Mark("READY");
            if (splash != null)
            {
                Controls.Remove(splash);
                splash.Dispose();
                splash = null;
            }

            if (ocrcheck) { await RunOcrCheck(e); return; }
            if (rulecheck)
            {
                // 宿主启动时可能先收到 about:blank 的 NavigationCompleted，要等真正的本地页面。
                string source = "";
                try { source = web.CoreWebView2.Source; } catch { }
                if (source.IndexOf(Boot.HostName, StringComparison.OrdinalIgnoreCase) < 0) return;
                await RunRuleCheck(e); return;
            }
            if (selftest) { await RunSelftest(e); return; }
            if (!e.IsSuccess)
            {
                MessageBox.Show(this, "页面加载失败：" + e.WebErrorStatus,
                    Boot.AppTitle, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private async Task RunOcrCheck(CoreWebView2NavigationCompletedEventArgs nav)
        {
            if (handled) return;
            handled = true;
            string payload = null;
            if (nav.IsSuccess)
            {
                // 内置 OCR 首次加载 wasm + 语言包（约 5.7MB），网络盘/冷启动慢，给足 180 秒
                await Task.WhenAny(result.Task, Task.Delay(180000));
                if (result.Task.Status == TaskStatus.RanToCompletion) payload = result.Task.Result;
            }
            string json;
            if (payload != null && payload.StartsWith("OC|"))
            {
                json = payload.Substring(3);
                if (json.StartsWith("{") && json.EndsWith("}")) ExitCode = 0;
                else { ExitCode = 1; json = "{\"ok\":false,\"error\":\"bad json\"}"; }
            }
            else
            {
                ExitCode = 1;
                json = "{\"ok\":false,\"error\":" + Quote(nav.IsSuccess ? "timeout: OCR 自检 60 秒没回报" : ("navigation:" + nav.WebErrorStatus)) + "}";
            }
            if (jsonPath != null) WriteFile(jsonPath, json + "\n");
            Close();
        }

        /* r179 规则补算自检：独立 MZ_HOME + --rulecheck，等 68 秒看宿主定时器是否补算并落 reminders.log */
        private async Task RunRuleCheck(CoreWebView2NavigationCompletedEventArgs nav)
        {
            if (handled) return;
            handled = true;
            string seedResult = "";
            if (nav.IsSuccess)
            {
                // 页面已就绪后再塞一条过期在售；早期注入脚本在 about:blank 阶段 localStorage 可能不可用。
                seedResult = await web.ExecuteScriptAsync(@"(function(){
  try{
    if(!localStorage.getItem('mz3:cbg')){
      localStorage.setItem('mz3:cbg', JSON.stringify({v:3, at:Date.now(), data:{
        listings:[{id:'cbg_rulecheck', kind:'coin', name:'规则自检币', listedAt:'2020-01-01',
          listedDays:14, status:'listed', listPrice:100, cost:0, accountId:'rulecheck'}],
        seq:2, rules:{}}
      }));
    }
    return localStorage.getItem('mz3:cbg') ? 'set' : 'empty';
  }catch(e){ return 'ERR:' + String(e); }
})()");
                Boot.Mark("rules: seed=" + seedResult);
                if (Environment.GetEnvironmentVariable("MZ_RULECHECK_FAST") == "1")
                {
                    await Task.Delay(500);
                    NotifyPage("RM|CHECK");
                    await Task.Delay(3000);
                }
                else await Task.Delay(68000);
            }

            string logPath = string.IsNullOrEmpty(Boot.RootDir) ? "" : Path.Combine(Boot.RootDir, "reminders.log");
            string lastLine = "";
            try
            {
                if (File.Exists(logPath))
                {
                    string[] lines = File.ReadAllLines(logPath, Encoding.UTF8);
                    if (lines.Length > 0) lastLine = lines[lines.Length - 1];
                }
            }
            catch { }

            string summary = "";
            string seed = "";
            try
            {
                summary = await web.ExecuteScriptAsync("(function(){try{return JSON.stringify(MZRules.summary())}catch(e){return String(e)}})()");
                seed = await web.ExecuteScriptAsync("(function(){try{return localStorage.getItem('mz3:cbg')?'1':'0'}catch(e){return 'err'}})()");
            }
            catch { }

            bool ok = nav.IsSuccess && !string.IsNullOrEmpty(logPath) && ruleAcks > 0 && ruleLogs > 0 && lastLine.IndexOf("该上号") >= 0;
            string json = "{\"ok\":" + (ok ? "true" : "false") +
                ",\"nav\":" + (nav.IsSuccess ? "true" : "false") +
                ",\"timer\":" + (ruleTimer != null ? "true" : "false") +
                ",\"acks\":" + ruleAcks +
                ",\"logs\":" + ruleLogs +
                ",\"seedResult\":" + Quote(seedResult) +
                ",\"seed\":" + Quote(seed) +
                ",\"summary\":" + Quote(summary) +
                ",\"log\":" + (File.Exists(logPath) ? "true" : "false") +
                ",\"last\":" + Quote(lastLine) + "}\n";
            if (jsonPath != null) WriteFile(jsonPath, json);
            ExitCode = ok ? 0 : 1;
            Close();
        }

        private async Task RunSelftest(CoreWebView2NavigationCompletedEventArgs nav)
        {
            if (handled) return;
            handled = true;

            List<string> problems = new List<string>();
            if (!nav.IsSuccess) problems.Add("navigation:" + nav.WebErrorStatus);

            await Task.WhenAny(result.Task, Task.Delay(30000));
            string payload = result.Task.Status == TaskStatus.RanToCompletion ? result.Task.Result : null;
            if (payload == null) problems.Add("timeout: 页面 30 秒内没有回报自检结果");

            string origin = "", ver = "", tabs = "", secs = "", ls = "", gdm = "", ifr = "", errs = "", rows = "", cards = "", cg = "";
            if (payload != null)
            {
                string[] f = payload.Split('|');
                if (f.Length >= 12)
                {
                    origin = f[1]; ver = f[2]; tabs = f[3]; secs = f[4]; ls = f[5];
                    gdm = f[6]; ifr = f[7]; errs = f[8]; rows = f[9]; cards = f[10]; cg = f[11];
                }
                else problems.Add("payload-short:" + payload);
            }

            string[] expectTabs = MzTabs.EXPECT;  /* 由 build.py 从 mz_core.js 的 MZ.TAB_IDS 注入 */
            string[] gotTabs = tabs.Split(new char[] { ',' }, StringSplitOptions.RemoveEmptyEntries);
            /* 页签会按上次打开的页签动态重排，只校验集合，不校验顺序 */
            if (gotTabs.Length != expectTabs.Length) problems.Add("页签数量 " + gotTabs.Length + " != " + expectTabs.Length);
            else
            {
                var expectSet = new HashSet<string>(expectTabs);
                var gotSet = new HashSet<string>(gotTabs);
                foreach (string t in expectTabs)
                    if (!gotSet.Contains(t)) problems.Add("缺少页签 " + t);
                foreach (string t in gotTabs)
                    if (!expectSet.Contains(t)) problems.Add("多余页签 " + t);
            }

            string[] gotSecs = secs.Split(new char[] { ',' }, StringSplitOptions.RemoveEmptyEntries);
            if (gotSecs.Length != expectTabs.Length) problems.Add("section 数量 " + gotSecs.Length + " != " + expectTabs.Length);
            if (origin != "https://" + Boot.HostName) problems.Add("origin=" + origin);
            if (!System.Text.RegularExpressions.Regex.IsMatch(ver, @"^V\d+\.\d+ · r\d+\s*$")) problems.Add("版本号异常: " + ver);
            if (ls != "1") problems.Add("localStorage 不可写");
            if (gdm != "function") problems.Add("getDisplayMedia=" + gdm);
            if (ifr != "1") problems.Add("模拟加点内容缺失");
            if (errs.Length > 0) problems.Add("JS 异常: " + errs);

            string[] rowList = rows.Split(new string[] { " ;; " }, StringSplitOptions.RemoveEmptyEntries);
            if (rowList.Length != expectTabs.Length) problems.Add("逐页签结果 " + rowList.Length + " 条 != " + expectTabs.Length);
            foreach (string row in rowList)
            {
                string[] p = row.Split(':');
                if (p.Length < 3) { problems.Add("行格式异常: " + row); continue; }
                if (p[1] != p[0]) problems.Add("点 " + p[0] + " 后显示的是 " + p[1]);
                int len;
                // iframe 型页签（模拟加点）正文在 iframe 里，section.innerText 本来就是 0，不能按字数判失败
                bool iframeOnly = p.Length >= 4 && p[3] == "1";
                if (!int.TryParse(p[2], out len)) problems.Add("页签 " + p[0] + " 字数无法解析: " + p[2]);
                else if (len < 80 && !iframeOnly) problems.Add("页签 " + p[0] + " 正文只有 " + p[2] + " 字");
            }

            int cardCount, cgCount;
            if (!int.TryParse(cards, out cardCount) || cardCount < 8) problems.Add(".pc 卡片数=" + cards);
            if (!int.TryParse(cg, out cgCount) || cgCount < 4) problems.Add(".cg 卡片数=" + cg);
            if (ruleTimer == null) problems.Add("规则补算定时器未启动");

            if (problems.Count == 0 && shotPath != null)
            {
                await Task.Delay(500);
                if (!string.IsNullOrEmpty(shotTab))
                {
                    // 截图前切到指定页签，便于人工核对某一页
                    try
                    {
                        await web.ExecuteScriptAsync(
                            "(function(){var b=document.querySelector('#tabs button[data-t=\"" + shotTab +
                            "\"]'); if(b) b.click();})()");
                        await Task.Delay(900);
                    }
                    catch { }
                }
                if (!string.IsNullOrEmpty(shotScroll))
                {
                    // 截图前把某个元素滚到视野中间（核对页面下半部分的卡片）
                    try
                    {
                        await web.ExecuteScriptAsync(
                            "(function(){var el=document.querySelector(\"" + shotScroll +
                            "\"); if(el) el.scrollIntoView({block:'center'});})()");
                        await Task.Delay(600);
                    }
                    catch { }
                }
                await CaptureShot(shotPath);
            }

            ExitCode = problems.Count == 0 ? 0 : 1;
            if (jsonPath != null) WriteFile(jsonPath, BuildReport(problems, origin, ver, tabs, secs));

            Close();
        }

        private string BuildReport(List<string> problems, string origin, string ver, string tabs, string secs)
        {
            StringBuilder sb = new StringBuilder();
            sb.Append("{\n");
            sb.Append("  \"ok\": ").Append(problems.Count == 0 ? "true" : "false").Append(",\n");
            sb.Append("  \"origin\": ").Append(Quote(origin)).Append(",\n");
            sb.Append("  \"version\": ").Append(Quote(ver)).Append(",\n");
            sb.Append("  \"ruleTimer\": ").Append(ruleTimer != null ? "true" : "false").Append(",\n");
            sb.Append("  \"tabs\": ").Append(Quote(tabs)).Append(",\n");
            sb.Append("  \"sections\": ").Append(Quote(secs)).Append(",\n");
            sb.Append("  \"userData\": ").Append(Quote(Boot.DataDir)).Append(",\n");
            sb.Append("  \"problems\": [");
            for (int i = 0; i < problems.Count; i++)
            {
                if (i > 0) sb.Append(", ");
                sb.Append(Quote(problems[i]));
            }
            sb.Append("]\n}\n");
            return sb.ToString();
        }

        private async Task CaptureShot(string path)
        {
            try
            {
                using (MemoryStream ms = new MemoryStream())
                {
                    await web.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, ms);
                    File.WriteAllBytes(path, ms.ToArray());
                }
            }
            catch { try { Boot.CrashLog(new Exception("capture failed")); } catch { } }
        }

        private static void WriteFile(string path, string text)
        {
            try { File.WriteAllText(path, text, new UTF8Encoding(false)); } catch { }
        }

        private static string Quote(string s)
        {
            if (s == null) return "null";
            StringBuilder sb = new StringBuilder("\"");
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < ' ') sb.Append("\\u").Append(((int)c).ToString("x4"));
                        else sb.Append(c);
                        break;
                }
            }
            return sb.Append('"').ToString();
        }

        protected override void OnShown(EventArgs e)
        {
            base.OnShown(e);
        }

        private void OnShownForm(object sender, EventArgs e)
        {
            Boot.Mark("form: shown");
            if (selftest) return;
            try { RestoreBoundsFile(); } catch { }
        }

        private void ShowSplash()
        {
            if (splash != null) return;
            splash = new Label();
            splash.Dock = DockStyle.Fill;
            splash.TextAlign = ContentAlignment.MiddleCenter;
            splash.Text = Boot.AppTitle + "\n\n正在启动…";
            splash.Font = new Font("Microsoft YaHei", 12F, FontStyle.Regular);
            splash.ForeColor = Color.FromArgb(120, 130, 150);
            splash.BackColor = Color.FromArgb(18, 20, 30);
            Controls.Add(splash);
            splash.BringToFront();
        }

        private void SetupTray()
        {
            tray = new NotifyIcon();
            tray.Icon = Icon ?? SystemIcons.Application;
            tray.Text = Boot.AppTitle;
            tray.Visible = true;
            ContextMenuStrip menu = new ContextMenuStrip();
            menu.Items.Add("显示窗口", null, delegate { RestoreFromTray(); });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("退出", null, delegate { exiting = true; Close(); });
            tray.ContextMenuStrip = menu;
            tray.DoubleClick += delegate { RestoreFromTray(); };
        }

        private void OnResizeForm(object sender, EventArgs e)
        {
            Boot.Mark("form: resize " + WindowState);
            // 点「-」最小化：保留在任务栏，不缩到托盘。缩托盘只由点「X」触发（见 OnClosing）。
        }

        // 缩到托盘只隐藏，不拆 WebView2：常驻两百多 MB 换恢复时秒开，比每次重建更划算
        private void HideToTray()
        {
            Boot.Mark("tray: hidden (webview kept)");
            Hide();
            try { tray.ShowBalloonTip(1200, Boot.AppTitle, "已缩到托盘，双击图标打开", ToolTipIcon.Info); } catch { }
        }

        private void RestoreFromTray()
        {
            if (exiting) return;
            Show();
            WindowState = FormWindowState.Normal;
            Activate();
            if (!webBuilt)
            {
                ShowSplash();
                Task ignored = AttachWebViewAsync();
            }
        }

        private void TeardownWebView()
        {
            if (web == null) return;
            try { Controls.Remove(web); web.Dispose(); } catch { }
            web = null;
            webBuilt = false;
            Boot.Mark("tray: webview disposed");
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == Boot.WmShowWindow)
            {
                RestoreFromTray();
                return;
            }
            base.WndProc(ref m);
        }

        private void OnClosing(object sender, FormClosingEventArgs e)
        {
            // 点「X」= 缩到托盘，不退出；真正退出只走托盘菜单的「退出」(exiting=true)。
            // selftest 模式必须真退出，否则自检进程关不掉。
            if (!selftest && !exiting && e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true;
                WindowState = FormWindowState.Minimized;
                HideToTray();
                return;
            }
            if (!selftest)
            {
                try { SaveBounds(); } catch { }
            }
            try { if (scheduleTimer != null) { scheduleTimer.Stop(); scheduleTimer.Dispose(); scheduleTimer = null; } } catch { }
            StopRuleTimer();
            try { if (tray != null) { tray.Visible = false; tray.Dispose(); tray = null; } } catch { }
            try { if (web != null) web.Dispose(); } catch { }
        }

        private void SaveBounds()
        {
            string p = Path.Combine(Boot.RootDir, "window.txt");
            Rectangle b = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
            File.WriteAllText(p, string.Format("{0},{1},{2},{3},{4}", b.X, b.Y, b.Width, b.Height,
                WindowState == FormWindowState.Maximized ? 1 : 0));
        }

        private void RestoreBoundsFile()
        {
            string p = Path.Combine(Boot.RootDir, "window.txt");
            if (!File.Exists(p)) return;
            string[] f = File.ReadAllText(p).Split(',');
            if (f.Length < 4) return;
            int x, y, w, h;
            if (!int.TryParse(f[0], out x) || !int.TryParse(f[1], out y)) return;
            if (!int.TryParse(f[2], out w) || !int.TryParse(f[3], out h)) return;
            if (w < 900 || h < 600) return;
            Rectangle want = new Rectangle(x, y, w, h);
            if (!Screen.PrimaryScreen.WorkingArea.IntersectsWith(want)) return;
            Bounds = want;
            if (f.Length > 4 && f[4].Trim() == "1") WindowState = FormWindowState.Maximized;
        }

        [DllImport("user32.dll")]
        private static extern bool SetForegroundWindow(IntPtr h);
    }
}
