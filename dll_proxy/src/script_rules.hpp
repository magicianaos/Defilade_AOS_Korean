// KR-AOS: put one patched script together from the player's own script and our difference.
// Plain C++ only (no Godot types), so it is tested without the game (tests/script_rules_test.cpp).
//
// The rules file holds no whole script of the game: only "keep tokens a..b of the player's own file" and the tokens
// we wrote (short pieces of those, such as names, can be the same as in the game). The rules file itself (scripts.json) and the tool that makes it are not published.
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace kraos {

struct ScriptOp {
    bool own = false;               // true: tokens we wrote, false: tokens kept from the player's file
    std::string bytes;              // own: the tokens
    std::vector<int64_t> starts;    // own: triples (token, line, column) of the lines that start in them
    int64_t from = 0, shift = 0;    // kept: first token, and how far its line numbers move
    int64_t count = 0;              // both: how many tokens
};

struct ScriptRule {
    std::vector<std::u32string> names;   // identifiers added after the player's
    std::vector<std::string> values;     // encoded constants added after the player's
    std::vector<ScriptOp> ops;
    int64_t values_end = 0;              // where the constants of the player's file end
};

// No number of a rule may be larger than this, so no sum of them can run over.
constexpr int64_t max_count = 1 << 24;
constexpr std::size_t max_script = 1u << 26;

inline bool within(int64_t v, int64_t low, int64_t high) {
    return v >= low && v <= high;
}

inline uint32_t get32(const std::string &b, std::size_t at) {
    uint32_t v;
    std::memcpy(&v, b.data() + at, 4);
    return v;
}

inline void put32(std::string &b, uint32_t v) {
    b.append(reinterpret_cast<const char *>(&v), 4);
}

// `body` is the unpacked inside of the .gdc (everything after its 12-byte head), `version` its format number.
// Gives the whole new .gdc (not compressed), or nothing when any number does not fit.
inline std::string assemble_script(const std::string &body, uint32_t version, const ScriptRule &rule) {
    constexpr uint32_t limit = static_cast<uint32_t>(max_count);
    const std::size_t size = body.size();
    if (size < 16) return {};
    const uint32_t names = get32(body, 0), values = get32(body, 4), lines = get32(body, 8), tokens = get32(body, 12);
    if (names > limit || values > limit || lines > limit || tokens > limit) return {};

    std::size_t at = 16;
    for (uint32_t i = 0; i < names; ++i) {
        if (size - at < 4) return {};
        const uint64_t step = 4 + 4ull * get32(body, at);
        if (step > size - at) return {};
        at += static_cast<std::size_t>(step);
    }
    const std::size_t names_end = at;
    if (rule.values_end < static_cast<int64_t>(names_end) || rule.values_end > static_cast<int64_t>(size)) return {};
    const std::size_t values_end = static_cast<std::size_t>(rule.values_end);
    at = values_end;
    if (16ull * lines > size - at) return {};
    std::map<int64_t, std::pair<int64_t, int64_t>> starts;   // token -> line, column
    for (uint32_t i = 0; i < lines; ++i) {
        starts[get32(body, at + 8ull * i)] = { get32(body, at + 8ull * i + 4), get32(body, at + 8ull * (lines + i) + 4) };
    }
    at += static_cast<std::size_t>(16ull * lines);
    std::vector<std::size_t> pos;
    pos.reserve(tokens + 1ull);
    for (uint32_t i = 0; i < tokens; ++i) {
        pos.push_back(at);
        if (at >= size) return {};
        const std::size_t step = static_cast<unsigned char>(body[at]) & 0x80 ? 8 : 5;
        if (step > size - at) return {};
        at += step;
    }
    pos.push_back(at);
    if (at != size) return {};

    std::string out_tokens, out_lines, out_columns;
    int64_t n = 0;
    bool lines_ok = true;
    const auto start = [&](int64_t token, int64_t line, int64_t column) {
        lines_ok = lines_ok && within(line, 0, max_count);
        put32(out_lines, static_cast<uint32_t>(token));
        put32(out_lines, static_cast<uint32_t>(line));
        put32(out_columns, static_cast<uint32_t>(token));
        put32(out_columns, static_cast<uint32_t>(column));
    };
    for (const ScriptOp &op : rule.ops) {
        if (op.count <= 0 || op.count > limit || n + op.count > limit || !within(op.shift, -max_count, max_count)) return {};
        if (op.own) {
            if (op.starts.size() % 3) return {};
            for (std::size_t k = 0; k < op.starts.size(); ++k) if (!within(op.starts[k], 0, k % 3 ? max_count : op.count)) return {};
            for (std::size_t k = 0; k < op.starts.size(); k += 3) start(n + op.starts[k], op.starts[k + 1], op.starts[k + 2]);
            if (op.bytes.size() > max_script - out_tokens.size()) return {};
            out_tokens += op.bytes;
        } else {
            if (op.from < 0 || op.from > tokens || op.count > tokens - op.from) return {};
            const std::size_t first = static_cast<std::size_t>(op.from), last = first + static_cast<std::size_t>(op.count);
            const std::size_t base = out_tokens.size();
            if (pos[last] - pos[first] > max_script - out_tokens.size()) return {};
            out_tokens.append(body, pos[first], pos[last] - pos[first]);
            if (op.shift) {
                for (std::size_t t = first; t < last; ++t) {          // the line number is the last 4 bytes of a token
                    const std::size_t line_at = base + pos[t + 1] - pos[first] - 4;
                    const int64_t moved = static_cast<int64_t>(get32(out_tokens, line_at)) + op.shift;
                    if (!within(moved, 0, max_count)) return {};
                    const uint32_t line = static_cast<uint32_t>(moved);
                    std::memcpy(&out_tokens[line_at], &line, 4);
                }
            }
            for (auto it = starts.lower_bound(op.from); it != starts.end() && it->first < op.from + op.count; ++it) {
                start(n + it->first - op.from, it->second.first + op.shift, it->second.second);
            }
        }
        n += op.count;
        if (!lines_ok) return {};
    }

    std::string out = "GDSC";
    out.reserve(size + out_tokens.size() + 4096);
    put32(out, version);
    put32(out, 0);                                                    // 0: the rest is not compressed
    put32(out, names + static_cast<uint32_t>(rule.names.size()));
    put32(out, values + static_cast<uint32_t>(rule.values.size()));
    put32(out, static_cast<uint32_t>(out_lines.size() / 8));
    put32(out, static_cast<uint32_t>(n));
    out.append(body, 16, names_end - 16);
    for (const std::u32string &name : rule.names) {
        put32(out, static_cast<uint32_t>(name.size()));
        for (const char32_t c : name) put32(out, static_cast<uint32_t>(c) ^ 0xB6B6B6B6u);
    }
    out.append(body, names_end, values_end - names_end);
    for (const std::string &value : rule.values) out += value;
    if (out.size() + 2 * out_lines.size() + out_tokens.size() > max_script) return {};
    out += out_lines;
    out += out_columns;
    out += out_tokens;
    return out;
}

// Standard base64. False when the text is not base64.
inline bool from_base64(const std::string &text, std::string &out) {
    out.clear();
    if (text.size() % 4) return false;
    uint32_t bits = 0;
    int have = 0;
    std::size_t end = text.size();
    while (end && text.size() - end < 2 && text[end - 1] == '=') --end;
    for (std::size_t i = 0; i < end; ++i) {
        const char c = text[i];
        const int v = c >= 'A' && c <= 'Z' ? c - 'A' : c >= 'a' && c <= 'z' ? c - 'a' + 26 : c >= '0' && c <= '9' ? c - '0' + 52
                : c == '+' ? 62 : c == '/' ? 63 : -1;
        if (v < 0) return false;
        bits = bits << 6 | static_cast<uint32_t>(v);
        have += 6;
        if (have >= 8) {
            have -= 8;
            out.push_back(static_cast<char>(bits >> have & 0xFF));
        }
    }
    return true;
}

// "scripts/ui/example.gd" and nothing that could leave the folder or name another kind of file.
inline bool script_path_ok(const std::string &path) {
    if (path.size() < 12 || path.size() > 200 || path.compare(0, 8, "scripts/") || path.compare(path.size() - 3, 3, ".gd")) return false;
    for (const char c : path) {
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '/' || c == '.')) return false;
    }
    return path.find("..") == std::string::npos && path.find("//") == std::string::npos;
}

