"""Only this launcher imports the Monterey adapters."""
import argparse
import os
import sys

if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description='会参谋 · Monterey')
    parser.add_argument('--smoke-report', help=argparse.SUPPRESS)
    args = parser.parse_args()
    # Install the shared exception hooks before importing any Qt application code.
    from gui.logging_setup import setup_logging
    from monterey_client.paths import data_root
    setup_logging(data_root() / 'logs')
    from monterey_client.app import run
    return run(smoke_report=args.smoke_report)


if __name__ == '__main__':
    sys.exit(main())
