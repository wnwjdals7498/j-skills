#!/usr/bin/env python3
"""Small helper for writing consistent .drawio files (standard library only).

    from drawio_kit import Diagram
    d = Diagram("교체 시험")
    a = d.box(0, 0, 200, 80, "메모리 저장소", "blue")
    b = d.box(320, 0, 200, 80, "JSON 저장소", "green")
    d.arrow(a, b, "교체")
    d.save("diagrams/swap.drawio")

Every cell gets explicit colours and fonts, so draw.io defaults never leak in.
Images are exported with a transparent background to follow a skin's night mode, so
no text may sit directly on the canvas: text() draws its own light chip. Inside a
light box (for example a chart panel) pass chip=False.
Labels are plain text; use "\\n" for line breaks.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

FONT = "Malgun Gothic,Apple SD Gothic Neo,Noto Sans KR,sans-serif"

# tone: (fill, stroke, text). Text/fill pairs stay above WCAG AA 4.5:1.
TONES: dict[str, tuple[str, str, str]] = {
    "white": ("#FFFFFF", "#94A3B8", "#0F172A"),
    "gray": ("#F1F5F9", "#94A3B8", "#334155"),
    "blue": ("#DBEAFE", "#2A78D6", "#1E3A8A"),
    "green": ("#DCFCE7", "#15803D", "#14532D"),
    "amber": ("#FEF3C7", "#B45309", "#78350F"),
    "red": ("#FEE2E2", "#B91C1C", "#7F1D1D"),
    "navy": ("#0F172A", "#808080", "#FFFFFF"),
}


class Diagram:
    def __init__(self, name: str) -> None:
        self.name = name
        self._cells: list[str] = []
        self._next = 2

    def _add(self, label: str, style: str, body: str, kind: str) -> str:
        cell_id = f"c{self._next}"
        self._next += 1
        # html=1 labels: escape once for HTML, once more for the XML attribute.
        value = escape(escape(label, quote=False).replace("\n", "<br>"), quote=True)
        self._cells.append(
            f'<mxCell id="{cell_id}" value="{value}" style="{escape(style, quote=True)}" '
            f'{kind}="1" parent="1"{body}</mxCell>'
        )
        return cell_id

    def box(self, x: float, y: float, w: float, h: float, label: str = "", tone: str = "white",
            *, size: int = 18, bold: bool = False, shape: str = "rounded=1;arcSize=12;",
            align: str = "center", valign: str = "middle", dashed: bool = False) -> str:
        fill, stroke, ink = TONES[tone]
        style = (
            f"{shape}whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};strokeWidth=2;"
            f"fontColor={ink};fontFamily={FONT};fontSize={size};fontStyle={int(bold)};"
            f"align={align};verticalAlign={valign};spacing=8;dashed={int(dashed)};"
        )
        geo = f'><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/>'
        return self._add(label, style, geo, "vertex")

    def text(self, x: float, y: float, w: float, h: float, label: str, *, size: int = 17,
             bold: bool = False, color: str = "#334155", align: str = "center",
             chip: bool = True) -> str:
        fill = "#F1F5F9" if chip else "none"
        style = (
            f"rounded=1;whiteSpace=wrap;html=1;fillColor={fill};strokeColor=none;"
            f"fontColor={color};fontFamily={FONT};fontSize={size};fontStyle={int(bold)};"
            f"align={align};verticalAlign=middle;"
        )
        geo = f'><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/>'
        return self._add(label, style, geo, "vertex")

    def bar(self, x: float, y: float, w: float, h: float, color: str) -> str:
        """Plain filled rectangle for bar charts. Label it with text()."""
        style = f"rounded=0;html=1;fillColor={color};strokeColor=none;fontColor=#0F172A;fontFamily={FONT};"
        geo = f'><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/>'
        return self._add("", style, geo, "vertex")

    def arrow(self, source: str, target: str, label: str = "", *, color: str = "#808080",
              dashed: bool = False, sides: str = "") -> str:
        """Connect two cells. sides like "right-left" or "bottom-top" pins the ports."""
        ports = {"left": (0, 0.5), "right": (1, 0.5), "top": (0.5, 0), "bottom": (0.5, 1)}
        pin = ""
        if sides:
            (ex, ey), (nx, ny) = (ports[s] for s in sides.split("-"))
            pin = f"exitX={ex};exitY={ey};entryX={nx};entryY={ny};"
        style = (
            "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;endFill=1;"
            f"strokeColor={color};strokeWidth=2;fontColor=#0F172A;fontFamily={FONT};fontSize=16;"
            f"labelBackgroundColor=#FFFFFF;dashed={int(dashed)};{pin}"
        )
        body = f' source="{source}" target="{target}"><mxGeometry relative="1" as="geometry"/>'
        return self._add(label, style, body, "edge")

    def xml(self) -> str:
        return (
            f'<mxfile host="public-tech-blog"><diagram id="d1" name="{escape(self.name, quote=True)}">'
            '<mxGraphModel grid="0" page="0" background="none"><root>'
            '<mxCell id="0"/><mxCell id="1" parent="0"/>'
            + "".join(self._cells)
            + "</root></mxGraphModel></diagram></mxfile>"
        )

    def save(self, path: str | Path) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(self.xml(), encoding="utf-8")
        return out
