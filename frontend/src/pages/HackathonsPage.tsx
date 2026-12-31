import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { apiFetch } from '../lib/api';
import { HackathonDiscovery } from './HackathonDiscovery';
import type { Existing } from './hackathons';

type SavedItem = {
  id: string;
  title: string;
  status: string;
  due_date: string | null;
  updated_at: string;
};

export function HackathonsPage() {
  const navigate = useNavigate();
  const [items, setItems] = useState<Existing[]>();
  const [failed, setFailed] = useState(false);
  const version = useRef(0);

  // Load only the items eligible for linking, without mounting Today's reports.
  const loadItems = useCallback(async () => {
    const id = ++version.current;
    setFailed(false);
    try {
      const response = await apiFetch('/v1/items?today_view=true&item_type=hackathon&limit=1000');
      if (!response.ok) throw new Error();
      const data: { items: SavedItem[] } = await response.json();
      if (version.current !== id) return;
      setItems(data.items
        .filter(item => item.status === 'open' || item.status === 'in_progress')
        .map(item => ({
          id: item.id, title: item.title, dueDate: item.due_date ?? undefined, updatedAt: item.updated_at,
        })));
    } catch {
      if (version.current !== id) return;
      setItems(undefined);
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    void loadItems();
    window.addEventListener('focus', loadItems);
    return () => {
      version.current++;
      window.removeEventListener('focus', loadItems);
    };
  }, [loadItems]);

  return <HackathonDiscovery items={items ?? []} canTrack={!!items} retryItems={failed ? loadItems : undefined}
    onTracked={loadItems} onViewItem={id => navigate('/today#item-' + id)} />;
}
