"""Steam Queue • standalone Python 3.9+ desktop app."""
import ctypes, json, os, queue, random, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
import urllib.request
import urllib.error
import tkinter as tk
from tkinter import ttk, filedialog

VERSION="v1.3.0"
FONT = "Segoe UI" if os.name=="nt" else "DejaVu Sans"

TITLE_FONT=FONT

SCALE = 1.0


def px(n):
    return round(n*SCALE)


def desktop():
    """Request system DPI awareness before creating Tcl or a window."""
    if os.name!="nt":
        return None
    u=ctypes.windll.user32
    try:
        if not u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-2)):
            u.SetProcessDPIAware()
    except AttributeError:
        u.SetProcessDPIAware()
    # A second launch restores the first window, including from the tray.
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.CreateEventW.restype=ctypes.c_void_p
    k.CreateEventW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_wchar_p]
    handle=k.CreateEventW(None,False,False,r"Local\Legitti.SteamQueue.Show")
    if handle and ctypes.get_last_error()==183:
        if u.FindWindowW("TkTopLevel","Steam Queue") and not u.FindWindowW("TkTopLevel","Steam Queue "+VERSION):
            messagebox.showinfo("Steam Queue is already running","Choose Quit in the other window or Exit Steam Queue from its tray menu, then open "+VERSION+" again.")
        k.SetEvent(ctypes.c_void_p(handle))
        k.CloseHandle(ctypes.c_void_p(handle))
        raise SystemExit(0)
    return ctypes.c_void_p(handle) if handle else None


def configure_display(root):
    global SCALE
    width,height=root.winfo_screenwidth(),root.winfo_screenheight()
    if os.name=="nt":
        from ctypes import wintypes
        rect=wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(48,0,ctypes.byref(rect),0):
            width,height=rect.right-rect.left,rect.bottom-rect.top
    dpi=root.winfo_fpixels("1i")
    SCALE=max(.75,min(dpi/96,(width-24)/1020,(height-60)/620))
    root.tk.call("tk","scaling",SCALE*96/72)
    root.geometry(f"{min(px(1140),width-18)}x{min(px(780),height-52)}")
    root.minsize(min(px(1010),width-18),min(px(600),height-52))
    return min(px(1140),width-18),min(px(780),height-52)


class WorkerGroup:
    """A private job closes only this window's workers if the UI process dies."""
    def __init__(self):
        self.handle=None
        if os.name!="nt":
            return
        k=ctypes.windll.kernel32
        k.CreateJobObjectW.restype=ctypes.c_void_p
        handle=ctypes.c_void_p(k.CreateJobObjectW(None,None))
        if not handle:
            return
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION. LimitFlags follows two LARGE_INTEGERs.
        info=ctypes.create_string_buffer(144 if ctypes.sizeof(ctypes.c_void_p)==8 else 112)
        ctypes.c_uint32.from_buffer(info,16).value=0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if k.SetInformationJobObject(handle,9,info,ctypes.sizeof(info)):
            self.handle=handle
        else:
            k.CloseHandle(handle)

    def attach(self,proc):
        if self.handle:
            ctypes.windll.kernel32.AssignProcessToJobObject(self.handle,ctypes.c_void_p(int(proc._handle)))

    def close(self):
        if self.handle:
            ctypes.windll.kernel32.CloseHandle(self.handle)
            self.handle=None


def register_font():
    global FONT,TITLE_FONT
    if os.name == "nt":
        import base64, zlib
        raw = zlib.decompress(base64.b64decode(COMFORTAA))
        count = ctypes.c_uint()
        add = ctypes.windll.gdi32.AddFontMemResourceEx
        add.restype = ctypes.c_void_p
        add.argtypes = [ctypes.c_void_p,ctypes.c_uint,ctypes.c_void_p,ctypes.POINTER(ctypes.c_uint)]
        if add(raw,len(raw),None,ctypes.byref(count)):
            TITLE_FONT = "Comfortaa"
            FONT = TITLE_FONT
        raw = zlib.decompress(base64.b64decode(QUICKSAND))
        if add(raw,len(raw),None,ctypes.byref(count)):
            FONT = "Quicksand"
            bold=zlib.decompress(base64.b64decode(QUICKSAND_BOLD))
            add(bold,len(bold),None,ctypes.byref(count))
    elif sys.platform.startswith("linux"):
        # Register fonts for this process only, including screenshot builds.
        import base64,zlib,atexit
        try:
            fc=ctypes.CDLL("libfontconfig.so.1")
            fc.FcConfigGetCurrent.restype=ctypes.c_void_p
            fc.FcConfigAppFontAddFile.argtypes=[ctypes.c_void_p,ctypes.c_char_p]
            folder=tempfile.TemporaryDirectory()
            atexit.register(folder.cleanup)
            for family,payload in (("Comfortaa",COMFORTAA),("Quicksand",QUICKSAND),("Quicksand-Bold",QUICKSAND_BOLD)):
                path=Path(folder.name)/(family+".ttf")
                path.write_bytes(zlib.decompress(base64.b64decode(payload)))
                if fc.FcConfigAppFontAddFile(fc.FcConfigGetCurrent(),os.fsencode(path)):
                    if family=="Comfortaa":
                        TITLE_FONT=family
                    else:
                        FONT="Quicksand"
        except (OSError,AttributeError):
            pass


def steam_roots():
    if os.name != "nt":
        return
    import winreg
    roots = [Path(os.getenv("ProgramFiles(x86)",r"C:\Program Files (x86)")) / "Steam"]
    for hive,key,value in [(winreg.HKEY_CURRENT_USER,r"Software\Valve\Steam","SteamPath"),
                           (winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\WOW6432Node\Valve\Steam","InstallPath")]:
        try:
            with winreg.OpenKey(hive,key) as handle:
                roots.insert(0,Path(winreg.QueryValueEx(handle,value)[0]))
        except OSError:
            pass
    for root in dict.fromkeys(roots):
        if not root.is_absolute() or str(root).startswith("\\\\"):
            continue
        yield root
        try:
            text = (root/"steamapps"/"libraryfolders.vdf").read_text(encoding="utf-8-sig",errors="replace")
        except OSError:
            continue
        for match in re.findall(r'"path"\s+"([^"]+)"',text,re.I):
            folder = Path(match.replace("\\\\","\\"))
            if folder.is_absolute() and not str(folder).startswith("\\\\"):
                yield folder


def compatible(path):
    # Read PE exports without loading any candidate into the application.
    import struct
    try:
        if not 1024 <= path.stat().st_size <= 16*1024*1024:
            return False
        data = path.read_bytes()
        def u32(pos):
            return struct.unpack_from("<I",data,pos)[0]
        offset = u32(60)
        if data[:2]!=b"MZ" or data[offset:offset+4]!=b"PE\0\0":
            return False
        cpu,n = struct.unpack_from("<HH",data,offset+4)
        if cpu != (0x8664 if ctypes.sizeof(ctypes.c_void_p)==8 else 0x14c) or n>96:
            return False
        opt = offset+24
        section = opt+struct.unpack_from("<H",data,offset+20)[0]
        sections = [struct.unpack_from("<III",data,section+i*40+12) for i in range(n)]
        def locate(rva):
            for start,size,raw in sections:
                if start<=rva<start+size:
                    return raw+rva-start
            raise ValueError()
        table = locate(u32(opt+(112 if cpu==0x8664 else 96)))
        names = locate(u32(table+32))
        exports = set()
        for i in range(min(20000,u32(table+24))):
            ptr = locate(u32(names+i*4))
            exports.add(data[ptr:ptr+80].split(b"\0",1)[0])
        return bool(exports.intersection({b"SteamAPI_InitFlat",b"SteamAPI_Init",b"SteamAPI_InitSafe"})
                    and {b"SteamAPI_Shutdown",b"SteamAPI_RunCallbacks"} <= exports)
    except (OSError,ValueError,struct.error):
        return False


def detect():
    name = "steam_api64.dll" if ctypes.sizeof(ctypes.c_void_p)==8 else "steam_api.dll"
    for base in dict.fromkeys(steam_roots()):
        for folder,dirs,files in os.walk(base/"steamapps"/"common"):
            dirs[:] = sorted(d for d in dirs if not getattr(os.path,"isjunction",lambda x:False)(os.path.join(folder,d)))
            for file in files:
                if file.lower()==name:
                    path = Path(folder)/file
                    if not path.is_symlink() and compatible(path):
                        return str(path)
    return ""


def worker(library, appid, seconds):
    os.environ.update(SteamAppId=appid, SteamGameId=appid)
    Path("steam_appid.txt").write_text(appid, encoding="ascii")
    api = ctypes.CDLL(library)
    names = ("SteamAPI_InitFlat", "SteamAPI_Init", "SteamAPI_InitSafe")
    name = next((n for n in names if hasattr(api, n)), None)
    if not name or not all(hasattr(api, f) for f in ("SteamAPI_RunCallbacks", "SteamAPI_Shutdown")):
        print("Incompatible Steamworks library. Try another trusted steam_api64.dll.", file=sys.stderr)
        sys.exit(78)
    init = getattr(api, name)
    api.SteamAPI_RunCallbacks.restype = api.SteamAPI_Shutdown.restype = None
    if name == "SteamAPI_InitFlat":
        error = ctypes.create_string_buffer(1024)
        init.argtypes = [ctypes.POINTER(ctypes.c_char)]
        init.restype = ctypes.c_int
        result = init(error)
        if result != 0:
            sys.exit(f"{name} failed ({result}): {error.value.decode('utf-8', 'replace')}")
    else:
        init.argtypes = []
        init.restype = ctypes.c_bool
        if not init():
            sys.exit(f"{name} failed. Check Steam sign-in and game ownership.")
    try:
        print(f"Steam initialized via {name} for AppID {appid}. Timer started.", flush=True)
        Path("ready.tmp").write_text(str(time.monotonic()))
        os.replace("ready.tmp","ready")
        deadline = float("inf") if seconds=="cards" else time.monotonic() + int(seconds)
        while time.monotonic() < deadline:
            api.SteamAPI_RunCallbacks()
            if Path("stop").exists(): sys.exit(2)
            time.sleep(0.1)
    finally:
        api.SteamAPI_Shutdown()


BLACK, PANEL, GOLD, WHITE, MUTED = "#000000", "#1A1A1A", "#F9B420", "#F4F1EA", "#B6B1A8"
HOME = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "SteamQueue"
STATE = HOME / "progress.json"
DEFAULT = dict(steamid="", dll="", low=60, high=120, gap=3, limit=0)
VIEWS = ("Queue", "Unplayed", "All games", "Cards", "Completed", "Failed")


def parse_text(text):
    rows = {}
    for line in text.splitlines():
        ids, _, name = line.partition("#")
        for a in ids.replace(",", " ").split():
            if not re.fullmatch("[0-9]{1,10}", a) or not 0 < int(a) < 2**32:
                raise ValueError(f"Invalid AppID {a[:25]}")
            a = str(int(a))
            rows[a] = [name.strip() or f"App {a}", None]
    if not rows:
        raise ValueError("No AppIDs found.")
    return rows


def fetch(sid, key, result):
    url = ("https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
           f"?steamid={sid}&include_appinfo=1&include_played_free_games=1&key={key}")
    try:
        with urllib.request.urlopen(url, timeout=45) as response:
            games = json.load(response)["response"]["games"]
        rows = {str(g["appid"]): [g.get("name") or str(g["appid"]), g.get("playtime_forever")]
                for g in games if type(g.get("appid")) is int and g["appid"] > 0}
        if not rows:
            raise ValueError()
        result.put((dict(sorted(rows.items(), key=lambda p:p[1][0].casefold())), ""))
    except urllib.error.HTTPError as e:
        result.put((None, f"Steam HTTP {e.code}. Check your Web API key and Game details privacy."))
    except Exception:
        result.put((None, "Library unavailable. Check your connection, Steam ID and Game details privacy."))


def bar(parent, **kw):
    f = tk.Frame(parent, bg=BLACK)
    f.pack(fill="x", **kw)
    return f


def label(parent, text, size=10, color=WHITE, bold=False, side="left"):
    w = tk.Label(parent, text=text, bg=BLACK, fg=color, anchor="w",
                 font=(FONT,size,"bold" if bold else "normal"))
    w.pack(side=side)
    return w


# Font Awesome Free 6.7.2 by Fonticons, Inc. — https://fontawesome.com/
# CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ — recolored and rasterized.
ICON_NAMES = {'Import TXT': 'file-import', 'Fetch games': 'cloud-arrow-down', 'Settings': 'gear', 'Queue': 'list-ul', 'Unplayed': 'clock', 'All games': 'gamepad', 'Completed': 'circle-check', 'Failed': 'triangle-exclamation', 'Queue selected': 'plus', 'Queue visible': 'layer-group', 'Remove selected': 'minus', 'Clear queue': 'trash-can', 'Export queue': 'file-export', 'Start queue': 'play', 'Stop': 'stop', 'Auto-detect': 'magnifying-glass', 'Browse': 'folder-open', 'Save settings': 'floppy-disk', 'Fetch library': 'cloud-arrow-down', 'Search': 'magnifying-glass'}
ICON_NAMES["Start"] = "play"
ICON_NAMES["Cards"]="layer-group"
ICON_NAMES["Steam QR sign-in"]="user"
ICON_NAMES["Fetch cards"]="cloud-arrow-down"
ICON_NAMES["Re-scan"]="magnifying-glass"
ICON_NAMES["Resume"]="play"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_command():
    if len(sys.argv)==3 and sys.argv[1]=="--launcher":
        exe = Path(sys.argv[2]).resolve()
        if not exe.is_file() or exe.suffix.lower()!=".exe":
            raise OSError("Keep the launcher in a permanent folder before enabling startup.")
        return f'"{exe}"'
    python = Path(sys.executable).with_name("pythonw.exe")
    if not python.is_file():
        python = Path(sys.executable)
    return f'"{python}" -I "{Path(__file__).resolve()}"'


def startup_enabled():
    if os.name!="nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key,"SteamQueue")[0])
    except FileNotFoundError:
        return False


def set_startup(enabled):
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,RUN_KEY,0,winreg.KEY_SET_VALUE) as key:
        if enabled:
            command = startup_command()
            if len(command)>260:
                raise OSError("Move Steam Queue to a shorter path before enabling startup.")
            winreg.SetValueEx(key,"SteamQueue",0,winreg.REG_SZ,command)
        else:
            try:
                winreg.DeleteValue(key,"SteamQueue")
            except FileNotFoundError:
                pass


ICON_NAMES["Quit"]="power-off"

EXTRA_ICONS={'github': {12: 'iVBORw0KGgoAAAANSUhEUgAAAA0AAAANCAYAAABy6+R8AAABOUlEQVR4nHWSu0pdURRFxzzHF4hoCpVrYSGCkloQIR9gp2ATUqSI+gXW1lY2FnYG8gNC/kD9BUM6CQFRfCLKLa6ow2bfcAi6mgV7zbnnXI8AqFWSF3UW+AYsAMPAFXAIfE9yqtZJnlHrQtxQH3077tXVgqtpEFRP3iH9KXkdIOoMcAx0gElgDpgGzoAW8Bc4Ak6BAeAj6nb55Uwd4Y1QBxtqWxUwDwjsJ7lT+9QetS65P0kb+FFwn3qAISDApRogSZ4aKrVaAecFN1SVsQIsJzFJp2ktSSfJC7BYlK6r0mQbuFJ/qivqBzXqsLqo7gFLRekAdUx9UHfUXfW3Ol6sjartMoBn9VZtdX1/LoXNotRdeNRfjX19+ddog/ioPqmD5a1XvVBv1K//X0SXOKGuqb3dm1RX1akm7hUXt1SCxl/zbgAAAABJRU5ErkJggg==', 16: 'iVBORw0KGgoAAAANSUhEUgAAABEAAAARCAYAAAA7bUf6AAABtUlEQVR4nH2TO2sVYRCGn9mc4yUiiI3VgTQRFNEYISJaKGlEBAvxB0QbCytbC9HGxj8hKYRgI6Q5xEJsLASt7ERIpUiMgrckevaxOPPFdXEd+JhhZ+ad2XlnghR1IiJGac8DF4AjwB5gHXgFLEfEi3b8NkDqOfWJ3bKpLqnTzbwmwBV1q5GwkUlbqTcavk/quTbQCfWnOlJXMuhf8kUdqnXaB9UItQKeAaeB1YiYUgfAVeA98BHYBwyABxHxVn0NHAaGEXEedT6r1OoHdS//EXWHuprxtXqmAi6lP4CnwA+11/H6wAgYZnwAl2mxcTGr9Tq6KCQcb+SsVMBkI67KGdn9N1bZQZHJKgdXZCYiaqC3Td3fXfTTf6zhWke9nW19T9pmOrooYNPqm1wH1Tuoh3LKy+q9tB+rN9QqX6gL6sPGDv3K3Tpa0BfTcU29pX5W76ZvZ+r7jVXYTHupAFTqAfVdJp91fEP7099PvZCVvyXAmjpQg5w26mwum+pX9WZ+35X6eoPWNfVUaaKKiNrxWb8EZoFFxue/uzXTCcbUPwJORsTzzKvbFBZ7zj/nXjqdKtXb8b8B2mBM3tH9q5QAAAAASUVORK5CYII=', 20: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAACPklEQVR4nJWUzYvOURTHP+f3jGEwJclYmLyWpiwspJSFyYKNJVsWbNhS/AMWytaUspW1WVhKkxoayTDeQg3JzlsYM555PhZzfrp+xjM5dTv3dr/ne8/3nHtvUJhaRUQn5/3AMLAP2Ar0AZ+BJ8AYMBYRHTUAIkKaplbp+9Rz6ku724R6vBm/GOGQ+qAI7KjtHPPFvLSb6vo/iAvCHer7RkBb/ZmjOS9tSt2ghlqhVin5cQJm1KvqwyXkP1WvqF9yfVttqa3ILM8DFwCB5xExpLaAk8AQ8Bj4CqwEdgLTwEhEzKp3gd1ABZyKiBHUfvVt1q+WsuyvTi5iao86XtT/ldrXAxwANgJtoAf4AUTWuurC2ckxk+t5Fq7eMOqlPGU2TzyUWbSWyLKVfpc6l83rqBcrYAsQQC8wC0zWcUuo76R/BLwDWsmzvQJWFCRVkv+P9SZhbcsr4GMu2rm5KevZVT7QyhIM5Kgz/1QBU41MT0dEJyJ+dmOMiHZEzAOnM9sa/xR1TzZoTr2T88vqtm6k6mb1QjZnPn1H3Vu/qPF8fmfVE0ncVl+oh5NkWfr96qT6rXhddefv/7416uECcFA9o35Q36iDiamv0Dr1e6Gu9EdogK/lxoQ6mPIGCrn1k26lglp2fb9v/OYzfxZ1lTqWgA/qLXXUhc+6/M161dcNwgl1TfJUzSxWq9eLUsyqaxYhnS4wo+raEkNTXs6PqveypqsbpD3qMxeadayIWfyfqEtRg9Tt/8BtUXuLmCj3fwEBmUrpiGMs3wAAAABJRU5ErkJggg==', 24: 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAC8klEQVR4nJWWy6vNURTHv+t3jpRHXqEkUp5F5DVgelOSEmGsGCgDijK9lP+BAQYyYSJFXUQe9+Z6pLhkIFJuChFxH+ec+zH4rX3OOj+/w7Vqt/fv7LW/3/Xaax9TiQAVM2v4OpO0TtIGSUslTZdUl/RR0oCkfjN7E85mZjZWhvsHic/TgaPAU6BOZ/kO9AB7AYsY4yHZDbwrADacMI5GQacP2NiRDLBAciIcHC4BK8qYk4749wiwz7GqnTw56cq1AlAjeFTzUQ+/Nwr6APvbPAskO4NFALeA+//wJspD4LqvkxGbm8VFnsBpkl5JmisJr6pFZjYIdEnqljRH0mtJn11nlqRlkn5I6jazq8BkSR8kTZWUuf4aSaPJq2NuyajPg8BUNyLpTCjJbZW8/Jt5Bl4VInOgCQC8oJXURLiwSOBAVR+VSOjzDOCbY9Qc8zFQEbCBVjLT/BKY6VY2R4dqTSMDpgC9IU+JcLWAQ2EjbW7reBc6CK2iWukRiRE6mElaknQlVSQNSXriHvy7lbiklmVmLyS9kRTPL82UV1yUmqQxM2O8JCUyXPiekTmw3AJJmhzI/8hLJ6HV5yYqL/0otUx5F07SUB6+NX5w3DmSVPFSXyxpnvJUJEM/ZpKeB+szXx8yM8ysFso5U0G80qpA1czq/jwcdQPHAt6AgPnkrR5giLyRApwDZo/XHb/gp8I1ST3vB7AgKV3xjQFgE3DRlQaB88BhYL3rGq1usAo4ApwF3vuZRFD39fVozRZacs+9vE27dLluyoWAtQWdesl6ezPOPvcEpeNOdhnoB84kb4Jxqcoe0Xo+iiT3mhEgT6gBi4Cv7u4nYKNbP4k84W2lTqv1PCiAp/fpJ7AiOhPbx5Zg2ShwB7gEnA46Vpj7AlEM3a6IHS1MQFuBL4XYfwghLhL1OkGq1l/AHt9rf8pLyJYDNwLR27949Czo9QLrSj3pRObrHcBN4BqF5yJ4eAG4y//83QoEGe0VVh6CElBKOogk/QaYREEfdGNzdgAAAABJRU5ErkJggg==', 28: 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADrUlEQVR4nJ2X34tVVRTHv+vc64yKv8ofjFj+gIpIywQLgvClwF5C7CEiQdDsQSiCqIfoTyh66Q9oMCofpTAhIlDKyBdRjKGGwOgHNIraJKPO3HM+Pey1u+uczh1n7oLD3ufutdd3fdfea61zTQMEMEmFmZX+vlTSDkmPStoiabWkUtJVSZOSLprZZNjflVSaGYMw2kA7Yf448AEwAfQYLP8AZ4E3gbGwv1gUKLAJGAfKBkDpDsSnqXMFeBcYaRIZBNr18Tngz2BorsV4UyrXmQu//QA8PC94YHoggNx2Q9VdQJsOzAK3AvunWsED6N7gefM8e421OX9yqKuWPZn9dWB7PHPzCZLGJF2UtFZSJakj6ZjP9yvd4oXILUknJN2QdFRST1JX0oSkJ3ydyPYT927Wx2lgpa/dD3zonv8InAQ+Bo4BnwMXfG0ceDBE8g+3dcfH92ohBx4LYczn+xPQpZ5aGxiQHsCGMO8CRkqvHPKSdGe2SVI28qok87BmWS5p1MxKoAN0zGzKzKr8Hh0zsymgAAoz67ntFW6rcNujjiUBy4Bf3LN8SQBuAhtdx/KY5y2MazrACvopWQbbE8CIgCep52i+mW/UzmMREu7N/hZCPWCXgCMti38ByyOTIcBzBL4PgJngoULS5qyr/hlfNrMZwBZV5OvScfDzwX62tbWQtGpIwwuVNsdXFZJmww85rPf4LWbYUEvCo7W+ZW2ukDTVArxZ0n2es0MD+/6d/h7z/0oh6eewYEoRGJH0kplVkpYshrWn0qjvfUbSQ0p3pwjgk7kcTvtti13oGrC7YXBganlBsfC+iVT9ckWM9WFLVvomKHxN6qMAN4C3/lNcGOONnqK/Nsjk7nYmKr8SlMaBMeD9wH7anfkU/6whVDFgNfARcA74O+xrK0xHYwhXkjpJVvwSWAd8QV2+5f+No+M2jjdAImgumVPAGsBieTvsSjM+7gMeILXLC6QK9GwGC8D5c+kF+h8ITcmt9vXa/gB+MiheAtY6mzWkcC5pu1Q+Pt8IaZbsyGlS9+oA1vX9FSnnDko6q5QC25XK3WdKKbfU186TWl/V8KGtT+evj98lvSyvYrUy7MACtpLSoE1yx+qGfZnxvsC4Ckx/A3ZEjJqX3uALM7ssaY+kU8Hzm5LuSJppYRWldJbmTL+TtMfMLpFKcDNKfYleAa9R/76ej/GLQe8q8A79i7ewnk49R+91B74Cnm4aCkf0CHAKeJth/sI0HOjeXWvwXuap8f8CAQYzxoDUJUYAAAAASUVORK5CYII=', 32: 'iVBORw0KGgoAAAANSUhEUgAAACIAAAAiCAYAAAA6RwvCAAAEN0lEQVR4nK2YS4hdRRCG/z5zYzSDC81INEYDmjjRqIkgbjIrcSHuBHHjQsg2K8VsNIiPrYssJBJERZIgoiLMiKALwRc4BhWjqIiMg4gYTHQ0vmbu43PRVffU9NxzZ+aahqbPOV1d9fff1VV1b9IqDRhLKXXD+yZJk9avkHSxpK6kXyXNS/o6pTQf10sipdRbzVYTgARUrgy4C3ge+A5o09z+AGaBJ4HdBaB1g6jC873ApwMMdoFO0XuFTAd4FbglbC6tFcSYjVuA1wYY7g5hAwPTLVhbBB6nZrhaK4g9wJwpaa/B+DBQkam3gEuHgglobwZ+CSA6/wOMM9MGluzbJ8BmPyq3nwp0E5JOSrpaUkdSq8DbC+sI3b95d9nSQduSNkh6X9Idyretl1KiPJLpwITT+QTwMHBqBEa+JfvGQ4FRZ+ZwtB1B3DMAxOkw3wLuB74H/gK+AN4EXgJOAG8An5Gv78/AAXLMcTtfmU4/aoB9fQzkK7XBBN25OiZ4EqiADUHhJcD2gY6W568EtoT3C8hxaCYAcf0fEOKVyMGKINAHYvPuS2OF0bHYB8zFoDhT6PajmoqLjhsbTlnP+jnq6+Zg6h0MZqSKsoGVH6hjDNQucFSSKmBc0pSyt7uBnr3PSPoz7jalNDRvpJT6tyClhK3tSHpZ9W2T2UqSbgc2CriV5THC2ThDfd+HR8IhrWDy8+JYnJk9laTrDJ3vsmtI300pnSVn39Eyp/qstIyl4/a5F8aWpF2VpK0OvtDxo+1mbUlqlWa65hxfYXNbJWm8YW2rH/HOQzNdTaXAeCVpqWFywsbzAsYYuaxBZ7uSdKb46I55gy0e2T9iM0b2NkyfrZTLuwjAr9j1km6ScngfFYDdOIALJd1Z2PJxXsBWYCFcXciFTAeYDgpbIVo2OrDPW2BrUeeqx4rI6rZ+B7b54veo80zZjljQG5WRRM6+ZZHkzx9G4YMh0JwG7gaOGTOQ0/khYB+5hBxvYgXYBEwAtwEPkhNnZCAGMoBH4uKrgL8NyBJwmJxlD1LXD95+A5426mOR7UfwqNEdW1ndefReBK4pFRw1IWfhGWAzOSGWbSqutWfPsjsMvCfRQSWms3Gsr8d2lsh1xAL57BzMbnIhfYRcCJ0CXiA74TCHHZRTIhsd8glcS1GPOCv7TfgfWzBt38eB7cAkcPkwx7TxI9MzyPn9qB8oWXUlLRufNcF/bXyb7Ly7gJ3AjSsWrwQy2wDEQbwyEIQrIceJivqH1SIr20/Axmh4AJCPCyC9AOId4CJCAdUExgE9F5QsUp/3/DqBRFZexwrqRhAlGHs+QH0V/RbMkcP1MCCz1D/OnNlDQW5thRbLi94dwIvUPrOwBiDfmGzbjnlvucmyDaWH8N8IMCnpPknnJD0l9TNqlK9SSj1gv6Sdkk6klL4sdY3UzKnW/9/G8vWrHsV/TaNTvBukei0AAAAASUVORK5CYII=', 40: 'iVBORw0KGgoAAAANSUhEUgAAACoAAAAqCAYAAADFw8lbAAAFlElEQVR4nLWYW6iUVRTH/3tGzzmdMq+JmWA+GEU3yILsgmTaRewCgYFgFBi+9BAWBF0oEumhm9FDFL5UrxYVBZEhhoEPKWRQWKTZhTIvqZWnzjkz8+th7+W3Zp9v5sycMy34+L6Zb++1f3vttdde6wvqQoCqJEIIDfffgKSFkuZLmiNpQFJd0ilJv0v6KYRwJNMzRVLD6xlPQoeAFUkyxcCFkm6VtFLSlQlysKyrpGOSDkjaLelTSTtDCENJTzUB0ylwO8iqe14GvAOcZqw0gLq7GiVtAL4HngYuyA0xUcBgkMBFwLZswFq62kH5CYymu8lR4HGgP40xZaKQlfT8IHAyKa8nuHZg44lBm+wBluSr1y3kK06hV94LaTidQ8Daji1L83K/6QAnY8HxpOaeH+oI1hoAr6aOIyWKc1/rVsySfvLmUgD3t4WlsOT6FpC5Vb2v2oapZVc9a1PLdPgJ2/tR4LrEUskhK8RlX0wMPTaADTIC3AIsATYDP7YYrJX4SR4FtgDXA1cBf2STBTgInGtcTaDp/kFqaE5uHfdlE5sBPAX8nd4fB/YB24F3ibH2E2AvcCS1qQEvAednuj5y7/3YW/xK+yVflnXwz9uIFp+K8x3gEmA5MKuN308HbgCu9nsB6E8WeyEDNMsOAxdjUciB5tb0z29lkzoTHUpcqJquMadN+j8YbLo/02bcrdavEkKoA4sUz24keQDzj7k2liSFEEj9DCwAIYTQCCHU02V5QTDw9H9+rs8rWYhqGmsNMDeEULdZr5bUp5j1+EQlpA5XAAMhhAbOuR0YrRILm1RJplRP9yWZUey5IWmapFWSZKArygZxnTZLGgaqPcl0msE2qTCQ1026bou/YBD4IfmEDzW2kXakdhPPcFqI8/ktJX5qLN8B/Uo76x+343KHXpv8rPvsZnzQSroWAf/SHLvtfhpYXFFMegcUzez9xMC+TsvdcTbeqSQfb0g6JOmgmpffngclLagolg/SWP9QghvqNaCXFC1QLF1accypKFozF7NsRYVl/xdxm7M/G9vLQEXSSAsdpmB2GwWTEhf8+yTNbNN0pCLpZAsQi3OLk8Kegzqd81UE/jyeStKpiqTDkmoaG8dMlqfl6VX89GLZ0VIVZbbB2eauSTosYCbwW0l4slBxAphLi/N9ouJDHrAzi92e5TCW9LRoOErMYADe9srxOeLEAKsOcn3J2P73Lt95k4PLxU6IF2lO8Qx6XHADy9sBD1CUNnkFYSzP+Q7XZlDDwMvA+zSXJHuA+8iS3y4tOhu4E/jQ6S0rHo3lxnwpvqIovIaBe9L7dcTz1i/NCeBzYCvwBDDDdJWADQCPAK8DO4iliIdpBdkA9mMrQeErG1IjXyE+D5wN3E2svUeJZ7KXj4E+WifKFeC1EpDcJ73Ysm9MeqaYRQMxizpI8ycYgDuAS4EnWyi9xqBKQK0Wmwf8RVGZthOz5q/E2ixgK0WRbt3rZmRKv03vbgceBnYTXeFL4A3grCZlzaB28lSBbxxIOzEDbSg1gIN9z3UwpevSu0XEMvcuYCmwsoPNY7BfJF3tltzefUZKAcsUWm54HkXdbrB/EvPSrhOULkDNKMeTQc58A5Oy85tYatSJX9d2SjpH8QgzwP2S9ioeu33p2hhCGKJI11oB71GsjxoqSiCTRmKpS1oVQthuLO0sYC5wE3EDQIylZb51GpjmLddG797Mcvly14A1qW1nK0cRspZmbmDXSLr/MglQ/9nxBLC6K0in2Cy7gOZTxCICxIShW1CbrMlu4LIJQeaw6Xk9cMgNUCeeMtM7BN2XLfsx4DFgaj7WRGHPhAlgFvAoRUz8mTZx1Pqn+67U5wDwLLAgb9MTyaw7FVgBXJ5+t7QmRXhaCNwMDLp31XZ9JwPbk/qemGh0ZcX/ALR/K77qx2vWAAAAAElFTkSuQmCC', 48: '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'}, 'user': {12: 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAABHklEQVR4nE2OwUoCYRRGz73/6KjRoqRNEI7P4D4XQVpEyx6jhS/gM/QaLloMUkzQolr7BkJC7aIkhJzJ+f/bQgO/7XcOHABsiALkaTL0WbLwWXuRp8lw+xMb4eQKv0yT09quZqufAECloeSL0Ktfzh5shNPJvKMAqnRx+BCsCMEKHF6FY4DJvKPa2ZsEgGA8I+LiqsZxVWNEXIAXgH8GG+HMkDxtDXyWTMusPc3T1sBsnbZuBBEwALNuVIzf2gDxxdGryFMJsGHg+/aw2dip3mByHkqrAGgkKxO7q1h5Lf33L7ER7reeZNUDd1J++o0KZhA1HcWHf4yXs54sx61+rab3xdJKWPdszcd1ifI8nEUq7GN4BBWQbcpAMbwK+38FN34X9AvI2QAAAABJRU5ErkJggg==', 16: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAABv0lEQVR4nIWSMWtUURCFv3Pv27dLUBdipaxRy2hlkUIQIlgoIjFg5X+wsNIqLJZa2fgbrEOEkEKSFGIh2OmWoi5aubK6xH1335ux2H1mI4gHLtwZzp05c+aKGdyRhI+2l07lCs/k3ABQYHs8snvH7nz6WnMABOAwDV93WmkQ9/MT2UoxrByg2Y5KP8o3+WK1yuX+GIHAA8DeLlHC0yCu5+1spRiWEwlJqBiWk7ydrfwaxHUJ39slAgSAq6zWipdxr2olMwj3KhrL89xpR/YBqKAHRMDccXccMCAi3s9zD2fsIq53msW37FXzZLxkQ5tWbgcmg+ptY7G8wk6/4BEu8D+S3KdFDl50Tud59gTj2kzTy5TKBwu3+l8AaleZexj4D+Y5WZ2QsGLzzMWsFe9WFctu2GyPIUZ65bh6Ln1+V3NVX8abZ+83FvQ45CHH5nz1qYWWLE0O/GHr9sen7gQBjLfOrTXbYTP9NHfzEin8pdEUlOXHg4qRr7VuftgK3iWAbzDB3agkNQTxyJEablRMcJlteJcg31k6XyT1sqBm6biOLv+wKXgmVDlja9iFQLIkNFCc/sF/OSpwRcD5bsnSbyJz0kYYdCOuAAAAAElFTkSuQmCC', 20: 'iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAACYUlEQVR4nI2TX0sUURjGn+c9M7Oz7ooQ9Icgs0gDIYi89CIvJIICI2P9CH6DLhW97KNMXZTohdGFfYAo6K6gDbtJhTBX3Z2dc87bxezqjGvgCwfOnPM+z/zOed9DnAlVCAnfXht7FMVYcpZTACCBfsoOsVp9/vN9P6eok5JJAkPCpxtjC1GVG0JOq9dYvcaGnI6GuZGujS2Q8JrAFLUskBAEjtZvXo3I7yZgvdtVJ8wFXuGiiMZZPQwt72CuuQsFSGiZaAuGgIaQJ2Fd6t3U274JAAhhuqm3YU3qHbinBBRbhf1TuIc9ND8KwJMYCBIA4SXgjZKmbPSxl63bAER10EgVgEK81V8lTcloBk4BRrFZzw59K4wkUNVMFZoPzcJIguzIt2KYdQWIGbgBIxKKBMLZ5o5aXZQAqNRMGAVkFJCVmgklAKzVRc41d5BA+hcNFKpWwM/76O3obDQkL12G+wAgIb5kx/5V9dn2h/P66KwJz/bHuXkJjGoZIjjZXD75i2tt3r5SJ+5Z50ZcJhkAmNCHMOZvp4WvnP+xe6JZyclYXDhIrl2ujsSr8GwEAS7B8PTwCsAprMUfUJO9g87S9cbvvb6W/Un73eitoCKbQc2Mu5aDdfAoXGbPjIGBmGEDd+y+ZR3/uDq33dRliORnnoxo5E0Qy3i6b7vWQUkIAVMahFgHTfdt18QyYYy81mQyApDTdIfajcqIPEhbLiMZkYPV7AcJkozSA5eFIzLVHWo3uAKf95H6F3DwvUdwwSBzjc4XqsYJZCr/5zg3BJkKFHfzDwBKfIbJC3hxICgMcy2Afy9nFKd5KqXKAAAAAElFTkSuQmCC', 24: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAACr0lEQVR4nJ2Uv28cRRTHP983e3trzElAKGxEchY0INGmiCiczlGKQ0FKWiihITUFIKChBBr4A6BxpCjkCrDSuEFCSo2gCdghIkjhR4HO3r3dmUdxt9adfeEgU+3OvO9n3nvznRELhjsmkQ6vn34+X83eTckvpMTTZvyO6ZvRqPngiVd/udPGHdfrBPA9TO+TDm72z+WFXQ+Z1mKZiAmCQSiM2PhvqUmX8ov73y0Cz0Hdp/87zz45jtn3eWFr5Sg2MgWBHNyTx2I1ZHWZ7ndC8xJb9/4CkPCWY3Np7hIkvBqH1/OerVUHsTZTpunmApkpqw5i3enZetWE1yScXcIsZh76YLKbjE0aHGl+vS1PEg0uOD+rWwy93C5qFT/Z76M2gXDkaHVet7h8A/DkPxFwfD54huoEHPzOrG4xdFqGmb4gIQn3Y2B3XMJJKDX6clbXjpOWmlqkHG581j0V3hj/Gd3d45FACvlTQdWD+Hnxyt6bSy01qWzSL8DHX/c/CsHeCl0VkxloKi9p0ifZxf23ASFcLMl0mq24hukKsbzZfyErOO+NPaMs/dqU7BaD/R99m8Bl0qw/Hzp8e95zjxKv4wG6QgQY7zz3snk8GxvWcbMkl7kcpaSM+8hv51t3vz2um4O2C4fDja1OzodBOkv3oVaFyonut+sD3lm5tLczC9YscHRj4+pjPfsYd6pDT+AnXqCZIq27IkOiGqWrxWDv05aj9qMcbgy6j9tX9WGKKYK0vLfuRAvQWbFQ/e2DYvDz0LcJckcM11fGyn/Iuna6HnsS//2wHGInlzVVupufii9y7l5pEl4p38p74Uxdpf8FBBCEuvKU90K/+iNckHADkNhk4rflnlucrzO50pvQ3n1Xf7Lpv5z2snwnb+2ZI2iS30rRa9mjUWUoRa/lfgvgH/i3S/qcaouLAAAAAElFTkSuQmCC', 28: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAADWklEQVR4nK1VzWtdRRw95zdz73tJTJOYRU2tfRIqupBWSCsoLiKISpGAUAS70lUquPA/SPMHiCuF/gMVQxcSY7sRkoUoSLNwp1gL6YcRSiBfTe99986cLp7v5aXvI1o8MIs7M+ec38fcGaIHNAfjPOK9yxODR09UP4PpQijxAgA4hz+ieCXZKb7gB3cfNvd202E/8b3FyRNJGq/6qp1FJhSlAACJJ1AhQhZ/cXTn+e6fd3qZWIe4GqZanBj0Fr/zg3Y2245lXkgCIAB5IWU7sXRD9mpRlkv3FicG27l9DbACx3nEHOnFZMSdyrdC3Qye3CeToBl8vhXqyYg/NW7pLOcRsQJ3uME0ggDC+CHqMYLsILVAOtRjhHihye1rIIEkhGsnhynUVIdBXYJoEWCqwwDV9OOLwyT0eJl6k6HeS/8BBwxaEZy7uSNwjSki2P34NQiITBEBrPGN33daFehlAKDRZECQvkZqBqmjri1IAakZiCtNbmcMHRwQl0BMTVQLS39Kht3pbCsUbDSbrW1SqI64JN8Jv27E+uvHVtczXIIOzaC5gTPre2V0MyGLq9Uxn1QGaKknU09WBmjVMZ+UWVyN0c08O7O+187tm0F7JiR0+/PjA8+87D6h7LyCJgGAjrekeDX5G1/x47WsW+0PhQTqxlSiuf0stVwb1XJttPU9B9ONqaTbH9xbGKAWOpt1KG8BTl0qcmCiPVVdO3k8+OK9WOI1RRwDaGhGSghQpOEv8/g5L5OloXM37z6uccCguaDLU0l5YmMOxKe+aiNo3nDdwMYIuTYV9aW/PT7P2dWi3YRNcQDAD5NHiiJ+mwy76XI7IESVAAH2qLEgQHBG7484FLthedfb+2Nv3doGGqfK9uMA61lYSIbddL5Z1kOESHoSnoDrOghP0ocI5ZtlPXnKvTmUh2/aNU3LcCRi9n3tYjrq3s43y4Jkyl5Rd6sUQZJpvlkW6Yh7J1uqzZKIWoajBGKlVqnv4re0Ys/ldYF9L8HeEBArKZFn8c76Bl56/qO13EioeOjOpFWr5fmTiwMAActzoTJgtaPj8UyzBwhBryClgD43579HREp5508D/0RL6ml4Evof3gAJ8GSUxlsGFnk9PAj3zdOkJ39pJMg8LTwI90PkdQB4BJAumUxwjme8AAAAAElFTkSuQmCC', 32: 'iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAD4klEQVR4nK2WzW9VZRDGn2fec869vdxWRRMjxfJh48IuMXFJ3SgfSdkQFgpuNFHBj/gXlP4DJhgwcY2rigZRQo0LytIE2cnCVKAlaExQYnrT3nvOeedx0V4C7bltKUxyFieZmd87b2aeeYl1TJMIPIK4eG5od9YfPnHXQY/YCQAWcMuMF/N2PNV3aO5m13etfNwIbOHC0LGsHj4PCZ9TLhSlAABpQjAjYqG7eTt+1jg09/V60J7AbmDnx11HsybP+qKQl4oEjFyKkyABniUM1kcs/qdjjUM314RWAjUOwwS0eGH3i0nw6wzsi6VEIFT6AzFJSLkWitJG+sZu3MY4yAn4Sl+rLG8URkDB4om037aUuXsv2PKpQ5G7J1usGSweJyCMVueuBr6OOD4OI/AmOhKN1X4PQo2GXBKwTwIxWn2lqxJJIAGdfG246cCgShBau7mWAkFFkMI2XBruJyFVxK178idtq4AkJIAnf5lpGXCHCQRC62YixACJ+BP7Z+YlkBVx1RVeRpiYgAv4CTVSrlXdttLkctRIAlMkhOnqJqsGTsMFMHo4U7a8lWZmQu9hFhDTzKxseStLkjMCiOnVI9ETyAk4JmGNsRtzReEfhhotCQzuKiW4BC1/7q4yCQyhRity/4D7/riNSVjVDAIblbbzO9/J+ngq1Pk0ckHlcnACoEbEtu7lbX3aGLt1dtPStgp6bueOWhPvu/CGRwwBQEgwS+DnTgtfNQ7fmt2IeK9rAqire9L7/wI1tX2rprZvfXDOdHVPqg0U0BskUJeRPHLcZSRVA9+1yoSaRCARAZS6uifN/7k7YqW9RKoZXXRfSmgGBaMktpK6ZvDUs9f56q/F/RwV17vqJF3H+e93PV+v4SNARyi+HGrsrUsOlB0B1O8AJ9v/4nT/Wzf/roI+BOw6tH8YOpxk4YtQtxfQduS5ICJCPRSHIIWQZQTqhtj2v8pO/Lg+NvftSihXwhbPD52oDySnPRfy3EsabY3aHr4dwOXyWmYJM6Ldiif6xma/fBDKhyvbcaDWCBeLjkePILk5cZfgFqC0ZqHTjgfqB2cvdRnsdtS9b3YPNBv+W0i5rSi05sLdYLUxzWgx153UkhHsn5kHAMP03kBCzS3x3XTABouOx8eFAcuvgLbHdMC2d8rivSVB3xsMo1eiBLrzKDoSjJsf3pVmJHIJxreXXgFXopHQwqXhQUKvxELEk13KFnOR0sjCd8ODJGQAwCLfkWWWFRHi48jTCiPAIkJZZllay4eA5WqSJdWnbWSzPzoUyMgyLquTBKbP+LV83qdCSgrVe2wzJsCTjMhbPtXX8WsS+D8OgQPWPSaZSAAAAABJRU5ErkJggg==', 40: 'iVBORw0KGgoAAAANSUhEUgAAACMAAAAjCAYAAAAe2bNZAAAFUElEQVR4nL2X34tdVxXHv9+19znnzs1MMq2mCUYzIURDq4IPYkWQ2EArtjGxQgbUNx9sKz41T5LCEAT1H5CiFKTg0x1Q8qOC9CFTfNDqgwEtNRprJjVKTNHMTHPnnnP23l8f7r3xdjpz75ma+IXzcs/aa3/22vuu/T3ENqQFGM8gdX/2gQ/5Iv86iWMp4TCEaRBvm+GyiPNhvfpx+8m/vynBSKSm+dkIAiAWQJ5Bqs7v/5bl9pzLbA+CEGohCTACPiPgiVilGymm7+RPXPuBBAMhAvqfYQQQHRjnEcsLB57PZ93TaS2hDoogSMBGYhMAZY7OZgzlrfh869jVb6oDx/n+u3Fz2biXADAE6Z3b/1w+654ub8W6ChIJxw3j2S+Qq4JU3op1Meue6Z2bO815RHUmzzW2MsM9L88f/Jhl6ZISkCKMbFBRQeaQaECq7RPFF9/4w6QzNJ52sT8pkU75lrkUoSYgAECCKUK+ZY5Mz47m23LMVi8kkIR0cfd0+faOP2cZ94agNHEBozmAlHlaXesfRb7+YX7+xu1h3s3ixyUmANy+3T7kDHtD0KT4zRJYCIIz7K2qqUOjebcHMyhpAdznC0Jq3i9GJSH5nEzU/aN5twczUJ1SrQigYU/aRFQCFFVNCtwa5rXhvoZrVZVKb6AaNK5RSZA3sKrUQwrX3pl3E+oJyQgA5UtzrxYt+2TZUyLgGsMAsWjRyl76bfHE8qcBYKvDC0zapiU4EhL4AjJSaZuVSRAykuILJISl8QsZD/MIohZgb5p/sVxNl1rT5lNCaAKSEkJr2ny5mi7l6+0XtQDDI4jjxjTppEYi9S7MPeg8f+kze1/ZjTVAv1kDlCBAoWi7LIb0Vij12dbx5T82ucEn3xdEkmCtY8uvl2t6NAZdLnb5LM9ICUlS+O+DlGdksctnIehyr6tHm4I0grkD1IGbPrn8u9UVPhy68XtRul5MmRUzzhc7nS9mnC+mzKJ0PXTjd9dW+PD0k8uX1IFr6mm21TtGV/jWzw/t3JXFTzHooyli1hxuyfO1ldr95v2PX1ndGH/XJYDqwKnzUD42rvNQrg6c3nuj3FqdDpzUvL+MSoLrdJqN9WMTLfTPFOf7f0l14HDfwX11rT1IMdtyYHJ1NsUb+Pcb18nB2GGuM1tv29YWom8VIwBUF/Z/ht6+poijAuYyxymOOfpKQB21bsRVGC566Sf8wvKvNuZtBDMc0Pvp3IPWtu874rgVBKq+AY8Jwpi2DoHOQJ8RyIlUChLOdrvp2zu/vPz6VkDvWt/FBXjOI3bPzX3V7+CrWcHjVSWVazGUlVJMfbc38LubPwRjgspKqVyLoaokV/BEe5q/Ls/OfYXziBcX3n1E3lGZIfH62QPfaM3YD0OZEAMCOf5sNZGE4Dy8Lwy9tfTU1ImrP9pYoTswd0DOHXismOIvQq2YIkhuz91NAErmIJfRVV08NnXiry+PAnEQRABYeWn/bJv2e+e5r6qU7C6CDJWElOe0WOtvt2t9fPZLyytA31oYACwNrEIhnMpmbF9dKtwLEAAwwupSIdtpH2x5nCKhpYG14NCt/+vlg7t29OKfXGa7Q5A2fqDdTQlI3pMxpH/mln2Ej19ZlUBbWjriAKDdi0fztnsgBKV7CQLc+WpIedvtKVUfHfxs9rlhAHEEHoK0LTf3niUJDmJEH2HpCA03X+lPLh5G/1P+7l9um4nkYL7DAICbr8hwsn9XiHgAUfr/kAwUJRK7AQAnkQyLgwsMuokW2beN914SMJjvJgBgEWaL6PsUwp8O3fQX52H3GkiCnIPF9XQF3p0WwEUA/wHtJbEkiVxYRgAAAABJRU5ErkJggg==', 48: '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'}, 'stopwatch': {12: 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAABSUlEQVR4nDXOv2pTYRjH8e/veU9yjjRQcVEXk9k7EApZqoJYBIWs3kTBQTA46OCliA4S66CU4p8r6NC1dCtmqEok5z0n7/M4qN/pM34FEEfTiuXnyJfGT+qt9AIg/y5P69HkFculaXbSCSBekzSjrN6Pr9WVFgRUJfZ0/+ycfynmmJ7j68Xk7rDWs00ft0yoFL6Z/F2EdoZNeiyA7sNkqqSjatvUfi9vEGqupEck0S77g2a99dAikBdeVoY8h8v4KvGFEu6/SgGh2UlnHIyvStzs2ghLsv9PmGzTRRIxXb29cb1a5eSD2sMMvAuC2DH+WiIC9UEqAsiL8cfhdrrd/ih909gAoG29by6nQfezfKr3zu5YgHDb36zjohmlQe7CcxfejNJgs44Lku0HyJij+sHpsa/Kbun9MCVySmTv/dBz2a3vnR4zR38A16KeyqZRktYAAAAASUVORK5CYII=', 16: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAAB6UlEQVR4nF2SvU4VYRCGn5lv/44CmtBYEAQtuAKxUCSxNGhjaULiFXgDJEc6GwuuwEQ6KiEaQ2OCRht7ExN/kFBZIUF29+zu91qccwxhiilm3vfN5MkYo1Ift3Vi+Xr2WuL+3c0AiBJtjNd7Kwc/JNyMCOBjI0+RtgjFxeJY0mYbVbZRpaTNIhbH6pMAEhiMGsPJ/zTtzc4PTvwjQDYRb9nywU/OlZ01/d2Zv1EUem6yJQujzCgGg/hBURtJFta6Rm/y+/tribYIZnSnO3PLWcFbD95rGilW3WeAkPpilvsSsERmtG18CWASxvbCRJPUX9LCZupSZX7Ze+2f7i5Acim8q49ilSRkXcvvLCRzdu9b7WZokFQP0ymfqU5ji5Eh6ESvFj0EGGnbKmZTfqXqmkf/qUp2ByEzO8/gPA4Muw2QAJhpAmEGaKQJRhnOcB9SHGnHxig7xJEQyLwrRYRnAF0pEC7U4SjKDs+cyjYtBoYZ1tUiy30xy32xq4XZcEeLBeMVgEv4hQf7e9VJt51Ph0RSI1BdKdaVokCSmnw6JNVJt52t7L+XcAekPl4k6WpzFHfzyZDmmZkb7obnmVk+GdLmKO4WSbqqPg5o/DlmNgxobl594sEedy0LACHha0Qv0k+/NmydONb+A87m+cPL4WwLAAAAAElFTkSuQmCC', 20: 'iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAC0UlEQVR4nH2UvY9VVRTFf2vfc+/78PERhYLGmSGGhgRiY0IllsjMdM6fYKGF/4A4amVjMY0S/oQ3CYUOkFgRoj0NBUbGB7QWAs7c9+4952yLO+/xmBh3dT/2Xnuvtdc54li4YxJ5trf6Qxjo07Z2AMqBiLXf6q1PPpvnLNfZcaB5ZGfVBlYsEgdWZGd10RDkjubvOlaPj+mKPyHHe2vrOftPAGbaDNf+3GO3a64t0hEDSXj4D1oJYHZ35f3CuCTvKLj8Mr+sPNfW04evG54fSfsv3phozvvF7bULo5F/L9e6eiIddlIUQ4PGaVu/g+y7HPN2OdTl2MaPeteePwrLIAe31z7ojbhjlZ2ZvcpZyd0zNUA6zANPWG9o19PMr5cDgYRieAtAvt1x/ufS+TO9fn5Y9nRuWudWUlH1zaaH+SpAf2j3m2nOnc7QG0jTg/z5YPPpTR9TGFc/NH1Drir/sjxh52Z1bk0qBeaNQzOd0Ewn3jgCExQ4jsnM9C7A/UdIAH/dfe/kiRT3i6C3Y3SkTrtQiDY2FwDKUP0ek89Xn8sgi9H/riys6OM/XhrAMLYXq57eWQb5vxBY27pXlU7Xsb0IR4Y06SylnGNuxSHPUpNnqemUeQMtU8pL6SxAtzVTTe6cKi3s4KokYn8VQJXw2n0xcddW0VQvgPpJj5s6t8EIyXEd+Ss2GTP25s9Lg3phqKlz69keA5g7ps39Z575LQwMvHO2hDxBMEbBGHmCpWnSUe6vw839Z+6Ysdv9NGMbd5l10sxVjQmPicXxdMhmgLskvgZgF5m2SD6mqNYnD+pX6UZ5qgiFYe4kd1xCEnLH3UmFYeWpIswO0o1qffLAxxTaIr0+a0cfpj+vfhF6fFsEO+mNE2O3rhCEKpFifhlnfNXfmOzMaxbrh+5aGI8p+huTnXiYr+SWHxP+xEXrok34k9j6zXiYr/Q3JjvjJRCAfwH9KW9mkVvn5wAAAABJRU5ErkJggg==', 24: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAADX0lEQVR4nIWVO4xUVRjHf993z713xgV2TXwQMO6iyVJYG0vWytcmUE20w0enCXQ2moVgoZU9CUq9jfIysRE2MaG1EBNJFJdEhWxCFmYfM/fec/4UM6PDzopfd893/r/zve45xi6mZTLrEHuX5z7OW7bU9JQDGRBDy+q6p9OtxT++GO3bqffdoGP4RZ8JbSAgDAg+E9pIi49T7Q69gbSEW6YTzb3mrJnuemky093mXnPWgk5oCecGEpiuErT0PwFqmWz8u39l7rp+fFH9K3PXH7dvZDYBFG5G2v5mdq5o+/tJeislXsLIEDHLuCHju6aXzrWP3r4l4fGHF95uus1PrWO3f5GwR6CjwldX5k544HTW8mkqUVciz4w6irwwKJ1mO3ZV8WmCV8r94Z3qTvP3+vbm/DOdtU3bCexfnvuymM5ONt1IjGowczc8Jf5y50ASCSmFYCErHSpBgH4v/VxO8TILq30fB25ffP7DYiY7Wd2PdYwIw8op95S0XBbb8ylpuZxyx7CmQf2tVEdTbGrdKj1/w15d7XEKC1rCrUPcvPTcwSzzz5tuTILMDJMQDoKb9trdze1LszdxQGjoD8gsJbWxjb4GYydn4YgDmMIH+ZTvibWS7Rw1o5AwjOKRZcOaOjXFdLa/F8uPzBDXjmTOwkoEcNeb1MPe7zJlZgjQ5PyY0Usy43UAFlaimyFdfXqPiUNqsEHCk9JhapMHCh/qDq19e3ivGRoAqr1PCNopTQYyFFZmCFHt5k4SQPupdt2GUe3ud7fM2HLfEYhhJDCY1/fPThnMk4brY+ZmYGxxv7sF4IPur21I9rsNro00xsyqzYS7dfp1+6a7darNhGHZ2MHJAjLsN+usbWgJ/6f7uC6Sm41yeSR7QRnswKRnmHtuJukSAAtH3E9dW0kCqxv/qt5I66FwF/9GO7Kq0cSaIIXCvd5I62WRnRPYqWsryWDsj7owe7z1ZPZ19SA1w+H6z+tMIpmRin0eqgfx3XJx9fyIMxj8DlHLZO2jq+d76/FMMe2hyM0l4s6oNUg4Frl5sc9DtR7PjAMHZR4XjCK+PHs8z/2zLLeDNKKpRRK4QcgNghHr9Ges9clO4AR0HLyxPLu/NePvkXQsRQ4nsdeNrmf8Cnah9yCd29NZvbPbO/UQEWDRxO7lvfgAAAAASUVORK5CYII=', 28: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAEHElEQVR4nI2Wz2sdVRTHP997Z968JKa1lUqR0heyqbSFEnRbogvR2lZB2rhwJYiif0ArKLxk4dKdYnXnQpC0GxshXUjTQjEb24KWgiAlqSUUQ6qGNnlvZu49Lua9tGleUs9m4M758T0/vudesYnYJF5jhPbU3nd83X8VcuvH8ACI4GtayVvhw/7jt7/r6vby4zYLsBZI+sAPuEGLaO0sIj/gBh16/0n2TwygoC/CSlyQo7125miHlbgQo758kv2WYt2SAO2pxoRdHDa7OGztqcZE93xmhmRNfxJvk3hrPgSe0EOsidMEUSLY1y+keWNpv6Lti8G6GTxvF4YOMf/MTb18tTBD4+OoVx+0wbnhJCKg8sLQe8CHQiPOQbttESDL5GIEk12PgTO11+e+ASimG+PK3Eh4UHySHb9zw5o49XK+cm6oUXtK3/o+jZIbecswiGkiB1CUFgGX1QV1R/5vmDa4mw26d6k78sXyp+zY3CszMyQP69esnK/+uHc4SXTR19VoL4cC5AGlqVxZ2D2ANNXOojBrt8xoBcv6dAQn2sshz5xq0exngJcWMXWQCxCze7Libz+b9vtD7fuhkJSaYUkiIvZP+YARgGSA6w49XZaGhAyCsJDWXS1ftTPZsbmPADkRq26frdC3lvzpdFuy5rzTJfMehYK7/Sfm5vtPzM2HgrveI4R1GunN5JUIjFsSxiWcATJDEmYX9uzMy+QPn2h7WZikagAMYlaTK9rx9/SX+f0AxYuNm2nm9rVzi+pwyQxLU6ks4nKrKIa3v7WwZIYcl0Y9QB78a7UBt6MszLrO1w0AwATGBGY9RltCRWGhNui3DWTpqwBcGvVrhDDT4Srlnvb/U8wAC6bD3ZOExctVHY0GESFtQA8dwjSrT0+FKg1R7awGAIuXLeFklb1BthW2YIq1CSLA6nnFdOs8MoCzQMLZDirZPQQybB1EQyFgPmX3yrmhBnXwnt0hUGk+otu1dbIlgJOAY9dohwv6FQfG+hZIqCwNL+3wGde8cc1LO7ocWIccAwfR9BsAu0bluj1wzk3HliFpwwrvTIgliXYmScXiXpMmycWW4VyYBmDxsjmNEayJS4/eulrk8UqtzzmzHltRqCjNinKTMTZCrc+5Io9X0qN/XrUmTmOECu0BJDCXcCoGwznMHq9VJ8gmzs05LEbDJZwSGAcqPQegMYJN4mtH5meLVTudbvOJRIhWTc1WEq26N9JtPilW7OPakfnZR+/o9U3q/GidH2pmg26c0mi1LGqtxHSXo9FhVb0uRyLy+2EiOz4//vgDYGO63SBTQ2/4lM+SRAdBxMIInRvNe+FSAUYo7UbZ5tP6m3M/9Hpd9CRlV/H253v6njvo345RJ4mMRONZACf+wnHdyc4tLIfv947dWd3s6fIfCdUPfLTkSgAAAAAASUVORK5CYII=', 32: 'iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAE6ElEQVR4nKWWT2hc1xXGf+fe++aPVDlKjBdxndRqCg00zSaLUrqwSdrUdkJa1FrZBLoJWTRZlSwDdqCluy5TKN0EsqkUTIPjxKUksQwNdF0oFOpKSkW7CFZsKcrozXv3fF28Gc9IjEYtPTAw3Hfv+c75zrnfPcYUkzAA3v/aXOX1FUv2ZK4lgwAg8JjMvNaHOyEtHj//9x0AM3SYzzANkBtEM9TP1YViPj6V+95nGESDaLnv/dZ8fGpO9XkzxA3iNJdpKuBZHKBWuBV23dvzqe27Tl03CRTJLMzGdr3rXmf7x/iZw8ymfYSGVjPUe+fhJ1vdeLbu64WYWADINWupZW/1e/lG9weffDjce5TP6YDLRI3RWF47/a4+WJA+WFB57fS744FpeUTn8P/42tQMJYzLmL3eUNS/9vB3sHgW6acWeBBAzr8J/JrgH7W+/8mfAHSJwDcwWyJP8jsRUJcIQ6D6/dNLmP0sGN+yjuFfiGpUQ8KMoT3hxp/J+lU6v748CPCVOJterHfyzVZv9lUu/rXCJgBKBDP87psnj3dPtH5TdMMiGcqeC5QxC/eqZIDkYLHdDUYB5XZ+S3CrMxcvUQq+FCg/q3/UeXbjij4i7etSXWrAdn//0MlWJ15PM+Gb5V2vBSEYQbKUIsSiiTNXoq4tmMFez9160J6JL2BQ7rhbQK09RYktAD5FNpaZsUKg82C7iu2bxWx4otzJlZkVg++KEWRsu+xFgGj6LeJYzmDWsCWa2plBapmqnl/uPLfxiyFzo4u/QrAlct9avyyOxSfK7RHYgD5P3WDKWu1cWHu7c2Htbc9aTd1g2OjuGU1XtjohVj2/MQ4Gg4s/WMjl1a8+Fgp/udrOmWCTRcGsHrZ636yeuAVCteeKLft2+c7C49jaXw5mOKA2v5K6IbqjSQ3VcN+0vC2R98ncAUx3cpoJsxb9ZQMNMcJAHbI+PtUV9oz2BHaExv43ZgT1hLs9o49Pdc3IEhZWVhrn/Tvx0ZQ4VVWj1+D/wyNUlZQKvty/Ex8FWFkhhIsnBt3lLMR2QEwX3//FBB7bAXmjvRdPYAnOAKu4bI4AaEplmtA1apojhFqIACabaxbOkGAVgIjKQWmnvyBSGupk76qKqXsNQxADe83CKolPmyhNvkkVQISJkCLUPVeIdqZ6b+HH7phFnal7rmln6AvHN4FGaYZvmK6feqCs0q0iMV/VyCZkKkFKB6WtUZUJe1UkrKq5s1fUj8yf29ySsGCDmti5zS0z3QydIDjkaTGoa1T25GVPXjeBHWY5dIIsaHX+3OaWlptxZV/7u+wNNDHgcVAzIwx+R7QXFsze2L84oiCY4XtXv/KH9lx8utz22sIRM88hJqduHwup3M5/7Dy38fS4lo4yvNy8GG2zl+qe3261LbkmUzvNXOSibanq+ZYKXhpMDvfsHqC9jrNCsGfXN6qSRTd2Ox2Lkirp6MFIQpKqTseiwxd1j8Xu+Y11VkbTw/4MAVsia5k488P1m/3P/XtZrLXvS0WKZoIs8HFwCQlckFM0a8+nIjvr2vXvziyur2qZeHC2mTzTDDbevXLy+Ey3/ZoFfhKT3Y8Lr0U9cJEihGQQjFzrM4M3P98tf37f4r9uTwI7FHAcFKD33kOPFJaez65zhr7usuMAwXRb2N9isOtR9e/swj9vHTx70P4DfEmHOlY/2AcAAAAASUVORK5CYII=', 40: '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', 48: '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'}, 'hourglass-half': {12: 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAABLUlEQVR4nE2NPy8EQRxA329m9nbX/0KhuqNXqiUSlYRSHKIRnY/iG1BJiFwjCImG8Em4hkIi5CyzOzM/hUjuVS95xROAn6vZ03zcbFCrkAkANAqZqB+ks2L1adMAaEpHyavUPnWbr7DQfIWF2qduqlXUpCMApyD4/kNtZ99bhSz7ihmAfETma6/vxWj/UUEcPYysE/217jOVneSF/q1LIb7U27JE0B4WgH/xF51uvJ2r4u1cVZ13NoebYxhHYayUALZFPpxEe1hZJ/qb9pYdccdhwBqAG+MyVmEnX+mfaA8rCsI91g86b9aa1xg5BLCGvZjSTD72PM0S0Qno92d70bZkwqhOukl7AJAGEXWiP5/txZL+nQGw1uxmpZEm0fiPEPxHCE2iyUojYs0uwC/d7YqORWYJjAAAAABJRU5ErkJggg==', 16: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAACGElEQVR4nF2SPU9UURRF17n3zrwRhIKYGAplkIkRY2FAK4uhsTBqxAjEiprSysaC8A9siOEnMMRE8kwoLIDCQmVIjMEoJgRiITEZCj6GefPevcdimIDseu+zs062ACTxtVvGha/BI/lIBCv8J680E1XrUH9sbkdPt745VYQP6Z7P7JqJ5G6S6IYQ9oB2WhXpsZHc1EyrmWvuqSLoctkBNN5ffajrJa3HxUnOqR4XJ3W9pI3F/kcAulx2jpXVoCCJ2F9ZzaszvEzivgEMBoBAEMOzrOY1cmwqCCurQQC0gpUJfGOx+CbqdVMcBHAndRlw0XC8m851PNmZanulDQEI1WGb/q1Vch1mNDnwiYIUumw+rfvF3GHnBOPfM0BFUAMgggJKXPW5w+2xtO7nc5Fx+cjYtO4rHz/tjLFxGgJOOM5oZQNBJZiCsaZgbAgSRs6bOCFRRVjA8HjY3NutVXLF/GhjK3lrFI0GoudN6buQv3xpnIVqUCW0W9EKFqARF2f1S0mbS/1z7cvpUv+cfi5pIy7OnvWKTmOYQZOl4nUHP7xyhOc1aNaKisPywgqdGdyIHmxvMo04RspGZlazo1QHo25LdhAKUbd5dbobSPaDt12GZN8PCvzUkbKV1uSu9Hpv36nIHZ9p68OqLQ4RAcQ6EVFds9aPcv/3HyOCNpNcD8JQyBQBI2BFxImIE7ACJmQKwlAzyfWIoP8AlZQBochunoQAAAAASUVORK5CYII=', 20: 'iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAC4UlEQVR4nIVTQWtUVxT+vnvvey/JjNCSJmgZmCm4EFpQqtAuFDdGwSaKiFm0/6GbLrocumnpQoTuCi7ddEI3mXHRlhKyUpCgBcFd25iAVE0IZvJm7rx7z+niTToZG9sDd3PP9517vu/cQ23BchGx16l/m06ZL0KuUIUBoDg8CEKyKWKQy81sfv1LbcG6f7LKmrG0qhoTR5oE/FcpAlIARVDA0hKsjfgKYglmA7X0aMX+kLzt5gdb4a6I+c5ZsaCJAAAVG6KJxsjnbtp9Erbj3TQPi8DmADcgJWblvAMA32l8rQ+Oi+/U22+QBd+pt/XBcem1G98c5JbSXqwqAKrwHvaEKpjrdRq3DHQXBMvXoAIeUdE57AkJ3FOAQ+4QBECbMFg4bf2zrfvZEfMhIoDkgOUEUACwgN+Vh9mx6Y/QXov8qpRlxrw8s1ZA9bPg5a9QqPqd6P0rCf6VBL8TfShUQ1+eI9FPeWateG0Oo1CFISHdHxsnswp+dZbTvq8CANkETRTdirleyK6tP9rH7nPHOyJkpQlXvf7nb7GrZ6PohnVQ66Ah6ma+p+eya+uPVppwB4uMzD4sUkAEmlhaAAhRJXVv/KSHS/PtxkmT4BdXsTN+Jz4joOlb9t3QjS99X+eq/yVNm2Wiv1w/QYufXcXOhFy2CXMRCJdCHrdd1b6TZfypv1w/QUK0OeKPeaTfn04A3kmqdjbsxidFbk5lC78/zhY2Hxf54FToxieuamcB3imxr0kbLq4Uy+/NuyqXQyExeO3Q4D6JylD2nio+dinnXWKs7+qViSt/dLQFw0XE0uyZ8wRWNaicc9Zq6KpOTJmryMxVyNBfQ8AL+rkENwEl5CyA9pALVy7tqj5t1SaN4/sIChrS91TQC2MjBmhoSJTb/8HTVm0SL1YHqqDBUtna7KS7nVbNZZ+rELAkDEk3fmAIWJ+rpFVzeXbS3eYiIpZgRlNT3ZSokcT/BgmUWN3Yv/sbn0iAkFU9yTgAAAAASUVORK5CYII=', 24: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAADf0lEQVR4nI1UO2xcVRA9Z+77+L1gmqBEIONdbAoEpIxoHRSlQI7iJhZQEYIQqUAiUsr19nGBkBBOJCMqR1ugYG9MuS7SpQyfEq9lOqxIxN7P+9xD4V3b8WKLI01z78y5Z+bODFWDoQ71m5W3XGC/yGPSewGAIHmcBNIA0Iwww1bRKz+I57b+gEDDDIyACF4IzrqKvDwFxiEtHnfBiRbSKNB7eXfWVWh2gYCwAaMAogbinYk4S12Nxq/h6Hyu3014Aope1FCgUYQoT1y0kG/Dq6TXYrBX1vHbdh917PvWajAAUGMi6TWrz/R4Wt216uKJqQPoN6uLejytfrP67K/VV9OjPAYAC3VIAAGA0N8oJEKXh07HUavBJF1GIUnYee0VJwFcGKjk0FEtBLyEot+sfheN263+P94DekJwTwBJSAIJSNAZgBfjl82y5/77eHbz1jAeAIKD5zfgJRCP/N28g09cgDhw9h4CjihFIRSlfNHxXW/lXQnEAg465YUICUbCdx5WPkzGbSXrKfdeJHmYkSQzKhqzsLtbfpxea680GnDz8ygPPvMoKQnfqiFI59oPerv+RhQzDJwFEIyAg2DOWRCNMew9L2+m19orOkY4onS0vpM3XeS+LXPF8iANciH7eaf8Mpnbun+0jv8LWn8zBoDez9VltabUW6vuqTWl3mr1h6P3/4VTlXZXJz8Lx9w3Za6xKDHLut4HEXvZXvnVaUpH+rBVGxJWbsSJu0+PVB7W75Q/yoMokcZn3L3uw8qnvIRCDbhTlb7w+y/ZSpELQWTodf0XyezmUtasfh4mtlRkXkFIdnf9R+lc+8EwbkSp9qdHak5OBRGXixyiYbfTKa4ns5tLABDNbt7rd4rrNOwVORREXO7+9Po0AOnI9B2mPwMjoQx2O0wtIYEiw1rouJ2vV6/kjybfz9erV8xxu8iwRgJhaglDd5uEMHPIRQAYzj0aE2NZGvwahXyjn0kkLEoM0MGSAkhkXQ8JPo7ILNefUad4F/PbvQGh9hdKbX+mB3U9V5bi8MF+x/t+V4fW8cPasSxFCeeGZIOlBxPABeyvvSx1NRciKT1EDrYWYcdtcM7CQy5AkqWupsZEggVQAA0tONbhszS4Gp0P75TFaFecBAIsSyA6H97J0uAq6/BowRk24AVQ0NNip2yb0XSQyOmQIDNasVO2BT0VQGzA/wtfld0Mg2VfgwAAAABJRU5ErkJggg==', 28: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAEL0lEQVR4nI1Wz29UVRT+vnPfj4FJ22kQgqsZSmChaHTDBiO4wYWgiUm7dWPQxNDEhTEhJAMLMcZgUhEi4MZtZyWdkrghkOo/gLEbQ7QbJSQE2jKdd+979x4X86MzbR08eSd5ybv3+8757rnnPAKA1iG4AM0Wa9+USvzEWRUojAIKxWhj9yF8kjK4jXAtOb3yKS6AvIhAVZCE6s+vlq1bfZyWTGqzEEiICCDkSPygihAAVYS0JGKtd+lGeQ9nlp+pgkJCtQ7ByfsbJC8H6DOyE5n3yHKvT0a598hAgAQC9BnBy5hebmkdQkL74alOG7LhbbP2RbJbzqkCedt/lbn86/FyyUBdMSxNEq21Ml9K4s/iXeZzEnAb4cv01F/nelgAEPU33H1ErUMy4CEAJUECkxPv//14lESuWZ3sqqgE/tE6BHcf9QPfzGAehjPw7vbUG5HRpeAVQfHQazjmXLE6PgbAS+fITeDaOpAk0YRQfjXEfomIwuLN5PSfSz2sIYKOTODvjZfig6XWb0lJDnmnVEVLCUegX1C9dyoSCspxwpC1w4NSVj6C6eW8lxEAyFC+DciRmWUnIuclJZXqxKAcG05GhpNx13vvYlBWVYeUIsLznFl2aEAGYsG2Guyl116ozpUq0axbLZwq4530JzVPJqLEPim+K727cnZQmv8mAIh5CGfg7WL1+2TMfGRXQ0EOFERHziKdkChf8zeTUytndB4GMwjE8NUclqjDqJhG0HmY9J2Vj/N1fyOtmEgVYQA8pBUT2TX/Qx98ejv4jhkMgBB3YfgWCrtYnYtTM+uy4AEgKdHk7XAlPb0yqwoDIJA7N5VtGQzZiS2bFAEDmfwf25FAFUQDQsK7xer1ZDyade1QpLsYp7sYu41QJJXobNas3iTh0YCo7qzGNgJFF7x7yPGYOWOf+iytmMi2wxXXDt+mk1Fkn/osHTcfusXqdc50SUZIvkkwDwMAdqE6p0sH1TZrbV06qK5Zu9lbk98+cGPwm12ozg3ufT5488C03ptS26xmemdKs4Xa1a1r7WLtqt6ZUrtQzfTelBbNA9M7kfxnq4hTOQQC3ulPiUQfrBetZCwxAQDW3W4Zi4JzofjRJHwPCuQu/PGgXX7l5U6r6BdH//LoPAwJ725nR+NIDlurQQQC1WPWFyuJpLBFZ2Miji5AVdWHHAwBoZTK4SmTHSXxy+CN3jzkvcepdYgP4XWkVHSGFeJY9iYRK7FhJd7sR5XYcDKJ5QXtxBqQUiOvr2kdgr3H+8psEpzYp7yIIMB+KPqX0uWqrlDNt7grVF3ehYcCCir1RV5EwIl9OkSgdQjQCPZW7VKUcta1QiAZAQAJjvLOGkauFUKUctbeql0CGqGDCYwc+iNLbov1h37mbZpM7OHb91vbh77wGqg55bk/K9uMAgU1J3gNJ+9v9Ib+v4Bba+5fyOFbAAAAAElFTkSuQmCC', 32: 'iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAFI0lEQVR4nJ1WTW+c1RV+zrn3/ZiZZFJAUWUgYRxIFy4LV+qmZWGQUFCl2CoSGsEC+Af9C4n3ZYNUdcEum0oDUdWJq6LYqLh87BBlAVFJIogSDFEkENievPe9Hw+LmXHH9tiycqS7ue97n+c855x77hEA4AUoLoJYPTUTol0BMB8DIQLBAxgJGisA8Vkd/fnm+TsbuAiRZSQFADy7oCKgr/U129bfhJDCmIwESYajLRAARCDBp2BP6LyBeV0ExLMLCgAWAHBvnQCQKF/AE5nVLARSAMkzEWmoPZKy+4T3BAFmmWYIBEQ+n+TYCRkJEQH9P2bPS843CXREIDHgK5CXRv/yAK7hN5HXjMUsCYJyKwb8qVz66soYe7+HPRgAcFc6K3xvllybpVvprB1FHQC4lc4a10bn+p1/TmKOTXedOAlhD4bg9xBhqEkQc+zPNDGUt6+IxnvszzRBzIWagAop/J49GJzcfWZPbhYg3fV4v4+PoXg1RtZF08zULn+ZK6f/juQNNYu7joz2apUX80Jn3CDWVpEr8LF0EfnvBQusH0D4/noCgLJM/Xpb3jBGSlclIslbTuTPosW+ROzsRZxwVaKxYvwgDTxifxJzakhlGYk9GDl3ewOJf7HHjTIyqEIzIw9ZIw9le9Z4TxWKyGCPGRND+mtr8c437MHIMnYR7s8JIQAEn8yU7m7xUdHU+WozBlExh9UoE2N53Fg/iJ9ltnoG5+7eB8C91an7zgqIi4D89ttBkcL56Pi/smUsiSQCmbZAxLJlbKjSjVDbRXnh7jYujrD2+zbdSKgI0uBvj57KfpG/Z3M9Ww1SVNld5iRi0VQT6nTDb+P55ktf3+r1YLpdxGm4+xROKE3swTRf2bjtN/V5X6ebZUsN+f+ckEhFS03w6eaYjIeQHapwB7QHI13ErcunZ/KGXlUjvw6eBACbiTDx89rFF1p/vL0x/vcwvAMVHu4FEri7+o5qhxKOPR70zpzOm/pB1tCnfZVikYstCrG+SskW+nRemv8M3uk8IV3Eva3syIS9SbJ2Ws1yfdJtRle2ja1rXqsdr5VtY9xWdDbTJ7NjWB30zpyWLiJ5MO7UD7wA7XYRty8/9njWTqsm019VW9EVLVPEOl3PG/JcneS5UKfrxTFTVEPSs3k7rW5ffuxxESRemI594MX/7uovG4+ExodZU+fdZnTFMVNEl27Uo2oEgME7nSeyFtZsoU9VW7Euj5vcD9J/s+ieweK3FY5y8fH28P49XJcXsrYZkjW0CHX6wv0QF8ZkANB86etb9Q9xIdTpWtnQ3G1Gl7XNfMV8WQQJb09pLHtDKctIvHrq0dqb66ooAAgE91zFP7RODK5j05Y/jl6ME8kbHA/V9o/Ns0Uh/wJwEgBTgsuzeFbO3d4YY05XOJo7vNelvKXNGEgSGjza1uBdt9W847T4soTeLKE3nRZfuq3mHWvwbghok9AYyLylzarSpUnMse15D9fBHoxL+D04fFuZAGvQsKqNNLV5C1SAkIiURkEjaBS/Yw9vTb6F+xXeA6WLKJCHR6EUAEgJcJ70Yfpynkxph18ACCmPSBcR93YXzY7C0aATq/7sorGYC46czPFRZ1QSGhxprMxV/dlF2TNEKTDqKAJWVzpLRVv6AGajJ+QBWp8KJHoCwGzRln51pbMkAo470BDw5MLQe+EcMoEPyT/o1A0Mo+FD8shkiDnBMSR8fz2RkCJPl8JP8VNr1Y6n6AcxErRWbfgpflrk6RIJGc82PwPsG/dSaQoFugAAAABJRU5ErkJggg==', 40: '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', 48: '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'}, 'flag-checkered': {12: 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAABRUlEQVR4nIXGP0+TURQH4N859/RtCSUOLpWB1g+Ai5uJcXUoCa5uDs40QJhImHBiJHyIuvgHNYSB2Y2wEDoYSJQQMIaEtH3vve97fi7sPNMj8Vv3nQADIQZUfQGlseLnZv/iGADSj6cvY8LI3NFqzYVn8c4PmgGNVDESspG/907rGvONGXlC53sVSJGnvGoGm4uJYxJvVbhmj8JzAVfz2K/p3jYQFNJSnTcpWFKRJQCd8m+1E1R/QRmUUpsqSmvp4zzxZdS8dAVEeJIFn4LwtFEo89SjurOdxv676J8vmuleEJwBGBWQw6J/LmniFw7OGgXTRks6cb9762AmsducUYslp3G/96GY1V45qZKBVCdKqKyw4k+R2nKy1xakT/JNVfp2VdpHlF8W1uPX3h88QCnyj8IbHsE4ROAQgUevjIRyC3p/+Q+23bGbKvfdegAAAABJRU5ErkJggg==', 16: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAACRElEQVR4nF2STUtVURiF1/vu83EvKkgalWTXq0WQsyBqVCFRhhmRIjTvD9RYkP5ATaNJw9Co0LRELWlSFOHIWZIZCZli+X32OXvv1UCJcM3WGjxr8oAjRxrdeMtyNtLST0Ls62Oni6lqNyerZzgAxb5w+lQtAIgdbm7XxMwGzyVANo2RNqMAUoHbDrOFw1Oj/BJEDxhhDwOPFsD5iLHQe+ZJrIcKF6zzWPQBDcGGN6q4VK6P7mEPhK0Atx0Q0x1U0LgkNUnh+TztWqggYDppikvl6wvXEnXHgyPzNf/e/ixu5hthTCIJRGwVAEQAOm5wormJ4CJ++wfZaOWOpTmLwIyec6XuhRdULBsjCgAK8VFufQGRXtQki0qZkY6vdwVyH0GfbK7bZlV85NvqtAA9dsc7MJgIkRAFoAbwW2EcinN+snrLWdwmWE1Kpp7EDlQuktwRASkURaE+KZkYxGB0ef4qIY16wNxIuuYfl7u/9afleI5eOpDlDSCeJamJQeMUSnGOJNGajbYMqGEHVz3yV5UP2WjlkYAeoJfOH6siKIUAwgcVO9zcHlRnSrUmQY3C/ipyEEsQaUobIwMbYNf9uoisJnXakm8EBIQ2paiPYo3cjv/kVtwVT9+aNviTebCH3R/fW2yFMVVZU4VxGQcD0Vnq+j6PbKL1BKdaaV9WHu7X659mvBCRkP83ReYNDCAidRyC4WfEJISEcAiGhIq8cyIgh2A4BAMAUYp8xWXpipBz0gfPaYgIuAf2u48QCCB9ux0A/gKlkUCF2zeFgQAAAABJRU5ErkJggg==', 20: 'iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAADVElEQVR4nIWUy2tdVRTGf2vtc8+5uUmT2lZoE0LTRJGAIETQgpamgwzMoz6Q4gMnWsf+BaIVHToq6MAqqBOpo1oSLVHb1BcOtEWMiobbpJS0tjGxSe7jPPZeDm5Sowgu2JO92Jvf+vb3bQFonu57J+rUx/M/s6G2h6/MIVA709tdKWkMXJNDC03+pwSQdLJvNt7uBtNl/7ZgKxrJcAgMAJE6WcRs2kTeL0l9lq9/bzC8t7NI2a+JO+pr/vN4fOENMZB8su+HKJK7JRLoUmgaYdUjIkinQiSw4kkLWxTjpmG7kjZ3Ox1CtuQvxePzAxFAMJAI8jRct2vhK4CoXQ7ntVCVFTsujmfMGEoi6aai3QQjXQtFEhCDdQAVAMxTUXywY8n4/GPAB9rlHIjE4/PHSw/N34fxK21k+WpxIl3zYwjHaHcOzATQrWqZtxstQusItXAJuJidGbjXPtpTMSNhZxQXPkyXJxamPPYTrkUBEG1co6SGqj7qP+1/pEj9kn6vg6Gv6E5KUs00qQr2erjhH4ic251N9z8Y0jBGbpsPhloLR2kaSUWe1N7oKYPd8sJc6sx2ZpmFeLvrL2n6oTtUfTqIDZW2yRdJIs/SMECcbSEySkLeDL+5y9mMmFz35/q/ydcDYnpPvlocsJCM2ScDn6VFAfWwnqXhZlzWnk1l/ha7TSg8r7mR+eeLIlzQ29x+gc5kovpjPLrwJsiLod1+Nuw7mm4wBF6looAVsoVoQ29zjanegQg5EJaLDKEr/XjfUQlyMVioa6zthizJ6NyV+qneZRQwaYltQIpE1AMi8gre7Yg6tI3CiCvaQyJv5csejHqoee+MuxqT+0YUe4LMCoHE/kHkIWnXHryR1cJVMxYgZFJjT1zSOylLhYYRl/QlYoGSQgkMrgpYJECGecpKvubfRdyJGD8rE5dXAGzqjiTPi/sl8JzBweBtl3praMYvKKfyWN8zQ1oRASMWgtfT5cPVLw3EDOFlREbnUuA8cN7O7i3X87AjFZ92jSz+sVXf1mgmZgHEwjY7iaMfFSEHzEA42UrAxneySKshnDvoGJ7xIli0Yc1YIkAQOYK3sy23biaHI/hbhzf3BYOZ4paPaKXuW18PaygXABgm8B8lgm2uf/f+AlIpozRcKpJ8AAAAAElFTkSuQmCC', 24: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAAD9klEQVR4nI2UX4hVVRTGf98+59x7545/cEyMyLzjgC9qRNEQhn+KMaVUMCsIKgipJ0EoAh8qH0tSeoowIoKeSoxIR2sqzDKqAeklIsrGm1Omzoz/7oz3nnPP3quHe8cZR4MW7Jf95/vW/tb6FgDpocrT9l3P1cahyttMCwGnP7q9Y/qeGbKja+LJxU1CAGl/5UChK3o0G/NnctOWYhTuMbTKjGXALIlRxKBJHxQ2nBqcCdI80t3nSqxyqXtXG/4YbjF5AqkBzI9lP0blqEWXGRhQ1BKgtzketqf9iwfNdEKyMTMWOuneSNyleTHpcNYNPBO381WbNCnMctAw0mZIJSWAkYYqUk+h00FuvSTqxbU/akZWC3nhQo5Ms4DWEcIQICbyRnizkdl6we5C2eGEydyT3rTaZ+FAnptPx0MzveKzZs1fymrhF0SdWDHgp0AxIxYExpIN1Rc6NlcHgjRKSS4uuzhrWlbedOrbq5fDqwRIynIyvZEkflmh6FZaYIxI4MwAblq9a9GwalYPp5KiVtjhReP1XHPjThdRdoR69o8eGj4DkB6sXPesBRoQAXCUGgcXv5jMju7La/5XmhPLi4+cm8gOVU6EzmRfdMV/kY6HlxLYIlPh6mc9i5I8X2ZYJ6GNM6WphDeABcWS2+PmRY8ZzNX6cxOtc4tdV1yWo6e0sbonWjt0v3lu6yiFnw0dQerCWwtnStOppvW5Ecby8wD5QOU5P9C9Lxjvh5H8PYOhXbvadRcl5sVzkpKwGaq5dp2MSGB2wWK30V3UCqThqCt+x5X0fNO7r6IHh7Z5z+uvrKx8779c8pqcalz2bzUbthOz0fZ7mwJ1GA4MjSfrhvq1dei8GZeYCHnzSsgnM/DNqBbF6nXz3E4zO6/VQ9sLG6u7MdVxbZwbqm/m0sPdd2JhucQTecMcwoqJ7c36K98Q7GKzEbJkXM6MbGazmE0HNTlyA2mhBfuhWHKtIZIDiaCoPow+qxtZTjN4YudYWu/vXheLPsPmk1veduC0TFtqF4qznSOHtO6bgrMYdVLNiSJujTochYZL0okQImlHKWYHBUEKdDpU8yNToG2bStTz8fBhcHxdjDRILT8Nf2Uki2c3o2i5r/unnNPWUtndgmsl4huGYScZ9R+nabTXDMXX1IiFBUYKm6rbZmoFf14CjgPH7dOlL6Ps7izXHRGWBWe//32Wn7qfrTYmb8+wqck+X9hJ4VzKCMbjbY8YsL/dn5t/GwUGbijSUWLW4iUsbkFN9q+MQsnrAXIzpMn91mD07T+J/TgWrBEcY5Jc4lrrxQAKinGASKgnMw1yXbSJPBz7zzuT8/STEKgDB/XwydQMpxvd97/jX8VB7Ea4CFEMAAAAAElFTkSuQmCC', 28: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAEsElEQVR4nJWV34tdVxXHP9+1zzn3R8YaGYI1UDNJijUmooMYRNv8QGo0iW0tGnyQIOqL1Qf/AMUG/AeEUhEUKdKX1DbIaFurMR0S9cGARRrFoM5MLCaxaZuEZO6955y9lg93yJ3pBKILNhwOe+3vd32/a+1NgEZz23a1L2692Lyw9eLol9s+yB0iAsWpvUUcJ0VgcZwUp/YWEejtewtBDBUPp77dTcDoevvZK8/fu/TOMu+ONj6GMxsR0ynpusSrlmJOWvoDzLdrj5oHoP7VzJ687GXvcxdORiABDOdmvtO5Kx2rb7Q5XP9BkTodezflCiEHAjCIJmiaOC14ts28kgq9ldt4V5H4sKRHi4I99I3Rtebz3UMXni1uERAKh7LQZjNBgA+CuvUsRFUqqRS5CapKD1DqgbIOmiboVkKVIAejkdednhWK9CFgFcBYWyRoctTh8ecIOqmwXalEzdB/RqvLVnDUM++oB7mVZFUpU1qpcFypCCw8asZFr4QHZddSm+Ppspd2dg4vfdSkp8uuwpKy0NnO4cVvNrXtyu7Hq74lGTRNXKqb+P1o4D8Z1XEyVUpjpmPDJwABqZTc4y/a/4+/R5AiYopCRs9SEBsA+g/984K3/MlMueoZIX7QObj4ie7hxa8Q8ZuiMsMnqkwA3vZDIocYehNL3MwvBmrr09vuv/zEpilJU0xZQSVTRFolckHc/jwQ5CYC2DGY2/L1PL/1BKi1br1Dn1z4DKDSdHr6vg3ngL6/2XzfcywFas/+8CNlvHTP5pRsxvPaaZgAmGiHnovCvtTt2JPWS48oR18ff20AoAgRkLrpvSGupk8vfcsu1ztQ+Ox9b/51VKdzEl9thp4x3QbgNuEW6dpzm6fjzPb9BOYDfwUPFGEAOvLaQEFpXdteJjZK6wZ5rckqpNbjQtP4U/mt/DVD1dRdnb+R9FuEpwcXZps6dguuxqntj8Tz924iMEbRNm1cbFp/Xbb2uljTplXXkjs/qg4tfbk4sPDjCN20yqZZdo9QRKDqwYU/BkzT0wmv/DxCKHYOWj4geLLqpUSeOL1m0MaV+Ko+8ExrAUiilMY9EtINlt2t1EYGuPYsnAcYzW1Zf9nd+hJ4jpDsPcNfbHk0FfapyHGgHjoEgfGN5oWZg97GGYJ7chskEYLhLW5BfUugFTITABPNIGdJj3U69hhJ+AjcAzPJxEaMWSqbpQ2GI88qknnw/mZu5kCG3WYcrZe9raZMQLqtRGlVX1mCpo1RDpYFnapUH0HOgSSam7lNhY4W44UPndaBDQbX/eo6AAk8uOZtnFXtvwM749L5Xqe+Qe7121HzPm/tsExf7EzpbgDyWBsCrGvYyK80l5vnBi1PRaAJQA6qfirqm/5E59Dit9eZD28A/wJOxq83fy8PqoNhut8b34IUlmJR2OmiqV7SQ+evrDd5YlQT38XYt7fi9fmGcwSPEzyO2InYhLT/328AP11Z6yKOkziCC2IdgBTSMTz20eoIGYBj47xVJMTLYxPZhz/zDPrCppX+2UeWVvLWVBDEyqOxft7XkSCA9k77JgCSU4zTQsp3yPm/wmKsys/bZb/ULudLynYCgJfn/Q65/1P8F9sQWI5N/wmLAAAAAElFTkSuQmCC', 32: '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', 40: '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', 48: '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'}, 'arrows-down-to-line': {12: 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAABDUlEQVR4nJWQoU4DQRRFz5vZoWIFeAjdogipBkECqanD8gv8Abb/gMRU1NWRKZWtLh/QP0DUQdItuzs78xANCUiuPMnNyb3wn4R5MWx8MQbQEUZHGIDGF+OveTEEMLokaxO9BLc6xQIGMDrFqnBDoqdLskwGtLVPWxVTyj3xt6masTOatjKglcoXjwhC4k4sz0Jch5hJx+l5G3jA4AGkmnVXzpnLGLU0RvIUuAIwTlcpUVoreQjpDYDmtTuJi96m9mf9H23tT/px0dtUvjsBkN3L6bVzctg2cmxdWouYHEA1lTFwkR3Iewj6mRlrnoAj66iTSi66H6SItU5KoGOsfMi+jQCCoH8O3nMVQb8B7Odze1jNooEAAAAASUVORK5CYII=', 16: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAABx0lEQVR4nJ2Sz2oTYRTFf/f7JjPJJLWhUIkI0RQRH6ARcdWFqxTcCLrVhW8hhGKfQ1zPRgjBP+CiXfoEXRmoq9Kg1iaZP8nMd11Mou2iCJ7VhXvPvedyDvwvtI8BmA063XTY3gVQRf70l3U6bO/OBp3uimPYKYmeuH2QCEAEVRAFEUHLFRJZcfsA7GDMwd/jmcDkKmUCE4UM4AAwNxOsKgYQFKN9jEbYchbRCKt9DMsZ1ZLj3e2VW5IBYgwie7hLp54u5QwRFERwQOblnzofi1TfqOgUiON37Yf+NfsqOZPnjQYUFX07n7rXQCwwiwe3n/mBvJD5+85RJZB7WexOgKqtSIDRwsvTrWkSSrXhvqJii4VmQBqEppVn7sj8nE67+VwPgw3bCuqmCTopztiW3sl47cnoNP7FtoieB3XTDDZsK0/18Md0dl9Wviwe3PpgjHTmmXkUPh59u/hmHG21/XX3mUJH9stxT/Zwch7d2Vy74WrZWKsiLszFnRqfGmKKMgHOujmJqrnuqYmDdc0m373Y88P8GGwtaAJq8T3LyvISFupAvjSoYvDDPPFE3ctipptuAU4Q9DLtQgIERb0KiOr4qqD8E78BSzTEuwBVoRQAAAAASUVORK5CYII=', 20: 'iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAACPklEQVR4nLWTzUuUURSHn3PvnXfG8dUZzRRqwKZFyyLExVQQEeQmV8FsCtr1d+i/0TJaDbQwSyuIoEWbCqx2LQTDIPvQ+VLn433vaTEfqGhS0IEL5577nMM95/4u/A9Txahi/oUTBUGB+1OudfrnSwWSX8euc+99hICAAhzkAII9nEFBBK2MbAx5paBKoTKyMSSCdkr0rrGf8wc41wfTRgW2e/6RfR3BGea67fX2ndVpZa4f5zjOyDxeQKUV9YcnrcgIqMzj+7FjuP70h53uohgUM+x0V0H2vkzXl4McXU4aT858skI5Un9X1LwFUPHTzpiHXtEgPXmVz3Vpnvr12lo08v5Oj0uKn24Z80A9GQOk3Zi7gpdlIAACvCy5cVdQzwAA50JFSLpxV0Blqcc1vCwHJ9xlQVOiC/mJttOniYydamzFHiCVtaZdi1cS1swws/oDoP7o7MlU2j9zob3YKHe5EWuiavyu0ZabAlBbyE+kkvrCJc15gKjpPzarOhMW175pCQsgReLaQn4iFfDcpeQCQNTQD25Hbsit1e+iJawUicul3Gg45BYB6rVoNltc3zxMRuVSbnQwdIsiaH3Tz2Zvf9nSElYA9E1ulPXhVoVqkEkbZTBs06wG7Fq/r8pAbEgOtyrb9QRAZidsk6sGcml9UxqPJ1dcQvJRrHs/hRHYX6Qng44QO2eCOCvqPasO09eIikhHraq9hEOtz6GqivGq0mnt1WSWyGq5HstRyYdZNrSKi0WurZX/Ju+P9ht8IB9vj2JaYwAAAABJRU5ErkJggg==', 24: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAAC9ElEQVR4nKWUvW9cVRDFfzPv7tuN1wtKgQ1SxNorC6SkoU/hBSEhQRzFiKRMkwoB6flI7FhRqBGU+QdwClCcWEJKtJsifRqCEJHx0iEQsXbXu+/te/cOxYu/gi0MPuXMmTOjmXMv7IIZYq1ZZ8tEHAK2TGStWWeGHIZ/dGx1stWZE77duJncnp57FtcD+AqQ3J6e8+3GTVudObFbpyhqz0YAqc8u6oS7hNjSVv1BcwAgtqQT7lLqs4u7dfZOYuLo+hwsAxDZX3Qnbhldn2Piduf3igoG4uDQixcQx3PN993ZUaGFfdad7TNdYRm2c4Xl2NdyBWfd2TKRkwt46HiAZNe1bQEtcjt4tst8K5/uKKqA8WYnAXDJnanLpVhf1421yykM0KJYrhGGd6Y+cRGv9Xr6xfHza13uNV4Iebjuc/lZ5n79JlkBFFTZtBYuH01/7TP7yZWPyVfUlCSdelnFfiEYZjIa3a1/WhrTG7wYMRZG90X4Pln1b5VfiT/Wp57kbr1GkJRg+GAvWX/q23gyet91PZKu1Bfjsi5gkIxCHom4gGWRSMlVlVHf3x9kfPDoUafffKM+nsXcKlWjt/PNgDfLFCkFs7wcq0NgmNiiluc6i2kaPqcsqIoEw8xE3ZiSD+3BxmBw7vh8Z6N5CpP5zkbJJeeyQWi7qoKJBsNERSgLaRY+Gzu7fk2thavMdW6kvXA1rmokSqjUNMoT/+CvXv/M5IU/+ltHswVU3vl9s/Tn8Ew2CO1yreDHVY3SbrhSea/zpbVwYi0cw5lI3n2SJiuvXolrbikfhlapp/OcX+tx66SDx9su+JGT0Ske+6c0xsfHw3fRmDazbn61cva367Y6U+bYkz2OKdxxb3ryvxjdfmhMPB+T0Ur9w6gsp7MRAJEam0GoUHj2oA8FQBCCGkkQqoAvxeBTeyjWbhg1BU/xbuRfpP4pXfANiIBewCV9/1ElDafT0Tbl/8LKMSSZPTyCxsGQ1gKu2YQ20DyC0FZ9uw1/A54BaWH8adI2AAAAAElFTkSuQmCC', 28: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAADrUlEQVR4nLWV3W8VVRTFf/ucc2fa3tIGg0Ghza21PohUH0iMHy+CHxFiSCChkb/Av4I0JPpH+OqDJI2hxNJiGpOiAcUYEyMk8tA0RQQeQAu17WW+zvLh9mJbitYEVjKZZGbtNXv23msf2ACN4iS8wDa+exQEJuE1ittqzGPDgywlzAwtTw31JWl8Obj+adv/TbmFeGmGUMbB9/LM/VI/NPt7Wwto/VK7HLqyJ/FVORG2+8l8af4EgGYIj1LXDB4gX2qcCNv9ZC2WX+rKnmStZqtmAjPErbvbMDVYilU0GwbgdiuTTbH6LpoNsxQroQa37m4zQ+2o9U2pnBAF4A2y/yjP2jplgAcKKrcuoc26vtoXbXmK1nAfinniY+U0iuM8frOvA7CA09h6XwhMY3gWNk9QYJxv+SLYSSIniQD4aBT+H+Iozj6i2ChgIEaogEqjuHXN8tEMxH5KgKCp3X1lR/pK7cDcJEVXAYUDMFmwk8SVL55p1J7q2hvuzH1lLVE0hi93DL5f3GletpFbv2UT1h5l19KAYua5D0LT/+zyKnwfUjubTw58Tu5lZjkBhBaa442BWnfHhdDtzuadAx+3k8y7Gp+Ebnc26U0vNMcbA2ZaaDnCCnKvfHLgVEjdRB6L7wKQ6K9IrcMdz5TtNGExE8CwqzHtnfWRCdCa2uHJhDPrdzVNR/FnzAXC8pCdSTrcAS1GJBLLJgb3+hCnnLd+i1BFUVWQJEZRilrdUSzH8XkLx1/4YbbVj5f2hLy+ciqpu6PFcqQWjDwX3oN3hhxUla5H/EEDWDzdeLGrbl+b2a4iU2mOoKg87fFJsRLHa3/NH7MRKqk1SWZIY/iie2CsVndHs8UqN2eJImUttRClm81Mb/ccvnbVaYbQc/Taryv34rsx6mbaaUGV8rTXJ8VSS5xjxPYCM0MSxjFibWl+pFiOp9NenygqTzstSLpRLeudnsPXrmqGYBLGuaHEDs1m2XjfsO8M5/z2sDv/ozyTED7k+mxk3z6Y+yny9KoXbiMG97U8cPGey4fKU8mOcKRcKG/cb7qD247MXdbUUMrB2fxhk3y2s65vB9/czED/Bl18/o0bnz7btfG5abp/FxZezzMcUc457hNpRme9VDK8PXqbAm1OLLRoXp2GpTiLSUpcuV9cCnnuf0zqtitZ3dmtC4hia6fmKqfLgQCpdQ9GsHAzbOQ9IPxfxDVBa/IKpcpXk7L2Wp493s2apIqlykuPU3NTmEZxvPWEzoXzxL8BNl/BBqRbEiMAAAAASUVORK5CYII=', 32: 'iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAEOUlEQVR4nOVWz29VRRT+zszcO33vQR8NvhgX2kJg48KQuDIhaUE0FLE1JhBFl4YVJTH8AfQf0ESBhdGVCxMfCUJ/iBH0lUQSXLh1ReRBTEgBm7bQ1zdz78zn4r3SB4WmDVUXnmRyf53zfd/MnDPnAv+1ERCehAKApeu64jtiCchG61u3PVRAQEDgztlKqadY+kIX1cv+fn6iMHzrZxJKBHE1oCWfbPKlvapgPskW4u82XTyKN6cbEEAAAuhYslYAy4XS3qSsj6hUdiklJ9c7g0AZVansslv0EecLr4uA4DKPWbqZmmrNVhQKcDEgQrgsiGvgWvIRNGKEAkWh0In9CGFHGAHoZ9puaQvlSqHrzsJntf8BIQnFWr+pVFYlF9b6Ta22cs9Zg2Gt32CVIq9UWhwklGnV15UItGrJTz4GSEinzwole5ADVx76upXxSgR+yce4C9teSXvUofv33GWRP6+4SZplsaJFQI69UMysPYEmppOh+pedgNl431FlUZmuu09FbjeaE9Qd62JEEBe/6x3oek7v8zOsipvou5f26K2xEbOwyDeCkqSrKJcQCd/kT2mJBzMnF5PNegAE/Ex4zw7VvwWAxoXe9wtbzTcQIJsLU0mBg+6BTNqC7IUS5E3sy0MISZe6pIvKuJnwlyKgs9nAkMNQcVwLP8iakSQAstsv4HxSVAN+Jl94/HDTCkQE/Ey+kGxSA24B50W4mQRaGPFDJRiLGXQ+FwhApDG2fXeSckwBPXlGpF0C1yREAK0AbQTeRZeWjfWz4XT6dv14R4LQj/d+lm4xI34ud6lVNuREiAAJ2DZWkgpixEzmw5AqDv3xi3fxAIVzOhG4ZsykDZcH0Pvo0rK2fj6csUP1EYxCICAExCjEDt087u/HU2lZW++jy0PrdBEBXDNmJhEQnPOOB4rDt64q1vpNafjmNb/AQYJzSaoSEqE9g5B2a+vn4xl7sH6MVWiMgoLWwCjIKrR968ZxPx9Op93aiiBvZ2dIUpVAMBub3F96p/4ra/1GgFYtyR7kjXO9ryUluWhEys7FYMtG+/mwTHYIUeTR85GE4CyUHEZoTvSest36mJsLwVqlAzHrmnGwNHzz2hKHkBAAgos7Ejlw3TXGXtydWH3OWFVxD+LproP1EVaRooKIu0/pGhUI7kLJYXg33vt5ulmP5M14J3Px3eLwrav8fofF4PUMT+s609XKJk5t3/nEj2uw5o/bd97++vnSk74Jq9BZ97ZXESUFc+aZ0kZLkyFmotWmnEKj87X0Q+SBYsQIQ3wgWiV5YJdJYoAYgaJP5m/8Zlyhb8Jq7I8kRGkY3cowiAIiYNrtcS1mdLterAIIGAoADZJQGnCFvh+El7e11IfVoDbA2ppNthg/1ql8FDKadgJtuImAGpIHz68evmQVmmy3q40e1Y49eeThHzZWoVuF/y/9IQvAvwFDfUkV2Ji59gAAAABJRU5ErkJggg==', 40: 'iVBORw0KGgoAAAANSUhEUgAAACMAAAAjCAYAAAAe2bNZAAAFmElEQVR4nO1YTWhc1xX+zrn3vZnxSKNQ26hFyYz8s2jaTX4KKc0ibcgq2HKh2IEsArVjvE+ggW5kb7LKLiuDnBZBW1dKW+SMHIXgTkMLhdBu+rNoKRiLgGtsJ7Ijzcy7f18Wb8aJZCWVYjtpod/wePPmnnvOd8+75+cO8L8CTkNJyF3RRQinoZ+byGbfvzRd3bf3Nq/O7By9EyJDXJ3ZOcqlfQ98lsxtLMny1RTtyVcq4D/ue6DxF9eefGw4th0CQ3m30Pr2ffc3/ppM+mfRnnyFhGymSzdOFkEq2hP780xeDAWrtq6TBF4CAMxvc/8M5GnkR3ZEW7FgNc/kxaI9sV8EaSMhu5kOFdMIgSQR4aggagCAw+C2yAzlBTU4pkQkH2hiMI1N7W72I1WSCMoPoBCkbZG4HWmgR0QgFNlU39b2wJ2G9xbn31HI3m38n8yn4b+LDAlhB7bTgZ3fQh7hNJSdJ+zcHMxm43NzMOw8YbeU9udL2+zAkhArAgIIwJYyrMopBJx6Jw3kZTAfn3iOwDvl80lY4DPSwmGwlC9h2WlVXU+eMWAhcuksAEiiQtc7idNQEYTe68292e7saXc9/Fnk0h+HhIb37m+a38m/kj3iV/yiyPJFTkPdBg655XDRDEutZ2NAntdxVt0q5vNR81Mzan/hzrfOAgDVeFnHhVZOIXUXmo/bEX3XKF7N6vqH3mLzSRHwb3PfyEVA397zVF43vzeKV7Oqvtt9vfm4nEICeSvTqwCMxgOAP9/6panbn+Vj9if9VZnXvKIH3I3gi5Xos4Z9xrUnzyD6RCAKAChA4IOi3Xoo32EXrcrO/vuha3eIKmUKAL55/00DAImYMjXR/vuha0R25aO6uNpuPUTFB1BAABCIUEmuPflaNmYPFyvBuxvBV3M5oK7gm/mIyQCIW4kxq+pRws6GwCCAiQUhgocBLBlwrN9nMJlU2SdUeA4A/v5eIwKAMi6wT5hMqv0+g1EZs8ASiYdjQQhgQmAg0mxW1R+6lRgBkXzEZM6ntlw7v78xyvCrfESf6t+IQVS0kot6T5DlUvJMkAg4z6QGyKuq/bVwvDa1PDOs9MN7b6F5rFo3M94xxQDkmagK4DwBAUSALBMUjomJqTpmrPswvp2H1R/orqf/dfNaLA75tdSpjhkLIhaOicMYEaDwpAtMxoJ5VdQNiczByKCIiiBxDqZ2aPlMfy0+n+WixoIuMBX+4+aVBArHBCJWx4z13fTbvBsPyfevf6gkdGLqcvf6td5Bv5Y6lYZmSOvDkQBUgawixq3heGVqeYankcmRj8MSAOQIIk8jqx1aPuN66ViWi9Fyz61HYqqMaha76ULmi4Ny5L0eCS1dPA392nNX1rJQHHAlIUvCD1aSjEHKK6JuLR6vTF2cYQdWTpTjGyEn4NmBrRy89Fp/LT6fV0SNQSIxzE2+0jDW99KFK8vFlExd7g7SRroVwMN3fnl2vL5zd+1ctsM82b8RgrVqbS5w3VB65E/I5FubE1nnzdPI5AR88UbraF4zZ4IjQkihOmat78YLmR8QGdi9XcEgA3N2vO7Ot5bY2cv41p5e0W4eKw08mv0nEhsJAUDxRutofGtPj529LBYn37w8O17/pL11BDgHM2iShYOaw2kof7fve/1ftx4EAHZgh+eoLV/TUHbK1rZ/rvV1dvZ9d3pQszba3G6zf88hrt181GT64xSwO5Fp2CJSIALRsvxtjK9tQgEQCogQTMJbjTpVRNXiavTpZUvogtZ0QgsC8iV4igQqAu/xmAUwEVcTQkQq/bHN48gdESnLlfVUASZUwBfEyIooIoCIMkd9UVcURRQjKwK+IADw75/vGR/fJY1+zxGVe++QWyiAai2XK9d486vPXryy7fPzvQI5aOdICE7enf9hPhdOgvJF7tWt4CMMOBuAE1O3qgAAAABJRU5ErkJggg==', 48: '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'}, 'checked': {12: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAACH0lEQVR4nG2SPWgUcRDFfzP/3b3LGZMzHwp+kBNFiVhqGgurFCkEsYhYCTZBxU6jhSGIoKgIIqgoNsYiQRADEcVCEGwE00XQSND0MTG5fOzd7u1/LO5iEBwY5hXzePDeEwB7gUtbShdVOOFrtJlHTBAAMUwU00DmvLdnUd/sYxtG5fubvbmurDYWFd1x1jwYINQvdWwNLE1Ctewf5o/NnpdkojQYFt2tZDFLTXBYXWl91vn5vFiamIXN6ipL2Rn1cIrYexOcgIog6wuIKhIFyOdviVZSE1LzIpxVEVrwqHnEe/C2oeQNok3K0MgKPRfmmJxOhVC0ltERWOMrCgWNgBrEVcOAQqty5/kyN0bL9B8tcLg7wleMwInXLDPIC1M/U3ovzfPpa0JTs1DYLDx5tcrg0yX6epoYuVwkH4B4QBAFMDNcAB+/JPQNLTA1kzL+ocLAvd8cOZhj7OoWnAhpCtKwTqqvSzOByh6NsMnpVHqvzIMIq7Gxf6fj/e12OlqUatVQwXKhSLVmP9RAVWFtxTh0IOLdzXayzNjerkxcb2NrUalWDKcbEQkQCPYLJ10ugLjspac7ZPJ+B7lQ6NrmiGPDub8MQzEzyornEZEoYOrw8YrZvh2B7epUi9fMVDAzzMALZDSpAqMCUJkoPci16jkqBo0s6+n/Wz0KSrKYjUe7CyfFhlG5hk/elgZU5bSvWef/S86C97wMl2fvSj/ZHzUx81i1+G1/AAAAAElFTkSuQmCC', 16: 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAC90lEQVR4nIWUTWhdRRiGn3fm3HPuvaVJb61uE3QjEYSilQoWiiCWEERj60qxxZVIwaKLIrahgkhE2p1aXRQtVAiJobXY7sSNVARdGdwIie5MMeSnuff8zHwuTpK2CTEvfAwMfM+878fMyAxJGEDvxsColzsWgz0iw0dDbJITJq/Sef4oivhVa2Tuh3WGbAzHY0PtcvfqpUZDR0EQbTNjq7wIwWKo7EI2PPuuTeAFKL82OJU+6F/Kb4cKIdjqaLPMMAll+7wr/qnGsxfmTqt3beDFbJefzldjJZHsbKk27gQxYoknyCmJFp92cnoVsDVHO7kBoJkJ56CZSVVEPhMx8qYzGCTYjtHMwIC0Jd75YokDJ28z81dFmiIrDaGhBMNtNAAhgATe3QNai9bqc7x3cYnzkysA/D0fGHo4wUowu68FEgftPY5WW4R4dz8EaPU7xi8v89E3K4A493ofzz+V0b1jaI2yAXMOlrrG+xeXuP5Tj1afowpQhfqAz6fucPrSMmC8PbqLs8d3k3cNd4+dBMAiNJrix59zPryySDNL+LqEY882QXDl5ionP12EaJw40ubCW330VuKWIScAclB0jcP7U0YOtrl+q8drHy/QanRopuKN84tUlfHyoRZfntpD3q2fhlTPc13qfTf4a5Zpfy+3mDbkupVx9NwCN3/psbff4x3MLwSeeyLj6gd7SQShYiOeQcxSuTy33zYSS1AURubF5FiHIwea/LsYmF8IHBxKmTjTIfW6D7RZThDWrToHVWk0EzF5tsPoMy0OPZ4xPdahv+0oCtsWhIiJyWbk3ZOYGaqBZWlkHqbOdLBYP8K8t/kibcjwMlmcdc7xWahPNLN6nk713coLowg1fFtHdY9MuuzS4blboYzjjQd8gjCrY0e0VlavxpYKZlTZPp8Uq/Hb5sjsVdkEXq8Q8u8HP/GJTnkvd3eK/yMnwChLm1xYbp946PeZVQGs/5TljYHDTu54NB61YI3tfloTwXn9SYwTjeG56XXGf27gZhy2voE3AAAAAElFTkSuQmCC', 20: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAD6ElEQVR4nJWWXYhVVRTHf2vvfT/OOffOnbFk6iWtxygSIXwQehEz0Mwga9AwAqMPrQedEdJC7cEenB760PzAgsAyKUrSwHorAn0pK/CxnKeKaPTeO/frzDl79XDuqDN38DoLDpvD2ef332vttddeAqCKiKAAnbNLlrmceTJNWaaqZTy3NgPWcA3LxbjGqfCpKxO6FyP7sz9lBv7XJ8PRnYuDg4g87/JSxCsoIH0EFBABA2ms/yUpbxfX/vmO7sWwDxVVDN8NB3EanM9X7Mr4aopCivZF90g5K9ZWDPFkeqTw+JWX9TRWANrfLP2wsMi+1JlMYkTyCyVfV1AU0aQw5HLtq8m2YN3EYemcu+9Bwf+CgPcY6R+UHkvSbHQWFLxzQppoNY/eb1A/kguM9R4WClfNxrBiCAcMkgFMkqjmAzPUUbPZeeUhzTZUFoJXBTHgnHDwZB1jhG3rQ8yNCariH3EGwgXvpoIHgkDY/m6NQ2emALhnsWHjqpBGLZUCIkal7OYDpN3ct6b3mwJeIRgw7Dla49CZBuXIoApLhy0+UeSmFfcgVCGIhCAS/DyHLE0hqBgOnqxz4LMpSpHQbCsf7ajw8AN54pZib1KYLaCQzwvfXexw/kKHYiTXzxtk2RIOGo5+1WDX8TrlkjDVVI68VmHj6pBWTTFzlnz9NfVKLhS+/7nDmt2TPLZnkvHPGxQHDN7DdJLBT51v8sr7VUqRUJ9Sxl8os3VDRPOax9pej2ftgXAj9cqRMHasBsDoSARG+PbHNs+NXyMsClMN5c3NJXZuKtOsetw88FkeWCO0G8qaFQXGXxyg3tCuSJUPvmxw4bcOzxy4inMZ/NUNIW9tHaBV8916ML/N8sAYaDeVnZtKqMLYsRphaBg7UaeQy7Kn2VK2rA54b3uFdqN79G9XALLJrapndHMJyERKUUZotjxPrAw4MTpI3FFEbw2fX6DrSbMrIsDosRqgrFpe5NPXB9FU8Sk9GTOvgBetg+jMhTMjYg20q56dIxHDQ4bLEwm7no4oOiGOe9NxrmXXhDacFfMDIut1zgUgZLWmPaU8+2gATkganunp/nAEFSOoyq+iZ5fcFSOXraOSJFk1nDs/9Vn6WtM/5gpqDV4VVcxyI+sm/vZe37Bla0BT1RuhmjFrslp/G3BQnXYVa71yvLD2j9+NnsYG6ycOdybTI4Uhl3NORCFVxS/ogVSAwiKXj6vpT4Vca0wVI6oI+xDZj4/P3btDHLtdTu7A0y36feI90xgYIYm17VU/nvy3NXb3ln8aenNhnWk1ml8sXZIvMYKyIk0Y7IPP2hYrNREuJdP+68K6iUtZpLJu5X9ZqtxtdcsDGwAAAABJRU5ErkJggg==', 24: 'iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAEmElEQVR4nKWXW4iUZRjHf8/7HXZmnNmZWdtayFoTEonoIIFdeZeoqwXlgTUizIguogOlYgctxZAgo4IkJEiiNA9F7XqIiKC7FQXpJkKpNbpQF3dnZmdnZr/D+3Qxs+uqs+a4D3x8F9/H83v/z//9nvf5hEaoYkSwALUT3QtcWGrVPKSxzdNCGEeGRBhwIu2TFecvNHKLCArgToWNfnPPHYkO3QmsdTyTdgBwbp6mgACwIUIvBMe6P945cP4DEewEVCZhR+bdn0hrn5s0c8PRGKvErSi7iquI74oxGUNYio9fdqqru5ZcrACIbsOUH5h3W1vSnvLazF21ShyKiCsTa711qIpo6GddPyhER/0V51dyCCMAtf65X7RlnedqhSg0It5MQE3QgZ9z/Vohfjm5YvBTqfXNu9eI/V0MfmyRmSqLGka4DesVrOcJUaCXfLH3GYgf95ImEVt0JjDV+j2VNaTaDdLIJGDCQPGT0hUgT7jG8GB9IbceqiAGjIE9R8ogwvolSRxpLERQRFRVFruqZJmhMgXaEsILu4vsPToGQLlq2bguQ6VkcerlFRGdbWaqzCok0obX95TYe3SMznw9+6WCbSqjKVC1bn4UX/GmWcQWklnDji9H2X24TK7dYahgWTjfZ9PaNGHF4lxDaAp0nIb5WYMxzaFRDKmc4ZNvy2zdVyKbcSiOWebPcfnh3TydWUMcMbl5JsK9Shl14yuB8uH+EqqweU2ahA9hUH8GEEWQyhv29Vd4ZU+JTNphrGa5c7ZD3/Y8c253qI7phHfTA+MY2tKGnftLbP+qBAinz4YceieP7wlRqFitK/v+1yrPf1QgnRLGAyWbMvz4Xp75d7tUyjr5HV4b03oIQmeHw7GBGqu2jxBaRRxIZYRfTtZ4elcBzxPiGHwXvtuW5+EFPpXR6WHXAR0HgjHLxrVpehYlGBqO6cg5HD9Z48ltI7iecPqPgFU7RrAKRiCKlQNb8ixe2EalaHHd6VBNgAJYC0lXOLQ1z/JFCYYLMfmsw4lT4yx7c5jeXUVGq4rvQaWm7HsjR8/ixE3BmpbUCISh4hnhcAM6UozJtRt+Pj3O4MWYVEIYLSufvZSld2mKSsHesIw3BEJ9N0ah4hkmoYVSTEfWkGyD0bJl14YMLz41qyXYtMArUCaV9jxaL29p1LKlN8PmZzJUi63BLOCqymWmad4TSn1fOPhWns/7K3S0C88+lmK8bBun6U2HilJ0RfQ3VNejSNPeN6W8r/WmwSrjY1rvIK0BBcMZU63EPwZVveD5gtZVX/+m1Jt0pWiplvW6dnVDWaCOQcKqrWGdPpNb8++wFd43s4wRNJp+efVT/Npm/L9A1cjNOMaqfp1Y+ddZ0YM4rMYG/d19ft7tCQpRoCqeNC1wa8pUNUrMcrxo3P7jqvsIA+cuG1bXyzjs19aGpfi4n3N9zxWx9bYZ3+rlCJLIul4c6qAN4uWy/NzQRKUmJ2NVJP5p7iZFXnVd6UKYOty2FFFgywgHasPydmbd3xcn5t/JVFPH8XJ/d1fClZWqLLKxdrYCMkaGxeWME3NClg3+2cg9+RvxHxj5MWVQbV7bAAAAAElFTkSuQmCC', 28: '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', 32: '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', 40: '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', 48: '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'}, 'unchecked': {12: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAABiUlEQVR4nJ2SQYvaYBCG550v+EUTIpb1vwRz8+SxFKT0VCjI0vYkFK/BY4XV07bUW08tSKF/IhDwh3iwFAxREzffNz2UlN2uIOwDL8xhXmbeYUBENBwOVa/X+0BEL8qyfCYiICLQXwSAuK67FZGv4/H4SxzHjMFgoPv9/vftdvs8TVM6Ho8EgESEiOhf7fs+RVFE7Xb702QyeY/5fD7ZbDYfl8vlnbVWKaVQm2oAUFVV4nmejEYj1el03rAx5lWaptZaq3zfZ601XNd9IK01giDg/X6PJEmsiLx1qqoKDocDK6XEWkv/T6sxxpDjOMiyDKfT6Yrv57iEiBAAAmD5Yvd58FQjMRFd3vGcUUS43v0S92/BjUbjVxAEtqoqUUrV4R+JmckYI61WyzqOkzGAz1EUsed5kmWZLctSiqJ4oLIsJc9zy8wmDENWSn0DEdFsNrvd7XbvkiShPM/Pvlyz2aQwDKnb7f5cr9cvEccxT6dTu1gsrgG8Loqie+7Jtda/AfxIkuRmtVqZPwmG0bLOj34SAAAAAElFTkSuQmCC', 16: 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAB9UlEQVR4nO2UPajTYBSGz/kSb6FNGmgoaYeC4BLcS3ErnTtcf7I56OgoCDq0BJpFQXB0FHEz6l26O5dOXaQdBKFDCSWhP2lpa/K9ToVLr9fei4OLD5zpwHPeA4fDRMREBCKiTqdzT9M0B8AtAAoApgOYGUKInwCGs9nsved5XwEwM4Nd1xXT6TRbqVTeZTKZB0EQUBiGBODQc15IlmWRaZpyvV6/abVazxzHUZiI2PO8z5qm3fV9PxkOh5wkyYVEh5ycnKBarXKz2RRRFL1qt9sv2HXdU8MwznzfTwaDgarrOjHz0WRSSorjGI1GI63X62oURXdENpt9GAQBRqMR67pOAEhKSQAuLSklMTNpmsa9Xo/n8znl8/knQlGUm2EYXmm18wAgZqbtdsuTyYRUVb0tAIg/rXRVMQBF/JXlgP+yfy1j5pT5Wid2AWYmZpYiSZJv5XKZMpkM9od4HVRVhWmaSNP0h1gsFm8Nw6BarYY4jgGAhBD7ab+tfX+5XJJt2yiVSrzZbD4wEZHneS8LhcLzbrcr+/0+drvd0XiqqsK2bTiOo65Wqy+tVus+O46j+L6fep73OpfLPQ3DUARBcPRrmKZJlmXRdrv9NB6PHxeLxTUTEe0/peu6dV3XHwkhbCnljcs+LTOnAL6vVquPruue7Vu/AF/bC2J/xTMvAAAAAElFTkSuQmCC', 20: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAACuklEQVR4nO2WP0hkVxSHf/fc+96dGR2ITx2tDE4ZCNlCUQikXbDSRhbSmG5DukCaKLz3QEkhttlAioAQSKZKJaRdWJhVIRvSK3YDM0NinPW+9+6fkyayKULyTFo/OO3vu/dcuOcIAGBmIYRgAEjT9JGUcouIHjFzGzUgot+89y/Lsvzu4ODgKk1TyvM8AIC4Cz88PJwyxhw2Go2PtNaNsizhva+TD6UUtNYwxoyNMV9kWXb0p4RFmqY0PT3dLIrixyRJ3r+4uMD5+bkfDAbCOVdLEMcxlpaWeG1tTXY6HYxGo6+yLPu41+tJAQBZlj3rdDpPT09Pq5OTk7goCiilIISoJWBmWGsxNzfHW1tbrtvtRsPh8JM8z78Ue3t7705NTf00Ho9xfHxMIQShlAIz1wq/g4hgjEGSJGFnZwdEdG2tfYeUUk9arZY8OztDURQiiiKEEMDM9yrvPZrNJobDIfX7fW632zPM/CER0XtlWWIwGAilFEII9zr5XwkhIIoiXF5eoqoqllJ+QEKIlvcezrnaPf8nhBCoqko45wQRtel/J/4LD4IHwYMAoBDCjVKK4zjm+35wfwczI4oiSCkB4DUx8/M4jsXy8jKstSD675ciIjjnsLCwwFprOOd+Jmb+9ubm5tf19XUxPz8fjDGQUkIIca8iIlRVhUajwaurqzDGOO/995Tn+cBau5ckCW1ubvqZmRmeTCaw1sI5V6ustbi9vYWUEhsbG7bb7cqyLL/e39//RfR6Pbm9ve2zLHs2Ozv7dDQaod/v+6urK2GtrdUapRQWFxd5ZWVFdrtdjMfjF81m8/FkMjECgEjTVOR5HvI8/1Rr/Xmr1ZotyxJ1Z7KUElprlGVZFEXxzfX19WdHR0evmfnNALhbNXZ3d9/WWj+RUq6FEN6q+bi/hxBeOed+yPP8FfBmFfoDykyZ0t/h8j8AAAAASUVORK5CYII=', 24: 'iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAADEUlEQVR4nO3XwWsjVRwH8O/vvZlh8jKpDaIW0iY5RBC7RQ9SbxZKDi52FQqtd/8A8VCEgmQ6hWxBehHPHi0abxbUQ+nBm7dF2oN4aDKhpSq7jcxkMiTz3s+DTdmDh02qnvqFd50P38cMfIdwHd/3RRAEBgCazeYrzPy21vp1Zi5igggh/iCin7IsOwyC4BIAmJmIiAGAnsa2t7dfyufzTSJ6XynlCSEmsW6SZRkGg8ElM3+WZdmnQRCYMUpjzPf9e47jHHqeV+33+wjDUJ+fnyNN02eGiAi5XA6VSoXK5bKwLAtRFH3vuu7G1tZWAgDWdcMXbdv+Tim1EIbh6OjoyArDUGqtp2roOA4WFxd5dXV1NDs7e//q6uprAA82NzcFAUAQBF8Ui8UP2u32qNVq2VEUwXVdENFUIDOj3++jVqthfX19ODMz4/R6vQ93dnY+p93d3ZeJ6Gfbtp2DgwPqdDqklMK07caRUiKKIiwvL5u1tTVEUfS74ziviizL3vU8zz07O+Nut0uu694aAwCtNZRSODk5Ed1uF/l8fm40Gr0niOg1IQRfXFxAaz31Nf5ThBBI0xTtdptt22at9VuCiJ4DQJO8jZMmjmMAICJ6froP7Ra5A+/AO/AO/B9AZn4MgD3P+88Q13UBgJn5TyGl/HE0GlG1WiXXdWGM+dcgZoaUEqVSCcYYAvBIaK2/7ff7lwsLC1haWjJJkkBKeWtMSok0TVEul7larVIcx6mU8lAEQfBECPFQCCFWVlayWq2GKIpARBBCTHWICEmSoFAooF6vZ0opYYz5stFo/EobGxuy1WqZIAgOi8XiO71eb3h8fGyfnp7ScDicul25XOZ6vZ7Nz8/bcRyHQog3hsPhY2JmAoD9/X2Vpuk3hULhfpZlCMPQdDodHgwGYOZnxlzXRalUQqVSkUopxHHc1lqvNRqNU9/3/15t45HKzNRsNj8G8FEul5uzLGuqhsYYJEkSA/gqjuNP9vb2fhvv35sB8/Qc931/zrKsB8z8pjHmhUkwInpCRI8A/NBoNH65ft7Nb8Rfh9J2szWAyZQAAAAASUVORK5CYII=', 28: 'iVBORw0KGgoAAAANSUhEUgAAACEAAAAhCAYAAABX5MJvAAAEAklEQVR4nO2YTWgdVRTH/+fMnY/X+xJ4pS4eFp6xDUjaxYPE2kLQggubhavyCi6yUXEvEcIjtMM80kWRgjtB7MqFtNm5qQgisZWqTaGFEhdtSRbFFiRt8GXy5uPOPW4y4VmK2nyAi/xWF2bg/7vn3uHOuYQ+wjDkKIrsxnjQdd23iGjUGHOQiBReEBHJHcdZdhznp3a7PQ9ANjIEgJTvUTlotVrO3NxcMTU1pQ8cOPBxURTvE9GQ53lgZhDR83L+TQLWWiRJAma+ycyfttvtuY1nRESyKVEKhGF41Pf9r33fPyoiMMZIHMe21+tBRP4p77kQEbTW0Fo7zAwRQZZlX2VZ9lEURUkpQuUSdDqdI0qpH5RSL4lIvrS0pG7fvk2PHz9GkiRblti3bx+GhoYwNjZm9+/fb5VSqtfrfZfn+buLi4vFlStXLIVhyNVqtZIkyYLv+68ZY8z169fVjRs3YK2F67ogom0tR57nGBgYwMTEBIaHhzOllBfH8aVz58592Gq1HAKATqczo7WezfM8n5+fd69duwatNYgIIrKlKvRXg4hgjIGI4PTp0zh06JAhIpWm6cTZs2e/pQsXLgwkSbKotX75/v37cvnyZfY8b3MmOwUzI89zaK0xOTlZ1Go1Xl9f/7koinFOkuSkUuqgMQZ37txha+1mBXaScmmfPn2KW7duOSICInrDdd0xJqJjnudJHMf20aNHcF13xwVKRASe5+HBgweI49j6vs/W2rdZROrMTL1eD0mS7EoV+iWYGd1uF2tra3AcByLyKhOR6t+AW/kKXoRns4jI5V1N/I/sSZTsSZTsSZTsSZTsSZT8PyREJO87THbtBC15NktEDANYKooC1WoV1WoV5U/NblAGB0GASqUCa60A+J0BfJ+mqdVa8+HDh5Fl2a5K5HmOer0OrTVnWUZE9Ctba2+KyC9EhNHR0aJWqyHPczDv7HYpq+A4DprNplVKwRjz0Pf9eY6iyBJRx1pLg4ODcurUKQCAMWbLndez4eWE4jjG8ePH0Wg0CiIiZv58enq6S2X31el0vtRaf2CMye7du+ddvXoV3W4Xrutuqw0Ukc3KnjhxAuPj40YppdI0/W11dfX1arXaIxGhM2fO8MjIiON53jdBELxjjDFPnjzhhYUFXl5eRhzHW+7AgiBAvV5Hs9mURqNhmNk1xvwhIidnZmYWwzBk2jAmIpIwDAPXdb/wfX+ynEkcx8V2JCqVCrTWrJQiAMiy7G6apu9FUXS3XIXNGvd3ybOzsy1m/qQoimNBEGy7K8+yDCKyxMyXVlZWPrt48WJcCgB9VwOlfBiGtHFHQefPn39TRMaLoniFiNwtSBhmfug4zkKapj9GUfQn8Pd7EAD4C6k1OLoepNeBAAAAAElFTkSuQmCC', 32: 'iVBORw0KGgoAAAANSUhEUgAAACYAAAAmCAYAAACoPemuAAAEkklEQVR4nO2YT2gcVRzHv7/33vzJ7naxidiFwkIiBioN6SFpFDF6tBTFClkE6VFvgidtzWaHYRuJXgSPPbeKKdhCoeDNqKA1EQkRFFtZ4qEklfzb7qazM++9n4dkY7ttoemmfw753IaZ9+YzvN/vzcyX0EIQBCIMQ9s8Hh8fP8jMAwCetdZmiKh1yP3CAKoA/nAc56cTJ078AwCTk5OyUCiY1otvu8vIyIg8d+6cAYByufyOEOI9Zj4spfSJCG1IbZgxw1oLZl4G8K3W+vMgCKZv8eA7xJpSxWLxuVQqddp13Ve11gAAIYTdmJfRDpsPRsYYIaWE1pqttZ8Wi8WPN+cnIuItsebyBUFw2Pf9i0KIZ7TWWilFCwsLYn5+npaWlpAkSVtinuchl8uhp6eHs9msbTQaIp1OUxRFF+M4LgCIwzBkAEybUlwul3uklD8DeFoIoavVqpqamsKVK1fQaDTaEmolm81icHAQAwMDbIzRqVTKWV9fvzA2NvbW5OSkKBQKloIgEAAgpfze87yXrLV6cXFRnT9/HisrK/B9H0KIHRXTWqPRaKCvrw9HjhwBgCSdTju1Wq1UKpXKIyMjkgBgfHz8bdd1v4rjWNfrdXXmzBncuHEDvu/DmDsapm2ajVSr1XDo0CEcPXqUjTGWiKwxpq9UKv0lmJmMMe8bY1gpRVNTU1hdXX1oUsD/3ZnJZDA7O4vZ2VlyXZdd13WY+UNs1tjzSqnfHMdxFxcXcfbs2YciczeICFprZLNZHD9+nDs6OpAkyYox5oBQSg0ppVwppZ2fn0cURTteU/eCmeE4DpaXl1GpVEhKyUqpTsdxXhbM3ENEsNby0tJS25vog3Lt2jUAYCEErLUHBRGlmzLt7lPtcPPmTTBzszGeEmh5LT0pPJpiegB2xbbLrth22RXbLrti22VXbLvsim2XJ1WMBYC15neQ7/uPzcR13Q0jZjBzXRDRnLUWAGj//v2PTayrqwtCCGJmCCH+FkmS/KC1XjbGUHd3N3d2diJJkkf2iW2thed5yOfzMMaIJElia+1lEYbhdSK6oJSiTCZjhoaGEMfxIxGTUiKKIvT29iKXyxlshCozY2NjfwoAxMyfxXGcxHFM/f393N/fj1qtBiHEQxNsSu3duxfDw8PQWrNSiojoCyJiaqY8YRgW9+zZU67X6wkROZcuXcLc3Bw8z4NSakelrLVbUseOHcO+ffu0lFJFUfSjMeYVYONHhJpBRrlc/iaVSr25vr6eSCnVzMwMTU9Po1qt7qiY53no7e3F8PAwstmsZmbFzP8S0QsnT56sBEGwtU4UBAEBcB3H+bqjo+ONer3OnufZtbU1UalUaGFhoe3Ux3VddHV1IZ/Pcy6Xs1prdhxHaa2vNxqN18Mw/KUZiW0V0C2hGZ06deoTIcRHSikyxkBKuaPBnbW2mTAhjuPv4jh+NwzDq7cmmq2VTZubLYdhOOg4zgfM/BoRde5EI2xuntBaR1LKy8x8enR09Evg9pj1bmIAbg9sJyYm8kmSvAjgAIDsvcbcjxSAmlLqKjP/Ojo6+nvzXGsgDQD/Ae/QTpMGZ23cAAAAAElFTkSuQmCC', 40: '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', 48: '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'}}

EXTRA_ICONS.update({'xmark': {12: 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAAAx0lEQVR4nJWQMQrCQBREZzWKomBjYqf5wWvFA2SvoxewDFgou8h6BC+hHsAqYsiSzbcxaFALpxr4w/zhAW9iRuubbwSyTRTUvg5lmyiofQsAbjvy+0M+WzVLhEAlBKpcT2VvwBccojEAIE3RZoawmiQf51zuw7hQYczHOVtNkhkiTdFu7ClUGDtD7AxxocL4/fY5+Ie8Z21l9VR2fG/pruXCOaAbeOtc0wg4rV6vTRSUhu5Wk6wbrJolpaF7tqXJX3g+eP4C/gAyxG2YqCBdHgAAAABJRU5ErkJggg==', 16: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAABYklEQVR4nJWST0tCQRTFzzznaYVvHQThIIjgNmgbgtskJPrzaZ6fJhU1FdRFEGOfQOgLpBltXGs6Y5wWz5f4B6O7Grj3Duec+wOWRUBQQ5IQ2Chy2cN2b2tw13t9aPnLuJn27JPKU0MCgO/DCZeoIe2zylNn4uGOA40IAHiRWU6eRFtmosrUkEUAKAYS7Zcqy+Noaz6d5AAAGpFAvw+HzbQ3b6sa+ymarqqHikxX1dlP0bRVddxMe/ThEBAi9CEESH0h7XRYcU/dwmxoKoKCMeXe2Q/76B4ObkUWi3B2PTnC0T6k6agH9pJkL8lZR5W0D0muPAOAszfePbUhFdJO1ZZUM7KN6FHiRmRfVlKJIJxxM+2ZtqruCKe2DKfGMBxCCGpIkcVi1klcxRKxhn039dfR4P7sE9+hHXuuSm4iej1/mxcOLocNashfAKgz8eDIOwDwIQM4VgDsNL6G3J98/hPyH6Wb25AH7aV1AAAAAElFTkSuQmCC', 20: 'iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAACH0lEQVR4nLWUz2oTURTGv3PubSdp6qJgW1I0o3QjVTRvUFKoQaGCCD6AiDvd+ACtLyDapT5DCWoZWjeF0gcw4EJ3iUhCg1CxEzOZ3HuPi8mUia1Q/53VZfi+35lzzzcD/I+SVbDsLGpZBf+N5pjhNM9OFERBacHuzT87fHX+MgDIDvSRZng+3Dh3xe7NP4+C0kLWmwjnoAA4OH7MU+qe903fDWv+Tao036UAqsD0a36ZPQ54ShX5wBYA3E+9yau2YEVAJFg3jbg9VqCil6OtsOaXqQJDFZiw5pc5R1u6QEXTjFuiaF0EhBYsAFB2PHoCF9b8spejLZ3nWRO5jo1l0RsjMYRdneMZ03P7zqDqrTTqqWcElN5D2t3L01tdUNP9r7YNAbwpVTSh/dKPZHnydjIyVWBS7wgoC4te+5fUGG0rphIAWCef7ECquVvNDz9DAJwyC8OKzfHGJ4LSTv03F66pcdrVk6oUx9IexNLSk6qUz9NufzNZQDYaIyBZBacQ1tjWeZ42XduByJJoLJnQdnSez7Ki7SNYJqCcQrAG6QcXr7JCoCd41nRdx/WSO8ndaHx0BtdNz+3rCZ5hpiDc9MtYg6SwhDgHRQQhK4+0Pz5netJ2TqrecDuyA+2tNOrOoGq+S0v740UNekgEGQZyOOcwVE65p+7AdqPu4OWZO5/fZ7eTnBv1KCgt8wE/ALsXWe8v648+2qzwn/9Gfrd+AK2aHKla3vKoAAAAAElFTkSuQmCC', 24: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAACnElEQVR4nL1Uz08TURD+5u2ub9cmkpQbId2G9E/g3vSGKMR40JP82Fr5m5rQVjxyIMiS2sSEpnf+AiWRGqInSTjY3e2+feNhd7VAISSoc3wz8803M98b4H8YA8QMulMsgxh3i80TxH38aVBWkRnEvfnibYn5O+/NzeZdTTLOkwgMfOm49viw7Gv54PPIL68RQR83YU0CHjdhEUGP/PK6LtqfwsOyz92KBP+JEVllEIGLM3GBCY9FwkXbpp1g3/UWtxBzv2oCAPer5uIW4sh3Pdumt0JxkQhLEGGBCJyzFkAKyAwx8/zbD83wWANJzEoWRCvyXY9qA8XdiqTaQAW+61m2aCUxK532vElLZ+fMEEQp30ubyxw68F1P2qKVKFaGSWY8Thryydft6LBUt6SxncSsDIvMONCeXB128rwc55ocuA+TalDBvuvJgmhxAsSKAfAOmNYsi4gMIAp13VkZtvP4SYxr26UaFDdhOc+G7ShIGiwwIoKWD411EmA2MIrC5I2zMmxzE9ZVwFuNuxUJAOH7cpuPFnTouxd8tKDDg3Jn0j/NpuuwCYuWT6LgoPTadOjlONAsC8ajcaDZdOhF4JcatHwS8RW5/e72GmA2o+jA3bQc0b5ppnGo6/IuM2WGoBpUkAEmMSsyACLdsJ8ON4h0g4xUbpYtWsH7Up1qULu7MKYyzWURHZRembbxTqtMNjmjbkWmI3E3ZVYw9fOGXDndmZRV/qOICJp780UWoiMEcAmwXzVp+STiftV0VoedKNCeYZFJBDChzR/nZomgp/0oOv1ujJjR0yadpwzymQ0UAFBtoI6bsJzVYScOeE0bdM6MD6dn1s+M2JUFTVypi7252XwkU9WRX6nefHHalbrR/so9nWT8zy7/fewXeuGJBdPLEvwAAAAASUVORK5CYII=', 28: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAACoklEQVR4nN1VS1LbQBB9LY0knARjLqDB+Ag5QPZ8luEC/sAmvoK5QsLGljkB7EByllThKq5B+QQxBmzP2KPOQuUvMiZVSaqSWc68ea97XncP8F8uvoHgG4g/hZ9dZNBaDNZjFsDMIBX6RdXKFyciaULz+yraKasrv1SrwVoZFN98EgnYL/FdgbldYBXJOgDwBez5i8wgvoANAKMo3+B2gfmuwCr0i/NcAGC9UIpBMIDummd30z7WkWzQEQwuk+iYQbiERUcwOpSB2KSK7ppnmPRXWUiHGRZOAfVR1r2cXda9eOBmrcyoZ5ruQacyiZqOYIahDLzsDKO6JvAOOycAiAjxqx4AwDCUAd/usgp3+ny7y7qVDya4USQbs7MC60g2AKBWg7Vseqp50yeIZMPZtCvqIR56OXtDd8dnANjNiarqmqG3ZW2Metx0D+6T7D4jJgK/KrAsMgxl4G2Jsvphxt47SgqhH4+9bSHUw/h846BTXkW+UmAqAlhEMCqSXx3PrupBPAIAN0POaBCfeYedKjNsIJ0cSKui37xSBaZPRIkPblZUdT8eexlyvAw5uh+P3Zz4okPZJJqV8JsEUk3umqG3bQs1iM/0IP7mbQuhumboZO2SbuWD+T5Z5lvsA4DAABE4IRcV3TMDN2tlxk/cdPbuKwAwEZ72yZNpunudCjMIBBBmfixmwCCcgobXsp4QJOSqZ86dvaQUuQbh7neOR48mcLNWRvfigfNBlHUoA5yCsHYWhX6R2wVW1ztPSYPJAJjNo/k5pCJZ59vdBNsu8ODaL89zAVgxw23AzdnvR49xkvpSnTMj5gvYtN85UZGEmxPHsAHLSi/VBYNrNVjqyi+Nv+dLk72147qVL6rQLzKDfvl/WIt5w6f08tLf+jL/ifUTIsemZBM3ZeIAAAAASUVORK5CYII=', 32: 'iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAADWElEQVR4nO3WQW8bRRQH8P+bmZ3deG1XghNNmlhxTYXSI1cOUFdcKHAoK/ge0KvdK0V8C1rJTVXUIKiwWyT6GapISQhNgiKQUFHqXWd3dmeGQ+N27axdt2p76rutdmZ+M2/m7Q7wJl5HWAuyHXDbAW+1wGbu1wIb9rMW9OITmAGdpc2xaLXALEB2rTGvfq5dTX+p/RB1FuYBwHbAJ2JH7wbXTp7St2vX0tu1q3atMW8BGl+pyD+0V0AEmBjqe/ctJ0BiABLvDzrL5ynY3rUdcAqgxzEKoB+u1pZkGV02xxrMZUj/VUwCX9rr4MDTPoVpIAJBGcQHOhIOe9epmt7g1vIiBdD5lQ6xwa3lxWoZXe6wRnygIygDY4uzMQK278NaC9KGf51FZtMrcz8OdSIc1nCk6Q1Wa0tDNI8Jx9zhDmvEoU68MvezyGyYTHxjLQhfwIws5th+tMDoMszD1dpSpYyueDqQq1OzqUKcL118sAMAg87yolM1vXybTJnNtM+apWB7dzjWVHAkVUUDZmYrSe0HVjPrefaeEGMTUqxZ+rR4vyeCE9FIK6/CpQrNOgDIMnsv7mvl+VzOgk0Fx1FRNXcdl9WTRzpzPSZAQHxotFfhPFPmjzTEudLFBzvTsGeCeTS8sfiOnGO/Mk4rmbIaAIQkbo29rxL9sf/53v6zMGBCWbzKmArmUyp9ds+ZY2fT2GhXknBdEmlsjHDZWenx3/Ml80LgyKGpmJ7jsHrc18qrcqGUXVeJXfeqnCeP67Tu+OjNghaC45iQR0ff5zJTZisl+5Ey9GGmzKbrczcOdSIkOz0Legy0LTAKoAc366dk1XSfYI+Leivto1n+ZOfvymd//pMesKZOzYZXHkN/OkIL/iAjp3T4ZT/8sb7gzJmukHQm7uewCM3h0QeAwixUuJslZkuk7BwubO+126DLua/N6AyugxHBMie7Ikp0Jg51VIRRAD1MWynY3k37rJmlZsOrcDcOdSR8dlox/R0RbHtldFGFe8gAQDJ4J7ifx35rQeTrbAQ95M1MmQ3vBPchGaxF4f/ieEoJwFrjZOakVwCiR/8ll97+an9vWlEP30WdhXlZEd8CgMqyS6ULf+3DAkTF+MR4ZVeMJ51zl6jnGaj1si5Rb+J54n/Gkihmz2JtWAAAAABJRU5ErkJggg==', 40: 'iVBORw0KGgoAAAANSUhEUgAAACMAAAAjCAYAAAAe2bNZAAAEWUlEQVR4nO2Xz3IbRRDGv54Zz27AWiUHDq6KLZWdC+AbD+Bcg2UoDvYrAJEcF0/gvAEkklw8g1wuwMjmkqrYlUcg5gZlOQcOHFL6E2p3tDPNYSVblr3WGkLBwX3brd2e337d8/UOcBM38RaDGcTPlxQ3IP9RngYkP19SzKC/DXLV9b+RR6UlIAL3duZm/Lz6JI7sCVHrJ96EwGMwETgrBBE4bM4te76afdOOfyA6+X2Yf/KXbEIwg3j/3l2zVzzhFwvMB/Mc7RWeAAPJJ6jEDBqWNmoWq3wwz/xigc1e8YT3791lBvEmxPh7F27g/pIgAvdd/NlUIGfD1zY0PRfrnHoUNQtVWoPFdgKcqsg2BK3BRs1iTQeyYrouDl/bcCqQs322nxKBcX8pA8wfhwwADu43OAYJKGbIqG1jnZOVsFmspQFdAMmJctS2MQNSCChYhmX36+g6o5H2dYIILtotVPVtWYnaLgYgAVgvEMp0bd0rtSrcgMQqHBH4UpDOyHt5ocK2fXprpbUxzJ8NBiAkTebCZrHmDRMTJDhJHLXdlr9yXOYGJI7A+BBEa7Bhs1jzAlGO2mPPd2zNL7XWByCcLDOpTAkhA2BuQPql44rpurqXlwoMC0BGbRd7efEw2ivWaQ32DKRwBoIhiFRmCJI09aUgqcqMlGtE+kJN5+SYQlKZrt3Sb975KrrV+9rLq4fnFAmEMl1X90rH50qatt5EI7sAFMjTEhDAWpOIjHvpTYlF02c3KPFQkcwgmWDGgZJSyLLpOMdJmZ2nSUSGHQBBgNOBEKbrtrzlQU9lAMkMMw4UNQs1qcWXsWEQIJjhiCAYcEoTbJ+/vS7ItWAGQALbp836s9Zi0Rh2hAREaxLGuCO/1FpsNCBXV8GXbeG0uHQ3pYDQECRqFmpKiw9OQRiOAGEMO6XF+/29Yn0tMUa6zoDNBHOuRPuFqg5k2RoGBop4HgkGHABhDUPlRrb9FaPj2jBjvVLV04kjM0B02rzupTdFggDHAEVtF+ucvDbQlTAXQILBaBj4iA6kMH3e8v5896PIuLoOhADDggazbPp6CqXCXARRlfPOKpTp2i1v+bgM/GL9lVbF9GzNy4szp+64WE9nV+gqZZJd82PhqQ5kxbRtogiGICM+cpSMDu/j1rrpDIAwUKhjYz3aQ49BnLKLJ03tb/RtuXFuao+DXDq1C1Wdk5Wo62IwFIDYywtl2rburbQqaVP7gjLcgCSCC3cLD3QgN8Z/A9KclQiMVThuQHql1nrUtTUvEApAfFqyQJbD5twyUfLc5DK9t0QAwCQWIAnsEBOGQ/Fqix8F8kut9ahtq15eKCJYdoghCAwxP7rO1TAHh44Z5Ev5fb9jX/l3pK9zQpmerWWx+HNAK61HpmOf6Gmh/DvS73fsK1+o75hBODjM5szDju/tzM3Ez+a/CJtzy8P7WQ1s9Kc73C08iJ8VP+/tzM2M5s8c/8W5aWKi/8WJ8iZuIiX+Au9OILXejsuKAAAAAElFTkSuQmCC', 48: 'iVBORw0KGgoAAAANSUhEUgAAACoAAAAqCAYAAADFw8lbAAAFdUlEQVR4nO2Yz3MUVRDHv93vze7MAIU3BUmyCJQ/Sv8DLaTURJFkEw8c8cAfAv8CR6u0vOdAdpOyFCJiqUerxCoVRcrE4I/iRJWwOzP75nV7mNlkCdllJwflkD7t1sz0+7zv637d7wF7tmd79t+ZKkgvgFVBT6xPVfCo//+VT/sYh0QEuXXpeP3EizL5603eILqd6SIMnYXfFeQiDBH82sdT4aFnaKp+y64T3c7KsXTYd0NnohfARNDeytHXjr3ob/Ry+enYC/67ZGnqdToLr9dHT3JHn9dPWjoLnyxNvjF5mL4n4Ed5yd/orRx9jQiqF4bz7Bgfm3Fz9em456Ifavu5kT0QXw/ZeK+JS9GMmmureh2WTiEfD7J4N1lqzAQxtYyhMEvF1w+w6d2XtZpkL2P27wQAdlJ25xlcLJchj58lQqN333sAnCbiVRDZEO3k8sQ0nUL+7QcIxoZcnpi2MbVUEKaJeABc+j6a1uLDRFBc3Fm88RQNqZEl6plhvECCgFiBNOtqc/9761dHKbsF2ZgO6tSGIHS5imGwF/gwIpOl+ltdslcqK1q+SDRzt8Mk570gMZaMCMQwOHcqpAjrMbWT5ULZnWJ2O6QKwjxXMQQWgQSWjBd0VfU8zf3dBYYn1PDgJYguwgTvbnzhHug8MRJriUUgTOA8L2CDum0nS42ZAvbkJqxePzkI2YIg9LkKE1gUYgNiMBKX5PPR7O9flruBDOUZ9uARVS5PTNvYtkm3lk4EYi0xDBLX0YVoYf1KX9l+TAZ124IgynMVLpZbAtuH9HPR/Mbn4yTlWFVhC7YxHeyjlpYD92FNMXCad3U+Wli/AgCD7/ptkMpI8442o8fEd2XQh2BLlQZhNxOMNXM9TFtmIaOrpAid23rHWmJiJK7rFqKFP65U2d4q1dntsINLKiVsnmtXAQQBxa639cxYYjJIXKrz0dz4SvatUt3uZ3c0d+eq6+SPJJhzqsyIDSN2PVWmrTgmRuo6bqGAPFkJEqioaN/6ajy4PDFd32dWWKnWc6pMINVieyECiUJrAZGQuryL2X6yVYXcNeggbHd54tWgZldU9KD4AhAAVKFsAGL845yfjWfvfL1bSKDi0v+ftivQwaUP6uYaA0/5Uk1VqCqUCOQ9wKCDQc1c2yoK1buuXYEOQob7bIuEas6pmBLSGJAx5W8COadCQkEQUytZOvJIBRvXdrc9tSfeCkLbHrk9WYqd27Y9MVLX0/lotnpSja3oIKQNbVsFkRuoODYgFtbMA+8w84wQUhsQe4EwF72BCsKgRq0H7SNvVw2DsUC3Q9K2EmotsRLSvINmfGb9q9rp377JOtpUKvZZX3ZdvoQNw2CpasyO35S0Jt8MIrOMUsmHIAfq/ENNyUCIuEd6A83yHprjhsFIRRcXYYqSOflGEJk2dHQz0q84/YSJmndWXYomGEnQr2ClshCqBzVqJe2pIgwWYXalqCqYCJKsTL1u6/wJCeJ8p+QYUHK7Ko9Lvk0fmT8TzW1c6485tqLlUUR1+VDMRB9Zg9g59fxwFzQSEhjoDZp3VpMUTWUkgwnmc/XGIGTmD/XK0/sA6LALiZGHu4yiZwE810vEExVnHFsut+u6kZDbYQ8011bzxM+B0A0KWA8Cl74bWXGQHHq4GwaqqqB79zp/AVirHTAGgIQRG2KkaSqV+slNZec3PneJb4LRDSM2AKR2wBgRrN+z3T9VQbhY4czUn9mhc3c7pPS+ZPozGUBEf3GZP7O/+ftnVTfsQVhJ9bR4vckGIk5vCvy5QzN3O5vH9KrWjxe9dLyeftp4fu3jqRAormUqO+v7LL/VxZdqevW5E7cuHa8PjrVre1IuycZ1/ORfO+7Znu3ZePYvoCUI5ykCyTsAAAAASUVORK5CYII='}, 'copy': {12: 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAABLElEQVR4nE2OsWpUYRhEz3z/f3M31xU3nTZBsREtLdVGRIiQRoi1nY9h6TP4DIKNsRLRzlIbxSbIklLBgBvidf/7jUVQMvWcOSMb8eJ6x89Nj5d+XC2dPmRyIQIIvrXj6f7mw8MDcSa/Xm/fnQ/l7bhyAvRDRBvzaxu9U4/2t7eG0BMni2nSx2m0AUloPM7WL8q1lu1B9FPsdefrM5tbG8UDeVoCIBBrJ6EWkud/jtrhbHd5J62DsiFs8syjIFEFDOr8lGjKCqWB01aAJ4yRVf9zNxCpZB617wJsgMosiN9eV04nmx4xwfL9+Ory49JxsTX6Uhxe5WqDfFkBlaLhZP/KvaomE59xLmTf7naWu/+EtRR/UjDMer3BFQScK7Tv0zs/v9mxdSL2vqz/AlnMhKtp5xmhAAAAAElFTkSuQmCC', 16: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAABw0lEQVR4nH2RvWpUURSFv33OuXNnBmPQSlDiIIiQ3kIsBk1nrCzmNcSXsBCfwM52sBDzYxVDJK2tRVAxYQSJGKITde6955xlESbEMLjKzf7W2j/GKWmItwGpXuk99F17EifyEua9mTl2mh/N/c5g9GE4xLspoM1+YHHRS5jQA+esJYGBS1Hy3m6E82Fdr6/2BgOSMUP1am+j6Lq71e+cDDxAFqk953w9zu/HPtwKAM2rhaXQdbcJjuowvhBMOGNphmuOcsZYLNNkIWj98pVJsrXQ8SUXPTbOu2C/zoJTOEt14V12VQ5zRcu16oO4xn7dr3xYB+bJs5Y45gEC8tF7LMJX639+C1Ct9QpmRZ6Sw2na0dIQL2Hov3kqg8mdFIRsQDJDoIAUEVFSlBRBUVkRYbWSDzNdZd+Z96F0OVAYCEiCwqgOYhWTDk9A50DC8Qz/R+5ROkjvclTIYw6BEken7Drz0nb73pfRFBSiMSMDGT7tAY8BtHXtaXWUttvLuy9PDxXw2aXGDGfLk5XeGzMMZIAD2lzwN22crmuzv8q3jwWMahuQQlnXe5W1NspzfonMpX++kEXab34q8dzubEUNjw8I8Bc2vN0pcSbcIQAAAABJRU5ErkJggg==', 20: 'iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAACYElEQVR4nJWTv4uUVxSGn3Pu/WZ2dpdEFgQbHY2mtUgTguC6Wmgqo+DW/gH+AXZrWiFdIJgqVUK0EEVBCWRcNEFLAxYiRtcfhbgQzWb2m5nvu/dNMYM7uruib/senvO+nHuNDaQFnC/3FINc/xIadrQeCAOXkEfDg+5V/6VvWsefPuwsEOe+pbZ1kPMEmycNLre/KqbDn/1ulhlv5iRyc9K9rvKD+t98uDX/5JEWcB+Zps5sVGc2Mr0nSnhCkyQJ0PgiM7y3mlMs/PP4if+u6zt2cQbFkSlYrEezNUB5GRgmeQsE4Ebor+aquSXsHLzWD03jSAT452J7y1SLk8imi5Z7byXfkeUV1hUfj0agzBmsLbAIMFnwYzFTnKCXYVsB98ufQ/Sz2IaBxmGuUYMosIHYy0qq+6X+alItY/ZHXVmzUbwn0TgOiAb0sJIpj7Gbztr+v38FKC/uOITCB5EAfMiUIUjGhIRLGP6+TpuB1iQz8vCKH6d3QWsKJvRBQAHETe2UI+4mqdpwoZERbqKxKUjCuOYPqr7KiZnYotboLEAeDpCBaYcX1V1j9LLfKMt1nsCNdmFfLz3uXmofLHo6XPeTS7zK2RJBU8ga7kA/vW5U/LSWyEwYhOBdmyfBUgKYOrp0G7gNsHr1s32tbT7D8+qmHXv86t0WcZQkqBJJ+qK80l4GBbAECtGCASTlC0yGT6vgp9SZPff05cNi+9bdFQcWk9mwmgCsghjttBd2et2tDFJJxXJCrpc2t1irAzb3rH4rUca+S1nfp6wJ9TC07rvmUFisu/lWg/ybhn4aH/gfg8kXkj8fSZUAAAAASUVORK5CYII=', 24: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAACn0lEQVR4nKWUv4sVVxTHP+fOnZl97q6whgUl4AYVBAshYKoE3O1SWKiYdNYGUprCSsTKwn/AJoWFjRB8u4uxe0rEKiFgYekPRCRaZOO6b2fm3Xu/Fu/J7sqbJ0u+7bnzOd/vuXeO0SIJZ0aqVhYu5lPuShyoo0Q2qsllKMvtn2oj/DR9+uXynzfIT1xgAGAtQDNDWl3YX4vnReHKupGcbZ2XUJGbRcdm3Ejnps68uKse3pYIbqzNK8OPa5hzzspBI9wn7c2wZqBkkY7f47pV9+ApWyJIOPfRWa+Hl3ASjkWchFG6KCEbmwfMcCEoKSrLOu63/vKh78xIflQUELadTwDVveSgDbkFjpFBOePyWKWfgYdewlg50Gl8eTUzvo6Bptib5c1GuBWqqXtlUZPSJOxwFERkUAB4M1SvFpeKeX+R/yJZx2BfBu/SkzBt3akwGbhFxhgmxgMgjtNPoalUi/SsNJxIT7N6M1c2Mf1Y+SGTGm8e6VU5wzd28mkFUP3+1dEYW97dBDkYzeSjvsy1a2vjoDv0amDavbnPQAGD/+V2/B+1TdIuGmj77bcpyjlnlpKimaltLAYRA0z5RKiErd3h9R6vt+Wcn6dSe66ojGkH6/HxZKe3cXM/vlhrVg+eTpvpFw00GxMmpKE7s6FJlHksvgl/F6m5JmFjoH2vHv6vWUy9k2ZLDx4BZ1ubj5EfRR1ehlmypbfvt8oPdhzW3SOHQwp/+GlHrHQ5+/7Zr9w+5vnhSbh/H7e4SDRDoy1lOUECvqhWFm6CxR00kyFTE8N87jlAYYR+2ueNpN58MiMx2mzbnOoN3kxippzNzrfmilD3YyiTfJJejksD4CWsWvbXw3r8NvMcq9fjgLanYyZfONesxe6/aroSw6X3iT4APHA7Yx8OkSEAAAAASUVORK5CYII=', 28: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAADPklEQVR4nK2Wy4tcRRTGf19V9e2ezHTaRCIudLrHhWC2gwuDICPoKqILmYULN+ImqP+BTBQU0YVkYbaiOwcEM5md4GRAxc3sYhBmERoVRDDa8+jH7bp1XPQj857J40Bt7j33+9WpU+fjiiPCDCeR8qUnn3cV/5VFGkWBJDROEilkbPa79mnllebHtkJgjkJgAO4oAGC28kLAuS985p6KBewSByzhipxaecp/1L3eeF9zRFbwo/eHAsyQhLF9u5qMRtE2E7vFASRICcvbqSjX3Ifd5caC5oi2OIC4vaKjBcjGgop7d74HIku4fCPFctVd7i41FjRPYYYbA2wRL2E7VhqdI0eI74IYPt9MsVxzlzvXZl6SSGGcME9hK+enCFulVgtqZ5Po+Tb/YZSOk78LSclAMvl0AfjemSFbxHeu16+kfmc9b7n1iuk3+uX1XptLvNZsgYVj1e9CAOSgAHASllcar1fOhfcs8ngW9GgW9BgVncVUlYbHdI+RBn0cNtnbM+QUMaV+Hq2dR/ubrt1Btjls+H1HALBCkcJ8NuF9b7v4vOfsk3KwUvkUG3xXr1FSfCDA6JZIILT9yMXmv6M5sOXpiQOu/4lj36DJzJshfj1fsgdRPgyAG8wB3Qkbz8FDBTzkOBnA7qOS4TcnHCDzZkoAdhxKJEQhDYbz8ArWBubH5Mym0J++6px3uFKQjlrBuYyAR7p1dAVPTxkgza3G7Wv1t3wnXUVMx2gyzEuDzZmR0KA6iRRK6uf/xG+ydvNbM7QfkIZ2vbYlwGwBp1ebvwCz9vMTZ9gAyr6tuWYX4PaX9UrjXJpoAbXTQJzql1++tTWS2wcwqRj4z1p/9Gj86sIfdwDypfpz9sPMiwCdrbiqi7//uEtjEa/5gdmFoYQNy8WwSVuePrPpslBN+dgiWu2kWi0LWB7znDc47d9Bwm+nz8z4ibXZwOxaHB5VsasCyUp4pXwrJuf0bg+9XU6R3o47UDnl6PUTEJDI8r9iJ6vKY3QlzFam7CDnHXqRu4nDgeREcE4T+3qzs03JKBKDfw6nmwA3WD0wV7aAA1z/2fpVl+nNok8wQxxm08Ndhox+yu3r0mTzEjdI+oB0UPr/yC53NaKc0NIAAAAASUVORK5CYII=', 32: 'iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAADm0lEQVR4nO2WPWwcVRCAv5m3d+s72/HFJBIiyI7TgEDQuIIQxS4QFigRlSUoaKmgQBQpEHZAogCJhgoaJEo3UQxBQgjZhkg0LhARhSWTBJMAEpadU+w73/q9NxR7Pjvxz9nBdIw02mJn9tuZN29mhH2IjaFykbg22fdmoeTeCZk9FA0RkK12IkRXkKX1hn3Uce7mh1NTJEPDBAFr2bSFTeBklJBd6TudFN3V6MF7M5HtvmbgnJB0CI3V+G7HuZvv2xSJDBNoQrVteMfPCoBFeV5Swfu4vhOsGSEhmGX1GNIj+t7aVyfHZBhvU7gNm/bAe0LIv7uXiQhiEc3uRp926XgLOpFDtwHNkK1K90rbtO8INVy2En16RMfXJvsvyCjBJnAtoFkOF8G2KoOz/qDArVC/EqM6+aB+uW9ARgnJRlQiRAD7oe9otZo79fRA9crTAMsPCvUB6yirhLU4ANxIbAwVIWaTp57Tjvjx+l1OlfJzimTqSlR/BF5CDnjeG9D8YZgYQMI4Zs882pv5eMmlesx8BIFoBARnSPeDgHbmgopg9Sx5qljSY41q9CFghQ4lLaujW8EOBdiSBEDUFDBRcAnSWA1foPJrauZEZAEA2+wW/xrYFAEzV1Aaa+GTzvO/z95ne+jA1mdVOGpTZxPqtx2AvDjfOAwY7NppJMjwjGdl3lM6EQ4Ltgfwv5P/gYclrQrfXqW7eYhY0zHaQe6kEYHEokTYT4R/z+STOup3BCRNtZg4pJBIW3UOSXs0yephMSv6a2ZI2whllGBjqJy/frV+ue/1YlnfjkavRRMDxWzzp0ViMwtI3rksNOL1EN1blZHflszQfaVULhLzEbbw2eynfD74RF9XtQo9lZLnj7na9C/I0JMYjzxW5k49aU43erpBziwsw+YI3AVobqPT2NSJvNNPg31927Ey7+XMwh3Ali/1Vyq9A8+eHvRGOZHFRX46/vLCttlplo9A2Klo8tG0LMMzHvAwv/XtPdO/qDxOWb8vBAclpatWe8GMb5nGMUTIs4xtwO4HGoiEdcOpvtH4sv9Gjt+xIgUwE076aogxmC/Wo8PEi2A20VxPdpB8xVCJ5DuIBA9pl3ttc7HbQwJktYiZOASHSmznkpgh1W/8Nbea/JV26sONWoyNWjTM2t81EQEk7VSX1eKfjUL42ay5nuwiyjhSGbm1FLFXgrc5VcBQEUnaKYaqQgg2p2avVkZuLTGO7JZOgH8ADViqmuYDgUkAAAAASUVORK5CYII=', 40: 'iVBORw0KGgoAAAANSUhEUgAAACMAAAAjCAYAAAAe2bNZAAAEJElEQVR4nO2XPWwcRRTHf29m9u78gfgQEUJKYiOogAJhEGVIkS5GuDEFFJFApAgSBelS3J0UKFAgNDShQyCkQBIFJESB5LiiIUgUiYQI4mJAinCckNjx3e3OzKNYX+yLv24vHFX+0jazM29+783ue2+EgtIqRurE5pndbyQj9kjMdLcqZqslLpHrMfL5z3MPvfPcwfNZx8adE6UQyEmsTBNa34xNlYft6ZgpmVeVbeyIQDJqyJbjmWSu8Qpv4qkhdwJt5dF6XUBXzB9GIE3VbwcCEBVt34w+GbFT2a7x05yYcNRQrXbvXwim44mIPkymiOltvYCI4No3QpaMmP3ZzoVTnJhw1LuBikXmtnWJxQ64s4ykvRiyZNROZjsXTvHjSoQ0t9YfjGofKCtASNK+EXxyn5lMr1z9ivMTjhqiIG7dPlUMT23st0wT+oXosmNw7ZshLT/oXmpfWXi7UueYzuC6YFQxIut/ucFILK0YUaaAY5wjdsGIEJtndz9WKcu49/mYByqJSrNFe+inuR82yg99oQAoBqEMQA11ANUqplZDW1+PvZ8MmUOIDDmX/8VOgZJgs3idF554FC610X4+3+3ldGaPk72z/sjz4wcrO+zh9FpQjwYUQVAgliNGYHEQAF0wvDgbAaLqa7Q0qKIiuI7vmkfUKNhBw5h8PwAZJqoVGcwR9KLVDzg/ElQ1lEatTRfDp0R5j5KzRB9iGjxTjXTt3MHBrErFgCLzQy83fhnEpkVgcokmeQJ80nHhoofV2vT/wygqdaLO7IiDhuiov9o0IN2D2Uz3YNZKWM1ZfcHE/7BQrr1ZFILptIfWyDKWgPafiVVRjAQRvbUyJMUicy4vljHyBcPGkhfQoEos9EAQwVIRK8hnue09ZvOkt5H2ErSKYbTxYXptfMyVed0aU6ZogFQIqs10IX5cmmx8ooqIzPpCMAJKHaVOhMah5nePH7eRXd4HfFBBEDDdrYaNnpWu0VlRAOfAKr+7ycuNjmHYqhxs55xiRH67BFy6OxurpWZTGAGjMzhoOJ3ZYMK5PejJecdoKn8stcyu0UrMYvq0HTYH/LIGDBaVrGT9UW7+eYMdCPNrzvMCemfzvzGMgBiWZS8eLvuNcWfXjbS+HXskeSB5q4SHRKCtNBfj8eFprm122d8MRgFEkJgqqjzbPDt2wBhjYoxbV22DIRIl8ky46r1vx2AMFmjqiO35rrUWxmiOY31TKZfMPsqyL3/VY/vrlbSpgFgRJEYSfOw5fTi+xABBlL8lEbSlUQTbzjSSarE+RhARLIo6K9oOcWl46f5/4C+oodS3Xn6bOkr8IGQayyVJVFEBI4Ir9KyE0BgMI8YgfCTTF5f0JFZ66JuNTOeJbGj/3PfhVnw1Gv3VmLtquNU45tPr8Whl/+V3tYphurdO8V8tIPSVhhstpAAAAABJRU5ErkJggg==', 48: 'iVBORw0KGgoAAAANSUhEUgAAACoAAAAqCAYAAADFw8lbAAAEZklEQVR4nO2Yz2tcVRTHP+e8O/MmP1pF2oWgTdosqsVAdwqKpYKC1BBBG924dOXahYgks1D/BHErCDJB0Sa4sGIbrIg7QWgRSpLGFilF+yuZyZt59x4Xk0ySTmeSeTMJBfuFx1s87nkfznv3nO+5QheySVSKhOTM8FtRzIch5Wkz3E6WqpNbiH2fLIf3B99Y+ttKRDKBb7VAMkOuBU5mh9/JFeQL8ZDUbMcBRSA3oKSVcCmthlN940sL7WAzgZohCNwsHdnf3+cv52M9kCTmVYg6ihNI40F1aTXMryyHlx99c2m+FaxmAWUaFbDBgfSZONYD1cRCp5AAorhkJaQup0cGBvWHyneHDssE3krNsbKBrr8IYhTrKobgVsvBu5yOuFjPVkr3h+0KFBOji/+8ASFESTmkzumI26c/NjJrG3zdgfZQIrjVSvAur0dcrGfLs8NDIgSbrDM+MKDQyGzNFXREzb60cycapa6p5pkhTKMcPNH6k56f2yVUECGXLAcfF/T52t2/nssXuWAloi2gNomKEAAPuwezrQzDiZmEEeACB09IA9QMESFc+/zx/gNPxGNmPLX+TMy2ZLca9LN94wvXEet6I7WUIJvjO9jI5Oq3w0ddgemooKONvXw/lH+qXwPX62V/b1TP6BRmp4/lk/nyV1G/jia3Qw3aZCsXpXsFuC61EpEIll5ZfiHul+PJ7ZCKkBMRJyIOEWm60l385C3k6rt7joAM4cTY1GhUwPVpUzur3kz3vKxt7Hqj0WUMLFLEB8p+Jfx27yLTaHnTmj1RK+9ozomEml2JX1t8qenhupurt9A9UXuTa6ab+21D0wi0Nrm7oW3/NRHCvddegN2rB6rXt9ND0F7rIWiv9RC01/qfgO6mcTZss9/NBnq6bka86rVaYqaKbbFdvZA3UWMRgBtztpMDrSaJEMxQkcU/k5mh2fxjbiz5N61ZD2Z8EIsf0dzqrfB7YXXgl7URyWcCBZiaWnNRZ/Td6p1QigejF1EBMuLaxt1Xwh8SeFsmLlbX5vpsGQUoFglTU4iML1yfnOTkB88ePqUWjmNooHkgbMsoG3bRRVyK7qYzbuJqZX3ghO1s3jYSwdaDFVmYAWa6ibdZm0Z3oEtQWIMFobTNocVOdWPOON1sJ7cFvd8RYNuXABwj4iI+KRx6Pd7vPq7eDR5B83mRas0W4lOLr3bK3x5UJLQ7rm4jD5CckZhYjrqKoArEgiWhkCFeC1BDQgDMBmuzQyc7D2sRiA8mo34lhDQ1jyCxoKJS7g603gUMQARJU0NFnnSx/JQlMAAeqhVDBDUIgGKWqck0QL0nIWytgMEgqVjmGUkEkLXuVx/GgxnVLLGU83MBQMx+rVWC14jIbGPHiaBZL7a0aEvpUwX5GcDOdVZxVIoEKxH1jS8thGAf5fpV8jnpqasSIN4X5Wt3/Lwn/cQM4Xxn06wCyATeJtHC2JVPa8v+vSB22Xp3CmLiuOMT+6a86l8ZGLt6jSlEip2B/gfYSeaVeeqB4QAAAABJRU5ErkJggg=='}, 'circle-info': {12: 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAABH0lEQVR4nF3QoW4UURyF8e/8752ZTZqtQpdWsq9CGmwTwjOAZYMt2L4BqmAJfQkEemspQWCogWU7d+beg+gmTdDHfOcnm5Bo49XR89zHq1pZAaTEZi7tYjj9fmkTAth9Pj5fHMaaO0MvACiGhSi/2/lw+u2NxqvHZ/0yfZy2bdKgaHf+1CDyoGcurt1BdGXbzsLiNcWu1eQhkvGt7B8pK1ozFNvN68BalWL3i+jG2/nG5ovgpE42UpqKBaziPgjV2TUfxqMU9JF5n5dJ2HW/E8ibvtsfaOzs+JVz+lq37WdKiq6TgU00845eSqGYtm0nt6Nx9Iv5b50UCnpJobcPPMtY07jnMTAZAsqfPc9/4C9r5QlAJK7r7Ivh6c0Hm/gHoDKahzd5sC4AAAAASUVORK5CYII=', 16: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAAB8UlEQVR4nH2SvU7UURTEZ875f+wuCzTGRgKE2vgWGoNhG4mJEnwDRQyPYG3iMxi3INgg8QV8ABM7G+MaQkXhouzH/d97x0JYxcJTneTMTHIyPwKA9uF8gDQ+Wl6rKt9JSfeUsQwAZhiAfB9/plftzW9fLrW8XEaHq9tVCy+9sGsKQmiUAaAqaayIFPNpmOB5p/f1tfbhBIDp4cqjatHf5JHQRCUAVs/Z79t5FoBcFnTrEGGYtureoE8dra40xCc652MjEaBXZA56CwBe8X4MEojsBU1JP0rhlgVgr2zbQmyUjbCLv5RK343ePDMDAICAx0a5bNvCNGOvgLSRg0TgQgKYkT6JH8DSU8JsCFgOEqgNE7mUokiCAlI9ZxydxaeC3ybwAll/jARTFEEuGXAlkTHk3Fos1h3pRhnCgYRsv0P1t9YoHXtBSRAAi0HZrhd3E/EQ3fm67HAWLkFeUJCOTeQ7q0gBGUBqdczTSdytV+ee8M7nk2aU94q2gUAWkK0iCRz+W0eqahZxkg9EfIRY0nTTK9tspopFSb+s4yoAYyGEnFpddxQEJCACk/OUqsrc2sR4mLY6vUHftA+ve4P+eJgfy3Ta6rqnScZ0mNL0LKc0zWh13WU6Dd/jdqc36M+Qm0F+sLxWdH0H0nrOWPkf5L8AsTseXEoFoXMAAAAASUVORK5CYII=', 20: 'iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAC2ElEQVR4nIVUv4vcRRx97zPz3e/e3l0EwSSiyW5aQQVF0wgaLIIXI7kr0lgp9lYW/gPWWgYkVVLkRA/MEcEmilUSBFE47JJdFHOkkbvdeN+dmc+z2B/uXQqnGobPe/PefObziOnSJgIvowBA+q67Ycb3veCsO04AgBl2GXBHruvVO/1vjmK4eLD/1ZmXlo7h82A4BwKegFwEAIiBsAqAgOK4XR6nj+v1P36bYTnbDLd659vL/DpUXG6G7lOhJCc3SggTGqBeMStJozTUxtLGg++1iUAAOLh1+oUQwz0TOmmsTCLOLLeWDQAwHs24AUm5all06HEp/lp7bbBjEgyFV2LFQyQSZJFohuVGMyw3LBLSRBHJmMbKsWUdFF6RYBx9273UWbKt5kBOwjDR762KlrL36wv9HgA0291BVdmpcZIT0zrB6zataXQpRsMHIAVKM+kELCXJonUPtnufwFUYeTxnaUYyLRRICf4hm5u9v2LEyZQhctJFADAC7ngoigBXq8hOSgLnFRP7VSRz1kMTcDwXYEYiwVs1UYBf6osPnm2/2z9ZJz1Xiv6sKgLA/NVJMBdBxDNGQji8mDMA4ZRun/m0udl7mev9v1WwZ4YniucOIDyKAQsdAUsWID2NE9VnEi5KoIinjoIlKAYCwiMDddcqE3hIMkgU3007Tr+PH94MBH7XE9rhVlGi7kaBVyG9B4HgYkvxazh3/9UJYgAAbx9s936u23yl+Wf6VQRCIsGrlGDNdvfHeiW80Qw9k4hmgLv2XPzSTPtwwMFVoz4y4zF3QI5cr1ocj8pPrQv9t/4bkWD3DOyksWeSMRgQlu2QkzJyFF8YEWpUsr8+GZFNhPbaYCePsC5iVK+EKMGzozT7JTV7JTd7JTf7JWVHkeD1SogihnlYNtprg5350M4SoNl6/sXQqb5YjJEyjZHwfzEyb+WRYOM02DQNNhp2zXBH1LXqfH/rKOZf7tyudm/qymsAAAAASUVORK5CYII=', 24: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAADfklEQVR4nIVVTWtdVRRda5/z7r1JeI79avMqWAeKisWBSCuOtNQaREzTUfsPBAVBJ50pOCg49A/4keIXaaMVRIgjRfADOogD+0zRH5CP93LvPWcvBzcJ76URN9zJPWevvfZee+9DTJiWEbiIDADN6uA5Gi/KdQbCcQmzIEYkNmhci9RHfGG4dtgPAHgAKAQSeeuzBx+bmYvvCjwXezQkISXBBRiBGAlEIrVyQjdynd8uF+7c2vcHAAMAXUEkkeuV+aWZfu/HUNn53Mrqsee6kVxdYBdQN1I99pxbWajsfJiJP42+nF8ikb+/gggA3KdefzG4UNxjn6RayNkTyTiRhYMQBJIdke6/UggWY0k0236hXBguaxmBElivzD8SCvsFUpETMOkIAUXFLncXml1NFK0LGCIgsnHpyfLF4R9GQiKvxopVTvBpJvBYEU3tN+uRLzS134wVO+b7ohCWE7xXsWKLqyTE5sZDz9L0g7IkTDDcAy1naM0OnigXbv9er554vCjwWz3WVPA9xZ2BbD2fNvd8OZakA8JhI5QFF/3N+uvjT8n9jbsv7YkIKJakiZdYr8yv9wo72TQSOdViiAEIBYFAIAkoDc1mPhJUgoqCbFtfN5DHchKmAAGFAGVgK+36q81uOtU26elmM73fK6drOlFb5iQIPB4BzPjhnASYkUrajnNY5fMbuwCgbx/egae3MKX/RAm6xpgxAWM7dIUE21ai8T60dru+Pvhcywhtnfrwu1numxHo8KQ7IRLStFAkmLMy5uxeCc9wERkUUdJ0tFoeIkFowwSssUeA0wwkKAQG3/Y/QXz384enegph23c1jJE8TEKA2CMErB3ZpwK8iLQ26Z/ypeEDhynVNwZ/9wLvb5Kcez4Hfdrk0wSA8cpgterb2XrLE4koQKGrz0jy180xhAWC2V04QbMPKMzmThhKSGXfYrPpq+XLw3Pd7H8zOBnIXydnXwCCAbGyTtYJNdKuI3vXAkfOPq7BqrPD9Xasy7EwC4EmKRGAO1CPPNdj+cE38uwHgEoh0GJhplqXqrPDdVyDGRe7PTj7yvDT8Va+yIhR2Q9RAgRkCEZ2K48EIZiALAFlP0TrYafZ8aWDtbeIfNfmr7869mgow3v/v/ndSV4fb6Z3+q/duTX5pEy1/eSBbg7OOHjRXWfcMQ9hFsDIAv4y41qGPi7+4436F1NnKWo6HmjZAAAAAElFTkSuQmCC', 28: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAEKElEQVR4nI1Wz29UVRT+vnPvmzczlhZ0hwmtJDSSCMQ/gUgEA0hSlURNVJZuXAqJ8UcCC9j6F7gztoEEWhYEjNGFaxNEmpKUtolEFyLQ6cx7b+49x8WbVztvWuNJXvKSe8733XPPud+5RM1sFo5nEQEgv7n/kDh7h2avmWE6Kp4HAEc8hmAJ5PcaOZeeXL5bj62M24Fn1/ZOJ+3G5wrO+AbbCIYYDFFLPyeA8wQ8EQrrCuxap1tcnJh5tFQnYR28d2PynE/5tW/KWL+jUEMc+JEDfwMMg08Il4wJYq7rsbBP0lOr32wlKQMMjkTMFqbOp2NyOXQVMVog6YcyNBhKpuHMzYJz9L4tyJ/qheaZlSsVpths+dO9PvVhOiaXi46GqNA6uBrMCegE1AHR5jGQPiq02NCQTsjlfH7qAxLRZuFoBmY3973kvdyFoRkjQEBqO0eaEnmufQBIU0ny3MChPAAD1DkARBaCHmqeXHsoJIwml3xL2jFAR8AB9Q1aCHYPCQ4jweF+tN98g2aA1jpGYoD6lrRhcomESbYweVAEb/U7aiSGjmWwfXUtsh8w2zyxutg8sbqofXznWiTMtO5Owvc7ak5sJluYPOhpfD9pSyPvaiTgRghIiT2LiedMNr//WwAQp2djzwykjPiX9dK07dJiI77nDXYMwQYZjhoBcQ7AuBzxPVsqm5PIuwbK9jEAWGLymCd5IO5AYAbzCVlkegc9/RkQAa0F4COX8IUYzOotWxHEYDBg2huwOyrA+q02mHOARttoPLf6Bo8iVGv5jcnod8mn8ZlGgCN1I8DBrd89WtTKiWCMMJewVXSmvrJb+AlFcg9je//M11e7O8XVTQg8cbJ5/UdILJo0UvkMLbmVaXGIR38MBnOotehQ9oD5svxPxMweOF9JzKipAv1CAdkiEUQTCcW2jSg5pMRcEgPvYAeCQZFhhkfo2Q+R8pd9CQGwqJn+4UqS7WgMniDtNrOFyYMkfyGQmG1R11J7YEQWgrzcfnN5bStC98b+fUmii6Zoqg4LIAkDrFDDq755avV+Nj91tTEu7+bPNFS3mSxFTRycoH/Ebu/dWO8ZdwUa2mJ50T8COmc2DG6K0JgQnz/Tq83TK/f/U+zMAOfK/g2KvysUA+AFewxAjNgUvUrsjMgS6it4fW1FMAdpnVpb1j4+9i0RAlqJGFkWOSqQOO7xgy9x3BO1XNsENygJ9S2R0MfHPL72EHOQ4YFzfep8OjE0cErxxb/DZss5byZkZrEaOL2neqG9deAMnKPNwjXPrFwpOvEcPdbTcedJ0IBogIIlKAmC5XEYEEkwHXeeHuvZ03iufWblSjXEgLo8VEN//sUDLkm+wP8d+sTVflFcbJ7+/cGOQ79OApTPFu/tbVU7ZoppHTxbRPCYxBLIOyqcS48v/1qPrewfxvpLd/x1ePcAAAAASUVORK5CYII=', 32: 'iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAFDUlEQVR4nKVWS29d1RX+1tr73HPu9Y0BKdPIl0od1AzSygiChBQHwQAJyzWllooKA1oeUn5AJCZMGCGY8hjwEhNkBHFIJAYthBYJ0oqKhJJ0yDWGWUDYyb33PPZeH4Pj69jxPQ4qSzrS0X6sb732Wp9ggpBQERgA8JW5JBy6fB9EHgBwxAw9EjcBgAg2FOhDcQ7kGb9+8G/y5H+q63XsFNkDtgIny4grf4R78C+9xyByXIHD4gWIRAxE3FLjFHBeACdgRRhwPka+eOqN/mvL7yCOdTUCjg9cPTnz26yjL7lMjqAkipxEba3UjtX3CBDjj9A0E0FLEHM7l5d4qrvQv3A96DYgz8LLMYTB6sxSqyNveadTxTAGQFQEOin0E1JhAC3tOB+DXS2GfGRqaW11rHsbcGxFfqq36NtykhESAqMKXINionZ1T0oAwIiYeHHwsJBzKVvovz/GkHFyiw8O3abq/w1DOwRSG7wiYU7rvWiwJu+NMO9FoBiZhTvS+9cvklCtw3nUS3Rv+kQ6IdD2AUOaiUZjYcYizUTJyeFVgYZA84l0GN2bPHvU1+sCK0f9R5NpnSsGMewTRksyQVnaJ6lwtiWcLSv7JMlkK3cTQV0xiCGd1rnyav9REZhwZbZVtodftDL5TZGTTSEiENOOunwQj7UX1j4GgNHqzLFs2n1UDC0Kmg1NM5E8t/9lo6nfad4Z3ONbMlvkxM+pRufk9u1/f+2/SUSgRU60Ep0N7eExL8CSegEqGhqs3HJRypFFgM8WZ3o9EKDwr1VuBKGT63WMCtNEXFXZkgdxBLGu8kYsAmkiikQAwqErxyECbEZsReaGjiISEBzxAGZiaAYkQZcIqsh1VnbChJf9SEIwTdTx6SST+Spn4/MYA9YYMuMhciAaII0eMvqO+nLDXk8X1t7euTNanQnakXkIGh7H2D1INADEtN/vYH1aNI4IqjxUnr71Q/rww2Yx/OZg+f0wVypqRQ09Z68oyCtOtxvxJOs0lETq5Taf4J+I7qsDralDsox4g1LZFgJ0dcA3FcCa8+Pm3+QkUJS0MlhFIMJLfdZAkGG/u2NM5wUQrikE5+D2BwSBxIumXZekXXVSxToVKgmmnXcq7gaQhBMI5DMlcNICATb2T6oDg/GH4oqdKAfxsZHDd3wGaoz/jT/GEwS/VweOp8gEOLWKMGLVZ8Opj8r28FJat7YJ5c3ou86XG+GlbOGb53bvffsdgOeKM72bkgP6dNyIAZBdhbijtV3KRlNnvSxfKovTMy8g1VeRWwTkOkBRKwg4nc9P/+rXlXGzm1bVxiagWdSWtG+B2LwVxN67AEBDql5LPC/Ll0ohofj4qBaDtXNpR+fyge0dvARaqaAsmFMwkmvLEKDdaklWFtzzko2I2ZS6chA/b3V7d2H+H/azB7AR9K7mG7vXiRBBve4ljgcwhSMW8Y50cWsAi8C4Apfev36xzPmwuLoijbvZlgokRrAK3PXFyWAx8aLiQcvxp3Rx/SJX4ERge0hU/v7M730mbzmn3V9KokKOP2eL/VN7SNT2hTFNfLd3OJvCy66t/y9N/Czm8lS6+PWXJJzItWjtslyWa/La/UP/wnuv9u8ur9oTMeJ8KxFJ2+rSlqjf0c68QtKWaNpWlyQiMeJ8HPJx92n/7nTx6y+3wthMhHeEZpumf/7KXHK4d/leM1lQ4k4jeiRuRu3qjyrom+Bfqjx9oX/w77ffgOr/BCsf51u24nczAAAAAElFTkSuQmCC', 40: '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', 48: 'iVBORw0KGgoAAAANSUhEUgAAACoAAAAqCAYAAADFw8lbAAAIF0lEQVR4nL2ZbYwdZRXH///zzJ2ZvVuWllCxWLpbNCFaSUwAhWKoVarQllI0rDEm8KnBxKjxq2IaEnz5iEZJJCQKMTHZJbxsa0uqsRQQa4QIJCUhgbJbqkCWt7bs3blz5zl/P8zdsn1he++24ST3w83MnOc35zlzznPOIXqUsTGEWw9AvAsOAO+PrbxgcEnjWrjWOXAFgREJywU0u4+0jJgWMAngOTPuSzw+zc2H3gMAbYeNrwFHRxF7WZ9nukECMQ5jV2H5+Kq1VLgd0A2JcRUSAi4oAjEKrvo5IxACwQAgEOgIHdehQO42+QO8ceqfAKAxBNwKJ6FFg0owsrZgOTF8jaW808iNzAkUQruUQDgEAiB5oj4JAiAQgmBZSiInVAgu/cVdd6cbp/YDtYXndqsvUI0hcBTxrd8uX7L00ubdwewHIaW1Z1yAIsBwMtiZpAavn80GjbGUR+k3707P3rnitrdm5tbsGVTbkfAuVO3HLlkTsuRPoWlfaB+JAuAkQj9wC0BHAJYNBVaz/nws4nfzrYdemlv7jKB7tyNZfxeqYw8Nr8+H+FAS7IJiJlZmTM4F4MniriofDEms/B1v41vplsl9EgJ5omVP9Kmu6VsTI+vSnLsoNMtS0c6RFT8SVohZyhCBVme2c2Nz6+EnT3YDOw65vf6yjz48/NlGykcoNDsfAyQAGBHKUtGAZiNPHi0eHbmMo4ja/iGfAXUIGl8DamJFM80wliRcVpaK/fqjBEmq6t/C4eZkYRc2adgyJBrXxIom1oCqI0qXeBw2OopYMP1ldl74fNHyql9LukNpg8yGQpINhSRtkN4nrBGhmPEqGwqXF0h/wVFEjNeMnPOFmYnVV6UZ9quSXDD2kAyOQwrKc7Jd6E0BfwYAAt/JMn6y3Zb6CWMCZIQzIVXxS+mmg89qDIFzQb3YMbwnGwwb2jPe15YL8KRByvVaomQdN75yGABaj3z6kiSL+8w4UlUS530PZ9QpxGzQQnsm7slvmvqGBDMSXj6++ouNzDaULe8/TgoecjJWupcbXzmsvci1F3nzlldf98rvDTkJfXTGOZ2QCGXLPUnt6+Wu1VeRcAMAr7TNMkJ9KjyBV3ZkzvHr/6BoR/rLXfP1wUNOeOXbAMD010vPJ7BRswLQfygiQXUEM91OQlyPgutRkFBiuE2l0G+q7UpQIdC4Ubs+M8TisdWb0xw7yrI/pz9JPM1p7cL/BuJ3AYAL309zu74s5OjDP+eLVEeSsoqbE5nWMzGgI8ciLNp1F2/Peswyux7E9fUFoGhJZouDBAAQzgYDO+EriUFXwFUfxvq0pwRlOQ0N1jDzPVyAmRa7Q3M6CBckXZkAGFHs8vch7lA+QJaF/4uz+KOANqwb4EWBuNqM33OX+tU9T6gI0DCSCLwwxv4cXoA3UrJT6vU0D9/ghoNHTnPbA8WOYWZLwh3ljFcA+j59kWB0QdCFCYCm95XoataQ0qoP9Co3HDyiPwznuKghfJAKy19yYDjB9FSnhJ4CcYcEcJE2dQcANhd3xhSsM+tKUlzZmrjky9wy9fQJl/dOgaOI7Z1sLA7vVElQV4uD/ViVBN2hELgkWNjT3jHy97TJqjPr+9PNU7/C9OcMeKn21bMUMyC6Wkbo7RCIRRzL2OlIRgykuW3CULhZwlcBAEvKs/vauyJBwQiCbxuASdbRs++3r50dKgtv45hXEI+dC8D5rAwAhNcM5LPdQ93ZbJMAnaqDcEAVFmGE7vP1gRN8zhT5hCoB6j+DzKW4tGk5zg+JgKUAgLc6rNfBAM4LiZGNfl2rXgDmHcGC702yJp9qF/6/tMGLy07v+d4FZSlZlnqTHT2cQhXpLwIARkYqYAoQn/ej8fcu3ZRmvLjdlqxH/RKUpmTZ1n+zpPE0AaDcOXxf47ywrX3UK/LMgVmCQgAAvhdLrc23Tr680P3F7pHLAvgMpGUxoqfkIqHKhixpH4v35Zun7qihZPd7W9vIHref8CS30P7AX8i3Tr6sZ1YOoB2E2YYw8KnjJe6B6Wlbs/Jo4NrJl4uJkReyJbY+tjyih8MPCfNCMLP7AeDDUmRieE+2pLdSRIJC/YrTnY5d1dxy8NBC97ceGhlOBvFvAhfG6swWPV6KHIt78pvrUiTBeLccDeEnVUdfM6v9b6HijgSrCsozfsKjP9HeOTwGoY1Tv26CyCR8uxG4vOjBRwXIAlB15FHhpwCA8W4GnqtE2xPD96RLw4+K970y681X5zp0XaxTVgVwvPPXi2+6o8qXWlK87/cMbJn88RwbuwsS4zDkK7KOpfsbA+HyouU9dUkEOKSFay3SeqlCXYh500KniC82lsWrcfhwOdc7rYt7QjgAccsbLXeMVh1/L00Zuh23hRkAI5ks+OsBUkJMU4aq8ncbsFu59vAsDkBzDd7TN8keXXldY6CxOwDN9sfdJGtVNzRvef2pj2ySAQBHETWG0Nx6+Mmq5ZsceidvWnDXKf3KcwbpqvKmBafe7sxo4+kgTwE9DrsdycAtU0/MHo3rqlLP5+cnSd0A620w0ItIiBKUL02SquP/qUpd1/zm5D5tR3K6rvMZW+NvPHjR4AXLB+4O5A/PdWu8KuUu/frd6dmfLao1flzxvAFAuWv4ajPeaeSmczJsgHZ6oZ+nN5/lsGHeYieOb3YPXxNkt0foxkbgKjQIxNOPb5LAOlkGAqVQCVNG7Y7Sg+m5HN/Ml1MGYjtXLRtkuNbh6+C8goYRl5ZDHKw1a8bIaTkmAT1npn0zwj+WLnIg9n+lI4MoPxOkjQAAAABJRU5ErkJggg=='}})
ICON_NAMES.update({"Stop and quit":"power-off","Keep running":"play","OK":"circle-check",
    "Cancel":"xmark","Copy":"copy","Stay open":"xmark","Continue":"circle-check",
    "Change account":"user","Include games":"plus","Use library":"circle-check"})
ICON_NAMES["Close to tray"]="arrows-down-to-line"
ICON_NAMES["Forget key"]="trash-can"
EXTRA_ICONS.update({'gauge-high': {12: 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAABWklEQVR4nD3Qz0qUYRTA4d857+v3fU01qUStakbXpUh0FZKtKiPoFqJNkAltmoTaRBdh1LJx2aJtQZCCQZswF+YibTAHv3/vOe16LuERd1QEqzZ6d0OUh0HlOkAyPqVkr/PFn+vuqACcvO8PivNhhSiUv5qXCF5cyh5xlKhH7SC/ubsq1Ub/djYd3lYHditmvkyQUzSepNC6HdtC1tXZ+sjuRDdfIQqO3W9KLhcXwnx9kP5Weyez+WT+jULxkT3WiY5eqfebFyp0i3NhHsDxp8VksRwi3+v9dm2iI1ejAyjg/Eag+ZM+Jk/vBPmcat8miDgg5bC3mU/FOcypRva1WNpZACiHvc28G+YIQnnYbkWDNUp7Y8mTBs76h5mLx2PQ4B0rLWmQoEGeC0A17D/LTusTBKpjOwTIz+g0DvXYBvmNnVX5Hz6cuRcyf2At1wA08oVWX8XFH+vu6D+Pg54dHMfSBwAAAABJRU5ErkJggg==', 16: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAACM0lEQVR4nF3SP2sUURQF8HPve/Nn15AoCRbKOotWivgF7CwUTFzByBaGYG0lSipLWzVg4SfQRLIKhk3M9xACNiK7iSJIEshu2Jk38969FmENeqpTnOrwIwDQDgy1EfKPFy7aCfNYVWcN0SUAENFvbGmrHITXtfs738dbGpfRp+ZifArLxvAMROEK6ROAOOUMAILqXlngab3Ve6sdGAIA180exGfsCgpB5RSckJqiaoxKpfpUvAsQ1CuoRigPw0LS6q/SaLOZWcYXTmjCDfW6tcjiSV5zw9CJLBkF3fCVrkHxMIopDZUMI9A1ZmApSnlKnaolZKp6TktFYrnN03a+KuVNOtd7xBY+eJWoZiYdsERFN+slNc6gAFIGSoErFEyoiCnkVdGIES8mZ+2yPwiwEcHl0mebcKN02itzf7Uc+A/CEAB5NGWiUOn6ZOvXHsf0rNwPG1b0SuW0Z2NuMAAQxiFmBUWWauLkN1ifF5vZvWjazqhoXhrh8ZK9k90ooWac2m1raF4UFETXh/vV5XSu/5UIN3Ekag21Y7bbUUJNX8oug2kDhuCc+sqrZyZA5MXp9o8D7cBQoPcQkA/whVMPQyDiLifAyyqXgY2JARUAIOI7AEBtBLK4BQYAlSgmrnIZxKSvTgBMmRUZCXyAZ0NWvH4GALY0K0G9NbBcZ+SHYaHe6q+ekOs2F+MUy8byjDoFJceXjXvwshdyeZLc3Xn3l9z/yKF6WwXnj3/GTxBt+aN/kf8BeX0zhpS64YcAAAAASUVORK5CYII=', 20: 'iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAADb0lEQVR4nG1UTYuWZRS+rnM/z/28X2NRQg7NzDuVtJioTWREgdkiyUhtLDe58gdMRf2FNhFErWrjKhEsZgJ1hBYN4SI/+lgELjTFd1QMsRbO+3U/932f0+JVMemsDodznXMuONdF3Ak7Csf9yAAQT3YXSR5QxTZT2wwAFN5yDmdU7XD5Rm/5QQzvL2x8+8RzzYfwuQNegwBIADwnm2oDCgAGZMVaHsb3q7ev/XEXy7tJf2V+Z6ON75yXTt1XAEhSMKU6fwwAhXefaTYxNVQd53O0QezbYnPxyg92FG5y0ercQnJyrnDSCiMdgNCqJVNhkK823urNAcD4WHe9mnKzUCD0cyorKRQ2zFlfaOxaP1+YQcIJflW1pRX7epu07UnSrTguz1RNmRkfnz8Cg1Udma03dM2A666SA7HWWHVcK/ftazNsZzw+v6eo+H2MlgFs1NSF9kbn79gZXHBOulIQECCNNY6HMtPZhJCS/qMZMINVDboQbK8o7CBIUwXKhjxcZP5etwYXCyfdWJuFYQ4gUko4MbXv8s3xKH9UNIVOICAI0gg7yPGx+Ru+5JY6mdLsmm/KHDIQajMShEGLBmU81Jdaof1b3Rxe8S2Zroe5Z+SsLygx2Q0B7RF6wlSX/PTmrTHYEZRQEGqw2rfIeqS/tPf0TtfN/rt+SzEdRvnwxVH7aVFdoicM9qjg/rg8opoJSDE1q7x4lGRZyqcAYJQPkcxg5DMA4Nw96IPUrvtSZkM0rZqUOtgJZvuk3N07HVeffLms7FQYmFWerKNeNfLxe9RIO8uCBgDeT4aUJSXVtu5b9o7f3fuZgJUOF2LQ9dKTIZp6L7MAwIKmsHNi4CGYkYCFaArCxBM54RJ39Ma21m3Y0QXPnZdvauIl8QQ46SVgMCMzD9EMEo53f6o67pXQ1wTCOQFA3E5WPN/c9eelyfdvfSox/QrDpqwAFLmakqIe5FP+zd6rBIDx6tyCc3JOwFasNRnoqoqMSXuW8OWEApbKQrohmBGWSy+F0gZ5qNsae9fP3xPtaHn+9aLD5aJkO/RVDWZVKY6NifptbAhRM0FWHZEcrR/7aV9z8ep9or0zLKzMPOta5RdOsAMEcm1IOvGbQuCcJ2CAGn5Mg/jBf2zk/4xtfLK7WJDvqeJFUzwGAOLwF4mzRvum3NlbeRDzL48UA0ekDKuUAAAAAElFTkSuQmCC', 24: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAAElElEQVR4nG2VzW9d1RXF19rn3HvfeziID6VVpca2okIrEBIizFCNMilNYycgFJqMsFTxMYA/ACZhBiMYtAO+BskoxVSFfBgok7Su6ABiCVWiKghFL3GboEgFBWO/e889Zy8GxlFUOKOto72X9tY+57eI646WEPgICgCkd2bvp/GIXHMSdkFqQHYk1mhcketE/Zvx3/6/DgB4TVAIJEp3ctedoQnPC9wfaxqSthIaAt13cU3kJCe0XLryTHNw7ZPtegAwANBRRBKlOz1zOAzjh6GyhdJL3YbnXlLq9WX3TVlKWV/22rovvSwMbCEM44ebb88cJlHOHkUEAG633r01+9v6Rvtj7hyxImBEt+mlGTLkrixU+y+eaU/tWmhG8VQ3UQ/C4FKIFmNDTL72w6OHxm9oCcFwCN6emvmFDXksJ3cXlFr9OU38r1XFAAHudisAkOEWAGoaVs3IQoiMuchzco9DHmvfnf05DsGNhES+GCsOrCLheKtZGD/czI/35qx/wQARL3dnZv8h6RUEMnV6IW34Isg2GJh7eDXgQBkvkRDT8u77aPp7yfJ6yNB3Olv/+NYH1s//96ZmavhRMEyXLNaNQRL65GvN/IVpAOhOz1ypKtuZstwAMJC9l1+ae1mMDQlAqVWJgXvT5f993Iya1SpiJvdbG2/bktgQAl8XwG559rF6KuxM2RMEuOCxIaP4aCQwpyTEwBhqAALqyu5AL3SdRIISFAOr/htfz8Ffa46CcjwJAE1tNQwoCaYkCJgzkT91AA5d6Vo9mFot9r2v965y3SvOcWRwx9LUvouX857pvdWI9+TW11Onxa7Vgw5dEQCBuwxSHQaEZ70/mB+fbBbGxz3hn1VjAYALKFW0Cr1I4PcAkMmn7YYAL1htFsbHB/Pjk170vg0ISDXbM7MbVeSouK7Q8XiGbg6Bf4Bj5A41A5pDV/uJlgYHLjzeLe++y8zPSYg0bHqPpyRdtYqvBnJnn7UZKf2H4O0G/igM8HYEUZLQF/jgBrOS/J0QymODA2uXJLBb1oE4ZXX7VclV5FQ95DGAKAkgAUJrJmCFNZGLcjeRp1alL1CMYJ98PRT9jr9au6RzeyoSEsqJtO7rMTJmh6dWpZvIc1FmTQhYMbNwLHeSEUbCAAQSihWpXpc4f+ELnUXEntUswYbzF8971uVYXdtiIGFGWO4kLzpu9f7zH+Ss96opMwl5m159kqy26at/2n0b9yLjOZCEt6d33xYqm+6TtE05CbmaMvNe744OXvyAEti9N3u7kR9TqksGSJgErwe00uuc05+oVX+emH5msFdC5L2plW/nhQiITC7d3fx6/JnhTdhg3/jTPNFirM1CoEnKJCy1Uqx4L4qtdiX/G8VW45agtgSVQ6DF2kydHh3sG3+KN2HGR7Y4OHpo/MZkvRxhxGazI8TvhvO29QIATcWfbH1XLyBcApodIVqFjbThh5uD46VtjP4g+dmE5wnsj5UZstBnwR0yA6tIIBK5dyd5ZvJ1fnbHobVPrreUa6Lf86i/zM4F8Ii75rxgBsAIxKYZLhi5UqgT9QPjlR/yqG8BaGPHsKID6WoAAAAASUVORK5CYII=', 28: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAFUUlEQVR4nHVVS2yeVxE9Z+79Hv+PHVeVQOJRYoKbKnK6qIQEuyIRFZM6NQqkCyq1ygYkFgg2NAJRJOjC3rCgC7aURRGOEpHYTUFQ6K4LVlVJm4dp7KggIUSRH7G/x71zWPy2cawy3+Yu7jkz35mZe4hDoUUEPo0MAO2rxx61oHOUvuSOR1x4AACC4T8kbol83TMvVk++9/Zh7F7ww8jXL3/i+Niw/JGDZ2PJIbKQOt1XSCwJBCJ12jbo8tZ299OJs/+4dTgJD5O3V4+et4o/j7WN9VuO7HAAqEta23kPAFVpRdPJd//GijFDbn0zd/pONbv2y4NJCAASAoncLE8+X43bfLflkqsjGSRYLEllvZNNXwcAEy+Z8UTqpBGHcgiMcWho1/1CPbe6sMdpWhwdtq9MPleN23y36akMZDUMVTm0CMjDgOwTFuuZtRv1zNoN7/GbMCABeTAQYMgO77Y8VRM23y5NPksiaxGBEti8+unPxGhvQyhhNPV+3d1+SPrnrOAPjIyedT27zgGAGS+GgtN9I5Hqi2hl1wsCFCMEoknJH62fvHvHSIiyF+PAhrlXjiUtZ323furOUnVm7ce5x18sAGachvAWhLeKwOmc4RDnPObp5LobC4oAcoLHgQ0pe5GErFk+esIMX+u3XDQECDDj4wCwvTx5NAR8KieoT8rBWIAMKOBK/qf6qTtLg5n3V3LCv0MkQTiJ2G+5zHS2WT56wig+UwysdMElWrfticYX2uXJN014M0Y+lHqBQMjC7keT+JIE27k6+UQ15GPtjidIEuAueDEIFWXfMEGnkAUJrEpaOW6xiERZ8QtVwY+3rUTujrOgqqa12/n6ys7wdyTcqG/TiCIyVkdCrAqaBCILoE4ZyYdTJ5Ulrev8ZreZF7rOb6YMtUl5n3zEL5SkpF+cfPqdrr3y0DSNp5GElHWj28wLXe83y5KWOknCcRMwAYA5q3HPs9Xs2gUv8qxcrREmQSNy5CJS/Wb+Z1v6rwFAZt8qxq3oe93znM5Us2sXPObZnNUAIIgJu2//q9317sv9qklQgkdjCB+LUcDLD8y8/8HGtamPGvlM3pGDsA/DAoARWAegEFhbCsvt8tEFMi/FyDo7IIeqAc2lFf9X+llpxUsSWHr+ZjFmD6bOc4wcHMSGwHqkKNajpNuxss83jbwu7RHU/D4aoW0FEl4OGPpObxSMc5xZ2dirrF3WYxBBkl0rVAewTSeva5o3umU0+wMCQUJtL283cmp7OTmSxzOyXN/j6ZUNXZuq9GfEkXR5PnWeAQQSOIQVAgHojyb5K92Od0YYASMZiVFzC6P1jW+VPVYlGL6y0uGLyBJYlMXt1GgrBlKCDmKNsH4ntyJesXp27V05LhVjRgnpYHN7lxe1jXUFJkk4Xpsq8dpUSUL37uVjRW1jyeX3jbIjFWNGd16qZ9fePfzY1TkDBGxvNMvaQur8jQJxjqdHPdC1qSOd8tWi4uNd45lA2L3vIQAimoJ+Ek/cXeW+0SxNPluO28vdPU/SSK7dilQNjX3rf5P8t4CBxFeLip9ttyXavqc4DV5+xOLOpj83PLP6Ky2OOvE/w7ky+Xw1YfNp25GzEshAjPagKmmod5VohLaTkzCNFnzfcHbW/cLwoOHs6p21iFDPrS506/k8IzarIyEaQQEZBLpeud3Iqd3IqeuVwZGERrA6EiIjNpv1fH44t7qwZ2L3efJBX26WPvlwKIoXsGf6SchJyD66FwwIkUAcmT6gy7nvf1Kf+fvt/2v6h5MAQPv7YyfNdQ7SKQnH3fEgAJjhAzPcFPi6Gy9WX37vr4exe/Ff8jpG1ewHjx8AAAAASUVORK5CYII=', 32: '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', 40: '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', 48: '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'}, 'rotate-right': {12: 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAABO0lEQVR4nF2QvS4EURhAz3fvzOz6CcnqECyL0iMgEQUrQuIJdEIjGh2NWkTnDbYikyxbodGIQqGS+EsUQqIzu7N37qcQgtOe5uQIv6jHg8NB5Cetog1jzvLTd7cAb9VSh6hiAHW14q4xrLhU3wUwOenSJjt4bfXKqBHBN+L+PUJZ847F6LmrJ7x86HapL6voZtBp1xFtMcnRUCmXM6vZR1YOZ+5jRtpVtnEoY2GbtRhQiAIrbipN5TU/91jVCpbXc1VFGlWuafplEu+N6G3AP7Zu0K0lyM8+Hv8RyVFvSWtFrR/2zQKoIt9Ol7B6Oh5UKlgBaMT9e6bVruJ0PngonDBypa4+MCOR7PskW4jKT1c/e9JacTcwrGSpvgOYSAqZ14NIkg0uXhL5nVGPB4eD0E8AuKY5y899DQf4BJUri1XQ/QEcAAAAAElFTkSuQmCC', 16: 'iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAACE0lEQVR4nG2SP2hTURTGv3PffTcvSVGhNClJ01dEhxYHQcE/S3elUIRmVnCzTgouQtJNsIMIDgbBySUtKhKKWybFxT8gOohQ8qepGNShSd57N+/d4xAT0tazncP5OIfv+xH+FTMEEQwA8NaJmG901rHBiFSLLn0PAIDLsCiPCABoXNQtz2TVUXkbBivSoiwAhBHvQGBDe9H95HKj5W/NFUyfv9FQ1HvuXrAn6KWclCm9GzYAfjf4hc6rnJ3TTV0jUNVOy6vBj/4zYgbh9ex03xKfbFuk/L1w1clMlejs+z4AcHVR6l7tmm1TiQiAoDDwzBNJBA4qdEel7ZRfD1bjy/VHzHXiKiTaCwKAYUbGEKIo4L5KkGNgYsRV19Ed1EAI1OWaiw2I4hdwsQgQwQQV97SKi4/aY2ZGFEsIy+9F6wJdzqiYSBnGWxCAKdDaGszQYdWrffY70XFlYR4SpwJt5n+zLsphHIT/18D++vbBuUCSWkFgfhLhIhhAG8wFiLF8iR+fsUd9AYKHd7yK+4A/nGTv1eyN0XIZFpdhDQW9zTl3+6nrjD45FEeHbzpevET5r3pAy4LyE93rzjHrof4T3ost1e9ydVHuA0BN0AtrUqb1btiEGQBAFp2zp2Uu+hW1tR9eiS813gCgQ8g5R+QtA6xIQTMAEBpugrGp98L1ZL65wwwiAo/MPAg5LJ0BgH2Qj+38BdkoC4o+w3IjAAAAAElFTkSuQmCC', 20: 'iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAACzElEQVR4nI2Uy2ucZRTGf+f9vpnJJIZgsxBzm6lxpaR/QTF0FzEUFDoguBMvC1EkFmwXTmfVegHBjQb6F0SIkCmpuokpFd2IULDSRSV2qiC1CeYyznd7HxffTE2miXg2L5zLy3POc54DfaYlgn7fYTkSJmE9X3ggoY6zGll75Ymp4oDO+Ewn8UwC4Gg5s+vx327Jnr/d6tW0V6uzZcIfDUBgCDPDx1erZ52zc8Gwe5SCQdatCIBEZDt+y8e6VPh99ON4/P7F4mPhQueP9M0c0RLOjKyzUlksDAWvIpFspXckVjC74YU5NGPG6cJIOBU4/3409udLhcDNsOu9ZRo2LRFYjazTrCyURsKP6HjSlMXQJedt7u7mgda/nDiWErxnzr0RiCBKlJQGXSFq+3dDq5HtNSfGzayBRBTr8sD8xusAWuvNcBbu3XM2d3MzWqlsh2UsinwE5hAeoRAgMPdi8VgwFG9md0vtwbdVx/E0ZqdIc5bWA6sRR83KB8XHC2e5n1EquZI8UDbYoxwCGPYMBZOXlq12c1drs6GdWk8fJt4ytrOf41jCcGbIbWeZnH0LQOdK9Qd9/6SiK1MvS9i/LR2xR+T7s3+P3H8V9Fu9nucbCMAsfyWsG9BvBMjLTuTB2UM/ajTwPcQSrofMDLkcqq6RyJzZC1p76hG+WfeHSUXCuJCTYIbvIeuihL3mxHho4a3isBtKdvzl4vzGK7Cf/m5yl8Xkq8qzaaJb5fk7vyhXhB6ItNOsLOjatPT1cSVXjy/+tTw2+hCi5bHRZLX6qb6bVtSs/rRfuPn0u9sdNSufFUfC15CId30LT9OLGwDOMYNxujjkJgmMeDv9pPTcr29JuG6bfaJdrb5jgZ0PjxBtuuO3skQXB+Y3PqzXcRcayEB2AHodZw18+4vpyeKgP4N0MuuekcDRwux6LPf54Nzt1oPZHGX/97D1+/4B/VVdFq2gQRYAAAAASUVORK5CYII=', 24: 'iVBORw0KGgoAAAANSUhEUgAAABUAAAAVCAYAAACpF6WWAAADbklEQVR4nJ2VT2xUVRjFf+e77810gKJhK9gWNRgNmkg3/oWFiS6whhhG3YiJJCYuXECCO8ey1DTuTExw4Y4MGrUFDQmJEBLdQIh/ILBAISwNROm0M/Pm3fu5aKcMdcrC7+bl5d37vfNOzj33PBhS3iS4o2FrKz2OvEkYfO7fs2GAqhMBihNbJy33nV76o+6+UdJtmS4H2Wnp6nkg+o9k7CJK+F9Hto1KV+Y1DHBxbsvzlUp2OCXfmddMBIEAB6LTa7ubcToVNCqv/HkWoHti/NOsZm/GBZ/SasBibuKgVfk4mAwDL5xe6TdxbzkarebaREXgEKPTK/x9wx+obAwfkKBo+X4NAnZmxw5U7wszvVZyC1JKNGUc6XT5dYM68y0fGR2p8oSntD8LVo/RyfIlXt2Ol9URhaLr+7TCcHbs6VC1n1LyiFSk0t+u7r7WXGujet+P7SHoaOph7hhAtSYrur7PuIgLiNInloEkiz3equ6+1vRz5H0nuCNvYH6OHCAlTZopoOUB4Esj0zSpNfvgU3mmZ5HoFfHr2tT1r35vPlbR5KVitY0keu258ZnK/eFA8XeMfZaAYximPAPIZC+GmkhdJzM+8wYGl+IwewKYeIbSCaYQbGlSEGLpMbluZMtN2wii1023qlR/0zTpXuZfWLSXK+t5JKXoyTPh8rziKjupVZu6djlblmIUA+TztBcX1gKTlphuqv/xD3Burb4MQGieBLhG50fWrQfaa70Ay0fyGHZsYG4vwEVc06QMIDlXiE5e1abQ6273Bmc4hoBhuvYZR29gfAQSaXDdAEpPp8q2Y7lIifc0TWLrDhsGuMK2SdA0SRqivzcwB3WOj531UxNenpxI3eMTewH881U+XU6mfjq1v9v88Pw3m7cDOHeAjceRwFPiUIrgyZNlfFmeGH9d79JTfSmBVq46UXVid27sjaySXaityy8sfjv+gsD7H8tUJ3qToKnrP3dmxw4un/0RCzpa/DDxmkr/IpP/QipuL1hlYwh6MqB3gtibkhNqhhXlhrs0v0ujOrEzN3EwG0gpCqco/RZ4C9eGSj+lEsTkqWynQyOvXp/xBqbppQ0bmqfF7JbnrJodTsl3rZWnGGfKxfLDdXtunB0E/A/oIDBAcfKhHXjapXQn+d10OZed1ktXz6/uv2f9n3/UYP0LhpHZ8Qoa6skAAAAASUVORK5CYII=', 28: 'iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAEMElEQVR4nKVWTWhcVRg9576f+Ukb00Kp1jYZ0qKgFQupi6JQghBLTVsFGVDswp0tdiG4VGPAv4VLpRtB20XRQVRicaGRNAjaRQoGo4iaNmkWsQSNtpPMvDf33uNiZtJJOmkrnuW73/3O99373XMesA4kUGMI11tfiRtDKIGrvpUQqIRAANsmUAkBCQfATpXui+/vrOxJvd8ti7sAgCHmaczUr1dzP7D/5xQASiUExSKcBDb2AsBq5pXkRTh91tNVy/KEIZ414D2MeT1agFLBSb/R4PS1Zb276cnZv5t7k7OFNwV0Z0x4fHVrYwjZD1sZKQzEGZ40Gfb6ikACjFoJBNUACTA5wiW6KIvno8cvfZ18UXgv7gqOwwu2rAGurTwZKRwNczwFB1orxDmDWtVd9h7fk5yuN6CdhtgXZYPuWtUjiokk8SmBc3E2GEgq3mYi0nodZGvyykj3o3EuGLWpbBwxtB7z9Hg5KJdLLC6UVx/llg2uM18UzBvy2ioPxjmDZNl7AMzEpHV6jM0JWBzt7exI/FQQcRsJ4x0mQ5pDPDA91ywCW/bXO14YF4v1i1w6s2NbvDmYhLDZWXgSoQQ1CQzO7Q9IKF+xJ+KNZrt3knO6kib2IA9Mz2miLxJAFuHYP27ZP25RhJdgACC8I3iJhl3eAeSNY00BxJe74sTZX8IQPUHGsHrNPZc7MvuhJhBxL2o3TJpg8BpQ3Vt4J7vRvJiWfSrJtIZkYmNszQ+GBLTk3IPZiAUCSJfcXLYTH2kIBn2wbZKThJ8/vbVjE3EMERFvMPGqgScBJygJyiEAhHQPmDgEBNDyW/bPVBuPzd/QMqE6yZWlytnuQ6iYh5OqFwBSokgfZWhsVZe+uzBzPqyfE7c2K5D8JQGsX+j42vwrJACQG7w8CmC0bVADt9Sam2HVZK3BOYyjvx82BABRVyDUJQCml4C0MK5bEdRHtX2XTRgAsAp+9KmgmkDqEY31ZPFT/axvqxOAGoJpt2YEMB8Ek7WaZrykOB/sqP6DpzkMjwu3IddDMATEYfh2BRmM7Q948PfEUO8HecNa1bsww7eWStvv5l7UNNEXtdvY9AsOw48NIax8s2tn8/Jb0V4qACOPyatLOrL5qZlZYH2pWP6k0BPlccbkzUO27N7ODM6+KsE0R7yt2LlUNqqL3R/e4ZW4dvVjPvHntdbKFj6/d+OmOC3K4PXQ4E4ERFrxFzODMzsbj1ErBK0kyyOFo3GWp+gbcp03qFX8nKTzXpw2AGjUC3FflDM70opHEBAI4V1Fz8SHZ0oowTQ7bGs45U8LA9kOngxaDScEYBrhXpBtGE6ecFVdrCU6ljs885WGYDh8XQHWtczFD3q6OrbxBQpHg/9omasueS1BKwkAaKIvwuJfe1zqd1vfMH2D+Tg2Uz8t5iZ3F+um3y75TfF/flta8S9VPEoaPPiPkgAAAABJRU5ErkJggg==', 32: 'iVBORw0KGgoAAAANSUhEUgAAABwAAAAcCAYAAAByDd+UAAAFcUlEQVR4nJ1WTWxcVxX+zrn3vTeexE6cktKorsdUhUpIFKjEBiocqxJFpoQG5JQlokBV/haIDaqqiVVRCYkdPxKLhCXpWKhV4gRahCZGVSUkVISQoiJZbaa09MdO7NhkZt57956PxXicwRknab/d1T3nfufc8wvcBCSEzWnPOvQGMsrmtCchQ++b8GRP39+QrAEngggsBQDg4uR4kfmJ2LEDAOCcXk4Z3hR5Yw1Ysm2dY4iDBosg9M/DLSIExyEyD7vcuHvf2JgdM2IOhvtV5DaX9uRiARi4qiqvmPH3CfwpmV3e2P6N46AIWL5QO2qU17IvXvzHdYRbFhEAwrmPPAaHp1wmNQSg7BqMCOhdAxCowieZAh6IOS8i2tN+tnWy/15+dupX6W3uu/lqWA3AJ2QY2Vu/OVS9fTI74av6dXaIorDcOcl8dSuMcYvQ9dRD2xAj8zTVTKqCcjM2ulfz72fVSj0dc98rrsRAoUgSPyWDZDgOwUMTWbHmz6Vj7nC+HgpAkmxUpWzHd0E5S9rLZvpvAFC1uwT6OQhmkz364XzTCMCyqrq8be9kidxRBJoK1MiCKQYIt4LdPVN7Ntvvj3XXQp6mmhkZoPJTn3d/KUfeXh0W843TH/vQSJL/gKJPwuAsMqSJ+KIkRSAqgJEllT3CPllnsfaNypj7bX4lFi6RRETWWdrXkodbTQBgHR6HAaxsBfEgBCtgPyuLxanPayIvWGBqBAS95Bkk7NWOwFbP3TOmMTwTOzRVUVWUeZdHq0daS2x8PMXchVIEAfM7kgyQvsEEvgJBMki2E4rz004A7onh0XRMD4XcymSP+qLNn1WPXFxiA6kcu1D0M/c61CGYg+WLU79O97sfxYKyCxkBwONwr2BV8CgC6Zyk5dX4XiVNfs46FHMohxIBYHPay8xSKD4z9Xh6wD2RX4pdACkAG5TrHSSVGNWLwNaeq+2n4f6yQ0n2KPJNW5QjyxvknBNZsCFcPawssWc6N6xjyCpSua6VEEAqKDbjcre0tz0AVDOddOB4iAgAvDi+REJwfmFoJ+qjnyzZw63f5c/XXk1H3XjoRIbIa3pOWFEnJXBh31f/c8kDQAwcT6uC2DUiEhblLRGQjV3iNgTZI62/30yGgNyweb8fkFAsDO/NAIA5mAjoAcBR1mJBkCJwAnV2Z+9Lb/DADohg91gPQAGgbfZGCFhT6Y0rUh4QAXF47pa/9FahJHT8aGtdFK8kI8KybRTgy5f/dPc+HF/gbkN1N7AOJeF201Ocn+4VqcgpeBGLLNK9enCkHX8s8zAsILllMkJlHiaCuFujkK3WBrx0795yPX9VE7kjBprzYNnmF0aOts4PtLahj2zF28kMwtUzE3dWDySfxhX3F5ld3hicrwCgIiAaUHngX5sx8kk3IkqjkfB+RJ/rnJ58sN/aWIdnE54NODbg2IRv1uFFQJlB6JyefDBLk78BeiaP4c8rz987um1Q38NtK/vj6XTt2Wz82niKQBTgGW/uFzK7vDLUw3P3HAyIP4TyJwpxZWFFttelRQf3ZV967Z8ktJ/Fwwfwuj+bjrqZfD0UIuLTvapl294D+YdIedkTrSAUpdwlis9CMJtU9fbiv2ZGhsq4T4sr8Y8t8Y989K/LpcxfK5mhKwYbEyPlqD+ZfJAVY0RQtu3UJe1869BD717dGcObLFG1b8LpUy6TKQSgzA1mDP17EqIq20tU6LJlhqez2ddP7HxrO2l2EoqAJIR1qJ9tnVyP7pOxw2+XJV+EYNU59WlFk7SiiXPqIVgtS74Yu/Ydb+6+bPb1E1u1eB3ZUA//z9udS22zth+FmyjL3iKcJHoZaXxTZlrru+m8b2yv+vzgq/4g/gfR6P0uAAky/AAAAABJRU5ErkJggg==', 40: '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', 48: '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'}})
ICON_NAMES.update({"Refresh Games":"rotate-right","Steam Login":"user","Re-scan":"rotate-right"})

def title_words(text):
    return " ".join(w[:1].upper()+w[1:] for w in text.split(" "))

def setup_icons(root):
    root.rounded = {}
    root.art = {n:tk.PhotoImage(master=root,data=b) for n,b in APP_IMAGES.items()}
    root.iconphoto(True,*root.art.values())
    root.symbols = {k:tk.PhotoImage(master=root,data=b) for k,b in BUTTON_IMAGES[min(BUTTON_IMAGES,key=lambda size:abs(size-px(15)))].items()}


    for name,images in EXTRA_ICONS.items():
        icon=tk.PhotoImage(master=root,data=images[min(images,key=lambda n:abs(n-px(16)))])
        root.symbols[name,False]=root.symbols[name,True]=icon


def rounded_image(root, width, height, radius, fill, border):
    """Antialiased, one-pixel outline. Cache by size and palette."""
    import math
    cache = root.rounded
    key = width,height,radius,fill,border
    if key in cache:
        return cache[key]
    def rgb(value):
        return bytes.fromhex(value[1:])
    def blend(a,b,amount):
        t = min(1,max(0,amount))
        return bytes(round(x+(y-x)*t) for x,y in zip(a,b))
    face,edge = rgb(fill),rgb(border)
    pixels = []
    for y in range((height+1)//2):
        dy=max(0,radius-y-.5)
        half=bytearray()
        for x in range(radius):
            dist=radius-math.hypot(radius-x-.5,dy)
            half.extend(blend(rgb(BLACK),blend(edge,face,dist-.5),dist+.5))
        mid=edge if y==0 else face
        pixels.append(bytes(half)+mid*(width-2*radius)+b"".join(half[i:i+3] for i in range(len(half)-3,-1,-3)))
    raw=f"P6\n{width} {height}\n255\n".encode()+b"".join(pixels+pixels[:height//2][::-1])
    img=tk.PhotoImage(master=root,data=raw,format="PPM")
    if len(cache)>250:
        cache.clear()
    cache[key]=img
    return img


class RoundButton(tk.Canvas):
    def __init__(self,parent,text,command,primary):
        from tkinter import font
        self.caption=text
        self.command=command
        self.primary=primary
        self.disabled=self.hover=self.down=self.focused=False
        self.typeface=font.Font(root=parent,family=FONT,size=10,weight="bold")
        self.symbol=parent._root().symbols[ICON_NAMES[text],primary]
        self.light_symbol=parent._root().symbols[ICON_NAMES[text],False]
        self.is_tab=text in VIEWS
        self.h=max(px(36),self.typeface.metrics("linespace")+px(16))
        super().__init__(parent,bg=BLACK,bd=0,highlightthickness=0,height=self.h,takefocus=1)
        self.bind("<Enter>",lambda e:self.change(hover=True))
        self.bind("<Leave>",lambda e:self.change(hover=False))
        self.bind("<FocusIn>",lambda e:self.change(focused=True))
        self.bind("<FocusOut>",lambda e:self.change(focused=False,down=False))
        self.bind("<ButtonPress-1>",lambda e:self.change(down=True))
        self.bind("<ButtonRelease-1>",self.release)
        for key in ("<Return>","<space>"):
            self.bind(key,lambda e:self.invoke())
        self.draw()

    def change(self,**kw):
        self.__dict__.update(kw)
        if "hover" in kw and not self.disabled:
            self.animate()
        else: self.draw()

    def animate(self):
        if getattr(self,"motion",None): self.after_cancel(self.motion)
        self.motion=None
        step=getattr(self,"step",0)
        self.step=max(0,min(4,step+(1 if self.hover else -1)))
        self.draw()
        if self.step not in (0,4): self.motion=self.after(24,self.animate)

    def invoke(self):
        if not self.disabled:
            self.command()

    def release(self,e):
        fire=self.down and 0<=e.x<self.winfo_width() and 0<=e.y<self.h
        self.change(down=False)
        if fire:
            self.invoke()

    def configure(self,**kw):
        if "text" in kw:
            self.caption=kw["text"].strip()
        if "state" in kw:
            self.disabled=kw["state"]=="disabled"
        if "bg" in kw:
            self.primary=kw["bg"]==GOLD
        self.symbol=kw.get("image",self.symbol)
        self.draw()

    config=configure

    def draw(self):
        pad=px(10 if self.is_tab else 13)
        content=self.typeface.measure(title_words(self.caption))+px(23)+2*pad
        width=max(content,getattr(self,"minimum_width",0))
        pad+=(width-content)//2
        super().configure(width=width,cursor="arrow" if self.disabled else "hand2",takefocus=int(not self.disabled))
        fg=WHITE
        if self.disabled:
            bg,edge,fg="#161616","#272727","#A6A198"
        elif self.primary:
            bg="#C4922E" if self.down else "#FFD077" if self.hover else GOLD
            edge,fg=bg,BLACK
        else:
            bg="#382B14" if self.down else "#231E15" if self.hover else "#0C0C0C"
            edge=GOLD if self.hover else "#595650"
        if not self.disabled and not self.down:
            level=getattr(self,"step",0)
            if self.primary: bg=edge=[GOLD,"#FABD35","#FDC34B","#FFCA61","#FFD077"][level]
            else: edge=["#595650","#80683A","#AE8132","#D89B22",GOLD][level]
        if self.focused:
            edge=WHITE
        self.back=rounded_image(self._root(),width,self.h,self.h//2 if self.is_tab else px(12),bg,edge)
        self.delete("all")
        self.create_image(0,0,image=self.back,anchor="nw")
        y=self.h//2+int(self.down and not self.disabled)
        self.create_image(pad+px(7),y,image=self.light_symbol if self.disabled else self.symbol)
        self.create_text(pad+px(23),y,text=title_words(self.caption),anchor="w",fill=fg,font=self.typeface)


def button(parent, text, command, primary=False, side="left"):
    w=RoundButton(parent,text,command,primary)
    w.pack(side=side,padx=3)
    return w


class RunProgress(tk.Canvas):
    def __init__(self,parent,readout):
        super().__init__(parent,bg=BLACK,bd=0,highlightthickness=0,height=px(14))
        self.readout=readout
        self.timer=None
        self.scope="Game"
        self.value=self.target=0.0
        self.bind("<Configure>",lambda e:self.paint())
        self.bind("<Map>",lambda e:self.paint())

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer=None
        super().destroy()

    def update_target(self,value,reset=False):
        self.target=max(0,min(100,value))
        if reset:
            if self.timer is not None:
                self.after_cancel(self.timer)
                self.timer=None
            self.value=self.target
            self.paint()
            return
        if self.timer is None:
            self.last=time.monotonic()
            self.step()

    def step(self):
        import math
        self.timer=None
        now=time.monotonic()
        dt=now-self.last
        self.last=now
        self.value+=(self.target-self.value)*(1-math.exp(-dt/0.145))
        if abs(self.target-self.value)<0.001 or not self.winfo_ismapped():
            self.value=self.target
        else:
            self.timer=self.after(16,self.step)
        self.paint()

    def paint(self):
        w=max(12,self.winfo_width())
        self.delete("all")
        x,y=px(5),px(7)
        self.create_line(x,y,w-x,y,width=px(10),capstyle="round",fill="#202020")
        end=x+(w-2*x)*self.value/100
        if end>x:
            self.create_line(x,y,end,y,width=px(10),capstyle="round",fill=GOLD)
            if self.value<100:
                self.create_oval(end-px(3),px(4),end+px(3),px(10),fill="#FFF0C3",outline="")
        text="100%" if self.value>=100 else f"{int(self.value*10)/10:.1f}%"
        text=f"{self.scope:<5} {text:>6}"
        if self.readout.cget("text")!=text:
            self.readout.config(text=text)


def add_footer(parent):
    import webbrowser
    foot=bar(parent,pady=(14,0))
    label(foot,"Refresh your library to check playtime credited by Steam.",9,MUTED)
    def credit(title,url):
        link=label(foot,title,10,GOLD,True,"right")
        link.config(cursor="hand2",takefocus=1)
        if title=="GitHub":
            link.config(image=parent._root().symbols["github",False],compound="left",text="  GitHub")
        for event in ("<Button-1>","<Return>","<space>"):
            link.bind(event,lambda e:webbrowser.open(url))
        for event in ("<Enter>","<FocusIn>"):
            link.bind(event,lambda e:link.config(fg=WHITE))
        for event in ("<Leave>","<FocusOut>"):
            link.bind(event,lambda e:link.config(fg=GOLD))
    credit("GitHub","https://github.com/Legitti/Steam-Queue")
    label(foot,"  •  ",9,MUTED,side="right")
    credit("Legitti","https://legitti.com/")
    label(foot,"Created by ",9,MUTED,side="right")


def entry(parent, value="", width=18, **kw):
    w = tk.Entry(parent, bg=PANEL, fg=WHITE, insertbackground=GOLD, relief="flat",
                 selectbackground=GOLD, selectforeground=BLACK, width=width,
                 font=(FONT,11), highlightthickness=1,highlightbackground="#333333",
                 highlightcolor=GOLD, **kw)
    w.insert(0,str(value))
    w.pack(side="right",ipady=6,padx=4)
    return w


def tooltip(app):
    d = app.data
    title = "Steam Queue "+VERSION
    if app.card_scan or app.farming:
        name=d["games"][app.active][0][:35] if app.active else "Scanning badges"
        return f"Steam Queue {VERSION} • Cards\n{name}\n{sum(app.drops.values())} drops left across {len(app.drops)} games"
    if app.stopping:
        line = "Stopping…"
    elif app.active:
        name = " ".join(d["games"][app.active][0].split())
        if app.began is None:
            prefix = "Connecting"
        else:
            left = max(0,app.seconds-int(time.monotonic()-app.began))
            prefix = f"{duration(left)} left"
        line = (f"{len(app.jobs)} active • " if len(app.jobs)>1 else "") + prefix + " • " + name
    elif app.running:
        line = "Between batches"
    elif app.loading:
        line = "Fetching games…"
    else:
        line = "Idle" if d["pending"] else "Queue empty"
    counts = f"{len(d['pending'])} remaining • {len(d['done'])} completed"
    if app.running and not app.stopping:
        counts=f"Queue ETA {app.estimate} • "+counts
    if d["errors"]:
        counts += f" • {len(d['errors'])} failed"
    # Shell_NotifyIcon allows 127 UTF-16 code units plus a null.
    room = 254 - len((title+"\n\n"+counts).encode("utf-16-le"))
    raw = line.encode("utf-16-le","replace")
    if len(raw)>room:
        line = raw[:room-2].decode("utf-16-le","ignore")+"…"
    return f"{title}\n{line}\n{counts}"


class Tray:
    """A hidden Win32 message window serviced by Tk's existing event loop."""
    MESSAGE = 0x8001

    def __init__(self,app):
        import base64
        from ctypes import wintypes as w
        self.app = app
        self.actions = queue.SimpleQueue()
        self.visible = False
        self.closed = False
        self.last = ""
        self.check_at = 0
        self.u = u = ctypes.windll.user32
        P,I,U,S = ctypes.c_void_p,ctypes.c_int,ctypes.c_uint,ctypes.c_wchar_p
        class Notify(ctypes.Structure):
            _fields_ = [("size",U),("hwnd",P),("id",U),("flags",U),("msg",U),
                        ("icon",P),("tip",ctypes.c_wchar*128),("state",U),("mask",U),
                        ("info",ctypes.c_wchar*256),("timeout",U),("title",ctypes.c_wchar*64),
                        ("infoflags",U),("guid",ctypes.c_byte*16),("balloon",P)]
        def proto(fn,ret,*args):
            fn.restype,fn.argtypes=ret,args
            return fn
        self.notify = proto(ctypes.windll.shell32.Shell_NotifyIconW,I,U,ctypes.POINTER(Notify))
        proto(u.CreateWindowExW,P,U,S,S,U,I,I,I,I,P,P,P,P)
        proto(u.CreateIconFromResourceEx,P,P,U,I,U,I,I,U)
        proto(u.RegisterWindowMessageW,U,S)
        proto(u.CreatePopupMenu,P)
        proto(u.AppendMenuW,I,P,U,ctypes.c_size_t,S)
        proto(u.TrackPopupMenu,U,P,U,I,I,I,P,P)
        proto(u.PostMessageW,I,P,U,ctypes.c_size_t,ctypes.c_ssize_t)
        for func in (u.DestroyMenu,u.DestroyIcon,u.DestroyWindow,u.SetForegroundWindow):
            proto(func,I,P)
        self.point = w.POINT()
        proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t,P,U,ctypes.c_size_t,ctypes.c_ssize_t)
        proto(u.CallWindowProcW,ctypes.c_ssize_t,P,P,U,ctypes.c_size_t,ctypes.c_ssize_t)
        self.replace = proto(u.SetWindowLongPtrW if ctypes.sizeof(P)==8 else u.SetWindowLongW,P,P,I,P)
        self.restart = u.RegisterWindowMessageW("TaskbarCreated")
        self.callback = proc_type(self.handle)
        raw = base64.b64decode(APP_IMAGES[64])
        size = u.GetSystemMetrics(49) or 16
        self.n = Notify()
        n = self.n
        n.size,n.id,n.flags,n.msg = ctypes.sizeof(n),1,7,self.MESSAGE
        n.icon = u.CreateIconFromResourceEx(raw,len(raw),1,0x30000,size,size,0)
        if not n.icon:
            raise OSError("Tray icon unavailable")
        n.hwnd = u.CreateWindowExW(0,"STATIC","Steam Queue tray",0x80000000,0,0,0,0,None,None,None,None)
        self.old = self.replace(n.hwnd,-4,self.callback) if n.hwnd else None
        if not self.old:
            if n.hwnd:
                u.DestroyWindow(n.hwnd)
            u.DestroyIcon(n.icon)
            raise OSError("Tray window unavailable")
        self.tick()

    def handle(self,hwnd,msg,wp,lp):
        if msg==self.MESSAGE:
            if lp==0x202:
                self.actions.put("show")
            elif lp==0x205:
                self.actions.put("menu")
            return 0
        if msg==self.restart:
            self.visible=False
            self.check_at=0
            return 0
        return self.u.CallWindowProcW(self.old,hwnd,msg,wp,lp)

    def update(self,force=False):
        now=time.monotonic()
        text=tooltip(self.app)
        if not force and text==self.last and now<self.check_at:
            return self.visible
        self.last=text
        self.check_at=now+10
        self.n.tip=text
        data=ctypes.byref(self.n)
        self.visible=bool((self.visible and self.notify(1,data)) or self.notify(0,data) or self.notify(1,data))
        return self.visible

    def show(self):
        r=self.app.r
        r.deiconify()
        r.lift()
        r.focus_force()

    def menu(self):
        u=self.u
        menu=u.CreatePopupMenu()
        if not menu:
            return self.show()
        try:
            u.AppendMenuW(menu,0,1,"Open Steam Queue")
            u.AppendMenuW(menu,0x800,0,None)
            u.AppendMenuW(menu,0,2,"Exit Steam Queue")
            u.GetCursorPos(ctypes.byref(self.point))
            u.SetForegroundWindow(self.n.hwnd)
            choice=u.TrackPopupMenu(menu,0x102,self.point.x,self.point.y,0,self.n.hwnd,None)
            u.PostMessageW(self.n.hwnd,0,0,0)
        finally:
            u.DestroyMenu(menu)
        if choice in (1,2):
            self.show()
        if choice==2:
            self.app.close()

    def tick(self):
        if self.closed or self.app.exiting:
            return
        if not self.update() and self.app.r.state()=="withdrawn":
            self.show()
        if not self.actions.empty():
            if self.actions.get()=="menu":
                self.menu()
            else:
                self.show()
        if not self.closed:
            self.tick_id=self.app.r.after(200,self.tick)

    def dispose(self):
        if self.closed:
            return
        self.closed=True
        if getattr(self,"tick_id",None):
            self.app.r.after_cancel(self.tick_id)
        self.notify(2,ctypes.byref(self.n))
        self.replace(self.n.hwnd,-4,self.old)
        self.u.DestroyWindow(self.n.hwnd)
        self.u.DestroyIcon(self.n.icon)


class CardBridge:
    """Private stdio channel to the app's WebView2 window. Only badge results cross it."""
    def __init__(self,sid,group):
        if not re.fullmatch("[0-9]{17}",sid):
            raise OSError("Set a 17-digit Steam ID first.")
        folder=Path(__file__).resolve().parent/"SteamView"
        host=folder/"SteamView.exe"
        if os.name!="nt" or not host.is_file():
            raise OSError("In-app card scans require Windows x64 and the included SteamView folder.")
        self.inbox=queue.Queue()
        self.closed=False
        self.deadline=time.monotonic()+60
        self.proc=subprocess.Popen([str(host),sid],cwd=str(folder),stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,
            text=True,encoding="utf-8",errors="strict")
        group.attach(self.proc)
        threading.Thread(target=self.listen,daemon=True).start()

    def listen(self):
        try:
            for line in self.proc.stdout:
                if self.closed: return
                item=json.loads(line.lstrip("\ufeff"))
                if not isinstance(item,dict): break
                self.inbox.put(item)
        except (ValueError,OSError):
            pass
        finally:
            if not self.closed:
                self.inbox.put({"type":"error","message":"Steam window closed. Check WebView2 Runtime and retry."})

    def send(self,command):
        self.deadline=time.monotonic()+60
        self.proc.stdin.write(command+"\n")
        self.proc.stdin.flush()

    def close(self):
        self.closed=True
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


def duration(seconds):
    hours,rem=divmod(max(0,int(seconds)),3600)
    minutes,seconds=divmod(rem,60)
    if hours:
        return f"{hours}h {minutes:02}m {seconds:02}s"
    if minutes:
        return f"{minutes}m {seconds:02}s"
    return f"{seconds}s"


def protect_key(data,encrypt):
    """Use the current Windows user's DPAPI key, with no machine-wide fallback."""
    class Blob(ctypes.Structure):
        _fields_=[("size",ctypes.c_uint32),("ptr",ctypes.c_void_p)]
    buf=ctypes.create_string_buffer(data)
    source=Blob(len(data),ctypes.addressof(buf))
    out=Blob()
    crypt=ctypes.windll.crypt32
    fn=crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    if not fn(ctypes.byref(source),None,None,None,None,1,ctypes.byref(out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.ptr,out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.ptr))


def key_path(sid):
    if not re.fullmatch("[0-9]{17}",sid):
        raise ValueError("Invalid Steam ID")
    return HOME/("api-"+sid+".dat")


def save_key(sid,key):
    path=key_path(sid)
    if not key:
        path.unlink(missing_ok=True)
        return
    encrypted=protect_key(key.encode("ascii"),True)
    HOME.mkdir(exist_ok=True,parents=True)
    temp=path.with_suffix(".tmp")
    temp.write_bytes(encrypted)
    temp.replace(path)


def checkbox(parent,text,variable,command=None):
    icons=parent._root().symbols
    return tk.Checkbutton(parent,text="  "+text,variable=variable,command=command,
        indicatoron=False,compound="left",image=icons["unchecked",False],
        selectimage=icons["checked",False],bg=BLACK,fg=WHITE,activebackground=BLACK,
        activeforeground=GOLD,selectcolor=BLACK,disabledforeground="#898989",
        font=(FONT,10,"bold"),relief="flat",offrelief="flat",overrelief="flat",
        borderwidth=0,highlightthickness=1,highlightbackground=BLACK,highlightcolor=GOLD,
        padx=px(3),pady=px(3),cursor="hand2",takefocus=True)


def rounded_entry(parent,value,width,icon=None):
    from tkinter import font
    face="#141414"
    f=font.Font(root=parent,family=FONT,size=11)
    box=tk.Canvas(parent,bg=BLACK,bd=0,highlightthickness=0,takefocus=0,
                  width=f.measure("0")*width+px(22),height=max(px(37),f.metrics("linespace")+px(15)))
    box.pack(fill="x",expand=True)
    field=tk.Entry(box,font=f,bg=face,fg=WHITE,insertbackground=GOLD,relief="flat",
                   highlightthickness=0,bd=0,selectbackground=GOLD,selectforeground=BLACK)
    field.insert(0,str(value))
    pad=px(11)
    left=px(35) if icon else pad
    field.place(x=left,rely=.5,anchor="w",relwidth=1,width=-left-pad)
    def draw(event=None):
        w,h=box.winfo_width(),box.winfo_height()
        if min(w,h)<px(22): return
        edge=GOLD if field.focus_get()==field else "#55514B"
        box.back=rounded_image(box._root(),w,h,px(10),face,edge)
        box.delete("all")
        box.create_image(0,0,image=box.back,anchor="nw")
        if icon: box.create_image(px(18),h//2,image=box._root().symbols[icon,False])
    box.bind("<Configure>",draw)
    box.bind("<Button-1>",lambda e:field.focus_set())
    field.bind("<FocusIn>",draw)
    field.bind("<FocusOut>",draw)
    return field


class QueueScroll(tk.Canvas):
    def __init__(self,parent,tree):
        super().__init__(parent,width=px(18),height=1,highlightthickness=0,bd=0,bg=BLACK,takefocus=0)
        self.tree=tree
        self.first,self.last=0.,1.
        self.drag=None
        self.hover=False
        self.bind("<Configure>",self.paint)
        self.bind("<Enter>",lambda e:self.highlight(True))
        self.bind("<Leave>",lambda e:self.highlight(False))
        self.bind("<ButtonPress-1>",self.press)
        self.bind("<B1-Motion>",self.move)
        self.bind("<ButtonRelease-1>",self.release)
        self.bind("<MouseWheel>",lambda e:tree.event_generate("<MouseWheel>",delta=e.delta))
        for key,d in [("<Button-4>",-3),("<Button-5>",3)]:
            self.bind(key,lambda e,d=d:tree.yview_scroll(d,"units"))

    def set(self,first,last):
        self.first,self.last=float(first),float(last)
        self.paint()

    def highlight(self,hover):
        self.hover=hover
        self.paint()

    def paint(self,event=None):
        self.delete("all")
        self.travel=0
        self.span=1-(self.last-self.first)
        offset=px(3 if isinstance(self.tree,tk.Text) else 36)
        h=self.winfo_height()-offset-px(4)
        if self.span<=0 or h<px(16):
            self.configure(cursor="arrow")
            return
        x=self.winfo_width()//2
        length=min(h,max(px(32),round(h*(1-self.span))))
        self.travel=h-length
        self.origin=offset
        self.y=offset+round(self.travel*self.first/self.span)
        self.end=self.y+length
        active=self.hover or self.drag is not None
        for y1,y2,width,color in [(offset,offset+h,px(7),"#1C1C1C"),
                (self.y,self.end,px(10 if active else 7),"#FFCB61" if active else GOLD)]:
            self.create_line(x,y1+width/2,x,y2-width/2,fill=color,width=width,capstyle="round")
        self.configure(cursor="hand2")

    def press(self,e):
        if not self.travel: return
        if self.y<=e.y<=self.end:
            self.drag=e.y-self.y
            self.paint()
        else:
            self.tree.yview_scroll(-1 if e.y<self.y else 1,"pages")

    def move(self,e):
        if self.drag is None or not self.travel: return
        fraction=(e.y-self.origin-self.drag)/self.travel
        self.tree.yview_moveto(self.span*max(0,min(1,fraction)))

    def release(self,e):
        self.drag=None
        self.paint()


class Stats(tk.Canvas):
    def __init__(self,parent):
        super().__init__(parent,bg=BLACK,bd=0,highlightthickness=0,height=px(68))
        self.pack(fill="x",pady=(px(16),px(14)))
        self.cells=[]
        self.bind("<Configure>",lambda e:self.draw())

    def update_cells(self,cells):
        if self.cells!=cells:
            self.cells=cells
            self.draw()

    def draw(self):
        w,h=self.winfo_width(),self.winfo_height()
        if w<100 or not self.cells: return
        self.delete("all")
        self.bg=rounded_image(self._root(),w,h,px(14),"#101010","#48443C")
        self.create_image(0,0,image=self.bg,anchor="nw")
        starts=[0,.205,.365,.49,.60,.715,.84] if len(self.cells)==7 else [0,.24,.425,.55,.69,.83]
        for i,((icon,caption,value),start) in enumerate(zip(self.cells,starts)):
            x=int(start*w)
            if i:
                self.create_line(x,px(15),x,h-px(15),fill="#514C42")
            x+=px(13)
            self.create_image(x,px(21),anchor="w",image=self._root().symbols[icon,False])
            self.create_text(x+px(22),px(21),anchor="w",text=title_words(caption),fill=MUTED,font=(FONT,9,"bold"))
            item=self.create_text(x,px(46),anchor="w",text=value,fill=GOLD if i==len(self.cells)-1 else WHITE,font=(FONT,11,"bold"))
            if i==len(self.cells)-1: self.last=item

    def eta(self,text):
        if self.cells and self.cells[-1][-1]!=text:
            self.cells[-1]=(*self.cells[-1][:2],text)
            if hasattr(self,"last"): self.itemconfigure(self.last,text=text)


class WindowPositions:
    """Track only normal windows. The tray and minimized coordinates are temporary."""
    def __init__(self):
        self.path=HOME/"windows.json"
        self.positions={}
        try:
            data=json.loads(self.path.read_text(encoding="utf-8"))
            for key in ("main","settings"):
                xy=data.get(key) if isinstance(data,dict) else None
                if isinstance(xy,list) and len(xy)==2 and all(type(n)==int and abs(n)<100000 for n in xy):
                    self.positions[key]=xy
        except (ValueError,OSError):
            pass
        self.saved=self.positions.copy()

    def flush(self):
        if self.saved==self.positions: return
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.positions),encoding="utf-8")
            tmp.replace(self.path)
            self.saved=self.positions.copy()
        except OSError:
            pass

    def track(self,win,key,w,h,default=None):
        xy=self.positions.get(key,default)
        if xy is not None:
            x,y=xy
            left,top,right,bottom=0,0,win.winfo_screenwidth(),win.winfo_screenheight()
            if os.name=="nt":
                from ctypes import wintypes as wt
                class Monitor(ctypes.Structure):
                    _fields_=[("size",wt.DWORD),("screen",wt.RECT),("work",wt.RECT),("flags",wt.DWORD)]
                u=ctypes.windll.user32
                bounds=wt.RECT(x,y,x+w,y+h)
                u.MonitorFromRect.restype=ctypes.c_void_p
                monitor=u.MonitorFromRect(ctypes.byref(bounds),2)
                info=Monitor(ctypes.sizeof(Monitor))
                if monitor and u.GetMonitorInfoW(ctypes.c_void_p(monitor),ctypes.byref(info)):
                    area=info.work
                    left,top,right,bottom=area.left,area.top,area.right,area.bottom
            if x<left-px(12) or x+w>right+px(12):
                x=max(left,min(x,right-w-px(16)))
            if y<top or y+h>bottom:
                y=max(top,min(y,bottom-h-px(42)))
            win.geometry(f"+{x}+{y}")
        pending=None
        def remember(event):
            nonlocal pending
            if event.widget!=win or win.state()!="normal" or not win.winfo_ismapped(): return
            pos=re.fullmatch(r"\d+x\d+\+(-?\d+)\+(-?\d+)",win.geometry())
            if not pos: return
            x,y=map(int,pos.groups())
            if x<=-30000 or y<=-30000: return
            self.positions[key]=[x,y]
            if pending is not None: win.after_cancel(pending)
            pending=win.after(300,self.flush)
        def finish(event):
            if event.widget==win:
                if pending is not None: win.after_cancel(pending)
                self.flush()
        win.bind("<Configure>",remember,add="+")
        win.bind("<Destroy>",finish,add="+")


def dark_title(win):
    if os.name!="nt": return
    try:
        hwnd=ctypes.c_void_p(int(win.wm_frame(),0))
        for attr,color in ((20,1),(33,2),(34,0x444444),(35,0),(36,0xF5F5F5)):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd,attr,ctypes.byref(ctypes.c_uint32(color)),4)
    except (OSError,ValueError,AttributeError,tk.TclError):
        pass


class AppMessages:
    actions={
        "Quit Steam Queue":("Keep running","Stop and quit"),
        "Clear queue":("Cancel","Clear queue"),
        "Change account":("Cancel","Change account"),
        "Repeat games":("Cancel","Include games"),
        "Tray unavailable":("Stay open","Quit"),
        "Start selected games":("Cancel","Start"),
        "Check the detected library":("Cancel","Use library")
    }

    def showinfo(self,title,message,parent=None):
        return self.open("info",title,message,parent)

    def showwarning(self,title,message,parent=None):
        return self.open("warning",title,message,parent)

    def showerror(self,title,message,parent=None):
        return self.open("error",title,message,parent)

    def askyesno(self,title,message,parent=None):
        return self.open("confirm",title,message,parent)

    def open(self,kind,title,message,parent):
        root=parent._root() if parent is not None else tk._default_root
        temporary=root is None
        if temporary:
            register_font()
            root=tk.Tk()
            root.withdraw()
            configure_display(root)
        if not hasattr(root,"symbols"): setup_icons(root)
        previous=root.grab_current()
        focus=root.focus_get()
        owner=(previous or parent or root).winfo_toplevel()
        win=tk.Toplevel(owner,bg=BLACK,bd=0)
        win.withdraw()
        win.title("Steam Queue")
        win.resizable(False,False)
        if owner.winfo_viewable(): win.transient(owner)
        result=False
        def finish(answer=False):
            nonlocal result
            result=answer
            win.destroy()
            return "break"
        win.protocol("WM_DELETE_WINDOW",finish)
        win.bind("<Escape>",lambda event:finish())
        win.bind("<Control-q>",lambda event:finish())
        pad=px(22)
        panel=tk.Frame(win,bg=BLACK,padx=pad,pady=pad)
        panel.pack(fill="both",expand=True)
        width=min(px(432),win.winfo_screenwidth()-2*pad-px(32))
        header=bar(panel)
        confirm=kind=="confirm"
        accent="#FF9385" if kind=="error" else GOLD
        cancel,action=self.actions.get(title,("Cancel","Continue")) if confirm else ("","OK")
        symbol=ICON_NAMES[action] if confirm else ("circle-info" if kind=="info" else "triangle-exclamation")
        size=px(38)
        emblem=tk.Canvas(header,width=size,height=size,bd=0,highlightthickness=0,bg=BLACK)
        emblem.pack(side="left",padx=(0,px(12)))
        emblem.back=rounded_image(root,size,size,px(12),"#291F0A","#4C3812")
        emblem.create_image(0,0,image=emblem.back,anchor="nw")
        emblem.create_image(size//2,size//2,image=root.symbols[symbol,False])
        tk.Label(header,text=title,bg=BLACK,fg=accent,bd=0,font=(TITLE_FONT,15,"bold"),
                 wraplength=width-size-px(15),justify="left").pack(side="left")
        content=bar(panel,pady=(px(14),px(20)))
        text=str(message).strip() or title
        body=tk.Label(content,text=text,font=(FONT,11,"bold"),fg=WHITE,bg=BLACK,
                      anchor="w",justify="left",bd=0,padx=0,pady=0,wraplength=width)
        body.pack(fill="x")
        if body.winfo_reqheight()>min(px(220),win.winfo_screenheight()//3):
            body.destroy()
            body=tk.Text(content,wrap="word",height=9,width=1,bd=0,highlightthickness=0,
                         bg=BLACK,fg=WHITE,selectbackground=GOLD,selectforeground=BLACK,
                         font=(FONT,11,"bold"),takefocus=0,spacing2=px(3))
            body.insert("1.0",text)
            body.config(state="disabled")
            scroll=QueueScroll(content,body)
            scroll.pack(side="right",fill="y")
            body.config(yscrollcommand=scroll.set)
            body.pack(side="left",fill="both",expand=True)
        tk.Frame(panel,bg="#514C42",width=width,height=1).pack(fill="x")
        row=bar(panel,pady=(px(16),0))
        accept=button(row,action,lambda:finish(True),True,"right")
        accept.minimum_width=px(98)
        accept.draw()
        default=button(row,cancel,finish,side="right") if confirm else accept
        def copy():
            win.clipboard_clear()
            win.clipboard_append(text)
            if copier: copier.config(text="Copied")
            return "break"
        copier=None
        if kind=="error" or title=="Game details" or isinstance(body,tk.Text):
            copier=button(row,"Copy",copy)
        win.bind("<Control-c>",lambda event:copy())
        win.update_idletasks()
        w,h=win.winfo_reqwidth(),win.winfo_reqheight()
        if owner.winfo_viewable():
            x=owner.winfo_rootx()+(owner.winfo_width()-w)//2
            y=owner.winfo_rooty()+(owner.winfo_height()-h)//2
        else:
            x=(win.winfo_screenwidth()-w)//2
            y=(win.winfo_screenheight()-h)//2
        if 0<=x<win.winfo_screenwidth() and 0<=y<win.winfo_screenheight():
            x=min(x,win.winfo_screenwidth()-w-px(12))
            y=min(y,win.winfo_screenheight()-h-px(56))
        win.geometry(f"+{x}+{y}")
        try:
            win.deiconify()
            win.lift()
            dark_title(win)
            win.grab_set()
            default.focus_force()
            win.wait_window()
        finally:
            if temporary:
                root.destroy()
            elif root.winfo_exists():
                if previous and previous.winfo_exists(): previous.grab_set()
                if focus and focus.winfo_exists(): focus.focus_set()
        return result

messagebox=AppMessages()


class App:
    def __init__(self, root):
        self.r = root
        root.configure(bg=BLACK)
        root.title("Steam Queue "+VERSION)
        root.after_idle(lambda:dark_title(root))
        size=configure_display(root)
        self.positions=WindowPositions()
        self.positions.track(root,"main",*size)
        setup_icons(root)
        self.group=WorkerGroup()
        self.exiting=self.confirming=False
        self.tray = None
        root.protocol("WM_DELETE_WINDOW", self.hide_or_close)
        self.data = dict(settings=DEFAULT.copy(), games={}, pending=[], done=[], errors={})
        if STATE.exists():
            self.data.update(json.loads(STATE.read_text(encoding="utf-8")))
        self.cfg = self.data["settings"]
        self.active = self.next = None
        self.jobs = {}
        self.restore_cards()
        self.bridge=None
        self.farming=self.card_scan=self.waiting_count=False
        self.card_seq=0
        self.cfg.setdefault("parallel",1)
        self.cfg.setdefault("shuffle",False)
        self.running = self.stopping = self.loading = False
        self.sorts={}
        self.hide_beta=tk.BooleanVar(root,value=self.data.get("hide_beta",False))
        self.after_batch=tk.BooleanVar(root,value=False)
        self.started=None
        self.view = "Queue"
        self.results = queue.Queue()
        self.key_to_save=None
        self.controls = []
        self.tabs = {}
        outer = tk.Frame(root,bg=BLACK)
        outer.pack(fill="both",expand=True,padx=px(24),pady=px(20))
        head = bar(outer)
        tk.Label(head,image=root.art[min(root.art,key=lambda n:abs(n-px(40)))],bg=BLACK,bd=0).pack(side="left",padx=(0,10))
        label(head,"Steam",21,WHITE,True).config(font=(TITLE_FONT,21,"bold"))
        label(head,"Queue",21,GOLD,True).config(font=(TITLE_FONT,21,"bold"))
        badge=label(head,VERSION,9,GOLD,True)
        badge.back=rounded_image(root,px(76),px(28),px(14),"#291F0A","#835F18")
        badge.config(image=badge.back,compound="center",bd=0)
        badge.pack_configure(padx=px(10))
        button(head,"Quit",self.close,side="right")
        self.tray_button=button(head,"Close to tray",self.to_tray,side="right")
        button(head,"Settings",self.settings,side="right")
        self.controls.append(button(head,"Fetch games",self.get,True,"right"))
        self.controls.append(button(head,"Import TXT",self.load,side="right"))
        self.summary=Stats(outer)
        self.estimate="Idle"
        tabs = bar(outer,pady=(0,12))
        for view in VIEWS:
            self.tabs[view] = button(tabs,view,lambda v=view:self.show(v))
        tools=bar(outer,pady=(0,px(10)))
        self.controls.append(button(tools,"Steam Login",self.login))
        self.login_label=label(tools,"  Not Checked",10,MUTED,True)
        self.controls.append(button(tools,"Refresh Games",self.refresh_games,side="right"))
        self.beta_toggle=checkbox(tools,"Exclude Betas",self.hide_beta,self.toggle_beta)
        self.beta_toggle.pack(side="right",padx=px(10))
        label(tools,"   Search by name, ID, <30m or >=2h",9,MUTED)
        searchbox=tk.Frame(tabs,bg=BLACK)
        searchbox.pack(side="right",padx=px(3))
        self.search=rounded_entry(searchbox,"",18,"magnifying-glass")
        self.search.bind("<KeyRelease>",lambda e:self.refresh())
        bottom = tk.Frame(outer,bg=BLACK)
        bottom.pack(side="bottom",fill="x")
        row = bar(bottom,pady=px(12))
        self.queue_actions=tk.Frame(row,bg=BLACK)
        self.card_actions=tk.Frame(row,bg=BLACK)
        self.rescan=button(self.card_actions,"Re-scan",self.rescan_cards)
        self.scan_note=label(self.card_actions,"",10,MUTED)
        self.scan_note.pack_configure(padx=px(10))
        for text,cmd in [("Queue selected",lambda:self.edit("add")),("Queue visible",lambda:self.edit("all")),
                         ("Remove selected",lambda:self.edit("remove")),("Clear queue",lambda:self.edit("clear"))]:
            self.controls.append(button(self.queue_actions,text,cmd))
        button(row,"Export queue",self.export,side="right")
        statusrow=bar(bottom,pady=(6,4))
        percent=label(statusrow,"0.0%",11,GOLD,True,"right")
        self.overall=label(statusrow,"",10,MUTED,True,"right")
        digits="Consolas" if os.name=="nt" else "DejaVu Sans Mono"
        percent.config(width=13,anchor="e",font=(digits,11,"bold"))
        self.overall.config(width=32,anchor="e",font=(digits,10,"bold"))
        self.status = label(statusrow,"Ready  •  Import games.txt or fetch your Steam library.",12,WHITE,True)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Treeview",background=BLACK,fieldbackground=BLACK,foreground=WHITE,
                        borderwidth=0,rowheight=px(35),font=(FONT,10))
        style.map("Treeview",background=[("selected","#513808")],foreground=[("selected",GOLD)])
        style.configure("Treeview.Heading",background=PANEL,foreground=MUTED,borderwidth=0,
                        relief="flat",padding=px(9),font=(FONT,10,"bold"))
        style.map("Treeview.Heading",background=[("active","#242424")])
        style.layout("Treeview",[("Treeview.treearea",{"sticky":"nswe"})])
        self.progress = RunProgress(bottom,percent)
        self.progress.pack(fill="x",pady=4)
        row = bar(bottom,pady=(10,0))
        self.startbtn = button(row,"Start",self.toggle_run,True)
        self.startbtn.minimum_width=px(115)
        self.selected_only=tk.BooleanVar(root,value=False)
        self.mode=checkbox(row,"Selected only (32 max)",self.selected_only,self.sync_run_button)
        self.mode.pack(side="left",padx=px(10))
        self.batch_check=checkbox(row,"Stop After Batch",self.after_batch,self.batch_changed)
        self.batch_check.pack(side="left")
        self.elapsed=label(row,"",10,MUTED,True)
        self.elapsed.pack_configure(padx=px(8))
        self.count = label(row,"",11,GOLD,True,"right")
        self.count.config(width=30,anchor="e",font=(digits,10,"bold"))
        add_footer(bottom)
        table = tk.Frame(outer,bg=BLACK)
        table.pack(fill="both",expand=True)
        self.tree = ttk.Treeview(table,columns=("Game","AppID","Minutes","Beta","Status"),show="headings")
        for col,width in zip(self.tree["columns"],[360,130,135,90,166]):
            self.tree.heading(col,text=col,anchor="w",command=lambda c=col:self.sort_column(c))
            self.tree.column(col,width=px(width),minwidth=px(60),stretch=col=="Game",anchor="w")
        scroll = self.scroll = QueueScroll(table,self.tree)
        scroll.pack(side="right",fill="y")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(fill="both",expand=True)
        for name,color in [("Running",GOLD),("Failed","#FF887D"),("Completed","#86D9AD"),("Queued",WHITE),("Available",MUTED)]:
            self.tree.tag_configure(name,foreground=color)
        self.tree.tag_configure("stripe",background="#0C0C0C")
        self.tree.bind("<Control-a>",self.select_all)
        self.tree.bind("<Double-1>",self.details)
        self.refresh()
        self.scanning = False
        if os.name=="nt" and not Path(self.cfg["dll"]).is_file():
            self.discover()

        if os.name=="nt":
            try:
                self.tray = Tray(self)
            except (OSError,AttributeError,ctypes.ArgumentError):
                self.status.config(text="System tray unavailable. Closing the window will exit.")
        self.card_timer=root.after(500,self.card_tick)
        if not self.tray:
            self.tray_button.config(state="disabled")
        root.bind_all("<Control-q>",lambda event:self.close())

    def to_tray(self):
        if self.exiting: return
        if self.tray and self.tray.update(force=True):
            self.r.withdraw()
        else:
            self.status.config(text="System tray unavailable. The window will stay open.")

    def hide_or_close(self):
        if self.exiting:
            return
        if not self.cfg.get("close_to_tray",True):
            return self.close()
        if self.tray and self.tray.update(force=True):
            self.r.withdraw()
        elif self.tray:
            if messagebox.askyesno("Tray unavailable","Windows could not show the tray icon. Exit Steam Queue instead?"):
                self.close()
        else:
            self.close()

    def select_all(self,event):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def details(self,event):
        a = self.tree.identify_row(event.y)
        if a:
            messagebox.showinfo("Game details",f"{self.data['games'][a][0]}\nAppID {a}\n"+(self.card_errors if self.view=="Cards" else self.data["errors"]).get(a,""))

    def save(self):
        try:
            HOME.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=HOME,delete=False,mode="w",encoding="utf-8") as f:
                json.dump(self.data,f,ensure_ascii=False)
            os.replace(f.name,STATE)
            return True
        except OSError as e:
            messagebox.showerror("Could not save progress",str(e))
            return False

    def show(self,v):
        if self.running and ((v=="Cards") != (self.farming or self.card_scan)):
            return
        if v=="Cards" and self.drops and not self.running and not self.bridge:
            self.status.config(text="Saved drops • Re-scan to refresh or Resume to check each game.")
        elif self.view=="Cards" and v!="Cards" and not self.running:
            self.status.config(text="Ready")
        self.view = v
        self.search.delete(0,"end")
        self.refresh()
        self.tree.yview_moveto(0)

    def toggle_beta(self):
        self.data["hide_beta"]=self.hide_beta.get()
        self.save()
        self.refresh()

    def beta(self,a):
        return bool(re.search(r"(?i)\b(?:beta|playtest|public test server)\b",self.data["games"][a][0]))

    def sort_column(self,column):
        old,reverse=self.sorts.get(self.view,(None,False))
        self.sorts[self.view]=(column,not reverse if old==column else False)
        self.refresh()
        self.tree.yview_moveto(0)

    def batch_changed(self):
        if self.after_batch.get() and not self.jobs and self.running:
            self.stop()

    def start_clock(self):
        self.started=time.monotonic()
        self.elapsed.config(text="Run 0s")
        self.after_batch.set(False)

    def login_state(self,text,color=MUTED):
        self.login_label.config(text="  "+text,fg=color)

    def login(self):
        if self.running or self.loading: return
        if not self.cfg["steamid"]: return self.settings()
        self.disconnect_cards()
        try:
            self.bridge=CardBridge(self.cfg["steamid"],self.group)
            self.bridge.send("auth")
        except OSError as e:
            self.disconnect_cards()
            return messagebox.showerror("Steam Login",str(e))
        self.login_state("Checking…",GOLD)
        self.running=self.card_scan=True
        self.show("Cards")
        self.status.config(text="Checking Steam sign-in…")

    def refresh_games(self):
        if self.running or self.loading: return
        sid=self.cfg.get("steamid")
        if sid and os.name=="nt":
            try:
                key=protect_key(key_path(sid).read_bytes(),False).decode("ascii")
                if re.fullmatch("[a-fA-F0-9]{32}",key):
                    return self.fetch_library(key)
            except (OSError,ValueError): pass
        self.get()

    def fetch_library(self,key):
        self.loading=True
        self.disconnect_cards()
        self.refresh()
        self.status.config(text="Refreshing games from Steam…")
        threading.Thread(target=fetch,args=(self.cfg["steamid"],key,self.results),daemon=True).start()
        self.r.after(150,self.receive)

    def refresh(self):
        d,c = self.data,self.cfg
        games,pending,done,errors = (d[k] for k in ("games","pending","done","errors"))
        unplayed = [a for a,g in games.items() if g[1]==0]
        groups = [pending,unplayed,games,self.drops,done,errors]
        cards=self.view=="Cards"
        column,reverse=self.sorts.get(self.view,(None,False))
        for col in self.tree["columns"]:
            title="Drops Left" if cards and col=="Minutes" else col
            self.tree.heading(col,text=title+((" ▼" if reverse else " ▲") if col==column else ""))
        for v,group in zip(VIEWS,groups):
            self.tabs[v].configure(image=self.r.symbols[ICON_NAMES[v],v==self.view],text=f" {v}  {len(group)}",bg=GOLD if v==self.view else PANEL,
                                   fg=BLACK if v==self.view else WHITE)
        q = self.search.get().strip().casefold()
        old = self.tree.selection()
        pos = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        waiting,finished = set(pending),set(done)
        rows=[]
        match=re.fullmatch(r"(?:time|minutes?|mins?)?\s*(<=|>=|=|<|>)?\s*(\d+(?:\.\d+)?)\s*(h|hours?|m|mins?|minutes?)?",q)
        timed=match and (match[1] or match[3] or q.startswith(("time","min")))
        if timed:
            limit=float(match[2])*(60 if (match[3] or "").startswith("h") else 1)
        for a in groups[VIEWS.index(self.view)]:
            beta=self.beta(a)
            if beta and self.hide_beta.get(): continue
            name,mins = games[a]
            if timed:
                if mins is None or not {"<":mins<limit,">":mins>limit,"<=":mins<=limit,">=":mins>=limit,"=":mins==limit}[match[1] or "="]: continue
            elif q and q not in name.casefold() and q not in a and q!=str(mins):
                continue
            state = ("Running" if a in self.jobs else "Failed" if a in errors else "Queued" if a in waiting
                     else "Completed" if a in finished else "Available")
            if cards:
                state="Failed" if a in self.card_errors else "Running" if a in self.jobs else "Checking" if a==self.active else "Available"
                mins=self.drops[a]
            rows.append((name,a,mins,"Yes" if beta else "No",state))
        if column:
            pos_col=list(self.tree["columns"]).index(column)
            def sort_key(row):
                v=row[pos_col]
                if column=="AppID": return int(v)
                if column=="Minutes": return v if v is not None else (-1 if reverse else float("inf"))
                return v.casefold()
            rows.sort(key=sort_key,reverse=reverse)
        for index,(name,a,mins,beta,state) in enumerate(rows):
            self.tree.insert("","end",iid=a,values=(name,a,"—" if mins is None else mins,beta,state),tags=(state,"stripe") if index%2 else (state,))
        self.tree.selection_set([a for a in old if self.tree.exists(a)])
        self.tree.yview_moveto(pos)
        cells=[("user","Steam ID",c["steamid"] or "Not set")]
        if cards:
            cells.extend([("layer-group","Mode","Card drops"),("gamepad","Games",str(len(self.drops))),
                          ("clock","Recheck","2 min"),("flag-checkered","Drops left",str(sum(self.drops.values()))),
                          ("hourglass-half","Time left","Unknown")])
        else:
            timer=duration(c["low"]) if c["low"]==c["high"] else f'{c["low"]}–{c["high"]} s'
            cells.extend([("stopwatch","Per game",timer),("clock","Gap",duration(c["gap"])),
                          ("layer-group","At once",str(self.width if self.running and hasattr(self,"width") else c["parallel"])),
                          ("list-ul","Order","Shuffled" if c["shuffle"] else "In order"),
                          ("gauge-high","Run Limit",str(c["limit"] or "Unlimited")),
                          ("hourglass-half","Queue ETA",self.estimate)])
        self.summary.update_cells(cells)
        busy = self.running or self.loading
        if cards:
            self.queue_actions.pack_forget()
            self.card_actions.pack(side="left")
            self.rescan.config(state="disabled" if busy else "normal")
            info=self.scan_info()
            scope="All pages" if info.get("full") else "Page 1"
            stamp=info.get("time")
            self.scan_note.config(text=scope+(time.strftime("   •   Last scan %d %b %Y, %H:%M",time.localtime(stamp)) if stamp else ""))
        else:
            self.card_actions.pack_forget()
            self.queue_actions.pack(side="left")
        self.beta_toggle.config(state="disabled" if busy else "normal")
        self.batch_check.config(state="normal" if self.running and not cards and not self.stopping else "disabled")
        for w in self.controls:
            w.config(state="disabled" if busy or (cards and w.caption not in ("Fetch games","Import TXT","Steam Login","Refresh Games")) else "normal")
        self.sync_run_button()
        self.count.config(text=f"{len(pending):,} remaining  /  {len(done):,} done")

        if cards:
            self.count.config(text=f"{len(self.drops):,} games  /  {sum(self.drops.values()):,} drops")

    def edit(self,action):
        d = self.data
        ids = list(self.tree.get_children() if action=="all" else self.tree.selection())
        if action=="clear":
            if not messagebox.askyesno("Clear queue","Remove all pending games? Your library and completed history will stay."):
                return
            ids = d["pending"][:]
        if not ids:
            self.status.config(text="Select games first. Use Ctrl or Shift to select more than one.")
            return
        chosen = set(ids)
        if action in ("clear","remove"):
            d["pending"] = [a for a in d["pending"] if a not in chosen]
        else:
            if action=="all":
                chosen.difference_update(d["done"])
                ids = [a for a in ids if a in chosen]
                if not ids:
                    self.status.config(text="All visible games are completed. Use Queue selected to repeat games.")
                    return
            elif chosen.intersection(d["done"]) and not messagebox.askyesno("Repeat games","Include previously completed games again?"):
                return
            d["done"] = [a for a in d["done"] if a not in chosen]
            d["pending"] = list(dict.fromkeys(d["pending"]+ids))
        for a in ids:
            d["errors"].pop(a,None)
        self.save()
        self.refresh()
        self.status.config(text="Queue updated. Start runs the pending list and respects Exclude Betas.")

    def load(self):
        path = filedialog.askopenfilename(filetypes=[("Game list","*.txt"),("All files","*")])
        if path:
            try:
                rows = parse_text(Path(path).read_text(encoding="utf-8-sig"))
            except (OSError,ValueError) as e:
                return messagebox.showerror("Import failed",str(e))
            d = self.data
            for a,g in rows.items():
                d["games"].setdefault(a,g)
            done = set(d["done"])
            d["pending"] = list(dict.fromkeys(d["pending"]+[a for a in rows if a not in done]))
            self.save()
            self.show("Queue")
            self.status.config(text="Imported list. Previously completed games were skipped.")

    def export(self):
        path = filedialog.asksaveasfilename(initialfile="remaining.txt",defaultextension=".txt")
        if path:
            try:
                with open(path,"w",encoding="utf-8") as f:
                    for a in self.data["pending"]:
                        print(a,"#",self.data["games"][a][0].replace("\n"," ").replace("\r"," "),file=f)
            except OSError as e:
                messagebox.showerror("Export failed",str(e))

    def dialog(self,title):
        win = tk.Toplevel(self.r,bg=BLACK,padx=22,pady=18)
        win.title(title)
        win.transient(self.r)
        win.grab_set()
        def position():
            if win.winfo_exists():
                w,h=win.winfo_reqwidth(),win.winfo_reqheight()
                x=max(0,min(self.r.winfo_rootx()+(self.r.winfo_width()-w)//2,win.winfo_screenwidth()-w-16))
                y=max(0,min(self.r.winfo_rooty()+(self.r.winfo_height()-h)//2,win.winfo_screenheight()-h-80))
                if title=="Settings":
                    self.positions.track(win,"settings",w,h,(x,y))
                else:
                    win.geometry(f"+{x}+{y}")
        win.after_idle(position)
        win.after_idle(lambda:dark_title(win))
        label(bar(win,pady=(0,12)),title,16,GOLD,True)
        win.bind("<Escape>",lambda e:win.destroy())
        return win

    def discover(self,field=None):
        if self.running or self.scanning:
            return
        self.scanning = True
        previous = self.cfg["dll"]
        initial = field.get() if field is not None else None
        self.status.config(text="Searching installed Steam games for a compatible DLL…")
        result = queue.Queue()
        def scan():
            try:
                result.put(detect())
            except Exception:
                result.put("")
        def done():
            try:
                path = result.get_nowait()
            except queue.Empty:
                self.r.after(150,done)
                return
            self.scanning = False
            if self.running or self.cfg["dll"] != previous:
                return
            if field is not None and (not field.winfo_exists() or field.get()!=initial):
                return
            if not path:
                self.status.config(text="No compatible Steamworks DLL found. Use Settings to browse manually.")
                if field is not None:
                    messagebox.showinfo("Auto-detect","No compatible DLL found in installed Steam games. Try Browse.",parent=field.winfo_toplevel())
                return
            if field is not None:
                field.delete(0,"end")
                field.insert(0,path)
                field.xview_moveto(1)
                messagebox.showinfo("Compatible DLL found",path+"\n\nCheck the game folder, then save settings.",parent=field.winfo_toplevel())
            else:
                self.cfg["dll"] = path
                self.cfg["review"] = True
                self.save()
                if hasattr(self,"dll_entry") and self.dll_entry.winfo_exists() and self.dll_entry.get()==previous:
                    self.dll_entry.delete(0,"end")
                    self.dll_entry.insert(0,path)
                    self.dll_entry.xview_moveto(1)
                self.status.config(text="Steamworks found   •   "+path[-85:])
        threading.Thread(target=scan,daemon=True).start()
        self.r.after(150,done)

    def settings(self):
        if self.running or self.loading:
            return messagebox.showinfo("Settings","Stop the queue or wait for the fetch to finish first.")
        win = self.dialog("Settings")
        win.title("Steam Queue "+VERSION+" • Settings")
        fields={}
        def section(title,icon):
            row=bar(win,pady=(px(9),px(7)))
            heading=label(row,"  "+title,11,GOLD,True)
            heading.config(image=self.r.symbols[icon,False],compound="left")
            tk.Frame(row,bg="#514C42",height=1).pack(side="left",fill="x",expand=True,padx=(px(12),0))
        def field(parent,k,title,width):
            cell=tk.Frame(parent,bg=BLACK)
            cell.pack(side="left",fill="x",expand=True,padx=px(4))
            label(bar(cell),title,10,MUTED,True)
            fields[k]=rounded_entry(bar(cell,pady=(px(4),0)),self.cfg[k],width)
        section("Steam account","user")
        row=bar(win)
        field(row,"steamid","Steam ID (17 digits)",19)
        field(row,"dll","Steamworks library",25)
        def browse():
            file=filedialog.askopenfilename(parent=win,title="Choose a trusted Steamworks library",
                filetypes=[("Steamworks","*.dll *.so *.dylib"),("All files","*")])
            if file:
                fields["dll"].delete(0,"end")
                fields["dll"].insert(0,file)
                fields["dll"].xview_moveto(1)
        for text,cmd in [("Browse",browse),("Auto-detect",lambda:self.discover(fields["dll"]))]:
            button(row,text,cmd,side="right").pack_configure(anchor="s")
        self.dll_entry=fields["dll"]
        label(bar(win,pady=(px(6),0)),"Use a trusted DLL. Changing accounts clears the current library and queue.",9,MUTED)
        section("Queue timing","clock")
        row=bar(win)
        for k,title in [("low","Min seconds"),("high","Max seconds"),("gap","Gap (sec)"),("parallel","At once (1–32)"),("limit","Run limit")]:
            field(row,k,title,10)
        label(bar(win,pady=(px(6),0)),"Use equal times for a fixed timer. Set the run limit to 0 for the entire queue.",9,MUTED)
        section("Preferences","gear")
        to_tray=tk.BooleanVar(win,value=self.cfg.get("close_to_tray",True))
        shuffle=tk.BooleanVar(win,value=self.cfg["shuffle"])
        try:
            enabled=startup_enabled()
        except OSError:
            enabled=None
        startup=tk.BooleanVar(win,value=bool(enabled))
        for text,var,hint in [
                ("Shuffle games",shuffle,"Randomize the order before each run"),
                ("Close to system tray",to_tray,"Keep the queue running when you close the window"),
                ("Start with Windows",startup,"Open the app at sign-in without starting a queue")]:
            row=bar(win,pady=px(2))
            check=checkbox(row,text,var)
            check.pack(side="left")
            label(row,hint,9,MUTED,False,"right")
            if var is startup and (os.name!="nt" or enabled is None):
                check.config(state="disabled",cursor="arrow")
        tk.Frame(win,bg="#282828",height=1).pack(fill="x",pady=px(12))
        def apply():
            c = {k:e.get().strip().strip('"') for k,e in fields.items()}
            try:
                for k in ("low","high","gap","limit","parallel"):
                    c[k] = int(c[k])
                if not (1<=c["parallel"]<=32 and 1<=c["low"]<=c["high"]<=86400 and 0<=c["gap"]<=86400 and 0<=c["limit"]<=1000000
                        and (not c["steamid"] or re.fullmatch("[0-9]{17}",c["steamid"]))):
                    raise ValueError()
            except ValueError:
                return messagebox.showerror("Check settings","Use a 17-digit ID and whole numbers. Maximum must be at least minimum. Use 1–32 simultaneous games and nonnegative gap and limit.",parent=win)
            c["shuffle"] = shuffle.get()
            c["close_to_tray"] = to_tray.get()
            if self.cfg["steamid"] and c["steamid"]!=self.cfg["steamid"]:
                if not messagebox.askyesno("Change account","Clear the previous library, queue and history? Saved card lists stay separate for each Steam ID.",parent=win):
                    return
            if enabled is not None and startup.get()!=enabled:
                try:
                    set_startup(startup.get())
                except OSError as e:
                    return messagebox.showerror("Could not change Windows startup",str(e),parent=win)
            if self.cfg["steamid"] and c["steamid"]!=self.cfg["steamid"]:
                self.data.update(games={},pending=[],done=[],errors={})
            c["review"] = self.cfg.get("review",False) and c["dll"]==self.cfg["dll"]
            if self.cfg["steamid"]!=c["steamid"]:
                self.disconnect_cards()
            changed_account=self.cfg["steamid"]!=c["steamid"]
            self.cfg = self.data["settings"] = c
            if changed_account:
                self.login_state("Not Checked")
                self.restore_cards()
            self.save()
            self.refresh()
            win.destroy()
        actions=bar(win)
        label(actions,"Steam Queue  "+VERSION,10,MUTED,True)
        button(actions,"Save settings",apply,True,"right")
        cancel=label(actions,"Cancel",10,MUTED,True,"right")
        cancel.config(cursor="hand2",takefocus=True,padx=px(16))
        for event in ("<Button-1>","<Return>","<space>"):
            cancel.bind(event,lambda e:win.destroy())
        win.bind("<Return>",lambda e:apply() if isinstance(e.widget,tk.Entry) else None)

    def restore_cards(self):
        self.drops={}
        self.card_errors={}
        sid=self.cfg.get("steamid","")
        scans=self.data.get("card_scans",{})
        if not sid or not isinstance(scans,dict): return
        rows=scans.get(sid,[])
        if not isinstance(rows,list): return
        for row in rows:
            if not isinstance(row,list) or len(row)!=3: continue
            a,name,n=row
            if (isinstance(a,str) and re.fullmatch("[1-9][0-9]{0,9}",a) and int(a)<2**32
                    and isinstance(name,str) and type(n) is int and 0<n<=10000):
                self.data["games"].setdefault(a,[name[:200] or f"App {a}",None])
                self.drops[a]=n

    def save_cards(self):
        sid=self.cfg["steamid"]
        if not isinstance(self.data.get("card_scans"),dict):
            self.data["card_scans"]={}
        self.data["card_scans"][sid]=[[a,self.data["games"][a][0],n] for a,n in self.drops.items()]
        return self.save()

    def disconnect_cards(self):
        if self.bridge:
            self.bridge.close()
            self.bridge=None

    def scan_info(self):
        return self.data.get("badge_history",{}).get(self.cfg.get("steamid",""),{})

    def rescan_cards(self):
        self.fetch_cards(self.scan_info().get("full",False))

    def fetch_cards(self,all_pages=False,login=False):
        if self.running or self.loading:
            return
        if not self.cfg["steamid"]:
            messagebox.showinfo("Steam ID","Save your 17-digit Steam ID in Settings before fetching cards.")
            return self.settings()
        if login: self.disconnect_cards()
        self.all_pages=all_pages
        self.badge_page=1
        self.badge_pages=1
        self.badge_checked=0
        self.badge_rows=[]
        try:
            if not self.bridge:
                self.bridge=CardBridge(self.cfg["steamid"],self.group)
            self.bridge.send("login" if login else "page 1")
        except OSError as e:
            self.disconnect_cards()
            return messagebox.showerror("Steam Community",str(e))
        self.card_scan=self.running=True
        self.login_state("Checking…",GOLD)
        self.show("Cards")
        self.overall.config(text="")
        self.progress.scope="Scan"
        self.progress.update_target(0,True)
        self.status.config(text="Opening Steam sign-in…" if login else "Checking saved Steam sign-in and refreshing drops…")

    def read_next_page(self,bridge,page):
        if bridge is self.bridge and self.card_scan:
            try: bridge.send(f"page {page}")
            except OSError: self.end_cards("Steam window closed. Retry the scan.")

    def card_event(self,msg):
        kind=msg.get("type")
        if kind=="error":
            reason=str(msg.get("message",""))[:135]
            return self.end_cards(reason or "Steam window closed.")
        if kind=="ready": return
        if kind=="authenticated":
            self.login_state("Signed In","#86D9AD")
            self.bridge.deadline=None
            self.card_scan=False
            self.finish("Steam signed in. Choose Re-scan to update your cards.")
            return
        if kind in ("badges","count"): self.login_state("Signed In","#86D9AD")
        if kind=="login":
            self.login_state("Wrong Account" if msg.get("wrong") else "Sign In Needed",GOLD)
            if self.jobs:
                return self.end_cards("Steam sign-in expired. Sign in again before resuming.")
            self.bridge.deadline=time.monotonic()+600
            self.status.config(text="Different Steam ID. Clear sign-in and use the account in Settings." if msg.get("wrong")
                               else "Approve the QR sign-in in Steam Mobile. Steam Queue will continue automatically.")
            return
        if self.card_scan:
            if kind=="badges":
                page,pages=msg["page"],msg["pages"]
                if not (type(page) is int and type(pages) is int and self.badge_page==page<=pages<=10000
                        and isinstance(msg["games"],list) and type(msg["checked"]) is int and msg["checked"]>=0):
                    raise ValueError()
                if self.all_pages: self.badge_pages=max(self.badge_pages,pages)
                self.badge_checked+=msg["checked"]
                self.badge_rows.extend(msg["games"])
                self.status.config(text=f"Reading Steam badge page {page} of {self.badge_pages}…")
                self.progress.update_target(100*page/self.badge_pages)
                if page<self.badge_pages:
                    self.badge_page+=1
                    self.r.after(1600,self.read_next_page,self.bridge,self.badge_page)
                    return
                if not self.badge_checked:
                    return self.end_cards("No readable drop counts. Check Steam sign-in and try again.")
                rows=self.badge_rows
                self.badge_rows=[]
                counts={}
                names={}
                for a,name,n in rows:
                    if not (isinstance(a,str) and re.fullmatch("[1-9][0-9]{0,9}",a) and int(a)<2**32
                            and isinstance(name,str) and type(n) is int and 0<n<=10000):
                        raise ValueError()
                    counts[a]=n
                    names[a]=" ".join(name.split())[:200]
                for a,name in names.items():
                    self.data["games"].setdefault(a,[name or f"App {a}",None])
                sid=self.cfg["steamid"]
                history=self.data.setdefault("badge_history",{})
                previous=self.drops,history.get(sid),self.data.get("card_scans",{}).get(sid)
                history[sid]={"full":self.all_pages,"time":int(time.time())}
                self.drops=counts
                if not self.save_cards():
                    self.drops,old_info,old_rows=previous
                    for mapping,value in ((history,old_info),(self.data["card_scans"],old_rows)):
                        if value is None: mapping.pop(sid,None)
                        else: mapping[sid]=value
                    return self.end_cards("Could not save this scan. Check local storage.")
                self.card_errors={}
                self.bridge.deadline=None
                self.running=self.card_scan=False
                self.progress.update_target(100,True)
                self.refresh()
                scope="All pages" if self.all_pages else "Page 1"
                result=f"{sum(counts.values())} drops across {len(counts)} games. Press Start to check each game." if counts else "No drops found."
                self.status.config(text=f"{scope}   •   {result}")
                if not counts: self.disconnect_cards()
            return
        if not self.farming or kind!="count" or not self.waiting_count:
            return
        if msg.get("seq")!=self.card_seq or msg.get("id")!=self.active:
            return
        n=msg["count"]
        if type(n) is not int or not 0<=n<=10000:
            raise ValueError()
        if os.name=="nt":
            import winreg
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Software\Valve\Steam\ActiveProcess") as key:
                    account=winreg.QueryValueEx(key,"ActiveUser")[0]
            except OSError:
                account=None
            if isinstance(account,int) and str(76561197960265728+account)!=self.cfg["steamid"]:
                return self.end_cards("Sign in to the same Steam account on desktop and in Steam Queue, then fetch again.")
        self.waiting_count=False
        self.bridge.deadline=None
        a=self.active
        previous=self.drops[a]
        self.card_total+=max(0,n-previous)
        if n==0:
            del self.drops[a]
        else:
            self.drops[a]=n
        if n!=previous and not self.save_cards():
            return self.end_cards("Stopped because the remaining drops could not be saved.")
        self.card_progress()
        self.refresh()
        if not n:
            if self.jobs:
                self.signal_card_stop()
            else:
                self.next_card()
            return
        if not self.jobs:
            try:
                self.spawn_worker(a,"cards")
            except OSError as exc:
                return self.end_cards(f"Launch failed • {exc}")
        self.check_at=time.monotonic()+120
        self.card_status()
        self.refresh()

    def card_status(self):
        title=self.data["games"][self.active][0][:44]
        n=self.drops[self.active]
        unit="drop" if n==1 else "drops"
        self.status.config(text=f"{title}   •   {n} {unit} left   •   Checking every 2 min")

    def card_progress(self):
        left=sum(self.drops.get(a,0) for a in self.card_scope)
        self.overall.config(text=f"{self.card_total-left:>7,} / {self.card_total:,} drops  ")
        self.progress.update_target(100*(self.card_total-left)/self.card_total,reset=not left)

    def start_cards(self):
        if not self.drops:
            return self.get()
        if not self.library_ready():
            return
        reconnect=self.bridge is None
        if reconnect:
            try:
                self.bridge=CardBridge(self.cfg["steamid"],self.group)
            except OSError as exc:
                return messagebox.showerror("Card connection",str(exc))
        self.card_list=[a for a in self.drops if not self.hide_beta.get() or not self.beta(a)]
        if not self.card_list:
            self.status.config(text="All remaining games are excluded.")
            return
        self.start_clock()
        self.farming=self.running=True
        self.stopping=False
        self.card_errors={}
        self.card_scope=set(self.card_list)
        self.card_total=sum(self.drops[a] for a in self.card_scope)
        self.progress.scope="Drops"
        self.progress.update_target(0,True)
        self.card_progress()
        self.next_card()

    def next_card(self):
        self.active=None
        if not self.card_list:
            return self.end_cards("Steam confirmed zero drops for all scanned games." if not self.drops else "Some games failed. Re-scan to retry." if self.card_errors else "Finished. Excluded beta games remain in Cards.")
        self.active=self.card_list.pop(0)
        self.began=None
        self.refresh()
        if self.tree.exists(self.active):
            self.tree.see(self.active)
        self.request_count()

    def request_count(self):
        self.card_seq+=1
        self.waiting_count=True
        self.requested=time.monotonic()
        try:
            self.bridge.send(f"check {self.active} {self.card_seq}")
        except OSError:
            return self.end_cards("Steam window closed. Resume to reconnect.")
        self.status.config(text="Checking drops   •   "+self.data["games"][self.active][0][:55])

    def signal_card_stop(self):
        self.card_stop_at=time.monotonic()
        for job in self.jobs.values():
            try:
                (job["folder"]/"stop").touch()
            except OSError:
                job["proc"].kill()

    def end_cards(self,reason):
        if self.login_label.cget("text").strip()=="Checking…" or self.waiting_count: self.login_state("Not Checked")
        self.disconnect_cards()
        self.waiting_count=False
        if self.jobs and self.farming:
            self.card_reason=reason
            self.stopping=True
            self.signal_card_stop()
            self.sync_run_button()
            return
        if self.card_scan or self.farming:
            self.active=None
            self.card_scan=self.farming=False
            self.finish(reason)
        elif self.view=="Cards":
            self.status.config(text=reason)
            self.refresh()

    def card_tick(self):
        if self.exiting: return
        try:
            while self.bridge and not self.bridge.inbox.empty():
                self.card_event(self.bridge.inbox.get_nowait())
            now=time.monotonic()
            if self.bridge and self.bridge.deadline and now>self.bridge.deadline:
                self.end_cards("Steam Community timed out. Check your connection and try again.")
            if self.started is not None:
                self.elapsed.config(text="Run "+duration(time.monotonic()-self.started))
            if not self.farming: return
            a=self.active
            j=self.jobs.get(a)
            if j:
                proc=j["proc"]
                if proc.poll() is not None:
                    del self.jobs[a]
                    try:
                        reason=(j["folder"]/"worker.log").read_text(encoding="utf-8",errors="replace").strip()
                        j["temp"].cleanup()
                    except OSError:
                        reason=""
                    if self.stopping: return self.end_cards(self.card_reason)
                    if a in self.drops:
                        self.card_errors[a]=reason[-350:] or "Steam worker stopped."
                        if len(self.card_errors)>=3 or proc.returncode==78:
                            return self.end_cards("Card run stopped. Double-click a failed game for details.")
                    return self.next_card()
                if self.stopping or a not in self.drops:
                    if now-self.card_stop_at>3: proc.kill()
                    return
                if not (j["folder"]/"ready").exists() and now-j["launched"]>30:
                    return self.end_cards("Steam initialization timed out.")
                if not self.waiting_count and now>=self.check_at:
                    self.request_count()
        except (ValueError,KeyError,TypeError,OSError,OverflowError):
            self.end_cards("Unable to verify card drops. Check Steam and fetch again.")
        finally:
            if not self.exiting:
                self.card_timer=self.r.after(500,self.card_tick)

    def get(self):
        if not self.cfg["steamid"]:
            messagebox.showinfo("Steam ID required","Enter your 17-digit Steam ID in Settings, save it and click Fetch games again.")
            return self.settings()
        win = self.dialog("Fetch Steam library")
        import webbrowser
        sid=self.cfg["steamid"]
        header=bar(win)
        label(header,f"Steam ID  {sid}",10,WHITE,True)
        api=label(header,"Get Steam Web API key ↗",10,GOLD,True,"right")
        api.config(cursor="hand2",takefocus=1)
        for event in ("<Button-1>","<Return>","<space>"):
            api.bind(event,lambda e:(webbrowser.open("https://steamcommunity.com/dev/apikey"),"break")[1])
        field = entry(bar(win,pady=10),width=48,show="•")
        field.pack_configure(fill="x",expand=True,padx=0)
        field.focus_set()
        remember=tk.BooleanVar(win,value=os.name=="nt")
        options=bar(win)
        choice=checkbox(options,"Remember key for this Windows user",remember)
        choice.pack(side="left")
        if os.name!="nt": choice.config(state="disabled")
        def forget():
            try:
                save_key(sid,None)
            except OSError:
                return messagebox.showerror("API key","Could not delete the saved key.",parent=win)
            field.delete(0,"end")
            remember.set(False)
            remove.pack_forget()
        if os.name=="nt" and key_path(sid).exists():
            remove=button(options,"Forget key",forget,side="right")
            try:
                field.insert(0,protect_key(key_path(sid).read_bytes(),False).decode("ascii"))
            except (OSError,ValueError):
                label(bar(win),"Saved key unavailable. Enter a new key or forget the old one.",10,GOLD)
        def submit():
            key = field.get().strip()
            if not re.fullmatch("[a-fA-F0-9]{32}",key):
                return messagebox.showerror("Invalid key","Paste the 32-character Steam Web API key.",parent=win)
            if os.name=="nt" and not remember.get():
                try:
                    save_key(sid,None)
                except OSError:
                    return messagebox.showerror("API key","Could not delete the saved key.",parent=win)
            self.key_to_save=key if remember.get() else None
            win.destroy()
            self.fetch_library(key)
        button(bar(win,pady=(12,0)),"Fetch library",submit,True,"right")
        cards_header=bar(win,pady=(15,4))
        label(cards_header,"Trading cards",11,GOLD,True)
        label(cards_header,"In-app Steam sign-in",10,MUTED,True,"right")
        label(bar(win),"Fetch cards reuses your saved sign-in for this Steam ID.",10)
        label(bar(win),"If prompted, approve the QR code with Steam Mobile.",10,MUTED)
        full=tk.BooleanVar(win,value=self.scan_info().get("full",False))
        checkbox(win,"Scan all badge pages",full).pack(anchor="w",pady=px(6))
        buttons=bar(win,pady=10)
        def scan(login=False):
            all_pages=full.get()
            win.destroy()
            self.fetch_cards(all_pages,login)
        button(buttons,"Steam QR sign-in",lambda:scan(True))
        button(buttons,"Fetch cards",scan,True,"right")
        field.bind("<Return>",lambda e:submit())

    def receive(self):
        try:
            rows,err = self.results.get_nowait()
        except queue.Empty:
            self.r.after(150,self.receive)
            return
        self.loading = False
        key,self.key_to_save=self.key_to_save,None
        if not err and key:
            try:
                save_key(self.cfg["steamid"],key)
            except OSError:
                messagebox.showwarning("API key","Library fetched. Windows could not save the key securely.")
        if err:
            self.status.config(text=err)
            self.refresh()
            return
        d = self.data
        keep = set(d["pending"]+d["done"]) | set(self.drops)
        rows.update({a:[g[0],None] for a,g in d["games"].items() if a in keep and a not in rows})
        d["games"] = rows
        self.save()
        self.show("All games")
        if not any((g[1] or 0)>0 for g in rows.values()):
            self.status.config(text="No positive playtimes returned. Check Steam playtime privacy before queuing.")
        else:
            self.status.config(text="Library refreshed. Open Unplayed and click Queue visible to add zero-minute games.")

    def sync_run_button(self):
        action="Stop" if self.running else "Start"
        cards=self.view=="Cards"
        if cards and not self.running and not (self.bridge and self.drops):
            action="Resume" if self.drops else "Fetch cards"
        enabled=cards or self.running or self.selected_only.get() or bool(self.data["pending"])
        blocked=self.loading or self.stopping or self.exiting or not enabled
        self.mode.config(state="disabled" if cards or self.running or self.loading else "normal")
        self.startbtn.light_symbol=self.r.symbols[ICON_NAMES[action],False]
        self.startbtn.config(text="Stopping…" if self.stopping else action,
                             image=self.r.symbols[ICON_NAMES[action],True],
                             state="disabled" if blocked else "normal")

    def toggle_run(self):
        if self.running:
            self.stop()
        elif self.view=="Cards":
            self.start_cards()
        elif self.selected_only.get():
            self.start_selected()
        else:
            self.start()

    def display_progress(self,fraction):
        if self.stopping:
            return
        current=self.processed-self.before_batch+fraction
        pct=100*current/self.batch_size
        if self.jobs and hasattr(self,"batch_seconds"):
            pct=100*(1-self.batch_left/self.batch_seconds)
        if self.jobs:
            pct=min(99.9,pct)
        self.progress.update_target(pct,reset=pct>=100 or (self.jobs and self.batch_seconds<=2))
        overall=100*(self.processed+fraction)/self.total
        if self.processed==self.total:
            amount="100%"
        elif self.total>100:
            amount=f"{min(overall,99.999):.3f}%"
        else:
            amount=f"{min(overall,99.9):.1f}%"
        run_width=len(f"{self.total:,}")
        self.overall.config(text=f"Run {self.processed:>{run_width},}/{self.total:,} · {amount:>7}  ")

    def start_selected(self):
        ids = list(self.tree.selection())
        if not ids:
            return messagebox.showinfo("Select games","Select rows first. Use Ctrl or Shift to select multiple games.")
        self.start(ids)

    def start(self,selection=None):
        d = self.data
        ids = list(d["pending"] if selection is None else selection)
        if self.hide_beta.get():
            ids=[a for a in ids if not self.beta(a)]
            if not ids: self.status.config(text="No eligible games. Check Exclude Betas.")
        if self.exiting or self.running or self.loading or not ids:
            return
        if not self.library_ready(): return
        if self.cfg["shuffle"]:
            random.shuffle(ids)
        self.todo = ids[:self.cfg["limit"] or None]
        self.width = 32 if selection is not None else max(1,min(32,self.cfg["parallel"]))
        chosen = set(self.todo)
        if selection is not None:
            repeats = len(chosen.intersection(d["done"]))
            msg = f"Run {len(chosen)} of {len(ids)} selected games, up to 32 at once?"
            if len(chosen)<len(ids):
                msg += "\nYour per-run limit applies. Increase it in Settings to include all selected games."
            if repeats:
                msg += f"\nThis repeats {repeats} completed games."
            if not messagebox.askyesno("Start selected games",msg):
                return
            d["done"] = [a for a in d["done"] if a not in chosen]
        d["pending"] = self.todo + [a for a in d["pending"] if a not in chosen]
        if not self.save():
            return
        # Fix random durations once per run so the estimate matches the timers.
        self.durations={a:random.randint(self.cfg["low"],self.cfg["high"]) for a in self.todo}
        self.future=sum(max(self.durations[a] for a in self.todo[i:i+self.width])
                        for i in range(0,len(self.todo),self.width))
        self.future+=((len(self.todo)-1)//self.width)*self.cfg["gap"]
        self.start_clock()
        self.estimate=duration(self.future)
        self.running = True
        self.stopping = False
        self.failures = 0
        self.total = len(self.todo)
        self.processed = 0
        self.halt = ""
        self.disconnect_cards()
        self.show("Queue")
        self.launch()

    def library_ready(self):
        if not Path(self.cfg["dll"]).is_file():
            messagebox.showinfo("Choose a library","Select a trusted steam_api64.dll in Settings, then start again.")
            self.settings(); return False
        if self.scanning:
            messagebox.showinfo("Steamworks","DLL search in progress. Try again shortly.")
            return False
        if self.cfg.get("review"):
            if not messagebox.askyesno("Check the detected library","Use this DLL? Only continue if you trust this installation.\n\n"+self.cfg["dll"]):
                self.settings(); return False
            self.cfg["review"] = False
        return True

    def spawn_worker(self,a,duration):
        temp = None
        try:
            temp = tempfile.TemporaryDirectory()
            folder = Path(temp.name)
            with (folder/"worker.log").open("wb") as out:
                proc = subprocess.Popen([sys.executable,"-I",str(Path(__file__).resolve()),"--worker",
                    str(Path(self.cfg["dll"]).resolve()),a,str(duration)],cwd=folder,
                    stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                    env=dict(os.environ,PYTHONIOENCODING="utf-8"))
            self.group.attach(proc)
            self.jobs[a] = dict(temp=temp,folder=folder,proc=proc,seconds=duration,
                                launched=time.monotonic(),began=None)
        except OSError as exc:
            if temp:
                temp.cleanup()
            raise

    def launch(self):
        if self.exiting: return
        self.next = None
        batch,self.todo = self.todo[:self.width],self.todo[self.width:]
        self.future-=max(self.durations[a] for a in batch)
        self.batch_seconds=max(self.durations[a] for a in batch)
        self.batch_left=self.batch_seconds
        self.before_batch=self.processed
        self.batch_size=len(batch)
        self.progress.scope="Game" if self.width==1 else "Batch"
        self.progress.update_target(0,reset=True)
        self.display_progress(0)
        self.status.config(text=f"Starting {len(batch)} game(s)…")
        self.r.update_idletasks()
        for a in batch:
            duration = self.durations[a]
            try:
                self.spawn_worker(a,duration)
            except OSError as exc:
                self.halt = f"Launch failed • {exc}"
                break
        self.refresh()
        self.tree.yview_moveto(0)
        self.poll()

    def poll(self):
        if self.exiting: return
        now = time.monotonic()
        d = self.data
        changed = False
        fraction = 0
        for a,j in list(self.jobs.items()):
            proc,folder = j["proc"],j["folder"]
            code = proc.poll()
            if j["began"] is None and (folder/"ready").exists():
                try: j["began"]=min(now,max(j["launched"],float((folder/"ready").read_text())))
                except (ValueError,OSError): j["began"]=now
            if code is None:
                if self.stopping:
                    if now-self.stop_at>3:
                        proc.kill()
                elif now-j["launched"]>j["seconds"]+35 or (j["began"] is None and now-j["launched"]>30):
                    proc.kill()
                elif j["began"] is not None:
                    left = max(0,j["seconds"]-int(now-j["began"]))
                    fraction += min(1,(now-j["began"])/j["seconds"])
                    if self.tree.exists(a):
                        self.tree.set(a,"Status",f"Running  {left//60}:{left%60:02}")
                continue
            del self.jobs[a]
            if code==0 and (folder/"finished").exists() and (folder/"ready").exists():
                d["pending"].remove(a)
                d["errors"].pop(a,None)
                d["done"].append(a)
                self.failures = 0
            elif not self.stopping:
                try:
                    log = (folder/"worker.log").read_text(encoding="utf-8",errors="replace").strip()
                except OSError:
                    log = ""
                d["errors"][a] = log.splitlines()[-1][:400] if log and "Timer started." not in log.splitlines()[-1] else f"Worker exited early ({code})"
                self.failures += 1
                if code==78 or self.failures>=3:
                    self.halt = "Stopped after errors. Double-click a failed row for details."
            try:
                j["temp"].cleanup()
            except OSError:
                pass
            changed = True
            if not self.stopping or (code==0 and a in d["done"]):
                self.processed += 1
        self.batch_left=max((max(0,j["seconds"]-(now-j["began"])) if j["began"] else j["seconds"] for j in self.jobs.values()),default=0)
        self.display_progress(fraction)
        if changed:
            if not self.save():
                self.halt = "Stopped because progress could not be saved."
            self.refresh()
        if self.jobs:
            remaining=max(max(0,j["seconds"]-int(now-j["began"])) if j["began"] else j["seconds"]
                          for j in self.jobs.values())
            self.estimate=duration(remaining+(0 if self.halt or self.after_batch.get() else self.future))
            self.summary.eta(self.estimate)
            self.active = max(self.jobs,key=lambda a:(self.jobs[a]["began"] or now)+self.jobs[a]["seconds"])
            j = self.jobs[self.active]
            self.began,self.seconds = j["began"],j["seconds"]
            if not self.stopping:
                left = "Connecting…" if self.began is None else f"{duration(self.seconds-int(now-self.began))} left"
                self.status.config(text=f"{len(self.jobs)} active   •   {left}   •   {d['games'][self.active][0][:55]}")
            self.r.after(125,self.poll)
            return
        self.active = None
        if self.stopping:
            return self.finish("Stopped. Interrupted games remain queued.")
        if self.after_batch.get() and self.todo and not self.halt:
            return self.finish("Batch finished. Remaining games stay queued.")
        if self.halt or not self.todo:
            return self.finish(self.halt or "Run finished. Check Completed and Failed for results.")
        self.future-=self.cfg["gap"]
        self.resume_at=time.monotonic()+self.cfg["gap"]
        self.wait_batch()

    def wait_batch(self):
        if self.exiting or not self.running: return
        import math
        ms=max(0,math.ceil((self.resume_at-time.monotonic())*1000))
        left=(ms+999)//1000
        self.estimate=duration(self.future+left)
        self.summary.eta(self.estimate)
        self.status.config(text=f"Next batch in {duration(left)}   •   {len(self.todo)} still to start")
        self.next=self.r.after(min(ms,250),self.launch if ms<=250 else self.wait_batch)

    def finish(self,text):
        if self.started is not None:
            self.elapsed.config(text="Run "+duration(time.monotonic()-self.started))
            self.started=None
        self.after_batch.set(False)
        self.estimate="Idle"
        self.running = self.stopping = False
        self.status.config(text=text)
        self.refresh()

    def stop(self):
        if self.card_scan or self.farming:
            return self.end_cards("Card session stopped. Fetch again to refresh remaining drops.")
        if not self.running or self.stopping:
            return
        if not self.jobs:
            if self.next is not None:
                self.r.after_cancel(self.next)
                self.next=None
            return self.finish("Stopped between batches.")
        self.stopping = True
        self.stop_at = time.monotonic()
        self.status.config(text="Stopping…")
        self.sync_run_button()
        for j in self.jobs.values():
            try:
                (j["folder"]/"stop").touch()
            except OSError:
                j["proc"].kill()

    def close(self):
        if self.exiting or self.confirming:
            return
        self.confirming=True
        try:
            if self.running and not self.stopping:
                detail=("Saved card counts will be available when you reopen the app." if self.farming or self.card_scan
                        else "Unfinished games will stay in your queue.")
                if not messagebox.askyesno("Quit Steam Queue","Quitting will stop the current run. "+detail,parent=self.r):
                    return
        finally:
            self.confirming=False
        self.exiting=True
        self.positions.flush()
        self.r.after_cancel(self.card_timer)
        if self.next is not None:
            self.r.after_cancel(self.next)
            self.next=None
        self.stopping=True
        self.stop_at=time.monotonic()
        self.exit_deadline=time.monotonic()+2
        self.status.config(text="Quitting Steam Queue…")
        for j in self.jobs.values():
            try:
                (j["folder"]/"stop").touch()
            except OSError:
                pass
        self.wait_close()

    def wait_close(self):
        # Independent of the batch timer so a failed poll cannot strand the app.
        if time.monotonic()<self.exit_deadline and any(j["proc"].poll() is None for j in self.jobs.values()):
            self.r.after(60,self.wait_close)
            return
        try:
            self.cleanup_workers()
        finally:
            try:
                if self.tray:
                    self.tray.dispose()
            finally:
                self.r.destroy()

    def cleanup_workers(self):
        self.disconnect_cards()
        self.group.close()
        for job in self.jobs.values():
            proc=job["proc"]
            if proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
        deadline=time.monotonic()+1
        completed=False
        for a,job in list(self.jobs.items()):
            try:
                code=job["proc"].wait(timeout=max(0,deadline-time.monotonic()))
                if code==0 and (job["folder"]/"finished").exists() and a in self.data["pending"]:
                    self.data["pending"].remove(a)
                    self.data["done"].append(a)
                    self.data["errors"].pop(a,None)
                    completed=True
                job["temp"].cleanup()
            except (OSError,subprocess.TimeoutExpired):
                pass
        self.jobs.clear()
        if completed:
            self.save()

    def watch_launch(self,event):
        if self.exiting:
            return
        if ctypes.windll.kernel32.WaitForSingleObject(event,0)==0:
            self.r.deiconify()
            self.r.lift()
            self.r.focus_force()
        self.r.after(400,self.watch_launch,event)


FONT_LICENSE = """Copyright 2011 The Comfortaa Project Authors (https://github.com/alexeiva/comfortaa), with Reserved Font Name "Comfortaa".

This Font Software is licensed under the SIL Open Font License, Version 1.1.
This license is copied below, and is also available with a FAQ at:
http://scripts.sil.org/OFL


-----------------------------------------------------------
SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007
-----------------------------------------------------------

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide
development of collaborative font projects, to support the font creation
efforts of academic and linguistic communities, and to provide a free and
open framework in which fonts may be shared and improved in partnership
with others.

The OFL allows the licensed fonts to be used, studied, modified and
redistributed freely as long as they are not sold by themselves. The
fonts, including any derivative works, can be bundled, embedded, 
redistributed and/or sold with any software provided that any reserved
names are not used by derivative works. The fonts and derivatives,
however, cannot be released under any other type of license. The
requirement for fonts to remain under this license does not apply
to any document created using the fonts or their derivatives.

DEFINITIONS
"Font Software" refers to the set of files released by the Copyright
Holder(s) under this license and clearly marked as such. This may
include source files, build scripts and documentation.

"Reserved Font Name" refers to any names specified as such after the
copyright statement(s).

"Original Version" refers to the collection of Font Software components as
distributed by the Copyright Holder(s).

"Modified Version" refers to any derivative made by adding to, deleting,
or substituting -- in part or in whole -- any of the components of the
Original Version, by changing formats or by porting the Font Software to a
new environment.

"Author" refers to any designer, engineer, programmer, technical
writer or other person who contributed to the Font Software.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining
a copy of the Font Software, to use, study, copy, merge, embed, modify,
redistribute, and sell modified and unmodified copies of the Font
Software, subject to the following conditions:

1) Neither the Font Software nor any of its individual components,
in Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled,
redistributed and/or sold with any software, provided that each copy
contains the above copyright notice and this license. These can be
included either as stand-alone text files, human-readable headers or
in the appropriate machine-readable metadata fields within text or
binary files as long as those fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font
Name(s) unless explicit written permission is granted by the corresponding
Copyright Holder. This restriction only applies to the primary font name as
presented to the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font
Software shall not be used to promote, endorse or advertise any
Modified Version, except to acknowledge the contribution(s) of the
Copyright Holder(s) and the Author(s) or with their explicit written
permission.

5) The Font Software, modified or unmodified, in part or in whole,
must be distributed entirely under this license, and must not be
distributed under any other license. The requirement for fonts to
remain under this license does not apply to any document created
using the Font Software.

TERMINATION
This license becomes null and void if any of the above conditions are
not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT
OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE
COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL
DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM
OTHER DEALINGS IN THE FONT SOFTWARE.
"""
QUICKSAND_LICENSE = """Copyright 2011 The Quicksand Project Authors (https://github.com/andrew-paglinawan/QuicksandFamily), with Reserved Font Name “Quicksand”.

This Font Software is licensed under the SIL Open Font License, Version 1.1.
This license is copied below, and is also available with a FAQ at:
http://scripts.sil.org/OFL


-----------------------------------------------------------
SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007
-----------------------------------------------------------

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide
development of collaborative font projects, to support the font creation
efforts of academic and linguistic communities, and to provide a free and
open framework in which fonts may be shared and improved in partnership
with others.

The OFL allows the licensed fonts to be used, studied, modified and
redistributed freely as long as they are not sold by themselves. The
fonts, including any derivative works, can be bundled, embedded, 
redistributed and/or sold with any software provided that any reserved
names are not used by derivative works. The fonts and derivatives,
however, cannot be released under any other type of license. The
requirement for fonts to remain under this license does not apply
to any document created using the fonts or their derivatives.

DEFINITIONS
"Font Software" refers to the set of files released by the Copyright
Holder(s) under this license and clearly marked as such. This may
include source files, build scripts and documentation.

"Reserved Font Name" refers to any names specified as such after the
copyright statement(s).

"Original Version" refers to the collection of Font Software components as
distributed by the Copyright Holder(s).

"Modified Version" refers to any derivative made by adding to, deleting,
or substituting -- in part or in whole -- any of the components of the
Original Version, by changing formats or by porting the Font Software to a
new environment.

"Author" refers to any designer, engineer, programmer, technical
writer or other person who contributed to the Font Software.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining
a copy of the Font Software, to use, study, copy, merge, embed, modify,
redistribute, and sell modified and unmodified copies of the Font
Software, subject to the following conditions:

1) Neither the Font Software nor any of its individual components,
in Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled,
redistributed and/or sold with any software, provided that each copy
contains the above copyright notice and this license. These can be
included either as stand-alone text files, human-readable headers or
in the appropriate machine-readable metadata fields within text or
binary files as long as those fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font
Name(s) unless explicit written permission is granted by the corresponding
Copyright Holder. This restriction only applies to the primary font name as
presented to the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font
Software shall not be used to promote, endorse or advertise any
Modified Version, except to acknowledge the contribution(s) of the
Copyright Holder(s) and the Author(s) or with their explicit written
permission.

5) The Font Software, modified or unmodified, in part or in whole,
must be distributed entirely under this license, and must not be
distributed under any other license. The requirement for fonts to
remain under this license does not apply to any document created
using the Font Software.

TERMINATION
This license becomes null and void if any of the above conditions are
not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT
OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE
COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL
DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM
OTHER DEALINGS IN THE FONT SOFTWARE.
"""
QUICKSAND = b"""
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
y07JSvIHaP6sh9ubch228idp2cO1GqDvgTX4kOwoOFjLOQ5tocReizkpX8L6RPmyA1123O/obJSQDUhwCUdhlvGEZ6oZ4a6VJcLz
rj1UFc37+7WwjFRh4Kn9hWj2K9fKzqIZwLvaYQY21pXUeanTTfEUXAXUaK2ZWOPvZYvb/Pja0/FKtprtt/Ytn5R0VYA1ifa9jp4D
sjXJxsA36Fxl+5p3O/4gV6Bbbb3s1lwcQlhvcmXZmsStWJMs0LkK6/81PuichfwV/wa/gSrQkL0YeBhYUqBY6LOHBB8tgjrTnIgh
9fWuYl0/B9SSjRyCf2Kdu/+UcyhN5tZNrAeF9g0KQHrqGWecmgUjnZqdnaLf7b18aBPToY47OtTjK9ZwO8+TuTw/xv9nua+Ok+c+
Ow/TmR4peP5wruzT+Dtr1P8fuTw/xz9YoQ/bee7K5XmSkOW+Ouw8itI3m+c5fNmKsbHruT/Xzu/jDxQ8fz5X9mf4oWIfGnv8yE5y
DgqhqeM2hJI9jP4cktKyocwlLBvOe8N+NpJZkKVVRzIPsLSzL144pIYDruQfl9L/s3JcVcsGVkLZfkGb6fg+VLTnWkz/S1m/snmy
e67L6AZ57rfzFOy52s+fz5XN7rkW+B45ee7L5cnuua7kgQdz9P8h/q1dDymqp4gPn8U/WaOeW3N5foqfL/ZHyuahmCiMByJ2Hpun
0L025lKVg7l0b/4cc4TxVifaaw96KKt1CEX+w0VbqRWpEKS6+JyGsmquxZQC3ADrSL1z1XR1VKZV5rp9Zx5fUVMaKvVouqaonXXR
VKVROP11a6Pkr6+oCFHndn9dX2tbaKUkoN8v68rT7/e5+fEM/bt8frMxfHF12nPvzNGV5bFlCnpkma31iDOnwpkM/i1RQBcIpqr9
OAfRVJP3rChH5Y15iCaKiyQ0RLjuAkikRAD/1MM/ypuS4ua/yblN2eT/+V94UyGyocpSultSsaLgx4nEa5Yqp8/C75dV7OCDZsjj
8P6GLE5TqEpbidNUU4DTRAPIRBpKs/sNtEERCtGUbVhBuxwMIPJVi/uQyy3LBn/0YtpIi7uD8+iyyb3zUtFXIl11VPATBVRiLd0N
7VJk3J1+HJqsyvhxQdRpi9+Gm73e9I/wTSUUdxN453FyN9D5u84d90jmJWcsXnLGws7zpVyep0njGnk+lMvzJNmT+YMz5/5QlOdf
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
dCUuSWxLHE68M/FiEkrSJaUltSYdSXoh6Y2kd5MuJ7uStyTfnfxwsj/5qeSTyeeS30seS9GkzE9ZkdKXsjFlR8rngkEQhFKhUegT
dgkPCQeEY8I54WKqITUr1ZHamNqZuj51e+re1P2pR9PK0ualtaQNGBONZuMj6Xx6XHp6+t0ZyRmWDEfG0cymzI7MyzN1M+NmZs3c
PnPvzP0zD2UNZm3PeiDrSNbprPey+ey47FnZZdk12cuye7M3Zd+V/Wj28VnzZ62Y9VROVs7DOYdznsk5Y3rYdNh0Mjcqd2Pujtx7
ch/NfSr3fO6HZmI2mAWzzewyt5gHzLvNe837zUfNZ8wX8ublLcvrzNubtz/v/bzLlibLRsvtlo8tY9Ywa5rVZp1jvdMWbzPZdtv2
2fbbDtmO2U7b3s6vz386/6X8c/nvFZgLSguqC1oKVhVsL7iv4FDBSwXvFlwu1BVmFpYX1hd2FK4t/Evh53aDPd5uss+x19lX2Pvs
u+wPFfFFjxQdKTpedK7ow2K++L7iyyUtJWdLXaVLSttK+0q3lN5d+nCpf3bE7PTZc2bPn906+/Tst2d/WEbKosrMZZev67ju/Tn+
uea5pXOr57bMXTX30NwTc1+f+/bcS+Wq8vhyU3lx+fzyh8sPl58sP1N+ofzTCk1FYoW5Yl7FUxUnK85VXHQUOO50POg46DjuOOtM
dG537nXudx51nnJ5XPWuDtda1y7XSdc51wXXp26NO9G91r3LfZ/7kPsl97se4kn0mD3lniWeAc8Oz4Oeo55TnvOeDytJZVRlZmVx
5f7Ko5VnKi/Mmz9vxby+eVuqVFXxVaaq4qr6quGq7VUPVR2pOj6/YP7g/B/Pf3+BsGDtgk+ry6sPLcxc2LbwTE1BjadmSU1nzdqa
HTV7ax6pOVxzouZszYXasFp77XDtsdqP6+x1vXV76s4villUvqhz0cOLPqxPq++s31d/vMHQ4GlobGhrGGjY1HB7w30N+xsONxxv
ON1IGiMa0xptjY7G+sa2xsHGy4szF9ctvmnxsSWqJXFLWpYcWupZ2rv0fFN300NNJ5sLmjua72q+p/lw8/Hm083nmt9dVr3s4LJP
l89ZPrh8//LDy48vP738zeXvL/98RfqK6hWNK1as2L7i9hV7Vjy0wr/i6RUvrDh7ver6suvnXd9y/UstfEtNy5KW3pZtLXe1PCD/
rIxaeXdreevTXo/3Utvt7Xx7a/uFjiW+Q51NnQe6krt2dZd3H+gJW+Va9eHqjtWbVj/QS3qTe7t7j/R+vsaz5qY1B9d83Gfpu73v
4/6m/t39bw+4BoYHnhn4/AbLDd03PHDDWze8NXh06JmhseHPR3aPXFh707r4dU+tD1vftH77+lc2xMBn7YZjG+0bBzau37hj4wsb
L94o3Dj/xttvPHnj2E1lN2266S83R93cevMjN7+9ybDJvmn9ppOb3tv03uZZm+s3b9p85+anNp/dfGlLzJbqLeu3PLjl1JZLWwu2
Vm/dtvXo1gvb0LZ4+Mzb1gqf27c9tO2Vba/forjFckvvLY/A55VbLm9P3962/b7tT2+/fGvZrd237rn19R1oh2fHrh0f74zYOQc+
vTvv23l459ldul2Zu+p27d714K7Du07temvXx7cpbou/zXLb/Nu6bzt021PsfpkJrUJKdDfiEaG/6EVfg/q79TFQpvfO4vGc8Xto
t7E7c/R/NZQkmoitJZpDieheRitQOOSGEh2C9OgEo3mof5XRKqDfZrQa6H8wWotSMM9oHdDB+3h6dBfkshJtAN3O0AdbK9SgUAR+
n9EYRYjviKQ0QQYugtEcKuYERitQGtfE6BDILTcymof6PYxWAX2Y0WqgX2e0Fs3hLjNah+Yoihmtx4JiLaMNqCBkr7N/YMNgT1f3
sGCzWK1CY7dPWDTS0756yNvXIdQN9q/ytQ8LFSPD3f2DQ0JW9/DwwFBpXl5Xz3D3SJu5vX9NHvAN+tblDni7env6vOu8fXnj7T3e
NT29G7JNwjpgF+p9Q77Btb4OwdPfNyzUeNf4hNPjrK+ax8l6X9dIr3cw32yxWGbXdbo7Zo9fymXXJjRkFUt8g0M9/X2C2OgK9gpR
RaFuXMUrKqhdYNa6devMkj0T5lAjv+RyY3fPkGRVQ3/n8DrvoE+Ait6edl/fENg70tfhGxSGwbMNVdVC7YCvT2KulhhMQlB7q9lq
FkRhrC0V413r7en1tvX6JC96BU/FIsE7XCowpYbaB3sGhofMQz295v7BrrxaT/XVryAn6kcDaAMaRD2oC3WjYSQgyO0Rff+ZgBqh
xgd4ERqB6+1oNRpCXtSHOqCuDtr0wyr0QT1tVQE8w8DfD/VDUM4SpQ2D9CFUivLg0wUyKMcIakNmaNWP1kCtJG8Q5KxDucDtBb5e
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
cKtfcQfsu67HQjp45HKh4O8F/h9S310c
"""
QUICKSAND_BOLD = b"""
eNrcvQmYFEXSMJyZVX1Mz9n3fR8zzH0PNw0zHDKIyCWH3KcIyCKisogsusKqq67ifaGiq6666Lu6qIDruawH3oiKLiAqIoogIivQ
/UdGVWdXzwzqvv/3/M/zfzSVHR0VmRUZERkZedUQSgixQCKTUNuo0wbDL0ro+u7wbRzcNnBQ+bmVFwKqEn4vGTzijFFV761cC7/X
EdJLP3jUmAHfhG/tT0jvBwnRTz1jVE39+KH3NBHSagT6qTMWTFuUauk/EX7PJcRUMGPpklDvXtJUQm/cC/dvmb1ozoKlMy9dRuhN
ywkpdMyZdv4iwJfA/Z38+XPmXzz77iPn/p2Q05cQag3NnTVtJj1v2oOETgUeSPNcQBj6GPrA79fhd2zugiUX/XFOTQ/4/R0hBRvm
nzdj2k2rznyA0AXAr37CgmkXLZIvKTqT0PNPAH1o4bQFswp/WOUkdIkP7u9ddN75SxZM+SRK6G/htufjRYtnLerRPPw8Qu/jz7uP
cFkVEP6vkTCiJzKTCWU6lk8YK2BFAF/N3oL0bZYikhSSSokEdCb4/SlQ/Jv9m0hsF/sMKD5nX0C6j+2D9Ct2FO7+yH6Eu8fYccCc
hPwU8zN8pokMJx8RqW3QsNHENmfxrHNJbP60JQuBC5kzk07Dcwhces1vCrBB85sRHTGSvHNnLV5IumOaxHTIgmmLzyUjMB2H6dQF
5y44l8zFdAmmK6EQhpbR1TfDp3f8luGjA44Mp4SNxEI8JEGqSTPpSwZBHZUy2+DbCGVMput0O7AG1PSI8l34ANHDQ2nNAKIHYlrr
IHp4GK0fovyun0toI0FaCezIQXwgzfb0ekgnYDonfYjQhn1IYYEndyfTyUXkXvI62UOOkJ+oTE20hDqojyZoLW2mvUEzZ6TvYKPT
d4Aeh6aPQ2kH2DDiZqeD9s8E3EhiY2MBNyG9g01Mv8peTn9HdEB5CKhM6p3P+B1ioi64bia92VAyhLWThewsMp3NIpezOWQFu4RM
YCsA9zJZmkPpA8qxQNkXKGcC5TygHACUw4FyAj7pAPB0HJ82IX0EnvQpcDYLuJpDwkCbD7QFhFJX+kvCIN1PH0n/xH+DVVFSDprg
9w5hugcpdgHFEYQ+BR6McOdmUqyhBWut38Yl2PhY0wpiBRmT9PH0tvTR9Pr0/vT7xAa/jqb3pn+EJ/7iP3gySR9L/5T+Kgd7JH0y
nYZyTp4y3wG4fgCKL3Kwu7nfgO+jcOcQfNK/8PSj+PyjCB9Xv492QfcjSED75EPp40oehKGU9K70GizjONT7x2wZXAZIsY8Ukf+D
/zjfXWD3KLwBXzaAToIc/5M+zDmGX1+rNMfVmh+DzwkhhzvSB0CHe9IvqbXaB6Xs7/QA2ynYMWKuYrhMICmTIlUuhfSO9JM5vBoz
ckcNpYE3OVfmCn//Xf27lkaOtQTQj8IHWjJJrwEO1qj6XpN+FzjZln6Ow3C9BJLgNHfkWkpXv9DSu7Ca9A/wpAz8fYf6fYUW9Gn6
X2r+7+FzSNTdpLG53HyHMN9+rmOU4Mls60h/3oH2aPqL9EGwOQ5/l06dUm5fgDwyddnF5cTro9bog/RH8Pv99DNY3pfA99fpnV3r
CC3ul/XHahxc2/XLGxTfDPYET3gOvcXR9GucF7DYn8D7/BoLeAtleSj9ocaqv8tw/zP59qgt8pP/1uY0/0r+i5b6rirXT9DSj2s8
zfGf826kN1wtpB4+BG2X9478l9K7naJVaDwPb2HHOlEcB15OZrXeUS6Kx8rw+avqt+d/6cH2/JKm4J+us8fOyih9oisOuddCP3w8
V6LoiffA9x68/yXvH0RrOamUnD58ip7m6C/7mE6yzHJ6RNWcWoaa7hc9z5r0Do1+3lWlf0Dxlb9gKafWUVkujUpp0/ZMWV6VnvBU
su5050uNDzyK/qVe8ScoreNY1+Od+cN6iXxoycgl+CqFrv5U9VJ6DKGPjrU+Rb5cPjUSOZDVaKY/PFXtTyWFLvC0/JHyrVCrAvIp
xOaUroJrDVzXwLUWrtvgWgcXjEjoI3A9AddGuLbA9RJcryKe0GFwjYRrHFyTYVQwBL5nwjUPotEBiKcUxhl0O1w74doDF4wk6Ldw
HVHLhhiPR8QMYjYG8R+zwOXSlA0jLboUyh6ulr0c7gfgisFVrsK1cDXD1RvxxXQVXcMCLECvoWvxO/P7NroOvx+gT9BH4Hsj3YK/
X6Kv4vdbdCek2+keug9/f0t/okc6f+OHwKWH0RSHLczFvwlNX8ulm67CdCmmKzCtwDSK6fmY3o+pW6FnEs+L6Z8xbWdhQlMnEO6B
aRumFZhOwNSLaRTTczFNYlrFNmFpPH0c06E8TR1GOMlgrJbuifDZmHowjWJ6OpaQQLgC0yBi3JjGeZp6GmEXwo8hXEsbIN3GI/X0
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
rFkPMFwiBkzUAEiE/5y03W2N+Oy+mO0b1nTIn7S9+zpb1EekhMwL1d0+EfCF8Ce8XjElCtXv4hG/iLWyPUPL1oI23JUFDCX9NFCQ
img6p0eHrBa2OQtHebW9bgiC5jUj82E9fFvFo+6xFnyiT9bOBTLEp0IeIIOaCq4ckpcZANR9KdNHLQnBlvZtWu9L24SE5aOmVESM
Wc6Z9xYCsm3NAUtcomwzYndXdwsBTLKvvpolrE5OPpTz+6tHH80J/gdx0u9XsO6gXjBeH1D3x/oXjFclzfNKGma7vBLVwx/Qwx8k
GwzhR/Xwh1V/Zp5aFT9GaZgFO6NM2HcydkbZYq7RzshSPzfZAGcEpkb4MUBSuuxie8gdyHve8wFXLhgTr7jQHwum3O/+wDzgKH3o
Q7wrGRCFL93hFUOZ0Ec/HEkFJN8X79D24JWx/OaKI4w5M1i/E30rQTVoV5vbMGSNdu9Zrel1SE/zYjbv0BN6UHcun822aCdEm+2d
40Sxd27CsYNAnyI0r784vVKzarbSKeDK5X3n9a1rh7E90N83pMrRLVdf6rSrhsuc2z622jHRvWUQZ2F019CygbEhjMIZNmYHVdn6
yDFk66AqKx9pkJVK+AN6eF0mDqqy+BF1/vVhPfwdTFY+otqc3GVIf1QPr8vKQVVWPlKXlXr62/XwOg8fVPnSI3W+pJ71eIC4qICc
UtpVovKUbGcruSaDJ+hIRYQlcjp49xiDFZYTQ9G+fB+wnLovIipL/Zk60hNlv1wvvpVqd9VvyQmb88XvgKaH+6SExfnyg+clgnIy
5ffJHtwHul1C9gTc1R8omJq0fNAGv1Tb4JaF45KleV5Jw/SYW1E9/Kd6+ENUk1XG5U5WZy38aTV8qfNCgNGap3PqTjSCbEf6urIO
0lV3Tta4Dcps2OpHc4BfsS7aazEuTgZ8Y6VoqyOypnVwfXF0V/9ox0DruhZ/WMz6I/tW77gI0wk0F3D8bHCwq2tosPsSvz9TSobi
uY61ncMbihGpo6czkA2ExVjHmXsetzvt0dZcrljM5Vp1rN88o9lvVJr9x4I9UiXNT5U0TCf8bf1dwG5i4QUa/rCK3XTHkthNLVSP
qecFawufVvP8mSHPiwx5PqRiN21eErtJeefzhnd+omI3vXdJ7CblnSv1cjwGvtzAfoDWrRm7San/83r9f6HK7+bwR/EvDHnv1/N+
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
Oc/NOTbntTmvz3k7qytrc9bOrL1ZQtbxrHNZl+Yq56bOzZtbOrdubtfc7XPvnfvI3P1zx+YemXt87ml+iN/D7+fHsnuyt2d/OG/9
vJ55W+Z9qB5TH1Efz3HmvJ9zaf6B+QfnH51/IteS25jbkutbkLNAt8CxYPUC34KdC/YueHLBoQUvLjix4I0F5xd8BI+utDxN3vG8
0zd13HR+4ZaFwwsfXLg3f0/+o/kHNESzRTOseUSzXzOmeUvzoeZKQVxBWsG8Am2BrcBZ0FLgK9hUMFTwcMHj2hytTluh7dNu157W
ni3UFTYUthe+Wnim8FzhBzqki9et072t+1DfrPfpN+mH9Hv0j+oPGHINjxmeMrxgeMmYZswzFhmrjLXGVmPQOGzcZzxsfNl4ynih
CBXFF80qyik6WPRS0cmiN4suFH1cTIoTi9OLdcWO4hdNTaYNpj7T3aZ9pkMlLSVvlzaXXijzl20tu7vs4bLHy4Syw2Uvl9vKV5f3
lG8pf2ARv0izqHSRbZFzUcuijyv6Fqcv1iw+svj44jcWn1/8UWVFZV1lc2VHZbBysHKk8qHKfZVPLYlZkr4kd4lhSeWS5UtWL2ld
4l8ytOSTKkVVclVuVbjqraoPq66Y48xp5g3mC+bLlhjLdAtv0VhKLTaL07LO8qTliOW45bTlrOV9q8PaZG23DlrvtR6wHrOesZ6z
fmBT2tJsGpvD1mLz2TbZhmx7bI/aDtgO2nPsOrvD3mA/aH/JfsZ+wRF0DDkecuxzPOc46TjruFQdV51WvbX61aXKpUuXbl96elnL
sgPL05eHlz9Zk1bTU7O95oGafTVjNcdqTtacrfmwltSm1s6rbajdXHuw9vLNmpv9Nz9586m6rLp1dXfXHax7f4VpRceKJ1acdyY7
m50PO/c7DzqPOU8433RedF6qj6lPq8+pr6tfX++vH6y/t/6x+qfqjzQ4GwYbDjScWpm3snVlcOWhxuTGY43nVzWu+nC1ZrVz9Qur
316TuiZ9TemaqjVL1zjXNK051JTZ1Np0oOmCS+Mqdy11rXa1u4Kura4DrhOuM663mmOak5tnNec2FzVbmuuam5vvbT7W/FrzubXr
1u5fe3bthXVoXdq6nHWGq36euCXnljfW+9a/f+uRlqUtj7dcdg+5L7XFtz3cdr7d3/6+53xHuONM57Guwa6LXqV3oXfQ+4j33Ibl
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
"""
COMFORTAA = b"""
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
TaDfm9GD+DR0Hz4FPYBPRWb0FrKid5AGvYp06DXQmK8jA/o30qJ/IRl6DuyFF5ASvYhU6CUkR8+jEvQbKkUHQaeOolz0PdgoP4Au
+RE0yk9glxxAPdiKJoFtswbsmbW4EmybQrQMF6Pl2IdW4BK0FBehdbgarce1YHfWoQ24Hp2Ma0BDL0Y34qXor3g5+hvY/LfgE9Ct
eBW6GXyAx/Gf0GP4LLQTb0ZPgvx/nrxCXiUvkH+Rl8jL5EUui8sh95NPyZfkY7KPfEF+JN+Sz8jn5APyA/mefEX2k++4OM7O8ZyD
i+cSOAM5RH4BTa/iLCRIfucIB/rlURw6+17ZdiqGF6A/g5y5AyTN8yBf9oJk+Q1z2AqSMQcHcCPuwTNAjpwIkuQ86OObgOueIgS4
pJPsAJl3G8jvXYDfQeDtZuD/jdw53KVgI93F/R1spLe5j7lvuYMyucwsS5Zlyfyyetkk2XTZAtmFss9lP8qCco2cl7vlffJZ8iXy
M+W75K/K35V/Jv9BPqpQK2wKpyJXUaZoUvQoZii2KS5RvKzYrfhFiZV6ZbwyXTlHeYXyeeWbyr3Kr1WlqgbVaaptqktU16vuVO1U
vaB6S/WR6hvV72qVOk6dpi5UV6nb1NPUi9Xr1dvUl6v/qr5XvVP9gsapydWUado0N2r+rZVp+7U7tNdob9M+pN2lfVXn1uXrKnQt
un7dbN3juqA+TV+gr9S36gf0f9JfqL9Kf4v+Af1T+pf1u/Wf6L/XhwxGQ6qhwFBr6DRMNcwznGA41bDVcI/hgOGIUWW0GZ3GucaL
jFcbbzU+aHza+Ipxj/FT4wFToslr8plqTWeatpuuMN1sesi0y/Sq6V3TZ6YfTKNmvTnenG4uMleb28yTzcPm5eb15j+ZLzRfZb7D
/LClyFJtWW95wPKU5WXLbssnlu+t2dYLrFdav7Rl2fy2OlunbYptrm2V7VTbFtsO2zW2W20P2p62vWzbbdtn+9Z20C6zN9s32F+3
f2D/0v4zj3gdP42fz6/iT+X/zF/L73FYHMmOQcewY6XjFMdmx1OONxyjcdo4Ps4V1xS3LW5X3Cvx8vjM+LnxK+LXx2+O35lgSmhP
GEyYm7Ai4eGEXQk/JYQStYmORE+iL7E2sTNxauK8xJWJGxO3J16ReHPifYlPJL6a+GHit4mjSbqkuKS0pIKkyqTzky5Puinp/uSU
5OnJ1yW/n6JLiUvxpOSnlKc0pVwMtuVtKQ+mPJXyUmpyam3qSalPpL6Y+lbqXme8M91Z5Kx2tjsHncPO5c71zs3Oi5zXO+91Pu18
3bnX+bXzNxdxGVwJrnTXJNcFritdf3Pd53rCddid5y53N7l73DPcC91r3Bvd29z3une6n3e/6d7r/snDefo8d3g+TTOlxaVNShtM
W5t2Rtpf0z5I+zTtQNqR9KnpD6R/nP5t+sGMkoy6jEUZJ2ScnHF6xl8z7sx4MGNnxs9e5O33Dnkv8f7D+3OmP3NB5iWZL2bpsvqy
Ls+6PuvH7Kbsruxp2cPZd2SP5tTkbM95PTc/tzR3Ue6a3EfzHHmn5+3KN+dPz78q/98FnoKcgtKCMwteK1QXmguTCxcXri08o3Bb
4SWF7xV+XvhjYbBIU8QXTS2aV3RC0alFW4seKXq26OWiN4veL84sXl789+J/Fn9V/EPxQZ/cZ/LN8j3se9L3ou/tEm2Jo6S+5OSS
W0vuLXm05OmSF0pe9/N+l3+Jf7X/Fv+3pS2lt5e+F9AFOgLbA8+X6cpsZcNld5U9WvZs2b/K48tXlt9RHqyor7i44sqK1ypRZXPl
1VW4qqZqW9XL1Ybq+upt1RdVv1Jjq5lVs6BmRc0pNU/XvFzzTs1/ar6qza4tra2v7aqdWjtSe2XtzbX31u6sfb7OWZdbV1JXVTdU
N1K3tO6cuh11V9TdUHdb3a91wXpFfV69v766fmP92fW3199fv7/+x/pDDVMaZjfc1nC4UdFoaUxpzG70N9Y3djVOa5zfeH+TumlR
0/VNXza3NO9ofrlF1uJtKWgZabm+5YXW3NaS1uWta1sfbR1ty2mb0XZT23/as9u3t1/eflP7Pe2Ptz/X/u/2D9u/av+lA3foO/o6
zuq4tePLztrOtZ0Pd/7aldJ1atfOrm8nlU5aPemSSQ9POtBd2b2se0v3Zd1/6364+7nud7o/7/61R9dT0FPR09yzvuf6nhd77b0j
vet7L+n9vPfHvml9c/s29V3Xd0vf630H+/P6h/s399/a/3T/C/0f9f8+YBqIGygcqBqYObBo4PqBdwcOTiaT3ZMXTb5/8p5BNJg7
2Dy4bHDH4BWDfxX+TyFTeqc8MtUxddPUvdM6pp0+7YnpudNvmf7b0Mqhf85QzrDMGJxxx4yDM+fMfHbm4Vlds66f9fNs0+ye2VNn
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
02G5gaSTy0B+rlJlKEWEinypTRj32kU9xga3aNPGp40XnHIzRr/HRX7kTrNNLfesO+X+3qbphwCvK6Em25iUppwTqoih9JxQgPHL
49UAEmGmGyNjpsZp8bgMXms8bvNpXXd/WSzHct2dBeT03JjZkuec55v6in+J1RT98paYy9CN+EnSCHhu4fJBBASiSFDtwbWyR1W/
0etlOYV06nJhCBGZNS+4xplmLUzDaUFrmtNhDZb2FxYabEZXmjXoJWkFEGi06wtKNpQWW69ML03PKEnPKE1PL70xHSIXlGwsLbQ6
nWnm4gxBDmr1aU6XNa9kU0mhzeFM1+mK0jxBywjEzyjNyChLTyvLoC2lePowKRaWwSiofa4TOIDPJRVVkkc1FiQUG+mq5MwlyIqG
rQud0OesaTrXlliopwyv7OvYXjd/pK12ZZPTqLVZsgyu7pZFfVkLYxP7g23rysx2u5luJMltKRUzNBqrraTGP7+8aY3FWN9XP++0
cn9drpilN5isgVrcNN/fWG6SJtbX9NZlrrFbhbNt8HfsK1Y7nb8ugyINASf0sDNQYtw6iAo+78GSYloiKeicYom+ZMFEa/OujmBn
g9Nltztxy+74e8zY6t2UOv4r1FtR0RsKLa2oWNrItmuK1N3Xupsey+ctzXqb7ouNn9W1q2Uf1bNwipLzoYplNeyDUM2yCvyCJIoS
vegcb9r0UcHELHs3KifLfvm+MAPq/Jmbxo1ftj9Mvc9MfL7FFPU9zNhyBfWbvmSXwH6nCI3QKjpvpYcp0f1xiiyO/wS8I5gcOURS
tksnRwwJSd8VZIYzcCFlJ4VHKL4P76P+fWz4cAj/nN4y36aM53Ampa7xLqo1CqN58ojgUO3sJ3Z3zdgykLogpM5KPibKzTT9ZlnE
f6IMML5MWaWL//ohGv4QDFwnmbYz5ir6b9Fc91JnUmKrJ03TB4GyXcQ5Rs//kWdEguGU4Qr+eoKD6L5MXWr0oQMPdjM7JI9KMnln
ghZl4tjNsrR1qyRv/5K1OS7+hjZ5twSla5k+Ss6Alkl1+yNoWWKNRR9UpryBECibWJqIoCKYwe+Z8YTVySTP8VtctnSMNBVWHljQ
vGZheWuZaMix2/QmuW3tMwRZ7HZLnLkpfpyxeKLZHSrNy89dt6K936PPsDlt+pxLBE/V6oaSRZkGc1t1cwx7izw2k96QLeZGA/FH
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
VgXBqiBYFQSrgmBVkK7GiDxy0tENJ0Y3iNENdjO6YUTtyYg9OUJ+jFBQROuIXdhj0Mu1PJ6GLj4PbAJeQ++/i/cdwF+Bk0XwDai/
ERqqF1oqRkjCWEgF/Nr/vx78xHrwY/A6uebj670r4Qkz8D4PKzQef4Mhifg7hBk6qPJ8Y3wRVmaLsDJbhBXYIqzAFmEFtkjwnI+P
DavEkFjr8XXeHWA5P3pJ3Iu53XfSaL2Jr2jA/gDYHwD7A2B/AOwPgP0BsD8A9gfA/gDYHwD7A2B/AOwPgP0BsD8A9gfA/gDYHwD7
A2B/AOwPgP0BsD8A9gfA/gDYHwD7A2B/AOwPgP0BsD8A9gfA/gDYHwD7A2B/AOwPgP0BsD8A9gfA/gDYHwD7A2B/4BRRegD8kMEP
GfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEP
GfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEP
GfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEPGfyQwQ8Z/JDBDxn8kMEP
GfyQwQ8Z/JDBDxkRuIwIXEYELiMClxGBy4jAZUTgMiJwGRG4jAhcRgQuIwKXEYHLiMBlROAyInAZEbiMCFxGBC4jApcRgcuIwGUo
dQBKHYBSBxIReABqHYBS83sqASh0AAodgEIHwFEZHJXBURkclcFRGZG3jMhbRuQtg68y+CqDrzIibxmRt4zIW0bkLSPylsFhGRyW
wWEZHJbBYRkclsFhGZG3jMhbBpdlcFkGlyvZBcBkKP4leL8c71cB18KWE7y+BTzlEfitUPaFsG8TkbgXHJfB1KVgqox1tgyuy2Bs
BdbZMljrZ2UotxL2KhyzEWx9Htgk1t4nuzOzAbqwAbqwAbNKANogY2YJJKJ1GTNMADNMgN+1QaQuY3YJYHYJ0Mz/OgXgTH8Z6+1K
4BXgVeA14HWxBvdCAbxQAC8UwAsF8EIBvFAALxTACwXwQgG8UAAvFMALBfBCAbxQAC8UwAsF8EIBvFAALxTACwXwQgG8UAAvFMAL
BfBCAbxQAC8UwAsF8EIBvFAALxTACwXwQgG8UAAvFMALBfBCAbxQAC8UwAsF8EIBvFAALxTACwXwQgG8UAAvFMALBfBCAbxQAC8U
wAsF8EIBvFAALxTACwXwQgG8UAAvFMALBfBCAbxQAC8UwAsF8NKcuI/2BgqBIqAY6AP0BfoBJSjTHxgADAQGAYOBIcBpwFDgdGAY
cAYwHDgTGAGcBYwEzgZGAecAo4ExwFhgHDAeOBeYAJwHTATOBy4ALsT5JwM/Ay4GLgEuBS4DrkPkPAuYDcwB5gLXA4h8oR6VUI9K
qEcl1KMS6lEJ9aiEelRCPSqhHpVQj0qoRyXUoxLqUQn1qIR6VB6nHknlQCzWrXocRTrGiFajPTVALVAHYHygKF4oiheK4oWiVEJR
KqEolbQN+VEgBsQx32JcGMU7xoRp8K7HuwmKYAYsgBVpNrzbASdsN/Iz8d4T773wngdg/BjGj2HsGMYOauRlA/GO8YEieaFIXiiS
F4pUCUWqhCJ5oUheNhZlxgHo94QqeYUqKfcC+H2AANQnAPXxQnkqoDpeqIwXKlPBKnDcxvhMKM1MKM1MKI0XSuOF0nihNF4ojRdK
44XSzITSzITSzEwojVcoDXigqkyDuCfghdJUJpWGbP+vuyPI7/xtj/ugKD4oig+K4oOi+KAoPiiKD4rig6L4oCg+KIoPiuKDovig
KD4oig+K4oOi+KAoPiiKD4rig6L4oCg+KIoPiuKDovigKD4oig+K4oOi+KAoPiiKD4rig6L4oCg+KIoPiuKDovigKD4oig+K4oOi
+KAoPiiKD4rig6L4oCg+KIoPiuKDovigKD4oig+K4oOi+KAoPiiKD4rig6L4oCg+wr2XAPBcKIoPiuKDovigKFwxfFAMHxTDB8Xw
QTF8UAwfFMMHxfBBMXxQDB8UwwfF8EExfFAMHxTDB8XwQTF8UAwfFMMHxfBBMXxQDB8UwwfF8EExfFAMHxTDB8XwQTF8UAwfFMN3
3N23znfeut5x4yz1gaU+sNQHlnImchZyBnKWcYZxJnEW+cAiH1jkA4t8YI8P7PGpd9I4WxYIpvD1tk/cC/8l3u8C+L1w5Y6Z7zvu
lvnE3TKMpXqnrEl8PqPcIXPiDEFxX+42Ee0H/iH+8bmCifbyGbbp/8/l/8fm8p9yrv5Pmo9PMf+K+ZbPtSfOs8k5ls+vfG7lc+h3
zZ/dz5sVYFfFTzZvUnYlIcQg7jPxe0z3QDMeg70T5XcBmGEYn2HuBmMCYEwAjAmAMQEwJgDGBMCYABgTAGMCYEwAjAmAMQEwJgDG
BMCYABgTAGMCYEwAjAmAMQEwJgDGBMCYABgTAGMCYEwAjAmAMQEwJgDGBMCYABgTAGMCYEwAjAmAMQEwJgDGBMCYABgTAGMCYEwA
jAmAMQEwJgDGBMCYABgTAGOgYUAYiADNQAvQCrQBUaAdiMEzCEABBkiABtACJUB/YAAwEBgEDAaGAKcBQ4HTgWHAGcBw4ExgBHAW
AKUEYwJgTACMCYAxATAmAMYEwJgAGBMAYwJgTACMCYAxATAmAMbwtWcAnhqApwbgqQF4agDeGYB3BuCdAXhiAJ4YgCcG4IkBeGIA
nhiAJwbggQF4YACjvIFBcRPzD78fxL0uIGYIqCpGn98T4t7DPQfq+v/vCv4fuCvIR33GCXf3N0Jbngc2Ae8CO4C/Asm7fgauC+Ko
20+iCBLqXYo9P+OfK1vgV0ERdSAmFncINyL3eeAFUsxeBDaJ+whLcaalONNScXyFerxZnEv5noByn/KXJ2+l0KtFp2ydDiVWityd
wC7xvRblTPrjWvqLRGvvElFXkBih0H6osx+lKlCqAqUqUKoiocwVKFWBqIjrODRcWGFYYVxPx2ellUQDtd8Apd/Abofq3oOIwy5S
eGmeiiNwBh/0P5j4/kxQlFwM+xfiM1QlIsSRIhpchbbtRARWhQisChFYFSKwKkRgVYjAqhCBVSECq0IEVoUIrAoRWBUisCpEYFWI
wKoQgVUhAqtCBFaFCKwKEVgVIrAqRGBViMCqEIFVIQKrQgRWhQisChFYFSKwKkRgVYjAqhCBVSECq0IEVoUIrAoRWBUisCpEYFWI
wKoQgVUhAqtCBFaFCKwKEVgVIjB+35R/RrmBVAKvAK8CrwGvA9vRZ37gL8C7wP8CO4C/AjuB94BdwPtAAPgbsBv4ANgDfAh8BHwM
fAJ8CgSBvwOfAZ8De4EvgH3AfuAAUAV8BXwNfAMcBA4Bh4FvgSPAUSAEHAOqgRqgFqgD6oEGoBFoAsJABGgGWoBWoA2IAu1ALB6G
soShLGEoSxjKEoayhKEsYShLGMoShrKEoSxhKEsYyhKGsoShLGEoSxjKEoayhKEsYShLGMoShrKEoSxhKEsYyhKGsoShLGEoSxjK
EoayhKEsYShLGMoShrKEoSxhKEsYyhKGsoQRKVUhUqpCpMTveVYhUqqi78Y3IFKqQqRUhUipCpFSFSKlKnpUfBcoDCUKQ4nCUKIw
lCgMJQpDicJQojCUKAwlCkOJwlCiMJQoDCUKQ4nCUKIwlCic+HyCr4WqEt9Jq2LTsM+VYAbe54u1URgsCIMFYbAgDBaEwYAwWw3G
PQaW7MUxGFNEN/zeYxjRTRWiG/754wZENVUS54QkzsBrvxIxMFeaIJuOPc4DhlasxNlXgqO3C7Z1sN/a5fsO/LsO/HsOnb/jABaI
7zckvtdAtDjKh6N8QhGnAzdA35i4Wlwlj7Gwr0/uq5/MdNJjYkOuLxEd+kR0eCVxo1QIZ+fq4BNapuiQL6lDOLuPWOnU+MtdYsvv
iCtJyj8zFuLaluKopdDL7/rEciM0lxXk8G9AF7r7jSbnkTHkH/97XbyuOmWZ2h9eLUaJwCP+qb+4n9fyg44IKUjsBeNcD4WVaJPp
xNLdtfvkJZR6Ou0HvrMPFiXeg99dvts6fN9xDv/3acHJrg/7ld9jFPzkR/z7oWP6D5whlBw3pefjlXz7gXUcVz5egfn1B/rhCV4p
f1cfKJ568vb8sH473lOhaj/R36la/eP61XeNgkjZcFzvmKDbJ/65f9QWeOMB+I5X8aYEk03KO1IfAbtndsNJtBIzwQ/QiFOyNyhY
UJW4blNCEav+ETX6cXwAEcS/1wcrMAo+bH61NW7FB6AUXBv8YhTCXRXgx2ppPNwxBscrijJ2x4/Ej8HWDv4nvK3qx9fgH+Y/8VCX
Ht5w8nn43+OX4EaQ/KR/34Pnph/1fIEuM9OGf/s1+47vAWz/FM/iK3+IWnYbx1X+O660+3PjL+cn8DsZmrgI2icLdfKqqlQlRmQR
tg2Kt3TM0jhi6T8f1f9Tfzk/Lhe6xPeV36mQPy4bv1N9+Mz0nX/F/2yU1HG16JOq79u27xt1nXrmUcofl246vuzxK5j/hr9/VWR7
sr4Fj0Od8xN7vu4jmOTIxoP/6pk3uRLDe9V3RR6nmof+PXPUTx0L/HSR0I/khaHu177frQadS8V9ncfhhHVs4D+mD7yJNVRlt/eJ
vIkVXui71zvHc/af/PsX3c376VpwqmgjPoD8H/zreh/oh0a3/xF/38cPXv9xNPFffR/pv5iNP+yv+D+5DzAvhONBNRIwnegD/67Z
+6QtCP83+MHx95v+NX0WLwCGJ+N2bnWevXkuf40PF1vBTxWd/2tVQ53VfSePkX7Umf/7R2nBf1cLTh25J7xjkfiEzHf85yP/cg+o
6mjbf+zs0e2K7Sc4d+A/tz++Xwt/jPsH3/E5a/i/MEL7UWf7eMXJeyixGpr5z/vh8WqSqNf3/fXrx/jc49+5Rv9Ozw7+ZzHxP6FF
//wY/uvnxh/aS6e4axbsRp0YuUw8wZSQ80gF3teQZ8kj5HlymDxDjlAD2U8zaB8Sp/3oldROZ1CZnkNvpQ/QyfRBbDfRh7HJ/Bml
9Ga6Bts8+jh9gf6c/p6+TO+hr2Aro69hK+fPKKXL+TNK6b10K30HdfixPUjfxfYQf1IpatpFA3Q13U330EfpR9jW0k/oV/TX9BC2
39Fv6TG6gdbTMH2RNtMoraQxZqRvMDMz03eYlVnpNv4cU7qduZiH+lk6S6f/y3+Vje5gOSyH7mS5LJe+xwpZMd3F+rK+9G+shA2n
u9kINoZ+wcaxc+k37Dx2Hj3Mn65Hv2WT2WR6jD9jj1bzX1qjtWwam0nr2Ww2l7axG9gNaMFCtojG2WJsjN2FTWIPYdOw1ayCadka
9mtmEM/bs7BN2GzsZfYaS2F/wOZmb7HtzMPeZbxlu7D1Zn/DVsg+wFYknsBXzD7F1lf8ulk//lRU1p8/FZUNYlXYBoun8g1hh1g1
G8pqsY1kDayJnc0i2EZLeknPxkg5Ug4by5/Tx8bxXwVj52LU+TMWM4hO/J6ZlmSLrQfJIwaSj42RAmxa0hsbI4VkBOyzsPUhI8kY
lOFPXzSK5y9ayDRyNfGQuaQMJcuxacWzFHuQ+7AxsgJrmTTyIHzLCd9ag5THyOMknayHnxnhZy/h9WWsemzkDWy9yWayhZjJn8k2
0otsF638guwjevIl4b/gu598Q6zkoHia7iFsEvz0MOwjpB1lYtgkEsfWn/JfPM6gOngwhQdnkTyaTXOIm/akBcSuPne3H15L6PlE
ohfQC4ie/z4k7IvoRUifTC8jWXQKvZK44PczSQ69jspEA+9fjNdf0CXERO+md5NMupTeRxx0Bb2f5MOrH8DZwQ2cBdzAK39+r45z
g2SDG08QLfVSL7HQJ+mTSOG/xmihv6W/RZkNdANhdCPdSHrQ5+nzxAAmvUDSwaXfI/0l+hLpDf68RZzUR33I/SP9I9K30C3ECEZt
hQ1GoQwYRWzi2b/Z/EmSqH833Y3yH9A9xEw/pZ8i5e/0M5zxc7oX7fmCfoFj99F9SP+Sfomj+O8rMnqEHsHrUXoUtYXE04OP0WPo
n3pajx5ooE3osTANoweaaStS2mgUPRyjcaJh/OGsEqMMAwFeMNjYiBW80CBFy3TExPRMj3QDM5BMZmRGHAUm4xVMxit/IrEGTHYR
/sxLN471MA/Kg9UkTzyjWGJZLAtlwG3UAG6jzkJWRNxgjfKk4r44qoSVIL0/G4CSA9lApA9ig4gd3BmMo4awIUg/jQ1F+ulsGNGz
M9gZqHk4G47cEews5I5kZyNlFBuNesawMUgZx8bhdTwbj6POBZ9MXDVIT6jG+WQou4BdAPtCdiEpYJPYJHIm1xGSCx25mJzOLmGX
IHcKm4Jc/szkXGjKNHIGu5JdSYaz6Ww6KWRXsauQzp+ffBq7ml1NhrFr2DWkL7uWXYtjZ7KZOHY2m40yc9gclJ/L5iIXegR7IVuI
HriN3UZGskVsEdoJbSLncm0iY7g2kQnQptVkPHuEPULGQaUqyFnQqTVkLHuMPUZGs7VsLRkB3fo1OZsrF0nlyoXXl9nLZBSrZJXk
HP7kUJICJXuN9ONaRkqgZW8hxcd8pIj9kf2RFLO32duw/8T+BHsL2wL7z+zPsLey7Sj5Lvsr6tzJdpIhXPvwCu0jA7j24RXaRwZz
7UNJaB8ZBO3bSwzsC/YFxnQf2webPx3ayXUQ9tfsa9JHPCnaIJ4UbWGH2WEykH3LviUedoQdIUYWYiH4Ev/9xx5cK5HbwBqITTxH
2gzVbMK5oJukhOsm6SeebMod+U9QGPiZ0EcmFJAJBcyB6pXDVpSOa5y1k8aZoHEvQWG5upmFutmEuhmFuqVD3fah3v3QLCo0yy00
i1IjTQevuGZl0RxolgS16ofXEiiU8pRwSWiTJLTJLrQpFdq0GEzmqmQQquQQqmQRqpQNVXoY9a+mj0ATuR5phAbZhO5oErrDFYcJ
xTF1UhwbfYO+gZQ/0D+gJFcfq1AfRXdy6J/pn5G7jW7DK1cfm3j+OBMaZKZ/pX9FyvvQIJPQICY0yCg0yAYN+hx1dqiPrYvumBO6
U03rhO40weaK4xCKoxWKIwnFkYTiUKE4klCcQqE4VCiOJBTHIBSHCsVxMBOzEK3QGgmzsg02VxwtczInkYTu2IXuUP77rtAFrjtZ
Cd3hiuNIPCGd645BPCddYvksH+m9WSHsYtYHr1yDqNAgg1AfSeiOI6E4w6A1VGiNQ2iNVmgNFVpj4L//ivJcXwxCX9KEsqQJTRks
NKWnUJM0oSaDhJr0FGrSX6jJAKEmvYSa9BQ6UiIUJA0KMgsc6FCQgUJBcoWC9BLPas9jN7ObwdV5bB44w5/b3ls8t72ILWALoAv8
6e2ZQmVOFypTyG5nt6M8f567i93B7oCW8ae6S/xXZZGyhC2BHvEnvHvYUrYUKcvYMtilrBS8LWPLUdu9bAVSVrKVyP0V+xXS72f3
oyUPsAdw9lVsFc7O9Ws0e5g9DMXkKnaOULFRQsWGskfZo1BMrmVnCS0bIbRsiNCyYULLnPxXaKGeXNGcQtHO7KRl+ao2vYvcHVAo
p1CofkKh+glV6iuUiAklokKJmFAiKzvADiCF6xETSsSE7uiEypiFyhgVlRH6ki/ZJfibojJSnpRHMqQCqQBRmfIoeUQuiK7y4OWb
oP3Kc+ovTDynPkM8pz4LqWPU6H0G3vnvD1wlfn9gpvj9gXvE7w8sE78/8KD4/YEv+e8PUA///QGayuMgKE0/ej6UBspCz+a/P0BH
8d8fwB6P6u/kvzxA7+K/PABFeQ5asZL/8gAU5SVE+KtFVF8hovpHOfNR7n+xrRfx/BMinvfyXx6gT4vfYn6b//IA3QKu6uhf+S8P
IPbmEfse/ssD9EPOLvp3ziv6GWcU/Zz/8gAi8yJWRPfxXx6gX/JfHqAH+C8P0HbxC8gS93vw+wpsOvEUbD2fORFRXAvfNolfP7Zz
nwaz4cc4E/wYzIYHI6KAv4Lf8FSWxr0TLC+Fp2WISLu3iLSL+ViyPnxWQQuOItLux39/AGzGiLJB/PcHwOh8QvrbgUygABgKjAIm
JzAFmA7MAeYDdwBlwAZgFaEDQ4T12wHsAeBd/Q4ikn0I77VAGB6xDtiIsmsJQVnluCQqAV8CWN31/wjHeklx/339K6COhJ5FTH3G
8mfiL4P7YAzOGuDug7gnD8cWlRWtJMQTTlqpJtUindNS5wvLrablqFaxao1UrSGd0xLHTlDTLlat6ao1J2nlbVKtDeqxd6jlylRr
lWqt7XxEIu0Z1XpBtV5Xy20G3uXL39QtSasoF+grbnZ9AhwUuQHVCiYtnpsq1tipITU3nLTS0Fdp6KW0nE4W6SbtI5ytosgLu1i1
hqjWSNWaqloTOqeleYU1U02TVWuRai1VrZWqVaFaH6m1bFDTKlXLp1o7Ox+RsPap1mGgml95Hw7xOVdao2rFkla6IWnxcuniV1TS
s5NpedwjeCsqO6z0QjUNre9zaRH6N32Yao1WrQtUa0rS6lWtpl2TtHgt6TeKtIVq7hLVuk+1Vnc+IpG2Xq25GelMtP6FpFUEfhdN
S1rp4hO89D3pe9P5kbXpW1Rrz3HWjuPTimbh+BtFDw0AxCdh6a1JK0OTtHhuhk2kpSfTiiYWbS3aXfRJ0f6MN1UrT7WGqVZJ57SM
JcIaraZdoFpTVOuapJVfrKbdqFoLkxZvQaK++9Tc1Z1zT2zfqY/I2KZa61XrOdV6qWvN3fZBRy27khaUEGN5Qq8dISQzXfTpJ6q1
X7WQm9HIrUxNMi3TlrR6QT167RZpeapVkrR4buYwkTb6uLQLxFhy/+Oet7rDypzSOS3zGtW6UeQezNJk2bJw5sz1qrVQtZao1n2q
tVq1cGzmC8J6XU3b0jm3S82nPqJVtXao1h7V2ttNzbVdj81Cr2WV8N7Ih6Lni/9lkzVMtSao1sWqNT1pFWEmLbpD9CRn6HMid45q
zU9aRbVJi5fLEt+RyVqplqtQLa9qbVCPxUxeNEqkbVatraq1M2kVgvvFCwqhjDmbVWtq0sr6qHNazlaRtk/NPaxa9Umrx53qEbJq
zeycptSSs0hNW6paD6nWuqRVOF61JqvH7lTLdbRPbUtOfecjEu2LJq1sXdLqOSpp9cZM3PsZkZuqWoXZg7JHZI/Pnly8DeV28b7K
nqZas5IWz82eJ9KWqLmrklahL3ttYSD7mewXurN6Y57u/XpvzOXZPtXaqVofqdZh1drXOa3HUGHVq2nRpNVDp1p21cpUrb5Ji7dA
qaXHKDV3ompdqlozOh+RSLtetRbACvZGdNH3WWBT0q/yN3KLe45icd9IpMlq2nLVeihp9R4EjADGd1g91iWtAvCjYGUBvL/HTtV6
VrU2qdZm1dra9YiOWrjV4yORu08td1i16pOW8ifSol1rydGpaWBjgfgUL8euWpmqhXkwp0C1xDzYe3Lvab2hk70XHm/ljD0+rQBR
R4H433u8gtx13MqdpFoDkhbPzZkk0h5KphVOLp5ZvKD4zuL7czar1lTVklVrZue0nK3CWqSmLVWth1RrXdIqHK+mPatam9TcyWp9
O9Xcjzrnnti+Ux/Rc5Satk+1DqtWfTc1R3um9szt2bfn0J461VJr6amWK0L8UqwpthWnF/oK/YWBwn2Fh3si+uq5nvdkz2mqdaNq
8dwlwrpPTVudtAowGxRcLNKeU63XkxbP7blFpO04Lm2PSAvnkp57MYruk1oHk1auiVsFpHBQ7rrCEdw3VKtAtQao1nDVGpu0CnOT
lqhlBrfy96jlrj8u94RznPqI3IdUa4Fq3ameN7Wbmpd3cyx4nqvoCyLaIhHH5m5Wra2qtVO1PkpaBVixFAwRFlaBvTJF7j7VOpy0
CmclLV4ut17kRpNpvXRquWlqml21QL1eIkrrNUC1RqnWxKTVseLrWL/lz1cUJv+OXrOSVt7u5Iql10LVWpK08lRVyrOgtEacQ/0O
XidrrVouNfGe22tD0uqI4PMuVtKKKjtizI64s2N92RH19dqsnkO1OqKbPPHthfzp+XN6va2WU+POjvp6fQZ8LY5Y2XUt1LF26WhV
R191XHnHteUNSlijO66oU+sTMVfe9A6ro6WdrDmijkV5Szta1anHO8pt6OYegLpS7xjBvM/UY79WrcZk6/NtybT8dNUq7rpKyB+i
5o5UrQmqdXGyVR09lF+mjkxHLWrM2hEjFSa8pPCZ/HVJq2MW7/1CcrbPf1O1tqlRgXqOAjCl0KLMQoUYhySnFYsrQ8Lam2hfOP9g
0upQ6o6vTHZocUcc1mkeVP+3XCdL5XnvBAMKVxWofdWhxZ3qQ2ReIEa7U1RwR9f5vGBzwdaCnQUfFezr1NLDiXrriyyJFqd29EFv
nZLWO7XjbMm/3oUd7etkdcQ+HbGA2rsd5TqN2/iucWzHaIl4TcRmvevVWtT2cd1VxoMrf8Ia33XmLJyWPLZwlmotVK0laqtUHyp8
Qc1V59AOze7oK0K6KqFIE5zpWMWItA3Ha5Ngs+Blp3sZ3dyPQEoXNeu0hlXXYB3K1dGqjrZ0tKDjvJ1qVmvp1Cp1/Vb8lPqVtI2q
9aZqqZwuvrhrDFKssrt4TTdHFHeT1nHEyG7S1HN0qu/U7VO1s8OLO6Wp3wzsuJfWB+zsk3P8KHTq+w4L64o+8042Hn1eAt7sg3MS
iT4ivaO9IO11WDM1vxJ3vmBJbxCS9plI+yPSyoR1ANZKYd0A6yFYKzRr0ralr4e1Vdqcfn/aQyL3ceR6YZVrHjbp0jeKtBXiThi3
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
ZnOr0fVNvcf1TddcXrNSSwyeebTnwUJ9pF2jpMDLUOuh3tWZuG5HI3wVfkm4YvHWtBpZ7LsV0dDIe7PZGk/MDEldjUknlmw21yau
rzataz38XLwX61K7u4p/5k/xd87BRmfXXGhRZmIdpcRPbhFJg3m/uOHGRVR5cmoqKcTqe5Qy+1F+V0m5ZcQf9cDvSL2dnBmpJNbz
iq1h01Rby95W51j+qk3Orp7LXa/0fbFoFp9l1TmciSgEKxnRBpxNPYsIAvDK03SUKTlUT9EafmZE5Bhbfl5EElrlGGrqvFbQHRFz
OdHx/zH7KHmf/J1UkWrSitqcNIcW0dPoOfRCxIWz6S30LrqCPkqfpi/SP9Dt9G/0S3qU/Yxdzf4o5UmDELNOkqZLN0rPSPUaorFo
LtJcpblJ8wvNvZpHNc9qKjVbNLs0n2kOa8JajdapzdUO0I7UXqi9UvuYLkNXpDtdN053ie5a3W90L+v+pPtSP1J/gX6a/nr9In2Z
frX+Kf0mvU+/Q/+J/mt9vWGYYbxhlWG94X8NHxu+MtQZ2o1TjM8a9xurjVGT0bTYVGb6wPSF6aCpxtRm1ptd5p7mfuYzzOPMl5ln
m28x32VeYX7U/Fvza+bt5g/NX5lrzG0WvcVlmWNZaFlqechqs06xPmMz2Gba5tuW2O63rbNtSMlLGZQyKmVSyvSUG1Oa7FfZV9nX
2zfaX7dvczCH3ZHjKHGMcEx0THXMcSx0LHM87HjK8XvH2473HH93HHI0OTVOpzPXeZnzeecbzi3Onc5PXMWuG1y3u8pdj7iecm1y
+Vw7XJ+4ne5c9wD3SPcq93r3Rvdm91/cH7oPuGvc7R6zJ8NT7BnmGe+51DPTM9+zxHO/Z51ng+d1zzbPbk+Vpzb1qdRNaSRtatqc
tIVpy9IeSvOm1aeXpz+SHsuYnnFjxuKM5RkVGc9kvJzxp4ydGcGMgxmNmSzTnpmTWZI5InNi5tTMOZlbs+xZ92ety9qQ9XrWtqzd
2edkX5R9VfZN2Q9ne7MjPSb3mNHjpR5v93ivx997HMoZm3NpzpqcDTmv52zLifSc3vO5nq/2jOYOyi3PfST36dzf96K9Snt93Our
XnW9Ynk35/0i7w95f8n7MO9AXk1eLN+Sn5lfnD8sf3z+1Pwb8xfnL8+vyH8m/9V8f/4n+YfzWwsMBakFBQVDCp4tqCzYUrC79/W9
Xy10Fc4t3Fi4udBfuKdwf2F10eyiW4uWFq0qerzof4r7FV9T/GKflD49+vTrc2af1X2e6rOpj6/Pjj6fIMis70v62vpm9+3Xd0Tf
8/tO6zun78K+y/o+1Nfb9/m+b/QN9RvX75J+1/b7eb+7+u0ucZT0LOlfclbJ+SVXlMwtua2ktOSPJX8t+bTkm5KG/lJ/Z/8VA6wD
Zgx4fMCzA+oHxAb2G3jmwFsHvjPw/YGfD/x20MxBocF9Bp8x+NzBFYOfGfzh4C8Gfzu4fkjRkNOGnDPkwiGPDHnytLTT8k+76zT/
UMPQeUNfGxo9fdLpvx9mGjZ/2J3DGs+Yf8adZ6w8Y81wzfAFw98/c+yZG0YUjhg44tYR94w4fNb8kdaRN48Mnn362WvO3jtq6qhZ
oxaM+vqcq8555Zw/nfPe6HNGXzj6itGzR986eu/oI6Obx+jGuMfkjvnFmPIxD495YszzYxrG0rGmsa6xPceuGts07oZxi8ZtGvfm
OP+4PeP2j79s/OfjD41vOlc69+Jzrzl37blVE4omnDbhnAkXTrhiwuwJf57w/nlDzxt9XsV5sYlLz/ecf/n5vzm//YLpF7x0ofPC
nAsfvrB9knlSxqSiSQ9fZL9Ivig0ecLkNyf7f2b52ZSfvX3xuIu/vOTsSzZeqr/0pkvfuKzHZX0u++Vlh6ZcOWXulFun3DMlNKX1
csPl7svzLl96+arL11++8fLNl/unGqemTe099bSpY6b+ZeqHU7+cevSK9Ct6XdH/iulXXH/FwiuWXnH/FXVXtE8zThs5bcK0S6dt
mvbGtCPTwleOvXLyldOvPHZly/Sbpx+b3nKV/irPVflXDbzq7KsuvOrKq2646sMZl8346urTr37umjOu2XhN9NpLrl1x7aPX/n3m
8Jm3XGe8znPdjdctuu6zWcNn3Tlr++zBs0tn181ZOWftnOfmvDpn65zAnM/nfDsnMlc71zW319z75gau110/9/raG865oeKGYzcW
3vibG9tuOv2m38pauUS+Wn7r5kE333Pzsze/cvPWm/92876bj9zcMk87r2jedfPkeXfM2z4v/vPhP980v+f8s+bPnP/Z/K9uueeW
+2955ZbPbzm0oHDB7AVv3Wq69exbF97661ufufUvtx5caF7oXnjGwgkLFy9cvvCL24bedv1tt9+2YZFp0eJFLy06fHvf2y+8/Yrb
Z98+//YlyrZYv3j+L6RfPHpHwR0v/3LSLx//ZfWda+8afteGJVct+eju0+8ed/dzS3suLb0n5Z4N93y77JJl/tKRpTeUril9srSm
bEjZlLLflR0t71u+vnxXeWy5eXn68l8uL1++arlveeO9s+59+t7wfey+s+5beN+W+9pXzF2xe0XbylUr16/c/6vCX938q9fvT7v/
7vujD7yxasyqFQ8OevC9h6Y/tPvh+x/e/XB09aTVC1a/uProIxMf+V3FaRULK35X8WnFwUfTHx3x6PxHH370rUe/WjN0jbzm8TXB
x8yPXfVY2WMfri1YO2vturV/WXvw15m/nvbrF9eRdeesm7tuxbrn1u1ad/Rx1+NnPf7A49sfr18/eP2s9a+u//SJ4ifufOJVr+Sd
6n3A+2tv85PTntz81Kintj+d/fTCp+ueWYjthd9M3op5dBnDOpZ/ivUg5ryhzW2YsWlbs4a04Y9oYkSj0ZBYe2tra7TBaGyIUexj
1a4zGAyI9RobG5tb28tS4rFoe3ssFmtvi7a2tLREy0ultohRWy5pjZG28t7tbS3hcLi1rZ3U19ts7e2tzeFIuCUaJxpUI1FJr9dr
KC03x+PxGMGioxWVlp9j0aHGmM7SEtfhL97CeJsI0xiNRq2rvt7F4mhVO2lvbmhoiOkMdrvdYtCi9Uyj00r402t1OpQ16tAag7Wh
uVxqbrAaygs0eqPNZjPqtcTjCYW0WqPVarWZ9RJpRUVtsVbeVAw2fw4eiTNk40JEL52GXjqN3+NrjlJi1JHWZsQmRrPDGSe1dWHS
qmkvL2XNDboypmtsKTO1t/XogUs2tbebytMt+nba2Bw3mmOktb7m0CEWT0+1YTWjxSEmV3MZa3Yay0xaw8cfGzSkXqutL1dGhsdX
WP+QZURTfu8y0lp+r5Ku3Mmk5F78nbpkMr2UGMrvKyVN5fd9v/InT9fz9Mi/syWMp0e7pht5ekPX9Haeru2a3sLTjV3TDTy9qWt6
60nK63h68/fvMcrT48l0jbg3SKm4jawhx0hrt+VjyfL8fgy/y7iMUk15KfphGY21wtB18RE7P+5I8rirkX410gdG2rAGAztjocNf
f/314VBt7bcHDxw4cPDb2tpESks7vD1S01jNnf7r0lJNNNLAWLlbYzCnpKREIpFonIGEdXV1Tc3RcmNbxGRqI+3tvXuVD7QYaQxc
0Wiy8/v06ZOfnZaWW9S/f/+i3LS0RIpJ297ebkt3ZEIjSB9UrrW5Yu3l7tammqNHj1osFj1rb25u9ng8DrOu3Giw1tcbiFb73u7E
9ekT92+XsYNo273LWCFqSVzjFcgTd/va2ssL2yItTbU1NTWhI0dDoVBNY6Q60tKGc7e1RKqroTfxeLSlmoRKS6XWCGTBxLQG6A5p
j8bipS5cW7gtGteZzeZoNKo1mHDh5dSgLS80WI2OtIyMjJyeOdnZ2RlOa6bVrNdqtXqzNTPTqIPk6IyZJBvVGq0NLeWmWHNTK4RM
q9WwUheuKkWvlZpra2txSEtTPS45cV38myPX8evSoxGQuni8NK+df/0lUlcT0RgNMRKL1FVXV9eF24nGaNJRXApWTaUkXlrKhY7E
4+W9cFRLpE2yOawpUDWzjpFYc2M9/prq68Mtbahj+SBcuPJUz3hc0x5rl2yp6dZoY1iKa22ezMxMj00bb2usb+ZaD/WNE2NpqS6O
sWKMlvViDJdlaA8dOsY7tZa3xezAVbkdbo/dZGBUu/yEUcJ5+Ci1o557TxzBmJIndZenUfJaf+hxOiWvuSOvB/JOz6UpNvEdXknD
n2wq4R+JlJkikWb4hcaoiUSWMe4GutraJo2JfxSO2SHDYLXZLBY4gcVis2XadHyOa9XZMom1VEwjLatMqampdh1pqz1y5EhiJPvj
fJfm0rRUdBnjXU1PPG+pNtLe0NB+/PnNek0Us6VGT45rR4rNgBEz2DRml8tl1nxHq6xNTW1EiyyzlrQ1NXXXyBP6qw3NuZd3m7W0
izJHSpeXIn25kt6Lf88il9pT0I8S1ui4LkkA5SwRqVWqJhFSjffWZTRiLIVYRCJxqERzqejMbIM1KvEpPpqZSXQguo5kZiZSiCHR
nyfRgW48oJW3WoMDu+S1KHnGHzOv6/kMic+NlkktFJn3LZOMMeTe90NaGlXydN3lMSUv2l1eWMmzdZfXoOS5usujSl7sh+Yl6nR2
lxdX8uj367WOvFYlz9C1R8uQwyfaMmQtI41ddL9NOVLfcST3zDO5Z/J4VRL/FOdM4RFssybeFtfU0GZaU4PzRoxlfB7jvhlpJVkW
HegV11vaKAJP2paREef00cYh8Q7EinrulPYTnNKqV1Tubpx36fGafdp3aXacSqTdaqVak8mkpToJKt5JwQd9t4KTljDmDipC03Bb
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
QnLqSppQRPkQQAP77PNLdvdqy652656HDxaVe7CZQiGUsTfN/DDJigR1sjAYX4wmPsLBiXlian1JurgICrdWUFk1TLtWJsXxviET
RAustTpy3aopko6KvuXsHGz3GogIB3bw2O83kjt3bEwMKDDP9HJONXFDf556iJnJp/YiM/kfwNjvVL7ot+EChSDWQoZ1jKi6tIjZ
xRGLHHsoTZI4Qqs2Adm7cFIP1KpPYtLfXd62QmQ9Upm/lV82OkDn9dvXvOcaJhSLNREbpGKjElhWr1YzsfayJorEWfOtu3urGyZi
CVEub7eXFyzjNPhHsKKnsKInrJ9rFOf5Oe/Pgc0vTpEcV07h+dIVfL5wAI8iXulBTivDSC5y9Pf2JfQB565z1TXMXMItdLktHMGs
dwyaTU9YEyULpoau33vMF9x9eK911UncWbqG7y4cwntOC83mFnnkmlEkyIj5KqH7t99FLQ80oau+YuYhbqEQWPiFUQiid4Xvxb/F
3GlstcmsBDTofwpOYg23heAi/6Lu4ropiuL+/n7nK/qNjaXjGP3GGtqhBD0KPyUP8qK/pnMJtqB/OfJ9j3d4GfSqRlMLH+3Z5RlT
cchPFkRTItGkVaePJYWgr3bpOHGYfrO/3XQa3L846FWdphZO27t7d1HfuUu+VRnZMkVa0CrpL7GDd03uvL3uTcHKpv8C5n4XdBX4
mk1YPjooY7fwLR+gpGS13WGSioqqvtLXfHerDSKk0d7a2oHj3N/ZuoXvue77cYql1MCv1TT2/Vv6olFP+ztVZuEqvX2hj7LOBNIO
aJkf/4ePP3328Y//r3//7//sT/7Dn/7JZycnn/3gT3/wgz/dacikUS2oWg+pdDXMLFT7j1Tzm9/8pV949+tvvvv+X/reX/0rv/Qr
v/BLv/zu2w/g6+13v/PkyZPvfQ++fYd8z5WYJO8LJ6+c+nLm/xnOvJrqUru80rWtNva84OL0888/P13r31bHezefI/GQtU5uQEjo
BrX376EH6d4r+7pVPqMF2Xxpm7dl5div8Mqxas5SVVSCjdtsNlUaUz7XYtlrjhrO1WZzh1cmlWM7aym/PjPppY5zS+7/cte5pQ3L
qksZ1vdr2rDZVVb2WjashJ0UgOD117Vhlatc6vVt2JVtNkXbrOtukPDNqaAR4UVX8PnYP8baI3jNz3CdLB4hXN7zi9v7qRlHgwOu
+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
GGHwTHP6AwukFYWocq8VnZ6Kzq9WMeAz55/RAzRVJoHgSQJipvQPD/dJY5HFpPqWTjrrw+v8oT8Hn6VbpcqNNTMgXS4yyBOlUNrH
4sTJk1GSPzkYjd540lcDckLZK18WR4F8UCcJck2Yk2t5+6idOLr7iav/3Z9+8skf/d3TKODR6fWe/De3e7LFn7el7fjuh+kn76Qs
VaRSSQtWiIub7StOJskqIZtUt3hRNLXpsJw+ybs2Cr+KvL+OyIpeDHcvFCQfAW/c/pNcvEtrMTgCi6A3GHq+ITdlES+RVGNwuUyi
xTyQdDfQXdLLp7MoC5Usmp2edprvz7dVph4+uFmRcPdH2e4UEVZ4YJi6yfKMgeyP1aZJhnOVcKOhaS01rZSzTPbq3FaZos/rNK/n
c23a0+2M5TJArQb8IkNn7zdFvE7itOKW1UgRuV6K4zAyLKk7Kvk0ZNHFkmRbsgrgLVNLWcQxwkBWaOtP3Tw5OOCaCKwfHKRTebMg
S2OkmWVpqhDawtQlY5cuu17+derlX4dFA9tRrrNUVDdPX3lVQptITZ6s57MsQe2xzXKJY0fgA49kmZVt2bmShKYAJwvuIiCVAzVP
ZM9WpqqiLxacT1G1QCYL+Xsmqs4qpjME/4tz+5U4hZCZZHnD/SPb5bLhkB04FLVAJ8ERyIhbx12TimI+p36Jyux5PJ+T2+WWlyvU
vNtMJmU1VfPlZbmzlR9Rfx8jpEUOZmih9A5MiZLlASA8WQbsf4TgYlEg0CRNbRwIA3Cug5bW1wSfGkwoz7bJ7g13nKNv0q/2RD1e
iQS0qFOkxPHvoS4R+arrlczhLFhe/Qc9AwfW9enL+XIDcFzP+z0weLiGMxiJPPOUfDz5D15zIv7N9vx1b9Kq3es6OOLYlCuTTJIy
tarU3XOJZ3UysHSJ1vvAFsBtbitqtibxe7DP2i9K10XA5PZp31YbO1VTelLttN5eqHW6/+JFUtfJi/lcVIvk8zy3yQEkhbcb5X8c
2faCz19pxbf4v9foOokAvUna1L0k6Wnk5uuFLds0rbrrVkxQ6LcFMLebDBejMo4drdGcuOaG5yVkiXieMaJNPp9LhrGkoUyWhrSZ
kxbanQfdafEX7QjpqSSlKBapb8eAPuvUn243NmmCMtFFl/h8Ln7jLyCPTfje2AONhfBAmW3WDSJ+mMVVLcq2G1az3oSWSNZLuEfi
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
CQ//LyErXLM=
"""

APP_IMAGES = {16: 'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAACwElEQVR4nFWSz2vdVRDFP3PvfT/yfCaSmia0SdFWsHETsJsUK+LG2uouVRTahYTSnUqXpVJKF9K1goJ1JYK/ulD/AsEfpegiokSp1La2GjCYWN97fe9778y4eI2JAwdmFucwZ+aI+5kgctb8m8OztBvHyLrbigbUBAzccQzBnIA5thxvV+/IU1//7k4QgHzpmSOhld4NgVGKgg+JQ4EtMIMIlstN7efn6k9eviR++eDDRlwKiQaqhZrL/0j/4a7gQI2a1Eo3r6RS5pKpL4aWNayXy7VbvXRjpU8IjtvGBg7uCI6q8cBUijMToaQRmcqdciJ5Geymih6kyPOv/cR3y2tAZLNkS2/s29vm27emhcrdVecSWhw3sZx585Wd/Hx9nBTBzDE3xJ1mfTh3esrsrkTJmRRdsOLJrCJaQHNmfl+T+Ucbw2NhEB3UuHVtwFgL2jMBVjO9OxWpJaCFgBYomVooHD11ncmDy+xZuMLk01c4ef4PVCpOvv0nDx77jfc/WgcrtJJCLqBKcM+gGbPMzm3CzERg+v7Aru2Bbfc6UTPtJqz+bRx9fZ0j59b45WYFUtCSSWgFHsj9zPlXxyCMblq4Y9DJiDtBhPEx4eKXFV/8ULhxoUUdIw0tQBTlw0/7fH8106jBoDIOPJI4dCAhbrjD6jo8tCNw7oVEMyn9jpJMs6DiyZQ3Puvy1Y/V3dc5C4/VOfTECOtdw4GXn42cXohM3OdQZY/mJDFdAhaqgfrnp0ZY+atBEMfMmRxzdC3z4n7hpccTh/cLpVPorJm324iZ/yp+cXJ7ZbpUb8pU6WtO0cNG+nJlaDGaTQec7j+GCN5qkKrCwLPPCUD3g/H5Rt0+juLTlI34GjAkor4ZygBq3B70fPGexeoT8TMEOYt1L4zsqLXjcdRmXT2Y2tYMEwSXgMXI1W7P3xs9Xi27E/4FTvqt1CNCWjYAAAAASUVORK5CYII=', 32: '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', 40: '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', 48: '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', 64: 'iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAQUUlEQVR4nM2ba5AdxXXHf6dn7mPv3ZW0EAkDJWJcCVAImVfMIxSWlUQg5AACLFUoBZtHqkiFSpwotmNiyEo2KZskdpXzcOJK4Q8pg4OUUhmomBBsFnASTIjKCEo4htiIEBRA6LHavY+5M90nH+bOvXPnzn2soCBdNbvTM6dPn//pc06f7r4DiyiqM0Zn1/iLafNuFZ3B6OwaXxVZTLuxiFVnDIDIdgegOzZ5wRn250uqpxGyEtxScF6ngQVwOZxcz63NPsuh6XvWkVytZziI8lOKZq+c/939HXl3bPJk8047DraRClDd5InEzPS5jeeD2YLV9c66M0zVFzyJuagmLZKGvXW0fZutD2kzTj102KZdENGnVfQ+b650v1z+aE0VYRsi23NHYrQCElMSQfXpq8+h7P2Rc26jqfpC00JgcepsSpqBgLT7YgioIUBzeKu6pGp8TwxlAwZcYP9LQ/2Sf+n374HR1pCrAJ3BJJrTH268A8OdlLyiHm2hEIGaWDdILvD2MyULNg/U+DQ6gEYVBXWqSqFoPMoG17APm6PNW2X9f7yqs2t8WftENJYCEvD6yLoqKyr3Mlm4miOBOueciHijhO0Z7YFmvzgaHUmTMkJVB+r8Kd93gdtva62PFdc989QgJZge8G2z10fWVVle/g5V/2p3qBk6p8TgNTbP5MKBKqoOVW2DT967HppufTwaRWOeY/HpyiOoEdSP5lqRwZ3kVf1Hw+9esFbWPhHpjk0emdKxAAVBNxmRndY+/dEHzXTpSncoCMVQGBS8dNiIDHCLoX79DvFJ/jvnrF80nkMXbE0vLV3+zLOqMyaZzSBtATti8NFTG+4wx5WudIeaoYgWOtpvazsZae0bkS5Nd4RG0yiuf6TH4aP5NB1rVIcIXhRY6xkmTUl3Hfn+6mnYjs50cRsgnuc37XT69JWrpGRm3JGmBfV7QGse6HwzHEXTD/oY+OSBzuEjol5YiyK/ak6tNP2/EsGxapP0KICdL4gIikZfNCXja+QAldGgx/fz4aCPLV6MG3fE4Edzragwaa4P//mDl8vmnTaJB5LMk/qDy852vv9DIqegZizf6/zLpxk0bS2WT5pmaNwZwkdRWyh7JqrbZ/0jez7EXlS243yWvynEOrvJVIzYuchKJzZkO8kwTb/LJj19yUzOszGSIB2DRnr6yZdZFC9qRNavmnMDXX1ZefvzD8/OrvF91j5hdXaNbx0baEagaqCfQZqpc7HZ+X5OHqWD6jqEZphihtMoShjG87fIYJnb06oiokb0FuDhjxxYoQLQ/JfLTy/47gUU09NRjompVbyyAYHDh1pYmx3pcUx6+LO+DDJHAfHyQ/ENTB/vQ6iELYeYXuWkZVFFCz4Shu5w0Zs4VdbtnvMBSn50BpWCsfMtK7QTnhwwzin+hOFHP6nxqb94mT0v1XE5g9U/xANeS7eefTRWETACl6ya4Cu3ncBJP+MTBokS0h3FHQgqYYQrTsh0o1k/G3jSB7CRO8UzSYvOIqPDQNv+bnw4cLDFhq0vsG9/nULRz7XWd7OIwI7ZI/xkf4vZr55C2YuDv8gAC3PqKHjGa+jpJAoAWUIylaQjeIqBtYo/5bPr22+xb3+DpVMlWtHQlea7VipTBXb/uMGu2aN84qqlNOYsfifpzXNlRVSXA8QKUDXxXG1JFnh9/qtxhnZwLkQEnOp7PvpJcQrGCK+8GYIocR4g5LqyOuLFrPUgUUA6tUwoM+ZjBAgs6y9cyp1/a2iFSrEg77kShNg6nYM1q8sQutS0mDP67QTJtY23qwDS2RepBvF/IxDWI847q8JXfmclv/fnrxIE7yb64eHxD66fZs25ZYKaxcvuUCWzQOpvEutiBTh6wedMfygYUaJaxCevP4GLz6zwvd3zRJFmtsTobZeqauaZdOJNusloPulnvoGLV5VYe94EraaNLTUlc1/m2HGBtALSuTPSJe4RoKvJ1kLIBWdVuOC8SbrBkz66nvYDk51R9TF4Ro6gloDPAZ0JgKjrTHa9LpDrM9mRi92hVbe4WpQvfF6Sk6LRHpohSsh7lkMjKMaQ4TtAgemVJFkXSF6mfCYfUKwEMyT1zBNkMRse8UoPjBlCMwafPmX2BPusBTiNZ49BgDr/hplYL00u6BF8VJWiHy/JgiAW2JiEbDHykONK7culLMABXnvNLj3z5wCQCtZpaqXWOwLa03G/MJ4ZnKmpg2IRXjsQMldznHlqAURo1BzGKNIRbzGgU/eZ920XaEdG1fZsM9ycnVNKFQOFTNKkSk+C36cIAafYusPaNpgUb6dQKMKL/xOy9lNvcHjB8eHVJe68YQmXnFMmqilh6PC8rBJygPaBTj3PWkB+HpBjYhq7SHFCePyZBf5tb53IZgXJto2LSJysrFzusWlNlamKoRW4rhIAZxVTMjz87w32vxUyWfV45JkGs882+e2Nk9yxZYplSw2N+TjZ6YsPg0B3Hvdbi9/zckQwcS4G/9m/eYO7732L0SUveVG+9mCZB76wgvcd5xG1EiUk8UKZq1mk/bBaMTiFL++c56EfNPnSLVNc8+EyGiiNIF4OjwSd6rtjAe1ZoN3c0s0D2i8ze3ORU4oVeHz3Anffe5DKhMdU1Wdy6OX1XUunfHa/2OTTXz+E5yuuE5ldj2CJ3Lb9eLJqeGl/xLXbDrPlrsO8csBSWSKoxsv03llsjHq7xApw5IJOH06oc+DDk881MEbxPCG0SrTIqxUphaLHE88HHHwrouQnwTTVd84CI7IwURSqFeG+xxpc+MmDfG1XjUIBymWIojafpG0HdDLymculFUA+6O6ItAV0jlOWezgXL47kGC7PgDqlUhLKJdo7Si53dLLFaWwRk1XD4Zpy21/Os+4Pj7D7pZDKUsGgMb+BI59STK8LJPvrKeIMA0+UaMFy3UeqnH/6BHPzEZFVwgjCSNsXI696oESR49YNFapTQhQ5JD1aAywgaw2+B5NV4bFnW1z66SPcec8CgVUmqmAjh7ocJQxMhBIXyFtHt00oWXZWS8IDn1/B1r8+yL/uDTpbYsNF7u7cLpnwuGV9ha3XVgkWLJ5J9aMKaoax6RTVWBHVimAd3PWtBg881eLumypccWEB11SCUGP+aYXmJUJxFijxC0kj6lWEESVqKicfZ7h/ZjkHD1kiq73b0jntkroqLKkIE1NCa8Gl5ohU244Fjrc7aF1MOVkVnv9vy4Zt89z8K0XuuqHMidOGZkNzpsu+adABJn/KyIARgaClaKAsq0oqM0u3ywifem+t0jjq2iNPpo9ECWNh72kSWaiU436/8WiL7+2J2PGZCheclighwd72f5eOAZ39gMFHU+lDUUFja4gcYegIIxfHgNARhtqut+/D5F1875x2NywGBavFaqBdXBvXkknhlTcdv/ZndQ4ccfhenL1qTgzonQX6QCfnb3mnsYoMvOh/Jt37/ohMhv/bK0EYK+Hl15U9P7X4Re0c5mRngdRP3pJDzJTJd/4N8uk8Gga4UpdGhtFp9vniS6kARxfg1PcJZ58qhE1HEms7/aQ3RJyLo7+inbXQINAxfXxf9OjfDhsB3lolsvRG/9T7Y7R+gNjPgaMLys+uMPz91iLLl0Cj0d676FFu35aYoX9LLANM4gVLuRT/POqtw7YThfMthh6FqMaBc6IqBDXtnuWlRybTZpwigOfBQiNmc9Mv+/zxlgInTguNejsADrCwPhdISUR2hJyFUlnYuy/kM/cssOflsJsHjJA5mS2mJ4WtG8vcclmRoKGdhVA3EVoUdjwTT4ULNWX1+w1331Dgig952KZSr+UsnbU9S/XkAS6dAOWbparie/DmYcevzhxh3+sRhaJZ1GCJwOtHHL/x1RoFo3x8XZHGgmaSoVS/I3h5BhZqMFGCz20q8NmNPpNVqB91GAHPDOCZmwdoOxFCyPNja5XSpLDr4Sb7XrcsnTK0cn95N7yUCkK9CXfvCtj0i347U0sJOMZE4HtxpG804Jc+aPiTG3zOP93Qqin1RKHZYJoO2Eo2E0z3PCCgte8Pzrv20dixBWvrYn89vKDU6spxkxBaQDTVfT7jZAG2UIMVy2DmRp/fXOdhDNTm4uTK62y1DVFAmicATm3uiil1byTO/tafW0AMtEIoePFoLOYq+hC2lLPfbzh+GQRhpt8B4H0PGi2o1eH6Sw1Pf7HIb33UoxUojbrDN+0cY9BeAJm6i03ABxB1B+K1AF3CjOaMQNBw/MIZHl++ucLWe+oEwZChHlI+cKLhTz9R7CYnnW67ikiCo2dia12owWknC1/a4nHNxQZtxaPue+0Tph6vHT4Vx/Fe5zoKsMiPaSkkS7EBDIwoQV353WtKXHSax2PPxUviFGugVyDtPIsD6QnLhGsu9DlhGTSbcbDqEVBh2URXhFodigX4/as8PnedYXqJUF+I8xU/vcgZBbo71QoWRPTVjgIC9Z7z6uHhgs90GKEiKoMYCNCsKRed4XHR6uSnw6M677Uo29A4OcksVY0otqmsP9dw0oPxpsfl5wp3XudxyVlCWIf6fHohNSbo1L0BL2zggB8BiO7Ak83YYNeJ/1CsmmuDmrOC+n0MMh06p+1A2vu+WxsskGfSi91eOtV4xF87qBytK6tWxgcktZpmzhPGB52icKUCptnipYl9wZlsx/qP702yX70H564TVRkEOusOSeqZ/3vAwW2HCS5AK4CTp2Hl8dBonwz56VEfBrqv3x4RnJQw0uI7sp1IZ4l/56YzGFYhgTnhmVJZzgmazgl4/Qy7HR4T6Cz9kLbxviTd4+5jBZ0qAs744AJ3XumWcI/uSLxpFSKbsYq7HVGRpPdkb6AzfSSCdaN19512hUhPo6m2/ftyg+uCYrLT2NC2w4sqUbGCiUL+MQEvm7Hxx1CbsboDb+JjBx5pzrtvFafEd06jRPOdzZBhnecqLL3bm75nQNuMwrLKWyToDnhQY5CwRWTE3a4g7I176OxAbtuL6gwmsK3bwgX7crmM76xazXY6ckQygPLuR45m9n7wecGYGoiKU3hRS7eXbgz3sqP7SVDP5p0qRgS38M2l55Qq3pOiMhW2nBWDt+j5lhz6txMfjrGoEpaXUGjO89DEjcFVugOPzd20r/+bobZvzH9z6dqJinnIKNUg0EgkWTcsUvD3AHS7WwWi8hIKrZo+WWy0rmA/Tbahkspy+jbhZTNWZ/Gnfn1uttVgnVV9rVzFV6eRxpuEjDbZY6y/Q+Cdw4pAeQmFsMYDh95obZBbqUP8GWAP3kFMZmfw124nOviN6ZVTVff1QpkriE9kbTtPN5Le/347rvE2SxJhUBzgl6sQtWip0y8UP966C+j5FDBdhp4+JO4AENw/dbNRvd0vyc/hIGoqkdP4OGkxZv/O4U6KGMErFoAihE3UCN+2oft86abwWU19AJrbeBT3mRnMtrbf/O/fUV1enNrsnG5RpxcWS0zGkWGcWJD8kb4fkbyt4pSggXqG/8TwT4q7t7gl3A29AziojP3r9Cyz2n0TJxUxq9S6DyB6nLPpzZWOdOMDWWxRrDEy50RfxfBiqdB6KZEv+Sps1HfDi+9TEZ3BT3929v+p6Cy+6uJk+z9I6jFeeNCoeAAAAABJRU5ErkJggg==', 128: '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', 256: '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'}
BUTTON_IMAGES = {15: {('play', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABPklEQVR4nKWTvUpDQRCFv9mbn53cQLDQxsJSBN9E0AfwAfQRBLGxjC+gvT6AYF5CW8FWCyvrkBuSu8ciN3oN5Ac8sM3OnJlzdmYBjBksz/MdftFgAxgQY4wDd/9y936v19uqYqE6y9FqtfbdXe6uTqcjd3+PMZ4uqLBFXr1qAiRpAuyFEO7d/SnP80NgCgjIlpFDVb0BJEmlmR2llJ7d/RrIgbLOWeYnAJmkEnAzu3L3F3c/rhSuJM+RVVamwIGZPcYYb4EmENaRqVmZSCpDCGftdnsXSJvMUsy8Ns2MlNLdeDz+3KRzCZiZNYA3SSdFUZwDk1WdEyAzyySNJN2MRqM+MGT2Tgn+rmCq/E3nEiUNQggXw+HwtcrJKjUskgMzjU1JHymly6IoHmp5ZZ04x792++dXdbvd7dr92kl8AwsCbjCF5OwCAAAAAElFTkSuQmCC', ('play', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABvklEQVR4nI2Tv2tTURzFz7nvvneTJiBCrIPSpiK4uDi427USR/8FJ/eCSLGj/gVdxSydpL+wU8FRcVPsaEJVkAhi2yTvvXvvcbCJlSbWM37h8733HM4XAggAEni4e20WJ9IeLM6RgQDtzVeK7eZW1epD+Wrh6Y/23EUuwkswWoGZBhMAhi+bN1yN+/IAZwg/UCfG8MgtddvjX9xBIKG/Xz5RkSuWXioOQ2mJ+axiX/jd5la+efUmF+FJSOtIJsIEDAkCtHmpmPdjSDJz12Tpm3xnYfXr88s13keQ/jAT/RAwBJL8KAZ5VbMaHzdmZ94ON5v3SMQzno3FPgAI0GgOABIEKDhnLFKi6Ie17KDxEF/ehalJjrcTJGnzPJZ+EENWTx4M53pX+ATxXFiCJHnnTGqrJil+hrVKt/FZKzD/LIKEYAyStJ5YP9DHcBSXK63OBtCZHpiAKCC4ukmYcOD7Wu1969+utD5tnE7bngYgEJR3qUmREqGI27H0y6518B4AtI6ERDgDZ47md8NM6gfqxKGf1LAxCABGAt0FdYa5dmKGnj/Ws+Pv4ZZb6rZH3R41bJK/8VXp9fVL4/l/XNUvZaLgaW8nbD4AAAAASUVORK5CYII=', ('folder-open', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABQElEQVR4nI2SQUpcQRRFz/317eb97EAyyAayAmdZQTbiUEHIFszAkWOH7iAZNQQScRDEoXPntkK6aPq/m0l1I2i3XnhQRXHfPbxXsF1lxxsAAmIYhi+Z+UFSAozjeLtcLu9eaSBgtblFxCwiPAzDpiLiX0R8fTM5IgyMgJ/VBBht/5D0BCSA7dta6+k6XRGRDceAJGEbSS+TJDLzcLFYnAOlb8YEOtt/gUdAttdEa62ASdd1D+28UkSsJJXMPAL+SNpvppfRjdB2Ae57ScX2r1LKz8y80Wu8W9S3QZxk5ndJsr1k944T2LN9rog4Ba4kXdoe32GU7fvpdPq5t30madYG9BayJXW2v83n84ceOAY+AWvccYtxBCaZeV1rvQCKIsLvnZFtbB/UWn8Dpbd9YPtj+9fbumzW04zaQbhTm4D/tn6ob3p410IAAAAASUVORK5CYII=', ('folder-open', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABw0lEQVR4nIWRMWtUURCFz7n3vvvyNglroU0IJIL/wNJC1FYCWvoDLAQLC4WAf8EUVqkttxJioVYBIYKgyJZBCEHTr5slu++9e+dYLFFYfXGagRm+OecwQEcNBvBdu/OiDtar9DPetmzLEq2sgPEYw/79o0MtHrgC8hbSb7h+s7Ef++EmkuYTB6SZprm2B0tbx68vVn57VU1SliBAEiDvGSFkCe8knQK0IhK5teHw5PKL6w8/JxLgbG/TSFCCyoqEIyAABNBz8w4AJmDVoT1Kj4uVo11Mr/kAgiCsjHTtTF/MNKYTBYpnlnVuEUqhcVHEaJ77W+JsbyOVq963E3uasn2s+n6tnlgGxcWMuQV9AZWF89PWTkK54n09yR+Y3fvY818Bslz+z5ccEFogmAGOfttc3vHBsz7NDchOWiYrK1dI2A3NxHac51p5KdypRzmTjJ0gYEXpQqr1I7baDvJ4CWg/T00g/sq5QMsv0TWNnsd7x6PghGex4mY9tQakF5D/DSrHysXmNH+q7h6/0gA+BI9HKIjS+9ipO/+7RwYy9ISENACCmd3AGdZTorHDtgSFQr5p8klv6/uBBJIdDi+MrT8CvwABquP8aCL0FwAAAABJRU5ErkJggg==', ('gear', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABxklEQVR4nI2TIW9UURCFv3Pf7ntvlpYAGoNAoCqoWBIQFQ0J/6D9AQ0FRJuA4BcgMST8EgS6ggpIcIiSYLBlRUv39XXvDIL7YFMDx0wyM3dyzpy58BsJGAFjoDKzqZn9MLOFmc3MbApUpT4q/SRAgAML4ALIEXFf0nWgl3QtIh4AudQXpV8jIOq6vl1V1aOc83tJNyXtRIQD44hwSTtN03yOiO9VVT3MOb/r+/5IwKht2w8ppfWI6IG6SFkUikMEuJA0dvdPXddNZWZ7wGtgeBiAJBERDHHIL/XtJ+C8TB0VLQGcRMRTSesR8Qw4KXlfYtEBYGZPzMzNrJ9MJmFmj1mCme2WfG9m3jTNLoVGAq6a2fFgQVVVd05PT78Ve/LKysqtnPOXMsvn8/kN4CQBbmbbZdCFJHLOG0XOGXCec96QRLFKTdNsA65C8W3RM+An8FLSYURMgVfAlaV6AnZHQLtkzbDtVUlv/rHtevD5MKV09z987iXV7v6x67p7CVi4+1ZE7Oec19x9E/haqC1KPHL3zZzzWkTsRcRWqSEuoW3bF8Was8lkEm3bPr/cw3DbZfqfTyLpICJmwGpEzCQdFNsSf4/FfwGAONGFX4wrRwAAAABJRU5ErkJggg==', ('gear', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACbklEQVR4nHWTTWudVRSF19rnnPfc23xoO2kHpTc2KDi2hc7SglBNqT+gv8CkDhTagSNx5NBJSPobHElCio5sacGCZixoGg10IIJcau7He9737L0dKRJ1jdfo4XkIAP4JBNfXBD8+Js7CZnl0dTCUh7X35RB5UtTePTM5/g5jCN5Yczx6bPwUBgeIU2t3L93zp6ve7q3M/Omqz3Yv3T/9cYAEgHbv8uv5VayXsX4dRC4i+jbIVevcpKEAflQrN+n2Ii6Fm+EP7PP20U/0b9ZimfzybT6frnS/9V0MbESI0lklGd295kaimaOv6PP5mMqv/UFeWrnGdm/0YV4In5eJdiGwUYOLgGkosOKQTPRzgxk8CKjqXV4MTZnqR+JAgQGMjGqwEOEUnPQzvauqV9pJ/YABJyHC1WASGd0c7mgJAPPd0WYzlK2+WM1nQurnutHcOn7wF5z53mhjsBi2y1T7mCVaa3eb28c7dIfgy9FyifxdBBII9NXfzDH9jPpKQHyppfavpcgf1AFV2GAo5/D20YmQsDbgThqQ5t7LUODEDa4fFr53MOP6YXHihgwF5t6nIdm3eoeEcb4/ej83slN7N1MgRADEtHb2cRA8U+JaDPIZHAtaAQlAbChlZhuRhgEDYXOrIbDRChfB0mAxbllxpNO0q3ccSBOEjeTFla0y0YN8ITXm3qUIpkiUqdaqjjLVmiKRImjuXb6QmjLR79PCaPtvw+IybtWX+lUQuYjkOwAva+cWGgrcn9dqmzS+yGfDTUy5z3eeH/6P2yv3T7l977/cjgT8X1VFf6IzG1OwpFMbR5En/gXCwRjy1j+q+hMNyF/aXb4MNwAAAABJRU5ErkJggg==', ('list-ul', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABDElEQVR4nKWSPS5FURRG13ffLc7JoRIVMQIUSCTmoBbRGIBSYwIMQCMUElMwCt1LFBo/FRIJEs15wb2fwiUPife32r1P1v7O3jACAsZjjNvAXc75EHCMcaqu6wi46enGgFJKD4ox7kraaQoLQA20e1ltv5S2z4F320/Ao6R326eSUtd0f8zAJQAppdkQwsygmUdCKaX5qqqOgdtOp7MBvIUQ1iSNffX8emNAkm4UQtgvimILwPYyQFEUZ7b/tdqmbLVaR1VVrTTmi8a82Yf5eui83wz72wohrEs6sf0MLDV7Puhjz1elpDlJpaRJYAKoJa32stpeLHPOezHGV+A+59zm87an+7ntQWP+4AOjDGgBae+8DQAAAABJRU5ErkJggg==', ('list-ul', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABaklEQVR4nKWSu0qkURCEq0+f/zJeUNgVWRQvk4igBqOR7yCGIptssm9g4gvoK4gGiqGROOJzCAYm3sEVxlVhUOf//3NOt4kIXnAY5suL6qouoA3odnesuzfKljTQv2juYp0I+rQzONDRl5SyRqFwSu8UEWlaigkNqlG+N7IS/7LLcIqi5itISeKSOUT4xpKBvB7qFkaP5D54Eb0Phu80c54NquLRqQKogj5I1VqQIXMCAMir5YnnnfJQO/lbhvKD0Sk2uike15FPfqMnc0WDFpipy+UBoA9nKzSKmbwP51ZF/nJ/VGGlirspxvFoEI9GW8gVTPaznQJggP8TLAWzEW79bPC4rofk+GdP5oqr4k9TZydn7QfPq+WJ573W26Z8f3jRxmZbgj44Z2ZUnE87eC00+bMPOLUiNGl62RqvfVLzP5CymMTMmS+6eoMBXw/T9lGSVXuXFd7RTTp/efi67cFm2044qrUa8x0v4Mm2Z8Jzte8AAAAASUVORK5CYII=', ('layer-group', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAAB0ElEQVR4nJWTvWpVQRSFv7VPQs6cK9iICgreFFZWShQhgp0GfAG10MSE5DHUpxD/iCAivoBBKwt/IhGtTCVoihSJrXEumDvL5tx4vdi4qpm919qz98wa+AMBY0P76HQ6J4AYio21vL9QDa07TdPM13W9llLq1XW91jTNArBvlL9XpdPpHOz3+3OSliRN2v7TkoTtb7bvVlW1vLOzszUQ76/r+iZwJSIOt6J+mwugAAYqSZRStoCnvV7vllJKR4A3ko4NCUdH2Yu1XWwA05Fz3sw5d4GLwEpLGAh327arttgLYCbn3M05bwqoUkpTwCVJq/1+/1dEzAKXJYXtAjwrpSxXVTVu+yzwPOe8pomJiW5EfI0IbGP7JXDf9rakE7bXJR0AFiVdaOemlDIpYCylNGX7uqRrkhqAUspH4BNwMiJOAdj+Kemx7Uc55w97T5VSOmN7XNKM7cWIODjIlVK+S7pne0XSbs75PcDgtl9L6tpeB+4Aa7bPRcT5UsorSW+B08BSO8oGMD38zlcj4lB70qakh7Y/t+QbEXG0zW0DT3q93u1Rh81KWpB0nBHY/mL7QVVVjwYOG2DU23N1Xb9LKf2o63q1aZp5/uHtYfz3r/oNzaDUFv0kJLMAAAAASUVORK5CYII=', ('layer-group', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACYklEQVR4nJ2TTWtdVRSGn3fvfc7tvYmNxdIULPSm4sTQgVJFUBBFisWB6KBUB1pBUof+g/gPHDiQWqUFBW0EHQgtcRJFEaWiA6UjocnAQVNaSXvN6Tln77UcNF5UHLlm72J9vfAs2Al35GukqV4m+Nf3LfoyYZpbI7mjv7QAfIWo4xQAX52fKWV0wuWve+BwcH7GdTrumnysJ69N/l4/neKrh/YVt1fdOZWGYYEM/W2j2hWggtz4utDpmPysnr5yFUA3Vg7NzQxtOdZ6MdbaT+e0nRdAEsEdA3xQK1KL0trVPvNRsx3eDINhNwv+Qtwd9pN3GgXSHa8SAXEnn504F+eD+/ODYTc7Pbu5MD5aBb0RE8eoRHfLcPcsKdWzAbJTMqvu/lZ1bH0VQL5C7EfjI3GkZ+22fYeHnuAngRPprhjyrWKI86CzxayqRuHRsmUXqnbjkpqLB8eh6Eo9rmEzUzr/IhtnBtE3Sx0WrbHLCtorZynWOsp8olvvsOgL8jVS3xw8oqBX3Hi5mq9GNEb7e/nR3H8K0oODPfEhhoF+s9+W/IPOODcabvww9dx9tfAIk1JJ8RnHl6q9aR8BMOiv52uCd93CRYaW66fWvwfQH58fuDeRvqnvieO8VS5LeseyXyLp8VDrCXr/0op9C3pYcCrdHRfb63mjUB5LbVNP0tA+KzfLS2kuPkDQ23Yj/+atvV+yPsR9MSR9kvakA5iTt8qm0KdtU0/+QVhvdlLwWtod76cSbBuMAvROvll+lXgvtjqn53YI+0+2fea4uy8ROUzhF3PO1MPJ+X+zzXTz//iqPwE6ZECEL6+oKAAAAABJRU5ErkJggg==', ('minus', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAAAZ0lEQVR4nOWQsQ2EMBRDnwNFlmCiWwbBHieWYRrKWyJNvmnpCDoJCeHGlfWeDO+LDt1d2FXA/5NzzoOkTyO92l5LKb8eQNKYUprscxNJRMQXmHsA20tEbC1k29X22mB4YnHoe99+aHaTfiQDFivdtwAAAABJRU5ErkJggg==', ('minus', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAAAg0lEQVR4nOWQsQkCURAFZ909D8wswEj70PDAZkT7EJs5MNQqDEQQLECMjvP+slZw+ANBxMmH4T34PwQgAuEw12xrcXQR4gPl/XSCxbJr09t6UZo3SepRdbkZwDP5ajgr18V9ACr9pgeMFTm1W2BjAG6649qds8oP80haZy7r53tv/ygv9vst1aRMXtYAAAAASUVORK5CYII=', ('triangle-exclamation', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABTklEQVR4nI2QsU7cUBBFz/UGzZt1RQNNFGm/YFOgFEhU/AoNNHxCqLYh2iZfwWdQRVlFQBmqNJSUCC/F81DkOXpYyyq3sefOHc8Zw2YJoG3bvbr+H00A3P3c3R/d/bz2t6kBZGYzd+/cPdy9M7NZ2d6Mw2PckHQpKQFISpK+AbENfwJgZsdl47O7X5dnmNnxe/gq5k5K6W46nfYppZ8AKaVVqe+AnZJTjd0A2d1PJc0jQpUfESFJc3c/A/Iw1wyBtm33gYvSrIkGZeBryQXQNCXQ55wXknZHw2/eJe3mnBdAD0gA7n4ArIr574PAD+Cw1FH1v3Rd92u4eVkhBn8PvQeugN+1X3JLgMbMToCj6kf0kkLSTdd134EbSfXWDByZ2YncfQ0Ym/UHmL3Te/lQbv1cIdX6BDyNvAH/VoBSSh83DIekPiKasQ+wXq8fXgHPEmDkPe+enwAAAABJRU5ErkJggg==', ('triangle-exclamation', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACEElEQVR4nG1SPU8UURQ95868HXbXhkYiMesulhSYoBYmaKGVHy2/gEYbfsLsNjQKjRU/wU1MFGIIBhsbEzRYKEYLP2NLhTAzy7x3LHaXD+V29+Wce8697wCnlAQCwO7TibPH+3/L/iN2EZFQvtqcPzPOT/mz5jwJqYvotAFHxBQmgdl6o9Vba2bly5Z6a81M642WBCo9KXZSeRIkIcvtoavZCEvB1WwkL+wRCWHypP3DRl1EnIXPVho3k3q8cZCFTNJbkldc1aq+KG+5279eDXGHyhoM0fK0o3GRFQrQh5F7P29I+sgK5QMXtTztjuP7trswzsIX53buJ/VoClmgAKQpDISQBSb1aKoY33nAWXh0+zxTCmtvQ7vPW2MWo13mwQ8v0R7uaECZB28RUm20xtrbkFKYoQ12OgiOfsHVbbQs5cE+Z7gbSJSlvKvbaLGvhU4HAe0Bqvdi4jJjbapUkGAkGIQA4Q2Aa0ZQgEgExjSVvFq58+2dEUDwfil2ZBAgQOYICl+MeELgs1UIAQoCYkcG75cAwPZXGnNJzWaKveABGKQQOUrEVuXuj8cktiJHQQoArNgLPqnZTLbSmGO+eiFPKpaU/ijAJBEkhIDvZmgZCUkYfBPiiCh6oYhBbJZBl3zf84CvftSARgj44xWOx0okQMN7SiBeXzyPDMh6OkxctULhoAhwif33XgVw/evvv4+bBaGE0aNMAAAAAElFTkSuQmCC', ('circle-check', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABp0lEQVR4nI2TvYpUQRCFz6l759LVicK+gqCIRiaCou9gJmy07GysifsWooaKkWLkUyziJGYLsmJs5sLKBjP2TNcxsC9cLghW0l30+eqnqxv4a9bWPud85O4n7n7h7tHWk5zzEYB+qmfbxDAMN83sLcm7+Letaq2HpZSvAIwAMAzDja7rPpHck1QnQUcLAEGyl3Rea71fSjkzAIOZvW/gFkA3A8cKe0lbkntm9g7AwJzzUtJrALWB0cQEoBGW9IvkFQA7AD3JpUXEQRNxchkjGCQJ4Enf99cAbFoCSTowkrdmPX4fs5PsIuJ4vV6/rLUeAxgmld2Gu6uNJNx9DcDd/ZG7/04pPQOAlNKrnLPcvTa93F1w98vm7FqAD20C1xv4vIHbKejulwbgdNKzSD5OKX0spfxIKb0ws6eSdpMHEk1/ypzzoaQ3s9s2SRckr47+ZGwVQEdySQBDSumzmd1pc15MgDm4JbmIiC+bzeaeASgRsS/pnOSiRcYMDACV5ELSz4jYB1AMgJVSzmqtDyStJi9smtEAdJJWtdaHpZRv0/P/+VVLzH7VH7EKxnSd/xKeAAAAAElFTkSuQmCC', ('circle-check', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACZUlEQVR4nG2TsWuWZxTFz7nP+z7vm+T7YqB7k8GhSE0HO7RW7NBJMCKIgyAthK4FBSFj6epQbHdT0I6llGr/g2IWXWoRRdAvgpstJvmSfM/zvs89HZrPpuBZ7h3uWe75HQKABCPh+hpVObm0CuCyFy3LOU/TtgX+AeDHcG+0zm/QT+85XSa/vHusmgk3Q8WPUIS+E1yAEahqAoEovTb6/fJle/7FIwlGAJj8uvheaPh7Fe2dydgLCRIwHEiCS/J2GKo++18l6VR7bvMx9eexmJ7t3muG4UQal45kjUOS/h2xInPnXTMf6rxT7sf9uU9s8nzvi2YQTqSxF5K1ABegA6NIKNZk7n3LKtZ5x/s4Fz7Mc/ufG4FVFAkAAaCJNAPoDtHgcWjMna40ykchTEAE9JKkVQPxfp9FEkYCOftTBzxEMs5ZSNu+1q6Mvsts10JkBOB9J0I6bgQGxSEzCMAk7pUPAF0Ms8xpx9faldH1yZ3F7+OCXeuTACC4AJIDkzAOBrrDQ82mG1Q327ObP3d/+3K7Mrqeflv6tjkSvkqvS4+DBMwASWMj8bCKlAR2SaqHdindXfxpK8++THcXb8ShXU1b3pOoprFVNQXyYQVyHYEfA3ISIb12b1q7sIC9z2K0hbztPjVO00OgiVi3uDtzK43Lg2ZoQVJHwtJEXgUupCzH/2BR1wwt5N1yv92dufV2wgCCwJQyAS5B7cBCyf6qd5xqz4yemARrz20+Lvt+umRttLMWmoYW7L/nNA2tnbVQsjb2tvzT9szoyRu2D7eqO7m0asBl77UscZ5806rbYWP0w+FW/QPfRlNKvBepDQAAAABJRU5ErkJggg==', ('cloud-arrow-down', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABhklEQVR4nJ1SsYpUQRCs6vdkp5+RYGKisSAcaOAhhgqXmfsDdwqi6f3FgZFgamYgYiKYbChqIIjoF5gsysLezrLuTBnY727uQAUbhqanp2q6ups4aQTQAVATlyb+o/EvOQvSE2/YeAHo3X1X0g4AkXydc34CYHOKqI6g8Zxx9xckd1r2WusrSQ9IXuz7/vNisZiNnxFAD0Dufo/kY0nrKNGaypYABknfSN7JOb8HYBbJEqXWAJikOcldSd8BDADWZnZB0n5INAOwcfc9kjckjZpI8sdyuXxKcj72RVIleS4++El3fwjgoJUpaQZAXddtlVI+Btl5HI/uXa31LlNKs2A76jrJq7XWy13XfSqlXDGzL5I+NFMxAFO6u+KCo2ZJb1er1S0AhwDOppTekLzeAAuAzgB8DeA6khsz204pTVNKN1NKUzPbjlkrPAHMOZlMbpvZS5IpGva7fh4v0+n7iB8RAIZhuCbpPoBLzdLUpok2SosRPss5Px8T/2NHtRmanf0XKHz5Ba+xoVjgl8JcAAAAAElFTkSuQmCC', ('cloud-arrow-down', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACIklEQVR4nI2SPWsVURCGn/ecc7PrDaiJBrGJSbARBMEIiiiXgGIsxEoL/QF+gGhrFfwHgo2ClWCTCErUQhDiraOFIKJV7FQSDEnUu7v37BmLJBoLP16YaoZ5ZuARG2KGeNHyzLcNgIGWGGvXAuNvMdAfexM4m8Sb/T6jdaKEzcwQjlbDF0g2jrBketbI5+5ojLhxkW6QAGQgJhAHdzeqOj7q6ffjFGtXZqJYjE8IXMl7NLjyqXy7+fzHhXWYbKYVmG9bt3f4UmOru1V+iZUhL3BZLgGUpX3PcteMyT5a5HTj5NzLqSmcgzY6S12nNE5lCaHgcYilorQLZWFfeoKaRaeuQtPttGTXJezMyKhzGiN2pnddbGTucLeTQHIhdwIW89kPdxFLaggJpdISog+QDrzqqng8dDXb4m7Gr0ZdG4iUBRbKaJblbl9ZpNdZkMrIdgyFBrUlZoPsnIrHQwsh0NeN4IScx1JkP9ge8G+g3tuNvMtyvUo1MsOyLd5Vy7EdJLbFiDkhgyQvObi94DrHdp74/M3u7ZhzA83n8shqMwlXLdc1qOXA3me5ZFgFWCxTDLkO9XU3tavpkSNl/6Z2yHUolikClozoPTKzJXWeDh8PnunQdDndNc9qg9z9UqlI4NckdatqlSvpmgC+PRwczXvd5bpml63+JWnVojUDnYRhKORaKgru956ae4BNsAHx//npuRnOZlrBDPfPmsTbJB7gB1WNG45F2rp3AAAAAElFTkSuQmCC', ('plus', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAAA+0lEQVR4nK2SMU4DMRRE3zhb2EbpaXKV9IgmFXXOAB09JYhzUKXJBbgGJUegyBa7HhqvcKJsaDLN/xrP9x+PDFeGAGKMq5TSS4xx1fItwpnhBYCkTQjhWdKm5f8bnlBsD0CZE3SNpcUJF2o/1a6ZGwFPhIGh9kO1/dPUoTk/3hxjXEm6r9tDtbyWhO27lNLNxAOj7X3f998CSCm9hhAebR/dbBvpOGRJlFLeDofDU1dF76WUr3YzsJb0YPsD+Gwcjbb3cyECkHPe5pydc97OaebSHmwv65uX/KU9hTabNrUvJ5UTzcVPEiR1lzTdGW4EsL0rpdza3rX81fALFFRnhwadrXMAAAAASUVORK5CYII=', ('plus', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABXklEQVR4nK2SMWtTYRSGn/PdcxuwpCBduiQpxv6NpG6KS6fM3btIu3V3FX+Hi1ku6SJp/AHi5iDSFmeRJtiQfOd+x6G94UKIIPQdH97zvh8vHzym3BGAu4tuq/z07O3dx26rzusKa9eX/QxALR6FTn4ueTyq838fVxIS02SZkDZZdPWkVfK1+rhPnF8FQBGCj/tacQAOJ6UIrgAiOEzsIdDgBht1ZgQIIjN5MbGKrzdfdFuov44Ly/AQkJRSoscskRKvlkV7u+J5Q8u5SfHk5Y+fCrC08s3W88Zp/jvcryACfxKLX0ZjVwdshwHukICnGfJt8Q44U4BSs/dcx+/1ZpCe7uogTu0DU/+8ar7V0i0rNg4NYKPOsX89cBt1jv9rbdi3OL9qZgmSe7NaG/atvvZa2r0RlkX7xL8cxGXRPqnzujZ/EiewE7T0zZ61NA4nJYBpPsxu4p7HfFjnj6a/VM2pEAVARKEAAAAASUVORK5CYII=', ('magnifying-glass', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABvElEQVR4nG1SPYtUQRCs6bf7XlfPPoM9UI9DECNRBEU5Q/E/mPgn1MDYzD8gh6GRiaaaeHdcZLKRJgYiJsuBoCwHrix6H68Nrmd9wjZMMD091V3VBQCC0xiSfEjyI0mP84Xk07Zt16Km1AIAEgDknM91XfcqpXQHANx9CuAYwKWUEtz9c0rp/mKx+BAAXQFoSL7POTvJbZK3ATQAhnVdXyb5wsxcVb+Z2Xo0PJ2A5AMzc5K7ACqsCFXdCoDnkarKwyeSJ2Z2o3AP9ARgAEDG4/EZkgeqegCgXVIm2ZGcRmH51I8qmrwzM885Xy15ieKjEMFXjR3xJ8QclIQAmAK40DTNxbj3eS/XCOCWu/+uqmo/cp0AeJlSGorIk+h+HABV3E9U9ZGIrAN4M5/PZwHqaNt2jeTXUPNZzvlsr3NW1cckj0gektyM/ABFHDO73nXdWxHZcPefACbufgjgpoicd3eEWbbN7N5sNpsXSgIAJDdUdYvkdzPz2P0vkq+bprlLcjeMtAdg1Fey79lRXddXcs7Xep4GgJbkXoDu4N++USiscpgUjgBGJHdCn8mK2qV3K/xvmDJdq6oTVf3xF4bbdcgydV+XAAAAAElFTkSuQmCC', ('magnifying-glass', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACeklEQVR4nG2SPWhUaRSGn/N9996JOEYXjVHUmdkwGH9ABSPaiYiNhQT/0EoWbLSw22KxyC7sWi1Wi2KlrRMEf66RXQOT0oSIhVgIIkZMhEh0nUzivfe79ztbxNEtcur3Pee8P6JDGPkNP3mDcFeldlGQn1DdbY3gRV+p0lhczK6uPj4zp4oRwfN1BGD+3o+9XRG3gx/sQdqeLCneguTWSJ9dZyk+FS+TL/5seXDqWecYgNGReikUfyfotQfdx/yxS/yByIRbn0+/2WaN3+5m85u22/SHkYzoo8pGfkV1CANAEtcu6ZO6pnFtVBtYlpnkQfUvfVrXJK5dA+jgJH1Qe2FXmm1FqxgoDU4900lCBsgBaGIZw7O/XnaST2kBrbxU6Rl8Oa+KGGPZnreL6Wj11HNVhAFyARVQOUTOTkSOvmr5TCeislnTLYsVgOFhjLFWBHCM4UXQ5d4GEEOKCBgbAJwCjHP+re0yW5J9lZoOYWh+190xRicJERlw7SJJXPaOJbYnjWt/6ERdk7h66xupgf2/ecn9ys86Udc0rjYAVJeWBkmWXWWWM6W1wbn0YbWVJfZ3OfF6FkD/7l3pihUXxHClaBUuz8yfAIxhAC8AaVzdY0KJg3XBpux93lLVcUEyYG+0PtignwokElyq/3yebp3sOT83r4qRTuUWGps3da0JfvGe00GX6UEgX/QL6nVElOuFyuXS5vBw9t41/20vHOs9/aEtHWM6ldPmjjJFu4IGFpIZOTIzB6B3+1e5KL0XbgwPuRk3+tmVjn+LQhVZrmGqGG0SLBm5o5w+rD3W8bqmcXVclgELIAwjnPqefUfeh7v9q7qjZBRP33+LgzhImooajgAAAABJRU5ErkJggg==', ('gamepad', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABZ0lEQVR4nKWSMWsVURCFv7MPH3vDwmLg/QsbrVI9LNIllRYW4h8RxJhC0uRHJKUgpjBVqlilUPAfiJ0QISxveVeX9+5J4d2wSRQfOnBhOHdmzsycEddN/N18ExAwWiGRHKc+SYNqRV3Xte1bHUhy0zQNkK6g7KyFEJ4Dj2yvA3d+w7iU9A04ijHuAXNNJpOqbdtjSVPbSMK+NVbPDoDtD1VVbRWz2WwXmNpe/MJ9MohP+S1tn9t+lVL6KGnatu3LAng2CDqLMW7bPgO6XMCSRsDXGOMO8A5Itp8qhLCQNLJ9Mh6PnzRN86Ou67LrujeSNm0n4Ivt75I64B5wF7DKsjyXtA4sgE8xxodlWZ5KepBlGUm6P5/PP4cQlkCRmS8KSYcZKICNEMJ7SRvAuG87pfQihLCfR/kJFJIOVtr2YMv9/2lVVdu9ziHr/PgPOi+zzhfA2xjjayD+14UxcP7ptq8RrJB8tZBLmCqy6VpUq2MAAAAASUVORK5CYII=', ('gamepad', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAAB4ElEQVR4nKWTv2pUYRTEZ853/+xmNy4REURR6+ADBIS1iVWihYoW4osEJGohNrb2WgqiSGJjICgieQuJKBGJGxLde3Pv3u+MRQhsAlHEqecwwzm/Q4xJACEcLQLEIYcESgh/GBv3BgkEgEQCuZcXJRg+nO1tD52Hh3odE1Y+b5OI+4EEgK+vT02czPMFitc8+nF3piQOFKQhWsA3ga++17uPTl/dKKjV6W5dDJezqaSPnw7khJcCIHCvHQTBjMCkARlRbYze593OXLL7q3jQ6iX9ehAbCQG1r5C8bASi5ABgAWpGPsAPfyJwLj+R9uvN4aIZcacZRk8SOIm1vOzMS1hLAmoSkKC0GwKE9fzK+j1AL+FykLdZLp1r8nYIozK+LaFbvcJ3tyes1QKfZ22bHVVwuj6J2rTA2htcMMNUjJAZuBVr9yzhpTZsGTgWW7I3ecp+XSpmOa0e6UY+tz7jERezlFMAHNDAADxLOsHqBiZhpmoPl0jMNA0yCGgaKU14t1o6/5jGuqq9SrrBBD6lVqe7VTFczo/YtiTYhAGBQOHApKEeNO+yojNPANDHM23fSRccuq6ovTuPIQkpMjCaYUvgi2Rn9JA3v5QcIwxahGH2L4Tdh+8T9l9sH0j416/6DWzzB1TzNJwdAAAAAElFTkSuQmCC', ('trash-can', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABS0lEQVR4nI2TsUoDQRCGv9ncwa1CNHCdgp2N1jY+hM9g71vkiXwCi2CjrRaxEw1YBC7dHtztjsXNhoREzDT78zPfzOywKwxRee9rQIFzVX0UkRpIgFPVpYjcAd+AhBCWQCuTyeSkbdsX4NIKISKo6s65ER9VVd0UTdN03vtX4Mc6oaoRkAzoIEYGOuCraZpOcqmqqm5NJksQIBqkGz5t2z5jCZRleVUUxVse2bptjZ09gL7vr7uue3cG9FY5qeospbQCoqo+ATGltFLVWc6x/GEMG0sA55x7AOZW6N6Aufn5OroJryOldJT9lNJxXpL5W7ED543/o/+ED459sByg98O2yfycejs1b3gfvC4SYxwDJcMLG1vH0vwtTgC892fAJzCyT3AKFKZroFfVlekIXIQQFg5wIYSFiEyBYAmFXaG2ToXpICLTEMICcL/mV6qUz6ijzwAAAABJRU5ErkJggg==', ('trash-can', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABr0lEQVR4nJWQvWpUURSFv7XPmTuTDEaLsfMHLGw0rU1AsJaQZ7DPW+Rt0qUQBAtBSKOlWsROk4hgumDuzJ17zrKYyY8kFq5q72/vtTZsAfjdwxErg8nZr6kHyveQ9whNanGNpKD6BGtr7v5o9e5ItPMTvfg2ld8+ut1Ny4dmFI+7mWkawVDQAwIMZGBmus40Q9FN69dmlJ5l2nbuGH6s5qehdp2hcwGElwGLiGSgmrB0+KNt54sR0L1+sAFAUSU5KFlQCqRE6n3Bgebl933Oc2d795804/wZgFFAZ6jAiqA1BNAIpnVx6Hf/dLh1+CUD2Kmfta4pQZ32+7bWFdxixnvguSunOvOnCG2UAjj1sMiEgYxQHigosQ0+cHUt5pWrK/iAEtt5oECIgXxpviJRV8959HW8xLHkf+mamYh6WaveyP9p/g9dN8u6MtWN/N+XU48xcPHVRb+sr5lLjcUOiH7N8gBQqF8DhDwQ/ZrPXcv9DFBUTjO5UkkV7QruSMoV3kjKNusV7abFy2pROQUImxhvHh0bdpRoU9IkQhmgyTEBiFBOSRMHLbAz3jw6tok/nqXNLFHJXGsAAAAASUVORK5CYII=', ('file-export', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABhklEQVR4nIWTMYsUQRCFv9czOzvNKQgr7AWHIFxmYiSYGfgXLvIiE/H/6GVecOFFJuZmZiYiCEZGBsKeOzr27LjbZbA9d317AxYU3fTrV/WqqlsAk8nkQVmWXlI0M7fZbNq+778Ca8ABkRGT9/4NcAyUgKXL74FXMcb91Wp1krD1LtkBz4Eq7Z0kATKzSVEUr+u6fpYpuEGOKSOZvI1z7peZRUlndV0fJ+xagHLnwJkZwCHwPcb4NOGWrcWQUN57Y9x+Awszc8BFVVVPmqZZ5P26UUeyNXALuCfpALjfNE3w3j/y3p8DNWCjZEmlJDLfA0II4RPw0Hv/Dqhz2QYI6GOML4FvQ33OOW9mL9hO446kxzHGj2WecAgg6S7wZyCbWSVpkXCf1F2MNmw76iszM0IIms1mt9u2/QJ86LruaHfO6a6tk/9N/mM+n++FEA6Bt13XHfGfUV32wcza6XR6sFwuf+YCHXAK9JmC3GPCThOxYPuwBJjg+q9KwCDfOedC27afx2T9Awu+tfYISRHbAAAAAElFTkSuQmCC', ('file-export', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACE0lEQVR4nG1RO2uUURA9Z+79dk02G1OICgl5kIBFGishVi4IQQu7VAYLGxEs7f0TamcKy1SRRESbiI2djQiCTdYE7JINMdn9HneOxW5CHg4MzGU4j3uGAJB/mJ2na0ipcoZornRYb7R/sYVKgpFw/KfY25h+k2VYLktECKoPmxVH/rlyvcyI67UH7dfaRGQL1Xmw1Wt8rIQaAQNgMFAEY2SWXY2v8vXJh8cOLoDzQl4lCABIeH9CkusAPXmohbf5xuQyCT9PEAkY2H9IMC8Fo+Zk+FP9TXejBSsTpBcwANIqApbgJBTPBECwLIQs2lSZ9CVJu5Qbzfb2FybujHFnF0AaCPEMeECAsvKK5EgIHAmBqAofuzyKbrE+c8uG8Xz7tz8i270LIZBAfTTEWtMQhg1oGEg2eHunm3XL7wBujo/be21OXWK+MS0AECAjCKJQ0lOX2jFaAOmpxBCpJzHSykpj9aYt5Af+7cQ2AQIQBAq8YsSRJw8hRnd6LYK7LojC0CDgvRPl07azpvUH9e9RdSpk97eotRvN1Cx+otLXuLi1FAU4BJJ9PheU76c04FKMhCd19PFao0i9OUtci4tbzwCI+jSjVAnJ+2Knyx2q18ii0GFtRBNstTvHOwG0vNAKAwoB7g6dbhCOgALQClvtjlYRtImowacIAPm72XlGDckqZ+rbV4Do0WRlt35v+8f5kwLAP2mYF2eTENphAAAAAElFTkSuQmCC', ('power-off', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABoklEQVR4nG2Tv2pUURDGv+/sXmbmYKeoxDptSkFTRCRBiaWYSh9B2QexWV/DPyDY2ERTioWSB0hrCOkMe3cXdz+LzOoh7IHDzJ35zZw5H+cC/1dpba11PyJ+11r31+VbhwCWEXEHwAAAJG2SvCZpM5lBRGwAWCaPkrAi4hXJE3cfYc1y9xHJk4h4CUAABgXAwsz2SI4lLUspx8mrtaWUY0ki+cbM9gAsCoCO5OsEn08mk8/pL1qb8RcAkHxXzGy7lLIl6Uvf9+8B2LqxAVjf9+8kHZVStsxsu5C8n6N9SCHYiPjnyjeTE8l7heT1DJ429wTJOckhyXlzuiSdXqZ5YyjpnKQA3M4mCwDouu7tdDqdu/vH5u4keSubnMPdd2qtiojDhLpm1H+DZBwR8bXWKjN7AACdu//MBk8THiZsaYdZ+KzWKnf/sWoGM9vN4gt3P1gntbsfRMRFnrq7GmcAYJEvbJyqHAL4JOkXgA2ST0g+zNyo7/tx1gErp9b6yN2/1Vp1dWf8ccu3wgxWiprZDsm7JG9KOpP0fTabHeHyp1hx+AuEFJLX9z/rUwAAAABJRU5ErkJggg==', ('power-off', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACbUlEQVR4nG2STW+UZRiFr/O8M8yMQCi2EYLQdhpwiYtJmigLo4GgiF+os9KFP0DSf2A0LtnUnTvXg2BNByKYSLpQE2ESw9IFacfENmZaNLadj3ee57iYDmHRs7mT+5yck/sD9mATnq695ZlL8ee5/3rLM5f244EnDUmkncbJ52nVshGhM+FQdigEnQGgVcu8dOqERLIRQHCDTMI7S9NXyydLj/p/bS4AJIAhpDRKyTc2FzhWfNT9bvpTCbtBFlQn5reqF545WlhMOylZPARAjPyFAZTxMG7b5WcLX3VvVS+oTgx+UCvGmK6RicF2/Kjy1uodgKAUn67FN1bv9Hfix2SCmK75Qa0Yhuudc6WJwtnBVrx38L32Dd8+XWIf+Pbp0sF329/2N4cr5SOFs731zrkQ4WXKsjLdtBGVXHt6IYYwWg6VXDYi000qsgIvBUmTJJTEhvbmG0WFAZVQwGEwbklYsEFCsqaC7Q4BO8bjNuLwVATYJV2Pa71PdknXATg8FW2kwDECtt0JIdMvdJOCwxUJ02ph0MTl9uPCxbVvJi63HxtEq4WEU+736SYZfpW/rhX7xzv3S5OFF/tb+Qflt9s3fI8Cf9TEqX8Dfx5JvNCyXmW4+/30h5XJYqO/FX8vrU/OA9BtVs97Zc753ep2vzlb32/bw+ZsfXi3uu2VOXeb1fMAcoNMdWJvafZq6WhYJBODf+JPwk2bdZsTCnrzwET2GtH0N9NC+crqohtkAhgb5MuzFznAF4VymKcSRj8agG4i9tJvec+fVd5Z+2GsH9/0iYFB/DjzSj7UvMxzFn9Lvv/l62srn0Ma6wD+B1g3MIdXe6jQAAAAAElFTkSuQmCC', ('file-import', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABnUlEQVR4nG2SP2tUQRTFf2dmA28Gi0WEpPE7xMZKsFAsTKFoL6TxC+hnSGsZFOws7RUUtbETbBSxtLUIZolvfdl9cyyct3m75sJl7ty558z9J84kADRNcyhpH4jV11f7LnB5Pp+/AH4BIVRgBErO+Yqkh8DWQAYgiVLKCXAnpfQSEFBWAQB9318EDBT+l4ntRQjhRkrpfc55Z7IRsKysHvkG+1TSG9tz2xm4vwnWOT8KsKRHkg77vv8GLCVd2ASfJ9E2kvaAvRjj6iEAk5GGmvofSUvbz4CrwBGA7YXtftAhuAOWIYQTSRNJuZLdtv1T0s1KsFXLiEBUSunA9iUASTNJ32tAsZ1KKV+7rnuXc94tpbyStD30YmL7FrANyPYn4IntIKnUMwBq2/ZLSukY2OHfKLXW3aZprkv6MHL9LqXcm06nH2ez2WtJ12yX2hvCqAZsD608lYTt513XvR0Be842z4H1hYj1Hm0DPGia5gcwAAdyA1qbc4zxyPYqE0lTYFprXAMC3ZBCD4S2bT/bfgosKmDY8zACGjgGHv8FyFu/A6JOz0MAAAAASUVORK5CYII=', ('file-import', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACMElEQVR4nGWSP2sUURTFz73vzewfA4YlISGgG9APIIhisZBCtFnEoJBSSOMX0D5WtpZBwc4qjRiDBgwmjdgINorYmWApMVl2Z2fmzbvHIjHZ1V/57jncwz1PcAxXoHgEFK/bq0ldl0NJJ4ASiLWmuiKzRVLO1X/ZC1nePeAK1AMA1+BkCbG8cv5yran3Q04IRlDAmfVN9XaYk0USN0RgOqqJkS0AjIThHypRDyAkF2rXyzft7f5Ge9aPKZxWAEQAnrwRRzEiS3q8w145dCpNMbs7bo4cSwsAEEgsSHXygLDVPLNvqFiJyoT/TzyCdwJVOItEmkoXNd89GRqg3IbHxEXP7QUPQkFWIsjTCalCsGehwNVI7BuAvBdD0bdY9C0WmcWxmINX7WvNueQj+gY0FNXv6meI6LiKLW3olle0ipwmAgUAKdbnH6vnlE8VZc5e2sD3MIREM6uf0UaV29eku/e+/7J9qd7UtzTMxIoQgXgqbpIyA4FA+AlMn1R+oOypYTZRP4SSEOzsfglZ+9AlOhsj7LiVU7L1+YXGWd2xAaEeiMAg5LxzcDD8MDXd2PSpdvLMTI9jKwnhGhwACM0xECFaiZogFPa8fuvHVmu6semb2ikyi3+NBKgiIx8CdEIQEBcGBhG5V260d9NUO0XPosjREhJUgYz17JzsQyAqcBaBxGNSVSeLzGzUmCYiZbDi6ORLiFyBJt29z8XQnrpUAgQWKrAIp9UQoDqQwkOCD/8AA8ok+oq9kLkAAAAASUVORK5CYII=', ('floppy-disk', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABlUlEQVR4nG2SMYsTYRCGn3d3L7cTQ8DAlWKptmLtD4ilP8RCEZurra39FYLVVdYWVgdWimIjLIhHNmzYy36vRb7oXszAMMz3zTsz78yILLPZ7GwYhlPA3BQDRdd1v4EWKIEBQAB1Xb+Q9BKYA5Mj4AH4MQzDs77v3wMVsFWu+A2YAl9tX+Wk3ltJU+BeTvK067p3QEld13cioo+IL8Apx0UR8SEiHBH9dDp9AlBISkBl+xdwnds+GWkNFLab3M1JSuntYrGYVyNeEyAB/UHV62wnkmTbkubr9XpR2S4kdZLuR8Rr4CdQANs9b9u3gce293NIklI1Gs5E0qujhCV2uL9rFLnCv53Y11lJKV2klJ6nlC4yMB0mrQ78Aihtf9psNkt2q3lT1/VHSQ+zX46Dx5IkIekyB94CBkmXkv6rXow4m91KErCMiEfAOttlfi9Gsdpf2HcgDruw/VnSgyMddmVZ3i3atm1snwMNcAWsbK+ALgO77K/yf2P7vG3bRvtUs9nsbLvdBjdvOtkeU1NVVV3btg3AH8OnzK8RdnN7AAAAAElFTkSuQmCC', ('floppy-disk', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACSElEQVR4nHWSPYucZRSGr/M8z/sxu8lChEUQJCEsmKSwSq2kMTAKQYT9FYE0IdgE3Cqdf8B/sFYhu4tJk94ihWy0GSWTNOIEdTO788778ZzbYp0YFryb05yLc9/nHONfvTnY2jw/olocL8U7WqtMFFX44/nR3+/fnh1rl2jbZAADWO5dulvUdm9YakOifBfGUAjkWNqr/iTfqW+93NNTkt1gMB1sbbY+vKjWw1p34r8JjhCGoVWVtFavhY9yJg+NvqpvvXioXaItfvjgw9AXv1qwV6WlazaetJyRhHV7F5+W5+KnufN+6P3L+ouX+0l9cLAk8ec3P056HV4rWY7+yz1/Hfl+2nttMxwFrEDhu9cHW1fSKheo3NnBd3Z+7s4M7gGaPZUY1nUSaGO97d9LVlSBfmhisivto0sPLPC7S0HYEOXKFszgghmf9I0rRixnXDF6opNhKEKZzoWvCYCAUYDCKHpB4+SFMwworbwCaeXNBcOx9yBSEYp83D+R8djEzZjCZ0PGsVNopXDmpqGsQ+FZz8rFdFx/Pv22XEzHnvWsrC1g+P/DyK00POvQtsl6/PG6bZM969BKA3QGDm6AJAQWhoV7LGzc7V++bjd/Oun2L1+PhY2HhTtYOO1DBLfTD8vDtBrZaGgFBqkw2qUc4xfE1aq2MPQCQaqMtlHTxXQx2HgyC0H3MWYOR+6at0ufAw3iKtC0S5+7a+5w5MYMdH9jPJm93d6b3a3N8xd8RDY1nYxsUmrdhioQZaPSRJTN/wrNxvZkBvAPsZQ9lG6SkFoAAAAASUVORK5CYII=', ('stop', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAAAqklEQVR4nNWTUQrCMBBE3y4F4yn0dv56Ffvj9Wwv4aq460+bhhJpi18OBMLsDLMMCUxQ1iHrpGRTSgd331VmAaCqDzPrSrMCkVK6iMgJaL5s4cA7Iq5mdgZExkQRuRUpUjFnPiKOZtYpgLvvh2EUwvnJ/KCnqaQtJucOKqLV+FPzWJgwNcrsToWXbFbVOxvaHvQooGbWR0QLvBZSnxHRmlkP6E9vu8TmX/UBHZ5TxmJhHIoAAAAASUVORK5CYII=', ('stop', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAAA+UlEQVR4nNWTy3ECQQxEX48HliUJiMeQh6/OwDGYixMhoIUgDPub9mF2+dlUYd/clymVpG5VSwMD/EbgAVzW6TLxuV0uykJF3QCtz7mJXEzhULuer6vdqdkmAK63i/eiDC/N0REIl6zOT4qF+q5JH9Pn3SsgjYqzqMo2XY91M9FA4PiEJHHsvJyvq10ECMll2w4CggS+VRbQdRhMsEuAmAeSFbOa+a48BJaGml4GHnP4Hv5pczYsWLZObvuO2/awkZDTESAFHWZRGvccfnDb4BjHPXPIHCaUq2rf9mlDVJsFrjHEDhM1dZs25ara29dX+OvbPrP/4Vd9ASAFhEbpnUvSAAAAAElFTkSuQmCC', ('clock', True): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAABmklEQVR4nHVTwWpUQRCs6rfvsTMGLzl4Fw8S9RQPAUV/JBgIMd+QnzEX4xf4AxIkK+gxyHrRc8CAh8BbZjNdHtKLw+L2pWe6Z7qrq2jgziz8JOd8nFI6Tyn9SSndhj/POR8DmLTvGQcfhmHHzN6R3MNmm9Vaj0op3wEYAWAYhsdd130muS2pRlEB+Ang4epOspN0XWt9WUqZG4DBzM7i43KFRtLlOI5PJF0GOkpaktw2s/cABss5H5DcjY59dASAEcAyPCLeS6okn+ec35i7H0aCa/N1TcybOAFI0qGRfNoQ19pq9vuRqw3TBPDMAGxtYPYeACd5AuCK5NCMBABbBuDmP3Cd5E5K6cM4jp/GcXwk6Szgr0a4YUrpAsBeVG2hiyQlXZE8IvnV3X8BmEb+i5E8xT9dW2Mo8EDSx1rrHECKziR5SgDDdDq9MLPd0LlfK+JRnACWJHt3/7ZYLF4YgOLu+5KuSfbBaiuNBapbkr2k3+6+D6AYACulzGutryTNgrB12QzARNKs1vq6lPKjfbNpq7zZqrdY26q/H9m/MgwUrdoAAAAASUVORK5CYII=', ('clock', False): 'iVBORw0KGgoAAAANSUhEUgAAAA8AAAAPCAYAAAA71pVKAAACMklEQVR4nG1TPWtUURA9Z+7d9966uzEQQRs1iIXEj8YUEoLapgnWIgqLP8HCTvNDjJDExkq0sLUQtzFNEiRB0MRCEDSQZDe77+PeYxGTbMBpZpiZM1/MIQBIMBJRz+DD1HgbwINY6YbEJqmuea4AWHKfNuc5h+own4fG4M2FCV93L5znLQQhVILzPNJwRKjUqfrhcXbvxxcJRgAYvL14xaX86BMbG3RjMIICROibwEsEGAVlTXNVEf+EXNPZ7Na6aW0iAbDkExvLu6EkwCQzA7SWnDtzFdBakpkRYN4NpU9tjMSiXk8kNvi+/yhtupt5NwaSNRACAYB9Ti6XAPsgAEIka/leDEnDTRaN/kMj0EaQgAPIschJR744FCCCJKltIK6FUiRhJ8EMeA4SGEGNBikAAAmrShHSdSPQDPEkTFEA1OAcooxPq374lbZcIkEAECNAsmkSum6oJwFX5oq+ZhPl+/FXez93P2zv9C5Xg7jkE0YA0QhI6hqJVVejpBN7WVXIfN3uj55vfT3daN4dbPNJDCoA0NcokKsGch6OBA5GOpqA4GAvBE+eTT3eJSNaJ1CXEOFJkfOW9OoLeTcspy1zksrhAka6vFDMC6nmOFpVKtOWuaIXPme9+sJ/P4wEiePrS4iSYtZyPhTxdxUxnc1sbpgEy2a31kM/3g6FOtkpc2lCs39QMyDNaFnD+VCos78T72QzmxtHvz3MqnJqvG3HrBohtWuOKwAWXWfz5TCr/gJyIC6vKJNPKQAAAABJRU5ErkJggg=='}, 19: {('play', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAABn0lEQVR4nKVUv6sTYRCc+b4juf0SOx9YWFvbitjaWFjYWdn7BygPLKxe8eBVYqsoWGlp4Y/uYSGIWFtbCHYWuSTkdiyyp8dpXhIc+OBgd2dn2L0FNiPF2wsEwOl0emBmz83svZnd7MWryNkJFQCY2fFkMlEpRaUU1XX9cjQaXerl5W1EfRsXJLWSFpI8pXQr5/ypruv7AEYA2iDcqLJPtorkDCBJagGcSykdmdnH8Xh8PQjVuTmLbNgxA5CkFYDLOec3ZvbEzC5GYw7qt06LocIlOck7kj6b2d2Ie59j19EnhHWSByQfmdlpXddXgpD7kHX4bZ3kVZKnpZQbXWzvpQwVlaQZySzpNtZD4T+nsgUC0JIsYftFNNC+yloAJFlJ+iDp2mw2e93FdlXmWLNkd/8B4GHTNI9DZeri28gUaiqSkPSU5IOmab7hz555l1wNCoeWclj60rbtvcVi8bZXtxrWVIPvNl6KSf1096P5fH4CYIn1angQ/YU+2XeS3b8Jd3/l7ofL5fJrxHM0OhPdPTtvZs/M7N3/3LNN2PvS/gK8QZ8k9X4WfQAAAABJRU5ErkJggg==', ('play', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACOElEQVR4nJ2UPWhUQRSFz5mZzb63m2BhAgaFZEVSWNmJWIRFEIxiYSCFWNhb+wuypLJLY7DVymIxoiJJTJNIEBFErK1WUBBSmfXl/c3MtdhNyOru5ue0A9/ce889F+ghqUFJDarXezcZERAAmkunhgPaOaUwanM85pXGawCQVRhU4QjIXjCFtUlNQgrO3SkMmxta80KxpF7ZpfEXv19WJliFJSBSh94b1hbhjyHyLo0lTSPvdaCmSyX5nC2O3ZP66QHOwEkderuTvjCAFoAGoEmo5I938BgqlPUjOxR/ihfHL3IGjoTIKkx/GKXjR0Vo5yDpprfG4ExQ4Lt8ufI0Wjh+glVYEVCk06C+bpEgCZMm4tNUvAl4szhY+JItVW6RAAm/2/F9WU9CEVBJ0zl6jhRCztvl8fXszdg5zsJvz/FAe6RInVuRtOmtNuq8CtV68vbkZRKQOvSBYO0qW63HfksH1IC/DkAwMsmurvSTCASAK4aq5BJxgHoOgNh4LweCeRE3YJRWIY1L/Aefye3g6vePIiAJty+YCDwIBENau9Rv5DFmBy41ngAQqUGR8AC6L99/LQWtcdhEnmVR/rA8/fNH28EdUCdM2BFkL3BGQ5uyMnZLvlqRu+FUYwVohZ+ExT/h3+WmGAAOgBOBDwaVpsZmHrn7phmeDacaK9vZZBW2Wyc7lQnwC2Wli1Y0FOESvxDFfHDkWuMb0NojzsD1Gwt3rsDaxFEb53M0MmozzAeHuGc9dZhL+xd8qgjNizSzZAAAAABJRU5ErkJggg==', ('folder-open', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAABrklEQVR4nJWUsasTQRDGf7N7xmwKsRW0sRVRsRAeaOtfYCVWD7EV6yfa2VvZWivYCIK1nVg8wc7OMg+EELgLl8xncXu4iRe5DBy3N7vzzTf7zRxAyM+uGRAH/HvNinUFqPCv8zoCm1FgKaU7wCvgSrkh6UzSi9Vq9ZmOeZmof3vhx6bT6S8zu/xPFjMktcDDuq7fjWWmXIbt7Il8Z5JOzWyZfZ59PyaTyclisfjdn6/KoHzQC8A2s7yxyyKEcK9t2/PAcY7fVAUjAcHMhpQdNEn36YQDiP3CgSDpq6TXZlYXCQZx6ESZ81d1LKXUy/6zruubs9nsEXDJ3YfuccvMLEq6kD+/WUppbWbR3e+a2bUQwhtpH6H9JokqA31smuY0pfTJ3ds+8UgcB84Bby2l1Eq6CjwPITyWtGH8GPVtMq+q6nol6STGeFHSoUAAMrMIvFwul3OjE+GLmR0dCLYBoqTvTdPcBlSllJ4AR5LWdHL7fyG2S4ySntK1R7SU0vrA0oBudt39fdM0D+gnQNIHM7tF14hjFBRg7n4GPMsxogg+lFn5v9uy0bM4ALhVyR8J0LvAYzxl1wAAAABJRU5ErkJggg==', ('folder-open', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACYUlEQVR4nJWUPYiUVxSGn3O/+/3MZnC3sRAMO71FElIELCKWpkgR0EZMI0GwEgsrYbezsgkp0qZVIcWuCjaykC6kULATVFSQzEKiuzrzzXfveVPM7LIZgxkP3OIeLu859zk/SAStEZgzCdMNinn/hyya4QC6fyIy3BIAhzEzEpB1g8LOkBcRs8nm4KtQ2jVlfeo+cxqEyra7Ha31vnt6T2sE1pkGWscAOIZxGjeb+QFrN1afV8vFUUZi9gwElEbuvMPtbDz15OZCmXW3B8pOxvalpnpCsaCIwWiTP0DsmiEJjzEg9OjtTrq6fPrFX7PfKGZHZlPQEg5ThgbkrC67qMvw2cFQcrCV4uumozbj/KxQ2drNgQDcUdMzo3mvsOCauwM9Y7KdX1afrA5gC4Yo7mXU9CxMWv+dlh/leQRAsDmVfaaqUwgGQzu5lfaZjTcGuWwM7/Q47qbPu348FwJHUiKjf3N8D3hQ4W6Hmhomrf8RAYXKinaUzquJ35dHyp954xSLtKtmCAwqGbE+FIrx67z51pceLDft3fSq63IS8OGsDuh5VYeym+iXmFqlpooXrR1fL5dif/w652C20BgJvCot5M7/rIvySsgjXZ1krVT94oduJ+dgHzGPQqFnIWfW7ZvHQ5OwdmPwW90Px9t3no3FxAS5aqyYjPxh3X/2JUMUujurF+olO97uegJMU6T/e2zW3IVxyU6SAKLLfgKjromLIQfPEFZCGA/Trd63z+7vbZYo59fc+Rc5IS1QQQNZwPxv326qeFnC9jaKAXzsEuTwCTvY+fv2X1t2EZMwzU3IPyvFN9dbnlSIAAAAAElFTkSuQmCC', ('gear', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAB9klEQVR4nK2UMW4UQRBFX/UsVlev5AAyCxIiQAgkJ5BCBDfABPgK9gFIILWADHEBWC6AEVyABAKMRGYCBCkEu9rx7kwXAdVLs1osIWhpVJr6//dU/5pqWL0CgKruqepYVY887jnerBJJFevHAFHVQ+AM0AED4PN0Oj1bcI+LJ/hmBmSgd2E/HA4vABuONR43PL/guc5KRQGIMcYR0InIU+CUmd0VkY2qcgMws68ict/MvgFbwKBt21vAVPi504MQwq6TaxtKxVZ9WABEZEHKOT9q23ZXhsPhpZzzG2CtEv3mo4iUj9QeUfFnIYSrg5zzdUArk2sSZrYPfDCziyJys26QcztAc87XANZVdZRSMlXtVbXEPqV0pz5zSmm7YIXnuhGwviCq6msHjlJKFmN84dAAOFGqjjHu1zxVfVX2CO4VZvbRc70b/M43EGDuceD5Ba/SrQVg5uJznmyctOl+mFdmQOf5BU9Ezvv7rHj27A+ebf+NZ6KqO8DDY7r5UkRKN28s45Vu53/+Z1fCZDJ5b2ZPRKQRkYF70XhzAHozK3NYmtYUvog0wOPJZHJQRkSXZvPkMbP5JYRwz8y+m9ltILRtuwW0vwZsaaWULpvZ26pCgL7rus35fH6wSnPsfRZj/CQip/nH+8z8yM+BsWNjYOQ4rLjPfgBHtQf6ahZs4AAAAABJRU5ErkJggg==', ('gear', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAADK0lEQVR4nK2UTWhdRRTHf2dm7r15aVKIJX6h5EVEtJYKeYLFTXkiUiVB3MTWTdGF3aa4llbdltZtNxFdlCTgok3aCEVDN+LCl4XWFlzYlPpJlATykvfuvTNzXNwkdfHiQpzNLGYO55zf+Z8/9DiqGIDOQv1c+HK0nV8dycNXo+18oX4OQOewveJkO1g4i/AswjDCKsowUrRHfkpr5vG8oz6riSs68V46cPeJnXdWUX5AOYuKoNIrA8DG5dHDWaLLGjGqIAJiiFrKWPb6ne96VqZnMDQe6SttNmMSvPfxknpzwKW8r5FHYwARRBU1FsTKr1rqRxpYs31yIgZ1f9nO8Ye//qMjAJ35+vm+YXuaTb2fxit5oYoQUVVEBMVkqQjuHw3tE7p/ho9r4yunJb88elgS/QZIY0ARRHY4gmT7jGCBAPlmVKj4KEBVrQCFlnLEqYkvpftdLV8LXgS3PRA1BnFOKLbiIqI3UTmUpvKq9yoxoiIIAjHgsyFby9dC02U2mS7XyyPZgH0zb8coghFBTSJalvp2Nr7y2U5H+Xz9pM1kWguteCsxGzAuX/ezbZt8stt8frV+PemTl4tOLLJ+m3Y342JtYuU1XcK1fmxI46mWShPfvVJfzAbMsXwrFGnNpGUnXs/G774CYHTuYAqgQW+LE0ACDoxhWZeOOgYb8vypVslgQ3TpqBPDcgVDgjghBm5XQj6YGpm8VQAYJ0+rV0AtHoiMSfOGZ6Ol315sJGy0VJo3vEbG8ABq1SvG8gyATN4qRK89ub9UfzHpN8d3mAHRpkLI9Z1sYuXTXRTX6ietk+lQMTPbzEy+GWYzk7wrxfzIVDLkLuw5zUK/EPSmIofSVI55r+xOs/rrsyHr8rUw9b/oTJUCzAvVBlypX+h70E791w0oVsP5bGLlPdEzmN9ffKh2oKzNmAQfSrkU0Qec22s3+SV6PkRlXRJ9i6Am8cUJWr9193SN9uf159J+Whruu4YxhG7uxwbf+Pn7XjH/6mf5xsidrGYey7uVn+Vb8V42uLefVfITFNgFpooRIeQLMhsNpxBNo0hbLDPSxM/NYSebldoA+KC6/gbSJMn+TBLCtgAAAABJRU5ErkJggg==', ('list-ul', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAABaklEQVR4nK2UvU7DUAyFjx2Ui28k0kpM/AwgoBsLbO2EBAuMZYYXAMHMwBvAw8AAgoIoEzxIpUpsRcolNDFDUlQJKI1Sj/fK1mcf+xAAAqD4GV7+N25kNcIwrIjI5lBykSLfQcaYZWa+IaLVNE2vnXNNAJ/W2kNVrQNIAfA/RKSqbRKREwCXAGIi8vv9/lq1Wu30er33omRTzNxKkuSNmWfTNH2J47jT7XadtfY8J1OMbvubDABgjFkRkSaAmUH7RakGSYxsLsNvCsDH7yqPqgWIyLy1dgfAdCky3/drzHzPzAuq+hhF0S6ADxE5VtU6EaWq+qeaRKSqSkTUJhE5BXCBCahJvu/XPM+7I6JFVX2IomgvJztS1UYBsicAgIjMBUGwjbIzw6TVHNqzsBRZEATrSZK08gt4dc5tAXDW2rOCF/A80dskY8wSM9/mrnHlnNtH5hoHqtrA+K6RqRmGYcVau4GyfoYJOu0XHL6rfCV609IAAAAASUVORK5CYII=', ('list-ul', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAB8ElEQVR4nK1UQWtTQRicL7v7Nk3BNCVB0NSXRqtgQQSLlxREj+qx3sWjB2nPHvwH+j9y0ZigIlZJqmI9ei6CUgrFJjVtQt7bt28/DxEplZqH6Rz3MDvMfDPEDCIC4xC4CoHCNTr8fiR+NIccu0/9KfO+vMAMAgAGkpMcAA0aZ8qC6JXKyjmzaxueUEtY34jMgn/XmxCVKHDOAakjGRisPJA1aJGp+8sqJ5+EHWv0CeGF+zivvf4W5GQPOQFEI3QyAAGg5yA5JVajvXhHF2Te7Nh17WW30P0ahJnSI+24EoaOaQSdlCmKLFoEAINa8ZzMq8uyK17TzY09BojwdygjPWNGigjuzze/0+XqRQ/lieSE6QERAPTrxdOZnJxHxC26/i34b2XBy9KFlMMblRPFsB2/0wN7C3c2w7DhP9BpqoSGHfE/0gRYSiJj0aLgub+ip+XjoG1NOnsgTTXZw1SCNIHh4fQdJBS9sN14JV2QM6YTv9UDu4nb22HUKC2r2C0mVRZH1Bx69mzmVOaknEfg1sby7DjTBDC8M/4wu9SplrPAGN3cr81eSitelTmRD9v2s1bZG+h+CcJM6aHWlLwBhteOt5vK41rUtff1tJwzP21dC/UdH7cjc9W/53WwmHg1LJoAhnvGn85eGXvPjnNpfwGH8hGi8kO/hgAAAABJRU5ErkJggg==', ('layer-group', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACf0lEQVR4nJ2UzYtcVRDFf6ded8+tFkaEYMCNbgTBD1xEo8lmUONGRRFcKW6ELJSQhTh/hAbEMJG4yEITV0p2I5oguBHRBBERR6KguyAI4ojzesZ+VS68b+i0PUFy4PHue7fOuXVP3VuwGA1gM9+jmbHV+etC80GllEPuftbdf3D3c6WUwwsW1aJMdjEej59090/cPcfjcc6+3f2Cuz81J9Iw96OUUp4DXpF0UBKZmUDUuKxbFEBmXgLWJpPJB0Dbi9l4PH4pM48Dd1fhqORF3nQ9ry64IenNra2tMwIGpZSvzezefxPhb/5bgHlEFR1KIiK+m0wm9xvQjUajlYh4DbgiaViFesJ8VlGzGgI/RsTqcDhcAWK+Esvu/mhmrprZQ9WbrCKNJAFExJeSXm/b9lPgj55sgNz9wVLKh+7+BXBr0zTPdF33SER8BEjSAFBEfNx13WNN0zwtaZ+7f15KOe/uBwEJGLj7T5Juz0yqB7+a2VpEvGtm+4ADwOWI+A14EThmZvv7+Mz8pW3bO1UzewB4FXhW0mAm6K/MPJeZlyUdkPSCpJtm5jvgPHCibdtL13i2tLR0h5m9DByVdHOtbk+cHf8JvBMRb29vb//c8wVoeXn5lp2dnaOS7gLWgKuZ+Txw3Mxu2z0PEVeBtyS9L2l/Zh7LzCuj0ej05ubm7wKaUso3ZnZPrR7ABTN7A/h2Op0+YWYrEfHZYDBYB+6LiFXgSC3uNecszexkZn7fbwV4PDMvdl23LmkKnJI07bpuPTMvAkf6hTNzw8xOArnn3dz1ofo161sV+go4NXs3e+zZNRY8fdfYk98XY76fPezu77n7hruf/b/9bB431Gn/AW27KC5wby0SAAAAAElFTkSuQmCC', ('layer-group', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAADXklEQVR4nJ2UTYiVVRjHf89zznvfe6/imI0pEvMBBZURBWNTbRoqNUowAoUoahEIFpMLya2zriDyo2xREdRmDFvo2NQQ2cIinWUmWDgikkqGms7c+77vOedpMTNXq3HTszrn8Hyd/znPDxYwG8XZTrSz//m+Wme9E7VR3EJx0nECYRSVzcT5s3K85zFBt+JkDcEmveoHsv700ZuLsokkgnWS2Sju5iTVeP8GMYadYx01gcIgFyiNaDbhkN2yfurQbA834judTX3SW1+1UjYp8rrPZBCBYiYZkBAEwwDNmyoAoUzHRdjz+19hf8/mcy0AsZ1oOdD3qs/Zpk5XY0bRsoRgwn+1MYgYktdFUSEGOxmDvVs7duYjPTKECgxrd7Y6Fka7laq5+99KZAfQbqcqFoZb7u814w1GEB0aImZZGKouVG+a2Kl6l8/yhqoZybih43xXyUh5Q7Xe5TMT+7X6o9pRlOUQQpKbnS8dvmtJF9WTorrD1eUREhTTycAiiMsXqaAQ2/aTs/TW5Wvu22WbT1+dj1czZPpg/8Ph674vlvr4o4jc0Sp4LrTjE7FMh/OGSr7M+7yhUhU2HmZ4qlWwsTLpXrLUjobxvgPTh/oGzRCx7x73xfUzv+U9tV4uBMiF0EoXDfaEdvmpy7Pu2mI/QBEmW9f9Jd9IL2M2nDV0BYXBSk95tjrzw+Leu8UMqQ71r3F1tqdgz/u6eiqDmlDNpOkU7TMxmzSRAXXyUtbURZQGmVC1U1QnB1LBO9mGqeP/0Kz1ZW+fb+hrYFt8XbsoDbyABwIQ5oq00jWn8mHZju83Np6d6ry0GXJ1/523NZe4Lc7rPbEIe6pk53PvXzTY5hu6igg4qGbSeVXeK5L/PHO2QiQNW+RUJtU+nj532QNab/rvs+X+fq4ktOZf0cg3ZrztZ+ShKPFZqemQtdORrOXGaNoDuQsfO5W1qMDtSnE+vZAbDyojmAi74p/hF2z2Mzkv63wuE7GZxspSQvsKe8tSQmymMXKZcE7XzvvGS/Gkme1iBFt4Nh2DHZ54gWjgZFazOYvBjkVh78UTYX/P9rnZXJAaY/0bRBlGWOdqs7QgE1JlmNiERdmdPTN1sDMZ/6bGQjyzr3ofDaJbxbPGgk2apH219WdvybMF7f+S9m9IG7TuSw/KhgAAAABJRU5ErkJggg==', ('minus', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAAdUlEQVR4nO2RMQrCUBBE30BA9l9EWz1fSr2elvEk+xEMkyaF2gjJL0Tyqi12hscubPwPepk7wAs7nm10PloF7CKit72XZNv6Gpz3JN1rrRfgIYBSyhG4rpA6ZeatA5SZQ0ScbR8Wmg283389Lb4JMDZw2fgpJjCXLiB3G3DyAAAAAElFTkSuQmCC', ('minus', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAAnklEQVR4nO3RMQrCQBBA0T9x3dzBxlLFS+glrL2Hggh6HUtbcwMrSVobkdQ22d0wFiJYSaIpRPKraWZ4MND2P8lzOKwwkzFa90ByQqZrQrMsQFQRkn7sbro0cTQITpUX8ZvUWJHgNbM5W+bnwoigxZ6R7dkFJdiaGtsBJ34XC0fzkJGGq99EXRl+IrvkpKqVdqr39TcBZEbZHKntN7oDXcY5qceDOigAAAAASUVORK5CYII=', ('triangle-exclamation', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAB40lEQVR4nJWTvW4UQRCEv+67W02PhIVAzpyCIbJkCyLewLyBBQkEOCO35NiJJT+CAx6BjB8RIjIyIIEcYSSfhKW92y2Cm5VXa5/BndX0dFV19wxcHfYP/N/hACmlpxHxIaX0pH9+XSKrqmo9IpqcsyKiqapqvbi7lHCZigFy90Mzc0l/zMzd/RAQ12h3BJBz3i6OZhGhiJjlnJVz3u7fGzoYYgMmEfEZuAuYpBMzu1VcfTs7O9sAZgVrWZsOtCmll0A3nzdVVd0B3ha8XvLtsN6HRBGxZmZ7wNzMAH6cnp6eAN8LnpvZXkSsDQn7ZFYsH5jZDWBezquSqwqel/wBg2V0ZCOgSSk9AnYkNcB4SQfjkt8p95tSv3hPvYIjLkZdCupLckecb9W8c5Vzfu7uWz0ll4SkjYh4KGlDUic6Ahp338o5P+tqDPCVlZWbdV1/MbPbl7S1LFoASb8mk8n96XT624G2rut9d19lMdCOqCnbO26a5h5wXHDTE5S7r85ms32g9ZzzppntShq+GxXld3Vdf5X0vn/eEUpqzexFznnTUkofzewB529GvSKT9BN4DTw2s859tzTr6iR9sojoK12I0hrF5ZVDHAO7wA4wktT9zX60PfXhYmRmYjHHV1cqXTf+AsB2q15jRaaYAAAAAElFTkSuQmCC', ('triangle-exclamation', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACuklEQVR4nJ1TPW9cRRQ95743b9frLCCQO2M2YBIghaVEICHlByQy9TYWNFCQLn2kROnSRMpPSJEqbpAxJlKA0CAhujQIIiRcIBpEUpD9eDPz7qHYZ2djFgtxujv3+5w7wDGQwOPs/wwJBgDjzwYf6bs3vq13Bh/Ovy/Cwk5tgup7g1MF+WPZo+WxeyO807mw/wgASfjRvMVdtkESUsLNsqJNnzTjsjJTwk0SwvbiIf5RTHdRcIhmuru22T1hm3HkuaqsF0eeuydsc7q7tskhGt1FceyaLcHEl+shenpYVXaqjiKExyBeDhXVRH8ULGzg4i8JgEjo3yYzEl6nfLlaLk4LIIH7nZDfJPAVAYbl4nSd8uWWs+fyDw1dgwHw0d76qgVcSWPPrAiD9nnht8cG/cqKSGPPVuHKaG99FYC3eUcmOzMjvcjpRuhZ3x0ZAARUEiigAgB35LBk/SLnGySEM8+osnnS487r50PXtuLIG0Dlobjb8+uojCNvQpdbce/V8/NimFoRJJijuUUjpFYbAnDE4RANHHEWOfPTCHe7dVBIAA0P2lP4YvBJ58XiXJx4Q6AAYEqCGzbivZPvybChpJlIQBEn3nT6xbnUG3zMIRo8QEFdg+H91ZdSU/5kJV/JSeABlwKqZUOeOMolQxz54TEJ8LIkvNGfkzq+/cLD358Yr8NjLq6Gvq2kKB0UEtCEHlGP/HZpeKse+e3QIwQ0LQmWkhT6tlKFcJXX4VbvrJ21gpfSU3fjHNGCWBCkf82L+z+7/BuWBDR3pISlp+5l4Kf1ztpZTj9/7fvQsXdjLefsaNUKoiKATcIfgHYJfmABK02CyEPRKMCrDi1H/UDdPykUxLN+c5CAksCSARMHcvsnjoIAslBOJ36p2+FWzCggUNJz0SRdf7mTMEl2xCcQqko0KeHOgnH+P/4GkXpXqOQT1nUAAAAASUVORK5CYII=', ('circle-check', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACRElEQVR4nIWUvWtUQRTFf2cmu3m7zz/Aj8rYiImiIaW2phAbsVEEq4i9CDapTCMEKxXRysrCThCNjYhgYxCLBNJo7R/g7o4v++ZaZMZ9Ptd44cFj5pxzP+beKybmgAhQluVCjPE6cB6YA0pgAHwD3jrnng0Gg602T62DsiiKu5JuSCrNjLZJwsx+mNnTEMJqcuKAqPzT7/cPAS+BpSRSJ2euoRUBA7wkgE3g4nA4/A64DOzHGF8lod1MaAnlDDxgCbeUeH1ADohFUaw5584kQKeR/jSrU4QdM6ucc4tFUawBtbrd7nHv/ZeGyH5C1rq39O3WdX3aee9XgNkWMHtvkmpJMrM7wM3GvQGz3vsVZ2bLUzzmeuWCR0k+xng7hHBvPB5/TOcknpnZspM0x+TVMuCdmX2S5IBxQ2i90+mc8t5vNPAOkKSjDug1wgUYd7vdSyGEs2b2XlInxngrhLBeluVJ7/1rSYcaQtl6Dhg2wwV8VVWPgcp7fznGeC2EcL8sy4W6rt9IOpxq2m6bkYqi2JJ0ouEpSnJm9nw0Gl2FvfFKQkeSkG+IREBmtj0jaQOYb7yOM7OxpCu9Xs8BL+q6fiDp4BShXB4naWO/Pov8PUrt1P7ss6qqdszsUX65BjC3Rj2l2Nl2E+9hVVU7SmHPFkXxwTm3mEZqhv9Pwji99OcQwjngZ+6VoXPuArApKafbnoIsUrPXVx1gM/GGgP1rn61IOrDfPgOejEaj1ST0e5+1a0RZlvONTXuMyab9ymTTbrd5vwDaih0B6vW0HgAAAABJRU5ErkJggg==', ('circle-check', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAADVklEQVR4nI1UQWhcVRQ9577/5v1JxowEUaPR0LgRG6UtLhVdtUjSWYgNKGJXLe6l4EZCsBuh1I2K4KpuhJYiNos23YgobgziopFulESF1FrEOJOZ/+e/d6+LmUnbYNG7eY/HO+fd++45lxiGLUG4DAWAcmV2LqvZcVU7rIpZGMZB7FDwM4VXtV+dC0d/u7YXxzsPtj59aPyBB+vvAjiZ1WQclSFGgxogBLKMgCdSpR1TfHLrj947U2/8vjPCc7TpXHx8Kh+XS67hnq22E9SQAJCA7GYPKAATwvmmQ+yktTLa0cbC5g1bgtAMgpWpvJLwjb9PDhbbqaIw4zDrfwsDzMxiPuF81dHvfSqfv1BslUJC+wyn/f3uYLGdKhH6/yBKAFRIX/6d+r7pDhUMpxcXkVhcmnlSHH4A6VXBexGZDZYwJgSBqqdQhYmDwazShANC4Qlfd0EVNiIyIJkNOjQkMnFIYVxY9fTtqqtv0kFJQBXm6y4YeUIMdgSV2aizMCDUxYWcYgY1g1Ggvi6u6uqp2sLGe2U3fgvChm8RlRlhRwTG2RiNBMQMJp7od/XLstTvQkOERKyNiSvb8VRtYeNM+4t9z+TNbJVGMcAISIxGkPuERF1tWAoBU4u1aC+H7vhzsbCvapPOl+30Vt765Uz5+fTTebDLmeNUrMxGstFBjnUB0BUCJKgGc56uCviYiz/2e38Wr6S/9PW8tXm2fXF6ztWzK5njI2XPEnlbfzL4oB6LlZlroSZPlcOXzKChKVK29bN8fuO1gb2m51zNX3GCR4vCkhDuTiEHT5aVrmcEV+G5H5UN/EVIua0xNOXVYmVGnMgFhX3gHB4uencT7fJ5Ciuu3lNnZtCQUyCE9Q39aHpnaSMniAx0ViQckLy1eT0pP/ITTkwtji6SkLIwLXua+tFsL9FQgNUAxw8nWpvXef483LF8KlQufO0bcuh/e1Mt5s3b3kSxVcqxdRhbW92+2Xzs6Vo+mXkhaEAaTondUIMZkIRgPpn52NW1/o7Ns7XVxTpMuAy1JUhjYfPGrZu9F2M7vS8OnTAmLnjKsO0QAnmNDGPixKETO+nszap8obE4HD/L0N1S7pq0lx/bnzE7rorDavbEaNIK+ZMIrkaL58JLv67vxf0DTxLd7shMFuAAAAAASUVORK5CYII=', ('cloud-arrow-down', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACIElEQVR4nJWUv2oUURTGf+dOkp2zG0UwGERSWYhJFR/AIoUWNnaCKOKjiOBjWARs7ATBQo2SF1AUtBACJiAKghhdZnd2534WuTfZ7G4S/OAy3MN3vvN3rnE0LB2AeAzvWBhQjNlCOic6jt8FMD8/vyBpMcb4q6qqbyOimRcz90hhd7/g7utlWf509+juu+7+ot1uX5niEyYEklHufh7YNLOL0kFQM0NSV9I1Sd/NbKnX670Hfo9Wk8UKoHH3J2Z2W1IfmJvSij/AjJm5pJ0Y471+v/8mJRPzxAJw2t2/Ah0OT7IHbAJXgTLZhsAMsFNV1QrwN5eXs7oEnBoRagBJ+lBV1XVJH1PTh8lHwFKr1TqbWxWAYVmWd4FnHN4n22uXDYBgZjWTK9IvimIlCcfQbrdvmNk6cG6svGHKrAPE9FWyZ86spOfu/hiYDTHGR4nUJNIwTe+hma0C28AssG1mq8lO4of0ve/uD8zdcw8yYhJ9V1XVGlCnZg+AlrtvAKspgZBLlLRr7l4BLQ6vQDSzIOlTCGGt2+3+6HQ6izHGDTNblhSZ/L0UgLdJaJCiCAiShma23DTNK3e/2TTN6yQ0HMlov7fAls3NzV0OIWyGEBZGt36k5HDM/SAt6Vao6/pz0zRrkl4C3TFOdtTYPaMBvki60+v1nubtjwBlWS4VRXFmWuRpGAwGg7qut9gb0n6gwORz9D8omCJw4gM4BXlo/AMvzukM3B7SogAAAABJRU5ErkJggg==', ('cloud-arrow-down', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAC9UlEQVR4nJVUO2+cRRQ958738GvXBgxIwNoWFkTYNA41RVIEBAaliWmg4HdQmCgSFPyHSFDaTbC2iHjJIJEKASKECCFZxEgIicKwazvfa+6h2N04MUQmR5pi5t45c899DHAfSKAE0zrsfj4nQgK1gXDP2fr/I+VxIhICAG09O1ul8fEsVHs899vvQ7vhXQDLIC7AR77/IhsRHWw89WQ2nb4P1ysx4uEQsG+BXzdFfCd/fffbY48bCR/tk5EMADq40nkiy8OXyYQtxr6DEORoWcaXbSy8eNidO0fgj7G2dfZu2vfkzt93qxnkYXlwEEL4IJkKi+VeUzZRkoYyopAAkwZepexH1Lbdftqv1935MyQkDXhMAjcB/NWdewjQa3E/OsiMBIOBEoqq8k+KQkUa2AqG8fLAm5BYx4EPdeVUC4Ak0LCNsLaGmEaeCglbTQRJUEBMchOgH/LVWy+Rum6peXQ0NIRy3wWwU+TFIwCATZjxDJpya+GtsQl+LB0lEwBhoMR6IIMVDAbCJMAMIFESYZmEcAFuRXfu1WycH9H5mEeQAIc1bjxCACaHFZsc7hsz0AUISPNU3aq7cPnG5lJqAN+DoLJSJEEJTTZlcPdLFn2F1K6+eSEltWvRV+B+KZ0yQIgQrCoU05nw9jPjhxdZdBca4qjjJXiSkZK+6/fs7D6qajybTGani3rvz5C32/4FyJWmkjiQrCSBR0fPINTEUSeTsKaSktxOt9p+rZOn7UfP/9zf79l0q+3XQm6nR0RDf8YGQY4ZA7CdThjdVQ/SAJGwsh+bJLelOuizYmv+fGL6PMltqezHZkikoZImySgSO+x1558bC/wqnbDZuu/3DJsEzzMaEgKNUFbyUUQjZBmBQFS3/Q1rr966WRZ2Npb+KQMOjAAJGIFgsKoWykNXVQvBYDa0kQAN0alfbvebN/PVXzeodRgvDvpLVxc7iJqpKgAZTkQWYn2jN7nz/NpP1Z0vSuuDsTr5+n/j+P93N+mDrjtB/AOLmJq2TXTKpQAAAABJRU5ErkJggg==', ('plus', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAABBklEQVR4nL1UQWoDMRCTGpMwfkPv7SWlyamP663pV/KWnlpoDukD+gYvCVnUi00Gs/FuKERgtAghz+zYBm4EZg4xxmcAodKvQgAAM9vEGGVmb14fwl0jTAAgaZn5yevXhgEASB48tzAaJomeWwjVt29hVopzPHM6nH6qw06VqQcAkkfHfdGHwLwWZvYq6YGkckvMlb6QvJf0C+Cj6MVH8qfruncABwJAjHEF4HNoN+ncOXnxt61TSl8BAFNKezPbSHpsVSbpUmV7TDnMZrbNh3Y75h2bZi9pThKS5jhPsx5CX4fV0yymsoFcyOBEp9wAeW5hyg1YeP5XGMld5u8x7xTU79lt8Adf2nXZpTctmwAAAABJRU5ErkJggg==', ('plus', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAABc0lEQVR4nL2SsUscQRjFf9/uugs2aQI24jaCQjBoKrszbfqk9g8JXAT9Vyy09QSrtQwJREgIpr0gITkrQeRm7nafxblkb9nV08Jf8+DtzJtv9g08EwagrBPpJF1X1omqfhNB24csIwTw1/1PvIzP/M3vbtV/VNjWJZrMoTVygYrXU/5jwiq4mrYyS5jVtJXyp5J1ibZeTV0h1AH4SpgOCEu/5PQn9naH8VRYaVTIAYY9eQxk8vaBvPQbryBhnKaJv9bHKAlWxl4CDGEYAjaDJFgsXHEBfK74imKz8Ui/4gF7bPedAbjjdCNemPvWeOZVjrsRybzBi4ZXEYL/N3qTvOufRZPJOB//He0Gc7baNFk4Hyx6V1wwKBon+zPgXHq4IIa9pX19Xdawt7T/0Np72wRyL4sRmCwu26RWwl0x7dxtxB2lh/qyLHeUHlb9JmZ5tKppK7OEJTV9Qtj7iRSyH4SA8b3qPwl1O5E7SdeV/S/rWbgF6iOoF8V64AAAAAAASUVORK5CYII=', ('magnifying-glass', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACTUlEQVR4nJ2TO2tVQRSFv3Vucs/sudEgGB+NIGrtC7QSUbHxUQS0thK0ECsRC1tLsRP9BVaK+GxV7KwUJPgEUQJaCIq5oyazLe6ceHK5sXDBqWbtb/ass7cYqAIygJkdc/cTwE5Jq4G+u7+VdFfS1bm5uVmgAywwJDWgGON6d78OHJE07AMg5/wROJdSujEKKEAxxrXu/ljSllL0XNLdnPObqqpWuvseSUcldQHc/VS/3782Emhm92OMbmbzIYQLwNhwV2a2y8xempmb2UKMcWc56rRN08XgBdRkODb0EULYEEKYLRc/bHkXYQ9ijNnMXpRnjy0x/FW3+M8U2M+6rje3gZW77yiQm4A3WY+AzQNy99vuPiepK6l56gAmaVUJ9V2BLicHPKX0BfgCIGlN21ABP8vBin+AFjU5ORncPZaatATm7u8Hjfm+1jNHqQMopbRV0pS7k3OeaXVNJem2u0vSoRjjdgbZdEvX4u9PccAlnS9D/SGl9KycDzKOMa4LIXwu4zFT1/XG5Vozs0utOTtZQJ1h0/Hyuz2E8MnMztZ1vQnoTUxMrO71egdDCHcK6LeZ/arren8pH284DXnBzE4DV1or0wc+u3uUNCUJ9yWRfnf3oymlRyWG+WYUGuBu4CKwT1JsqgrkNXC57OstYGIION6eq8Wl7Xa7WzqdzjZgXc75h6RXJewEEELYK+kOsKIAD6eUngwPabNGozagubACfhfgPaAHfMs5Ty838RVL99PLBU1oY8B8Ad4CVjVd/6/GAeq6PmBmX83s6R+jGecCJd5t0AAAAABJRU5ErkJggg==', ('magnifying-glass', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAADUUlEQVR4nI2TS2hcZRiGn+8/l8xMUrXQaAXpTKpd2I3WQl3JZHDTtEmraNy6bF3oTsRFmHahgoK4k4gLlxIvNe0ULwuT1p3ETcXipTVNKFqMeEsyl3P5XxcnE2KM4AeHA//hPN/3ve/7G4CaODuLB0g/HXnS0NM+47CX9jizjjmuO7NWZz1/c+iJ5Z81Q2BPkbOtrA9a+2Df3XHFvRU4G3dlBwbkKt7OIBVZ6m/6RM8PTCy9uxPQJIyL1buywC6Hg8EBEpH28iuStTBdM+w2jEcEE3HZxQjSNX86PnFjejvQJKzbql0s3e7GsnWfy2sqqiy9Zg2yrV2TT0aOmPROGNn9WSqvPDgSj1//aivQ9VrVx0oDNkYi8kxT8fGlV5jHa64eao7NJz66+GWauqNpolvhoHMiewmASbTZsXeh9rEu3+u7rerXEqY5wmYTt11czRyMATqztWc1v1+9VrXXmb3nvr6BAE7oIQwz8aEZgjpnN5z9R31zNZMwmZtN1nw7HgpiF4aHARjdgGHsJhcB9mPh3aV/cQA4g8xQeU+yImlFkeHFncXHOmyY3sPAO9tVbF/fGbZRf/7mSoiKeUB0i9NiACfZIoEpz9Uo1vyPyeYJJGxA9kBUcsO+7RH5twCsFGM4czZLKgsjO9b7qHrIGmSaORiriZOK6KhJyEqxpmEvuIojTfxyuaMFCWOy0NjWWtW9kbgSDwXDaUff5Wk+Vj65vLjTcGmr9nJYshc9+Kyn0/GxG2/zHq6fMwPotUYm44rN4CFN/E+IV3PLW3/8mtwavMOVy0HpkDk9F0RuPOn6zEUo6/qj5ZPLn2uayE6RAlg/wZ3Z6jNR2d4ISkGMF71V3zH0i6AyELthBh20PVkqgsjIvVbThInKiRuXNEdoDTID6AOTVu3hIGLKi0ZYchUiAw9qezz6wWd63eSuKdC5KHZDWeo3gQvThyPr67H1jumz/QfyXA/6XHtdaOve2/dROV+wxlIXoH2+Vo9iLoSh25XnftUndjyeWPzCtgos4TgDttMN2GjI7zg7RZqcr9Ut4mI44AbTTv5Xjh63HX9q4uZHcaPUi0CuICbxRQ6hr1H7fK0ex3YuiNjda6u7I+z/VN/F1XP7Hi0PBe9nXV39G8hwvhWtZMWzAAAAAElFTkSuQmCC', ('gamepad', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAB4ElEQVR4nK2UsWoUURSGv392N3NnJCqLkohYaCOSQisLC92AoLWlaJNGyDuYyqewFPYRrEIUbUSxMA8gCBFMsBAhmb2oO7+Fd8yw7mrA/eEycM+953znnDkX5ihN2cv+Ymvk9K1nHej8w8EsmM4kWdZECSGck7TcIpym2vZujHGnfb/xPA4hXJf0ELgGlEeg2gde2X4UY3wJdJRo7kl6Ikm24bAWs9I2kEnCv3Q/xjhUWZZXbL8GFoDvibRJsZ6SrgHZ/ijpFBCAb5KuZnVdbyRHP4AekNkeAFuSMmDccjSWVNt+GmO8BNxNARfqut7oAqsNtu094F2M8UVRFCu2l4GLE1RdIAL7tnclNfurKorCKWIHeFBV1WPgGHAALIYQPkjqNynbfgucBXaA85JOJ2cohPBF0gnAtj8nsttFUawD6w2ZpK7trdFodDPP8wtZlr1v0WL7awY8T12rJS1JupXn+QC4I2kl2ZQuLPb7/eOSzgBVoh0n+zOVZXnZ9psjdLPp4idJJ4Eine/97mZVVdu21wBL6nE4DXWKaFqzmKiKlHovlWetqqrtDOjEGIe2B7Y3U+GztDSx2v/cge1N2zdijEOaCeDP2VyiNcBTNLa9Nzmb7QNzezXamst79t/6CSpL2ZTlEkxIAAAAAElFTkSuQmCC', ('gamepad', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACpUlEQVR4nLVUz2udVRA9Z+53vy8vMVFqSwyiidiNCOrGLEQ0XUXEByLoQnTTjeD/YK3iX1G6ErJ5giiN0lqq6KYoblpwWXgmgi3dVMjLy7s/5rjIDzQ2XcUDs7gzzDBn5p4BjhE87NDHMJwH8MV/Ywd4G8J5gJ/A7xsfDBCkBxS4DyRwMEDYfzd7TiNRAUCXn34iuz8Glx1ZxejR7DZ5axNA3cv3RgMEEnX7q6VX2h4+yl5faozTtKObFIDsdat8t3Q9beMzcviTBggEgO2vn3yvnQ6fh0DmscMdDgI4mra6joZI1CzVSX2/62+scbK++IIF/gywLcUzydBFWqlCrXAS/6YrqG3JlPwPB092HadKUVLFsgE817TWlqwy1VnsIi1XrbjjWncimLA7yz16tZ2hp6Rv7o23n3Ho3VLlsWUL4JwBOFN2XCHCvOpOyn6lfX34I6EvPftvhPSP9Qk9CyB25t+5u0XhNgnkiSTiDCfrS3KhTs1a2NnyD3pvDC/oynMzXL05unvx0dmHF2aHwXiiVHlsaDn7ryQft4jNmvRUiHaq5N1PZQDuNQbLY/c24NPJ+uJlrt4cpfXFD0+enrsuaa5Uldgzy0XXuv7vL1b4yxSX22incpKaAED4ywD80EwZa4Zb4HwbbXV8aXFF4FuI9qxAAthlS8zq29Nzgc2CQ9u5yknU0BkJfM/JpaXn2eAXA9v8gG1KUNeSKetPAI9YYK8Wz01j0aWUKpat6w9vqPhZNNDUTIhG2CTJq8MBUIIkCAAmSR4DF0j0VIVuJkQ0UEl+9qH+8IZpgND1N9bSSCte/CqIUYy0rqF1kTxkJgDBCBhGtfjVtIVXp9/cWDtQwL629rUJ03xOfiDgw4it1bHzzvRrtzYP5wM4nqvx/9yz48DfdEtxR/Wymn4AAAAASUVORK5CYII=', ('trash-can', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAABxElEQVR4nNWUsW5TQRBFz933LHnjjgb5N0DiFyhpEKnoiKigTMsnRCJ00KE0iIKaH4iEBPwFEQ0iki3bIbuXwrOObdkI0THNvJmduTt3dubBHsk5n+Wca875Oufs0DXnfLYvRwDD4fCxpCdhy3Yv6R5Qd+Qk258kXQMGbPvNfD5/28A+d113x/a+S/eKJEopX+bz+d0eIKV0VGt9YLu0aiV1+wAiDsCSupTSh0ZTgEej0W3bY0nVtv6iIttOki6m0+l3QD3QAbWU8qrruoe2aXQltUo2vrcovgcOgZTCXyVNbFfbV2t0akuOS+ra2ZXtKmlCPFTiRhRlD2wf2z6RlGxf1Frv2/4W9ont44hLrcfbYCtQ4Dyl9DWo/FwsFh8lXQKE/3wd5E9g2B7ZPgizA0ahsX1ge7QrbycYyx62/hgooQn/rmHeC/ZP8v+BdfHssHy1vh2Ef+eqrYOtRlvSZUppEmYBbgYzpUkbk+28fs05AGqsztNSyq20XJDxcDh8AYwBSimHkn6sbcNgVUQAXuecn0l6GUEb9CVt7GRIjY14PpvNToG+/TUEDHLOr4FHAdZ60+asi7gSlCvwbjabHQG/AP8GQQTxkbb0+/0AAAAASUVORK5CYII=', ('trash-can', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACaElEQVR4nNWSPY9VZRDHf/95zsvuXV6EZrONromfwASkQyob0cZIlBgbia0VLbufgA8AHUEjsTBCA41akdWCL6BxtYAQE+N1j/fec+55ZizOvrjsLgUd001m/v9n5jePOCJmd1dv1wv6qGvDgQTkqpa1s/hq4eLm5cM0AmjvrX5SjOyzfuICFEEBnJXwiNhrlojAgJ8keiCKkUU78ZujdzdvFQABX9hK8Wa15WDbymnAXrY/FnUOAAeOG/ZrdwwYzHr3K/Xj+fvtNPLOtPJIh1o5xFh5O4t6S0kW37K9kiRi68vXl4+96ivdP+bk0FEsdyMpqhNuzR/25PjHvz2NQIrvzxf88KN3Z177ulouP2D8v1U1MNhHeCd34KTRPZ1/U/38+yXePm8GoHU8Qg2Nezv1Ls+cfua0jXs3cbwNusmQ9zMnz5x26h2Ne4QareP7AStEYOXISneueuZ6dSpZBE+6ebwDPK5OJfPMdXeuliMrCQztITmA2AqE2UPEI9VC8Pfie5sPCMaqBeIRZg+t4ADXg/cKUPYlOaOBT6S4v7wEkQiQM1L2pX0sjzQDMHlo4IAIqoWMtq2FY/JDZYeavWC8bGbhSRpqHggmxU5JwghPzzcLDfcRhDOOUIPAUNaFPxtCjiBCTSTGux9jRwfsvogoEZ67AONz8NPeiBArs+9Wr4VY8cZBfonMX7kLT4UG3bNmBhtUutw37vVi+pQIusZJiVeKJVvrp07fONWCXUSinbqn02bxLxu78wSIa4i33ijbPL9R1vqwn2MRmCAFBBEZKWnozxJelPi8jTt1Kq+sbfwyX1sn/gNTxjOOUSgGSwAAAABJRU5ErkJggg==', ('file-export', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACIklEQVR4nH2UP2sUURTFf+dldzK7WVlSpLFUwULsLAQLW1EEDfghxA+QykYEEQRLBWvBzkaCtcRCQdRGLRTEMoISEjL/37HIbDK7WffAhXlv7jtz7zlznzjCChABtWsBJVB11mYBlKbpZUkPgJNtsoBaUmL7DkCM8UtRFD+AJaBZRLYtae3YCwnb68Al4GaSJBd2dnb+AqHt4BhCSxTbqmIb5aRK29uSThVFsTkej1dnpJgmaw+FNiF0QkBlewwQQrhYluX75eXl053cKfT+95UWZ/r9/uO6rl9LymOMJ0IIRae6KVM0GAzmOTQxYg94ZXsXcAgB25+yLHvCkXaHGv6P7BCSpp6bptnM8/waEMbj8bhryrG+O4gcaJa3sWc7l7QL9IbD4fmyLLfTNL3b5vYWkQVJfUlpGyNJqe0UqPf39z8DL0II99I03QDqeW1GINj+ALzpahJCsO3M9h9Jle2hpA1Jq7bvzyOrJfVs386y7OlsuYPB4EYI4aVtbMPBuPUBzyObOJkBvzr7TVvl26ZpHkmqQgjngOdAHWNc783RamLfADg79UIixvi1LMtvo9Fora7rZ5KC7etFUWxNJmAeuuM1GbEoqQJCVVUrkj7avprn+RbQn0zApIWF/xxg20tALIriJ3Cl3Q9AFWz/5uBqmZ3N2UiAJUnfW4J+e+7Q7R5wC5i9z+a2bPtdkiQPsywTUM920j04e9POIgL5Ig3+AWABBH8TmNlLAAAAAElFTkSuQmCC', ('file-export', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAC8ElEQVR4nH2Uz2tdRRiGn++bOffe3Js0XCG2BI1BBUFxl4XgImRXpBUJ1B8Ld4IL/wAXImmLUAqCggstui2IgiLEqKtSqQvFIm7UhUKTgItWkrTNzT3nzJnvc5GkpMnVF2YzwzzzDMO8wl78u+M9Jgr7+58sALplcuLJh2qZu54A3BERnP+J1Cuz8xrkgmWm3dxxF5AmjksrDXkjAM3t5rexV9b/8s8I8iL5v2DRs38eejoVhg5RwIWcQbsBtlM0kWfj8fj+1vLMnJxa23RHRbBRMBWVqfKOWZXcq9qtSm7ZvLbKHUHEuRknw6M90ZWtyzN9EcwdGQkzw1VQEURABdQdVUEwSy5MYhAfCM/0+vrT8IuHH+Ms4kvokWuKjD4Fc1B9vGWt96j8252Nsuz2WhORWMm5XTs/e/+jHKHvPgshDQyc85XWH1Qb9atBi9dQf6nM6TQAe6CDhnE0C3GDGGQ8dPVlFGiAYwG9W60AHwL48kxfTq1t+hIq57DRZoCDNdlTvW1ldcfKese2uZ1LF7nrV+ZjPTf7dO6Em+VXM2/LOcyvzMeRZji0O6K0VIECgAxMBmSQO7JwtQF+rb+Z/bT9YHG+Xp6tZeHqRamWZ/0Qx2Ihasmvu/O9uauKmAGdrnq90wxbnbCRKk+W6WqbN4uW9uthfueomWOhLZoq+2Ts+dWPDi+XXz/yAv34ZbFt0BjlwFIUx03eGmXmKog5Q8HX9idBcqunWg3yDxS861YkqZun4oRcpqFJyRaPmAmIO0RlLBT6xL1DMtARZEd+b5+88YevnJhqup2PXUXTIJ3uLq5fU/fRTdBkvCrd9kfdeE3p5u7JHUXaPVH5JW3ac93F9Ws/X6KIQZHsZBzlYMWM+heCC4Tdj756AzgJ4EuovE6KZn6rfSxMMXQO4e6LGS3GFQb5TwC/REEf4wy+3yIxBzmTS79gxrQ3+312RMlDIdbcan5s4Rf3WqM5XJb3Nh5u2oOZBphomSyslqO9d/MvP4aQDWguipAAAAAASUVORK5CYII=', ('power-off', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACiUlEQVR4nHWUMW8dRRSFv3Pf8765GzuIDv8BDFEiHCGlRBHpEBINJUpAQcJI+SVQgADJRUQBpEoVUCgpaCkIIQjIP0iHcEzmsfbbQ+F99trY08xq5p5vz507d+D4CGA6zBOAzLyVmc8y89YQMzkRd0w8/u6B/WEGwPY1SWn72ih2HBdjwCGoaZqNtm0/z8wrS6CkvfEM9Jl5pW3bz5qm2RgDpyPQyxHxA7AOXAKuDs4kCdtamgU+Bl6LiLebpnm967o/gVg6y4i4K2nddgU+BZbik0PAJ7arpPWIuAuUw/QycysiLh4Y8Qe11nvAyhmwlVrrPdsfAo6IS5m5BfQBNMBNoLd9fz6ffzOAFmfAFsB0Pp9/Zfv74czeB5rIzE1gw3ZExPaQhs8AHUs3IrZtB7CRma9E3/cXOCjELvDLADrpav8Ud7b9EPgHmNq+EBGxNlRrJzN3T3MgacopBSml7Np+KglJ56e2dwbF+VrrKvB0iPWw/lHf988kfTFeB5jP5+ckrdnG9t9TSb8PaawCm8ATDlpmH6DW+hNwfWSoH45lIemy7XPA/sChKaU8att2UUr5bhCsjNI62Yca9iml3B90j4AmgE7SbSAkvVlKuQ7sDe4mHBXEo7W9tm1vSHpj0N0GuuWfSynlYWY6M+tsNnv3lEIcjtls9l5mzjPTpZRfOeiAEEe9+eJkMvlR0gvDgX4r6UvgQa11p5TynKRN2zclvTXcgCeLxeJq13WPlzBGwJci4k5EvApgG2BZ/jVgVTqQ9H3/c9/373Rd98dSP747y/dslplbtm9IuijpsEdt79n+TdLXtdZt4N+R7n8X8XADmGbmZdsbkp63/Zekx7XWBxx1xDie/wCVWRAyWPW0pgAAAABJRU5ErkJggg==', ('power-off', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAADaUlEQVR4nHWUz2tcVRTHP+fe++a9mWRSCyIGhMyQkmhoNSVQF4KN7sTaFrG70iIVbCDUPyHtVhcqKMGFoNbVdNHYJKALmbYbUau1KjERIYmLWkEJ5sfMezPv3uMiMyGt8cDlcM8953sP536/F3aZTmG0ftSpYrSGBWjOVif9V4ON5mx1EkBrWNVO3hSGvezBgy5YNle5qrcOaDZXubo7vled6wbkEiGdqQxHD5tJv6aXObb8bSe9Teh4gFOE1mz1SPSQnM7+Du/LyZWlbr1TxYgQ1ucGnrCOL03Z9rfXWodEGO9cKLu9CJrOhrfoKzxrN8Ir6bWB5+X46qIqxnARfq89VkyQmotNv7+bN1HeUd0BuX8cimB42/+RN13R9BuhpvWBhItst/dIyZ6P+uxBn6l6r68nx1dnuDIS7TncKyNR8uLqTCvTCd9Sjfa5Q9km5+USwWhtpAByDkdot8NcfGzl8q0PxiJY8HuCseC1ftSVTqx87FthHkdQeE1rIwXTKDZHDQzTVCPKtCoyNvSd7g3UtRuoIgamSdVYkeF20nzKmBBGopJxWcNvxpH+IIIyzgNdaX7fdhwvgrbwd7ItvxUVjVPREWOtlNWCiKxTLm7+d+IIfc6xx4NkSWETZEMdiNDncmU98qCqfVt/NnuBDQBOoQCCeZO/2g3BvLc7DrBf2z2ZmrLkoMI/TlUW2o2QxyXbi/pRVe5xHSvPkQMUXlr+BjjTBRAhaB2nis/m5XDca3vajZCLmAVTSot3ArpIUYIKEyIo5THRDkl39NqRjYJQHhMRVIOZIJEQ0MVoK/kRgNZc5YLeHNT882rIZitnALSO64hadlYNq/VtCWazlbP5F9WgNwe1NVe5ACA6hWF8oNDe4uuoxz6Zp5oGwkT8wupH/0eMbH7gVTEyHSUmzjb9T3EvR7i+2pKuNtP56pC13HCJPBpSxYfwmVjzofOt21Bcb2aNfVEpHlUfzlljTphYyDO951MdT06uLKlitufSBbw28LiL5VObmDGcQKpkDb8pIhuqWo5LtpdEIFfyVL9vboXTfS+v/tKt3+FON/DruwfiylB+3ghnvedgITERDsihlYa2tfwcMJ9ES2Za3vgt69Zt02g3Pzv/EkB9CvfM09XDxjIc2rrfRLIWPEtRcfl2lza78wH+BT9PwIx7IhI7AAAAAElFTkSuQmCC', ('file-import', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACK0lEQVR4nH1UPW8TQRB9b8+XzPosWSCgwIKGgh5oQpmGlgqFxBKigP+AKJEQDVDQRXRISIiWggalIwUSDRSkpovk2CjCexjvDoXn5PPlwkir/Zp5+/bN7BKr5gAkERmSfA7gHABaU+tLAFdUdcd7vzsej39VcWwBukTyAICvAaA2noUQznvvPwIIIYRbACIAuhoYAUBVrxpQrAGtWL/fz1T1kOSmiLw3v+RafFOD0UmHlJyqngUA59xt7/1eURQXOqf4Vxq1Wq/XC0dHR3uq+ltVZyT7McZ7p4E1TY0xAeSTyeRhnuevSKpzLmVZFkMIvfpVMgBxfX190zn3yYKbMtTXZs29Ns2ajADgGMC+AVUs1xpNnDl0jFnH5nMssvmHZASwG0K4SfIxSWKZpJXmbGNutOckpyQ7JHOSYofcF5GN6XT6NKX0iGRd66qo2el2u9cAXFRVktQY4yCl9AHL8kgGOgTwvSzLZyJCkk9qQAtU770umJtIql9DCNdP0ZAmxV8R+ULyhsmRAQBF5A6Ay7WANZJnavOkqmsAxkVRvByNRscicpfkawBSZ3eiykVkwzn3ub6mqlDVrbIs34nIFsm3WH38AJZZpPVRVQtVnVtiIskcwAsD2ib5pjqjSaZjd642o4FkWJRIrqq072YAYLuNURXfVrSuGUByQHLnf0BofEFqgQcAgrGrXoDa1duAqjf7wzUWXVmWP1X1AYBDLKu7KolWRgC+kRz+A2zR4Mg8+90YAAAAAElFTkSuQmCC', ('file-import', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAADEElEQVR4nI2Uz2tdVRDHvzPn3HvuS9IUQyNiMK/ahQt3tQi6UbrRRSxxU2ojSDf6LyguahGULmwX7oI7QWhFsGkEC8JzpQvRlYIFf6SLIgii8b3m3nPvOfN18WKa5CXgwFkcZs5nhpnvHMEuI6EisLi++IoL+r61OGYGEYGQoHOQnNGEkE/Exq1s/a6rc6//usmLULkE8zugi2MQvzjxSJfzqqP0kpEikN0JIVSkMIKml2b69gIHeB7PIRNQ3Ql6YvyoSd3jRSW9GJknQNu2aa0T8o9izp/u6uOf4G2IXILpRGSGgSBwMAgApE1KwRwyUcz75fap/oC3HnvQHxYPgIfBRp51SQxQ271mZG0Z9GiM9uphsD1GghBYzhBfajHflq8VDB/88/eIs6U3ZJdDFWf+F8w7iAvqYm2WO0oZ9Gps4+VQFogAYB0Q3QE9210RQFUgG4dtbd+EQhQAY6Q5lXLPcaiUhA4G8AAcB/AgFEQCkEFEP63ZTFbD0sYzXWtvlTMqorCUwWxgzvePF4EBsP+qadexhSPqgxIQFFCBL3ChXet/Wr54591mrW9h1r3XjowksFs+EtcWT5Y993Csk4Qjns2QC9UUltqaY3kQ5ntapZY/l114Q5ZvD5ub/TeLSt/pIkWAnVYJbz1KzHugJXBU0f3Sfl8ubTx5yFQF38HLKXT1Wv/basqdio1lAdy4svXjZ0uPxZgMYbpAHKUyVPpA09g4JWE+aNl1/GuYhlfnl/8cxhv9l92UfphbViREtgU+ofKttf7TvYf817jHsdcJrDakhufCmY1r8bP+OdfTj2mQnPburud1OMw/K6jvOvQWcrP52zQ2c4oNTURyOatFauxKOHPnWvy8f94V+lHuCDNQ9+3uzoXX4eQscn1j8XQ17b6M2wNwhYgl3iXwlQDn1UFSB6ruBZHgpGgdFOOMFIFYRxReFsKMrgCQnCZBRtA7yH3Yj+PFrnxxu2tYhyDOxjuJtiPj0BK3E+yryKpplWz4ab9j/NPeXFxxlV7JLY7tntYBUqE6QBU/WLIL/wIJLZg1VpbaWwAAAABJRU5ErkJggg==', ('floppy-disk', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAB20lEQVR4nKWUsW7UQBCGv399EI8FQaKgpaCkIiJIRwN0qREl7xEhlDQIHoMXoKBMAUIUNISKB8gjXMKBlHNOyf4UrC+OuUMIRlpZOzv7eeafseH/TMONgMsRsQs8ALwssOfH9te2bZ8DUyABeXEhIl5JemYbachYbjnn/bZtt4CjDiiAuq73JW0AM+ANcGRbkvrZdPu7wH1Jo5zz/tra2tZ0Oj1aVBIRn5qmcUS8/oukrtR1PYmI06ZpXNf15/X19etASoPACTAC6vLsr0vleQYcA5Xtk5TSvfl8/hLIo6EUZZme4D1zgXVW2c6ldIawmwV2sqrGpmlu2L7ae1kCThcw2x30SUR8sP2N89Hosq0A2b4NXCuwLkbLMgN4lIqUw1GxL1T+2wwNGwBwZvvM9mkBHOSc39o+6M6X3FkJqwAkVbb3mqa507bt44jYsL0nKa0CLoMBJNtKKe1MJpMfQBweHn6XtGtbq+6tglGyO6Enckqp/VN8BxvOVJZEznm7nM0A55y3S0PyIN5w3s2KXzp0Wqg04GlE3LL9RdImMC7+NIivFjBJ7yVt2q6GWUsaSxrDYjT641SVTN/Bxf/ZDvCQIn7xW1L3ecl26vldyv04m81eAPNVWv6T/QQ5x9DgHHCGIgAAAABJRU5ErkJggg==', ('floppy-disk', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACk0lEQVR4nKWUzWtdVRTFf+vck3vTJP2IVJ1EDdSRglBpIylCFRxU6Uic6ciZf0ERsRhE/xMnKR1ZSEHRDkVHOhNSaYMOtGqSJr6Xm/fOXg5u8vJhUoTu2Tnstdhr7XUOPEbZaP8524il5+shw+tKXC5DfFSjhG3IY6DEj+tr6SPpl3WbJBFAB2hvzX5eP50/ZD1gKkF6xDitIUF5WL7f/DuunHl3ZXWXMHdT+A02omy30fdW3JBZDVBSN2WnCSGMfUGVLo2Np7nJaW6vffHsFWll1UZ5R8Q2k6lyL26MX733/qN8+n3xyakzk5P3h/04nSfS3CTcXluceZNPfl3Le6aApL/8LRkuZ2B4gOXkptiYMg/uljbo5UZPtBulbc7mufHCZ1rgg3wAYII7BK/8ZjaXzeF6gOGFYnpgQFT0HeALAHm0hQATz2mBgOX2OJmbNzefqqt0shSsDplAwxGZceafQNI77Zez3yDWgF37AzlAVbcEv1glnR4MbGk3PtaIbJ9M6on0+igaATSCWrDtLhbFtK3ZI9qrfPii7UfpiOymSXm7F3cRP2Feqhuda1sXieooC/4TT9E1NhNVNSheqqeb883Ve29vVPnlUrzUnEjJUP4X2Y7cFMUaRHysV3/eWFmcOXH2reWHbZuuR7Hw0bhjH44DsnNro2dmZrBRrthyHIfYJZMOZkpEqoVSXJOwLn3Xl7BSXEu1YOdh7/V3+J0FuKLzoezI1KAXw7rRe1u3Zs9J/sHWxbExzW/3YggktK+/w++GVl9zKl2swxVptPFEmGa6mmdM8wwMvaCeSHsJCFecSqgfX8HoP8sLwz+HIfFaaZ0A2ZYks1XCXSqFSHZ09+AqE/5jeOd+yp8e/v8eu/4FYmw2lQoahikAAAAASUVORK5CYII=', ('stop', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAAAv0lEQVR4nO2UPQ7CMAxGn5NK7bngDEycjwXOAFyrkeqaoQlKq0pNKAMDn2RlsL+XfwtzeUAolwG6lqiBrPokG61t24P3/mRm3QbcRKRX1VsI4ZH8wrQ1jaB77bJU9RiB3qUVOOfOAGbWm9lQEH3uA6TJJvFMB9rEKJFFHwBukay9hFn9ErZLf9iPwazSP6vPH6cyvZuhEDRE/7truEQfx/ECICKdiDQF0eU+4keHz7vGNYTwTP684Gv9LGlXp30BIlFpLLRa4V0AAAAASUVORK5CYII=', ('stop', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAABGElEQVR4nO2UvU4DMRCEv7HvwKIgVdq8SqRQ0tCQJh3vluYQBQUlQXkU0qZDAo7L2UuRH05BpxwRBQVbrmbGs/Z6RKOswNMfiq61nJvGxG99M7qLtPCybUPC3u8Ho3Dmr1eVhWTWKu4ky09Ulm/xVlrMtnxZgdeYuHoYjPypf1QusA6WBFYZsYoX+eViZgU+W9/RnGhukuWifEmlNo4PjFeHngvxw02AGf2hGiTzJEyQSYfFAEgYmN+Nv2f9Z4+wh3dtuGPqX+xPiVmn3W/FN5ZTEYfMqDvpGDWODLRLjYzl3AC80jRVugk9Fzr+zSxVhilNgXUcbU5Zp8bdYBTOu6dG/ZqK/Or5actv2v6dPAOQsKOSVl9J+wkFl4EieyfAsAAAAABJRU5ErkJggg==', ('clock', True): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAACOElEQVR4nIWUvW4TURCFvzM3Xu96eQFKQhMBBUQRHQ1IUCDEIyCKUERCUNCmIuINoIAGXoGfIhRpqEARokiiNFBTprC9Zp29Q5G7sWXscJpdzZ05c2bu3BETGBAByrK8EmN8ANwGloESGAC/gM9m9m4wGOzNxmnGUOZ5/lzSI0mlu7eJjoElAEm4e9/d34xGo82UxICo9qfX650H3gNriaRJySwRkBI6ECQB7AL3hsPhb8AsZe7FGD8lonEKMMDc/cjd37r7UWsDPPmtpbgeIANinudbZnYtOXSSokYSkj5UVfVQ0sekplXccffazFbzPN8CGsuybEXShrvHti8zaPs1nnPWcfcoaSPLshULIawD3VSa5gQoES46c6AbQlg3d79zBtE0PJU4l9Dd75ik5WSwOY4tSQCy9G2SrYUBknTBgOI/ijpAE0J44e47kroLqigMGC4gCelS7hdF8aTf7x9UVXUrxviMk0H1GYWV8jzfk3SJyWz9gzS0O03TPK7r+qDX6626+9dUtgNy932TtM3kVubB3f1Y0s0QwreiKJ66+/WpxH6ST9vKsmwlhPCDybAuutWG9Iym3mxb6rhpmqtW1/Whu7+SZJzM0yKEpLJhMiLjFPeyrutDJadunudfzGw1PamlMxS2io4ldWKM30ej0Q3gj6WDoZndBXYlnb5N0p6aIWlSjzrAboobAr5on61LOjfVm1O0+wx4XVXVZiI63WfMEFKW5eWpTXuRyab9yWTT7s/G/QWZUw2F6yJR0wAAAABJRU5ErkJggg==', ('clock', False): 'iVBORw0KGgoAAAANSUhEUgAAABMAAAATCAYAAAByUDbMAAADI0lEQVR4nHVUO2xcRRQ9586bfW/tdRxFCOSCOJjGAgoSITo+ASkBHBuauCSiCEWaUNAiyyKi49NAQxVKIyRkI0IiQQqokIUoMEpDEgPShhAJbPbz3s7MvRS7i+zFe6rR3Dl3ztwz9xID2AqEq1AAqDbmHstqdk7VTqliDoZJEG0KblJ4TXvhcr74+0+jPO7daH7ywOR999ffBvB6VpNJBEOIBlVEEWQ+I+CJFLRlio/v/dl9a+bVP9pDPoeL1mdHZ4pJWXcN90TYSVBDgoGZg7gJQeooYoKCMCGcn3aIrbRZRVtsnNm+YysQmkGwMVMEyb/zU3K83EmBwgwAnANTxN8APgfxinM4nBIMAEwtFtPOh5b+4FP11KdlsxIS2mN+yR92x8udFEToCRCGlNUFIrZRLN5+DWZfZHUBDIkAReir3dTz0+5EyfzS8jKSlOuz8xS7EHaTDhXtgzJev45MwPC/GOnDblIndqFcn50XCs/7ustVYRwYMko5eRIRB8QIUBXm6y438rwY7DSC2UGHR2AA0kGXIZgRdlpgnIvRSEDGJbE1OBA11MUBSGZ9EwbqJEYjyIeERF1tTJo+PJeRvOg74a/4TT4luXOg7eEM+HUB0JEDKwUXOqpSw8vxyrGLfOnXn2sv3H4+tO1NCNqS0YYKB/yumNmtLKMZ+i2xRz41QSxhyk3IB72vjn1dfnn0kdrCrXernj5NWCIBM2iW0QC7KQSvwpODAu8XRyAlWLWr0dfkOSfyfW9j9o0a+KRxUGPC4EmCV1muz86Lw48gvSo45nvADClzcK7o5whdhSpMHAxmoUx4XIql7RtJ+ZE/5MTU4jgXSLiYYFVHU9XR1DfAQp/HDw8tbd/g2hrc2WImDy7/1jfkxLA3xylEvx422psom5Wc3YJxqdnpmS3Erm4WRzIvBA1Io6aowQxIQrA4kvnY0c1e2xa41OxgCyZchdoKpHFm+869u91n4z/pfXFo5RPick8ZfhshUNTIfEKcOLRiK713N1TPNJYH42cV+t9T9k3aKw8+mjE7p4pTavbwcNIK+YsIrkWLl/MXf9sa5f0LL/2jILHS3FgAAAAASUVORK5CYII='}, 23: {('play', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACAElEQVR4nLWVsY4TMRCG/1lvsh5HCgoNBYLqHgDpaGio6KHiBZBAVHToJApqeABoQIISGqCGBpC4hpN4ADpESZvd7O36p8g42TuSXHI5/mYlj+fzzG97DayWOyG+UtL5cjgcnq/r+h6AHMCrqqp+WSwD0J52gQxAX1W/hhAYQqD3/o+qPrBY6kKWUpYoA4CiKHZUlap6qKq1qjKEQFX95r2/3pmfbwQGAJI5AFpybzrEFsA1EfkcQng2GAwuAGgsL1sEXAg3cLdtwdSKaLH7bdseFEVxx8aiFbLUqhNXtzlCshGRi865F6r6MYSwa10QS07VOvCkHHOrbpDcV9Uno9HoHKYn6R+rNoEDc6taAD0ReVhV1Xfv/W3MrZrZtCk8yVkXDYAdEXnjvX/nvb+Mzt6dFp66yK3aJsuyWwA+APApvg08KQPgSNYicqXf71+CVX8W8AigFZE+yR91XadfBreBE/MLlccY3wO4CaBK8bWv8jG1AJyI5CR/knxUVdVbi4ktvPGGMoEBHJJ86r2/auB0zpkmb1J5AyAXEUfyk4jsjcfjg7IsgfnZP6J14BGAiEgeY/wdY3w8mUxedvLbRWDgqC0zr0zJgsxiz51zuwZOFjTHchZXLiKNQVJCzyzYJ7lXluWXTk6zRseziv/LS7ToDb1r1b0+izd0lbZ6/f8CpjvClG+n6gMAAAAASUVORK5CYII=', ('play', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACx0lEQVR4nKWVzWuUVxTGn+fe+76vGWMCAXHhRyYxUHBVSDcFFw64HGi78R8QLF21S8HFIK7sH1A3CnXZ6aJNCSSiMJgWQheCy0INmVa6NG1jzLwf997HxWQmamsmH2d7ub9znnvOfQ6wR6gNu9f5qHAAIIEk9M/ymama7OcGdGVuv+Vna88lEN/D8ArCgekCqBaM2hfSfHH6Z/06J63MqlqqvyiX6l+2WjADFRJ4EDYlGBKxt3x+Lonh9xDlJcg5k9gxIhRajZWup83uCgB0OnCNBvx+4GaYpfTOBwigI5l4L+UvY7AWHxvHx9VS/ZuXCzOnGg14tWCk3bsj4Ugoclc2CRrC5j1FX0muZr4Yy/SkWJy5ypuIJGKnA7fXU43OThgSLDaDN+Dp9Djv+gf1h+Xi+flGA56E3jdVI+G7SujKSiq2YrDOXKYLq9XyzO2N9uwkryBIMIPmD+8MGpov1T9gwG/7SSQhkLDpCYuQh2ehwo2s2W3vnJGEDlT52ypgBajY9N6Cc2nNfOcf1H/Y/mn2HAkN+nAoOAAQIElXVIrFq+jtuP3UMC6oM30M6P+fQ8PfSGJA2PJvX6YJPyy27FkSQgt0R4ULiBBiOuXSYiM8zcZj3zIIHbpyAZLks4QmO25c2Ao/RplP2Pgj31GkQ1U+nJYJ50IenoVtHX1aJEhCyGrGGofK9+LXm/+aj7Jmtz2Y8wEY2LHc/YHl08Q4ZrShjI/k7fW0ufYE6Dsm+V9LHgmPQiTAbMK60It/hVdoZc3uPQBQBw6XEP4PDLz5LJUo7UqSoCiEY2M0LiX9drzT2+B81ly/N3BF7njL+wobVq7U+SQGvuPnNuRajf5tP2cDHjdHae5/AKkFs7aZ/emjfklPJi6btImgjaoXv7q1un4xbXZXBptov4sCQN8Dhju0fWZqfMJeA+nKbXu/dtQdulccdfu/Bs0MeKD8DwkyAAAAAElFTkSuQmCC', ('folder-open', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACGklEQVR4nLVUPYsUQRSsmtlj9s0K5geCHxgIskaiYqTG/gIRBAPhwOjwH5iZmhocGBiIBp6JJ+b+A88TE9FEBGG5ne7Z7S6DmTnH/ZDbOS0Y5ut1db16/R5RIQVALEasr05I/lHMHAgAZnYRwBVJa+1/JPdjjDve+08AegDCEh4tJDezDQCPSS60RdIIwK2iKF79RWST2R/20cxGAI4BmGDedwFYAzAheW88Hj8H4OrvasU0pGxnQTNrApcV9OCfpG8kxy2VAhBJ7oYQHtT2Jc1mvSXEbWWsgyPJ9SUCzpE8DeASAN9kkMwQNymyVpC0nntLiCEJJIeDweBsW+zsAgKgpB8ASsx4eEgciGrIG8X7AG47517jtx2rILbvDXkkmcYYN5xz7/I8fyHpeCubVVRXaqVtmtkUQCrpvXPuspm9JXlDWtWNedDMpiRTkuen0+l6mqZvJJWo5k0XRFS98Yx5niuEsOW9v2NmnwGcRFWDLvNEACTpJ8lhImnkvb/f7/c3SZ6qd+40qFDVLiH5sCiKr8yy7G6WZS8nk8kXAH3Ux7ELcb1utyiKCwCmPe/9EwBbaZrmksIRVItkAmATVY+kzLLsepIkO3VAV+JQH+Vt59xNVIch0Mw+ADiD7l437R5CCMOyLPfq99gDcILk0rlx6B2kR2VZfmxUA0CP5FVJ1yR1KaRQNeB37/1TtMbtf0d7tB4VATMT9Be4qeUkCdhoWgAAAABJRU5ErkJggg==', ('folder-open', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAC8ElEQVR4nJ1VTWhcVRT+zrn3zXszk6Yg2oWomS7ciTuRotBWN26Sumk2reBOKLiQ2HVU3LlwowUXLhQLEt1oJhsjmC7dKoqVQn+MggQNZjrJe/fdez4XmaRxOnaS+eDBe9zzvvN953DPEQDgEhweOS0YhbVrJm/DRp6NAxehY2M4PmYUBAD6X598ptXkqaqU7N4JJc+1X26G1eb8+g1+B48zSBjhTwCOJA/dmUsu0w+0UAGJ/Z8JQASpSr1YyoVi7ubyA529BQyXT8rlmV7mdaqOVgP36WKWaWZgbYmvbdXFlw8/dr1ED8TGQO15UGSXlIAcdCFVt0MSFBllGDADvYf4hiCU/IPk9iDQAFC9mDi57qy+LC+t3+AidM+BlN2OyZDiQTIO3mVQJGt48TLUWhog04pqM/6Qb+BZvHq7wi4h/UFiEoSAjUx0yImAUA7IBiW4l+CfhDzXp8MJeTIX/EhCIaA/QAzvRZyHhIp/gQgEZM/BOGjgroZFKNagXILs19xlMAD9VOOV/NNbK7gEwZmjXZ69xu5/D8hTPq1uZzNebB7f+SrFqauMdtwSAI5u9Gh2KCBwHogRXU8g5S1xYSt933r5ztVyufNtfsK9iC0AjcPzDiWBUz4vYaUTfS6u7sen1PtHfVu+CXdTIMRNRExYo5AsVvxcs2PqwrZ9kp/77ScDP7JAkuIFcEd9QKjPxNWBf9eMb2rctl7+UPF6uTyz0Jh2J0NlJjLZoCJoriXKxHfbs+u/+1jZG330s3bm34l3kwmGr8nhYIQVhWrYsl/ysv0hCdXmuTsfF8G975vaivH/x8A4qIBQEZILMv9zwBcQ2Vl54oXMuVWLBDFZOYxIxZS6spe6zbnbs1yCk3kkryZXxNEMNEy2FOhUJAarCqcLB2YRPEUe17bzeeL9A/dQsgG0FOWf8b1s7uave6oBwAv4XNq2sxYhZkejVwVBOi3TRnGs8xkXbynOT7hvjwohoVg7PVEj/4Oz19LwLv0X4ZRxTKD6JYEAAAAASUVORK5CYII=', ('gear', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAADBUlEQVR4nLWVsY4cRRCGv6qZu5me2czIdkJkB3cWthCWX8ASEQf3EoCESJCADF7gQCASJMMTQIRMRuIH4CwkkIELSHBkC4jY3fHtTBXBVu/OrvbI3MlMdf/1T1V11T9w8RKApmmu1nV9mlKapZSGlNKsruuHTdNcDYxcRKBbZDoCF4Ca2V1VvQ1UcV6p6itmdjewxQX+G+QOWDzLcDIRuR17Q+AGwGPfAldu+a/IV6lNJpPDAPbAs7ZtbwGvuXvOBKAI+yjOnwW+nEwmN0ZZSE5rqOv6noi85e6/i8j3AXgP2ItoxrXNdg98EfYRcODuX3dd9zZQCEBK6XURue/uBqjIkicizEQ+es+2bGFNRNTdj+fz+X0B9uu6/lFEbkbNJJ65FBJ1zmVhZI/vQsNWd/+l67o7klI6Br7bQbAqgYiIu8+AJ8AVEWl8GequNsw8xzoMwxnwODZsC2iAuPuJux/O5/NDdz9095OtDMf4AvgzeKGqqusppV9TShaD4imlvmkaTymd7IiOlNIncd4Hfgj/R1VVXSO+XgL93t7eS2VZ/sTmUPyrqten0+lfWynTtu0LZvYH0LLu7aHv+5cXi8UjoNSciqpOWfd9Bj+dTqd/B2kugQHDdDr9B3ia7yX8RFVnucQahIOZtawnLF/U5bZtLwU4T7MCRdM0l4DLoywdcDNrIhhVoK+q6lpZlt+wbi8BBhGZmNkHAR6P/+Du74tIG3YmL8qy/DZq3sv+/v5BURQ/AC9G5GO9yfaJu3/Zdd2Tuq6viMi7wIf/g388DMOrz7PP33heE/pz13V3FDgXkY9DJISltpQiUo5ryaakru5mhNWwRVU/AhZjVfxKRN4EzoCxKmat3qWKC+BzllN8pKoHZnav67p3cqZjPb8RZAC0bXsrpXS2Nbl5En9r2/bm6INl/A82OHetkuVvjbquP2uaxlJK50F+Hvanga3GAW2T5DXW6T72FDhlLRPZR9z9NM6HwGf/lZhd9A8lnExVH5jZQ2AeezMzOy2K4gGb3ZL9V+s/GglWUz87IIsAAAAASUVORK5CYII=', ('gear', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAEnElEQVR4nK1V34ud1RVda59zv3Pv3DsR1BprjJOQScgEG8Q0zzWC0Gp+gOD9C6xQ+hIw9qllmNcIFl8KqX+BVxKameBDESZ9VilEapomMSahD0lVbLy/vnu/s1cfvpnrGKZ96nk7sPY6Z++99trEfzkSSEL9SwtPJvISiEPuSGYoIVwtpVfax2/fgwAS2o7DZmQAJZgAAgAuI2gZZo4X4yPhSHYkAJYdKe4IzzeIF7EM4jLCtvFbyQmIhBOQ1hExWgxcgZM6giwRyjVOGS658whX4BgtBq0jbo2fcUr1S2aQr+9fgq5f5zFUAFBe3HuYDe9ZsAPVVCJgAjw2SM9+XbDX0su3rgCA1n8Wkf95wF668bl7zUn1ENhFHq8unEud8Mtq7H931xoIWuDpADYmU4n8Pl0JKhpkJVU5+7sQFYMdD00enPTze82Tt99QD4EAMF7deyI9wtXJd+5FQUNRJzcdOtwhEpQgEELdaEqQGdiYs7rKE2EykRfzZuUDP9U88eUq1TtUjFuDj5st+0k5ltdlhROAiECAAnI0hBCJXAmVIxMIAkQhq26GAVBq0sqRf5ZG7aNWpuEvmnN2uBy5EwgEjEQEETeIldoWKsdwMtGtyjFMbauJAYKIrLFGIJQj9zQXDpet4c8N1LWq1N3UDkGC/0CohDcKcjLIZ5PbUmFxKbktTUb5bKMgwR/iJXhqh1CVfgcR1wgAo4tPL8YUVwEezNVMFTm1LUz6+e104vZvHh6Q0drC281OOFP2PZMIEjwUJKGr00E+2Xr17k1qGZErqMrzTz/LufhXZQQJiAF0oV9WXOyUt77CawCJLCHgAwCP7n18MtZNM7RzhkiAhqxpfi6duvs3LSMaAFcPoejYwKewDckpRELC/c6OZ75mF3lWAsLZRcbNR7+RcD/WgpMR9Aw6OFQPAYAbAGMXud/3tjXgEgSAuRJIPNF/cOcx9RCgjWkWTD2Ewa6vHiPxRLWhFRdkATJojl1kAGZcQfXthd37mp34Po1BqnVdOXJjzjrR/Ay7yCTq8Scyu8gN4c2ibe2ckTd1z8AQmqE3urB7H1dQcby6cNAC/9xo2e5y4E5+7zcgPDZoXvnZqfMP9/6lezt/xJ2B+nWM9lZVyWcZzdRiNh35XTe8xPGlPadSy/5UDnM2MjzsnRs6ZznwIYF7Anamts2VA691/jBeyGmOoRxUJ6neoaJsDT5O/8cJHQ/9SvOpx48au59PAP4ODZIAU0FL8xaLjkXbrCUQqgyVE3mV67tUK6ToWEzzFlNBI0A0SAb7LX/66XTmisOLC39szYfXq7GuVdnXDCAjT0cybuuKBVm5psr6PQSGyOOhsIOToZ9LJ778lXoIMz8nofFHi4dS2PUPHvvLVj//wILtf9jPlXXNZd30yhefAYDWEcGF/Xzh9lUJxHYNmQFHi4Ev3yhHa3veac7b6bKfK4INQdM0H+L439U7rZN3zujDxYTWjby5YLaebXcoj6FC60bWMsxMnyCSEGMNZISRFvmJlmGbxJvxW8m3/flGXevtf/6ZH6emrYlYckcKAWPPuFpkHuepW/f1P7b/fwDo4o1ArSejnQAAAABJRU5ErkJggg==', ('list-ul', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAB8UlEQVR4nLWVP2tUQRTFf3fmZXdm2UVBsNFGJKCFJI2VCLaCIsTKxko7LTU2amfhd7A1ogiCTZAIfgAbo2Chn8AEEmHie+6fdyz2LYlRkn3L7oEphoEzZ869c48xhAdKwKp9yS4ck0HsIfwfDjo7FAYQY7wu6b6ZbTvn7u3s7KwzVFw2m81Tkho1ectut/vNGo3GWe/9J2DOzJD0Jc/z88DvGONjYLm6yI9LDCBpNcuy7LSkOSCX5IH5drvdTikVkpacc6Gm6pGIqwYcCSF8cM4tVjc+y/P8NkAI4YKZPQCajF/YUlIpacUAOp3OsX6/f0PSdlEUK8CAYT1UU/VfsENIHNPomAPIJ4UzgFartSDpLrDlvX+aUtpg90VZteqgBLpZjPFEWZbvnHPHAQaDwSJwGRiEEG6a2UNgrsYrVJG/shjjNeAN8KsicN77kymljRjjVzM7I9Wrq9nQ6Qz4KOnHSLmktZTSFmCSngCP6iqXVAIv93p+h13PN5mC5zDDbhlH0bgz5R/s/6E/i6J4zpR+aAYc7fV6751zC2ZGjPFSnue3AEIIF81smclmywtrtVpXJL0FcoYWqGrFzRDCunPu3CSqJZH1+/3v3vseEEfzPKWUAHPOvZY0T/15LkmroyRa2pdEn5lCEsGsM5QZpf8fdsDt5vG5ws0AAAAASUVORK5CYII=', ('list-ul', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACsUlEQVR4nLVVPWtUQRQ9d2bem32uWTUBBWPciFpYSCy0VGIjiF8QIZDCzkq0jB+FLjYW/gdblQQj+CJE0EJsRfwIKWKIsbAxidkkuvvm7cy9FlFQMGYTzYGpZuZw55wz9wIAZABaBCQCJRUo/AKpQImsclWgBCCIgLAM/rbXDAwRJHu082yUqMsSqBoc+u2ZD2+lAkUElic7d4FV7BwAuzKhBeC04sKxyfeUDZf3KaI3UaIixIRG1Y9GRRzC0Y8uS8uVONFXfMZKBLqZdxDA2gDBy4jRpHabAkXuG9dNBs2CvYuLdmMJyDKgR5VUIRYAumk1NBSgvZwyJqYXrsavbas+AAJ4NtxpOTU+KwJqpHyBF/hqyNky/270clAKrCPiPOd7BADzQ9vbiiXbFzJU49qHe9SLIAIigjRd7x9AAhDhzyQiUAAIg2tkXyGKTUmx3F1DBHFpZ5cp4BJ7mqsv6tul3onpH7KwVGDQXTaYAtC5AuPPM9NFJhrLSdId7TnpV/EmsxURIZ/xT+Ni+Ti6n4f6cMc5m5jr3nEkDEUrRVEAEIlZMnTQODIHbaK2Zl9CLY6gADmyWP+0pUSYdsP6mirpPfE8LUWxWXs1ULC63wTxL/O6/lxoXapcZvzTlqR9TmSC6inf4oVww+erq1xHxKHBAwQAX9POrmIBF32D5oyPbtPp8ZmfUVyz5r1j+bqmZV1zTgAgQ9vbULJ9eSbzcW3q7v/6oWbuYXmz03hmE9UVbwAcOrtFps4DQC3tOJwk0ZWGW0Nvyfg+NR7vOmkKlLoa142G9kEkF7ujdHp8JkvLb+22aD/meTVdEVAAvMAEzROcUcMWVYKY4Kt+tGWj+yoAOaIHvMB7vVt1P5fgZYQAIBsu91irLoeAagjUb09MvpMKFN38t0m0rjN0iWSdpv937Rqk69JhUJQAAAAASUVORK5CYII=', ('layer-group', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAADPUlEQVR4nKWVMYgdVRSGv3Pfm9n7z1t4phM3JFgEJVrKWogkjZUEFNROEbXRjYmVIEiMYmOhYdm1EhUU0aBBES20UjQIpk9sgp0WS6KLy+xsdmZOir2zmX15m4V44DZzzzn3zP+f8x+4tQVguMvdMN3vanaLpAY0AEVR3Nm27TMhhPm2bS+EED4py/Lv5DsAHGj3KJRBv5o8zw/FGM9IulIUhXdH0tUY42Ke5/dMFDSYVnlIrzuApAeAl4EnzKxwd4A6+TswNDPcfR04Byytr6//3stpQLsDltFo9EjTNMfN7JiZWS/pYAJCT5B1jwB8b2ZLZVn+0D1igMUYHzazN4GjPeeGG9jvZh3Wg17cz+5+qqqqXzo4ToYQjgLu7htdwB6JOwgGQJviPIRwBDgJeADMzE40TXMG+NfMZlLFDXt3QNv9YYpbbZpm0cxOdLBs23g8vmNjY+MF4JUQwlwPHmNnT7fpjwdmRtu2fwGLMzMzH6yurv7TOe0YgrIs58zsi6qqDrRt+yxw0cy69mzZIrdNlQ6AP4Dnqqo6YGaflWV51024ZVl2n6TPJTXpfJzn+SGAoigelXRe0nafxxh/k3QMtmZB0oeSakmtpLNZlt1Px1eM8ZvRaOQpcZ0GxYui+FbSg7DV+5IW0gwgaT7dd4PVSKpHo5HHGL/u2LYsyw4Ph8PXgSfNbOBbYDfc0JXz7r4cQrjUtu1hM1sAHkp3dcLe3L0Bvqzr+u3Nzc2LOwidnZ29t67rl8zs+d5kbgKZ9bif/O7u6+7+0XA4fH9tbe3SVELNbKWqqtfyPJ8D3nD3FTPLUsJr3Um+mbuvAKfzPJ+rqupVYOUmQiXtl/SupNUY41VJp8fj8T4gk/SipMsTwnVZ0gKQj8fjfUVRnIoxXpH0XxK6/X1CzyVC2x5BZYxxOcZ4MBH4mKR3JD2eYg7GGJcllV0DSGoSoee2CU3a8hZwJGHYJwngrLsvmdmf7n53msCnku8k+T8lbfm1k0eHqaq4PYkT3JA6w8wspAK+S6r447Zbj9hJPT/OVmt2XXMtVVcDeU/PvwKWp+n5JLnTNtF7/3cTTdq0Hfo0MA9cCCF8ejs7dNojt739rwMKlXk76c82pQAAAABJRU5ErkJggg==', ('layer-group', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAEdUlEQVR4nKVVXYhWVRRde59z7v1+xqaCIJp0xokgek6hQvSln0ELipReUilfKlOLiIpoNNOHIGUa68XoIQkqK8mfLF8sKoh67j+aT8uitKxp5vu+e+85e/XgqIxNk9B+PXuvs89e+6wFzBIchvIw/Ixnh+E5DJ2tXmYsJBS7IbICCQAm9vdfWnOyEkEXWrTPAu1lGTr6MwDwdTgsB0Vgs4Kfm8hDg1fGZPcBWOkbejEMgBPEdjoJyC5PviBDra9naugMOIeh2AiKgADAA4PXROUDEN7ha9qwDlFFixARkPROvWsIYocdgG9SZDS7eezTqUsEGyGyCTat8+rd+TcIsNYMt4SGSJw0JGMExImcfSUJAkyq4kNTETsEyQMiGA1DrfcAgIAICekcGFiUZbLJAUvgBWXbYEQSgcq/8DIFQJImEJc3FYhEEnxQFnyyvrT1oYqAjljv+sKSoiCLyVQQMBW42YCnZioq4iCwYjIV3YJ0l4XFjlgvAioJyepxXXm03O6C/JH3+jz3okYk4p8bcE7nZkTKvWje63Mf5M/yh2okQ1xHQqZvy57+C6tc1kCwITRdH7qGomQiISpnd9oIEwHzTBxqijiZfhJgxCXbKcuOnjydN+0TTKj1Vahe3fJJa17qpNXJ+EU+R12trkrASEYSVqur5nPUxYSvUjveveel1rwixlfgeNm0sZGQcu/cq7Xun2DkCgBwKi+ryla58ftvq4ODSwX2uMv1OmQClEQs+AkUW8NNY/u6+wavdN4eJbAKhIqT3VZWm7NlP36uIqCpbvGXhzstAWag1mQ1wW/iwYG9THbCD7WuR8QCJFuLiAVhaOxaEr+UBwf2Zhm/8XW9O0WIGczPDSsgfrMIeKZzX/dPpMjloamuGDeCTHmP8wAQu/axJe6oSvlSPa92Qe7Pano9ABSTKQLi8gtUqrYlcbLbOvHp7NYfvphGaHdv/1Uu1/tgvMc3XSP+lZCMVV7XgCBAAuAAVETRscqpBN+jiG12IHwpRT5fW3bkyxkJLerV8RO/tB+b6LKvaqdhOBzPe31gBXTHU1m0U9kdTyUrIO/1QRyOp45tnPw99f16pHiktPL4Pwhtv9XXlzXDgyDWAJIAe24ycaT32CUTVf+JNUJ52DfcIIQABbGdvidkW/irvhONiWbl9QExrCeQiciLJd2zjaHvjqkI6LMw4udmD8UKc5h4kW+44aZzx2L/b9tjlHfCUOuK2Im3IfGZOBlvD0OtK2Li/nhBe1t07lho6CYSF1tCw88LG3yKI2cI7bw9sChrylOOWAwnKNpTJM1RSV2CtNdYcrQix0KQ+RBZp6orXF1QjBsBprzhPBJhivdTB0+GZWMfySmJOCW101SxLlJMmAFg3qMOBFLX4GoKCFBMWAIgeY9q7BIE9wfFqNzUOnR65LPp+VqAy31dG+WEgWQJiAcYRSTLevSUngveILDjP/V8Jicys3uTYVVoTjmRCqp2OimUXV7Ow4nOjRk9NMhd8FiIEp852K7z8dBZ4/+6/99HsJaTnsNJdQAAAABJRU5ErkJggg==', ('minus', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAAlElEQVR4nO2SwQkCMRBF3yQrIW1oZ3ZhAWoXdqZthCXujJcgui4oWRc95MEcEsKbP2Gg0fgL5M25Bpu6dF8QP3nGSVeAnyEegPwo98AQQtg653alQc0UCmRVPfZ9fwK8FJHGGM8isjab/LKPEBHM7JJS2gCuK+lR1f3c5GaWVfVw7zV60JWq5VrqhcW3ZbE9bzR+yA16AimVr01FqAAAAABJRU5ErkJggg==', ('minus', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAA3klEQVR4nO2SMW7CQBBF3+wuRi58BqMUNJScIAegzQG4hUVNOEMaDkDLAXKBULqhis/gIoC9OxQglEhLEYiSFH7dSKM3oz8DHR3/AvlcKAh6n02IGFQxd2ijHncZKoS3F3rjYW55BwbfMJ77N9vKi9BcnLrCyhN+v86nSWqKw56ehmBErqpi2yLGhKRPs/sIi3RSLXWFdZTnjERmZPYh0QDWxpK7jgAeyAxmpzNgSYk6RqejBtV5qH3RHm7f3NW+QfQZgBFfFfqKg9zdmjlUrTzSxqb/+Lf8zp93dPwtR8NFU1KnEIoWAAAAAElFTkSuQmCC', ('triangle-exclamation', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACX0lEQVR4nKWVsWoUURSGv//uhrlnBsSkEcQE01gldoJBFCRvYMoo2OYBklaLgEWK4BuIlr5EGkGwE6tUCoK9xY7BmXss9m6YzE5cMQeGmXPn7Hf/898zLPxbaEH+3xEAYoyPzOxVjPFhd/0qMQJUVdWGmTVlWbqZNVVVbTJVP1qoakF4SulY0sjdJ5JGKaVjwK+qGjN7MlNsZt7pYKdbNxSXHYzyFc3sC3AbaJl2mjLwa13XG8Cv3MVcJ5fZEoBUluW+pPUMHOf1MZAkrZdlud/ZbBAyCC6KYt3dD9y9yWsnKaXHwAkQ3L1x94OiKNY7XS2EC3BJR5JKoJEk4P3Z2dkJ8D7njaRS0lG2ZM7iPnwEtEVRbIcQdty9zTYAFPl9kfOxu7chhJ2iKLaz+gv2dOGznZckHbt7d42sruXiwcndkXQMLPU76MID0JrZXghhk3kf1buf/yaEsGlme0wPN3Rfzu5eVdUNd3/h7ol5D5vcdtNbl7snd39ZVdWNrD504QJSSukwhLDSLTj3xH0ZaN19pQcPgIcQllNKh1m9ZtBRtuMe8DGDuwfjWd1P4APwQNI15iekzfn9uq4/AaOu8td9tRd6l65J2sjgyyJkjmZJG2PclbTFwDhlhcndn9Z1vebuzxj+3EdAK2krxrgLtAKum9ln4BbzXs9abyStTSaTH2Z2E/jGdP771sz8/l7X9d0QYzwEVgfA5MLE9IN5lxW9zeChiQqZsxpjPJSZOfB7oLAf485zfxz74cDSGDiVdGdB8d82Gqa7nyrGuAY870zBVf58PYN/Am+uwFkcfwBOhtYa4L+YvwAAAABJRU5ErkJggg==', ('triangle-exclamation', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAADaElEQVR4nKVVv28cZRB9b75vd/1DnBI3IUVsnwsaOwWykIgQUBiaSKHAyjUGiTZ/QGrbkhWKFFZKOgSdrzBynFRRFCSQkEhB4SoFJBRAY0VKHN/d3n7zKM7G58vZicJ0O7vvzZt5O98HvEZI4GnPbxxahgHA/g/TH+mnma/3N+sf9udPi1MVaAMBV+Hl9sysZfot1ixUzz15xXfzy7/voAljA+kk/KurE5LSeswZ2rvVfswYVKV1EnoV9kRybSCwgdTenvq8eCt80nnhycixzgtPRS0stLcmF9lA0gbCicKGEvcMI26fHymt2Ik5p7sdJRAGwbOCoSr1OH+7M4f5v9sANKyT4cqbMBLeQXE9r1m9bMuLgrHIaUXBWLbd85rVO38V10n4g5Xh6l9SLsEAqL01OR1y24GQh4yh29KPolaNXI4FP05dJRBlKn1u5LM/HwMgCT9deRPstcib2aiNeUJlBSlTc/TKkwcONa0gPaHKRm3MjDdJCM2XhR4jPzSxtTWzUIzbYrnnCVCEAAKFNhAIFL3pKpZ7nrJRW+zenVkYZu5/5ALYBPDwm/mM9HUA8P5NFMQGEnRknAuEACVf18P5DFch9Y3a+sDWaCDNnd+9VtTsYtlSMva95wGIfWDCyrZSVrOLnX92r5Fw6AhjwMEqr0DP79XPWcRyasn7SXq1WWkDQWB1bLAEU0tOw4ru1c9hBTo8GnpVZkGuwrOWr2XjNtHtShzwg8BZNpDomBjIW7cr5eN2ttPyNa7CMdsTxkMTy7v19xjwiypJOjJGgkIAU9IzgT8T+iAE1lKC2NcdicRIKuH9/PIfv2oDwQ4I6Em3YoT54J4dwM1YIzRnxlp//jBcQIwwT7p1eCQbG0itO/WlomaXOvueiOO/EwFZpMv9i5ErTyYr8UsGiji+7gRCZ99TUbNL5Z36EhtI9nRz6kyA30htCeSAiRAJS115N+I+AKiq7nulRMI0UAAkU1sC/MbTzakzNhq5lo+FC1VnqIl0wWPOGCv7fv/25FKM4buYM7rgHBgOAas6Uj4WLoxGrrHcnhaIrjsGOz3qQMBIbhERQAW0S6944jVDmEESsijpUT4R30FXp99L3psTIjAyFuKJ3wlARrR3q0cxKXya9tJXTKhV6bC7Nw7FAIh4JoVv/wfPq+NfJPCmAMb+JzoAAAAASUVORK5CYII=', ('circle-check', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACrElEQVR4nK2VP4tdRRiHn9+ce2Wmt9KAha3aKMSPEHBd2BWiBBQDQYtARCshdoKxFwwYhYCNpEgwmyIfwYW1sk2V+AlsZti9d34WZ8Y9e7jJ3sIXDhzemXnm/TfvK86K2leBRUppB9gH3gUuABEowDPgELifcz4A1kAA3L7/YNN/A6SU9mzflPQ254jtI0nf5ZwfzDmaKAAWMcYfQwjXbNM8cLNqaojbWgAkiVrrnVLKdWDV9/QwBCDEGB+EEN6zveq68yxvl1RJi1rro1LKftd1wDrGeLuBj4HFlmDavoXt4xDCTozxNi0HAkgpvS/poe0TYLklFMYQTD08kbS0vZtzPhDwUozxSNIbzZ1hS7AlqeWmyxoItv8qpbwTUkqXJL3JmKRtwL3cZPuu7cOJfmiXvpVSuhSAD5nV58SK1Uzfq0TAlznnq7avPOfyjxbARU4rZiqDJJrb/YIqabB9I+f8A0AI4foE2jkCLgbg1bbY67gC2H5o+9vJoXUDf9HBKaVbkr7itOannFeUUpqHo8fztVLK0xjjZUm/teTdmIG/bm9iwQZZMPaKOIdLugV8Ukq5F2NMtl8upWwNBrJSSk+A1yfu99gG27/mnD/todoS3DlPAmN38xTAWKsrSR+nlO5OwN9vYXHvR4dKKe0Cv3M2KV3WkoZa62NJ/0i6bHvNi99D5+wKWMYY/3zBC61AaGW5yYAzxjB9oYz94KakPiTmEoB1s/i8ZlY1yjfASQCGnPNBrfUXSUvgeMOhYYNHczmWtKy1/tym0zDv5/dDCDv/Zz/vlbIqpezXWu9I6v3cjHHc9NC6PjTwTw28ajyHyWaAk1LKZ7b3bB81rwbOjjimettHtvdKKZ8zGXE851BP7NCm/weMze0CkIAM/A38wTj9HzUvBk5rHIB/AeWNctPkrBfHAAAAAElFTkSuQmCC', ('circle-check', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAD+ElEQVR4nJ2Vy2udVRTF19rne92YtLF14KMl0ToSH4MEouAfUOjNRSvGIggWFAfViuJAqCgiWodi0VJfFJwl0GpvW5w5NZIMRIfFJlWrgilN0vbe73HOcnBzk5vYR/AMz2H/2Gftvdcmeo4EAiCJ8P07iB5/bKhusL0+6FEF7ACQAWjT8BuN00A4ES3NNzkBL8EAiIS6PPaCuw/l2aEn6XjIkSNwBEqh9IIEkEDsCMQEvBCkmbLQB9n4/MmNHK5mTADHRqJq58KnUZ+9gArIWyGAEAQj1yUiEEEBlvWRcETV0ufRb9sO4KXZCp0kRAnEFAz3jVjx98LJZIvbk1/2FQAjYbjFkRAAhHTQReWiPx3fuX0vfp0NeBrBMAXjBHz+58LRZKvbU1yuChLRZsAAQMJIRPliVcSDrp5fXDjKCXhMwQgA7bP3jqd9PFVcCSWAeDPQlaw3/rBM+i3Ol9TIGueb/GXygWRXdnUm67MH87YCAbcJKAAoHTCiFIq2AAICfJrR8lb4Ob3rjlG7v3Ztd5rZQ0Vb2iRYNChNyXw5HM/bYdolRBBEwBVtKUnt4fzipd0G4hk6SljrT6CThaSq934FHJKaMc/Da9n43H5lehZa62kBoqNA7TNCYypFqKeAAtKauXSLiwhQgnrArrwWDmbj8x8BgOV2wFw3CoBgKkVAYybxHu+Fbh8LCC4lipY/VSz690DIOZCET2rm8ivVq0l97ggA5M3hw8mAvV7kCt2ikqD3Asi7jUQW1gkCIgA+uFfSxvzbTthHo5J+i9rXqoNZ48LHAJCfGT6cbLE3i+VQEevbNnRkqpmEtrHnRZA5IIrCYU3CRfW5yaLU/nzZv1GrXziyCu7vgAVEG4tunc5pMW8OnYtj21WU0qo0Qki3OsuXq6/TH+ef57sI3cCNYG4AS1ASk2UVzpnAacZUR4wVXQjLF32VDrjnyrGh42vgoQ9vBu6KypgSOM12c7iRpPy2LBSwQTsBPu03VyyH7wQtpbe5iaIVvAIcr0vuSB4ntKJdNaiZkbh98Z/ZG01oEELWZwYD8ish3Mxz/jOhHJ0tCTuEiCTWpOkeIyxvBZ9fDf5WZkYgICIhe4ujs6VpEi5rnG/mS+HLZNDFgorrBLlbWYOgIhl0cb7ov8ga55uahFvv538tnEi2uvr/9fNi0Z9O/ti+F7d3/HzdJpo9NhI9svPSJ1GNL8IL7ZZEItxwEwmW1YxwQNXWZz9d2PbySO8m6gmgseOm5ZmhJ+h4yBlHuzu08kJQZ0Cinh3qg2Yqr/ezPfPfCGAXvCLnui+ubn9NwlUDw3WITwkak7ADQg1Ei8TvjvwhQCeir+ZOcwpek3CYQGCPi/4LPKU4+M5u13kAAAAASUVORK5CYII=', ('cloud-arrow-down', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACjElEQVR4nLVVMWsUQRh9b/Z2d2ZDQGKtGAgxmIgIFgqCGFQQsbQxrZ3pbWwE+xT+AauAYqUgisHKJoWa9tDEwkKQWFh4t3e5nWdxM7C5bM4Y8YPZZWe+fd9733zfDPAfjX9YMyM+Pox/MjNmLTkoSBNzgyG7VlEU1wCck+S8959IvinL8mvtP4bhAehAjK21F51zG0VRqD6ccz+ttffH/bsf8wRAZa29QPItAAugGmHUIgnv/UpZlvecc2clpWVZbgD4VVO9Czy+M2vtBsk5ADsA0hqwgt8AQAtAG8DJsPaF5HKn03lZDxBBEwC+KIobkl4Exk0b50fkK8wlAErv/UKv19uMAaJjC4C896dJaiQVFUlIWq+q6pSkdZIIyhiA+yQtydsB2CA8EgA9a+1xkosBsM5uKJFs9/v9Nsl2gyJTUxGVwACosiy7TvIjgCuS6uAxzx5AFuaz8M2aQhMInEnTdAFAD4AxExMTC0mSPAMwFXJdr6DYpXGT4ohz0dcEUrdardYH59wyAG+qqnoIoMCwCuImxnLaqqpqXtKqpCkAkDQlaTVJknkAWzV/BnIpgEfOuZuG5OUgrzWSRwFIsyzb7na7S5JWAvhKt9tdArAtKcPuzU9CAEl6QOdcheazJMr/LGkxtH2O4eYfC402g73lGW3HSPqO5rPBBBYzJNfyPJ8G0MvzfJrkWgDej5gQ6vxpcBg0OCUY1vmsMeZVURR3jDGvSc5i/0aLRfGek5OTRweDwTuSc5KaAsQUZbXv/hjGKQAvaZEAkOf5CWPMYwCXQvcd2iT9kHS3LMsnsY59CHKV5HmSR3CA83nEPIBNks87nc431JSNu3kOYwmw9yZKGub+1kbvgP9jvwEvZP3Y+81oNQAAAABJRU5ErkJggg==', ('cloud-arrow-down', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAADmUlEQVR4nLVVz28VVRT+vnPnzpuWSqTEhUZaHrxAIxhi4kKjCUjExBcxEoML2bqTvcuGyM4FC/0DXJH4/EFKtWAgRhI3LFS2jS1WiUEMQhTamTsz9xwX8/p80EKM4tlM5p5zv3vu/c53DvA/Gu/lMIDoQfDI3n7MBeBrKI9B/9OJZpB7+npw/xQnWQ+YhNo0kvq5bS9R9WmLGKHjD2Uu53ho8YrZ4MbExyAOQ0nY3VhcD3jlsy3Pt8aSDyThHjhgdVss9c+6xHvZK0vH75XUupn3enAkYnlm8lmKnBOHrFjWSNggIxFubG1y7+azW8ezRze/U1298ZRP6X+9tnyJvLZs05BhTgj0yTMAZzppGetL6ahMhRWtSPhBZk3+FKIGkJjZvE9kJx0QgR/rQo9mB3+aGz6gIa7XfIPFA+kGmQorGoeBAcA7EAYVIjEF0lR2lpVZCBYd2RbHT/O5znYeg9p0g9eAj3USEgbVJ5HAbOgpDIg+I6raLiLiiTraRZ8RZWkVCRJwIY+lH5OMsX7TpiHYt7cBtx4cuwvhRm/bROK5PwYDMVSKBqUnQMxnry3Ng5hnOsxEQwcMpmaNDvJfHAAI30AsTk++vHGTfe8cX6xzA0npV4ABIBQKMG2uy7T5B/t+gJQYDImXPWH28d3sLgQziITZbbvF8xNnGA+FRUqfZAPShAQgyCiwvjoNiowCQNKENAMISB0M3uOwy/x3+czEURIqQDzuWzIaCqvJRn0GaNoiqmiXYbaruhlPEhjvl9d4dTOehNmuKtrltEUYoCQYCotWwWcbkverufZBAfBCnatR7lSrKkwcfHmrvJ52l46o4QQAqOFE2l06Ut4qr9MhVYX9LVe4qBahZjHaMRafb413ELjKo0FbI5S6soWqcPtHDy1esblOi92FsHJq+xafxa8Sz07ITck79xOAApXQ8FuSQAfkrAYQEnKLSSodPxLP5zMTbXYXQj4z0fYj8XySSifkFu8GHtSYmYrCepKJmKG+O4KEK1Y0JqnsEOHZ8EX7LXH8MkllR9EIbU2HVEP0GQnwW9q5xzZXZfqNf0imwh9aY01zIwBTJ0yTTFAXiqhWApS1sbA0FR8Namr7CQD5qcmtflQ+dAn3wmH9EWLNQ0Lu4yegwX4Phb09+urSRxxuNNXZ9gHSnoklHsY6/fm+RqpLbLG4rafHXv/56mDgrDaaB2Wr04prFgcz89/YBWAf4npT6YHbXxXozHXFMrsCAAAAAElFTkSuQmCC', ('plus', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAABXElEQVR4nNVVQU7DMBCccVLV9Q+QOMGZT/UXSFyBX/AfuHKGEyo/oCkhHg7YwXXcKmkBiZGiVXa341nvbgqMRwWAwf4PGABwzi2dc/fOuWXqPwYMdmatXTnnZK1dAZhl8d2qRqAi2UrqSLYYee9TSovN3Kv2UPLJqLP3XBX3+FnwA4BK5AaA35HYZf4uxIQhep6U3ONrCtJmMRBYSSQJSQTgAkmMp4e26Y8rAN18Pl8aYy7DAVu9CMQnMVfSK8lctQfQeu9vN5vNHYCKsYzFYvFE8kwqVToOobLn9Xp9DsDUQT2899fHKpfUeu9v+rOyhBrbfejv3Fr7SPJU0kvTNBcAGgzv/CM8PVmEyYOpqqg02DcA74W8yFOcltI8C8N1j5uaK488A+UoJEZf7k99OyfgV9d/CrnwvZk/St5JmpGsJNUYfg4OIlfIaY0xVwAegm2D//CN+0tM/vf/BCwGg4oIE1x1AAAAAElFTkSuQmCC', ('plus', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACHUlEQVR4nM2VwWpTQRSGvzNzb9JUUgoWoRC4ouDC4qp9gT6AWx+gb1Fa6Ep9Bjd9gGz7AF25UJqV1IUrA4WCVCgNaZPczPwumqT3ptrECuoPB+7c/8w/58z8w8CcUBMvYWri553zb6E9HED/INsK759+uDrItor/74LdKSzMDOloPR2cfm9XHiWr/W/D0+rqw8w2WvmY/9X8masD0DnzmHI6MZgpp3M2177PJ34Nw/DM6Pa+4r+NkrjApJtgNKYaytVWQ4mfxFRXE3EJZyCzUkQzxMlSKImfLIUiPwmQdKOZjD/MiEfvSNefZZ6vwOPrCul7nZ93FxZvqrLztLuow8yN+XF+60s7mJFPNNXE2ytC/yDbqtTc9qBPqhidFRsUJrNVZ/gogkmnFCwogTkXK1Xy3lV8W3vZ3lcTn3A8SjLboe6fVBTBe6bdm/ciEjjDpzXfKJEGBKDucD3tAPsco4S163aj9Dp2wvZwMLvywWX4aeVJJ+SY3gCwRkkCHZJAltzecxYWUz5Var4xuAonlzkvlpfpTe85tIe2yfDWgUo4M4bQHjIFNZ/HQdodV6rl/MGlbX4eTOcVdCIUrGhGnPa5hJMwGhfl69648EW+6POxcEl8dC4lnzMa0/fl4+37El/0eTHt713/GRAicMukfypeXwnIUurOAwn1lTBzzixxM6Q9nG208oh241AfiezaRivXHu6uh+L/wX1e/x/CpChodlqobQAAAABJRU5ErkJggg==', ('magnifying-glass', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAC4klEQVR4nJVVPY8URxB9r2fZ6Rrt6cTxIZCRIy62hLHkxOiw+AdOkAA5gIjAiRMuIbEw54tIjQi4CDKMLQic+A+QoLMsISA7CREYCbRL87Ezj2Br7nqXuTt4UmtaXVXvVVdX9xBbCAAaADCzb0n+KGkJwJcASkmvADwKIdyTdDOltAGAHit0oDUGAM1gMNhf1/UqgDMA+l0BACDpOcmVlNK1nQTYEvf7/cWiKO6TPCoJJCFJADYAvJa0l+TBzcCJ/VZK6ZwvNV0CYW5ubp+ZPTEzmVljZsnMfquq6isAFQDOz8/vLcvyVIzxD/d7W1WVzOyG8xSd2zSzNXccxxg3zOyb7Uri/hc9iVbgh04BMztuZmMzq83sdVVVx9zU95IxGwWAPQAQY1xudxpj/M/XOUUeY7xuZvIMVjPi7UAAPQCMMa67gMqyXJrNPpBcAgBJ46Iobnq24x3IlX3XsvnJTHxCDuCIz58Nh8On2ObUuwQkPQAAkgwhHJ0RR8BWCUYA3u1COoUQwnBTTbKP7JKGbty3sLAw94m89IQPZWsvMtuEHMBjACJ5YDQaHcPWxdoNaprmlCcGkusfZQ7gbqtG8mdMata2YBcKAOPBYHAAwFlfa+q6/rudb3pWVXU4xvjC+1xmdjHbXs/J2tFr42KMf7ZtGGO8lyU7DTP7yfv8jTsv50Qzvl/EGO848XszS/1+f9GJp25oe+tqM7tF8rSk9yT3NE3zEMBtSQ9CCC8BHJb0PYAzJPdjq2UF4GpK6bJzbbZyfrVpZr8DOL9NrWfReLY1yULSSkppORcImXqTUrog6bSkh8DkWc2HY0zyL5JfA/jFid+QvGRmvwKoXYB5R7Q7aAAUZVl+VxTFCUmLkioA/5NcDyH8MxqN/s3O4CrJSy4Qsx10nln3uzyN9vCKVsAbIvn3yk7B7UHnrdjzEWb8ei6w4sRvvZNWPiHJXZELXHHi2sx2e/w+S6At0ar/Jtc+AMGjDcqMZ5ahAAAAAElFTkSuQmCC', ('magnifying-glass', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAESElEQVR4nJVUTWxUZRQ99/ve+15L5S9QI2qYoSkJQqJRXLhRpkYX8tOIWtTgz8KdJm5cKBipjSHFutGEkOAKFgYzRBOYaRsxsdYt3RjAxCi0TTBqiIaWTuf93uPizUwLLah38y2++3PuuedeQcNIGBEoAMQjhcfEyOtUKZHcCCKAwawR/ExgOJlPTnQ8/9tVEgIBBCCWMQEA9sPIAHT2iw3r29cHQyD2e1YctOmBhXADpBn/pPKI2zn9KZl7iCwtIE3EYaVrs3U64rWZ7mRO4bcbRPNKIa9CMA9grfPN3bBAGgHeKoNkNjvl75x6FacB9EFvLWAAYObre9dZT0c9K93xnFKMhGnIISEedoy3uF3TDzhwS6p4OktxxguAaCaN/dX25ahSOC77kOF0nmsJLfWzhZNtq+1rybxmIviDsex1vZPnl+OxMZM3jTVHs1QT12FdWuML/q7Jr1iGlX3IWsjj4a5HPV/2pzVVYySOatrreifPXyxvdeyHISHM6ROWYXkcvts5fSyN9X3XZp2GpCo/4sR2H325IFoWVguf89tN5HddjCqFIQBgeau7HWoSwjF4JCSsFi/oN5vIc5tYrxRKeSxsC7kAJSiQhprS8gT7YdD3U3q75M2hNd6T4gvgCQ3QAwDo3NHUFwwh90OALOPvAdxlGYDiNrpt2bX835ITjPNahHTnf+OtWAPA5Uikhmd+jXN4d0y9QJGxc6psdtR+678BOAcCVK7DaPfKPOpfsl7KB6wp77GeNJP/DQDoXIBmQPwCgH6b6Uyz5BESspxmb7JSzjlFn4LXynVhKXLKGViIMYBC3hEB0bXdNNd6CRVlWOlBOjvS3Wk9eUUjRVJXVfJco3BLjsLRjRtiNZeMYLXnxIShvtW+e/oYCcH3sLgG5tudtyw9SAEgGi6cdc7sgRHENR0Jeqd2LT5+QGN0YbX4drDGfhZfTyPPN0GmetBvm/6kmWix1Sqb7wu85KgNzLPJvKbiSZol8mAwceUytkEWb6g0VzasFk8Fa+xL0fU0Cdqtn0TZj6r4kuCENXZGMm5QyycFst/3ZX0UUkVA6wuzBIPB7slDJCywcMCEhOBDCLZBoo7i8aDDvMGQEAHgCZAQqRKeJ4AVaEwYJ4jqqs6KSZSZW2lsPKNHgj1TB1iGxT6oAMzv+aKbHA0XX7SeHLCChxYpoWVJpKkVjKYpDxngOW+V/SC+oaG7y7TFN3Qw2D11cGwMXqmErBVNQNAPkQFouQy7d23hcWbyhGTYTGCFGPlLhBeyxIwFe65cbMZFleKgW2nei2uNArONDsbgLSu15SR4k08/DMuwDY4RVYqDHO9iVC3W+UMX62eLh1tqWRIMCMow6NwhrVvRCQF2AKVxbcqtMS8rA0ijauGIW2XfjW9ksWu3LpzPPv6PV+QOXTT2QXqQRtXiYbfCHEzqqr4vd97y/1OgSWdUKQxl4131sFo4+Q8uoCN9dCj7eAAAAABJRU5ErkJggg==', ('gamepad', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACYUlEQVR4nNWVvYsVSRTFf6d67O4aFJlFBBU0UxANRJFVEPEf8BMTwUAEExNDTYz9AyZwwc12DQyUXRAz8QONRAXBXEFBExmV1z1vfHUMpnqmGX24b9kNvElBVd9zz/06DT+racxdGPM2zgykfI4NVExE7Vsr+qTUOw0wMzOzdjAY7CmKYrPtUtJYNrYlaTgajV7Pz88/Aeb6eOoBl9PT05dSSuckbZT+eVVsY/st8FvbtleAIaCuvmtijH9JOmgbFuv3JfuGH2F35CRh+37TNIeBzwKo6/pWCOGo7SGwismaSQYFWJC0KqV0q23b44oxngRuZKZT+RTwwPaMpB18v9kGZPtdCOGy7W3AhZz1FHBSMcb7wIHu40UiYjAYVHVd7w0hPMysVtqCpML2+aZprgLEGB8B+zPWgwDs6kCz02PbvwNFSum97eu2X/bYdlaw2I9fgaKu683Apl5GuxRjdM9pWJblhrm5uQ/0xrOqqkMhhLvAiOUFG9l+Lmm37RfAOkkbehVwAD72WJfD4fB2jPEaUJdluTXG+Kek2fwesrNtn2nbdg9wIoSwcwUwtj8F4BnL4wSwT9JZIIUQ1ks6JWl7flvaC9sPAUIIj2w3uZHk7Czp6RQwCxzMl1PAF9uKMd6x/Yvtbnq6afEiZvijqqprKaXTQMzgXSkFzHZzfjOEcGzSOe/Ndxd0QVKZUrrZtu2JbkNXxxj/nnBDOxVUzjjkYPeapjlC3tAlbanr+iJwTtKmf6Etb1jWlgWyttALALC2qqrdRVFsmUAVX2VV/PgdvKWL/0XPVwb5z/9EP5d9BTwfHJrwhjA6AAAAAElFTkSuQmCC', ('gamepad', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAADWElEQVR4nNVVz2udRRQ9585833svTZo2USG2JGmQCkEXpQUtCMGdSIw/SlwILkSomwqCG92YLvsHZFOpO3XxhBbTFIWC+AOthfoDlC40yDOgoJK2JuH1fd83M8fFy4O0TbQIXfQuhmHucO+Ze869A9ytxpsPJBAfwHDvrb5t7S8Is0gktKVfANWE+/84ATXhtAkwe2h7WXV+YjBUOETDaFWm3Nk2aADEBGa5lUpYXlvHpaHnf/l7czzf26g5mVc722+GqKM+5/3wgKvbvyLNepsADAzo9/Lj8ZM/Xeg7QV4uJZBzc7Djj00MhKAP/YBNpbWEKigBCt13cXvsBCAJhIzMs50O5Xr4LFc2g4tL6wSA62fHz9SH3DPFlVACzACw1mdAFMpCW9DeKzKQZQRrBBJQtGNVG/JZZyWeacy0nmOxODqbN3yzbKcAwkMIzEBV+FyG3ebwUAogcSPZEuQyUjH9AfGtKDzoM74WK6Van/miHWZN4jEkKQEmQfkO+iwzl+9rPWExvpoNe1/zdFuUJvgGE4Dj+XTr7cZTrddjqa9rdXoECeAxA3AgVCIBmiNiR18V7fQOVve65PyfuBbeLytdtoyQNlJ0VwdPI/ComnDthYlRy7QnRqgKIoADLBbHJUDWFWXZlkZ2TS9f3SzPanHscd/nPinaKUIw58CYEAF874iDMPyQAu7JaxwpCokEBcggrXoDUwJAy3fQznXOjp/Chb31zrl9+3V+/L0EzodSgGAgRE+lhJfq061DMeiIr9vDmedIZyOwMwDSmoH4zmWUAKUo+AYP1/rs5Z+v1ZPFcB92+Rdyz8lUCSRIgClIjUxfAEAF+7Jqp+shKbFbsegyiuS3XqZ5GKcMiiB82VagF8di+iiZDVUrIaQAkl21SJDPaEVH7xaLY6ckvehzNspCiQQhCCTFOE8AKBbGT+fD7tnb1bkE1OoEPIEgFB1t0KyqNuTzciWers20jlBzMDzyQH9gteD7/VRav40O7ZKfuii7LGSeZv2Gci1+msM/jYtL6+yp4se5yXz/4fYbBhx13vbAb9OVW1kAQki/STiZLQ+f4CvfVBJ4y1S80pwY3D2Ig1FxrCr5n1PRcpU53a+IdolPLq3eHK/XF3dmnt9w4U78RHed/QNYOs3hT2/7uAAAAABJRU5ErkJggg==', ('trash-can', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACF0lEQVR4nO2VsW7UQBCGv3/PJzuGUCTREbpQQ0XJEwCioqKFlmeAAt4g4iGo6JCug4oOBAUtRICEkNAVEVxsnb1DceNkbXJBhIaCkSzv7Mx8O7ueWYsTJM/zayGEJ8BZIAACDIjA9xjj7bqup6vi5U9ZFMU9SecBM7ORpAjcAnYcFpK4Tt8DnppZkNQCMrOvVVU9Bg4EUJblfUkPzay3suuNJzAUAzKpb5KEmT2Yz+ePMp/73IHTBTww4wQZ+rv+qTsWAIqiuDoajdaaprEVmf5OLMsytW17UFXVyx4coCzLK6eA9mQ+n7/uxhnLDxPH4/El4NVhGr7d7kyPOa5ffADG4/HlxWLxDghZEtCYWUySCA7o5rrKSueGPkhqeoABUP5+Dzz3cQBqM3sGHCRzL9wvjetnN5DWt7k7mUxusCw5zOxNVVU3zeyt+8XJZHId2HX/dgg6Dn64w/39/byDe5N0zQKA21dW1klwJKVdJZadqRX2P4P/rfyH/1twmVlaZkoeANx+qlJsiqJYJHrLsuYP69ztzTDwOHgvgxjj5mw22+boPlnf2Ng4Z2brnf9sNtuOMW4OmEoHAYh5nu+EED5w1CiVmf2QtNU5m9kXSemC3ySdAQrfVYgxXqzreg8IwWGhruuPwFRScMe1FAwg6QL9Dt0C1gDzuKlzAhB7P11Jd8xsCix80fQKZoUegYWZTSXd9cQA+AkpteyFAx3o0wAAAABJRU5ErkJggg==', ('trash-can', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACzklEQVR4nO2UPYtdZRDHfzPnOefem90VlgWzNnFBOwVBrPwEia4prGy1TZfC1qx+g+AnsLKykES300oQRBQUbAxrVNRqwZvseX3mb3HfTTYYbCz8w+EwnJnfMzNnnjEeofrW05eriX2YW7YjcAMTyJ0oKu51jd6YHP50fF68Cez3Dy5e2NubXCsKLg4DCigcAvF6ObaDrlGY4YsgiRiNzbtGJxgfBbhDTgnLmT/K3L7P1d/qZKBmd3K9fCq9y2mmGhsIMMhnQVfHgJsJ8iolaOsYUrKD4oJfX/iThT9Z0P7KaAzvpVn6+oVpzKB57igoJk7hpGXwMvW5HfOH+VvAn4GZfmY9pLt16eWySpOmH0TeQP0zFWg8SdafDXV1ePeLDTjAvY8vvVg+NnWlHti+evfrhW0Sbka0nz7zXDXSd0tPARL42vnxENtsI8WutedHV378XsLTipWH9j6BzZhVMvcEzf0IA8ywauLWnQUSIWA8No9edIPC5v+JxLBgOmsywxGWSvMh607X6LOUzN1xibY7i9tA7Y6nZN7W+nzIupNKc4Stj+sD8Lly2nIkblbbeiWyVI4dM74ZvXZyCHxbjh2FYrSjKxI305bD+qg+Aj4rDxlDMZLQvKdZwmE2SxHAUIxANvN/UA+HL9T7KmxWdiyP+vv3x4b/S/0P/y/BDaOM5WRotipM65e9DMPOX3LnwoUN1HW/mGGDbIZscVkE1HUvbDiPsYKbNjJwaQ8v9z1hCmGmHX3y7BNm2lEITxhe7ru0t1nxipO4Mc9UNAa44d00S2Zvd3DNwPpGgL3QxfCDsP2+EeZYh38pY6ubZrnh80XaAHBj3j+9M6uge+ngdrVbXG5PcxSOF270eXUJq2R0w8ouCyOHyEGMdgvvTvNx9dXJqwB2RCzb4kdEZXqzn+bjoqIPEV1WsKZ22LS7rAgRRUXfT/Nx38VbHK02zV9+SmR0ZSHI0gAAAABJRU5ErkJggg==', ('file-export', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACaklEQVR4nJVVPWhUQRD+vn3v4u4VEiFWai3ESuz868QuoLUidlFUsLPRUmxML0gQQSwlSrCxUlsLI7aRtFrERJO3XLLzWdw+c3fJ3bsbGIa7nffNzDezO8BkwkmdS+/9PQAXABQ9/xuAguSvqqrueO/PxBg/AnD5rBk8hLBI8uYwBzPbijEe9t5/IfmuqqpHAEoAu03gDsANSUnSbra17khKANYBGMnfJB+GEO5n4HIccIcuHWW2B6kDYJJ2ACz0BBjZA9cUHYCynSHZIgmSCyGEJwBaozBGlVZnNZWzvgXgWJ2xJJ+/72RfDQKMypwARHImhLDonJs2sw0z+2tmm0VR/AwhHOnxr+nbAwgh7It4YCRy3++U0rUY4yv0T8//UR2HcwBIA5PUkZRIdvK5Qghz7Xb7dAYuxgUfemEkFQAK7/1xkkuSPnnvzwFIAMpxwOtR7dUpdG9vB0CKMa6Z2QOSbZLL3vuzAHYbOZf0jeSfnKUAgKRIQtJLSV8B0DkXzeyxc+6yma0DuDIMPOUMP1RVdWlYYO/9UlEUc5LqRIAujQ5AGjbnNV0nvffXSW6i/zYS3SavSnprZiIZJc2SnM0+rxtpyeXvj+4czOxqVVVvchUnSL4necrMnsUY55seH0k6aFqSpELSIQBFu90+KmnFOTedUnoeY5wH4JrAib03flDqBqft7e0YQvieUlqJMd5Gl1Y1PpsjpJerjaqqzg+cqUS3u8o67hpLkgrn3FZPFQl7G0xAN/0XJAuSZbbj6BSA1Var9TkDpgzY1x8CKEMIdyVdRP8OHUYFAfwA8DTGuIYJduqkMpLGf1q4LiEnUrVQAAAAAElFTkSuQmCC', ('file-export', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAADSElEQVR4nK2VTWicVRSGn/feb+abTGxIbbOKTQZcCN3qyt8EFDdNsS6yUqRurCJCd25q7Ebc2L0gRQoixIUkmeJGSFGXilh1WzOIXfg3Scz8fD/3HhczkaRNOil44GzuvbznnPu+5xy4DzND9/M+sfVnkqy78VaS6KlQ4MGIhpyISSJfFPzRbvfePPHg2KPSxldmOIl4FHD11xpX0xP+PH1jX14GVEW/HTq1bzcmssca30m2lp5pvWPrJJqnHAXuEK8U7RCyTiyzTgz/eTcWdGIQtHWZKLFZnapc6jdnL2qe0tZJRoILnBleIhH4XWeP2xLOjMhOKNLUXemsDgOM4MCNig4Y7wLYSSZ8hUTUpytXsubs+3x2umJ2OMbhpRkyA4mqRMyb9jrbYTrrxtL3EZHa7Vo7mRb54Bl25MwllBdmSUUn+2uNq9E02e/Ylndup8xsu3rM/T4pf3yYCLaMv7OKe5IiobIw0ro7j+f87g8nEXjAkfR4Cfjkxg38/OJAPbaE0+WBVEcyDpD1YrjjKKSGJ5IDzM1hxVrjbAz2q15ofW/LeC0SRhJqdo+GsehtGc/1xkPJMbfixt3X3ZWZJ7RIsHWSkeBpTS4dc36fp65K3XmTz7VI0JmNVrET30686tW6u95tzjyueUplzcZdLO+aBDHaj0L/GOYlGQz4S8dE0Y/XKo4fimDKI/0EvZdO+OfLXmwXBecOBDcIad35vBu+TM+0njsseG91dqU2Uz3LVoQK2HYkyy1Wq3JFaeFgQg0XckPokazZeNlgG5nYpVUorSvkPW7FP8vVshfNRB/jtK/qtKsICvv0QPBdCVYrOqVU14jsH2oBGHe4rHjRP7txEaD7+cOnqvXwhZ/wPv+7/LC20LpwqBQlyAszSjtILSH1+BhIbRnfqc9OOcJNP1WZzH7LP6ottC6Y4UY2EYPhdcevAeCDyYay62c7/JzfLm7WFlpvDDvVjtREB5phfhhWc60txJN7byXMmRElghmlQTiSmwU8MtQBsBt4M2RLg9kiDYpLnPi4cty/etcmOjxjGJPP/wq30sK+Gc70MATcJ+ukMj77WrG58ZPzenrvDj0I1wkDKSn1S4APdK61uXdQ/a82ahP9C8MXskVPTqMVAAAAAElFTkSuQmCC', ('power-off', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAC8UlEQVR4nI2VwYscVRDGf1Vj9r2vVyO5RsHNEkHiSTzpPxEvCp7ES4ziIeo5XlRQxLuCIoKyKEQlf4geTDSQIGwk51Wzbk+HzCsP83p925lJLBhed9VXVV9Vv6qB1eLTZ0kfdV3XS/pwHeZBYvXXvgNs5JxvSYqc8y1gY2Jf5XskowEBRErpVNXFiDOzuwD19NaeUtoafdsEI2jMuiHpG3e/JunzFcmnbF3SFxX/NXBsWoEBMwBJ33VdF7X8PSBVjCTdlBSSbgKq+pxz/lNSVL9vq34GmFd2i5zzO2b2YkQMQAHeBIamXa2M5c8rrkTEYGYv5ZzfBhaHVUt6TNK+pEVl91rDACBPmOfWLul8td2VdFvSyZE5wDkz2wQ8In7s+/6z2r/C/aUAx/q+/zQiLgMzM3u4lHIOCAdmEXE2IgJYuPv7teQHBW4TmJm9V9sTZvYCMPOU0ikzOw1YRPx2cHDwc3Va/M/gC4C+738CrtVEp1NKWw5sAZtmhpldqUxWTVxU2/TjUvEFuGJmAJvAlrt7d+gd8Vd9tIlziYhkZh4RiXtbNuJHf9x900sp/4xszOx4w3I8HbgDfAzcqOedqo8J/tHxvZSyT0ppu17DyDn/wood0chsjd5YTuvVeiX3U0rbPgzDbkTcAMLMznRd98yaQE47HJOEkp4FngIiIq4Pw7A7Onxvyy/hpZR3m3a0FRTuvaI2ticiLrJccAb8UONikk7WyZpO6EP3acWs2pH0evVbtBNKA7hQl89cUpF0fk2wI8kkvVHx8+p/oSF2ZCvuVMDQdV3knC/lnJ9f0WfPOT+Xc77U4iXtNESs3dEGzCR9ZWYvL7fBUiLiqpn9GhF7ZnYCOAM8fdh4MyJip+/7V2qvA4jp31TUCt6KiIvufmJMYvYftNWVUvaAD+bz+SfTONP7PFZQJD1uZq+WUs6a2ZPA8Qb3d0Rcd/fLpZQv5/P5H02saIOtkhnN4kopbQNPuPsjpZTbwO4wDL+vw4/yLz7gIqGveyPEAAAAAElFTkSuQmCC', ('power-off', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAEbUlEQVR4nI2VS2icVRTHf+fc+b6ZPNpSpJu+ZtJWkFgFScG1Czd9qiWD1YW48VG7qI9tbYIKSim4tFARIaUywSp51FYX8YEg2uqmxkJr2yRQkCqlaZKZ+b7v3uNiZtJJjOLZ3HvuPfd/z/vACmRH0cW9NfbVkeJ7/vut1fpY8d328+Xy7SRLQK3Bi2AtXgSzS71xcmPhetyt65O5cDMudfbI9smkdb/SW2CJhiKCiWDVbzb3AIg2BW/NK2IZGSCWcWte2++rE8VS623rk0VwM4QBxCq9cXK2dCrGXa6NFk9aaDPXEKS5to4CmoyVPoxVLyfjpSG70BcxgLQ+UANhGJVBQto5PxR16zNaJ0ZkP19siwBmbvkl7qPFf12MA7Zf6+SjVfps/Y8/h2SQwHADV6mgUsbXRouvR2ty/cmsr3sIouGQ7LxaN5BN65wtAV/nzEDksamaoIeCEJJZX8+vzpUXRoqvSRlPBVUp4+dHN25QlcF01oe4w+XTmh3M75w+ZZV+J7AU+F4mmFX6XX739aGkGl6JO1w+u+t9LieD9uWm9ZQJ2nC8eyHq0q4oFk2q4fOOvTdO2AUi+ofDSsCL1D8c7ARRx96pD5KqH3GRuKhTu5O6viBgahWcE/aRmnlvXghvmyFc47+BW7SW0Mi08Jb3FkjNTHjCKjit5Tf2BGMbKpIl9lv00/QvAFLG/x9sKeMRiH6c+TlLuYwiGNtq3dtKimlJVbpQQOVSK9or4BhGYKUYVBrZJmqXUEFFusiSkorTTqfNTDO7A8A6lqVeVwDydIgC+SZ/j1ryxh0A5wQR7VKzMJ95MwBVWd0Aa2jXrDiV8mQixrGAXTXjmJQnEzN0sdSb8hhrADJv5jTM5QrK9brZAoEu7+2hZnUtaibS2Md7po5bhfcLzVi0zgHoJ5ihyZhsJxhmtpDBDWVhegrhKsEsF0lvcm7zIwBWwS1x+NFGsS3vgC25dLSnTyMeIGCKXCksTE9pIyvkDJFILicaMnlTBGNLszW0LBgkGIgM3tPYQNjSpyKYl3DEOVEikSB8JmW8GojP/Ml0IcyliYVCp9tXHSm9KDtImcC1W9BerVbBMYGTHRfT6mjx5UKn25MlFtL5MOczf9JAmJggB1AbLR6277ZYMl6sped7QjJefGm5+TZBbrm7qmPFg9n5nlAfL9bs261WGy0eBrAJcmIgi81rrHQ6v8Y9ndzJkrjg4jQJZwjheLRr+of2AJqh6bnioyryhov0qaTqk3hNLq7f8Z8Udt84YBUcZYI0hYUB5OL6Pvfwxr8+jla5A8msJ84LWWr4wK+CTRrcFlhrSK9THsxFQlI34tWOdM6fjmbue46bFz0DjcEhbdosjqzkbM+r6jjiYllLZqDCkhwJQDDICT6x21nGO4Vd148vx/nHDB0YQAYHCfOfbtgYdUfPi2dfMO7HWJ1zkHlAmFXliggjSdV91Pnk7zMrzdClZd4WvPbGVf1q85acl6JPZZWL7G7mbKrj8elr/ybfor8B4UtLxXcZnb4AAAAASUVORK5CYII=', ('file-import', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACmElEQVR4nJ2VvYsUWRTFf+dVT9e77WgwICwGIoIriIIMJkYKYrIwiaJgYKpoaLx/hSBsspkILqtgIBgYLAvOBAaKuJvsB/4BOoJBV093TV2DfkXXVFePM164vPq479zz7rl1C+YtAPT7/VNmtm5mEzOrzMwbXpqZxxhfA8QYf15ZWTnU3L/jIpkABwYhhMeSzqcYdZBo7r9SFMVTYCntD13gAfAY41lJp919uyNmziR9lHQpxvikmaBzo7tbCljEeO4E7j6RtBZj/D0Rqhax2i/wcmJMCGHNzF4uLy8f7u0RYJFVydeBIVD51A6WZXn7e8ED4JKO9/v9U6PR6F5X0H7BHahFFrCSZdlGjPFfZmX0tFb7BZeknrvDtBwCDkla7Qr+ZpvVLNL6v7vfAV5JCkDZOM2c18cLLRczsSqglOTAb0VR/GJmP7n7H5J6CSjr8pAy1yAToJJUpiS9tPbdXcDdPM8vbW5ufimKYq2VYL6GQGZmPwDu7pmkCjjn7g/Y2e8OLEn6VJbl9clk8hdwwMyeAxcSuR1lVozxnaQfG7UNwJ9FUawxmzV1kopZh22l+4GZvQFO0JgrAD1JObN5UKV6hVSi0BCzTt5MQCpJndwbz+kVRXEmz/Mj6X46E0JYNbP/WketEonP29vbN8bj8d+Amdkz4GRXWXrAeGtr60PzYYzxqKRjzNtQ0q0msKTLaXpm7eB2Ky4xHURLiUmZ1nES+v5wOHzBVMgauOwCrpnXgsFMtKYwAei5ewCu5nn+TwjhpqSLCXjhV77oRVucOtGJLMt+dXfcvS3s3sAlFY1TNM0bf6fd/gUOqB1QARqNRm/d/b2krJVAzL7a3SwAj9pBdb8Oq6q65u4bzDTYi1XACHg4GAzufAVylw3Gz8TsXgAAAABJRU5ErkJggg==', ('file-import', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAADvklEQVR4nJ1U34tWVRRde59z7/1+zIwkDqWIDtH0MKSE5MO8pBC+SGOhJPTgs/jaczDOH+CLEBTUS0TQZz8cNTEosKBEUIpIXxyiGe2HUE1e+b65v85ePdxRxs87ZS043Iezz9rrrHX2FQyBhIrAstPbpnzbvW2Bu83gBJA1ZSFuictX7EprZnF3cW7i9XQ5PbnpyJ8pZ6EyBwMAfYC4JuDPZzZ34PUD15JpM+gQ8X2oiAKAEQfHxsc+vvIWIhwHOVvzPkCOHlQEHNfo2aQtz+SpBRmuaYAIf482+Rd2bN3+0bVTUxHm6gaNB4OhDYJYR3EDvWI5lHHLzUx2Bx+e6tXWNKt6RGIBwFkoyBGMuQglET/uZ17uTnyenn9q3D+asmYYYTIHy8/KN+iHQVHR+FvFyMtoXFVH/xc5Ca0KUh2ezM5vm0r2//RaU91/ImdtV4BAQ4BEkWy0Ui5l5yYWwNpGFbC+Fe3RyQkkkQha4lEQeU4rS4p3MuZi2fXwAfn3Z7YKc7GgqPhjloZjec6vkzFVAFVlYJ4xFA1LSQhnoZyFXl2uvxAIAANgBIxg5VpCC+i1Dyy+mTi/v+zbxWRUPQ1BAIeG1fjcBmcm9rQ36EUbsJ4E1uXBmJa5HWwfWPridm985LGR7tmoo3vzuxZE4B4yhj04bJx8ApZxpR9ce7Rreb98LunIG3lGSn0LkKDziAD8YUU4nLx08xrf3dmtxu9+6hPZk/fNZMhmyc5t/957eboqCYhY0hEtBvwqVj+Ddik3ViJObouJpUJwc4Nhx22PWwCu3cplDsYzmzulT751TibLklz7u1ASCYhIRLwAHpAIgOLyQnkRi9Xk5YXy+KnrFS4vlHL0aonp6eLGSMvuy/PdQJKrOQ3bMhVjvL8l+wtoRVR0xQYpdnU6eqLIaeCqEoGpQySC5crs1db+petLJ7a2t0z5eZfovkZbGgM9PfF8e6N+iT7r3AlAgcowqEo71H5x8QJ7W9vFiJ+Pu7ovT5sD9SQEx1ebbIHDLwiZWoRCLK9oCFCAVTLqfJXayfbM4gV+trNbhjufxF3dl92xSrV50r3U40oAYA8iR2Er8/e0AgIoIT5kVBUeys9uv1GU6ZF41O3N01CpyrpT3rxRh8M13mkoiDjWScTyDioiT81E1idel9wpVtZM6f0OeUGiYACgw+HdAwGqgGaQBwsOw0hIZOV3Wd9+SMbUcU0DEYgI/HrEqxoQjTpVwfvDT4cARA78OhDglZDxkiqMayz6RwjMRZKVd8N7UZUc+xse7uK0vALwPAAAAABJRU5ErkJggg==', ('floppy-disk', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACXElEQVR4nKWVv24TQRDGfzM2vt0T2JJBNFSpKRKFjiLiT4FEBx0ghTegoANqQkPFI/AMVKRIHiESBQUSFOEFDNj3J7kdittznMs5JOSTRqebnf125tudXaghXAza5ZRoBlzx3m8CK2dc0IAyhPC5KIpdoAdUJ8hHo9GoKIpdVV39n7RDCK/zPH8H9IHDxt8HrCzLTVVdNbMccOfkrlR1yzlHe4E+gJmtiEgABsA3M3srIr/iZGuRCSBmlgAvReSWmZVxAcnzfItFibz379M0Ne+9OeeenDVl59xt77157w+99wdpmppz7lUc1maX55snIrNYURK/XTYA+qpaNERAz8wOVXUrSZI7QOg6Qk1JIX67LACVmfVachlgqvqwWfEYRCSPQVUT3GFVJMna06P1usjNzJ4Nh8Mx4KlPTpel4/F4GEJ4LiLESk6g3/qvgKdlWT5wzmUcbyQTETMzAWQ2m10SketmRpPpv8gBgohc7QoGiJnOY1nS+iwZUGpdA0f6Qt0Y+xx1YHUa8TJyqOVQail6wLaqrmdZdlNV14Ht6O/UukGXLA0MkBDCzzzPHwFTgOl0+gV47Jz7KiI3mrjzZA5QSY2dSDyI/gHwR0R2pN6AahnBaeQCYGaLmzuv1MyuLcadRt6+nKBu5yAi951zG0BJvZmlc25DRO6ZWaD7GNo8EzPrxVuxK/tERD557z8Ae8Aa8IL67ulKKjTXQh9ARL7HKg6WZHEZeNPyHXBSkgroR75jL9GOqq51kJ8LIYS9JEnuTiaTyUXe0EU08vzIsuwj8Htx/kVf/zYE4C/Cu+SzR9NXEAAAAABJRU5ErkJggg==', ('floppy-disk', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAADW0lEQVR4nKWVz4scVRDHP/Ved89MkjUuMUpQ2AQPQnJIiPewq4eAGogeclCI/4EHb+ohXrK5e/PqJbCnwC6CyWEWQfQYIigSiA4oIqiJMfOj+3XX18PO7I9MJxFS8KB5Vf193/q+elUASBhPYbpEaNvPJMwM6dorC/Sqi+46VjcAjz7QBVlEIQuVl811OzfY1BrRLtDsjjMJ49rSwVSwmS9mJ6kEehz0jC5gBhJp1HxcvDm4oj6ZrVDPQoIZKnO7mC9mJ8s/m0k9cmgE6QmrET5uKIfe5PvjarW+9JGtUKtPti3LNP9jJHnIKeTcHo91OY+63zRAQHs1wTDMoAP2Yczt1WrYVMVCXB2tL5mtDFZnEm2dEmhwQl4EqnFzad+5wdUniAJAtfHyIAv+TSmL1QOvewvx8mR9SXZucEUiZLvYgAthI/XJbt8i/vb33gua2eEThBOH8TSkpAZEEJCGXncOxNW0vvSt2WAzm/9VkWWa+1ex5c/bwTc3gWUavvI42zPD3CUicngD2NxbnwYEJmZo/QiNGWpbK8tbPjU2fqiqDDDMIsAe5u4ouL13b+2l78YHU/lpv9vKnOuT+NeXCxGv31dmkHAgPhy2Ax4gTbzpdMO7XWVneykbVwmblYpJwhDCZD07oJQXRXi+GgtrAZ5jjkFZyYvMDtkuwdxFCAEyg1q4C7NAmeRG+9OfB9/CD1W9wxLwTtdiOVFtyX+X7Eina1k5UWPWzniXGPNmW48kAOr0QkxJNyyE0/fr7gkL4XRKutHphSjhjwNvKcUtk1CWm6XSf82zZ962s7eGU9f3f6wdf2dxYfRjltuLdZLM2jvRI/UCmtg1c1ffzt4aao0CQGsUL1z44YHX6seuGbS/hceDG4aDpEPb2VzayVToOXwa9wib9RY97DCIaeyed8Lro42jZ+ytX76e+aqNo2dCwWtp7N5ahlO8WW+JMH857liQdbKojXL96GfCbho6ZZEPcOu4SzbP26d42y33DpkFicSeJIw6ucAOdPaFT3BBCJQjF3gCM2knXqIhs8zxOzCdRPeuLR3cX1g/X4ynSJqfQprmZdPvQHtMbqS7zc1hpZVnzw/+sd0ztOlVF+1/zNAWUxZBwX6+Oy6+OHz+p3+3h/7TTv+5k6Z4/wF+yLxufiz8aAAAAABJRU5ErkJggg==', ('stop', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAABJUlEQVR4nO2VTU7DMBCFv7Fp03uUBfuuuApiw8W4Tjf0AEjAoqeoGzKPRe0oMqRKW5BY9EmWLP98Hr/EM8Z3WW6nSrmNKpwBHd1vVV8ATdMsJd1MJZrZZ0rpveYUeAB8Pp/fxRifgRUwY5o9Alpg03Xd036/fy284q8BcbFYrEMIK0maCO4PMDNz981ut7sHOkBWTmmaZhlCeMsTQ++OHaKqH9z9NlsUel8lzfKCeELE9TcrHKgiPNWKMfW3ufTXO6or/Ar/h/A+m12o/iH2z9/M2jzh/PCsRzQMxoGYOcAhcgEhpbSVtDGzcpspFalfY2ZR0ktKaVu4BQ7QuvuDpDWH/DzVIgGtpLW7P+a9kFPuMIpzK1GbUvqoObX+rIYOx36l+n8Bqrp2kCCXKRYAAAAASUVORK5CYII=', ('stop', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAABm0lEQVR4nO2VsW7UQBCGv3/XxkShgBaEAror6I8mSFR0PAJKQ5XH8OUx0lDBC1AgUaS+JnQ0iARFQkqbKrqY9e5Q2D7lDJwvSgqK/NJ0s98/u+PxQE8GshJndoUocQbqs5bBJW5lwoD65xduZkjCAOxgPOJXnVVrAAvg4k5Wb7w6Ou5zss5RIl183HqWFXpXh3oSa3Jp4KpAZVimOtSfn36p5/ZWOvlmJU57pMVb2T45jvd+02/HQO6EhsgCnFAM5H7TbZPx4XCfHJreqXOZf3o8cskfCWICp2XGv2TtUyAwhEsujjde/zy2EueYtgTn8jbPqwF2MVS8JISaZrYcmHKpuyZbAzashgNwvU9vSLfwW/h/B5fJ2nG+lmSLQVyMv6UUBMJIrUkXq2SAmWGCiDUcAKYgA1EiHuKrR09mxX0/qc6iufZ3u4relZgMKx54VWfx8OvpyYvJKZE9zKk9r11CIb2J52nmc0IybJ2yk2E+J8TzNCOy83yX0BrbXzfR/GA8unuFTcS9POjl9x99znIlN7xD/0y4we3/G4M/35bZtQ4FAAAAAElFTkSuQmCC', ('clock', True): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAACn0lEQVR4nKWVPWtUQRSGn3Pu3ewM+As0pY3gR6EYCwuxCpgEEgutbCJa2NvEUoV0VgaMH4hgmSDJDwjaGIgoWFtp/oFwJ9ndORZ3bnayye4GfGHg3sPMez7mnHeEw5C0IlB672eABeAaMAk4IAC/gW1graqqDaAHKGBpHZDl3wbgvZ83syURucwYmNmOiDyvqmp9kEcyA0DpnHupqvfNjJSBZVHF9C35t4gQY1wNITwCuo3fpgwKqHNuXVVvmVm3sR2qmQjJaY4IRBEpY4ybIYSFxtYQ9JxzK4l4Hygz4pjS/x5jvGdmP3J72lea2b6qzjjnVkh3oEDPez+rqotm1gEmBiMTEUTkXQjhg4i8FZGcvMGEmXVUddF7Pwv0NBmfWZ2vMhxltoZBrcZToFV676eBCymSYsRBo76sI0XPUKRML3rvpxW4w0B//icarrsKTNHvmJNAqC9sWDBNq04pcCY7NA4FdWmKRDJ4qTnPaaUe6ZMgAr2yLD+a2TL9OegN2e/Fe1+NcRBTNL/MbDGE8Bmg3W7fUNUXInIpddpg5pUCu+lnVA0BzorIlvd+GTi1t7e3VVXV9RjjShZEzrOr1OpmHF+/Bo2WICKPnXNf2u32TeAvsJztaZwYsC3e+zngE30hGocu/UF6b2bnRORqIswFbU6AlnPum4icZ/wgNYiAHiNkPeop/RlCuKJAR0SWpBaMUaXJoYAl9czPRKnxBOgoUFRVtRFjfCMiLWD/hA6Ew+q5LyKtGOPr9DoVg3q+pqozw/R8CEbqedMp3RDCQoxxVUSaiIzjRz23ayJ+lYibUplmmwE6IYQHZjZvZjspq4KjA3JgN7MdM5sPITwke+IYcqi52CK9/repxW0S8EAF/AG+Ur/+mymLgn6PA/APtG08A4gq7ZUAAAAASUVORK5CYII=', ('clock', False): 'iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAD6klEQVR4nJVV3YvVVRRda5/f15gfkxZ9aaPhU/QFd8ACCRICxVFqoltPvVj0UL1GYNBLBv4BJfZhQRB4BzRy9C0UekmYoaSe08kci7oyY+r9fZ2zerj3OndmGq398Hv57bPO3mufvRYxEBIIgCTC6fcQbX9qZMxg4z7oSQVsBJAByGm4SONZIByLrs6cYBNeggEQCfXxOAjc/1GdGnmejvsd2YAjUAmVFySABGJHICbghSBNVaU+yPbMHF+Kw5sVE8DhRlRvan8UrbJXUQNFJwQQgmAgRCAIMHTzgwIsW0XCEXVHn0QX17+B16drdIsQJRATMDzUsPKP9vFkrdtdzPkagJGwbltAkhBICJRCWepmzxICgJAOu6ia95PxvRvG8ct0wIsIhgkYm/DF5fahZJ3bXc7VJYmoDywhRClRlPqhvB5eKUr9GKXsg4KEkYiK+bqMh91YMds+xCY8JmDGJnx+asuedI3tK+d8BTLBolCwjBDxeTp24UsRRywjAIXBLIJJOeerdK3ty7/ZsodNePu59XCiOhxALQk9GpaGAAZFOo2IQdHCe1iWZqglMLyvqUZsW4du7Ewze7TMJQLu348BIMRnUIMrQQMEXJlLSWqPFbNXdhqIl+goYeVD/ycEiI4C9bIR2qZKhFagZHl5BOCxUjGCqRIBbTOJD3gvkAsLtVK0WnACawyZA2H9F7PoboLeCyDvNxJZuB0hBCCGZhM+S8uv6nZ10EVmaUaT4Jemh+4aDJmE3G5VM2n1DSlK8daNyc1P89nZdrxr5h0o7PAB59I15qTFFBkBAR0jdMk5YmnCQNHmK8GRW+OIZ6pTIwfVunt1vGvmTHv+2va6Ew7FKSF0KZIg5whCl0zgWcYUuJy/QR6LQsFXQnRH9LYfXv1d5+SDO+5p/nmtuo6DvXVi7xsYUwLPGoCj8iJx64H21pzF1bp2hicc7dt8cuQLl6kFgtLNTikvIvij1FQjzmf/ms5W2SNFrnDLReqFhEDCktUGVEKZdycowKcZreiEn9L77ho1jk5XhO1HRBIrU7O0CwEq/g51kSv0eyYQEJGQvcvR6crUgsv2nj9RXA2fJcMuFlT+pwu6jrWgnlCZDLu4mPefZnvPn1ALbrGe/94+lqxzY8v0/DYUoafn5byfTC5tGMedXT1f5ETThxvR45uufBgN8TV4Ie9IJALUHeYAoEAECZYNGeGAOtfH535d/2Zj0IkGDtAICUB1cuQ5Ou53xtG+h9ZeXY8jEA14qA+aqr0OZLtnvha6mrnIQwcvQM/91YKr12weg/iCoG0SNkIYAtEh8Zsjvw/QsejIhUlOwKsFhyYCBwTtH6cTD2GTapR9AAAAAElFTkSuQmCC'}, 26: {('play', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAACLklEQVR4nLVWsW7UQBB9s+s77VgnCgRVoKREQkhICBB08BfwAVAHCihoEKKhIKIO1NATWhIETfgGBF0QEhTnVeTdR+F1zlj2XeK7e5Xtnd0382ZnPMD/MB3v7W+DIK1nquoGyVsAvnvv99JaBiAA4LKEBoCo6hVV/ZXnOVWVzrl34/H4QsPOLktkAcA59z6ReFUN6fmPc+4hgHHDVnpPmhMJkCQRkdMkiUoqQzIAOGWMea6qX/M8v42ZhNkQohqh5a0FQJIlgEskd1R1W1XPASiT7bHkbBN1SSKovI8AoojcI7mvqvcbzmU9e3uJFtkakkFEzorIlqp+cs5dQxXdXDmH1EgtZwBwXUR2nXOvJpPJmUTYWXtDi7HOTQAAY8yDEMK+c+4uksTts5etegtA0mU5b4x5o6ofRqPRxUR2lLeVtBdUuWHK350sy7445240nFkZEZDkJHkoIjmATTRa1iqJ5uJE1b0ARFVnY5JTAC+whhyVAERELMmdsiyveu9301oAlo8oADAikpH8EWN87L1/m9YMqpt39DIETCQWAGKMW9bay4mkLtjY3DAkogDAJpn2SG567z83ziu7Np2EKAKAiNgY4wGAp0VRvMasx4U+ki6irl91LVMGACS3ReRJURQ/MWtFvQR9RLZFVsuUkfwmIo+m0+nHxt4y2SxETSTJ29/GmLp31df1b4zxmff+JYDD5Ew8ThRdWPtw0jdu3UQ1bjVv00rGrRprGyD/AZnF4YrILQl0AAAAAElFTkSuQmCC', ('play', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAC7UlEQVR4nL2Wz29UVRzFz7n3zsybqe1C4qqlDF2akLBgQYoLu9HwwxhDaIIu/AN0K5YE0nRHWKNrdDnEmKgwAwmZBWo0MbJgyaYBiQsNMYV25r137z0s3nQ6wDS0ncGze+/m5fPuud9zv19gQFqGefH5xXcjSwIBYP3HmWl/e+7j7Prssf5aG04o1vcq9iAGgPLmzBFjS01b5T6kQvD6zvv8fPLBo/sAoAYsFxH2AipsuQaSkIJbsjWzr/tfSNNU0SbmtCuV/vCt+pdqvF3mIoIasJu73z3oDAQAIt5EJtHQETDdpzEoYspWzSU/2fm9c6P+HhcRSEhtuN2DeiIRwK2/NYQNAUrXoncOhxPHm3nzwNX1G9MzXICXQDVgdw3CEEtIkIRLu4pppuiq9tOKLf3pmwc/IwEuIqgN9yo7d1y6JAwB030SAyPfslVe8a36neyn2XkuwJNQe3l7O3flM1DYmXtJTxSTmjkm8ee8Wf+q8zhdmfrk7383c8cVxJFAQM9OwKadGACYyqT5vIbKh/56/QJPrn4LFJEht2AjpZ6AJcB0LXpD7rc1841vHWyl388dIhEHz20s1wsJl+ZS+jQGW+b7dkK/ZT/sfwcsQj42EACYojptdz1ktsJaMOYcUeRzrKBXaU/FMExREIGYTNhySLWhGC8PXsRjAUnwlRIdK7Qh1c3Q4Re1jx7ek0CyuIRHAgkoynvKuLARH2JDF9w25b0nkAQJiEnNWJ9JfiNeeSmwHDGwUQhlR2uqtKEbf1GI58qnHvwKAO1lOK7AD/tuxyAJEQSSSWNDGv/JO1gpH1/9Gui1jHcRyOGQl0HcqvsBgACESkIHAb4br2br+cWJ04/+kkBcg+XC9oChIAkW2oJFITgL6yaMCx3dzaOWqidWbwHFHNHbwY5ae7+VAwCFxyiTivICYvKGsTRYC524ZNeqR6snVm9ttvKd7GJQ/9tw0ld/3GrMTOv23NmsNTvfXxvDuPU87DUOkM8AYld+AhHlkWkAAAAASUVORK5CYII=', ('folder-open', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAACeElEQVR4nLVWMYsTQRT+vplcNrMpgjY22giHINb+glPxH9gIZyHY2GktyKGtlXiFIlrbeiAIdoJ4YHHVIYbDwtPKA7M3Y7LvWeyE21s3m8TEDx5k903e9715b94OcQSDyZAG38xgtGlrmoTMRAIA6HQ6Z0QkBaBlvzHGe+/34rPBP2bHbrd7Ks/zTZKXACQlAWPCAOC9iNwMIfQBrDSQ6SQfnXOvAVxtVENCVfsicjmE8HmK+Nqs6ZzLo5KmGuQAWqq6T/KhiOyQzGPAcVCq6v4kIXTOaZ2jBgLAxOwmrRmq6lPv/e2KiMYstGIEIKo6KgWpmjXG3EqSZD0+t5qIBMVWscZM/LOZYAJAjDFrJbFAmbHkWOS8GABGVW2MbaNAKRNJXLgL4I4x5gNJwfFz1QiSKiLWe38AYBSt8MVmGNsvVb2QpumB9/5aVAZMnxxlKIoOXYnkQxHZGmckJK2q3vPefyW5S3KVnCf+X9mVf39rIW6Zqu4eHh4+6nQ6d0muqmpAsceLQCNRm865EUmb5/lau93+NBqN9gA4zDZsp0EAGBG50SJpRWQrhPDWGPOSZDeelWpHzos8luNdCOE5nXO/ReSctfakqn5EcYaWsWUCgCQvZlm2bVR1I4TQF5EnixS/gnFzPcuybBuAJQCkaXodwAtVXVY2qqo/rbXnB4PBDwA0vV7vhIg80GJSLiMlIWlI3h8MBt8RR1MrhLBB8jSOajPzJKgjQdFlO977xyh9m+b5TMwCZVHoK1mWvUEhPAeKg/oKwDC+mDT+p1mOYq4NRWSzSgLEmiRJcjbOpkWyI8lhCOELjt85/htqG2r8cqE7WwW1t6A/QjVIc8926M0AAAAASUVORK5CYII=', ('folder-open', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADdklEQVR4nK1WS2hdVRRda5977n33JdG2DlTU+lSKIM4Up7VYfxgbnIgTBw46EQRBHUeh4LRORMEfDgsOtMEWRdJOFKQBkToJ2iRP0VIHTdqYvPs5Zzm4SXzG99J8XLC5cH5rr733PWcDa9AkTBpgkzD8H5BACbzhmj0SJiQEADp7312FQhuR2pg1MUvRI+cXAEiTML6FuBsiXv/8nlszj/fp8HiolHFNAQkJQJKgAPFd1YvH84nunC485HFpZjDZT9AwR1ic7nyZ7ndPl4sBHBBACUjHDPVKnKvL+ol84reft/J8mGr2TneCGRQjbGimokLWtqQqdTnWeFuKF523gMAIC82hTOiNl/nULwMdYTHV0aCJAcpi6mnMCFRrWzbtDEAVKn347cj8K4+eQ+xXNpRIm47h+pgUAdrGYN8GEMgOOOtdjcfzZ+Y+0DQSHkEN4L8lKyACCEaw39h8zYyJGcwIM/SZwSBElIpUPAoA+PMfZ/9FpAhlKS3NzRkbh4caN1kzZgCMgNP04QSjSDR9ONEkLOnPgW/RqlqzsVe/Xi0n32ufi6htWzkEgLHctFyUbtT8Eo+crwHUwPkmysVURxLkEgjEcrVaPriy3F7ad1v9QqzkEIDArW+OfjhBgUxIeQNgKatqpT6zrigmI+aKq2Gy/dzvv5ZTd8+6MX/IFQII+O2yrMGvl5IAJEQo8EcShZi2aOVSmG1NLJzsfdF5w99sh4orVQHC7ZBjM5QkhICUxVSnTtvmesv10VZe/1BV6QKJPNRNpe2JRYhZTit78SVLR831rtdn8mPdb4pVf9K3bSTUiHsmAUI2Ylas6Fw2vvAJy7OdMjDeHyscaGXuQigVpL2HjESkJ1WGR9Lx7ozVJU7kT3bnEvE9IxC3XczDEYXoR82FIn6UjndndAqOAFBMdV5Mx+zT4loM3GMBSFDiqRi16FM+gMfmruBNkItTB/e3YT+a5x11JXHAtbRDNaF1k7niWny19ez8OxIciWAt2Qmf2511qUjA1DxBO7ZGDELaolXX48Xs9lvelWBgc4MnacKXQxFBa+JI7LLamn/bzJPlql5LH56p1nLTEFW1PnMex1TDbtSkDAMJSVCWMxZL4eN8YuErnYLj8wgbawBAXx+8t/jLPDx3X3MmKsQqH+9eWu85dn3WdrBlVIY2jzu1LXq/vwHe0/bXU6Z3tgAAAABJRU5ErkJggg==', ('gear', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADeklEQVR4nL1WPW8dRRQ9Z9Z5M7N1giIhIZQgDKVxQYIiREJKJDr4AfkJIOgMuIvEP+BLNGCJhoKWGAswAhFcAS5ICkvIEYnbfTOx9x6KN+s3dt6zQ8OVVrt37p0z9965HwucTgQwijF+GWPcizEelGcvxrgGYFR0TgU5iRwAa9t2SdJvMwHIF7qu2xp0TwKqD20ALJQ3q+9lkgJwUOkflLXlgrMwB+ORgwSgL2B94R8C6CVdmeM9i8yK7iyMQy8GAB9C+JDkWNLXKaVfvPdPOuc+APAmZt/FYMxXZraSc/47hPAiydclxZTSWwByHa4+hPCxc+4GAEgCgG1JZ51zZws/l0jCzPZIPgCwSE7sMbNPU0o3ADQEAO/9taZpvpX0sISzjm9f+NoL4Kh3tc4QPiM56vv+1ZzzLQeAzrn3isJwkSxxVwUw8EO4hWmWNRVfJ5EKNhlCuExyc4blNVnxFJL+KeF64rhsBg2Yl52kXQA7JJsimHfIj2Z2Pcb4rPd+0cyuA9jE/PrpC+aOpN3hjp5xzn0DYPGYhUbSSfppPB5fRcmginwI4Tvn3CVJR/aV720zey3nfMcBcDnnv0i+AmCbk5Q5tFATerccMqQ4y3cG8I6OpqUVjD9JXs053wHgBrcXuq67J+kuphctAE7S/ZTSVlnfr2T7AJhS2pJ0v3gwyCjpbtd19zBJDJt3if+FTm2oKFY4AAdt254neQFHU9hIngshLJX1M5XsDACFEJZInsM0tQlAJC+0bXsek3Y0CZ33/qKkdQDPlXgfesoJ3QTgMe1nQ+vxAG5yaAXF+ILxvKR17/1FAEbv/dPOuQ2ST0maVUtDBm2a2UoI4TYApJSWnXOrAF7C7FrqSTaSdiS9/H8V7CUCYIxxg+SVUgt1y6m7+3H+MDPn8H2pwY3xeHzNAZCZvV8AhlkybBjWUPGHKVyDVvwwIHsANLNVAHIAmpzzLTP7hOSI5NBUtyU9KG2kptorlDA2pZa2JywXSI7M7KOc8zrKmDg++FIZfD+XwbcK4A2cPPjWJK2klHarwRdSSm8X+eNRjPHztm0VY9yPMao8+2Xts8fBOO3nZASgIfkDpndzxCMz+77oj+ZgAGWhDsPxMXGASbb9KmnoBod7JaFpmtuY/ojMwnjEo1lkANh13e8A1gDsYdJM9wE8APBF13V/YDqR59K/pNO+4BRhIx0AAAAASUVORK5CYII=', ('gear', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAE8klEQVR4nLVWz28dVxX+vnNn7rxnvzSkpKWoahw1aYKcDVEWbVGE6lKxSFqyisuqEuof0EUR7FLIuv9BC6IbVD0vKBDCAtE0AoJAgopFgyXs4jiqUogrSOv4vblz53ws3nuW4zoOqtSzGM1ozv3Or+/cc4h7iAS+tzBbHupsvFF2+M2ctBcAyshbqfbfLA+mXzh29mpDQrvh2D2MGAkdjLePdab4bWTdTyAQCMq6v9O15x+Lt4+RkLQ7lm0BpfoIuoRCfQQBxMJsoT5CMDuBQDUt8kS/aZERKJidkGBYmC2EbRgCJ/rF5GUcenuHG/NXEwCkC34SDOSWXxw9SPOTJF4HRrqY34Yx0d+0+s5MlQd8FeSgML6FlX1/Hj649nCcsh+69LxnxAn+1uxagQRgIdd+brnufXBkz+BxQmfc0Y1TehlPXatHhvoInEc7/MXB16svFS9iw4FGSEmLgvZX94X96WPfLf2I9xnqW/4RqbVY2VEUBKYM9b/yjzvfWnlRfQQCwOBXB57udIvfNgNP7jAAoapIb4GUvTUybKmlxqnejM6lNhYWLADDWiLQmsHLrsU8yN8oT6++bRJI5ysA5EIgUZBgneRNliZGXHAJiiUZS1KCXHAAMDI0WaqT3AiSKFwIANQ6X5FApl/PPFnSrqSsFkDADiLBqy4NLVAn/zcAVNEeRADqgZy8K7XbWDA07k9aC9xoWq3GKQvSpxkjwasps9zoD8O6fabqhCODjKPDun0mJV2ppsw0jmzbuTZOWUjZV7PzxqhGPz90uOz4hRBwdKuHEjx2aW3SH//5j2LuyEtL9R1gFw9XWfmdUPGJtO1c1aW1jsUm52e7p64vmwTrnlleGt7yp3KDxSKSwthDAnKoqfn9Iy8t1eojSqOWUB+Rp5ZqOb8nx2ZrCvAikrnR34f/9bnuqevLEsxIuC6h6M1f+9BbvR8iCUASVBW0pvab3S+svyuBOIuGhEgIZ9FIYNlbf7ep/WYsaGNGKowMvd+bv/ahLqEg4bveT/+PrN3y7U28o5gE4xzyen/mITM82iYJAEmwzvKysgcG673jJIQFlJPUYQElCU1jz/GysgdSlo97i22SipKPrvdnHuIcsgQbkeHiI4fKUFwIAV+5GxkKFHM89dnJwMHPZg5aictxKhyob3tL3tlLE3qn2q949nPDln8BgF6lE4CdLyr7Wr3hn+olCW01bSFttKst+PXPvWHLgiFnPUEJrH85c7nqhZP1hjvHxgQ4NKoVMLqCCDCWo2mRGgmAtqRLIERsfrfVtFm94Zer0ytPGwmFoB8AoBGthCxBVaSVBelSCwBGGAmmRkqNxNGdZiMn1JYFWcURxSVkM7QQKOg8CZn6COXp1bfrdf9Rub+IVc+KqiJT0mJufa2zN9yRzrGBTUoTQGdvCDn7zZS0WFVk1bOi3F/E+nb7WvfZa5fUR9hh8GEo2Vvl9X1/Gh5YezianXdp/m6DjwEpkG9a4jnc2HejeeQ/j5M641InHi6+i8eWEnY4uKMML8y8UfXCC/UnnsnR+JeQqz1W1J/4TzrPrXznXhi7Lifqz8ZR2Pw9xsXe1B89ROh36iOoPxt3W052jWi8bnl9ceZ4jPbXNgGtj2wVgbACSEN9tXpu5W8T3XtGtJOQcAmM69Pv1Rt6EwEfCWgkNAhYq4f6afzyF69q1Aa7Lhb/A650AlZCrOyoAAAAAElFTkSuQmCC', ('list-ul', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAACAUlEQVR4nMVWvWsUURD/zexxt+/dnQixUlOJlRaCH2Afi6AQKzvRQlPbK378FQYEbWyUpJSUVoKpAiLYKIb8A8HCe1lvMz+LfReXMxuOvDsdeOy8YZiP3868GUFFAiCLPAHsYcokh8gZeR27H8nHyJFzzt0HMA9gLYTwMdH4gd6yPM/XVHUJAEiamS0URfE+RnBFRB6S7KIZgSYiyUJEVsR7f4HkJoASwFBEcpKrIYRbACTP80+qep5MSs60LMufqH5+K0YsIrJTU9pGJTzyAbAtEZ6nAJ6ICEh+NbPFoii+AWC/358bDod3VbUXsZgIPhEhAJjZLsk3iFnAe3/Re38dwLGRbgpWfzmOXwVgY3LW+AxpZDpiJggmifaNOOeWAJwys/WiKL5jBn0keZ6vqOoyAJDcEZGFwWCwCYCdTudMlmUPEvvolXS73XNm9hlVif8SEUfydQjhNgBxzn0QkaspfUTyh9buTdFOAz7+K+hejhfDyVgMW5hBMTTJ62NCG/Qmpf0+OszQdLNyzl3y3t/ALJ8g59wzAI8PelR7vd6JsizvJD6qb6Xdbp/NsuwLqvdsN86jFyGEZVQV+U5VF1OyIbnVarVaXZIZqsHHeI7X9E5H5RRf86NRvqqqN6PBPTO7Vhvll0XkUUofqerz+nJyD3+Wkw38pz6a2ro18wXyNwOSAOkOsVmzAAAAAElFTkSuQmCC', ('list-ul', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAC8klEQVR4nL2WwWtcVRTGf+feO2/ezEQsMUKNGWdscaWuFMFVusjCgiZ1YXdFQS24695i7F/RgKgbN6aklCQ1yzaKoCsXCm5azAwIQtE40STvvnn3HhfTJmOMmBkn/eDBfXdxvnu+e75zjwCoItyetgDcW1c5T2DEkMM2VRER9P7acA3hjd7/wLjW43AAujhV6T7i3hUn9XwnLom0vnlAJkIcMom/QXQRm1UaS+njpTmySJFrJI8zpVdbtwC2V55+KU15P+Ra04gcrsG/BBe05MR7z4LLq43nnZG5/F63UKRbHjNpnvMecEsV8Tfjx6binjMhQjJgGgpYgTy+YlTtdogarBUHCImIwObeqZA2FigJuAG/kkAJgLYA+JXGh0nVzmOgm8U7Ibdn09m7d0VQvT75WBgrvxULHYsRRPVI4qmIGgPGmMxq+FwUREDz1adekKo72fn5968mLvy21V95o4AA6DxGruxX14Hy3vfYsLi9Hv/bR/MYzkwbWB+SZRrO9BF115pz4uTJ7mZYq5xv/zRy6RTErzYWyifcRYJSZLoZfZhJZtvfCejuF/XTibWXYqAWAmKOGDgC1qLGis9yPhW/Vn9Wov1BIIRIXn7UVHwnfJa+1rrQ81Hz6/K4fZlthUFvSgEL/o/QMX17h96X6H35BugI/4ghoj3plhsL5fF96bwPM7UH0l2vn3Y1e4n/I53nk71zZqvNuXLFTGZbYa3yemvjWHx0EMdW3g/FsHst6MapF6WmJzu/dL48thbkVxpXkqr9AANFFu8UfU11a/mJiWqavjlsUy05k2W7xaJkK6eeQeKPzmCLQFYet6n/tfgonW1dVEWy1ebNdMKeZUfhqCXXDwv5VtxwIqFmjNgQtABRuqpiOLGXsugUASiGIFJABYW6S3Za3+eV5o1konQOH13INUS42iNB82XzdtyNl0OhtRgRGfApt4pH5KoAtBenKpNj7h1JpJ79qUu1cxvfPnwfjXTcOjhAyv4AOapx6y+BuJWWHnMGYwAAAABJRU5ErkJggg==', ('layer-group', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADuUlEQVR4nKVWTYhcRRD+qmf2TVXPgooKGoTk5k/Am6tEPIgXkygx5OBBBYnGH7IgDl6ieFfQeEhEIcGfuCoBNSokeFEPuQQvEohkPRn/BQOKDNM9M/u6PGz1bO/LxN2YggfN6+6qr7/6qquB9VnLvvX+v8BoHQEUQAKAqqpucs7tAoB2u/1Jv98/a+uc+arXE7QM3ipBiMgdIvK+iETvvXrvVURGIvIhM985BdwFB6DG2JWovPdbVXUewDYigqoCwJJNt4t/XxDRwcFgcLzw1zZfWgZyMHoAVMy8i4jmAWwpnNVYoQhYodQREakqVPUUgIMxxo8BxNI32UYFcKWIPAzgaSK6xZwnm1sr4XVmxIAtAngjhPAegL8AEAGgTqdzj3PuEBFtKtBnKi/FJsAs4I8ppceHw+GXDoAS0ZxzblMjB5capNwzVlU45zYS0W0ANFM3471/VFX3EtGtl0hbtiZ9ZwC8HkJ4C8C4KcOOiGwD8Bz+WwjZsiBaRMtTKaVTRPRKCOE4VgQx2ZgFMTFm3gJgHxHd15B2pidhtcRPqOpLMcaTDTAEQDNKFZE5ETkiIn+IyNsppfMxxvvrur5ZVd8FMCKitgVyNh6p6kKr1docQtiuqr+LyGHzsSAit9sBlg/kvX/Mql1FJFe+MvOnIjJna65j5v3M/DMz/8LM+7331wOAiMwx87Fybx5773cDy9WbuV4hXnUIoHLO7VDVHSJyEsDLMcYegF5e573fKiJHAdzlnIMu2whAp0EfJgVryOcBPEhElfE+NDC5Lr5X1a8BgIjuJqIbC7EsAejYujGAowAOhBC+gRXsKjGIyA2q2iOi3UR0hTkaWW7aWV2FOBKAygL8o6rvAHg1xvhTUwwldUxEV8cYeyGEDSmlF1T1VyKq7GRjVR0atWMLXKnqbwBeDCFsiDE+45y7CoA000IAKu/9EyJy2kRwmpkfKXKxR0QWiwTnpC+KyJN5HTM/xMzfmhjOiMhTACpk1THz891uN6tlqVDPD8zcAzBjtD7AzJ8x8+cistP8zzBzT0TOFYpbEhHtdrvKzPsmYrBL9TARbTTux9kJESGldJ6IDrVardf6/f6fADA7O3ttXdfPquoe59w10/ap6jm7VL9aq03U9uVkj1X1O1PdZiKamSYWVT0L4M0QwhEAf5eqW6vxJUPbrI+hoXeNxveRzU18r9XK77VWvr2400YZUKOVHxgMBicKf6ta+TS72ONkYcrj5IP/8ziZZtOeWzsBULvdPna5z62LBbysB+S/uWPZJ/paDCkAAAAASUVORK5CYII=', ('layer-group', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAFVUlEQVR4nK2WXYxdVRXHf2vtfc65HwVBaSKI3k5opCmJMVEb08QEQkI60yLVCsTAgxWIIQ4aKzGAMcYHrcYSHmaMGgg18sTIR9QyXhKlD8QEib4QC2II81EBYxsxtffj3HP2Wj7cmWHKlFIS1+POWv+191r/vf4LzsN8juBzhPM9P5vFd0vAMVxuIgF4t7OtMt0HkEV7Qq5begnAv4tyFbLqdzaTDeAgzKHchAk4gM93Pl2L3IWwL7ZCAVD1UiUij3tKs/nu5T+ecbl1sRsSuSOAirx1q+rpzqSbTCsyFRpC1TfMvAZQlZi1FCud5N4VbDabXH5qNfboUeLVV5NExgll9enyPWx8o+35qNXbF4JMh0x2okLZM4CEoLIaA45jgBZtFQxS7c8Bs8ffsMcn9i8N12OLOyKCv3m4c1H7Ur1V3O+MhW7HoByYIbhw7oY7JBwpmqoo1KX/TdR/evqkPXLRLctvuiPiIPWRiWulwYNBZAvJKUee3BEV9FwJNiR0DMGLXAJRSMmXvOT2uGfhDyrglduOcEncUpfGcGjjHrzHJACyElOWVtUDI2yOnST2KQFXd6Q5aB+q/lF9RZQXGheEWDQ1uGPOO9N1w2sguWNFQ0OxKWQS+Gv12ujOote+3x05g94+v7WoqaYQuTvmuhOBUd8wJ8mYkfI28DEhhFC0FBzqkT2HyKFY2FNyzZgQsMqgFUKsnTiMulfsVE/3qsoeKYS6ZyTzWkR0HOOmKjFrK1465j5vLj/MJxeeXcVYj73Gut4TEzvyFtMEv46K3yWXg43dC38f/qazLcv1nuT+xaylOUMfgzSFum8jhLlkdrAxtfzioHvF1ki6h8AeNX6fBszkexf/tFa6wZGP3NZox4eoHascbSlp6AC/DvAD2bXwvB/pfLAO8i3gRhxBmIvYj2Vy+Q3vTuxIwr3u7I0NwQaGRoFMGP033VZcv/RwBFCXtXFRG/ipVCKSF5v0BpLfUHe3PFu7/SibXDoAHFj1rZ7uTFbdLY8S5TMhQHnaPI1sJCpFHsGd8RQANpTO3W/OWpqnnlEnLxGJRVMDCqNeetmRowIIfk3WDleufOyEex2DFKGt1H2rVHh02JeZ9ucXnl8r3Xoy+PzWy2utD2B8Obb1fQycsrIRoEVDI/kK8UqnLK0GrMg0X+nZKUR+UY3k/tZnX11ej60rH80BFg53GhT1B7Jdiwf+dby8LPX92zX+WnFhyItCYzm0qjyVyvJUKsvSqqLQWFwY8tr99TS075w8Mbgs27Xw9WbbLva5y5vrscUd4Vfbs6rV/5JGvhqifKyu/QVxDsXJxUcA6u6WO9zkm7ElV64Nf4G67y+L+ANxcvHnY7+JW9y5O+Z8vK78mCefzXrth7nxxUoAhr+duK/4cPx+/XpFSp6KhgYyoe77ogsz2eb3z8gn/1JV3c5eRfe7u7j74Wxq6Un/8yey6sS/7wL7WtYMHSqnHFoKKiF+KKM8Prqvcf3SQXGQ4ZGJa7OCh0KQDrVTlla5Q6PQjIZQD+ykGg8q8QGZeuXESi83m9bfMLgjNvUShs6wtEoEikIzomDmizZKt8ep5WfOkIkLLtVbfZ1MDAcpASmPmmtLGJ22yo1jAKpclW3SzPrOqLaRgBbNEAlQD+0lh5/1/um/vHj/0n/eYt27C5/hXmmQIivGrKtKx8xLkKxoq64JnzH7KuGxj069Uq7HPreUdzu7BJnGZXdoCKOe4e6jMZskz9vrpNx9Jptaml+NPauUv20iv9NyMg18IbbXLyc85sl+8p6Wk7PZ2rq1UtZht7NNnc+BiiV7srHn/Net87L/xwL5P3uLD5ab1s6iAAAAAElFTkSuQmCC', ('minus', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAAfUlEQVR4nO3SQQrCUAyE4T+xSA7SA7rwCK6KnlAPMlQlLloQBIvgU1DyrbLJ8DI8KKX8DHuYV43zr0A2zlxm3K9aR8TWzPr5FfZ8bVEClpknSXtgBOiY6rpExMbdd5ltLnV3IuIsaQA6b5L6gk9Wd5R0YK7ua/7ve5dS3ncD/TUjqlrDg7oAAAAASUVORK5CYII=', ('minus', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAAr0lEQVR4nO3SvQ3CMBAF4Hd2HMMA2SB7RGmZJkVGoEKwDm3EHGQCSioS23cUKPw0IEKEBPJXuXrnezogiqKfQcNDAEIDPWl6iUCATJr5Csmw1TZPHYdap8hdL6Lktu07mCAmJXI9Wqv0Gou2B4AETaGp3PkT+8pmeokjw84Vxo3BpSgW2EyhO3g3A1bSFIm6/mRk7tOBdx6q6zjUZqLqguO9IbMZqvua/zvvKIo+dwbRwEGXDtxDugAAAABJRU5ErkJggg==', ('triangle-exclamation', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAC00lEQVR4nL2Vv4sVVxTHP+fMMu/eOwZdAyqrVdDCXwRSBLKtG01A7BQbi5QREkhq7ZSt1L8gG0uRlIEkJr0QsBDcrYJVCq2eWuzMe5u5J0Xu5M3Oztv3FhYPXJh7zznf7znfc2DgPZnsNc57fxmgLMufW37br4IyAOfcWgjBQgjmnPuh7ds3kqIoVkII5r0fe+/HIQQrimJlXrJZ0gmggDrnnonIOSAmn5rZelVVn6S3yC4S6gwiBWrv/deqej6BZelEVT3nvb8J1LOwdutIASuK4khd1xsicqiTYwBm9kZVz25ubr5OvrgTavcqBLC6ru+q6uEEoOm9kTSq6uEY451EPLXwaY6M/yT7FHjKRLJ3McbrZiZZlj0CPmAi22dlWf7Z5O61owdN5em+PhqNfh2Px78AL5hIpSl2akd9RAtA7Zy7ISLLqbr2+mY991pElp1zN1L8wiwiAeLi4uJBYNXM+nSv2SmNpNjVlBu7eV0iBWJVVbdUdYk51raVV6vqUlVVt5nI2UukQMzz/DTwrZk1C7Ct8s5pW5ZyvkkY28jaRAKYqt4DcvrX9Z/0bum7W4QBuare7+Y3RM06X1HVL9m5AE3CcWCQzvGO738cVf3Ce3+ljdOWYeC9fw6cTNV0Z9NU+DLdP5rSdbMIf5Vl+TEwAkwTYwwhfCcip+gZZKfyD9PpdtOYAlFEToUQvk94mQDinDshIhtAoH/QjQS/O+euAlRV9ROwwk6Zm+4N2DSzM1VV/a2AiciqiByYIgUpBjN7OBwO3w6Hw7dm9lBEGtC+7k1EDojIKmAyGAw+V9Xf6J9Lt6M/8jy/ZmaytbX1GLgwpaPGIiAxxkvinFsXkTNMn8321sxeA4jI0VmxDaaZbYj33pj8IedJzNP3eJ7CUowumNmPIvKViMyT1LZ8dgiYGWa2JgCDweBilmXHYoy7/rz2aKaqUtf1q9Fo9GSfMGfbv2UdAG8S+onSAAAAAElFTkSuQmCC', ('triangle-exclamation', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAD5UlEQVR4nL1WQWwVVRQ95715M78tLRESIUjkt8iConFnIltBogFc8eOGhUtNNNG12pBouhLWLkSWpnUD/AhYFixITIwbE2GlBZREXULq75+Z9+5x8ftt+79tQY03mWQm97577rnvvHcH+J+MjxIkgFDvvbwyeRwAilfutPsZiL73X5rm4AGge7F5Xjf3Szf3q3up+dla31a2JSPNwbOFtNx++khjNFuoOlYDQD7qQuzEo+H4z9f7MZvlcZuCrBSiTxEonrUkCXACnCUpGc/pO4S1sf8ICIJjC6l8qvlmMeGfq7syAp6Ar7uyYrt/tvy1+RZbSNDmuTZ0agYOgOn65C7vMJOWZQAoQRIEgGlZ5j0+XGrv2w3AVtY8JqNDIAmVHfs4G3M7YiXLMrgiJ4uczDK4WJllY25HZviIhHBo4/b9raO/udXlyReY4xvVMjh4Eg9j0us00AV+AWEchuQCXVnhxbETd77dSBgbt06gSeeyjM4gC4VjrHFr5Pi9q42T965YjR9C4WiQ+YzOS+ekjRkNAWkGWU/OzdPFhDtcdiwB9ABA9thqDn41JX3ZsVRMuMNVu3maLSTNINsUaKUi08LUdk/MplIC11fJFtJQawimUoLDrBamtgOwQXbrGc3D8Qys20nv5+NuT6yUuNURAEDAxUop3+b2dJfjBzwDw/z6dX99SHBowbrtfQd9wXfqJTNw4HohKPWeQaYgfL1k5nP3dre97yBaMK05W6uo870toPhJKFxuBnGtKgnAEEmIhGSIa6EI0AwKhcthPEtAmF+zk8CqnLuXmyeLMXex6lgCVtkIsBDoUtJiQDYNADXjbe84VdeygfamfNT58g97rXHi7qV+bq5sGn+Z31vsGvXfZ7l7pi4lckgoygIZoxYJwGecirXEgRZKsFCQqbIfQyc9j1P3SwByuAFPwp4c8e/m4/5AVcoGQfqt8Q6AtFPSTu/6o2ggjnBVKQvj/kDZ8O+RMNyA7zG6tn9vrXSbwGiK4FCVQAoN+lRpISy5U3gCqGr7Mst5pO4qEetFI0E+gwR0Av00jv1035FQWcXZMOK2xYihVqwgyeWEoi6wtfiARxcfpMouuJyAhqcrCcYIhRG3raziLAlx+eLk0azANYsSNjgzfUax0vXcrPWgYxwZy+aygi/FrtYJZ8DMZWRMOMay3bwVAqerYfUMoeUNouza7wBQNNyuqrv5uBNgeaCrK92mrk6qijJJtuVkp8yTOQAkqYK4xa0hkHR5RpfVUZ/nE+6N3qJH+JlZCcmIfOtgAhTqh3aeAFB/1XyZAbtTCWGTq/6xjJAvQNX4Lbx69+v/JOej2J9UW/thhLbWBQAAAABJRU5ErkJggg==', ('circle-check', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADJUlEQVR4nJ2WPW8dRRSGn3d2Lztry0QREtDQhB8AJfFHgCAlFRFVWkQBEgIEFTW0VJECFEAK+AVRkBAfBqPESU2FaEgbCYm4sKzd1d2dQ3Fn4vHmOqxzpNHuvdrzPmfOnJk54mET4IABwHu/KekNM9sCnpd0GsDM9oC/Jd0ys+tt2+5G/wIIgI1Fx78NoKqqi865j4FXIvhRFoCdEMJnXdf9PNYag1x0WKnr+grwtiTMjDg7ZYMokkaRvjWzr9u2/RBoMs0HTg4Ia2trT/V9f0PSupkNWSqm2AAgqTCzO2VZXtrf3/83absMVvd9/32EzCNgKiQFVJjZXNJ63/c3gDplwSWi9/6qpLMRMjsBYGyzBPPeX40zdQKoqup8URS/mlkPlI8h3sfI8wz0ksphGM53XbfjADnnPmGxqOMqnGImqeThNAuwqC15789K2uVoRU0CJEEzuybpOeDCKOBUlRslcJnDDTqOKsTneB8ZEGKFfdC27eeAvPf3JD0T/VJpF2Z2uQS2sqmOLQFC9p5D3mua5kuAqqpelvRk/DZppec5J+nMEpABmNk9M/tTUorOsigfQLz3686562TlnGtKOuOAUyNQyv0e8FLbti+Y2XcR1rNI7/s5RNIPUSefTa556tgzzMxwzs2BvmmaN83sW0kz4N2mab44BnKsnuq6vg+c5mi1JKc/nHMXDw4O/gF8VVWbXddtnwBiLKpyz5nZ3VHKiE5B0oshhJ9WV1efBtoTQnLNuw64tQQE4Mysj7AfV1ZWno2QzanpyjRvTtmwg6QihPAXsC3pLWB1AiSBDNgQi3X6XdKWmQWWn9gBcNn9NOW4GiQ5M7vZNM2rDrAQwqeMbsSROSDEQ3fqmWiAorY5oOi67rcQwrV4OM4fASsnQuaSyhDCN13X7QBFWhcHPFHX9XZ28T3unTSXNDOzO03TvBYDD47DBWvKsrxkZrfjxhzimGoDi3WZmdnubDZ7HWiT/rLmpPbeX3HOvQOcqDkBCCF81bbtRxzTnCTL260LWbv1f73DwGG79ctYaxko/Zc3kBuxgTzH0QbyPkcbyNvRf2kD+R9v9pbcvuKCAgAAAABJRU5ErkJggg==', ('circle-check', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAEmklEQVR4nK2Wz29UVRTHv+fc9+6b6a8JISFKoCXlD9DEjfxUUMEARRLTbo2JGA0aXbEt3bIiQY2/WOiyExGxaVTAGiisNHFT44bIIIQgidjSzsx77977dTEzZTq0UH/c5OUl9517Pvfcc895X0HHICEoQ2UEHgCyycHtRsKhQOwgsTkQawBABXdFcFUFlzz9Gbvv92kA4DgMhhFEwHa/0glpGdS+3rTXRDgK4tm4oApHeEf40LA1CphIgEiQ10NQg6nc43hx37XvOn0tAXEUKmMINz96vGtdf+FEZOUwBMiqAQR801akuYYA0XwEMLZLAQJ5yk/i+fwdGblRa/kEAAWA0ebE7On1a9f1J+eibj2c1oJPq8E3d2MEUGnbmDSgKoABgLQafFoLPu7Rw1lPdH729Pq1MoYwOtpgCNnYKcobkqw7umB7dEs653MRiTvzt5pBMk/6TOwWwpVo3j1fxo1seBhBUYaKIKSF6KTtM/8JAgAiEqdzPo96zda0YE6OjMCjDBUAqH3Vv7vQE13IasEBiP55FHAQSOsYm8PZokau5nfHBypTSkIgcgwCsuMWrgIAEkx6NUqKath2oQkIBPTEMRIi2dmBLRLrdPBs5Gr1EIoCNhZJU54S4cbI6p48JUUW/VAVJLhNqTISWVECYRl/gXxwvgkJtqBST/3bhaFrr9n9lRddFm7bWARNXwRClKjSy4gKsAOe6IyGBGwkmhRE22GLkKKavOaPFIeuvwcA9YmBZ0ysfd4ztKVA4AkKdiqBQe+WgkgwtoLM8VZW5y9JlyqJQILaglT9EXug8gEAVL/s3xpZOQOi6ML9ogYg3hEIGFQCJR8aBdiCRBHgPe/aRJ+2PdeeyFP/edKnKgoXF9XU591b7RDbpZMKKbmcQWVpUfsAQFDS5TPdeC3MuVx2wdl9lVfye/4zWzJxPu/fLB68/n4LEnfppEBKWcYgguX9odFCZo0u9i6IQHIPxrGsSbp08t4Xg+sA4OYdvFH/K3/BHqx8uBhJsRFJljHoMhACNAqAmJVsYtOPsZWn0oxBcN84EKHQo5rXw89ptba39+Xbf7S+tSAiK0OaoJBY0TQLP6kHLsG0GvKSUDWd9y4u6JOF7uI38xMDjwFA9ezG7YuQdGXIIssIhHKxWbAyHTyWLdhA+EK3mqwafgVwnsSrNpHu9NEQoK1ghYSkEwM/JN1mR1oNoaNfNazZOAIUBG4hwDlQ9eFdhIRPulXTBX8xGarsUhGQgWMgRDqOrzVEoGnOkM555/2jIc01BCFGMCYAleMwxZeuf58u+FO2ZCKS+bILARWRqK2PPSQa5rZkonTefxofqExxHEZISLkMHcYG63qi81G3bv0/fnzZfLhiu/hc+U4lHx5GUBFwZgaUkRu1aj076KrhclKKYgK+qRVWB2jaJ6UodrUwXTNuSHZV6jMzoAj4gDjh+Iai641PRFZe/zfixGX8+Na9/N3+DnGystw6u2mPsTgqxLNRouZhcsulwYtiik6Ox/t/O9fp6wFQy6BdQPLb/m0hmEOO3AliM0NTQBr8KSJXFbjkgz9j91+/DKwsIP8GUSeOydcc4iYAAAAASUVORK5CYII=', ('cloud-arrow-down', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADFElEQVR4nM2Wz4scVRDHP/V6Nv1qltnBPeTHJbB69m8QIigETEQSPKhHicGDBw+SqwfxpgdRwaMiEnKJuQT3DxASvCiSg4dFF130YNiI3f1mu195mH6zb8eeCLoBCx49U12vvlXfelX94H8mArj++UicFwPOXa8/NpCFrK+vnyrL8vHpdPrYEuCxgDhVfc17/7X3/r6qBu/9b6p6W1UvZrYOGPVrZabLtAjAZDLZbNv2uoicM7OjBiL0uk/qur4KdCt82pAy/RagUNVtEXnKzA74e50iEEVkLcb4npl96Jw7b2YTM7sTQtjO/FnuPMkIaFX1ioh8bGYz4MQAC5atAmhExC+iiPHLpmleAqrM7khBO8CZ2atmFlnNd6pLeu/NrO3XgXPugvf+3T5zl29KgDKdTjdCCD+KyKSPJM/Y+s0v9vovOKQ72UXAzOxBWZZP7O/v308UjvKMQghPisiYpUJmoNXW1tYtgJ2dnQqYLNkK4ERkHEKYAA+S71GfjanqO8AbWXR5Nl2iYXd3d5LpY7/ygDGzP7J9AOKA6L3/SESuAWOGR00KqHPORedczMBzEAEQkU0RudsHP4J5U14SkStm1g5QluQrM/sF2CiKoiuKogM2zOxnYHvA3gEnReSaqn4OOGdmb/YAy5nEnoZv67p+NsZ4DrgXQvAhBA/cizE+Xdf1M2b2Xb7nkEE7AC6r6lVR1QrQgahSD1TAy3Vd3/Ten22a5ncA7/1m0zQ/9ePoM+a05ycwB/5BVHVR6BVgAsyAS3Vd3+KwfzpVfQ64wbyxl9shl9aZ2V4W/bJIH9UacENVLzA/BDnIWm/zsG9VK977D0TkdaBl6Zhmkrr8wMxeARCRTzOQVYykaXNXxuPxmRjjNyJyhjlFaw/JbNlh0g2xkepTdF33vKuqak9EXgB+FZETHB0reXETSE5z0g3tKUSkiDG+PZvNbqYBGb33Z51zb5nZeeA0q2n8RzGzSkS+N7P3m6a5Drg82pSqL8vyNP/+XiBFUfxZVdXegO+F4tguHRxebhZ/hgz+67VqVbs8evkL1O48tbvrCWcAAAAASUVORK5CYII=', ('cloud-arrow-down', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAELUlEQVR4nM2WT2xUVRTGv+/c928GitANpYntFDcmSly4kB2K8V9ToAuoMca4EkM0ceHCuDAFF8SdLoyYuHRjWhOlbTARk+pWggsNEFa0xISFIrSlr/PeffccFzPjtNMS/xHj3b77vt8953zn3gP8n5YZaJMQM/DeiwO0KbhecZuE2BTcvYH0in8zsnttbmivzQ3tWg/8O5qbUmEGkrDJScg7+4ePg/KyKh5U1bqQSy7iD97bmWxs4awBhIH49kAL+st3xgmEPwV1Iln+YrC/Vkum4m3uIEpDKBVmgAghCQEH+Dv2SZxfO9Er3IaDhG0JMoCYBC8OPur2Df56PtkZHShuVx6g69mnQmjS7+LmzfA+YvdRzDCqgX0UfB8/e+18R4/owroC84j4BKpyrvFqfJ98XNwOJclki9QaCCNhBJwqmukOyQAACvg8zMSr217Epcs5Trb2AVhX0McRzCAKvILCFOQmZ1GANCbTiELAqQHOISuWQ1Ush6q4oz7ujw6XtdX3eAqK6a4+gbaDHgKX6kM7MuNi7NjnA4zcUEOTmIoKzwcFXYLPzBu1ZR520hpHsKrCcgJ9gGPXb3XM1SVOINQh++hYrxQbDG4GixwYSs2vrtZm07XaTCg1d67H4gZqgDOz+ppGfTYFh4nWnsgMAsD8Y43TdHxDg1Fboa6PJhggIHD/rtt9ywDSIoYB2qoMos5GEUKBlVpoHb5jDCGhxczwmWinezt4q2uA9ECQ1iVyEQVgsCJSKyIFGFxESevyB4QEq2AwoD8kesGfa5yen0cEA9icHTma1jld5FoBcD11aXnU7GshH1ZgIGG0CwBKq24JcSMEuyzCp2xD1wBOCLdTUP5WTSf54gsC2JsIZgbIeogZNEkJVfsxHVt8JngcpOEKnGZwmtFwJZR4Mju0+HQI9lOSEmbQzv9VMCtuBp9sd8eatZETAuCRyhuFm+4uem8aJdy7erZxJBtfuFqpjGJpJcfSSl6pjGbjC1ebZxtH4pQj3lu7tN00gnAoTYX6OpuzjcDNkK7bYhJiZdXk0ezwtdnOzc0JhObMyKEos8+hTCpvve3QAgJQQ8VirvFz5DDoq/YpNsPURSAdfJHj2LbxhRkA6EAsMA6V2d0OSwJqaLI52/gw3S6vFStaUbo23QyjGM1biZfgADp8SmMcKtO7ZgQIaUIpS71A+2poTxnkYlKTPUUeSoBxb1wEaAYVgcRx66P3BlUoCTFsvKlhAAglgSQTV63pOAGgPDe830X8UjLZjdzQ7oWtIkNHlAB5l4ddCLhEgAQol8K76aHFSZpBSGg+tWco3ZG+peCoVjZgtnUa/8oSQS4RLwVvH6RjC1NmELZPKmSrB2x+OGs2MZCZuuY/ofiEWeJX+dz1G0Drwuapbn/d26ED7clpnd6WMwNO/suxat2D95+v3wEb6hvq6Rg1hgAAAABJRU5ErkJggg==', ('plus', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAABQklEQVR4nN2WPVIDMQyFP5mdoPU5MsNwB87EUNBBScVAA00OxB1SwEEEWVYUccCEWVjlr+BVGlnaJ8tPawsxCHBU7HfAg/n7hwTjjlX1HMDMHoDX4t/ZzhoAVb3OOXvO2VX1ql4b9YGxEJETd++KfRquNIBFlfMWSUxBIhmwd060MQ5GVJ9RPYxDceuta/j9nD+Hug5yoBtIWCnN3JcjIyJW/EM53yBVlRNVvRSRaSGtq09AD5wB0+J7AZ6qtbpgcfcXM7ujqLNh2a5OVS9SSjerikdgWpH+QEoJVV2Y2S3QHEwM+2zds5ndExxsAHLOs7ZtvW1bzznPIrkReXfuritHsVfyHlJeWN6UtVopdfyfEv9/v6Ao0XrrRiN6H034Oo/J3ojcfZ5SagD6vp9Hcjd9nLiZPbKHx8nWCF3HbPGA/AAcfW4TaRsXsgAAAABJRU5ErkJggg==', ('plus', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAByElEQVR4nN2WsW4TQRRFz5v1eg3UEaWlyBLiH5CcbfkYROE/ABqUNKTJf1ii3UTiH1LghgoJdyBH9s7uXIrdtWWEZU9wUnCrkd67e+e9d2dmjQgIjGKcAJDf1AaK4T8K7JAkCcOAYpj5O3sDkD7VJ/JvKwRm+yvrHbSdaxKDavnLJtnz3juA1bxOB/BB1/SA6jhCLZzxgkVoPhr0MoYbJQT4juOMMoboIoVsx/roQvfGowmtZ9QcRpJdeSrAL7Rpl8lU0Otif0XO+lCvhQxEvtOmFYCfsuwmY2JpTf5ea7f5LfXzqO9DPUn6jHwpOW2GHUzOyYLQK5e6EUDwYWbYly62yUVp38yXzDKXnPN6VjYVFePE8ptqGaq32Unynp+B7Inb9pTakkvhfXMJpKkbWd9GXWwrN4jsxLH6UfkBfFQx7q3NEDgy/riUtlq3CvUkPVLrah++ppZedK2Lgp8Or1ScSsWp/HR4FcM92N5A5RcMupbIGHT2ZpfzYu2tAiynKqe26bxMllN1sX0V/X9XUKyQdqz3Iuo9CqJPO/h2/TBCOLvlmWs4d7o9vtAZtcCYh4uV5J2h73NdCowz6qjNPjSinuN/+YH8DUdV3Pkc2wTgAAAAAElFTkSuQmCC', ('magnifying-glass', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADdUlEQVR4nJ2VP4hcVRTGf+e92Tf3extNtQYLJWAR1CKgBCSCS4yluEFMIFbaBRYbsROxE2wF3VJIo7KIRkRlzYqNSqISWxFE0MaQYKP7ZnZn7rF497pv386aSQ48Zu4959zv/D/GXiqBKUAI4XHgvJktA0eBRWAE/A58E2N8bzwef9nXO4isD1JV1bGiKN4ws5V0B+Dps57OZeDVpmmu3gosK5XAVNKzwLtmdre7T4HSzHD3XYXd88TMBknupaZp1oABMDkIKIOcMbOPeo/8Cnzs7lfd/UZRFIeBR4EV4GEgJvDC3Vebpnnn/zyz4XD4gKS/JU0l7UiKdV2/trS0dOiASCxIWpW0JSlmnRDCyU6E9lMI4VJd1y5pLGkaQjjXYQ+SYv4GOeQhhOVk4I4kDyFcS/xiH4ikx5Ink7quPYTwemJV7E38nigkPnVdvyDJJW0nY1dmehVCWEuCUdJvQEhCB4F0aZDeuJLfCCGszwIqgGUAMzNgnbZXjLac5yEzs4utOmZmJ4AhbUH8Z2xhZvcDnqrtypyeZMr99WOnBY6EEI5kI7oeLWbrY4w3O8rzAjGdTv/q3A1jjOoLFuyGitQnt01lWd7VOW6b2XgW0B+kFMUYH0n384avSLrHU45w9xvj8fh64ntX8NskQFEUz6W7PNfmIXf351OOHPgJ2KKtul2gGOPF9H9qZg9KukBbMQu3AKiASV3XTwNP0o4tA95P/H2GmqSvc9NJ+ieE8ETH4zwZit6ZqqoekvSnpEnqw1+Amv1Tvg2Tmb3Mbt3LzD6r6/pF2qE5SbzYPUtaKYriK+AeICZvXklhG9Cr3O70vmBma2nsF2Zm7v4d8IG7/xBjvFmW5WEzO+7uZ4Gn0ht5LZTu/vloNDqbwIpk2J44DoCJpFXgrSS0Ayx09o+TqjOvkqSXKa+WzaZpnumD5Sk7Acqmad5291Pu/r2ZLQDdpWfds5kNgJ/d/by7f5FAGjM7LemTlKuYMfqVkZdWIekMcA44AdxLO2y3gevufg1YH41GHwINsCjpkpmdTmCa4dk+6l8OQwj3VVV1bDgcHk2Wdim3gSRdTqtiK/1uzpDfQ7lIZm/K1pjuKsnG1ZI2u2AhhA3g0Dzd3++Jg4ZuTnwt6VMzO+XuIyC4+8YcOLdFXc82kmdTSfNugzsCW5S0IWkk6c1/Aak6WhqawYfmAAAAAElFTkSuQmCC', ('magnifying-glass', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAFI0lEQVR4nKWV34vd1RXF197nfH/dm0wETYeQOncMSlELAW1AqJiObSGFZCaIGWopaF+MIP4FLcz4UigtLS2o5EnJS9sJxZmbmNBac4dCLQalLehDC2qmWgYziTYmc+/319mrD/dmciczYwKu57O/n+9ae+9zBEPiHJxMIwBA+drYN53TJ4JhP4hxEk0AuSg/EpG/QuS30YEPX7+xbivJjZB8fvxrPsNPaZjykbpQGuoAAiAAcQ7iI0EIAMA/F5X8uHnow3M3g8kwZHWh9ViSycsu1pH8ioXYw2mqfYQREAEcgJwoKtZJU32oGaqePZdNLb3U6cBPTKDeFLTmpN06HGX6qlVACKyTberrnn1ghnkYzhnsolfZYZAHRTAVZXp/0TUTAPF21fxyeDabXHpxK2dCQnDmzj2Vun8KkdFg4sWJccalq7+SiZWrNxbx7QejauXTp0XwcxpSkEEjcWWpDzcOvv/mZjAvAvba+st0RJvl1VC6SH2Z8/uNqfNzAMAOPFbAtYqdEHzjnToGXui2x9+NYrzGgEQVogwvsIN9WIRtyG71dOuh6sxdIT/Zqrm4h932+MygbzF5fVjWOQKE7yIGgN5C6yme3cO83Sp5dg+rU+NTAEDCDdeoN3nSR1DvRcsrYemTS/wZ5+BwBJXIkJPhvAHK11F2OvDZ1NIr5dVwLko1AkEDfwgAOLG+RkHsDyXhMhUDTtz1o6UcOyFbQYb1rQFXHI9rLLDCBMQ+nr47kWkEDq2PQjBWBxAGCPQtArK4eDPEQCuD/RJ5x3IiECBktFfbKABg5jrIA2gCMBjFiV0SgLz/5m4AAO/1z5nIZ6wJ6X82UbPsxqNKIgcgUEEw7LhFL33NDj5iYbtfaz1LJiw2gET4sXMQKCCKBwD0R/hWtAglIYGyV1OFCiAiFz+tyguDH1lLRgm86WOB5YRQHiehWAGHG/lFEgGV+gPWhIuVRv5j9+Ryl3NwwwOlTnncaqCqLETb9N78ZOsZmUbA3H3RFwE4h1gmUOcLYwejTB4te1bDQ1T4u81SERJSnGp1kqbbX+VWqZfKSn4vPnj+LyQUi32HeA/EbD8urIAyjfD5/Nh9WaodALeLiFpl70dW7sWh5R6kv29rIAAo2mMPuNSds4qEwIlKVyDP+QMfvLyVo+rM+JQIjqnKaFlYlTRdVHTtcHrw/AKPIZKjqNY7GlyAvfnWM+lt7qVy1QIJTRoqdW5/CwG/V7W3LcglVdkBYC8UR6JIvhMqoKqtVhW4SJzVPBOF4ohMLnc5A5Xnr995AgCdGfiJ51H32mPPRqn7jRNo3rMqTTRCLEBBlDXpnYgmAgQi71mdJurhBaiJorA6uc35atXeWPlPMbn76HrYhhe2Oz/+SJziFy7WfSAQCoMNra8K4GIFPFB3+S8LNkvIk8kOd6C4HHrJiGZVdyNs3WRcg83MQH/yUOswoNMk99Gwi0AqZCkqF1Tk787hBC5Xf5Dpj3v842izsmwhaui3i8+tl4xoVnbtjYtVMbl7crlLQjfsCgkVuZ7tv0/fndyj/ErB0CBYpFV5QSaXu2vnB43n3Fezars/2YeFXjLisnLVzl78qDi0++hyd8v3BnNQANjsWSahg9hNBLwWz3+P7WrccWdyMm7qo2uwK/Z63Gw8dtPtJyGYHVq+WXCzJ2QN1t7V2OmTU9E2nSj+Z3myXdNyNfzp1u60W9Q1GNu7GpVP5qNMv1uumsVeNvboS8MGPebx0WZ1R/aqS+WRsmu//j8iyrPqjOM0XAAAAABJRU5ErkJggg==', ('gamepad', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAACgklEQVR4nO2VP2gVQRDGf9++S3JrMJDGKFqola0gBGyCtdgkKrbWgoWKllFLFVtrsTCFpBBsFEkVUAuxtRD8g6JCCmPM7Uvydixu15wvCb4X0MqB5W7uZr+Z+XZmB/7LNkWbfHNpGRD7xHMJM/5pb6tP4J6x1HgawNDQ0H5JU8BRSWNm1pNzSR0z+wLMm9lsu91+28A3NRS899PABUk7AcysrxSkGsrMFiXdXl5evt7MqAWoLMsZ59xUAl9jnevfgvmDrFEzU0oixvgghHAmO8J7f0vSRTNbAQb6AN4qI4AVSYNmdrOqqsvy3h8BnqdIctUYIDN7BeyRtKvBwGZiycEd4BM1/aNAp/av8QI4nxx0ElCHms73IYTD3vsTkh6aWaZxA12SCjO7F0I4B1CW5RvgPjX1g2Z23pnZsbTBpWcLqGKMb5P+Nca42PjfLRHomNmPBoX5PffjMXnv1xJ4R1IrxvioKIqzS0tLq8A3YHB0dLQMIRwCngI7umnMZxNjnDazj5KuStqXgnDAWrFZiGbWSzFkkCcxxrvApHPuWtqfbX6xoLIsP0ja2xVliDG+aLfbE977cTN7LGmkGQt1sSwMDw8fWFhY+A7gvX8NHGS9bbLHD07SHOs9A3UxlM65/Ukfc86NsPHuMkmtqqqGk+6BEigaAecCmsvl/ayRaq/lnW1eAjOSjkuasJq3jBEBJI3nhr0p6dJ2G1ZSPpemk9XUsDeqqrqSuSRdQSe3cQXlkdAcL0X3FeSyYQjhNHAVWJRUSGql7IoUzFZrABgCBiS1JBXAIjAdQjiV8ZtjAsDSmJikHhO7+xwTnyXNm9lsCOFdE7fb/q8Pvqb8k1H+X3qWn/gDIDE3AhFiAAAAAElFTkSuQmCC', ('gamepad', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADTklEQVR4nO2VT4hVVRzHP7/fue/e+5xSy8yEcB6uWhYIghtxq06QU9C2RRAILixqlym0yWrbOigYBjGNsiBiVoJtwnWrN0Ja0UBKM/Pm3nt+3xbvjVZazoC18gsXzuGe8/ue37/vDx7iQUGncC0cLDRPkrBNffMkLRwsdAr/d5J50gN78N9sGYCEuSEBq19ND5L5LKEDBrsiNkbuThb87GaX21Gc77+wOJQwDAxk6xsE3dfTp3A7WdTpUbIgGP/YEAwcSEYe5VuR+bB3eHhm/bppnsROrF0ezPW2p9n2ZiZCHWaGFGA2ecoG4qUOTGbU5fZEezOf6y0PX74dutXP97xfP9F7fW2pa8B6ZpgEVW0oQ9uK+1EZ0JtycMjLQZfVVDuKslnqzlYzi29ac2HvPsr4DlAEbmASSgnLmauYdluyJ9VNfPsHX8ZJ1keSrht20pI9RiibY8qx3yPlE73KPQIMTJCrvpmka/XM8Lnk/mrZd8OQ7pEuia6cckPxSXVkeLw+uvgu0vFeZRahKEpPgZ1w4FA0AcIRlMkSsKpgCKDQL6zFLQMvCribTAHkCFu+Q+6TtXk0EuJQgdnunAEjen1P7Up8Wap4ZaWLcWa8uIrHHiOeieDb5GzJmngvqPpeYlD17bXRF4MbRvwIeqdrAMNzloHtLu4V8N9T3LfKJKKszZvV+Ab0Mfixakc6zcihEU0rzO4ohCPdSAkhvF0JeoUdecS1uKXgooHa6J4l4prgijtTOTAEvcK8bbRU5nq2mrn2aTUznG2Wuh9oo1vrlDEYF5XJTNcdWPDSDSMwaLIyRm3OACDELirfKohuXHnrHglIy8VoCkDzT/fNqUNWsN4MRnhpZrBgyxf27iuruCLBZso7AtV9s7WRvndjLtCRqvKDo5HkhgnkTphBk2P/uGEvTp+tdxZvbLZhJagqg9KgE2ur0uSuMLXV40XZ/Nq9Vz2/+NZYgl6C9tJgrrctvbgZCRpLpMJECBwzR5K7Fb1tiea3fK5cmUjQbVEF2kuDtz1xMtVpKyHIsClRTYDfFtUPysPDM9LYuk1MGQIztPrZ9CDVHEN2QPAUGxwTONngJ0+63LR2fsvR4eKfx8RfY/4fDr67D/wfo/whNoM/ANETC47XGoUZAAAAAElFTkSuQmCC', ('trash-can', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAACM0lEQVR4nO2Wv2oVQRTGf9/sXtjd2hcQ0qkE1CoB30ERYmEpCIZ09r6AjaJvYOdjSDoVglXSxM7CEPCS7C5kd47FnbnM3bu5iYllPhgWvjnnO98Zdv6IGQQYIyiK4pGkz8CtEKcwZWEcmdnTtm2/jOVH7ZhoVVWte+/XQ7LMzEnywGvn3D0z84AbiHhJznv/A3ib5Bgg59xeXdd7gARQVdV9M9uVVAztmBlAn3SyFAJk0vK0mbWSNuu6/u4AvPdrkgozYzgCstDN2MiioeGQVHjv1+L6CajKsvwIbCbreh1Eh7tN07wCmmvqXR7RuQMoiuI5cDs4umpXMfewbdtPgfNpIV9V1VfgwRULDPGtruuHUTtfsGJ2DHTM/rIMiPNdEnYRF3OPU+3hvojiGZCb2S9gP3AufH8ChwNuP8TmA41zC0V4SUjamUwmG8HlzHLXPZb0JIntm6bZkLQT9pIfEzyvEACSTqfTaROSXeDqruvqJN8DjaTTVVr5qklm7Wcj3GXi/qlQPDiH3GXiFrBy6f4nbgrdFJrjot97frFFmNl5+2il6WGhhb0g6QSYLiTk+Z8Rnamkk+RGXtIaFnIkd1Hf98/KsrwT4nog896/cG5uvgfysiy3+76/G/j4olroMBaK99KRJCV3/sskNgNwzr0ZcsAHSfM3RtD4nWovVDWzd2Z2BkyCK09yciddjHHxmTUxszMzez9cqhjo2rbdBbaAg6T9sUN1jIvLfgBsBS0XTf0FZEX585SZELoAAAAASUVORK5CYII=', ('trash-can', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADP0lEQVR4nO2WTYtdRRCGn6ruc87NZAiICq6GEbJTCairBPwB8Qs/SFy4FFxIdu4n7t0o/gHRXQhIiP4BmZ0Ggqtk4QzZJCRhICEz9557TtfrYs6dzL3ejEFdpjbdVFe9b1V3VXcbgISZIZbI3k/rbzWrdqlM9UIUzAwbfOQJpdrulzEf1+9u/brMf4Zts0l7ef1UfYJT0xYhLEzushD6sjmeXmt3I8zwBZBojru3u+UPw76e+WCobrDdh1xf/Wj7uoQZQHtl7fXUpM00shEBGKD9Mcai64dcloesKnvyY3bggwCHMtFk0pYzq+/dupYBkvvJ9Fwa9fcKKc3juEMz8rR8YwEzCNBk3qAUyC+mUXVXJ4FrWcLu/DD++XlG36fKznTdvvsTYJ9WlCto73abTUyvSv8Z7+llv4I2cC7C9Jf1T+tj/nK7F7Pd/jeiZsVtOo6t+uz2j1wE+4qYlaqbEZOr6781L1Vv8KiAs3+ow8E+hjkc4iCzArJhvppo73S/j97ZfnOGnRfS2+FB37d7KpJSSpaTG9MuejNDElW2DND1OtDVlecSohT1ZlaaomSwcxh7ri+AhFkGUq48K7jd93EjV54xPNeeS2G7BFu5HnSV576PGxHczpXnwxhHEQ2pKfKKIY8LdVVOg4oBORuYPgB9mLMNLaNSV+U0HhfyioEplkEuJxrOQrJdTjAuvfZvhSJkvifzPYoww6NXcIKxZLtP7LUjiQBDibZNB3eCAYqEIs2KwQxo22QoPQEGgHzUIjIx9fk4Y0ncUxeyI/L5h4z+T3lG9IzoKYlcTunm+sMUyRTzPVO6hOtIrPnFwx8UA4U9srM7Dw+b9H086Pt4MOd2duehwh7N3egLn53FhnU0fE56MPhkfGXtFa88R6cSTsp1/gwgHCSKV57HV9a+cLNXoweEob89LgPRpSEW6T4ZA6MfB83IP8eN6TgAUj8R9bG0ATCd7OuiE6PV/B1Fg51BxhS693hvFlhL0Telja6prRKonSjacZTDNu0kSjtZ0O1FaScKgZrGqtJGF56+HZLggMjOUbSBr7x/a7NvdT5MN82QGW4L74pBWqoz3AwFutm3Or/y9p+b2sDtHAXgL8QAqJ1Wj++ZAAAAAElFTkSuQmCC', ('file-export', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAACpUlEQVR4nL2WTWsUQRCG37dmk+leEkRR8B7/QMB/IbmIggc9CB4MfiEIEvGQSwgKoqgYD3qReNVL/oAnD3oRvXoMBC8RCTu9HzOvh+3Jbjb7MYuShmJnuqvr6aqt6hoAMBzBIADU6/VFAEuS5gFomKJzbq3RaBxvNpvbADpxeqjuUJBz7hLJTZLJOMUkSU622+1rAM6GEC4CSAAUVWEG4CmARFJbUmdA9udIysx2zeyCc+4FgDzuZyUQydPxVDMAaqNEEiUlAHKSN51zG9PALEImKkoqdQggM7PrzrlXETbRRnXXzQoAs3GPlwQzW/bevwNQj3ZG2qpVYAgAQwinWq3W63q9/snM2gBAUnmez0WvinFG6L2flDVF9OKzpOdm9mfgEJL0Pcuy7T6POAiuAuop83BkSCLP88shhPfoRqisMeuHTXMrFJLyAWlJykm2oo4ApGmankEvElODDN0iPSR9GZl7798kSfLDe38jwmpVQUI3HOOE6NXbLoAUwEvv/Z24XqsCIsnaCEnjb7OEhhBuS3oc3595728B6IxLBgGgpD2SG5J+xVAd0DezQtIxAA69P7+QtExyHoBJujcOlJNMiqLYCiEsjXPZObeVJMk5qWcqPiuKTfQIwG9JT8xsR1JCcl9fEkkWkhYAnFCP1AZwheRc9Gi1Uh0Nq5/+taIozmdZ9rGcS9N01cxWAMxKehBCWK90BUnKR6zl6Kb3LLpZJ+/9Gsn7kiDpYQhhHUCtCqhM3VFrZYJ04qkWSErSSgjhUdzbKdvE/xpJCOEqgMUIsfIAZZv4F1h/LyKAvUaj8Q0Dd11N0k7ssm1U7E0HKN3M+xlfC/T60oHbuwbgLoBNkjPTQiLobZZlXwc8OBShyp9bQ0YO4EuWZR/Qi8TYvUfyAfkXu3hpG4s4yOgAAAAASUVORK5CYII=', ('file-export', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADwUlEQVR4nL2WTWhdRRTHf2dm7keSF6yxgbZgX6Tiwl3BTVc14EZsLIqNLnThRix+gCKIIiRFSulCVCrqQhGkbiqoJE+3MWt1IYgrpQlYCA0lrX3m3Xn3zhwX76XNx8t70UUPDBdm5s7v/OecOTPoDIY7YALQ/K5+dKRmp9otHYWoG+gIOKCKkOf2bNEMd+dX91/hhV8qABF0ryDn5+vP2NRcJBObJoDYHa44gKI4L0n6dHn42kOpcEovYVWJe4U5kPct2OJ6VUpX4SaIbvSlzqjCWnIweco36hfkxPIr/wXmEA74tqoRSbYPKqhIF26jUKrlRgjpiH3ZNyacnFg6vVeY2bJYX5e0M0dEfDO20lHzYtGY+FimCSKobt+N7aAd29XDVAFvoyApuZgsYYhCycbd6fb39315Ze7gMDNIP5jrBxAgKuqciFc3nln3Kf+Ui20fS1LQa0FNtLVDbiTIGWJfRQPECKBiQAJftEP5hG9ySI2pa2XqVFJPamZsPRT7u8pFFel1Nvsq6pJM6ZUsl2Mk5tiWwQjUBNdKngW++nEWO3mGClBVjMhtlQNBACLgC4143Z5ZIQNLpA2w+juqP9yfFWVxr8hff2yG7bn8iGAE7ObGrdbJyOmvCT6Un6X3pL+15g6/JELUhY6YgYoUFCXQ+5gEVBVBdOG4g0Xa66yZxGT5iPuomJ9wMrn0oS7gBoKcQeywcT0TN+IYNWhReplcrDqdy6/6uXorzc3r2Yj5oNWYiDK5dEF8Y6Knq6qosYgqTaJ+oqJXwVj0tjRjIMmJxbreleYmrzwxxogRiYqetk5GnRPji/jG7iAI2YixRTM0hqaWp/qp9vP1RvpA/hg3Qid6AmGlpKxQ51CXiOmryFpE4XqMvCcSV0SNZWuwJBkitlt6xOVmrCxQiKBSCvqcWKklqRhf6OyuMRJBYgBr2ZfUzLs9EzQCNYOul0/aRy5/u9Hdmq/PZrnJScS0boa3h6eWz/VPBoEqoNXNGHaZETLFipFUF3Csou3h+tl0zL2JV3xT3xmeWj6nC8cHZ123svecpyAIFkVlkgrAz3GEiPq/41v5yaXzuoCTycXK6C4H5P/YpVPYtFh/vr0WjuYnl87rDGbDAScgqnu8k3Yq6ny6/44/iMj0ahNWf9UZzOaK7lBWskwOFD7uvMoHmBWBqCKYPwEeniXqLALI5oLaAaGvBZWL+T6XEAfdk1ul4AR/LXyeP375Z53ZUq13hOPWcyuv2amw7bnV07pLmVQCUX9KHl3+ZsM96RfvO/WA/Bc4ubiracsxnwAAAABJRU5ErkJggg==', ('power-off', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADwUlEQVR4nJWVTW8cRRCGn6pZz3a1fQAh4liE3ECcEFJkiAS/IJYJjiIiOOILASVc8hcQEuGAhM/cAKHAAQj8AxDIOcEllyTCEVIcBFy8u2N7t4vD9NiTYf3BK43Umq5+662ProbjQQHM7GwIYTOEsGlmL7X3jkXQgQBF/rRj95aInBCRE8BqZ09b56RL2pvixIHJAcLKvN+s20gHcD2iptkAKMzsgxjjtzHGMx07z3ZtEgWIMZ6JMX5jZu/nqNqcexFJcyCEcENEVgBSSqeBF9rKpsCz7aeq+ryIvBpCeK6qqtdbkXo7v5MQwpqqrrj7MP+/31U2Bc3efQB3H6rqhRDCJ9Ql0MZBAUzKsjyvqm+7+zYQU0rrRVGscryu0qIoVlNKt4Do7tuqerksy+XsrNAcWl9Vr7t7ok7nRq/XWxoMBg9b4R+EBDAYDDaLolgCNoCeuydV/QjoA0kBN7MlVX0GSCJSiMjlra2tP7PTw5y0nc0MBoOHIvKuiBRAUtVnzewcrRpdoi5qz91/Gg6HP+SUjo/hpMEuUAyHw5sppZ+zSM/cKGDAoruLiAB8xn4L/18IICLyuYjg7gIsAkHLsjwFnARwd4BbWcm0lPkB6/Y/B9YzF8DJfr9/SouieAwI+eeOu28eoniGOp3jvJ4qJKW0SZ1KAFPVx7sj6CClDe6JSA/A3e8eYvcf9FJK/6jqEJgFShGZp27RNiaAjEajD82sAHw0Gl2nrkl7LgqAqs6zH/EwpfQ3QDCzO2bmMUY3s3fygWnRHikcEDO7mrnczO4AQYEKWBcRzwV8k/2idtEI6DG9Kx1wd3/D3RERB9aBqrlHX+SDYxF5OcZ4LqekG5Wz3wxdITPAxMyWVfVstpHMvaeyDCHcNrOJmY3N7Pe5ubknWwRHYQZgdnZ23sw2MsckhHCb+t0Spb60OymlayKiWcnp8Xj8fYxxgbpNNUfXvLrNMO7l9W6McWEymdwEns6Z0ZTSNWCH1mAuAEIIa7mIo1zIu2Z2/qhwzOw1M7uXz4xijB5CWGtzNwVtHj4PIXypqhfdfYf95/pH4AbwS0rpAYCILIjIi8BF4JVstyMiZUrpq6qqLmXeBHi7c/achhA+VtUruQt3gZk8u8ipgPrO0bVJKa1VVfUe+83i8OijtrdRVdVVd18BfhWRthNylCXUs1FEEJEZ4Dd3v1BV1ZWuk3YUbTRpnAA9M1vO6VmkHr5z2W4LeEB9T74ejUbf5ciKJl1d0oNQ8Oh46ff7/adU9QmAlNJf29vbfwDbh5zZw7/wbGKZQu8ouAAAAABJRU5ErkJggg==', ('power-off', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAFV0lEQVR4nI2WTWycVxWGn3Pv/X7GP2lD5SYVkcdBKUKNVCGRhEqwiFeIOK5bGk8EuzaLUhWE2IJU2xIrigQSqVA27KBihqpy4rhLdwMisllBIhVViT2loq5VG1Fn/P3de1iMx7UTD+Vd3dE597znnvN+54zwf0AVI0K4P19/JklkXgGteDa+uHqrZ/u8GO6hoCA0MQDcRmWOwLsYIESWl2zNPg5QflpdAW71bDqD4TQCQIMgoH2JFERAaeD7JBZTqe6d90HmDr5qL9aDRKoIAtrEFoNjP3M1c9p3qrn4YvuvbDxl4A6o7HrRPQM9W7Ew+jU7aF8LO/r3t7dXX6NBUEVEumRuj6SFQaFcHGvFR+zzGCi3ZRT4Klu1A2U4gK07ChBUfhvF5mnjeHZKx75Cc7VBC1QJImi3Fy2MNPD5wtjV6BH7fLZZdagUET4A4OiO9CU6+pQACPIBlZJtVp34EfudPB37tTTwtLr9NtrESgOfLYxNJcPm+8VWladDdqDqhOU4tld0BnO7LwvcBnQGUwS5UnXCSjpoB4qtKk+GzSvl4slJaeC1iTVME3TxVKJBXw+FBhuLK/PQ3lE3Id+6+zHA6ZE7feXbsw1P3VvPOmaiKkPbxuJCqSFU4Rf/WDyVME0wImgeyon0iH2yyEKwVmzw+sqRC+9v6BLuQTUdBpkjrFwjGn7h7se+CK9aa2yRhRAP2y+P+vLCZz1SLhPQJDUu74Q/p5Nri9rEyjjV55H0cOZlSm1i06n2Qt4Jf0lS41AU4TKAaTdP1EDOhjyIRIJx/E5BGKG/APphBFEQY8LvJRZCHkSQs7pUT83jtfgEcDwE8JlSerMioJw/tGTa59zFBiqgeFkOmRICKBzP/uNPGKP6qAgpAmUVChFdB2D20JwjlAqlAqKHrLe75FGq62UZyt10akGiow4HvdwFSBPT9+NU0XsMGQcgHX+3n1+WgRj2gkYWnC/LLWNcBxh0zsRlqceANrPA3K7zebyCMDj482KjY42gbmjwdQXh/L65uDtUA3IsjUwUvILSiag2Xbpp/1mMsG6EL5lUCPf9WYWV3lQG6M0rxu9sAz89kP5+yXQFJFbknEkEMiUo66vr5kMjL65lii6bxKiWiirfE1A2Hm62KqJLOF3CqR6iyu4dRfiulopJjKrq8skX17LdSsqbCFJkoYpr5hvZjfoFaeB16eAaEUFlnErGqfZeuYuVa0TSwGfXT04mA+aZPAsVgiDyJoBRRZLOwDvFtn8vqhnjvXrr5De6eGpExqn02iHqevCl14jOvEz56fzJYzbSN3wVfFwzptj27yWdgXdUEekN1fLm6EU34G4U2z6PazbxVVjO7oepoRfa/9IZDOcxrQ10elfCrdPI9AjCuwSZI2y/NfpEOmiuW2fOFDs+j4dskneqyXSivaBNrEB32UkDn83XryaPuVfzTZ8lgyb1pd5T1R9H316d/18vKm/WnxNrfmkjGcvvhyz5gk3zT6o30qm1H/RiS6/JtDBMo8XN+h/iR92lfKsqImdiE0FR6J9EaSF6y+d8RApa8oSzck4Ml1wk3wxl94NPjrq4+Lf/YzyxepkWwnR38e0pp6ei2VnkJ+fqv4pr9odUSp6HMklMRCRophQ+FACxM7EkAuWuT9z1KbJwNb61+iNmuyXuieaARHtkImh2vf6ci2XOJuZpFEKuhKCf3VAwRjCJgIDPw9+qUmfSybW398fZU+whJRdtdle7zuCqr9cnFbkkcFaV40EZAjDCNsJHIiyDvuXaazdkd1Uc9ner7yroNXHv9+KphKj4YrljHwOIav4TyvhDufB+3u/OfvwXaoSuk2GtMu8AAAAASUVORK5CYII=', ('file-import', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAC+0lEQVR4nKWWvYskRRjGf091z3TVfiVmtxze3bKBcKGoGJgKgpkGBicnqIHgX6CBRhoLpn6GHhgcaqLJJYoYiImJaCCaeMHN7nLd7s30Y7DVO709M/txPlB0U/XW+3urut63WixXANr19fXrbdt+CDwFjAAN7Nps+1td17tra2uv2/65rusfgRKY9h0OJcCbm5uPtG17W9IzKyDDOdjekfRljPHRDClOAxWAp9Ppi5Ku2H5wBuRYtveAS5K+q6rqGjDrYMtAnS4BPi8kg0Z5zk4I4duqqnYyrFwJkjS7CKQ3ZwYcAFdDCN/EGC8D05Ug2xeCAMH2hqRS0oYkJO1K+iXG+HR5QWerJKCV9JXt+23bdqdxJimFEK7/X1Dg6IhfTim9UNf1LeDOMsOHBbW5lRytZgR8kVL6PY97YO+HBQVJwTacPDDXVk64IMAAtn+y/cmwn/lKF9pFQF1O1WVZPlfX9Su2b/bGnANf2rqXckmDozLStRlwCITDw8MnAZqm+dT2y9lHB1uq7tT0HTb5Sc6JmJ+lpLGkqiiK2zHGl4CyaZrPe7D+Np6QxuPxYyGEJ7qtsa2iKGz7KnCFxTJkoLB9fzQavbW/v38PmMUYb0j6KAM1mINSSo2k6kSnRNu279Z1/c6qrRhoDBzGGD8IIbxpe8ogdUrge9uP9yI/rrjARn6fDRy3W1tbcW9v7wB4kMclaaeLdRiJAFJK212H7SIXx9ckvWp7Zvv4XpHUAsn2D1VV3ZhMJhPAKaWPJd203ZWfEyoB6rr+aziQUgLYzs7nkUnY/hV4YzKZ3Mu2HaS/Gwug4YfrX8HdiTzeb9v/2n62aZo/B5CF79JXd/6XZXM33rUuoML2LrCRUvrsPBBOG5Q0zAfloMYhhK9jjHeB7fxNzqyZp118BYvJ121xJWmb+V/QmTotkr+Zr2IhDua17TS12cf+MsMZoKIobtn+Q1L3w9GXzgEh28j2+8uMDejg4OBuCOF523c4SsqVBXOFjxb4x/bbTdO89x8KlEZSzGEYPwAAAABJRU5ErkJggg==', ('file-import', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAEMElEQVR4nKWWzWtdVRTF1zrn3HvzaQYlDhLbvDZkYNuhXziwDQiCNGLBZiBEIqgDwb9AIc1I/wEdWtRZEyw0iQ6sPO1ARQVF2ghqbYpaQSttXsLLu/eec5aDl1iT917a6IY7Omvf317n7H3uJdqEZmA4i5gv3HfUZsmbMegRBSQAuE0HxCylKQr9lJ1YGSsWKy+Vdf9t7+SvX1arcOPj8Fta0wIRiNOQPhraR7oFm/Kx6FshO4JNsEazwfRcfb4yMj4Or7OwHUH4BJaEyiI5lQzYSqMWSnJXyL8d1myfGUp68fHG/IFDnETYgrWCcKyZFDCEIN0tBAAoJFiPcoajrs9euPX+/lFOImgGrg1oszrDgD1Amo4YYBXyPK4b4mBfj/2wfm50P2fhO4Io7Q0yA0OqDwPOZf2mz6SE3efGkq7wXX3xwKNuLy/rCIkgZxGLRS5hNdTz9RBBY7AWQ5Khm8Ec/V8gAqYsFW2K/Y2Fg8+kJ67OA7jYTvufQBIigEjCxQhaIrFGc/li5ectyc6MPYMkIOuiQUJTrEcAYIzNtTTlofZZ3JujKCjNyKIRv2aDl6zjdJQQAmQI5oVip9yOXdfGiZwFfamN1CZPphMrzwevaZsQ1kJREAHT6TGagVH1mFMVTlU4YMWpemzTqTxAL8EDCFEojIPJy+JhAMgmVt7xG+E5l9BswToV2nFW8oWR0+lwMoObAbCbMgFwBIJQrIdnP/vq2tz4LHz9fGUq6+a7oZRiANrdJmwsjtzvEj4UPIQIgmLab1XUwsG031TyNQlsDq8BECNlU1rEWK83ylfv8ddvcRIhP1+ZshnfDl5GArnDhIPwje21mQ1qLnkBAxaohVkevzp9V+d36XDKo8vvNc6PPJgN2FfyWvAgtzWaI/l5WAsPhAABoKSQWW8BQNXDffAN+8fNtbCVcO8gcP0HF4dGbBdq96zj1HI5N7ccBLAwHJUXQLZuHQDowthwfWMDPQDQlVr02lD8VbyY9psX8rUYQNotsaJi0sVuX+CLtNQUnr62SkKNpcqZrMdM5+sxkq3d7ACAj//4286FfGEESM2wtYLbbIYYAdNr4Bvx+1Dal3nyyi0AaCxVzmT9djqvhUDe/thtAwkgZm4f3OUjh92Ry8u+AIBSMUb5PMJBgDGA31AecvtEz8krvwBAsVQ5k/Tb6Xw1eO5yATgCwuzt/ld1MDb/FwAARoIhYURIAoyFNWk5prODN8venreSfjt1J8g/W9cuRG4bPgKUIIqpj/wg9PTeyDIO56sh3gmyK4hRFjsmnQS9F6xh5hyH8w21PfjtFTerbCP6dMvBdVhSrTCECOXlnSECom2WW2sVHkeQwATFfFkLV7v6bdIGxvZFbg9naGy3oaA3WsQkhNMgn/r9Ru7DRCx10TiUaPmY7epEJCKs/szXwmtdE9de/xueUwqllbJVDAAAAABJRU5ErkJggg==', ('floppy-disk', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAACk0lEQVR4nK2Wu2/UQBDGf5/v5TFKRQUkikRDCSVEUECJREOHICI9DTT8C5SARAM1TRo6SkgDFDTQR0KKwqOiCVL2HjkPhdeJc/h8d8BII3t3Z+ebb3b2AUfS4t9lqg/FbwLkaZquAJeAXmVsljgwcvePg8HgSwQb1wGVILckPZe0tACDIzT3ADwMITwD2sDBH4zSNF2RtB2ZjGJ/ewGcIdCVhLs/CCE8mQQrnV2W1HP3EdCJfdtA3uBcFGlLgdWClOeSHpsZdWCkaXo3y7LczIZmNjCzmxQpTWYwaQE9M3tkZm5mIzM7yLLMzex+xebQkccIO8BOCOFVZNPEqJw3yPP8RWy3gcTdx5HZPYrCaNVFnMcA5q06uXuv2o5gOfC01+udBcbTUuNR55EyG8fAgVxSS9JFqK+sEmSeqkuAsaR+QxDt0rAqY+BMt9s9R1Ets3QYga5U5k8yo45RDiwlSbJlZm8qE+vSKAB3PyHpRoVhrUwCCUDSKUl36ia4F5iSDr9lHw0FNG0d3N0n05AD3QnAIcU+mVml04AmjyAH2u7+U9LbCHRN0knqq25uoKqU+2orSZLb+/v7PwDM7DTwErhasZkqs46YMtpfwHoE6QCdEMJ3YD2OlefeXwPl0cmnEMI3ivUYRW3Fvs/RpvG4mgVUlnBWaVd1cuyvgRKKo+RCmqZrHL/MDtI0XZN0ngXWaFaO28BmlmXXKS7HXvzfpLmgDiuyNBo2gCWAS1p299dmtgPg7qtx0/oUNiXIoAr0zt0HHL/K6yZCcZsS7Wiw7bh7H3hfRpv0+/1dd98A9iR1JLVrtBOVqJ0mW2DP3Tf6/f4ukBx7bpnZsruvsdhzq47NQNKHEMLX0nfV4H88ICfl0Odv9aj8V4i+UdsAAAAASUVORK5CYII=', ('floppy-disk', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADv0lEQVR4nK2Wv28cRRTHP292dvfsi9NEKSDYhwgSJRQpwILC6YIwQUKyiCAtFFQ0iM7hLyBINKZGgpwEJDhINMRNoEAR0FCgIBQbhxSIJo7vdmd236PYs2Pfnc8W8JWm2J0f3/nO9703AwN0uyT8R9iENTzA8jJuaYm69+np2exE/Rw1eaiQw5hrIPMYzmKM9oO8tPG7dUlkiXp4rJjhRNDetc6FbMqtJJnM/Bs1GqwfyvrdqcWNj2wNLwtU+4gA7JvTs7Gubqepy8tSI4hkXnzTewiBGpVacE6ydMpR3q/faZ1fvzxM5gFCVT2fHUvy4r7GNJVUFWKttwE9kMAQJxhGK89cpwhm1lPNjycfFNc6yMJ+Mg9ALRlgzgGOoMEu5D+uX+USiBxMZl0Sjj3pQ1Vdak3Je2XfLPS03kc28MwB4DBAUi9pHW29dX79C3kfnUQCwC+YvPhbmVX6cSwNEbwpboes/9Xc27JEbV0SN/ZUlnHGURwCM6QUyc2abxHEFFcVqol3H9r1uSceKhrGJUzAjkIkglHt35QIUldoOu2SIPIs7Hi0MwBQExPBbG1/31j8hbMudZFYIeMOQDBU/AhRqK1OPKeKq48/JQt3fj2KIoBy1V5IW0IsrIZ91WGX3e/9pYrmXmZCYmvFaudbpMlwZzJyjComg2ltjMUqGIPkH4vho5MQjCyVR6Tl3hgZbTx0TgbNoOopWjfeHKR6xAcRCNGMaEP1ytRJk/0AsaeoWUAkoVEyMUrHGj6YtNunirWmnS/79nfo1zcacXI2n3Inip6Zc4enwqGRpYa22s7FUtdyr6/LuY17ANtXZx+NMfmk1XYLRU/VCeNTZYCJnWaYT5AYdCs+qC7KuY17dovUbpG2X/njz1hVF6ugWz5BzCbn3UQiBPW5E6vsp/bS5l3rksgZopwhWpekvbh5t472s8+dcEi5mkxkCAYG0wCcRMyaxsldX6YH0TjRp4lEIrhYqvpMnul9OTcvC4NiIyALVOH63LzP5elYqMohHjXBoDsZMQo1cIhPp9yVYrXzFse4ARD7nMXJCohXTA+QYwyqwyDqLAykj5AJuCqY5Zk85nP5OjzQdYAsdx0zCMHsADXWrGnlLlGd+5txuyrz3OVlaZExV0QZ1AB8Ih2A5soHELGR7ZnluUvjthZ1Fb+DPY+TcrXzWtKSlSR1xyfaurcETRhTR71f93kzf/nOFTOcF2kuOllc/2z781M385l0/qjPrWHsPr8SynIrft9+9e7m8nIj5OEm/ocH5DD2rvkPd1/jL2nkYjoAAAAASUVORK5CYII=', ('stop', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAA9UlEQVR4nO2WQU7DMBRE33xAyRVQF11XXIFTIfUanApxA9Q1C+6QqMLDog4KIUHCcrPKSF7Yiv/zxJbHsJI0Mxa5pcKaw9w/58+BS6WljgC3bbsHniQ9FIBt+w147rrufag5BgXgpmn2kl4j4t52iQskkVL6sP3Y9/0ASzEGSTpmSAd8ljTbXUTsJB2zmwC4zaCUV3PwxcodcFNkicv/k3QY147JN4k6B+J7bwZNQTVP3Q9NQVfTBtpAG6g+qOzKLgBFJZiZXGfjmMD2SZKAM4UxAZwlyfZpXHsu+F4iYlc7+FaL8l8L+r+HRS0+Tgat8ty6mr4ANvt/8zDUMqIAAAAASUVORK5CYII=', ('stop', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAABc0lEQVR4nO2WsU7bUBSGv//awV1AiA0xhBX1FRgyduvCkyAxJ52ReBIGBgY2MvUNKlYyMLeFCmLs67+DHZREAuGQQof80hmufO/5fHyO7m/4KLlP8CWpTVgoLkndJ7wMMVraC8/lSqcfSPj+fLebrekwFv7sCr0abVDASUc/8lufSNejSU6gTuM+gQHmotstHL53NsI2uWldn4E1Uf6JNyXe//RlNGKA9I2q/pY9goTzUked9bCd/4zj/KGK+X3LeKhi/iuO0/VkR6WOJEyv7lfagKqmvD0ebURHkLSspy5KQG4L9qZzz0yHAm268ryEaHoz0QxomVM3r5fnfQVagVag/xekuWvjn4FcEfASYMbMXWc1aPgEvCKTMIUhLhKYgkwyXE3nTptFZaPxmY+Lu/g120x2eFzQ+DIl5V28cepjGzF4sqBmz8TKT3e72cbbrPz3rU+2DmatfHbve/ycQD117hPoESbO2FpDAkMqacHzb9VfPpgIMyL6KakAAAAASUVORK5CYII=', ('clock', True): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAADG0lEQVR4nK2WP28cVRTFf/fuDPseyLJQaoQIvVtIHFsYEDQQUeULRNBCBZRQ8aeKlA5IT4lCgRQQiRw7PR8A04DSBFCw2Jn1zrxD4Tf2eD3ZtSWONJrZ2XfPee++O/cd4zQMcKAFCCFcMbN3JG0AL5rZswCS/gZ+NbP7kr6r63onx4+ABGiedP63AMbj8Zvu/iHwShZehATcTSl9OZ1O78xzzQt5Dng6xngDeNfMkERenQ1MTPkadWMlfV3X9ftA1eM8CnQgraysXGia5raZXZbU9lLRJ7aB524ymNlI0oOiKK7u7+//2XF7b3Bsmub7LDLLAqdEJD2S9Gg+Nd14STMzu9w0zW0gdpnwTjGEcNPMLmWRciBFSPrd3dfcfU3SH/3/eig7sRDCzbxSd6Adj8evuvt1Sc2ACBzm2czst8lk8nAymTw0s7082zQwvpTUuPv18Xi8BbQOmLt/wumcD6HguCiKJWMNUOY2DyG8DKzn6hotCITjKuuuRRhlzisxxpccuEavDP9nJMAlXXNgI79clrZ5tCxfVce56WZ28RxCRx+tpFWeXAwnhMzsogOr5xCakTsB8G0WKYFmkRCwuqyH9QMEPAesAG1d159J2pL0i5kVLEmjA4/z86KB3YReiDHuhBA2AOq63q7rel3SF734Pk/3oT92SXtnEOqvas3M7sUYPweeAf6tqurjtm3fAiZzXN19z4H7ZxTqxLou8VEIYTeEsAlwcHDwg6R/ONkDu/u2hRAumdkOw8fAIjTk7iDplpk9D7zO6Q4vYN0AizHeM7MNSYnl3aGPBHjv3OqjNTOXtF1V1ZYDSil9yum2fxb44YLUkM+jHgRY5pYDo+l0+nNK6VYu09k5xboG28/EzMyKlNI30+n0LjDq9sWBp2KMP/UOvqHj4iyYmVkp6UFVVa/liSfneMOqoiiuSto1s5LDVMynYxFaDvellLRTluXbQN3xD5mTGEK44e7vAUPmZL6ijswJQErpq7quP+AJ5qRD32690bNbyyqx5dhu/TjPNSTUvesbyPVsIDc5aSD/4qSB3M3xgwbyP//JgdTqNHasAAAAAElFTkSuQmCC', ('clock', False): 'iVBORw0KGgoAAAANSUhEUgAAABoAAAAaCAYAAACpSkzOAAAEXklEQVR4nJ1WTWxUVRT+zrn3vTdtB0aDYiS1LWXhjq1CaQNINPInm87SHW51he5KVyorElYqbFyZTkIQUKKAJW1h76JLfgZLjMFoCu2beT/3fi7mDUyn9AdPMm/x5jvnO/d79577CbqChKAGlSocAKQ/D+8z4k94YpTELk+8CgAq+FcEd1Uw6+guhYf/mAMATsFgHF4E7Kwr3SRtQOPK0AfG4hSI/UFJFTnhcsL5FtYoYKwAVpA1vVeD6czhTM/hB79211pBxAmoTMI/+ubN3u0DpbM2lJMQII09CLgC+zy1lUkAFMCEvQoQyBJ+Fyxln0p1odGuCQAKABPFi8WLO7ZtH4iu2z49mTS8S2LvippGAAWB0IqEttWrACqAAYAk9i5peBeU9WRatjcWL+7YJpPwExMtDiGLTmv9Udpnb4Zl3ZM8cZmIBF2yMgxFssz/DQBBoK+lKSnSLT+zaKsJ8mV/xy7lh2pYSMfH4RU1qAh8UrLnwq1mTRIbCJznQpZwd2i4O3d8ZAMB2fXRRYLkicvsFrM3KZlz1SocalABgMaPAwdLZXszbfgcgF21EwEX9apJlvxs6fiDMQBoXh6aico6msTeteXrijzsUZs33MHgaH1aSQhETkNAdu3CbjYoLFnIrbAr17IKLhDQEadJiGZXBt+1gY6ksccanXVmU6T1A9ejaW2gNPYwRvZl1wbfUapUbShKwK9L8j+CgLeRKp1UVYBROBZNvEQI3EaraqEICsaUwLDLN0kkz44DQFagEHJdJcTlBDyGlUDFeUA2IhIAlEwE5BQMgB+8oy+VNCCZr5EizgMQVHTDVRQ5PiON4VuPz7+9RapwpWP1L5NlHshz/h5tNZYAuY6QKsCiaY2pNWECaJoQxsrOV/qTufjKzlEA6D3xYMY+jkfymF9bKzRm5QEmQKMAiEUV4J6xUrxfpyOFJE3SGt0dhLiV/TT4Fb9/o08+/ms5+PD+F3nqj0IR68qmaawAynvqgFmYjYnaZM2m9y6j2LL5PH+993Z6dWgMAErH69fo+MQakY5ahBEIZUbSy4N7JJA574rhuolg65FHPWKzlIDDBS8cDAI9lK0ctFQFCY4ICUmuDt6K+sxoEnu/4XToJCS8CDQsK+Bad1ebgoSL+lSTZTcTHasfUBGQnpMgRDYhX2eIQAkweerzpFFo8vw/ghAjmBSAyimYno8e/pYsuwthxViS2UuRASIC26kEySysGJssufPB0fo0p2CEhNRq0HH0h3nZ3rB9uvdFd9Jmo33xpUv+TtjL92qP69n4OLyKgPPzoFQXGnEzPZ7H/nZUsQEBV3iFzREU+Khig7zh5xomPyYH6s35+WLiPwMWvoFT/T35luCsDeWTF5mT9qgqzsoqc5Kn/PbPp9lnA13mZG27dXnofRPilBD7baRmPbuVJ96JYpq5nAmO3L/eXWsVURvQaSD5y8CI9+ZETo6B2EVfGEiDf0TkrgKzzrtL4ZGHt4G1DeR/7Dtg3/AqhJkAAAAASUVORK5CYII='}, 30: {('play', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAACiklEQVR4nL2XPWgUURDHf7O7ubzZSyJRxMJWBAsFPxpBBLGzESys7GzsrBSCiGAZ7bUwlTZaiBZaaZNCgvgBNipYaGFjLbvHZfeNxe5663pJ7i63+TfL7XvMb+a/c7x58L+Cxu8QkCH7pqoK0Ol0OgeBuUYCrSgAmJ2dPaOqX1U1V9UfqnqVgQtTr14AWVhY2O2c+6WqVoItjmNT1TfOuVO1/duuPqg9rd/vHxaRvUBWvvNmlgMnRWTVOXev2+3uA/Iy2WY/jA0GwMwCwBoJhSWIIAiu5Hn+Po7jy+U+D0RMYP+wjIcFCQExs0xE9gMPVPVVHMfHKNwxxrR/XKsiwMwsF5GzZramqsuLi4u7KFwJRo05yTcSICy//YyIXOv1eu+ccxcprB/J/ombg8JaM7MMOBAEwWPn3LNOp3OIEezfDhiKqiLK7g+C4HwYhm/jOL4JKIX9Q//72wXX41T2zwG3VXUtjuNzJdya8GmBK9XtP2JmL1T14fz8/J4mfNpgqNkPZCJyKcuyp8BM2+B67LCs/rSqHi2TCdsGb5lVW/JALiIRsJqm6ceSl7cFNgaHTGRmj6IougCsl2tA0QTTVA6EIhKZ2ScRWUqS5GW5Jm2APWAiEprZb2A5TdO7QErRTL4OnQbYKKqMRATv/XPv/VK/3/9crv89UpvaDrhu6zfv/Y1er/ekFjffCAqTNZdRdGsIrJvZHefciRJaHYvVIbGhxq04o7A1NLPXInI9SZIPaZrCJraOCh6WaQ4EIhJ573+KyK00TVdqMTa1dZj+sVpEqiHOl688g6MN7/39MAyPJ0mywmDY29LWzbTj421d9YH+i6pmqvq97YG+UvMK062ttXaFqbQjl7Y/zN/v6jKbkq0AAAAASUVORK5CYII=', ('play', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADk0lEQVR4nL2XT2hcVRjFz7n3znszSdrQllKopZmICBYV/LNQECHoooT+gS7ixp2C7nRjoYgmcam4VsGdbhyhWG1jSpVAKbSIraCWKkhNggZUrNRMMu/Ne/ceF3mTtpN2dDKJ3+69+/h+3/nuv/OAtpBg2p6tALZ/12u4NghJBNX2RdjWqP7+V32B/KMOAKrBcgx+o8Cr6iQYEmqcHBrJB5e/a2a6sn1r/+XmqepLGofhGLxqsNLGqGcBXUl2es+2ZuZ+iAbMzrQeQlyiQZnwic6HwKPR6NVzxfeW7E39iuKPC7VN90BU4c60HnISJs0VksXgrePjNDqbTVXfWTwxvIuEl8D29dA9uIiSkQGg1nsCxhA2TYL3meD6zIuVWBfTqb3PkRCJMDMOt572367iNUkIWBJMF31uwLuiins/n65+kX669+GRSeQkpBpsr+A7BkmXZlJaD95G5ikTmQvZ1PCbqt09yDF4CUbj/y1n13NkCJKw6XLwIUfJ9fMVPxi+Tk9Wx0gETiJoBu7f9v66FwcBK0Dp3z634D1RxXyUTw9/khwfuo8jyInO7V83uICzaH9IG8HbmIddn/mq+Xn1tfm391Q67f2ewDcVYAjYpB68vAZKfeaN3fe7C8lnQ6McgyehdviGgFeTEdaHov2GD8Zlc6o5Xf1AZ3bvaIdvKBgAyKL9iUKaKC9ttc+mSem43nukhIlNBN9UgCFh0z99HpfNk9nQtYc4idBacJsGBlaOwNXIbh3bNLCEAMHHO6xLk3C2tLD9m9YttylgCZKUx2WauEyXXfcfxuXsCF+4mGHiRhNcpyTdRhC8M7BuwDrfCN/mmY6VD85NAYAAkjfAG6JYQBDgywPGwrKeLYfXFy7nj5UPzk21DhC2TXlPigUIko8j4+AIn+qEXw7HykfmrgCd7dK6wQI8ARtttc4n4Sff0KvxgdkaAGgGDiPwnTxa160OgiT4uM9YOmT5kt6y182j8YHZWutabF0SnfJ0pVhSHpeMY0zr0/ClmuFodGj+ElC0tQsfdjvFayoV4CUo3mJdgH5tNvLn3f7Zp+ND85da1qdb63urrwY9Vi5wD8AICBJUrhib51K+HN5NMk5sOTz/W3Hgk0SOyW6QK3Fne7tU2Nt4E+1tsbHJ/b9cC9QzPtOPxkIemEuXwsv2/M9PRKNXz63uyR6ha6Kl/PvxfVFyZvhend7VvzrWpYtcD/x/+Wn7B7gp3OvV/yjcAAAAAElFTkSuQmCC', ('folder-open', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAACyElEQVR4nMVWPWsUQRh+ntm9ZEaDYGXrByLYWFn48QOUFOnVzsKAnUSi/yCIha1CGkFrwULsFa1E/CSIWghilZhw7uxebuex2B3dXO4SvGzwgeWOmXfe5/2ceYH/BNa/pv60jWy5jcw/weyy/FAQACYmJo4mSXIZwCEAlEQAIBm960t6k+f5XQArABJU3o9PbK09A+CxMWb/dsKSlkII00VRfAbQARDwN13A5jSMNI7W2tckTwDoofJk8HBUHGqyr2VZTvd6vY/bGdo4u6ku6JwrawEObg5BCSCRtELynqT3APoAQLI/IPvNe/+yYcAGcjrn/rVKAwBDVnZKo49LejI5OXlxdXX1Z1yKe+NUqKl0qi+pRBWFYV/fGHO+1+vdqgk3cKVbEISGhaPc2ipaktSTdA7AHgAZGiEfRbwhnDuBpANTU1N7u91u1lwfRWwkvZX0pTZiLE5Uxq8lSbKOqmP+dEg6IBgAKIQwWxTF4piEm+C937TWJA4kE0kLRVEsOudmAFyQFC0dN+6qdcd66AK4G9spoLoqv+d5fqzT6RxM0/Qt20jyEIQQlqPHImkkzQP4labpHZKUVKCKSmsvUtRF51wfVeKfe+/POudmSD6qezRpkRCouwXA1UhMkiezLHvnnPsA4DCGNP0OER154b0/a+qCup9l2Str7RzJIw3LWoekOQCB1tplY8xxSQbAEqpbZidVPAzR2wfe+0sAEmOMmc+y7AeA2ySnUIW4TdKobw3Ajfp/NWlYa08bY57vUkGVJJMQws08zxdq/SUBGOfcM5KndoE4TiifvPdx2BAAGefcLIBTkkLLpEB1PxDAdQA5Gq8TrbXLdW7bzCsB9ElOhhCe5nl+DgMDYgoAJDstkkYkkso0Ta9hyOiTkjwv6YqkfSRDHG3HReMxWCf5sNvtfkB1J4z7vI5vy6hFM2qzJexo8G8dvwHc7Dsp8W7btAAAAABJRU5ErkJggg==', ('folder-open', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADu0lEQVR4nMVWS2hdVRRde59zP3kvKToIzpqnIoV24FidRBAl5FMQ6sA6E7EjB1KpDiQUHBSp0KEVOhHqIB3ZpIojMyk6EJHWDxVseCmoKG3N7/X+zl4O3nuaxLz8+opreO++d+219z5nL+B/ggAAp6EYheJPsGfkMASjCCLbxOwFnIY+yPheEADIZh97Ikr5aijwKGli1n6u2lanKpUor63e5vmHji/e5QycvIRwX8TFlYPPiHOzvq4Po2QnlU0ggFhQrdqNqlWND7x46xd+gwg3YfPDkFEA8/PA6JFOG44BuARsl5xkcyPfJQPuybwVCog4wcYedlOh0dK6i6rCFkLgeDrR/GknVQQEBLaaC8lmG0EAgWypdeOPiJCk4sqSd2n8KJj84JRVCIBzWnXjnAPM2a34+ebX3QQ2C5J8rrGnKSVhkYfqgALWWyoIlIV9Hpkdx/jiX8BG5X4vpJ2PtaxArFjYtkoGJsNurLzN92PBa5yBA/7teU/FJAydDDeXaV3MdmAUg1WJP2LLD8nUby0S0lX9H8UkAIElqSj8jm3fhhaAF6AMj6xkrANorX+9gZgEVIEoFs0zuy7ATYj06uROxBQHJbgcoqTkDBzmIfwSwChsPTHVwUTBosSJdLJ5YV+Eu8Q/xEZYWldXLNuZZHLhQvZp42hUk5dDTkdCbBfHbSsoQZAGBUUUUYzVMud5yecaJGA+EgkVf439gUNFttbQxK77mgqqHrfZfuEFxVK401ZM0MWiRRFOyQvX1rLLI+d87CRfqnKIeLBPGwmA9yAJeBIhqakrVsPV2uTixWyucTSp6XNFy4KIJAD6ppiEuVi1DOFdVQWqigbPN/j94ViAD6wiyb4WGARCUhPN79lX6XjzQ40G1ZU5P07GFr/NF9ZOxkP6eJnTRPqzd7tQAYIBCjspApPis8adwni4HpuWlbshglqoILLPKd4KRoR0SF2+HC6mU81XSDhlwKnBiebveebORjUdrCqwn6Qk6D2kumfLiY/e7rSQAgDF3MGnXeKuhoKBhOsXKdBRe0BdvhTeSaeaZ7ruRUmoQc+qCqxvh6YNEhYnouVK+DkZwjlOQ3GsvUy1vDJyIkn1qbxlJuivWhFQvYhR3pJnmxmOrNtOBnmvKq1E+7TubyFsQtvysErqLslXwxfpVPPyZoPoAcAPusj3Mnr7ZIaDqzIL8HyzO1DrQ3wAxtCy17OCB1RoXWu7X7QtscKnUobSPkknFn/kNFRO96eau0avG9CTUACCSw+GWOT+jH/f8TcDLN4kLeLQSgAAAABJRU5ErkJggg==', ('gear', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAECklEQVR4nMWWTW8cRRCGn+rZ2Z3Z2F7biYiQyMUSkXIgiRJOFvwBJCTEgUuQ49wRBEv8Cz4OcAUEDhyQSJAQNzjiHGKQwgWRCweiRER4E3ZXntmP7uKw3dn2eGNv+BAljXa2puqtruq3qwtmEwOQpunZZrN5I8uydp7nNs9zm2VZu9lsbqdpehaQYDsT4Kx2SZK8BjwrIoteZ/z7ef9N/0lgmaKzQAKcU1UHuOib87pz3sbOglkNLExWXYt+tdVqLYjISa8zFQwjIidbrdaC969VMLQaPAYQH2DRZzSKfhkMBuvAEa+Tip8DjvT7/UteF/s6j7kneHhJAJtl2bsicgH4CfjGOfe1iDwhIm8Dq9NWHkn4dl1V33LO3TPGvCgiLwCnVfWzsizfDLEkCnrBGHNFVccrEkFVS6DuK+M4nDgush2KSCPGA9Z2d3c3gUQAmZubOzoajX4WkWW/8pBBrQI4i8S2IyYVEqCdJMmpXq+3YwC11r5ujDnmnRL/1Hzw6hFRD2j9M4oWCxMyhYUHPCcix6y1bwAq8/PzR4fD4U0ReTJyPDAbX7bJSsblPKwqztverdfrp2uDwaBljDnOZG8ODKqq91X1CrDl9avAqyKyNENwIyLH+/3+ggA0m811Vf2IyTmuMjdkum2tfaXf7/8af2w0GitJknyhqucfETxgqqqul2X5aeitLs/zl4FPgKY3ksgJVb0vImeKorgNpFF1DDDM8/wpxsdw0etjfwV2gbWiKK4BJpQ3LYriKnCJCTmCWBlv6mYUdMiEXEPvf1tVN71t3DYDOS/6oCngQknC/t1hv4SVbzHZiqqEUm5VfCYGqneJeDTr2fzXxUS/LjpSsYQMD2qZoRKrFZ+JwRj7IfFicr0EbPI3yZVl2QkRucnjkCvLsjXgKjBXCfowGxFZFpGvGo3GChVyNRqNFWPMNWBpSlUC3hzwZZZlFwEn3ukXxu3toAYQCPgAmNZAFmfxB0bOuaf/j5Z5p16vnzHdbndHRD4WkWktM+xPEDP21ZGqWv+ES6J6kVQJ5kTEiMiHnU6n/V9ci2E+g8q1qKo7aZqe6na7bQOYXq/3B7Dhs06ARERqQBkFPegCibMKA1/pMQKeAS53u90dPKstkJRluemcew+4B3ynqhvOuWdU9XngOvtbaVWUMfm+B57zvhvAt8DvqvpOWZafM2USFQA/mO2TLMs28jxXP8hr5Qm6y9N8l5aWWnGMPS/R/0CUeM4aLSwsLA+Hw98YN5j4rIb3XlEUJ4AH7D2ajinb9ah7szreSqfT+VNVb0VAQRzjof4W0PH+owqGVHymMnXaPoZ9+dGTZM9A73U/MJnZDsV8nMkRa+37wLaqthlnM1LVtnPuhrX2g9j2MPkLkbIAN3ZSgdAAAAAASUVORK5CYII=', ('gear', False): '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', ('list-ul', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAACoklEQVR4nMWXva9URRjGf8+cs+fMLEujIaEDpSNcjB+JHwUF/AFI1MqKgkQjlZWF2hBLK0y4iYkN9EpshYqPBjo0Ev8AiYXGS+7OzXr2PhR3zt3rRhNll71PMjln5rxn3pl33o9nYAYBFRBYAVSeAdjeMz7f78fE4nA/dz/ZYDgcvhJjPPIPwsu2ggQwGAxO1nV9DVgDMnA55/xJWZQBt217FHix9J8aIYTHOed7AuoY460Qwuu2O6CWhO23c87XAcUYT0n6Hji4iNIettfrlNJh4ITtKTvO9Rcg22eA64AlXZB00PYmMGCxXVeSPqhzzr+nlH4DXgAm5eNA0k+95Pb29g9VVb0v6cACCndh+7YAUkrvAtcktUXRja2trbPAuJdNKZ0DXpJk2//buyW5KP2jaZqrojhQ0zTHq6o6DfxazrZj5lxLx7/Fcf9tr9KK5cQxwLSfSMycRsC0tH2B5t6XlUT61IyAJsb4eYzx7nA4/DbG+GYRemZ5WwAxxq9CCB/ZpiSP8XQ6fW0ymfwMMBqNnu+6bl3SCWbH8TSw7Y0QwiWNRqNDXdf9ImlUJp1Kam1/kXP+FCCl9KWkj+2lOfjmfzXl0kOqN/XlEMLFOVO/OplMHsKuqa9IWmNxU/8ZQrjUK29ijJ/1zpVSeqMIroQUzOOZhtO+JZB9TZnzReJRzvk7VlEkUkrvAVf3lMWbpSxuFjmnlN4B1pZZFocppR+BoxQiIKmx/WHOeR2gbdvzVVV9s9geZ7B9p04pPQccYseZBuyYuLN9vBcMIZwpPyyF+gBvhZzzI9sPJFV7lNeSbhRB2f7a9gZwAGiAdoFW277S09u1Qm9PskN3enobyu4cYzxi+9iCu6Wqqo3xeHwf/k7oX14poWefrjC7q2CFl7Yno28WVb0AAcYAAAAASUVORK5CYII=', ('list-ul', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADw0lEQVR4nMVXTWhcVRT+zr33/cykCU0kRTczk1hcTJuKVii4UNuCoE2MUuOmbrqoKLo3gpBKV7qN0IjgJllIUzDJxLrQKgH/FnVni4KIowujwkxm2nnzfu69x8WbScJQhWTG8Vu9x7v3fed955zvnge0wAziK5A8B4E+QAEAz0EQwQIwrSDa99vgOQgcAXXNOAMmggVz+rIb7x13ok9yDwfrhXzn2l6rwAwiALi9OnYsk+UlMphgomYS2fnMVHmWL4JwEUwErn6ULxzMyvEwMaz2QaYB+L5CEsW33TO/3SD+Aiq+k//SHVYnoqrRQkA5QxK6Zp51Jn9ZZYCa1wqPORIlpcQgmLv4VgLAiENeUEHl8L3S1UdN3RgA0lhOHGYyzKcBrBLAocUFdUAMhlu2QcQOgD2zU2sTEaTripdV1mlUYvL+lJ4Y04GJiQBIcphxa2cTfwaic/6QGOi6vBQhrpqvCADC0tjzKsNLUgkPgpDUzXXHaU7jyT8CpFFyWMo/57h4MImIiXjP9EzEQgFgVANjF4kZRASur+SKvi9PWYPfvWxulU5u6PazLr/xriCg1cdvdfQtQLQrl3wFEqOPd9/HAPDEhkmJGXRzuegcGc8wfm4ScMvQC6mZ9B1tY2lfM/fGRNrWrJhBWC46yYFglgSeEoI2TWjfISp/005BK8/d55rSQgWQSh2VCu+6h9SrqBnAE9CBDYyxj3iT5R/AAEoP3JOoeIEEH7WaGNh7VYMBkoKF5LrW9pLia4dHI5O8aCraaA3mUBv/oMyiRucIeBMENNfjN/wRedZULFynFfp+wAAUwcTiw3/M2+4SF72QuYM/lXo9P++OOq/tSG0Ck/Bxb6r8I4BUahlfJuIJa7uTWgrUEm0uUbu4ooHgdSnwNAnatKF9250uf3u3/u4KbcP+1wD/63baJlkuOthtILRjID1rJ3S00/9ime2DIFzJFVVWntIam14mt0InN3QneS/RquqxGeXzolDCgyTENfP5VtCYPjTzVwNI5Wms5c76Hk10eywKRlUau0i8dl82Ju+mmxWFKDAxCPCGlZts6VfcM+UFAGiu5c/7w+oDGN63d2xDEaKK+VoFycCIdPWoiawByGFmDcPaWhS3ZRF0GswI670ZfTxPPKqyIz9tRnfy38shdUJXjZaCHBABRNeRLqamxfs6tFP+gBjq0bB3Oc3xx+MT0rFLsDgGQUES2vnMM+VZnoNoj7fB1UI+Myju73q8DZO6O/nrdzsD/Utw+NP8Q8HVPg70nX3cl1+Y3VH086ftby24Avhqwn/jAAAAAElFTkSuQmCC', ('layer-group', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAEh0lEQVR4nLVX3WsdRRT/ndnN3TNzkwa11I8+KQoVsUKDmNa+NOKLebAiViml+mDRWKlWRFBo/wNLG/qhpSgqfbDBIn70QQxKoVaDRaQPSqX1QdIqFsVws5Pdu7vHhzuTTG7vjUlrDyzs7Jw5v/M9Z4GlEQGIO3yP3d6SBC2GlOMt3bpujFlflqVkWXYKwLT7HgEQANVSlOgGGPlFvV6/mZlf01pf0FqLe35l5jeMMbcG5yJ3tit1s3ie5kmS3KGUek5EnlFKrRARYM4qRUQQkcsA3ivL8u08z38JFA891RGYHGPlQGGMWSMiLwB4koh6HWDh+LxFlXtip0AK4BiAA9ba77vJpmBDvAZJkmwgou1EtJGIogAwWsBL4izzClQi8omIHMiy7Ms2A4UC0Ehr/SiAFwFscIfhhHmXLYZ8iKJAxkkA+621x508IgCktV7p3LO27fBSADvRrNJEhKqqviWiJ6y1kwqAENFqIvKguffANYICc0maiwiUUoNEtBqAKACUpul4VVW7ROQSEdWcliWurR4rJ0M5mX9UVbU7TdNxOFfPUm9v7/KiKLYS0fNEdFdQNt4Di6ESLotdjM+LyOE4jt9tNBp/eqYQuIaWmwEAzPw0gB1KqTUAIC0tusV9do+oZYyI/EhEo2mavtMJ44pyMsbcV5bl8izLxt16WEReATAUZKmvZd8c4mDvawB7rLWfAkCSJENRFP2dpukP7VjkAAa01u9rrWeMMcLME8y8OfDAWmYe01o3jTG+XYp7L5j5I2ZeH/A/xcynHV+mtT6qtb7fgxMAaK0HAZzC/G7kY/QzgIPW2rcANGu12qo4jndWVTUMgJRSnxVFsTfP858AxFrrEQAjRHR3kCOh3HXW2u888AMAvgkYiiAMkavBi0R0pKenZ9/U1NRfYYD7+/tvyPP8JRF5Vim1Mmg8Pv7+Ki0BPOiBCYAYYwZE5GUAjxORDmI5TwER+QfAcRH5quUzGgLwGBH1dwJ0ZzIAY0S0N03TMwjKaTbg9Xr9nrIsRwBsUUp1FRbSAkpOEdFRIjo0PT19NsTqWk7Lli27McuyHUS0TSl1W6CAoDMR5sJyiYiORFE02mg0LnfCmKd6X1/fTc1mc5tS6vaiKN7M8/wcgJ4gYVYFCTN7H2MuEc+hlYiHAORJktwZRdGrVVX9Fsfx4bCBePCEmXcx80VjjC+RpiufQc/IzJuNMROeJ3gmmHmL59NaD2qtP9Ra5770mPl3Zt4NIIGPsTHmEQCfO2tyZ0XYFMaJaE+apicAIEmSh5VSmwBQVVXHsiz7wskZFpGdAB5qazYVgJrLjeE0TU/MXosiMkZE3jp/qQPulnKxOwNg38zMzAehy5h5K1rtdcCBXXHevZ8GsMlaO9k+CGwEsB3zB4EijCUAiMgkEZ117/cGtRvGPvTYSQCj1tqPEQwCPs6LGX08b+RLaoHa9aPPft/3Q6yrHfY63U4ecBqtaebgYoa9drru4+1/UftAv8IN9OeDgf4CM79ujLmlTfGrGug7KTDvFyZJknUA6Hr9wrTT//bT9i9exFq6aM1fOgAAAABJRU5ErkJggg==', ('layer-group', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAGUklEQVR4nK2XXYxVVxXHf2vtfc79KvjRpkip80FqUr9qUmIENWmKgTIDKKRhNMa0fbChYw2Uxvim6KMPrZS0VNpG4ufDYGihCIORYIzVNkiMqVZTK8PQTkdi1RaYufeec/ZePtx7hzswE6DterofZ+3/2mut/1r/A1dhZogdu81f8vux27wZcjVnXdHDth3lO4gIAcCOLKoVsfJZrxjUn5M7zkwB2AiOv2LyXeI7AjZD2YvIUAvw3P7+RZXU7ja4z6faD1DkdsqMJxPCHhk4PTkTwCZMZP4A5gS+2LF+sGep924zZvf4ql5Pw2hkFgHKqShloZiObwA/CoXuLq8/+Y+5Ap8T2EAYQdlEFMEAmgd6btVUv4bxRV/Va+K0kRexQEQFtO0XMYuJV68VIa/btIiNWNDH0rUn/9gOQNiLMkQUWmdL548OGEA+2nu7iNxvxgZfVldMRUK0AsSJzJMlw8CCU/G+phR1i6IcsMhjycDYr7ueExFMDETARkZwGxf0fkHQrzvH7SRCNhWJZkEQnQ9wrgAMiyri0qpCYYTAb4FH3bmxfTJEMBAxQzi8ZElBMuJLugKgOR0NIbbTeVU0mRUEBDO0XFFBoWja896yTQxMTKgI1gz+Fv+BZEXeiDSmQ4ZgAu6dgNJydiJYox6yvB7xi/zyZvC3iGBqhpx2ydH89fxb4pgsL3BpKRU1I5hdno/z3taIZoRSIlpe4FJxnMkn8m+XXHLUDJl1o7MHFl9XTcp3GXafL+uHKIxmw2JXBi4PCAFDSmVRvFA04j8t8kQifo8MvvLvrmy07C8jH0k/NvRS1vleHOq725QtPtFbEWhORQMigspFJTAwWtnRUlUFoMjszyLs9GvGfjgXxiV0stG+T6B6naw+eRQgP7x0rRAfdE5Wkgh5q9MLEdHWfLYgIj6tKeRGHvmNCA8nd4w9C5Af6Vnpg/xPBsf/1I0lnQ/Z0z3LXNVtDUUcSkqulOXxuBPb4deM/xwgO9y7QkUeNGODr6in0aZ9WcjrMaiwP0b9fjp48ncAzUO9X1LRrT6R5UUWM3X8onG+2FG787XjMzWe2t+7vFTR55wTzeoRM2KpIooTinr8u8Gu5NVrfyCbT+SNA703u5Juk2hrzRCcHAx53FFeN/43O4bP633DIgz7kn6YCM16jCJoWlFCsBgz+3S67tQLApAd7PuUJvJ75zvAVhgiIlBKxZEK+XR83cyeqrvwyHvXvPbf7hq/ebDnfTUnWw35alLRJeRGs2nBDAQzEfFpRYnBQiOzz9TWnXphdqor+kA0udNXpBKmI0WwAkQMKCfiqAj5+fAWJvuMeAwUE1YqtjG5xr2nvTyCtAnlnXhXVYp6bKqwN9TjjnTj6RMzqZ7VXIc/+NHC3LDBV5Kqtg7LLxzWWQbdFuvt5dEOspSIk7JQ1ONZhZ8VUR8vrT354qzmmo9Ob47e+P6auS1mcm9S1RvIjGZmAbuwTGaZIJ2yFI04qchTU1lj58LPT74xL5069ta+G66tlJN7xWm/Vx6SVWMv2+5lSej5z7AZw76iNxNaDQPWnmqipYoqDopGfFlglztXfVyGXsps9MabCpJvWOTVxnn3xMKhrgHSWhI3pc1QfNOlDPuSLgYo6rEQ4ZkY7aF0cPx5gGJ06ZfN4gM+0U/SUV4FFHk8Hk12lgbHfgqQHepd7pxui9E2+oomAEUjngkFu0rqv8fAK5kANJ7tHSwtSX+ZT+bEaBmgKuKTmmKZEaMdNWcPJ6vHDwHko/2rLNoQggRjpDJ46lfQHjYSt6nI56TFBGK0wiA6lTRZnNCcyNaW148furAWJdnrU10O7bWIteWKuFJNBYOQxRPAI37g1E+6S1SM9t2FscWlumxO/84YbcY/ZORD1YGJiRkhYCO4YmH/BjHu7xYCZlZcXMt8Ok7EyIsAqnw8qeoSgtGs20ztRcR3CwETdvqzY8/MCIHuFu/c4BLpMx0JoR2AiJQScSTtvsyNZm7B2oO7W/qociAGeTQZbM39bqy3K/ZmE9na/K4KxXScAkYs6q7Lir2L7UrkbTOzaMwlb/Pd5fUTVy5v5wzgIkc7svT6EOM9CJtdoksBQm5j0eKTSWCPrBv/11yBv22z7ajZBQUy+eNFNRvtX2VH+lbbkUW17kzZ9pbeflft3Xxp+z+ElrOw5aaJcQAAAABJRU5ErkJggg==', ('minus', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAAeklEQVR4nO3TMQrCQBAF0L8/krmIXk3B+2iRqyUX+RZDCjdgYWFkA0b+axam2D8zMICZmX2p2+nfnyv1JYCMiDPJK4C+1lpIAI/MvEsalqzyEnokOTYKe99B5knSBICtplrtgOcqKGmKiMuGq74t09bab/j/czIz258ZOhglIMetSjAAAAAASUVORK5CYII=', ('minus', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAAqklEQVR4nO3TMQ6CUAwG4L99AsEzODDobTTegsFLEA+hg97AjcTb6MDAHZAHvDqYl+imggOx39Skyd+mSQGllFLfkBPMGLM/QgAgGZi2cPacpCaijbMSOif86PYgADM5DsnaWvbxsjj4WeSLKp/Ng2ByMQEBnV9pAALAAF0jaJp2Ea/Lq2RgHij+LfVT/XLqKk/ScPqbU7c32UWr4uhn9UweyF+8k1JKjc8diulHL/f7VugAAAAASUVORK5CYII=', ('triangle-exclamation', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADNUlEQVR4nL2XQYtcRRDHf9Uzzrxqd/ei5JIFRZBAEM0HEMEcRDAH9xJED7lFc5DclBwigRxcPWw8+BmynoKCl5zzBQTxJAgBPSmKoOybnZn+e5h+uz2PebNvF9Y/FDRd1fWv6ldVzYOzIXSszxUG4O7b7r5d7p0nQibddfeDLJ+XuvPAACDG+E6MUe4ud1eMUTHGa6VNH/S9IssycvcfgJcBFbqfDw4OrgCHeV8rfCyh7/UMgFRV1W0zu5QdD7LIzC5VVXUbSPTMuk/GAZC7XwR+AjY4vgE4zvAfSa/Udf1r1qWTnPYJTsCumW3ltQGzLMYi6y0z2y30JzpdhwEwr6rqdTN7AszzHmaLo9LR55wDA0lv1HX9pDnb5Xhdxk1QA+CrYl9ADXyWpWa5mB5w/J3P1N9DgBjjzdw+M3ef5vXDxsjd9/Pe1N1nub1ulj5WoStjA9Lm5uZzKaX7klIZvaS/stOhpD/Lc5JSSun+xsbG8ywKbCVHF3EA0nQ6vRdCuMDiKkvbIcfFNWydUwjhwmw2u5eJV173KuIBMI8xvmZmH+Vs23bqWAMEScnMPowxXqEoyJOIAUgp7ZnZkJ7tUaBpr2FKaa/LqE3ctM/1EMJVSSuj7YGBpHkI4c2qqq6zIuuSuBkUG2b2hRYN2pXp0sjssDFJMrMvWUy7JX/tBz25+ydm9iJrKhKochZzSd5hE4BkZi+4+6dtf1YYaTwevxRC+BEYszyPy0wB/pb0MYCZfQ1stfyV9gLqlNKrk8nkl2yTyuk0r6rqUQhhp8+3XTEyu9CM0m/rut5puKxZjMfjt0IIj+ko/yIDW/DpuxzAuy1dJ3lK6e3JZPIYGIR8YGRmD044DPmpk3Snruuduq53JN0pdR1oWmwPGAFqCupWCOFyjmzdw9HcxD7wTJaHLd0qBGAeQrjs7reAFPIDf7djQrXRPHPvA9MsH7R0neSZ4667b5u77wPvsb59Ghx9CknfA5jZtbZuDRqOb8zdU4u013g8RVWXQR+RB0l/cIaHW9I8t11fHLWupN9DSukG8PQ0pI0DTj/HDXgq6UZD9uxoNLp4SidnwuHh4W/Av/A//nQVCP8BVWg6ymYTvOgAAAAASUVORK5CYII=', ('triangle-exclamation', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAEvklEQVR4nKWXzY8UVRTFz7mvurq6ZxghAgZRpkMwRjCKYWsMuDB+QMLGiStZsFAWhp3ihhlCIqAGXbhhK4mYYaEgjBJNmIQ/QI1RF/gBEaMGIxFmuuvrveOiu4cRumd64CaVVHXdd+897933q9fAHZgE63W/FIvuIClJhNmpDQ8AAPnTlc5vWkqcJVUrwUiodXr0cOL8xar5i9mpxiESWqrygZ01CUcipGfWvZAsd2/4UknwSuIVti89u247iaBJuEHjcaCkAgEQ06NxPotvoqo9lKcSAMQJ6bNwsTKEzdh6OQegQaZ9IMXT02212XXujZe5h/NUMsIZ4fJUqixzD2fXuZdEmJ4eTPWiijUOwwSEzzesLVh+T3DYlyLZHitBLoIEzJSpe7S28+crmAB5AOHuFG9qd2xaFocrNRspS4kEJZQSShIsS6hSsxFacZiEsGlxQQs6aBKOY/D51PonLdKFUMgHwTkC0VC75nI2wAswwluFLs/wVH3Hrxe6Y5esWJ2iNAnnS/++MyAEwAiJTLMbYX92I+yXMTVCIQDOAGN4r9vdWkBY/6keb1dc1Bu7kxG3JWvJE1BlyBi8Pkl2XDqY7Lh0MHh9WhkyElDWkq8Ouy1FvbGbY/DT4/0brWfizvYJ+vL+e0Ec9JkCCOqmhms6j0jnEUH4BwQ67+gzBRgOXj+9ZuVWIIyP987RW/FJGA8gZK3KRGXYVhe5xPm+UsRtKLkNJaQ57BKwIpcqQ7Y6VjzBAwgTfRrttsTdpsi+aDzuYr6az4RgvMVvPiBugYURls+E4Kp8ZebM6GaOwfciWv81LnA0ii2SIAxIuG4pEhTFFkWBR/s5/S/xnNpTjbF4yJ7OmsETg/N3LjPgsmbw1WHblp1qjPVSPbc+nYaSzq8aLmZxJBQSBPbWSnUDZWBvLgv0hQTT2zq/agpbrzbnfz5vKj4JIxHyG/XXK8uskecKvHVtb1rCMXiOwUOq9SyNsCJXiEfcaDpTf4NEwMmb8dqQmOPxg+sLuu8gVIPHHI/nzYqcA0T+K+9fAwCYfWDAiPdAL39zEA1pFPxjeO63X7ocb1fQ4XFeuncqidW8h24N0lFB70GTlscr4+Pxyvi4A+7xPYqc56+oavXUu3fnc5zdhiqmGs+4mOeKVB59GkqAjCAIyeMUCNCwEwKCIPbvfh8ndGlLz9Z2XDqnSThKMJzcGOW15tdxwkeyVOq3tgJ8tWauyMK++PlLRwAgnxrdV6m6Q1mr/w6QEKoJmaf6MW7Vn8CLP5RGIhS15p54xDZmqfwCDQUCrkwDytJO6NiWio5tqZSl+8hnAQttOxKWpfLxiG0sas09JAL11UNri6z41hxXlKXAhb9YbcUt/2a8/fJhAEjPjr5ZTdxbCynujA1RRASvawWjzUzPNE5Ua/ZS2uyBxtsHywiSRPDhDABYZNsVtNgaAwCCEJK6WdYKHzP9rBFoCBCsw8aFDwcdXFQ7B4Fstn3C4SJQFSC2/UIIMAP0d5yYkwAbgMlk+8qawWfN4LvPi5m1GY5KYo7UVXOGXb7QZefaO5EDXt1T5qD+IOAc6QtdNmBXm1wf3jeENfW1Wb545Xdj1Rj484/m72te/mv2jv903Y1JsP8ANXljrAnXkgwAAAAASUVORK5CYII=', ('circle-check', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAD/UlEQVR4nL2XTY9URRSGn7f6XqZuoIcIxMQ4LtgYxcQNS1euRmFnQoIJhISwGASJ7vwH/gE+A7oAYowuTTAsXLoDVxh1IS78INEMgemZudX07Toubt32TtM99AyJbzLJneqq85z6OKdOienqAMP0vdt7/46kd83sIPCKpC6Ama0Af0i6Y2bfhhBuA48n2NggTWlzwHDnzp0vVlV11jl3DNi/iZNt/RZjvJll2fm1tbW/EzwCthm4+d+89yeAT51zL5kZaWBMfdTu2/pzgCQRY3wAfBJCuD7W9ylw8y3v/QXn3FICVsnrSaszSUa9vFly4FII4WwLahtgyVsriuJLSUfMrEptbkbguCIQJWVm9nVZlkcTJwLWGHXA0Ht/MUEHQPYc0MZmZmYDSUe89xeoV8KRPOgk6DHn3I0EzZ8DOEkDSXmM8XgI4SbQEaBdu3btrarqJ0l7Wt5uV+0D2G7DzB7mef5ar9d76AAbDofnnHP7UofngY5O9li7A6Jzbl9VVedIezxvZietPsLbhTbhJOAX4EmrfQS3WieBeZcy0sstb7cFlSTgw7IsD0h6rwUfgVO/haIoFp2kwy2PJylSx/Kk35uk4sxsqSzL80BcX1//zswC9QrYWH8DDruUe8cPwwZPJWVTjERJnRjjUlmWV4A5gKIoLjvn5qnDZzxJycwOOmCh1Tg+G4Bfzew6sEYrATRQMzvd7/evADuAvvf+qqQTZhapQ7WthrGgoihGQT0Buh5jfLPf79/33r8l6RvgBeqlz4DTZVleTtAn3vurzrlTKetlU1YQID7zMEmqAEII3wOHgMdp6Ze2Ca3teu8fSdrNf+Ew8or60PyQZdni6urqMmBzc3NvO+deTXu6A3hSFMVVSadmyHpGvceP5L2/J+kNJiePKMnFGO/meb7Y6/WWW7/lwGCLM20mc89JusP0cHJmVjnnDg4Gg9vdbndvau8Ag6IoGmhzqTxLTczfcWZ2i83DKWvDi6JYALKiKK6l5a2Y/VJpOLcEzHvvf5whew2BjpktS1qRtD+FzKzZLlLv758hhAMOWJH0eUp5cZOBHeo93wtsFUoaK0mfAT0B6na7ewaDwc8zXovt+mpmKICZLed5/npzLbp0Wj+W5JhSjrbUlElb0TDZ/iixXAPqhBBuxhgvS8qBwRYNb6am+rgUQviCVPH8X8XeV2VZvs+EYq+53qwsy6MxxkspLTqmX4nTZGmMk5TFGC8m6IjB2GxGdW8I4YMY4wkzezB2JQ55+lXQGBymb6VZ/pWKuzNt282gWZ4wZ5xzx5n9CXM/xngjz/MLq6ur/zDjE6at9oNrviiKReBQ69E2D6NH2++S7gK3yrK8DaxMsLFB/wJhKx7L7mSrVwAAAABJRU5ErkJggg==', ('circle-check', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAFjklEQVR4nKWXTWxdRxXH//8z9859z85zoImC0qayU3lRJewslQ1LIMVGSWlli0ot2Viqo5YKVrDMrmz5SJMofEg0oMhVQSKRqwixrISidBeKCiWNUzCoJaV+r7bf/Zj5s7jPzvNHHol7dldz5/zmnJk55z/EPUzzcJxBAAD94bG9IcQnFfR1gRMx6lGQLQAg0CbwDxquk3iz3bGrD83cXN7qY6txGxAg5mGcQdAbjx2ohvUShOcSh8NwBCohBCHE+n9ngHMEEgJBqALeh+LF7pr7aeuZmx9qHg4ziAR0T7BUf5NQfnnspPN8xTXtINYiuoVEIvbmkL25qh0KgCRYw5NoGsJa/Feo9INs6tav+v1uA68P4jRYfGnsjB+yudgVyjJWAB25PTs7bpEgQCFNLbEGUazEs/7arZdwuoauw20D+joMAMsnRi/5lpvLO7EqK0WSyf1Ce45JMikrxbwTKz/iThVPjF4CasZ6gAYAeL3e0/z3o6+mI8l0/kkoSSRcH9+FETASSf5JKP1IMp1fGTvDGYRegKAERyLkVw4/51t8rejEEkC6W+A9rPR7LF1brp4fOnH7ogRHCexcPriv4bK/WMKHqlL4LJEKiBDYvz0CYpISodLH3heP4ytLHxsJZeZfTlu2v8oVdwuV6oOVeZozUH2Xh4BVuaJv2f5uN32ZhKiF8ZG8Kt9JM3u4LKXdgCWIBviELIr4rojDiTNfVdJ65AJimpJlEf/5qUuPWhGrJ7OmPVIWnwkqn5HdAt/x1xePAO5pmAr23QUCVhZS1rBDrRiOJYqagpk2J6fPcb1nEcC2uyxB5hDTjK67ornm8VvnAUC/DH8s9qObJPRlhY2oQQhGCWHKYJxAJWKn8ikgS2lZyxLnwKi7lSfuAP3rj8YzACgP4Jxv2kgZELYsljWLEwmkQyGsZ+OuRUHek0Whv7OMb0l8JvMczgtFAnQ96Gonnhp+avG8bhzx/OI7eXFl9EK6x53M2zGScFtiYQgCgEMGshUiwM3lU4kjQqUVz/Rr/huLJ2nxWAT+61MaiZBm5ror8dTwU4vnetCiuDJ6IR1JZvN2rMjt54UAe81lZPBhIrC2GioA8FO338q7cVLQsm9Z0l2Jc83j/dCxC2nLzebLoSKRDPQLwCB1nG10mZpHMAQpSTmc7om/a//64H4JHD6x+CdV+ma3E+eax2+d13wfdMTNFp1YDoIKkKtDbbN7eexG5nk0L7cXjxgRGy2zqhvfXv2wOLb35NKdDSfnkfIFlDXUZvPl+H8jFRCzlJaXumFGXUfC9Z66OR0GyzuxSho2MXTAX9VvH94H9JTFCyiLhTq9RTsMjHQTO6GMuG4KXEAUoZ1bHw1J/mkNrxr+qhbGD/1tz3hSvjn2s3TYZvN2qADeX1MRiChKXKhLZij/nHp7ZFDJlBCyJl2+pjsk2r5ph/PVGHc6vTsz75bM7PONI8bJ99oEfmFNEhHxXhNJuHxN0Sfc51M+EBQAEBGtSdLwc3753Y5JoG+UPy478T9JRhMGwq2opLzUA0EFxCSjlZ34kc/Ln0igATB+delOVcXvuYxG7CxH++B80GZCILiMJui7fHrpDgAzEkHzcEMnbl/MO/Gc3+tSCeWDOB5kEkq/16V5uzqbTS3+RvO14mFvsBZ701CxMHrJ17qrAmG7Fga9rpZ9ziV5u5rPri0+i6MgphFJqBZehDCNCED+2uK3inY4m7Us8QlNUiVtv+MDIpSkyid1Vyva4dVXri0+i9M1Y13eDhL033aeP9ytoI+rcUkR308m3784UND3pWjjCdN54wsHGkONFyF7Pknu9wmjmzC9loT8DCf//dF9PWE2LaD/0bYwPhKScCyWmoQ0IfBRASO9X9sGfQDybUu54Cp3lZPvtbf62Gr/A1eeIn0DEMBeAAAAAElFTkSuQmCC', ('cloud-arrow-down', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADaElEQVR4nOWWQYgcRRSGv1c9u9vVEEQCQdEkinhXckgkaPAuKiQoxEPwHoSAIAYEUXKRXES9BvFgsuDF4M2DIEIkiiCCCCIa9JBLYBd1urLZqd9DV83UdHpmExJP+aHppuuv979Xr96rgnsNdos8l54SMT3/CwyoloxX3LrzNxleBEeKqK7rfcBTwGOAgN+ASyGEP/vcOxV2QGya5kFJ7wIvmdmuPCgJ4G9g3czeGo/HV+miF7OUCJjcjnAWfULS52a2LwlNkrE8rzIzJP1hZi+Ox+Mfl9jXooFSlKZp9sQYvzezh4AbwGiAK2DbzFZijH+Z2SFgr6RnEvdSCOHrQmdOvG+sAibe+3Nm9qqkG8DKQCQwW0YDnKSrZvaAWWdSEpIurq2tndjc3NzsR14KOyB67x8GfgXWFjjX/SwEksHM2y44oxjjFyGE59P4dAOWtemS50fMrE6kIVElwU8lne//p0vLCKgkbZvZc3VdP53sTUuzFK6AaGZ7eoZKZGeutG37Stu2x4ErDOQwO21mAnLep4G44n29aZongRfUrV+/U5X4Nzlape9lMDPbSI7NRVwBsa7r05K+A470nMoQsxzlhhELXuTmqF3aZPcDu4Drme+ASV3XbzjnzjDbAEO5NbrcDXWoyHDJOUBm9o73/qe6rk8kbuWapjlgZmckTQpyP1IkXZN02cxcLzKZmZN0WdK1ck7hcAT2O+c+9t6fAiZO0uvM1n4or9nI0RDCwRjjR5J2Twel3THGD0MIB4GjA8LZbkzBnfXeHxpJejbtvGWbCWA/QAjhZNM0P5Dq3Dn35ng8Ppc4jyyZ7+iajpN02rz3kx1ExazhH2/b9rMhkvf+GHA+2ZornZ4tJG04up22DNnICnDBe5+XczU9pH8XmJ3Pi049oyuv+5ykX5gvlUUTcumsJ6EtYCt9r6exsnUOQYAkbZj3/jXgfboeO1oWeiE+AU4mkQ9SpGVNL8KErpVeNKCu6/ob59wBSVt0S7qT17bkkFgmmjmHR0CQ9LKkL83s0WRoe+F0sp7KLraTaHlxONW27bfG/DXnPeBYOp3uKiT9LuntEMInQJU9nV7WVldXHx+NRodjjHslVWYmSbd9k8zzzKw1s5/btv0K+KfUmnLZeXPcKaan06LL3t12IJfr0Bl/j+A/+uR3GaWuIeIAAAAASUVORK5CYII=', ('cloud-arrow-down', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAE5UlEQVR4nOWW34td1RXHP9+1z7nn3puEYEWrmMydqMWHvihSVKRO+tSSTqowZor2wX9ACoJQKkiMYh+KDy22r6UoVB0baibpPNQHk1IQrAil0CclM9hCIaiZzK9zzj17Lx9u5s6ve9NI9ckF52mvfb7r+10/9oKvm+l6nPwkxlEMpgA4zwWOnifpFOkricod+Rxh7Pkcwf36gt9t2difnsQkEhD97dsnYkwPNH2/A/As00dB4V394KOPh75fkP3IaN0HoKunJ25t7bMXBLNZYQeG3gmaKq1gvFEt+7P7Z5f+63METuCcnzIALl1wzRKvG3gz+tU/9e5ud3UmdMJEfyWSnIi7g0AoiJAdCMQyLZaVP7L/+OI/RhAQgIRfE9hPYgBr3+nd3DK9nxd2W7ke+5Iy7fZ13PGm3Q15v0z/7qfm/jyEwyY9lBwReLf1/cW/bgawG3xnjr+NNEssz+kX+X67rbyc+mbKx2iVhKxaT6nIdchT9r6cW8J+IySggXrhyHzeSU/A0vJucNsh8SzRF+48JHisv5JcNr74iq6FomtBwsq+e57rluRQLcemWolNtZGa/KD9qF7lVQCe26nYEJijmDtWU0+1utZOibRb3kGEuGWiv57+UK2l1ywTBtR9dwBJ2eAjVJ/GptUN0xtnDn1Xp0jbW3MLeOPOIJG80c2DY99TEA4pb0kppqXW9OJP2scXH08xLeUtib0FJHAIuJk95I64aWpIJBvKfOzDqlro3RPMHo6VO5IxwiTAteYnBuHVrjWNHSGDDnCFyxLuC/8JQANgPkfQKVJ5tvdMyOzvITDVVI62qzHg7/hwSBhvkniTNFTNSe57WFuqnZD5DZfeuuuAjn1YuQ/8bVDFkz8rvpG9GPuusvQk7cqtQ55JRVvZNvDt56loK8uznU0jYf3SPTc9f0On/uf62cknpEGube3cxL0WeLG/HKM7mPYytVw00T+pqvQeHRnbmTlOW1ZV6b0m+ieWi+3MJVTVngx6nYP2+3K+95RmiRawp/OWhRTZI+/VNLkE0ZhpTy/dV11Jv3X5jfhACZffWK+l37Snl+6Lxow0uLPjF8Kq2lOzlmLI9VJ9pnd/Bv69VCdHI0A3E2UQanoA7enFJ6uzvQ843ysA5Py8OLb4O4DQZ9JGjxtMWIzEoiMrG39G5dnJqGuAuuMW5CHzWK7r8X2PXPzjKL+1tyYeLTr2WoqyFF176uSqQJlBk7hsQGXXeFElFKMrNsqLLq+X80dmAHyOls/RAijnJ2aKbng9RYVxoDBorpgQcFD1uckP8pburmr3kTneYp4sIMuUmj4/bv/w4mmA8s9HZrKcN1LjliJ+LfUADwYx8ZnK+cmfFgfs19VqaqTxs3kTPAQZ5tFrfzIKZbleJinE6Ol/gOJOLLoW6o04L3+n165W+FtxMNxbXYk1Uj5yRm9ddjOUdwYY/Y1ESvg4eYf3IJohCeraHxTAxsLhOzLL3s66dqS+EnGnYe/bfdUE8q0pJmzQcOP8AaRWS0EdUX0Wn2o/vPQrDTeO0xO3Fvvsl7gezdpqM+jH/98cSJAav1hVzXPd4x+/4nMEwc5lzf9y+7dijA82jQ4LDy653L9wCJv3QtCGB/3r0+XVd745e2l1c5/bcnS0OcC/Ktv+Ho9c9rYv71+KXbrgnCCNWvq+PvY5zw1to76zqRUAAAAASUVORK5CYII=', ('plus', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAA7klEQVR4nO2XUWrDMAxAX7RSoWMMsqstsMO0X+3HTtbSws6hQN1+1IakdGN1sDNYHwhCbPxsEzky5CMxqiLfPJdHVVtVbWv5XgDMrDMzj9EN24piZnszO8fY5YyxyHSfY2STKwZopoirp8NTPLu4ZC6Oxr4VnwqKR2OnlBAgqOq7iHwAyzuTGvIa+wD0wNcPfQPQhxC27v6ZXM1A2orI4fGF/J4Qwpu7HwGZ7eNacN0KcfejqnYFt3qTVhvfPY6Z7ab+JP5fOv2Zk+spLsaUCmSW0qehcumTcnHF9cTqgfVNW1lqF/SJ+a4wTLy0XQAHqT+wc+Mu9AAAAABJRU5ErkJggg==', ('plus', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAABX0lEQVR4nO2XX0rDQBDGv9kkG+IZCo1Q/xym4ptHaMFLBC+gT/ZBb+BbMFcpWBSs4B3SbpIdH9pIWmwxU5IK9nsa2Jn9LcPO7CwgFEdQHEFJ48XQn+xWlMadXhp3etL4WqflJzgAYJJwqAN3rAN3bJJwWF37raiOc6n5c3eiA3UKAGZmJ37/47zuHq4EDAIjB4tidwIv4KJslWr3Rh7AewfXrcU6Wt97BUxXKJoCr+9NwKLf0g2sScKB49O1NaytZbWpYBg4VkQaACyzIeB9k6NSZJUmY+Y8CvrTh5JFpZHGnZ7nua+OR0CBrT0tyxm8bB9EgOducWYADlBkjCzLT4LLzzeOoFq9XPOKvZLqNA4H+qiZVOczvvcvpo/fqRadPOm+aE+dAYDJZI/E/yunv9G5DuAmJZ9AeB+jD4PgLttLLgOLxlsiui0sm8KysZbuqmuNa9eBXqS9fmF2/bR9AStUoDgHMrlhAAAAAElFTkSuQmCC', ('magnifying-glass', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAEPElEQVR4nLWWTahVVRTH//99ru+sdZ6+a/ahiX1igYNqVFhBSZNETJCgwoFQDhsIUYOaNxUkHFhgH7OgGgRak76tBkUNmqmZmBDRIJ9yved+nL0a3LWf+9137/sIXHDY55y91v7ttfbeay9iqRQAGgAoy/Jeks+SfNrMdpC8DUDLzOYBXAghfNc0zce9Xu/rcduVhJOgqrrVzN4AcIDkTVl/BGCuB5IwMwD4Ksb4Zq/X+yIb01YLbgEYVlW1N8b4Tghhiw/ad1Axwb4PoEUyuO6Rbrf7atY/FZ7ABYCmLMsXQwgnskFnMq8uALgEYGBmt5LcTlKyybVIhhjjJ3VdP59FZyq8AICZmZk9VVWZqjaq2ldVU9WBiBxX1Z0AJJ9wWZb3qOphVf3DdYeq2vMx3s3HniZhdnZ2s4j8k2BufEZEHh3X9WdB2u32xrIs33Obgar2q6oyETm4IlxEjrlhz+HnVHWbd7cclu8H+r/WhDH6qhpF5K92u73Rdcc3MSAid6nqVQ/x0OEPe/e65UKVRaEAQBH50SeeQn44m/wSoxcArAcwJFmY2fvdbvcnhw5WAY7eGoDXvA02kgPu7ZKzHUjuduXCzIzk264cx5WXkQZAqOv6tJn9mjwk+aCI3JEmswhsZjscVAC42O12f3PFtYCRBib5JUlgFC0piuJ+71+0zoHkzRnkIoCeKy2beZaRc95GkmiaZvNEMEaeJshwktJaJMbYH/s18TgFM7uaOs3sFqx9fXMhydvTu5mB5Lx/L4pgwCgVAoCR3C4i23D9nK5FUnrc6d8tABZCOD8NfNrf+ySV5H5M2IUrSABgqrqV5C4bJfACwMVOp3N2GvhD/9lyg1cwOtdxDfAWgGhmr5Pc4E7AzE4CqLF4Hy0IVfXblDK9/SCb2HKJPsCzW1VVe7Ps16iqzc7OPpDpLRUReSJL8gNVNRE5lkHpXuXPwoRUdZ+qdlQ1pktGRI5699SJFw4/kiX5ob+fLsvyqWmGZVneLSJHPT+nK7VR1ViW5W5Xm5jv080RAJiIfBRC2G9mg8xLmNnPJL8BcDbG2Ce5DcAjJHeRXO97o8H1tSSAy2b2TF3X3/s4w3Fw3haqepzkS+Nlj6fBBfF+YJTpyqxSQTaJeTPbU9f1D+PwtOgLmavb7R5qmuYQgD9JzuB6cumbWc/MajPr+eAgWQKIMca3SO4FcMVtBgDaJE+JyGMOXbgex1NjCn2cm5vbNBgMDgJ4DsBDAKrkdebZ72b2eQjhxLVr134BABF5nOQpAHMOXzfJ82k5eVF9LCJ3mtl9JLdgVNRdDiGc73Q6ZzzUySYAGDj8JIB2Br/i8LTmUyVtrpUujARM0kqeq+q87/ZUPM6nOm61t1CqufJiPX/GpQVgOCnsZvYvgH3/+/pbheTwzwBsyOB/30jwOPxTAJv8//idfcPgEJEnReSSV7Qv/wdWzMAOCGZ78QAAAABJRU5ErkJggg==', ('magnifying-glass', False): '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', ('gamepad', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADK0lEQVR4nO2Wz2sdVRTHP987N8ncV/QRFIrgb+xCieii7SpZuHKhRRR1705TROs/oihid3Wtu0C7qItidlpBUckmUlCkq0JIQmbyhpl7XLw7ZN40eelrpKt+4cLlnjPne+75NRce4gFBJ5QfB5v1gyytk+JIO/0bOSB25cPhcBhjnMkJ51yzvb29zeSNJ2x3iTOgARgMBm+Y2ftmdhZ4/Civp6AB7kj6RdJ3RVFc7XOoezAYDF4xs68krQCYzZyiCUhj82a27pz7eG9v7/eWSx3S183se+CR1qvk2P0WWEzLJY5dSe8WRXEdyAQwNze35L3/CRgANeA7BlonZgl3SwjjPDfJ5l7TNOerqtpwQOa9/0bSYaQt4SykBjgz2wFuMY6YB2pJp7Isuww4F0K4ACybWetV18sRsApcTPuG6b0ZAczsNzN7tSzLF4FLHWcaYCWEcEF5nq9JejN9lHUMOOCfsiyfAQgh/A08zWQY+6gl+aZpPhiNRt+2Nw0h3AKeYxzRzMzWPHA2haNrTMBmWj55/Ge69QtTbtwAOOdebh3J8/wpM1uUZIlDwDmFEOrOTZu0v1iW5eWkWCeZB2II4UNJX6ewTeS+0z6Y2ReSNs3sI0lLvUjV/UKahja3/fZqz2OM8UtJm8Cqc+7Tns5EepTn+W1JTyShOop/AZtlWb4FWAhhDTjDONRd8lqSjzF+vr+//xlACOFJM/tV0pCDPm7tysxuO+BmOujOaEskS4xD3aT9GY6oajP7I219WZb/StoF5npOxvT9TSfpyiHhUyI7HUJYDSGsAqfT2V0/FjMzSZ8sLCw8D2QhhEvAs9zdAQIk6YqS4g1JK2Z22AC5F7Qh3JV0h3Hr9FFL8ma2XpblawKYn59/Kcuyn4FT3P/I7I/JiTrgsJFZVdWGpHeA3aTQJOXWmEvGpi0l/Xa6RQ7qwwM7Mca3q6raAJxLgqwoiuvOuWVgXVImyXPQ8Pe62gp2gJPkJWXAj8655dFo9EOSx2kPgffM7BzwGLPnvWbyIXCtz3Hs02dxcfHRup5p0OC9r7e2tnaY8vQ5Cg/8sTer/Dic7O30EP8H/gNkRFO6pEAxTQAAAABJRU5ErkJggg==', ('gamepad', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAEbklEQVR4nO1Wy45VVRBdq/Z53O7LI0YmJphuEAbG9jEAR2IkMSE2EB5R5jriERLlBwgfoKJE4RuuMUQQTNQEZGYw0YAyaQI0IgmBiTTdfc85e9dy0H2b27whysidnOScfXbVqlpVu6qA/9dTWnzQTwGEnlwz8ZjS6iCog/CEkI+kZ57H2gvjPvjct0CcHFqM2ISbE48GtmghgCxPeGv8b/bxdafuOWB1ELgNCQD0w/L17trmrlVKWCIg6E4r7+Xh7BkCCcQNZvwFzk7+zoVjd2Kwf+PW18OvthbgQMhtDQigEeR43EjNxNcAFAQcSLVOTVfYvXDTxTM9LPZepg8Pr8vb+CpktrCa9CQIJAk91NH7gTskF2ittoUYfSLeSu8ObP3z+04HgQAwcXTpSKvIfzZgsKk9ksz66OtR88jJJsGzAAuB6NYSpFSWliVpMrm/3hq9fM7UQSgQDmYFB5ta80BJoBy0UA5a4CP6LUFli5aSbtaNLrQKMmTMqkoxK62NyEMSzGJ7aGPRsjfqSU8ksp4wiMSAqummnd2ptIsBFYgk3T/iEjwvidjoNy/0WjE8+GKT/CMLlBmsnvRUDtia6tjwRouOD0BqnjZCRdtCanStGB0/OLBh/EuPula0LTykpLiVpDf6bGDd5Yu4fs6L0fH9sdaloqBJEkhRej8zcpU3TgDWo9cd9K6PkRzTCWS4DtXg7971SsIKM0D3hFeCBAS+DABcizh1+IXnLUvPxCiBNG+cIFez++1w7CWOgFQOWOhOp12t0+OHABj3IQKA9iID4M3qoe35QPiimvbUn3AkkA8aetewO639MI0FcEdecKSq5Zx1TkLM7jIat7Wd7N98CcIfQHIx7/cREAHA4PWUf+6usUDubC0JH6IrIApVJZEzoD0jWR0dvppleK5JEAHOUq28wPnYYKxoX9qE61A9OHwky7GyqbHCDHNJISGWCyyrp/zTcv2lPQAweXzF0oLxVwKLY4LNMSooz8CYcNVAnbbcBMzUUc3UPVlpKyGNcC3iTJnTiJW2EoTuiq8BnnQWAHQCWXv0/JUUMRECc/RXWsItN7l0mt0jQ5vLATtcV0ros4wGt4AYo/YEAMz4iSdkchjZV+NnrhBT9DPJtbVlxV+NNzutsI9TLQG3KZbgZYtWTWkz1UGoBodOlO2wprrlsXeX5xJmYEaumfb7ZPJs0SjJqvYJijeKksuaRvPO90JS3Uqnyg3ja43bkErT9lj5ZF4wkxT7DqOa8lRNebof6KyBrGp5ZlxYFFzWraT5oIp5waypfLJO2kHCrdNB4Ojlc3EqbRU1UbZDJiFJigIcgkEwCXrQA4ExwatGyQgJcElRQirbIRN1M1Vpy6LNl89JsHltceKbZa+0ShzIcr6JAKD+F9piAlKjn9J0s7vccuXsXFuco6OvSTffLV9v1HspaTWgZyVmjzUIUJHkDdjsIDB64fidGA8ffX5cvgjoZo81+qAV8faFmw8afe5t+dMe9u4SfNrj7f/rv1j/AKSYrmy1XNSdAAAAAElFTkSuQmCC', ('trash-can', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAChklEQVR4nO2Xv2sUURDHPzObsC8EghDhmkNNGv8AW/8AtROCra0WgqTRIlb2Kgpiay0GKzu1sAv+CWL8BUe6QzhuX8y+sdj3cnubvR9qxCbfZrl5M9/vzLydt++EERQItGPRObctIldqvnUEADN7XRTFVeBgAs+hhtStzrmzIYS8ZsqAUlWvqep9MwstoofiIqIhhK0QwosUe6io6oui+JJ+SyQy59xDEbkJLDYTqlU1SXSWjwE/zexpURSbgAhAnufnVHU3BoYobI3AtmTa0PRNXApoCGHNe/95ARDvfd85911Vu3NU9ccws2/e+z4gCzGjflmWl4EbIrISbfNWOFOv0rQfZVk+A/r8w+JmIlWlAHmer6vqdX5vT2fBAAkhPPfef4q2sFBLoATWRWTrmASbeA98pBozFhqL+2Z2wPhYBEZvZb0LaUazms0YTUU9XoH9ulBTWKJtnpltxk5C4hrbumnkpVRj/g7YMLNejQgzu2tmdxq2HrABvI2xJRMwTTgdINvD4fAlsBPJBNjvdruPOp3OY6oWSlzbib6vGhxHMLNdZuao9nHMt9frnZrAl5lZHhOZiHn2yahaNpa9iLS1sdW3Df/tBDkRPhE+ET42zHOASOPZtM/jewQzKxaRdEceuyuraqmqzdProBEzEW0VN4+705Fs1czSeua9X4kJZNEmIrJaj5nCOS4sIvWrbRaFbjvnLgEXklulp2+SH9VlDuCic+4DcD7+Tt92idwjrdrTlpeXOyGEXcAxunX8DcrIUajq2mAw2EtaidiAbDAY7JnZvfhxra+1/acKU+yptZmIiJltRdG0LUfePgXC0tLSLWATOMOfVx2Ar8CD4XD4JHGnxV9jZ/q0LLIFIAAAAABJRU5ErkJggg==', ('trash-can', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADuElEQVR4nO2XO4xUZRTHf//v++69M5AgARMbDQsWFhobKxMbEwsjIiEh29pqQ4yNFpgNsfYRC6Ol7RoIEaKNj8LChFBaKruLJoiNvPc+z7G4M7Mzu7OLROj238x9nHP+5/HNOeeKEXyJoDMYc3D5S7Lnn1o4p6DXrHWAsEnEQhLe+rfZ3tUTepl2np1pDk2/uHdx4dCwUFHVY0mLKHR03WKxP31Y3TSTtpD2oo4Vj4XQ3OpOm8LXE12gyGG98mrP66trY3m5EwAvLxz6JB+Gt5vKs6BZh7IoqtZNWyOdJQcrkkLT+Ww6HM8KNW3ln+dHV98FJID17w4tDEJYaVq3zjAJCSba7u59dmb8mU8NLklTT+SOx0DIkkJ5zw4PT6ytJnd04zw3QrI/8wPpyaz2cF/7DwoHclH/0/5Rwg13pHHBqwtHnksDe8sa7es6F3pI9I7HKA+Z32rL8EVx7MqvvrRzyR4pBP0xB+DFp4+Q7M26NH+YEeeDINrwFb/8fgVAZ7AEwLNIi3TNN92RdCCezuN9zq/YOHrT1/NgwF7R/tX9nJ3hN18mAqRZg15zs2ur0o0xtTAcH91PZ6Eb/caZ+MAQwieuW9EqIK+n5DYTI6QE9I3CIc8EmbDKaVufUOfDkADqdZtQpiRCIWicuu5l3TGkgHymdNsm1KFLQ1HV/lN1pz3ZtH4tZsIdi7mo1u39prT3Yj56lom282vVenuybvzHNBS+kZUt2L6S7h5yEbBzgzeunhV+KRYCUFdbXYT0afa3f9bVVgOKhcD90uDo1bOGnQ+5oG88c5G2ezEO28TAl4m1b8g6QNPt50DAp+eKk3yZWEGx44HbMeKJMbkW6dAmU8o6lM2mUvSyrvvQ/hfiR4Rd4l3iXeKHhp07FzBp7r5pPifr72cXYs3o/C9iVzsyOdmV3YE7eQfgw2bao3ZG5wGJZ9qd0OP9hQ6OovOYFMvs7j6AmBStxUdT+OCMzjY2txC7yUYpdUmxvWs4vFNeXHgVeKHpZ68khZDxw1gO3Pu5rJfKiwuXgWfau4ak5I7hyE0zRel3LkcS7t8ffqIqfSVFBk2LBxFCgJSLupxy2iHP+wSPB/4Y+UB0tdPZaKZHQttSFqbDOr5yfcwV+hBwXybqlZXruH8Q9wTlScGBzvBq3bccoapxqxq3zSthte7WWp/aLCrGPUEh+GkdX7nuy0SNptzk76RFOl8iDI6tfVTetlMWWBWYQPO+lwRh3kooEUafHGbBV8vbdio/uvaxLxG0uLGR/Av9d8/jD5NsMAAAAABJRU5ErkJggg==', ('file-export', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADMElEQVR4nK2XPYjUQBTH///Z7G4Sl9MVDiwsrziwUhBEEETQYrWxtrK3EBFBLKwVBAs7Oy0VBL8FwUrhOhEFO1EP1hP09G43s5c48ywy2cve7UcSHXhsNvPm/d57efMyAQCi2lAV1wF5aBAEhwDsBSBj9EREPJKftdZL7XZ75+rq6m8Ht5XAc3Nzu+M4vkuyQ04OniSMMc8Gg0EnCII7AO5prR8B8AD8KQtWSZLcItkBYERkkmyIiCHZc+HvBnDf9/3DDuqVBgM4DcC469o0ERHlou+TbJB86vv+kSpwBcB3hgsXmYh4SGthjuSTKvCqlWmdDADsIPkwl/ZCNsuCBWl2WiRrJAMAiuQukq/DMDzldGbaLZqa7DE0ARiSV621t+FqQ0QMgIYxZoDx23G7wSAIiihmOj0AZ7TWLwEkW+aySE0ReFHwqBcivzBajAKAJH/U6/WDa2trP3PzNWzWxHCU3X+ClLBrgkMQka0OZc1lpMuVLS46kS1i3W+S05VWqzXv+/6FRqOx6HSGgVbdTpwiw2GMua6UuqGUehWG4X7k9noZsHULp4mx1taccY/kGwAguUdEXoRheCCDlwErkt4EqZP0ALQXFxdXM0eiKLptjDkLoA9g3sH3A/hTpKoFaQq/AFhy/XrbGpICIFZKPbPWxgAgIkop1ROR8wCOId3z30menAXO5gbW2n0bGxufpnm4sLDQXF5e/q2Uao4YkSHCOvivoqmukdzrrsetIQCsrKy0APTcthL3C6Q9PR/ItzKp1iLycYoOSPZF5IpSqp85kyRJ7HneTQBHSSpr7TuSnUqda6KHIlG73Z7vdrtRdi8IgmsALiLN1AeSx6Mo6pbpXFmzmDRHAP319fUdcKn1ff8KyUsu3e9JnoiiqAugVga8rUGMASuSw76ctVYReauU6mRQAOafjqizHNVaXwZwqtlsHstDgQqHtFljy0sijqLoSeZIBgXSBz5AwXfoNJ6zkfR6vX7uPrF5nhuxrwA8wOY701QU645CjwFoZy8rxrFBefV6/VwcxztnHeinhps2iueNRuOS1rrQ10XRT5hZNr5qrZdy/4udu0qC/outv6MllLDAmPhEAAAAAElFTkSuQmCC', ('file-export', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAEWUlEQVR4nKWXTWhdRRTH/+fM3PuSvJc0LfiBtk1Rd7qpIBRBmrioEotaitmI4K4bF10VpIvoUkFQ7M6lu6hEbJrWD0y6sNCFKGKluNA2TWkp2rT2fd2POX8X773mmb409z0PHAbunTu/uWfO+c8MSIigfyOhA3x217wICADpNxP7LOFOEITbSBF6J94CLscHL52/OffYNpE/bnMWKu/CBgLzzM4dWfCfRk6nUQbQ6/cNwJgiu56fBjA9Ug4fN+d3fSaHrpzkErxMIe8XrEnmT0RjbjqpW0jqFpLavZ42LEHVgqpUAUBMdvjt0ef1+d3PyhRyLsH3DRbBofxOCBCoAK6Xo+OkAgCVNecljod0sX5y13ODwBXAkBmc9A5yT6OJR0IaMRbH7lR9vn/4YJkpMCgsBDRpUo5H/Fd3wz5bbMx+weQcnBAVlNUNDeuwj0TdiI4Pld0PzVO7D+IdsAi8UGjYXgYjSzKDkJ6UWdyxT5KmBZCKqoRSRWJH1xQBWWBMSRb2bNmPBFUBKKpCed2PZ98hWc2Wl4HJJ1s6gAsgJvcrJs+Gjjb8b3Abjsi3Uj/NeYtkVzIKIwfJib8btfyZ8ZnVm2Q7WZf3OyyftY1CUzgLRYAsb0Ux8jIuXUVAAuoFSA3iTbq+IXA2B4CNKtdX7Umb1plAlzFq5UHWDeXiEw+ESngjv2WL8vLli0tL8FNtlRuonEQg3Q6st939kpC/70b9By6WpeqXE3unumq9MJiAkchB5NzgglYLICiD4xI8l+BF7RzWAryTh0tD8nX1i91Pd4SmaFajFAsQbyJuBBAJktshK129VJYj6yFPFibedLGecEA5kH81GzxQefXyT1uCSTCKRfLMVgCcB6HYUC5mQBwpQ2Ca0047cWnrBZWqVUE46iJ9XgENgTdIfem+yUWATgELbFjg5PArK3/er//vH6E08fie2/GolpCzVQoKWEOQZ0RGWCmWB9PMvt1yjY0ABI7qdgKtsugRFQGAh3Y9UgFQtbohqRuzhiGrGfKAZvuYQ3GAANcLhdp7kRDYIHGxZycBIwVyYy3QjjtKTbQ1GYpPQftQvUz6SDRP7Zc0z6e3rGMRSJ4TzmHYx7K39+wAeAHqVl+7mv/46JFr9c6rZGHiPY100nvRPLMLSd1erBxevVZIQESAEMDQ2FT/GTkIiNrodpZJNFvQPcfjbe4YEkNI7dekbgcqh1eucQ6ucB23xUJ7ObDe0quJoOPjGBLkKX9udkFlBqHvs1JRIyG4MPJ2fqP5fc3s3PjhlbW5NhToU6uLmPj1XUue+i0FcKozEZEWFGhJZlMVgdh6D92cBooikMhGm67WeUxAOAfXhv5nfCUx70edA2EEwiAOwjCmDuCCzKw2OAcnAgpAmUHPg4EvRflb6T/YVhrR6Xv3lwJGACSytXCmKTzGWShe2/p2cReTLk7ss7DJFWYzCwAEorFeiV+4dL49D5EiyzbopW2jCdals4j9Cwp2eVr3njSNAAAAAElFTkSuQmCC', ('power-off', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAEYklEQVR4nK2XW49URRDHf9UzO6drhnVAowbxfokPGoNvSohPauJ6TXz1AtGoQQxfhQcvMYia8BGUhBCfBDQRTdyAgagPRlCjLpddXM7hzMwpH6bOTjPMrAuxks3p7er6/+vSXd0DVycNAFV9Nsa4EGNcaLfbz6S6/0PCBDABiDF+p6qmqhZj/DbVjTkZpoE3p8w3gMGEeQMQkdlkfF2qS6S2n4g1yaMADLIsuyfG+Ggyn0Y08P9lDHRljao+kmXZ3a6/gmd8oglUWZZtDyHMhxC+UtW9vi4lXm0cVPVjEfk6hDCfZdk2oGJ6dof1zLJse7vdNq9h37+bUhJVPVnXWFVPjuluTW3b7bbFGF9NOdKIAzCIMW4JIewxswoogYaZHc3zfMHXjNcxFQNCnucLZnbUSUozq0Rkr5dtJe1pCjsi8imjzdACjgEvApdWIRyXwm1+cIwB0BCRT4B2nZ36yFQxxp0icp9H2jSz34G5oihOuYPVGkgrIBRFccrM5szsD4a1LUXk/hjjTl/TCEAfWAfsMjOrsxBCeCPP89NuuBbSlLxZFMWvIvImvuEce5dz9QOAqj4ZQtgI9ESkCRy8ePHififtXwVpLX2gmef5Z8AXjtkLIdyiqk/AaHPNcfnGeY8rO9G1iDgWjm/ONUyrmW02MwFaVVWdbbVah3zRpO61VhkANjMz82VVVeeBzMzEzB4GJHS73fXAxsTgx8XFxXPu7bTjY1PG42tkaWnpLPBTMr+x2+12Q1mWHRFZlygW/Du1wTM6cgNWv5VqjL/rCRFZV5Zlp1aIT64WwQqQmZ1xwoaP/8vRFFMACa1W6x8zu+CAADf6gqlHSETeAY4Ah0MIO1chrDFqTMxsKcZ4AYAY49Hkfj3T7XY3JN5dqwjA7OzsDTHGcwn+N+DpEZF5ETGgDCFcX5blVjecVr+61QrTU9wApN/vPxZCWA9cEhETkXkSo88TIIC3Wb3WFaNzOa0ktX7HmLP76wUCdGKMp1W1UtWeX2dPu37qPbqKzACo6nOe4p6qVjHG00CH5JJYBnbLcFtXgFVVtSfGeBvD9jdzlaS9GOPtZvahR1059m7natQRh6GDesI9LP17LMZ4hwM2/G/ShpNET5Zld6rq8TGsE4BSX0KMapkD2zzCBtADHgSOqOrzjBqGjRMxaq8DVX1BRA4DDzhGwzG3OweApd43GL5CXgoh7PMz3WOU5gPARyGEQ8vLy3+l4XY6nZuqqtoKvA485dM9oCkiUlXVK0VR7CN5cY6nrQn0Y4wvi8heJy0ZviAaZoaZnQN+Bv50m5uBe0Vkg4hgZnVmWkDPzF5z0suu2En1qsm3iMgHIvJQEr054CQp/dtyB46b2VtFURwZJ51GTJKS6E+iHcBdDjjRINH9YmbvF0XxLsOaTnzQr9YS03dWR1UfN7M5YDOwyX9N4H3+N+B7ETmQ5/lBhkdmHGPNxLW+3pUr0u1215dl2QFotVrLi4uL58fsmoxOwET5F886p3/TxpRxAAAAAElFTkSuQmCC', ('power-off', False): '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', ('file-import', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADYklEQVR4nLWXu28dRRSHv9/s2jtjR4iAoEiBFUIqGjpTRCmQApIlkBCPIBNokZAo4B+AgoKeAok6SNCFIljh1fCQwAiJgBQh0dFS4MLZe3N351DsbHZ9vff62jf8pNE+NGe+OXPOmdkVs6V0DWtrax/EGLclPdB7P61KUm5mV8uyfC2E8CawW5blLpADVb+zOwIs7/1V4C1JD86BHpqwmT0m6Zr3fiNBs0XAGRCLorjknHvezCrAFoB2Azu3B5yR9E1RFI8CNY3nc8ECyLJsswdcxNu7MrM82Z5zzn1dFMU5ep7PW2rMzB0XOCUBI+Csc+6rBK+BfC54SUW6hGrhO977R4Aqn223lASckpTTiytw3sxueu+3/g9wBEzSlzHG2+m5DVktyQNP3EuwMzMDLqyvrz+8v79/A7gxq/M9BdNk8dkY488hhO9pvBwqw7gsOKar0ZRJC9qQtDHPcFlwvyr6sYxmFodNDhseRxHAzD4ys4tm9rkkR1c+jsapme0kHlsaeH80Gr0NjIEfQgifSHrFzCbAylGDtEvjZrTWu36z5FlRFMXr7ThlWb5qZp9KWgEmi4BtYPA7dInjgNWpCeVAnmXZxyGEN9JEVJbldg9ezwPnAKurq+c5GO+sKIq6qirM7M80SDZlm8qWd7z3t0aj0XfJ8+0QgiRdNrMhuwbsvb8u6VJ6VmpVXdc58H5Zlo8zcJBzsEZ9urfk+ZUQwkPAUzMmjZO0JWkltVxSJqmQ1HauaRKonmpV734/9Y00iVUBP0nNN8GQxwohvGRmL9MlGoA552RmN4HfmL0DVWZ2qq7r3yeTyR80uXAnhPAkcB24v7eKh5ZrpkII7znn3k2xPCAzQxJm9leM8ZnxePw3MAkhbAI7wOk02UFGznDw78bUzOr06dOv+Qi4GOOvRVE8vbe392+a6KaZ7Ug6TbeTDSpnOO3Ve5/R7cXQbSBjM7vchwItdGY2t1rmC0RZlt0H4L2/QLe88SgonOyQaBOtiDF+4b3/UdIWsMYRy7ssuIUj6YykF1PytSFYSHPBkmq6rXNI7fHXnsWLyIA4a4YGUNf1Lp0XQ3Xc7tuLQitAZnZrnoGj+YX5zDn3wlAtn1C3Y4zPzouJAXE0Gl0BPjSzfzjmb8yUJmb2S4zxufF4/O1/38VftJI3gUoAAAAASUVORK5CYII=', ('file-import', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAEsUlEQVR4nLWXy2+VVRDAfzPfud93b2lLwNSIBu6lPBaycWFSYggIiRpRFqhU8LUzGhMX7twVEhbGP0DjniiWhEApNqCmvmJU1ERFTUzDS3ZoKLa9936Pc8bFBaGPW1rASc7m+2bO78ycMzPnCG3EDEGAoRWVrFR+S8WeCwXLAWmjXyRd6tIJf6C84/yL2XD1NVJ/Kn764ikbwMk+ihv1tR2YvQgDSEZyIO7U181zVzvoNBERAG+yVpfFR+rDtarso7BBopuCbZBI9hGKjbVH4m7dmY77IgTsptBpfK5EXXqvi/i0MbyqV/rxo6O4ecH0bGmt2tOHYGCILMDbaWBzTAQrqaxxkX4yfnjlmq1br3vePtSAmCkLCW87iZA0s6Yr6eolHdHH44dXrpF+vI3i5gXflgQCWAGBtBGaKrK6syMaqQ/1rpKtFP8L2AwJYp0sdS5ZEpWTpVrWkhAtd+si53/Ohlc95G4+zWKhFkSwxrFwkvGink2FgKIEkTDhfbmi5TwLD9wxsAjqm2aqsslO9N4tj505AZxop38nPdYiN0sSWZ2l/rtsuPZVaBWhWWmoYuG2wGaEq2feBCIRJE3NklirJFKdz/a2wElFlAAopA0LIqgIkuYWyCzMZ3tLp9qM4GIha9q7jZTNWSMcTbpVzVr1WEBFcPONRYPNMBeheWpTsbo3Onac/TL+/vxTRd0OJt3qgHwh86iB2AB64+DSJTW7Go3WPgajNQDznqKUSNL02UsAPLxF939z9vliMhyMu6PSQuDzlsP0WHVv3OMG7LJHohmqIlCC5mR4tfLkufdskIh+Qn689n6pS3enV4IXmd6RZoGbJ3vXUQ83hN1FSVfhs7rtibuj3dmE9zBzEjFVQSLTkPNy6YlzX3IIZRchPV79IFkSPZtNhTnsrhIaQ7XjkQ+PBAcYYoJgeUEUOfD72XxmQzyy1jE5Nq2R04McegfbNbiLSye/KK8QzAYwfkUSzr+Q99V6SmXZljXNyxxwVy7LdsoC/oav3iK6FCY8IngY8zMNrzt+CGAKQPYR/vhobbJ++1iaDoVvpdNtoxEMmb2jLsvodyH0e4+aXSsHWFzyAmCf9e5MJ71gc1wETAu3RDp9Pfsl2XHx9OnB++P1239Lp45WN0ZlfaWYsgAyZ6hvfrhWlAa47MHNUPVAt5L/VYyVQniMe3r+lAd/yKeO1PriioxEwrI0NdM2Fwg38y4EQOdax+NjRTYMTAafNkOByH9VzowQJ6LF3/mPccqjsvPCOFxg6sh9fXFFRhSWpU0Lqu0LlJN+Zu2fjd4nImM+PQa0UsKuHRAzLFLUF6Qht2dbUMiO1Pq0Q0bUWJZl5lXbpxLcYskEQExUtRugPrRyk1Za0DSzMF/+XpNFNwkRxAcsdpLk2EfpcPVrkO0qdKSpBZWFOXNL3UkFyTMjLsm9kugzRSOQNs3m29NFgUXF06rPs/8J5IUFcgsGkeqCb6MGhLlXeOlzA/BmpwAFwebKY1BabW5BUDOKuCxi8HtbAxtA2YBkSe3DeHn0dP6Pxxb1lpg5IcQVwRfU89TvaA++9mgbrSZZU9+O1Pb4fIHvp7lEyF3MT9lkeLOy88Kn/wLIkScOANTmsgAAAABJRU5ErkJggg==', ('floppy-disk', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADFklEQVR4nK2XzY7cRBSFv1MebJdp1LOARRiIFBCD5gnYhL8FEU8CC5AQ8A6wA7IBngIeAAmJQBawThbARCNAswLNCNTB3Z52XRYuZxzL7p/QR6p2d7uqzj3luqeu4WEk7AYutlGo992Ax9M0PXhUxiRJ7pdledoJIKwidkDI8/xDSe8Bz/SC2gb3ge9CCO8uFosTYA9YDhEnQO29f1/SJ2bW3rNOtNYfOCJAgJOEmf1e1/UbVVX90nIMDXgiz/NjSU9GEgdI2k50DDpEkseALvlDygWQpulhkiQ/d9QJOAG+76hdpVoNrx1Jein+V0el48rTND303pv3PsR2PJlMntpKbkSe518XRWHe+2Vs5r3/LU3Tw9jFPfjooI7re2s2m/0J5DRLtEnL4xxfxau1CiVdTZLkmyzLnov/u7FcU2zLLZvMbK83V2JmF5KuOuc+j8SjSd7m9LYYG7NnZgF43Xt/AIR+dC1CDGrbXHaShgyjXcG0rusJNM+m3wHAM+I4axDMLF3TZ3CpnTXJ+GaWZa/1glkFAXWWZdckvRPzeaVXDyk2YN859633/jj+3sS5DDgAJq2IbYi7kwh4YQ3hENr9sRJjm6slH1IauPR4aJzogc1uQrqKuCXvP9/QGXMSr9d6AW2EjaJrJ5bkzOxHM7teluVRWZZHZvaymf0kafTs/T/EgcaVjouiuDGfz28DC2Axn89/8N7fMLN7NIo3It+YOHr4zbOzs3+ArHMvOz8//xu4GfvslNiZGSGEu1x6eIsloBDCnU3yd1viIAlJVwbGOQBJV2LhsFPFipO/RZM6F1wehxeASXq723dXxImZBUmvFkXxxXQ63ScehdPpdL8oii8lvRJPoI1K5KHSZxWCJBdCOJV0G8DMrjvnno6k64RYXdcvVlX1a7sskzzP78Vir2sSQ6iBpC0E44Zq66sxLGk26F/z+fx5YObigJmkj6MJrCIl9jczq82stct1y7snyUn6CJgBSb+g/yAW9M/y6AV9Hwb8AXxWluWnLdfQK0wRX2F2RlxV1SnwLytKql29tK2d+z8ycD0DQKk9vgAAAABJRU5ErkJggg==', ('floppy-disk', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAEYElEQVR4nK1Xz29UZRQ953vfe29mqCBCYrDYAgENexJjgsokQggoEhb8CWiiCVFXrgobdaWy0b3LLsRQbGJc1J8LTdzpgmbCpFWEWGMU5tf7dY+LmYGWmU6npnf1knffd865795z3wNWhWYRYAtCM3CagRuVw/vJAkno9qePb9u5qzL5fwDjCACzJl/8/VafAC/D1gWW4EhYZ276bR/zoqXYCz4gtZmgQ5PEN1lib5RfWa4vzMBXLyMfyNMsAp5H0bk+/Wa803+ge4YsFyQI7LIloFFg6ldOoHNw4USAvF0sFy0eL52rL0oISBQDilc+3/XIdj9R86HbnWWSDK4UkShtUnQmJB0ZoCIuuzDPtdxq8fiOc/VFzcBzlXICQOeL/U9RugEAZlCpRKap6oK+Q0+tI9dVbRIhCtDhOHbPpKlgQlEqMSgKLed95b3qrgF20A0zyIeESTc76jy7/dSdlc1JBtL5fVd97M5mbSskIC67oMjtAXiv4fzqh0gUQYneGvp2+0t3VuoLKO3DYGMMj2nP6lInz/FZuA1nJYiE77StKJU5pYq+al+fquL0cl2X4PzQMwhKIL5Gzup4wFpYggB2TH51KzoiSNqWxTuCKburj0mclMDhQy6RHN3Jw/lCQ22D9HnDTEC1Obd3koSt4y40CQ6Lm5tlzcCJHDAMAjSDc2QUeD8BYC2//jyaoUzCcGHt7G0UvAwLgGgkXetOx8OKXdYyuZAn23PTxy5d6lrpRoACiGMo9OXUfjq9bokAjuHV/XGSAAkKQzLLJUI1E+Q2et9dchIxGUduIkkEDqFLAgY+XTpdXxzoahLMMokEo8gdGiXzAfVuFLmQpDJuoBYAho4TCQpQkmpQqWQgGXsGAJBkKiAJpEN3w20Iui4w0O1EYO37lWBx2XnLgDRXHQDCgPtdSCRtGTex0cZitwrU5Zn9WBiPRs4fjpw/nGR8Lk/1U1x2Thq+e4fFuorXgAIWxmSWWi1EeIKna3dX3f7+79kDJya22c9hxANZJuMYgsZTLJiLSBS8wlO1u4vzB+P+rcX5g/Fj52/+W+S44mISY6oet9QOuVDQfpXAQ43aff8+1KjlEugD/dJz9bHOHCuJgCEgZNgDADiw6rnetRF7EPRytwpYBGVC4HCBhHgEmRbgtQDPI8h6C+VVmaAxO3us5iIQZC1ZVAleyOb3fdJI9A6rS/8AgK5OP5rHeN/HwfNJy4wc7xP5PvAQq3gY3aVts6jiXquYvdyZm/4BABLwaFxyT6Rd0JEVlCBE3SXhASCuNP5Im5U/feh2Z13LW68SLmlaEYecROzOA4ASIWlaMUqphDyM6LLU/orDe7cBwGkWAasrDQnvuQnnopAjy08iSDIpaVqRNK1Iu74+srxRSO8mnIPju6yuNDSLYO0H/bXpt3zMi0WGJzdjf6NCgoIQv+WJPiqdWfqwjzXwC6NreyoolSeTTFsCHIcUOu1bPHO71ccYZLdFP23D4uGz/wPJXjgDtkgWuwAAAABJRU5ErkJggg==', ('stop', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAABCklEQVR4nO2XPU7EMBBG3wyFMXdgq5U4ElTQcyB6UnElJKrlECaNhwJbOEuybGSzKyR/UqQoI8/zz0TzGc4kORDTX+LHyIC4ZjJaCSw1u4DFFTnntsB1JfR9HMe3uYDMvF9575+AW8BVgkfgJYTwCHzwtfW2D1Ygeu+fReTezI4+mwMSEREzG0IID5lRghWIzrmtqr6mWbUsLokx3qRtVyDmIsqATQGshea8uVg3JWu/eq0BbEmT3C1/m1Xq4A7u4A7u4P8HbtEKlzTJncG5Ze34tictWmSZa1eyMjgCmhzCICIXxfeah5RrKN0H/DR7Alwms3fHiczeRH9tb+d0XkO/NGClVl1hTqJPcxNh+Wtl3EQAAAAASUVORK5CYII=', ('stop', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAABmElEQVR4nO2XPU7DQBCF36zXONACooIUScdFKBAtFAiocwnDJagJFS2IAnEHynRQBJAogLTB9u48CoeQkESCmB8h+Uludqz5ZtZj7VvgjySTAoxhsDo5/im1QDmAfupdEkLCFAIO5othyNEGJnbUvajVLdwy3JREC1jYO1m7uR4X7oP7VV0uzSW+chgEsmmNRFNvNgGvTFR5EmZpA1cPL9gHRcCPYCMCfTmrNqNFu5M+eyWnhL5LooVAkkd3XNlo774xAOTfknG+0D2t1U0g21nHexIiAlPkAYCs470JZLt7WquLQBnn6/kQ9abX2mwljMSoQkQKTjQAEYgqJJwRY5GtDLKGp5dSfHPHVgAgGM79bb/NV1WCS3AJLsEl+L+BhYWPwrEiAD+c2wIAWrkdcS68VXoaA6qCRc9kEjQGTBNSEd4Oskatz3n1KJq3u8mTZ6/WIsqtz7NrVtbbe4PWxw4VGMNA00bWAYIZ2Spq9pwyyTruJNK00bM8/UZ+1N46+LvZtfux9na0UELeDNl36MuG/tevML+lV70vtAAMbZ0aAAAAAElFTkSuQmCC', ('clock', True): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAADsklEQVR4nL2XT2ucVRTGf8+ZGX3fTCZCDQUxXagL0W3pRyipdqmVFhoiXYktRXd+A5fdmMaNom0QUbuNNF/BuBSsCwUbLVYqNJPhvWFm7nEx9828mWaSmdb6wMCd8957nnPun/NHjEcN6Kfxc1mWnZH0hrufBE5IagG4+zawJWnT3b8PIdwGHh6gYx80RmZAv9lsHu/1elfM7CLw0iFGVvFbjHGtXq9/0ul07ifyCPhhxOV/z7JsGfjYzF5wd9LCmOaoOrfyM0CSiDHeAz4KIdwYmfsIcTlWlmUrZvZeIuwlq0eNLLewNiL39K2eDFgNIVypkPo+smSt53n+taRz7t5LMuPxEIEoqe7u3xZFcT7xRMBLpQb0syy7nki7QH0MaWn5RvpVZVUYUHf3rqRzWZatMNgJKz2tJdKLZnYzkTbGeNEHau6+EUJYBMjzfAM4XX4bs64rqRFjXAohrAE1A+Ls7Ow8cM3d4yGLAVwSwC/JcnP3O0l2kNclakn3tVar9TwQDfB+v3/VzOYZ7P8kZ/pMmhvT+CgYEM1svtfrXSWd8Zy7X/LBFZ70IvmY8aHkPsAlYM5SRHqR4Tt8WjAGR7WQ5/miSTrLMAA8bZQ8Zy3F3mokmhblWU8CAXL3kwYsVISTYm+uu8+S4sAU6xaszDJTEncTWQ1Yc/ffJT3L0d4LQNLctJdJ7o6kVxJBf3d3d8PMTrn7l5LKEHuk9+bu7TSe5HKVKe5Mnuc3ms3mcYBOp3O/KIp33f1t4K6k2hh9gzTnvm3A1hTEkIKBpKUY42ae52+VH4qiuGVmp2KMtxgmhEeIgS2TtMn0z8ncvQ+cAL7L8/yLivd/hRAuuPvDZORosHFJm+bu6zzecyq3PUpajjH+kGXZO0BtZmbmtKQ8EY3mfAHrAuayLPvpCaNXj0EaBbgDvMwgw1WJI4PL+UcI4XUDtiV9rkGKmTQQjKLO8Cm9yjCtVr2NGuAzoC1ArVbrWLfb/VnSsTTpSWJ2tS6rynD3B41G47V2u/2PAdZutx8AH6Z3OEkEOgzGAfVZ0v1B4rKSqBZCWIsxfiqpwSAy/Vcoq4/VEMJXpIrn/yr2vimK4gIHFHtlzexFUZyPMa5KKou9HtO9cU9rTFI9xng9ke5xMOLNXt0bQng/xrjs7veSAWJYL492BaXCfhoreflnKu4uV3WXiyZpYS6b2RKTtzC/xhhvNhqNlZ2dnb+ZsIWpotpwzeV5vgi8WWna5mCvabsr6UdgvSiK28D2ATr24V+IS9IWT0ShOQAAAABJRU5ErkJggg==', ('clock', False): 'iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAFK0lEQVR4nKVXz29cZxU9537fe2/GZBygUVDbRI5DJCRYRi0btlGKLVGJyBZBDZW6KqKqQKpUdklWZRcJSMMGBMRCkYs3bXCp+x+EsGQRVCVxCIG2iZTMkMy8H989LMZu7YntTJOzmtF99557z3vfvfcjtoEWETiPBAD68ODulPwFJX1X4GF37QfZAQACXQI3abhM4v1uzz746vzVe6MxRsGHCAFiEcZ5JC0d3Nt8Sa9BeCkGTCMQaISUhOTD54MBIRCIBJLQJFyDfGHQD7/uHLv6iRYRMA8noG2JpeF/EirfO/ByyPlWaNvT6DsGlUTC13zINV8NAwqAJFgrJ9E2pL7/JzX6eTF7/Y8b4z5EvG7EKbD69oGz+YS96gOhrr0BGMiRJDGUkEAYSV6AUpZZtBZR3fdz+aXrr+HUkHSd3D4jfQcGgPXzUxfyTni17HlTN3KS8SFSAcWEhWLCgjYJCJAgyVg38rLnTT4Zflw9P3UBGHKsF2gAgHeG77R8d+rtbDLOlXdTTSJy3T7yGcSMKO+nlepBWonZuuIjCQBGIpZ3U51Pxrny4oGznEdaKxCUEEik8uL0S3mH56ue1wCyLQghIOVtC/UgrRSzq0cBoLw4tZK1w5Gq72lU9g2o812W9e81JyZevLEgIRgA77779B5SZ9JAru2dAUnMAAn/1EmYTsIEXGE2tG3rBoRUykO0M/rwmacAuJFQYfnrWcf2NKV8G3k3RQGQ8zScp+EA8oeF3gwC1pTyvGN7BoPsdRIyLR+alOMV70uwR5B+Tq4tf+8Eg3lfIvDK7eVDk1Z580LRtmfrSnpktU8AAlZXUtGyfR1PR02uWRgFjpn5k7ELRgk+azAeRiNii/Y5FkQH4GNTNyLAwwZpX0rDpjI22YaGImoXMpqkLYfBqOca1z4D2UkOcFxiAhBqnYRpEQHiQrqfbrQmY+GCa4fqCXBtuEx+sY+JJBqAxq/zNJzzSO3vXV/pd+05H+gPrQmzPNKkrUfhplCD96buxsDdjUNjVu0ho3nC+bLPNzrHrn6ybqj/Mn2MUWdCbvvL/7m2GCyKBjaOuwbwZghb99ttYE0tzyZ4orXLL9d/nT62bshmry317/C5NPClrCC3kF1rXDfNqMuIXJ+pY4GADXqeArg/Zvxz/f7073tLB/cCQOeH1z4ON5463lR+Lws0bW4wQqSMuGxKXIaL0Bc7TkaEqpYPHrjHNl9u7/K/lRcPzGsRoXzm9hGLbDdJm+UWCBclLlPLhybLVP8jy+3Zun687iWpKQqLEFDVfkXCwRgta5rPiQV4lpF15f8uvtL6pnHmoy6B31mbhI/dCDaBZCwreVXL89y+YcasaYRN1Trc2iQNv+V3rvRMAvNW/cu657djQdvpHO5IPlTKykruDnHDixPgsaDVPf80L+tfSaABMB65dadp/GehoBGPPoOPSmD0GBFIoaAJ+im/f+sOADMSSYsIEy/eWCh7/pt8d8gk1E9CvhES6nx3yMpuc66YXf2TFocbD9eMw2VvDqqWpy7kw72rAWGPOyoFOAQvvhxi2W0Wi0urx/EtEHNwEhouXoQwBweg/NLqD6puOld0LA7bnxqNO+yHRUhSk0da0bFYddPbb11aPY5TQ4719Xanhf5HIecvHneh9wd+S44348y1hR0X+g0SfXaF6S19bW9rovUTyE7EOO4VRldhOh9TeZYz//10rCvMpgQ2XtqWD02mmI56rRlIhwXuFzC59mjXoH+B/LtlXA5N+IAzH3VHY4zi/85iyxTXJ22HAAAAAElFTkSuQmCC'}}

if __name__=="__main__":
    if len(sys.argv)==5 and sys.argv[1]=="--worker":
        worker(*sys.argv[2:])
        Path("finished").touch()
    else:
        if os.name=="nt":
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Legitti.SteamQueue.Desktop")
        wake=desktop()
        register_font()
        root = tk.Tk()
        try:
            app = App(root)
        except Exception as exc:
            messagebox.showerror("Startup failed",str(exc))
            raise
        try:
            if wake:
                app.watch_launch(wake)
            root.mainloop()
        finally:
            app.cleanup_workers()
            if app.tray:
                app.tray.dispose()
            if wake:
                ctypes.windll.kernel32.CloseHandle(wake)
