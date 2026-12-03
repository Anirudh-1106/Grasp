#!/usr/bin/env sh
# Publish a failing step's output as one GitHub error annotation, so it can be read from the
# public checks API and the run summary without downloading logs.
#   sh .github/annotate.sh "title" file
title=$1
file=$2
[ -s "$file" ] || exit 0
# Keep the end of the output (where errors are), escape for the workflow-command format.
msg=$(tail -c 30000 "$file" | sed 's/%/%25/g' | sed 's/\r/%0D/g' | awk 'BEGIN{ORS="%0A"} {print}')
echo "::error title=$title::$msg"
