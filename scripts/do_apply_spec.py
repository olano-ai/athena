"""Apply infra/do/app.<env>.yaml to its App Platform app, keeping secrets already set.

App Platform stores SECRET variables encrypted. The spec in the repository never holds their values,
so before updating the app this script copies the current encrypted value of each SECRET variable
into the spec it sends. A SECRET with no value anywhere stays unset (the console is where the owner
sets it).

Usage (needs DIGITALOCEAN_ACCESS_TOKEN):
    uv run --with pyyaml python scripts/do_apply_spec.py infra/do/app.dev.yaml           # dry run: validate and show cost
    uv run --with pyyaml python scripts/do_apply_spec.py infra/do/app.dev.yaml --apply   # update the app

    --generate backend.ATHENA_SECRETS_KEY   fill that SECRET with 32 random bytes (url-safe base64)
                                            if it has no value yet; the value is never printed
    --set backend.ATHENA_X=ENV_NAME         fill that SECRET from the local environment variable ENV_NAME
                                            (replacing any value); the value is never printed
"""

import base64
import json
import os
import sys
import urllib.request
from typing import Any

import yaml

API = "https://api.digitalocean.com/v2"


def call(method: str, path: str, body: Any = None) -> Any:
    req = urllib.request.Request(
        API + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['DIGITALOCEAN_ACCESS_TOKEN']}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req) as res:
        return json.load(res)


def components(spec: dict[str, Any]) -> list[dict[str, Any]]:
    kinds = ("services", "workers", "jobs", "static_sites", "functions")
    return [c for k in kinds for c in spec.get(k, [])]


def keep_secrets(new: dict[str, Any], current: dict[str, Any]) -> list[str]:
    existing = {
        (c["name"], e["key"]): e["value"]
        for c in components(current)
        for e in c.get("envs", [])
        if e.get("type") == "SECRET" and e.get("value")
    }
    unset = []
    for c in components(new):
        for e in c.get("envs", []):
            if e.get("type") == "SECRET" and not e.get("value"):
                value = existing.get((c["name"], e["key"]))
                if value:
                    e["value"] = value
                else:
                    unset.append(f"{c['name']}.{e['key']}")
    return unset


def generate(spec: dict[str, Any], target: str) -> bool:
    """Give an unset SECRET a random value. Returns True if it generated one."""
    component, key = target.split(".", 1)
    for c in components(spec):
        if c["name"] != component:
            continue
        for e in c.get("envs", []):
            if e["key"] == key and e.get("type") == "SECRET":
                if e.get("value"):
                    return False
                e["value"] = base64.urlsafe_b64encode(os.urandom(32)).decode()
                return True
    raise SystemExit(f"{target}: no such SECRET variable in the spec")


def set_secret(spec: dict[str, Any], target: str, value: str) -> None:
    component, key = target.split(".", 1)
    for c in components(spec):
        if c["name"] == component:
            for e in c.get("envs", []):
                if e["key"] == key and e.get("type") == "SECRET":
                    e["value"] = value
                    return
    raise SystemExit(f"{target}: no such SECRET variable in the spec")


def main() -> None:
    path, apply = sys.argv[1], "--apply" in sys.argv
    targets = [sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--generate"]
    settings = [sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--set"]
    with open(path) as f:
        spec = yaml.safe_load(f)
    apps = call("GET", "/apps?per_page=200")["apps"]
    app = next(a for a in apps if a["spec"]["name"] == spec["name"])
    unset = keep_secrets(spec, app["spec"])
    for item in settings:
        target, env_name = item.split("=", 1)
        value = os.environ.get(env_name, "")
        if not value:
            raise SystemExit(f"--set {target}: the environment variable {env_name} is empty")
        set_secret(spec, target, value)
        if target in unset:
            unset.remove(target)
        print(f"  set {target} from ${env_name} (not shown)")
    for target in targets:
        if generate(spec, target):
            unset.remove(target)
            print(f"  generated a value for {target} (not shown)")
    proposal = call("POST", "/apps/propose", {"spec": spec, "app_id": app["id"]})
    print(f"app {spec['name']} ({app['id']}): valid spec, about ${proposal['app_cost']}/month")
    for name in unset:
        print(f"  secret not set yet: {name}")
    if apply:
        result = call("PUT", f"/apps/{app['id']}", {"spec": spec})
        print("updated; deployment", (result["app"].get("pending_deployment") or {}).get("id", "queued"))


if __name__ == "__main__":
    main()
