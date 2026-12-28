"""The launcher chooses the edition before importing the desktop or agent entry points."""
from typing import NamedTuple


class Edition(NamedTuple):
    name: str
    version: str
    has_stems: bool


FULL = Edition('QQ Daddy', '1.4.64', True)
LITE = Edition('QQ Daddy Lite', '1.4.64', False)
current = FULL
