# 메신저 게시판 입력용 CSS 적용 규칙

사내 메신저 게시판에 붙여넣은 HTML(웹 문서 마크업 언어)이 저장 정제(sanitize, 위험 마크업 제거)와 화면 렌더링(웹·데스크톱·모바일)을 모두 통과하도록 CSS(화면 꾸밈 규칙)를 적용하는 기준이다.

## 규칙 원천과 재확인 기준

- **원천 저장소**: `/data/workspace/messenger`
- **조사 날짜**: `2026-12-10`
- `[!]` 게시판 정제 규칙이나 D시안 표 CSS가 바뀌었으면 아래 원천 파일에서 최신 허용 목록과 동작을 다시 확인한다.

| 원천 파일 (`경로::심볼`) | 확인 내용 |
| --- | --- |
| `docs/ui/decisions/318.md` | 서버 허용 인라인 CSS 속성·함수 목록, 차단 항목, 편집기 변환 규칙 |
| `docs/ui/decisions/365.md` | `<style>` 본문 틀(`DocFrame`) 분기와 `:where([data-body-frame])` 범위 처리 |
| `apps/web/src/report/html.ts::safeHtml` | 웹 DOMPurify(HTML 보안 정제기) 설정 및 `<style>`·폼 태그 제거 |
| `apps/web/src/report/html.ts::growBlocks` | 블록 요소의 고정 `height`를 `min-height`로 바꾸는 보정 |
| `apps/web/src/board/PostView.tsx::PostBody` | `<style>` 유무에 따른 `DocFrame`과 `InlineBody` 표시 분기 |
| `apps/web/src/board/Write.tsx::persist` | 저장 직전 `data:image/*` 추출·첨부 업로드·`/gw/board/api/files/<id>` 치환 |
| `apps/web/src/board/body.ts::dataImages`, `decodeDataImage`, `swapSrc` | `data:` 그림 추출·디코딩·주소 치환 순수 함수 |
| `apps/web/src/components/d-doc-body.css` | D시안 본문 표 `!important` 덮어쓰기 및 다크 테마 흰 종이 막 |
| `packages/types/src/editor.ts::scrubTree`, `scrubDocument`, `trimBlankEdges` | 편집기 위험 태그·속성·`position` 제거 및 앞뒤 빈 줄 정리 |
| `packages/types/src/editor.ts::portableStyle`, `portableTree` | `background`·`border-<변>`·`margin`을 서버 허용 꼴로 고쳐 쓰기 |
| `apps/web/src/lib/paper.ts::paperOn`, `packages/api-client/src/mail-html.ts::mailHasColor` | 다크 테마에서 색 선언 본문을 흰 종이(`[data-paper]`)로 표시하는 판정 |
| `apps/mobile/src/components/modules/ModuleKit.tsx::sandboxDoc` | 모바일 WebView(앱 내장 웹 화면) 그릇 문서(`data-body-frame` 속성 없음) |

> 서버 정제 원본 구현은 그룹웨어 `easyone-approval` 저장소의 `backend/gw/common/sanitize.py`이며, 위 메신저 저장소 결정 문서와 유닛 코드가 그 허용 목록을 동기화해 관리한다.

---

## 1. 허용 인라인 CSS 속성·함수·값

### 1-1. 허용 CSS 속성 (47개)

- **글자·색·정렬 (10개)**: `color`, `background-color`, `font-family`, `font-size`, `font-style`, `font-weight`, `text-align`, `text-decoration`, `vertical-align`, `line-height`
- **크기 (4개)**: `width`, `height`, `min-width`, `max-width`
- **바깥 여백 (5개)**: `margin`, `margin-top`, `margin-right`, `margin-bottom`, `margin-left` (음수 여백 차단)
- **안쪽 여백 (5개)**: `padding`, `padding-top`, `padding-right`, `padding-bottom`, `padding-left`
- **테두리 (6개)**: `border`, `border-collapse`, `border-color`, `border-style`, `border-width`, `border-radius`
- **배치·줄바꿈 (17개)**: `display`, `flex`, `flex-direction`, `flex-wrap`, `flex-grow`, `flex-shrink`, `flex-basis`, `justify-content`, `align-items`, `align-self`, `grid-template-columns`, `grid-template-rows`, `grid-column`, `grid-row`, `gap`, `row-gap`, `column-gap`, `white-space`

