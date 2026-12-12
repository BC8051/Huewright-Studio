#!/bin/bash
set -euo pipefail
umask 022
folder="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
fail() { printf '\n安裝未完成：%s\n' "$1" >&2; exit 1; }
hash() { local result; result="$(/usr/bin/shasum -a 256 < "$1")" || return 1; printf '%s\n' "${result%% *}"; }
seed_name='ToneRelay_1.8.1_Mac_AppleSilicon.zip'
seed_expected='fad702313148e6a7010ec704a7acd91093dc54f7f09a4406340dacf1aa5485cc'
payload="$folder/ToneRelay_payload.zip"
pre="$folder/payload.sha256"
post="$folder/installed.sha256"
[[ "$(/usr/bin/uname -s)" == Darwin ]] || fail '請在 macOS 執行。'
[[ "$(/usr/sbin/sysctl -n hw.optional.arm64 2>/dev/null || true)" == 1 || "$(/usr/bin/uname -m)" == arm64 ]] || fail '這個安裝包適用於 Apple Silicon，不適用於 Intel。'
[[ -f "$payload" && -f "$pre" && -f "$post" ]] || fail '請先完整解壓縮總包。'
[[ "$(hash "$payload")" == 'cb52fbc15b9187c2cd1556cd9cf1bfe254805775c2568ad85b9bcb89a88357d0' ]] || fail '更新 ZIP 的 SHA-256 不符。'
[[ "$(hash "$pre")" == 'c57734a4ef481d8d7365f87e568c330cb33de45b6d1e800512cfd56ffc8e69f7' ]] || fail '更新驗證清單不符。'
[[ "$(hash "$post")" == '3c77fa2046bcce84e4b4b699eb15bd35601bffe7fdf3b327a1373f61a1e9e814' ]] || fail '安裝驗證清單不符。'
source_path="${1:-}"
if [[ -z "$source_path" ]]; then
    if [[ -f "$folder/$seed_name" ]]; then
        source_path="$folder/$seed_name"
    else
        choice="$(/usr/bin/osascript -e 'button returned of (display dialog "此為累積更新總包。請選擇既有 ToneRelay.app 或原版 1.8.1 ZIP。" buttons {"取消", "原版 ZIP", "現有 App"} default button "現有 App" cancel button "取消" with title "拾色 RAW 累積更新")')" || fail '已取消。'
        if [[ "$choice" == '現有 App' ]]; then
            parent="$(/usr/bin/osascript -e 'POSIX path of (choose folder with prompt "選擇包含 ToneRelay.app 的資料夾（例如 Applications 或先前安裝資料夾）")')" || fail '未選擇資料夾。'
            source_path="${parent%/}/ToneRelay.app"
        else
            source_path="$(/usr/bin/osascript -e 'POSIX path of (choose file with prompt "選擇原始 ToneRelay 1.8.1 Apple Silicon ZIP")')" || fail '未選擇 ZIP。'
        fi
    fi
fi
source_path="${source_path%/}"
if [[ -d "$source_path/ToneRelay.app" ]]; then
    source_path="$source_path/ToneRelay.app"
fi
if [[ -f "$source_path" && "$source_path" == *.zip ]]; then
    printf '%s\n' '[1/6] 驗證完整執行環境 ZIP'
    [[ "$(hash "$source_path")" == "$seed_expected" ]] || fail '原始 ZIP 不完整或並非 1.8.1 Apple Silicon 版本。'
    mode=zip
elif [[ -d "$source_path" && "$source_path" == *.app ]]; then
    printf '%s\n' '[1/6] 驗證現有 App 與相容性'
    [[ -x "$source_path/Contents/MacOS/ToneRelay" ]] || fail '找不到 ToneRelay 啟動器。'
    [[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$source_path/Contents/Info.plist")" == org.tonerelay.desktop ]] || fail 'App 識別碼不符。'
    build="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$source_path/Contents/Info.plist")"
    case "$build" in
        1.8.1|20001|20002|20003|20004|20005|20006|20007|20008|20009) ;;
        *) fail '現有 App 版本不相容；請使用原始 1.8.1 ZIP 或完整安裝總包。' ;;
    esac
    /usr/bin/codesign --verify --deep --strict --verbose=2 "$source_path" || fail '現有 App 簽章驗證失敗；請使用完整安裝總包。'
    mode=app
else
    fail '找不到相容的 ToneRelay.app 或原始 ZIP。'
fi
mkdir -p "$HOME/Downloads"
work="$(/usr/bin/mktemp -d "$HOME/Downloads/.ToneRelay_cumulative.XXXXXXXX")"
cleanup() {
    status=$?
    /bin/rm -rf -- "$work"
    if [[ "$status" != 0 ]]; then
        printf '\n安裝停止（exit %s）。原 App、照片及原始 ZIP 未被修改。請保留上方錯誤訊息。\n' "$status" >&2
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir -p "$work/ready"
app="$work/ready/ToneRelay.app"
printf '%s\n' '[2/6] 準備完整 App（不執行任何內建程式）'
if [[ "$mode" == zip ]]; then
    /usr/bin/ditto -x -k "$source_path" "$work/ready"
else
    /usr/bin/ditto "$source_path" "$app"
fi
[[ -x "$app/Contents/MacOS/ToneRelay" ]] || fail '完整 App 結構不存在。'
printf '%s\n' '[3/6] 一次套用全部 2.0、HIF、As Shot、RAW Kelvin、即時預覽、原圖比較與閃退防護'
/usr/bin/ditto -x -k "$payload" "$work/ready"
(cd "$work/ready" && /usr/bin/shasum -a 256 -c "$pre") || fail '總包檔案驗證失敗。'
[[ -x "$app/Contents/MacOS/ToneRelay" ]] || fail '新版啟動器無法執行。'
plist="$app/Contents/Info.plist"
[[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$plist")" == org.tonerelay.desktop ]] || fail '新版 App 識別碼不符。'
[[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$plist")" == 20009 ]] || fail '新版 build 不符。'
printf '%s\n' '[4/6] 使用 macOS 重新簽署 App 資源（ad-hoc）'
/usr/bin/codesign --force --sign - --timestamp=none "$app" || fail 'macOS 無法重新簽署 App。'
printf '%s\n' '[5/6] 驗證新版完整簽章及所有更新檔案'
/usr/bin/codesign --verify --deep --strict --verbose=2 "$app" || fail '完整簽章驗證失敗，未發布新版。'
(cd "$work/ready" && /usr/bin/shasum -a 256 -c "$post") || fail '安裝後檔案驗證失敗。'
[[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$plist")" == 20009 ]] || fail '最終版本驗證失敗。'
printf '%s\n' '[6/6] 發布新版 App（保留舊版）'
/bin/cp "$folder/README.txt" "$work/ready/README_2.0.0-beta.1_Build20009.txt"
output="$HOME/Downloads/ToneRelay_2.0.0-beta.1_Build20009.${work##*.}"
[[ ! -e "$output" ]] || fail '輸出路徑已存在。'
/bin/mv "$work/ready" "$output"
printf '\n安裝完成：ToneRelay 2.0.0-beta.1+hif.wb.7（Build 20009）\n新版位置：%s/ToneRelay.app\n' "$output"
printf '%s\n' '本版未經 Apple 公證，簽章驗證不等於 Gatekeeper 核准；未關閉安全功能或移除隔離屬性。'
/usr/bin/open -R "$output/ToneRelay.app" || true
