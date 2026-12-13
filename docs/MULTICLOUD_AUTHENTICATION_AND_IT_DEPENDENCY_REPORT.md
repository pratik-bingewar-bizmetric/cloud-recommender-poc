# Multi-Cloud Authentication & Corporate IT Dependency Architecture Report

> **Target Audience:** Solutions Architects, IT Security, Cloud Operations & FinOps Teams  
> **Repository:** `cloud-recommender-poc`  
> **Status:** Authoritative Architecture Reference  
> **Date:** November 30, 2026  

---

## 1. Executive Summary

This report establishes the forensic facts regarding authentication token handling, proxy inspection certificates, and corporate IT dependencies within the Cloud Recommender platform.

### Core Findings
1. **Zero Cross-Provider Token Sharing:**  
   Azure Entra ID tokens, AWS SigV4 signed requests, and Google Cloud OAuth2 tokens are handled by completely independent client pipelines. There is **zero possibility** of tokens or headers leaking across clouds.
2. **Corporate CA Bundle Clarification:**  
   The file `C:\Users\pratik.bingewar\certificates\aws-combined-ca.pem` is a public X.509 Certificate Authority (CA) trust bundle required for corporate Zscaler TLS proxy inspection. It is **not** an authentication token or cloud credential. Using it across all outbound HTTPS calls is mandatory, safe, and normal.
3. **No IT Admin Intervention Needed:**  
   The transient AWS authentication failure observed was caused by the natural TTL expiration of the developer's local AWS CLI browser session. It is resolved simply by running `aws login --profile finops-dev` in PowerShell.

---

## 2. Authentication Isolation Architecture

```
                  ┌────────────────────────────────────────────────────────┐
                  │                Cloud Recommender Engine                │
                  └──────────────────────────┬─────────────────────────────┘
                                             │
               ┌─────────────────────────────┼─────────────────────────────┐
               ▼                             ▼                             ▼
       [ Azure Client ]               [ AWS Client ]                [ GCP Client ]
               │                             │                             │
    Token: MSAL / Entra ID         Signing: SigV4 HMAC-SHA256    Token: Google OAuth2 / SA
    Scope: management.azure.com    Scope: service.region.aws     Scope: cloud-platform
    Format: Bearer eyJ...          Format: AWS4-HMAC-SHA256...   Format: Bearer ya29...
               │                             │                             │
               └─────────────────────────────┼─────────────────────────────┘
                                             ▼
                             [ TLS Inspection / Proxy Layer ]
                               (uses aws-combined-ca.pem)
                                             ▼
                           ┌─────────────────┴─────────────────┐
                           ▼                                   ▼
             Corporate Zscaler Gateway                Target Cloud APIs
```

### 2.1 Provider Protocol Breakdown

#### A. Microsoft Azure
- **Authentication Source:** Azure Entra ID / MSAL (`azure-identity`).
- **Header Structure:** `Authorization: Bearer <JWT>`
- **Token Audience:** Strictly `https://management.azure.com/` or `https://login.microsoftonline.com/`.
- **Isolation Guarantee:** An Azure JWT cannot be accepted by AWS or GCP; AWS STS rejects Bearer tokens immediately with HTTP 400 Bad Request.

#### B. Amazon Web Services (AWS)
- **Authentication Source:** AWS CLI profile `finops-dev` or static access keys / IAM role.
- **Header Structure:** Does not use Bearer tokens! Uses AWS Signature Version 4 (SigV4):
  - `Authorization: AWS4-HMAC-SHA256 Credential=<AccessKey>/<Date>/<Region>/<Service>/aws4_request, SignedHeaders=..., Signature=...`
  - `x-amz-date: <ISO8601>`
  - `x-amz-security-token: <SessionToken>` (when using temporary credentials)
- **Isolation Guarantee:** Requests are signed using the AWS Secret Access Key and specific service/region HMAC hashes. No foreign token can be injected.

#### C. Google Cloud Platform (GCP)
- **Authentication Source:** GCP Service Account Key JSON or Google ADC (`google-auth`).
- **Header Structure:** `Authorization: Bearer <GoogleOAuthToken>`
- **Token Audience:** Strictly Google APIs (`https://www.googleapis.com/auth/cloud-platform`).
- **Isolation Guarantee:** Tokens are signed by Google Accounts and validated by Google OAuth2 endpoints.

---

## 3. SSL Certificate & Corporate Proxy Architecture

### 3.1 What is `aws-combined-ca.pem`?
In enterprise corporate environments (such as Bizmetric), outbound HTTPS internet traffic is routed through a secure web gateway (e.g. Zscaler). The gateway performs SSL inspection by decrypting and re-encrypting traffic.

To prevent SSL verification errors (`SSL: CERTIFICATE_VERIFY_FAILED`), client applications must trust the root certificate issued by the gateway:
- **File Path:** `C:\Users\pratik.bingewar\certificates\aws-combined-ca.pem`
- **Contents:** Contains standard PEM-encoded X.509 root certificates:
  ```
  -----BEGIN CERTIFICATE-----
  MIIFazCCA1OgAwIBAgIU...
  -----END CERTIFICATE-----
  ```
- **Security Invariant:** This file contains **only public certificates**. It contains zero private keys, zero passwords, and zero authentication secrets.
- **Correct Usage:** The environment variables `REQUESTS_CA_BUNDLE` and `SSL_CERT_FILE` point to this file so Python (`httpx`, `requests`) and Node.js can safely verify TLS connections to Azure, AWS, and GCP.

---

## 4. Operational Instructions for AWS Profile Refresh

When using the `finops-dev` profile with AWS IAM Identity Center (AWS SSO) or dynamic browser login, credentials expire based on the organization's session timeout policy (typically 8 to 12 hours).

### How to Reauthenticate
Open Windows PowerShell and run:
```powershell
aws login --profile finops-dev
```
1. A browser window will open automatically.
2. Confirm the authorization code in the AWS SSO portal.
3. Once the terminal confirms `Successfully logged into Start URL`, the AWS CLI will refresh temporary credentials under `~/.aws/sso/cache/`.
4. The Cloud Recommender platform will immediately resolve valid credentials on the next connection probe without needing a service restart.

