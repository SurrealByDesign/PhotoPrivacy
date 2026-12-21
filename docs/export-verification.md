# How PhotoPrivacy Verifies Private Image Exports

A screenshot can look safe in the editor while the file someone sends still contains an address. Two questions drive PhotoPrivacy's export checks. Did the program save the picture the user reviewed? What else went into that file?

## Bind the work to one input

Consider a synthetic directory card. Open it, cover a line, then substitute a different card with the same path, byte count and modification time. A cache keyed by that information could show one picture while a worker reads another.

[SourceBinding](../photos.py) records a SHA-256 of the opened bytes. Later reads check the digest, including when preparing to publish a verified file. Windows sharing rules protect critical reads. A change to metadata alone can invalidate the source. The [replacement tests](../tests/test_rc5_identity.py) also substitute a file after output verification. A failed check must leave no new PNG or JPEG. The original stays separate throughout.

## Follow the edits across tabs

An earlier build could show a solid cover in Redact & Clean and export the original pixels from Quick Clean. The shortest reproduction was to open a fictional contact sheet, apply a black rectangle, switch tabs and save.

RC7 shares a [visual session](../visuals.py) across those paths. Each export takes a revision, checks the source and composes its pixels. A pending selection blocks that photo. A worker cannot publish an older revision after a new edit arrives. A duplicate on another path with a different file identity is a separate input. [Cross-workspace tests](../tests/test_rc7.py) exercise caption edits, batch processing, undo, replacement and edits during verification.

In a separate local check of the packaged RC7, a 900 × 480 synthetic sheet had a rectangle spanning x = 181 through 541 and y = 107 through 185. The reference was reconstructed outside the editor. Both export routes produced identical PNG files. All **28,519 covered pixels** were black and **403,481 other pixels** matched the source. The same exercise included a pending second cover, a crop and rotation, and a same-size source swap.

## Check the file on disk

The compositor discards pixels outside a crop and paints solid covers into the output pixels. Clean exports omit inherited metadata and thumbnails. The writer builds the supported outgoing packets explicitly. Editing a caption can deliberately add one. Blur leaves visual information, and an uncovered edge can still tell a story.

Before the final rename, the app reads the temporary file, checks its structure and expected packets, and decodes it. PNG permits exact pixel comparison. For a newly encoded JPEG the app checks the encoded data against its reference and measures decoded differences, including around redactions. Lossy compression can change colors. An edited picture cannot reuse the original JPEG stream.

The separate check compared 17 PNGs pixel for pixel and two JPEGs against separately encoded masked references at quality 95 and 4:4:4 sampling. These are fixture results. They cannot tell whether the user selected every sensitive detail. A receipt records the result at save time. Earlier copies, the original and files saved elsewhere still need separate handling.

## Repeat the experiment

Run the [focused tests](../TESTING.md) on generated examples. Open the exact named result, zoom in and inspect its metadata separately. The [Windows package](../BUILDING.md) keeps the reader, codecs and catalogs beside the program so the same workflow can run offline. The local RC7 checks used the Windows x64 ZIP, without a network service or a personal photo.