// The battle process is started with --headless. The engine takes that word for itself and leaves it out of
// OS.get_cmdline_args(), so look at the real command line (up to "--", where the game's own words begin).
inline bool no_screen(const std::wstring &line) {
    std::wstring word, before;
    bool quoted = false;
    for (std::size_t i = 0; i <= line.size(); ++i) {
        const wchar_t c = i < line.size() ? line[i] : L' ';
        if (c == L'"') {
            quoted = !quoted;
        } else if (!quoted && (c == L' ' || c == L'\t')) {
            if (word.empty()) continue;
            if (word == L"--" || word == L"++") return false;
            if (word == L"--headless" || (word == L"headless" && before == L"--display-driver")) return true;
            before = word;
            word.clear();
        } else {
            word.push_back(c);
        }
    }
    return false;
}

// The folder name in the player's Godot folder: "kr_aos_scripts_" + letters and digits.
inline bool script_folder_ok(const std::string &name) {
    constexpr char head[] = "kr_aos_scripts_";
    if (name.size() < sizeof(head) + 7 || name.size() > 60 || name.compare(0, sizeof(head) - 1, head)) return false;
    for (std::size_t i = sizeof(head) - 1; i < name.size(); ++i) {
        if (!((name[i] >= 'a' && name[i] <= 'z') || (name[i] >= '0' && name[i] <= '9'))) return false;
    }
    return true;
}

} // namespace kraos
