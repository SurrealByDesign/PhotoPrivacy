# PhotoPrivacy

Make a copy you can share without giving away where you took the photo. PhotoPrivacy is a free, open-source Windows app that removes hidden details and lets you cover private parts of the picture. It works offline and leaves the original file in place.

![Quick Clean showing the camera and location recorded in a fictional lake photo](images/quick-clean.png)

A photo can store more than you see. These extra details, called **metadata**, can include GPS coordinates, the phone manufacturer, camera model, recorded software, date and time, author information and even a small preview of the original picture.

## Start here

**Windows 11 x64 · 1.0.0-rc7 · Public Beta**

PhotoPrivacy is currently in beta. Feedback and bug reports are welcome. Always review exported images before sharing them, and keep your original files.

This is a source-only beta. No Windows executable or portable ZIP has been published. [Build and run PhotoPrivacy](BUILDING.md) or [see the illustrated guide](GETTING-STARTED.md). The public build includes [one device preset](catalog/device-sources.md). You can enter other camera details manually.

## Choose a workspace

### Quick Clean

Drop a JPEG or PNG onto the window or choose **Open photos**. Check which details were detected, then choose **Save clean copy**. By default you get a numbered PNG beside the original. Open the saved copy from the result and check the filename before sharing.

### View & Edit

See what the file actually records. Search **All metadata** for a name, field or value. To keep a caption but remove GPS, choose **Edit metadata**, remove the location and check **Fields to save**. You can also change recorded device details, dates and places. Review omissions and additions before choosing **Save edited copy**. A nearby place is an estimate.

### Redact & Clean

![Two fictional email addresses covered with solid rectangles](images/redact-clean.png)

Crop or rotate the picture. Use a solid rectangle or brush to cover private text with room around the edges. Choose **Apply** after each selection. Blur softens an image and may leave clues or readable letters. Use a solid cover for secrets.

Review at 100%, then save and reopen the flattened copy. Applied picture edits follow the same original across tabs in this session. Finish or cancel pending edits before saving. Resetting the image can uncover details. Earlier copies and other files with the same picture keep their own pixels.

### Batch Clean

Select multiple photos or a folder, include subfolders if needed and choose a separate destination. You can randomize filenames. For test images you can also randomize metadata using synthetic values such as dates and locations. Those values are invented and labeled as synthetic. Leave that option off to remove details. Check individual rows for skips or errors.

## Choose the copy to send

**PNG** keeps the composed pixels exactly. **JPG** and **JPEG** are the same format with different extensions. Quality runs from 1 to 100 and starts at 95. Even 100 can change pixels, especially along a cover. **Match original** chooses the input format. Stick with PNG for text and exact edges.

A normal clean copy drops inherited metadata, including embedded thumbnails. Basic image information such as dimensions remains. Selective edits can retain details. **Verified at save** describes the file the app checked at that moment. Only you can tell whether you covered the right face, sign or reflection. Cleaning cannot guarantee anonymity or hide every sign of editing.

[Privacy and local traces](PRIVACY.md) · [File limits](KNOWN-LIMITATIONS.md) · [Changes](CHANGELOG.md)

## Inspect, report or contribute

Start with [how exports are verified](docs/export-verification.md), the [architecture](docs/architecture.md) or the [source for RC7](SOURCE-ACCESS.md). [Build locally](BUILDING.md) and [run the tests](TESTING.md).

For an ordinary problem, open [GitHub Issues](https://github.com/SurrealByDesign/PhotoPrivacy/issues) and choose **New issue** and use a fictional example. Keep photos, paths and metadata out of reports. For a possible privacy or security failure, [report privately](SECURITY.md). [Feedback guide](FEEDBACK.md) · [Contributing](CONTRIBUTING.md)

[PhotoPrivacy](https://github.com/SurrealByDesign/PhotoPrivacy) by [SurrealByDesign](https://github.com/SurrealByDesign). Original source is licensed under [MPL-2.0](LICENSE). [Data and credits](docs/DATA.md), [artwork](native/ICON-LICENSE.txt) and [third-party components](THIRD-PARTY-NOTICES.md) have separate terms.
