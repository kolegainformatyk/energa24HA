# Vendored z github.com/vincentto13/energa24-api, commit 2077e0fe677ab2f863393888326d1aa9db105e12 (v0.2.2),
# licencja MIT, Copyright (c) 2026 Pawel Rapkiewicz (pelny tekst: LICENSE w tym katalogu).
# ZMIANA (energa24): bez importu .sync (run_until_complete nie dziala w petli HA)
# oraz bez mcp_server.py.
"""Energa self-care portal API client."""

from .client import EnergaClient
from .models import Account, Address, Balance, Client, Invoice, PPE
from .exceptions import (
    EnergaAPIError,
    EnergaAuthError,
    EnergaError,
    EnergaForbiddenError,
    EnergaNotFoundError,
)

__all__ = [
    "EnergaClient",
    "Account",
    "Address",
    "Balance",
    "Client",
    "Invoice",
    "PPE",
    "EnergaError",
    "EnergaAuthError",
    "EnergaAPIError",
    "EnergaForbiddenError",
    "EnergaNotFoundError",
]
