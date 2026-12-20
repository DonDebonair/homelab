from pyinfra import host
from pyinfra.api import QuoteString, StringCommand, operation
from pyinfra.facts.docker import DockerPlugin


def _normalise(reference: str) -> str:
    """Docker reports Hub references with their registry (``docker.io/...``)."""
    return reference.removeprefix("docker.io/")


@operation()
def plugin(plugin: str, alias: str):
    """
    Ensure a Docker plugin is installed at an exact version and enabled.

    pyinfra's own ``docker.plugin`` only checks that ``alias`` exists, so it never applies a
    version bump. This compares the installed reference and upgrades in place when it differs.

    Containers using an upgraded plugin need a Docker daemon restart to re-attach to it; that is
    left to the caller, gated on this operation's ``did_change``.

    Args:
        plugin: Full plugin reference including tag, e.g. ``grafana/loki-docker-driver:3.7.11-amd64``
        alias: Local name the plugin is installed under, e.g. ``loki``
    """
    existing = host.get_fact(DockerPlugin, object_id=alias)
    name = QuoteString(alias)

    if not existing:
        yield StringCommand(
            "docker plugin install", QuoteString(plugin), "--alias", name, "--grant-all-permissions"
        )
        return

    current = existing[0]
    if _normalise(current["PluginReference"]) != _normalise(plugin):
        # A plugin must be disabled to be upgraded (--force: containers are using it). If the
        # upgrade fails, re-enable the old version so containers can still start, then fail.
        # --skip-remote-check: otherwise Docker prompts because the tag differs.
        yield StringCommand(
            "docker plugin disable --force", name,
            "&& { docker plugin upgrade --grant-all-permissions --skip-remote-check", name,
            QuoteString(plugin), "|| { docker plugin enable", name, "; exit 1; }; }",
            "&& docker plugin enable", name,
        )
    elif not current["Enabled"]:
        yield StringCommand("docker plugin enable", name)
    else:
        host.noop(f"Docker plugin '{alias}' is already at {plugin}.")
