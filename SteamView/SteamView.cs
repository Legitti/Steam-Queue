using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Drawing;
using System.Windows.Forms;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Collections.Generic;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

sealed class SteamView : Form {
    readonly WebView2 view = new WebView2();
    readonly Label caption = new Label();
    readonly Button next = new Button(), reset = new Button();
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly string sid;
    const string Community = "https://steamcommunity.com";
    string[] parts;
    string target, suffix;
    bool login, closing, busy, statusOnly;
    ulong navigation;
    CoreWebView2 core;
    static readonly string reader = LoadReader();
    static string LoadReader() {
        using(var stream=typeof(SteamView).Assembly.GetManifestResourceStream("read.js"))
        using(var input=new StreamReader(stream)) return input.ReadToEnd();
    }
    [STAThread] static void Main(string[] args) {
        bool probe=args.Length==2 && args[1]=="--status";
        if((args.Length!=1 && !probe) || !Regex.IsMatch(args[0],@"^[0-9]{17}$")) return;
        Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true});
        Console.SetIn(new StreamReader(Console.OpenStandardInput(),Encoding.UTF8));
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        var form=new SteamView(args[0]);
        // A never-shown form can leave WebView2 without a parent HWND.
        // Use the normal Shown lifecycle without taking focus or showing UI.
        if(probe) {
            form.statusOnly=true;
            form.ShowInTaskbar=false;
            form.StartPosition=FormStartPosition.Manual;
            form.Location=new Point(-30000,-30000);
            form.Opacity=0;
        }
        Application.Run(form);
    }
    protected override bool ShowWithoutActivation { get { return statusOnly; } }
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool ReleaseCapture();
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern IntPtr SendMessage(IntPtr handle,int message,IntPtr w,IntPtr l);

    Control LoginHeader() {
        var row=new Panel { Dock=DockStyle.Top,Height=46,Padding=new Padding(14,6,12,4),BackColor=Color.Black };
        var domain=new Label { Dock=DockStyle.Fill,Text=Text,TextAlign=ContentAlignment.MiddleLeft,
            Font=new Font(Font,FontStyle.Bold),ForeColor=Color.FromArgb(249,180,32) };
        TextChanged+=(o,e)=>domain.Text=Text;
        domain.MouseDown+=(o,e)=>{
            if(e.Button!=MouseButtons.Left) return;
            ReleaseCapture();
            SendMessage(Handle,0xA1,new IntPtr(2),IntPtr.Zero);
        };
        var exit=new Button { Dock=DockStyle.Right,Width=38,Text="×",AccessibleName="Close",
            FlatStyle=FlatStyle.Flat,ForeColor=Color.White,BackColor=Color.FromArgb(16,16,16),
            Font=new Font("Segoe UI",15) };
        exit.FlatAppearance.BorderSize=0;
        exit.FlatAppearance.MouseOverBackColor=Color.FromArgb(64,27,26);
        exit.Click+=(o,e)=>Close();
        row.Controls.Add(domain);
        row.Controls.Add(exit);
        return row;
    }
    SteamView(string id) {
        SuspendLayout();
        AutoScaleDimensions=new SizeF(96,96);
        AutoScaleMode=AutoScaleMode.Dpi;
        sid=id;
        Text="Steam Queue • Steam Community";
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition=FormStartPosition.CenterScreen;
        FormBorderStyle=FormBorderStyle.None;
        Size=new Size(570,620);
        MinimumSize=new Size(480,500);
        BackColor=Color.Black;
        Font=new Font("Segoe UI",10);
        var bar=new Panel { Dock=DockStyle.Top, Height=96, Padding=new Padding(14,10,14,10) };
        caption.Text="Opening Steam Community…";
        caption.ForeColor=Color.White;
        caption.Dock=DockStyle.Fill;
        caption.TextAlign=ContentAlignment.MiddleLeft;
        next.Text="Retry";
        reset.Text="Clear Login";
        foreach(var b in new[]{next,reset}) {
            b.Dock=DockStyle.Right; b.Width=100; b.FlatStyle=FlatStyle.Flat; b.FlatAppearance.BorderSize=0;
            b.BackColor=Color.FromArgb(249,180,32); b.ForeColor=Color.Black;
            b.Enabled=false;
        }
        reset.BackColor=Color.FromArgb(32,32,32); reset.ForeColor=Color.White;
        next.Click+=(o,e)=>{ if(login) NavigateTarget(); };
        reset.Click+=async (o,e)=>{
            if (!login || closing) return;
            reset.Enabled=next.Enabled=false;
            try {
                await core.Profile.ClearBrowsingDataAsync();
                if(!closing) ShowLogin(false);
            } catch { Fail("Could not clear the local Steam sign-in."); }
        };
        bar.Controls.Add(caption); bar.Controls.Add(reset); bar.Controls.Add(next);
        view.Dock=DockStyle.Fill;
        view.DefaultBackgroundColor=Color.Black;
        var cover=new Label { Name="cover",Dock=DockStyle.Fill,BackColor=Color.Black,
            ForeColor=Color.White,TextAlign=ContentAlignment.MiddleCenter,Text="Checking Steam sign-in…" };
        Controls.Add(cover);
        Controls.Add(view); Controls.Add(bar); Controls.Add(LoginHeader());
        FormClosing+=CloseProfile;
        cover.BringToFront();
        Shown+=Initialize;
        ResumeLayout(true);
    }
    // Let WebView2 finish writing the per-account profile before the parent
    // closes its Windows job. Keep shutdown bounded if the runtime stalls.
    async void CloseProfile(object sender, FormClosingEventArgs e) {
        if (closing || core==null) { closing=true; return; }
        closing=true;
        e.Cancel=true;
        Hide();
        await Task.Yield();
        try {
            var exited=new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
            var browser=core.Environment;
            browser.BrowserProcessExited+=(o,args)=>exited.TrySetResult(true);
            view.Dispose();
            await Task.WhenAny(exited.Task,Task.Delay(1800));
        } catch { /* Runtime may already have exited. */ }
        if(!IsDisposed) Close();
    }
    void Send(object message) {
        if(closing) return;
        try { Console.WriteLine(json.Serialize(message)); Console.Out.Flush(); }
        catch(IOException) { Close(); }
    }
    void Fail(string message) {
        if(closing) return;
        Send(new {type="error",message});
        Close();
    }
    static bool Allowed(string url) {
        Uri u;
        return Uri.TryCreate(url,UriKind.Absolute,out u) && u.Scheme=="https" && u.IsDefaultPort &&
            u.UserInfo=="" && (u.Host=="steamcommunity.com" || u.Host=="login.steampowered.com" ||
            u.Host=="store.steampowered.com" || u.Host=="help.steampowered.com");
    }
    async void Initialize(object sender,EventArgs args) {
        try {
            var profile=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"SteamQueue","SteamView",sid);
            var env=await CoreWebView2Environment.CreateAsync(null,profile);
            if(closing) return;
            await view.EnsureCoreWebView2Async(env);
            if(closing) return;
            core=view.CoreWebView2;
            if(core.Profile.IsInPrivateModeEnabled) {
                Fail("Steam sign-in requires a persistent WebView2 profile."); return;
            }
            core.Settings.IsPasswordAutosaveEnabled=false;
            core.Settings.IsGeneralAutofillEnabled=false;
            core.Settings.AreHostObjectsAllowed=false;
            core.Settings.IsWebMessageEnabled=false;
            core.NewWindowRequested+=(o,e)=>e.Handled=true;
            core.DownloadStarting+=(o,e)=>e.Cancel=true;
            core.PermissionRequested+=(o,e)=>e.State=CoreWebView2PermissionState.Deny;
            core.NavigationStarting+=(o,e)=>{
                if(!Allowed(e.Uri)) { e.Cancel=true; return; }
                Controls["cover"].BringToFront();
                navigation=e.NavigationId;
                Text="Steam Queue • "+new Uri(e.Uri).GetLeftPart(UriPartial.Authority);
            };
            core.NavigationCompleted+=Loaded;
            core.ProcessFailed+=(o,e)=>{if(!closing) BeginInvoke(new Action(()=>Fail("Steam view stopped. Reopen Fetch cards.")));};
            Send(new {type="ready"});
            var pipe=new Thread(ReadCommands) {IsBackground=true};
            pipe.Start();
        } catch { Fail("Steam view unavailable. Install or repair Microsoft Edge WebView2 Runtime and retry."); }
    }
    void ReadCommands() {
        try {
            string line;
            while((line=Console.ReadLine())!=null && line!="exit") {
                string input=line;
                BeginInvoke(new Action(()=>Dispatch(input)));
            }
            BeginInvoke(new Action(Close));
        } catch(InvalidOperationException) {}
          catch(IOException) { if(!closing) BeginInvoke(new Action(Close)); }
    }
    static string[] ParseCommand(string input) {
        if(!Regex.IsMatch(input,@"\A(auth|login|page [1-9][0-9]{0,5}|check [1-9][0-9]{0,9} [0-9]{1,10})\z"))
            return null;
        // The single-char overload with StringSplitOptions is absent in .NET Framework 4.8.
        return input.Split(new char[] {' '}, StringSplitOptions.None);
    }
    void Dispatch(string input) {
        if(closing || busy) return;
        if(statusOnly && input!="auth") { Fail("Expected a status check."); return; }
        parts=ParseCommand(input);
        if(parts==null) { Fail("Invalid card request."); return; }
        suffix=parts[0]=="check"?"/gamecards/"+parts[1]:"/badges";
        target=Community+"/profiles/"+sid+suffix+"/?l=english"+(parts[0]=="page"?"&p="+parts[1]:"");
        if(input=="auth") target=Community+"/my/?l=english";
        busy=true;
        if(input=="login") ShowLogin(false);
        else NavigateTarget();
    }
    void NavigateTarget() {
        login=false;
        Controls["cover"].BringToFront();
        Controls["cover"].Text="Checking Steam Community…";
        next.Enabled=reset.Enabled=false;
        caption.Text="Steam Queue   /   Checking Steam Community…";
        try { core.Navigate(target); } catch { Fail("Cannot open Steam Community."); }
    }
    void ShowLogin(bool wrong) {
        if(statusOnly) {
            busy=false;
            Send(new {type="login",wrong});
            return;
        }
        login=true;
        Controls["cover"].BringToFront();
        Controls["cover"].Text="Loading Steam QR code…";
        next.Enabled=reset.Enabled=true;
        caption.Text=wrong?"Different account. Clear sign-in and use Steam ID "+sid+".":
            "Scan with Steam Mobile. Verify the device and location before approving.";
        Show(); WindowState=FormWindowState.Normal; Activate();
        Send(new {type="login",wrong});
        try { core.Navigate(Community+"/login/home/"); } catch { Fail("Cannot open Steam sign-in."); }
    }
    // Keep the live QR in Steam's own document. No QR data leaves WebView2.
    async Task FocusLogin(ulong id) {
        const string focus=@"(()=>{
          if(location.origin!=='https://steamcommunity.com') return 'waiting';
          if(window.g_steamID) return String(window.g_steamID);
          if(!location.pathname.startsWith('/login')) return 'waiting';
          const qr=[...document.querySelectorAll('canvas,svg')].find(el=>{
            const b=el.getBoundingClientRect();
            return b.width>=120 && Math.abs(b.width-b.height)<5 &&
              (el.closest('[class*=qrcode i],[class*=qr_code i],[class*=qrlogin i]') ||
               el.tagName==='CANVAS' || el.querySelector('path[d]')?.getAttribute('d').length>1000);
          });
          if(!qr) return 'waiting';
          if(!document.getElementById('sq-style')){
            const style=document.createElement('style'); style.id='sq-style';
            style.textContent='html,body{background:black!important;overflow:hidden!important} body *{visibility:hidden!important} #sq-code,#sq-code *{visibility:visible!important} #sq-code{position:fixed!important;left:50%!important;top:50%!important;transform:translate(-50%,-50%)!important;width: min(60vw,60vh)!important;height:min(60vw,60vh)!important;background:white!important;padding:16px!important;border-radius:16px!important;z-index:2147483647!important}';
            document.head.append(style);
          }
          qr.id='sq-code';
          for(let p=qr.parentElement;p;p=p.parentElement){
            p.style.setProperty('transform','none','important');
            p.style.setProperty('overflow','visible','important');
          }
          return 'qr';
        })()";
        for(int i=0;login && !closing && navigation==id && i<600;i++){
            string result=await core.ExecuteScriptAsync(focus);
            if(!login || closing || navigation!=id) return;
            if(result==json.Serialize(sid)) { NavigateTarget(); return; }
            if(result=="\"qr\"") view.BringToFront();
            else if(Regex.IsMatch(result,"[0-9]{17}")){
                caption.Text="Wrong Steam account. Clear Login to switch.";
                Controls["cover"].Text="Use Steam ID "+sid;
                Send(new {type="login",wrong=true});
                return;
            }
            else if(i==15) Controls["cover"].Text="QR unavailable. Retry or use Clear Login.";
            await Task.Delay(900);
        }
    }
    async void Loaded(object sender,CoreWebView2NavigationCompletedEventArgs e) {
        if(closing || !busy || navigation!=e.NavigationId) return;
        try {
            if(!e.IsSuccess) { Fail("Steam Community did not load. Check your connection and retry."); return; }
            if(login) { await FocusLogin(e.NavigationId); return; }
            var uri=new Uri(core.Source);
            if(uri.GetLeftPart(UriPartial.Authority)!=Community || uri.AbsolutePath.StartsWith("/login")) {
                ShowLogin(false); return;
            }
            if(parts[0]=="auth"){
                // Only trust the signed-in viewer, never the displayed profile.
                // Steam can redirect /my/ to either a vanity or numeric URL.
                for(int attempt=0;attempt<6;attempt++){
                    string resultId=await core.ExecuteScriptAsync(
                        "String(window.g_steamID || (window.g_AccountID ? 'a'+window.g_AccountID : ''))");
                    if(closing || navigation!=e.NavigationId) return;
                    string account=json.Deserialize<string>(resultId) ?? "";
                    uint local;
                    if(account.StartsWith("a") && uint.TryParse(account.Substring(1),out local) && local!=0)
                        account=(76561197960265728UL+local).ToString();
                    if(Regex.IsMatch(account,@"^[0-9]{17}$")){
                        if(account!=sid){ ShowLogin(true); return; }
                        busy=false;
                        Hide();
                        Send(new {type="authenticated"});
                        return;
                    }
                    await Task.Delay(350);
                    if(closing || navigation!=e.NavigationId) return;
                }
                ShowLogin(false);
                return;
            }
            if(!Regex.IsMatch(uri.AbsolutePath.TrimEnd('/'),@"^/(profiles/"+sid+@"|id/[^/]+)"+suffix+"$")) {
                Fail("Unexpected Steam page. Retry the scan."); return;
            }
            string id=parts[0]=="check"?parts[1]:"";
            var values=new object[]{sid,parts[0]=="page"?int.Parse(parts[1]):1,id,id==""?0:long.Parse(parts[2])};
            string result=await core.ExecuteScriptAsync("(()=>{"+reader+"\nreturn readSteam(..."+json.Serialize(values)+");})()");
            if(closing || navigation!=e.NavigationId || login) return;
            var data=json.Deserialize<Dictionary<string,object>>(result);
            string kind=(string)data["type"];
            if(kind=="login" || kind=="wrong") { ShowLogin(kind=="wrong"); return; }
            if(kind!="badges" && kind!="count") { Fail("Steam did not show readable drop counts. Check your account and retry."); return; }
            busy=false;
            Hide();
            Send(data);
        } catch { if(!closing && navigation==e.NavigationId) Fail("Could not verify this Steam page. Try again."); }
    }
}
