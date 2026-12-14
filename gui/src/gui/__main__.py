"""Entry point: python -m gui (or the gui console script)."""
import argparse
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(prog='gui',
                                     description='会参谋采集客户端（GUI）')
    parser.add_argument('--smoke-report', metavar='PATH', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.smoke_report:
        from .smoke import run
        return run(args.smoke_report)
    from .logging_setup import setup_logging
    setup_logging()
    from .app import run
    return run(argv)


if __name__ == '__main__':
    sys.exit(main())
