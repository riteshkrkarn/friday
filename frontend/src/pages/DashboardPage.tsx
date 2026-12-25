// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import { Link, useNavigate } from 'react-router';
import { Gauge, MessageSquare, Settings2 } from 'lucide-react';
import { EnergyDashboard } from '../components/Dashboard/EnergyDashboard';
import { CostComparison } from '../components/Dashboard/CostComparison';
import { TraceDebugger } from '../components/Dashboard/TraceDebugger';
import { AIUsage } from '../components/Dashboard/AIUsage';
import { PageHeader, Station } from '../components/transit';
import { useAppStore } from '../lib/store';

export function DashboardPage() {
  const navigate = useNavigate();
  const apiReachable = useAppStore((s) => s.apiReachable);
  const savings = useAppStore((s) => s.savings);
  const offline = apiReachable === false;
  const noTraffic = !savings || savings.total_tokens === 0;

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="tn-page">
        <div className="tn-page-inner">
          <PageHeader
            title="Overview"
            description="Compare local usage with estimated cloud costs."
            actions={<Link to="/quotas" className="tn-btn"><Gauge size={16} />Model quotas</Link>}
          />

          {offline ? (
            <EmptyState
              title="The Friday server is not answering"
              body="Energy, cost and traces are read from the server. Start it, or point Friday at the right address."
              action={
                <button type="button" onClick={() => navigate('/settings#connection')} className="tn-btn tn-btn-primary">
                  <Settings2 size={16} aria-hidden="true" />
                  Configure endpoint
                </button>
              }
              failed
            />
          ) : (
            <>
              {noTraffic && (
                <EmptyState
                  title="No requests yet"
                  body="Send a message and this page fills in: cost on this device next to the cloud price, power draw, and a trace of every step."
                  action={
                    <button type="button" onClick={() => navigate('/chat')} className="tn-btn tn-btn-primary">
                      <MessageSquare size={16} aria-hidden="true" />
                      Open Chat
                    </button>
                  }
                />
              )}
              <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)] gap-x-12 gap-y-12 mt-2">
                {!noTraffic && <CostComparison />}
                <EnergyDashboard />
              </div>
              <AIUsage />
              <div className="mt-12">
                <TraceDebugger />
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function EmptyState({
  title,
  body,
  action,
  failed = false,
}: {
  title: string;
  body: string;
  action: React.ReactNode;
  failed?: boolean;
}) {
  return (
    <section className="tn-empty mb-10" aria-label={title}>
      <div className="tn-empty-line" aria-hidden="true">
        <Station line="local" size={14} />
        <span className="tn-empty-seg" style={{ background: 'var(--line-local)' }} />
        <Station line="local" state={failed ? 'failed' : 'open'} size={14} />
        <span className="tn-empty-seg tn-empty-seg-pending" />
        <Station line="none" state="unavailable" size={14} />
      </div>
      <h2 className="text-[17px] font-semibold mt-5" style={{ color: 'var(--color-text)' }}>{title}</h2>
      <p className="text-[14px] leading-[21px] mt-1 max-w-[56ch]" style={{ color: 'var(--color-text-secondary)' }}>{body}</p>
      <div className="mt-5">{action}</div>
    </section>
  );
}
