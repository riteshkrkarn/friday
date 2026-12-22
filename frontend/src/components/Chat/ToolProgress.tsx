import type { ToolCallInfo } from '../../types';

const actions: Record<string, string> = {
  add: 'Save item',
  get: 'Check item',
  update: 'Update item',
  delete: 'Remove item',
  list: 'Find items',
  pending_updates: 'Check portfolio updates',
  upcoming: 'Check deadlines',
  morning_brief: 'Morning brief',
  reminder_preview: 'Preview reminders',
  notifications: 'Check unread reminders',
  suggestions: 'Check suggestions',
  reminder_activity: 'Check scheduled reminders',
  routine_suggestions: 'Check routine suggestions',
};

export function operationName(call: ToolCallInfo) {
  if (call.tool === 'connected_search') return 'Search connected sources';
  if (call.tool === 'item_store' && call.operation && Object.prototype.hasOwnProperty.call(actions, call.operation)) {
    return actions[call.operation];
  }
  return call.tool === 'item_store' ? 'Today items' : call.tool;
}

export function ToolProgress({ calls, interrupted, live }: {
  calls: ToolCallInfo[];
  interrupted?: boolean;
  live: boolean;
}) {
  const active = calls.filter(c => c.status === 'running' && live);
  const completed = calls.filter(c => c.status === 'success').length;
  const reused = calls.filter(c => c.status === 'success' && c.reused).length;
  const unknown = calls.filter(c => c.unknownOutcome || (!live && c.status === 'running')).length;
  const failed = calls.length - completed - active.length - unknown;
  const warning = failed || unknown || interrupted;
  const parts = [
    active.length ? 'Running ' + active.map(operationName).join(', ') : '',
    completed ? completed + ' of ' + calls.length + (calls.length === 1 ? ' step completed' : ' steps completed') : '',
    reused ? reused + ' reused' : '',
    failed ? failed + ' failed' : '',
    unknown ? unknown + ' unconfirmed' : '',
    interrupted && !failed && !unknown ? 'Request interrupted' : '',
  ];
  return (
    <div role="status" aria-live="polite" aria-atomic="true" className="mt-3 mb-2 text-sm"
      style={{ color: warning ? 'var(--color-text)' : 'var(--color-text-secondary)' }}>
      <span className="font-medium">{parts.filter(Boolean).join(' · ')}</span>
      {unknown > 0 && <p>Check unconfirmed actions in Today or the connected service before retrying.</p>}
    </div>
  );
}
