# 티스토리 HTML 규격

조사일: 2026-12-15. 티스토리는 본문에서 쓸 수 있는 태그와 CSS 목록을 공개하지 않는다. 그래서 공식 공지, 티스토리가 배포하는 CSS, 게시된 글의 HTML을 근거로 안전한 범위를 정했다.

## 확인한 사실

| 항목 | 결과 | 근거 |
|---|---|---|
| HTML 편집 | 글쓰기 화면에서 지원 | [공지 2478](https://notice.tistory.com/2478) |
| 글 올리는 방법 | Open API 종료. 에디터에 붙여 넣어야 함 | [공지 2664](https://notice.tistory.com/2664) |
| 올릴 수 있는 그림 | JPG, PNG, GIF, WEBP 등. SVG는 불가. 변환 후 20MB까지 | [공지 2709](https://notice.tistory.com/2709) |
| `<p>` 위아래 여백 | `margin`과 `padding`이 `0 !important`로 지워짐 | 티스토리 배포 파일 `uselessPMargin.css` |
| `<figure>` 안의 그림 | `max-width: 100%` 적용 | 티스토리 배포 파일 `content.css` |
| 인라인 `style` | 게시 후에도 남음 | 아래 표본 조사 |

## 표본 조사

공개 블로그 7곳의 최근 글 82개에서 본문 HTML을 집계했다. 숫자는 그 속성을 쓴 글의 수다. 남아 있는 것만 보이므로, 없다고 해서 금지라는 뜻은 아니다.

- 인라인 CSS: `list-style-type` 61, `color` 49, `text-align` 37, `background-color` 23, `width` 20, `border-collapse` 18, `padding` 9, `font-family` 8, `height` 6, `border-left` 5, `border` 4, `margin` 4, `box-sizing` 3, `display` 3, `font-size` 2, `border-radius` 1, `line-height` 1, `text-decoration` 1
- 태그: `p`, `h2`, `h3`, `ul`, `ol`, `li`, `figure`, `figcaption`, `img`, `pre`, `code`, `a`, `blockquote`, `div`, `span`, `table`, `th`, `td`, `strong`
- `<style>`은 5개 글, `<script>`는 3개 글에 있었다.
- `data:` 그림은 0개였다.

## 쓰는 CSS

| 구분 | 속성 | 빠졌을 때 |
|---|---|---|
| 표본에서 확인 | `color` `background-color` `padding` `margin` `border` `border-left` `border-radius` `border-collapse` `box-sizing` `width` `height` `display` `font-size` `font-family` `line-height` `list-style-type` `text-align` `text-decoration` | 해당 없음 |
| 표본에 없음 | `max-width` `overflow-x` `overflow-wrap` `white-space` `word-break` `border-bottom` `font-weight` `vertical-align` | 모양만 조금 달라지고 글은 읽힌다 |

새 속성을 추가할 때는 `assets/tistory-style.json`과 `scripts/check_post.py`의 `ALLOWED_PROPS`를 함께 고친다. 빠져도 글이 읽히는 속성만 추가한다.

## 쓰지 않는 것

| 항목 | 이유 |
|---|---|
| `night_css` 외의 `<style>`, `ptb-post` 외의 `class`, `id` | 에디터의 HTML 블록 안에서 유지된 사례는 있다. HTML 모드에 그냥 붙였을 때의 동작은 확인되지 않았고, 스킨 CSS와 이름이 겹칠 수 있다 |
| `<script>`, `<iframe>` | 글에 필요 없고 막힐 위험이 크다 |
| 인라인 `<svg>`, SVG 그림 | SVG 업로드가 막혀 있고 인라인 동작은 확인되지 않았다 |
| 글자색이나 배경색 한쪽만 고정 | 스킨의 야간모드에서 글자가 안 보일 수 있다 |
| `var()`, `url()` | 외부 자원과 변수에 기대면 HTML 하나로 끝나지 않는다 |
| `<p>`의 위아래 여백 | 위 표의 `!important` 규칙에 진다. 바깥 `<div>`에 여백을 준다 |

## 야간모드

야간모드는 스킨이 본문 바깥에서 글자색과 배경색을 바꾸는 기능이다. 스킨마다 방식이 달라서, 색을 안 적는 것만으로는 부족하다.

| 스킨 방식 | 색을 안 적었을 때 | 막는 방법 |
|---|---|---|
| 바탕과 바깥 글자색만 바꿈 | 정상 | 없음 |
| 문단, 표 등에 짙은 색을 박아 두고 밤에는 바탕만 바꿈 | **검은 글자가 남음** | 모든 글자 요소에 `color:inherit` |
| 본문 바로 아래 요소에만 밤 색을 줌 | 표, 목록 등 안쪽 글자가 검게 남음 | 위와 같음 |
| 문단에만 밤 색을 주고 바깥 글자색은 그대로 둠 | 정상이지만 `color:inherit`를 주면 깨짐 | `night_css`가 바깥 글자색을 밝게 바꿈 |

그래서 두 가지를 함께 쓴다.

1. **인라인 `color:inherit`**: `p`, `h2`, `h3`, `li`, `th`, `td`, `figcaption`과 그 바깥 상자에 준다. 스킨이 박은 색을 이기고 본문 바깥 글자색을 따른다.
2. **`night_css`**: 조립 스크립트가 본문 앞에 넣는 한 줄짜리 `<style>`이다. 페이지에 `.dark`, `[data-theme="dark"]` 같은 밤 표시가 있으면 `ptb-post` 감싸기의 글자색을 밝게 바꾼다. 감싸기에 인라인 `color`를 적으면 이 규칙이 지므로 적지 않는다.

| 대상 | 쓰는 값 | 쓰지 않는 값 |
|---|---|---|
| 모든 글자 요소 | `color:inherit` | 고정색, 색 생략 |
| 본문 전체 배경 | 적지 않음 | `background-color:#ffffff` |
| 제목, 표 칸 배경 | `transparent` | 불투명한 연한 색 |
| 도입·경고·인용 상자, 표 머리줄, 인라인 코드 배경 | 투명도가 낮은 `rgba()` | 불투명한 연한 색 |
| 테두리와 강조선 | 중간 밝기 색, `rgba(127,127,127,0.35)` | 흰색이나 검정에 가까운 색 |
| 코드 블록 | 어두운 배경과 밝은 글자를 한 요소에 함께 고정 | 둘 중 하나만 고정 |
| 그림 | 투명 PNG. 글자는 밝은 상자 위에만 | 바탕에 바로 쓴 글자 |

### 측정 결과 (2026-12-15)

야간모드가 있는 공개 스킨 1종(`html[data-theme='dark']` 방식)의 실제 글 페이지에 본문을 끼워 Chrome에서 쟀다. 색을 안 적은 예전 HTML은 표 글자의 대비가 1.53 대 1이었다. 두 가지를 함께 쓴 HTML은 가장 낮은 곳이 8.83 대 1이었다(읽기 기준 4.5 대 1). 위 표의 나머지 방식은 흉내 낸 화면에서 쟀고 모두 8 대 1을 넘었다.

### 한계

- `<style>`과 `class`가 저장할 때 지워지면 1번만 남는다. 이때 표의 마지막 방식은 막지 못한다.
- 밤 표시 이름이 목록에 없는 스킨도 1번만 적용된다. 스킨의 이름을 확인해 `assets/tistory-style.json`의 `night_css`에 추가한다.
- `@media (prefers-color-scheme: dark)`는 쓰지 않는다. 기기만 야간모드이고 블로그는 밝은 경우 흰 바탕에 흰 글자가 된다.

링크는 `color:inherit`와 밑줄로 표시한다. 흰 바탕과 어두운 바탕 모두에서 대비 4.5 대 1을 넘는 한 가지 파란색이 없기 때문이다.

## 확인하지 못한 것

- base64 그림이 저장과 게시 뒤에도 남는지
- 야간모드용 `<style>`과 `class="ptb-post"`가 HTML 모드에서 저장한 뒤에도 남는지
- 글 하나의 최대 용량
- 티스토리 앱 화면에서의 표시

## 붙여 넣는 순서

1. 글쓰기 화면에서 `HTML` 모드로 바꾼다.
2. 결과 파일의 ` ```html ` 블록 안쪽만 복사해 붙여 넣는다. 울타리 줄은 빼고 복사한다.
3. 제목과 태그를 결과 파일에서 골라 넣는다.
4. 비공개로 저장하고 PC와 휴대폰에서 연다. 스킨에 야간모드가 있으면 켜고 끄며 본다. 그림 수와 표, 코드 블록을 확인한다.
5. [!] 저장 전에 기본 모드로 되돌리지 않는다. 모드를 바꾸다 코드나 본문이 사라졌다는 사용자 보고가 있다([사례 1](https://tistory.hi098123.com/103), [사례 2](https://github.com/dae0064-boop/seonggeul-content-hub/pull/75)).
6. 그림이 사라졌으면 `diagrams/`의 PNG를 에디터로 올려 같은 자리에 넣는다.
