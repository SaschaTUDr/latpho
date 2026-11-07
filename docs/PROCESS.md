# Printing

Run these commands from the repository root after building the sheets as
described in [README.md](../README.md).

Generate each session separately: session 1 contains D-E; session 2 contains A-C.
Use A4, actual size (no scaling), duplex printing, and long-edge binding. Each
worksheet's two sides are consecutive PDF pages. Check a duplex proof first.
Use the generated CSV manifest to check worksheet and page counts. Initial PDFs
with graph supplements should use the graph settings for the whole packet;
pure regular batches can use the regular settings below. Do not insert separator
pages within a PDF, since they would change the front/back pairing.

## Regular worksheets

`lpr -Pta3508ci -o media=A4 -o sides=two-sided-long-edge -o KCEcoprint=Off -o ColorModel=Gray build/worksheets/session-1/spares-regular.pdf`

## Graphing worksheets

`lpr -Pta3508ci -o media=A4 -o sides=two-sided-long-edge -o KCEcoprint=Off -o ColorModel=Gray -o KSCREENMODE=High build/worksheets/session-1/initial-grade-9.pdf`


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
