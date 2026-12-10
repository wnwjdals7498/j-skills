# 회의 녹취 → 게시판 단일 HTML 파이프라인

회의 녹취록을 요약하고 draw.io 다이어그램을 2배 해상도 PNG(무손실 그림 파일)로 렌더링해, 메신저 게시판 규칙을 통과하는 단일 HTML(웹 문서 마크업 언어) 조각으로 완성하는 단계별 절차다.

---

## 1단계. 회의 녹취 정리 (Markdown)

- **입력**: 회의 녹취 원문(텍스트, STT(음성 문자 변환) 기록, 회의 메모).
- **출력**: 의제·결정 사항·담당자 단위로 정리한 `.md` 파일.
- **작업 요점**:
  1. 회의 기본 정보(일시·소요 시간·참석자·주재자)를 머리말에 모은다.
  2. 발언 흐름을 그대로 옮기지 말고 **의제별 논의 요지 → 확정 결정 사항 → 담당자·기한 → 미결 사항** 구조로 재편한다.
  3. 발언자별 의견 차이나 보류 근거가 중요하면 비교 항목으로 분리한다.
- **검사 기준**:
  - 확정 결정과 미결 사항이 섞여 있지 않다.
  - 담당자·기한이 언급된 항목은 빠짐없이 표로 정리됐다.
- **주의**: 녹취에 없는 일정·수치를 추측해 채우지 않는다. 불확실한 항목은 「추정」·「확인 필요」 대신 미결 항목으로 분리해 표시한다.

---

## 2단계. 본문 압축과 그림 4종 선정

- **입력**: 1단계 정리 `.md` 파일.
- **출력**: 본문 3,000자 안팎 요약본 + 다이어그램 4종 기획.
- **작업 요점**:
  1. 태그를 뺀 순수 본문 글자 수를 **3,000자 안팎**(권장 2,500~3,500자)으로 줄인다. 중복 설명과 장황한 발언 인용을 덜어내고 결론·근거·실행 항목만 남긴다.
  2. 글로 길게 풀기보다 한눈에 들어오는 내용 **4가지**를 골라 다이어그램으로 배치한다.
     - **그림 1 — 의제 맵**: 전체 회의 안건과 핵심 결론을 한 장으로 요약.
     - **그림 2 — 브랜딩(또는 개념·구조 비교)**: 서비스 이름·구성 요소·역할 구분 등 구조 시각화.
     - **그림 3 — 로드맵**: 단계별 목표·마일스톤(중간 목표)·전환 조건 흐름.
     - **그림 4 — 일정표**: 담당자·팀별 마감 일정과 선후 관계.
  3. 회의 주제에 따라 4종의 세부 명칭은 조정할 수 있으나, 본문 글과 그림 내용이 중복되지 않게 역할을 나눈다.
- **검사 기준**: 본문 3,000자 안팎, 그림 4종의 제목·핵심 노드·관계가 표나 목록으로 확정됐다.

---

## 3단계. Python으로 draw.io(`mxfile`) XML 생성

- **입력**: 2단계 다이어그램 4종 기획.
- **출력**: 페이지별 `<diagram>`이 담긴 `.drawio` 파일(또는 그림별 `.drawio` 4개).
- **`[!]` 핵심 주의 — `mxGraph` 기본 색·글꼴 혼입 방지**:
  - draw.io 렌더링 엔진(`mxGraph`)은 `style` 문자열에 빠진 속성을 자체 기본값(파란 테두리, 검정 글자, 영문 기본 글꼴, 투명·흰색 라벨 배경 등)으로 채운다.
  - 의도한 색과 한글 글꼴을 지키려면 **모든 도형(`vertex="1"`)과 연결선(`edge="1"`)의 `style`에 아래 키를 빠짐없이 직접 지정**한다.

