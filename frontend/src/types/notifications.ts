/**
 * Shared Type Definitions for the FinOps Notification Simulator
 */

export type BrowserPermissionStatus = "granted" | "denied" | "default" | "unsupported";

export type NotificationResultType =
  | "NATIVE_SUCCESS"
  | "PERMISSION_DENIED"
  | "PERMISSION_NOT_REQUESTED"
  | "UNSUPPORTED"
  | "IN_APP_FALLBACK"
  | "ERROR";

export type SimulatorEventType =
  | "THRESHOLD_EXCEEDED"
  | "TEST_NOTIFICATION"
  | "PERMISSION_GRANTED"
  | "PERMISSION_DENIED"
  | "NOTIFICATION_BLOCKED"
  | "NOTIFICATION_REQUEST_FAILED"
  | "CONFIRMATION_NOTIFICATION"
  | "AUTOMATIC_TEST_STARTED"
  | "AUTOMATIC_TEST_CANCELLED"
  | "NOTIFICATION_CLICKED";

export type AutomaticTestLifecycleState =
  | "READY"
  | "COUNTDOWN_RUNNING"
  | "THRESHOLD_BREACHED"
  | "NOTIFICATION_REQUESTED"
  | "NOTIFICATION_CLICKED"
  | "APPLICATION_FOCUS_REQUESTED"
  | "TEST_CANCELLED"
  | "PERMISSION_DENIED"
  | "NOTIFICATION_FAILED";

export interface SpendingAlertDetail {
  alertId: string;
  title: string;
  notificationType: "Automatic Test" | "Manual Trigger";
  status: "Threshold Breached";
  configuredThreshold: number;
  initialSimulatedSpending: number;
  currentSimulatedSpending: number;
  amountAboveThreshold: number;
  percentageAboveThreshold: number;
  triggerTimestamp: string;
  clickTimestamp: string | null;
  isSimulation: true;
  focusAttempted: boolean;
  deliveryChannel: "service_worker" | "page_notification";
}

export type ThresholdStatus = "NORMAL" | "AT_THRESHOLD" | "EXCEEDED";

export interface NotificationHistoryItem {
  id: string;
  timestamp: string;
  timeFormatted: string;
  eventType: SimulatorEventType;
  threshold: number;
  simulatedValue: number;
  permissionStatus: BrowserPermissionStatus;
  result: NotificationResultType;
  message: string;
}

export interface NotificationDispatchResult {
  success: boolean;
  resultType: NotificationResultType;
  message: string;
  nativeDelivered: boolean;
}

export interface SimulatorState {
  threshold: number;
  simulatedValue: number;
  isArmed: boolean;
  notificationCount: number;
  lastAttemptTime: string | null;
  lastAttemptResult: NotificationResultType | null;
  history: NotificationHistoryItem[];
  inAppAlertMessage: string | null;
}

