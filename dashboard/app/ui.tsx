import { useEffect, useState } from "react";

// Small shared pieces: line icons (24px grid, drawn with the current text colour) and a loading placeholder.

const PATHS = {
  mic: "M9 5a3 3 0 0 1 6 0v6a3 3 0 1 1-6 0zM5 10v1a7 7 0 0 0 14 0v-1M12 18v4M9 22h6",
  send: "M12 20V4M5 11l7-7 7 7",
  today: "M4 6.5A1.5 1.5 0 0 1 5.5 5h13A1.5 1.5 0 0 1 20 6.5v12a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5zM4 10h16M8.5 3v4M15.5 3v4",
  finance: "M4 7.5A1.5 1.5 0 0 1 5.5 6h13A1.5 1.5 0 0 1 20 7.5v10a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5zM15 11h5v3h-5a1.5 1.5 0 0 1 0-3zM6 6l9-2.5V6",
  body: "M7 8v8M4.5 10v4M17 8v8M19.5 10v4M7 12h10",
  meals: "M7 3v18M4.5 3v5a2.5 2.5 0 0 0 5 0V3M17 21V3c-2 1.5-3 4-3 7s1 4 3 4",
  skin: "M5 19c0-8 5.5-13 14.5-14C18.5 14 13 19 5 19zM5 19l7.5-7.5",
  chevron: "M9.5 6l6 6-6 6",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5.5M12 7.5v.5",
  offline: "M3 3l18 18M8.5 8.5a4.5 4.5 0 0 0-1.9 8.5H17M10.5 5.6A5.5 5.5 0 0 1 17.4 10a3.6 3.6 0 0 1 2.2 6",
  check: "M5 12.5l4.5 4.5L19 7.5",
  plus: "M12 5v14M5 12h14",
};

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className="icon"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}

/** True once something has been loading for 3 seconds: by then the CFO is probably starting up. */
export function useSlow(loading: boolean) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!loading) return;
    const timer = setTimeout(() => setSlow(true), 3000);
    return () => {
      clearTimeout(timer);
      setSlow(false);
    };
  }, [loading]);
  return slow;
}

export const WAKING = "Waking Personal CFO…";

/** The loading placeholder for anything that waits for the CFO. */
export function Waking({ lines }: { lines?: number }) {
  const slow = useSlow(true);
  return (
    <>
      {slow && (
        <p className="muted small" role="status">
          {WAKING}
        </p>
      )}
      <Skeleton lines={lines} />
    </>
  );
}

export function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="card skeleton" aria-busy="true" aria-label="Loading">
      {Array.from({ length: lines }, (_, index) => (
        <span key={index} />
      ))}
    </div>
  );
}
