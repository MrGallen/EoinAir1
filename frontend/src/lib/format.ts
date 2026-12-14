import { format, isValid, parseISO } from "date-fns";

const currencyFormatter = new Intl.NumberFormat("en-IE", {
  style: "currency",
  currency: "EUR",
  maximumFractionDigits: 2,
});

export function formatCurrency(value: number): string {
  return currencyFormatter.format(value);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = parseISO(value);
  return isValid(parsed) ? format(parsed, "EEE d MMM") : value;
}

export function formatDateLong(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = parseISO(value);
  return isValid(parsed) ? format(parsed, "EEE d MMM yyyy") : value;
}

export function formatDuration(minutes: number | null | undefined): string {
  if (minutes == null) return "Duration unavailable";
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  if (hours === 0) return `${remainder}m`;
  if (remainder === 0) return `${hours}h`;
  return `${hours}h ${remainder}m`;
}

export function formatStops(stops: number | null | undefined): string {
  if (stops == null) return "Stops unknown";
  if (stops === 0) return "Direct";
  return `${stops} stop${stops === 1 ? "" : "s"}`;
}

export function formatTripLength(
  calendarDays: number | null | undefined,
  nights: number | null | undefined,
): string {
  if (calendarDays == null || nights == null) return "Length unknown";
  return `${nights} night${nights === 1 ? "" : "s"} · ${calendarDays} day${
    calendarDays === 1 ? "" : "s"
  }`;
}

export function todayIso(): string {
  return format(new Date(), "yyyy-MM-dd");
}
