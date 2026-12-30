"""Names everything that the containers try to reach outside the app, for smoke-test.sh.

Runs on the network of the computer that runs Docker, and sees what leaves the containers through
the networks in compose.smoke-test.yaml. Traffic between two containers does not come past here.
Use: watch-network.py <network interface>...
"""

import ipaddress
import select
import socket
import struct
import sys
from pathlib import Path

# From compose.smoke-test.yaml
CONTAINERS = {
    "02:00:00:00:00:01": "database",
    "02:00:00:00:00:02": "update",
    "02:00:00:00:00:03": "server",
    "02:00:00:00:00:04": "scanner",
}
EVERYTHING = 3  # ETH_P_ALL
SOL_PACKET, PACKET_STATISTICS = 263, 6  # not in Python's socket module
SYN, ACK = 0x02, 0x10
TCP, UDP, IGMP, ICMP6 = 6, 17, 2, 58


def question(message: bytes) -> str:
    """The name that a DNS message asks for."""
    parts: list[str] = []
    at = 12
    while at < len(message) and (length := message[at]):
        parts.append(message[at + 1 : at + 1 + length].decode("ascii", "backslashreplace"))
        at += 1 + length
    return ascii(".".join(parts))


def attempt(packet: bytes) -> str | None:
    """What a container tries with this packet. None for answers and the kernel's own work."""
    kind = int.from_bytes(packet[12:14])
    if kind == 0x0800:
        start = 14 + (packet[14] & 0x0F) * 4
        protocol = packet[23]
        to = ipaddress.ip_address(packet[30:34])
    elif kind == 0x86DD:
        start = 54
        protocol = packet[20]
        to = ipaddress.ip_address(packet[38:54])
        # Looking for neighbours, and joining groups, which starts with an extra header.
        if protocol == 0 or (protocol == ICMP6 and 130 <= packet[start] <= 143):
            return None
    elif kind == 0x0806:
        return None  # ARP, looking for neighbours
    else:
        return f"sent a packet of type {kind:#06x}"
    if protocol == IGMP:
        return None
    if protocol not in (TCP, UDP):
        return f"sent a packet with protocol {protocol} to {to}"
    port = int.from_bytes(packet[start + 2 : start + 4])
    if protocol == TCP:
        # Only the first packet of a connection. The others also belong to visits from outside.
        if packet[start + 13] & (SYN | ACK) != SYN:
            return None
        return f"tried to connect to {to} port {port}"
    if port == 53:
        return f"asked for the address of {question(packet[start + 8 :])}"
    return f"sent something to {to} port {port}"


def main() -> None:
    sockets: list[socket.socket] = []
    for interface in sys.argv[1:]:
        watching = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0)
        watching.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4_000_000)
        watching.bind((interface, EVERYTHING))
        sockets.append(watching)
    Path("/tmp/watching").touch()  # noqa: S108 # for the health check, in a container of its own
    while True:
        ready, _, _ = select.select(sockets, [], [], 1)
        for watching in ready:
            packet, (_, _, direction, _, _) = watching.recvfrom(2048)
            if direction == socket.PACKET_OUTGOING:
                continue  # on its way to a container
            sender = packet[6:12].hex(":")
            if tried := attempt(packet):
                print(f"Attempt: {CONTAINERS.get(sender, sender)} {tried}", flush=True)
        for watching in sockets:
            counts = watching.getsockopt(SOL_PACKET, PACKET_STATISTICS, 8)
            if missed := struct.unpack("II", counts)[1]:
                print(f"Attempt: unknown, because {missed} packets were missed", flush=True)


main()
