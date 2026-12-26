#!/usr/bin/env python3
"""Build and smoke-test a disposable, unpublished Compose project."""
import json
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def isolated_config(config, project):
    if set(config.get("services", {})) != {"api", "worker", "db"}:
        raise ValueError("Unexpected Compose services.")
    if set(config.get("volumes", {})) != {"studio_pgdata"}:
        raise ValueError("Unexpected Compose volumes.")
    if any(v.get("external") for v in config.get("volumes", {}).values()):
        raise ValueError("External volumes are not permitted.")
    if any(n.get("external") for n in config.get("networks", {}).values()):
        raise ValueError("External networks are not permitted.")
    config["name"] = project
    config["volumes"] = {"studio_pgdata": {}}
    config["networks"] = {"default": {}}
    services = config["services"]
    for service in services.values():
        if service.get("container_name") or service.get("network_mode") or service.get("privileged"):
            raise ValueError("Unsafe Compose service configuration.")
        for volume in service.get("volumes", []):
            if volume.get("type") != "volume" or volume.get("source") != "studio_pgdata":
                raise ValueError("Only the isolated database volume is permitted.")
        service.pop("ports", None)
    services["db"]["environment"]["POSTGRES_DB"] = "reconcilex_deploycheck"
    services["db"]["healthcheck"]["test"] = ["CMD-SHELL", "pg_isready -U reconcile -d reconcilex_deploycheck"]
    for name in ("api", "worker"):
        services[name]["image"] = project + ":local"
        services[name]["environment"]["DATABASE_URL"] = (
            "postgresql+psycopg://reconcile:reconcilex_local_only@db:5432/reconcilex_deploycheck")
    services["api"]["environment"]["RECON_DEPLOYMENT_SMOKE"] = "1"
    return config


def main():
    if not shutil.which("docker"):
        raise SystemExit("Docker is required. Start Docker Desktop and run this command again.")
    project = "rx-verify-" + uuid.uuid4().hex
    raw = subprocess.check_output(["docker", "compose", "-p", project, "-f", str(ROOT / "compose.yaml"),
                                   "config", "--format", "json"], cwd=ROOT, text=True)
    config = isolated_config(json.loads(raw), project)
    with tempfile.TemporaryDirectory(prefix="rx-compose-") as temp:
        file = Path(temp) / "compose.json"
        file.write_text(json.dumps(config))
        cmd = ["docker", "compose", "-p", project, "-f", str(file)]
        try:
            subprocess.run([*cmd, "up", "--build", "--wait", "--wait-timeout", "240"], cwd=ROOT, check=True)
            subprocess.run([*cmd, "exec", "-T", "api", "python", "-m", "tools.deployment_smoke"],
                           cwd=ROOT, check=True)
        finally:
            # This file contains only the uniquely named project and its new volume.
            subprocess.run([*cmd, "down", "--volumes", "--remove-orphans"], cwd=ROOT, check=True)
            subprocess.run(["docker", "image", "rm", project + ":local"], cwd=ROOT, check=False)
    print("PASS isolated Compose deployment verification")


if __name__ == "__main__":
    main()