| 분류 | 직접 지정할 `style` 키 | 권장 값 예시 |
| --- | --- | --- |
| 채우기·테두리 | `fillColor`, `strokeColor`, `strokeWidth`, `rounded` | `fillColor=#FFFFFF;strokeColor=#CBD5E1;strokeWidth=1;rounded=1;` |
| 글자 | `fontColor`, `fontFamily`, `fontSize`, `fontStyle` | `fontColor=#1F2937;fontFamily=Pretendard,Noto Sans KR,sans-serif;fontSize=13;fontStyle=0;` |
| 줄바꿈·정렬 | `whiteSpace`, `html`, `align`, `verticalAlign` | `whiteSpace=wrap;html=1;align=center;verticalAlign=middle;` |
| 선·라벨 배경 | `edgeStyle`, `endArrow`, `labelBackgroundColor` | `edgeStyle=orthogonalEdgeStyle;endArrow=block;labelBackgroundColor=#FFFFFF;` |
| 캔버스 배경 | `<mxGraphModel background="#FFFFFF">` | 흰 배경 고정(투명 배경으로 인한 다크 모드 가독성 저하 방지) |

- **한글 폭 여유**: 한글은 영문보다 글자 폭이 넓다. 박스 너비·높이에 좌우 16~24px 이상 여유를 주고, 줄바꿈이 필요하면 `<br>` 또는 `&#10;`을 명시한다.
- **핵심 코드 조각 (Python, 이 호스트에서 실행 검증 안 됨)**:
  - 아래 조각은 draw.io `<mxfile>` XML(구조화 문서 형식)을 생성하는 최소 뼈대다. 실제 다이어그램 좌표와 노드 내용은 회의 자료에 맞게 채운다.

```python
from html import escape
from pathlib import Path

BASE_FONT = "fontFamily=Pretendard,Noto Sans KR,Apple SD Gothic Neo,Malgun Gothic,sans-serif;"
BOX_STYLE = (
    "rounded=1;whiteSpace=wrap;html=1;align=center;verticalAlign=middle;"
    f"{BASE_FONT}fontSize=13;fontStyle=0;fontColor=#1F2937;"
    "fillColor=#FFFFFF;strokeColor=#CBD5E1;strokeWidth=1;labelBackgroundColor=none;"
)
EDGE_STYLE = (
    "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;endFill=1;"
    f"{BASE_FONT}fontSize=12;fontColor=#374151;"
    "strokeColor=#64748B;strokeWidth=1.5;labelBackgroundColor=#FFFFFF;"
)

def q(val: str) -> str:
    s = escape(val, quote=False).replace("\n", "&#10;").replace('"', "&quot;")
    return f'"{s}"'

def build_page(page_id: str, name: str, cells: list[str], width: int = 1050, height: int = 440) -> str:
    return (
        f'<diagram id={q(page_id)} name={q(name)}>'
        f'<mxGraphModel dx="0" dy="0" grid="0" page="1" pageWidth="{width}" pageHeight="{height}" background="#FFFFFF">'
        f'<root><mxCell id="0"/><mxCell id="1" parent="0"/>'
        + "".join(cells)
        + "</root></mxGraphModel></diagram>"
    )

# pages 목록을 합쳐 <mxfile>로 저장
# xml = '<mxfile host="meeting-board-html">' + "".join(pages) + "</mxfile>"
# Path("diagrams.drawio").write_text(xml, encoding="utf-8")
```

- **검사 기준**: XML 파서(`xml.etree.ElementTree.fromstring`)로 오류 없이 파싱되고, 모든 `vertex`·`edge` 셀에 `fillColor`·`strokeColor`·`fontColor`·`fontFamily`·`fontSize`가 지정돼 있다.

---

## 4단계. npm `mxgraph`와 Playwright Chrome으로 2배 해상도 PNG 렌더링

