import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '../../lib/api';
import { SectionHeading } from '../transit';

interface Call {
  session_id: string;
  agent_id: string;
  provider: string;
  model: string;
  latency_ms: number | null;
  first_token_latency_ms?: number | null;
  timing?: {
    request_ms: number;
    queue_ms?: number;
    prompt_ms?: number;
    generation_ms?: number;
    provider_total_ms?: number;
  };
  input_tokens: number | null;
  output_tokens: number | null;
  estimated_input_tokens?: number;
  kind?: 'initial' | 'retry' | 'fallback' | 'report';
  at?: number;
  success: boolean;
  pricing: 'free' | 'unpriced' | 'verified' | 'unchecked';
  extra: { tool_name?: string; credits?: number; provider_status?: number; cache_read_tokens?: number };
  modalities?: { characters?: number; audio_seconds?: number; image_count?: number } | null;
}

interface ChatLatency {
  session_id: string;
  at: number;
  stream: boolean;
  interrupted: boolean;
  http_status: number | null;
  total_ms: number;
  preprocessing_ms: number;
  provider_ms: number;
  tool_ms: number;
  validation_ms: number;
  other_ms: number;
  provider_count: number;
  tool_count: number;
  validation_count: number;
}

interface Status {
  enabled: boolean;
  chat_latency?: ChatLatency[];
  local?: boolean;
  exporting?: boolean;
  local_error?: boolean;
  local_dropped?: number;
  last_24h?: {
    provider: string; model: string; attempts: number; last_minute: number;
    retries: number; fallbacks: number; failures: number; limited: number;
    input_tokens: number | null; cached_tokens: number | null; output_tokens: number | null;
    missing_usage: number;
  }[];
  agent_runs?: { completed?: number; partial?: number; failed?: number };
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
  const input = call.input_tokens ?? (call.estimated_input_tokens != null
    ? `~${call.estimated_input_tokens}` : null);
  if (input == null && call.output_tokens == null) return 'Usage unknown';
  const cache = call.extra.cache_read_tokens;
  return `${input ?? '—'} in / ${call.output_tokens ?? '—'} out${cache == null ? '' : ` · ${cache} cached`}`;
}

