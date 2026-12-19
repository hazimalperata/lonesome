import sys

# Absolute on purpose: a frozen build runs this file as a plain script, outside the package.
from lonesome.app import run


def main() -> int:
    return run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
