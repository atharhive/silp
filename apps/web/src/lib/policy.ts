export interface PolicyDraft {
  project_manager: string;
  finance: string;
  hours: string;
}

/** Digits only, so "5,00,000" and "₹ 500000" both read as 500000. */
export const parseAmount = (text: string): number | null => {
  const digits = text.replace(/[,\s₹]/g, "");
  return /^\d+$/.test(digits) && Number(digits) > 0 ? Number(digits) : null;
};

/** The same rules the server enforces, so the form can say what is wrong before sending. */
export function validatePolicy(d: PolicyDraft): { errors: Partial<Record<keyof PolicyDraft, string>>; value?: { pm: number; fin: number; hours: number } } {
  const errors: Partial<Record<keyof PolicyDraft, string>> = {};
  const pm = parseAmount(d.project_manager);
  const fin = parseAmount(d.finance);
  const hours = /^\d+$/.test(d.hours.trim()) ? Number(d.hours) : null;
  if (pm === null) errors.project_manager = "Enter an amount in rupees";
  if (fin === null) errors.finance = "Enter an amount in rupees";
  if (pm !== null && fin !== null && pm >= fin) errors.finance = "Finance's limit must be higher than the project manager's";
  if (hours === null || hours < 1 || hours > 720) errors.hours = "Enter 1 to 720 hours";
  if (Object.keys(errors).length || pm === null || fin === null || hours === null) return { errors };
  return { errors, value: { pm, fin, hours } };
}
