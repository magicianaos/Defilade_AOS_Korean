// Made from launcher/kr_fonts.py (the same table as Language.KR_FACES in the patched script). Do not edit by hand.
#pragma once

namespace kraos {

struct Face {
    const char *id;       // what _kraos_font.cfg holds
    const char *file;     // in KR-AOS_Korean
    const char *sha256;
    int em;               // units per em that gives the width of ko.ttf
    float up;             // baseline, as a part of the font height
    float bold;           // strokes made thicker while drawing
};

inline constexpr Face faces[] = {
    { "pretendard", "kr_font_pretendard.ttf", "5e1c548732af70873103066c16e1369b9a8a871f0b38c321a1d5bc73e43cea2d", 1969, 0.0000f, 0.00f },
    { "plex", "kr_font_ibmplexsanskr.ttf", "823c1956adf56c27c06b062725dfce23f266e4fd1366290f2957c8407482a817", 1000, 0.0417f, 0.00f },
    { "nanumgothic", "kr_font_nanumgothic.ttf", "f96298f9fb18e364d2370f4c3ce948ac67a2b61af992d7234bc15c42b033c674", 1033, 0.0000f, 0.00f },
    { "nanummyeongjo", "kr_font_nanummyeongjo.ttf", "60c0077fce069ba90ae97c0a3679f6eb3712e0ca637bdd0c15b72d335ec46db7", 1069, 0.0250f, 0.00f },
    { "gowundodum", "kr_font_gowundodum.ttf", "a6e457933227483a11758fd0947bc74422a106d46f0bf057fdaa5af94a30067d", 1064, 0.0000f, 0.40f },
    { "dohyeon", "kr_font_dohyeon.ttf", "35644be7f28e0a68a447b1f7af351dcde5674b870f24f7b5f43e26d00b4ab653", 870, -0.0125f, 0.00f },
    { "neodgm", "kr_font_neodgm.ttf", "77305267996073aae07bad9313dad2e306a4128e55bfafbed4c41558fee57b4d", 1125, 0.0583f, 0.00f },
};

} // namespace kraos
