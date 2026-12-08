# v1 개발 계획

[제품 결정 요약](./product-decisions.md)과 [0단계 검증 결과](./research/2026-11-29-phase0-results.md)를 바탕으로 쓴다. 용어는 [GLOSSARY.md](../GLOSSARY.md)를 따른다. 모듈 설계는 "작은 인터페이스 뒤에 많은 동작을 숨기는 깊은 모듈"을 원칙으로 한다.

## 1. 전체 구조

```
┌──────────────── 데스크톱 앱 (실행 파일 하나) ────────────────┐
│  pywebview 창 ──▶ React 화면 (TypeScript, Vite)              │
│                    │  HTTP + SSE (127.0.0.1, 실행마다 새 토큰) │
│  Python 엔진 ◀──────┘                                          │
│   ├ 가져오기 ─ 작품 저장소 ─ 번역 작업 실행기                  │
│   ├ 캔버스 (페이지 / 웹툰 스트립)                               │
│   ├ 시각 처리 (감지·인식·글자 분할)   ← onnxruntime, CPU 기본    │
│   ├ AI (작품 분석·번역)  ── 제공자 어댑터 ── claude CLI / API 키 │
│   ├ 지우기 (채우기 / Telea / LaMa)                              │
│   ├ 식자 (가로·세로, 줄바꿈, 글꼴)                              │
│   └ 내보내기                                                    │
└──────────────────────────────────────────────────────────────┘
```

- **화면과 엔진 사이 통신**: 로컬 HTTP와 SSE(진행 상황을 화면으로 밀어 주는 방식)를 쓴다.
  - pywebview의 js_api보다 낫다고 본 이유: 개발 중에 화면을 브라우저(Vite)에서 바로 띄우고, 엔진은 따로 테스트할 수 있다.
  - 바깥에서 접근하지 못하도록 127.0.0.1에만 열고, 실행할 때마다 새로 만든 토큰을 요구한다.
- **기술 선택**:
  - 엔진: Python 3.13과 uv
  - 화면: React, TypeScript, Vite, TanStack Query. 편집 캔버스는 SVG 겹침 (계획은 Konva였다. M5 참고)
  - 묶기: PyInstaller. 부트로더 예외 조항이 있어서 앱 라이선스에 영향이 없다. 0단계 마일스톤에서 맥과 윈도우 빌드를 먼저 검증한다.

## 2. 모듈과 인터페이스

각 모듈의 인터페이스는 "호출하는 쪽이 알아야 하는 것"만 적었다. 시그니처는 대략적인 모양이다.

### 2.1 가져오기 `importing`

```python
plan_import(paths: list[Path], library: Library) -> ImportPlan   # 부수 효과 없음
commit_import(plan: ImportPlan, library: Library) -> list[BundleId]
```

- **ImportPlan**에 담기는 것:
  - 묶음 목록과 각 묶음의 원본 이미지(순서대로)
  - 화 나누기 추정
  - 형식 추정(페이지 만화 / 웹툰)
  - 작가, 제목, 권수
  - 기존 작품 후보와 추천
  - 사용자가 고친 내용
- **숨기는 것**:
  - zip, CBZ, 폴더를 훑는 일과 자연 정렬
  - ComicInfo.xml 읽기, 파일 이름 패턴 해석
  - 웹툰 조각 판별(폭이 같고 세로로 긴 이미지들)
  - 안전한 압축 해제(zip slip 방지)
- 표지·판권 페이지를 AI로 읽는 일은 `commit` 뒤에 번역 작업의 첫 단계로 넘긴다. 그래서 `plan_import`는 빠르고 결정적이다.

### 2.2 캔버스 `canvas`: 페이지 만화와 웹툰의 차이를 숨기는 이음매

