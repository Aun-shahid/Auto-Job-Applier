## Auto Job Applier Backend

FastAPI + MongoDB backend for user-specific automated job application workflows.

### Key capabilities

- Email/password JWT authentication (existing stack)
- User onboarding profile for job applier setup
- Encrypted per-user API credential storage
- User-scoped pipeline runs, job records, and run events
- Background execution with run status polling

### New API groups

- `GET /api/v1/job-applier/setup/status`
- `PUT /api/v1/job-applier/setup/profile`
- `GET|PUT|DELETE /api/v1/job-applier/credentials`
- `POST /api/v1/job-applier/credentials/validate`
- `POST /api/v1/job-applier/pipeline/runs`
- `GET /api/v1/job-applier/pipeline/runs`
- `GET /api/v1/job-applier/pipeline/runs/{run_id}`
- `GET /api/v1/job-applier/pipeline/runs/{run_id}/events`
- `POST /api/v1/job-applier/pipeline/runs/retry`
- `POST /api/v1/job-applier/pipeline/jobs/reset-failed`
- `GET /api/v1/job-applier/jobs`

### Local verification flow

1. Configure env variables in `.env` (minimum: `DATABASE_URL`, `DATABASE_NAME`, `SECRET_KEY`).
2. Start backend.
3. Create user and login through auth endpoints.
4. Save setup profile at `PUT /api/v1/job-applier/setup/profile`.
5. Add provider key via `PUT /api/v1/job-applier/credentials`.
6. Run dry-run pipeline via `POST /api/v1/job-applier/pipeline/runs` with `dry_run=true`.
7. Run full pipeline and poll:
   - `GET /api/v1/job-applier/pipeline/runs`
   - `GET /api/v1/job-applier/pipeline/runs/{run_id}/events`
8. Query results with `GET /api/v1/job-applier/jobs`.

### Run tests

```bash
pytest
```
