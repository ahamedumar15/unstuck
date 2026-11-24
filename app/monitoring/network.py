"""Network collector: interface statistics and connectivity classification.

Connectivity is measured with TCP connection attempts (connect, then close; no data is
sent). This works on networks that block ICMP. The resulting loss figure is the share of
*failed TCP connection attempts* and is labelled as such, not as ICMP packet loss.

How internet failures are told apart from a failed test endpoint:
1. No connected adapter                      → NO_NETWORK
2. Test endpoint answers                     → ONLINE (DEGRADED if slow or lossy)
3. Endpoint fails, a reference IP answers    → ENDPOINT_UNREACHABLE (or DNS_FAILURE if the
                                               endpoint's name couldn't be resolved)
4. Nothing answers                           → NO_INTERNET
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import statistics
import time

from app.core.models import NetworkInterface, NetworkReport, NetworkState, utc_now
from app.monitoring.backend import SystemBackend

# Well-known anycast resolvers, contacted only when the test endpoint fails, to tell
# "internet down" apart from "this one endpoint is down". Addressed by IP (no DNS needed).
REFERENCE_ENDPOINTS: tuple[tuple[str, int], ...] = (("1.1.1.1", 443), ("8.8.8.8", 443))

ATTEMPTS = 4
CONNECT_TIMEOUT_S = 1.5
DNS_TIMEOUT_S = 2.0
DEGRADED_LATENCY_MS = 300.0
DEGRADED_LOSS_PERCENT = 50.0  # ≥2 of 4 attempts: a single failure is normal noise


@dataclass(slots=True)
class ConnectivityConfig:
    enabled: bool = True
    host: str = "www.msftconnecttest.com"
    port: int = 80
    references: tuple[tuple[str, int], ...] = field(default=REFERENCE_ENDPOINTS)


class NetworkCollector:
    def __init__(
        self,
        backend: SystemBackend,
        config: ConnectivityConfig | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._backend = backend
        self.config = config or ConnectivityConfig()
        self._clock = clock
        self._last_counters: tuple[float, dict[str, tuple[int, int]]] | None = None

    # ------------------------------------------------------------------ interfaces
    def interfaces(self) -> list[NetworkInterface]:
        raw = [i for i in self._backend.interfaces() if not i.is_loopback]
        now = self._clock()
        previous, current = self._last_counters, {
            i.name: (i.bytes_sent, i.bytes_recv) for i in raw if i.bytes_sent is not None and i.bytes_recv is not None
        }
        self._last_counters = (now, current)
        result = []
        for iface in raw:
            sent_rate = recv_rate = None
            if previous is not None and iface.name in previous[1] and iface.name in current:
                elapsed = now - previous[0]
                if elapsed > 0:
                    old_sent, old_recv = previous[1][iface.name]
                    new_sent, new_recv = current[iface.name]
                    sent_rate = max(0, new_sent - old_sent) / elapsed
                    recv_rate = max(0, new_recv - old_recv) / elapsed
            result.append(
                NetworkInterface(
                    name=iface.name, is_up=iface.is_up, is_virtual=iface.is_virtual, speed_mbps=iface.speed_mbps,
                    sent_bytes_per_s=sent_rate, recv_bytes_per_s=recv_rate,
                    errors=iface.errors, drops=iface.drops,
                )
            )
        return result

    # ------------------------------------------------------------------ connectivity
    def collect(self) -> NetworkReport:
        interfaces = self.interfaces()
        endpoint = f"{self.config.host}:{self.config.port}"
        if not self.config.enabled:
            return NetworkReport(state=NetworkState.CHECKS_DISABLED, interfaces=interfaces,
                                 detail="Network checks are turned off in Settings.")
        if not _physical_link_up(interfaces):
            return NetworkReport(
                state=NetworkState.NO_NETWORK, checked_at=utc_now(), endpoint=endpoint, interfaces=interfaces,
                detail="No network adapter is connected (Wi-Fi off or cable unplugged).",
            )

        dns_ok: bool | None = None
        latencies: list[float] = []
        failures = 0
        try:
            ip = self._backend.resolve(self.config.host, DNS_TIMEOUT_S)
            dns_ok = True
        except OSError:
            ip, dns_ok = None, False
        if ip is not None:
            for _ in range(ATTEMPTS):
                try:
                    latencies.append(self._backend.tcp_connect(ip, self.config.port, CONNECT_TIMEOUT_S))
                except OSError:
                    failures += 1

        attempts = ATTEMPTS if ip is not None else 0
        loss = (failures / attempts * 100.0) if attempts else None
        base = dict(checked_at=utc_now(), endpoint=endpoint, attempts=attempts, dns_ok=dns_ok,
                    interfaces=interfaces, connection_loss_percent=loss)

        if latencies:
            latency = statistics.median(latencies)
            degraded = latency >= DEGRADED_LATENCY_MS or (loss or 0) >= DEGRADED_LOSS_PERCENT
            detail = (f"{endpoint} reachable; median {latency:.0f} ms, "
                      f"{failures}/{attempts} connection attempts failed.")
            return NetworkReport(state=NetworkState.DEGRADED if degraded else NetworkState.ONLINE,
                                 latency_ms=round(latency, 1), detail=detail, **base)

        reference_ok = self._any_reference_reachable()
        if reference_ok and dns_ok is False:
            state = NetworkState.DNS_FAILURE
            detail = f"Internet is reachable, but {self.config.host} could not be resolved (DNS problem)."
        elif reference_ok:
            state = NetworkState.ENDPOINT_UNREACHABLE
            detail = f"Internet is reachable, but the test endpoint {endpoint} did not answer."
        else:
            state = NetworkState.NO_INTERNET
            detail = "A network adapter is connected, but no internet host answered."
        return NetworkReport(state=state, reference_reachable=reference_ok, detail=detail, **base)

    def _any_reference_reachable(self) -> bool:
        for ip, port in self.config.references:
            try:
                self._backend.tcp_connect(ip, port, CONNECT_TIMEOUT_S)
                return True
            except OSError:
                continue
        return False


def _physical_link_up(interfaces: list[NetworkInterface]) -> bool:
    """A real adapter is connected. Virtual adapters (Hyper-V, WSL, VPN) report "up" even
    with Wi-Fi off, so they only count when there is nothing else."""
    physical = [i for i in interfaces if not i.is_virtual]
    return any(i.is_up for i in (physical or interfaces))