```python
canvases(bundle) -> list[Canvas]          # 페이지 만화: 페이지 1장 = 캔버스 / 웹툰: 화 1개 = 스트립 캔버스
Canvas.image() -> np.ndarray              # 필요할 때 읽음(웹툰은 이어 붙인 스트립)
Canvas.windows(max_h) -> list[Window]     # 감지와 AI 호출용 겹치는 창
Canvas.write_back(edited, out_dir) -> list[Path]   # 원래 조각 경계와 파일명으로 다시 자름
```

- **불변 조건**: `write_back` 결과는 원본 이미지와 개수, 파일명, 크기가 같다.
- 아래쪽 모듈은 모두 캔버스 좌표로만 일한다. 원본 이미지가 페이지인지 조각인지 몰라도 된다.

### 2.3 시각 처리 `vision`

```python
find_text(canvas, source_lang) -> list[DetectedRegion]
# DetectedRegion: box, kind_hint(bubble_text/free_text), bubble_box, ocr_text, ocr_conf, glyph_mask
```

- 숨기는 것:
  - 창 단위 감지와 중복 제거
  - 언어별 인식기: 일본어는 Baberu, 한국어는 PP-OCRv5
  - 글자 분할(comic-text-mask)
  - 모델 파일 확인과 다운로드
  - onnxruntime 세션 관리
- 모델은 버전을 고정해 우리 GitHub Releases에서 받는다(체크섬 확인).

### 2.4 AI `ai`

```python
analyze(ctx: AnalysisInput, profile) -> BibleDraft            # 원작 정보 + 번역 방침 초안, 화/이야기 구분, 줄거리 요약
translate(batch: TranslationBatch, profile) -> list[RegionResult]
#   batch = 페이지(번호 표시한 창 이미지) + 영역(번호·상자·인식 결과) + 설정집 + 직전 페이지 번역문
#   RegionResult = is_text, kind, tone, speaker(+확신도), addressee, 교정 원문, 번역문, 문절 경계(일본어), 메모
shorten(region, text, capacity, profile) -> str               # 말풍선에 안 들어갈 때
```

- 숨기는 것:
  - 프롬프트와 JSON 스키마
  - 1~2페이지 단위 호출과 빠진 영역 재요청
  - 거절된 호출을 페이지 단위로 쪼개기, 이미지 없이 대사만 1회 재시도
  - 화면 언어로 설명 쓰기
- **제공자 이음매**(어댑터가 둘 이상이므로 실제로 쓰는 이음매다):

  ```python
  class Provider(Protocol):
      def complete(self, system: str, content: list[Block], schema: dict, model: str, effort: str) -> Completion
      # 오류 종류: LimitReached(reset_at?), Refused, Transient, BadOutput, AuthRequired
  ```

  - 어댑터: `ClaudeCodeCLI`(구독 로그인), `ClaudeAPI`(API 키), `OpenAIResponses`(SIWC 로그인 또는 API 키. 요청은 같고 토큰만 다르다)
  - 모델 이름으로 회사를 가른다: `gpt-…`는 OpenAI, 나머지는 Claude (`connect.Router`)
  - v1.x에 추가: Grok CLI, Gemini API

### 2.5 지우기 `cleaning`

```python
clean(image, regions: list[RegionToClean]) -> CleanResult    # 이미지, 영역별 마스크, 쓴 방법
```

- 방법은 고리 픽셀이 바탕색에 가까운 비율로 고른다: 단색 채우기 → Telea → LaMa.
- 텍스트 영역마다 원문의 잉크색과 테두리색을 추정해서 함께 돌려준다.
- **불변 조건**: 마스크 바깥 픽셀은 바뀌지 않는다. 테스트로 강제한다.

### 2.6 식자 `typesetting`

```python
typeset(image, placements: list[Placement], fonts: FontBook) -> TypesetResult   # 이미지, 영역별 보고(크기, 넘침, 검토 필요 표시)
# Placement = 기준 타원(원문 글자 중심 + 말풍선 크기), 번역문, 끊는 단위, 방향(가로/세로), 역할(어조·종류), 잉크·테두리
```

