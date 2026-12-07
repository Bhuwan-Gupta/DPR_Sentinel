"""Audit actual M4 API/worker Python network calls during the local smoke suite."""

from ipaddress import ip_address, ip_network
import os
import sys


if peers := os.environ.get("SENTINEL_EGRESS_SMOKE"):
    import socket

    local_hosts = {"localhost", socket.gethostname(), *peers.split(",")}
    local_networks = [ip_network("127.0.0.0/8"), ip_network("::1")]
    # Record exact addresses of Compose peers before installing the hook.
    local_addresses = {info[4][0] for host in local_hosts
                       if host not in {"localhost"} for info in socket.getaddrinfo(host, None)}

    def audit(event, args):
        if event not in {"socket.getaddrinfo", "socket.connect", "socket.gethostbyname", "socket.gethostbyname_ex"}:
            return
        host = args[0] if event != "socket.connect" else args[1]
        if event == "socket.connect":
            if not isinstance(host, tuple):
                return
            host = host[0]
        if host in local_hosts or host in local_addresses or host is None:
            return
        try:
            if any(ip_address(host) in network for network in local_networks):
                return
        except ValueError:
            pass
        print(f"M4_EGRESS_ATTEMPT {event}", file=sys.stderr, flush=True)
        raise PermissionError("Nonlocal connection blocked by M4 smoke instrumentation")

    sys.addaudithook(audit)
    print("M4_EGRESS_AUDIT_ACTIVE", file=sys.stderr, flush=True)
