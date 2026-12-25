import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch } from '../../lib/api';

export type Provider = 'groq' | 'cloudflare' | 'nvidia' | 'vaaya' | 'nabh' | 'sarvam' | 'freemodel';
export interface Metric {
  used: number;
  limit: number | null;
  remaining: number | null;
  next_at: number | null;
  reset_at: number | null;
  provider_remaining?: number;
  provider_reset_at?: number;
}
export type Metrics = Record<'rpm' | 'rpd' | 'tpm' | 'tpd', Metric> & {
  requests?: { remaining: number; reset_at: number };
  tokens?: { remaining: number; reset_at: number };
};
export interface Model {
  id: string;
  role: string;
}
export interface RollingModel extends Model {
  metrics: Metrics;
  cooldown_until: number | null;
}
export interface CreditBudget {
  unit: 'INR' | 'tokens';
  limit: number;
  remaining: number;
  used: number;
  held: number;
  reset_at: number | null;
  models: Record<string, number>;
}
export interface Rolling {
  budget?: CreditBudget;
  enabled: boolean;
  models: RollingModel[];
  shared?: Metrics;
  cooldown_until?: number | null;
}
export interface Workers {
  enabled: boolean;
  models: (Model & { requests: number; held: number; used: number })[];
  shared?: { limit: number; remaining: number; used: number; reset_at: number; unattributed: number };
}
export interface Compression {
  provider: string;
  model: string;
  steps: number;
  original: number;
  optimized: number;
  recoveries: number;
}
export type Snapshot = { enabled: false } | {
  enabled: true;
  as_of: number;
  compression?: Compression[] | null;
  groq: Rolling;
  nvidia: Rolling;
  vaaya?: Rolling;
  nabh?: Rolling;
  sarvam?: Rolling;
  freemodel?: Rolling;
  cloudflare: Workers;
};

export function useQuotas() {
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(0);
  const offset = useRef(0);
  const pending = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    try {
      const response = await apiFetch('/v1/quotas', { signal: controller.signal, cache: 'no-store' });
      if (response.status === 404) throw new Error('Update the Friday server to view quotas.');
      if (!response.ok) throw new Error();
      const data: Snapshot = await response.json();
      if (pending.current !== controller) return;
      if (data.enabled) {
        offset.current = data.as_of - Date.now() / 1000;
        setNow(data.as_of);
      }
      setSnapshot(data);
      setError('');
    } catch (err) {
      if (pending.current === controller) {
        setError(err instanceof Error && err.message.startsWith('Update the Friday')
          ? err.message : 'Could not refresh quotas. Check the server connection.');
      }
    } finally {
      window.clearTimeout(timeout);
      if (pending.current === controller) {
        pending.current = null;
        setBusy(false);
      }
    }
  }, []);

  useEffect(() => {
    const poll = () => { if (!document.hidden) void refresh(); };
    poll();
    const clock = window.setInterval(() => {
      if (!document.hidden) setNow(Date.now() / 1000 + offset.current);
    }, 1000);
    const interval = window.setInterval(poll, 15000);
    document.addEventListener('visibilitychange', poll);
    window.addEventListener('focus', poll);
    return () => {
      window.clearInterval(clock);
      window.clearInterval(interval);
      window.removeEventListener('focus', poll);
      document.removeEventListener('visibilitychange', poll);
      pending.current?.abort();
      pending.current = null;
    };
  }, [refresh]);

  return { snapshot, error, busy, refresh, now };
}
