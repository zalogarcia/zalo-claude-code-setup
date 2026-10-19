#!/bin/bash
# goals-linear-gql.test.sh: the `gql` subcommand of linear.sh, with a fake curl
# on PATH and a fake HOME. No network and no real key.
#
# Proves: the response body comes back, the query and variables are sent, the
# key reaches curl ONLY through the -K config (never argv, stdout or stderr),
# and the exit codes are 0 ok, 1 GraphQL error, 2 usage.
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
pass=0; fail=0
ok() { pass=$((pass + 1)); }
no() { fail=$((fail + 1)); echo "FAIL $1"; }
check() { if eval "$2"; then ok; else no "$1"; fi; }

FAKE_KEY="lin_api_FAKEKEY_do_not_leak_123"
mkdir -p "$tmp/home/.config/linear" "$tmp/bin"
printf '%s\n' "$FAKE_KEY" > "$tmp/home/.config/linear/api-key"
printf 'TST\n' > "$tmp/home/.config/linear/team-key"

# the fake curl: record argv, the -K config it was handed, and the request body
cat > "$tmp/bin/curl" <<'EOF'
#!/bin/bash
printf '%s\n' "$@" >> "$FAKE_DIR/argv.log"
prev=""
for a in "$@"; do
  if [ "$prev" = "-K" ]; then cat "$a" >> "$FAKE_DIR/config.log"; fi
  prev=$a
done
cat > "$FAKE_DIR/body.json"
cat "$FAKE_DIR/response.json"
EOF
chmod +x "$tmp/bin/curl"

run() { HOME="$tmp/home" FAKE_DIR="$tmp" PATH="$tmp/bin:$PATH" "$here/linear.sh" "$@"; }

printf 'query Probe($n: String!) { thing(name: $n) { id } }\n' > "$tmp/q.graphql"
printf '{"n":"alpha"}\n' > "$tmp/v.json"

# 1. a good call
printf '{"data":{"thing":{"id":"t-1"}}}' > "$tmp/response.json"
out=$(run gql "$tmp/q.graphql" "$tmp/v.json" 2> "$tmp/err.log"); code=$?
check "good call exits 0" '[ "$code" -eq 0 ]'
check "good call prints the response" '[ "$(printf "%s" "$out" | jq -r .data.thing.id)" = "t-1" ]'
check "the query is sent" '[ "$(jq -r .query "$tmp/body.json")" = "$(cat "$tmp/q.graphql")" ]'
check "the variables are sent" '[ "$(jq -r .variables.n "$tmp/body.json")" = "alpha" ]'
check "the key reaches curl through the -K config" 'grep -q "Authorization: $FAKE_KEY" "$tmp/config.log"'
check "the key is not in argv" '! grep -q "$FAKE_KEY" "$tmp/argv.log"'
check "the key is not on stdout" '! printf "%s" "$out" | grep -q "$FAKE_KEY"'
check "the key is not on stderr" '! grep -q "$FAKE_KEY" "$tmp/err.log"'

# 2. the query from stdin, no variables
out=$(printf 'query { viewer { id } }' | run gql - 2>> "$tmp/err.log"); code=$?
check "stdin form exits 0" '[ "$code" -eq 0 ]'
check "stdin form sends empty variables" '[ "$(jq -c .variables "$tmp/body.json")" = "{}" ]'

# 3. a GraphQL error
printf '{"errors":[{"message":"Query too complex"}]}' > "$tmp/response.json"
out=$(run gql "$tmp/q.graphql" "$tmp/v.json" 2> "$tmp/err2.log"); code=$?
check "GraphQL error exits 1" '[ "$code" -eq 1 ]'
check "GraphQL error prints no body" '[ -z "$out" ]'
check "GraphQL error is named on stderr" 'grep -q "Query too complex" "$tmp/err2.log"'

# 4. a response that is not JSON
printf '<html>bad gateway</html>' > "$tmp/response.json"
run gql "$tmp/q.graphql" > /dev/null 2> "$tmp/err3.log"; code=$?
check "non JSON response exits 1" '[ "$code" -eq 1 ]'

# 5. usage errors never reach curl
: > "$tmp/argv.log"
run gql "$tmp/missing.graphql" > /dev/null 2>&1; code=$?
check "missing query file exits 2" '[ "$code" -eq 2 ]'
printf '[1,2]' > "$tmp/bad.json"
run gql "$tmp/q.graphql" "$tmp/bad.json" > /dev/null 2>&1; code=$?
check "variables that are not an object exit 2" '[ "$code" -eq 2 ]'
run gql > /dev/null 2>&1; code=$?
check "no arguments exit 2" '[ "$code" -eq 2 ]'
: > "$tmp/empty.graphql"
run gql "$tmp/empty.graphql" > /dev/null 2>&1; code=$?
check "an empty query exits 2" '[ "$code" -eq 2 ]'
check "usage errors made no request" '[ ! -s "$tmp/argv.log" ]'

# 6. the whole run never wrote the key anywhere but the config hand off
check "the key is in no file but the key file and the config log" \
  '[ "$(grep -rl "$FAKE_KEY" "$tmp" | sort | tr "\n" " ")" = "$tmp/config.log $tmp/home/.config/linear/api-key " ]'

echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
