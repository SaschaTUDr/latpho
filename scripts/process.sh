#!/bin/zsh

# Processes scanned images from a folder
# JPEG format is expected
#
# @param input folder

if [ $# -lt 1 ]; then
    echo "usage: $0 directory"
    exit 1
fi

DIR="$1"
DIR=${DIR:a}
SCRIPT_DIR=${0:A:h}

if [ ! -d "$DIR" ]; then
    echo "Directory not found"
    exit 2
fi

if [ $(find "$DIR" -name '*.jpg' | wc -l) -eq 0 ]; then
    echo "No .jpg files in the directory"
    exit 3
fi

>&2 echo "(II) Job started at $(date -Iseconds)"

for FILE in "$DIR"/*.jpg; do
    >&2 echo "(II) Processing ${FILE}"
    python "$SCRIPT_DIR/detection.py" "$FILE"
done

>&2 echo "(II) Job finished at $(date -Iseconds)"

