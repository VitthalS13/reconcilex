# Private release checklist

Keep the repository private. Publishing publicly requires a separate decision.

## Before pushing

1. Run the checks in the README. On a Mac with Docker Desktop, also run `python3 tools/verify_deployment.py` and the isolated PostgreSQL checks.
2. Review the tracked files and history for credentials, database dumps and real transaction data. Preserve the dataset attribution and license notices.
3. Confirm the destination using the signed-in GitHub CLI. Replace the example only if the intended repository differs.

```bash
gh repo view VitthalS13/reconcilex-studio --json nameWithOwner,visibility
git remote -v
git status --short
git log -5 --oneline
```

Continue only when the destination is the intended repository and visibility is `PRIVATE`. If it is public or cannot be verified, stop and choose a private destination. Do not change visibility as part of this release.

## Push an existing repository

Fetch and inspect the remote branch first. Resolve any divergence before pushing. Never force-push as part of this procedure.

```bash
git fetch origin
git log --oneline --left-right origin/main...main
git push -u origin main
gh repo view VitthalS13/reconcilex-studio --json visibility
gh run list --workflow verify.yml --limit 5
```

Check **Verify Studio** in Actions for the pushed commit. The workflow runs fixture, UI, Python, PostgreSQL and isolated Compose checks. Keep the release private and resolve any failures.

This is a localhost prototype. Public hosting would require further work on secrets, migrations, monitoring and independent security testing.
