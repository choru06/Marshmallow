"""Keep the Photos registration command available through the shared launcher."""
import argparse
import sys

from . import launcher


def desktop_entry(repo, python):
    return launcher.desktop_entry("photos", repo, python)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "register", "remove"))
    args = parser.parse_args(argv)
    return launcher.main([args.action, "photos"])


if __name__ == "__main__":
    sys.exit(main())
