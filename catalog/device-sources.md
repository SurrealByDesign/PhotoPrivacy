# Device preset sources

The public beta includes one iPhone 14 Pro observation. ExifTool 13.68 read the Make, Model, Software and LensModel fields from [1924 Ontario License Plate 190-550 on Wikimedia Commons](https://commons.wikimedia.org/?curid=166909490). The file page credits the photographer and records [CC BY-SA 2.0](https://creativecommons.org/licenses/by-sa/2.0/). Only factual tag values, provenance and the sample hash are included. The photograph is excluded.

The larger RC7 snapshot used the ExifTool Meta Information Repository (Phil Harvey and contributors), GSMArena, Photography Blog and Google Play supported-device mappings. Those records are omitted because their redistribution terms are unresolved. Manual entry remains available. Random device selection has only one possible result.

## Read and reproduce the evidence

`devices.json` stores the source URL, SHA-256 and indexed tag values. To check them independently, obtain the original from the Commons file page and read its four tags with ExifTool. Software records the value in that photo and does not identify the current operating system.

To audit the snapshot against the public source files, first check the relevant site terms and obtain permission where needed. Then run this from the project folder. It downloads the sample temporarily, checks its hash and compares the four recorded tags.

```powershell
.\.venv\Scripts\python.exe -B tools\verify_devices.py
```

For repeat audits, pass `--cache .\public-sample-cache` once, then use the same path with `--offline`. An upstream replacement produces a failed sample-hash check. Normal app operation reads only the local catalog.
