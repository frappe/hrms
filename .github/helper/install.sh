#!/bin/bash

set -eo pipefail

export PATH="$HOME/pilot/bin:$HOME/.local/bin:$PATH"
export UV_PYTHON="${UV_PYTHON:-3.14}"
if [ -n "${GITHUB_PATH:-}" ]; then
    printf '%s\n' "$HOME/pilot/bin" "$HOME/.local/bin" >> "$GITHUB_PATH"
fi

githubbranch=${GITHUB_BASE_REF:-${GITHUB_REF##*/}}
frappeuser=${FRAPPE_USER:-"frappe"}

resolve_branch() {
    local repo="$1" candidate="$2"
    if [ -n "$candidate" ] && git ls-remote --exit-code --heads "https://github.com/${frappeuser}/${repo}" "refs/heads/$candidate" >/dev/null 2>&1; then
        echo "$candidate"
    else
        echo "develop"
    fi
}

INSTALL_STAGE="${INSTALL_STAGE:-all}"

install_whktml() {
    command -v wkhtmltopdf >/dev/null 2>&1 && return 0
    wget -q -O /tmp/wkhtmltox.tar.xz https://github.com/frappe/wkhtmltopdf/raw/master/wkhtmltox-0.12.3_linux-generic-amd64.tar.xz
    tar -xf /tmp/wkhtmltox.tar.xz -C /tmp
    sudo mv /tmp/wkhtmltox/bin/wkhtmltopdf /usr/local/bin/wkhtmltopdf
    sudo chmod o+x /usr/local/bin/wkhtmltopdf
}
wkhtml_pid=""
if [ "$INSTALL_STAGE" = "all" ] || [ "$INSTALL_STAGE" = "bench" ]; then
    install_whktml &
    wkhtml_pid=$!

    bench_dir="$HOME/pilot/benches/frappe-bench"
    if [ "${BENCH_HIT:-false}" = "true" ] && [ -x "$bench_dir/env/bin/python" ] && [ -d "$bench_dir/apps/hrms" ]; then
        cd "$bench_dir" || exit 1
        git -C apps/hrms fetch --no-tags --depth 1 "${GITHUB_WORKSPACE}" HEAD
        git -C apps/hrms checkout -f FETCH_HEAD
        git -C apps/hrms clean -fdx
        missing_pkgs=()
        command -v redis-server >/dev/null 2>&1 || missing_pkgs+=(redis-server)
        command -v mariadb >/dev/null 2>&1 || missing_pkgs+=(mariadb-client)
        ldconfig -p | grep -q libmariadb.so.3 || missing_pkgs+=(libmariadb3)
        if [ "${#missing_pkgs[@]}" -gt 0 ]; then
            sudo apt-get update -qq && sudo apt-get install -y -qq --no-install-recommends "${missing_pkgs[@]}"
        fi
        command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/install.sh | sh
    else
        frappebranch="$(resolve_branch frappe "${FRAPPE_BRANCH:-$githubbranch}")"
        erpnextbranch="$(resolve_branch erpnext "${ERPNEXT_BRANCH:-$githubbranch}")"
        paymentsbranch="$(resolve_branch payments "${PAYMENTS_BRANCH:-${githubbranch%"-hotfix"}}")"
        lendingbranch="develop"

        curl -fsSL https://raw.githubusercontent.com/frappe/pilot/develop/install.sh | sh -s -- --ci

        pilot new frappe-bench --frappe-branch "${frappebranch}"
        pilot -b frappe-bench set-bench-config python "3.14"
        pilot -b frappe-bench set-bench-config admin_allow_site_to_pilot_communication false
        pilot -b frappe-bench set-bench-config watch_apps_js false
        pilot -b frappe-bench set-bench-config mariadb_existing true
        pilot -b frappe-bench set-bench-config mariadb_host 127.0.0.1
        pilot -b frappe-bench set-bench-config mariadb_port 3306
        pilot -b frappe-bench set-bench-config mariadb_admin_user root
        pilot -b frappe-bench set-bench-config mariadb_password root
        pilot -b frappe-bench init

        cd "$bench_dir" || exit 1
        uv pip install --python env/bin/python -e "apps/frappe[test]"
        pilot get-app "https://github.com/${frappeuser}/payments" --branch "$paymentsbranch" --skip-assets
        pilot get-app "https://github.com/${frappeuser}/erpnext" --branch "$erpnextbranch" --skip-assets
        pilot get-app "https://github.com/${frappeuser}/lending" --branch "$lendingbranch" --skip-assets
        pilot get-app "${GITHUB_WORKSPACE}" --branch "$GITHUB_SHA" --skip-assets
    fi

    printf '[client]\nskip-ssl\n' > ~/.my.cnf
    mariadb --host 127.0.0.1 --port 3306 -u root -proot -e "SET GLOBAL character_set_server = 'utf8mb4'; SET GLOBAL collation_server = 'utf8mb4_unicode_ci'; SET GLOBAL innodb_snapshot_isolation = OFF; SET GLOBAL innodb_flush_log_at_trx_commit = 0; SET GLOBAL sync_binlog = 0; SET GLOBAL innodb_buffer_pool_size = 536870912; SET GLOBAL table_open_cache = 4000; SET GLOBAL innodb_adaptive_hash_index = OFF; SET GLOBAL innodb_stats_on_metadata = OFF"

    [ -n "$wkhtml_pid" ] && wait "$wkhtml_pid"
    [ "$INSTALL_STAGE" = "bench" ] && exit 0
fi

cd "$HOME/pilot/benches/frappe-bench" || exit 1
pilot build --apps hrms --force

jq '. + {root_login: "root", root_password: "root"}' \
    sites/common_site_config.json > "${RUNNER_TEMP:-/tmp}/common_site_config.json"
mv "${RUNNER_TEMP:-/tmp}/common_site_config.json" sites/common_site_config.json

pilot -b frappe-bench start > "${RUNNER_TEMP:-/tmp}/pilot.log" 2>&1 &
curl --fail --silent --show-error --retry 30 --retry-connrefused --retry-delay 1 \
    http://127.0.0.1:7000/api/v1/health

site_name="${SITE_NAME:-test_site}"
snapshot_dir="/home/runner/.cache/hrms-mariadb-site"
if [ "${SITE_HIT:-false}" = "true" ] && [ -f "$snapshot_dir/dump.sql" ] && [ -d "$snapshot_dir/$site_name" ]; then
    rm -rf "sites/$site_name"
    cp -a "$snapshot_dir/$site_name" "sites/$site_name"
    db_name=$(jq -r '.db_name' "sites/$site_name/site_config.json")
    db_pass=$(jq -r '.db_password' "sites/$site_name/site_config.json")
    mariadb --host 127.0.0.1 --port 3306 -u root -proot -e "CREATE DATABASE IF NOT EXISTS \`${db_name}\`; CREATE USER IF NOT EXISTS '${db_name}'@'%' IDENTIFIED BY '${db_pass}'; GRANT ALL PRIVILEGES ON \`${db_name}\`.* TO '${db_name}'@'%'; FLUSH PRIVILEGES;"
    mariadb --host 127.0.0.1 --port 3306 -u root -proot "$db_name" < "$snapshot_dir/dump.sql"
    pilot frappe --site "$site_name" disable-scheduler
    pilot frappe --site "$site_name" migrate
else
    pilot new-site "$site_name" --admin-password admin --apps frappe payments erpnext lending hrms --skip-assets
    pilot frappe --site "$site_name" disable-scheduler
    jq '. + {
        allow_tests: true,
        use_mysqlclient: 1,
        host_name: "http://test_site:8000",
        auto_email_id: "test@example.com",
        mail_server: "smtp.example.com",
        mail_login: "test@example.com",
        mail_password: "test",
        throttle_user_limit: 100
    }' "sites/$site_name/site_config.json" > "${RUNNER_TEMP:-/tmp}/site_config.json"
    mv "${RUNNER_TEMP:-/tmp}/site_config.json" "sites/$site_name/site_config.json"
    db_name=$(jq -r '.db_name' "sites/$site_name/site_config.json")
    rm -rf "$snapshot_dir"
    mkdir -p "$snapshot_dir"
    cp -a "sites/$site_name" "$snapshot_dir/$site_name"
    mariadb-dump --host 127.0.0.1 --port 3306 -u root -proot --single-transaction "$db_name" > "$snapshot_dir/dump.sql"
fi
