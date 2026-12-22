import { describe, it, expect } from "vitest";
import { BrowserNotificationService } from "../../lib/notifications/browserNotificationService";
import { calculateBreachedSpending } from "../../lib/notifications/useThresholdSimulation";

interface MockNotificationOptions extends NotificationOptions {
  renotify?: boolean;
}

interface MockNotificationCall {
  title: string;
  options?: MockNotificationOptions;
}

class MockNotification {
  public static calls: MockNotificationCall[] = [];
  public static instances: MockNotification[] = [];
  public static permission: NotificationPermission = "default";
  public static shouldThrow = false;
  public onclick: ((e: { preventDefault: () => void }) => void) | null = null;

  public title: string;
  public options?: MockNotificationOptions;

  constructor(title: string, options?: MockNotificationOptions) {
    if (MockNotification.shouldThrow) {
      throw new Error("Simulated browser security exception");
    }
    this.title = title;
    this.options = options;
    MockNotification.calls.push({ title, options });
    MockNotification.instances.push(this);
  }

  public static requestPermission(
    cb?: (p: NotificationPermission) => void
  ): Promise<NotificationPermission> {
    if (cb) cb(MockNotification.permission);
    return Promise.resolve(MockNotification.permission);
  }

  public close(): void {}
}

function setupMockBrowser(options: {
  supported?: boolean;
  secure?: boolean;
  permission?: NotificationPermission;
  shouldThrow?: boolean;
}) {
  MockNotification.calls = [];
  MockNotification.instances = [];
  MockNotification.permission = options.permission ?? "granted";
  MockNotification.shouldThrow = options.shouldThrow ?? false;

  const mockWindow: Record<string, unknown> = {
    isSecureContext: options.secure ?? true,
    location: { hostname: "localhost" },
    focus: () => {},
  };

  if (options.supported !== false) {
    mockWindow.Notification = MockNotification;
    Object.defineProperty(globalThis, "Notification", {
      value: MockNotification,
      configurable: true,
      writable: true,
    });
  } else {
    Reflect.deleteProperty(globalThis, "Notification");
  }

  Object.defineProperty(globalThis, "window", {
    value: mockWindow,
    configurable: true,
    writable: true,
  });
}

class ThresholdSimulationEngine {
  public threshold = 50;
  public simulatedValue = 0;
  public isArmed = true;
  public notificationCount = 0;
  public history: Array<{ value: number; threshold: number; event: string }> = [];

  constructor(defaultThreshold = 50) {
    this.threshold = this.clampThreshold(defaultThreshold);
    this.isArmed = 0 <= this.threshold;
  }

  public clampThreshold(val: number): number {
    return Math.max(0, Math.min(100, Math.round(val)));
  }

  public setThreshold(val: number): void {
    const clamped = this.clampThreshold(val);
    this.threshold = clamped;
    if (this.simulatedValue <= clamped) {
      this.isArmed = true;
    } else {
      this.isArmed = false;
    }
  }

  public onSliderChange(newVal: number): boolean {
    const clampedVal = Math.max(0, Math.min(100, Math.round(newVal)));
    let triggered = false;

    if (clampedVal > this.threshold && this.isArmed) {
      this.isArmed = false;
      this.notificationCount++;
      triggered = true;
      this.history.push({
        value: clampedVal,
        threshold: this.threshold,
        event: "THRESHOLD_EXCEEDED",
      });
    } else if (clampedVal <= this.threshold && !this.isArmed) {
      this.isArmed = true;
    }

    this.simulatedValue = clampedVal;
    return triggered;
  }

  public reset(): void {
    this.threshold = 50;
    this.simulatedValue = 0;
    this.isArmed = true;
    this.notificationCount = 0;
    this.history = [];
  }
}

