from deploys.common.docker_compose.models import ComposeApp, BindMount, NamedVolume, NfsVolume, TemplateFile
from group_data.all import nas_ip
from group_data.docker_vm import docker_volumes_base

DOCKER_SOCKET = BindMount(source="/var/run/docker.sock", mount_path="/var/run/docker.sock")

# The whole media library lives on the NAS under /volume1/entertainment. The
# download clients (qbittorrent, sabnzbd) both mount that *root* at /data (not
# just their torrents/ / usenet/ subdirs) so they share one tree with the *arr
# stack and cross-directory hardlinks / instant moves work. Downloads land in
# per-client subdirs (qBittorrent -> /data/torrents, sabnzbd -> /data/usenet).
# It's a single external NFS volume shared across both compose projects
# (external volumes are global by name, pre-created once by the docker_compose
# helper) rather than each app inlining its own identical NfsVolume. Access is
# via a Synology ACL entry for the container's id (2000); see the templates'
# PUID/PGID note. NFS maps access by numeric id, so PUID/PGID must match the
# NAS folder's ownership -- not necessarily host.data.docker_uid/gid.
ENTERTAINMENT_NFS = NfsVolume(
    name="entertainment",
    mount_path="/data",
    server=nas_ip,
    path="/volume1/entertainment",
    external=True,
)

# Same external `entertainment` docker volume as above, mounted at /books for BookOrbit
# (external volumes are global by name; the helper dedupes creation, so this shares the
# one volume the download clients use). Mounting the whole share -- not just
# media/books -- means later book-type libraries (manga, audiobooks) under
# /volume1/entertainment/media/ need no new mount. BookOrbit's library dir is
# /books/media/books; LIBRARY_BROWSE_ROOT scopes the in-app picker to /books/media.
ENTERTAINMENT_NFS_BOOKS = NfsVolume(
    name="entertainment",
    mount_path="/books",
    server=nas_ip,
    path="/volume1/entertainment",
    external=True,
)

# RomM's ROM library: the `emulation` subtree of the NAS entertainment share, already laid out
# as RomM "Structure A" (roms/{platform}/, with the platform dirs named after RomM slugs).
# Deliberately NOT the shared ENTERTAINMENT_NFS volume above: that exports the share *root*,
# where RomM would find no roms/ dir, fall back to Structure B, and read media/, torrents/ and
# usenet/ as platform folders. Project-scoped (not external) like pinchflat-downloads, which
# mounts the media/youtube subdir of the same tree -- the NAS `dockervm` (uid 2000) ACL already
# covers this subtree, and the export is no_root_squash so the root-running container can write.
ROMM_LIBRARY_NFS = NfsVolume(
    name="romm-library",
    mount_path="/romm/library",
    server=nas_ip,
    path="/volume1/entertainment/media/emulation",
)

