# Printing

Run these commands from the repository root after building the sheets as
described in [README.md](../README.md).

## Regular worksheets

`lpr -Pta3508ci -o KCEcoprint=Off -o ColorModel=Gray build/answer_sheet.pdf`

## Graphing worksheets

`lpr -Pta3508ci -o KCEcoprint=Off -o ColorModel=Gray -o KSCREENMODE=High build/answer_sheet.pdf`


# Scanning

| Option          | Value              |
| --------------- | ------------------ |
| Colour          | Greyscale          |
| Resolution      | (300 × 300) dpi    |
| Sides           | 2-sided            |
| File format     | JPEG               |
| Contrast        | +2                 |
| File name entry | `<room>-<session>` |
|                 | e.g. 204-1         |
