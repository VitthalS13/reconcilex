# Phase 5 access control

Studio requires a local account by default. The Compose API listens on loopback. Create accounts from a trusted terminal using `docker compose exec api python -m recon.auth_cli create-user NAME --role ROLE`. Passwords are prompted without echo and must contain 12–128 characters.

| Role | Permissions |
| --- | --- |
| viewer | Read workspace, results, evidence and audit history |
| analyst | Read, import, queue runs, start and propose investigations, assign cases |
| reviewer | Read, review results, approve or return proposals, reopen or link cases, request automatic approval |
| admin | Both analyst and reviewer permissions |

Accounts are managed from the container terminal. Examples for an existing account named analyst

```bash
docker compose exec api python -m recon.auth_cli list-users
docker compose exec api python -m recon.auth_cli reset-password analyst
docker compose exec api python -m recon.auth_cli revoke-sessions analyst
docker compose exec api python -m recon.auth_cli disable-user analyst
docker compose exec api python -m recon.auth_cli enable-user analyst
docker compose exec api python -m recon.auth_cli set-role analyst --role viewer
```

Password reset, role changes, enabling and disabling an account revoke its sessions. A disabled account cannot sign in. Account creation, password resets, revocations, sign-ins and sign-outs produce audit events. The CLI records the actor as local administrator, since access to the container is the administrative boundary.

Sessions expire after eight hours. The browser receives an HttpOnly, SameSite=Strict cookie and sends a CSRF token with write requests. Passwords use salted PBKDF2-SHA256. Repeated failed login attempts are throttled. API writes enforce roles and bind actor names to the signed-in account. Independent case approval requires a different account from the proposer.

The upgrade retains existing records. Earlier actor names were entered manually and cannot be retroactively authenticated. Existing assigned cases may need reassignment to an active analyst account. Review old proposals with that limitation in mind.

This is a single-workspace development feature. It has no tenant isolation, SSO, MFA, password recovery service or tamper-proof audit store. Keep the service on localhost with synthetic data. For an independently reviewed HTTPS deployment, enable `RECON_SECURE_COOKIE=true` and configure trusted hosts via `RECON_ALLOWED_HOSTS` in the API environment. The supplied Compose file is for loopback use only. The Compose configuration requires authentication. The explicit disabled mode is reserved for isolated legacy tests.
