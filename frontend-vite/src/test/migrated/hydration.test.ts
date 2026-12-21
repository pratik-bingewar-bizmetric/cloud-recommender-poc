import { describe, it, expect } from "vitest";
import {
  formatDeterministicTime,
  formatDeterministicDate,
  formatDeterministicDateTime,
  formatDeterministicIso,
} from "../../lib/dateTimeFormat";

describe("Hydration Safety & Deterministic Date/Time Formatting", () => {
  it("formatDeterministicTime produces exact 24-hour UTC", () => {
    const iso = "2026-11-08T12:41:00.000Z";
    const result = formatDeterministicTime(iso);
    expect(result, "Must output deterministic 12:41 UTC").toBe("12:41 UTC");
  });

  it("formatDeterministicTime with 12h option produces exact AM/PM format", () => {
    const amIso = "2026-11-08T09:15:00.000Z";
    const pmIso = "2026-11-08T14:30:00.000Z";

    expect(formatDeterministicTime(amIso, { hour12: true })).toBe("9:15 AM UTC");
    expect(formatDeterministicTime(pmIso, { hour12: true })).toBe("2:30 PM UTC");
  });

  it("formatDeterministicTime with seconds", () => {
    const iso = "2026-11-08T12:41:35.000Z";
    expect(formatDeterministicTime(iso, { showSeconds: true })).toBe("12:41:35 UTC");
    expect(formatDeterministicTime(iso, { showSeconds: true, hour12: true })).toBe(
      "12:41:35 PM UTC"
    );
  });

  it("formatDeterministicDate outputs consistent format", () => {
    const iso = "2026-11-08T12:41:00.000Z";
    expect(formatDeterministicDate(iso)).toBe("Nov 8, 2026");
    expect(formatDeterministicDate(iso, { fullMonth: true })).toBe("November 8, 2026");
    expect(formatDeterministicDate(iso, { includeWeekday: true })).toBe("Sun, Nov 8, 2026");
  });

  it("formatDeterministicDateTime combines date and time deterministically", () => {
    const iso = "2026-11-08T12:41:00.000Z";
    const dt = formatDeterministicDateTime(iso);
    expect(dt).toBe("Nov 8, 2026 12:41 UTC");
  });

  it("Graceful fallback on null, undefined, or invalid date inputs", () => {
    expect(formatDeterministicTime(null)).toBe("—");
    expect(formatDeterministicTime(undefined)).toBe("—");
    expect(formatDeterministicTime("invalid-date-string")).toBe("—");

    expect(formatDeterministicDate(null)).toBe("—");
    expect(formatDeterministicDate("not-a-date")).toBe("—");

    expect(formatDeterministicDateTime(null)).toBe("—");
    expect(formatDeterministicIso(null)).toBe("—");
  });
});