function ms(value: number) {
  return value > 0 && value < 0.01 ? '<0.01' : value.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function RequestTiming({ call }: { call: Call }) {
  const duration = call.timing?.request_ms ?? call.latency_ms;
  const phases = [
    ['Queue', call.timing?.queue_ms],
    ['Prompt', call.timing?.prompt_ms],
    ['Generation', call.timing?.generation_ms],
    ['Provider total', call.timing?.provider_total_ms],
  ] as const;
  return (
    <td className="py-3 pr-5 tabular-nums">
      {duration == null ? '—' : `${ms(duration)} ms`}
      {call.first_token_latency_ms != null && (
        <span className="ml-2 text-xs">First token {ms(call.first_token_latency_ms)} ms</span>
      )}
      {phases.map(([label, value]) => value == null ? null : (
        <div key={label} className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
          {label} {ms(value)} ms
        </div>
      ))}
    </td>
  );
}

function ChatTimings({ rows }: { rows: ChatLatency[] }) {
  return (
    <details className="my-5">
      <summary className="cursor-pointer font-medium">
        Chat latency · {ms(rows[0].total_ms)} ms for the latest request
      </summary>
      <p className="mt-2 text-xs" style={{ color: 'var(--color-text-secondary)' }}>
        Times are in milliseconds. Counts in parentheses show calls or checks.
        Other includes retry waits and formatting. Overlapping work counts once.
      </p>
      <div className="mt-3 max-h-80 overflow-auto">
        <table className="w-full whitespace-nowrap text-left tabular-nums">
          <caption className="sr-only">Recent Chat timings in milliseconds, newest first</caption>
          <thead><tr>
            {['Chat / run', 'Preprocessing', 'Provider', 'Tools', 'Validation', 'Other', 'Total'].map(label => (
              <th key={label} scope="col" className="pr-5 pb-2 font-medium">{label}</th>
            ))}
          </tr></thead>
          <tbody>{rows.map(row => (
            <tr key={row.session_id} style={{ borderTop: '1px solid var(--color-border)' }}>
              <td className="py-3 pr-5">
                {new Date(row.at * 1000).toLocaleString()} · {row.stream ? 'Stream' : 'JSON'}
                {row.interrupted ? ' · Interrupted' : row.http_status && row.http_status >= 400 ? ` · HTTP ${row.http_status}` : ''}
                <code className="block text-xs select-all" style={{ color: 'var(--color-text-secondary)' }}>{row.session_id}</code>
              </td>
              <td className="pr-5">{ms(row.preprocessing_ms)}</td>
              <td className="pr-5">{ms(row.provider_ms)} ({row.provider_count})</td>
              <td className="pr-5">{ms(row.tool_ms)} ({row.tool_count})</td>
              <td className="pr-5">{ms(row.validation_ms)} ({row.validation_count})</td>
              <td className="pr-5">{ms(row.other_ms)}</td>
              <td className="font-medium">{ms(row.total_ms)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </details>
  );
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
        <SectionHeading id="ai-usage" as="h2">AI usage</SectionHeading>
        <button className="tn-link" type="button" onClick={() => void refresh()}>Refresh</button>
      </div>
      {failed && <p role="alert">Could not refresh AI usage.</p>}
      {(status?.local_error || !!status?.local_dropped) && (
        <p role="status">Local usage is incomplete. Check the telemetry database.</p>
      )}
      {status?.error && (
        <p role="status" className="py-2">
          {status.error === 'sdk_missing' ? 'Install the metricai extra to send queued usage.'
            : status.error === 'unavailable' ? 'Check the MetricAI key and local database.'
            : 'Check MetricAI delivery and local storage.'}
        </p>
      )}
      {status?.enabled && (
        <>
          {status.exporting !== false && (
            <p className="py-3" style={{ color: 'var(--color-text-secondary)' }}>
              MetricAI · {status.queued} queued · {status.retrying} retrying · {status.dropped} dropped
            </p>
          )}
          {!!status.last_24h?.length && (
            <div className="my-5">
              <h3 className="font-medium">Last 24 hours</h3>
              {status.agent_runs && Object.keys(status.agent_runs).length > 0 && (
                <p className="mt-1">Agent runs with AI calls · {status.agent_runs.completed ?? 0} completed · {status.agent_runs.partial ?? 0} partial · {status.agent_runs.failed ?? 0} failed</p>
              )}
              <div className="overflow-auto mt-4">
                <table className="w-full whitespace-nowrap text-left tabular-nums">
                  <caption className="sr-only">Provider usage over the last 24 hours</caption>
                  <thead><tr>{['Provider / model', 'Last minute', 'Attempts', 'Retries', 'Fallbacks', 'Failed', '429s', 'In / out', 'Cached', 'Missing usage'].map(h => (
                    <th className="pr-5 pb-2 font-medium" key={h}>{h}</th>
                  ))}</tr></thead>
                  <tbody>{status.last_24h.map(row => (
                    <tr key={row.provider + '/' + row.model} style={{ borderTop: '1px solid var(--color-border)' }}>
                      <td className="py-3 pr-5">{row.provider}<span className="block text-xs">{row.model}</span></td>
                      {[row.last_minute, row.attempts, row.retries, row.fallbacks, row.failures, row.limited,
                        `${row.input_tokens ?? '—'} / ${row.output_tokens ?? '—'}`, row.cached_tokens, row.missing_usage]
                        .map((value, index) => <td key={index} className="pr-5">{value ?? '—'}</td>)}
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
                Totals include reported tokens only. Cached tokens are part of input. Recent estimates use ~ and missing values use —.
              </p>
            </div>
          )}
          {!!status.chat_latency?.length && <ChatTimings rows={status.chat_latency} />}
          {status.calls.length === 0 ? <p>No AI calls recorded yet.</p> : (
            <div className="overflow-auto max-h-80">
              <table className="w-full whitespace-nowrap text-left tabular-nums">
                <caption className="sr-only">Recent AI provider attempts, newest first</caption>
                <thead>
                  <tr>{['Agent / run', 'Provider / model', 'Usage', 'Duration', 'Result', ...(status.exporting === false ? [] : ['Pricing'])].map(h => (
                    <th className="pr-5 pb-2 font-medium" key={h}>{h}</th>
                  ))}</tr>
                </thead>
                <tbody>
                  {status.calls.map((call, index) => (
                    <tr key={index} style={{ borderTop: '1px solid var(--color-border)' }}>
                      <td className="py-3 pr-5">{call.agent_id}
                        {call.at && <span className="ml-2 text-xs">{new Date(call.at * 1000).toLocaleString()}</span>}
                        {call.extra.tool_name && <span> / {call.extra.tool_name}</span>}
                        <code className="block text-xs select-all" style={{ color: 'var(--color-text-secondary)' }}>{call.session_id}</code>
                      </td>
                      <td className="pr-5">{call.provider}<span className="block text-xs">{call.model}</span></td>
                      <td className="pr-5">{units(call)}</td>
                      <RequestTiming call={call} />
                      <td className="pr-5">{call.success ? 'OK' : 'Failed'} {call.extra.provider_status}
                        {call.kind && call.kind !== 'initial' && <span className="block text-xs capitalize">{call.kind}</span>}
                      </td>
                      {status.exporting !== false && <td className="capitalize">{call.pricing}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="mt-3" style={{ color: 'var(--color-text-secondary)' }}>
            {status.exporting === false
              ? 'Usage is stored locally for seven days. MetricAI export is off.'
              : 'Search a run ID in MetricAI for provider cost. Pricing labels reflect your last manual check.'}
          </p>
        </>
      )}
    </section>
  );
}
