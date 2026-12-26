#!/bin/sh
# Looks after the shared log folder. Our Python services and SurrealDB rotate their own files; nginx,
# Redis and Ollama do not, so this copies a large file aside and empties the original.
LOGS="${LOGS:-/logs}"
MAX_KB="${MAX_KB:-20480}"
KEEP_DAYS="${KEEP_DAYS:-14}"

tidy() {
    for file in "$LOGS"/web.jsonl "$LOGS"/web-error.log "$LOGS"/redis.log "$LOGS"/ollama.log; do
        [ -f "$file" ] || continue
        if [ "$(du -k "$file" | cut -f1)" -gt "$MAX_KB" ]; then
            cp -p "$file" "$file.1" && : > "$file"
        fi
    done
    find "$LOGS" -maxdepth 1 -type f \( -name '*.log*' -o -name '*.jsonl*' \) -mtime +"$KEEP_DAYS" -exec rm -f {} +
}

if [ "$1" = "once" ]; then tidy; exit; fi

# Each service runs as a different user, and all of them write here.
# No sticky bit: with it, Linux stops even root from emptying a file another user owns.
chmod 0777 "$LOGS"
touch /tmp/ready
trap exit TERM INT
while :; do tidy; sleep 3600 & wait $!; done
