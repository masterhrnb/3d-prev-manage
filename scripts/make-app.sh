#!/bin/bash
# Dockに置ける「フィギュアボックス.app」を、このフォルダの中に作る(Mac用)。
# 中身は、このフォルダの start.command を呼ぶだけの小さな入れ物。フォルダを動かしたら作り直す。
set -eu
here="$(cd "$(dirname "$0")/.." && pwd)"
app="$here/フィギュアボックス.app"
# 前の名前で作ったものがこのフォルダに残っていたら、紛らわしいので消す(この道具で作ったものだけ)。
old="$here/カタチ棚.app"
if grep -q 'local.katachi-dana' "$old/Contents/Info.plist" 2>/dev/null; then rm -r "$old"; fi
mkdir -p "$app/Contents/MacOS"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>フィギュアボックス</string>
<key>CFBundleIdentifier</key><string>local.figure-box</string>
<key>CFBundleExecutable</key><string>launch</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.5.0</string>
<key>LSUIElement</key><true/>
</dict></plist>
PLIST
# 裏で起動してすぐ終わる。こうしておくと、もう一度押したときに画面が開き直す。
printf '#!/bin/bash\n%q </dev/null >"${TMPDIR:-/tmp}/figure-box.log" 2>&1 &\n' "$here/start.command" > "$app/Contents/MacOS/launch"
chmod +x "$app/Contents/MacOS/launch"
echo "作りました: $app"
