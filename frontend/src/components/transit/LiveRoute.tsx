import { Fragment } from 'react';
import { lineColor, type Line, type StationState } from '../../lib/transit-lines';
import { Station } from './Station';
import { Kbd } from './Kbd';

export interface LiveStop {
  id: string;
  line: Line;
  label: string;
  /** Short mono text after the label, e.g. "offline", "1.2s". */
  detail?: string;
  state: StationState;
  mono?: boolean;
  /** Makes the stop a button (the model stop opens the picker). */
  onClick?: () => void;
  title?: string;
  /** Hide the label below the `sm` breakpoint; the station stays. */
  compact?: boolean;
}

interface LiveRouteProps {
  stops: LiveStop[];
  label?: string;
  className?: string;
}

/**
 * The route a request takes right now, drawn inline in the top bar:
 * this device, the Friday server, the engine and the model. A failed stop
 * breaks the line: every segment after it is dashed grey.
 */
export function LiveRoute({ stops, label = 'Current route', className = '' }: LiveRouteProps) {
  const brokenAt = stops.findIndex((s) => s.state === 'failed');
  return (
    <ol className={`tn-live ${className}`} aria-label={label}>
      {stops.map((stop, i) => {
        const next = stops[i + 1];
        const broken = brokenAt !== -1 && i >= brokenAt;
        const pending = next && (next.state === 'unavailable' || broken);
        const body = (
          <>
            <Station line={stop.line} state={stop.state} size={12} />
            <span className={`tn-live-label ${stop.mono ? 'tn-mono' : ''} ${stop.compact ? 'hidden sm:inline' : ''}`}>
              {stop.label}
            </span>
            {stop.detail && (
              <span
                className="tn-mono tn-live-detail hidden md:inline"
                style={{ color: stop.state === 'failed' ? 'var(--fail)' : undefined }}
              >
                {stop.detail}
              </span>
            )}
          </>
        );
        return (
          <Fragment key={stop.id}>
            <li className="tn-live-stop" data-stop={stop.id}>
              {stop.onClick ? (
                <button type="button" className="tn-live-btn" onClick={stop.onClick} title={stop.title}>
                  {body}
                  <Kbd className="hidden lg:inline-flex ml-1">⌘K</Kbd>
                </button>
              ) : (
                <span className="tn-live-btn" title={stop.title}>{body}</span>
              )}
            </li>
            {next && (
              <li
                aria-hidden="true"
                data-after-stop={stop.id}
                className={`tn-live-seg ${pending ? 'tn-live-seg-pending' : ''}`}
                style={pending ? undefined : { background: lineColor(next.line) }}
              />
            )}
          </Fragment>
        );
      })}
    </ol>
  );
}
