/** Each value as a share of the largest, for drawing bars. An all-zero series draws nothing. */
export function shares(values: number[]): number[] {
  const max = Math.max(0, ...values);
  return values.map((v) => (max > 0 ? v / max : 0));
}

export const SPEEDS = [1, 60, 1440] as const;

export const JUMPS = [
  { label: "+1 hour", ms: 3_600_000 },
  { label: "+1 day", ms: 86_400_000 },
  { label: "+7 days", ms: 7 * 86_400_000 },
] as const;

export const jumpTarget = (nowIso: string, ms: number): string => new Date(new Date(nowIso).getTime() + ms).toISOString();

export const speedLabel = (speed: number): string => (speed === 1 ? "Real time" : `${speed}x`);
