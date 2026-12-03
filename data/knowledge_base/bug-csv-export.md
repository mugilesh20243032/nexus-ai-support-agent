# CSV and Excel export errors

## Export never finishes or times out
Exports larger than 100,000 rows run in the background. The customer receives an email with a download link when the file is
ready, usually within 15 minutes. Starting the same export again does not make it faster.

## Garbled characters in Excel
Exports are UTF-8 encoded. Older Excel versions open CSV files as ANSI, which garbles accented characters. Use Data → From
Text/CSV and choose UTF-8, or download the .xlsx format instead.

## Missing columns
Only columns visible in the current view are exported. Show the hidden columns in the view settings, then export again.
