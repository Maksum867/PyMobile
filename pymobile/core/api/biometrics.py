"""Biometric authentication (fingerprint, face unlock, device credential fallback)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..bridge import Bridge, get_bridge

__all__ = ["BiometricResult", "BiometricStatus", "Biometrics"]


class BiometricStatus(str, Enum):
    """Hardware and enrollment availability for biometric authentication."""

    AVAILABLE = "available"
    NO_HARDWARE = "no_hardware"
    NOT_ENROLLED = "not_enrolled"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class BiometricResult:
    """Outcome of a :meth:`Biometrics.authenticate` prompt."""

    authenticated: bool
    error_code: str = ""
    error_message: str = ""
    method: str = ""

    def __bool__(self) -> bool:
        return self.authenticated


class Biometrics:
    """Check biometric hardware status and prompt the user to authenticate."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()

    def status(self) -> BiometricStatus:
        """Return whether biometric authentication can currently be used."""
        raw = str(self._bridge.biometric_status() or "unavailable").strip().lower()
        try:
            return BiometricStatus(raw)
        except ValueError:
            return BiometricStatus.UNAVAILABLE

    def is_available(self) -> bool:
        """Convenience check: ``True`` when biometrics are available and enrolled."""
        return self.status() == BiometricStatus.AVAILABLE

    def authenticate(
        self,
        reason: str,
        *,
        title: str = "Authenticate",
        subtitle: str = "",
        negative_button: str = "Cancel",
        allow_device_credential: bool = True,
    ) -> BiometricResult:
        """Show the system biometric prompt and return :class:`BiometricResult`."""
        clean_reason = reason.strip()
        if not clean_reason:
            raise ValueError("reason must not be empty")
        raw = self._bridge.authenticate_biometric(
            clean_reason,
            title=title.strip() or "Authenticate",
            subtitle=subtitle,
            negative_button=negative_button.strip() or "Cancel",
            allow_device_credential=bool(allow_device_credential),
        )
        return BiometricResult(
            authenticated=bool(raw.get("authenticated", False)),
            error_code=str(raw.get("error_code") or ""),
            error_message=str(raw.get("error_message") or ""),
            method=str(raw.get("method") or ""),
        )
