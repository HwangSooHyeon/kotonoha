# dmgbuild 설정: 열면 왼쪽에 Kotonoha, 오른쪽에 Applications, 가운데 화살표 (끌어다 놓아 설치).
# packaging/macos/sign.sh 가 부른다: dmgbuild -s settings.py -D app=<Kotonoha.app> -D icon=<icon.icns> -D here=<이 폴더> Kotonoha <출력.dmg>
# (dmgbuild는 이 파일을 exec로 돌려 __file__ 이 없다. 그래서 폴더를 here 로 받는다)
# 배경과 자리는 make_background.py 와 맞춘다 (앱 (170, 190) · Applications (490, 190), 창 안쪽 660×400).
import os.path

HERE = defines["here"]  # noqa: F821
app = defines["app"]  # noqa: F821

format = "UDZO"
filesystem = "HFS+"
files = [app]
symlinks = {"Applications": "/Applications"}
icon = defines["icon"]  # noqa: F821  (마운트한 디스크 아이콘)

background = os.path.join(HERE, "background.png")  # background@2x.png 도 함께 찾아 레티나 TIFF로 묶는다
# 창 크기는 제목 막대를 포함한다: 안쪽 660×400 + 제목 막대 32 (macOS 26에서 잰 값, 2026-12-11).
# 경로 막대를 켜 둔 사람은 아래 28pt가 가려진다. 아래쪽은 비워 두었다.
window_rect = ((200, 160), (660, 432))
default_view = "icon-view"
show_status_bar = False
show_tab_view = False
show_toolbar = False
show_pathbar = False
show_sidebar = False
icon_size = 128
text_size = 13
icon_locations = {"Kotonoha.app": (170, 190), "Applications": (490, 190)}  # 아이콘 가운데 (pt)
