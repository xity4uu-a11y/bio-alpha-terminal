"""ReportLab institutional PDF generator for premium Bio-Alpha Terminal subscribers."""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from bio_alpha.models import DailyBrief

NAVY = colors.HexColor("#0B132B")
EMERALD = colors.HexColor("#059669")
CRIMSON = colors.HexColor("#B91C1C")
AMBER = colors.HexColor("#B45309")
SLATE = colors.HexColor("#334155")
MUTED = colors.HexColor("#64748B")
LIGHT_BG = colors.HexColor("#F8FAFC")
BORDER = colors.HexColor("#CBD5E1")


def _sentiment_hex(sentiment: str) -> str:
    if sentiment == "BULLISH":
        return "#059669"
    if sentiment == "BEARISH":
        return "#B91C1C"
    return "#B45309"


def _draw_page_chrome(canvas, doc, brief_date_str: str, edition: int) -> None:
    canvas.saveState()
    width, height = letter
    # Header rule
    canvas.setStrokeColor(NAVY)
    canvas.setLineWidth(1.5)
    canvas.line(0.65 * inch, height - 0.55 * inch, width - 0.65 * inch, height - 0.55 * inch)
    canvas.setFont("Helvetica-Bold", 8)
    canvas.setFillColor(NAVY)
    canvas.drawString(0.65 * inch, height - 0.48 * inch, f"BIO-ALPHA TERMINAL  |  EDITION #{edition}")
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawRightString(width - 0.65 * inch, height - 0.48 * inch, f"INSTITUTIONAL BRIEF  |  {brief_date_str}")

    # Footer
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.5)
    canvas.line(0.65 * inch, 0.55 * inch, width - 0.65 * inch, 0.55 * inch)
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(0.65 * inch, 0.38 * inch, "Primary Federal Filings Verified  •  Not Investment Advice")
    canvas.drawRightString(width - 0.65 * inch, 0.38 * inch, f"Page {doc.page}")
    canvas.restoreState()


