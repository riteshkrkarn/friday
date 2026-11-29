import type { ReactNode } from 'react';

interface PageHeaderProps {
  title: ReactNode;
  /** Data under the title (counts, ids, timestamps). Set in mono. */
  meta?: ReactNode;
  /** One sentence on what the page is for. Set in body type. */
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}

/** The page's one title, an optional data line and sentence, actions at the right. */
export function PageHeader({ title, meta, description, actions, className = '' }: PageHeaderProps) {
  return (
    <header className={`tn-page-header ${className}`}>
      <div className="min-w-0 flex-1">
        <h1 className="tn-page-title">{title}</h1>
        {meta != null && (
          <p className="tn-mono text-[13px] mt-1" style={{ color: 'var(--color-text-secondary)' }}>
            {meta}
          </p>
        )}
        {description != null && <p className="tn-page-desc">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2 flex-wrap shrink-0">{actions}</div>}
    </header>
  );
}
