import type { components } from "./api-types.ts";
import { currentLanguage, t } from "./i18n.ts";

type Schemas = components["schemas"];
export type Settings = Schemas["Settings"];
export type Health = Schemas["Health"];
export type Overview = Schemas["Overview"];
export type Explorer = Schemas["Explorer"];
export type NodeDetails = Schemas["NodeDetails"];
export type Link = Schemas["Link"];
export type SymbolMatch = Schemas["SymbolMatch"];
export type ImpactReport = Schemas["ImpactReport"];
export type ImpactRequest = Schemas["ImpactRequest"];
export type SimulationReport = Schemas["SimulationReport"];
export type Scenario = Schemas["Scenario"];
export type Affected = Schemas["Affected"];
export type Dependency = Schemas["Dependency"];
export type CompileError = Schemas["CompileError"];
export type RiskReport = Schemas["RiskReport"];
export type AnalysisSummary = Schemas["AnalysisSummary"];
export type AnalysisResponse = Schemas["AnalysisResponse"];
export type ExplanationContext = Schemas["ExplanationContext"];
export type ExplanationResult = Schemas["ExplanationResult"];

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** The text of a failure: ours is a sentence, a validation error is a list. */
export function failureText(body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => `${d.loc?.slice(1).join(" ") ?? ""}: ${d.msg}`)
      .join(". ");
  }
  return t("The local server failed. Its terminal has the details.");
}

export async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: {
        "x-blindspot": "1",
        "x-blindspot-language": currentLanguage(),
        ...(body === undefined ? {} : { "content-type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, t("The local server does not answer. Is it still running?"));
  }
  if (response.status === 204) return undefined as T;
  const json: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, failureText(json));
  return json as T;
}
