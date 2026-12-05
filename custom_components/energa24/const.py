"""Stale integracji Energa 24."""

from datetime import date, timedelta

DOMAIN = "energa24"
CONF_USE_ORLENID = "use_orlenid"

UPDATE_INTERVAL = timedelta(hours=6)
HISTORY_START = date(2010, 1, 1)  # pelna historia: wszystko, co portal udostepnia
FULL_HISTORY_INTERVAL = timedelta(hours=24)
RECENT_DAYS = 120  # miedzy pelnymi pobraniami tylko najnowsze dokumenty
INVOICE_PAGE_SIZE = 50
INVOICE_MAX_PAGES = 40
INVOICE_LIST_LIMIT = 60
CURRENCY = "zł"
STAT_UNIT = "PLN"
