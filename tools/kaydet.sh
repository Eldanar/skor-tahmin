#!/usr/bin/env bash
# tahminler/ klasörünü depoya işler. Depoda bu arada başka bir iş kayıt yaptıysa
# en son hali alır ve kayıtları maç maç birleştirir (skor_tahmin/birlestir.py):
# eski kayıtlarla çalışan bir iş yenilerin üzerine yazamaz.
set -u
MSG="$1"
git config user.name "skor-tahmin-bot"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
mkdir -p tahminler
TMP=$(mktemp -d)
cp -r tahminler/. "$TMP/"
for i in 1 2 3 4 5; do
  git fetch -q origin main
  git reset -q --hard origin/main
  python -m skor_tahmin.birlestir "$TMP" tahminler
  git add -A tahminler
  if git diff --cached --quiet; then
    echo "Kaydedilecek değişiklik yok."
    exit 0
  fi
  git commit -q -m "$MSG"
  if git push -q origin HEAD:main; then
    echo "Kaydedildi: $MSG"
    exit 0
  fi
  sleep $((i * 4))
done
echo "Kayıt gönderilemedi" >&2
exit 1
