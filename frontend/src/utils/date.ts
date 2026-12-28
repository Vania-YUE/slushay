import { useEffect, useState } from 'react';

function pad2(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

/** Format a local Date object into real-world YYYY-MM-DD (year-month-day only). */
export function formatDateYmd(date: Date): string {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

/** Return today's real local wall-clock date as YYYY-MM-DD. */
export function getTodayYmd(): string {
  return formatDateYmd(new Date());
}

/** Convert an ISO timestamp string to local YYYY-MM-DD (returns '' if invalid). */
export function formatIsoToYmd(iso?: string | null): string {
  if (!iso) return '';
  const raw = iso.trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return '';
  return formatDateYmd(parsed);
}

/** React hook returning real local YYYY-MM-DD that automatically rolls over at midnight. */
export function useTodayYmd(): string {
  const [today, setToday] = useState<string>(() => getTodayYmd());
  useEffect(() => {
    const tick = () => {
      const next = getTodayYmd();
      setToday((prev) => (prev === next ? prev : next));
    };
    const id = window.setInterval(tick, 60_000);
    window.addEventListener('focus', tick);
    return () => {
      window.clearInterval(id);
      window.removeEventListener('focus', tick);
    };
  }, []);
  return today;
}
