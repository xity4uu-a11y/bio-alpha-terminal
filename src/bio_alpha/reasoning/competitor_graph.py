"""Therapeutic area normalizer, public equity ticker mapper, and cross-company arbitrage graph."""

from __future__ import annotations

import re
from dataclasses import dataclass

from bio_alpha.models import (
    CitationRef,
    CompetitorImpact,
    IntelligenceSignal,
    MarketSentiment,
    SignalType,
)


@dataclass(frozen=True)
class PeerCompany:
    name: str
    ticker: str
    focus: str


# High-signal public pharma/biotech entity -> ticker resolution map
ENTITY_TICKER_MAP: dict[str, tuple[str, str]] = {
    "eli lilly": ("Eli Lilly and Company", "LLY"),
    "lilly": ("Eli Lilly and Company", "LLY"),
    "novo nordisk": ("Novo Nordisk", "NVO"),
    "pfizer": ("Pfizer Inc.", "PFE"),
    "merck": ("Merck & Co.", "MRK"),
    "abbvie": ("AbbVie Inc.", "ABBV"),
    "bristol-myers": ("Bristol Myers Squibb", "BMY"),
    "bristol myers": ("Bristol Myers Squibb", "BMY"),
    "astrazeneca": ("AstraZeneca PLC", "AZN"),
    "novartis": ("Novartis AG", "NVS"),
    "roche": ("Roche / Genentech", "RHHBY"),
    "genentech": ("Roche / Genentech", "RHHBY"),
    "sanofi": ("Sanofi", "SNY"),
    "regeneron": ("Regeneron Pharmaceuticals", "REGN"),
    "vertex": ("Vertex Pharmaceuticals", "VRTX"),
    "moderna": ("Moderna, Inc.", "MRNA"),
    "biontech": ("BioNTech SE", "BNTX"),
    "gilead": ("Gilead Sciences", "GILD"),
    "amgen": ("Amgen Inc.", "AMGN"),
    "biogen": ("Biogen Inc.", "BIIB"),
    "eisai": ("Eisai Co., Ltd.", "ESALY"),
    "johnson & johnson": ("Johnson & Johnson", "JNJ"),
    "janssen": ("Johnson & Johnson / Janssen", "JNJ"),
    "takeda": ("Takeda Pharmaceutical", "TAK"),
    "gsk": ("GSK plc", "GSK"),
    "glaxosmithkline": ("GSK plc", "GSK"),
    "bayer": ("Bayer AG", "BAYRY"),
    "boehringer": ("Boehringer Ingelheim", "PRIVATE"),
    "iovance": ("Iovance Biotherapeutics", "IOVA"),
    "zenas": ("Zenas BioPharma", "ZBIO"),
    "argenx": ("argenx SE", "ARGX"),
    "immunovant": ("Immunovant, Inc.", "IMVT"),
    "alnylam": ("Alnylam Pharmaceuticals", "ALNY"),
    "sarepta": ("Sarepta Therapeutics", "SRPT"),
    "crispr therapeutics": ("CRISPR Therapeutics", "CRSP"),
    "intellia": ("Intellia Therapeutics", "NTLA"),
    "beam therapeutics": ("Beam Therapeutics", "BEAM"),
    "viking therapeutics": ("Viking Therapeutics", "VKTX"),
    "structure therapeutics": ("Structure Therapeutics", "GPCR"),
    "daiichi sankyo": ("Daiichi Sankyo", "DSNKY"),
    "incyte": ("Incyte Corporation", "INCY"),
    "exelixis": ("Exelixis, Inc.", "EXEL"),
    "neurocrine": ("Neurocrine Biosciences", "NBIX"),
    "biomarin": ("BioMarin Pharmaceutical", "BMRN"),
    "jazz pharmaceuticals": ("Jazz Pharmaceuticals", "JAZZ"),
    "baxter": ("Baxter International", "BAX"),
    "teva": ("Teva Pharmaceutical", "TEVA"),
    "viatris": ("Viatris Inc.", "VTRS"),
    "sandoz": ("Sandoz Group", "SDZNY"),
    "b braun": ("B. Braun Medical", "PRIVATE"),
    "global blood therapeutics": ("Global Blood Therapeutics (Pfizer)", "PFE"),
    "silexion": ("Silexion Therapeutics Corp.", "SLXN"),
    "vaxcyte": ("Vaxcyte, Inc.", "PCVX"),
    "rapport therapeutics": ("Rapport Therapeutics, Inc.", "RAPP"),
    "phathom": ("Phathom Pharmaceuticals, Inc.", "PHAT"),
    "compass pathways": ("COMPASS Pathways plc", "CMPS"),
    "moleculin": ("Moleculin Biotech, Inc.", "MBRX"),
    "anktiva": ("ImmunityBio, Inc. (ANKTIVA)", "IBRX"),
    "immunitybio": ("ImmunityBio, Inc.", "IBRX"),
}

