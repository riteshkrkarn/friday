import { apiFetch, getBase } from './api';

export const antigravityCommand = /^\/(?:agy|antigravity)(?:\s+|$)/i;

export interface QuotaWindow {
  name: string;
  remaining: number;
  reset_at: string;
}

async function request(path: string, init: RequestInit) {
  const base = getBase();
  const host = base ? new URL(base, window.location.href).hostname : window.location.hostname;
  if (host && !['localhost', '127.0.0.1', '[::1]', 'tauri.localhost'].includes(host)) {
    throw new Error('Antigravity requires a local Friday server.');
  }
  const response = await apiFetch('/api/antigravity/' + path, {
    ...init,
    redirect: 'error',
    headers: { 'X-Friday-Antigravity': '1', 'Content-Type': 'application/json' },
  });
  const body = await response.json().catch(() => null);
  if (!response.ok || !body) {
    throw new Error(typeof body?.detail === 'string'
      ? body.detail : 'Antigravity is unavailable. Check your local Friday server.');
  }
  return body;
}

export async function askAntigravity(question: string, signal: AbortSignal): Promise<string> {
  const { answer } = await request('research', {
    method: 'POST', signal, body: JSON.stringify({ question }),
  });
  if (typeof answer !== 'string' || !answer.trim()) throw new Error('Antigravity returned no answer.');
  return answer;
}

export async function antigravityQuota(signal: AbortSignal): Promise<QuotaWindow[]> {
  const { windows } = await request('usage', { signal, cache: 'no-store' });
  if (!Array.isArray(windows) || !windows.length) throw new Error('No quota windows reported.');
  return windows;
}
