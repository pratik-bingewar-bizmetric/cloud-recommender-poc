import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describeAuthFailure } from "../../lib/authErrors";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

describe("authErrors", () => {
  it("401 explains that the caller is not authenticated and how to fix local development", () => {
    const message = describeAuthFailure(401, "Authentication is required.");
    expect(message).toBeTruthy();
    expect(message!).toMatch(/Not authenticated \(HTTP 401\)/);
    expect(message!).toMatch(/DEV_AUTH_ENABLED=true/);
    expect(message!).toMatch(/FinOpsAdmin/);
  });

  it("401 does not repeat the hint when the backend already names DEV_AUTH_ENABLED", () => {
    const backend =
      "Authentication is required. Configure ENTRA_AUTH_ENABLED=true (or DEV_AUTH_ENABLED=true for local development only).";
    const message = describeAuthFailure(401, backend)!;
    expect(message.includes(backend)).toBe(true);
    expect(message.split("DEV_AUTH_ENABLED").length - 1).toBe(1);
  });

  it("403 says authenticated but not authorized and includes the backend reason", () => {
    const message = describeAuthFailure(
      403,
      "This operation requires the application role ['FinOpsAdmin']."
    )!;
    expect(message).toMatch(/Not authorized \(HTTP 403\)/);
    expect(message).toMatch(/FinOpsAdmin/);
    expect(message).toMatch(/signed in but lacks/);
  });

  it("other statuses are not rewritten", () => {
    for (const status of [200, 400, 404, 422, 500, 502]) {
      expect(describeAuthFailure(status, "x")).toBeNull();
    }
  });

  it("the API client uses the helper for failed responses", () => {
    const source = fs.readFileSync(path.join(SRC, "lib/api.ts"), "utf8");
    expect(source).toMatch(/describeAuthFailure\(res\.status, detail\.message\)/);
    // no Authorization header is invented for local development: authentication stays server-side
    expect(source).not.toMatch(/Authorization/);
  });
});
