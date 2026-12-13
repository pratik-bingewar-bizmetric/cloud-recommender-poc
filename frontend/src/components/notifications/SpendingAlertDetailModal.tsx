"use client";

import React from "react";
import {
  AlertTriangle,
  ArrowRight,
  Clock,
  DollarSign,
  RotateCcw,
  ShieldAlert,
  X,
} from "lucide-react";
import { SpendingAlertDetail } from "@/types/notifications";

interface SpendingAlertDetailModalProps {
  alert: SpendingAlertDetail | null;
  onDismiss: () => void;
  onViewCostAndWaste: () => void;
  onRunTestAgain: () => void;
}

export const SpendingAlertDetailModal: React.FC<SpendingAlertDetailModalProps> = ({
  alert,
  onDismiss,
  onViewCostAndWaste,
  onRunTestAgain,
}) => {
  if (!alert) return null;

  return (
    <div
      className="fixed inset-0 z-[70] flex items-end sm:items-center justify-center bg-navy-950/60 backdrop-blur-xs p-0 sm:p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="spending-alert-modal-title"
    >
      <div className="w-full max-w-lg bg-white border-2 border-rose-300 rounded-t-2xl sm:rounded-2xl shadow-2xl overflow-y-auto max-h-[92dvh] pb-safe animate-in fade-in zoom-in-95 duration-200">
        {/* Warning Header */}
        <div className="bg-gradient-to-r from-rose-700 to-amber-600 text-white p-4 flex items-start justify-between gap-2">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-10 h-10 rounded-xl bg-white/15 border border-white/25 flex items-center justify-center shrink-0">
              <ShieldAlert className="w-5 h-5 text-white" />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h3 id="spending-alert-modal-title" className="text-base font-bold tracking-tight truncate">
                  {alert.title}
                </h3>
                <span className="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase bg-white/20 text-white shrink-0">
                  {alert.status}
                </span>
              </div>
              <p className="text-xs text-rose-100 mt-0.5 truncate">
                {alert.notificationType} &bull; Simulation Data (No production billing modified)
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onDismiss}
            className="min-w-[44px] min-h-[44px] flex items-center justify-center rounded-lg text-white/80 hover:text-white hover:bg-white/10 transition shrink-0"
            aria-label="Close spending alert modal"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="p-5 space-y-4 text-xs">
          {/* Simulation Indicator Banner */}
          <div className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
            <span className="text-[11px] font-medium">
              <strong>Simulation Indicator:</strong> Simulated cloud spending event triggered for desktop notification verification. Real cloud budgets and invoices are untouched.
            </span>
          </div>

          {/* Primary Financial Metrics */}
          <div className="grid grid-cols-2 gap-3">
            <div className="p-3 rounded-xl border border-slate-200 bg-slate-50">
              <span className="text-[10px] font-semibold uppercase text-slate-500 flex items-center gap-1">
                <DollarSign className="w-3 h-3 text-slate-400" />
                Configured Threshold
              </span>
              <p className="text-xl font-bold text-navy-950 font-mono mt-1">
                ${alert.configuredThreshold}
              </p>
            </div>

            <div className="p-3 rounded-xl border border-rose-200 bg-rose-50">
              <span className="text-[10px] font-semibold uppercase text-rose-700 flex items-center gap-1">
                <DollarSign className="w-3 h-3 text-rose-600" />
                Current Simulated Spending
              </span>
              <p className="text-xl font-bold text-rose-700 font-mono mt-1">
                ${alert.currentSimulatedSpending}
              </p>
            </div>

            <div className="p-3 rounded-xl border border-amber-200 bg-amber-50/60">
              <span className="text-[10px] font-semibold uppercase text-amber-800">
                Amount Above Threshold
              </span>
              <p className="text-lg font-bold text-amber-800 font-mono mt-1">
                +${alert.amountAboveThreshold}
              </p>
            </div>

            <div className="p-3 rounded-xl border border-amber-200 bg-amber-50/60">
              <span className="text-[10px] font-semibold uppercase text-amber-800">
                Percentage Above Threshold
              </span>
              <p className="text-lg font-bold text-amber-800 font-mono mt-1">
                +{alert.percentageAboveThreshold}%
              </p>
            </div>
          </div>

          {/* Timestamps & Metadata */}
          <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/80 space-y-1.5 text-[11px]">
            <div className="flex items-center justify-between">
              <span className="text-slate-500 flex items-center gap-1">
                <Clock className="w-3.5 h-3.5 text-slate-400" />
                Notification Triggered:
              </span>
              <span className="font-mono font-semibold text-navy-900">
                {new Date(alert.triggerTimestamp).toLocaleTimeString()}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-500 flex items-center gap-1">
                <Clock className="w-3.5 h-3.5 text-emerald-600" />
                Notification Clicked:
              </span>
              <span className="font-mono font-semibold text-emerald-700">
                {alert.clickTimestamp
                  ? new Date(alert.clickTimestamp).toLocaleTimeString()
                  : "Opened directly"}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-500">Delivery Channel:</span>
              <span className="font-mono text-slate-700">
                {alert.deliveryChannel === "service_worker"
                  ? "Service Worker (Windows Native)"
                  : "Page Notification API"}
              </span>
            </div>
          </div>

          {/* Actions */}
          <div className="flex flex-wrap items-center justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={onRunTestAgain}
              className="px-3 py-2 rounded-xl border border-slate-200 hover:bg-slate-50 text-slate-700 text-xs font-semibold flex items-center gap-1.5 transition"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Run Test Again</span>
            </button>
            <button
              type="button"
              onClick={onDismiss}
              className="px-3 py-2 rounded-xl border border-slate-200 hover:bg-slate-50 text-slate-700 text-xs font-semibold transition"
            >
              Dismiss
            </button>
            <button
              type="button"
              onClick={onViewCostAndWaste}
              className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold flex items-center gap-1.5 shadow-2xs transition"
            >
              <span>View Cost &amp; Waste</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

