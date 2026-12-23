#!/bin/sh
# Daily ntfy push when address-book tips with status 'nieuw' are waiting. Counts only, no content.
# The topic is the one Atlas Westerwolde uses, secret in ~/.config/atlas-ntfy-topic on the VPS.
set -eu
topic=$(cat "$HOME/.config/atlas-ntfy-topic")
for book in 1926 1854; do
  db="/srv/data/groningen-$book/feedback.sqlite"
  [ -f "$db" ] || continue
  n=$(python3 -c 'import sqlite3,sys; print(sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True).execute("select count(*) from tips where status = ?", ["nieuw"]).fetchone()[0])' "$db")
  [ "$n" -gt 0 ] || continue
  curl -fsS -H "Title: Adresboek $book" -H "Tags: speech_balloon" \
    -H "Click: https://groningen-$book.lieuwejongsma.nl/nl/admin/tips" \
    -d "$n nieuwe tip(s) wachten op verwerking." "https://ntfy.sh/$topic" >/dev/null
done