- **입력**: 3단계 `.drawio` XML 파일.
- **출력**: 페이지별 PNG 파일 4개(2배 해상도, `deviceScaleFactor: 2`).
- **`[!]` 실행 검증 상태**: **이 호스트에서 실행 검증 안 됨** — 이 호스트에 Playwright·Chromium·npm `mxgraph` 패키지가 없어 실행 가능한 스크립트로 검증할 수 없다. Playwright·Chromium·`mxgraph`가 설치된 환경에서 아래 요점과 핵심 코드 조각을 바탕으로 실행·확인한다.
- **렌더링 요점**:
  1. **2배 해상도**: `browser.newPage({ deviceScaleFactor: 2 })`를 설정해 고해상도(레티나 화면 및 확대 시 글자 뭉개짐 방지) PNG로 저장한다.
  2. **외부 네트워크 요청 0건**: `page.route('**/*', route => route.abort())`로 모든 외부 요청을 차단한다. 차단된 요청이 1건이라도 있으면 오류로 중단해 외부 폰트·CDN(콘텐츠 전송망) 의존을 원천 차단한다.
  3. **로컬 한글 글꼴 사용**: 렌더링 컨테이너·호스트에 한글 글꼴(`Pretendard` 또는 `Noto Sans CJK KR`)이 설치돼 있어야 네모(두부) 깨짐이 없다.
  4. **페이지별 분해**: `<mxfile>` 안에 `<diagram>` 페이지가 여러 개면 XML에서 `<mxGraphModel>` 노드를 페이지별로 꺼내 각각 SVG(벡터 그림 형식)로 그린 뒤 요소 경계 박스(`boundingBox`)에 여백(예: 16px)을 더해 PNG로 캡처한다.
  5. **흰 배경 고정**: `<body style="margin:0;background:#FFFFFF;">`로 배경을 고정한다.

- **핵심 코드 조각 (Node.js + npm `mxgraph` + Playwright Chrome, 이 호스트에서 실행 검증 안 됨)**:

```javascript
// 필요 패키지(별도 실행 환경): playwright(Chromium 포함), mxgraph
// 페이지별 <mxGraphModel> XML 문자열을 받아 2배 해상도 PNG로 저장하는 핵심 패턴
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

// npm mxgraph 클라이언트 번들 경로(로컬 node_modules에서 직접 읽어 외부 요청 0건 유지)
const MX_CLIENT_JS = require.resolve('mxgraph/javascript/mxClient.min.js');

async function renderModelToPng(browser, modelXml, outPath) {
  const page = await browser.newPage({
    viewport: { width: 1400, height: 900 },
    deviceScaleFactor: 2,
  });
  const blocked = [];
  await page.route('**/*', (route) => {
    blocked.push(route.request().url());
    return route.abort();
  });

  await page.setContent(
    '<!doctype html><meta charset="utf-8">' +
    '<body style="margin:0;padding:16px;background:#FFFFFF;">' +
    '<div id="graph" style="display:inline-block;"></div></body>'
  );
  await page.addScriptTag({
    content: 'window.mxLoadResources = false; window.mxLoadStylesheets = false;'
  });
  await page.addScriptTag({ path: MX_CLIENT_JS });

  await page.evaluate((xml) => {
    const container = document.getElementById('graph');
    const graph = new mxGraph(container);
    graph.setEnabled(false);
    const doc = mxUtils.parseXml(xml);
    const codec = new mxCodec(doc);
    codec.decode(doc.documentElement, graph.getModel());
    const bounds = graph.getGraphBounds();
    container.style.width = `${Math.ceil(bounds.x + bounds.width + 24)}px`;
    container.style.height = `${Math.ceil(bounds.y + bounds.height + 24)}px`;
  }, modelXml);

  await page.waitForSelector('#graph svg', { timeout: 15000 });
  const el = await page.$('#graph');
  await el.screenshot({ path: outPath });
  await page.close();

  if (blocked.length > 0) {
    throw new Error(`외부 요청 차단됨: ${JSON.stringify(blocked)}`);
  }
}
```

- **검사 기준**:
  - 페이지별 PNG 4개가 생성되고 각 파일 크기가 0바이트보다 크다.
  - 렌더링 중 외부 요청이 0건이다.
  - PNG를 열어 한글 글꼴·여백·색상·겹침이 없는지 육안 확인한다.

---

## 5단계. base64 삽입과 인라인 CSS 단일 HTML 조립

