"use client";

import React, { useEffect, useState } from "react";
import { ArrowUp } from "lucide-react";

/**
 * Global Scroll-to-Top button (Phase R1)
 * - Appears after scrolling >= 420px.
 * - Positioned above the floating notification bell so controls never overlap.
 * - Respects prefers-reduced-motion and safe-area insets.
 */
export const ScrollToTopButton: React.FC = () => {
  const [visible, setVisible] = useState(false);
  const activeContainerRef = React.useRef<HTMLElement | null>(null);

  useEffect(() => {
    const THRESHOLD = 420;
    const onScroll = (event?: Event) => {
      if (window.scrollY >= THRESHOLD) {
        activeContainerRef.current = null;
        setVisible(true);
        return;
      }
      const target = event?.target;
      if (
        target instanceof HTMLElement &&
        target !== document.documentElement &&
        target !== document.body &&
        target.scrollHeight > target.clientHeight + 20
      ) {
        if (target.scrollTop >= THRESHOLD) {
          activeContainerRef.current = target;
          setVisible(true);
          return;
        }
        if (activeContainerRef.current === target && target.scrollTop < THRESHOLD) {
          activeContainerRef.current = null;
          setVisible(false);
          return;
        }
      }
      const mainEl = document.querySelector("main");
      if (mainEl instanceof HTMLElement && mainEl.scrollTop >= THRESHOLD) {
        activeContainerRef.current = mainEl;
        setVisible(true);
        return;
      }
      activeContainerRef.current = null;
      setVisible(false);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    document.addEventListener("scroll", onScroll, { passive: true, capture: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      document.removeEventListener("scroll", onScroll, { capture: true });
    };
  }, []);

  if (!visible) return null;

  const handleScrollTop = () => {
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const behavior: ScrollBehavior = prefersReduced ? "auto" : "smooth";
    if (activeContainerRef.current) {
      activeContainerRef.current.scrollTo({ top: 0, behavior });
    } else {
      window.scrollTo({ top: 0, behavior });
    }
  };

  return (
    <button
      type="button"
      onClick={handleScrollTop}
      aria-label="Scroll to top"
      title="Scroll to top"
      style={{ bottom: "calc(5.25rem + env(safe-area-inset-bottom, 0px))" }}
      className="fixed right-4 sm:right-6 z-40 min-w-[44px] min-h-[44px] w-11 h-11 rounded-full bg-white hover:bg-slate-50 text-slate-800 border border-slate-300 shadow-lg flex items-center justify-center transition focus:outline-none focus:ring-2 focus:ring-brand-500"
    >
      <ArrowUp className="w-4 h-4" />
    </button>
  );
};