# Therapeutic indication taxonomy -> regex word-boundary patterns & public equity peer group
THERAPEUTIC_GRAPH: dict[str, tuple[tuple[str, ...], list[PeerCompany]]] = {
    "Alzheimer's & Neurodegeneration": (
        (r"\balzheimer", r"\bamyloid\b", r"\btau\b", r"\bparkinson", r"\bdementia\b", r"\bneurodegenerat", r"\bals\b", r"\bhuntington"),
        [
            PeerCompany("Eli Lilly and Company", "LLY", "Kisunla (donanemab) anti-amyloid franchise"),
            PeerCompany("Biogen Inc.", "BIIB", "Leqembi (lecanemab) Alzheimer's commercial franchise"),
            PeerCompany("Prothena Corporation", "PRTA", "Anti-amyloid / tau neurodegeneration pipeline"),
            PeerCompany("Denali Therapeutics", "DNLI", "Blood-brain barrier CNS transport platform"),
        ],
    ),
    "Obesity, GLP-1 & Metabolic": (
        (r"\bobesity\b", r"\bglp-?1\b", r"\bgip\b", r"\bsemaglutide\b", r"\btirzepatide\b", r"\bincretin\b", r"\bmash\b", r"\bnash\b", r"\bdiabetes\b"),
        [
            PeerCompany("Eli Lilly and Company", "LLY", "Zepbound/Mounjaro & orforglipron GLP-1/GIP"),
            PeerCompany("Novo Nordisk", "NVO", "Wegovy/Ozempic & CagriSema incretin portfolio"),
            PeerCompany("Viking Therapeutics", "VKTX", "VK2735 dual GLP-1/GIP agonist"),
            PeerCompany("Structure Therapeutics", "GPCR", "GSBR-1290 oral small-molecule GLP-1"),
        ],
    ),
    "Oncology, IO & Cell Therapy": (
        (r"\bcancer\b", r"\btumou?r", r"\boncolog", r"\bcarcinoma\b", r"\bmelanoma\b", r"\bleukemia\b", r"\blymphoma\b", r"\bmyeloma\b", r"\bnsclc\b", r"\bpancreatic\b", r"\bsarcoma\b", r"\bcar-t\b", r"\bpd-?1\b", r"\bpd-?l1\b", r"\bparp\b", r"\bbladder\b", r"\bdasatinib\b", r"\banktiva\b"),
        [
            PeerCompany("Merck & Co.", "MRK", "Keytruda (PD-1) & ADC oncology franchise"),
            PeerCompany("Bristol Myers Squibb", "BMY", "Opdivo / cell therapy oncology franchise"),
            PeerCompany("AstraZeneca PLC", "AZN", "Enhertu / Lynparza oncology & lung franchise"),
            PeerCompany("Iovance Biotherapeutics", "IOVA", "Amtagvi TIL cell therapy franchise"),
        ],
    ),
    "Respiratory, COPD & Immunology": (
        (r"\bcopd\b", r"\basthma\b", r"\bpulmonary\b", r"\beosinophil", r"\bautoimmune\b", r"\blupus\b", r"\brheumatoid\b", r"\bpsoriasis\b", r"\batopic dermatitis\b", r"\bcrohn", r"\bulcerative colitis\b", r"\bigg4\b", r"\bfcrn\b", r"\bmyasthenia\b", r"\bmultiple sclerosis\b", r"\bmepolizumab\b", r"\bdupixent\b"),
        [
            PeerCompany("Sanofi", "SNY", "Dupixent COPD/asthma & immunology franchise"),
            PeerCompany("Regeneron Pharmaceuticals", "REGN", "Dupixent & bispecific immunology"),
            PeerCompany("AbbVie Inc.", "ABBV", "Skyrizi & Rinvoq immunology core"),
            PeerCompany("argenx SE", "ARGX", "Vyvgart FcRn autoimmune franchise"),
        ],
    ),
    "Rare Genetic, Sickle Cell & Gene Editing": (
        (r"\bsickle cell\b", r"\boxbryta\b", r"\bvoxelotor\b", r"\bcrispr\b", r"\bgene therapy\b", r"\bgene editing\b", r"\bduchenne\b", r"\bcystic fibrosis\b", r"\bhemophilia\b", r"\borphan drug\b", r"\baav\b"),
        [
            PeerCompany("Vertex Pharmaceuticals", "VRTX", "Casgevy sickle cell gene editing & CF moat"),
            PeerCompany("CRISPR Therapeutics", "CRSP", "Casgevy commercial partner & CRISPR editing"),
            PeerCompany("Alnylam Pharmaceuticals", "ALNY", "RNAi / siRNA commercial platform"),
            PeerCompany("Sarepta Therapeutics", "SRPT", "AAV neuromuscular gene therapy"),
        ],
    ),
    "CNS, Psychiatry & Epilepsy": (
        (r"\bdepression\b", r"\btrd\b", r"\bpsilocybin\b", r"\bepilepsy\b", r"\bschizophrenia\b", r"\bbipolar\b", r"\bneuropsych", r"\bmigraine\b"),
        [
            PeerCompany("Johnson & Johnson", "JNJ", "Spravato treatment-resistant depression franchise"),
            PeerCompany("Neurocrine Biosciences", "NBIX", "CNS & neuropsychiatry portfolio"),
            PeerCompany("AbbVie Inc.", "ABBV", "Vraylar & psychiatry franchise"),
        ],
    ),
    "Gastroenterology & Specialty": (
        (r"\bvoquezna\b", r"\bgerd\b", r"\besophagitis\b", r"\bgastro", r"\bhelicobacter\b", r"\beosinophilic esophagitis\b"),
        [
            PeerCompany("Takeda Pharmaceutical", "TAK", "GI franchise (Entyvio / acid-related disorders)"),
            PeerCompany("AstraZeneca PLC", "AZN", "Nexium & GI specialty portfolio"),
        ],
    ),
    "Cardiovascular & Thrombosis": (
        (r"\bcardiovascular\b", r"\bheart failure\b", r"\bthrombosis\b", r"\bheparin\b", r"\banticoagulant\b", r"\bhypertension\b", r"\bembolization\b", r"\bvascular\b", r"\batrial fibrillation\b", r"\biron deficiency\b", r"\bmonoferric\b"),
        [
            PeerCompany("Bristol Myers Squibb", "BMY", "Eliquis / Camzyos cardiovascular franchise"),
            PeerCompany("Amgen Inc.", "AMGN", "Repatha & olpasiran Lp(a) CV franchise"),
            PeerCompany("Johnson & Johnson", "JNJ", "Cardiovascular & interventional devices"),
        ],
    ),
    "Infectious Disease & Vaccines": (
        (r"\bvaccine\b", r"\bpneumococcal\b", r"\bantiviral\b", r"\bantibiotic\b", r"\bantimicrobial\b", r"\bhiv\b", r"\bhepatitis\b", r"\brsv\b", r"\binfluenza\b", r"\bsepsis\b"),
        [
            PeerCompany("Pfizer Inc.", "PFE", "Prevnar pneumococcal vaccine & anti-infectives"),
            PeerCompany("Merck & Co.", "MRK", "Capvaxive / Vaxneuvance pneumococcal vaccines"),
            PeerCompany("Moderna, Inc.", "MRNA", "mRNA respiratory & latent virus vaccines"),
        ],
    ),
    "Sterile Manufacturing & Generics Supply": (
        (r"\bsterility\b", r"\bcontamination\b", r"\bparticulate\b", r"\bcgmp\b", r"\bsubpotent\b", r"\bmicrobial\b", r"\bproduct mix-?up\b", r"\brecall\b"),
        [
            PeerCompany("Baxter International", "BAX", "Hospital sterile injectables & IV solutions"),
            PeerCompany("Viatris Inc.", "VTRS", "Global generics & complex injectables"),
            PeerCompany("Teva Pharmaceutical", "TEVA", "US generic & specialty pharma supply"),
        ],
    ),
}

