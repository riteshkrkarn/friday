import { useState, type ReactNode } from 'react';
import { ArrowDownRight, Bookmark, ChevronRight, ListChecks } from 'lucide-react';
import { Link } from 'react-router';
import { apiFetch } from '../../lib/api';
import {
  changes, constraints, countLabel, dateLabel, heading, period, reason, type PlanReview, type ReviewItem,
} from '../../lib/plan-review';
import './plan-summary.css';

function ItemLink({ item }: { item: ReviewItem }) {
  return (
    <Link to={'/today#item-' + item.id} className="plan-link" title="View in Today">
      <bdi>{item.title}</bdi>
    </Link>
  );
}

function SaveLimit({ review }: { review: PlanReview }) {
  const [state, setState] = useState<'idle' | 'confirm' | 'saving' | 'done' | 'error'>('idle');
  const [notice, setNotice] = useState('');
  const unit = review.start === review.end ? 'day' : 'week';
  const text = 'I prefer ' + countLabel(review.limit) + ' per ' + unit + '.';

  async function save() {
    if (state === 'saving') return;
    setState('saving');
    try {
      const response = await apiFetch('/v1/personal-memory', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, kind: 'preference' }),
      });
      if (!response.ok) throw new Error();
      const record = await response.json();
      // The local memory API returns SQLite flags as integers.
      if (record?.text !== text || record.kind !== 'preference' || record.valid_until !== null
          || ![1, true].includes(record.confirmed) || ![0, 1, false, true].includes(record.shared)) {
        throw new Error();
      }
      setNotice(record.shared ? 'This preference is already shared.' : 'Saved privately. Manage sharing in Settings → Memory.');
      setState('done');
    } catch {
      setState('error');
    }
  }

  if (state === 'done') return <span role="status">{notice}</span>;
  if (state === 'idle') return (
    <button type="button" className="plan-action" onClick={() => setState('confirm')}>
      <Bookmark size={14} aria-hidden /> Save limit as a preference
    </button>
  );
  return (
    <div role="group" aria-label="Save preference" className="plan-confirm">
      <strong>Save this preference privately?</strong>
      <p>“{text}”</p>
      <p>To use it in future plans, share this preference and enable cloud processing and recall in Settings → Memory.</p>
      {state === 'error' && <p role="alert">Friday couldn’t confirm the save. Check Memory before retrying.</p>}
      <div className="flex gap-2 mt-3">
        <button type="button" className="tn-btn tn-btn-primary tn-btn-sm" disabled={state === 'saving'}
          onClick={save}>{state === 'saving' ? 'Saving…' : 'Save privately'}</button>
        <button type="button" className="tn-btn tn-btn-sm" disabled={state === 'saving'}
          onClick={() => setState('idle')}>Cancel</button>
      </div>
    </div>
  );
}

function MoreItems({ rows, review, previous, portfolio = false }: {
  rows: ReviewItem[]; review: PlanReview; previous?: PlanReview; portfolio?: boolean;
}) {
  if (!rows.length) return null;
  const title = portfolio ? 'Portfolio updates' : 'Outside this plan';
  const render = (item: ReviewItem) => (
    <li key={item.id}>
      <ItemLink item={item} />
      {!portfolio && <span>
        {previous?.sessions.some(old => old.id === item.id) && 'Previously included · '}
        {reason(item, review)}
      </span>}
    </li>
  );
  return (
    <section className="plan-other">
      <h4>{title} <span>{rows.length}</span></h4>
      {portfolio && <p>{review.projects_only ? 'Choose projects where you can show a measurable result.'
        : 'Add your contribution and a result or demo link for each completed item.'}</p>}
      <ul>{rows.slice(0, 3).map(render)}</ul>
      {rows.length > 3 && (
        <details>
          <summary><ChevronRight size={14} aria-hidden />Show {rows.length - 3} more</summary>
          <ul>{rows.slice(3).map(render)}</ul>
        </details>
      )}
    </section>
  );
}

export function PlanSummary({ review, previous, latest, children }: {
  review: PlanReview; previous?: PlanReview; latest: boolean; children: ReactNode;
}) {
  const portfolio = review.kind === 'portfolio';
  const weekly = review.start !== review.end;
  const n = review.sessions.length;
  const delta = changes(review, previous);
  const adjust = () => {
    window.dispatchEvent(new CustomEvent('friday:compose', {
      detail: n > 1 ? 'Actually, make it ' + countLabel(n - 1) + '.' : 'What about tomorrow?',
    }));
  };
  return (
    <article className="plan-summary" data-latest={latest} aria-label={portfolio ? 'Portfolio review' : 'Plan suggestion'}>
      <header>
        <span className="plan-label">{portfolio ? 'Portfolio review' : delta ? 'Revised plan'
          : review.kind === 'weekly' ? 'Weekly review' : 'Suggested plan'}</span>
        {!portfolio && <span>{period(review)}</span>}
        {!!review.limit && <span>Up to {countLabel(review.limit)}</span>}
      </header>
      {delta && <p className="plan-changes"><ArrowDownRight size={15} aria-hidden /> {delta}</p>}
      {constraints(review).map(line => <p key={line} className="plan-window">{line}</p>)}
      {n === 0 && <h3>{heading(review)}</h3>}
      {n > 0 && (
        <ol className="plan-stops" aria-label="Suggested sessions">
          {review.sessions.map((item, i) => {
            const old = delta && previous?.sessions.find(s => s.id === item.id);
            return (
              <li key={item.id}>
                <div className="plan-stop" aria-hidden>{i + 1}</div>
                <div>
                  {weekly && <time dateTime={item.day!}>{dateLabel(item.day!, true)}</time>}
                  {i === 0 ? <h3>Start with “<ItemLink item={item} />”</h3> : <ItemLink item={item} />}
                  <p>{reason(item, review)}
                    {old && old.day !== item.day && <span> · Moved from {dateLabel(old.day!)}</span>}
                    {delta && !old && <span> · Added to plan</span>}
                  </p>
                </div>
              </li>
            );
          })}
        </ol>
      )}
      <MoreItems rows={review.omitted} review={review} previous={delta ? previous : undefined} />
      <MoreItems rows={review.portfolio} review={review} portfolio />
      <footer>
        <p><ListChecks size={16} aria-hidden /> No changes made to Today or reminders.</p>
        {latest && !portfolio && (
          <div className="plan-actions">
            <button type="button" className="plan-action" onClick={adjust}>
              {n > 1 ? 'Suggest one fewer session' : 'What about tomorrow?'}
            </button>
            {review.can_save && review.limit > 0 && <SaveLimit review={review} />}
          </div>
        )}
      </footer>
      <details className="plan-details">
        <summary><ChevronRight size={14} aria-hidden /> Review details</summary>
        <div className="pt-4">{children}</div>
      </details>
    </article>
  );
}
