// script_rules.hpp and script_store.hpp without the game.
//   cl /std:c++17 /utf-8 /EHsc /I..\src script_rules_test.cpp
// 게임 스크립트로 만든 시험 자료(*.rule, *.body, *.raw, *.want)와 그것을 만드는 도구는 공개하지 않으므로, 이 저장소만으로는 인수 없는 작은 확인만 돌릴 수 있다.
//   script_rules_test.exe                 the small checks
//   script_rules_test.exe <case folder>   every *.rule there: put it together from *.body, write *.out
//   script_rules_test.exe <case folder> <empty home folder>   the store: first start, second start, changed files, refusals
// A .rule file: i64 version, i64 values_end, then lists with their lengths. Test form only.
#include <algorithm>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <new>

#include "script_store.hpp"
#include <bcrypt.h>
#include <set>
#pragma comment(lib, "bcrypt.lib")

static int failures = 0;
static void check(const char *name, bool pass) {
    if (!pass) { std::printf("FAIL %s\n", name); ++failures; }
}
static std::string read_file(const std::filesystem::path &p) {
    std::ifstream f(p, std::ios::binary);
    return std::string(std::istreambuf_iterator<char>(f), std::istreambuf_iterator<char>());
}

struct Reader {
    const std::string &b;
    std::size_t at = 0;
    int64_t num() { int64_t v; std::memcpy(&v, b.data() + at, 8); at += 8; return v; }
    std::string text() { const auto n = static_cast<std::size_t>(num()); std::string s = b.substr(at, n); at += n; return s; }
};

static kraos::ScriptRule load(const std::string &data, uint32_t &version) {
    Reader r{ data };
    kraos::ScriptRule rule;
    version = static_cast<uint32_t>(r.num());
    rule.values_end = r.num();
    for (int64_t n = r.num(); n > 0; --n) {
        const std::string raw = r.text();
        rule.names.emplace_back(reinterpret_cast<const char32_t *>(raw.data()), raw.size() / 4);
    }
    for (int64_t n = r.num(); n > 0; --n) {
        std::string value;
        check("base64 value", kraos::from_base64(r.text(), value));
        rule.values.push_back(value);
    }
    for (int64_t n = r.num(); n > 0; --n) {
        kraos::ScriptOp op;
        op.own = r.num() != 0;
        op.count = r.num();
        if (op.own) {
            check("base64 tokens", kraos::from_base64(r.text(), op.bytes));
            for (int64_t k = r.num(); k > 0; --k) op.starts.push_back(r.num());
        } else {
            op.from = r.num();
            op.shift = r.num();
        }
        rule.ops.push_back(op);
    }
    return rule;
}

static std::string sha256(const std::string &b) {
    if (b.empty()) return {};
    unsigned char h[32];
    if (BCryptHash(BCRYPT_SHA256_ALG_HANDLE, nullptr, 0, (PUCHAR)b.data(), static_cast<ULONG>(b.size()), h, 32)) return {};
    std::string out;
    char two[3];
    for (const unsigned char c : h) { std::snprintf(two, 3, "%02x", c); out += two; }
    return out;
}

// The player's files as offline.py laid them out: <name with __>.raw/.body/.rule/.want
struct TestScripts {
    std::filesystem::path dir;
    std::set<std::string> read, other_original, wrong_result;   // the faults a check asks for
    int builds = 0;
    std::string file(const std::string &name, const char *ext) const {
        std::string n;
        for (const char c : name) n += c == '/' ? std::string("__") : std::string(1, c);
        return read_file(dir / (n + ext));
    }
    bool read_already(const std::string &name) const { return read.count(name) != 0; }
    std::string original(const std::string &name) const { return file(name, ".raw") + (other_original.count(name) ? "x" : ""); }
    std::string sha256(const std::string &b) const { return ::sha256(b); }
    std::string result(const std::string &name, const std::string &sum) const {
        if (sum != ::sha256(file(name, ".raw"))) return {};
        return wrong_result.count(name) ? std::string(64, '0') : file(name, ".want");
    }
    std::string build(const std::string &name, const std::string &, const std::string &) {
        ++builds;
        uint32_t version = 0;
        const kraos::ScriptRule rule = load(file(name, ".rule"), version);
        return kraos::assemble_script(file(name, ".body"), version, rule);
    }
};

static std::size_t files_in(const std::filesystem::path &p) {
    return std::filesystem::exists(p) ? static_cast<std::size_t>(std::distance(std::filesystem::directory_iterator(p), {})) : 0;
}

