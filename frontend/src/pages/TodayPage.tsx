import { useState, useMemo, useEffect, useRef } from 'react';
import { AssistancePanel } from './AssistancePanel';
import { useLocation, useNavigate } from 'react-router';
import { Mic, Plus, Check, X, MessageSquare, ArrowUpRight, Search, Bell } from 'lucide-react';
import { toast } from 'sonner';
import { apiFetch } from '../lib/api';
import { Kbd, PageHeader, SectionHeading } from '../components/transit';

type ItemType = 'hackathon' | 'project' | 'task' | 'achievement';
type ItemStatus = 'open' | 'in_progress' | 'done';

interface FridayItem {
  id: string;
  title: string;
  type: ItemType;
  dueDate?: string;
  status: ItemStatus;
  portfolioUpdated?: boolean;
  notes?: string;
  createdAt: string;
  updatedAt?: string;
}

interface LearnedRule {
  id: string;
  version?: string;
  pattern: string;
  schedule: string;
  proposal: string;
  repeats: number;
  state: 'pending' | 'accepted' | 'dismissed';
  supported?: boolean;
}

const weekdays = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

function routineTime(schedule = '0 9 * * *') {
  const [minute, hour, , , day] = schedule.split(' ');
  const time = hour.padStart(2, '0') + ':' + minute.padStart(2, '0');
  return { day, time, label: (day === '*' ? 'Daily' : weekdays[Number(day)]) + ' at ' + time };
}

function EditRoutine({ rule, disabled, change }: {
  rule: LearnedRule;
  disabled: boolean;
  change: (schedule: string) => void;
}) {
  const { day, time } = routineTime(rule.schedule);
  return (
    <details className="mt-2 text-[13px]">
      <summary className="cursor-pointer">Change schedule</summary>
      <form aria-label={'Schedule for ' + rule.pattern} className="flex flex-wrap items-center gap-2 mt-2"
        onSubmit={e => {
          e.preventDefault();
          const fields = new FormData(e.currentTarget);
          const [h, m] = String(fields.get('time')).split(':');
          change(Number(m) + ' ' + Number(h) + ' * * ' + fields.get('day'));
        }}>
        <select className="tn-select w-auto" aria-label="Repeat" name="day" defaultValue={day}>
          <option value="*">Daily</option>
          {weekdays.map((name, index) => <option key={name} value={index}>{name}</option>)}
        </select>
        <input className="tn-input w-auto" aria-label="Reminder time" type="time" required name="time" defaultValue={time} />
        <button type="submit" className="tn-btn tn-btn-sm" disabled={disabled}>
          {rule.state === 'pending' ? 'Change and accept' : 'Save schedule'}
        </button>
      </form>
    </details>
  );
}

interface ReminderNotification {
  id: string;
  subject: string;
  body: string;
  created_at: string;
}

const STORAGE_ITEMS_KEY = 'friday-items-v1';
const STORAGE_RULES_KEY = 'friday-rules-v1';
const PENDING_CREATE_KEY = 'friday-pending-item-create-v1';

type PendingCreate = { body: string; key: string };
class StaleItem extends Error {}

function loadPendingCreate(): PendingCreate | null {
  try {
    const value = JSON.parse(sessionStorage.getItem(PENDING_CREATE_KEY) || 'null');
    return value && typeof value.body === 'string' && typeof value.key === 'string'
      ? value : null;
  } catch {
    return null;
  }
}

async function legacyRecoveryKey(itemId: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(itemId));
  const hex = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
  return `legacy-item:${hex}`;
}

/** Item types are named in words; colour stays reserved for engine lines. */
const TYPE_META: Record<ItemType, { label: string }> = {
  hackathon: { label: 'Hackathon' },
  project: { label: 'Project' },
  task: { label: 'Task' },
  achievement: { label: 'Achievement' },
};

const ITEM_FILTERS = (['all', 'hackathon', 'project', 'task', 'achievement'] as const)
  .map(type => ({ type, label: type === 'all' ? 'All' : TYPE_META[type].label + 's' }));

const BRIEF_SECTIONS = [
  ['deadlines_today', 'Today and overdue deadlines'],
  ['upcoming_deadlines', 'Upcoming deadlines'],
  ['pending_updates', 'Resume and portfolio updates'],
  ['open_tasks', 'Open tasks'],
  ['hackathons', 'Hackathons'],
  ['projects', 'Projects'],
  ['achievements', 'Achievements'],
] as const;

const ROADMAP = [
  {
    title: 'Schedule Generation',
    desc: 'Daily & weekly time-blocking built automatically from your deadlines.',
  },
  {
    title: 'Local-First Finance',
    desc: 'Recurring bills and expected income routed privately with zero bank logins.',
  },
  {
    title: 'Achievement Prompts',
    desc: 'Guided resume & portfolio bullets right after a project or hackathon win.',
  },
  {
    title: 'Career & Workload',
    desc: 'Grounded discussions using your saved projects, pace, and goals.',
  },
];

const DEMO_IDS = new Set(['demo-1', 'demo-2', 'demo-3']);
const DEMO_RULE_IDS = new Set(['rule-1', 'rule-2']);

