# vcl — Deployment Guide (org / OpenShift)

Everything needed to deploy `vcl` in the org and to diagnose problems in production. For how
the code works internally, see `PROJECT_GUIDE.md`.

> **Scope note.** The application ships two commands — `vcl build` (produces the lineage
> artifact) and `vcl serve` (serves it read-only). This guide covers packaging, the two
> runtime roles, configuration, the OpenShift deployment shape, and a troubleshooting
> runbook. The OpenShift/CronJob manifests below are **templates to adapt** to the cluster's
> conventions (names, namespaces, registry, secrets) — the app itself has no infra code, so
> nothing here is auto-generated; treat the YAML as a documented starting point.

---

## 1. Production topology

Two roles run against **one artifact file** (`lineage.duckdb`):

```
 ┌─────────────────────────────┐        writes         ┌──────────────────────┐
 │  BUILD (scheduled + on-demand) │ ───────────────────▶ │  lineage.duckdb       │
 │  vcl build --catalog <live>    │                       │  (shared volume /     │
 │  reads the LIVE Vertica catalog│                       │   object store)       │
 └─────────────────────────────┘                       └──────────┬───────────┘
                                                                    │ reads (read-only)
                                                          ┌─────────▼───────────┐
                                                          │  SERVE (long-running) │
                                                          │  vcl serve --artifact │
                                                          │  FastAPI + SPA        │
                                                          └──────────────────────┘
```

- **BUILD** runs on a schedule (≈daily) and on demand. It clones/reads the ETL repo (Airflow
  DAG `.py` + `.sql`), connects to the **live Vertica catalog** (`v_catalog.columns`,
  SELECT-only) to resolve schemas, and writes a fresh `lineage.duckdb`.
- **SERVE** is a long-running deployment that opens the artifact **read-only** and serves the
  API + SPA (the lineage website).
- The two communicate only through the artifact file. The build must publish a **new** file
  and the serve pod must pick it up (see §7 — the artifact is opened once at startup and held
  with a file lock, so "pick up" means a restart or a fresh pod).

---

## 2. Prerequisites

- **Python ≥ 3.11** (`pyproject.toml` `requires-python`).
- Pinned runtime deps (installed via extras, all version-pinned):
  - core: `sqlglot==25.24.0`, `duckdb==1.1.3` **(sqlglot is hard-pinned — see §9)**
  - `viewer`: `fastapi==0.115.5`, `uvicorn==0.32.1`
  - `vertica`: `vertica-python==1.4.0` (only needed by BUILD, only on the live-catalog path)
- Network: BUILD needs egress to the Vertica host/port. SERVE needs only the artifact volume
  and its HTTP port.
- A **Vertica read-only account** for BUILD. `VerticaCatalog` issues **only `SELECT`s** (it
  refuses any statement that doesn't start with `select`) and reads `v_catalog.columns`, so a
  least-privilege read account is sufficient and recommended.

Install (either role — install what that role needs):

```bash
# BUILD image
pip install -e ".[vertica]"          # core + vertica-python
# SERVE image
pip install -e ".[viewer]"           # core + fastapi + uvicorn
# (a single combined image can install ".[vertica,viewer]")
```

This exposes the `vcl` console script (`[project.scripts] vcl = "vcl.cli:main"`).

---

## 3. Configuration

### 3.1 Catalog connection (BUILD)

`--catalog <path>` points at a JSON file. `catalog_config.load_catalog` decides the mode by
content:

- **Live Vertica** — any JSON object **without** a top-level `catalog_snapshot` key is
  treated as `vertica_python.connect(**obj)` kwargs. Example (store as a **Secret**, mounted
  at a path):

  ```json
  {
    "host": "vertica.internal.example.org",
    "port": 5433,
    "user": "lineage_ro",
    "password": "…",
    "database": "warehouse",
    "tlsmode": "require"
  }
  ```
  (Keys are passed straight to `vertica_python.connect`; use whatever that version accepts —
  e.g. `connection_timeout`, `tlsmode`/`ssl`.)

- **Offline snapshot** — a JSON with `{"catalog_snapshot": {"version": 1, "tables":
  {"schema.name": [{"name","data_type","ordinal"}, …]}}}` is read with **no DB connection**.
  This is a **test / offline-build convenience** (used by the test fixtures and the demos),
  **not** the production workflow. Production BUILD uses the live catalog.

Building **without `--catalog`** works but degrades: `SELECT *` can't expand (recorded as
`unresolved_star`) and columns carry no declared types. Not recommended for prod.

