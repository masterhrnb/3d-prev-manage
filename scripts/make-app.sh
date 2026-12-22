#!/bin/bash
# Dockに置ける「カタチ棚.app」を、このフォルダの中に作る(Mac用)。
# 中身は、このフォルダの start.command を呼ぶだけの小さな入れ物。フォルダを動かしたら作り直す。
set -eu
here="$(cd "$(dirname "$0")/.." && pwd)"
app="$here/カタチ棚.app"
mkdir -p "$app/Contents/MacOS"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>カタチ棚</string>
<key>CFBundleIdentifier</key><string>local.katachi-dana</string>
<key>CFBundleExecutable</key><string>launch</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.1.0</string>
<key>LSUIElement</key><true/>
</dict></plist>
PLIST
# 裏で起動してすぐ終わる。こうしておくと、もう一度押したときに画面が開き直す。
printf '#!/bin/bash\n%q </dev/null >"${TMPDIR:-/tmp}/katachi-dana.log" 2>&1 &\n' "$here/start.command" > "$app/Contents/MacOS/launch"
chmod +x "$app/Contents/MacOS/launch"
echo "作りました: $app"
