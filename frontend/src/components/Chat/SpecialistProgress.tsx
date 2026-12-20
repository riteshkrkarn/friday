import type { SpecialistStep } from '../../types';

export const specialistNames = {
  workload: 'Workload review',
  portfolio: 'Portfolio review',
  research: 'Opportunity research',
  planner: 'Session planning',
};

const states = {
  running: 'Running',
  complete: 'Complete',
  partial: 'Partial',
  failed: 'Failed',
  skipped: 'Skipped',
  cancelled: 'Stopped',
};

export function parseStep(text: string): SpecialistStep | undefined {
  try {
    const { role, status, sources, reused } = JSON.parse(text);
    if (typeof role === 'string' && Object.prototype.hasOwnProperty.call(specialistNames, role)
      && typeof status === 'string' && Object.prototype.hasOwnProperty.call(states, status)
      && Number.isInteger(sources) && sources >= 0 && sources <= 3
      && Number.isInteger(reused) && reused >= 0 && reused <= sources) {
      return { role: role as SpecialistStep['role'], status: status as SpecialistStep['status'], sources, reused };
    }
  } catch { /* Ignore malformed events without interrupting the answer. */ }
}

export function SpecialistProgress({ steps, live }: { steps: SpecialistStep[]; live: boolean }) {
  return (
    <div role="status" aria-live="polite" className="my-3 text-[13px]">
      <ul aria-label="Specialist progress" className="space-y-1">
        {steps.map(step => (
          <li key={step.role} className="flex flex-wrap items-baseline gap-x-3">
            <span className="font-medium">{specialistNames[step.role]}</span>
            <span style={{ color: 'var(--color-text-secondary)' }}>
              {step.status === 'running' && !live ? 'Interrupted' : states[step.status]}
              {step.sources > 0 && ' · ' + step.sources + (step.sources === 1 ? ' source' : ' sources')}
              {step.reused > 0 && ' · ' + step.reused + ' reused'}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
