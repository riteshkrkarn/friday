// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import type { ReactNode } from 'react';
import { Station } from '../components/transit';
import type { Line, StationState } from '../lib/transit-lines';

/**
 * A ruled two-column row: label and description on the left, the control on
 * the right. One column below 768px. `station` marks rows that stand for a
 * stop on the network (an engine, provider, tool or memory backend).
 */
export function SettingRow({
  label,
  description,
  station,
  children,
}: {
  label: string;
  description?: string;
  station?: { line: Line; state?: StationState };
  children: ReactNode;
}) {
  return (
    <div
      className="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_auto] items-start gap-x-8 gap-y-2 py-4"
      style={{ borderBottom: '1px solid var(--color-border)' }}
    >
      <div className="min-w-0 flex gap-3">
        {station && <Station line={station.line} state={station.state} className="mt-[4px]" />}
        <div className="min-w-0">
          {label && <div className="text-[15px] font-medium" style={{ color: 'var(--color-text)' }}>{label}</div>}
          {description && (
            <div className="text-[13px] leading-[18px] mt-0.5 break-words max-w-[60ch]" style={{ color: 'var(--color-text-secondary)' }}>
              {description}
            </div>
          )}
        </div>
      </div>
      <div className="min-w-0 md:justify-self-end">{children}</div>
    </div>
  );
}

/** A square-knob switch. Blue when on: blue is the selection colour. */
export function Switch({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: () => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={onChange}
      disabled={disabled}
      className="relative inline-flex items-center h-[22px] w-[40px] shrink-0 cursor-pointer"
      style={{
        border: `2px solid ${checked ? 'var(--action)' : 'var(--color-input-border)'}`,
        borderRadius: 2,
        background: checked ? 'var(--action)' : 'transparent',
        opacity: disabled ? 0.45 : 1,
        cursor: disabled ? 'not-allowed' : 'pointer',
        transition: 'background-color 120ms ease-out, border-color 120ms ease-out',
      }}
    >
      <span
        aria-hidden="true"
        className="absolute top-[3px] left-[3px] h-3 w-3"
        style={{
          borderRadius: 1,
          background: checked ? 'var(--on-action)' : 'var(--color-text-secondary)',
          transform: checked ? 'translateX(18px)' : 'translateX(0)',
          transition: 'transform 140ms ease-out, background-color 120ms ease-out',
        }}
      />
    </button>
  );
}
