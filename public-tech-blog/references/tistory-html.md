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
| `<style>`, `class`, `id` | 에디터의 HTML 블록 안에서 유지된 사례는 있다. HTML 모드에 그냥 붙였을 때의 동작은 확인되지 않았고, 스킨 CSS와 이름이 겹칠 수 있다 |
| `<script>`, `<iframe>` | 글에 필요 없고 막힐 위험이 크다 |
| 인라인 `<svg>`, SVG 그림 | SVG 업로드가 막혀 있고 인라인 동작은 확인되지 않았다 |
| 글자색이나 배경색 한쪽만 고정 | 스킨의 야간모드에서 글자가 안 보일 수 있다 |
| `var()`, `url()` | 외부 자원과 변수에 기대면 HTML 하나로 끝나지 않는다 |
| `<p>`의 위아래 여백 | 위 표의 `!important` 규칙에 진다. 바깥 `<div>`에 여백을 준다 |

## 야간모드

야간모드는 스킨이 본문 바깥에서 글자색과 배경색을 바꾸는 기능이다. 인라인 `style`은 스킨 CSS보다 우선하므로, 본문에 색을 고정하면 야간모드가 먹지 않는다. 인라인 `style`에는 `@media` 같은 조건도 쓸 수 없다. 그래서 두 모드에서 모두 통하는 값만 쓴다.

| 대상 | 쓰는 값 | 쓰지 않는 값 |
|---|---|---|
| 문단, 제목, 목록, 표, 그림 설명의 글자 | 색을 적지 않음 | 고정색, `color:inherit` |
| 문단 안의 링크, 굵은 글자, 인라인 코드 | `color:inherit` | 고정색 |
| 본문 전체 배경 | 적지 않음 | `background-color:#ffffff` |
| 도입·경고·인용 상자, 표 머리줄, 인라인 코드 배경 | 투명도가 낮은 `rgba()` | 불투명한 연한 색 |
| 테두리와 강조선 | 중간 밝기 색, `rgba(127,127,127,0.35)` | 흰색이나 검정에 가까운 색 |
| 코드 블록 | 어두운 배경과 밝은 글자를 한 요소에 함께 고정 | 둘 중 하나만 고정 |
| 그림 | 투명 PNG. 글자는 밝은 상자 위에만 | 바탕에 바로 쓴 글자 |

문단 같은 블록 요소에 `color:inherit`를 쓰면, 스킨이 그 요소에 직접 준 야간모드 색까지 막는다. 문단 안 요소는 둘러싼 문단의 색을 따르면 되므로 써도 된다.

검사 스크립트는 글자색과 불투명 배경색 중 하나만 고정한 요소를 오류로 잡는다.

표본 글에는 `rgba()`와 `color:inherit`가 없었다. `rgba()`가 지워지면 상자의 옅은 배경만 사라지고 글은 읽힌다.

링크는 `color:inherit`와 밑줄로 표시한다. 흰 바탕과 어두운 바탕 모두에서 대비 4.5 대 1을 넘는 한 가지 파란색이 없기 때문이다.

## 확인하지 못한 것

- base64 그림이 저장과 게시 뒤에도 남는지
- 글 하나의 최대 용량
- 티스토리 앱 화면에서의 표시

## 붙여 넣는 순서

1. 글쓰기 화면에서 `HTML` 모드로 바꾼다.
2. 결과 파일의 ` ```html ` 블록 안쪽만 복사해 붙여 넣는다. 울타리 줄은 빼고 복사한다.
3. 제목과 태그를 결과 파일에서 골라 넣는다.
4. 비공개로 저장하고 PC와 휴대폰에서 연다. 스킨에 야간모드가 있으면 켜고 끄며 본다. 그림 수와 표, 코드 블록을 확인한다.
5. [!] 저장 전에 기본 모드로 되돌리지 않는다. 모드를 바꾸다 코드나 본문이 사라졌다는 사용자 보고가 있다([사례 1](https://tistory.hi098123.com/103), [사례 2](https://github.com/dae0064-boop/seonggeul-content-hub/pull/75)).
6. 그림이 사라졌으면 `diagrams/`의 PNG를 에디터로 올려 같은 자리에 넣는다.