static bool junction(const std::filesystem::path &from, const std::filesystem::path &to) {
    return std::system(("cmd /d /c mklink /J \"" + from.string() + "\" \"" + to.string() + "\" >nul").c_str()) == 0;
}

// Links in the way, names that are not plain, memory that runs out.
template <class Run, class Good, class Saved>
static void link_checks(const std::filesystem::path &dir, const std::filesystem::path &home, const std::vector<std::string> &names,
        const std::vector<std::string> &few, Run &run, Good &all_good, Saved &saved) {
    namespace fs = std::filesystem;
    kraos::Held held;
    int made = 0;
    std::string at;
    TestScripts env{ dir };
    // Our folder is a link to somewhere else: nothing may be written there.
    fs::create_directories(home / "other");
    check("junction made", junction(home / "link", home / "other"));
    check("our folder is a link", run(env, few, home / "link", held, made, at) == "folder_is_link" && files_in(home / "other") == 0);
    // A link above our folder is the player's own (AppData moved to another drive): it works, and it stays put while held.
    fs::create_directories(home / "moved" / "real");
    check("junction made 2", junction(home / "app", home / "moved"));
    const fs::path under = home / "app" / "real" / "scripts";
    check("link above works", run(env, few, under, held, made, at) == "ready" && all_good(few, under));
    check("link above stays", !RemoveDirectoryW((home / "app").c_str()) && !MoveFileW((home / "app").c_str(), (home / "app2").c_str()));
    check("our folder stays", !MoveFileW(under.c_str(), (home / "moved" / "real" / "x").c_str()));
    // Plain folders above ours are not held one by one: Windows does not rename a folder while something in it is open.
    check("plain folder above stays", !MoveFileW((home / "moved" / "real").c_str(), (home / "moved" / "real2").c_str()) && !MoveFileW((home / "moved").c_str(), (home / "moved2").c_str()));
    check("no file is let go", all_good(few, under));
    held.clear();
    check("free again", MoveFileW(under.c_str(), (home / "moved" / "real" / "x").c_str()) && RemoveDirectoryW((home / "app").c_str()));
    // The empty folder itself is held before the first file is in it.
    {
        const fs::path h = home / "bare";
        kraos::Held one;
        check("bare held", !kraos::hold_home(h.wstring(), one) && !RemoveDirectoryW(h.c_str()) && !MoveFileW(h.c_str(), (home / "bare2").c_str()));
    }
    // Somebody left links under our temporary names: what they stand for stays as it is.
    const fs::path t = home / "temp", victim = home / "victim.txt";
    fs::create_directories(t);
    std::ofstream(victim, std::ios::binary) << "keep me";
    const std::wstring stem = saved(t, few[0]).wstring() + L"." + std::to_wstring(GetCurrentProcessId());
    for (const wchar_t *tail : { L".tmp", L".0.tmp", L".1.tmp" }) check("hard link made", CreateHardLinkW((stem + tail).c_str(), victim.c_str(), nullptr));
    check("links under temporary names", run(env, few, t, held, made, at) == "ready" && read_file(victim) == "keep me");
    held.clear();
    // A finished name that is a link to a good file elsewhere is not taken as ours either: it becomes a real file.
    const fs::path s = home / "seen";
    fs::create_directories(s);
    if (CreateSymbolicLinkW(saved(s, few[0]).c_str(), (t / saved(t, few[0]).filename()).c_str(), SYMBOLIC_LINK_FLAG_ALLOW_UNPRIVILEGED_CREATE)) {
        check("symbolic link replaced", run(env, few, s, held, made, at) == "ready" && !fs::is_symlink(saved(s, few[0])) && read_file(victim) == "keep me");
        held.clear();
    } else {
        std::printf("symbolic link not checked (no right to make one)\n");
    }
    // A Korean user name with spaces.
    const fs::path k = home / L"\uD55C\uAE00 \uC0AC\uC6A9\uC790 \u8A66\u9A13" / "Defilade";
    fs::create_directories(k);
    check("Korean user name", run(env, few, k / "s", held, made, at) == "ready" && all_good(few, k / "s"));
    held.clear();
    // Far too long a path: refused, nothing else.
    std::wstring far_away = L"\\\\?\\" + home.wstring();
    for (int i = 0; i < 3; ++i) { far_away += L"\\" + std::wstring(100, L'x'); CreateDirectoryW(far_away.c_str(), nullptr); }
    check("too long a path", run(env, few, fs::path(far_away.substr(4)) / "s", held, made, at) == "cannot_write");
    // Memory runs out in the middle: every file and folder is free again.
    struct Tired : TestScripts {
        int left = 0;
        std::string build(const std::string &n, const std::string &s2, const std::string &r) {
            if (!left--) throw std::bad_alloc();
            return TestScripts::build(n, s2, r);
        }
    } tired;
    tired.dir = dir;
    tired.left = 2;
    const fs::path m = home / "memory";
    bool thrown = false;
    try { kraos::prepare_scripts(tired, names, few, m.wstring(), held, made, at); } catch (const std::bad_alloc &) { thrown = true; }
    check("no memory lets go", thrown && held.empty() && files_in(m) == 2 && MoveFileW(m.c_str(), (home / "memory2").c_str()));
}