_COMPILED_THERAPEUTIC_PATTERNS: dict[str, list[re.Pattern[str]]] = {
    area: [re.compile(pat, re.IGNORECASE) for pat in patterns]
    for area, (patterns, _) in THERAPEUTIC_GRAPH.items()
}


def resolve_ticker(entity_name: str, existing_ticker: str | None = None) -> str | None:
    if existing_ticker:
        return existing_ticker.upper()
    low = entity_name.lower()
    for key, (_, ticker) in ENTITY_TICKER_MAP.items():
        if key in low:
            return None if ticker == "PRIVATE" else ticker
    return None


def classify_therapeutic_areas(text: str, existing_areas: list[str] | None = None) -> list[str]:
    matched: list[str] = []
    for area, compiled_pats in _COMPILED_THERAPEUTIC_PATTERNS.items():
        if any(p.search(text) for p in compiled_pats):
            matched.append(area)
    if not matched and existing_areas:
        return existing_areas[:3]
    return matched[:3]


def enrich_signal_entities_and_areas(signal: IntelligenceSignal) -> IntelligenceSignal:
    """Enrich an ingested signal with resolved public ticker and normalized therapeutic areas."""
    # Focus on headline, summary, conditions, and top of filing (avoids SEC Safe Harbor boilerplate)
    blob = " ".join(
        [
            signal.title,
            signal.summary,
            signal.entity_name,
            " ".join(signal.therapeutic_areas),
            signal.raw_text[:800],
        ]
    )
    ticker = resolve_ticker(signal.entity_name, signal.ticker)
    areas = classify_therapeutic_areas(blob, signal.therapeutic_areas)
    updates: dict[str, object] = {}
    if ticker != signal.ticker:
        updates["ticker"] = ticker
    if areas and areas != signal.therapeutic_areas:
        updates["therapeutic_areas"] = areas
    if not updates:
        return signal
    return signal.model_copy(update=updates)


