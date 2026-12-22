// Only server-verified review data can create actionable item references.
export interface ReviewItem {
  id: string;
  title: string;
  due: string | null;
  status: 'open' | 'in_progress' | 'done';
  day: string | null;
  omitted: 'earlier' | 'capacity' | 'unavailable' | 'selection' | null;
}

export interface PlanReview {
  kind: 'plan' | 'weekly' | 'portfolio';
  start: string;
  end: string;
  limit: number;
  window: string;
  daily_caps: Record<string, number>;
  sessions: ReviewItem[];
  omitted: ReviewItem[];
  portfolio: ReviewItem[];
  projects_only: boolean;
  revision: boolean;
  can_save: boolean;
}

function iso(value: unknown): value is string {
  return typeof value === 'string' && /^\d{4}-\d\d-\d\d$/.test(value)
    && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().startsWith(value);
}

export function validReview(view: any): view is PlanReview {
  if (!view || !['plan', 'weekly', 'portfolio'].includes(view.kind)
    || !iso(view.start) || !iso(view.end) || view.end < view.start
    || !Number.isInteger(view.limit) || view.limit < 0 || view.limit > 7
    || typeof view.window !== 'string' || typeof view.revision !== 'boolean'
    || typeof view.projects_only !== 'boolean' || typeof view.can_save !== 'boolean') return false;
  if (!view.daily_caps || typeof view.daily_caps !== 'object' || Array.isArray(view.daily_caps)
    || Object.entries(view.daily_caps).some(([day, cap]) => !iso(day) || day < view.start || day > view.end
      || typeof cap !== 'number' || !Number.isInteger(cap) || cap < 0 || cap >= view.limit)) return false;
  const ids = new Set<string>();
  for (const group of ['sessions', 'omitted', 'portfolio']) {
    if (!Array.isArray(view[group]) || view[group].length > 48) return false;
    for (const item of view[group]) {
      if (!item || typeof item.id !== 'string' || !/^[a-f0-9]{12}$/.test(item.id)
        || ids.has(item.id) || typeof item.title !== 'string' || !item.title.trim()
        || (item.due !== null && !iso(item.due))
        || !['open', 'in_progress', 'done'].includes(item.status)
        || (item.status === 'done') !== (group === 'portfolio')) return false;
      ids.add(item.id);
      if (group === 'sessions') {
        if (!iso(item.day) || item.day < view.start || item.day > view.end) return false;
      } else if (item.day !== null) return false;
      if (group === 'omitted') {
        if (!['earlier', 'capacity', 'unavailable', 'selection'].includes(item.omitted)) return false;
      } else if (item.omitted !== null) return false;
    }
  }
  return view.sessions.length <= view.limit
    && (view.kind !== 'portfolio' || (!view.limit && !view.omitted.length))
    && (view.kind !== 'plan' || !view.portfolio.length);
}

export function dateLabel(day: string, weekday = false) {
  // A planner date belongs to the user's selected zone. Never shift it to UTC.
  return new Date(day + 'T12:00:00').toLocaleDateString('en-US', {
    weekday: weekday ? 'short' : undefined, month: 'short', day: 'numeric',
  });
}

export const countLabel = (n: number) => n === 1 ? '1 session' : n + ' sessions';

export function period(view: PlanReview) {
  return view.start === view.end ? dateLabel(view.start, true)
    : dateLabel(view.start) + ' – ' + dateLabel(view.end);
}

export function constraints(view: PlanReview) {
  const lines: string[] = [];
  if (view.window && view.limit) lines.push('Suggested window · ' + view.window);
  const groups = new Map<number, string[]>();
  for (const [day, cap] of Object.entries(view.daily_caps)) {
    const days = groups.get(cap) ?? [];
    days.push(dateLabel(day));
    groups.set(cap, days);
  }
  for (const [cap, days] of groups) {
    const label = cap ? 'Up to ' + countLabel(cap) : 'No work';
    lines.push(label + ' on ' + days.join(', '));
  }
  if (view.start !== view.end) {
    const days = new Set(view.sessions.map(item => item.day!));
    for (const day of days) {
      const n = view.sessions.filter(item => item.day === day).length;
      if (n > 1) lines.push('Check that ' + countLabel(n) + ' fit on ' + dateLabel(day));
    }
  }
  return lines;
}

