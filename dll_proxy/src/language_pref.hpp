// KR-AOS v1.5.13: find the saved language in the game's display.cfg. Plain C++ only (no Godot types),
// so it is unit-tested with tests/table_merge_test.cpp.
//
// The Korean table sits in the game's Chinese slot (zh_CN). A saved zh_CN shows Chinese as soon as our
// files are gone, so the game's own setting is kept at "en" and our choice lives in our own folder.
#pragma once

#include <cstddef>
#include <string>

namespace kraos {

constexpr char chinese_value[] = "\"zh_CN\"";
constexpr char english_value[] = "\"en\"   ";   // same length: nothing else in the file moves
static_assert(sizeof(chinese_value) == sizeof(english_value), "in-place edit");

// Offset of the value of `language=` in section [ui] (the last one, as the game reads it), or npos.
// Text inside a quoted value (which may span lines) is never taken for a line of the file.
inline std::size_t language_value(const std::string &cfg) {
    std::size_t found = std::string::npos;
    bool in_text = false, in_ui = false, line_start = true;
    for (std::size_t i = 0; i < cfg.size(); ++i) {
        const char c = cfg[i];
        if (in_text) {
            if (c == '\\') ++i;
            else if (c == '"') in_text = false;
            continue;
        }
        if (line_start) {
            line_start = false;
            if (c == '[') {
                in_ui = cfg.compare(i, 4, "[ui]") == 0;
            } else if (in_ui && cfg.compare(i, 9, "language=") == 0) {
                found = i + 9;
            }
        }
        if (c == '"') in_text = true;
        if (c == '\n') line_start = true;
    }
    return found;
}

inline bool language_is(const std::string &cfg, const char *quoted) {
    const std::size_t at = language_value(cfg);
    return at != std::string::npos && cfg.compare(at, std::char_traits<char>::length(quoted), quoted) == 0;
}

} // namespace kraos