def infer_primary_sentiment(signal: IntelligenceSignal) -> MarketSentiment:
    """Infer directional market sentiment for the originating company from verified signal mechanics."""
    low = f"{signal.title} {signal.summary} {signal.raw_text[:1200]}".lower()

    if signal.signal_type in {SignalType.TRIAL_TERMINATED, SignalType.TRIAL_SUSPENDED, SignalType.TRIAL_WITHDRAWN}:
        return MarketSentiment.BEARISH
    if signal.signal_type == SignalType.FDA_RECALL:
        return MarketSentiment.BEARISH
    if signal.signal_type == SignalType.FDA_ADVERSE_EVENT:
        return MarketSentiment.BEARISH
    if signal.signal_type == SignalType.FDA_DOCKET:
        if "withdrawal of approval" in low or "clinical hold" in low:
            return MarketSentiment.BEARISH
        if "patent extension" in low or "regulatory review period" in low:
            return MarketSentiment.BULLISH
        return MarketSentiment.CATALYST_WATCH
    if signal.signal_type == SignalType.FDA_APPROVAL:
        return MarketSentiment.BULLISH
    if signal.signal_type in {SignalType.PATENT_GRANTED, SignalType.PATENT_PUBLISHED}:
        return MarketSentiment.BULLISH
    if signal.signal_type in {SignalType.SEC_8K_CLINICAL, SignalType.SEC_8K_REGULATORY}:
        bearish_hits = sum(
            1
            for k in (
                "complete response letter",
                "clinical hold",
                "did not meet",
                "failed to meet",
                "discontinu",
                "terminated",
                "suspended",
                "adverse event",
                "safety concern",
            )
            if k in low
        )
        bullish_hits = sum(
            1
            for k in (
                "fda approval",
                "approved",
                "met primary endpoint",
                "met its primary endpoint",
                "statistically significant",
                "positive topline",
                "positive phase",
                "breakthrough therapy",
                "fast track",
                "orphan drug",
                "clearance",
            )
            if k in low
        )
        if bearish_hits > bullish_hits:
            return MarketSentiment.BEARISH
        if bullish_hits > bearish_hits:
            return MarketSentiment.BULLISH
        return MarketSentiment.CATALYST_WATCH
    if signal.signal_type in {SignalType.TRIAL_COMPLETED, SignalType.TRIAL_RESULTS_POSTED}:
        return MarketSentiment.CATALYST_WATCH
    return MarketSentiment.CATALYST_WATCH


