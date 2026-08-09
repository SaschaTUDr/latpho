#!/bin/bash

if [ $# -lt 1 ]; then
    echo "USAGE: $0 INPUT.pdf"
    exit 1
fi

INPDF="$1"
BNAME=$(basename "$INPDF")
BNAME=${BNAME%.*}
if [ ! -f "$INPDF" ]; then
    echo "File not found."
    exit 2
fi
DNAME=/tmp/process

echo "(II) Extracting images from $INPDF"
mkdir -p $DNAME
magick -density 300 "$INPDF" -quality 90 $DNAME/%02d.jpg

for FILE in $DNAME/*.jpg; do
    PAGE=$(basename "$FILE")
    PAGE=$((${PAGE%.jpg}))
    echo "(II) Processing page ${PAGE}"
    python detection.py "$FILE"
    rm -f "$FILE"
done