### 3.2 Repo input (BUILD)

`--repo <dir>` is the checkout of the ETL repository — Airflow DAG `.py` files that build
`SQLExecuteQueryOperator(sql=…, params=…)` plus the `.sql` files they reference. See
`PROJECT_GUIDE.md` §10 for the exact expected shape.

### 3.3 Serve config (SERVE)

`vcl serve` flags / env:

| Setting | Flag | Env | Default |
|---|---|---|---|
| artifact path | `--artifact <path>` | `VCL_ARTIFACT` | (required) |
| bind host | `--host` | — | `127.0.0.1` |
| bind port | `--port` | — | `8000` |

In a container **bind to `0.0.0.0`** so the service is reachable:
`vcl serve --artifact /data/lineage.duckdb --host 0.0.0.0 --port 8000`. `serve.build_app`
also accepts the artifact via the `VCL_ARTIFACT` env var if you run uvicorn directly.

---

## 4. The BUILD step

```bash
vcl build \
  --repo    /work/etl-repo \
  --out     /data/lineage.duckdb \
  --catalog /secrets/vertica.json \
  --report  /data/build_report.json      # optional: also write the report as JSON
```

- Exit code is **0 on success and on soft failures** (unresolved files, missing SQL,
  unresolved params, unexpandable `SELECT *`). It is **non-zero only** for hard usage errors:
  `2` if `--repo` isn't a directory; argparse errors otherwise. **Do not treat a non-empty
  `unresolved` list as a failed build** — inspect the report instead (§8).
- Output: prints `built <N> tables, <M> columns -> <out>`. Writes the DuckDB artifact and,
  if `--report` is given, a JSON copy of the `BuildReport`.
- **The build writes a brand-new DuckDB file.** It does **not** overwrite an existing one —
  DuckDB raises `Table "tables" already exists` if `--out` already exists. Always build to a
  fresh path (or delete the previous file) — see §7 for the safe publish pattern.

---

## 5. The SERVE step

```bash
vcl serve --artifact /data/lineage.duckdb --host 0.0.0.0 --port 8000
```

