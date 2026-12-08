/* 개발용 실행기 (macOS, dev.sh가 빌드한다): Python을 이 프로세스 안에서 띄운다.
   macOS는 창 모양(신호등 크기·간격, 창 모서리)을 주 실행 파일이 빌드된 SDK로 정한다. uv가 받은 python은 옛 SDK(14)로
   빌드돼 있어 `uv run kotonoha`의 창은 옛 모양이다. 이 파일을 지금 SDK로 빌드해 띄우면 배포 앱과 같은 창이 된다. */
#include <Python.h>

int main(int argc, char **argv) { return Py_BytesMain(argc, argv); }
