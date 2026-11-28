# 식자 글꼴 조사 (2026-11-28)

목표: 기본 글꼴을 공식 번역에서 쓰는 글꼴과 비슷하게 맞춘다. 앱에는 재배포가 허용된 글꼴만 넣고([ADR-0003](../adr/0003-apache-2-permissive-dependencies-only.md)), 사용자 PC에 공식 글꼴이 설치돼 있으면 그것을 우선 쓴다.

검증 표시는 다음과 같다.

- **[V]**: 1차 출처(라이선스 파일, 제작사 페이지, google/fonts `METADATA.pb`)로 확인함
- **[S]**: 2차 출처(업계 분석, 레터러 인터뷰, 커뮤니티 글)
- **[U]**: 확인 안 됨. 관례이거나 판단

## 라이선스 규칙

- **OFL 글꼴은 Apache-2.0 앱에 함께 넣을 수 있다.** 패밀리마다 폴더를 따로 두고 OFL.txt를 같이 넣는다.
- **예약 글꼴 이름(RFN)이 있는 글꼴은 수정하지 말고 원본 그대로 넣는다.** 서브셋이나 변환도 수정에 해당하므로, 수정하면 이름을 바꿔야 한다. 해당 글꼴: 源暎/GenEi, Nanum, Pretendard, Spoqa Han Sans, Source.
- **넣으면 안 되는 글꼴**:
  - CC Wild Words 등 Comicraft 글꼴: 앱에 넣으려면 앱 라이선스가 필요하다 [V](https://www.comicbookfonts.com/help_answer.asp?ID=12)
  - Anime Ace 등 Blambot 글꼴: 앱에 넣으려면 유료 임베딩 라이선스가 필요하다 [V](https://blambot.com/pages/licensing)
  - KoPub: 재배포를 허락하는 조항이 없다 [V]
  - やさしさアンチック: 프로그램에 넣는 것이 제한된다 [S]
- **배민 글꼴 원본**은 자체 라이선스다. 가능하면 Google Fonts의 OFL 판(Do Hyeon, Jua, Yeon Sung, Kirang Haerang)을 쓴다.

## 기본 글꼴 (앱에 넣는 것) / 설치돼 있으면 우선 쓰는 것

공식 관행이 확인된 정도는 다음과 같다.

- 영어: 공식 관행 [S], 역할별 관례 [V](Blambot 문법 가이드)
- 일본어: 공식 관행 [S/V]
- 한국어 정식판: 출처를 찾지 못했다 [U]. 기본값은 판단으로 정했다.
- 웹툰 플랫폼(WEBTOON, LINEマンガ 등): 확인하지 못했다 [U]

### 한국어

| 역할 | 기본 (넣는 것) | 설치돼 있으면 우선 |
|---|---|---|
| 대사 | Pretendard SemiBold (대체: Noto Sans KR) | 윤고딕 520, 산돌고딕 Neo, Apple SD 산돌고딕 Neo, 맑은 고딕 |
| 외침 | Pretendard ExtraBold (극단적일 때: Black Han Sans) | 윤고딕 530 이상 |
| 생각 | 나눔스퀘어라운드 | — |
| 속삭임 | Pretendard Light | — |
| 기계음 | 갈무리11 (화면 글자) | — |
| 내레이션 | 마루 부리 | 윤명조 |
| 속말 | 나눔손글씨 펜 | — |
| 효과음 | Black Han Sans (붓글씨풍: East Sea Dokdo) | Soul 무풍지대, 주간만화 |
| 주석 | Pretendard Bold, 작게, 흰 테두리 | 윤고딕 |

### 일본어

| 역할 | 기본 (넣는 것) | 설치돼 있으면 우선 |
|---|---|---|
| 대사 (세로) | 源暎アンチック N (OFL, 만화용 안틱체) | アンチックAN+ / 太ゴB101, アンチックセザンヌ, イワタアンチック |
| 대사 (가로, 웹툰) | 源暎アンチック P | 위와 같음 |
| 외침 | 源暎ゴシックKL, 분노에는 Reggae One | コミックレゲエ, 新ゴ U, ニューロダン |
| 생각 | Zen Maru Gothic | スーラ, ヒラギノ丸ゴ, ナール, コミックミステリ |
| 속삭임 | 源暎アンチック를 작게 | 대사와 같음 |
| 기계음 | 源暎ラテゴ, 화면 글자는 DotGothic16 | スキップ |
| 내레이션 | Zen Old Mincho | マティス, リュウミン |
| 속말 | Klee One | — |
| 효과음 | Dela Gothic One | ラグランパンチ, ロウディ |
| 주석 | 源暎エムゴ Bold | 新ゴ / UD新ゴ |

일본어 기본 글꼴은 앱 안에서 세로쓰기(`vert`) 지원을 직접 확인해야 한다(아직 안 함).

### 영어

| 역할 | 기본 (넣는 것) | 설치돼 있으면 우선 |
|---|---|---|
| 대사 | Comic Neue Regular/Bold (Wild Words와 똑같은 무료 글꼴은 없다) | CC Wild Words, Tight Spot, Samaritan Tall, Anime Ace |
| 외침 | Comic Neue Bold Italic, 극단적일 때 Bangers | Wild Words Bold / Bold Italic |
| 생각 | Comic Neue Italic | Wild Words Italic |
| 속삭임 | Comic Neue Light Italic | Wild Words Italic |
| 기계음 | Comic Neue Italic, 화면 글자는 VT323 | Wild Words Italic |
| 내레이션 | Comic Neue Italic | — |
| 속말 | Shantell Sans | — |
| 효과음 | Bangers | Comicraft·Blambot 효과음 글꼴 |
| 주석 | Comic Neue Bold, 작게 | Wild Words |

## 남은 확인 거리

- 한국어 정식판 글꼴: 출판사별 정식판 3~5권의 스캔으로 글꼴을 식별한다.
- 웹툰 플랫폼 글꼴: 현재 연재작 스크린샷으로 같은 방식으로 식별한다.

## 출처

- 영어 업계 관행: <https://gizmodo.com/being-a-manga-letterer-is-more-than-having-a-fun-job-2000549285>, <https://swet.jp/members/article/manga_lettering_and_translation>, <https://blambot.com/pages/comic-book-grammar-tradition>
- 일본어: <https://ja.wikipedia.org/wiki/アンチック体>, <https://fontworks.co.jp/column/404/>, <https://note.com/soudakyoto_ikou/n/nd63330df85d8>, 源暎 글꼴 <https://okoneya.jp/font/>
- 한국어: 나눔 라이선스 <https://help.naver.com/service/30016/contents/18088>, Pretendard <https://github.com/orioncactus/pretendard>, 산돌 웹툰 추천 <https://www.sandollcloud.com/font-recommendations/article/282>
