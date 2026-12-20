import { useEffect, useState } from 'react';
import { apiFetch } from '../../lib/api';

const hiddenKey = 'friday-hidden-suggestions-day';

export function SuggestionNotice({ review }: { review: () => void }) {
  const [notice, setNotice] = useState<{ count: number; day: string }>();
  const [hidden, setHidden] = useState(() => {
    try { return localStorage.getItem(hiddenKey); } catch { return null; }
  });

  useEffect(() => {
    let generation = 0;
    const check = async () => {
      const current = ++generation;
      try {
        const response = await apiFetch('/v1/repetitions/assistance?summary=true');
        if (!response.ok) throw new Error();
        const result = await response.json();
        if (current !== generation) return;
        setNotice(Number.isInteger(result.count) && result.count > 0 &&
          typeof result.day === 'string' ? result : undefined);
      } catch {
        if (current === generation) setNotice(undefined);
      }
    };
    void check();
    const timer = setInterval(check, 60000);
    window.addEventListener('focus', check);
    return () => {
      generation++;
      clearInterval(timer);
      window.removeEventListener('focus', check);
    };
  }, []);

  if (!notice || hidden === notice.day) return null;
  const hide = () => {
    setHidden(notice.day);
    try { localStorage.setItem(hiddenKey, notice.day); } catch { /* Hidden for this view. */ }
  };

  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 mt-3 text-[14px]">
      <button type="button" className="tn-link" onClick={() => { hide(); review(); }}>
        Review {notice.count} {notice.count === 1 ? 'suggestion' : 'suggestions'} in Today
      </button>
      <button type="button" className="tn-link-quiet" onClick={hide}>Hide for today</button>
    </div>
  );
}
