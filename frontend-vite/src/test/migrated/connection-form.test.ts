import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describeConnectionError } from "../../lib/authErrors";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const err = (status: number, detail: Record<string, unknown>, message = "") => ({
  status,
  detail,
  message,
});
const view = fs.readFileSync(path.join(SRC, "components/ConnectCloudView.tsx"), "utf8");
const api = fs.readFileSync(path.join(SRC, "lib/api.ts"), "utf8");

describe("Connection Form & Error Handling", () => {
  it("application sign-in failures are kept apart from cloud account failures", () => {
    expect(describeConnectionError(err(401, { message: "Authentication is required." })).kind).toBe(
      "application_auth"
    );
    expect(describeConnectionError(err(403, { message: "requires FinOpsAdmin" })).kind).toBe(
      "application_permission"
    );
    const cloud = describeConnectionError(
      err(400, {
        error_code: "INVALID_AZURE_CREDENTIALS",
        message: "The client secret is incorrect.",
      })
    );
    expect(cloud.kind).toBe("cloud_auth");
    expect(cloud.message).toMatch(/client secret is incorrect/);
  });

  it("permission problems on the cloud account are shown separately and name the role", () => {
    const v = describeConnectionError(
      err(400, {
        error_code: "SUBSCRIPTION_NOT_ACCESSIBLE",
        message: "Cannot access the subscription.",
        required_permission: "Reader",
      })
    );
    expect(v.kind).toBe("cloud_permission");
    expect(v.message).toMatch(/Required role: Reader/);
    expect(
      describeConnectionError(err(400, { error_code: "WRITE_PERMISSIONS_DETECTED", message: "write" }))
        .kind
    ).toBe("cloud_permission");
  });

  it("validation, conflict and service errors", () => {
    const missing = describeConnectionError(
      err(422, {
        error_code: "MISSING_REQUIRED_FIELDS",
        message: "required",
        fields: ["azure_client_id"],
      })
    );
    expect(missing.kind).toBe("validation");
    expect(missing.fields).toEqual(["azure_client_id"]);
    expect(
      describeConnectionError(err(409, { error_code: "DUPLICATE_CONNECTION", message: "dup" })).kind
    ).toBe("conflict");
    const db = describeConnectionError(
      err(503, { error_code: "DATABASE_UNAVAILABLE", message: "Nothing was saved." })
    );
    expect(db.kind).toBe("service");
    expect(db.title).toMatch(/503/);
    expect(describeConnectionError(new Error("boom")).kind).toBe("service");
  });

  it("the Add Connection form sends the credentials the backend requires", () => {
    expect(view).toMatch(/azure_client_id: newClientId\.trim\(\)/);
    expect(view).toMatch(/azure_client_secret: newClientSecret/);
    expect(view).toMatch(/auth_method: newAuthMethod/);
    expect(view).toMatch(/type="password"/);
    expect(view).toMatch(/<option value="service_principal">/);
  });

  it("secrets are cleared after submission, non-secret fields are kept after a failure", () => {
    expect(view).toMatch(/setNewClientSecret\(""\);\s*\/\/ clear the secret immediately/);
    const catchBlock = view.slice(view.indexOf("// Keep every non-secret field"));
    expect(catchBlock.slice(0, 400)).toMatch(/setNewClientSecret\(""\)/);
    expect(catchBlock.slice(0, 400)).not.toMatch(
      /setNewConnName\(""\)|setNewTenantId\(""\)|setNewScopeId\(""\)/
    );
  });

  it("the secret is never persisted in browser storage by the form or the API client", () => {
    for (const source of [view, api]) {
      expect(source).not.toMatch(/(local|session)Storage/);
    }
  });

  it("auth errors are displayed instead of failing silently", () => {
    expect(view).toMatch(/data-testid="connection-form-error"/);
    expect(view).toMatch(/describeConnectionError\(err\)/);
    expect(view).not.toMatch(/if \(!newConnName\.trim\(\) \|\| !newScopeId\.trim\(\)\) return;/);
  });

  it("owned connections are deleted and edited on the server, not only in local state", () => {
    expect(view).toMatch(/await deleteConnection\(target\.id\)/);
    expect(view).toMatch(/await updateConnection\(editModalConnection\.id/);
    expect(api).toMatch(/method: "PATCH"/);
    expect(api).toMatch(/method: "DELETE"/);
  });
});
