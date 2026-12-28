Unicode true
Target amd64-unicode
ManifestDPIAware true
ManifestDPIAwareness PerMonitorV2,PerMonitor,System
Name "Steam Queue"
VIProductVersion "1.3.3.7"
VIAddVersionKey /LANG=1033 "ProductName" "Steam Queue"
VIAddVersionKey /LANG=1033 "FileDescription" "Steam Queue"
VIAddVersionKey /LANG=1033 "CompanyName" "Legitti"
VIAddVersionKey /LANG=1033 "LegalCopyright" "Legitti"
VIAddVersionKey /LANG=1033 "Comments" "https://github.com/Legitti/Steam-Queue"
VIAddVersionKey /LANG=1033 "FileVersion" "1.3.3-BETA.7"
VIAddVersionKey /LANG=1033 "ProductVersion" "1.3.3-BETA.7"
Icon "SteamQueue.ico"
OutFile "SteamQueue-1.3.3-BETA.7.exe"
RequestExecutionLevel user
SilentInstall silent
AutoCloseWindow true
SetCompressor /SOLID zlib
Function .onInit
  ; Wake a running copy before unpacking the Python runtime.
  System::Call 'kernel32::OpenEventW(i 2, i 0, w "Local\Legitti.SteamQueue.Show") p.r0'
  StrCmp $0 0 done
  FindWindow $1 "STATIC" "Steam Queue tray"
  StrCmp $1 0 wake
  System::Call 'user32::GetWindowThreadProcessId(p r1, *i .r2)'
  System::Call 'user32::AllowSetForegroundWindow(i r2)'
wake:
  System::Call 'kernel32::SetEvent(p r0) i.r3'
  System::Call 'kernel32::CloseHandle(p r0)'
  StrCmp $3 0 done
  SetErrorLevel 0
  Quit
done:
FunctionEnd
Section
InitPluginsDir
SetOutPath "$PLUGINSDIR"
File "SteamQueue.py"
File "WindowsHost/Steam Queue.exe"
File "WindowsHost/QueueFrame.dll"
File /r /x pythonw.exe /x libs /x NEWS.txt /x __pycache__ /x test /x tests /x idlelib /x tkintertest /x ensurepip /x turtledemo /x pydoc_data /x python.exe "pywin/*"
SetOutPath "$PLUGINSDIR\SteamView"
File /x *.cs /x *.js "SteamView/*"
SetOutPath "$PLUGINSDIR"
ClearErrors
ExecWait '"$PLUGINSDIR\Steam Queue.exe" --launcher "$EXEPATH"' $0
IfErrors error
IntCmp $0 0 end
error:
MessageBox MB_ICONSTOP "Steam Queue could not start or exited unexpectedly."
end:
SetOutPath "$TEMP"
SectionEnd
