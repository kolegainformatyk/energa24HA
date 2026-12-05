"""Stale integracji Energa 24."""

from datetime import timedelta

DOMAIN = "energa24"
CONF_USE_ORLENID = "use_orlenid"

UPDATE_INTERVAL = timedelta(hours=6)
HISTORY_DAYS = 731  # ok. 24 miesiace faktur
INVOICE_PAGE_SIZE = 50
INVOICE_MAX_PAGES = 10
INVOICE_LIST_LIMIT = 24
CURRENCY = "zł"
