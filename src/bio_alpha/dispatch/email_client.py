"""Email dispatch engine supporting Resend, SendGrid, PDF attachments, and local dry-run archival."""

from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from pathlib import Path

import httpx

from bio_alpha.config import Settings
from bio_alpha.models import DailyBrief

from .pdf_generator import generate_brief_pdf
from .renderer import render_brief_html

logger = logging.getLogger(__name__)


@dataclass
class DispatchResult:
    provider: str
    dispatched: bool
    recipients: list[str]
    markdown_path: Path
    html_path: Path
    pdf_path: Path
    json_path: Path
    provider_response: dict | None = None
    error: str | None = None


class BriefDispatcher:
    """Renders Markdown/HTML/PDF artifacts and dispatches via Resend, SendGrid, or local dry-run."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def render_and_dispatch(
        self,
        brief: DailyBrief,
        markdown_body: str,
        recipients: list[str] | None = None,
        enforce_citation_gate: bool = True,
    ) -> DispatchResult:
        self.settings.ensure_dirs()
        briefs_dir = self.settings.output_dir / "briefs"
        stem = f"bio-alpha-{brief.brief_date.isoformat()}"

        md_path = briefs_dir / f"{stem}.md"
        html_path = briefs_dir / f"{stem}.html"
        pdf_path = briefs_dir / f"{stem}.pdf"
        json_path = briefs_dir / f"{stem}.json"

        html_body = render_brief_html(brief)
        md_path.write_text(markdown_body, encoding="utf-8")
        html_path.write_text(html_body, encoding="utf-8")
        json_path.write_text(json.dumps(brief.model_dump(mode="json"), indent=2), encoding="utf-8")
        generate_brief_pdf(brief, pdf_path)

        target_recipients = recipients if recipients is not None else self.settings.recipient_list
        subject = f"Bio-Alpha Brief [{brief.brief_date.strftime('%b %d')}]: {brief.headline[:95]}"

        if enforce_citation_gate and not brief.citation_audit.passed:
            msg = (
                "Blocked external email dispatch: strict citation gate failed "
                f"(hallucinated={brief.citation_audit.hallucinated_ids_detected}, "
                f"rejected={brief.citation_audit.rejected_citations})."
            )
            logger.error(msg)
            return DispatchResult(
                provider=self.settings.email_provider,
                dispatched=False,
                recipients=target_recipients,
                markdown_path=md_path,
                html_path=html_path,
                pdf_path=pdf_path,
                json_path=json_path,
                error=msg,
            )

        if self.settings.email_provider == "resend" and self.settings.resend_api_key:
            resp = await self._send_via_resend(
                subject=subject,
                html_body=html_body,
                text_body=markdown_body,
                pdf_path=pdf_path,
                recipients=target_recipients,
            )
            return DispatchResult(
                provider="resend",
                dispatched=True,
                recipients=target_recipients,
                markdown_path=md_path,
                html_path=html_path,
                pdf_path=pdf_path,
                json_path=json_path,
                provider_response=resp,
            )

        if self.settings.email_provider == "sendgrid" and self.settings.sendgrid_api_key:
            resp = await self._send_via_sendgrid(
                subject=subject,
                html_body=html_body,
                text_body=markdown_body,
                pdf_path=pdf_path,
                recipients=target_recipients,
            )
            return DispatchResult(
                provider="sendgrid",
                dispatched=True,
                recipients=target_recipients,
                markdown_path=md_path,
                html_path=html_path,
                pdf_path=pdf_path,
                json_path=json_path,
                provider_response=resp,
            )

        logger.info("Dry-run dispatch complete: wrote MD, HTML, PDF, JSON to %s", briefs_dir)
        return DispatchResult(
            provider="dry_run",
            dispatched=False,
            recipients=target_recipients,
            markdown_path=md_path,
            html_path=html_path,
            pdf_path=pdf_path,
            json_path=json_path,
            provider_response={"mode": "dry_run", "files_saved": True},
        )

    async def _send_via_resend(
        self,
        *,
        subject: str,
        html_body: str,
        text_body: str,
        pdf_path: Path,
        recipients: list[str],
    ) -> dict:
        pdf_b64 = base64.b64encode(pdf_path.read_bytes()).decode("ascii")
        payload = {
            "from": self.settings.email_from,
            "to": recipients,
            "subject": subject,
            "html": html_body,
            "text": text_body,
            "attachments": [
                {
                    "filename": pdf_path.name,
                    "content": pdf_b64,
                }
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.settings.resend_api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post("https://api.resend.com/emails", headers=headers, json=payload)
            resp.raise_for_status()
            return resp.json()

    async def _send_via_sendgrid(
        self,
        *,
        subject: str,
        html_body: str,
        text_body: str,
        pdf_path: Path,
        recipients: list[str],
    ) -> dict:
        pdf_b64 = base64.b64encode(pdf_path.read_bytes()).decode("ascii")
        # Extract raw email if formatted as "Name <email@domain>"
        from_email = self.settings.email_from
        from_name = "Bio-Alpha Terminal"
        if "<" in from_email and ">" in from_email:
            from_name = from_email.split("<", 1)[0].strip()
            from_email = from_email.split("<", 1)[1].split(">", 1)[0].strip()

        payload = {
            "personalizations": [{"to": [{"email": r} for r in recipients], "subject": subject}],
            "from": {"email": from_email, "name": from_name},
            "content": [
                {"type": "text/plain", "value": text_body},
                {"type": "text/html", "value": html_body},
            ],
            "attachments": [
                {
                    "content": pdf_b64,
                    "type": "application/pdf",
                    "filename": pdf_path.name,
                    "disposition": "attachment",
                }
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.settings.sendgrid_api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post("https://api.sendgrid.com/v3/mail/send", headers=headers, json=payload)
            resp.raise_for_status()
            return {"status_code": resp.status_code, "message_id": resp.headers.get("X-Message-Id")}
