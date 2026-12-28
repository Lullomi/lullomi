#!/bin/sh
set -eu

if [ "$#" -ne 2 ]; then
    echo '用法：sh deploy/package_native.sh <版本标签> <输出目录>' >&2
    exit 2
fi

release_tag=$1
output_dir=$2
script_dir=$(CDPATH='' cd "$(dirname "$0")" && pwd -P)
root=$(CDPATH='' cd "$script_dir/.." && pwd -P)

case "$(uname -s)" in
    Linux) platform=linux ;;
    Darwin) platform=macos ;;
    *) echo '仅支持在 Linux 或 macOS 运行器生成原生部署包。' >&2; exit 1 ;;
esac

# 与构建及发布步骤一致，按字节替换，避免依赖运行器的 locale。
safe_tag=$(printf '%s' "$release_tag" | LC_ALL=C sed 's/[^A-Za-z0-9._-]/-/g')
case "$safe_tag" in
    ''|-*|.*) echo '版本标签无效。' >&2; exit 2 ;;
esac
if [ "${#safe_tag}" -gt 128 ]; then
    echo '版本标签过长。' >&2
    exit 2
fi

case "$output_dir" in
    /*) ;;
    *) output_dir="$root/$output_dir" ;;
esac
mkdir -p "$output_dir"
temp_dir=$(mktemp -d "$output_dir/.native-package.XXXXXX")
cleanup() {
    rm -f "$temp_dir/package.tar" "$temp_dir/package.tar.gz"
    rmdir "$temp_dir"
}
trap cleanup 0
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

archive="$output_dir/lullomi-$safe_tag-native-$platform.tar.gz"
git -C "$root" archive \
    --format=tar \
    --prefix="lullomi-$safe_tag/" \
    --output="$temp_dir/package.tar" \
    HEAD -- README.md lullomi.sh deploy apps/lullomi-server apps/lullomi-web sql 'doc/*.md'
gzip -n -f "$temp_dir/package.tar"
mv "$temp_dir/package.tar.gz" "$archive"
printf '%s\n' "$archive"
