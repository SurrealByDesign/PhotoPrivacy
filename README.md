# PhotoPrivacy

[![Windows checks](https://github.com/SurrealByDesign/PhotoPrivacy/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/SurrealByDesign/PhotoPrivacy/actions/workflows/windows.yml)

Make a copy of a photo without its recorded location. PhotoPrivacy is a free, open-source Windows app that removes hidden details and lets you cover private parts of the picture. It works offline and leaves the original file in place.

![Quick Clean showing the camera and location recorded in a fictional lake photo](images/quick-clean.png)

A photo can store more than you see. These extra details, called **metadata**, can include GPS coordinates, the phone or camera model, software, date and time, author information and even a small preview of the original picture.

## Download

**[Download PhotoPrivacy for Windows (ZIP)](https://github.com/SurrealByDesign/PhotoPrivacy/releases/download/v1.0.0-rc10/PhotoPrivacy-Windows-x64-1.0.0-rc10.zip)** · [Release notes and checksum](https://github.com/SurrealByDesign/PhotoPrivacy/releases/tag/v1.0.0-rc10)

1. Download the Windows ZIP.
2. Right-click it, choose **Extract All** and pick a folder.
3. Open the extracted **PhotoPrivacy** folder and double-click **PhotoPrivacy.exe**.

It is a portable app, so there is nothing to install. This public beta is not code-signed, and Windows may warn about an unknown publisher. Leave your security settings on, and compare the ZIP's SHA-256 with the one on the release page before deciding to run it. The [illustrated guide](GETTING-STARTED.md) walks through a first copy.

## Before you start

- **Windows 11 x64**, version 1.0.0-rc10, public beta.
- **Opens JPEG, PNG and HEIC photos**, including the default format on many iPhones. Saves PNG or JPEG.
- **HEIC needs two Microsoft extensions in Windows.** Some PCs already have them. If the app says they are missing, get the free [HEIF Image Extension](https://apps.microsoft.com/detail/9pmmsr1cgpwg) and the [HEVC Video Extensions](https://apps.microsoft.com/detail/9nmzlz57r3t7), which Microsoft may charge a small amount for. PhotoPrivacy does not include or install them. JPEG and PNG work without them.
- **HEIC copies hold only the main picture**, in standard range. HDR information, depth maps and extra pictures are left out, and the app tells you when that applies.

**Check every copy yourself.** PhotoPrivacy does not guarantee anonymity, confidentiality or protection against identification. Keep your original files, and look at each exported image before you share it.

PhotoPrivacy is provided as-is under [MPL-2.0](LICENSE). The warranty disclaimer and limitation of liability in Sections 6 and 7 apply to the extent permitted by applicable law.

## Four workspaces

| Workspace | Use it to |
| --- | --- |
| **Quick Clean** | Remove hidden details from one photo or a few |
| **View & Edit** | See what a photo records, then keep, change or remove individual details |
| **Redact & Clean** | Crop, rotate or cover part of the picture |
| **Batch Clean** | Clean a whole folder |

### Quick Clean

Drop a photo onto the window or choose **Open photos**. Check what was detected, then choose **Save clean copy**. You get a new, numbered PNG beside the original.

### View & Edit

Search **All metadata** for a name, field or value. To keep a caption but remove GPS, choose **Edit metadata**, remove the location and check **Fields to save**. You can also fill in device, software, lens and place details from the offline catalogs. Then choose **Save edited copy**.

### Redact & Clean

![Two fictional email addresses covered with solid rectangles](images/redact-clean.png)

Cover private text with a solid rectangle or brush, leaving room around the edges, and choose **Apply**. Use solid covers for secrets. Blurred text can sometimes still be read. Applied covers follow the photo when you switch tabs. **Reset image** uncovers it again.

### Batch Clean

Choose photos or a folder and a separate destination. Check the results for skipped or failed files. Covers you draw on one file do not apply to other copies of the same picture.

## Removing details or replacing them

**Removing is the default.** A clean copy leaves out the original metadata, including embedded thumbnails. Only basics such as the image dimensions remain.

Two options are off until you choose them:

- **Randomize filenames** gives each copy a random name. Original names and numbered sequences can hint at when photos were taken or which ones belong together.
- **Randomize metadata (synthetic)** removes the original details, then adds invented ones such as a device, date or place. It is meant for sample files and for testing software that expects metadata. The copy is labeled as synthetic.

Synthetic metadata does not make a photo anonymous, and it is not evidence of where, when or how a photo was made. To share a photo privately, leave it off.

## Choosing a format

**PNG** keeps the pixels exactly and is best for text and covered areas. **JPG** and **JPEG** are the same format and make smaller files, but compression can change colors, especially along the edge of a cover. **Match original** uses the input format, except that HEIC photos save as JPEG. PhotoPrivacy does not write HEIC.

## What it cannot do

**Verified at save** means the app checked that file as it was saved. It cannot tell whether you covered the right face, sign or reflection. Removing metadata does not guarantee anonymity or hide every sign of editing. Read [privacy and local traces](PRIVACY.md) and the [file limits](KNOWN-LIMITATIONS.md).

## How it is built

PhotoPrivacy is a Python and Tk desktop app with two small native Windows helpers.

- **Originals are never overwritten.** Each copy is written to a temporary file, checked, then renamed to an unused name.
- **Changed files are caught.** Each source is tied to a SHA-256 of the bytes you opened. If the file is replaced during editing or saving, that copy stops.
- **Exports are read back before you get them.** The app checks the file's structure, metadata and pixels. A copy that fails is not published.
- **Covers hold across workspaces.** An earlier build could show a cover in one tab and export the uncovered picture from another. [How exports are verified](docs/export-verification.md) explains the defect, the fix and the checks that guard against it.
- **It runs offline.** Metadata reading, place search and device presets all use local files. Windows decodes HEIC photos on your computer.
- **Regression tests drive the real interface.** They use generated photos and inspect the saved files. [Build from source](BUILDING.md) or [run the tests](TESTING.md).

The [architecture notes](docs/architecture.md) map these steps to the code. PhotoPrivacy was developed with AI assistance, including implementation, debugging, test preparation and documentation.

## Help and contributing

For an ordinary problem, open a [GitHub issue](https://github.com/SurrealByDesign/PhotoPrivacy/issues) using a fictional example. Keep real photos, paths and metadata out of it. [Report privacy or security problems privately](SECURITY.md).

[Feedback](FEEDBACK.md) · [Contributing](CONTRIBUTING.md) · [Changes](CHANGELOG.md)

PhotoPrivacy by [SurrealByDesign](https://github.com/SurrealByDesign). Original source is licensed under [MPL-2.0](LICENSE). [Data](docs/DATA.md), [artwork](native/ICON-LICENSE.txt) and [third-party components](THIRD-PARTY-NOTICES.md) have separate terms.
