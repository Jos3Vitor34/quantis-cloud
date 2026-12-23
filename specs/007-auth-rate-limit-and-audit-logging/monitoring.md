# GCP Cloud Logging & Monitoring Alerting Specification (Feature 007)

**Project**: `quantis-cloud-jvf` | **Region**: `us-central1` | **FinOps Target**: `$0.00/month` (GCP Free Tier — Constitution Principle VI)

## Prerequisites

1. Feature 007 (`feat/007-auth-rate-limit-and-audit-logging`) merged and deployed to `quantis-api` so `app.security` emits structured JSON lines to stderr (ingested by Cloud Run as `jsonPayload`).
2. One Email **Notification Channel** created in Cloud Monitoring (`Monitoring -> Alerting -> Edit notification channels -> Email`) — note its resource ID:
   `projects/quantis-cloud-jvf/notificationChannels/<CHANNEL_ID>`.

---

## 1. Log-Based Counter Metrics (Cloud Logging — Free Tier)

All four metrics filter strictly on `quantis-api` Cloud Run logs (`jsonPayload.logger="app.security"`). Counter metrics have no high-cardinality labels (never label by `ip_hash`, `account_hash`, or `user_id`) so time-series volume stays near zero ($0 cost).

| Metric ID | Filter | Purpose |
| :--- | :--- | :--- |
| `quantis_auth_login_failed` | `resource.type="cloud_run_revision" AND resource.labels.service_name="quantis-api" AND jsonPayload.logger="app.security" AND jsonPayload.event="auth.login.failed"` | Counts failed password attempts across all networks and accounts |
| `quantis_rate_limit_rejected` | `resource.type="cloud_run_revision" AND resource.labels.service_name="quantis-api" AND jsonPayload.logger="app.security" AND jsonPayload.event="rate_limit.rejected"` | Counts HTTP 429 blocks across IP `/64` and per-account limiters |
| `quantis_refresh_token_replay` | `resource.type="cloud_run_revision" AND resource.labels.service_name="quantis-api" AND jsonPayload.logger="app.security" AND jsonPayload.event="auth.refresh.failed" AND jsonPayload.reason="token_revoked"` | Detects suspected refresh-token reuse / session hijacking attempts |

### Creation Commands (`gcloud`, GA)

```bash
gcloud logging metrics create quantis_auth_login_failed \
  --project=quantis-cloud-jvf \
  --description="Count of failed login attempts on quantis-api" \
  --log-filter='resource.type="cloud_run_revision" AND resource.labels.service_name="quantis-api" AND jsonPayload.logger="app.security" AND jsonPayload.event="auth.login.failed"'

gcloud logging metrics create quantis_rate_limit_rejected \
  --project=quantis-cloud-jvf \
  --description="Count of rate-limit 429 rejections on quantis-api" \
  --log-filter='resource.type="cloud_run_revision" AND resource.labels.service_name="quantis-api" AND jsonPayload.logger="app.security" AND jsonPayload.event="rate_limit.rejected"'

gcloud logging metrics create quantis_refresh_token_replay \
  --project=quantis-cloud-jvf \
  --description="Count of revoked refresh token replay attempts on quantis-api" \
  --log-filter='resource.type="cloud_run_revision" AND resource.labels.service_name="quantis-api" AND jsonPayload.logger="app.security" AND jsonPayload.event="auth.refresh.failed" AND jsonPayload.reason="token_revoked"'
```

---

## 2. Cloud Monitoring Alerting Policies (Free Tier)

Apply via `gcloud monitoring policies create --project=quantis-cloud-jvf --policy-from-file=<policy.json>` after substituting `<CHANNEL_ID>`.

| Policy Name | Metric | Condition | Severity |
| :--- | :--- | :--- | :--- |
| **Quantis API — Login Brute-Force Spike** | `logging.googleapis.com/user/quantis_auth_login_failed` | `>= 25` failed logins in `5 minutes` (`ALIGN_SUM`) | `WARNING` |
| **Quantis API — Rate-Limit Rejection Spike** | `logging.googleapis.com/user/quantis_rate_limit_rejected` | `>= 20` rejections in `5 minutes` (`ALIGN_SUM`) | `WARNING` |
| **Quantis API — Revoked Refresh Token Replay** | `logging.googleapis.com/user/quantis_refresh_token_replay` | `>= 3` replays in `5 minutes` (`ALIGN_SUM`) | `CRITICAL` |
| **Quantis API — Server 5xx Error Spike** | `run.googleapis.com/request_count` (`response_code_class="5xx"`, `service_name="quantis-api"`) | `>= 5` 5xx responses in `5 minutes` (`ALIGN_SUM`) | `CRITICAL` |

### Post-Deploy Cleanup (after `cd.yml` pins `quantis-web-runner`)

Once Feature 007 merges and CD deploys `quantis-web` with `--service-account="quantis-web-runner@quantis-cloud-jvf.iam.gserviceaccount.com"`, revoke `quantis-deployer`'s remaining `roles/iam.serviceAccountUser` binding on the default Compute SA:

```bash
gcloud iam service-accounts remove-iam-policy-binding \
  1025217367368-compute@developer.gserviceaccount.com \
  --project=quantis-cloud-jvf \
  --member="serviceAccount:quantis-deployer@quantis-cloud-jvf.iam.gserviceaccount.com" \
  --role="roles/iam.serviceAccountUser"
```
