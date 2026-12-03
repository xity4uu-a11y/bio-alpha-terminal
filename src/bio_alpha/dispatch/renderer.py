"""Jinja2 HTML email renderer for the Daily Bio-Alpha Brief."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from bio_alpha.models import DailyBrief

TEMPLATES_DIR = Path(__file__).parent / "templates"


def render_brief_html(brief: DailyBrief) -> str:
    """Render a verified DailyBrief into a premium institutional HTML email."""
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("daily_brief.html")
    return template.render(brief=brief)
