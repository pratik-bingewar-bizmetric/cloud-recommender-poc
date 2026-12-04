"use client";

import React from "react";
/* eslint-disable @next/next/no-img-element */
import { PROVIDER_BRANDS } from "@/lib/cloudIcons";

export type ProviderIconId = "aws" | "azure" | "gcp" | "databricks" | "neutral" | "multi";

const SIZE = { sm: "w-6 h-6", md: "w-10 h-10", lg: "w-12 h-12" } as const;

/**
 * Provider mark from the application's existing approved SVG registry. Databricks has no registry
 * entry, so it falls back to a neutral lettermark rather than an unapproved asset.
 */
export const CloudProviderIcon: React.FC<{ provider: ProviderIconId; size?: keyof typeof SIZE; className?: string }> = ({
  provider,
  size = "md",
  className = "",
}) => {
  if (provider === "databricks") {
    return (
      <span
        className={`${SIZE[size]} rounded-xl bg-orange-50 text-bm-orange font-bold flex items-center justify-center text-sm ${className}`}
        role="img"
        aria-label="Databricks"
      >
        DB
      </span>
    );
  }
  const brand = PROVIDER_BRANDS[provider === "multi" ? "multi" : provider];
  return (
    <span
      className={`${SIZE[size]} rounded-xl bg-white border border-slate-200 flex items-center justify-center p-1.5 shrink-0 ${className}`}
      data-testid={`provider-icon-${provider}`}
    >
      <img src={brand.dataUri} alt={brand.name} className="w-full h-full object-contain" />
    </span>
  );
};