describe("FinOps Notification Simulator", () => {
  it("Notification Service: Detects supported and secure context on localhost", () => {
    setupMockBrowser({ supported: true, secure: true, permission: "granted" });
    expect(BrowserNotificationService.isSupported()).toBe(true);
    expect(BrowserNotificationService.isSecure()).toBe(true);
    expect(BrowserNotificationService.getPermission()).toBe("granted");
  });

  it("Notification Service: Detects unsupported environment gracefully", () => {
    setupMockBrowser({ supported: false });
    expect(BrowserNotificationService.isSupported()).toBe(false);
    expect(BrowserNotificationService.getPermission()).toBe("unsupported");

    const alertResult = BrowserNotificationService.sendThresholdAlert(70, 50);
    expect(alertResult.success).toBe(false);
    expect(alertResult.resultType).toBe("UNSUPPORTED");
    expect(alertResult.nativeDelivered).toBe(false);
  });

  it("Notification Service: Handles permission default / not yet requested", () => {
    setupMockBrowser({ supported: true, permission: "default" });
    expect(BrowserNotificationService.getPermission()).toBe("default");

    const alertResult = BrowserNotificationService.sendThresholdAlert(60, 50);
    expect(alertResult.success).toBe(false);
    expect(alertResult.resultType).toBe("PERMISSION_NOT_REQUESTED");
    expect(alertResult.nativeDelivered).toBe(false);
  });

  it("Notification Service: Handles permission denied / blocked without throwing", () => {
    setupMockBrowser({ supported: true, permission: "denied" });
    expect(BrowserNotificationService.getPermission()).toBe("denied");

    const alertResult = BrowserNotificationService.sendThresholdAlert(80, 50);
    expect(alertResult.success).toBe(false);
    expect(alertResult.resultType).toBe("PERMISSION_DENIED");
    expect(alertResult.nativeDelivered).toBe(false);
    expect(MockNotification.calls.length).toBe(0);
  });

  it("Notification Service: Requests permission and resolves granted", async () => {
    setupMockBrowser({ supported: true, permission: "granted" });
    const perm = await BrowserNotificationService.requestPermission();
    expect(perm).toBe("granted");
  });

  it("Notification Service: Dispatches threshold alert with accurate title, body, and tags", () => {
    setupMockBrowser({ supported: true, permission: "granted" });

    let clicked = false;
    const result = BrowserNotificationService.sendThresholdAlert(72, 50, () => {
      clicked = true;
    });
    void clicked;

    expect(result.success).toBe(true);
    expect(result.resultType).toBe("NATIVE_SUCCESS");
    expect(result.nativeDelivered).toBe(true);
    expect(MockNotification.calls.length).toBe(1);

    const call = MockNotification.calls[0];
    expect(call.title).toBe("FinOps — Threshold Exceeded");
    expect(call.options?.body?.includes("Current utilization: 72%")).toBe(true);
    expect(call.options?.body?.includes("Configured threshold: 50%")).toBe(true);
    expect(call.options?.body?.includes("exceeded by 22 percentage points")).toBe(true);
    expect(call.options?.tag).toBe("finops-threshold-50");
    expect(call.options?.renotify).toBe(true);
  });

  it("Notification Service: Dispatches confirmation notification upon permission grant", () => {
    setupMockBrowser({ supported: true, permission: "granted" });

    const result = BrowserNotificationService.sendConfirmation();
    expect(result.success).toBe(true);
    expect(result.resultType).toBe("NATIVE_SUCCESS");
    expect(MockNotification.calls.length).toBe(1);
    expect(MockNotification.calls[0].title).toBe("FinOps Notifications Enabled");
    expect(
      MockNotification.calls[0].options?.body?.includes("You will now receive desktop alerts")
    ).toBe(true);
  });

  it("Notification Service: Dispatches explicit test alert independently of slider", () => {
    setupMockBrowser({ supported: true, permission: "granted" });

    const result = BrowserNotificationService.sendTestAlert();
    expect(result.success).toBe(true);
    expect(result.resultType).toBe("NATIVE_SUCCESS");
    expect(MockNotification.calls.length).toBe(1);
    expect(MockNotification.calls[0].title).toBe("FinOps — Test Notification");
  });

  it("Notification Service: Catches and reports Notification API runtime errors", () => {
    setupMockBrowser({ supported: true, permission: "granted", shouldThrow: true });

    const result = BrowserNotificationService.sendThresholdAlert(90, 50);
    expect(result.success).toBe(false);
    expect(result.resultType).toBe("ERROR");
    expect(result.nativeDelivered).toBe(false);
    expect(result.message.includes("Simulated browser security exception")).toBe(true);
  });

  it("Threshold Logic: Default threshold is 50% and clamps within 0–100%", () => {
    const engine = new ThresholdSimulationEngine();
    expect(engine.threshold).toBe(50);
    expect(engine.simulatedValue).toBe(0);
    expect(engine.isArmed).toBe(true);

    engine.setThreshold(-10);
    expect(engine.threshold).toBe(0);

    engine.setThreshold(150);
    expect(engine.threshold).toBe(100);

    engine.setThreshold(72.6);
    expect(engine.threshold).toBe(73);
  });

  it("Threshold Logic: Exact threshold equality does NOT trigger notification", () => {
    const engine = new ThresholdSimulationEngine(50);
    const triggeredAt50 = engine.onSliderChange(50);
    expect(triggeredAt50).toBe(false);
    expect(engine.notificationCount).toBe(0);
    expect(engine.isArmed).toBe(true);
  });

  it("Threshold Logic: Upward crossing triggers exactly one alert", () => {
    const engine = new ThresholdSimulationEngine(50);
    const triggeredAt51 = engine.onSliderChange(51);
    expect(triggeredAt51).toBe(true);
    expect(engine.notificationCount).toBe(1);
    expect(engine.isArmed).toBe(false);
  });

  it("Threshold Logic: Continuous dragging above threshold generates zero duplicates", () => {
    const engine = new ThresholdSimulationEngine(50);

    expect(engine.onSliderChange(51)).toBe(true);
    expect(engine.onSliderChange(75)).toBe(false);
    expect(engine.onSliderChange(90)).toBe(false);
    expect(engine.onSliderChange(100)).toBe(false);
    expect(engine.notificationCount).toBe(1);
  });

  it("Threshold Logic: Returning to or below threshold rearms the trigger", () => {
    const engine = new ThresholdSimulationEngine(50);

    engine.onSliderChange(55);
    expect(engine.notificationCount).toBe(1);
    expect(engine.isArmed).toBe(false);

    engine.onSliderChange(40);
    expect(engine.isArmed).toBe(true);

    const retriggered = engine.onSliderChange(60);
    expect(retriggered).toBe(true);
    expect(engine.notificationCount).toBe(2);
  });

  it("Threshold Logic: Strict verification of Section 8 specification scenario table", () => {
    const engine = new ThresholdSimulationEngine(50);

    expect(engine.onSliderChange(30)).toBe(false);
    expect(engine.notificationCount).toBe(0);

    expect(engine.onSliderChange(50)).toBe(false);
    expect(engine.notificationCount).toBe(0);

    expect(engine.onSliderChange(51)).toBe(true);
    expect(engine.notificationCount).toBe(1);

    expect(engine.onSliderChange(75)).toBe(false);
    expect(engine.notificationCount).toBe(1);

    expect(engine.onSliderChange(90)).toBe(false);
    expect(engine.notificationCount).toBe(1);

    expect(engine.onSliderChange(40)).toBe(false);
    expect(engine.isArmed).toBe(true);
    expect(engine.notificationCount).toBe(1);

    expect(engine.onSliderChange(60)).toBe(true);
    expect(engine.notificationCount).toBe(2);
  });

  it("Threshold Logic: Boundary values at 0% and 100%", () => {
    const engine100 = new ThresholdSimulationEngine(100);
    expect(engine100.onSliderChange(100)).toBe(false);
    expect(engine100.notificationCount).toBe(0);

    const engine0 = new ThresholdSimulationEngine(0);
    expect(engine0.isArmed).toBe(true);
    expect(engine0.onSliderChange(1)).toBe(true);
    expect(engine0.notificationCount).toBe(1);
  });

  it("Threshold Logic: Changing threshold configuration does not self-trigger", () => {
    const engine = new ThresholdSimulationEngine(50);
    engine.onSliderChange(45);

    engine.setThreshold(30);
    expect(engine.notificationCount).toBe(0);
    expect(engine.isArmed).toBe(false);

    expect(engine.onSliderChange(50)).toBe(false);

    engine.onSliderChange(20);
    expect(engine.isArmed).toBe(true);

    expect(engine.onSliderChange(35)).toBe(true);
    expect(engine.notificationCount).toBe(1);
  });

  it("Threshold Logic: Reset Simulator restores initial 50% threshold and 0% slider", () => {
    const engine = new ThresholdSimulationEngine(75);
    engine.onSliderChange(80);
    expect(engine.notificationCount).toBe(1);
    expect(engine.history.length).toBe(1);

    engine.reset();
    expect(engine.threshold).toBe(50);
    expect(engine.simulatedValue).toBe(0);
    expect(engine.isArmed).toBe(true);
    expect(engine.notificationCount).toBe(0);
    expect(engine.history.length).toBe(0);
  });

  it("Spending Simulation: Default $50 threshold calculates $40 initial and $75 breached ($25 / 50%)", () => {
    const res = calculateBreachedSpending(50);
    expect(res.initialSpending).toBe(40);
    expect(res.breachedSpending).toBe(75);
    expect(res.amountAbove).toBe(25);
    expect(res.percentageAbove).toBe(50);
  });

  it("Spending Simulation: Custom threshold dynamically calculates below and above values", () => {
    const res = calculateBreachedSpending(100);
    expect(res.initialSpending).toBe(80);
    expect(res.breachedSpending).toBe(150);
    expect(res.amountAbove).toBe(50);
    expect(res.percentageAbove).toBe(50);
  });

  it("Automatic Spending Alert: Dispatches native notification with required title, body, icon, and click focus", async () => {
    let focusCount = 0;
    let clickTimestamp: string | null = null;

    setupMockBrowser({ supported: true, secure: true, permission: "granted" });
    (globalThis.window as unknown as { focus: () => void }).focus = () => {
      focusCount++;
    };

    Object.defineProperty(globalThis, "navigator", {
      value: {},
      configurable: true,
      writable: true,
    });

    const dispatch = await BrowserNotificationService.sendSpendingThresholdAlert({
      currentSpending: 75,
      threshold: 50,
      isAutomaticTest: true,
      onNotificationClick: (ts) => {
        clickTimestamp = ts;
      },
    });

    expect(dispatch.success).toBe(true);
    expect(dispatch.nativeDelivered).toBe(true);
    expect(dispatch.channel).toBe("page_notification");
    expect(MockNotification.calls.length).toBe(1);

    const call = MockNotification.calls[0];
    expect(call.title).toBe("Spending Threshold Exceeded");
    expect(call.options?.body?.includes("Current spending: $75 | Threshold: $50")).toBe(true);
    expect(call.options?.body?.includes("Simulation Test")).toBe(true);
    expect(call.options?.icon).toBe("/bizmetric-logo.png");
    expect(call.options?.requireInteraction).toBe(true);
    expect(call.options?.silent).toBe(false);

    const lastNotificationInstance =
      MockNotification.instances[MockNotification.instances.length - 1] ?? null;
    expect(lastNotificationInstance).not.toBeNull();
    lastNotificationInstance!.onclick!({ preventDefault: () => {} });
    expect(focusCount).toBe(1);
    expect(clickTimestamp).not.toBeNull();
  });

  it("Automatic Spending Alert: Uses Service Worker showNotification when available", async () => {
    setupMockBrowser({ supported: true, secure: true, permission: "granted" });

    let swShowCalls = 0;
    let swTitle = "";
    const swCapture: { options: { data?: { targetUrl?: string } } | null } = { options: null };

    Object.defineProperty(globalThis, "navigator", {
      value: {
        serviceWorker: {
          register: async () => ({
            showNotification: async (
              title: string,
              options: { data?: { targetUrl?: string } }
            ) => {
              swShowCalls++;
              swTitle = title;
              swCapture.options = options;
            },
          }),
          ready: Promise.resolve({
            showNotification: async (
              title: string,
              options: { data?: { targetUrl?: string } }
            ) => {
              swShowCalls++;
              swTitle = title;
              swCapture.options = options;
            },
          }),
        },
      },
      configurable: true,
      writable: true,
    });

    const dispatch = await BrowserNotificationService.sendSpendingThresholdAlert({
      currentSpending: 75,
      threshold: 50,
      isAutomaticTest: true,
    });

    expect(dispatch.success).toBe(true);
    expect(dispatch.channel).toBe("service_worker");
    expect(swShowCalls).toBe(1);
    expect(swTitle).toBe("Spending Threshold Exceeded");
    expect(swCapture.options?.data?.targetUrl).toBe(
      "/?view=monitoring&tab=cost_waste&alert=spending-threshold"
    );
  });

  it("Automatic Spending Alert: Permission denied fails closed without dispatching", async () => {
    setupMockBrowser({ supported: true, secure: true, permission: "denied" });
    const dispatch = await BrowserNotificationService.sendSpendingThresholdAlert({
      currentSpending: 75,
      threshold: 50,
    });
    expect(dispatch.success).toBe(false);
    expect(dispatch.resultType).toBe("PERMISSION_DENIED");
    expect(MockNotification.calls.length).toBe(0);
  });
});
