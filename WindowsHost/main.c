#include <windows.h>
#include <wchar.h>
__declspec(dllimport) int __cdecl Py_Main(int argc, wchar_t **argv);

/* Run only the packaged application, including its timed worker entry point. */
int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR command, int show) {
    wchar_t image[32768], script[32768];
    DWORD length = GetModuleFileNameW(NULL, image, 32768);
    if (!length || length >= 32768) return 1;
    wcscpy(script, image);
    wchar_t *base = wcsrchr(script, L'\\');
    if (!base || (base - script) + 16 >= 32768) return 1;
    wcscpy(base + 1, L"SteamQueue.py");

    int argc = 0;
    wchar_t **args = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!args) return 1;
    wchar_t *app[] = {image,L"-I",L"-B",script,NULL,NULL,NULL,NULL,NULL};
    int count = 0;
    if (argc == 3 && !wcscmp(args[1],L"--launcher")) {
        app[4]=args[1]; app[5]=args[2]; count=6;
    } else if (argc == 7 && !wcscmp(args[1],L"-I") && !wcscmp(args[3],L"--worker")) {
        for (int i=3;i<7;i++) app[i+1]=args[i];
        count=8;
    }
    int result = count ? Py_Main(count,app) : 1;
    LocalFree(args);
    return result;
}
