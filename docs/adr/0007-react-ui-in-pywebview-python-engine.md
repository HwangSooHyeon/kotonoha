# React 화면을 pywebview 창에 띄우고, 엔진은 Python으로 만든다

macOS와 Windows 양쪽에서 고급스러운 화면을 혼자 만들어야 하고, 기능 대부분은 이미지 처리와 머신러닝이다. 그래서 다음 구성을 쓰고, 둘을 실행 파일 하나로 묶어 배포한다.

- **화면**: React(TypeScript)로 만들고, `pywebview`(BSD)가 운영체제 내장 웹뷰(macOS WKWebView, Windows WebView2)로 자기 창을 띄운다.
- **엔진**: Python에 onnxruntime(모델 실행)과 OpenCV(이미지 처리)를 쓴다.

## Considered Options

- **Python + PySide6(Qt)**: 언어가 하나이고, 같은 구성인 comic-translate(Apache-2.0)를 참고하기 좋다. 하지만 고급스러운 화면을 만드는 데 손이 많이 들고, LGPL 예외가 필요하다. 기각.
- **Electron/Tauri + Python 사이드카**: 실행 환경이 둘이라 묶어서 배포하기가 까다롭다. 기각.
- **Rust(Tauri) 단일 구성**: 가장 빠르고 작지만 개발 난이도가 높고, 머신러닝 도구 선택지가 좁다. 기각.
- **플랫폼별 네이티브(SwiftUI + WinUI)**: 화면을 두 벌 만들어야 한다. 기각.

## Consequences

- 모델은 PyTorch가 아니라 ONNX 형식으로 변환해서 onnxruntime으로 돌린다. 실행 장치는 macOS에서 CoreML, Windows에서 DirectML이다.
- 식자 결과 미리보기와 최종 출력이 똑같아야 하므로, 글자 그리기는 엔진(Python) 한 곳에서만 한다. 화면은 엔진이 그린 결과를 보여 준다.
- Claude Code가 없으면 앱이 사용자 동의를 받고 Anthropic 공식 설치 프로그램으로 설치한다. 로그인은 `claude auth login`의 브라우저 흐름으로 한다. 이 흐름은 터미널 없이 동작한다(2026-11-29 검증, [결과](../research/2026-11-29-phase0-results.md)).
