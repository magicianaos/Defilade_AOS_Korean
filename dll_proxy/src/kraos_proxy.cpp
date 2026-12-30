// KR-AOS localization proxy for the Windows x64 Defilade GDExtension.
#include <windows.h>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <map>
#include <memory>
#include <new>
#include <string>
#include <vector>

#include <godot_cpp/classes/file_access.hpp>
#include <godot_cpp/classes/font_file.hpp>
#include <godot_cpp/classes/hashing_context.hpp>
#include <godot_cpp/classes/json.hpp>
#include <godot_cpp/classes/os.hpp>
#include <godot_cpp/classes/project_settings.hpp>
#include <godot_cpp/classes/resource_loader.hpp>
#include <godot_cpp/godot.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>

#include "font_faces.hpp"
#include "language_pref.hpp"
#include "script_store.hpp"
#include "table_merge.hpp"

using namespace godot;

namespace {

constexpr wchar_t original_dll[] = L"kraos_sentry_orig.dll";
constexpr char entry_name[] = "sentry_gdextension_init";
constexpr char font_resource[] = "res://Assets/UI/fonts/NotoSansSC-Defilade.woff2";
// The game's own table, read before the overlay is mounted (the overlay replaces this whole file).
constexpr char language_table[] = "res://Assets/lang/zh_CN.json";
constexpr char language_script[] = "res://scripts/ui/language.gd";
constexpr char game_settings[] = "display.cfg";

using Init = GDExtensionBool (*)(GDExtensionInterfaceGetProcAddress,
        GDExtensionClassLibraryPtr, GDExtensionInitialization *);

GDExtensionInitialization original{};
GDExtensionInterfaceGetProcAddress engine_api = nullptr;
GDExtensionClassLibraryPtr engine_library = nullptr;
GDExtensionMainLoopCallbacks original_loop{};   // what the original DLL asked the engine to call
GDExtensionInitialization localization{};
char localization_binding_token;
Ref<FontFile> *cached_font = nullptr;
TypedArray<Ref<Font>> *hand_fonts = nullptr;   // the game's handwriting fonts, kept while they carry our fallback
bool chosen_font = false;                       // cached_font is one the player picked, not ko.ttf

bool module_path(wchar_t (&path)[32768], DWORD &directory_end) {
    HMODULE self = nullptr;
    const auto flags = GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
            GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT;
    if (!GetModuleHandleExW(flags, reinterpret_cast<LPCWSTR>(&module_path), &self)) {
        return false;
    }
    const DWORD size = GetModuleFileNameW(self, path, ARRAYSIZE(path));
    if (!size || size >= ARRAYSIZE(path)) {
        return false;
    }
    directory_end = size;
    while (directory_end && path[directory_end - 1] != L'\\' && path[directory_end - 1] != L'/') {
        --directory_end;
    }
    if (!directory_end) {
        return false;
    }
    path[directory_end] = L'\0';
    return true;
}

GDExtensionInterfaceRegisterMainLoopCallbacks loop_register() {
    return reinterpret_cast<GDExtensionInterfaceRegisterMainLoopCallbacks>(engine_api("register_main_loop_callbacks"));
}

void note_original_loop(GDExtensionClassLibraryPtr library, const GDExtensionMainLoopCallbacks *callbacks) {
    if (callbacks) original_loop = *callbacks;
    if (const auto real = loop_register()) real(library, callbacks);
}

// The engine keeps one set of main loop callbacks per extension, so ours must carry the original's.
GDExtensionInterfaceFunctionPtr original_api(const char *name) {
    if (!std::strcmp(name, "register_main_loop_callbacks") && loop_register()) {
        return reinterpret_cast<GDExtensionInterfaceFunctionPtr>(&note_original_loop);
    }
    return engine_api(name);
}

bool initialize_original(GDExtensionInterfaceGetProcAddress api, GDExtensionClassLibraryPtr library) {
    wchar_t path[32768];
    DWORD directory_end;
    if (!module_path(path, directory_end) || directory_end + ARRAYSIZE(original_dll) > ARRAYSIZE(path)) {
        return false;
    }
    CopyMemory(path + directory_end, original_dll, sizeof(original_dll));
    // Keep the module loaded for the lifetime of its callbacks and PE forwarders.
    HMODULE dll = LoadLibraryExW(path, nullptr,
            LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (!dll) {
        return false;
    }
    const auto init = reinterpret_cast<Init>(GetProcAddress(dll, entry_name));
    engine_api = api;
    engine_library = library;
    return init && init(original_api, library, &original);
}

bool initialize_localization(GDExtensionInterfaceGetProcAddress api, GDExtensionClassLibraryPtr library);

// What this start did. Plain data only: the handlers below also use it after a crash inside the work.
struct Report {
    wchar_t folder[32768]{};      // <game>\KR-AOS_Korean\ (empty until known)
    const char *result = "skipped";
    const char *reason = "internal_error";
    const char *language = "game";
    kraos::TableCheck check;
    bool mounted = false;         // the Korean table is in place
    bool korean_good = false;     // ko.json was read and is fine
    bool battle = false;          // the battle process (no screen)
    const char *scripts = "none"; // applied, or why the game's own scripts stay
    int script_count = 0, script_made = 0;
    unsigned script_ms = 0;
    char script_name[96]{};       // the script that stopped it
} report;

bool folder_file(wchar_t (&path)[32768], const wchar_t *name) {
    const int n = _snwprintf_s(path, ARRAYSIZE(path), _TRUNCATE, L"%ls%ls", report.folder, name);
    return report.folder[0] && n > 0;
}

// Write under a temporary name, then swap it in: a reader never sees half a file.
using kraos::replace_file;

// Leave a small record for the launcher (KR-AOS_Korean\_kraos_status.json):
// applied = Korean table mounted (missing = lines of the game's table that stay English, han = those
// of them written in Chinese characters), partial = Korean table mounted but the new lines could not be
// merged in, skipped = the game's own table kept (reason says why).
void write_status() {
    static wchar_t path[32768];
    char text[1024];
    const int n = std::snprintf(text, sizeof(text),
            "{\"result\":\"%s\",\"reason\":\"%s\",\"original_keys\":%zu,\"korean_keys\":%zu,\"missing\":%zu,\"han\":%zu,"
            "\"language\":\"%s\",\"scripts\":\"%s\",\"script_count\":%d,\"script_made\":%d,\"script_ms\":%u,\"script_name\":\"%s\","
            "\"loader\":\"v1.5.19\"}\n",
            report.result, report.reason, report.check.original_keys, report.check.korean_keys, report.check.missing,
            report.check.han, report.language, report.scripts, report.script_count, report.script_made, report.script_ms, report.script_name);
    if (n > 0 && n < static_cast<int>(sizeof(text)) && folder_file(path, report.battle ? L"_kraos_status_battle.json" : L"_kraos_status.json")) {
        replace_file(path, text, static_cast<DWORD>(n));
    }
}

void finish(const char *result, const char *reason) {
    report.result = result;
    report.reason = reason;
    write_status();
}

const wchar_t *wide(const Char16String &text) {
    return reinterpret_cast<const wchar_t *>(text.get_data());
}

// The packs with the Korean table, held until the game ends (the engine opens a pack again for every file in it).
// False when the file cannot be held: then it is not used. `bytes`: what it must hold, when we know that.
bool keep_pack(const String &path, const std::string *bytes = nullptr) {
    static kraos::Held &held = *new kraos::Held;
    kraos::HeldFile file = kraos::hold_file(wide(path.replace("/", "\\").utf16()), true);
    if (!file.file || (bytes && file.bytes != *bytes)) {
        return false;
    }
    held.push_back(std::move(file.file));
    return true;
}

// The engine reports a failed resize and leaves the array short: stop there, never copy into it.
PackedByteArray packed(const std::string &bytes) {
    PackedByteArray out;
    if (!bytes.empty()) {
        if (out.resize(static_cast<int64_t>(bytes.size())) != OK || out.size() != static_cast<int64_t>(bytes.size())) {
            throw std::bad_alloc();
        }
        std::memcpy(out.ptrw(), bytes.data(), bytes.size());
    }
    return out;
}

// The whole file, or empty when it is missing, empty or beyond max_table (then too_large is set).
std::string read_bytes(const String &path, bool *too_large = nullptr) {
    Ref<FileAccess> file = FileAccess::open(path, FileAccess::READ);
    if (file.is_null()) {
        return {};
    }
    const uint64_t size = file->get_length();
    if (size > kraos::max_table) {
        if (too_large) *too_large = true;
        return {};
    }
    const PackedByteArray data = file->get_buffer(static_cast<int64_t>(size));
    if (data.is_empty() || static_cast<uint64_t>(data.size()) != size) {
        return {};
    }
    return std::string(reinterpret_cast<const char *>(data.ptr()), static_cast<std::size_t>(size));
}

// [공개하지 않음 / not published] 게임 표에 새 줄이 생겼을 때, 합친 표(merged)를 묶음 파일(_kraos_merged.pck)로 만들어
// 다시 얹는 부분. 공개본은 언제나 false 이고, 이때 한국어 덧씌움은 그대로 남는다
// (새 줄은 반만 번역된 것처럼 보일 수 있다). 배포한 DLL 은 게임이 업데이트될 때 이 파일을 KR-AOS_Korean 폴더에 만든다.
bool mount_merged(ProjectSettings *, const String &, const String &, const std::string &) {
    return false;
}

String korean_folder() {
    return String::utf16(reinterpret_cast<const char16_t *>(report.folder)).replace("\\", "/").trim_suffix("/");
}

// v1.5.15: the Korean font the player picked in the full patch (KR-AOS_Korean\\_kraos_font.cfg), so that it stays
// after a game update. The same table and the same steps as Language._kr_face_font in the patched game script:
// the untouched font file, checked by SHA-256, gets the size and line height of ko.ttf in memory only.
// Anything wrong gives ko.ttf.
Ref<FontFile> picked_font(const String &assets, const Ref<FontFile> &base) {
    const std::string config = read_bytes(assets.path_join("_kraos_font.cfg"));
    const kraos::Face *face = nullptr;
    for (const kraos::Face &f : kraos::faces) {
        if (config.find(std::string("font=\"") + f.id + "\"") != std::string::npos) {
            face = &f;
        }
    }
    if (!face) {
        return base;
    }
    const String path = assets.path_join(face->file);
    // Read once: the bytes that are checked are the bytes that are used.
    PackedByteArray data = packed(read_bytes(path));
    Ref<HashingContext> sum;
    sum.instantiate();
    if (data.is_empty() || sum->start(HashingContext::HASH_SHA256) != OK || sum->update(data) != OK ||
            sum->finish().hex_encode() != String(face->sha256)) {
        return base;
    }
    const int64_t size = data.size();
    uint8_t *d = data.ptrw();
    if (size < 12) {
        return base;
    }
    std::map<int64_t, int> put;
    for (int64_t i = 0, n = (d[4] << 8) + d[5]; i < n; ++i) {
        const int64_t at = 12 + 16 * i;
        if (at + 16 > size) {
            return base;
        }
        const int64_t off = (static_cast<int64_t>(d[at + 8]) << 24) + (d[at + 9] << 16) + (d[at + 10] << 8) + d[at + 11];
        if (!std::memcmp(d + at, "head", 4)) {
            put[off + 18] = face->em;
        } else if (!std::memcmp(d + at, "hhea", 4)) {
            put[off + 4] = face->em;
            put[off + 6] = 65536 - face->em / 5;
            put[off + 8] = 0;
        } else if (!std::memcmp(d + at, "OS/2", 4) && off + 64 <= size) {
            put[off + 62] = ((d[off + 62] << 8) + d[off + 63]) & 65407;
        }
    }
    for (const auto &[at, value] : put) {
        if (at + 2 > size) {
            return base;
        }
        d[at] = static_cast<uint8_t>(value >> 8);
        d[at + 1] = static_cast<uint8_t>(value);
    }
    Ref<FontFile> font;
    font.instantiate();
    font->set_data(data);
    font->set("subpixel_positioning", base->get("subpixel_positioning"));   // the same rounding of widths
    if (!font->has_char(U'\uAC00')) {
        return base;
    }
    if (face->up != 0.0f) {
        font->set_extra_baseline_offset(0, -face->up);   // the engine counts down as positive
    }
    if (face->bold != 0.0f) {
        font->set_embolden(0, face->bold);
    }
    TypedArray<Ref<Font>> rest;
    rest.push_back(base);
    font->set_fallbacks(rest);
    chosen_font = true;
    return font;
}

void mount_korean() {
    const String assets = korean_folder();
    const String pack = assets.path_join("_kraos_overlay.pck");
    const String &active_pack = pack;
    if (!FileAccess::file_exists(active_pack)) {
        finish("skipped", "overlay_missing");
        return;
    }

    auto *settings = ProjectSettings::get_singleton();
    if (!settings) {
        finish("skipped", "mount_failed");
        return;
    }
    bool original_large = false, korean_large = false;
    const std::string original = read_bytes(language_table, &original_large);
    const std::string korean = read_bytes(assets.path_join("ko.json"), &korean_large);
    std::string merged;
    report.check = kraos::merge_tables(original.data(), original.size(), korean.data(), korean.size(), merged);
    if (!report.check.ok) {
        finish("skipped", original_large ? "original_too_large" : korean_large ? "korean_too_large" : report.check.reason);
        return;
    }
    report.korean_good = true;
    // Prepare a fresh font before mounting. The game adds this FontFile to its
    // fallbacks through Language._font_on, with the same defaults as v1.3.
    Ref<FontFile> font;
    font.instantiate();
    font->set_data(packed(read_bytes(assets.path_join("ko.ttf"))));   // empty when missing or too large: no letters then
    if (!font->has_char(U'\uD55C')) {
        finish("skipped", "font_failed");
        return;
    }
    font = picked_font(assets, font);
    auto keep_alive = std::make_unique<Ref<FontFile>>(font);
    if (!keep_pack(active_pack)) {
        finish("skipped", "overlay_not_held");
        return;
    }
    const bool mounted = settings->load_resource_pack(active_pack, true, 0);
    if (!mounted) {
        finish("skipped", "mount_failed");
        return;
    }

    // Keep the resource alive in the engine cache until SCENE teardown.
    cached_font = keep_alive.release();
    font->take_over_path(font_resource);
    report.mounted = true;
    // Look at the table the engine now gives, not only at ko.json: an overlay of another version (a missing line, or a
    // line worded in another way) is put right too.
    const std::string table = read_bytes(language_table);
    std::string given;
    if (!kraos::merge_tables(original.data(), original.size(), table.data(), table.size(), given).ok || report.check.missing || given != merged) {
        finish("partial", "merge_failed");   // stays when the lines below do not come through
        if (!mount_merged(settings, assets, active_pack, merged)) {
            return;
        }
    }
    finish("applied", report.check.reason);
}

// C++ failures (out of memory first of all) end in a reason, never in the game.
template <void (*work)()>
void reported() {
    try {
        work();
    } catch (const std::bad_alloc &) {
        finish(report.mounted ? "partial" : "skipped", "no_memory");
    } catch (...) {
        finish(report.mounted ? "partial" : "skipped", "internal_error");
    }
}

void activate_localization() {
    static wchar_t path[32768];
    DWORD directory_end;
    if (!module_path(path, directory_end) ||
            _snwprintf_s(report.folder, ARRAYSIZE(report.folder), _TRUNCATE, L"%lsKR-AOS_Korean\\", path) <= 0) {
        report.folder[0] = L'\0';
        return;
    }
    report.battle = kraos::no_screen(GetCommandLineW());
    const DWORD folder = GetFileAttributesW(report.folder);
    if (folder == INVALID_FILE_ATTRIBUTES || !(folder & FILE_ATTRIBUTE_DIRECTORY)) {
        report.folder[0] = L'\0';   // no Korean files at all: the game is on its own
        return;
    }
    reported<mount_korean>();
}

// The full patch without the launcher: before the engine reads the first game script, put our versions of the screen
// scripts together from the player's own files (scripts.json: which of their tokens stay, and the tokens we wrote),
// keep them in the player's Godot folder, and point the engine at them. Defilade.pck and Defilade.exe are not touched.
// All or nothing: one script we do not know, one result with another hash, one file that cannot be written, and
// nothing is mounted (the game's own scripts, with the Korean table as before).
// The battle process (no screen) gets only the scripts that word the report (battle.pck); its rules stay the game's own.

String kraos_sha256(const PackedByteArray &data) {
    Ref<HashingContext> sum;
    sum.instantiate();
    if (data.is_empty() || sum->start(HashingContext::HASH_SHA256) != OK || sum->update(data) != OK) {
        return {};
    }
    return sum->finish().hex_encode();
}

std::string plain(const Variant &text) {
    const CharString bytes = String(text).utf8();
    return std::string(bytes.get_data(), static_cast<std::size_t>(bytes.length()));
}

// A number of scripts.json (JSON gives floats). False when it is not a whole number of a sensible size.
bool whole(const Variant &from, int64_t &to) {
    if (from.get_type() != Variant::FLOAT && from.get_type() != Variant::INT) {
        return false;
    }
    const double v = static_cast<double>(from);
    if (!(v >= -static_cast<double>(kraos::max_script) && v <= static_cast<double>(kraos::max_script))) {
        return false;
    }
    to = static_cast<int64_t>(v);
    return static_cast<double>(to) == v;
}

// One rule of scripts.json. False when its form is not what we write.
bool read_rule(const Dictionary &row, kraos::ScriptRule &rule) {
    if (row.get("i", Variant()).get_type() != Variant::ARRAY || row.get("c", Variant()).get_type() != Variant::ARRAY ||
            row.get("o", Variant()).get_type() != Variant::ARRAY || !whole(row.get("k", Variant()), rule.values_end)) {
        return false;
    }
    const Array names = row["i"], values = row["c"], ops = row["o"];
    for (int64_t i = 0; i < names.size(); ++i) {
        const String name = names[i];
        std::u32string to;
        for (int64_t k = 0; k < name.length(); ++k) {
            to.push_back(static_cast<char32_t>(name.unicode_at(k)));
        }
        rule.names.push_back(std::move(to));
    }
    for (int64_t i = 0; i < values.size(); ++i) {
        std::string value;
        if (!kraos::from_base64(plain(values[i]), value)) {
            return false;
        }
        rule.values.push_back(std::move(value));
    }
    for (int64_t i = 0; i < ops.size(); ++i) {
        if (ops[i].get_type() != Variant::ARRAY || Array(ops[i]).size() != 3) {
            return false;
        }
        const Array from = ops[i];
        kraos::ScriptOp op;
        if (!whole(from[1], op.count)) {
            return false;
        }
        op.own = from[0].get_type() == Variant::STRING;
        if (op.own) {
            if (from[2].get_type() != Variant::ARRAY || !kraos::from_base64(plain(from[0]), op.bytes)) {
                return false;
            }
            const Array starts = from[2];
            for (int64_t k = 0; k < starts.size(); ++k) {
                op.starts.push_back(0);
                if (!whole(starts[k], op.starts.back())) {
                    return false;
                }
            }
        } else if (!whole(from[0], op.from) || !whole(from[2], op.shift)) {
            return false;
        }
        rule.ops.push_back(std::move(op));
    }
    return true;
}

std::string build_script(const PackedByteArray &raw, const Dictionary &row) {
    kraos::ScriptRule rule;
    if (raw.size() < 28 || std::memcmp(raw.ptr(), "GDSC", 4) || !read_rule(row, rule)) {
        return {};
    }
    const int64_t size = raw.decode_u32(8);
    PackedByteArray body = raw.slice(12);
    if (size) {
        if (size > static_cast<int64_t>(kraos::max_script)) {
            return {};
        }
        body = body.decompress(size, 2);   // 2: FileAccess.COMPRESSION_ZSTD
        if (body.size() != size) {
            return {};
        }
    }
    return kraos::assemble_script(std::string(reinterpret_cast<const char *>(body.ptr()),
            static_cast<std::size_t>(body.size())), static_cast<uint32_t>(raw.decode_u32(4)), rule);
}

// What script_store.hpp needs to know from the engine.
struct GameScripts {
    Dictionary rows;

    static String path(const std::string &name) { return String("res://") + String(name.c_str()); }
    Dictionary rule(const std::string &name, const std::string &sum) const {
        const Variant known = rows.get(String(name.c_str()), Variant());
        const Variant row = known.get_type() == Variant::DICTIONARY ? Dictionary(known).get(String(sum.c_str()), Variant()) : Variant();
        return row.get_type() == Variant::DICTIONARY ? Dictionary(row) : Dictionary();
    }
    bool read_already(const std::string &name) const { return ResourceLoader::get_singleton()->has_cached(path(name)); }
    std::string original(const std::string &name) const { return read_bytes(path(name) + String("c")); }
    std::string sha256(const std::string &bytes) const { return plain(kraos_sha256(packed(bytes))); }
    std::string result(const std::string &name, const std::string &sum) const { return plain(rule(name, sum).get("r", "")); }
    std::string build(const std::string &name, const std::string &sum, const std::string &raw) const {
        return build_script(packed(raw), rule(name, sum));
    }
};

const char *mount_scripts() {
    static kraos::Held &held = *new kraos::Held;   // open until the game ends: nobody can change what we have checked
    const String assets = korean_folder();
    const String rules = assets.path_join("scripts.json");
    if (FileAccess::file_exists(assets.path_join("_kraos_no_scripts.txt"))) {
        return "switched_off";
    }
    if (!FileAccess::file_exists(rules)) {
        return "none";
    }
    const String pack = assets.path_join(report.battle ? "battle.pck" : "remap.pck");
    const std::string text = read_bytes(rules);
    const Variant parsed = JSON::parse_string(String::utf8(text.data(), static_cast<int64_t>(text.size())));
    const Dictionary doc = parsed.get_type() == Variant::DICTIONARY ? Dictionary(parsed) : Dictionary();
    const std::string folder = plain(doc.get("folder", ""));
    GameScripts game{ doc.get("scripts", Dictionary()) };
    if (game.rows.is_empty() || !kraos::script_folder_ok(folder)) {
        return "rules_unreadable";
    }
    // The pack only says "read this script from that folder". It must be the one made together with these rules, and it
    // stays held: the engine opens it again for every script.
    const char *pack_name = report.battle ? "battle.pck" : "remap.pck";
    const Dictionary packs = doc.get("packs", Dictionary());
    kraos::HeldFile paths = kraos::hold_file(wide(pack.replace("/", "\\").utf16()), true);
    if (!paths.file) {
        return "pack_missing";
    }
    if (game.sha256(paths.bytes) != plain(packs.get(pack_name, ""))) {
        return "pack_differs";
    }
    std::vector<std::string> names, wanted;
    const Array all = game.rows.keys(), battle = doc.get("battle", Array());
    for (int64_t i = 0; i < all.size(); ++i) {
        names.push_back(plain(all[i]));
    }
    for (int64_t i = 0; i < battle.size(); ++i) {
        wanted.push_back(plain(battle[i]));
    }
    auto *settings = ProjectSettings::get_singleton();
    const Char16String home = settings->globalize_path(String("user://").path_join(String(folder.c_str()))).replace("/", "\\").utf16();
    std::string at;
    const char *why = kraos::prepare_scripts(game, names, report.battle ? wanted : names, wide(home), held, report.script_made, at);
    if (why) {
        std::snprintf(report.script_name, sizeof(report.script_name), "%s", kraos::script_path_ok(at) ? at.c_str() : "?");
        return why;
    }
    held.push_back(std::move(paths.file));   // everything that can run out of memory is done before the next line
    if (!settings->load_resource_pack(pack, true, 0)) {   // the only step that changes what the engine reads
        held.clear();
        return "mount_failed";
    }
    report.script_count = static_cast<int>(report.battle ? wanted.size() : names.size());
    return "applied";
}

void activate_scripts() {
    if (!report.folder[0] || !report.mounted) {
        return;   // no Korean table: the game's own scripts
    }
    const PackedStringArray args = OS::get_singleton()->get_cmdline_args();
    if (args.has("--script") || args.has("-s")) {
        return;
    }
    const ULONGLONG t0 = GetTickCount64();
    report.scripts = "internal_error";
    try {
        report.scripts = mount_scripts();
    } catch (const std::bad_alloc &) {
        report.scripts = "no_memory";
    }
    report.script_ms = static_cast<unsigned>(GetTickCount64() - t0);
    write_status();
}

#ifndef KRAOS_NO_LANGUAGE
// v1.5.13: the game saves the Korean choice as its Chinese slot (zh_CN) in display.cfg, so it showed
// Chinese whenever our files were gone. The game's Language class reads and saves the choice in another
// file when its static `file` is set, so that is set to a small file in our folder and the game's own
// setting is put to English. Nothing here runs unless the Korean table is in place.
//   No Korean table this time: only the setting is put to English (English instead of Chinese).

// "zh_CN" -> "en" (padded) in display.cfg, in place, checked by reading it again. False when the Chinese
// choice may still be there: the file is in use, read-only, or written in a way we do not take apart.
bool game_setting_to_english() {
    const String path = OS::get_singleton()->get_user_data_dir().path_join(game_settings);
    const Char16String name = path.replace("/", "\\").utf16();
    const std::string text = read_bytes(path);
    if (text.empty()) {   // a new player (no file yet), or a file we cannot read
        WIN32_FILE_ATTRIBUTE_DATA about{};
        return !GetFileAttributesExW(wide(name), GetFileExInfoStandard, &about) || (!about.nFileSizeLow && !about.nFileSizeHigh);
    }
    if (text.find("zh_CN") == std::string::npos) {
        return true;
    }
    if (!kraos::language_is(text, kraos::chinese_value)) {
        return kraos::language_value(text) != std::string::npos;   // another language, or not understood
    }
    HANDLE file = CreateFileW(wide(name), GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (file == INVALID_HANDLE_VALUE) {
        return false;
    }
    constexpr DWORD length = sizeof(kraos::english_value) - 1;
    LARGE_INTEGER at{};
    at.QuadPart = static_cast<LONGLONG>(kraos::language_value(text));
    char now[length + 1]{};
    const auto at_value = [&](const char *put) {   // nullptr: read what is there into `now`
        DWORD done = 0;
        return SetFilePointerEx(file, at, nullptr, FILE_BEGIN) &&
                (put ? WriteFile(file, put, length, &done, nullptr) : ReadFile(file, now, length, &done, nullptr)) && done == length;
    };
    bool ok = false;
    if (at_value(nullptr) && !std::memcmp(now, kraos::chinese_value, length)) {   // nobody changed it since
        ok = at_value(kraos::english_value) && at_value(nullptr) && !std::memcmp(now, kraos::english_value, length);
        if (!ok) {
            at_value(kraos::chinese_value);
        }
    }
    CloseHandle(file);
    return ok;
}

// Our small file: the player's last choice, Korean at first. False when it cannot be kept.
bool choice_ready(const String &path) {
    const auto good = [&path] {
        const std::string text = read_bytes(path);
        return kraos::language_is(text, kraos::chinese_value) || kraos::language_is(text, "\"en\"");
    };
    static constexpr char first[] = "[ui]\n\nlanguage=\"zh_CN\"\n";
    return good() || (replace_file(wide(path.replace("/", "\\").utf16()), first, sizeof(first) - 1) && good());
}

void choose_language() {
    const PackedStringArray args = OS::get_singleton()->get_cmdline_args();
    if (args.has("--script") || args.has("-s")) {
        return;   // runs without the game (the battle process does not come here)
    }
    auto *loader = ResourceLoader::get_singleton();
    Ref<Resource> script;
    if (loader && loader->exists(language_script)) {
        script = loader->load(language_script);
    }
    const bool whole = script.is_valid() && script->has_method("_kr_doc");   // the full patch reads ko.json by itself
    if (!report.mounted && !(whole && report.korean_good)) {
        report.language = game_setting_to_english() ? "english" : "kept";
        return;
    }
    if (script.is_null() || !script->has_method("players_game")) {
        report.language = "kept";
        return;
    }
    if (!script->call("players_game").booleanize()) {
        return;
    }
    report.language = "kept";   // everything stays as the game has it, unless all of this works
    const Variant before = script->get("file");
    const String choice = korean_folder().path_join("_kraos_language.cfg");
    if (before.get_type() != Variant::STRING || !String(before).is_empty() || !choice_ready(choice)) {
        return;
    }
    script->set("file", choice);
    if (String(script->get("file")) == choice && game_setting_to_english()) {
        report.language = "own";
    } else {
        script->set("file", before);
    }
}

// The handwriting fonts of the report have no Korean fallback of their own (Windows draws it). With ko.ttf that
// stays as it is; a picked font is used there too. The patched script does this by itself.
void dress_hand_fonts() {
    auto *loader = ResourceLoader::get_singleton();
    if (!loader || !chosen_font || !cached_font || hand_fonts || !report.mounted) {
        return;
    }
    Ref<Resource> script;
    if (loader->exists(language_script)) {
        script = loader->load(language_script);
    }
    if (script.is_null() || script->has_method("_kr_doc")) {
        return;
    }
    auto *kept = new TypedArray<Ref<Font>>();
    for (const char *path : { "res://Assets/UI/fonts/Caveat.ttf", "res://Assets/UI/fonts/PermanentMarker.ttf" }) {
        Ref<Font> hand;
        if (loader->exists(path)) {
            hand = loader->load(path);
        }
        if (hand.is_valid()) {
            TypedArray<Ref<Font>> rest = hand->get_fallbacks().duplicate();
            rest.push_back(*cached_font);
            hand->set_fallbacks(rest);
            kept->push_back(hand);
        }
    }
    hand_fonts = kept;
}

void start_language() {
    if (!report.folder[0] || report.battle) {
        return;
    }
    try {
        choose_language();
    } catch (...) {
        report.language = "failed";
    }
    try {
        dress_hand_fonts();
    } catch (...) {
    }
    if (std::strcmp(report.language, "game")) {
        write_status();
    }
}
#endif

void release_localization() {
    // Godot's resource store still exists at SCENE deinitialization.
    delete hand_fonts;
    hand_fonts = nullptr;
    delete cached_font;
    cached_font = nullptr;
}

bool guard_localization(void (*work)()) {
    __try {
        work();
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

void note_crash() {
    finish(report.mounted ? "partial" : "skipped", "internal_error");
}

void on_initialize(ModuleInitializationLevel level) {
    if (level == MODULE_INITIALIZATION_LEVEL_SCENE && !guard_localization(activate_localization)) {
        guard_localization(note_crash);
    }
    // Its own step: when it fails, the Korean table above stays. Mounting is its last act, so a crash before that
    // changes nothing; handles it had open stay open until the game ends.
    if (level == MODULE_INITIALIZATION_LEVEL_SCENE && !guard_localization(activate_scripts)) {
        guard_localization(write_status);       // says internal_error, not what the last start left there
    }
}

void on_deinitialize(ModuleInitializationLevel level) {
    if (level == MODULE_INITIALIZATION_LEVEL_SCENE) {
        guard_localization(release_localization);
    }
}

bool initialize_localization(GDExtensionInterfaceGetProcAddress api, GDExtensionClassLibraryPtr library) {
    GDExtensionBinding::InitObject binding(api, library, &localization);
    binding.register_initializer(on_initialize);
    binding.register_terminator(on_deinitialize);
    binding.set_minimum_library_initialization_level(MODULE_INITIALIZATION_LEVEL_SCENE);
    if (!binding.init()) {
        return false;
    }
    // The original GDExtension uses the engine library pointer as its token.
    // Give our godot-cpp wrappers a separate token while keeping the library pointer.
    godot::internal::token = &localization_binding_token;
    return true;
}

void run_callback(const GDExtensionInitialization &extension, GDExtensionInitializationLevel level,
        bool initializing) {
    const auto callback = initializing ? extension.initialize : extension.deinitialize;
    if (level < extension.minimum_initialization_level || !callback) {
        return;
    }
    __try {
        callback(extension.userdata, level);
    } __except (EXCEPTION_EXECUTE_HANDLER) {
    }
}

#ifndef KRAOS_NO_LANGUAGE
// Called once by the engine when everything is loaded, before the first scene starts (the game reads
// its language there, in Game._ready).
void combined_startup() {
    if (original_loop.startup_func) {
        original_loop.startup_func();
    }
    guard_localization(start_language);
}

void register_startup() {
    const auto real = loop_register();
    if (!real) {
        return;
    }
    GDExtensionMainLoopCallbacks callbacks = original_loop;
    callbacks.startup_func = combined_startup;
    real(engine_library, &callbacks);
}
#endif

void combined_initialize(void *, GDExtensionInitializationLevel level) {
    run_callback(original, level, true);
#ifndef KRAOS_NO_LANGUAGE
    if (level == GDEXTENSION_INITIALIZATION_CORE) {
        guard_localization(register_startup);
    }
#endif
    run_callback(localization, level, true);
}

void combined_deinitialize(void *, GDExtensionInitializationLevel level) {
    run_callback(localization, level, false);
    run_callback(original, level, false);
}

} // namespace

extern "C" GDExtensionBool sentry_gdextension_init(GDExtensionInterfaceGetProcAddress api,
        GDExtensionClassLibraryPtr library, GDExtensionInitialization *result) {
    if (!result) {
        return false;
    }
    __try {
        if (!initialize_original(api, library)) {
            return false;
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
    *result = original;

    __try {
        if (initialize_localization(api, library)) {
#ifndef KRAOS_NO_LANGUAGE
            result->minimum_initialization_level = GDEXTENSION_INITIALIZATION_CORE;   // run_callback keeps each side's own level
#else
            if (localization.minimum_initialization_level < result->minimum_initialization_level) {
                result->minimum_initialization_level = localization.minimum_initialization_level;
            }
#endif
            result->userdata = nullptr;
            result->initialize = combined_initialize;
            result->deinitialize = combined_deinitialize;
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        // The original callbacks already occupy result.
    }
    return true;
}
