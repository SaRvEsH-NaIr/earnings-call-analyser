const base = (
  import.meta.env.VITE_API_URL || "https://callscope-earnings-api.onrender.com"
).replace(/\/$/, "");
export type Company = { company: string; quarters: string[] };
export type Card = {
  id: number;
  company: string;
  call_quarter: string;
  period_type: string | null;
  basis: string;
  metric: string;
  quote: string;
  speaker: string;
  page: number;
  reviewed: boolean;
  period: string | null;
  comparison: string;
  low: number | null;
  high: number | null;
  unit: string;
  actual_value: number | null;
  fact_page: number | null;
  verdict: Exclude<keyof Summary, "total">;
  latest_quarter_period: string | null;
  latest_quarter_value: number | null;
  alt_basis_value: number | null;
};
export type Summary = {
  total: number;
  Met: number;
  Exceeded: number;
  Missed: number;
  Pending: number;
  Cant_verify: number;
};
export type Source = {
  quarter: string;
  speaker: string;
  page_start: number;
  page_end: number;
  text: string;
};
export type Reply = { answer: string; sources: Source[] };
export async function api<T>(path: string, body?: object): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), body ? 145000 : 95000);
  try {
    const response = await fetch(base + "/api/" + path, {
      signal: controller.signal,
      ...(body
        ? {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }
        : {}),
    });
    if (response.status === 429) {
      const seconds = Number(response.headers.get("Retry-After"));
      throw Error(
        seconds
          ? "Hourly question limit reached. Try again in " +
              Math.ceil(seconds / 60) +
              " min."
          : "The analyst has reached its quota. Please try again later.",
      );
    }
    if (!response.ok)
      throw Error("The server is unavailable. Please try again in a moment.");
    return (await response.json()) as T;
  } catch (error) {
    if (controller.signal.aborted)
      throw Error("The request took too long. Please try again.");
    if (error instanceof TypeError)
      throw Error(
        "Could not reach the server. Check your connection and try again.",
      );
    throw error;
  } finally {
    clearTimeout(timer);
  }
}
