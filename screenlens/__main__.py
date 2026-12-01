"""Umożliwia uruchomienie pakietu przez `python3 -m screenlens`."""

import sys

from screenlens.app import main

if __name__ == "__main__":
    sys.exit(main())
