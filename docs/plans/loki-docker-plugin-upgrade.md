# Upgrade the Loki Docker log plugin

Status: done (2026-12-20). Both hosts run 3.7.11-amd64. "Situation" below describes the state before.

## Situation

| Host | Pinned in the repo | Actually installed | Containers logging through it |
|---|---|---|---|
| docker_vm (Docker 29.4.3) | 3.7.11-amd64 | 3.7.2-amd64 | 45 of 45 |
| NAS (Docker 24.0.2) | 3.7.11-amd64 | `latest`, version unknown | 3 of 3 (technitium-dns, cadvisor, portainer-agent) |

pyinfra's `docker.plugin` only checks whether a plugin with that alias exists and is enabled. It
never compares versions, so merged Renovate bumps of the plugin have had no effect, and a deploy
reports "no change".

Upgrading means disabling the plugin, replacing it, enabling it, and restarting Docker (Grafana's
documented procedure). Docker's `live-restore` is off on both hosts, so every container restarts.
All of them have restart policy `unless-stopped` and should come back on their own.

## Step 1: code changes

1. **Custom operation `operations/docker_plugin.py`** (with harness cases, per CLAUDE.md). It reads
   the built-in `DockerPlugin` fact and compares `PluginReference` with the pinned tag:
   - not installed: `docker plugin install <ref> --alias loki --grant-all-permissions`
   - different version:
     - `docker plugin disable loki --force`
     - `docker plugin upgrade loki <ref> --grant-all-permissions --skip-remote-check`
     - `docker plugin enable loki`
   - same version and enabled: no-op

   `--skip-remote-check` is required: without it Docker asks for confirmation when the tag changes.
   If the upgrade fails (a failed download, for example), the old plugin must be enabled again.
2. **Use it in both places**: `deploys/docker_vm/monitoring/__init__.py` and
   `deploys/nas/docker/__init__.py`.
3. **Restart Docker when the plugin changed**:
   - docker_vm: extend the existing `_if` on the restart to cover the plugin as well as daemon.json.
   - NAS: there is no restart step today. Add `synopkg restart ContainerManager`, only when the
     plugin changed.
4. **Backup-age alert**: change `for: 0s` to `for: 15m` in `backup-age.yaml.j2`. With
   `noDataState: Alerting`, any Docker restart or VM reboot can otherwise send a false Pushover
   alarm. Real alarms arrive 15 minutes later, which is irrelevant at a 30-hour threshold.

Consequence to accept: a future plugin bump restarts every container on the next full deploy.

## Step 2: NAS first

Only three containers, so it is the smaller test. Its Technitium is the secondary resolver; the
primary on docker_vm keeps answering.

1. Check that the primary (192.168.50.30) resolves.
2. Deploy the NAS Docker setup. `dockerd.json` is also rewritten: Synology reformatted it, and the
   dry run shows the same settings in a different layout.
3. Verify: plugin reference is 3.7.11, 3 containers running, 192.168.1.210 resolves, Prometheus'
   `cadvisor-nas` target is up, and new NAS logs arrive in Loki.

Stop here if anything is wrong. docker_vm is still untouched.

## Step 3: docker_vm

Expected impact: every web app, Authelia, Git, the tunnel and the primary DNS are offline for a few
minutes. Avoid the 02:00 backup.

1. Check that the secondary resolver (192.168.1.210) resolves, and record a baseline: container
   list, the status of all proxied sites, Prometheus targets.
2. Deploy the alert change first, so it is active before the restart.
3. Stop the Anytype sync bundle and its MongoDB cleanly, so the Docker restart can't cut MongoDB
   off during shutdown. Containers stopped by hand stay stopped after a Docker restart.
4. Deploy the plugin step. Docker restarts.
5. Start MongoDB, then the sync bundle.
6. Verify against the baseline: plugin reference is 3.7.11, 45 containers running, all sites respond
   as before, both resolvers answer, 4 tunnel connections, NFS mounts present in the media apps, and
   new logs arriving from every container.

No data backups are needed: the plugin holds no data, and no app changes version.

## Rollback

Put the old tag back in the code and deploy again: `3.7.2-amd64` on docker_vm. The NAS's exact old
version is unknown, so use `3.7.2-amd64` there too.

If the plugin won't start at all, containers can't start either. In that case, temporarily remove
`log-driver` and `log-opts` from the daemon config and restart Docker. Existing containers keep the
driver they were created with, so they must be recreated (`docker compose up -d --force-recreate`)
before they will run without it.