apps = [
    ComposeApp(
        name="homepage",
        image="ghcr.io/gethomepage/homepage",
        version="v2.10.0",
        domain="home.dv.zone",
        volumes=[
            # Config dir holds the rendered yaml below; bind-mounted so the
            # templates this deploy writes are what the container reads.
            BindMount(source="homepage", mount_path="/app/config"),
            # Read-only socket: homepage only discovers containers via labels.
            BindMount(source="/var/run/docker.sock", mount_path="/var/run/docker.sock", read_only=True),
        ],
        templates=[
            TemplateFile(src="homepage/settings.yaml", dest="homepage/settings.yaml"),
            TemplateFile(src="homepage/docker.yaml", dest="homepage/docker.yaml"),
            TemplateFile(src="homepage/services.yaml", dest="homepage/services.yaml"),
            TemplateFile(src="homepage/bookmarks.yaml", dest="homepage/bookmarks.yaml"),
        ],
    ),
    ComposeApp(
        name="dozzle",
        image="amir20/dozzle",
        version="v11.6.7",
        volumes=[
            DOCKER_SOCKET,
            # Required under oidc auth: Dozzle keeps its session-signing secret, each
            # session's ID token (for logout) and per-user settings in /data. Losing it only
            # signs everyone out and resets UI preferences, so a project-scoped volume is enough.
            NamedVolume(name="dozzle-data", mount_path="/data"),
        ],
    ),
    ComposeApp(
        name="whoami",
        image="traefik/whoami",
        version="v1.12.0",
    ),
    ComposeApp(
        name="miniflux",
        image="miniflux/miniflux",
        version="2.3.6",
        domain="rss.dv.zone",
    ),
    ComposeApp(
        name="forgejo",
        image="codeberg.org/forgejo/forgejo",
        # Stable, not LTS: supported to 2027-01-28, so v18 has to follow. The first
        # release of each year is the LTS; move to that one and stay on it.
        # Majors migrate the database one way: back up /data and the DB first.
        version="17.0.4",
        domain="git.dv.zone",
        volumes=[
            # Git repositories + LFS + gitea/conf/app.ini (SECRET_KEY,
            # INTERNAL_TOKEN, OAUTH2_JWT_SECRET, LFS_JWT_SECRET) -- the
            # highest-recovery-cost state in the homelab, so external=True keeps
            # `down -v` from ever wiping it.
            NamedVolume(name="forgejo-data", mount_path="/data", external=True),
        ],
    ),
    ComposeApp(
        name="qbittorrent",
        image="lscr.io/linuxserver/qbittorrent",
        version="5.2.2_v2.0.13-ls464",
        domain="torrent.dv.zone",
        volumes=[
            # Config: settings + per-torrent session/.fastresume data. High
            # recovery cost (losing it means re-adding every torrent and
            # force-rechecking), so external=True keeps `down -v` from wiping it.
            NamedVolume(name="qbittorrent-config", mount_path="/config", external=True),
            # Shared NAS media tree at /data (see ENTERTAINMENT_NFS above).
            # Downloads land in the torrents/ subdir (qBittorrent's
            # Session\DefaultSavePath is /data/torrents).
            ENTERTAINMENT_NFS,
        ],
    ),
    ComposeApp(
        name="sabnzbd",
        image="lscr.io/linuxserver/sabnzbd",
        version="5.0.4-ls261",
        domain="nzb.dv.zone",
        volumes=[
            # Config: sabnzbd.ini (servers, API key, categories, schedules) plus
            # the queue/history db. High recovery cost -- losing it means
            # re-adding every news server and losing queue/history -- so
            # external=True keeps `down -v` from wiping it.
            NamedVolume(name="sabnzbd-config", mount_path="/config", external=True),
            # Shared NAS media tree at /data (see ENTERTAINMENT_NFS above).
            # sabnzbd writes under the usenet/ subdir
            # (download_dir=/data/usenet/incomplete, complete_dir=/data/usenet/complete).
            ENTERTAINMENT_NFS,
        ],
    ),
    ComposeApp(
        name="portainer",
        # Enterprise Edition (free tier) -- matches the NAS instance so the
        # migrated /data volume (users, OIDC login config, EE license) stays valid.
        image="portainer/portainer-ee",
        version="2.45.6",
        domain="docker.dv.zone",
        volumes=[
            # Portainer's state: local admin user, OIDC login config, EE license,
            # environment/endpoint definitions, stacks. Non-trivial recovery cost,
            # so external=True keeps `down -v` from wiping it. Data is bridged
            # over from the NAS bind mount (/volume2/docker/portainer).
            NamedVolume(name="portainer-data", mount_path="/data", external=True),
            # Manages the local docker_vm daemon via the socket.
            DOCKER_SOCKET,
        ],
    ),
    ComposeApp(
        name="tautulli",
        image="tautulli/tautulli",
        version="v2.19.2",
        domain="tautulli.dv.zone",
        volumes=[
            # tautulli.db holds all Plex watch history + stats -- irreplaceable
            # historical data that can't be reconstructed -- so external=True
            # keeps `down -v` from wiping it. Config (config.ini) lives here too.
            NamedVolume(name="tautulli-config", mount_path="/config", external=True),
        ],
    ),
    ComposeApp(
        name="pinchflat",
        image="ghcr.io/kieraneglin/pinchflat",
        # Newest dated tag published to ghcr (later builds ship only as
        # :latest/:dev, which we don't pin to). Bump when a new vYYYY.M.D lands.
        version="v2025.6.6",
        domain="pinchflat.dv.zone",
        volumes=[
            # SQLite db (db/) tracking sources, per-video download history, and
            # settings. High recovery cost -- losing it re-adds every channel /
            # playlist and re-downloads everything -- so external=True keeps
            # `down -v` from wiping it. Bridged from the NAS
            # (/volume2/docker/pinchflat/config). Local volume (not NFS), so
            # SQLite WAL is fine here -- no JOURNAL_MODE override needed.
            NamedVolume(name="pinchflat-config", mount_path="/config", external=True),
            # The YouTube library lives on the NAS under
            # /volume1/entertainment/media/youtube -- a subdir of the same
            # entertainment tree qbittorrent/sabnzbd mount, so the existing
            # dockervm (uid 2000) ACL already covers it. Plex serves these files,
            # so pinchflat writes them as 2000:100 (see the template's `user:`).
            NfsVolume(
                name="pinchflat-downloads",
                mount_path="/downloads",
                server=nas_ip,
                path="/volume1/entertainment/media/youtube",
            ),
        ],
    ),
    ComposeApp(
        name="shelfmark",
        # Book search/request + downloader (github.com/calibrain/shelfmark).
        # Fresh stand-up replacing the NAS cwa-dl stack (superseded) -- no
        # config/state carried over. The full image bundles Cloudflare bypass
        # (USE_CF_BYPASS=true), so unlike cwa-dl there is no cloudflarebypass
        # sidecar. Pinned stable; project is frozen as of May 2026.
        image="ghcr.io/calibrain/shelfmark",
        version="v1.8.0",
        domain="shelfmark.dv.zone",
        volumes=[
            # App config + users + sources + the request queue + the OIDC
            # provider config (entered once in Shelfmark's UI, like CWA). Fresh
            # install, but non-trivial recovery cost, so external=True keeps
            # `down -v` from wiping it.
            NamedVolume(name="shelfmark-config", mount_path="/config", external=True),
            # Downloads land here (INGEST_DIR in the template) -- the SAME bind
            # BookOrbit's Book Dock watches (/srv/docker/volumes/bookorbit/ingest),
            # so completed books flow straight into BookOrbit's ingest (replacing
            # CWA). Reuses bookorbit's dir; the helper creates it idempotently.
            BindMount(source="bookorbit/ingest", mount_path="/ingest"),
            # Shared NAS media tree at /data (see ENTERTAINMENT_NFS above), at the
            # SAME path sabnzbd/qbittorrent use. The download clients report
            # completed paths as they see them (/data/usenet/complete/...), and
            # Shelfmark must open that exact path to pick the book up and move it
            # into /ingest -- so matching mounts means no Remote Path Mapping.
            # PUID 2000/PGID 100 is covered by the same NAS ACL as sabnzbd.
            ENTERTAINMENT_NFS,
        ],
    ),
    ComposeApp(
        name="seerr",
        # Overseerr/Jellyseerr successor (seerr.dev); replaces the short-lived
        # sctx/overseerr install. Keeps Overseerr's /api/v1 surface and the
        # /app/config layout. Pinned stable; bump the version field and redeploy.
        image="ghcr.io/seerr-team/seerr",
        version="v3.5.2",
        domain="requests.dv.zone",
        volumes=[
            # settings.json + the SQLite db (db.sqlite3) holding request history,
            # user accounts (Plex-linked), and service (Plex/Radarr/Sonarr)
            # config. Non-trivial recovery cost -- losing it re-does the whole
            # setup and loses request history -- so external=True keeps `down -v`
            # from wiping it. Fresh volume: clean install, no data migrated from
            # the overseerr instance (which itself carried nothing over).
            NamedVolume(name="seerr-config", mount_path="/app/config", external=True),
        ],
    ),
    ComposeApp(
        name="pgadmin",
        image="dpage/pgadmin4",
        version="9.20",
        domain="pgadmin.dv.zone",
        volumes=[
            # pgadmin4.db (server/connection definitions, users, prefs, saved
            # queries) + storage/ + sessions. High recovery cost, so external=True
            # keeps `down -v` from wiping it. Bridged from the NAS
            # (/volume2/docker/pgadmin/data). The dpage image runs as uid/gid 5050.
            NamedVolume(name="pgadmin-data", mount_path="/var/lib/pgadmin", external=True),
            # config_local.py (OAuth2/OIDC config) is a single file that lives in
            # /pgadmin4 alongside the image's own modules, so it can't be a
            # whole-dir mount. The TemplateFile below renders it under
            # docker_volumes_base; an *absolute* source (is_managed=False) mounts
            # just that file read-only without the helper mkdir-ing a dir over it.
            BindMount(
                source=f"{docker_volumes_base}/pgadmin/config_local.py",
                mount_path="/pgadmin4/config_local.py",
                read_only=True,
            ),
        ],
        templates=[
            TemplateFile(src="config_local.py", dest="pgadmin/config_local.py", uid=5050, gid=5050),
        ],
    ),
    ComposeApp(
        name="nocodb",
        image="nocodb/nocodb",
        # NocoDB uses calver; pin the current :latest (also what the NAS runs).
        version="2026.12.0",
        domain="nocodb.dv.zone",
        volumes=[
            # /usr/app/data holds uploaded attachments + local tool state (the
            # relational data itself lives in the postgres_lxc `nocodb` DB via
            # NC_DB). Fresh volume -- this is a clean install, the barely-used NAS
            # data is not migrated -- but external=True still protects attachments
            # going forward so `down -v` can't wipe them.
            NamedVolume(name="nocodb-data", mount_path="/usr/app/data", external=True),
        ],
    ),
    ComposeApp(
        name="n8n",
        image="docker.n8n.io/n8nio/n8n",
        # Pin the exact version the NAS runs (was the floating :latest) so n8n's
        # startup DB migrations are a no-op against the carried-over DB. Bump as a
        # separate, isolated change afterwards.
        version="3.6.8",
        domain="n8n.dv.zone",
        volumes=[
            # The ~/.n8n dir. Beyond logs/custom-nodes, it holds `config` -- the
            # instance ENCRYPTION KEY that decrypts every stored credential in the
            # Postgres DB. Lose it and the migrated DB's credentials are
            # unrecoverable, so external=True keeps `down -v` from wiping it.
            # Bridged from the NAS bind dir (/volume2/docker/n8n); the image runs
            # as node (uid/gid 1000), matching the migrated files.
            NamedVolume(name="n8n-data", mount_path="/home/node/.n8n", external=True),
        ],
    ),
    ComposeApp(
        name="paperless",
        image="ghcr.io/paperless-ngx/paperless-ngx",
        version="3.6.2",
        domain="docs.dv.zone",
        volumes=[
            # Documents (media) and the search index/ML models (data) are the
            # high-recovery-cost state -> external named volumes so `down -v`
            # can't wipe them.
            NamedVolume(name="paperless-data", mount_path="/usr/src/paperless/data", external=True),
            NamedVolume(name="paperless-media", mount_path="/usr/src/paperless/media", external=True),
            # Broker data is disposable -> plain (project-scoped) named volume.
            NamedVolume(name="paperless-redis", mount_path="/data"),
            # Host-accessible so the migration export can be dropped here and the
            # consume inbox is reachable on the host fs.
            BindMount(source="paperless/export", mount_path="/usr/src/paperless/export"),
            BindMount(source="paperless/consume", mount_path="/usr/src/paperless/consume"),
        ],
    ),
    ComposeApp(
        name="outline",
        # Team knowledge base / wiki. Native OIDC against Authelia (client
        # `outline` in proxies/vars.py); postgres_lxc-backed + a redis sidecar
        # (templated in outline.yaml.j2). LAN-only via caddy-internal. Docker tag
        # tracks the GitHub release without the `v` (release v1.9.1).
        image="docker.getoutline.com/outlinewiki/outline",
        version="1.9.1",
        domain="outline.dv.zone",
        volumes=[
            # Local file storage (uploaded attachments + avatars). High recovery
            # cost, so external=True keeps `down -v` from wiping it.
            NamedVolume(name="outline-data", mount_path="/var/lib/outline/data", external=True),
            # Redis queue/cache broker data is disposable -> plain (project-scoped)
            # named volume, mirroring paperless-redis.
            NamedVolume(name="outline-redis", mount_path="/data"),
        ],
    ),
    # Forgejo Actions runner (+ its isolated docker-in-docker daemon). Ephemeral
    # CI jobs -- including the scheduled Renovate run in
    # .forgejo/workflows/renovate.yml -- execute inside `dind`, never on the host
    # docker daemon. The runner connects declaratively via server.connections in
    # its config.yaml (Forgejo runner >=12.7). See
    # docs/plans/renovate-forgejo-actions.md.
    ComposeApp(
        name="forgejo-runner",
        image="code.forgejo.org/forgejo/runner",
        version="13.3.0",
        volumes=[
            # Runner cache/state. External so `down -v` can't wipe it.
            NamedVolume(name="forgejo-runner-data", mount_path="/data", external=True),
            # dind's image/layer cache -- disposable (re-pulls), so project-scoped.
            NamedVolume(name="forgejo-runner-dind-data", mount_path="/var/lib/docker"),
        ],
        templates=[
            # Holds the server.connections block (url + uuid + token + labels).
            # restart_on_change so a token/label edit restarts the runner service.
            TemplateFile(
                src="forgejo-runner-config.yaml",
                dest="forgejo-runner/config.yaml",
                restart_on_change=True,
            ),
        ],
    ),
    # Docs + whiteboards workspace ("Notion + Miro"). postgres_lxc-backed (needs the pgvector
    # extension -- see deploys/postgres_lxc/databases/vars.py) with a redis sidecar and a
    # one-shot migration job, both templated in affine.yaml.j2. Native OIDC against Authelia
    # (client `affine` in proxies/vars.py). LAN-only via caddy-internal. Docker tag tracks the
    # GitHub release without the `v` (release v0.26.3).
    ComposeApp(
        name="affine",
        image="ghcr.io/toeverything/affine",
        version="0.27.4",
        domain="affine.dv.zone",
        volumes=[
            # Holds the templated config.json plus private.key, which the migration job
            # generates on first run and never regenerates. A bind mount (not a named volume)
            # because the config.json TemplateFile below has to land in it from the host.
            BindMount(source="affine/config", mount_path="/root/.affine/config"),
            # Uploaded blobs and attachments -- high recovery cost, so external keeps
            # `down -v` from wiping them.
            NamedVolume(name="affine-storage", mount_path="/root/.affine/storage", external=True),
            # Redis cache/pubsub data is disposable -> plain (project-scoped) named volume,
            # mirroring outline-redis.
            NamedVolume(name="affine-redis", mount_path="/data"),
        ],
        templates=[
            # AFFiNE merges this over its defaults at startup only, and `compose up -d` won't
            # recreate a container when a bind-mounted file's contents change -- so restart the
            # affine service when the OIDC config changes. The migration job's predeploy script
            # only ever creates private.key if absent, so it never clobbers this file.
            TemplateFile(
                src="affine-config.json",
                dest="affine/config/config.json",
                restart_on_change=True,
            ),
        ],
    ),
    ComposeApp(
        name="garage",
        image="dxflrs/garage",
        version="v2.6.0",
        # S3 API endpoint (path-style: s3.dv.zone/<bucket>). The garage-webui admin
        # console is a sidecar at garage.dv.zone -- see templates/garage.yaml.j2.
        domain="s3.dv.zone",
        volumes=[
            # Metadata (lmdb index) and block data both on the docker_vm NVMe. External
            # so `down -v` can't wipe the object store -- highest recovery cost.
            NamedVolume(name="garage-meta", mount_path="/var/lib/garage/meta", external=True),
            NamedVolume(name="garage-data", mount_path="/var/lib/garage/data", external=True),
            # Rendered config, bind-mounted read-only at Garage's default path. Absolute
            # source -> unmanaged (no mkdir); the TemplateFile below writes it.
            BindMount(
                source=f"{docker_volumes_base}/garage/garage.toml",
                mount_path="/etc/garage.toml",
                read_only=True,
            ),
        ],
        # Garage reads garage.toml only at startup, and `compose up -d` won't recreate on a
        # bind-mount content change -> restart garage when the rendered config changes.
        templates=[TemplateFile(src="garage.toml", dest="garage/garage.toml", restart_on_change=True)],
    ),
    ComposeApp(
        name="any-sync-bundle",
        image="ghcr.io/grishy/any-sync-bundle",
        # `-minimal` variant: external MongoDB/Redis (the sidecars in the template below)
        # rather than the AIO image's embedded ones. Blob storage is our Garage.
        version="1.7.1-2026-12-11-minimal",
        # No domain: the any-sync protocol is raw TCP 33010 (DRPC) + UDP 33020 (QUIC), not
        # HTTP, so it isn't proxied by Caddy -- the ports are published on the host instead.
        volumes=[
            # Mongo spaces DB / ACL and the bundle's own network identity + generated
            # client-config.yml are high-recovery-cost -> external so `down -v` can't wipe
            # them. Redis holds appendonly coordination state (also external). Actual blob
            # data lives in Garage, not here. All three are hand-mounted per-service in the
            # template; listed here so vol.top_level_volumes() declares them.
            NamedVolume(name="any-sync-mongo-data", mount_path="/data/db", external=True),
            NamedVolume(name="any-sync-redis-data", mount_path="/data", external=True),
            NamedVolume(name="any-sync-data", mount_path="/data", external=True),
        ],
    ),
    ComposeApp(
        name="bookorbit",
        # Self-hosted book/manga/audiobook library manager (bookorbit.app). Uses the
        # shared postgres_lxc instead of the bundled Postgres. Pinned stable (no
        # :latest); bump the version field and redeploy.
        image="ghcr.io/bookorbit/bookorbit",
        # Container tags drop the `v` that the git releases use (git v3.13.0 -> image
        # 3.13.0); `v3.13.0` is a "manifest unknown" pull error.
        version="3.13.0",
        domain="books.dv.zone",
        volumes=[
            # App config/state (the DB is external on postgres_lxc). Non-trivial
            # recovery cost, so external=True keeps `down -v` from wiping it.
            NamedVolume(name="bookorbit-data", mount_path="/data", external=True),
            # Whole NAS entertainment share at /books (see ENTERTAINMENT_NFS_BOOKS).
            ENTERTAINMENT_NFS_BOOKS,
            # Book Dock ingest drop-zone (BOOK_DOCK_PATH=/ingest in the template).
            # BookOrbit watches it, so other containers can copy books in for it to
            # stage/finalize -- Shelfmark writes completed downloads here (its
            # INGEST_DIR points at this same bind).
            BindMount(source="bookorbit/ingest", mount_path="/ingest"),
        ],
    ),
    ComposeApp(
        name="vikunja",
        # To-do / task manager (list, gantt, table, kanban). Single unified image serving
        # both API and SPA on :3456 -- the old split vikunja/api + vikunja/frontend images
        # are deprecated. Uses the shared postgres_lxc; native OIDC against Authelia
        # (client `vikunja` in proxies/vars.py). LAN-only via caddy-internal.
        image="vikunja/vikunja",
        version="2.9.1",
        domain="vikunja.dv.zone",
        volumes=[
            # Task attachments + user avatars (files.basepath) -- high recovery cost, so
            # external=True keeps `down -v` from wiping them. The image is FROM scratch with
            # USER 1000 and has no /app/vikunja/files dir for docker to copy ownership from,
            # so a fresh volume comes up root:root and uid 1000 cannot write to it. The
            # one-shot `vikunja-init` service in the template chowns it before the server
            # starts; see docs/plans/vikunja.md.
            NamedVolume(name="vikunja-files", mount_path="/app/vikunja/files", external=True),
        ],
    ),
    ComposeApp(
        name="romm",
        # Retro game library manager + in-browser player. Uses the shared postgres_lxc
        # (ROMM_DB_DRIVER=postgresql) instead of the bundled MariaDB, and the image's own
        # embedded valkey instead of a redis sidecar. Native OIDC against Authelia (client
        # `romm` in proxies/vars.py). The `full` image, not `-slim`: slim drops the bundled
        # EmulatorJS cores, and in-browser play is the point. See docs/plans/romm.md.
        image="rommapp/romm",
        version="5.5.2",
        domain="romm.dv.zone",
        volumes=[
            # resources/ (fetched covers, screenshots, manuals), assets/ (user saves, save
            # states, in-app screenshots -- irreplaceable), config/config.yml and cache/zips.
            # Mounted at the *parent* /romm on purpose: the image declares VOLUME ["/romm"] so
            # its subdirs stay on one device and RomM's cross-directory os.link() doesn't hit
            # EXDEV. external=True keeps `down -v` from wiping the saves. config.yml is written
            # by RomM itself (Library -> Library Management edits that same file), so it is
            # deliberately not a TemplateFile -- a rendered one would fight the UI every deploy.
            NamedVolume(name="romm-data", mount_path="/romm", external=True),
            # The embedded valkey's snapshot: sessions, the RQ task queue and cached provider
            # metadata. All rebuildable (losing it logs everyone out and drops in-flight scans),
            # so a plain project-scoped volume, mirroring paperless-redis / outline-redis.
            NamedVolume(name="romm-redis", mount_path="/redis-data"),
            # NAS ROM library at /romm/library (see ROMM_LIBRARY_NFS above). Nests under the
            # /romm volume; docker orders mounts by path depth, so the deeper NFS mount wins.
            ROMM_LIBRARY_NFS,
        ],
    ),
]