def generate_brief_pdf(brief: DailyBrief, output_path: Path) -> Path:
    """Compile a clean multi-page institutional PDF brief using ReportLab."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
        title=f"Bio-Alpha Daily Brief — {brief.brief_date.isoformat()}",
        author="Bio-Alpha Terminal",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "BriefTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=20,
        textColor=NAVY,
        spaceAfter=6,
    )
    meta_style = ParagraphStyle(
        "BriefMeta",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=MUTED,
        spaceAfter=10,
    )
    section_style = ParagraphStyle(
        "SectionHead",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        textColor=NAVY,
        spaceBefore=12,
        spaceAfter=6,
    )
    subhead_style = ParagraphStyle(
        "SubHead",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=9.8,
        leading=13,
        textColor=NAVY,
        spaceBefore=6,
        spaceAfter=3,
    )
    body_style = ParagraphStyle(
        "BodyTextClean",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        textColor=SLATE,
        spaceAfter=5,
    )
    cite_style = ParagraphStyle(
        "CiteLine",
        parent=styles["Normal"],
        fontName="Courier",
        fontSize=7.8,
        leading=10.5,
        textColor=colors.HexColor("#1D4ED8"),
        spaceAfter=8,
    )

    story = []
    audit = brief.citation_audit
    audit_text = (
        f"PASSED ({audit.verified_citations}/{audit.total_citations_checked} verified, 0 hallucinations)"
        if audit.passed
        else f"REVIEW ({audit.verified_citations}/{audit.total_citations_checked} verified)"
    )

    story.append(Paragraph(escape(brief.headline), title_style))
    story.append(
        Paragraph(
            escape(
                f"Date: {brief.brief_date.isoformat()}  |  Edition #{brief.edition_number}  |  "
                f"Filings Analyzed: {brief.signals_analyzed}  |  Citation Gate: {audit_text}"
            ),
            meta_style,
        )
    )
    story.append(HRFlowable(width="100%", thickness=1.5, color=EMERALD, spaceAfter=10))

    # Executive Summary Box
    exec_table = Table(
        [[Paragraph(f"<b>EXECUTIVE SUMMARY</b><br/><br/>{escape(brief.executive_summary)}", body_style)]],
        colWidths=[7.2 * inch],
    )
    exec_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                ("LINEBEFORE", (0, 0), (0, -1), 3.0, NAVY),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(exec_table)
    story.append(Spacer(1, 8))

    # Top Signals
    story.append(Paragraph("TOP MARKET-MOVING SIGNALS", section_style))
    story.append(HRFlowable(width="100%", thickness=0.75, color=NAVY, spaceAfter=6))

    for sig in brief.top_signals:
        color_hex = _sentiment_hex(sig.sentiment.value)
        tkr = f" ({sig.ticker})" if sig.ticker else ""
        story.append(
            Paragraph(
                f"<font color='{color_hex}'><b>[{escape(sig.sentiment.value)}]</b></font> "
                f"<b>[{escape(sig.conviction)}]</b> #{sig.rank} {escape(sig.entity_name)}{escape(tkr)} — "
                f"{escape(sig.headline)}",
                subhead_style,
            )
        )
        story.append(Paragraph(f"<b>Core Signal:</b> {escape(sig.core_signal)}", body_style))
        story.append(Paragraph(f"<b>Market Implication:</b> {escape(sig.market_implication)}", body_style))
        for imp in sig.competitor_impacts:
            ptkr = f" ({imp.ticker})" if imp.ticker else ""
            story.append(
                Paragraph(
                    f"<b>Competitor Read-Through [{escape(imp.impact_direction.value)}]:</b> "
                    f"{escape(imp.competitor_name)}{escape(ptkr)} — {escape(imp.rationale)}",
                    body_style,
                )
            )
        cite_str = "  |  ".join(f"{c.external_id}: {c.url}" for c in sig.citations)
        story.append(Paragraph(f"Citations: {escape(cite_str)}", cite_style))

    # Competitor Arbitrage Radar Table
    if brief.competitor_arbitrage_radar:
        story.append(Paragraph("COMPETITOR ARBITRAGE RADAR", section_style))
        story.append(HRFlowable(width="100%", thickness=0.75, color=NAVY, spaceAfter=6))
        cell_style = ParagraphStyle("TblCell", parent=body_style, fontSize=7.8, leading=10.5, spaceAfter=0)
        head_style = ParagraphStyle("TblHead", parent=cell_style, fontName="Helvetica-Bold", textColor=colors.white)

        rows = [
            [
                Paragraph("Originating Filing", head_style),
                Paragraph("Peer Impacted", head_style),
                Paragraph("Bias", head_style),
                Paragraph("Arbitrage Rationale", head_style),
            ]
        ]
        for imp in brief.competitor_arbitrage_radar[:6]:
            ptkr = f" ({imp.ticker})" if imp.ticker else ""
            rows.append(
                [
                    Paragraph(f"<b>{escape(imp.source_entity)}</b><br/>{escape(imp.source_external_id)}", cell_style),
                    Paragraph(
                        f"<b>{escape(imp.competitor_name)}{escape(ptkr)}</b><br/>{escape(imp.mechanism_or_indication)}",
                        cell_style,
                    ),
                    Paragraph(
                        f"<font color='{_sentiment_hex(imp.impact_direction.value)}'><b>{escape(imp.impact_direction.value)}</b></font>",
                        cell_style,
                    ),
                    Paragraph(escape(imp.rationale), cell_style),
                ]
            )
        radar_table = Table(rows, colWidths=[1.55 * inch, 1.5 * inch, 0.85 * inch, 3.3 * inch], repeatRows=1)
        radar_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
                    ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(radar_table)
        story.append(Spacer(1, 8))

    # Deep Dives
    if brief.deep_dives:
        story.append(Paragraph("DEEP DIVE: PRIMARY FILING EVIDENCE", section_style))
        story.append(HRFlowable(width="100%", thickness=0.75, color=NAVY, spaceAfter=6))
        for dive in brief.deep_dives:
            story.append(Paragraph(f"{escape(dive.title)}  [{escape(dive.category)}]", subhead_style))
            story.append(Paragraph(f"<b>Evidence:</b> {escape(dive.technical_breakdown)}", body_style))
            story.append(Paragraph(f"<b>Arbitrage Thesis:</b> {escape(dive.arbitrage_thesis)}", body_style))
            cites = "  |  ".join(f"{c.external_id} ({c.url})" for c in dive.citations)
            story.append(Paragraph(f"Verified Links: {escape(cites)}", cite_style))

    date_str = brief.brief_date.strftime("%B %d, %Y")
    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_chrome(c, d, date_str, brief.edition_number),
        onLaterPages=lambda c, d: _draw_page_chrome(c, d, date_str, brief.edition_number),
    )
    return output_path
