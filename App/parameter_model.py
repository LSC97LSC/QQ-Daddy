"""Bounded query rows and same-width, original-value-checked native edits."""
from dataclasses import dataclass, field
import math
import struct


@dataclass
class Row:
    id: str
    track: str
    kind: str
    values: dict
    tick: float = None
    second: float = None
    setters: dict = field(default_factory=dict, repr=False)


class Index:
    def __init__(self):
        self.rows = {}
        self.gaps = []
        self.ppq = 480
        self.sha = None
        self.clock = []
        self.finalizers = []

    def add(self, row):
        if row.id in self.rows:
            raise ValueError('Duplicate record ID: ' + row.id)
        self.rows[row.id] = row
        return row


def number(value, low, high, integral=False):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'Expected a finite value between {low} and {high}')
    if integral and int(value) != value:
        raise ValueError('Expected integer')
    return int(value) if integral else value


def scalar(pos, fmt, low, high, transform=None):
    def encode(value):
        value = number(value, low, high, fmt[-1] in 'BHILq' and transform is None)
        return [(pos, struct.pack(fmt, transform(value) if transform else value))]
    return encode
