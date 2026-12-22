import sys

if sys.version_info < (3, 9):
    sys.exit("Python 3.9 以上が必要です。")

from .server import main  # noqa: E402

sys.exit(main())
