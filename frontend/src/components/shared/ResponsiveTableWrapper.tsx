"use client";

import React from "react";

interface ResponsiveTableWrapperProps {
  children: React.ReactNode;
  ariaLabel?: string;
  className?: string;
}

/**
 * Contained horizontal scroll container for genuine comparison tables on narrow screens.
 */
export const ResponsiveTableWrapper: React.FC<ResponsiveTableWrapperProps> = ({
  children,
  ariaLabel = "Scrollable data table",
  className = "",
}) => {
  return (
    <div
      role="region"
      aria-label={ariaLabel}
      tabIndex={0}
      className={`w-full overflow-x-auto overscroll-x-contain rounded-lg border border-slate-200 ${className}`}
    >
      {children}
    </div>
  );
};

