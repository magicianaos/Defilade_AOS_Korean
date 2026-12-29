// Unit test for table_merge.hpp (KR-AOS v1.5.13). Build with MSVC:
//   cl /nologo /EHsc /std:c++17 /utf-8 /I..\src table_merge_test.cpp
//   table_merge_test.exe                                    (built-in cases)
//   table_merge_test.exe <zh_CN.json> <ko.json> <merged.json>
// 아래 표와 설정의 낱말·문장은 모두 시험용으로 지어낸 것이다. 게임의 글을 옮기지 않았다.
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iterator>
#include <string>

#include "language_pref.hpp"
#include "table_merge.hpp"

static int failures = 0;

static void check(const char *name, bool pass, const std::string &got = "") {
    std::printf("%s %s%s%s\n", pass ? "PASS" : "FAIL", name, pass ? "" : " got: ", pass ? "" : got.c_str());
    if (!pass) ++failures;
}

static void expect(const char *name, const std::string &orig, const std::string &ko, const char *reason,
        std::size_t missing, const std::string &want) {
    std::string out;
    const auto r = kraos::merge_tables(orig.data(), orig.size(), ko.data(), ko.size(), out);
    check(name, r.ok == !want.empty() && !std::strcmp(r.reason, reason) && r.missing == missing && out == want,
            std::string(r.reason) + " missing=" + std::to_string(r.missing) + " " + out);
}

static std::string read_file(const char *path) {
    std::ifstream f(path, std::ios::binary);
    return std::string(std::istreambuf_iterator<char>(f), std::istreambuf_iterator<char>());
}

static void write_file(const char *path, const std::string &data) {
    std::ofstream(path, std::ios::binary).write(data.data(), static_cast<std::streamsize>(data.size()));
}

