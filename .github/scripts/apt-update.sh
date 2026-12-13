#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Refresh apt's package index on a CI runner using only Ubuntu's own archive.
#
# Hosted runner images ship extra package sources (for example
# packages.microsoft.com) that no job here installs from. When one of them
# answers 403 or serves a stale signature, `apt-get update` exits 100 and the
# job dies before its own installs run. This script sets those sources aside,
# decided by the host each source points at, logs what it set aside, and then
# refreshes the index with bounded retries. It fails loudly when the Ubuntu
# archive itself still cannot be refreshed.
#
# Usage: bash .github/scripts/apt-update.sh [extra apt-get update options, e.g. -qq]
# APT_UPDATE_ETC (default /etc/apt) and APT_UPDATE_SET_ASIDE_ONLY=1 exist for tests.
set -euo pipefail

etc=${APT_UPDATE_ETC:-/etc/apt}
if [[ $(id -u) -ne 0 && -z ${APT_UPDATE_ETC:-} ]]; then
  exec sudo -- bash "$0" "$@"
fi

# Hosts that belong to Ubuntu's own archive (including its mirrors and
# Launchpad PPAs, which Canonical serves). Everything else is third-party.
kept_host() {
  local host=${1,,}
  [[ $host == ubuntu.com || $host == *.ubuntu.com ||
     $host == launchpadcontent.net || $host == *.launchpadcontent.net ||
     $host == launchpad.net || $host == *.launchpad.net ]]
}

# Print the hosts a single URI refers to, one per line. Local URIs (file:,
# cdrom:) print "local" and URIs this script cannot read print "?"; both are
# kept, so only a source positively pointing at another host is set aside.
# A mirror+file: URI expands to the hosts it lists.
uri_hosts() {
  local uri=$1 rest
  case $uri in
    mirror+file:*)
      rest=${uri#mirror+file:}
      rest=${rest#//}
      if [[ -r $rest ]]; then
        local line
        while IFS= read -r line || [[ -n $line ]]; do
          line=${line%%[[:space:]]*}
          [[ -z $line || $line == \#* ]] && continue
          uri_hosts "$line"
        done < "$rest"
      else
        echo "?"
      fi
      ;;
    mirror+*|mirror:*) uri_hosts "${uri#mirror}" ;;
    file:*|cdrom:*|copy:*) echo local ;;
    *://*)
      rest=${uri#*://}
      rest=${rest%%/*}
      rest=${rest##*@}
      rest=${rest%%:*}
      echo "${rest:-?}"
      ;;
    *) echo "?" ;;
  esac
}

# Succeeds when every host behind the given URIs is local or Ubuntu's own.
uris_kept() {
  local uri host
  for uri in "$@"; do
    while IFS= read -r host; do
      [[ $host == local || $host == '?' ]] && continue
      kept_host "$host" || return 1
    done < <(uri_hosts "$uri")
  done
}

uri_summary() {
  local uri
  for uri in "$@"; do uri_hosts "$uri"; done | sort -u | paste -sd, -
}

set_aside=0

# One-line format (sources.list, *.list): comment out third-party lines.
handle_list() {
  local file=$1 out line body uri changed=0
  out=$(mktemp)
  while IFS= read -r line || [[ -n $line ]]; do
    body=${line%%#*}
    if [[ $body =~ ^[[:space:]]*deb(-src)?[[:space:]]+(\[[^]]*\][[:space:]]+)?([^[:space:]]+) ]]; then
      uri=${BASH_REMATCH[3]}
      if ! uris_kept "$uri"; then
        echo "apt-update: set aside $(uri_summary "$uri") from $file: $line"
        printf '# set aside by apt-update.sh: %s\n' "$line" >> "$out"
        changed=1
        set_aside=$((set_aside + 1))
        continue
      fi
    fi
    printf '%s\n' "$line" >> "$out"
  done < "$file"
  if (( changed )); then cat "$out" > "$file"; fi
  rm -f "$out"
}

# deb822 format (*.sources): mark third-party stanzas "Enabled: no".
handle_sources() {
  local file=$1 out changed=0
  local -a stanza=() uris=() more=()
  local enabled=yes field=
  out=$(mktemp)

  flush() {
    (( ${#stanza[@]} )) || return 0
    local line
    if [[ ${enabled,,} != no && ${#uris[@]} -gt 0 ]] && ! uris_kept "${uris[@]}"; then
      echo "apt-update: set aside $(uri_summary "${uris[@]}") from $file (URIs: ${uris[*]})"
      printf 'Enabled: no\n' >> "$out"
      for line in "${stanza[@]}"; do
        [[ $line =~ ^[Ee]nabled: ]] && continue
        printf '%s\n' "$line" >> "$out"
      done
      changed=1
      set_aside=$((set_aside + 1))
    else
      printf '%s\n' "${stanza[@]}" >> "$out"
    fi
    stanza=(); uris=(); enabled=yes; field=
  }

  local line value
  while IFS= read -r line || [[ -n $line ]]; do
    if [[ -z ${line//[[:space:]]/} ]]; then
      flush
      printf '%s\n' "$line" >> "$out"
      continue
    fi
    stanza+=("$line")
    [[ $line == \#* ]] && continue
    if [[ $line =~ ^([A-Za-z0-9-]+):[[:space:]]*(.*)$ ]]; then
      field=${BASH_REMATCH[1],,}
      value=${BASH_REMATCH[2]}
      case $field in
        uris) read -r -a more <<< "$value"; uris+=("${more[@]}") ;;
        enabled) enabled=${value%%[[:space:]]*} ;;
      esac
    elif [[ $line == [[:space:]]* && $field == uris ]]; then
      read -r -a more <<< "$line"; uris+=("${more[@]}")
    fi
  done < "$file"
  flush
  if (( changed )); then cat "$out" > "$file"; fi
  rm -f "$out"
}

shopt -s nullglob
[[ -f $etc/sources.list ]] && handle_list "$etc/sources.list"
for file in "$etc"/sources.list.d/*.list; do handle_list "$file"; done
for file in "$etc"/sources.list.d/*.sources; do handle_sources "$file"; done
echo "apt-update: $set_aside third-party source(s) set aside"

if [[ ${APT_UPDATE_SET_ASIDE_ONLY:-} == 1 ]]; then
  exit 0
fi

# Each attempt but the last treats any download warning as a failure, so a
# transient mirror hiccup is retried. The last attempt accepts warnings (apt
# then keeps the index it already has, as a plain `apt-get update` would) but
# still fails on errors such as a missing or badly signed Release file.
attempts=3
for attempt in $(seq 1 "$attempts"); do
  strict=(--error-on=any)
  (( attempt == attempts )) && strict=()
  if apt-get -o Acquire::Retries=3 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 \
      update "${strict[@]}" "$@"; then
    if (( attempt > 1 )); then
      echo "::warning::apt-get update needed $attempt attempts; see the messages above"
    fi
    exit 0
  fi
  if (( attempt < attempts )); then
    echo "apt-update: apt-get update failed (attempt $attempt of $attempts); retrying in $((attempt * 15))s" >&2
    sleep $((attempt * 15))
  fi
done
echo "::error::apt-get update failed $attempts times against Ubuntu's own archive" >&2
exit 1
