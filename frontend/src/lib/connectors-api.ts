// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import { apiFetch, getBase, isTauri } from './api';
import type { ConnectorInfo, SyncStatus, ConnectRequest, ConnectResponse } from '../types/connectors';

// ---------------------------------------------------------------------------
// Connectors API
// ---------------------------------------------------------------------------
//
// Every call here must go through apiFetch() (not a bare fetch()) so the
// Bearer auth header is attached when OPENJARVIS_API_KEY is set -- direct
// fetch() calls silently 401 against an authenticated server, exactly the
// bug apiFetch was introduced to prevent elsewhere (#266). This file was
// missed when that fix landed.

export async function listConnectors(): Promise<ConnectorInfo[]> {
  const res = await apiFetch('/v1/connectors');
  if (!res.ok) throw new Error(`Failed to list connectors: ${res.status}`);
  const data = await res.json();
  return data.connectors || [];
}

export async function getConnector(id: string): Promise<ConnectorInfo> {
  const res = await apiFetch(`/v1/connectors/${encodeURIComponent(id)}`);
  if (!res.ok) throw new Error(`Failed to get connector ${id}: ${res.status}`);
  return res.json();
}

export async function connectSource(id: string, req: ConnectRequest): Promise<ConnectResponse> {
  const res = await apiFetch(`/v1/connectors/${encodeURIComponent(id)}/connect`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  });
  if (!res.ok) {
    // Surface the backend's actionable detail (e.g. malformed Client ID /
    // Secret) instead of a bare status code so the UI can render it.
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to connect ${id}: ${res.status}`);
  }
  return res.json();
}

export async function gmailDraftAccess(revoke = false): Promise<boolean> {
  const res = await apiFetch('/v1/connectors/gmail/drafts/access', { method: revoke ? 'DELETE' : 'GET' });
  if (!res.ok) throw new Error('Could not check Gmail draft access.');
  return (await res.json()).enabled === true;
}

/** Open consent and poll the requested grant, including optional Gmail draft access. */
export async function startServerOAuth(id: string, oauthStartPath?: string, drafts = false): Promise<void> {
  const path = oauthStartPath || `/v1/connectors/${encodeURIComponent(id)}/oauth/start`;
  if (id === 'gmail') {
    // Start with the local API key, then open only Google's URL in the browser.
    const res = await apiFetch('/v1/connectors/gmail/oauth/start' + (drafts ? '?drafts=true' : ''), { method: 'POST' });
    if (!res.ok) throw new Error('Check your Google OAuth client and try again.');
    const url = new URL((await res.json()).url);
    if (url.origin !== 'https://accounts.google.com') throw new Error('Unexpected sign-in address.');
    if (isTauri()) {
      const { open } = await import('@tauri-apps/plugin-shell');
      await open(url.href);
    } else {
      const popup = window.open(url.href, '_blank', 'width=600,height=700');
      if (!popup) throw new Error('Allow pop-ups for Friday and try again.');
      popup.opener = null;
    }
  } else {
    window.open(`${getBase()}${path}`, '_blank', 'width=600,height=700');
  }
  return new Promise((resolve, reject) => {
    const interval = setInterval(async () => {
      try {
        const connected = drafts ? await gmailDraftAccess() : (await getConnector(id)).connected;
        if (connected) {
          clearInterval(interval);
          clearTimeout(timer);
          resolve();
        }
      } catch {
        // ignore transient polling errors
      }
    }, 2000);
    const timer = setTimeout(() => {
      clearInterval(interval);
      reject(new Error('Authorization timed out. Try again.'));
    }, 180000);
  });
}

export type ChatSource = 'gmail' | 'notion';
export interface ChatAccess {
  link: string;
  account: string;
  selection: string[];
  cloud: boolean;
  choices: Array<{ id: string; name: string; kind: 'label' | 'page' | 'data_source' }>;
}

export async function chatAccess(source: ChatSource, changes?: Pick<ChatAccess, 'link' | 'selection' | 'cloud'> | null): Promise<ChatAccess> {
  const res = await apiFetch(`/v1/connectors/${source}/chat`, changes === null
    ? { method: 'DELETE' }
    : changes ? { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(changes) } : {});
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw new Error(typeof error.detail === 'string' ? error.detail : 'Could not update Chat access.');
  }
  return res.json();
}

export class ConnectorApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = 'ConnectorApiError';
  }
}

export async function disconnectSource(
  id: string,
  signal?: AbortSignal,
): Promise<void> {
  const res = await apiFetch(`/v1/connectors/${encodeURIComponent(id)}/disconnect`, {
    method: 'POST',
    signal,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new ConnectorApiError(
      err.detail || `Failed to disconnect ${id}: ${res.status}`,
      res.status,
    );
  }
}

export interface DisconnectUntilCompleteOptions {
  signal?: AbortSignal;
  retryDelayMs?: number;
  onPending?: (message: string) => void;
}

function waitForDisconnectRetry(delayMs: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException('Disconnect cancelled', 'AbortError'));
      return;
    }

    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', handleAbort);
      resolve();
    }, delayMs);
    const handleAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('Disconnect cancelled', 'AbortError'));
    };
    signal?.addEventListener('abort', handleAbort, { once: true });
  });
}

/**
 * Finish a disconnect even when the backend first returns 409 while an active
 * sync is stopping. The server deliberately keeps credentials and indexed
 * data intact until that worker exits; retrying is what completes cleanup.
 */
export async function disconnectSourceUntilComplete(
  id: string,
  {
    signal,
    retryDelayMs = 1500,
    onPending,
  }: DisconnectUntilCompleteOptions = {},
): Promise<void> {
  while (true) {
    try {
      await disconnectSource(id, signal);
      return;
    } catch (err) {
      if (!(err instanceof ConnectorApiError) || err.status !== 409) {
        throw err;
      }
      onPending?.(err.message);
      await waitForDisconnectRetry(retryDelayMs, signal);
    }
  }
}

export async function getSyncStatus(id: string): Promise<SyncStatus> {
  const res = await apiFetch(`/v1/connectors/${encodeURIComponent(id)}/sync`);
  if (!res.ok) throw new Error(`Failed to get sync status for ${id}: ${res.status}`);
  return res.json();
}

export async function triggerSync(id: string): Promise<{ connector_id: string; chunks_indexed: number; status: string }> {
  const res = await apiFetch(`/v1/connectors/${encodeURIComponent(id)}/sync`, {
    method: 'POST',
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Sync failed: ${res.status}`);
  }
  return res.json();
}
