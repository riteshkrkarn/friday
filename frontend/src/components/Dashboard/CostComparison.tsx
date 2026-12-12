// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import { useAppStore } from '../../lib/store';
import { lineColor, type Line } from '../../lib/transit-lines';
import { SectionHeading, Station } from '../transit';

const CLOUD_PRICING = [
  { name: 'GPT-5.6 Sol', input: 5.00, output: 30.00 },
  { name: 'Claude Fable 5', input: 10.00, output: 50.00 },
  { name: 'Gemini 3.1 Pro', input: 2.00, output: 12.00 },
];

interface CostRoute {
  name: string;
  line: Line;
  cost: number;
  note: string;
}

/**
 * Cost as lines: each route is a rail whose length is its price, the local
 * route on top. The longest rail fills the column.
 */
export function CostComparison() {
  const savings = useAppStore((s) => s.savings);
  if (!savings || savings.total_tokens === 0) return null;

  const promptK = savings.total_prompt_tokens / 1000;
  const completionK = savings.total_completion_tokens / 1000;

  const routes: CostRoute[] = [
    { name: 'This device', line: 'local', cost: savings.local_cost, note: 'electricity only' },
    ...CLOUD_PRICING.map((p) => {
      const cost = (promptK * p.input) / 1000 + (completionK * p.output) / 1000;
      const saved = cost - savings.local_cost;
      return {
        name: p.name,
        line: 'cloud' as Line,
        cost,
        note: saved > 0 ? `$${saved.toFixed(4)} more` : 'no difference',
      };
    }),
  ];
  const max = Math.max(...routes.map((r) => r.cost), 0.000001);

  return (
    <section aria-labelledby="overview-cost" className="min-w-0">
      <SectionHeading as="h2" id="overview-cost">Cost of the same tokens</SectionHeading>
      <p className="tn-mono text-[12px] mt-2" style={{ color: 'var(--color-text-tertiary)' }}>
        {savings.total_calls} requests · {savings.total_tokens.toLocaleString()} tokens
      </p>

      <ul className="tn-costlines mt-2">
        {routes.map((r) => (
          <li key={r.name} className="tn-costline">
            <span className="text-[15px] font-semibold truncate" style={{ color: 'var(--color-text)' }}>{r.name}</span>
            <span className="text-right">
              <span className="tn-mono text-[17px] font-medium" style={{ color: 'var(--color-text)' }}>${r.cost.toFixed(4)}</span>
              <span className="tn-mono text-[12px] ml-2" style={{ color: 'var(--color-text-tertiary)' }}>{r.note}</span>
            </span>
            <span className="tn-costline-rail" aria-hidden="true">
              <Station line={r.line} state={r.line === 'local' ? 'current' : 'open'} size={14} className="relative z-[1]" />
              <span className="tn-costline-bar" style={{ width: `${(r.cost / max) * 100}%`, background: lineColor(r.line) }} />
            </span>
          </li>
        ))}
      </ul>

      <p className="text-[12px] leading-[18px] mt-3 max-w-[70ch]" style={{ color: 'var(--color-text-tertiary)' }}>
        Cloud prices assume a local model writes about as many tokens per request as the cloud model would.
      </p>
    </section>
  );
}