int main(int argc, char **argv) {
    std::string out;
    if (argc >= 4) {
        const std::string orig = read_file(argv[1]), ko = read_file(argv[2]);
        const auto r = kraos::merge_tables(orig.data(), orig.size(), ko.data(), ko.size(), out);
        std::printf("ok=%d reason=%s original_keys=%zu korean_keys=%zu missing=%zu bytes=%zu\n", r.ok, r.reason,
                r.original_keys, r.korean_keys, r.missing, out.size());
        write_file(argv[3], out);
        return r.ok ? 0 : 3;
    }
    const std::string zh = R"({"locale":"zh_CN","lines":3,"messages":{"APPLE":"苹果","PEAR":"梨子","%d CUPS":"%d 杯"},"from":"x"})";
    expect("all_present_game_order_then_ours", zh,
            R"({"locale":"ko","messages":{"EXTRA":"추가","%d CUPS":"컵 %d","PEAR":"배","APPLE":"사과"}})", "all_keys_present", 0,
            R"({"locale":"zh_CN","lines":3,"messages":{"APPLE":"사과","PEAR":"배","%d CUPS":"컵 %d","EXTRA":"추가"},"from":"x"})");
    expect("missing_becomes_english", zh, R"({"messages":{"APPLE":"사과","%d CUPS":"컵 %d"}})", "new_keys_english", 1,
            R"({"locale":"zh_CN","lines":3,"messages":{"APPLE":"사과","PEAR":"PEAR","%d CUPS":"컵 %d"},"from":"x"})");
    expect("empty_and_non_string_korean_become_english", zh, R"({"messages":{"APPLE":"사과","PEAR":"","%d CUPS":1,"B":"나","C":"다"}})",
            "new_keys_english", 2, R"({"locale":"zh_CN","lines":3,"messages":{"APPLE":"사과","PEAR":"PEAR","%d CUPS":"%d CUPS","B":"나","C":"다"},"from":"x"})");
    expect("blank_korean_value_is_english", zh, R"({"messages":{"APPLE":"사과","PEAR":" \n\t","%d CUPS":"컵 %d"}})", "new_keys_english", 1,
            R"({"locale":"zh_CN","lines":3,"messages":{"APPLE":"사과","PEAR":"PEAR","%d CUPS":"컵 %d"},"from":"x"})");
    expect("written_twice_last_one", zh, R"({"messages":{"APPLE":"옛","PEAR":"배","%d CUPS":"컵 %d","APPLE":"사과"}})", "all_keys_present", 0,
            R"({"locale":"zh_CN","lines":3,"messages":{"APPLE":"사과","PEAR":"배","%d CUPS":"컵 %d"},"from":"x"})");
    expect("written_twice_last_blank", zh, R"({"messages":{"APPLE":"사과","PEAR":"배","%d CUPS":"컵 %d","PEAR":""}})", "new_keys_english", 1,
            R"({"locale":"zh_CN","lines":3,"messages":{"APPLE":"사과","PEAR":"PEAR","%d CUPS":"컵 %d"},"from":"x"})");
    expect("empty_korean_value_is_english", zh, R"({"messages":{"APPLE":"사과","PEAR":"","%d CUPS":"컵 %d"}})", "new_keys_english", 1,
            R"({"locale":"zh_CN","lines":3,"messages":{"APPLE":"사과","PEAR":"PEAR","%d CUPS":"컵 %d"},"from":"x"})");
    expect("missing_plain_gets_capitals_template_does_not",
            R"({"messages":{"A":"a","B":"b","C":"c","D":"d","Say \"hi\"\n":"x","%s cup":"y","Up":"z","UP":"w"}})",
            R"({"messages":{"A":"가","B":"나","C":"다","D":"라"}})", "new_keys_english", 4,
            R"({"messages":{"A":"가","B":"나","C":"다","D":"라","Say \"hi\"\n":"Say \"hi\"\n","SAY \"HI\"\u000a":"SAY \"HI\"\u000a","%s cup":"%s cup","Up":"Up","UP":"UP"}})");
    expect("missing_context_key_left_out", R"({"messages":{"A":"a","{kd}=Zeta":"泽塔","{n} cups":"x","B":"b","C":"c"}})",
            R"({"messages":{"A":"가","B":"나","C":"다"}})", "new_keys_english", 2,
            R"({"messages":{"A":"가","{n} cups":"{n} cups","B":"나","C":"다"}})");
    expect("loose_joints_left_out", R"({"messages":{"A":"a","B":"b"}})", R"({"messages":{"A":"가","B":"나","%s and %s":"%s 및 %s","%s after %s":"%s, %s 경과"}})",
            "all_keys_present", 0, R"({"messages":{"A":"가","B":"나"}})");
    expect("loose_joint_of_the_game_kept", R"({"messages":{"A":"a","%s and %s":"%s和%s"}})", R"({"messages":{"A":"가","%s and %s":"%s 및 %s"}})",
            "all_keys_present", 0, R"({"messages":{"A":"가","%s and %s":"%s 및 %s"}})");
    expect("korean_capitals_kept", R"({"messages":{"Blue cup":"x","A":"a"}})", R"({"messages":{"BLUE CUP":"파란 컵","A":"가"}})", "new_keys_english", 1,
            R"({"messages":{"Blue cup":"Blue cup","A":"가","BLUE CUP":"파란 컵"}})");
    const std::string one = R"({"messages":{"A":"가"}})";
    std::string ids, big = "{\"messages\":{\"A\":\"x\"";   // 1 known key of 100 / 1 of 50
    for (int i = 1; i < 100; ++i) {
        ids += ",\"ID" + std::to_string(i) + "\":\"x\"";
        if (i == 49) {
            const auto half = kraos::merge_tables((big + ids + "}}").data(), (big + ids + "}}").size(), one.data(), one.size(), out);
            check("big_update_keeps_known_lines", half.ok && half.missing == 49 && out.find("\"A\":\"가\"") != std::string::npos, half.reason);
        }
    }
    expect("ids_instead_of_english", big + ids + "}}", R"({"messages":{"A":"가"}})", "original_new_form", 99, "");
    const std::string han = R"({"messages":{"A":"a","苹果 NOW":"b","梨子":"c","New":"新"}})";
    const auto h = kraos::merge_tables(han.data(), han.size(), one.data(), one.size(), out);
    check("han_in_new_keys_counted", h.ok && h.missing == 3 && h.han == 2 && out.find("新") == std::string::npos, std::to_string(h.han));
    for (const std::string bad : {"\xFF", "\xC0\x80", "\xE4\xBD", "\xED\xA0\x80", "\xF5\x80\x80\x80", "\xE0\x80\x80"}) {
        const std::string table = "{\"messages\":{\"A\":\"" + bad + "\"}}";
        expect("bad_utf8_original", table, R"({"messages":{"A":"가"}})", "original_bad_text", 0, "");
        expect("bad_utf8_korean", R"({"messages":{"A":"a"}})", table, "korean_bad_text", 0, "");
    }
    expect("huge_original", std::string(kraos::max_table + 1, ' '), R"({"messages":{"A":"가"}})", "original_too_large", 0, "");
    expect("huge_korean", zh, std::string(kraos::max_table + 1, ' '), "korean_too_large", 0, "");
    expect("value_is_object", R"({"messages":{"A":{"one":"x"}}})", R"({"messages":{"A":"가"}})", "original_new_form", 0, "");
    expect("value_is_list_after_new_key", R"({"messages":{"N":"x","A":["x"]}})", R"({"messages":{"A":"가"}})", "original_new_form", 0, "");
    expect("broken_original", R"({"messages":{"APPLE":"苹果",)", R"({"messages":{"APPLE":"사과"}})", "original_bad_json", 0, "");
    expect("no_messages", R"({"locale":"zh_CN"})", R"({"messages":{"A":"가"}})", "original_bad_json", 0, "");
    expect("messages_is_list", R"({"messages":["A"]})", R"({"messages":{"A":"가"}})", "original_bad_json", 0, "");
    expect("empty_original", "", R"({"messages":{"A":"가"}})", "original_unreadable", 0, "");
    expect("empty_messages", R"({"messages":{}})", R"({"messages":{"A":"가"}})", "original_empty", 0, "");
    expect("broken_korean", zh, R"({"messages":{"APPLE":"사과" "PEAR":"배"}})", "korean_bad_json", 0, "");
    expect("trailing_garbage", zh, R"({"messages":{"APPLE":"사과"}} x)", "korean_bad_json", 0, "");
    expect("no_korean", zh, "", "korean_unreadable", 0, "");
    expect("empty_korean", zh, R"({"messages":{}})", "korean_empty", 3, "");
    expect("escaped_keys_match", R"({"messages":{"\u0041PPLE":"x","\ud83d\ude00 OK":"y","LINE\nTWO":"z"}})",
            "\xEF\xBB\xBF" R"({"messages":{"APPLE":"사과","😀 OK":"좋음","LINE\u000ATWO":"두 줄"}})", "all_keys_present", 0,
            R"({"messages":{"\u0041PPLE":"사과","\ud83d\ude00 OK":"좋음","LINE\nTWO":"두 줄"}})");
    expect("lone_surrogate", R"({"messages":{"\udc00":"x"}})", R"({"messages":{"A":"가"}})", "original_bad_json", 0, "");

    const auto pref = [](const char *name, std::string cfg, const std::string &want) {
        const std::string was = cfg;
        if (kraos::language_is(cfg, kraos::chinese_value)) {
            cfg.replace(kraos::language_value(cfg), std::strlen(kraos::english_value), kraos::english_value);
        }
        check(name, cfg == want && cfg.size() == was.size(), cfg);
    };
    pref("pref_chinese", "[sample]\nvalue=40\n\n[ui]\n\nflag=\"OFF\"\nlanguage=\"zh_CN\"\nsize=1.0\n",
            "[sample]\nvalue=40\n\n[ui]\n\nflag=\"OFF\"\nlanguage=\"en\"   \nsize=1.0\n");
    pref("pref_crlf", "[ui]\r\nlanguage=\"zh_CN\"\r\n", "[ui]\r\nlanguage=\"en\"   \r\n");
    for (const char *same : {"", "[ui]\nlanguage=\"en\"\n", "[ui]\nsize=1\n", "[other]\nlanguage=\"zh_CN\"\n",
                 "[sample]\nname=\"a\n[ui]\nlanguage=\"\nzh=1\n", "[ui]\nnote=\"x\\\"\nlanguage=\\\"zh_CN\\\"\"\n", "[ui]\nlanguage=\"zh_CN"}) {
        pref("pref_left_alone", same, same);
    }
    // [공개하지 않음] 합친 표를 파일로 만드는 부분의 시험
    std::printf("%s %d failure(s)\n", failures ? "FAILED" : "ALL PASS", failures);
    return failures ? 1 : 0;
}
