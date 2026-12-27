"""Configuration and parameterised cohort query definitions."""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True)
class CohortQueryParams:
    """Parameterised cohort query settings.

    Defaults implement the Dumroo Hackathon Problem 3 research question:
    patients aged >= 18 at first metformin START date, with SNOMED 44054006
    ("Diabetes") on any date, and >= 1 HbA1c (LOINC 4548-4, %) > 5.7 on a
    strictly later calendar day.
    """

    drug_keyword: str = "metformin"
    condition_code: str = "44054006"
    lab_code: str = "4548-4"
    lab_unit: str = "%"
    lab_threshold: Decimal = Decimal("5.7")
    min_age_years: int = 18
    strict_later_day: bool = True


DEFAULT_DATA_DIR = Path("coherent-clinical-data-csv")
DEFAULT_OUT_DIR = Path("out")
DEFAULT_KEY_FILE = Path("secrets/hmac.key")
MIN_CELL_COUNT = 10
