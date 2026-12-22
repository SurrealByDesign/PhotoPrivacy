# Device preset sources

The December 21, 2026 catalog contains **198 exact Make/Model pairs** across **182 distinct device models**. Regional model codes can share a retail name. Each selectable Software or LensModel value was read from a sample photo with that exact Make/Model pair.

| Brand | Distinct device models | Exact Make/Model pairs |
|---|---:|---:|
| Apple | 40 | 40 |
| Google | 26 | 26 |
| Samsung | 39 | 52 |
| Motorola | 25 | 26 |
| OnePlus | 9 | 9 |
| Xiaomi / Redmi | 17 | 17 |
| Sony | 26 | 28 |

ExifTool 13.68 read 227 public samples. The catalog contains 164 distinct selectable Software strings across 179 device/software pairings, and 66 distinct LensModel values. 19 device pairs have multiple Software values. No Software value was recorded for 45 pairs, and no LensModel for 143. You can enter those yourself.

## Where the values come from

- **ExifTool Meta Information Repository**, by Phil Harvey and contributors. 190 samples. The repository replaces the main image and shares the original metadata. Each record names the archive member. [Repository description and archives](https://exiftool.org/sample_images.html)
- **Wikimedia Commons.** 37 full-resolution photos, mostly of newer devices. Each record gives the file URL and the page ID, which opens as `https://commons.wikimedia.org/?curid=<pageid>`. The file page has the author and license.
- **Google Play supported devices.** 111 model codes are matched to the manufacturer's marketing name. [Lookup](https://support.google.com/googleplay/answer/1727131) · [Source CSV](https://storage.googleapis.com/play_public/supported_devices.csv)

Only the four recorded tag values, source references and sample hashes are included. No photographs are redistributed. Observations whose sources have restrictive or unconfirmed reuse terms were replaced with samples from Wikimedia Commons. All device models were kept, but some individual software and lens values changed.

## Read and reproduce the evidence

`devices.json` stores the raw strings and URLs once each. Every sample record points to its URL, SHA-256 and the tags read from that file: `IFD0:Make`, `IFD0:Model`, `IFD0:Software` and `ExifIFD:LensModel`. `devices.py` expands these references into read-only records.

8 strings identify editing software, such as GIMP and Snapseed. They are kept as evidence and never suggested. Other software strings appear as recorded, including camera apps and firmware builds. A value shows what one photo contained. It does not establish what a particular phone runs now.

To audit the snapshot against the public source files, run this from the project folder. It downloads temporary originals, checks each hash, rereads the four tags and compares every mapped code with the Google Play data. It pauses between downloads and can take several minutes.

```powershell
.\.venv\Scripts\python.exe -B tools\verify_devices.py
```

For repeat audits, pass `--cache .\public-sample-cache` once, then use the same path with `--offline`. An upstream replacement produces a failed sample-hash check. Normal app operation reads only the local catalog.
