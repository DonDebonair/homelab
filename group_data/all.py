ssh_public_key = "/Users/daan/.ssh/id_ed25519.pub"
firstname = "Daan"
lastname = "Debie"
email = "daan@dv.email"
user = "daan"
home = f"/home/{user}"
nas_ip = "192.168.1.21"
proxmox_ip = "192.168.1.22"
postgres_lxc_ip = "192.168.1.41"
palworld_lxc_ip = "192.168.1.42"
pbs_ip = "192.168.1.51"
domain = "dv.zone"

# Whether the Palworld server (LXC 101) should exist. This one switch drives the container, its
# inventory entry, its backups and its Prometheus target. Turning it off DESTROYS the container and
# the world on it at the next proxmox_host deploy.
#
# To bring the server back, set this to True and run, in order:
#
#   ssh-keygen -R 192.168.1.42   # a new container has new SSH host keys
#   uv run pyinfra inventory.py --limit proxmox_host deploy.py -y
#   uv run pyinfra inventory.py --limit palworld_lxc --data ssh_user=root deploys.palworld_lxc.users.users -y
#   uv run pyinfra inventory.py --limit palworld_lxc deploy.py -y
#   uv run pyinfra inventory.py --limit pbs_vm --limit docker_vm deploy.py -y
#
# and forward UDP 8211 to palworld_lxc_ip on the router. The "Palworld Server" and "Palworld LXC
# daan" 1Password items have to stay in place even while this is off: every run resolves them.
palworld_enabled = False

# PBS is addressed by name (not IP) wherever TLS is verified: its Let's Encrypt
# certificate only carries DNS:pbs.dv.zone as a SAN.
pbs_fqdn = f"pbs.{domain}"

# Loki's address on the macvlan (physical LAN) network, so *other* hosts -- e.g.
# Docker containers still running on the NAS -- can push logs to it directly.
# Must be a free LAN IP outside the router's DHCP pool (cf. .20/.21/.30/.11).
loki_macvlan_ip = "192.168.50.31"
