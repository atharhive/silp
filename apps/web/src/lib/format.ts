/** Number, money and time formatting. Money always uses the Indian digit grouping: ₹38,40,000. */

/** Group digits the Indian way: the last three, then pairs. */
export function groupIndian(digits: string): string {
  if (digits.length <= 3) return digits;
  const head = digits.slice(0, -3);
  const tail = digits.slice(-3);
  return head.replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + tail;
}

/** ₹31,42,146 — paise only when there are some. */
export function inr(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const negative = value < 0;
  const [whole = "0", paise] = Math.abs(value).toFixed(2).split(".");
  const rupees = groupIndian(whole);
  const text = paise && paise !== "00" ? `${rupees}.${paise}` : rupees;
  return `${negative ? "−" : ""}₹${text}`;
}

/** ₹6.0 L, ₹1.2 Cr — for tight spaces. The full figure should be one tap away. */
export function inrShort(value: number): string {
  const abs = Math.abs(value);
  const sign = value < 0 ? "−" : "";
  if (abs >= 1e7) return `${sign}₹${trim(abs / 1e7)} Cr`;
  if (abs >= 1e5) return `${sign}₹${trim(abs / 1e5)} L`;
  return inr(value);
}

function trim(n: number): string {
  return n.toFixed(2).replace(/\.?0+$/, "");
}

export function percent(fraction: number): string {
  return `${Math.round(fraction * 100)}%`;
}

export function ms(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return value >= 1000 ? `${(value / 1000).toFixed(1)} s` : `${Math.round(value)} ms`;
}

const dateTime = new Intl.DateTimeFormat("en-IN", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZone: "Asia/Kolkata",
});
const timeOnly = new Intl.DateTimeFormat("en-IN", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
  timeZone: "Asia/Kolkata",
});
const dateOnly = new Intl.DateTimeFormat("en-IN", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Asia/Kolkata",
});

export const formatDateTime = (iso: string): string => dateTime.format(new Date(iso));
export const formatTime = (iso: string): string => timeOnly.format(new Date(iso));
export const formatDate = (iso: string): string => dateOnly.format(new Date(iso));

/** "3 min ago" relative to `now` (the system clock, which may be simulated). */
export function ago(iso: string, now: Date = new Date()): string {
  const seconds = Math.round((now.getTime() - new Date(iso).getTime()) / 1000);
  if (seconds < 45) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.round(hours / 24)} d ago`;
}

/** Last six characters of an id, which is what people read out loud. */
export const shortId = (id: string): string => id.slice(-6);

const ACRONYMS = new Set(["po", "rfq", "bom", "boq", "gst", "pdf", "csv", "xlsx", "api", "inr", "id", "sla"]);

/** "send_rfq" → "Send RFQ"; sentence case for machine names, with acronyms kept upper. */
export function humanize(name: string): string {
  const words = name.replace(/[_.-]+/g, " ").trim().split(/\s+/).map((w) => (ACRONYMS.has(w.toLowerCase()) ? w.toUpperCase() : w));
  const text = words.join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** "issue_po" → "issue PO": lower case for the middle of a sentence, acronyms kept upper. */
export function plain(name: string): string {
  return name
    .replace(/[_.-]+/g, " ")
    .trim()
    .split(/\s+/)
    .map((w) => (ACRONYMS.has(w.toLowerCase()) ? w.toUpperCase() : w.toLowerCase()))
    .join(" ");
}
