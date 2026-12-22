#!/bin/bash
# フィギュアボックスを起動する。Finderでダブルクリックしても、ターミナルから ./start.command でも動く。
cd "$(dirname "$0")" || exit 1

find_python() {
  for p in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    full="$(command -v "$p" 2>/dev/null)" || continue
    # Mac標準の /usr/bin/python3 は、開発ツールがないと導入の案内が出るだけなので確かめる。
    if [ "$full" = /usr/bin/python3 ] && [ "$(uname)" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
    if "$full" -c 'import sys, sqlite3, ssl; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then echo "$full"; return 0; fi
  done
  return 1
}

if ! PY="$(find_python)"; then
  echo "Python 3.9 以上が見つかりません。"
  echo "ターミナルで  xcode-select --install  を実行して、Macの開発ツールを入れてから、もう一度開いてください。"
  [ -t 0 ] && read -r -p "Enterキーで閉じます。"
  exit 1
fi
export PYTHONUTF8=1
exec "$PY" -m app "$@"
