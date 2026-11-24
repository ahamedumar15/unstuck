"""Protected-process validation. Deny by default whenever a process can't be verified.

A process may be closed or ended only if ALL of these hold:
- it is still running with the same PID, name and start time that were previewed;
- its name is not on the protected list (Windows components, shell, security/antivirus);
- it is not a Windows service process;
- it runs under the current user's account (unreadable owner → protected);
- it is not Unstuck itself, its launcher or its helper process;
- its PID is not a reserved system PID (0, 4).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.actions.models import ProcessIdentity
from app.actions.platform import SystemOps

# Windows core, shell and session processes.
WINDOWS_PROCESSES = {
    "system", "registry", "secure system", "memcompression", "memory compression", "idle", "system idle process",
    "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "lsaiso.exe",
    "svchost.exe", "dwm.exe", "explorer.exe", "sihost.exe", "fontdrvhost.exe", "ctfmon.exe", "spoolsv.exe",
    "audiodg.exe", "taskhostw.exe", "runtimebroker.exe", "conhost.exe", "dllhost.exe", "searchindexer.exe",
    "searchhost.exe", "searchapp.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
    "textinputhost.exe", "wmiprvse.exe", "wlanext.exe", "wudfhost.exe", "sgrmbroker.exe", "smartscreen.exe",
    "userinit.exe", "logonui.exe", "lockapp.exe", "taskmgr.exe", "consent.exe", "trustedinstaller.exe",
    "tiworker.exe", "msiexec.exe", "werfault.exe", "wermgr.exe", "dashost.exe", "ntoskrnl.exe",
}
# Security, antivirus and endpoint-protection products.
SECURITY_PROCESSES = {
    "msmpeng.exe", "nissrv.exe", "mpdefendercoreservice.exe", "mpcmdrun.exe", "mssense.exe", "sensendr.exe",
    "senseir.exe", "securityhealthservice.exe", "securityhealthsystray.exe", "securityhealthhost.exe",
    "avp.exe", "avpui.exe", "ekrn.exe", "egui.exe", "mcshield.exe", "mfemms.exe", "mfevtps.exe",
    "ccsvchst.exe", "norton.exe", "bdagent.exe", "bdservicehost.exe", "vsserv.exe", "avgsvc.exe",
    "avgui.exe", "avastsvc.exe", "avastui.exe", "sentinelagent.exe", "sentinelservicehost.exe",
    "csfalconservice.exe", "csfalconcontainer.exe", "cb.exe", "repmgr.exe", "sophosui.exe",
    "savservice.exe", "sophoshealth.exe", "cylancesvc.exe", "xagt.exe", "tmbmsrv.exe", "ntrtscan.exe",
    "zsatunnel.exe", "elastic-agent.exe", "elastic-endpoint.exe", "wdnissvc.exe",
}
# Unstuck itself (in every form it can run as).
UNSTUCK_PROCESSES = {"unstuck.exe"}

PROTECTED_NAMES = frozenset(WINDOWS_PROCESSES | SECURITY_PROCESSES | UNSTUCK_PROCESSES)
RESERVED_PIDS = frozenset({0, 4})


@dataclass(frozen=True, slots=True)
class SafetyVerdict:
    allowed: bool
    reason_keys: list[str] = field(default_factory=list)  # i18n keys (block.*)


def is_protected_name(name: str | None) -> bool:
    return not name or name.strip().lower() in PROTECTED_NAMES


def check_process(expected: ProcessIdentity, ops: SystemOps) -> SafetyVerdict:
    """Revalidate a previewed process against the live system. Deny on any doubt."""
    if expected.pid in RESERVED_PIDS:
        return SafetyVerdict(False, ["block.protected"])
    current = ops.identity(expected.pid)
    if current is None:
        return SafetyVerdict(False, ["block.not_running"])
    if current.name.lower() != expected.name.lower():
        return SafetyVerdict(False, ["block.name_mismatch"])
    if expected.create_time and abs(current.create_time - expected.create_time) >= 0.01:
        return SafetyVerdict(False, ["block.pid_reused"])
    return check_identity(current, ops)


def check_identity(identity: ProcessIdentity, ops: SystemOps) -> SafetyVerdict:
    """Is this (freshly read) process allowed as a close/end target at all?"""
    reasons: list[str] = []
    if identity.pid in RESERVED_PIDS or is_protected_name(identity.name):
        reasons.append("block.protected")
    if identity.pid in ops.own_pids():
        reasons.append("block.own")
    if identity.pid in ops.service_pids():
        reasons.append("block.service")
    me = ops.current_username()
    if identity.username is None or me is None or identity.username.lower() != me.lower():
        reasons.append("block.other_user")
    return SafetyVerdict(not reasons, reasons)
