#!/usr/bin/env python3
# The FreeBSD host SDK (bootstrap) for the freebsd/ci workflow.
#
# DEPS pins the host SDK the build runs (sdk_tag), as an upstream commit
# (git_revision:) or a tagged version (version:). The bootstraps are FreeBSD
# builds of the Dart SDK, published as prereleases on this repository with
# tags freebsd-ci-bootstrap-*; each one's release notes name the upstream
# commit it was built from ("Upstream commit: <sha>"). A bootstrap can host
# a pin if its commit is at least as new as the pin's. (Dev tags sit on a
# branch of their own, so this compares commit dates, not ancestry.)
#
#   bootstrap.py pick <DEPS>   choose a bootstrap; writes url, sha256, name,
#                              upstream, stale, age_days to $GITHUB_OUTPUT
#   bootstrap.py prune <DEPS>  delete all but the one pick chooses and the
#                              newest (none if no bootstrap is new enough)
#
# "stale" means no bootstrap is new enough: the newest one is used, and the
# workflow publishes the SDK it builds as the next bootstrap.
import datetime
import json
import os
import re
import sys
import urllib.request

API = 'https://api.github.com'
UPSTREAM = 'dart-lang/sdk'
PREFIX = 'freebsd-ci-bootstrap-'


def api(path, method='GET'):
    req = urllib.request.Request(API + path, method=method)
    req.add_header('Accept', 'application/vnd.github+json')
    token = os.environ.get('GH_TOKEN')
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
    return json.loads(body) if body else None


_dates = {}


def commit_date(sha):
    if sha not in _dates:
        c = api(f'/repos/{UPSTREAM}/commits/{sha}')
        _dates[sha] = datetime.datetime.fromisoformat(
            c['commit']['committer']['date'].replace('Z', '+00:00'))
    return _dates[sha]


def pin(deps_path):
    """The upstream commit DEPS pins as the host SDK."""
    deps = open(deps_path, encoding='utf-8').read()
    m = re.search(r'"sdk_tag":\s*"([^"]+)"', deps)
    if not m:
        raise SystemExit(f'{deps_path}: no sdk_tag')
    value = m.group(1)
    if value.startswith('git_revision:'):
        return value[len('git_revision:'):]
    if value.startswith('version:'):
        ref = api(f'/repos/{UPSTREAM}/git/ref/tags/{value[len("version:"):]}')
        obj = ref['object']
        if obj['type'] == 'tag':
            obj = api(f'/repos/{UPSTREAM}/git/tags/{obj["sha"]}')['object']
        return obj['sha']
    raise SystemExit(f'unknown sdk_tag form {value}')


def bootstraps():
    """The bootstraps, oldest upstream commit first."""
    repo = os.environ['GITHUB_REPOSITORY']
    out, page = [], 1
    while True:
        data = api(f'/repos/{repo}/releases?per_page=100&page={page}')
        if not data:
            break
        for r in data:
            if r['draft'] or not r['tag_name'].startswith(PREFIX):
                continue
            m = re.search(r'Upstream commit: ([0-9a-f]{40})', r['body'] or '')
            assets = [a for a in r['assets']
                      if a['name'].endswith('-freebsd15-amd64.tar.xz')]
            if not m or len(assets) != 1:
                print(f'skipping {r["tag_name"]}: no upstream commit or SDK',
                      file=sys.stderr)
                continue
            out.append({'id': r['id'], 'tag': r['tag_name'],
                        'upstream': m.group(1),
                        'date': commit_date(m.group(1)),
                        'url': assets[0]['browser_download_url'],
                        'name': assets[0]['name'],
                        'sha256': assets[0]['digest'].split(':', 1)[1]})
        page += 1
    return sorted(out, key=lambda b: b['date'])


def output(**kw):
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as f:
        for k, v in kw.items():
            print(f'{k}={v}')
            f.write(f'{k}={v}\n')


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ('pick', 'prune'):
        raise SystemExit(__doc__ or 'usage: bootstrap.py pick|prune <DEPS>')
    p = pin(sys.argv[2])
    p_date = commit_date(p)
    have = bootstraps()
    if not have:
        raise SystemExit('no bootstraps published')
    fit = [b for b in have if b['date'] >= p_date]
    print(f'pin: {p} ({p_date:%Y-%m-%d})')
    if sys.argv[1] == 'prune':
        if not fit:
            print('no bootstrap is new enough for the pin; keeping them all')
            return
        # Keep the one pick chooses (the oldest new enough) and the newest:
        # those older than the pin can't host it, and pick never chooses
        # the ones in between.
        repo = os.environ['GITHUB_REPOSITORY']
        keep = {fit[0]['id'], fit[-1]['id']}
        for b in have:
            if b['id'] not in keep:
                print(f'deleting {b["tag"]} ({b["date"]:%Y-%m-%d})')
                api(f'/repos/{repo}/releases/{b["id"]}', 'DELETE')
                api(f'/repos/{repo}/git/refs/tags/{b["tag"]}', 'DELETE')
        return
    chosen = fit[0] if fit else have[-1]
    now = datetime.datetime.now(datetime.timezone.utc)
    output(url=chosen['url'], sha256=chosen['sha256'], name=chosen['name'],
           upstream=chosen['upstream'], stale='false' if fit else 'true',
           age_days=(now - have[-1]['date']).days)


if __name__ == '__main__':
    main()