- 숨기는 것:
  - HarfBuzz 문자 배치(세로 vert/vrt2, 縦中横)
  - 글꼴 대체 체인
  - 끊는 단위(한국어 어절, 일본어 문절, 영어 단어)
  - 줄·열 균형 DP와 금칙
  - 페이지 단위 글자 크기
  - 넘칠 때의 처리 순서

### 2.7 작품 저장소 `library`

- 작품, 묶음, 화, 이야기, 설정집(원작 정보, 번역 방침), 번역 기록, 작업 상태를 저장한다. **SQLite 파일 하나와 자산 폴더**(마스크 조각, 얼굴 crop)로 되어 있다.
- 설정집이 바뀔 때마다 버전을 남긴다. 텍스트 영역마다 어느 설정집 항목에 기대어 번역됐는지 기록한다. 그래야 설정집을 고쳤을 때 영향받은 영역만 다시 번역할 수 있다.
- 저장 위치는 바꿀 수 있다. 설정집만 내보내고 가져오는 기능도 v1에 넣는다(2026-12-08, product-decisions "설정집 파일").

### 2.8 번역 작업 실행기 `jobs`

```python
enqueue(spec: JobSpec) -> JobId          # 묶음 × 번역 언어 × 모델 조합 × 처리 방식
pause / resume / cancel(job_id)
events() -> Iterator[JobEvent]           # 진행률, 시험 번역 대기, 한도 일시정지, 끝
```

- 숨기는 것:
  - 단계 순서: 표지 인식 → 감지·인식 → 작품 분석 → (시험 번역에서 멈춤) → 번역 → 지우기 → 식자
  - 단계별 체크포인트(다시 열면 이어서 함)
  - 대기열 규칙(같은 작품은 권수 순서)
  - 한도에 걸리면 자동 재개, 잠자기 방지

### 2.9 내보내기 `export`

```python
export(bundle_id, target_lang, options) -> list[Path]
```

- 형태: 입력과 같게, 폴더, zip, CBZ, PDF
- 이미지: 바뀌지 않은 원본 이미지는 바이트 그대로 복사한다
- CBZ: ComicInfo.xml의 언어 항목을 바꾼다
- M8에서 만든 모양: `ExportOptions`(형태, 이미지 포맷, 품질, 처리 범위, 위치)를 작품(`work.export`)과 작업(`JobSpec.export`)에 둔다.
  바뀐 페이지는 그릴 때 고른 포맷으로 인코딩하고(`Canvas.write_back(edited, opts)`), 내보내기는 나머지를 원본에서 복사하거나
  다시 저장한다. 형태만 바꾸면 지난 출력(`job.prev_output`)에서 다 그린 페이지를 꺼내 쓴다(스키마 5).

## 3. 데이터 모델 (요약)

```
work(id, title, author, display_lang)
bundle(id, work_id, source_path, format, order, source_lang)
chapter(id, bundle_id, index, title)        story(id, work_id)  chapter_story(chapter_id, story_id)
canvas(id, bundle_id, chapter_id, kind, source_files[], size)
region(id, canvas_id, box, bubble_box, kind, tone, speaker_id, addressee_id, speaker_conf,
       ocr_text, source_text, treatment, review_flags[])
character(id, work_id, name_source, description, visual_cues, face_asset)
address_relation(id, story_id, from_id, to_id, speech_level, form_of_address, since_chapter_id)
localization(work_id, target_lang, names{}, honorific_policy, terms{}, catchphrases{})
translation(region_id, target_lang, text, segments[], memo, model_profile, bible_version, status)
layout_override(region_id, target_lang, font_role, size, offset, direction, line_breaks)
cleaning(region_id, method, mask_asset)
job(id, bundle_id, target_lang, spec, stage, checkpoint, status)
```

