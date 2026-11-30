import { api } from './client';

export type BusinessTypeChoice = { key: string; label: string; has_stay: boolean };

/** The business types offered to new signups (public; edited in the Django admin). */
export function fetchBusinessTypes(): Promise<BusinessTypeChoice[]> {
  return api<BusinessTypeChoice[]>('/business-types/');
}
