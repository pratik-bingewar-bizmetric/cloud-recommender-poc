"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import {
  AutomaticTestLifecycleState,
  BrowserPermissionStatus,
  NotificationDispatchResult,
  NotificationHistoryItem,
  NotificationResultType,
  SimulatorEventType,
  SpendingAlertDetail,
  ThresholdStatus,
} from "@/types/notifications";
import { BrowserNotificationService } from "./browserNotificationService";

const STORAGE_KEY_THRESHOLD = "finops_notification_simulator_threshold";
const DEFAULT_THRESHOLD = 50;
const DEFAULT_SPENDING_THRESHOLD = 50;
const DEFAULT_INITIAL_SPENDING = 40;
const AUTOMATIC_COUNTDOWN_SECONDS = 10;

export function calculateBreachedSpending(spendingThreshold: number): {
  initialSpending: number;
  breachedSpending: number;
  amountAbove: number;
  percentageAbove: number;
} {
  const safeThresh = Math.max(0, Math.round(spendingThreshold));
  if (safeThresh === 50) {
    return {
      initialSpending: 40,
      breachedSpending: 75,
      amountAbove: 25,
      percentageAbove: 50,
    };
  }
  const initialSpending = Math.max(0, Math.round(safeThresh * 0.8));
  const breachedSpending = safeThresh > 0 ? Math.round(safeThresh * 1.5) : 25;
  const amountAbove = Math.max(1, breachedSpending - safeThresh);
  const percentageAbove =
    safeThresh > 0 ? Math.round((amountAbove / safeThresh) * 100) : 100;
  return {
    initialSpending,
    breachedSpending,
    amountAbove,
    percentageAbove,
  };
}

export interface UseThresholdSimulationProps {
  permission: BrowserPermissionStatus;
  requestPermission?: () => Promise<BrowserPermissionStatus>;
  onNotificationClick?: () => void;
}

export interface UseThresholdSimulationReturn {
  threshold: number;
  simulatedValue: number;
  thresholdStatus: ThresholdStatus;
  isArmed: boolean;
  notificationCount: number;
  lastAttemptTime: string | null;
  lastAttemptResult: NotificationResultType | null;
  history: NotificationHistoryItem[];
  inAppAlertMessage: string | null;
  // Automatic 10-second spending notification test
  spendingThreshold: number;
  simulatedSpending: number;
  autoTestLifecycle: AutomaticTestLifecycleState;
  countdownSeconds: number;
  activeAlertDetail: SpendingAlertDetail | null;
  setSpendingThreshold: (val: number) => void;
  setSimulatedSpending: (val: number) => void;
  startAutomaticNotificationTest: () => Promise<void>;
  cancelAutomaticTest: () => void;
  resetAutomaticTest: () => void;
  dismissAlertDetail: () => void;
  setThreshold: (val: number) => void;
  incrementThreshold: () => void;
  decrementThreshold: () => void;
  handleSliderChange: (val: number) => void;
  sendTestAlert: () => NotificationDispatchResult;
  resetSimulator: () => void;
  clearHistory: () => void;
  dismissInAppAlert: () => void;
}

