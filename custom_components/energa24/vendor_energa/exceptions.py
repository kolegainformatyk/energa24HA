# Vendored z github.com/vincentto13/energa24-api, commit 2077e0fe677ab2f863393888326d1aa9db105e12 (v0.2.2),
# licencja MIT, Copyright (c) 2026 Pawel Rapkiewicz (pelny tekst: LICENSE w tym katalogu).
# Zmiany wprowadzone na potrzeby integracji energa24 sa oznaczone komentarzem "ZMIANA (energa24)".
class EnergaError(Exception):
    """Base exception for all Energa errors."""


class EnergaAuthError(EnergaError):
    """Authentication failed or session expired."""


class EnergaNotFoundError(EnergaError):
    """Requested resource does not exist."""


class EnergaForbiddenError(EnergaError):
    """Access to the resource is denied (e.g. invoice download)."""


class EnergaAPIError(EnergaError):
    """Unexpected API error."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code
