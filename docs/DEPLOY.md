# Deploying Service Twin

Service Twin ships as one container. It needs no packages beyond the Python standard library, so the image is the
official `python:3.12-slim` plus the app files. This guide covers a pilot on Azure Container Apps with Microsoft
Entra ID sign-in, which is where TMHNA's identity already lives.

## What runs where

| Piece | Pilot | Production |
|---|---|---|
| App | 1 container, Azure Container Apps | Same image, behind Azure Front Door (WAF) |
| Data | SQLite on an Azure Files volume at `/data` | Same, or Azure Database for PostgreSQL (needs the data layer change listed under Limits) |
| Sign-in, employees and dealer technicians | Microsoft Entra ID (OIDC, `AUTH_MODE=entra`) | Same, plus Conditional Access |
| Sign-in, customers | Sandbox email code (pilot only) | Entra External ID (not built yet, see Limits) |
| SAP, Dynamics, Squint, telematics, MES | SANDBOX adapters reading the extracts in `integration/sources` | LIVE adapters through the EIL (Azure API Management, SAP BTP) |
| Cause Finder AI | Live model if `ANTHROPIC_API_KEY` is set, offline rules if not | Same, key in Azure Key Vault |

## 1. Register the app in Entra ID

1. Entra admin center → App registrations → New registration. Name: `Service Twin (pilot)`. Single tenant.
2. Redirect URI (Web): `https://<your-app-address>/auth/callback`.
3. Certificates & secrets → New client secret. Copy the value once.
4. Note the Application (client) ID and the Directory (tenant) ID.
5. Who gets in: a person can sign in only if their work email is in the identity export
   (`integration/sources/entra/users.json`), and their role comes from their group through
   `role_mapping.json`. Anyone else is refused with "no Service Twin role", and the refusal is audited.
   For the pilot, edit those two files to match the pilot users and groups. In production, refresh the export
   from Microsoft Graph on a schedule. That job is not included.

## 2. Build and push the image

```bash
az acr create -g rg-servicetwin -n servicetwinacr --sku Basic
az acr build -r servicetwinacr -t servicetwin:23 .
```

## 3. Create the container app

```bash
az containerapp env create -g rg-servicetwin -n servicetwin-env -l eastus2
# persistent storage for the database
az storage account create -g rg-servicetwin -n servicetwindata --sku Standard_LRS
az storage share create --account-name servicetwindata -n data
az containerapp env storage set -g rg-servicetwin -n servicetwin-env --storage-name data \
  --azure-file-account-name servicetwindata --azure-file-share-name data \
  --azure-file-account-key <key> --access-mode ReadWrite

az containerapp create -g rg-servicetwin -n servicetwin --environment servicetwin-env \
  --image servicetwinacr.azurecr.io/servicetwin:23 --registry-server servicetwinacr.azurecr.io \
  --ingress external --target-port 8000 --min-replicas 1 --max-replicas 1 \
  --secrets entra-secret=<client-secret> \
  --env-vars APP_ENV=pilot AUTH_MODE=entra ENTRA_TENANT_ID=<tenant-id> ENTRA_CLIENT_ID=<client-id> \
             ENTRA_CLIENT_SECRET=secretref:entra-secret PUBLIC_URL=https://<your-app-address> TRUST_PROXY=1
```

Then mount the `data` storage at `/data` (portal: Containers → Volumes, or `az containerapp update --yaml`).
Keep **one replica**: sessions are held in memory and SQLite has one writer (see Limits).

Health probes: liveness `GET /healthz`, readiness `GET /readyz` (checks the database).

## 4. Check it

1. Open the app address. "Sign in with Microsoft" goes to your tenant and comes back signed in.
2. As the administrator account, open Security. Single sign-on should read **Enforced** and data in transit
   **Enforced** (https at the ingress).
3. Try a high-risk action, such as switching the ERP adapter. A Microsoft sign-in pop-up asks the person to sign in
   again (step-up). Allow pop-ups for the site.

## Error monitoring

Set `SENTRY_DSN` to the Service Twin project's DSN in Sentry (organisation `v8-consulting`, project `service-twin`).
Server errors (HTTP 500) and browser errors are sent through Sentry's envelope API with no third-party script; the
Content Security Policy allows the Sentry ingest address only when the DSN is set. Events carry the role and screen,
never a person's name or email.

## Settings

All settings are environment variables; see `.env.example`.

- `APP_ENV=production` refuses to start without `AUTH_MODE=entra`. It also turns off the presenter tools, the reset
  and the audit drill, and refuses the sandbox sign-in.
- `APP_ENV=pilot` keeps the presenter tools (Ctrl+Alt+P) for demos and training, and shows "Pilot" in the top bar.

## Run it locally in a container

```bash
cp .env.example .env      # leave AUTH_MODE=sandbox for a laptop demo
docker compose up --build
```

## Limits to fix before a full rollout

These are known and written down, not discovered later:

1. **One replica only.** Sessions live in memory and SQLite allows one writer. Scaling out needs a shared session
   store (Azure Cache for Redis) and PostgreSQL. Both are data-layer changes, not rewrites: every query goes through
   `connect()` in `app.py`.
2. **Customer sign-in.** Customers use a sandbox email code in pilots. Production needs Entra External ID added as a
   second OIDC provider (same code path as the workforce sign-in).
3. **Live integrations.** SAP, Dynamics, Squint, telematics and the MES run on SANDBOX adapters over extracts. Going
   live means pointing each adapter at the EIL. The MES adapter already has a LIVE mode (`MES_MODE=LIVE`).
4. **Identity export refresh.** Users and groups come from an export file. A scheduled Microsoft Graph job must keep
   it current.
5. **Content Security Policy** allows inline scripts because the page uses inline event handlers. Moving handlers
   into script files would allow a strict policy.
6. **No load or penetration test yet.** Run both before production traffic.
