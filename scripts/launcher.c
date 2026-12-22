#ifdef _WIN32
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE preceding, PWSTR arguments, int show) {
    (void)instance; (void)preceding; (void)arguments; (void)show;
    static wchar_t folder[32768], runtime[32768], script[32768], command[32768], cwd[32768];
    DWORD length = GetModuleFileNameW(NULL, folder, sizeof(folder) / sizeof(*folder));
    if (!length || length >= (sizeof(folder) / sizeof(*folder)) - 1) return 1;
    wchar_t *slash = wcsrchr(folder, L'\\');
    if (!slash) return 1;
    *slash = L'\0';
    if (swprintf(runtime, sizeof(runtime) / sizeof(*runtime), L"%ls\\runtime\\python\\pythonw.exe", folder) < 0 ||
        swprintf(cwd, sizeof(cwd) / sizeof(*cwd), L"%ls\\resources", folder) < 0 ||
        swprintf(script, sizeof(script) / sizeof(*script), L"%ls\\ToneRelay.py", cwd) < 0 ||
        swprintf(command, sizeof(command) / sizeof(*command), L"\"%ls\" -B -s -X utf8 \"%ls\"", runtime, script) < 0) {
        return 1;
    }
    SetEnvironmentVariableW(L"PYTHONPATH", NULL);
    SetEnvironmentVariableW(L"PYTHONHOME", NULL);
    STARTUPINFOW startup = {0};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION child = {0};
    if (!CreateProcessW(runtime, command, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, cwd, &startup, &child)) {
        MessageBoxW(NULL, L"Extract the entire Huewright ZIP to a folder, then open Huewright.exe.",
                    L"Huewright could not start", MB_OK | MB_ICONERROR);
        return 2;
    }
    CloseHandle(child.hThread);
    CloseHandle(child.hProcess);
    return 0;
}
#else
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

extern int _NSGetExecutablePath(char *path, uint32_t *length);

int main(int argc, char **argv) {
    char path[4096], normalized[4096], interpreter[4096], script[4096];
    uint32_t length = sizeof(path);
    if (_NSGetExecutablePath(path, &length) != 0 || realpath(path, normalized) == NULL) {
        fprintf(stderr, "ToneRelay: unable to find the application bundle.\n");
        return 1;
    }
    char *slash = strrchr(normalized, '/');
    if (!slash) return 1;
    *slash = '\0';
    slash = strrchr(normalized, '/');
    if (!slash) return 1;
    *slash = '\0';
    if (snprintf(interpreter, sizeof(interpreter), "%s/Resources/runtime/python/bin/python3.12", normalized) >= sizeof(interpreter) ||
        snprintf(script, sizeof(script), "%s/Resources/ToneRelay.py", normalized) >= sizeof(script)) return 1;
    unsetenv("PYTHONPATH");
    unsetenv("PYTHONHOME");
    char **command = calloc((size_t)argc + 6, sizeof(*command));
    if (!command) return 1;
    command[0] = interpreter;
    command[1] = "-B";
    command[2] = "-s";
    command[3] = "-X";
    command[4] = "utf8";
    command[5] = script;
    for (int i = 1; i < argc; ++i) command[i + 5] = argv[i];
    execv(interpreter, command);
    perror("ToneRelay");
    return 2;
}
#endif
