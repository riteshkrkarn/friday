import { apiFetch } from '../lib/api';

export const sources = { devpost: 'Devpost', devfolio: 'Devfolio' };
export const modes = { remote: 'Online', in_person: 'In person', hybrid: 'Hybrid' };
export type Mode = keyof typeof modes;
type Source = keyof typeof sources;
export type Profile = {
  enabled: boolean;
  modes: Mode[];
  locations: string[];
  topics: string[];
  keywords: string[];
};
export type Existing = {
  id: string;
  title: string;
  dueDate?: string;
  updatedAt?: string;
};
export type Listing = {
  source: Source;
  url: string;
  mode: Mode | null;
  location: string | null;
  topics: string[];
  summary: string;
  registration_ends_at: string | null;
  submission_deadline: string | null;
  starts_at: string | null;
  ends_at: string | null;
  timezone: string | null;
};
export type Hackathon = {
  id: string;
  title: string;
  listings: Listing[];
  revision: string;
  ignored: boolean;
  dates_changed: boolean;
  item: { id: string; title: string; due_date: string | null; status: string } | null;
  match: 'matched' | 'possible' | 'other' | 'unfiltered';
  profile: string | null;
  reasons: string[];
  missing: string[];
};
export type Catalog = {
  sources: Record<Source, { listing_count: number; last_success_at: string | null; error: string | null }>;
  total: number;
  events: Hackathon[];
};
export type Tracking = 'interested' | 'joined';
export type Choice = {
  action: Tracking | 'ignore' | 'restore';
  due_date?: string | null;
  item_id?: string;
  item_version?: string;
};

const base = '/v1/hackathons';
export async function request<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await apiFetch(base + path, {
    method,
    ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    if (typeof error?.detail === 'string') throw new Error(error.detail);
    if (response.status === 422) throw new Error('Check the filter name and values, then try again.');
    if (response.status === 502) throw new Error('Both sources failed. Showing the last saved results.');
    throw new Error('Friday could not confirm this request. Reload the catalog before retrying.');
  }
  return response.status === 204 ? undefined as T : response.json();
}

// Search and filter the same complete local snapshot, even across API pages.
export async function readCatalog(): Promise<Catalog> {
  const path = '?include_ignored=true&limit=200&offset=';
  const first = await request<Catalog>(path + 0);
  for (let offset = 200; offset < first.total; offset += 200) {
    const next = await request<Catalog>(path + offset);
    first.events.push(...next.events);
  }
  return { ...first, events: [...new Map(first.events.map(event => [event.id, event])).values()] };
}

function calendarDate(value: string) {
  // A date-only submission deadline belongs to its calendar day in every zone.
  return new Date(value.length === 10 ? value + 'T12:00:00' : value);
}

export function localDay(value: string) {
  const d = calendarDate(value);
  return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-');
}

export function displayDate(value: string) {
  return calendarDate(value).toLocaleString(undefined, {
    day: 'numeric', month: 'short', year: 'numeric',
    ...(value.length > 10 ? { hour: 'numeric', minute: '2-digit', timeZoneName: 'short' } : {}),
  });
}

export function dates(event: Hackathon) {
  const registration = event.listings.find(l => l.registration_ends_at)?.registration_ends_at;
  const submission = event.listings.find(l => l.submission_deadline)?.submission_deadline;
  const start = event.listings.find(l => l.starts_at)?.starts_at;
  const end = event.listings.find(l => l.ends_at)?.ends_at;
  const value = registration || submission || start;
  return { registration, submission, start, end, value,
    label: registration ? 'Apply by' : submission ? 'Submit by' : start ? 'Starts' : 'See site' };
}
