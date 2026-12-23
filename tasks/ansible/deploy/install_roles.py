#!/usr/bin/env python3
"""Install the Ansible roles whose upstream revision changed.

Cached roles are reused for ROLE_CACHE_MAX_AGE_SECONDS. When a refresh is
due, git-sourced roles are compared by their upstream revision and Galaxy
roles by their requested version, so only changed, new, or missing roles are
downloaded again.
"""

import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import yaml


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--requirements", required=True)
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--max-age", type=int, default=86400)
    args = parser.parse_args()

    requirements_path = Path(args.requirements)
    cache_dir = Path(args.cache_dir)
    roles_dir = cache_dir / "roles"
    stamp_path = cache_dir / "roles.stamp"
    state_path = cache_dir / "roles.state.json"

    now = int(time.time())
    requirements_checksum = sha256(requirements_path)
    previous = read_stamp(stamp_path)

    if args.max_age > 0 and previous is not None:
        checksum, refreshed_at = previous
        age = now - refreshed_at
        if checksum == requirements_checksum and 0 <= age < args.max_age:
            print(f"Using cached Ansible roles (refreshed {age}s ago)", flush=True)
            return 0

    ttl_expired = (
        args.max_age <= 0
        or previous is None
        or now < previous[1]
        or now - previous[1] >= args.max_age
    )
    state = read_state(state_path)
    requirements = yaml.safe_load(requirements_path.read_text()) or {}
    entries = requirements.get("roles") or []

    roles_dir.mkdir(parents=True, exist_ok=True)

    to_install = []
    new_state = {}
    for raw_entry in entries:
        entry = normalize_entry(raw_entry)
        name = role_name(entry)
        fingerprint, needs_install = evaluate_role(
            entry, name, roles_dir, state, ttl_expired, now
        )
        new_state[name] = fingerprint
        if needs_install:
            to_install.append(entry)

    if to_install:
        names = ", ".join(role_name(entry) for entry in to_install)
        print(f"Installing changed Ansible roles: {names}", flush=True)
        install_roles(to_install, roles_dir)
    else:
        print("All Ansible roles are up to date", flush=True)

    write_state(state_path, new_state)
    refreshed_at = now if ttl_expired or previous is None else previous[1]
    write_stamp(stamp_path, requirements_checksum, refreshed_at)
    return 0


def normalize_entry(raw_entry):
    if isinstance(raw_entry, str):
        return {"src": raw_entry}
    if not isinstance(raw_entry, dict) or "src" not in raw_entry:
        raise ValueError(f"Unsupported role requirement: {raw_entry!r}")
    return dict(raw_entry)


def role_name(entry):
    if entry.get("name"):
        return str(entry["name"])
    src = str(entry["src"])
    if is_git_url(src):
        return Path(src.rstrip("/")).name.removesuffix(".git")
    return src


def is_git_url(src):
    return "://" in src or src.startswith("git@")


def evaluate_role(entry, name, roles_dir, state, ttl_expired, now):
    installed = (roles_dir / name).is_dir()
    previous = state.get(name)
    src = str(entry["src"])
    version = "" if entry.get("version") is None else str(entry["version"])

    if is_git_url(src):
        revision = git_revision(src, version)
        if revision is None:
            # Never freeze a role just because its remote could not be
            # resolved; retry the install and try again next time.
            fingerprint = f"git-unresolved:{src}@{version}"
            return fingerprint, True
        fingerprint = f"git:{src}@{version}:{revision}"
        return fingerprint, (not installed) or previous != fingerprint

    if version:
        fingerprint = f"galaxy-version:{version}"
        return fingerprint, (not installed) or previous != fingerprint

    # An unpinned Galaxy role tracks the latest release, which cannot be
    # checked cheaply, so refresh it only when the TTL expires.
    fingerprint = "galaxy-latest"
    return fingerprint, (not installed) or ttl_expired or previous != fingerprint


def git_revision(src, version):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if version:
        command = [
            "git",
            "ls-remote",
            "--refs",
            src,
            f"refs/heads/{version}",
            f"refs/tags/{version}",
        ]
    else:
        command = ["git", "ls-remote", src, "HEAD"]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            return parts[0]
    return None


def install_roles(entries, roles_dir):
    with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as handle:
        yaml.safe_dump({"roles": entries}, handle, sort_keys=False)
        temporary_requirements = handle.name
    try:
        subprocess.run(
            [
                "ansible-galaxy",
                "install",
                "--roles-path",
                str(roles_dir),
                "--role-file",
                temporary_requirements,
                "--force",
            ],
            check=True,
        )
    finally:
        os.unlink(temporary_requirements)


def sha256(path):
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_stamp(path):
    try:
        lines = path.read_text().splitlines()
        if len(lines) >= 2:
            return lines[0].strip(), int(lines[1].strip())
    except (OSError, ValueError):
        pass
    return None


def write_stamp(path, checksum, refreshed_at):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(f"{checksum}\n{refreshed_at}\n")
    temporary.replace(path)


def read_state(path):
    try:
        state = json.loads(path.read_text())
        if isinstance(state, dict):
            return state
    except (OSError, ValueError):
        pass
    return {}


def write_state(path, state):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    temporary.replace(path)


if __name__ == "__main__":
    raise SystemExit(main())