// One of several games that start at the same moment on an empty folder (see race()).
static int racer(const std::filesystem::path &dir, const std::filesystem::path &home, const wchar_t *gate) {
    std::vector<std::string> names;
    for (const auto &e : std::filesystem::directory_iterator(dir)) {
        if (e.path().extension() != ".want") continue;
        std::string n = e.path().stem().string();
        for (std::size_t i; (i = n.find("__")) != std::string::npos;) n.replace(i, 2, "/");
        names.push_back(n);
        if (names.size() == 12) break;
    }
    kraos::Held held;
    int made = 0;
    std::string at;
    TestScripts env{ dir };
    const HANDLE go = OpenEventW(SYNCHRONIZE, FALSE, gate);
    if (!go || WaitForSingleObject(go, 20000)) return 9;
    const char *why = kraos::prepare_scripts(env, names, names, home.wstring(), held, made, at);
    if (why) return std::strcmp(why, "cannot_write") ? 8 : 7;
    Sleep(400);      // the game goes on and keeps its files
    return 0;
}

static void race(const wchar_t *self, const std::filesystem::path &dir, const std::filesystem::path &home) {
    int bad = 0, runs = 0;
    for (int round = 0; round < 8; ++round) {
        const std::wstring gate = L"kraos_race_" + std::to_wstring(GetCurrentProcessId()) + L"_" + std::to_wstring(round);
        const HANDLE go = CreateEventW(nullptr, TRUE, FALSE, gate.c_str());
        const std::filesystem::path h = home / ("race" + std::to_string(round));
        std::vector<HANDLE> all;
        for (int i = 0; i < 4; ++i) {
            std::wstring line = L"\"" + std::wstring(self) + L"\" \"" + dir.wstring() + L"\" \"" + h.wstring() + L"\" " + gate;
            STARTUPINFOW si{ sizeof(si) };
            PROCESS_INFORMATION pi{};
            if (CreateProcessW(self, line.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW, nullptr, nullptr, &si, &pi)) {
                CloseHandle(pi.hThread);
                all.push_back(pi.hProcess);
            }
        }
        Sleep(150);
        SetEvent(go);
        for (const HANDLE p : all) {
            DWORD code = 99;
            WaitForSingleObject(p, 60000);
            GetExitCodeProcess(p, &code);
            CloseHandle(p);
            ++runs;
            bad += code != 0;
        }
        CloseHandle(go);
        for (const auto &e : std::filesystem::directory_iterator(h)) check("no temporary file left", e.path().extension() != ".tmp");
    }
    check("games started together all get their scripts", runs == 32 && bad == 0);
    std::printf("together: %d starts, %d refused\n", runs, bad);
}

