#!/usr/bin/env bash
# Runs on the sandbox VM. Exit 0 iff all health checks pass.
# Emits a JSON receipt on stdout.
set -u

HOSTNAME="$(hostname)"
PASS=()
FAIL=()

check() {
    local id="$1"; shift
    if "$@" >/dev/null 2>&1; then
        PASS+=("$id")
    else
        FAIL+=("$id")
    fi
}

BODY="$(curl -sS --max-time 5 http://localhost/ || true)"
CODE="$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' http://localhost/ || echo 000)"

check http_200                   [ "$CODE" = "200" ]
check body_contains_hello        bash -c "echo \"$BODY\" | grep -qF 'hello from $HOSTNAME'"
check nginx_enabled              bash -c "[ \"$(systemctl is-enabled nginx 2>/dev/null)\" = 'enabled' ]"
check nginx_active               bash -c "[ \"$(systemctl is-active nginx 2>/dev/null)\" = 'active' ]"
check no_default_page            bash -c "! echo \"$BODY\" | grep -q 'Welcome to nginx'"

total=$(( ${#PASS[@]} + ${#FAIL[@]} ))

printf '{"spec":"001_static_nginx","hostname":"%s","passed":%d,"total":%d,"pass_ids":[%s],"fail_ids":[%s]}\n' \
    "$HOSTNAME" "${#PASS[@]}" "$total" \
    "$(printf '"%s",' "${PASS[@]}" | sed 's/,$//')" \
    "$(printf '"%s",' "${FAIL[@]}" | sed 's/,$//')"

[ "${#FAIL[@]}" -eq 0 ]
