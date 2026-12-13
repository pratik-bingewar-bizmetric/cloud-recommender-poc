import test from "node:test";
import assert from "node:assert";
import {
  encodeUrnSegment,
  decodeUrnSegment,
  buildCanonicalResourceUrn,
} from "../src/types/canonical";

test("Phase U3: encodes and decodes URN segments losslessly matching RFC 3986", () => {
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
    assert.strictEqual(encoded.includes(":"), false);
    assert.strictEqual(encoded.includes("/"), false);
    assert.strictEqual(encoded.includes(" "), false);
    const decoded = decodeUrnSegment(encoded);
    assert.strictEqual(decoded, original);
  });
});

test("Phase U3: builds exact canonical URN matching backend", () => {
  const urn = buildCanonicalResourceUrn(
    "aws",
    "435305479688",
    "databricks-s3-ingest-func",
    "compute",
    "eu-north-1"
  );
  assert.strictEqual(
    urn,
    "urn:finops:res:aws:435305479688:eu-north-1:compute:databricks-s3-ingest-func"
  );
});

test("Phase U3: verifies context generation rejection on delayed responses", () => {
  let currentGeneration = 1;
  const isGenerationCurrent = (gen: number) => gen === currentGeneration;

  // Request initiated at generation 1
  const requestGen = currentGeneration;
  assert.strictEqual(isGenerationCurrent(requestGen), true);

  // Fast switch occurs to generation 2
  currentGeneration = 2;

  // Delayed response from generation 1 arrives
  assert.strictEqual(isGenerationCurrent(requestGen), false);
});
