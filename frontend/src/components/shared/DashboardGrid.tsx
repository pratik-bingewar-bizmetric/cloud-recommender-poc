"use client";

import React from "react";

const COLS = {
  2: "grid-cols-1 sm:grid-cols-2",
  3: "grid-cols-1 sm:grid-cols-2 xl:grid-cols-3",
  4: "grid-cols-1 sm:grid-cols-2 xl:grid-cols-4",
  6: "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-6",
} as const;

/** Responsive card grid with the application's standard 16px gap. */
export const DashboardGrid: React.FC<{
  cols?: keyof typeof COLS;
  className?: string;
  children: React.ReactNode;
  testId?: string;
}> = ({ cols = 4, className = "", children, testId }) => (
  <div className={`grid gap-4 ${COLS[cols]} ${className}`} data-testid={testId}>
    {children}
  </div>
);