export function useThresholdSimulation({
  permission,
  requestPermission,
  onNotificationClick,
}: UseThresholdSimulationProps): UseThresholdSimulationReturn {
  // 1. Threshold configuration with localStorage persistence
  const [threshold, setThresholdState] = useState<number>(DEFAULT_THRESHOLD);

  // 2. Simulation slider state
  const [simulatedValue, setSimulatedValue] = useState<number>(0);
  const isArmedRef = useRef<boolean>(true);
  const [isArmed, setIsArmedState] = useState<boolean>(true);

  // 3. Telemetry and history
  const [notificationCount, setNotificationCount] = useState<number>(0);
  const [lastAttemptTime, setLastAttemptTime] = useState<string | null>(null);
  const [lastAttemptResult, setLastAttemptResult] =
    useState<NotificationResultType | null>(null);
  const [history, setHistory] = useState<NotificationHistoryItem[]>([]);
  const [inAppAlertMessage, setInAppAlertMessage] = useState<string | null>(null);

  // 4. Automatic 10-second spending notification test state
  const [spendingThreshold, setSpendingThresholdState] = useState<number>(
    DEFAULT_SPENDING_THRESHOLD
  );
  const [simulatedSpending, setSimulatedSpendingState] = useState<number>(
    DEFAULT_INITIAL_SPENDING
  );
  const [autoTestLifecycle, setAutoTestLifecycle] =
    useState<AutomaticTestLifecycleState>("READY");
  const [countdownSeconds, setCountdownSeconds] = useState<number>(0);
  const [activeAlertDetail, setActiveAlertDetail] =
    useState<SpendingAlertDetail | null>(null);

  const timerIdRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const targetTimestampRef = useRef<number | null>(null);
  const hasTriggeredRef = useRef<boolean>(false);
  const initialSpendingAtStartRef = useRef<number>(DEFAULT_INITIAL_SPENDING);
  const spendingThresholdAtStartRef = useRef<number>(DEFAULT_SPENDING_THRESHOLD);

  // Hydrate threshold from localStorage on client mount
  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY_THRESHOLD);
      if (saved !== null) {
        const parsed = parseInt(saved, 10);
        if (!isNaN(parsed) && parsed >= 0 && parsed <= 100) {
          setThresholdState(parsed);
          // Initial arming state based on current value (0) and loaded threshold
          isArmedRef.current = 0 <= parsed;
          setIsArmedState(isArmedRef.current);
        }
      }
    } catch {
      // localStorage may be disabled in private browsing
    }
  }, []);

  // Set threshold with bounds validation and persistence
  const setThreshold = useCallback((val: number) => {
    const clamped = Math.max(0, Math.min(100, Math.round(val)));
    setThresholdState(clamped);

    try {
      localStorage.setItem(STORAGE_KEY_THRESHOLD, clamped.toString());
    } catch {}

    // Recalculate armed state without triggering an immediate notification
    // If current value is <= new threshold, arm it. If current value > new threshold, it is already exceeded (disarm).
    setSimulatedValue((currVal) => {
      if (currVal <= clamped) {
        isArmedRef.current = true;
        setIsArmedState(true);
      } else {
        isArmedRef.current = false;
        setIsArmedState(false);
      }
      return currVal;
    });
  }, []);

  const incrementThreshold = useCallback(() => {
    setThreshold(threshold + 1);
  }, [threshold, setThreshold]);

  const decrementThreshold = useCallback(() => {
    setThreshold(threshold - 1);
  }, [threshold, setThreshold]);

  // Helper to add history item
  const addHistoryItem = useCallback(
    (
      eventType: SimulatorEventType,
      thresh: number,
      simVal: number,
      perm: BrowserPermissionStatus,
      result: NotificationResultType,
      message: string
    ) => {
      const now = new Date();
      const timeFormatted = now.toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });

      const newItem: NotificationHistoryItem = {
        id: `evt-${Date.now()}-${Math.random().toString(36).substring(2, 7)}`,
        timestamp: now.toISOString(),
        timeFormatted,
        eventType,
        threshold: thresh,
        simulatedValue: simVal,
        permissionStatus: perm,
        result,
        message,
      };

      setHistory((prev) => [newItem, ...prev.slice(0, 49)]); // keep last 50
      setLastAttemptTime(timeFormatted);
      setLastAttemptResult(result);
    },
    []
  );

  // Slider change handler with edge-triggered crossing detection
  const handleSliderChange = useCallback(
    (newVal: number) => {
      const clampedVal = Math.max(0, Math.min(100, Math.round(newVal)));
      const currThreshold = threshold;

      // Check crossing logic:
      // Condition: value crosses above threshold AND is currently armed
      if (clampedVal > currThreshold && isArmedRef.current) {
        // Disarm to prevent continuous duplicate notifications during dragging
        isArmedRef.current = false;
        setIsArmedState(false);

        // Attempt notification
        const dispatch = BrowserNotificationService.sendThresholdAlert(
          clampedVal,
          currThreshold,
          onNotificationClick
        );

        setNotificationCount((prev) => prev + 1);

        if (dispatch.nativeDelivered) {
          addHistoryItem(
            "THRESHOLD_EXCEEDED",
            currThreshold,
            clampedVal,
            permission,
            "NATIVE_SUCCESS",
            dispatch.message
          );
          setInAppAlertMessage(null);
        } else {
          // Native notification not delivered (permission default or denied or unsupported)
          let eventType: SimulatorEventType = "THRESHOLD_EXCEEDED";
          if (dispatch.resultType === "PERMISSION_DENIED") {
            eventType = "NOTIFICATION_BLOCKED";
          } else if (dispatch.resultType === "ERROR") {
            eventType = "NOTIFICATION_REQUEST_FAILED";
          }

          addHistoryItem(
            eventType,
            currThreshold,
            clampedVal,
            permission,
            dispatch.resultType,
            dispatch.message
          );

          // Prompt in-app message
          if (permission === "default") {
            setInAppAlertMessage(
              `Threshold exceeded (${clampedVal}% > ${currThreshold}%). Enable desktop notifications to receive native Windows alerts!`
            );
          } else if (permission === "denied") {
            setInAppAlertMessage(
              `Threshold exceeded (${clampedVal}% > ${currThreshold}%). Desktop notifications are blocked by your browser settings.`
            );
          } else if (permission === "unsupported") {
            setInAppAlertMessage(
              `Threshold exceeded (${clampedVal}% > ${currThreshold}%). Browser Notification API is unavailable in this environment.`
            );
          }
        }
      } else if (clampedVal <= currThreshold && !isArmedRef.current) {
        // Rearm when slider returns to or below threshold
        isArmedRef.current = true;
        setIsArmedState(true);
      }

      setSimulatedValue(clampedVal);
    },
    [threshold, permission, onNotificationClick, addHistoryItem]
  );

  // Explicit test alert
  const sendTestAlert = useCallback((): NotificationDispatchResult => {
    const res = BrowserNotificationService.sendTestAlert(onNotificationClick);
    addHistoryItem(
      "TEST_NOTIFICATION",
      threshold,
      simulatedValue,
      permission,
      res.resultType,
      res.message
    );
    if (!res.nativeDelivered && permission === "default") {
      setInAppAlertMessage(
        "Please click 'Enable Desktop Notifications' first to allow Windows desktop alerts."
      );
    }
    return res;
  }, [threshold, simulatedValue, permission, onNotificationClick, addHistoryItem]);

  // Reset simulator
  const resetSimulator = useCallback(() => {
    setThresholdState(DEFAULT_THRESHOLD);
    try {
      localStorage.setItem(STORAGE_KEY_THRESHOLD, DEFAULT_THRESHOLD.toString());
    } catch {}

    setSimulatedValue(0);
    isArmedRef.current = true;
    setIsArmedState(true);
    setNotificationCount(0);
    setLastAttemptTime(null);
    setLastAttemptResult(null);
    setInAppAlertMessage(null);
  }, []);

  // Clear history
  const clearHistory = useCallback(() => {
    setHistory([]);
  }, []);

  const dismissInAppAlert = useCallback(() => {
    setInAppAlertMessage(null);
  }, []);

  const clearAutoTimer = useCallback(() => {
    if (timerIdRef.current !== null) {
      clearInterval(timerIdRef.current);
      timerIdRef.current = null;
    }
    targetTimestampRef.current = null;
  }, []);

  const setSpendingThreshold = useCallback((val: number) => {
    const clamped = Math.max(0, Math.round(val));
    setSpendingThresholdState(clamped);
    const calc = calculateBreachedSpending(clamped);
    setSimulatedSpendingState(calc.initialSpending);
  }, []);

  const setSimulatedSpending = useCallback((val: number) => {
    const clamped = Math.max(0, Math.round(val));
    setSimulatedSpendingState(clamped);
  }, []);

  const handleNotificationActivated = useCallback(
    (clickedAtIso: string, detailOverride?: SpendingAlertDetail) => {
      try {
        if (typeof window !== "undefined") {
          window.focus();
        }
      } catch {
        // Browser or OS may restrict foreground activation
      }

      setAutoTestLifecycle("NOTIFICATION_CLICKED");
      setActiveAlertDetail((prev) => {
        const base = detailOverride || prev;
        if (!base) return null;
        return {
          ...base,
          clickTimestamp: clickedAtIso,
          focusAttempted: true,
        };
      });

      setAutoTestLifecycle("APPLICATION_FOCUS_REQUESTED");
      addHistoryItem(
        "NOTIFICATION_CLICKED",
        spendingThresholdAtStartRef.current,
        calculateBreachedSpending(spendingThresholdAtStartRef.current).breachedSpending,
        BrowserNotificationService.getPermission(),
        "NATIVE_SUCCESS",
        "User clicked Windows notification; requested application focus and opened spending alert details."
      );

      if (onNotificationClick) {
        onNotificationClick();
      }
    },
    [addHistoryItem, onNotificationClick]
  );

  // Listen for Service Worker notificationclick postMessage events
  useEffect(() => {
    if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) {
      return;
    }
    const handler = (event: MessageEvent) => {
      const payload = event.data;
      if (payload && payload.type === "FINOPS_NOTIFICATION_CLICKED") {
        const clickedAt =
          typeof payload.clickedAt === "string"
            ? payload.clickedAt
            : new Date().toISOString();
        const alertData = payload.alertData as SpendingAlertDetail | undefined;
        handleNotificationActivated(clickedAt, alertData);
      }
    };
    navigator.serviceWorker.addEventListener("message", handler);
    return () => {
      navigator.serviceWorker.removeEventListener("message", handler);
    };
  }, [handleNotificationActivated]);

  const executeAutomaticBreach = useCallback(async () => {
    if (hasTriggeredRef.current) return;
    hasTriggeredRef.current = true;
    clearAutoTimer();
    setCountdownSeconds(0);

    const activeThresh = spendingThresholdAtStartRef.current;
    const calc = calculateBreachedSpending(activeThresh);
    const breachedSpend = calc.breachedSpending;

    setSimulatedSpendingState(breachedSpend);
    setAutoTestLifecycle("THRESHOLD_BREACHED");

    const nowIso = new Date().toISOString();
    const detail: SpendingAlertDetail = {
      alertId: `alert-${Date.now()}`,
      title: "Spending Threshold Exceeded",
      notificationType: "Automatic Test",
      status: "Threshold Breached",
      configuredThreshold: activeThresh,
      initialSimulatedSpending: initialSpendingAtStartRef.current,
      currentSimulatedSpending: breachedSpend,
      amountAboveThreshold: calc.amountAbove,
      percentageAboveThreshold: calc.percentageAbove,
      triggerTimestamp: nowIso,
      clickTimestamp: null,
      isSimulation: true,
      focusAttempted: false,
      deliveryChannel: "service_worker",
    };

    const dispatch = await BrowserNotificationService.sendSpendingThresholdAlert({
      currentSpending: breachedSpend,
      threshold: activeThresh,
      isAutomaticTest: true,
      alertDetail: detail,
      onNotificationClick: (clickedAt) => {
        handleNotificationActivated(clickedAt, detail);
      },
    });

    if (dispatch.channel) {
      detail.deliveryChannel = dispatch.channel;
    }
    setActiveAlertDetail(detail);
    setNotificationCount((prev) => prev + 1);

    const effectivePerm = BrowserNotificationService.getPermission();
    if (dispatch.nativeDelivered) {
      setAutoTestLifecycle("NOTIFICATION_REQUESTED");
      addHistoryItem(
        "THRESHOLD_EXCEEDED",
        activeThresh,
        breachedSpend,
        effectivePerm,
        "NATIVE_SUCCESS",
        `[Automatic 10s Test] ${dispatch.message} ($${breachedSpend} > $${activeThresh})`
      );
    } else {
      setAutoTestLifecycle(
        dispatch.resultType === "PERMISSION_DENIED"
          ? "PERMISSION_DENIED"
          : "NOTIFICATION_FAILED"
      );
      addHistoryItem(
        dispatch.resultType === "PERMISSION_DENIED"
          ? "NOTIFICATION_BLOCKED"
          : "NOTIFICATION_REQUEST_FAILED",
        activeThresh,
        breachedSpend,
        effectivePerm,
        dispatch.resultType,
        dispatch.message
      );
    }
  }, [clearAutoTimer, handleNotificationActivated, addHistoryItem]);

  const startAutomaticNotificationTest = useCallback(async () => {
    // Prevent duplicate timers if already running
    if (timerIdRef.current !== null) {
      return;
    }

    if (!BrowserNotificationService.isSupported()) {
      setAutoTestLifecycle("NOTIFICATION_FAILED");
      setInAppAlertMessage(
        "Browser Notification API is not supported in this browser."
      );
      return;
    }

    let currentPerm = BrowserNotificationService.getPermission();
    if (currentPerm === "default" && requestPermission) {
      currentPerm = await requestPermission();
    } else if (currentPerm === "default") {
      currentPerm = await BrowserNotificationService.requestPermission();
    }

    if (currentPerm !== "granted") {
      setAutoTestLifecycle("PERMISSION_DENIED");
      addHistoryItem(
        "PERMISSION_DENIED",
        spendingThreshold,
        simulatedSpending,
        currentPerm,
        "PERMISSION_DENIED",
        "Automatic 10-second test requires browser notification permission."
      );
      return;
    }

    // Pre-register Service Worker before user switches to Excel
    await BrowserNotificationService.registerNotificationServiceWorker();

    hasTriggeredRef.current = false;
    spendingThresholdAtStartRef.current = spendingThreshold;
    initialSpendingAtStartRef.current = simulatedSpending;

    const targetMs = Date.now() + AUTOMATIC_COUNTDOWN_SECONDS * 1000;
    targetTimestampRef.current = targetMs;
    setCountdownSeconds(AUTOMATIC_COUNTDOWN_SECONDS);
    setAutoTestLifecycle("COUNTDOWN_RUNNING");
    setActiveAlertDetail(null);

    addHistoryItem(
      "AUTOMATIC_TEST_STARTED",
      spendingThreshold,
      simulatedSpending,
      currentPerm,
      "NATIVE_SUCCESS",
      `Started 10-second automatic notification test (Threshold: $${spendingThreshold}, Initial: $${simulatedSpending}).`
    );

    const checkTick = () => {
      if (targetTimestampRef.current === null || hasTriggeredRef.current) return;
      const remainingMs = targetTimestampRef.current - Date.now();
      if (remainingMs <= 0) {
        void executeAutomaticBreach();
      } else {
        setCountdownSeconds(Math.ceil(remainingMs / 1000));
      }
    };

    timerIdRef.current = setInterval(checkTick, 250);
  }, [
    requestPermission,
    spendingThreshold,
    simulatedSpending,
    addHistoryItem,
    executeAutomaticBreach,
  ]);

  // Handle background tab visibility changes so countdown never drifts
  useEffect(() => {
    if (typeof document === "undefined") return;
    const onVisibility = () => {
      if (
        targetTimestampRef.current !== null &&
        !hasTriggeredRef.current &&
        Date.now() >= targetTimestampRef.current
      ) {
        void executeAutomaticBreach();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [executeAutomaticBreach]);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      clearAutoTimer();
    };
  }, [clearAutoTimer]);

  const cancelAutomaticTest = useCallback(() => {
    clearAutoTimer();
    hasTriggeredRef.current = false;
    setCountdownSeconds(0);
    setAutoTestLifecycle("TEST_CANCELLED");
    addHistoryItem(
      "AUTOMATIC_TEST_CANCELLED",
      spendingThreshold,
      simulatedSpending,
      BrowserNotificationService.getPermission(),
      "IN_APP_FALLBACK",
      "10-second automatic notification test was cancelled by user."
    );
  }, [clearAutoTimer, addHistoryItem, spendingThreshold, simulatedSpending]);

  const resetAutomaticTest = useCallback(() => {
    clearAutoTimer();
    hasTriggeredRef.current = false;
    setSpendingThresholdState(DEFAULT_SPENDING_THRESHOLD);
    setSimulatedSpendingState(DEFAULT_INITIAL_SPENDING);
    setCountdownSeconds(0);
    setAutoTestLifecycle("READY");
    setActiveAlertDetail(null);
  }, [clearAutoTimer]);

  const dismissAlertDetail = useCallback(() => {
    setActiveAlertDetail(null);
  }, []);

  // Current threshold status
  let thresholdStatus: ThresholdStatus = "NORMAL";
  if (simulatedValue > threshold) {
    thresholdStatus = "EXCEEDED";
  } else if (simulatedValue === threshold) {
    thresholdStatus = "AT_THRESHOLD";
  }

  return {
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
  };
}
