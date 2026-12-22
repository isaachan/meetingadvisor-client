"""Rerun a manually dispatched GUI release only when GitHub never assigned a runner."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

REPO = os.environ.get('GITHUB_REPOSITORY', '')
WORKFLOW = 'gui-release.yml'


def run_gh(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(['gh', *args], check=False, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {result.stderr.strip()}")
    return result


def current_version() -> str:
    with Path('gui/pyproject.toml').open('rb') as handle:
        return str(tomllib.load(handle)['project']['version'])


def release_exists(version: str) -> bool:
    result = run_gh('release', 'view', f'gui-v{version}', '--repo', REPO, check=False)
    return result.returncode == 0


def version_at(sha: str, cache: dict[str, str]) -> str:
    if sha not in cache:
        raw = run_gh(
            'api', f'repos/{REPO}/contents/gui/pyproject.toml?ref={sha}',
            '--jq', '.content').stdout
        content = base64.b64decode(''.join(raw.split())).decode('utf-8')
        cache[sha] = str(tomllib.loads(content)['project']['version'])
    return cache[sha]


def is_starved(job: dict) -> bool:
    return (
        job.get('conclusion') == 'cancelled'
        and int(job.get('runner_id') or 0) == 0
        and not job.get('steps')
        and str(job.get('name', '')).startswith('build (macos-')
    )


def jobs_for(run_id: int) -> list[dict]:
    raw = run_gh(
        'api', f'repos/{REPO}/actions/runs/{run_id}/jobs?per_page=100').stdout
    return list(json.loads(raw).get('jobs') or [])


def retryable(jobs: list[dict]) -> bool:
    if not any(is_starved(job) for job in jobs):
        return False
    blocking = [
        job for job in jobs
        if job.get('conclusion') not in ('success', 'skipped', None)
        and not is_starved(job)
    ]
    return not blocking


def main() -> int:
    dry_run = '--dry-run' in sys.argv[1:]
    if not REPO:
        print('GITHUB_REPOSITORY is required', file=sys.stderr)
        return 2
    version = current_version()
    if release_exists(version):
        print(f'gui-v{version} already released; nothing to retry')
        return 0
    output = run_gh(
        'run', 'list', '--repo', REPO, '--workflow', WORKFLOW,
        '--event', 'workflow_dispatch', '--branch', 'main', '--limit', '50',
        '--json', 'databaseId,status,conclusion,headSha,createdAt').stdout
    runs = sorted(json.loads(output),
                  key=lambda row: row.get('createdAt', ''), reverse=True)
    cache: dict[str, str] = {}
    for run in runs:
        if version_at(run['headSha'], cache) != version:
            continue
        run_id = run['databaseId']
        if run.get('status') != 'completed':
            print(f'GUI release run {run_id} for {version} is still '
                  f'{run.get("status")}; waiting')
            return 0
        if run.get('conclusion') != 'failure':
            print(f'latest GUI release run {run_id} for {version} is '
                  f'{run.get("conclusion")}; not retrying')
            return 0
        jobs = jobs_for(run_id)
        if not retryable(jobs):
            details = ', '.join(
                f'{job.get("name")}={job.get("conclusion")}:{job.get("runner_id")}'
                for job in jobs)
            print(f'GUI release run {run_id} failed outside runner acquisition; '
                  f'not retrying: {details}')
            return 0
        if dry_run:
            print(f'would rerun failed jobs for GUI release run {run_id} '
                  f'(version {version})')
            return 0
        print(f'rerunning runner-starved GUI release run {run_id} for {version}')
        run_gh('run', 'rerun', str(run_id), '--repo', REPO, '--failed')
        return 0
    print(f'no manually dispatched GUI release run found for {version}; '
          'waiting for a human dispatch')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