export function changes(review: PlanReview, previous?: PlanReview) {
  if (!review.revision || review.kind === 'portfolio' || !previous || previous.kind === 'portfolio') return '';
  const from = previous.sessions;
  const to = review.sessions;
  const removed = from.filter(a => !to.some(b => b.id === a.id));
  const moved = to.filter(b => from.some(a => b.id === a.id && b.day !== a.day));
  const added = to.filter(b => !from.some(a => a.id === b.id));
  const labels = [
    from.length !== to.length && from.length + ' → ' + countLabel(to.length),
    moved.length > 0 && moved.length + ' moved',
    removed.length > 0 && removed.length + ' removed from plan',
    added.length > 0 && added.length + ' added',
    previous.limit !== review.limit && from.length === to.length && 'limit changed',
    previous.window !== review.window && 'time window changed',
  ].filter(Boolean);
  return labels.join(' · ') || 'Same sessions as before';
}

export function reason(item: ReviewItem, view: PlanReview): string {
  const due = item.due ? dateLabel(item.due) : '';
  if (item.omitted === 'earlier') return 'Due ' + due + ', before this plan starts';
  if (item.omitted === 'selection') return 'Outside your selection';
  if (item.omitted === 'unavailable') return !view.limit || !due
    ? 'No sessions available' : 'No session available by ' + due;
  if (item.omitted === 'capacity') return due ? 'At capacity · due ' + due : 'Session limit reached';
  if (item.due && item.due < view.start) return 'Overdue since ' + due;
  if (item.due && item.day && item.day < item.due) {
    const days = (Date.parse(item.due) - Date.parse(item.day)) / 86400000;
    return 'Due ' + due + ' · ' + days + (days === 1 ? ' day' : ' days') + ' to spare';
  }
  if (item.due) {
    const rest = [...view.sessions.slice(1), ...view.omitted.filter(other => other.omitted === 'capacity')];
    const earliest = view.sessions[0]?.id === item.id && rest.length > 0
      && rest.every(other => !other.due || other.due > item.due!);
    if (earliest) return 'Due ' + due + ' · earliest deadline';
    return 'Due ' + due + (item.status === 'in_progress' ? ' · already in progress' : '');
  }
  if (item.status === 'in_progress') return 'Already in progress';
  return 'No deadline set';
}

export function heading(view: PlanReview) {
  if (view.kind === 'portfolio') {
    if (!view.portfolio.length) return 'No matching portfolio items';
    return view.projects_only ? 'Consider these completed projects' : 'Update your portfolio';
  }
  if (!view.limit) return view.start === view.end ? 'Keep this day free' : 'Keep this week free';
  if (!view.sessions.length) return view.omitted.length ? 'No work fits this plan' : 'No matching work to plan';
  return 'Start with';
}

export function reviewText(view: PlanReview, previous?: PlanReview) {
  const lines = view.kind === 'portfolio' ? [] : [period(view) + (view.limit ? ' · Up to ' + countLabel(view.limit) : '')];
  const delta = changes(view, previous);
  if (delta) lines.push(delta);
  lines.push(...constraints(view));
  if (!view.sessions.length) lines.push(heading(view));
  for (const item of view.sessions) lines.push(dateLabel(item.day!, true) + ' · ' + item.title + ' — ' + reason(item, view));
  if (view.omitted.length) lines.push('Outside this plan');
  for (const item of view.omitted) lines.push(item.title + ' — ' + reason(item, view));
  if (view.portfolio.length && view.kind !== 'portfolio') lines.push('Portfolio updates');
  for (const item of view.portfolio) lines.push(item.title);
  lines.push('No changes made to Today or reminders.');
  return lines.join('\n');
}
