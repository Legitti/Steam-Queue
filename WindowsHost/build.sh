#!/bin/sh
# Run from the project root using MinGW-w64 and a matching x64 CPython 3.12 runtime.
set -eu
prefix=x86_64-w64-mingw32
cc=${CC:-$prefix-gcc}
tmp=$(mktemp -d)
trap 'rm -f "$tmp/import.def" "$tmp/python.a" "$tmp/metadata.o"; rmdir "$tmp"' EXIT
printf 'LIBRARY python312.dll\nEXPORTS\nPy_Main\n' > "$tmp/import.def"
"$prefix-dlltool" -d "$tmp/import.def" -l "$tmp/python.a"
"$prefix-windres" --preprocessor="$cc" --preprocessor-arg=-E --preprocessor-arg=-xc --preprocessor-arg=-DRC_INVOKED -I . WindowsHost/metadata.rc -O coff -o "$tmp/metadata.o"
"$cc" -Os -municode -mwindows -static-libgcc WindowsHost/main.c "$tmp/metadata.o" "$tmp/python.a" -lshell32 -o "WindowsHost/Steam Queue.exe"
"$cc" -Os -shared -static-libgcc WindowsHost/frame.c -ldwmapi -lgdi32 -o WindowsHost/QueueFrame.dll
