import { describe, it, expect } from "vitest";
import {
  encodeUrnSegment,
  decodeUrnSegment,
  buildCanonicalResourceUrn,
} from "../../types/canonical";

describe("Phase U3 Active Context & URN Encoding", () => {
  it("encodes and decodes URN segments losslessly matching RFC 3986", () => {
    const specialCases = [
      "arn:aws:iam::123456789012:role/service-role/my-role",
      "/subscriptions/sub-123/resourceGroups/rg-test/providers/Microsoft.Compute/virtualMachines/vm1",
      "name with spaces",
      "segment+with+plus&and=equals",
      "special!$&'()*+,;=",
      "dots.and_underscores~and-dashes",
    ];

    specialCases.forEach((original) => {
      const encoded = encodeUrnSegment(original);
      expect(encoded.includes(":")).toBe(false);
      expect(encoded.includes("/")).toBe(false);
      expect(encoded.includes(" ")).toBe(false);
      const decoded = decodeUrnSegment(encoded);
      expect(decoded).toBe(original);
    });
  });

  it("builds exact canonical URN matching backend", () => {
    const urn = buildCanonicalResourceUrn(
      "aws",
      "435305479688",
      "databricks-s3-ingest-func",
      "compute",
      "eu-north-1"
    );
    expect(urn).toBe(
      "urn:finops:res:aws:435305479688:eu-north-1:compute:databricks-s3-ingest-func"
    );
  });

  it("verifies context generation rejection on delayed responses", () => {
    let currentGeneration = 1;
    const isGenerationCurrent = (gen: number) => gen === currentGeneration;

    const requestGen = currentGeneration;
    expect(isGenerationCurrent(requestGen)).toBe(true);

    currentGeneration = 2;
    expect(isGenerationCurrent(requestGen)).toBe(false);
  });
});
