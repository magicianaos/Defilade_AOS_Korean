// KR-AOS: write under a temporary name, then swap it in, so a reader never sees half a file.
// The temporary file is always a new one (CREATE_NEW). A file or link that already has the name is left alone:
// opening it would empty whatever it stands for.
#pragma once
#include <windows.h>
#include <cstdio>

namespace kraos {

inline bool replace_file(const wchar_t *path, const void *data, DWORD size) {
    static wchar_t temp[32768];
    HANDLE file = INVALID_HANDLE_VALUE;
    for (unsigned i = 0; i < 32 && file == INVALID_HANDLE_VALUE; ++i) {
        if (_snwprintf_s(temp, ARRAYSIZE(temp), _TRUNCATE, L"%ls.%lu.%u.tmp", path, GetCurrentProcessId(), i) <= 0) {
            return false;
        }
        file = CreateFileW(temp, GENERIC_WRITE, 0, nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        if (file == INVALID_HANDLE_VALUE && GetLastError() != ERROR_FILE_EXISTS && GetLastError() != ERROR_ALREADY_EXISTS) {
            return false;
        }
    }
    if (file == INVALID_HANDLE_VALUE) {
        return false;
    }
    DWORD written = 0;
    bool ok = WriteFile(file, data, size, &written, nullptr) && written == size;
    ok = CloseHandle(file) && ok;
    if (ok && MoveFileExW(temp, path, MOVEFILE_REPLACE_EXISTING)) {
        return true;
    }
    DeleteFileW(temp);
    return false;
}

} // namespace kraos