Serves:
- `GET /` → the SPA (static files under the installed package's `viewer/static/`).
- `GET /api/*` → the read-only JSON API (see `PROJECT_GUIDE.md` §9.1). `/api/health` returns
  the build timestamp + full report and is a good **readiness/liveness probe** target.

The repository opens the artifact **read-only** and issues **only SELECTs**, so SERVE cannot
mutate the data. It holds the artifact open for its whole lifetime.

---

## 6. OpenShift deployment (templates to adapt)

Build one image (or two). Minimal Containerfile:

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY . /app
RUN pip install --no-cache-dir -e ".[vertica,viewer]"
# BUILD role overrides the entrypoint via the CronJob command.
EXPOSE 8000
CMD ["vcl", "serve", "--artifact", "/data/lineage.duckdb", "--host", "0.0.0.0", "--port", "8000"]
```

### 6.1 Vertica credentials — Secret

```yaml
apiVersion: v1
kind: Secret
metadata: { name: vcl-vertica }
type: Opaque
stringData:
  vertica.json: |
    {"host":"vertica.internal","port":5433,"user":"lineage_ro","password":"…","database":"warehouse"}
```

### 6.2 Shared artifact volume — PVC (ReadWriteMany)

The BUILD job writes and the SERVE pod reads the same `lineage.duckdb`. Use an `RWX` PVC (or
publish to object storage and sync into the serve pod on start).

```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata: { name: vcl-artifact }
spec: { accessModes: [ReadWriteMany], resources: { requests: { storage: 1Gi } } }
```

### 6.3 Scheduled BUILD — CronJob

```yaml
apiVersion: batch/v1
kind: CronJob
metadata: { name: vcl-build }
spec:
  schedule: "0 6 * * *"              # ≈daily; adjust to the org's window
  concurrencyPolicy: Forbid
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: Never
          containers:
            - name: build
              image: <registry>/vcl:<tag>
              command:
                - /bin/sh
                - -c
                - >
                  git -C /work/etl-repo pull &&
                  rm -f /data/lineage.duckdb.new &&
                  vcl build --repo /work/etl-repo --out /data/lineage.duckdb.new
                  --catalog /secrets/vertica.json --report /data/build_report.json &&
                  mv -f /data/lineage.duckdb.new /data/lineage.duckdb
              volumeMounts:
                - { name: artifact, mountPath: /data }
                - { name: vertica,  mountPath: /secrets, readOnly: true }
                # + a volume/init step that provides /work/etl-repo
          volumes:
            - { name: artifact, persistentVolumeClaim: { claimName: vcl-artifact } }
            - { name: vertica,  secret: { secretName: vcl-vertica } }
```

> The `build → .new → mv` pattern gives an **atomic publish** and avoids the
> "file already exists" error. See §7 for why a plain in-place rebuild is unsafe.

### 6.4 Long-running SERVE — Deployment + Service + Route

```yaml
apiVersion: apps/v1
kind: Deployment
metadata: { name: vcl-serve }
spec:
  replicas: 1
  selector: { matchLabels: { app: vcl-serve } }
  template:
    metadata: { labels: { app: vcl-serve } }
    spec:
      containers:
        - name: serve
          image: <registry>/vcl:<tag>
          args: ["vcl","serve","--artifact","/data/lineage.duckdb","--host","0.0.0.0","--port","8000"]
          ports: [ { containerPort: 8000 } ]
          readinessProbe: { httpGet: { path: /api/health, port: 8000 }, initialDelaySeconds: 5 }
          livenessProbe:  { httpGet: { path: /api/health, port: 8000 }, periodSeconds: 30 }
          volumeMounts: [ { name: artifact, mountPath: /data, readOnly: true } ]
      volumes:
        - { name: artifact, persistentVolumeClaim: { claimName: vcl-artifact } }
---
apiVersion: v1
kind: Service
metadata: { name: vcl-serve }
spec: { selector: { app: vcl-serve }, ports: [ { port: 80, targetPort: 8000 } ] }
---
apiVersion: route.openshift.io/v1
kind: Route
metadata: { name: vcl-serve }
spec: { to: { kind: Service, name: vcl-serve }, port: { targetPort: 8000 }, tls: { termination: edge } }
```

---

## 7. Publishing a new artifact (the file-lock caveat — READ THIS)

`vcl serve` **opens the artifact once at startup and holds it open** for its lifetime
(DuckDB keeps a lock on the open file). Consequences and the required pattern:

- BUILD must **not** rebuild in place over the live file. Build to a temp name and
  atomically `mv` it into place (`lineage.duckdb.new → lineage.duckdb`), as in §6.3. On a
  POSIX volume the `mv` is atomic; a serve pod that already opened the old inode keeps serving
  the old data until it restarts.
- The serve pod only starts serving **new** data after it re-opens the file. Choose one:
  1. **Roll the serve Deployment** after a successful build (`oc rollout restart
     deploy/vcl-serve`) — simplest, gives a clean read of the new artifact.
  2. Run serve as a short-lived deployment recreated per build.
- On **Windows** (home/dev) the lock is stricter: you cannot rebuild while `serve` is
  running — stop serve, delete/replace the `.duckdb`, restart serve. `vcl build` also refuses
  to overwrite an existing file (`Table "tables" already exists`) — delete it first.

A robust production flow:

```
CronJob:  pull repo → build to lineage.duckdb.new → mv over lineage.duckdb
         → (optional) oc rollout restart deploy/vcl-serve
```

---

## 8. The build report (health & monitoring)

`--report` writes the `BuildReport` as JSON; the same object is embedded in the artifact
(`build_meta.report`) and served at `GET /api/health`. Fields:

| Field | Meaning | Action if non-empty |
|---|---|---|
| `unresolved` | files/statements that couldn't be collected/parsed (unparseable `.py`, missing `.sql`, parse errors, unresolved `{{params}}`) | Inspect each `origin` + `error`; fix the DAG/SQL or params. Not a build failure. |
| `unresolved_star` | `SELECT *` on a table with no catalog entry | Ensure the catalog covers that table (or the account can see it). |
| `no_swap` | `_stg` staging targets that were built but never rename-swapped | Usually a DAG missing its `ALTER TABLE … RENAME` swap. |
| `cycles` | column cycles the recreate composer had to cut | Expected for self-referential ETL; recreate shows a `/* cycle */` sentinel. |
| `timestamp` | build time (UTC ISO) | Alert if it stops advancing → build stopped running. |

**Recommended monitoring:** scrape `/api/health`; alert if `timestamp` is older than the
schedule interval (build stalled), or if `unresolved`/`unresolved_star` counts jump
(upstream ETL changed shape). A healthy build with some `unresolved` entries is normal — the
system is designed to degrade, not fail.

---

## 9. Upgrades & security

- **sqlglot is hard-pinned to `25.24.0`.** `src/vcl/sql/dialect.py` mirrors that version's
  internal `Generator.query_modifiers` assembly and asserts the version at import
  (`assert sqlglot.__version__ == "25.24.0"`). **Bumping sqlglot will fail the import until
  you re-verify and update that mirror** against the new version. Treat a sqlglot upgrade as a
  code change with corpus re-verification, not a routine dependency bump. `duckdb`,
  `fastapi`, `uvicorn`, `vertica-python` are also pinned — bump deliberately and re-run the
  suite.
- **Least privilege:** BUILD's Vertica account only needs read access to `v_catalog.columns`
  and the base tables' catalog metadata. `VerticaCatalog` enforces SELECT-only in code, but
  still grant a read-only role. Store the connection JSON as a Secret, mount read-only.
- **SERVE is read-only and internal:** it opens the artifact `read_only=True` and issues only
  SELECTs; it exposes no write path. Put it behind the org's normal auth/route (the app
  itself does no authn/z). It serves only what's in the artifact — no live DB access from the
  serve pod.
- **No secrets in the artifact:** `lineage.duckdb` contains schema/lineage/SQL text only; the
  Vertica credentials live solely in the BUILD secret.

---

## 10. Troubleshooting runbook

| Symptom | Likely cause | Fix |
|---|---|---|
| `vcl build` exits `2`, "repo not found" | `--repo` isn't a directory | Check the checkout path / init container. |
| Build error `Table "tables" already exists` | `--out` already exists (build won't overwrite) | Build to a fresh `.new` path then `mv` (§7); or delete the old file. |
| `ImportError: vertica_python` on build | live-catalog path but `vertica` extra not installed | `pip install -e ".[vertica]"` in the BUILD image. |
| Build can't connect to Vertica | network egress / creds / TLS | Verify host/port reachability from the pod; check the Secret JSON keys against `vertica_python.connect`. |
| Many `unresolved` in the report | DAGs with non-literal `sql=`/`params`, missing `.sql`, or unrendered `{{params.X}}` | Inspect each `origin`+`error`; the collector only reads **literal** `sql=`/`params=`. |
| `unresolved_star` entries | `SELECT *` on a table the catalog doesn't cover | Extend catalog coverage / grants for that table. |
| Serve won't start, "artifact not found" | wrong `--artifact`/`VCL_ARTIFACT` path or volume not mounted | Fix the path; confirm the PVC is mounted and the file exists. |
| Serve returns old data after a build | serve holds the file open from startup (§7) | Roll the serve Deployment (`oc rollout restart deploy/vcl-serve`) after publish. |
| Website shows no staging tables in Browse | **by design** — staging (`_stg`) tables are excluded from Browse | They appear badged inside a table's lineage graph; open the live table to see them. |
| Empty graph for a table you expect edges on | its producing statement was `unresolved`/plumbing, or the catalog couldn't qualify it | Check `/api/health` for that origin; verify the catalog covers the source tables. |
| Health `timestamp` not advancing | CronJob not running / failing | Check the CronJob's Job history and pod logs. |
| Windows dev: can't rebuild while serving | serve holds a file lock | Stop serve, delete/replace the `.duckdb`, restart serve. |

### Reproducing a prod build offline

Capture the relevant catalog as a **snapshot** (§3.1) and build with `--catalog
snapshot.json` and no DB — the offline path produces the same lineage for tables the snapshot
covers, which is useful for debugging a specific repo/statement without Vertica access.

---

## 11. Quick command reference

```bash
# Build (prod, live catalog, atomic publish)
vcl build --repo /work/etl-repo --out /data/lineage.duckdb.new \
          --catalog /secrets/vertica.json --report /data/build_report.json
mv -f /data/lineage.duckdb.new /data/lineage.duckdb

# Serve (container)
vcl serve --artifact /data/lineage.duckdb --host 0.0.0.0 --port 8000

# Health check
curl -s http://<serve-host>/api/health | jq '{timestamp, unresolved: (.report.unresolved|length)}'

# Roll serve to pick up a new artifact
oc rollout restart deploy/vcl-serve
```
