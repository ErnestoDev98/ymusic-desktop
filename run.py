"""Lanzador de YMusic Desktop."""

import os
import sys


def main() -> None:
    from ymusic_app.store import prepare_external_packages

    prepare_external_packages()

    if "--smoke-test" in sys.argv:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from ymusic_app.ui import smoke_test

        smoke_test()
        return
    from ymusic_app.ui import main as ui_main

    ui_main()


if __name__ == "__main__":
    main()
