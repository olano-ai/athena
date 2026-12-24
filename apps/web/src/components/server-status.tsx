"use client";

import { ApiError } from "@athena/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

/** True when an error means the server could not be reached (a deploy, a restart), not a refusal. */
export function isUnreachable(e: unknown): boolean {
  return (e instanceof ApiError && [502, 503, 504].includes(e.status)) || e instanceof TypeError;
}

/** A request that never got an answer (Safari's "Load failed"): the network or the phone, not a reply. */
export function isCutOff(e: unknown): boolean {
  return e instanceof TypeError;
}

const DownContext = createContext<{ down: boolean; markDown: () => void }>({ down: false, markDown: () => {} });

export function useServerDown() {
  return useContext(DownContext);
}

/** Checks /api/health every few seconds while the server is away, then refreshes the page's data. */
function useRecovery(active: boolean, onBack: () => void) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!active) return;
    const started = Date.now();
    const tick = setInterval(() => setSeconds(Math.round((Date.now() - started) / 1000)), 1000);
    const probe = setInterval(async () => {
      try {
        const r = await fetch("/api/health", { cache: "no-store" });
        if (r.ok) onBack();
      } catch {
        // still away
      }
    }, 3000);
    return () => {
      clearInterval(tick);
      clearInterval(probe);
      setSeconds(0);
    };
  }, [active, onBack]);
  return seconds;
}

function Message({ seconds }: { seconds: number }) {
  return (
    <>
      <LoaderCircle aria-hidden className="size-5 shrink-0 animate-spin text-accent" />
      <span>
        <span className="font-semibold text-fg">Athena is updating.</span>{" "}
        <span className="text-muted">
          {seconds < 90
            ? "This usually takes a minute. It reconnects by itself, and what you typed on this page stays."
            : "This is taking longer than usual. Athena keeps trying; if it lasts more than a few minutes, tell the team."}
        </span>
      </span>
    </>
  );
}

/** Wraps the app: shows a calm banner while the server is away and recovers without a reload. */
export function ServerStatusProvider({ children }: { children: React.ReactNode }) {
  const qc = useQueryClient();
  const [down, setDown] = useState(false);
  const markDown = useCallback(() => setDown(true), []);
  const onBack = useCallback(() => {
    setDown(false);
    void qc.invalidateQueries();
  }, [qc]);
  const seconds = useRecovery(down, onBack);

  // A cut-off request is usually the phone, not the server: iPhones pause a page in the background
  // and drop its requests ("Load failed"). Ask /api/health once; only if that fails too is the server
  // away. While the page is hidden, wait until it is shown again, then refresh quietly.
  const checking = useRef(false);
  const later = useRef(false);
  const suspect = useCallback(async () => {
    if (document.visibilityState === "hidden") {
      later.current = true;
      return;
    }
    if (checking.current) return;
    checking.current = true;
    try {
      const r = await fetch("/api/health", { cache: "no-store" });
      if (r.ok) void qc.invalidateQueries({ predicate: (q) => q.state.status === "error" });
      else setDown(true);
    } catch {
      setDown(true);
    } finally {
      checking.current = false;
    }
  }, [qc]);

  useEffect(() => {
    const seen = (error: unknown) => {
      if (isCutOff(error)) void suspect();
      else if (isUnreachable(error)) setDown(true);
    };
    const queries = qc.getQueryCache().subscribe((event) => {
      if (event.type === "updated" && event.action.type === "error") seen(event.action.error);
    });
    const mutations = qc.getMutationCache().subscribe((event) => {
      if (event.type === "updated" && event.action.type === "error") seen(event.action.error);
    });
    const shown = () => {
      if (document.visibilityState !== "visible") return;
      // Back from another app: anything that failed while away loads again, without a banner.
      void qc.invalidateQueries({ predicate: (q) => q.state.status === "error" });
      if (later.current) {
        later.current = false;
        void suspect();
      }
    };
    document.addEventListener("visibilitychange", shown);
    window.addEventListener("pageshow", shown);
    return () => {
      queries();
      mutations();
      document.removeEventListener("visibilitychange", shown);
      window.removeEventListener("pageshow", shown);
    };
  }, [qc, suspect]);

  return (
    <DownContext.Provider value={{ down, markDown }}>
      {down ? (
        <div role="status" aria-live="polite" className="fixed inset-x-0 top-0 z-50 flex justify-center px-4 pt-3">
          <div className="flex max-w-xl items-start gap-3 rounded-control border border-accent-line bg-raised px-4 py-3 text-sm shadow-lg">
            <Message seconds={seconds} />
          </div>
        </div>
      ) : null}
      {children}
    </DownContext.Provider>
  );
}

/** When nothing could load yet (the very first request failed): an empty page under the banner,
 * which waits for the server and then refreshes everything, this page included. */
export function ServerUpdatingPage() {
  const { markDown } = useServerDown();
  useEffect(() => markDown(), [markDown]);
  return <main className="min-h-dvh" aria-busy="true" />;
}
