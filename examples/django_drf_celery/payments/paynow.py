from functools import cache

from paynow_zw import Paynow


@cache
def get_paynow() -> Paynow:
    """One client per process, made on first use from the PAYNOW_* environment variables.

    It keeps its HTTP connections open between requests. Tests replace this function.
    """
    return Paynow.from_env()
