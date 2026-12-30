// KR-AOS: decide whether every script is ours to replace, and keep the finished scripts in the player's folder.
// Windows only, no Godot types: the game DLL and tests/script_rules_test.cpp run this same code.
#pragma once

#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <map>
#include <string>
#include <utility>
#include <vector>

#include "replace_file.hpp"
#include "script_rules.hpp"

namespace kraos {

// A Windows handle that is always closed, also when memory runs out half way.
class Handle {
    HANDLE h = INVALID_HANDLE_VALUE;

public:
    Handle() = default;
    explicit Handle(HANDLE from) : h(from) {}
    Handle(Handle &&other) noexcept : h(std::exchange(other.h, INVALID_HANDLE_VALUE)) {}
    Handle &operator=(Handle &&other) noexcept {
        std::swap(h, other.h);
        return *this;
    }
    ~Handle() {
        if (*this) CloseHandle(h);
    }
    explicit operator bool() const { return h != INVALID_HANDLE_VALUE; }
    HANDLE get() const { return h; }
};
using Held = std::vector<Handle>;

// One file on disk. While `file` is open nobody can write, rename or delete it, so what was checked is
// what the engine reads later. The handles stay open until the game ends.
struct HeldFile {
    Handle file;
    std::string bytes;
};

constexpr LONGLONG max_file = 1 << 26;

// `links`: also take a file that is a link (a mod manager may put ours into the game folder that way).
inline HeldFile hold_file(const std::wstring &path, bool links = false) {
    HeldFile got;
    Handle file(CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING,
            links ? FILE_ATTRIBUTE_NORMAL : FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
    BY_HANDLE_FILE_INFORMATION about{};
    LARGE_INTEGER size{};
    if (!file || !GetFileInformationByHandle(file.get(), &about) || (!links && (about.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) ||
            !GetFileSizeEx(file.get(), &size) || size.QuadPart <= 0 || size.QuadPart > max_file) {
        return got;
    }
    got.bytes.resize(static_cast<std::size_t>(size.QuadPart));
    DWORD read = 0;
    if (!ReadFile(file.get(), got.bytes.data(), static_cast<DWORD>(got.bytes.size()), &read, nullptr) || read != got.bytes.size()) {
        got.bytes.clear();
        return got;
    }
    got.file = std::move(file);
    return got;
}

// A folder held open cannot be renamed, deleted or exchanged for a link. (FILE_LIST_DIRECTORY: a handle that only
// reads attributes would not count.)
inline Handle hold_folder(const std::wstring &path) {
    return Handle(CreateFileW(path.c_str(), FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr,
            OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
}

// The engine opens user://<our folder>/... by its path again, so the path has to keep leading to the files we checked:
// links above our folder (a player may keep AppData on another drive) are held where they are, and our own folder must
// be a real folder, never a link to somewhere else. Returns nullptr, or the reason.
inline const char *hold_home(const std::wstring &home, Held &held) {
    for (std::size_t i = home.find(L'\\', 3); i != std::wstring::npos; i = home.find(L'\\', i + 1)) {
        const std::wstring above = home.substr(0, i);
        const DWORD kind = GetFileAttributesW(above.c_str());
        if (kind == INVALID_FILE_ATTRIBUTES || !(kind & FILE_ATTRIBUTE_REPARSE_POINT)) continue;
        Handle link = hold_folder(above);
        if (!link) return "folder_not_held";
        held.push_back(std::move(link));
    }
    CreateDirectoryW(home.c_str(), nullptr);
    Handle own = hold_folder(home);
    BY_HANDLE_FILE_INFORMATION about{};
    if (!own || !GetFileInformationByHandle(own.get(), &about)) return "cannot_write";
    if ((about.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) || !(about.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) return "folder_is_link";
    held.push_back(std::move(own));
    return nullptr;
}

// Env gives the parts that differ between the game and the test:
//   bool read_already(name)            the engine has this script in memory
//   std::string original(name)         the player's own .gdc
//   std::string sha256(bytes)          64 letters, empty for no bytes
//   std::string result(name, sum)      hash the finished script must have, empty when this original is not known
//   std::string build(name, sum, raw)  the finished script
template <class Env>
const char *prepare_all(Env &env, const std::vector<std::string> &names, const std::vector<std::string> &wanted,
        const std::wstring &home, Held &held, int &made, std::string &at) {
    struct Work {
        std::string sum, want;
    };
    std::map<std::string, Work> work;
    for (const std::string &name : names) {
        at = name;
        if (!script_path_ok(name)) return "rules_unreadable";
        if (env.read_already(name)) return "late";
        Work one;
        one.sum = env.sha256(env.original(name));
        if (one.sum.size() != 64) return "unknown_script";
        one.want = env.result(name, one.sum);
        if (one.want.empty()) return "unknown_script";
        if (one.want.size() != 64) return "rules_unreadable";
        work[name] = one;
    }
    for (const std::string &name : wanted) {
        at = name;
        if (!work.count(name)) return "rules_unreadable";
    }
    if (const char *why = hold_home(home, held)) return why;
    for (const std::string &name : wanted) {
        at = name;
        const Work &one = work[name];
        std::wstring path = home + L"\\";
        for (const char c : name) path += c == '/' ? std::wstring(L"__") : std::wstring(1, static_cast<wchar_t>(c));
        path += L"c";
        std::string out;
        bool wrote = false;
        for (int go = 0;; ++go) {
            HeldFile file = hold_file(path);
            if (env.sha256(file.bytes) == one.want) {
                held.push_back(std::move(file.file));
                break;
            }
            if (go == 20) return "cannot_write";      // about one second
            file = HeldFile();                          // missing, damaged, or somebody changed it: make it again
            if (out.empty()) {
                out = env.build(name, one.sum, env.original(name));
                if (env.sha256(out) != one.want) return "build_differs";
            }
            // Another game started at the same moment may hold or be writing the same file. Its finished file is as good
            // as ours, so whether this write works or not, look again.
            if (go) Sleep(50);
            wrote = replace_file(path.c_str(), out.data(), static_cast<DWORD>(out.size())) || wrote;
        }
        made += wrote;
    }
    at.clear();
    return nullptr;
}

// `names`: every script that must be known. `wanted`: the ones to make. Returns nullptr when all are ready and held,
// or the reason. Nothing is mounted here, so after any reason the game still reads its own scripts. Finished files that
// were already written stay on the disk; they are checked again at the next start.
template <class Env>
const char *prepare_scripts(Env &env, const std::vector<std::string> &names, const std::vector<std::string> &wanted,
        const std::wstring &home, Held &held, int &made, std::string &at) {
    try {
        const char *why = prepare_all(env, names, wanted, home, held, made, at);
        if (why) held.clear();
        return why;
    } catch (...) {
        held.clear();
        throw;
    }
}

} // namespace kraos
