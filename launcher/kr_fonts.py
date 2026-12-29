"""한글 글꼴 고르기(v1.5.15): 게임 설정 「한글 글꼴」 칸에서 고를 수 있는 글꼴 표.

글꼴 파일은 받은 원본 그대로 넣는다(이름·글자 수·형식을 바꾸지 않음 → OFL 예약 이름 문제 없음).
크기와 줄 높이는 게임이 파일을 읽은 뒤 메모리에서만 맞춘다: head.unitsPerEm 을 키우면 같은 크기에서 글자가 그만큼 작아지고,
hhea 의 오름·내림을 지금 글꼴(1.0 / -0.2)과 같게 적으면 줄 높이가 지금과 같아진다. 그래서 어느 글꼴을 골라도 칸 높이가 그대로다.
첫 줄(id 빈 글자)은 지금까지 쓰던 ko.ttf 이고 기본값이다. 파일이 없거나 SHA-256 이 다르면 언제나 ko.ttf 로 그린다.
"""
from __future__ import annotations

ASCENT, DESCENT, WIDTH = 1.0, -0.2, 0.92      # 지금 글꼴(ko.ttf)의 오름·내림·한글 한 글자 폭(em)

# id, 화면 이름, 파일, SHA-256, 원래 unitsPerEm, 크기 보정(1 = 그대로), 위로 올림(em), (bold = 그릴 때 획 두껍게), 라이선스 파일, 고지문 설명
FACES = [
    {'id': '', 'name': '본고딕(기본)', 'file': 'ko.ttf'},
    {'id': 'pretendard', 'by': 'Kil Hyung-jin', 'name': '프리텐다드', 'file': 'kr_font_pretendard.ttf', 'src': 'pretendard/Pretendard-SemiBold.ttf',
     'sha256': '5e1c548732af70873103066c16e1369b9a8a871f0b38c321a1d5bc73e43cea2d', 'upm': 2048, 'scale': 1.04, 'up': 0.0,
     'ofl': ('pretendard/LICENSE.txt', 'KR-AOS_Pretendard_OFL.txt'),
     'about': "Pretendard 1.3.9 SemiBold (© 2021 Kil Hyung-jin, Reserved Font Name 'Pretendard')", 'url': 'https://github.com/orioncactus/pretendard'},
    {'id': 'plex', 'by': 'IBM Corp.', 'name': 'IBM 플렉스', 'file': 'kr_font_ibmplexsanskr.ttf', 'src': 'ibmplexsanskr/IBMPlexSansKR-SemiBold.ttf',
     'sha256': '823c1956adf56c27c06b062725dfce23f266e4fd1366290f2957c8407482a817', 'upm': 1000, 'scale': 1.0, 'up': 0.05,
     'ofl': ('ibmplexsanskr/OFL.txt', 'KR-AOS_IBMPlexSansKR_OFL.txt'),
     'about': "IBM Plex Sans KR 1.001 SemiBold (© 2017 IBM Corp., Reserved Font Name 'Plex')", 'url': 'https://github.com/google/fonts/tree/main/ofl/ibmplexsanskr'},
    {'id': 'nanumgothic', 'by': 'NHN Corporation', 'name': '나눔고딕', 'file': 'kr_font_nanumgothic.ttf', 'src': 'nanumgothic/NanumGothic-Bold.ttf',
     'sha256': 'f96298f9fb18e364d2370f4c3ce948ac67a2b61af992d7234bc15c42b033c674', 'upm': 1000, 'scale': 0.968, 'up': 0.0,
     'ofl': ('nanumgothic/OFL.txt', 'KR-AOS_NanumGothic_OFL.txt'),
     'about': "나눔고딕 3.020 Bold (© 2010 NHN Corporation, Reserved Font Name 'Nanum' 등)", 'url': 'https://github.com/google/fonts/tree/main/ofl/nanumgothic'},
    {'id': 'nanummyeongjo', 'by': 'NHN Corporation', 'name': '나눔명조', 'file': 'kr_font_nanummyeongjo.ttf', 'src': 'nanummyeongjo/NanumMyeongjo-ExtraBold.ttf',
     'sha256': '60c0077fce069ba90ae97c0a3679f6eb3712e0ca637bdd0c15b72d335ec46db7', 'upm': 1024, 'scale': 0.958, 'up': 0.03,
     'ofl': ('nanummyeongjo/OFL.txt', 'KR-AOS_NanumMyeongjo_OFL.txt'),
     'about': "나눔명조 2.032 ExtraBold (© 2010 NHN Corporation, Reserved Font Name 'Nanum' 등)", 'url': 'https://github.com/google/fonts/tree/main/ofl/nanummyeongjo'},
    {'id': 'gowundodum', 'by': 'The Gowun Dodum Project Authors', 'name': '고운돋움', 'file': 'kr_font_gowundodum.ttf', 'src': 'gowundodum/GowunDodum-Regular.ttf',
     'sha256': 'a6e457933227483a11758fd0947bc74422a106d46f0bf057fdaa5af94a30067d', 'upm': 1000, 'scale': 0.94, 'up': 0.0, 'bold': 0.4,
     'ofl': ('gowundodum/OFL.txt', 'KR-AOS_GowunDodum_OFL.txt'),
     'about': '고운돋움 2.000 (© 2021 The Gowun Dodum Project Authors)', 'url': 'https://github.com/google/fonts/tree/main/ofl/gowundodum'},
    {'id': 'dohyeon', 'by': 'The Do Hyeon Project Authors', 'name': '도현', 'file': 'kr_font_dohyeon.ttf', 'src': 'dohyeon/DoHyeon-Regular.ttf',
     'sha256': '35644be7f28e0a68a447b1f7af351dcde5674b870f24f7b5f43e26d00b4ab653', 'upm': 1000, 'scale': 1.15, 'up': -0.015,
     'ofl': ('dohyeon/OFL.txt', 'KR-AOS_DoHyeon_OFL.txt'),
     'about': '도현 1.001 (© 2018 The Do Hyeon Project Authors)', 'url': 'https://github.com/google/fonts/tree/main/ofl/dohyeon'},
    {'id': 'neodgm', 'by': 'Eunbin Jeong (Dalgona.)', 'name': 'Neo둥근모', 'file': 'kr_font_neodgm.ttf', 'src': 'neodgm/neodgm.ttf',
     'sha256': '77305267996073aae07bad9313dad2e306a4128e55bfafbed4c41558fee57b4d', 'upm': 1024, 'scale': 0.91, 'up': 0.07,
     'ofl': ('neodgm/LICENSE.txt', 'KR-AOS_NeoDunggeunmo_OFL.txt'),
     'about': "Neo둥근모 1.601 (© 2017-2021 Eunbin Jeong (Dalgona.), Reserved Font Name 'Neo둥근모' 등)", 'url': 'https://github.com/neodgm/neodgm'},
]
EXTRA = FACES[1:]
FONT_CFG = '_kraos_font.cfg'      # 고른 값(게임 폴더 KR-AOS_Korean 안). 되돌리기 때 지우고 판올림 때는 남긴다
FILES = [name for f in EXTRA for name in (f['file'], f['ofl'][1])]

# [뺌] script_rows: 이 표를 게임 언어 스크립트에 넣을 글로 바꾸는 함수(스크립트 수정 규칙에서만 쓴다).
