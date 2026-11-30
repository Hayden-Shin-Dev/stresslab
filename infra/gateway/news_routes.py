"""Add the authenticated scenario-news routes to the existing APIM API.

Dry run by default. The operation inherits the current API policy, including
the gateway key and SWA principal handling; unrelated routes are untouched.
"""

from __future__ import annotations

import argparse
import shutil

import dart_routes as routes
import deploy as d

OPERATIONS = (
    ("news-latest", "Scenario Latest News", "GET", "/news/latest"),
    ("news-preview", "Scenario News Preview", "POST", "/news/preview"),
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--expected-image", help="Exact current ready common API image")
    args = parser.parse_args()
    if args.apply and not args.expected_image:
        parser.error("--apply requires --expected-image")
    if not shutil.which("az"):
        parser.error("Azure CLI is required")
    common, debate_base = routes._check_target()
    if args.apply:
        routes._check_common_ready(common, args.expected_image)
    operations = routes._operations()
    by_id = {item["id"].rsplit("/", 1)[-1]: item for item in operations}
    for operation_id, title, method, path in OPERATIONS:
        matches = [item for item in operations
                   if item.get("properties", {}).get("method", "").upper() == method
                   and item.get("properties", {}).get("urlTemplate", "").split("?", 1)[0] == path]
        if len(matches) > 1:
            raise RuntimeError(f"Multiple {method} {path} operations found")
        if matches:
            actual_id = matches[0]["id"].rsplit("/", 1)[-1]
            policy = routes._policy(routes.API + f"/operations/{actual_id}/policies/policy")
            if routes.policy_kind(policy, debate_base) != "inherited":
                raise RuntimeError(f"{method} {path} has unexpected policy")
            print(f"{method} {path}: already correct")
            continue
        if operation_id in by_id:
            raise RuntimeError(f"Operation ID {operation_id} belongs to another route")
        print(f"{method} {path}: create operation with inherited API policy")
        if not args.apply:
            continue
        d.call(routes.API + "/operations/" + operation_id, routes.VERSION, "PUT", {"properties": {
            "displayName": title, "method": method, "urlTemplate": path,
            "templateParameters": [], "responses": [],
        }})


if __name__ == "__main__":
    main()