function loadItems(): FridayItem[] {
  try {
    const raw = localStorage.getItem(STORAGE_ITEMS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as FridayItem[];
    return parsed.filter((it) => !DEMO_IDS.has(it.id));
  } catch {
    return [];
  }
}

function loadRules(): LearnedRule[] {
  try {
    const raw = localStorage.getItem(STORAGE_RULES_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as LearnedRule[];
    return parsed.filter((r) => !DEMO_RULE_IDS.has(r.id));
  } catch {
    return [];
  }
}

function mapItem(it: Record<string, unknown>): FridayItem {
  return {
    updatedAt: typeof it.updated_at === 'string' ? it.updated_at : undefined,
    id: String(it.id ?? ''),
    title: String(it.title ?? ''),
    type: (['hackathon', 'project', 'task', 'achievement'].includes(String(it.item_type))
      ? String(it.item_type) : 'task') as ItemType,
    dueDate: typeof it.due_date === 'string' && it.due_date ? it.due_date : undefined,
    status: it.status === 'done' || it.status === 'in_progress' ? it.status : 'open',
    portfolioUpdated: typeof it.needs_update === 'boolean' ? !it.needs_update : undefined,
    notes: typeof it.notes === 'string' && it.notes ? it.notes : undefined,
    createdAt: typeof it.created_at === 'string' ? it.created_at.slice(0, 10) : new Date().toISOString().slice(0, 10),
  };
}

function formatDueBadge(dueDate?: string): { text: string; urgent: boolean } | null {
  if (!dueDate) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const target = new Date(dueDate + 'T00:00:00');
  const diffDays = Math.round((target.getTime() - today.getTime()) / 86400000);
  if (diffDays < 0) return { text: `${Math.abs(diffDays)}d overdue`, urgent: true };
  if (diffDays === 0) return { text: 'Due today', urgent: true };
  if (diffDays === 1) return { text: 'Due tomorrow', urgent: true };
  if (diffDays <= 7) return { text: `In ${diffDays} days`, urgent: false };
  return { text: dueDate, urgent: false };
}

export function TodayPage() {
  const navigate = useNavigate();
  const { hash, key } = useLocation();
  const [items, setItems] = useState<FridayItem[]>(loadItems);
  const [rules, setRules] = useState<LearnedRule[]>(loadRules);
  const [notifications, setNotifications] = useState<ReminderNotification[]>([]);
  const [notificationsError, setNotificationsError] = useState(false);
  const [brief, setBrief] = useState('');
  const [briefError, setBriefError] = useState(false);
  const [briefSections, setBriefSections] = useState<string[] | null>(null);
  const [briefSaving, setBriefSaving] = useState(false);
  const briefVersion = useRef<string | undefined>(undefined);
  const [routineRevision, setRoutineRevision] = useState(0);
  const pendingReview = useRef<string | null>(null);
  const [rulesError, setRulesError] = useState(false);
  const [ruleBusy, setRuleBusy] = useState(false);
  const [briefRevision, setBriefRevision] = useState(0);
  const [captureStatus, setCaptureStatus] = useState<{ active: boolean; reason?: string; trigger_key?: string } | null>(null);
  const [filterType, setFilterType] = useState<'all' | ItemType>('all');
  const [search, setSearch] = useState('');
  const [itemsReady, setItemsReady] = useState(false);
  useEffect(() => {
    if (!itemsReady || !/^#item-[a-f0-9]{12}$/.test(hash)) return;
    const target = document.getElementById(hash.slice(1));
    if (!target) {
      toast.error('This item is no longer in the Today list.');
      return;
    }
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: 'center' });
  }, [itemsReady, hash]);
  const [itemsError, setItemsError] = useState(false);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const itemsVersion = useRef(0);
  const [refreshIndex, setRefreshIndex] = useState(0);
  const pendingCreate = useRef<PendingCreate | null>(loadPendingCreate());

  const captureInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (hash === '#capture') captureInput.current?.focus();
  }, [hash, key]);

  // Quick capture state
  const [newTitle, setNewTitle] = useState('');
  const [newType, setNewType] = useState<ItemType>('task');
  const [newDue, setNewDue] = useState('');

  const persistItems = (next: FridayItem[]) => {
    itemsVersion.current += 1;
    setItems(next);
    try {
      localStorage.setItem(STORAGE_ITEMS_KEY, JSON.stringify(next));
    } catch {}
  };

  const persistRules = (next: LearnedRule[]) => {
    setRules(next);
    try {
      localStorage.setItem(STORAGE_RULES_KEY, JSON.stringify(next));
    } catch {}
  };

  // Refresh changes made by chat, voice, Telegram, and other clients.
  useEffect(() => {
    let cancelled = false;
    const refresh = async () => {
      if (busyRef.current) return;
      const version = itemsVersion.current;
      try {
        const res = await apiFetch('/v1/items?today_view=true&limit=1000');
        if (!res.ok) throw new Error('Unable to load items');
        const data = await res.json();
        if (!Array.isArray(data.items)) throw new Error('Invalid items response');
        if (!cancelled && !busyRef.current && version === itemsVersion.current) {
          const mapped: FridayItem[] = data.items
            .filter((it: Record<string, unknown>) => it.status !== 'archived')
            .map(mapItem);
          // Preserve browser-only items created by older versions.
          const cached = loadItems();
          const next = [...cached.filter((it) => it.id.startsWith('item-')), ...mapped];
          if (JSON.stringify(next) !== JSON.stringify(cached)) persistItems(next);
          setItemsReady(true);
          setItemsError(false);
        }
      } catch {
        if (!cancelled && !busyRef.current && version === itemsVersion.current) {
          setItemsReady(false);
          setItemsError(true);
        }
      }
    };
    void refresh();
    const timer = setInterval(refresh, 30000);
    window.addEventListener('focus', refresh);
    return () => {
      cancelled = true;
      clearInterval(timer);
      window.removeEventListener('focus', refresh);
    };
  }, [refreshIndex]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await apiFetch('/v1/repetitions/rules');
        if (!res.ok) throw new Error('Rules unavailable');
        const data = await res.json();
        if (!Array.isArray(data.rules)) throw new Error('Invalid routine list');
        if (!cancelled) {
          const mapped: LearnedRule[] = data.rules.map((r: Record<string, unknown>) => ({
            id: String(r.id ?? ''),
            version: typeof r.decided_at === 'string' ? r.decided_at :
              typeof r.created_at === 'string' ? r.created_at : undefined,
            pattern: String(r.label ?? r.action_key ?? ''),
            proposal: String(r.proposal_text ?? ''),
            repeats: Number(r.count ?? 0),
            schedule: String(r.suggested_schedule || '0 9 * * *'),
            supported: r.supported === true,
            state:
              r.status === 'accepted'
                ? 'accepted'
                : r.status === 'rejected'
                  ? 'dismissed'
                  : 'pending',
          }));
          persistRules(mapped);
          setRulesError(false);
        }
      } catch {
        if (!cancelled) setRulesError(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [items, routineRevision]);

  useEffect(() => {
    const id = pendingReview.current;
    if (!id) return;
    pendingReview.current = null;
    const target = document.getElementById('routine-' + id);
    if (!target || rulesError) {
      toast.error('This routine is no longer available for review.');
      return;
    }
    const details = target.closest('details');
    if (details) details.open = true;
    target.focus();
    target.scrollIntoView({ block: 'center' });
  }, [rules, rulesError]);

  useEffect(() => {
    let cancelled = false;
    apiFetch('/v1/capture/status')
      .then((res) => {
        if (!res.ok) throw new Error('Could not load capture status');
        return res.json();
      })
      .then((status) => { if (!cancelled) setCaptureStatus(status); })
      .catch(() => { if (!cancelled) setCaptureStatus({ active: false, reason: 'Status unavailable' }); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!itemsReady) return;
    let cancelled = false;
    (async () => {
      try {
        const res = await apiFetch('/v1/brief');
        if (!res.ok) throw new Error('Could not load brief');
        const data = await res.json();
        if (typeof data.text !== 'string') throw new Error('Invalid brief response');
        if (!cancelled) {
          setBrief(data.text);
          briefVersion.current = data.preferences?.updated_at;
          if (Array.isArray(data.preferences?.included_sections)) {
            const excluded = data.preferences.excluded_sections || [];
            setBriefSections(data.preferences.included_sections.filter((section: string) => !excluded.includes(section)));
          }
          setBriefError(false);
        }
      } catch {
        if (!cancelled) setBriefError(true);
      }
    })();
    return () => { cancelled = true; };
  }, [items, itemsReady, briefRevision]);

  const setBriefSection = async (section: string, include: boolean) => {
    setBriefSaving(true);
    try {
      const res = await apiFetch('/v1/brief/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ [include ? 'include' : 'exclude']: section, version: briefVersion.current }),
      });
      if (!res.ok) throw new Error('Could not save brief preferences');
      const data = await res.json();
      if (!Array.isArray(data.included_sections) || !Array.isArray(data.excluded_sections)
        || data.included_sections.includes(section) !== include
        || data.excluded_sections.includes(section) === include) throw new Error('Invalid preferences');
      briefVersion.current = data.updated_at;
      setBriefSections(data.included_sections.filter((name: string) => !(data.excluded_sections || []).includes(name)));
      setBriefRevision((revision) => revision + 1);
    } catch {
      toast.error('Could not confirm this change. Refreshing your brief preferences.');
      setBriefRevision((revision) => revision + 1);
    } finally {
      setBriefSaving(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    const refresh = async () => {
      try {
        const res = await apiFetch('/v1/reminders/notifications?unread_only=true');
        if (!res.ok) throw new Error('Could not load reminders');
        const data = await res.json();
        if (!Array.isArray(data.notifications)) throw new Error('Invalid reminders response');
        if (!cancelled) {
          setNotifications(data.notifications);
          setNotificationsError(false);
        }
      } catch {
        if (!cancelled) setNotificationsError(true);
      }
    };
    void refresh();
    const timer = setInterval(refresh, 60000);
    return () => { cancelled = true; clearInterval(timer); };
  }, []);

  const markNotificationRead = async (id: string) => {
    try {
      const res = await apiFetch(`/v1/reminders/notifications/${encodeURIComponent(id)}/read`, {
        method: 'POST',
      });
      if (!res.ok) throw new Error('Could not update reminder');
      const receipt = await res.json();
      if (receipt.id !== id || receipt.is_read !== true) throw new Error('Unverified reminder');
      setNotifications((current) => current.filter((notification) => notification.id !== id));
    } catch {
      toast.error('Could not mark the reminder as read. Please try again.');
    }
  };

  const runChange = async (change: () => Promise<void>) => {
    if (busyRef.current || !itemsReady) return;
    busyRef.current = true;
    setBusy(true);
    try {
      await change();
    } catch (error) {
      if (error instanceof StaleItem) {
        busyRef.current = false;
        setItemsReady(false);
        setRefreshIndex((index) => index + 1);
        toast.error('This item changed elsewhere. Refreshing Today before another edit.');
      } else {
        toast.error('Could not confirm the change. It may have completed. Refresh before retrying.');
      }
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const handleAddItem = async (e: React.FormEvent) => {
    e.preventDefault();
    const title = newTitle.trim();
    if (!title) return;
    await runChange(async () => {
      const body = JSON.stringify({
        title,
        item_type: newType,
        due_date: newDue || null,
        status: newType === 'achievement' ? 'done' : 'open',
        needs_update: newType === 'achievement' ? true : undefined,
      });
      if (!pendingCreate.current || pendingCreate.current.body !== body) {
        pendingCreate.current = { body, key: crypto.randomUUID() };
        try { sessionStorage.setItem(PENDING_CREATE_KEY, JSON.stringify(pendingCreate.current)); } catch {}
      }
      const res = await apiFetch('/v1/items', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': pendingCreate.current.key },
        body,
      });
      if (!res.ok) throw new Error('Save failed');
      const created = await res.json();
      if (!created?.id) throw new Error('Invalid save response');
      pendingCreate.current = null;
      try { sessionStorage.removeItem(PENDING_CREATE_KEY); } catch {}
      persistItems([mapItem(created), ...items.filter((item) => item.id !== String(created.id))]);
      setNewTitle('');
      setNewDue('');
      toast.success(`Saved ${TYPE_META[newType].label.toLowerCase()}: "${title}"`);
    });
  };

  const saveLegacyItem = async (item: FridayItem) => {
    await runChange(async () => {
      const key = await legacyRecoveryKey(item.id);
      const res = await apiFetch('/v1/items', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key },
        body: JSON.stringify({ title: item.title, item_type: item.type, due_date: item.dueDate || null,
          status: item.status, needs_update: item.portfolioUpdated === undefined ? undefined : !item.portfolioUpdated,
          notes: item.notes || '' }),
      });
      if (!res.ok) throw new Error('Save failed');
      const created = await res.json();
      if (!created?.id) throw new Error('Invalid save response');
      persistItems([mapItem(created), ...items.filter((it) => it.id !== item.id && it.id !== String(created.id))]);
      toast.success('Saved to Friday');
    });
  };

  async function changeItem(id: string, action: string, body?: Record<string, unknown>) {
    const current = items.find((item) => item.id === id);
    if (!current) throw new Error('Missing item');
    const headers: Record<string, string> = {};
    if (current.updatedAt) {
      headers['If-Match'] = '"' + current.updatedAt + '"';
      headers['Idempotency-Key'] = ['today', id, current.updatedAt, action].join(':');
    }
    if (body) headers['Content-Type'] = 'application/json';
    const response = await apiFetch(`/v1/items/${encodeURIComponent(id)}`, {
      method: body ? 'PATCH' : 'DELETE', headers, body: JSON.stringify(body),
    });
    if (response.status === 409 || response.status === 404) {
      throw new StaleItem();
    }
    if (!response.ok) throw new Error('Change failed');
    const result = await response.json();
    if (body) {
      if (result.id !== id || Object.entries(body).some(([key, value]) =>
        value !== undefined && result[key] !== value)) throw new Error('Unverified edit');
      persistItems(items.map((it) => it.id === id ? mapItem(result) : it));
    } else {
      if (result.deleted !== id) throw new Error('Unverified deletion');
      persistItems(items.filter((it) => it.id !== id));
    }
    return true;
  }

  const toggleItemStatus = async (id: string) => {
    const current = items.find((it) => it.id === id);
    if (!current) return;
    const nextStatus: ItemStatus = current.status === 'done' ? 'open' : 'done';
    await runChange(async () => {
      await changeItem(id, nextStatus, {
        status: nextStatus,
        needs_update: nextStatus === 'done' && current.type !== 'task' ? true : undefined,
      });
    });
  };

  const markPortfolioUpdated = async (id: string) => {
    await runChange(async () => {
      if (await changeItem(id, 'portfolio', { needs_update: false })) {
        toast.success('Marked resume & portfolio as updated');
      }
    });
  };

  const deleteItem = async (id: string) => {
    await runChange(async () => {
      await changeItem(id, 'delete');
    });
  };

  const updateRule = async (id: string, state: 'accepted' | 'dismissed', schedule?: string) => {
    const rule = rules.find(r => r.id === id);
    if (!rule || rulesError || ruleBusy) return;
    setRuleBusy(true);
    try {
      const res = await apiFetch(`/v1/repetitions/rules/${encodeURIComponent(id)}/decide`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          decision: schedule ? 'change' : state === 'accepted' ? 'accept' : 'reject',
          version: rule.version, updated_schedule: schedule,
        }),
      });
      if (!res.ok) throw new Error('Decision failed');
      const receipt = await res.json();
      if (receipt.id !== id || receipt.confirmed !== (state === 'accepted')
        || !receipt.decided_at
        || (state === 'accepted' && (receipt.supported !== true ||
          receipt.suggested_schedule !== (schedule ?? rule.schedule)))
        || receipt.status !== (state === 'accepted' ? 'accepted' : 'rejected')) {
        throw new Error('Unverified decision');
      }
      persistRules(rules.map(r => r.id === id
        ? { ...r, state, schedule: schedule ?? r.schedule, version: receipt.decided_at } : r));
      toast.success(state === 'accepted' ? 'Reminder schedule accepted' : 'Rule dismissed');
    } catch {
      toast.error('Could not confirm your decision. Refreshing suggestions.');
      setRoutineRevision(revision => revision + 1);
    } finally {
      setRuleBusy(false);
    }
  };

  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter((it) => {
      if (filterType !== 'all' && it.type !== filterType) return false;
      if (q && !it.title.toLowerCase().includes(q) && !(it.notes || '').toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [items, filterType, search]);

  const upcomingCount = items.filter((i) => i.status !== 'done' && i.dueDate).length;
  const needsUpdateCount = items.filter(
    (i) => i.status === 'done' && i.portfolioUpdated === false,
  ).length;
  const openCount = items.filter((i) => i.status !== 'done').length;

  const pendingRules = rules.filter((r) => r.state === 'pending');
  const activeRules = rules.filter((r) => r.state === 'accepted' && r.supported);

  const todayLabel = new Date().toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' });
  const figure = (n: number) => <span className="tn-mono font-bold" style={{ color: 'var(--color-text)' }}>{n}</span>;

  // Open items with a date first (soonest first), then undated, then done.
  const sortedItems = [...filteredItems].sort((a, b) => {
    const rank = (it: FridayItem) => (it.status === 'done' ? 2 : it.dueDate ? 0 : 1);
    const r = rank(a) - rank(b);
    if (r !== 0) return r;
    if (a.dueDate && b.dueDate) return a.dueDate.localeCompare(b.dueDate);
    return 0;
  });

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="tn-page">
        <div className="tn-page-inner">
          <PageHeader
            title="Today"
            meta={todayLabel}
            description={
              <>
                {figure(upcomingCount)} dated deadline{upcomingCount === 1 ? '' : 's'}, {figure(openCount)} open item{openCount === 1 ? '' : 's'}.
                {needsUpdateCount > 0 && (
                  <> {figure(needsUpdateCount)} finished win{needsUpdateCount === 1 ? '' : 's'} missing from your resume.</>
                )}
              </>
            }
            actions={
              <button type="button" onClick={() => navigate('/chat', { state: { discussToday: true } })} className="tn-btn">
                <MessageSquare size={16} aria-hidden="true" />
                Discuss in Chat
              </button>
            }
          />

          {itemsError && (
            <p role="alert" className="mt-4 text-sm" style={{ color: 'var(--fail)' }}>
              Friday could not load your items. Showing the last saved copy; changes are unavailable. Friday will retry shortly.
            </p>
          )}

          {items.length >= 1000 && (
            <p role="status" className="mt-4 text-sm">
              Today shows up to 1,000 saved items. Active work appears first.
            </p>
          )}

          {/* Quick Capture */}
          <form
            onSubmit={handleAddItem}
            aria-label="Quick capture"
            className="tn-capture"
          >
            <div className="flex-1 min-w-0 flex items-center gap-3 px-3">
              <Mic size={18} aria-hidden="true" style={{ color: 'var(--color-text-tertiary)', flexShrink: 0 }} />
              <input
                type="text"
                ref={captureInput}
                value={newTitle}
                disabled={busy}
                onChange={(e) => setNewTitle(e.target.value)}
                aria-label="Quick capture"
                placeholder="What do you want to track?"
                className="flex-1 min-w-0 h-11 bg-transparent text-[17px] outline-none"
                style={{ color: 'var(--color-text)' }}
              />
              {captureStatus?.active && <Kbd className="hidden md:inline-flex shrink-0">{captureStatus.trigger_key} ×2</Kbd>}
            </div>

            <div className="tn-capture-fields">
              <select
                value={newType}
                disabled={busy}
                onChange={(e) => setNewType(e.target.value as ItemType)}
                aria-label="Item type"
                className="tn-select w-auto flex-1 sm:flex-none cursor-pointer"
              >
                <option value="task">Task</option>
                <option value="hackathon">Hackathon</option>
                <option value="project">Project</option>
                <option value="achievement">Achievement</option>
              </select>

              <input
                type="date"
                value={newDue}
                disabled={busy}
                onChange={(e) => setNewDue(e.target.value)}
                aria-label="Due date"
                className="tn-input tn-mono w-auto flex-1 sm:flex-none"
              />

              <button type="submit" disabled={!newTitle.trim() || !itemsReady || busy} className="tn-btn tn-btn-primary">
                <Plus size={16} aria-hidden="true" />
                Save
              </button>
            </div>
          </form>

          <AssistancePanel items={items} rules={rules} review={(kind, id) => {
            if (kind === 'routine') {
              pendingReview.current = id;
              setRoutineRevision(r => r + 1);
              return;
            }
            setSearch('');
            setFilterType('all');
            requestAnimationFrame(() => {
              const target = document.getElementById('item-' + id);
              if (!target) {
                toast.error('This record is unavailable in the current list. Refresh Today.');
                return;
              }
              target.focus();
              target.scrollIntoView({ block: 'center' });
            });
          }} />

          <section aria-labelledby="today-brief" className="mt-8">
            <SectionHeading as="h2" id="today-brief">Morning brief</SectionHeading>
            {briefError ? (
              <p role="status" className="mt-2 text-[13px]" style={{ color: 'var(--fail)' }}>
                Could not load your brief. It will refresh when your items change.
              </p>
            ) : (
              <p className="mt-2 text-[14px] whitespace-pre-line" style={{ color: 'var(--color-text-secondary)' }}>
                {brief || 'Loading your brief…'}
              </p>
            )}
            {briefSections && (
              <details className="mt-3 text-[13px]">
                <summary className="cursor-pointer">Customize brief</summary>
                <div className="mt-2 flex flex-wrap gap-x-4 gap-y-2">
                  {BRIEF_SECTIONS.map(([id, label]) => (
                    <label key={id} className="inline-flex items-center gap-1.5">
                      <input type="checkbox" checked={briefSections.includes(id)} disabled={briefSaving}
                        onChange={(event) => setBriefSection(id, event.target.checked)} />
                      {label}
                    </label>
                  ))}
                </div>
              </details>
            )}
          </section>

          <DateLine items={items} />

          <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_320px] gap-x-12 gap-y-12 mt-12">
            {/* Item Store */}
            <section aria-labelledby="today-items" className="tn-tracked-items min-w-0">
              <SectionHeading
                as="h2"
                id="today-items"
                actions={
                  <label className="relative flex items-center">
                    <Search size={14} aria-hidden="true" className="absolute left-2.5" style={{ color: 'var(--color-text-tertiary)' }} />
                    <input
                      type="search"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      aria-label="Search items"
                      placeholder="Search items"
                      className="tn-input h-8 w-40 sm:w-48 pl-8 text-[13px]"
                    />
                  </label>
                }
              >
                Tracked items
              </SectionHeading>

              <select
                className="tn-select tn-item-filter mt-3 w-full"
                aria-label="Filter items by type"
                aria-controls="today-item-list"
                value={filterType}
                onChange={event => setFilterType(event.target.value as typeof filterType)}
              >
                {ITEM_FILTERS.map(({ type, label }) => (
                  <option key={type} value={type}>{type === 'all' ? 'All types' : label}</option>
                ))}
              </select>
              <div role="tablist" aria-label="Filter items by type" className="tn-tabs mt-2 overflow-x-auto">
                {ITEM_FILTERS.map(({ type, label }) => (
                  <button
                    key={type}
                    type="button"
                    role="tab"
                    aria-selected={filterType === type}
                    aria-controls="today-item-list"
                    onClick={() => setFilterType(type)}
                    className="tn-tab shrink-0"
                  >
                    {label}
                  </button>
                ))}
              </div>

              <ul id="today-item-list" className="flex flex-col">
                {sortedItems.length === 0 ? (
                  <li className="py-10 flex flex-col items-start gap-1" style={{ borderBottom: '1px solid var(--color-border)' }}>
                    <span className="text-[15px] font-semibold" style={{ color: 'var(--color-text)' }}>
                      {items.length === 0 ? 'Nothing tracked yet' : 'No items match'}
                    </span>
                    <span className="text-[14px]" style={{ color: 'var(--color-text-secondary)' }}>
                      {items.length === 0
                        ? 'Type a deadline or a win into the capture bar above. Friday keeps it on this computer.'
                        : 'Try another type or clear the search.'}
                    </span>
                  </li>
                ) : (
                  sortedItems.map((item) => {
                    const meta = TYPE_META[item.type];
                    const due = formatDueBadge(item.dueDate);
                    const overdue = !!due && due.text.endsWith('overdue');
                    const done = item.status === 'done';
                    return (
                      <li
                        key={item.id} id={'item-' + item.id} tabIndex={-1}
                        className="group grid grid-cols-[20px_minmax(0,1fr)_auto_32px] items-start gap-x-3 py-3"
                        style={{ borderBottom: '1px solid var(--color-border)' }}
                      >
                        <button
                          type="button"
                          onClick={() => toggleItemStatus(item.id)}
                          disabled={!itemsReady || busy || item.id.startsWith('item-')}
                          aria-label={done ? `Mark ${item.title} open` : `Mark ${item.title} done`}
                          aria-pressed={done}
                          className="mt-px w-5 h-5 flex items-center justify-center shrink-0 cursor-pointer transition-colors duration-[120ms]"
                          style={{
                            borderRadius: 2,
                            background: done ? 'var(--color-text)' : 'transparent',
                            border: `2px solid ${done ? 'var(--color-text)' : 'var(--color-input-border)'}`,
                            color: 'var(--color-bg)',
                          }}
                        >
                          {done && <Check size={12} strokeWidth={3} aria-hidden="true" />}
                        </button>

                        <div className="min-w-0">
                          <div
                            className={`text-[15px] leading-[22px] font-medium break-words ${done ? 'line-through' : ''}`}
                            style={{ color: done ? 'var(--color-text-tertiary)' : 'var(--color-text)' }}
                          >
                            {item.title}
                          </div>
                          <div className="text-[13px] mt-0.5" style={{ color: 'var(--color-text-tertiary)' }}>
                            {meta.label}{item.status === 'in_progress' && ' (in progress)'}
                          </div>

                          {item.notes && (
                            <p className="text-[13px] mt-1 max-w-[65ch]" style={{ color: 'var(--color-text-secondary)' }}>
                              {item.type === 'hackathon' && /^https:\/\/[^\s]+$/i.test(item.notes)
                                ? <a href={item.notes} target="_blank" rel="noopener noreferrer" className="tn-link">Open event ↗</a>
                                : item.notes}
                            </p>
                          )}

                          {item.id.startsWith('item-') && (
                            <div className="mt-2 text-[13px]" role="status">
                              This item was only saved in this browser.{' '}
                              <button type="button" disabled={!itemsReady || busy} onClick={() => saveLegacyItem(item)} className="tn-link font-medium">
                                Save to Friday
                              </button>
                            </div>
                          )}

                          {done && item.portfolioUpdated === false && (
                            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
                              <span className="inline-flex items-center gap-1.5 text-[13px] font-semibold" style={{ color: 'var(--color-text)' }}>
                                <Bell size={14} aria-hidden="true" />
                                Add this to your resume or portfolio
                              </span>
                              <button type="button" disabled={!itemsReady || busy || item.id.startsWith('item-')} onClick={() => markPortfolioUpdated(item.id)} className="tn-link text-[13px] font-medium">
                                Mark updated
                              </button>
                            </div>
                          )}
                        </div>

                        <span
                          className="tn-mono text-[12px] pt-0.5 text-right whitespace-nowrap"
                          style={{
                            color: overdue ? 'var(--fail)' : due?.urgent ? 'var(--color-text)' : 'var(--color-text-tertiary)',
                            fontWeight: due?.urgent ? 600 : 400,
                          }}
                        >
                          {due && !done ? due.text : ''}
                        </span>

                        <button
                          type="button"
                          onClick={() => deleteItem(item.id)}
                          disabled={!itemsReady || busy || item.id.startsWith('item-')}
                          aria-label={`Remove ${item.title}`}
                          className="tn-icon-btn tn-reveal shrink-0 -my-1"
                        >
                          <X size={16} aria-hidden="true" />
                        </button>
                      </li>
                    );
                  })
                )}
              </ul>
            </section>

            {/* Learned rules and channels */}
            <aside className="flex flex-col gap-10 min-w-0">
              <section aria-labelledby="today-rules">
                <SectionHeading as="h2" id="today-rules">Learned rules</SectionHeading>
                <p className="text-[13px] leading-[19px] mt-2" style={{ color: 'var(--color-text-secondary)' }}>
                  Times use the server’s local clock. Approval allows the scheduler to send reminders through configured channels.
                </p>
                {rulesError && (
                  <p role="alert" className="mt-2 text-sm">Suggestions may be out of date.{' '}
                    <button className="tn-link" onClick={() => setRoutineRevision(r => r + 1)}>Refresh suggestions</button>
                  </p>
                )}

                <details id="pending-routines" className="mt-3">
                  <summary className="text-[13px] cursor-pointer">Review proposed routines</summary>
                  <ul className="mt-3" style={{ borderTop: '1px solid var(--color-border)' }}>
                    {pendingRules.length === 0 ? (
                      <li className="py-3 text-[13px]" style={{ color: 'var(--color-text-tertiary)', borderBottom: '1px solid var(--color-border)' }}>
                        No suggestions waiting.
                      </li>
                    ) : (
                      pendingRules.map((rule) => (
                        <li key={rule.id} id={'routine-' + rule.id} tabIndex={-1} className="py-3 flex flex-col gap-1.5" style={{ borderBottom: '1px solid var(--color-border)' }}>
                          <div className="tn-mono text-[12px]" style={{ color: 'var(--color-text-tertiary)' }}>
                            {rule.repeats}× · {rule.pattern}
                          </div>
                          <div className="text-[14px] font-medium" style={{ color: 'var(--color-text)' }}>
                            {rule.proposal}
                          </div>
                          <div className="flex items-center gap-2 pt-1">
                            <button type="button" disabled={!rule.supported || rulesError || ruleBusy} onClick={() => updateRule(rule.id, 'accepted')} className="tn-btn tn-btn-sm tn-btn-primary">
                              <Check size={14} aria-hidden="true" />
                              Accept
                            </button>
                            <button type="button" disabled={rulesError || ruleBusy} onClick={() => updateRule(rule.id, 'dismissed')} className="tn-btn tn-btn-sm tn-btn-ghost">
                              Dismiss
                            </button>
                          </div>
                          {rule.supported && <EditRoutine key={rule.version} rule={rule} disabled={rulesError || ruleBusy}
                            change={time => updateRule(rule.id, 'accepted', time)} />}
                          {!rule.supported && (
                            <p className="text-[13px]" style={{ color: 'var(--color-text-secondary)' }}>
                              This older suggestion cannot be scheduled. You can dismiss it.
                            </p>
                          )}
                        </li>
                      ))
                    )}
                  </ul>
                </details>
                {activeRules.length > 0 && (
                  <ul className="mt-3" aria-label="Accepted reminders">
                    {activeRules.map((rule) => (
                      <li key={rule.id} className="py-3" style={{ borderBottom: '1px solid var(--color-border)' }}>
                        <p className="text-[14px]">Approved · {routineTime(rule.schedule).label} · {rule.pattern}</p>
                        <EditRoutine key={rule.version} rule={rule} disabled={rulesError || ruleBusy}
                          change={time => updateRule(rule.id, 'accepted', time)} />
                        <button type="button" disabled={rulesError || ruleBusy} onClick={() => updateRule(rule.id, 'dismissed')} className="tn-link text-[13px] mt-2">
                          Stop reminder
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section aria-labelledby="today-channels">
                <SectionHeading
                  as="h2"
                  id="today-channels"
                  actions={
                    <button type="button" onClick={() => navigate('/data-sources')} className="tn-link inline-flex items-center gap-1 text-[13px] font-medium">
                      Configure <ArrowUpRight size={14} aria-hidden="true" />
                    </button>
                  }
                >
                  Reminders
                </SectionHeading>
                {notificationsError && (
                  <p role="status" className="mt-2 text-[13px]" style={{ color: 'var(--fail)' }}>
                    Could not load reminders. Friday will retry shortly.
                  </p>
                )}
                {notifications.length > 0 && (
                  <ul className="mt-2">
                    {notifications.map((notification) => (
                      <li key={notification.id} className="py-3" style={{ borderBottom: '1px solid var(--color-border)' }}>
                        <div className="text-[14px] font-medium">{notification.subject}</div>
                        <p className="mt-1 text-[13px] whitespace-pre-line" style={{ color: 'var(--color-text-secondary)' }}>
                          {notification.body}
                        </p>
                        <button type="button" className="tn-link text-[13px] mt-2" onClick={() => markNotificationRead(notification.id)}>
                          Mark read
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <dl className="mt-1 text-[14px]">
                  <div className="flex items-center justify-between gap-3 py-2.5" style={{ borderBottom: '1px solid var(--color-border)' }}>
                    <dt style={{ color: 'var(--color-text-secondary)' }}>Voice capture</dt>
                    <dd>{captureStatus?.active ? <Kbd>{captureStatus.trigger_key} ×2</Kbd> : (captureStatus?.reason || 'Checking…')}</dd>
                  </div>
                  <div className="flex items-center justify-between gap-3 py-2.5" style={{ borderBottom: '1px solid var(--color-border)' }}>
                    <dt style={{ color: 'var(--color-text-secondary)' }}>Order</dt>
                    <dd className="text-right" style={{ color: 'var(--color-text)' }}>Email → Telegram → Web</dd>
                  </div>
                </dl>
              </section>

              <section aria-labelledby="today-roadmap">
                <SectionHeading as="h2" id="today-roadmap">Planned</SectionHeading>
                <ul className="mt-1">
                  {ROADMAP.map((row) => (
                    <li key={row.title} className="py-2.5" style={{ borderBottom: '1px solid var(--color-border)' }}>
                      <div className="text-[14px] font-medium" style={{ color: 'var(--color-text-secondary)' }}>{row.title}</div>
                      <div className="text-[13px] leading-[18px] mt-0.5" style={{ color: 'var(--color-text-tertiary)' }}>{row.desc}</div>
                    </li>
                  ))}
                </ul>
              </section>
            </aside>
          </div>
        </div>
      </div>
    </div>
  );
}

const DAYS_AHEAD = 14;

/**
 * The next two weeks as one line. Every open item with a due date is a
 * station on its day; overdue items gather at a red stop before today.
 * Neutral ink: the line is time, not an engine family.
 */
function DateLine({ items }: { items: FridayItem[] }) {
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  const days = Array.from({ length: DAYS_AHEAD }, (_, i) => {
    const d = new Date(start);
    d.setDate(start.getDate() + i);
    return d;
  });

  const byDay = new Map<number, FridayItem[]>();
  const overdue: FridayItem[] = [];
  let later = 0;
  for (const it of items) {
    if (it.status === 'done' || !it.dueDate) continue;
    const target = new Date(it.dueDate + 'T00:00:00');
    const diff = Math.round((target.getTime() - start.getTime()) / 86400000);
    if (diff < 0) overdue.push(it);
    else if (diff >= DAYS_AHEAD) later += 1;
    else byDay.set(diff, [...(byDay.get(diff) ?? []), it]);
  }
  const total = overdue.length + [...byDay.values()].reduce((n, l) => n + l.length, 0);

  const describe = (list: FridayItem[]) => list.map((it) => it.title).join(', ');

  return (
    <section aria-labelledby="today-line" className="mt-10">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="today-line" className="text-[15px] font-semibold" style={{ color: 'var(--color-text)' }}>
          Next two weeks
        </h2>
        <span className="tn-mono text-[12px]" style={{ color: 'var(--color-text-tertiary)' }}>
          {total === 0 ? 'no deadlines' : `${total} due`}
          {later > 0 ? ` · ${later} later` : ''}
        </span>
      </div>

      <ol className="tn-dateline mt-4" aria-label="Deadlines by day">
        {overdue.length > 0 && (
          <li className="tn-dl-day" data-overdue="true">
            <span className="tn-dl-stop" data-state="failed" title={describe(overdue)} />
            <span className="tn-dl-count tn-mono">{overdue.length}</span>
            <span className="tn-dl-date tn-mono" style={{ color: 'var(--fail)' }}>late</span>
            <span className="sr-only">{overdue.length} overdue: {describe(overdue)}</span>
          </li>
        )}
        {days.map((d, i) => {
          const due = byDay.get(i) ?? [];
          const weekend = d.getDay() === 0 || d.getDay() === 6;
          const label = i === 0 ? 'Today' : d.toLocaleDateString(undefined, { weekday: 'narrow' });
          return (
            <li key={i} className="tn-dl-day" data-weekend={weekend || undefined} aria-hidden={due.length === 0 || undefined}>
              {due.length > 0 ? (
                <>
                  <span className="tn-dl-stop" data-state={i === 0 ? 'current' : 'open'} title={describe(due)} />
                  {due.length > 1 && <span className="tn-dl-count tn-mono">{due.length}</span>}
                  <span className="sr-only">
                    {d.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })}: {describe(due)}
                  </span>
                </>
              ) : (
                <span aria-hidden="true" className="tn-dl-tick" />
              )}
              <span aria-hidden="true" className="tn-dl-date">
                <span className="tn-mono">{d.getDate()}</span>
                <span className="tn-dl-wd">{label}</span>
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