- **입력**: 2단계 요약 본문 + 4단계 PNG 파일 4개.
- **출력**: 메신저 게시판 규칙을 통과하는 단일 HTML 파일 1개.
- **`[!]` 핵심 원칙 — `<style>` 잔존 금지**:
  - 최종 HTML은 사내 메신저 게시판 정제 규칙을 반드시 통과해야 한다([board-css-rules.md](board-css-rules.md) 참조).
  - **방법 A(권장)**: 처음부터 `board-css-rules.md`의 허용 속성만 사용한 **인라인 `style` 템플릿**으로 단일 `<div style="...">...</div>` 조각을 생성한다.
  - **방법 B(기존 `<style>` 템플릿 변환)**: 초안을 `<style>`과 `class`로 먼저 작성했다면, 마지막 단계에서 문서 껍데기(`<!DOCTYPE>`, `<html>`, `<head>`, `<body>`), `<style>`, `class`, `id`를 모두 제거하고 계산된 스타일을 게시판 허용 인라인 `style`로 이식한다.
- **PNG base64 삽입 요점**:
  1. PNG 바이트를 `data:image/png;base64,<문자열>` 형태로 변환해 `<img src="data:image/png;base64,..." alt="그림 설명">`에 넣는다.
  2. 이미지는 테두리용 바깥 `<div>`로 감싸고 `<img>`에는 `display: block; width: 100%; max-width: 100%; height: auto;`를 지정해 좁은 화면에서도 가로 넘침을 막는다.
  3. 4개 PNG base64를 합친 전체 HTML 글자 수가 게시판 `body_html` 상한(2,000,000자) 이내인지 확인한다.

---

## 6단계. 정적 검사·모바일 넘침·스크린샷 확인

- **입력**: 5단계 단일 HTML 파일.
- **출력**: 정적 검사 통과 기록 + 데스크톱·모바일 스크린샷.

### 6-1. 정적 검사 (필수)

```bash
python3 <스킬 경로>/scripts/check_board_html.py <출력.html>
```

- 확인 항목:
  - 위반 0건, 종료 코드 `0`.
  - `<style>`·`class`·`id`·`<script>`·`<link>` 0건.
  - 외부 URL(`http://`·`https://`로 시작하는 `src`·`href`·CSS `url()`) 0건.
  - 허용 목록 밖 CSS 속성·허용 밖 CSS 함수(`var()`·`linear-gradient()` 등)·`!important`·단축 `background`·단변 `border-<변>`·`position`·음수 여백 0건.
  - 본문 글자 수(태그 제외 문구) 3,000자 안팎.
  - `data:` 그림 개수(4개) 및 크기 확인.

### 6-2. 브라우저 시각·모바일 넘침 검사 (Playwright 가능 환경, 이 호스트에서 실행 검증 안 됨)

- 단일 HTML 조각을 UTF-8(유니코드 문자 인코딩) 래퍼 문서에 넣어 Playwright로 열고 아래를 확인한다.
  - **외부 요청 0건**: `page.route('**/*', ...)` 감시에서 차단 요청 0건.
  - **모바일 가로 넘침 0건**: 폭 `360px`·`390px`에서 `document.documentElement.scrollWidth <= window.innerWidth` 참.
  - **데스크톱 2열·모바일 1열 전환**: 폭 `1280px`에서 카드 2열, 폭 `390px`에서 1열로 자연 접힘.
  - **스크린샷 확인**: 데스크톱·모바일 전체 페이지 스크린샷을 찍어 그림 해상도, 표 줄바꿈, 색 대비를 사람 눈으로 확인한다.

---

## 7단계. 메신저 게시판 등록

- `[!]` 반드시 사내 메신저 웹 게시판 글쓰기 화면의 **HTML 탭**에 최종 HTML 내용을 붙여넣어 등록한다.
- 등록 뒤 글 보기 화면에서 라이트 테마와 다크 테마 양쪽을 열어 표 테두리, 배지 색, 그림 로딩(`/gw/board/api/files/<id>` 치환 여부)을 최종 확인한다.
