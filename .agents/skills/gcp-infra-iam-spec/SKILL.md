---
name: gcp-infra-iam-spec
description: Specifies serverless GCP architecture (Cloud Run, Cloud Storage, Vertex AI, Secret Manager) and enforces Least Privilege IAM policies.
---

# GCP Infrastructure & IAM Architect

When specifying cloud components for Quantis Cloud, output concrete configurations adhering to zero-trust principles:

1. **Service Accounts & Least Privilege**:
   - Define dedicated Service Accounts per component (e.g., `quantis-api-runner`, `quantis-worker-runner`).
   - List precise predefined or custom roles (e.g., `roles/aiplatform.user`, `roles/storage.objectViewer`).
   - Provide exact `gcloud` binding commands.
2. **Cloud Run Configurations**:
   - Define CPU/Memory allocation, max concurrency, min/max instances (scale-to-zero when applicable).
   - Map environment variables and mount secrets directly via Secret Manager.
3. **Cloud Storage & Security**:
   - Enforce uniform bucket-level access, CMEK/default encryption, and retention/lifecycle policies.
