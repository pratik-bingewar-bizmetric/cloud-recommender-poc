"use client";

import React, { useState, useCallback } from "react";
import { useNotificationPermission } from "@/lib/notifications/useNotificationPermission";
import { useThresholdSimulation } from "@/lib/notifications/useThresholdSimulation";
import { FloatingNotificationButton } from "./FloatingNotificationButton";
import { NotificationSimulatorPanel } from "./NotificationSimulatorPanel";
import { SpendingAlertDetailModal } from "./SpendingAlertDetailModal";

export const NotificationSimulator: React.FC = () => {
  const [isOpen, setIsOpen] = useState<boolean>(false);
  const [isMinimized, setIsMinimized] = useState<boolean>(false);

  // Callback when user clicks a native desktop notification banner
  const handleNotificationClick = useCallback(() => {
    setIsOpen(true);
    setIsMinimized(false);
    if (typeof window !== "undefined") {
      try {
        window.focus();
      } catch {
        // OS/browser may restrict foreground activation
      }
    }
  }, []);

  // Permission hook
  const {
    permission,
    isSupported,
    isSecure,
    requestPermission,
    refreshPermission,
  } = useNotificationPermission();

  // Threshold simulation hook
  const {
    threshold,
    simulatedValue,
    thresholdStatus,
    isArmed,
    notificationCount,
    lastAttemptTime,
    lastAttemptResult,
    history,
    inAppAlertMessage,
    spendingThreshold,
    simulatedSpending,
    autoTestLifecycle,
    countdownSeconds,
    activeAlertDetail,
    setSpendingThreshold,
    setSimulatedSpending,
    startAutomaticNotificationTest,
    cancelAutomaticTest,
    resetAutomaticTest,
    dismissAlertDetail,
    setThreshold,
    incrementThreshold,
    decrementThreshold,
    handleSliderChange,
    sendTestAlert,
    resetSimulator,
    clearHistory,
    dismissInAppAlert,
  } = useThresholdSimulation({
    permission,
    requestPermission: () => requestPermission(handleNotificationClick),
    onNotificationClick: handleNotificationClick,
  });

  const handleViewCostAndWaste = useCallback(() => {
    dismissAlertDetail();
    setIsMinimized(true);
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.searchParams.set("view", "monitoring");
      url.searchParams.set("tab", "cost_waste");
      window.history.pushState({ view: "monitoring", tab: "cost_waste" }, "", url.toString());
      window.dispatchEvent(new PopStateEvent("popstate"));
    }
  }, [dismissAlertDetail]);

  const handleRunTestAgain = useCallback(() => {
    dismissAlertDetail();
    resetAutomaticTest();
    setIsOpen(true);
    setIsMinimized(false);
  }, [dismissAlertDetail, resetAutomaticTest]);

  const handleToggleOpen = () => {
    setIsOpen((prev) => !prev);
    setIsMinimized(false);
  };

  const handleMinimize = () => {
    setIsMinimized((prev) => !prev);
  };

  const handleClose = () => {
    setIsOpen(false);
    setIsMinimized(false);
  };

  return (
    <>
      {/* Floating Circular Chatbot-style Button */}
      <FloatingNotificationButton
        isOpen={isOpen && !isMinimized}
        permission={permission}
        thresholdStatus={thresholdStatus}
        notificationCount={notificationCount}
        onClick={handleToggleOpen}
      />

      {/* Floating Simulation Panel */}
      <NotificationSimulatorPanel
        isOpen={isOpen}
        isMinimized={isMinimized}
        threshold={threshold}
        simulatedValue={simulatedValue}
        thresholdStatus={thresholdStatus}
        isArmed={isArmed}
        permission={permission}
        isSupported={isSupported}
        isSecure={isSecure}
        notificationCount={notificationCount}
        lastAttemptTime={lastAttemptTime}
        lastAttemptResult={lastAttemptResult}
        history={history}
        inAppAlertMessage={inAppAlertMessage}
        spendingThreshold={spendingThreshold}
        simulatedSpending={simulatedSpending}
        autoTestLifecycle={autoTestLifecycle}
        countdownSeconds={countdownSeconds}
        onSpendingThresholdChange={setSpendingThreshold}
        onSimulatedSpendingChange={setSimulatedSpending}
        onStartAutomaticTest={startAutomaticNotificationTest}
        onCancelAutomaticTest={cancelAutomaticTest}
        onResetAutomaticTest={resetAutomaticTest}
        onClose={handleClose}
        onMinimize={handleMinimize}
        onThresholdChange={setThreshold}
        onIncrementThreshold={incrementThreshold}
        onDecrementThreshold={decrementThreshold}
        onSliderChange={handleSliderChange}
        onRequestPermission={() => requestPermission(handleNotificationClick)}
        onRefreshPermission={refreshPermission}
        onSendTestNotification={sendTestAlert}
        onResetSimulator={resetSimulator}
        onClearHistory={clearHistory}
        onDismissInAppAlert={dismissInAppAlert}
      />

      {/* In-App Spending Alert Detail Modal (Opened on Windows Notification Click) */}
      <SpendingAlertDetailModal
        alert={activeAlertDetail}
        onDismiss={dismissAlertDetail}
        onViewCostAndWaste={handleViewCostAndWaste}
        onRunTestAgain={handleRunTestAgain}
      />
    </>
  );
};

