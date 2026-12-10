---
name: meeting-board-html
description: 회의 녹취를 요약해 draw.io 다이어그램(2배 PNG)을 포함한 단일 HTML로 만들고, 사내 메신저 게시판 정제 규칙에 맞는 인라인 CSS로 다듬어 검사한다. "회의 녹취를 게시판 글로 정리해줘", "게시판에 정상적으로 보이게 CSS 다듬어", "HTML을 게시판용으로 바꿔줘" 요청에 사용한다. Claude Code 회사계정 전용.
---

# 회의 녹취 → 게시판 HTML

회의 녹취를 사내 메신저 게시판에서 깨지지 않는 단일 HTML(웹 문서 마크업 언어) 조각으로 만들거나, 이미 만든 HTML의 CSS(화면 꾸밈 규칙)를 게시판 정제(sanitize, 위험 마크업 제거) 통과 형식으로 변환하는 스킬이다.

대상: Claude Code 회사계정(`~/.claude/skills/`).

## 진입 경로

- **전체 파이프라인**: 회의 녹취에서 시작해 요약·다이어그램·단일 HTML 생성·검사까지 수행한다. 세부는 [references/pipeline.md](references/pipeline.md)를 따른다.
- **기존 HTML 변환**: 이미 만든 HTML에서 `<style>`·`class`·허용 밖 CSS를 제거하고 인라인 `style`로 바꾼다. 세부는 [references/board-css-rules.md](references/board-css-rules.md)를 따른다.

## 작업 순서

1. **녹취 정리(Markdown)**: 회의 녹취를 의제·결정 사항·담당자 단위의 `.md` 파일로 정리한다.
2. **압축·다이어그램 선정**: 태그를 뺀 본문을 3,000자 안팎으로 줄이고, 그림으로 보여줄 내용 4가지(의제 맵·브랜딩·로드맵·일정표)를 고른다.
3. **draw.io XML 생성**: Python으로 draw.io(`mxfile`, 다이어그램 저장 형식) XML(구조화 문서 형식)을 만든다. 렌더링 엔진(`mxGraph`)의 기본 색·글꼴이 섞이지 않도록 모든 요소에 색과 글꼴을 직접 지정한다.
4. **2배 해상도 PNG 렌더**: npm(자바스크립트 패키지 관리자)의 `mxgraph`와 Playwright Chrome(브라우저 자동화 도구)으로 다이어그램을 페이지별 PNG(무손실 그림 파일, 2배 해상도)로 렌더링한다.
5. **단일 HTML 조립(인라인 CSS)**: PNG를 base64(이진 자료를 문자로 바꾸는 인코딩)로 바꿔 HTML 파일 하나로 저장한다. 최종 HTML은 `<style>`·`class`·`id` 없이 게시판 허용 인라인 `style`만 남긴다(처음부터 인라인 템플릿으로 조립하거나, 마지막에 `<style>`을 인라인 `style`로 변환).
6. **정적 검사·시각 확인**:
   ```bash
   python3 <스킬 경로>/scripts/check_board_html.py <출력.html>
   ```
   위반 0건(종료 코드 0), 본문 글자 수(3,000자 안팎), 외부 요청 0건, 모바일 화면 가로 넘침 0건을 확인하고 스크린샷으로 점검한다.
7. **게시판 등록**: 메신저 웹 게시판 글쓰기 화면의 **HTML 탭**에 붙여넣어 등록한다.

## 주요 함정

- `[!]` **`<style>`·`class`·CSS 변수(`var()`)·그라디언트(`linear-gradient()`) 금지**: 서버 정제가 `class`·`var()`·`linear-gradient()`·단축 `background`·단변 `border-left` 등을 선언째 제거한다. 모바일 WebView(앱 내장 웹 화면)는 `<style>` 범위 속성(`data-body-frame`)이 없어 `<style>` 기반 꾸밈이 깨진다. 순수 인라인 `style`로만 작성한다.
- `[!]` **등록 경로 주의 (`data:` 그림)**: 메신저 서버는 `data:` URI(자원 주소 표기)를 저장 시 제거한다. 반드시 웹 글쓰기 화면의 **HTML 탭**으로 붙여넣어 저장해야 편집기가 `data:image/*`를 첨부 파일로 자동 업로드·치환한다. API(응용 프로그램 연결 창구)로 직접 전송하면 그림이 모두 빠진다.
- `[!]` **D시안 표 `!important` 덮어쓰기**: 게시판 보기 화면은 `th`와 배경 지정 `td`의 배경을 연회색으로 강제 덮어쓴다. `th` 글자는 짙은 색을 쓰고, 상태·기한 배지 배경은 `<td>`가 아니라 안쪽 `<span>`에 지정한다.
- `[!]` **라이트·다크 테마 대비**: 배경색을 넣은 모든 요소에 글자색(`color`)을 함께 지정하고, 바닥글·보조 문구도 WCAG AA(웹 접근성 명암 대비 기준 4.5 대 1) 이상을 유지한다.
- `[!]` **규칙 변동 확인**: 게시판 허용 목록은 메신저 저장소(`/data/workspace/messenger`, 조사일 2026-12-10) 기준이다. 규칙이 바뀌었으면 [references/board-css-rules.md](references/board-css-rules.md)에 적힌 원천 파일에서 최신 허용 목록을 다시 확인한다.

## 참고 문서와 스크립트

- [references/pipeline.md](references/pipeline.md): 녹취 정리 → draw.io 생성 → 2배 PNG 렌더 → 인라인 HTML 조립 → 검사 단계별 기준과 코드 조각
- [references/board-css-rules.md](references/board-css-rules.md): 메신저 게시판 허용 CSS 속성·함수, 차단 목록, 범용 변환 표, 원천 코드 경로
- `scripts/check_board_html.py`: 최종 HTML 정적 검사기(Python 3.9 표준 라이브러리 전용)
