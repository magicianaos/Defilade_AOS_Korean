// KR-AOS v1.5.13: build the table the game reads from (a) the game's current language table and
// (b) the Korean table (ko.json). Plain C++ only (no Godot
// types), so it is unit-tested with tests/table_merge_test.cpp.
//
// Keys of the game's table are the English texts themselves. A key we have gets the Korean value,
// a key we do not have gets its own English text. The game's Chinese values are never copied.
// Member order and everything outside "messages" follow the game's current table. Korean lines the
// game's table does not list (texts from scripts) come after them.
//   "{kind}=WORD" keys carry a context mark, not a text: a missing one is left out and the game
//   then shows WORD itself.
//   Two joining templates (see loose_joint) are ours. After a game update they would put one Korean
//   word into every new English sentence, so they are left out here.
//   For a missing plain text the capitals form is added too. The game would otherwise show the
//   mixed-case text where it draws capitals.
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace kraos {

struct TableCheck {
    bool ok = false;
    const char *reason = "";      // short ASCII code written to the status file
    std::size_t original_keys = 0;
    std::size_t korean_keys = 0;
    std::size_t missing = 0;      // keys of the game's table that stay English
    std::size_t han = 0;          // those of them that carry Chinese characters themselves
};

// The game's table is about 1.5 MB. Anything far beyond that is not a language table.
constexpr std::size_t max_table = 64u * 1024 * 1024;

struct Member {
    std::string key;              // decoded
    std::string_view raw_key;     // as written, with quotes
    std::string_view raw_value;   // as written
    bool is_string = false;
    bool empty = false;           // a string value with nothing but spaces
};

class JsonScan {
public:
    JsonScan(const char *data, std::size_t size) : p_(data), end_(data + size) {}

    // Split the document into its top-level members and the members of "messages".
    // Returns false on malformed JSON or when "messages" is not an object.
    bool document(std::vector<Member> &top, std::vector<Member> &messages) {
        skip_bom();
        ws();
        bool found = false;
        if (peek() != '{' || !members(top, &messages, &found)) return false;
        ws();
        return found && p_ == end_;
    }

private:
    const char *p_;
    const char *end_;

    char peek() const { return p_ < end_ ? *p_ : '\0'; }
    bool take(char c) {
        if (p_ < end_ && *p_ == c) { ++p_; return true; }
        return false;
    }
    void ws() {
        while (p_ < end_ && (*p_ == ' ' || *p_ == '\t' || *p_ == '\n' || *p_ == '\r')) ++p_;
    }
    void skip_bom() {
        if (end_ - p_ >= 3 && static_cast<unsigned char>(p_[0]) == 0xEF &&
                static_cast<unsigned char>(p_[1]) == 0xBB && static_cast<unsigned char>(p_[2]) == 0xBF) {
            p_ += 3;
        }
    }
    static void utf8(std::string &out, std::uint32_t cp) {
        if (cp < 0x80) {
            out += static_cast<char>(cp);
        } else if (cp < 0x800) {
            out += static_cast<char>(0xC0 | (cp >> 6));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        } else if (cp < 0x10000) {
            out += static_cast<char>(0xE0 | (cp >> 12));
            out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        } else {
            out += static_cast<char>(0xF0 | (cp >> 18));
            out += static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
            out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        }
    }
    bool hex4(std::uint32_t &v) {
        if (end_ - p_ < 4) return false;
        v = 0;
        for (int i = 0; i < 4; ++i) {
            const char c = *p_++;
            v <<= 4;
            if (c >= '0' && c <= '9') v |= static_cast<std::uint32_t>(c - '0');
            else if (c >= 'a' && c <= 'f') v |= static_cast<std::uint32_t>(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') v |= static_cast<std::uint32_t>(c - 'A' + 10);
            else return false;
        }
        return true;
    }
    // Decode a JSON string (escapes resolved to UTF-8) into out.
    bool string(std::string &out) {
        if (!take('"')) return false;
        while (p_ < end_) {
            const char c = *p_++;
            if (c == '"') return true;
            if (static_cast<unsigned char>(c) < 0x20) return false;
            if (c != '\\') { out += c; continue; }
            if (p_ >= end_) return false;
            const char e = *p_++;
            switch (e) {
                case '"': out += '"'; break;
                case '\\': out += '\\'; break;
                case '/': out += '/'; break;
                case 'b': out += '\b'; break;
                case 'f': out += '\f'; break;
                case 'n': out += '\n'; break;
                case 'r': out += '\r'; break;
                case 't': out += '\t'; break;
                case 'u': {
                    std::uint32_t cp;
                    if (!hex4(cp)) return false;
                    if (cp >= 0xD800 && cp <= 0xDBFF) {
                        std::uint32_t lo;
                        if (!take('\\') || !take('u') || !hex4(lo) || lo < 0xDC00 || lo > 0xDFFF) return false;
                        cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                    } else if (cp >= 0xDC00 && cp <= 0xDFFF) {
                        return false;
                    }
                    utf8(out, cp);
                    break;
                }
                default: return false;
            }
        }
        return false;
    }
    bool number() {
        const char *start = p_;
        take('-');
        if (take('0')) {
        } else {
            if (!(peek() >= '1' && peek() <= '9')) return false;
            while (peek() >= '0' && peek() <= '9') ++p_;
        }
        if (take('.')) {
            if (!(peek() >= '0' && peek() <= '9')) return false;
            while (peek() >= '0' && peek() <= '9') ++p_;
        }
        if (peek() == 'e' || peek() == 'E') {
            ++p_;
            if (peek() == '+' || peek() == '-') ++p_;
            if (!(peek() >= '0' && peek() <= '9')) return false;
            while (peek() >= '0' && peek() <= '9') ++p_;
        }
        return p_ > start;
    }
    bool word(const char *w) {
        const char *q = p_;
        for (; *w; ++w, ++q) {
            if (q >= end_ || *q != *w) return false;
        }
        p_ = q;
        return true;
    }
    bool skip_value(int depth) {
        if (depth > 64) return false;
        const char c = peek();
        if (c == '"') { std::string s; return string(s); }
        if (c == '{') {
            ++p_;
            ws();
            if (take('}')) return true;
            for (;;) {
                ws();
                std::string k;
                if (!string(k)) return false;
                ws();
                if (!take(':')) return false;
                ws();
                if (!skip_value(depth + 1)) return false;
                ws();
                if (take(',')) continue;
                return take('}');
            }
        }
        if (c == '[') {
            ++p_;
            ws();
            if (take(']')) return true;
            for (;;) {
                ws();
                if (!skip_value(depth + 1)) return false;
                ws();
                if (take(',')) continue;
                return take(']');
            }
        }
        if (c == 't') return word("true");
        if (c == 'f') return word("false");
        if (c == 'n') return word("null");
        return number();
    }
    // One object. For the top level, "messages" is read into inner.
    bool members(std::vector<Member> &out, std::vector<Member> *inner, bool *found) {
        if (!take('{')) return false;
        ws();
        if (take('}')) return true;
        for (;;) {
            ws();
            Member m;
            const char *start = p_;
            if (!string(m.key)) return false;
            m.raw_key = std::string_view(start, static_cast<std::size_t>(p_ - start));
            ws();
            if (!take(':')) return false;
            ws();
            start = p_;
            if (inner && m.key == "messages") {
                if (*found || peek() != '{' || !members(*inner, nullptr, nullptr)) return false;
                *found = true;
            } else if (peek() == '"') {
                std::string value;
                if (!string(value)) return false;
                m.is_string = true;
                m.empty = value.find_first_not_of(" \t\r\n") == std::string::npos;
            } else if (!skip_value(1)) {
                return false;
            }
            m.raw_value = std::string_view(start, static_cast<std::size_t>(p_ - start));
            out.push_back(std::move(m));
            ws();
            if (take(',')) continue;
            return take('}');
        }
    }
};

inline bool context_key(const std::string &s) {   // {kind}=WORD
    std::size_t i = 1;
    if (s.empty() || s[0] != '{') return false;
    while (i < s.size() && s[i] != '}') ++i;
    return i > 1 && i + 1 < s.size() && s[i + 1] == '=';
}

inline bool valid_utf8(const char *data, std::size_t size) {
    const unsigned char *p = reinterpret_cast<const unsigned char *>(data), *end = p + size;
    while (p < end) {
        const unsigned char c = *p;
        if (c < 0x80) { ++p; continue; }
        const int more = c >= 0xC2 && c <= 0xDF ? 1 : (c & 0xF0) == 0xE0 ? 2 : c >= 0xF0 && c <= 0xF4 ? 3 : 0;
        if (!more || end - p <= more) return false;
        for (int i = 1; i <= more; ++i) if ((p[i] & 0xC0) != 0x80) return false;
        if ((c == 0xE0 && p[1] < 0xA0) || (c == 0xED && p[1] > 0x9F) || (c == 0xF0 && p[1] < 0x90) || (c == 0xF4 && p[1] > 0x8F)) return false;
        p += more + 1;
    }
    return true;
}

inline bool has_han(const std::string &s) {       // valid UTF-8 only
    for (std::size_t i = 0; i + 2 < s.size(); ++i) {
        const unsigned char a = static_cast<unsigned char>(s[i]);
        if ((a & 0xF0) != 0xE0) continue;
        const unsigned cp = (a & 15u) << 12 | (static_cast<unsigned char>(s[i + 1]) & 63u) << 6 | (static_cast<unsigned char>(s[i + 2]) & 63u);
        if ((cp >= 0x3400 && cp <= 0x9FFF) || (cp >= 0xF900 && cp <= 0xFAFF)) return true;
    }
    return false;
}

inline bool loose_joint(const std::string &s) {
    return s == "%s and %s" || s == "%s after %s";
}

inline bool has_marks(const std::string &s) {     // %s, %d, {name}: a template, never put in capitals
    return s.find_first_of("%{") != std::string::npos;
}

inline std::string capitals(std::string s) {
    for (char &c : s) if (c >= 'a' && c <= 'z') c = static_cast<char>(c - 'a' + 'A');
    return s;
}

inline void quote(std::string &out, const std::string &s) {
    static const char hex[] = "0123456789abcdef";
    out += '"';
    for (const char c : s) {
        const unsigned char u = static_cast<unsigned char>(c);
        if (c == '"' || c == '\\') {
            out += '\\';
            out += c;
        } else if (u < 0x20) {
            out += "\\u00";
            out += hex[u >> 4];
            out += hex[u & 15];
        } else {
            out += c;
        }
    }
    out += '"';
}

// merged is filled only when ok. The step back is limited to: a table that cannot be read, a table in
// another form (values that are not texts, or next to none of its keys known: ids instead of English),
// and a broken Korean table. A big update with many new lines is no reason: known lines stay Korean.
inline TableCheck merge_tables(const char *original, std::size_t original_size,
        const char *korean, std::size_t korean_size, std::string &merged) {
    TableCheck r;
    merged.clear();
    if (!original || !original_size) { r.reason = "original_unreadable"; return r; }
    if (!korean || !korean_size) { r.reason = "korean_unreadable"; return r; }
    if (original_size > max_table) { r.reason = "original_too_large"; return r; }
    if (korean_size > max_table) { r.reason = "korean_too_large"; return r; }
    if (!valid_utf8(original, original_size)) { r.reason = "original_bad_text"; return r; }
    if (!valid_utf8(korean, korean_size)) { r.reason = "korean_bad_text"; return r; }
    std::vector<Member> top, orig, ko_top, ko;
    if (!JsonScan(original, original_size).document(top, orig)) { r.reason = "original_bad_json"; return r; }
    if (!JsonScan(korean, korean_size).document(ko_top, ko)) { r.reason = "korean_bad_json"; return r; }
    std::unordered_set<std::string> keys;
    for (const Member &m : orig) {
        if (!m.is_string) { r.reason = "original_new_form"; return r; }
        keys.insert(m.key);
    }
    std::unordered_map<std::string, std::string_view> values;
    for (const Member &m : ko) {
        if (loose_joint(m.key) && !keys.count(m.key)) continue;
        if (m.is_string && !m.empty) values[m.key] = m.raw_value;   // written twice: the last one, like the game
        else values.erase(m.key);
    }
    for (const std::string &key : keys) {
        if (values.count(key)) continue;
        ++r.missing;
        if (has_han(key)) ++r.han;
    }
    r.original_keys = keys.size();
    r.korean_keys = values.size();
    if (keys.empty()) { r.reason = "original_empty"; return r; }
    if (values.empty()) { r.reason = "korean_empty"; return r; }
    if ((r.original_keys - r.missing) * 50 < r.original_keys) { r.reason = "original_new_form"; return r; }

    std::unordered_set<std::string> written;
    std::string lines;
    lines.reserve(original_size + korean_size);
    const auto put = [&](std::string_view key, std::string_view value) {
        if (!lines.empty()) lines += ',';
        lines += key;
        lines += ':';
        lines += value;
    };
    for (const Member &m : orig) {
        if (!written.insert(m.key).second) continue;
        const auto it = values.find(m.key);
        if (it != values.end()) {
            put(m.raw_key, it->second);
        } else if (!context_key(m.key)) {
            put(m.raw_key, m.raw_key);
            const std::string up = has_marks(m.key) ? m.key : capitals(m.key);
            if (up != m.key && !keys.count(up) && !values.count(up) && written.insert(up).second) {
                std::string text;
                quote(text, up);
                put(text, text);
            }
        }
    }
    for (const Member &m : ko) {
        const auto it = values.find(m.key);
        if (it != values.end() && written.insert(m.key).second) put(m.raw_key, it->second);
    }
    merged = "{";
    for (const Member &m : top) {
        if (merged.size() > 1) merged += ',';
        merged += m.raw_key;
        merged += ':';
        if (m.key == "messages") {
            merged += '{';
            merged += lines;
            merged += '}';
        } else {
            merged += m.raw_value;
        }
    }
    merged += '}';
    r.ok = true;
    r.reason = r.missing ? "new_keys_english" : "all_keys_present";
    return r;
}

// [공개하지 않음 / not published] 합친 표를 파일로 만드는 부분.

} // namespace kraos
