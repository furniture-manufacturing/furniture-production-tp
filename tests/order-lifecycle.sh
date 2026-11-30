#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "$0")/../src/Furniture.Web" && pwd)"
test_dir="$(cd "$(dirname "$0")" && pwd)"
for tool in dotnet python3 initdb pg_ctl psql; do
    command -v "$tool" >/dev/null || { echo "Required command: $tool" >&2; exit 1; }
done

test_root="$(mktemp -d /tmp/furniture-test.XXXXXX)"
app_pid=
cleanup() {
    if [[ -n "$app_pid" ]]; then
        kill "$app_pid" 2>/dev/null || true
        wait "$app_pid" 2>/dev/null || true
    fi
    if [[ -f "$test_root/db/postmaster.pid" ]]; then
        pg_ctl -D "$test_root/db" -m fast -w stop >/dev/null
    fi
    rm -rf -- "$test_root"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

initdb -D "$test_root/db" --auth=trust --username=workshop --no-locale --encoding=UTF8 >/dev/null
pg_ctl -D "$test_root/db" -l "$test_root/db.log" -o "-c listen_addresses= -k $test_root" -w start >/dev/null

cd "$project_dir"
dotnet build --disable-build-servers -p:UseSharedCompilation=false
ASPNETCORE_ENVIRONMENT=Development ASPNETCORE_URLS=http://127.0.0.1:0 \
    ConnectionStrings__FurnitureDb="Host=$test_root;Database=furniture_test;Username=workshop" \
    Logging__LogLevel__Microsoft__EntityFrameworkCore=Warning \
    dotnet bin/Debug/net10.0/Furniture.Web.dll >"$test_root/app.log" 2>&1 &
app_pid=$!

base_url=
for ((attempt=0; attempt<100; attempt++)); do
    base_url="$(sed -n 's/.*Now listening on: \(http:\/\/127\.0\.0\.1:[0-9]*\).*/\1/p' "$test_root/app.log")"
    [[ -z "$base_url" ]] || break
    kill -0 "$app_pid" 2>/dev/null || break
    sleep 0.1
done
if [[ -z "$base_url" ]]; then
    cat "$test_root/app.log" >&2
    exit 1
fi
if ! python3 "$test_dir/order_lifecycle.py" "$base_url" "$test_root"; then
    tail -60 "$test_root/app.log" >&2
    exit 1
fi
