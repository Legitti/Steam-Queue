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

sealed class DarkButton : Button {
    protected override void OnPaint(PaintEventArgs e) {
        var g=e.Graphics;
        g.Clear(Color.Black);
        g.SmoothingMode=System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        int d=Math.Min(Height-4,Math.Max(12,Height/2));
        if(d<=0 || Width<=d+4) return;
        bool hover=ClientRectangle.Contains(PointToClient(Cursor.Position));
        using(var path=new System.Drawing.Drawing2D.GraphicsPath())
        using(var fill=new SolidBrush(hover?FlatAppearance.MouseOverBackColor:BackColor)) {
            path.AddArc(2,2,d,d,180,90);
            path.AddArc(Width-d-2,2,d,d,270,90);
            path.AddArc(Width-d-2,Height-d-2,d,d,0,90);
            path.AddArc(2,Height-d-2,d,d,90,90);
            path.CloseFigure();
            g.FillPath(fill,path);
            if(Focused && ShowFocusCues) g.DrawPath(Pens.Goldenrod,path);
        }
        TextRenderer.DrawText(g,Text,Font,ClientRectangle,ForeColor,
            TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine);
    }
}

sealed class SteamView : Form {
    readonly System.Windows.Forms.Timer watchdog=new System.Windows.Forms.Timer {Interval=10000};
    readonly Label cover=new Label { Dock=DockStyle.Fill,BackColor=Color.Black,
        ForeColor=Color.White,TextAlign=ContentAlignment.MiddleCenter,Text="Opening Steam Community…" };
    readonly WebView2 view = new WebView2();
    readonly Label caption = new Label();
    readonly Button next = new DarkButton(), reset = new DarkButton();
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly string sid;
    const string Community = "https://steamcommunity.com";
    string[] parts;
    string target, suffix;
    bool login, closing, busy, statusOnly;
    ulong navigation, watching;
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
        var exit=new DarkButton { Dock=DockStyle.Right,Width=38,Text="×",AccessibleName="Close",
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
        Size=new Size(1000,760);
        MinimumSize=new Size(480,420);
        Padding=new Padding(2);
        BackColor=Color.Black;
        Font=new Font("Segoe UI",10);
        var bar=new Panel { Dock=DockStyle.Bottom,Height=68,Padding=new Padding(16,12,16,12),BackColor=Color.Black };
        caption.Text="Opening Steam Community…";
        caption.ForeColor=Color.White;
        caption.Dock=DockStyle.Fill;
        caption.TextAlign=ContentAlignment.MiddleLeft;
        next.Text="Retry";
        reset.Text="Clear Login";
        foreach(var b in new[]{next,reset}) {
            b.Dock=DockStyle.Right; b.Width=122; b.FlatStyle=FlatStyle.Flat;
            b.FlatAppearance.BorderSize=1; b.FlatAppearance.BorderColor=Color.Black;
            b.BackColor=Color.FromArgb(249,180,32); b.ForeColor=Color.Black;
            b.Cursor=Cursors.Hand;
            b.Visible=false;
        }
        reset.BackColor=Color.FromArgb(31,31,31); reset.ForeColor=Color.White;
        reset.FlatAppearance.MouseOverBackColor=Color.FromArgb(49,49,49);
        next.FlatAppearance.MouseOverBackColor=Color.FromArgb(255,201,87);
        next.Click+=(o,e)=>{ if(login) ShowLogin(false); };
        reset.Click+=async (o,e)=>{
            if (!login || closing) return;
            login=false;
            watchdog.Stop();
            next.Visible=reset.Visible=false;
            cover.Text="Clearing this account's local sign-in…";
            cover.Visible=true;
            try {
                core.Stop();
                await core.Profile.ClearBrowsingDataAsync();
                if(!closing) ShowLogin(false);
            } catch { Fail("Could not clear the local Steam sign-in."); }
        };
        bar.Controls.Add(caption); bar.Controls.Add(reset); bar.Controls.Add(next);
        view.Dock=DockStyle.Fill;
        view.DefaultBackgroundColor=Color.Black;
        var body=new Panel { Dock=DockStyle.Fill,BackColor=Color.Black };
        body.Controls.Add(cover); body.Controls.Add(view);
        Controls.Add(body); Controls.Add(bar); Controls.Add(LoginHeader());
        FormClosing+=CloseProfile;
        watchdog.Tick+=(o,e)=>{
            watchdog.Stop();
            if(closing || !busy || statusOnly) return;
            if(!login && parts[0]=="auth") ShowLogin(false);
            else if(login) {
                cover.Visible=false;
                caption.Text="If Steam did not load, check your connection and choose Retry.";
            } else Fail("Steam Community timed out. Check your connection and retry.");
        };
        FormClosed+=(o,e)=>watchdog.Dispose();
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
            var area=Screen.FromControl(this).WorkingArea;
            Size=new Size(Math.Min(Width,area.Width-32),Math.Min(Height,area.Height-32));
            if(!statusOnly) CenterToScreen();
            var profile=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"SteamQueue","SteamView",sid);
            var env=await CoreWebView2Environment.CreateAsync(null,profile);
            if(closing) return;
            await view.EnsureCoreWebView2Async(env);
            if(closing) return;
            core=view.CoreWebView2;
            // Keep the desktop sign-in layout, including Steam's live QR panel.
            view.ZoomFactor=Math.Max(.5,Math.Min(1,view.ClientSize.Width/(1040.0*DeviceDpi/96)));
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
                cover.Visible=true;
                navigation=e.NavigationId;
                if(login){ watchdog.Stop(); watchdog.Interval=12000; watchdog.Start(); }
                Text="Steam Queue • "+new Uri(e.Uri).GetLeftPart(UriPartial.Authority);
            };
            core.DOMContentLoaded+=async (o,e)=>{
                if(closing || !busy || e.NavigationId!=navigation) return;
                if(login) {
                    RevealLogin();
                    if(new Uri(core.Source).GetLeftPart(UriPartial.Authority)==Community) {
                        watching=e.NavigationId;
                        try { await CheckViewer(e.NavigationId); }
                        catch { watching=0; }
                    }
                }
            };
            core.NavigationCompleted+=Loaded;
            core.ProcessFailed+=(o,e)=>{if(!closing) BeginInvoke(new Action(()=>Fail("Steam view stopped. Reopen Scan cards.")));};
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
        cover.Visible=true;
        cover.Text="Checking Steam Community…";
        next.Visible=reset.Visible=false;
        caption.Text="Checking the saved sign-in for "+sid;
        watchdog.Stop();
        watchdog.Interval=parts[0]=="auth"?10000:40000;
        watchdog.Start();
        try { core.Navigate(target); } catch { Fail("Cannot open Steam Community."); }
    }
    void RevealLogin() {
        watchdog.Stop();
        cover.Visible=false;
    }
    void ShowLogin(bool wrong) {
        watchdog.Stop();
        if(statusOnly) {
            busy=false;
            Send(new {type="login",wrong});
            return;
        }
        login=true;
        watching=0;
        cover.Visible=true;
        cover.Text=wrong?"Use Clear Login to switch to "+sid+".":"Loading Steam sign-in…";
        next.Visible=reset.Visible=true;
        caption.Text=wrong?"Different account. Clear Login to switch.":
            "Scan with Steam Mobile. Verify the device and location before approving.";
        Show(); WindowState=FormWindowState.Normal; Activate();
        Send(new {type="login",wrong});
        if(wrong) return;
        watchdog.Interval=12000;
        watchdog.Start();
        try { core.Navigate(Community+"/login/home/?goto=my%2F"); }
        catch { Fail("Cannot open Steam sign-in."); }
    }
    // Read only the viewer's public account identifier. Steam renders and
    // refreshes its own QR, verification challenges and recovery controls.
    async Task<string> Viewer(ulong id) {
        string raw=await core.ExecuteScriptAsync(
            "location.origin==='https://steamcommunity.com' ? String(window.g_steamID || (window.g_AccountID ? 'a'+window.g_AccountID : '')) : ''");
        if(closing || navigation!=id) return "";
        string account=json.Deserialize<string>(raw) ?? "";
        uint local;
        if(account.StartsWith("a") && uint.TryParse(account.Substring(1),out local) && local!=0)
            account=(76561197960265728UL+local).ToString();
        return Regex.IsMatch(account,@"^[0-9]{17}$")?account:"";
    }
    // Only called after verifying the signed-in Steam ID. Never read credentials.
    async Task<Dictionary<string,string>> Profile(ulong id) {
        try {
            string result=await core.ExecuteScriptAsync(@"(()=>{
                if(location.origin!=='https://steamcommunity.com') return null;
                const p=window.g_rgProfileData;
                const name=(p && String(p.steamid)==='"+sid+@"' && p.personaname) ||
                    document.querySelector('.actual_persona_name, .profile_small_header_name a')?.textContent || '';
                const image=document.querySelector('.playerAvatarAutoSizeInner img[src*=avatars], .profile_small_header_texture .playerAvatar img, .user_avatar img, #global_actions .playerAvatar img');
                return {name:String(name).trim().slice(0,128),avatar:image?.src || ''};
            })()");
            if(!closing && navigation==id) return json.Deserialize<Dictionary<string,string>>(result);
        } catch { /* Missing profile details should never block sign-in. */ }
        return null;
    }
    async Task CheckViewer(ulong id) {
        bool interactive=login;
        for(int i=0;i<(interactive?600:6);i++){
            if(closing || !busy || navigation!=id || login!=interactive) return;
            string account=await Viewer(id);
            if(closing || !busy || navigation!=id || login!=interactive) return;
            if(account!=""){
                if(account!=sid){ ShowLogin(true); return; }
                watchdog.Stop();
                if(parts[0]!="auth"){ NavigateTarget(); return; }
                var profile=await Profile(id);
                if(closing || !busy || navigation!=id || login!=interactive) return;
                busy=false;
                login=false;
                Hide();
                Send(new {type="authenticated",profile});
                return;
            }
            await Task.Delay(interactive?900:350);
        }
        if(!interactive && !closing && navigation==id && !login) ShowLogin(false);
    }
    async void Loaded(object sender,CoreWebView2NavigationCompletedEventArgs e) {
        if(closing || !busy || navigation!=e.NavigationId) return;
        try {
            if(!e.IsSuccess) {
                if(e.WebErrorStatus==CoreWebView2WebErrorStatus.OperationCanceled) return;
                if(login){
                    watchdog.Stop();
                    cover.Visible=true;
                    cover.Text="Steam could not load. Check your connection and choose Retry.";
                    return;
                }
                if(!statusOnly && parts[0]=="auth"){ ShowLogin(false); return; }
                Fail("Steam Community did not load. Check your connection and retry."); return;
            }
            watchdog.Stop();
            var uri=new Uri(core.Source);
            if(login) {
                RevealLogin();
                if(watching!=e.NavigationId && uri.GetLeftPart(UriPartial.Authority)==Community) await CheckViewer(e.NavigationId);
                return;
            }
            if(uri.GetLeftPart(UriPartial.Authority)!=Community || uri.AbsolutePath.StartsWith("/login")) {
                ShowLogin(false); return;
            }
            if(parts[0]=="auth"){ await CheckViewer(e.NavigationId); return; }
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
            if(kind=="badges" && parts[1]=="1") data["profile"]=await Profile(e.NavigationId);
            if(closing || navigation!=e.NavigationId || login) return;
            busy=false;
            Hide();
            Send(data);
        } catch { if(!closing && navigation==e.NavigationId) Fail("Could not verify this Steam page. Try again."); }
    }
}