### 1-2. 허용 CSS 함수 (7개)

- `rgb()`, `rgba()`, `hsl()`, `hsla()`, `calc()`, `repeat()`, `minmax()`

### 1-3. 허용 `display` 값 (14개)

- `block`, `inline`, `inline-block`, `flex`, `inline-flex`, `grid`, `inline-grid`, `table`, `table-row`, `table-cell`, `table-header-group`, `table-row-group`, `table-footer-group`, `list-item`

---

## 2. 차단·미허용 항목과 순수 인라인 `style` 통일 사유

### 2-1. 차단·제거되는 항목

| 구분 | 항목 | 처리 결과 |
| --- | --- | --- |
| CSS 단축 속성 | `background`, `border-top`, `border-right`, `border-bottom`, `border-left` 및 변별 하위 속성 | 서버 허용 목록 밖이라 선언 제거 |
| CSS 함수 | `var()`, `linear-gradient()`, `url()`, `image-set()`, `expression()`, `attr()` | 허용 외 함수 포함 선언 통째 제거 |
| 우선순위·이스케이프 | `!important`, 역슬래시(`\`) | 선언 통째 제거 |
| 배치 이탈 | `position`, `float`, 음수 `margin*`, `display: none` 등 | 화면 덮어쓰기 방지 차원에서 제거 |
| 장식 미허용 속성 | `box-shadow`, `box-sizing`, `letter-spacing`, `list-style`, `word-break`, `-webkit-text-size-adjust` | 서버 허용 목록 밖이라 선언 제거 |
| HTML 태그·속성 | `<style>`, `<script>`, `<link>`, `<iframe>`, `<form>`, `<input>`, `<button>`, `class`, `id`, `on*` 이벤트 속성 | 보안·스타일 오염 방지 차원에서 제거 |
| 외부 요청·위험 주소 | `http(s)://` 외부 자원(`src`·`href`·CSS `url()`), `javascript:` 주소 | 단일 문서 원칙 및 보안 위반 |

### 2-2. 왜 `<style>` 대신 순수 인라인 `style`로 통일하는가

- 서버는 `<style>`을 본문 맨 앞 하나로 모아 모든 선택자에 `:where([data-body-frame])`를 붙여 보존할 수 있다(`docs/ui/decisions/365.md`).
- 그러나 모바일 WebView 그릇(`apps/mobile/src/components/modules/ModuleKit.tsx::sandboxDoc`)의 `<html>`에는 `data-body-frame` 속성이 없어 `:where([data-body-frame])` 기반 `<style>`이 모바일에서 적용되지 않는다.
- 또한 `<style>`이 없는 경로(`InlineBody` → `safeHtml`)에서는 웹 정제가 `<style>`을 제거한다.
- 따라서 **웹·데스크톱·모바일 모두에서 동일하게 보이려면 `<style>`과 `class`를 0으로 두고 100% 허용 인라인 `style`만 사용**한다.

---

## 3. 범용 HTML·CSS 변환 표

기존 `<style>`·`class` 기반 HTML을 게시판용 인라인 HTML로 바꿀 때 아래 규칙을 적용한다.

| 항목 | 원본(깨지는 패턴) | 게시판용 변환 결과 | 사유 |
| --- | --- | --- | --- |
| 문서 껍데기·`<style>` | `<!DOCTYPE>`, `<html>`, `<head>`, `<meta>`, `<title>`, `<style>`, `<body>` | 제거하고 최상위 `<div style="...">` 단일 조각으로 통합 | `scrubTree`·`safeHtml`이 문서 머리·`<style>` 제거, 앞뒤 빈 줄 방지 |
| CSS 변수 | `var(--navy)` 등 사용자 정의 속성 | 고정 16진수 색값(`#1E3A5F` 등)이나 `rgba()`로 치환 | 서버 정제가 `var()` 포함 선언 제거 |
| `class`·`id` | `.hero`, `.card`, `#top` 등 | 속성 전량 제거, 계산된 스타일을 요소별 인라인 `style`로 이전 | 서버 정제가 `class`·`id` 제거 |
| 히어로 배경·그림자 | `background: linear-gradient(...)`, `box-shadow: ...` | `background-color: #1E3A5F; color: #FFFFFF;`로 대체, `box-shadow` 제거 | 그라디언트 선언이 날아가면 흰 배경+흰 글자 소실 사고 발생 |
| `background` 단축 | `background: #F8FAFC;` | `background-color: #F8FAFC; color: #1F2937;` | `background` 단축 미허용, 배경·글자색 쌍 명시 |
| 단변 테두리 | `border-left: 4px solid #3BA55C;`, `border-bottom: 1px solid #E5E7EB;` | `border-width: 1px 1px 1px 4px; border-style: solid solid solid solid; border-color: #E5E7EB #E5E7EB #E5E7EB #3BA55C;` | 단변 단축 미허용(`portableStyle`과 같은 4변 표기 사용) |
| 시맨틱·불릿 없는 목록 | `<header>`, `<section>`, `<figure>`, `<figcaption>`, `<footer>`, `list-style: none`인 `<ul>/<li>` | `<div>`, `<p>`, `<span>`으로 치환(텍스트·`<strong>`·`<b>`·표·이미지 유지) | `list-style: none` 미허용으로 불릿 노출 방지, 기본 태그 집합 안전 보장 |
| 2열 반응형 카드 | `display: grid; grid-template-columns: repeat(2, 1fr)` + `@media (max-width: 720px)` | `display: flex; flex-wrap: wrap; gap: 12px;` + 카드 `flex: 1 1 300px; min-width: 0;` (전체 폭은 `flex: 1 1 100%; min-width: 0;`) | `@media` 없이 데스크톱 2열·모바일 1열 자동 전환, 300px 미만에서도 가로 넘침 0 |
| 테두리 있는 이미지 | `<img style="width: 100%; border: 1px solid #E5E7EB;">` | 테두리·배경을 바깥 `<div>`로 옮기고 `<img>`는 `display: block; width: 100%; max-width: 100%; height: auto;` | `box-sizing` 미허용 환경에서 100%+2px 가로 넘침 방지 |
| 블록 고정 높이 | `<div style="height: 30px;">` | 아이콘·번호 배지 등은 `<span style="display: inline-flex; width: 30px; height: 30px; ...">` 사용 | `safeHtml` 내부 `growBlocks`가 블록 요소의 절대 `height`를 `min-height`로 변경 |
| 미허용 장식 속성 | `box-sizing`, `letter-spacing`, `word-break`, `list-style`, `@media print` | 제거 | 서버 허용 목록 밖 |

---

## 4. 자주 쓰는 인라인 템플릿 패턴

아래 인라인 `style` 조각은 모두 허용 속성 47개와 허용 함수 7개만 사용한다.

- **최상위 래퍼**:
  `max-width: 980px; margin: 0 auto; padding: 24px 20px 36px; background-color: #F4F6F9; color: #1F2937; border-radius: 16px; font-family: 'Pretendard', 'Noto Sans KR', 'Noto Sans CJK KR', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif; font-size: 15px; line-height: 1.7; display: flex; flex-direction: column; gap: 20px;`
- **어두운 상단 배너(히어로)**:
  `background-color: #1E3A5F; color: #FFFFFF; border-radius: 16px; padding: 28px 30px; min-width: 0;`
- **섹션 카드**:
  `background-color: #FFFFFF; color: #1F2937; border: 1px solid #E5E7EB; border-radius: 14px; padding: 24px 26px; min-width: 0;`
- **왼쪽 강조선 카드 (4변 표기)**:
  `flex: 1 1 300px; min-width: 0; border-width: 1px 1px 1px 4px; border-style: solid solid solid solid; border-color: #E5E7EB #E5E7EB #E5E7EB #3BA55C; background-color: #FBFEFC; color: #374151; border-radius: 10px; padding: 12px 16px;`
- **표 밑줄 전용 셀 (4변 표기)**:
  `padding: 10px 12px; text-align: left; vertical-align: top; color: #1F2937; border-width: 0 0 1px 0; border-style: none none solid none; border-color: currentcolor currentcolor #E5E7EB currentcolor;`

---

## 5. 핵심 함정과 등록·표시 주의

### `[!]` 등록 경로 주의 (`data:image/*` 그림 치환)

- 메신저 서버는 `data:`·`blob:` URI(자원 주소 표기)를 제거하고 `http`, `https`, 상대 경로(`/gw/board/api/files/<id>`)만 허용한다.
- 반면 메신저 웹 게시판 글쓰기 화면(`apps/web/src/board/Write.tsx::persist`)은 저장 직전 `dataImages`·`decodeDataImage`로 본문 안 `data:image/*`를 자동 추출해 첨부 파일로 업로드한 뒤 `/gw/board/api/files/<id>`로 치환한다(첨부 파일당 상한 200MiB(메비바이트), 본문 `body_html` 상한 2,000,000자).
- 따라서 base64 그림이 든 HTML은 **반드시 웹 글쓰기 화면의 HTML 탭에 붙여넣어 등록**한다. 게시판 등록 API(응용 프로그램 연결 창구)로 직접 보내면 그림이 모두 빠진다.

### `[!]` D시안 본문 표 `!important` 덮어쓰기

- `apps/web/src/components/d-doc-body.css`는 화면(`@media screen`)에서 `.bd-body` 내부 표에 다음 규칙을 `!important`로 덮어쓴다.
  - `table { border: 0 !important; border-collapse: collapse !important; }`
  - `td, th { border: 1px solid var(--appr-d-deep-line) !important; word-break: keep-all; overflow-wrap: break-word; }`
  - `th, td[style*='background' i], td[bgcolor] { background: var(--appr-d-deep-raised) !important; }`
- **대응**:
  1. `<th>` 글자색은 연회색 면(`--appr-d-deep-raised`) 위에서도 잘 보이는 짙은 색(예: `#1E3A5F`)을 지정한다. 어두운 `<th>` 배경 + 흰 글자 조합은 배경이 연회색으로 덮이며 글자가 사라지므로 금지한다.
  2. 기한·상태 강조 배지의 배경색은 `<td>`가 아니라 셀 안쪽 `<span>`에 지정해 `td[style*='background' i]` 덮어쓰기를 피한다.

### `[!]` 라이트·다크 테마 명암 대비

- 메신저 웹은 `paperOn` → `mailHasColor`로 본문의 색 선언을 감지하면 다크 테마에서 `.bd-body[data-paper]` 흰 종이 위에 다크 밝기 조절 막을 씌운다.
- 모든 `background-color` 지정 요소에는 글자색(`color`)을 짝으로 명시한다.
- 바닥글·캡션·보조 문구도 연한 회색 배경(`#F4F6F9` 등) 위에서 WCAG AA(웹 접근성 명암 대비 기준 4.5 대 1) 이상이 되도록 충분히 어두운 색(예: `#6B7280` 4.47 대 1 대신 `#4B5563` 6.98 대 1)을 사용한다.

### 참고: 로컬 파일 미리보기 인코딩

- 최종 HTML은 `<meta charset="utf-8">` 없는 단일 `<div>` 조각이다. 브라우저에서 로컬 파일(`file://`)로 직접 열면 브라우저 기본 인코딩이 UTF-8(유니코드 문자 인코딩)이 아닐 때 한글이 깨져 보일 수 있다. 게시판 HTML 탭 붙여넣기에는 영향이 없으며, 로컬 미리보기 시에는 UTF-8 래퍼 HTML에 넣어 확인한다.
