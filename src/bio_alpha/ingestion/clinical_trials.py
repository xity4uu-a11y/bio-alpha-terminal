"""ClinicalTrials.gov API v2 collector for industry-sponsored Phase 1/2/3 trial catalysts."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from bio_alpha.models import IntelligenceSignal, SignalSource, SignalType

from .base import AsyncRateLimiter, BaseCollector

logger = logging.getLogger(__name__)

CLINICAL_TRIALS_V2_URL = "https://clinicaltrials.gov/api/v2/studies"


def _parse_ct_date(date_str: str | None, fallback: datetime) -> datetime:
    if not date_str:
        return fallback
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            dt = datetime.strptime(date_str, fmt)
            return dt.replace(tzinfo=UTC)
        except ValueError:
            continue
    return fallback


def _map_status_to_signal_type(overall_status: str, has_results: bool) -> SignalType:
    status = overall_status.upper()
    if status == "TERMINATED":
        return SignalType.TRIAL_TERMINATED
    if status == "SUSPENDED":
        return SignalType.TRIAL_SUSPENDED
    if status == "WITHDRAWN":
        return SignalType.TRIAL_WITHDRAWN
    if has_results:
        return SignalType.TRIAL_RESULTS_POSTED
    if status == "COMPLETED":
        return SignalType.TRIAL_COMPLETED
    return SignalType.TRIAL_STATUS_UPDATE


def _score_trial(
    overall_status: str,
    phases: list[str],
    has_results: bool,
    why_stopped: str,
    enrollment: int,
) -> float:
    score = 45.0
    phase_str = " ".join(phases).upper()
    if "PHASE3" in phase_str:
        score += 22.0
    elif "PHASE2" in phase_str:
        score += 14.0
    elif "PHASE1" in phase_str:
        score += 6.0

    status = overall_status.upper()
    if status in {"TERMINATED", "SUSPENDED"}:
        score += 22.0
        if any(k in why_stopped.lower() for k in ("efficacy", "futility", "safety", "toxicity", "adverse", "fda", "hold")):
            score += 8.0
    elif status == "WITHDRAWN":
        score += 12.0
    elif status == "COMPLETED":
        score += 14.0
    elif status == "ACTIVE_NOT_RECRUITING":
        score += 8.0

    if has_results:
        score += 10.0
    if enrollment >= 300:
        score += 5.0
    return min(score, 99.0)


class ClinicalTrialsCollector(BaseCollector):
    """Fetches industry-sponsored clinical trial updates from ClinicalTrials.gov API v2."""

    source_name = SignalSource.CLINICAL_TRIALS.value

    def __init__(self, client: httpx.AsyncClient) -> None:
        super().__init__(
            client=client,
            rate_limiter=AsyncRateLimiter(requests_per_second=3.0, max_concurrency=3),
        )

    async def fetch_signals(
        self,
        since: datetime,
        until: datetime,
        max_results: int = 30,
    ) -> list[IntelligenceSignal]:
        since_str = since.strftime("%Y-%m-%d")
        until_str = until.strftime("%Y-%m-%d")

        # Two targeted queries:
        # 1) High-alpha status changes (Terminated, Suspended, Withdrawn, Completed) for Industry trials
        # 2) Broad Phase 2/3 Industry trial updates in the lookback window
        queries = [
            {
                "filter.advanced": f"AREA[LastUpdatePostDate]RANGE[{since_str},{until_str}]",
                "filter.overallStatus": "TERMINATED,SUSPENDED,WITHDRAWN,COMPLETED",
                "query.term": "AREA[LeadSponsorClass]INDUSTRY AND AREA[Phase](PHASE1 OR PHASE2 OR PHASE3)",
                "sort": "LastUpdatePostDate:desc",
                "pageSize": min(max_results, 25),
            },
            {
                "filter.advanced": f"AREA[LastUpdatePostDate]RANGE[{since_str},{until_str}]",
                "query.term": "AREA[LeadSponsorClass]INDUSTRY AND AREA[Phase](PHASE2 OR PHASE3)",
                "sort": "LastUpdatePostDate:desc",
                "pageSize": min(max_results, 20),
            },
        ]

        seen_ncts: set[str] = set()
        signals: list[IntelligenceSignal] = []

        for params in queries:
            try:
                data = await self.get_json(CLINICAL_TRIALS_V2_URL, params=params)
            except (httpx.HTTPError, ValueError, RuntimeError) as exc:
                logger.warning("ClinicalTrials.gov query failed (%s): %s", params.get("filter.overallStatus", "broad"), exc)
                continue

            for study in data.get("studies", []):
                parsed = self._parse_study(study, fallback_ts=until)
                if parsed and parsed.external_id not in seen_ncts:
                    seen_ncts.add(parsed.external_id)
                    signals.append(parsed)
                    if len(signals) >= max_results:
                        return signals

        return signals

    def _parse_study(self, study: dict[str, Any], fallback_ts: datetime) -> IntelligenceSignal | None:
        protocol = study.get("protocolSection", {})
        ident = protocol.get("identificationModule", {})
        status_mod = protocol.get("statusModule", {})
        sponsor_mod = protocol.get("sponsorCollaboratorsModule", {})
        conditions_mod = protocol.get("conditionsModule", {})
        design_mod = protocol.get("designModule", {})
        arms_mod = protocol.get("armsInterventionsModule", {})
        desc_mod = protocol.get("descriptionModule", {})
        outcomes_mod = protocol.get("outcomesModule", {})

        nct_id = ident.get("nctId")
        if not nct_id:
            return None

        lead_sponsor = (sponsor_mod.get("leadSponsor") or {}).get("name") or "Unknown Sponsor"
        collaborators = [c.get("name", "") for c in sponsor_mod.get("collaborators", []) if c.get("name")]
        overall_status = status_mod.get("overallStatus") or "UNKNOWN"
        why_stopped = status_mod.get("whyStopped") or ""
        phases = design_mod.get("phases") or []
        enrollment = int((design_mod.get("enrollmentInfo") or {}).get("count") or 0)
        conditions = conditions_mod.get("conditions") or []
        interventions = [
            f"{i.get('name', '')} ({i.get('type', '')})"
            for i in arms_mod.get("interventions", [])
            if i.get("name")
        ]
        primary_outcomes = [
            o.get("measure", "")
            for o in outcomes_mod.get("primaryOutcomes", [])[:3]
            if o.get("measure")
        ]
        has_results = bool(study.get("hasResults"))

        last_update = status_mod.get("lastUpdatePostDateStruct", {}).get("date")
        primary_completion = status_mod.get("primaryCompletionDateStruct", {}).get("date")
        ts = _parse_ct_date(last_update, fallback=fallback_ts)

        brief_title = ident.get("briefTitle") or ident.get("officialTitle") or nct_id
        phase_label = "/".join(phases) if phases else "UNSPECIFIED"
        title = f"[{phase_label} | {overall_status}] {lead_sponsor}: {brief_title}"

        raw_parts = [
            f"NCT ID: {nct_id}",
            f"Sponsor: {lead_sponsor}",
            f"Collaborators: {', '.join(collaborators) if collaborators else 'None'}",
            f"Phase: {phase_label}",
            f"Overall Status: {overall_status}",
            f"Why Stopped: {why_stopped}" if why_stopped else "",
            f"Has Posted Results: {has_results}",
            f"Enrollment: {enrollment}",
            f"Primary Completion Date: {primary_completion or 'N/A'}",
            f"Conditions: {', '.join(conditions)}",
            f"Interventions: {', '.join(interventions)}",
            f"Primary Outcomes: {'; '.join(primary_outcomes)}",
            f"Brief Summary: {desc_mod.get('briefSummary', '')}",
        ]
        raw_text = "\n".join(part for part in raw_parts if part)

        summary_bits = [f"{lead_sponsor} ({phase_label}) status: {overall_status}"]
        if conditions:
            summary_bits.append(f"indication: {', '.join(conditions[:3])}")
        if why_stopped:
            summary_bits.append(f"reason stopped: {why_stopped}")
        if primary_completion:
            summary_bits.append(f"primary completion: {primary_completion}")

        signal_type = _map_status_to_signal_type(overall_status, has_results)
        score = _score_trial(overall_status, phases, has_results, why_stopped, enrollment)

        return IntelligenceSignal(
            source=SignalSource.CLINICAL_TRIALS,
            external_id=nct_id,
            entity_name=lead_sponsor,
            signal_type=signal_type,
            therapeutic_areas=conditions[:5],
            timestamp=ts,
            title=title,
            summary=" | ".join(summary_bits),
            raw_text=raw_text,
            url=f"https://clinicaltrials.gov/study/{nct_id}",
            signal_score=score,
            metadata={
                "nct_id": nct_id,
                "phases": phases,
                "overall_status": overall_status,
                "why_stopped": why_stopped,
                "has_results": has_results,
                "enrollment": enrollment,
                "conditions": conditions,
                "interventions": interventions,
                "collaborators": collaborators,
                "primary_completion_date": primary_completion,
                "last_update_post_date": last_update,
            },
        )
