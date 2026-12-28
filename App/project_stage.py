"""Create an exclusive sibling. Windows tempfile may retry a denied directory as a collision."""
from uuid import uuid4


def open_stage(destination, prefix):
    folder = destination.parent
    try:
        return (folder / (prefix + uuid4().hex + destination.suffix)).open('xb')
    except PermissionError as exc:
        raise PermissionError(f'Cannot stage a verified copy in {folder}. '
                              'Choose a writable output directory and check folder permissions.') from exc
