import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '../../lib/api';
import { SectionHeading } from '../transit';

interface Call {
  session_id: string;
  agent_id: string;
  provider: string;
  model: string;
  latency_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  success: boolean;
  pricing: 'free' | 'unpriced' | 'verified' | 'unchecked';
  extra: { tool_name?: string; credits?: number; provider_status?: number };
  modalities?: { characters?: number; audio_seconds?: number; image_count?: number } | null;
}

interface Status {
  enabled: boolean;
  error: string;
  queued: number;
  retrying: number;
  dropped: number;
  calls: Call[];
}

function units(call: Call) {
  if (call.modalities?.audio_seconds != null) return `${call.modalities.audio_seconds} s audio`;
  if (call.modalities?.image_count != null) return `${call.modalities.image_count} images`;
  if (call.extra.credits != null) return `${call.extra.credits} credits`;
  if (call.modalities?.characters != null) return `${call.modalities.characters} characters`;
  if (call.input_tokens == null && call.output_tokens == null) return 'Usage unknown';
  return `${call.input_tokens ?? '—'} in / ${call.output_tokens ?? '—'} out`;
}

export function AIUsage() {
  const [status, setStatus] = useState<Status>();
  const [failed, setFailed] = useState(false);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      const res = await apiFetch('/v1/telemetry/ai', { signal });
      if (res.status === 404) return;
      if (!res.ok) throw new Error();
      const data: Status = await res.json();
      if (!signal?.aborted) {
        setStatus(data);
        setFailed(false);
      }
    } catch {
      if (!signal?.aborted) setFailed(true);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, [refresh]);

  if (!failed && !status?.enabled && !status?.error) return null;
  return (
    <section className="mt-12 text-sm" aria-labelledby="ai-usage">
      <div className="flex items-center justify-between gap-4">
        <SectionHeading id="ai-usage" as="h2">AI usage · MetricAI</SectionHeading>
        <button className="tn-link" type="button" onClick={() => void refresh()}>Refresh</button>
      </div>
      {failed && <p role="alert">Could not refresh AI usage.</p>}
      {status?.error && (
        <p role="status" className="py-2">
          {status.error === 'sdk_missing' ? 'Install the metricai extra to send queued usage.'
            : status.error === 'unavailable' ? 'Check the MetricAI key and local database.'
            : 'Check MetricAI delivery and local storage.'}
        </p>
      )}
      {status?.enabled && (
        <>
          <p className="py-3" style={{ color: 'var(--color-text-secondary)' }}>
            {status.queued} queued · {status.retrying} retrying · {status.dropped} dropped
          </p>
          {status.calls.length === 0 ? <p>No AI calls recorded yet.</p> : (
            <div className="overflow-auto max-h-80">
              <table className="w-full whitespace-nowrap text-left tabular-nums">
                <caption className="sr-only">Recent AI provider attempts, newest first</caption>
                <thead>
                  <tr>{['Agent / run', 'Provider / model', 'Usage', 'Duration', 'Result', 'Pricing'].map(h => (
                    <th className="pr-5 pb-2 font-medium" key={h}>{h}</th>
                  ))}</tr>
                </thead>
                <tbody>
                  {status.calls.map((call, index) => (
                    <tr key={index} style={{ borderTop: '1px solid var(--color-border)' }}>
                      <td className="py-3 pr-5">{call.agent_id}
                        {call.extra.tool_name && <span> / {call.extra.tool_name}</span>}
                        <code className="block text-xs select-all" style={{ color: 'var(--color-text-secondary)' }}>{call.session_id}</code>
                      </td>
                      <td className="pr-5">{call.provider}<span className="block text-xs">{call.model}</span></td>
                      <td className="pr-5">{units(call)}</td>
                      <td className="pr-5">{call.latency_ms == null ? '—' : `${call.latency_ms} ms`}</td>
                      <td className="pr-5">{call.success ? 'OK' : 'Failed'} {call.extra.provider_status}</td>
                      <td className="capitalize">{call.pricing}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="mt-3" style={{ color: 'var(--color-text-secondary)' }}>
            Search a run ID in MetricAI for provider cost. Pricing labels reflect your last manual check.
          </p>
        </>
      )}
    </section>
  );
}
