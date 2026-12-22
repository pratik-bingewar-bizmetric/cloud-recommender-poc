import { describe, it, expect } from "vitest";
import {
  CLOUD_ICON_REGISTRY,
  NEUTRAL_FALLBACK_ICON,
  PROVIDER_BRANDS,
  getServiceIcon,
  detectDiagramProvider,
  enrichMermaidWithIcons,
} from "../../lib/cloudIcons";
import {
  buildStandaloneExportSvg,
  generateExportFilename,
  sanitizeSvgForXmlCompliance,
} from "../../lib/diagramExport";

describe("Diagram Feature", () => {
  it("Provider Branding - Azure, GCP, and AWS have official identities", () => {
    const azureBrand = PROVIDER_BRANDS.azure;
    expect(azureBrand, "Azure brand must be defined").toBeTruthy();
    expect(azureBrand.id).toBe("azure");
    expect(azureBrand.name).toBe("Microsoft Azure");
    expect(azureBrand.svg.includes("<svg"), "Azure brand must have valid SVG").toBe(true);
    expect(
      azureBrand.dataUri.startsWith("data:image/svg+xml;base64,"),
      "Azure brand must have dataUri"
    ).toBe(true);

    const gcpBrand = PROVIDER_BRANDS.gcp;
    expect(gcpBrand, "GCP brand must be defined").toBeTruthy();
    expect(gcpBrand.id).toBe("gcp");
    expect(gcpBrand.name).toBe("Google Cloud Platform");
    expect(gcpBrand.svg.includes("<svg"), "GCP brand must have valid SVG").toBe(true);
    expect(
      gcpBrand.dataUri.startsWith("data:image/svg+xml;base64,"),
      "GCP brand must have dataUri"
    ).toBe(true);

    const awsBrand = PROVIDER_BRANDS.aws;
    expect(awsBrand, "AWS brand must be defined").toBeTruthy();
    expect(awsBrand.id).toBe("aws");
    expect(awsBrand.name).toBe("Amazon Web Services");
    expect(awsBrand.svg.includes("<svg"), "AWS brand must have valid SVG").toBe(true);
    expect(
      awsBrand.dataUri.startsWith("data:image/svg+xml;base64,"),
      "AWS brand must have dataUri"
    ).toBe(true);
  });

  it("Service Icon Mapping - Azure core services", () => {
    const vmIcon = getServiceIcon("azure-virtual-machines");
    expect(vmIcon.id).toBe("azure-virtual-machines");
    expect(vmIcon.provider).toBe("azure");
    expect(vmIcon.category).toBe("compute");

    const acaIcon = getServiceIcon("azure-container-apps");
    expect(acaIcon.id).toBe("azure-container-apps");

    const appServiceIcon = getServiceIcon("Microsoft.Web/sites", "azure");
    expect(appServiceIcon.id).toBe("azure-app-service");

    const pgIcon = getServiceIcon("PostgreSQL Flexible Server", "azure");
    expect(pgIcon.id).toBe("azure-postgresql");

    const blobIcon = getServiceIcon("Azure Blob Storage", "azure");
    expect(blobIcon.id).toBe("azure-storage");

    const fdIcon = getServiceIcon("Azure Front Door", "azure");
    expect(fdIcon.id).toBe("azure-front-door");

    const kvIcon = getServiceIcon("Azure Key Vault", "azure");
    expect(kvIcon.id).toBe("azure-key-vault");

    const foundryIcon = getServiceIcon("Azure AI Foundry", "azure");
    expect(foundryIcon.id).toBe("azure-ai-foundry");

    const wafIcon = getServiceIcon("Azure WAF Policy", "azure");
    expect(wafIcon.id).toBe("azure-waf");

    const monIcon = getServiceIcon("Azure Monitor / Log Analytics", "azure");
    expect(monIcon.id).toBe("azure-monitor");
  });

  it("Service Icon Mapping - GCP core services", () => {
    const runIcon = getServiceIcon("gcp-cloud-run");
    expect(runIcon.id).toBe("gcp-cloud-run");
    expect(runIcon.provider).toBe("gcp");

    const sqlIcon = getServiceIcon("Cloud SQL for PostgreSQL", "gcp");
    expect(sqlIcon.id).toBe("gcp-cloud-sql");

    const gcsIcon = getServiceIcon("Google Cloud Storage", "gcp");
    expect(gcsIcon.id).toBe("gcp-cloud-storage");

    const cdnIcon = getServiceIcon("Cloud Load Balancing + CDN", "gcp");
    expect(cdnIcon.id).toBe("gcp-cloud-cdn");

    const armorIcon = getServiceIcon("Cloud Armor WAF", "gcp");
    expect(armorIcon.id).toBe("gcp-cloud-armor");

    const vertexIcon = getServiceIcon("Vertex AI (Gemini)", "gcp");
    expect(vertexIcon.id).toBe("gcp-vertex-ai");

    const secretIcon = getServiceIcon("Secret Manager", "gcp");
    expect(secretIcon.id).toBe("gcp-secret-manager");

    const monIcon = getServiceIcon("Cloud Monitoring", "gcp");
    expect(monIcon.id).toBe("gcp-cloud-monitoring");
  });

  it("Service Icon Mapping - AWS core services (reusable catalog)", () => {
    const ec2Icon = getServiceIcon("aws-ec2");
    expect(ec2Icon.id).toBe("aws-ec2");
    expect(ec2Icon.provider).toBe("aws");

    const lambdaIcon = getServiceIcon("AWS Lambda", "aws");
    expect(lambdaIcon.id).toBe("aws-lambda");

    const rdsIcon = getServiceIcon("Amazon RDS PostgreSQL", "aws");
    expect(rdsIcon.id).toBe("aws-rds");

    const s3Icon = getServiceIcon("Amazon S3 Bucket", "aws");
    expect(s3Icon.id).toBe("aws-s3");

    const cfIcon = getServiceIcon("CloudFront CDN", "aws");
    expect(cfIcon.id).toBe("aws-cloudfront");

    const wafIcon = getServiceIcon("AWS WAF", "aws");
    expect(wafIcon.id).toBe("aws-waf");

    const cwIcon = getServiceIcon("Amazon CloudWatch", "aws");
    expect(cwIcon.id).toBe("aws-cloudwatch");

    const vpcIcon = getServiceIcon("Amazon VPC", "aws");
    expect(vpcIcon.id).toBe("aws-vpc");
  });

  it("Service Icon Mapping - Unknown and empty fallback", () => {
    const unknown1 = getServiceIcon("unsupported-custom-widget-1234");
    expect(unknown1.id).toBe(NEUTRAL_FALLBACK_ICON.id);
    expect(unknown1.provider).toBe("neutral");

    const unknown2 = getServiceIcon("");
    expect(unknown2.id).toBe(NEUTRAL_FALLBACK_ICON.id);

    const unknown3 = getServiceIcon("   ");
    expect(unknown3.id).toBe(NEUTRAL_FALLBACK_ICON.id);
  });

  it("Diagram Provider Detection", () => {
    expect(
      detectDiagramProvider('flowchart TD\n subgraph Azure["Azure Blueprint"]', "Topology")
    ).toBe("azure");
    expect(detectDiagramProvider('flowchart TD\n subgraph GCP["GCP Blueprint"]', "Topology")).toBe(
      "gcp"
    );
    expect(detectDiagramProvider('flowchart TD\n subgraph AWS["AWS Blueprint"]', "Topology")).toBe(
      "aws"
    );
    expect(
      detectDiagramProvider(
        "flowchart TD\n subgraph Azure\n end\n subgraph GCP\n end",
        "Comparison"
      )
    ).toBe("multi");
    expect(detectDiagramProvider("graph TD\n A --> B", "Generic Topology")).toBe("neutral");
    expect(detectDiagramProvider("graph TD\n A --> B", "Generic", "azure")).toBe("azure");
  });

  it("Mermaid DSL Enrichment with Node and Subgraph Boundary Icons", () => {
    const dsl = `flowchart TD
  subgraph Azure["Azure Architecture Blueprint"]
    AFD["<b>Azure Front Door</b><br/>Standard Profile<br/><b>$40.50/mo</b>"]:::netNode
    ACA["<b>Azure Container Apps</b><br/>0.5 vCPU<br/><b>$32.40/mo</b>"]:::computeNode
    APSQL[("<b>PostgreSQL Flexible Server</b><br/>Standard_D2ds_v4 HA<br/><b>$164.25/mo</b>")]:::dbNode
    AFD --> ACA
    ACA --> APSQL
  end`;

    const enriched = enrichMermaidWithIcons(dsl, "azure");

    expect(
      enriched.includes("class='cloud-node-icon'"),
      "Must contain injected node icon classes"
    ).toBe(true);
    expect(
      enriched.includes(CLOUD_ICON_REGISTRY["azure-front-door"].dataUri),
      "Must contain Front Door icon dataUri"
    ).toBe(true);
    expect(
      enriched.includes(CLOUD_ICON_REGISTRY["azure-container-apps"].dataUri),
      "Must contain Container Apps icon dataUri"
    ).toBe(true);
    expect(
      enriched.includes(CLOUD_ICON_REGISTRY["azure-postgresql"].dataUri),
      "Must contain PostgreSQL icon dataUri"
    ).toBe(true);

    expect(
      enriched.includes("class='cloud-provider-subgraph-icon'"),
      "Must contain subgraph provider icon"
    ).toBe(true);
    expect(
      enriched.includes(PROVIDER_BRANDS.azure.dataUri),
      "Must contain Azure provider logo in subgraph header"
    ).toBe(true);

    expect(enriched.includes("AFD --> ACA"), "Must preserve AFD --> ACA edge").toBe(true);
    expect(enriched.includes("ACA --> APSQL"), "Must preserve ACA --> APSQL edge").toBe(true);
    expect(enriched.includes(":::netNode"), "Must preserve :::netNode class").toBe(true);
    expect(enriched.includes(":::computeNode"), "Must preserve :::computeNode class").toBe(true);
    expect(enriched.includes(":::dbNode"), "Must preserve :::dbNode class").toBe(true);

    const doubleEnriched = enrichMermaidWithIcons(enriched, "azure");
    const count1 = (enriched.match(/cloud-node-icon/g) || []).length;
    const count2 = (doubleEnriched.match(/cloud-node-icon/g) || []).length;
    expect(count1, "Must not duplicate icons on subsequent passes").toBe(count2);
  });

  it("XML Sanitizer - Fixes void tags for strict browser XML parsers", () => {
    const unclosed = `<svg><foreignObject><div><img src="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4" width="22" height="22"><br><b>Title</b><br>Subtitle<hr></div></foreignObject></svg>`;
    const sanitized = sanitizeSvgForXmlCompliance(unclosed);

    expect(
      sanitized.includes(
        '<img src="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4" width="22" height="22"/>'
      ),
      "<img> must be self-closed"
    ).toBe(true);
    expect(sanitized.includes("<br>"), "Must not have unclosed <br>").toBe(false);
    expect(sanitized.includes("<br/>"), "Must replace with <br/>").toBe(true);
    expect(sanitized.includes("<hr>"), "Must not have unclosed <hr>").toBe(false);
    expect(sanitized.includes("<hr/>"), "Must replace with <hr/>").toBe(true);
    expect(
      sanitized.includes('xmlns="http://www.w3.org/1999/xhtml"'),
      "Must declare XHTML namespace"
    ).toBe(true);
  });

  it("Standalone Export SVG Builder - Structure & Banner & Legend", () => {
    const sampleSvg = `<svg viewBox="0 0 800 500" width="100%" height="100%">
    <style>.node { fill: red; }</style>
    <g class="node"><rect width="100" height="40"/></g>
  </svg>`;

    const { standaloneSvg, width, height } = buildStandaloneExportSvg(sampleSvg, {
      title: "Azure Production Subscription",
      provider: "azure",
      includeBanner: true,
      includeLegend: true,
    });

    expect(
      standaloneSvg.startsWith('<?xml version="1.0" encoding="UTF-8"?>'),
      "Must include XML declaration"
    ).toBe(true);
    expect(
      standaloneSvg.includes('<svg xmlns="http://www.w3.org/2000/svg"'),
      "Must have root SVG and namespaces"
    ).toBe(true);
    expect(standaloneSvg.includes('viewBox="0 0'), "Must have explicit viewBox").toBe(true);
    expect(
      standaloneSvg.includes('fill="#ffffff"'),
      "Must include solid white canvas background"
    ).toBe(true);

    expect(
      standaloneSvg.includes("Azure Production Subscription"),
      "Must include diagram title in banner"
    ).toBe(true);
    expect(
      standaloneSvg.includes("FinOps &amp; Infrastructure Intelligence Platform"),
      "Must include platform branding"
    ).toBe(true);
    expect(
      standaloneSvg.includes(PROVIDER_BRANDS.azure.dataUri),
      "Must embed Azure provider brand logo"
    ).toBe(true);

    expect(standaloneSvg.includes("Legend:"), "Must include legend section").toBe(true);
    expect(standaloneSvg.includes("Compute"), "Legend must list Compute").toBe(true);
    expect(standaloneSvg.includes("Database"), "Legend must list Database").toBe(true);
    expect(standaloneSvg.includes("Storage"), "Legend must list Storage").toBe(true);
    expect(standaloneSvg.includes("Network"), "Legend must list Network").toBe(true);
    expect(standaloneSvg.includes("Security"), "Legend must list Security").toBe(true);
    expect(standaloneSvg.includes("AI / ML"), "Legend must list AI / ML").toBe(true);
    expect(standaloneSvg.includes("Verified Link"), "Legend must list Verified Link").toBe(true);
    expect(standaloneSvg.includes("Inferred Tier"), "Legend must list Inferred Tier").toBe(true);

    expect(width, "Width must account for padding").toBeGreaterThan(800);
    expect(height, "Height must account for banner and legend").toBeGreaterThan(500);
  });

  it("Export Filename Generator - Azure, GCP, and AWS", () => {
    const azName = generateExportFilename("Production Azure Topology", "azure", "png");
    expect(
      azName.startsWith("azure-production-azure-topology-"),
      "Azure filename must include prefix and slug"
    ).toBe(true);
    expect(azName.endsWith(".png"), "Must have .png extension").toBe(true);

    const gcpSvgName = generateExportFilename("GCP Project Hierarchy", "gcp", "svg");
    expect(
      gcpSvgName.startsWith("gcp-project-hierarchy-"),
      "GCP filename must include prefix and slug"
    ).toBe(true);
    expect(gcpSvgName.endsWith(".svg"), "Must have .svg extension").toBe(true);

    const awsPngName = generateExportFilename("AWS E-Commerce Blueprint", "aws", "png");
    expect(
      awsPngName.startsWith("aws-e-commerce-blueprint-"),
      "AWS filename must include prefix and slug"
    ).toBe(true);
    expect(awsPngName.endsWith(".png"), "Must have .png extension").toBe(true);
  });
});
