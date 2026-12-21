"""Which planned countries no job has finished yet:
python -m happyroads_data.left --entries DIR [--check]

Reads the plan from $MATRIX and prints `matrix=<json>` for $GITHUB_OUTPUT, the
next round's jobs. With --check, after the last round, it fails instead and
names the countries that kept last month's data."""

import argparse
import json
import os

from .index import read_entries


def left(planned, folder):
    """A country is finished when its job left an index entry, which is the
    last thing a job does: one that failed at any step before is built again."""
    built = {entry['id'] for entry in read_entries(folder)}
    return [country for country in planned if country['country'] not in built]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--entries', required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)

    remaining = left(json.loads(os.environ['MATRIX']), args.entries)
    if not args.check:
        print('matrix=' + json.dumps(remaining, separators=(',', ':')))
    elif remaining:
        names = ', '.join(country['country'] for country in remaining)
        raise SystemExit(f'::error::not built in any round, so kept as they were: {names}')


if __name__ == '__main__':
    main()
