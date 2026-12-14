import type {
  AppConfig,
  Holiday,
  SearchRequest,
  SearchResponse,
} from "./types";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "/api";

async function readError(response: Response): Promise<string> {
  try {
    const data = await response.json();
    const detail = data?.detail;
    if (Array.isArray(detail)) {
      return detail
        .map((item: { msg?: string }) => item.msg ?? String(item))
        .join("; ");
    }
    if (typeof detail === "string") {
      return detail;
    }
    if (typeof data?.error === "string") {
      return data.error;
    }
  } catch {
    // Fall through to the status text.
  }
  return response.statusText || `Request failed (${response.status})`;
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<T>;
}

export function fetchConfig(): Promise<AppConfig> {
  return getJson<AppConfig>("/config");
}

export async function fetchHolidays(): Promise<Holiday[]> {
  const data = await getJson<{ holidays: Holiday[] }>("/holidays");
  return data.holidays;
}

async function postSearch(request: SearchRequest): Promise<{ job_id: string }> {
  const response = await fetch(`${API_BASE}/search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<{ job_id: string }>;
}

export async function searchFlights(
  request: SearchRequest,
  signal?: AbortSignal,
): Promise<SearchResponse> {
  const { job_id } = await postSearch(request);

  while (true) {
    if (signal?.aborted) {
      throw new DOMException("Aborted", "AbortError");
    }
    await new Promise((resolve) => setTimeout(resolve, 1500));
    if (signal?.aborted) {
      throw new DOMException("Aborted", "AbortError");
    }

    const response = await fetch(`${API_BASE}/search/${job_id}`, {
      cache: "no-store",
      signal,
    });
    if (!response.ok) {
      throw new Error(await readError(response));
    }
    const data = (await response.json()) as
      | { status: "running"; job_id: string }
      | { status: "failed"; job_id: string; error?: string }
      | { status: "completed"; job_id: string; response: SearchResponse };

    if (data.status === "running") {
      continue;
    }
    if (data.status === "failed") {
      throw new Error(data.error || "Search failed.");
    }
    return data.response;
  }
}
