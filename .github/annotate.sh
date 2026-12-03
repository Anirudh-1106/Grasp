#!/usr/bin/env sh
# Publish a failing step's output as GitHub error annotations, so it can be read from the
# public checks API and the run summary without downloading logs. GitHub truncates each
# annotation at about 4 KB, so the end of the output is split into numbered chunks.
#   sh .github/annotate.sh "title" file
title=$1
file=$2
[ -s "$file" ] || exit 0
python3 - "$title" "$file" <<'EOF'
import sys
title, path = sys.argv[1], sys.argv[2]
text = open(path, encoding="utf-8", errors="replace").read()[-28000:]
size = 3500
chunks = [text[i:i + size] for i in range(0, len(text), size)]
for n, chunk in enumerate(chunks, 1):
    msg = chunk.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::error title={title} ({n}/{len(chunks)})::{msg}")
EOF
