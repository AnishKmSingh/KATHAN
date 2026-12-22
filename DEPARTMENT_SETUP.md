# KATHAN department setup

Run commands from the KATHAN folder. Keep the existing Docker volume and .env. The backend startup applies the Alembic migration. For an already running development instance, use `docker compose exec backend alembic upgrade head`.

## First supervisor

1. Sign in and open My Department, or enter a posting during sign-up. Use the official station, state, district and department. Confirm the email code for a new account.
2. A trusted server administrator checks the name, investigator ID, email and posting against the official roster. Replace EXAMPLE-01 below with the confirmed ID. Review the displayed details before entering the ID again.

```powershell
docker compose exec backend python -m app.manage_supervisor grant EXAMPLE-01
```

3. Refresh the browser. The supervisor now sees My Department with staff counts, verification requests and a case selector. To remove supervisor privileges, use the same command with `revoke`. It keeps the verified posting and existing case memberships.
4. For the next unit, enter the new posting manually and repeat the verification procedure. Each supervisor manages one station and department combination. A designation alone confers no permissions.

## Verify a worker

The worker selects a registered unit during signup. The public picker includes only the state, district, station and department. Existing users can submit a posting in My Department. Sign-in works by password or email code. New registrations start with no cases.

Compare the request against the staff roster. Verify it, request a correction or reject it with a reason. A worker can resubmit after correction or rejection. The directory shows the supervisor and other verified and pending workers. Workload counts exclude archived cases and the training case.

## Assign a case

Create a case or select one you own in My Department. Select Viewer, Analyst or Editor for a verified worker and confirm. To change a role use the same selector. The Access tab also supports removing access. A supervisor cannot manage a case solely by supervising its owner. Existing accounts without postings retain their prior workflow with each other. When moving to departmental assignment, onboard the owner and the worker into the same unit.

## Two devices

Use the same HTTPS application address on each device. The development address localhost refers to the device you are using. Development Docker ports are private to the host. For a second computer with authorised SSH access to the development host, a private tunnel can forward the frontend and its API proxy without exposing PostgreSQL. Replace the placeholders with the authorised SSH account and host.

```sh
ssh -N -L 127.0.0.1:5173:127.0.0.1:5173 account@host
```

While connected, open http://127.0.0.1:5173 on the second computer. This requires an existing SSH service. For an online installation, follow the production HTTPS instructions in README.md. Production Compose uses a separate database by default. Starting another Compose project will not share existing data.

Register a worker on one device and sign in on the other with the same ID. Verify My Department and assigned cases. A different user must register separately. The backend records sign-ins and last login time. It does not collect hardware identifiers. Refresh a stale list or open the notification. Account status refreshes on focus and every minute.

The existing users table stores the profile, posting, posting_status, department, is_supervisor and last_login_at. Memberships use case_members. Staff messages use staff_notices. Avoid exporting passwords or authentication tokens.
