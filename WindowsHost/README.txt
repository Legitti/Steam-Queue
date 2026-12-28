Steam Queue Windows application host

The packaged desktop process embeds CPython 3.12 using Py_Main. Its Windows icon,
file description and product name identify the owner of the notification icon.
Launching the standalone .py file directly still uses your Python interpreter.

Build from the project root using MinGW-w64 and a POSIX shell.
Run sh WindowsHost/build.sh, then makensis SteamQueue.nsi with the x64 CPython
runtime in pywin as described in SteamView/BUILD.txt. Set CC to the name of the
x86_64-w64-mingw32 GCC executable if needed. The NSIS script includes the
compiled host, and omits the stock python.exe and pythonw.exe launchers.

The same build produces QueueFrame.dll. Keep it in WindowsHost when running the
Python source. The packaged app loads it beside its private runtime. The helper
paints the resize frame and rounds corners on systems without DWM rounding.
