# Deploying SELFMAX

SELFMAX runs as one Cloud Run service, `selfmax`, in the `selfmax-2027` project, region `us-central1`.

## Redeploy

From the repository root:

```bash
gcloud run deploy selfmax --source . --region us-central1 --project selfmax-2027 \
  --build-service-account projects/selfmax-2027/serviceAccounts/selfmax-build@selfmax-2027.iam.gserviceaccount.com
```

Environment variables, the secret, the service account, and the instance limits carry over from the previous revision.

## Keeping the app warm

Cloud Run stops the instance after about 15 idle minutes, and starting it again takes about 10 seconds, so opening the app after a pause was slow. A Cloud Scheduler job requests the public `/health` route (no data, no sign-in) every 10 minutes from 06:00 to 00:59 IST, so the instance stays up while the app is likely to be used. Requests are billed only while they run, so this costs almost nothing; an always-on instance would cost about $10 a month.

```bash
gcloud services enable cloudscheduler.googleapis.com --project selfmax-2027
gcloud scheduler jobs create http selfmax-keep-warm --project selfmax-2027 --location us-central1 \
  --schedule "*/10 0,6-23 * * *" --time-zone "Asia/Kolkata" \
  --uri "https://selfmax-523686991612.us-central1.run.app/health" --http-method GET --attempt-deadline 30s
```

Pause it with `gcloud scheduler jobs pause selfmax-keep-warm --project selfmax-2027 --location us-central1`.

## One-time setup (already done)

```bash
P=selfmax-2027
SA=selfmax-app@$P.iam.gserviceaccount.com     # runs the app; the CFO allow-lists this identity
B=selfmax-build@$P.iam.gserviceaccount.com    # runs Cloud Build only
CFO=https://personal-cfo-detwhadzaq-uc.a.run.app

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com --project $P

gcloud iam service-accounts create selfmax-app --display-name "SELFMAX app" --project $P
gcloud iam service-accounts create selfmax-build --display-name "SELFMAX Cloud Build" --project $P
# The default build account (Compute Engine default) lacks permissions in new projects;
# a dedicated build account gets only what building needs.
gcloud projects add-iam-policy-binding $P --member serviceAccount:$B --role roles/run.builder
gcloud projects add-iam-policy-binding $P --member serviceAccount:$B --role roles/serviceusage.serviceUsageConsumer

# Access token: generated straight into Secret Manager, readable only by the app.
openssl rand -hex 32 | tr -d '\n' | gcloud secrets create selfmax-access-token --data-file=- --project $P
gcloud secrets add-iam-policy-binding selfmax-access-token --member serviceAccount:$SA --role roles/secretmanager.secretAccessor --project $P

# Firestore: the free tier applies only to the database named (default).
gcloud services enable firestore.googleapis.com --project $P
gcloud firestore databases create --database="(default)" --location us-central1 --type firestore-native \
  --delete-protection --project $P
gcloud projects add-iam-policy-binding $P --member serviceAccount:$SA --role roles/datastore.user

gcloud run deploy selfmax --source . --region us-central1 --project $P \
  --service-account $SA --build-service-account projects/$P/serviceAccounts/$B \
  --allow-unauthenticated --min-instances 0 --max-instances 1 --memory 512Mi \
  --set-env-vars CFO_BASE_URL=$CFO,CFO_AUDIENCE=$CFO/v1/selfmax \
  --set-secrets SELFMAX_ACCESS_TOKEN=selfmax-access-token:latest
```

Store the OpenRouter key in Secret Manager for the backend. The CFO has its own key. Never expose either key to the frontend or use a NEXT_PUBLIC_ variable.

```bash
# Paste the key when prompted; it is not echoed or saved in shell history.
read -rs KEY && printf %s "$KEY" | gcloud secrets create selfmax-openrouter-api-key --data-file=- --project $P && unset KEY
gcloud secrets add-iam-policy-binding selfmax-openrouter-api-key --member serviceAccount:$SA --role roles/secretmanager.secretAccessor --project $P
gcloud run services update selfmax --region us-central1 --project $P --update-secrets OPENROUTER_API_KEY=selfmax-openrouter-api-key:latest
```

`--allow-unauthenticated` lets requests reach the app, which enforces the access token itself (as the CFO does).

Only the app's service account reads or writes Firestore. `selfmax-2027` is not a Firebase project, so there is no client SDK path to the database; the rules in `firestore.rules` deny all client access anyway, in case Firebase is ever added. To publish them after a change:

```bash
TOK=$(gcloud auth print-access-token)
RS=$(python3 -c "import json;print(json.dumps({'source':{'files':[{'name':'firestore.rules','content':open('firestore.rules').read()}]}}))" |
  curl -s -H "Authorization: Bearer $TOK" -H "x-goog-user-project: $P" -H "content-type: application/json" -d @- \
  https://firebaserules.googleapis.com/v1/projects/$P/rulesets | python3 -c "import json,sys;print(json.load(sys.stdin)['name'])")
curl -s -X PATCH -H "Authorization: Bearer $TOK" -H "x-goog-user-project: $P" -H "content-type: application/json" \
  -d "{\"release\":{\"name\":\"projects/$P/releases/cloud.firestore\",\"rulesetName\":\"$RS\"}}" \
  https://firebaserules.googleapis.com/v1/projects/$P/releases/cloud.firestore
unset TOK
```

Backups: a managed daily backup kept 7 days (see [Backups and recovery](ARCHITECTURE.md#backups-and-recovery) for the encrypted local ones):

```bash
gcloud firestore backups schedules create --database="(default)" --recurrence=daily --retention=7d --project $P
```

Image cleanup: keep the 3 newest images in the `cloud-run-source-deploy` repository (created by the first deploy) and delete older ones, so storage stays inside the free 0.5 GB. Keep rules take priority over delete rules.

```bash
cat > cleanup-policy.json <<'JSON'
[
  {"name": "keep-latest-3", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 3}},
  {"name": "delete-older", "action": {"type": "Delete"}, "condition": {"tagState": "any"}}
]
JSON
gcloud artifacts repositories set-cleanup-policies cloud-run-source-deploy --project $P --location us-central1 \
  --policy cleanup-policy.json --no-dry-run
```

Rolling back further than the 3 newest images needs a rebuild from the matching commit. Uploaded sources are deleted after 7 days:

```bash
echo '{"rule": [{"action": {"type": "Delete"}, "condition": {"age": 7}}]}' > lifecycle.json
gcloud storage buckets update gs://run-sources-$P-us-central1 --lifecycle-file=lifecycle.json
```

## Access token

Read it when signing in on a new device:

```bash
gcloud secrets versions access latest --secret selfmax-access-token --project selfmax-2027
```

To rotate it, add a new version, then redeploy so the new revision picks it up:

```bash
openssl rand -hex 32 | tr -d '\n' | gcloud secrets versions add selfmax-access-token --data-file=- --project selfmax-2027
```

## Connecting the Personal CFO

On the CFO's Cloud Run service, set:

| Variable | Value |
|---|---|
| `SELFMAX_AUDIENCE` | `https://personal-cfo-detwhadzaq-uc.a.run.app/v1/selfmax` (must equal SELFMAX's `CFO_AUDIENCE`) |
| `SELFMAX_SERVICE_ACCOUNT` | `selfmax-app@selfmax-2027.iam.gserviceaccount.com` |

Until both are set and the CFO is deployed with `/v1/selfmax/finance-summary`, the dashboard shows Finance as unavailable.

## Health check

`GET /health`. Not `/healthz`: Cloud Run reserves paths ending in `z` and answers them itself with a 404.
