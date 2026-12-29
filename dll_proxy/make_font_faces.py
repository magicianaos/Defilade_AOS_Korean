"""launcher/kr_fonts.py 의 글꼴 표를 안전망 DLL 소스(src/font_faces.hpp)로 옮긴다. 표를 고치면 다시 돌리고 DLL 을 새로 만든다."""
import sys
from pathlib import Path
sys.dont_write_bytecode = True
S = Path(__file__).resolve().parents[1]
sys.path[:0]=[str(S/'launcher')]; import kr_fonts as F
rows=''.join('    { "%s", "%s", "%s", %d, %.4ff, %.2ff },\n'%(f['id'],f['file'],f['sha256'],round(f['upm']/f['scale']),f['up']/(F.ASCENT-F.DESCENT),f.get('bold',0)) for f in F.EXTRA)
(S/'dll_proxy/src/font_faces.hpp').write_text('''// Made from launcher/kr_fonts.py (the same table as Language.KR_FACES in the patched script). Do not edit by hand.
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
'''+rows+'''};

} // namespace kraos
''','utf8',newline='\n')
