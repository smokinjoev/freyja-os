#!/usr/bin/env bash
set -euo pipefail

project=freyja-open-webui-atlas
frontend=$project-open-webui-1
staging=freyja-open-webui-staging

if [[ $(hostname -s) != Atlas ]]; then
    printf '%s\n' 'Run this preflight on Atlas.' >&2
    exit 1
fi

containers=$(docker ps -a --filter "label=com.docker.compose.project=$project" \
    --filter 'label=com.docker.compose.service=open-webui' \
    --format '{{.ID}} {{.Names}} {{.Status}}')
if [[ $(awk 'NF { count++ } END { print count+0 }' <<< "$containers") != 1 ]]; then
    printf 'Expected one Compose-managed production frontend, found:\n%s\n' "$containers" >&2
    exit 1
fi

for name in "$frontend" "$staging"; do
    health=$(docker inspect --format '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' "$name")
    if [[ $health != 'running healthy' ]]; then
        printf '%s is %s. Resolve its state before cutover.\n' "$name" "$health" >&2
        exit 1
    fi
done

production_data=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/app/backend/data"}}{{.Source}}{{end}}{{end}}' "$frontend")
staging_data=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/app/backend/data"}}{{.Source}}{{end}}{{end}}' "$staging")
if [[ -z $production_data || -z $staging_data || $production_data == "$staging_data" ]]; then
    printf '%s\n' 'Production and staging must have separate application data mounts.' >&2
    exit 1
fi

printf 'Production '
curl -fsS --max-time 5 http://127.0.0.1:3001/api/version
printf '\nStaging '
curl -fsS --max-time 5 http://127.0.0.1:3009/api/version
printf '\n'
