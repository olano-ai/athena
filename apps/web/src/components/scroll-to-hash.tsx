"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useEffect } from "react";

/**
 * Opens the section a link points at (/clients/view/?id=…#competitors). Pages fetch their data after
 * they open, so the section may not exist yet when the browser looks for it: wait for it (up to a
 * few seconds), then scroll to it, move focus there and mark it briefly so the eye finds it.
 */
export function ScrollToHash() {
  const pathname = usePathname();
  const search = useSearchParams();
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const go = () => {
      const id = decodeURIComponent(window.location.hash.slice(1));
      if (!id) return;
      const started = Date.now();
      const tryNow = () => {
        const el = document.getElementById(id);
        if (el) {
          el.scrollIntoView({ block: "start", behavior: "smooth" });
          el.focus({ preventScroll: true });
          el.classList.add("section-target");
          setTimeout(() => el.classList.remove("section-target"), 2000);
        } else if (Date.now() - started < 6000) {
          timer = setTimeout(tryNow, 150);
        }
      };
      tryNow();
    };
    go();
    window.addEventListener("hashchange", go);
    return () => {
      window.removeEventListener("hashchange", go);
      if (timer) clearTimeout(timer);
    };
  }, [pathname, search]);
  return null;
}