M2에서 실제로 만든 스키마는 [`src/kotonoha/library.py`](../src/kotonoha/library.py)에 있다. 위 요약과 다른 점은 다음과 같다.

- 체크포인트는 따로 두지 않고 단계별 결과 행이 곧 체크포인트다: 캔버스의 `detected_at`, 작업의 `bible_version`, `job_canvas`의 `translated_at`·`rendered_at`, 작업의 `exported_at`.
- 감지 결과(`region`)는 묶음에 속해 번역 작업끼리 같이 쓰고, 번역 결과(`translation`)는 작업에 속한다. 같은 묶음을 다시 번역하면 감지는 건너뛴다.
- 설정집은 (작품, 번역 언어)별로 버전을 매긴 JSON 문서 하나로 두었다(M4). 문서 모양과 이어 쓰기, 바뀐 항목 찾기는 [`bible.py`](../src/kotonoha/bible.py)가 숨긴다.
  - 사람이 고칠 때마다 문서 전체가 새 버전이 된다. 항목별 표로 나누지 않아도 버전 둘을 비교하면 바뀐 항목이 나온다.
  - 텍스트 영역이 기댄 항목은 `translation.refs`(이름이 나온 인물, 쓴 용어)와 화자·상대, 페이지의 이야기(`job_canvas.story`)로 기록한다. 번역할 때 쓴 설정집 버전은 `translation.bible_version`에 남는다.
  - 얼굴과 근거 장면은 `scene` 표에 있다.
  - 원작 정보를 번역 언어끼리 함께 쓰는 일(M6): 설정집은 여전히 (작품, 번역 언어)마다 하나다. 둘째 언어의 작품 분석 단계는 먼저 분석한 언어의 설정집에서 원작 정보만 옮겨 오고(`bible.source_only`), 번역 방침만 채운다(`bible.localize`).
- 결과 편집(M5)은 위 요약의 `layout_override`와 `cleaning` 대신 다음처럼 두었다. 무엇을 다시 할지 정하는 규칙은 [`editing.py`](../src/kotonoha/editing.py)가 숨긴다.
  - 사람이 고친 처리 방식과 배치(크기, 글꼴, 글자 상자)는 `translation.edit` JSON에 둔다. 다시 번역할 까닭(화자를 고침, 다시 번역)은 `translation.redo`에 둔다.
  - 사람이 그려 넣은 영역은 `region` 행이다(`origin=user`, 읽기 전에는 `pending`). 지운 영역은 `removed`로 남겨 꼬리표 번호를 다시 쓰지 않는다. 마스크 붓은 캔버스마다 붓 자국 하나다.
  - 지운 자리 조각(`job_canvas.patch_*`)을 만든 입력을 `clean_key`로 남긴다. 다음에 같으면 지우기를 다시 하지 않고 식자만 다시 한다.
  - 편집 캔버스는 Konva 대신 SVG 겹침으로 그렸다. 지우기·식자는 엔진이 하고, 화면은 상자와 붓 자국만 그리기 때문이다.
- 웹툰(M6)은 위 요약의 `canvas(kind, source_files[])` 대신 `canvas.parts`(조각 경로·폭·높이 목록, 스키마 4)로 두었다. 페이지 만화 캔버스는 `parts`가 비어 있다.
  - 번역 호출 단위(창)는 저장하지 않고 텍스트 영역 위치에서 그때그때 나눈다(`JobPipeline.units`). 창의 체크포인트는 그 창 영역들의 번역 기록이다.

## 4. 마일스톤

모든 마일스톤은 "끝까지 동작하는 세로 조각"으로 만든다. **완료 기준**을 통과해야 다음으로 간다.