def _normalize_company_key(name: str) -> str:
    cleaned = re.sub(r"\b(inc|corp|corporation|llc|ltd|plc|ag|se|sa|co|company|pharmaceuticals?|therapeutics?|biopharma|biosciences)\b\.?", "", name.lower())
    return re.sub(r"[^a-z0-9]+", "", cleaned)


def compute_cross_signal_arbitrage(
    signals: list[IntelligenceSignal],
    max_impacts: int = 8,
) -> list[CompetitorImpact]:
    """Cross-reference top signals against therapeutic peers to surface valuation arbitrage read-throughs."""
    impacts: list[CompetitorImpact] = []
    seen_pairs: set[tuple[str, str]] = set()

    for sig in sorted(signals, key=lambda s: s.signal_score, reverse=True)[:12]:
        primary_sentiment = infer_primary_sentiment(sig)
        source_key = _normalize_company_key(sig.entity_name)
        citation = CitationRef(
            external_id=sig.external_id,
            source=sig.source.value,
            url=sig.url,
            quote_excerpt=(sig.summary or sig.title)[:220],
            verified=True,
        )

        # Match normalized therapeutic area peer groups
        matched_areas = [a for a in sig.therapeutic_areas if a in THERAPEUTIC_GRAPH]
        if not matched_areas:
            matched_areas = [
                a
                for a in classify_therapeutic_areas(f"{sig.title} {sig.raw_text[:1500]}")
                if a in THERAPEUTIC_GRAPH
            ]

        for area in matched_areas[:1]:
            _, peers = THERAPEUTIC_GRAPH[area]
            for peer in peers:
                peer_key = _normalize_company_key(peer.name)
                if peer_key == source_key or (sig.ticker and sig.ticker == peer.ticker):
                    continue
                pair_id = (sig.external_id, peer.ticker)
                if pair_id in seen_pairs:
                    continue

                if primary_sentiment == MarketSentiment.BEARISH:
                    direction = MarketSentiment.BULLISH
                    if sig.signal_type in {SignalType.TRIAL_TERMINATED, SignalType.TRIAL_SUSPENDED}:
                        rationale = (
                            f"Competitive de-risking tailwind: {sig.entity_name}'s clinical setback "
                            f"({sig.external_id}) removes or delays a rival program in {area}, "
                            f"protecting market share for {peer.name} ({peer.focus})."
                        )
                    elif sig.signal_type == SignalType.FDA_RECALL:
                        rationale = (
                            f"Supply-substitution opportunity: FDA recall {sig.external_id} affecting "
                            f"{sig.entity_name} can shift hospital/formulary demand toward {peer.name} ({peer.focus})."
                        )
                    else:
                        rationale = (
                            f"Relative competitive benefit: regulatory/clinical friction at {sig.entity_name} "
                            f"({sig.external_id}) reduces near-term competitive pressure on {peer.name} ({peer.focus})."
                        )
                elif primary_sentiment == MarketSentiment.BULLISH:
                    if sig.signal_type in {SignalType.PATENT_GRANTED, SignalType.PATENT_PUBLISHED}:
                        direction = MarketSentiment.BEARISH
                        rationale = (
                            f"IP moat / freedom-to-operate watch: {sig.entity_name}'s US patent filing "
                            f"({sig.external_id}) expands claim coverage in {area}, warranting FTO review "
                            f"for {peer.name} ({peer.focus})."
                        )
                    else:
                        direction = MarketSentiment.BEARISH
                        rationale = (
                            f"Competitive headwind: regulatory or clinical momentum at {sig.entity_name} "
                            f"({sig.external_id}) intensifies share competition in {area} against {peer.name} ({peer.focus})."
                        )
                else:
                    direction = MarketSentiment.CATALYST_WATCH
                    rationale = (
                        f"Class read-through catalyst: upcoming/updated readout from {sig.entity_name} "
                        f"({sig.external_id}) in {area} creates sympathetic valuation volatility for {peer.name} ({peer.focus})."
                    )

                seen_pairs.add(pair_id)
                impacts.append(
                    CompetitorImpact(
                        source_entity=sig.entity_name,
                        source_external_id=sig.external_id,
                        competitor_name=peer.name,
                        ticker=peer.ticker,
                        impact_direction=direction,
                        mechanism_or_indication=area,
                        rationale=rationale,
                        supporting_citations=[citation],
                    )
                )
                break  # Top 1–2 peers per signal keeps radar sharp and non-repetitive

        if len(impacts) >= max_impacts:
            break

    return impacts