static void store_checks(const std::filesystem::path &dir, const std::filesystem::path &home) {
    std::vector<std::string> names, few;
    for (const auto &e : std::filesystem::directory_iterator(dir)) {
        if (e.path().extension() != ".want") continue;
        std::string n = e.path().stem().string();
        for (std::size_t i; (i = n.find("__")) != std::string::npos;) n.replace(i, 2, "/");
        names.push_back(n);
    }
    std::sort(names.begin(), names.end());
    check("enough scripts", names.size() > 3);
    for (const std::string &n : names) if (few.size() < 5) few.push_back(n);
    const auto saved = [&](const std::filesystem::path &h, const std::string &name) {
        std::string n;
        for (const char c : name) n += c == '/' ? std::string("__") : std::string(1, c);
        return h / (n + "c");
    };
    const auto run = [&](TestScripts &env, const std::vector<std::string> &wanted, const std::filesystem::path &h, kraos::Held &held, int &made, std::string &at) {
        made = 0;
        const char *why = kraos::prepare_scripts(env, names, wanted, h.wstring(), held, made, at);
        check("no handle left after a refusal", !why || held.empty());
        return std::string(why ? why : "ready");
    };
    const auto all_good = [&](const std::vector<std::string> &wanted, const std::filesystem::path &h) {
        TestScripts env{ dir };
        for (const std::string &n : wanted) if (sha256(read_file(saved(h, n))) != env.file(n, ".want")) return false;
        return files_in(h) == wanted.size();
    };
    kraos::Held held;
    int made = 0;
    std::string at;
    const std::filesystem::path a = home / "a";
    TestScripts env{ dir };
    check("first start makes all", run(env, names, a, held, made, at) == "ready" && made == static_cast<int>(names.size()) && held.size() > names.size() && all_good(names, a));
    // While the game runs: nobody can change, replace or delete a checked file, and the battle process can still read and check it.
    const std::wstring one = saved(a, names[1]).wstring();
    const HANDLE w = CreateFileW(one.c_str(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
    check("write refused while held", w == INVALID_HANDLE_VALUE && GetLastError() == ERROR_SHARING_VIOLATION);
    check("delete refused while held", !DeleteFileW(one.c_str()));
    check("replace refused while held", !kraos::replace_file(one.c_str(), "x", 1) && all_good(names, a));
    {
        TestScripts second{ dir };
        kraos::Held more;
        check("battle process beside it", run(second, few, a, more, made, at) == "ready" && made == 0 && second.builds == 0 && more.size() > few.size());
        more.clear();
    }
    held.clear();
    env.builds = 0;
    check("second start only checks", run(env, names, a, held, made, at) == "ready" && made == 0 && env.builds == 0);
    held.clear();
    // Changed saved files: one letter, one added byte, empty, half, gone.
    std::string text = read_file(saved(a, names[0]));
    text[text.size() / 2] ^= 1;
    std::ofstream(saved(a, names[0]), std::ios::binary).write(text.data(), static_cast<std::streamsize>(text.size()));
    std::ofstream(saved(a, names[1]), std::ios::binary | std::ios::app) << "x";
    std::ofstream(saved(a, names[2]), std::ios::binary | std::ios::trunc);
    std::filesystem::resize_file(saved(a, names[3]), 40);
    if (names.size() > 4) std::filesystem::remove(saved(a, names[4]));
    check("changed files are made again", run(env, names, a, held, made, at) == "ready" && made == (names.size() > 4 ? 5 : 4) && all_good(names, a));
    held.clear();
    // A changed file that somebody keeps open: refuse, do not read it.
    std::ofstream(saved(a, names[0]), std::ios::binary | std::ios::app) << "x";
    const HANDLE keep = CreateFileW(saved(a, names[0]).wstring().c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    check("changed and locked is refused", run(env, names, a, held, made, at) == "cannot_write" && at == names[0]);
    CloseHandle(keep);
    // One script that does not fit: every script stays the game's own, and nothing is written.
    int k = 0;
    for (const std::string &n : names) {
        const std::filesystem::path h = home / ("b" + std::to_string(k++));
        TestScripts bad{ dir };
        bad.other_original = { n };
        check("one unknown original stops all", run(bad, names, h, held, made, at) == "unknown_script" && at == n && made == 0 && files_in(h) == 0);
        check("also for the battle process", run(bad, few, h, held, made, at) == "unknown_script" && files_in(h) == 0);
        TestScripts late{ dir };
        late.read = { n };
        check("already read stops all", run(late, names, h, held, made, at) == "late" && at == n && files_in(h) == 0);
    }
    TestScripts wrong{ dir };
    wrong.wrong_result = { names.back() };
    check("wrong result stops all", run(wrong, names, home / "c", held, made, at) == "build_differs" && at == names.back());
    std::filesystem::create_directories(saved(home / "d", names[2]));
    check("cannot write stops all", run(env, names, home / "d", held, made, at) == "cannot_write" && at == names[2]);
    check("no home folder stops all", run(env, names, home / "none" / "deeper", held, made, at) == "cannot_write");
    link_checks(dir, home, names, few, run, all_good, saved);
    check("battle makes only its own", run(env, few, home / "e", held, made, at) == "ready" && made == static_cast<int>(few.size()) && all_good(few, home / "e"));
    held.clear();
    check("battle asks for a script without a rule", run(env, { "scripts/ui/unknown_one.gd" }, home / "f", held, made, at) == "rules_unreadable");
    std::printf("store: %zu scripts, %d single faults\n", names.size(), k);
}

int main(int argc, char **argv) {
    std::string out;
    check("base64 empty", kraos::from_base64("", out) && out.empty());
    check("base64 pads", kraos::from_base64("QQ==", out) && out == "A" && kraos::from_base64("QUI=", out) && out == "AB");
    check("base64 bad", !kraos::from_base64("QQ=", out) && !kraos::from_base64("Q!==", out) && !kraos::from_base64("====", out));
    check("path good", kraos::script_path_ok("scripts/ui/example.gd") && kraos::script_path_ok("scripts/ui/more/example_page.gd"));
    for (const char *bad : { "", "scripts/.gd", "scripts/../x.gd", "scripts/ui/x.gdc", "/scripts/ui/x.gd", "scripts//x.gd", "scripts/ui\\x.gd", "user://x/yyyy.gd" })
        check(bad, !kraos::script_path_ok(bad));
    check("folder good", kraos::script_folder_ok("kr_aos_scripts_0123456789ab"));
    for (const char *bad : { "", "kr_aos_scripts_", "kr_aos_scripts_../../ab", "kr_aos_scripts_0123/567", "other_0123456789ab" })
        check(bad, !kraos::script_folder_ok(bad));
    check("battle line", kraos::no_screen(L"\"E:\\a b\\Defilade.exe\" --headless --render-thread safe -- --split"));
    check("battle line 2", kraos::no_screen(L"Defilade.exe --display-driver headless"));
    check("window line", !kraos::no_screen(L"\"E:\\a --headless b\\Defilade.exe\" --audio-driver Dummy"));
    check("game's own word", !kraos::no_screen(L"Defilade.exe -- --headless") && !kraos::no_screen(L""));
    int made = 0, refused = 0;
    if (argc > 3) {
        return racer(argv[1], argv[2], std::filesystem::path(argv[3]).c_str());
    } else if (argc > 2) {
        store_checks(argv[1], argv[2]);
        race(std::filesystem::absolute(argv[0]).c_str(), argv[1], argv[2]);
    } else if (argc > 1) {
        for (const auto &e : std::filesystem::directory_iterator(argv[1])) {
            if (e.path().extension() != ".rule") continue;
            auto to = e.path();
            const std::string body = read_file(std::filesystem::path(to).replace_extension(".body"));
            uint32_t version = 0;
            const kraos::ScriptRule rule = load(read_file(e.path()), version);
            const std::string got = kraos::assemble_script(body, version, rule);
            std::ofstream(to.replace_extension(".out"), std::ios::binary).write(got.data(), static_cast<std::streamsize>(got.size()));
            ++made;
            // Broken input must be refused, never read past its end.
            for (std::size_t cut : { std::size_t(0), std::size_t(15), body.size() / 3, body.size() - 1 }) {
                check("short body refused", kraos::assemble_script(body.substr(0, cut), version, rule).empty());
                ++refused;
            }
            for (std::size_t at : { 0, 4, 8, 12, 16 }) {
                std::string broken = body;
                std::memset(&broken[at], 0xFF, 4);
                check("broken count refused", kraos::assemble_script(broken, version, rule).empty());
                ++refused;
            }
            kraos::ScriptRule wild = rule;
            for (auto &op : wild.ops) if (!op.own) { op.from += 1 << 23; break; }
            check("range outside refused", kraos::assemble_script(body, version, wild).empty());
            wild = rule;
            wild.values_end = static_cast<int64_t>(body.size()) + 1;
            check("values_end outside refused", kraos::assemble_script(body, version, wild).empty());
            // Numbers no script has: refused before anything is added up.
            for (const int64_t huge : { INT64_MAX, INT64_MIN, int64_t(1) << 40, int64_t(-1) }) {
                for (int what = 0; what < 5; ++what) {
                    wild = rule;
                    bool set = false;
                    if (what == 4) { wild.values_end = huge; set = true; }
                    for (auto &op : wild.ops) {
                        if (set) break;
                        if (what == 0 && !op.own) { op.from = huge; set = true; }
                        if (what == 1) { op.count = huge; set = true; }
                        if (what == 2 && !op.own && huge != -1) { op.shift = huge; set = true; }
                        if (what == 3 && op.own && !op.starts.empty()) { op.starts[1] = huge; set = true; }
                    }
                    if (set) { check("huge number refused", kraos::assemble_script(body, version, wild).empty()); ++refused; }
                }
            }
            // Each number is a possible one, but the line it leads to is not.
            for (const int64_t shift_to : { kraos::max_count, -kraos::max_count }) {
                wild = rule;
                for (auto &op : wild.ops) if (!op.own) { op.shift = shift_to; break; }
                check("line outside refused", kraos::assemble_script(body, version, wild).empty());
                ++refused;
            }
            refused += 2;
        }
    }
    std::printf("made %d refused %d failures %d\n", made, refused, failures);
    return failures ? 1 : 0;
}
