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

echo IIIIIIII Extracting images from pdf
magick -density 300 "$INPDF" -quality 90 /tmp/$BNAME.jpg

for FILE in /tmp/$BNAME-*.jpg; do
    echo "IIIIIIII Processing file ${FILE}"
    python detection.py --dpi 300 "$FILE"
    rm -f "$FILE"
done