| # | 이름 | 내용 | 완료 기준 |
|---|---|---|---|
| **M0** | 뼈대와 배포 위험 제거 | 저장소 구조, uv와 Vite, pywebview 빈 창, PyInstaller로 맥(서명·공증)과 윈도우 빌드, GitHub Actions | 맥과 윈도우에서 실행 파일이 뜨고, 엔진의 `/health`를 화면에 표시 |
| **M1** | 명령줄 파이프라인 (페이지 만화, 일→한) | 가져오기, 캔버스, 시각 처리, AI(ClaudeCodeCLI), 지우기, 식자, 내보내기. 화면 없음 | 시험용 페이지 묶음 → 번역된 폴더. 바깥 픽셀 불변 테스트와 줄바꿈 단위 테스트 통과 |
| **M2** | 작품 저장소와 작업 실행기 | SQLite, 체크포인트, 일시정지와 재개, 한도 처리, 대기열 | 중간에 프로세스를 죽였다가 다시 켜면 이어서 끝남. 한도 오류를 흉내 내면 일시정지됨 |
| **M3** | 기본 화면 | 서재(작품 목록), 가져오기 미리보기, 작업 진행, 결과 보기(전후 비교) | 앱에서 zip을 끌어다 놓으면 번역본이 나옴 |
| **M4** | 시험 번역과 설정집 | 이야기마다 시험 번역 후 멈춤, 설정집 화면(얼굴과 근거 장면), 영향받은 영역만 다시 번역 | 이름 표기를 바꾸면 해당 대사만 다시 번역되고, 조사도 맞게 바뀜 |
| **M5** | 편집 1~3단계 | 번역문, 처리 방식, 화자 수정 / 크기·위치·줄바꿈 / 영역 추가·삭제, 마스크 붓 | 놓친 말풍선을 그려서 추가하면 그 영역만 번역되고 식자됨 |
| **M6** | 웹툰과 한국어 원문, 일·영 번역 언어 | 스트립 캔버스, PP-OCR, 일본어 세로·가로, 영어 식자, 효과음 주석 | 한→일·한→영, 일→영이 끝까지 동작. 웹툰을 원래 조각으로 출력 |
| **M7** | 연결과 모델 선택 | Claude Code 자동 설치와 로그인, API 키, 프리셋, 조합 비교 화면, 요금제 기반 추천 | 새 PC에서 첫 실행부터 번역까지 터미널 없이 됨 |
| **M8** | 마감 | 모델 다운로드 관리, 화면 언어 3개, 리퀴드 글래스, 내보내기 선택지, 업데이트 확인, 저작권과 데이터 안내 | v1 릴리스 후보 |

0단계에서 넘어온 미해결 항목은 아래 마일스톤에서 해결한다.

- M1: 흰 말풍선 바탕 판정, 짧은 어절 외톨이 줄, 겹치는 창에서 같은 영역을 한 번만 보내기
- M6: 한국어 효과음 위치(Claude가 찾은 것 + 사용자 확인)
- M8: 글꼴 굵기, 원문 글자 크기 추정, LaMa GPU 가속 → 측정만 하고 v1.x로 ([M8 결과](./research/2026-12-01-m8-results.md)).
  CoreML은 LaMa에서 CPU보다 느렸고, 글자 크기는 최대 크기가 아니라 페이지 단위 크기 규칙이 정하고 있었다.

## 5. 테스트 방침

- **저장소에 넣는 시험 원고**는 저작권 문제가 없는 것만 쓴다. 합성 페이지, 그리고 2차 이용이 허락된 작품(예: 『ブラックジャックによろしく』, 허락 조건 확인 필요)이다. `samples/`의 원고는 로컬 수동 확인용으로만 쓴다.
- **불변 조건 테스트**:
  - 지운 자리 바깥 픽셀은 바뀌지 않는다.
  - `write_back`의 출력은 파일 개수, 크기, 이름이 원본과 같다.
  - 단어 중간에서 줄을 바꾸지 않는다.
- **AI 테스트**: `Provider` 이음매에 기록된 응답을 재생하는 가짜 어댑터를 꽂아 결정적으로 돌린다. 실제 Claude 호출은 수동 품질 점검 스크립트로만 한다.
