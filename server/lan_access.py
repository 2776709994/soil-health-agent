from ipaddress import IPv4Interface

from .tunnel_access import TunnelAccess


class LanAccess(TunnelAccess):
    def __init__(self, interface: IPv4Interface, port: int):
        address = str(interface.ip)
        super().__init__(address if port == 80 else f"{address}:{port}", https=False)
