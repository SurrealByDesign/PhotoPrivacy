/* PhotoPrivacy's fixed, read-only interface to the bundled ExifTool Perl script. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include <fcntl.h>
#include <io.h>

typedef int (__cdecl *RunPerlFn)(int, char **, char **);
enum { DIRECTORY_CHARS = 32768, INPUT_BYTES = 4 * DIRECTORY_CHARS + 2 };

static int failure(const char *message)
{
    fputs(message, stderr);
    fputc('\n', stderr);
    return 1;
}

static int support_directory(wchar_t *buffer)
{
    DWORD count = GetModuleFileNameW(NULL, buffer, DIRECTORY_CHARS);
    if (!count || count >= DIRECTORY_CHARS) return 0;
    wchar_t *component = wcsrchr(buffer, L'\\');
    if (!component) return 0;
    *component = 0;
    component = wcsrchr(buffer, L'\\');
    if (!component || _wcsicmp(component + 1, L"native") != 0) return 0;
    *component = 0;
    component = wcsrchr(buffer, L'\\');
    int portable = component && _wcsicmp(component + 1, L"_internal") == 0;
    return wcscat_s(buffer, DIRECTORY_CHARS, portable
                    ? L"\\exiftool\\exiftool_files"
                    : L"\\.venv\\exiftool-13.68_64\\exiftool_files") == 0;
}

static int read_photo_path(char *path)
{
    if (_setmode(_fileno(stdin), _O_BINARY) == -1) return 0;
    size_t length = fread(path, 1, INPUT_BYTES, stdin);
    if (ferror(stdin) || length == INPUT_BYTES) return 0;
    if (length && path[length - 1] == '\n') --length;
    if (length && path[length - 1] == '\r') --length;
    if (length < 3) return 0;
    for (size_t i = 0; i < length; ++i) {
        if ((unsigned char)path[i] < 32) return 0;
    }
    path[length] = 0;
    int letter = (path[0] >= 'A' && path[0] <= 'Z') || (path[0] >= 'a' && path[0] <= 'z');
    int absolute = (letter && path[1] == ':' && (path[2] == '/' || path[2] == '\\')) ||
                   (path[0] == '/' && path[1] == '/') || (path[0] == '\\' && path[1] == '\\');
    return absolute && MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, (int)length, NULL, 0) > 0;
}

static int clear_perl_environment(void)
{
    /* Drop Perl configuration inherited from a developer shell before the
       interpreter's C runtime is loaded. The rest of the user environment
       remains available to Windows and the read-only inspector. */
    wchar_t *block = GetEnvironmentStringsW();
    if (!block) return 0;
    int ok = 1;
    for (wchar_t *line = block; *line; line += wcslen(line) + 1) {
        if (_wcsnicmp(line, L"PERL", 4) != 0) continue;
        wchar_t *equal = wcschr(line, L'=');
        if (!equal) continue;
        *equal = 0;
        if (_wputenv_s(line, L"") != 0) ok = 0;
        *equal = L'=';
    }
    FreeEnvironmentStringsW(block);
    return ok;
}

int main(int argc, char **argv)
{
    int binary = argc == 2 && strcmp(argv[1], "--binary") == 0;
    if (argc != 1 && !binary) return failure("Unsupported metadata reader option.");
    static char path[INPUT_BYTES];
    if (!read_photo_path(path)) return failure("A single absolute UTF-8 photo path is required.");
    wchar_t support[DIRECTORY_CHARS];
    if (!support_directory(support) || !SetCurrentDirectoryW(support) || !clear_perl_environment())
        return failure("The bundled metadata reader directory is unavailable.");
    if (!SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_USER_DIRS) ||
        !AddDllDirectory(support) || wcscat_s(support, DIRECTORY_CHARS, L"\\perl532.dll") != 0)
        return failure("Could not configure the bundled reader libraries.");
    HMODULE dll = LoadLibraryExW(support, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR |
                                 LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_USER_DIRS);
    FARPROC symbol = dll ? GetProcAddress(dll, "RunPerl") : NULL;
    if (!symbol) return failure("The bundled Perl interpreter is unavailable.");
    RunPerlFn run;
    memcpy(&run, &symbol, sizeof(run));

    const char *fixed[] = {
        "perl.exe", "-Ilib", "exiftool.pl", "-config", "", "-charset", "filename=UTF8",
        "-json", "-G0:1:3:4", "-a", "-U", "-ee3", "-api", "RequestAll=3",
        "-api", "StructFormat=JSONQ", "-n", "--Composite:all", "--System:all"
    };
    char *arguments[_countof(fixed) + 4] = {0};
    int n = 0;
    for (size_t i = 0; i < _countof(fixed); ++i) {
        arguments[n++] = _strdup(fixed[i]);
    }
    if (binary) arguments[n++] = _strdup("-b");
    arguments[n++] = _strdup("--");
    arguments[n++] = path;
    for (int i = 0; i < n; ++i) {
        if (!arguments[i]) return failure("Insufficient memory to inspect the photo.");
    }
    return run(n, arguments, _environ);
}
/* SPDX-License-Identifier: MPL-2.0 */
