"""A stored report as PDF (WBS-7.2; FR-30)."""

from math import sqrt
from pathlib import Path

from fpdf import FPDF

from app.metrics import LENGTH, WIDTH
from app.report_text import show
from app.schemas import ReportOut

FONTS = Path(__file__).parent / "fonts"
DARK, GREY, LINE = (15, 41, 30), (95, 105, 100), (215, 222, 218)
TEAM_COLOURS = [(31, 138, 76), (209, 94, 42)]  # home and away, as in the web client
ATTRIBUTION = "Data: StatsBomb Open Data, Metrica Sports, IDSSE/DFL open data."


class ReportPdf(FPDF):
    def __init__(self) -> None:
        super().__init__(format="A4")
        self.add_font("DejaVu", "", FONTS / "DejaVuSans.ttf")
        self.add_font("DejaVu", "B", FONTS / "DejaVuSans-Bold.ttf")
        self.set_margins(18, 18)
        self.set_auto_page_break(True, 20)

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font("DejaVu", "", 7.5)
        self.set_text_color(*GREY)
        self.cell(self.epw / 2, 5, ATTRIBUTION)
        self.cell(self.epw / 2, 5, f"TacticLens - page {self.page_no()}", align="R")

    def heading(self, text: str) -> None:
        if self.will_page_break(24):  # a heading is not left alone at the end of a page
            self.add_page()
        self.ln(5)
        self.set_font("DejaVu", "B", 13)
        self.set_text_color(*DARK)
        self.multi_cell(0, 7, text, new_x="LMARGIN", new_y="NEXT")
        self.ln(1)

    def sentences(self, lines: list[str]) -> None:
        self.set_font("DejaVu", "", 10.5)
        self.set_text_color(*DARK)
        for line in lines:
            self.multi_cell(0, 5.8, line, align="L", new_x="LMARGIN", new_y="NEXT")
            self.ln(1.2)

    def metrics(self, sections) -> None:
        self.set_font("DejaVu", "", 10)
        self.set_text_color(*DARK)
        self.set_draw_color(*LINE)
        widths = (2, *[1.4] * len(sections.columns))
        with self.table(
            col_widths=widths,
            text_align=("LEFT", *["RIGHT"] * len(sections.columns)),
            borders_layout="HORIZONTAL_LINES",
            line_height=6.5,
            padding=0.6,
        ) as table:
            table.row(["Metric", *sections.columns])
            for metric in sections.key_metrics:
                values = [show(v, metric.unit) for v in metric.values]
                table.row([metric.name, *values])

    def shot_map(self, sections) -> None:
        """Team 1 attacks to the right, team 2 to the left; the area of a marker shows the xG."""
        width = 140.0
        scale = width / LENGTH
        height = WIDTH * scale
        if self.will_page_break(height + 16):
            self.add_page()
        left, top = self.l_margin + (self.epw - width) / 2, self.get_y() + 3
        self.set_line_width(0.3)
        self.set_draw_color(150, 165, 157)
        self.set_fill_color(244, 248, 245)
        self.rect(left, top, width, height, "DF")
        self.line(left + width / 2, top, left + width / 2, top + height)
        self.circle(left + width / 2, top + height / 2, 9.15 * scale)
        for depth, wide in ((16.5, 40.32), (5.5, 18.32)):
            y = top + (WIDTH - wide) / 2 * scale
            self.rect(left, y, depth * scale, wide * scale)
            self.rect(left + width - depth * scale, y, depth * scale, wide * scale)
        for shot in sorted(sections.shots, key=lambda s: -(s.xg or 0)):
            x, y = shot.x, shot.y
            if shot.column == 1:
                x, y = LENGTH - x, WIDTH - y
            colour = TEAM_COLOURS[shot.column]
            self.set_draw_color(*colour)
            self.set_fill_color(*colour)
            radius = 0.9 + 2.6 * sqrt(shot.xg if shot.xg is not None else 0.1)
            style = "DF" if shot.outcome == "goal" else "D"
            self.circle(left + x * scale, top + y * scale, radius, style)
        self.set_y(top + height + 2)
        self.set_font("DejaVu", "", 8.5)
        for column, name in enumerate(sections.columns):
            arrow = "attacks to the right" if column == 0 else "attacks to the left"
            self.set_text_color(*TEAM_COLOURS[column])
            self.cell(0, 4.6, f"{name}: {arrow}", align="C", new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(*GREY)
        text = "Filled: goal. The size shows the xG."
        self.cell(0, 4.6, text, align="C", new_x="LMARGIN", new_y="NEXT")


def make_pdf(report: ReportOut) -> bytes:
    s = report.sections
    pdf = ReportPdf()
    pdf.set_title(report.title)
    pdf.set_creator("TacticLens")
    pdf.add_page()
    pdf.set_font("DejaVu", "", 9)
    pdf.set_text_color(*GREY)
    kind = "POST-MATCH REPORT" if report.type == "post_match" else "OPPONENT SCOUTING REPORT"
    pdf.cell(0, 5, kind, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "B", 18)
    pdf.set_text_color(*DARK)
    pdf.multi_cell(0, 9, report.title, align="L", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "", 9)
    pdf.set_text_color(*GREY)
    by = f" by {report.author}" if report.author else ""
    created = f"Created on {report.created_at:%d %B %Y}{by}"
    pdf.cell(0, 6, created, new_x="LMARGIN", new_y="NEXT")

    pdf.heading("Summary")
    pdf.sentences(s.summary)
    pdf.heading("Key metrics")
    pdf.metrics(s)
    pdf.heading("Shots and xG")
    pdf.sentences(s.shots_and_xg)
    if s.shots:
        pdf.shot_map(s)
    pdf.heading("Tactical observations")
    pdf.sentences(s.tactical_observations)
    return bytes(pdf.output())
