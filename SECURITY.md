# Security scope

ReconcileX Studio is a local portfolio prototype. The API requires local accounts by default and enforces role-based access. The application has a single workspace and does not provide tenant isolation, SSO or MFA. Keep the Compose port bound to loopback and use synthetic data only. Do not expose the service to the internet.

The included database password is for local development. Keep database dumps, real transaction data, credentials and environment files out of Git. Review changes and dependency updates before running them.

If you find a security issue, avoid posting sensitive details publicly. Contact the repository owner privately through an available contact method.

Sessions use HttpOnly, SameSite=Strict cookies. Local HTTP uses non-Secure cookies by default. For any separately reviewed HTTPS deployment, enable RECON_SECURE_COOKIE=true and configure trusted hosts. The Compose configuration requires authentication. The explicit disabled mode exists for isolated development tests only. Failed logins are throttled to five attempts per username and 20 per client address in a five-minute window; this is defense in depth, not a substitute for managed identity or internet-facing protections.

The API bounds request bodies before parsing. Compose runs the API and worker as a non-root user with read-only root filesystems, dropped capabilities and no-new-privileges. Temporary upload storage is limited. The API ignores forwarded headers in the supplied container configuration. These controls still require independent review before any public deployment.

The MIT license covers original project code and documentation only. Third-party datasets, images and dependencies remain subject to their own licenses and attribution requirements. See the README before redistributing included fixtures.
