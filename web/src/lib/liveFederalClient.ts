import type { IntelligenceSignal } from "@/types/bioAlpha";

export interface LiveScanRegistryResult {
  registry: string;
  status: "ok" | "error";
  count: number;
  latencyMs: number;
  error?: string;
}

export interface LiveScanOutcome {
  scannedAt: string;
  newSignals: IntelligenceSignal[];
  registries: LiveScanRegistryResult[];
}

/**
 * Queries real US Federal Public APIs directly from the browser (all send ACAO: *)
 * so visitors on the public GitHub Pages site can watch live regulatory filings stream in.
 */
export async function runLiveFederalBrowserScan(): Promise<LiveScanOutcome> {
  const registries: LiveScanRegistryResult[] = [];
  const collected: IntelligenceSignal[] = [];

  const tasks = [
    // 1. ClinicalTrials.gov API v2 (Industry Phase 2/3 recent updates)
    (async () => {
      const t0 = performance.now();
      try {
        const url =
          "https://clinicaltrials.gov/api/v2/studies?query.term=AREA%5BLeadSponsorClass%5DINDUSTRY+AND+AREA%5BPhase%5D(PHASE2+OR+PHASE3)&sort=LastUpdatePostDate:desc&pageSize=6";
        const res = await fetch(url);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        const studies = Array.isArray(json.studies) ? json.studies : [];
        let added = 0;
        for (const s of studies) {
          const ps = s.protocolSection || {};
          const nct = ps.identificationModule?.nctId;
          if (!nct) continue;
          const sponsor = ps.sponsorCollaboratorsModule?.leadSponsor?.name || "Industry Sponsor";
          const status = ps.statusModule?.overallStatus || "UPDATED";
          const phases: string[] = ps.designModule?.phases || [];
          const conditions: string[] = ps.conditionsModule?.conditions || [];
          const title = ps.identificationModule?.briefTitle || nct;
          const updated = ps.statusModule?.lastUpdatePostDateStruct?.date || new Date().toISOString().slice(0, 10);
          const whyStopped = ps.statusModule?.whyStopped || "";
          collected.push({
            source: "clinical_trials",
            external_id: nct,
            entity_name: sponsor,
            ticker: null,
            signal_type: status === "TERMINATED" ? "trial_terminated" : status === "COMPLETED" ? "trial_completed" : "trial_status_update",
            therapeutic_areas: conditions.slice(0, 3),
            timestamp: new Date(updated).toISOString(),
            title: `[${phases.join("/") || "TRIAL"} | ${status}] ${sponsor}: ${title}`,
            summary: `${sponsor} (${phases.join("/") || "Clinical"}) status: ${status} | ${conditions.slice(0, 2).join(", ")}${whyStopped ? ` | Stopped: ${whyStopped}` : ""}`,
            raw_text: `LIVE BROWSER FETCH — NCT ID: ${nct}\nSponsor: ${sponsor}\nStatus: ${status}\nPhases: ${phases.join(", ")}\nConditions: ${conditions.join(", ")}\n${ps.descriptionModule?.briefSummary || ""}`,
            url: `https://clinicaltrials.gov/study/${nct}`,
            signal_score: status === "TERMINATED" ? 92 : status === "COMPLETED" ? 84 : 72,
            metadata: { nct_id: nct, overall_status: status, phases, live_browser_scan: true },
            content_hash: `live-ct-${nct}`,
            live_fetched: true,
          });
          added++;
        }
        registries.push({
          registry: "ClinicalTrials.gov v2",
          status: "ok",
          count: added,
          latencyMs: Math.round(performance.now() - t0),
        });
      } catch (err) {
        registries.push({
          registry: "ClinicalTrials.gov v2",
          status: "error",
          count: 0,
          latencyMs: Math.round(performance.now() - t0),
          error: err instanceof Error ? err.message : String(err),
        });
      }
    })(),

    // 2. OpenFDA Drug Enforcement Recalls
    (async () => {
      const t0 = performance.now();
      try {
        const res = await fetch("https://api.fda.gov/drug/enforcement.json?sort=report_date:desc&limit=5");
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        const items = Array.isArray(json.results) ? json.results : [];
        let added = 0;
        for (const it of items) {
          const id = it.recall_number || it.event_id;
          if (!id) continue;
          const firm = it.recalling_firm || "Manufacturer";
          const cls = it.classification || "Class II";
          const reason = it.reason_for_recall || "FDA enforcement action";
          const rdate = String(it.report_date || "");
          const iso =
            rdate.length === 8
              ? `${rdate.slice(0, 4)}-${rdate.slice(4, 6)}-${rdate.slice(6, 8)}T00:00:00Z`
              : new Date().toISOString();
          collected.push({
            source: "openfda_enforcement",
            external_id: String(id),
            entity_name: firm,
            ticker: null,
            signal_type: "fda_recall",
            therapeutic_areas: ["Sterile Manufacturing & Generics Supply"],
            timestamp: iso,
            title: `[FDA ${cls} Recall] ${firm}: ${reason.slice(0, 110)}`,
            summary: `${cls} recall (${id}) by ${firm} — ${reason.slice(0, 170)}`,
            raw_text: `LIVE BROWSER FETCH — Recall: ${id}\nFirm: ${firm}\nClassification: ${cls}\nProduct: ${it.product_description || ""}\nReason: ${reason}`,
            url: `https://api.fda.gov/drug/enforcement.json?search=recall_number:%22${encodeURIComponent(String(id))}%22`,
            signal_score: cls.includes("Class I") ? 88 : 74,
            metadata: { recall_number: id, classification: cls, live_browser_scan: true },
            content_hash: `live-fda-${id}`,
            live_fetched: true,
          });
          added++;
        }
        registries.push({
          registry: "OpenFDA Enforcement",
          status: "ok",
          count: added,
          latencyMs: Math.round(performance.now() - t0),
        });
      } catch (err) {
        registries.push({
          registry: "OpenFDA Enforcement",
          status: "error",
          count: 0,
          latencyMs: Math.round(performance.now() - t0),
          error: err instanceof Error ? err.message : String(err),
        });
      }
    })(),

    // 3. Federal Register FDA Dockets & Hatch-Waxman Patent Extensions
    (async () => {
      const t0 = performance.now();
      try {
        const res = await fetch(
          "https://www.federalregister.gov/api/v1/documents.json?conditions[agencies][]=food-and-drug-administration&per_page=5&order=newest"
        );
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        const items = Array.isArray(json.results) ? json.results : [];
        let added = 0;
        for (const it of items) {
          const docNo = it.document_number;
          if (!docNo) continue;
          const title: string = it.title || docNo;
          const entity = title.includes(";") ? title.split(";")[0].trim() : "U.S. Food and Drug Administration (FDA)";
          collected.push({
            source: "federal_register_fda",
            external_id: String(docNo),
            entity_name: entity,
            ticker: null,
            signal_type: "fda_docket",
            therapeutic_areas: ["FDA Regulatory Action"],
            timestamp: it.publication_date ? new Date(it.publication_date).toISOString() : new Date().toISOString(),
            title: `[FDA ${it.type || "Notice"} | ${docNo}] ${title}`,
            summary: (it.abstract || title).slice(0, 240),
            raw_text: `LIVE BROWSER FETCH — Document: ${docNo}\nTitle: ${title}\nPublication Date: ${it.publication_date}\nAbstract: ${it.abstract || ""}`,
            url: it.html_url || `https://www.federalregister.gov/d/${docNo}`,
            signal_score: title.toLowerCase().includes("withdrawal") ? 92 : 76,
            metadata: { document_number: docNo, live_browser_scan: true },
            content_hash: `live-fr-${docNo}`,
            live_fetched: true,
          });
          added++;
        }
        registries.push({
          registry: "Federal Register FDA",
          status: "ok",
          count: added,
          latencyMs: Math.round(performance.now() - t0),
        });
      } catch (err) {
        registries.push({
          registry: "Federal Register FDA",
          status: "error",
          count: 0,
          latencyMs: Math.round(performance.now() - t0),
          error: err instanceof Error ? err.message : String(err),
        });
      }
    })(),
  ];

  await Promise.all(tasks);

  return {
    scannedAt: new Date().toISOString(),
    newSignals: collected,
    registries,
  };
}
