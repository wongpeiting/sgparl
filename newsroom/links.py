from datetime import datetime

_BASE = "https://sprs.parl.gov.sg/search/#/fullreport?sittingdate="


def official_link(date: str) -> str:
    """ISO YYYY-MM-DD sitting date -> public sprs3 full-report deep link."""
    d = datetime.strptime(date, "%Y-%m-%d")   # raises ValueError on bad input
    return _BASE + d.strftime("%d-%m-%Y")
