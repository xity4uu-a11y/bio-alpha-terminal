"""Newsletter rendering, institutional PDF generation, and Resend/SendGrid email dispatch."""

from .email_client import BriefDispatcher, DispatchResult
from .pdf_generator import generate_brief_pdf
from .renderer import render_brief_html

__all__ = [
    "BriefDispatcher",
    "DispatchResult",
    "generate_brief_pdf",
    "render_brief_html",
]
