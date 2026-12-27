Unicode true
Target amd64-unicode
ManifestDPIAware true
Name "Steam Queue"
VIProductVersion "1.0.0.0"
VIAddVersionKey /LANG=1033 "ProductName" "Steam Queue"
VIAddVersionKey /LANG=1033 "FileDescription" "Steam Queue by Legitti"
VIAddVersionKey /LANG=1033 "CompanyName" "Legitti"
VIAddVersionKey /LANG=1033 "LegalCopyright" "Legitti"
VIAddVersionKey /LANG=1033 "Comments" "https://github.com/Legitti/Steam-Queue"
VIAddVersionKey /LANG=1033 "FileVersion" "1.0"
VIAddVersionKey /LANG=1033 "ProductVersion" "1.0"
Icon "SteamQueue.ico"
OutFile "SteamQueue-1.0.exe"
RequestExecutionLevel user
SilentInstall silent
AutoCloseWindow true
SetCompressor /SOLID zlib
Section
InitPluginsDir
SetOutPath "$PLUGINSDIR"
File "SteamQueue.py"
File /r /x libs /x NEWS.txt /x __pycache__ /x test /x tests /x idlelib /x tkintertest /x ensurepip /x turtledemo /x pydoc_data /x python.exe "pywin/*"
ClearErrors
ExecWait '"$PLUGINSDIR\pythonw.exe" -I -B "$PLUGINSDIR\SteamQueue.py" --launcher "$EXEPATH"' $0
IfErrors error
IntCmp $0 0 end
error:
MessageBox MB_ICONSTOP "Steam Queue could not start or exited unexpectedly."
end:
SetOutPath "$TEMP"
SectionEnd
