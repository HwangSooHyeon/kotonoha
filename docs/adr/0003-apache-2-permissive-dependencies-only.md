# Apache-2.0 오픈소스로 배포하고, 허용형 라이선스 코드와 모델만 쓴다

이 프로그램은 Apache-2.0 오픈소스로 무료 배포한다. 의존 코드와 모델 가중치도 허용형 라이선스(MIT, Apache-2.0, BSD, OFL 글꼴 등)만 쓴다. GPL을 받아들이면 기존 만화 번역기 코드를 더 많이 가져다 쓸 수 있지만, 단계마다 허용형 대안이 이미 있고, 나중에 비공개나 유료 배포로 바꿀 길을 남겨 두기 위해서다.

## Consequences

- 쓰지 않는 것:
  - GPL 코드: manga-image-translator, BallonsTranslator, comic-text-detector 등
  - AGPL 코드: ultralytics 런타임 등. YOLO 계열 모델은 ONNX로 변환해 onnxruntime으로만 돌린다.
  - 비상업(CC BY-NC 계열) 가중치와 연구 전용 가중치
- 라이선스가 명시되지 않은 가중치는 쓰지 않는다.
- 학습 데이터 출처가 불분명한 모델(예: Manga109 사용 여부)은 도입하기 전에 따로 확인한다.
- 글꼴은 OFL 등 재배포가 허용된 것만 번들한다.
