# Changes in PhotoPrivacy

## 1.0.0-rc10 · Public Beta

- HEIC and HEIF photos are now decoded by Windows instead of a decoder inside the package. This needs Microsoft's HEIF Image Extension and HEVC Video Extensions, which some PCs already have. The app explains what is missing, and Help links to both.
- PhotoPrivacy checks the installed extensions with a small test picture before it uses them. JPEG and PNG photos never depend on them.
- Some less common HEIC files that Windows cannot convert reliably are refused with a message. See [known limitations](KNOWN-LIMITATIONS.md).

## 1.0.0-rc9 · Public Beta (withdrawn)

- All four workspaces now open HEIC and HEIF photos, the default format on many iPhones. Copies are saved as PNG or JPEG.
- **Match original** saves a HEIC photo as JPEG and says so. PhotoPrivacy does not write HEIC.
- Only the main picture is copied, upright and in standard range. The app tells you when a file also holds HDR information, a depth map or other pictures that will not be kept.
- The package adds a HEIC decoder built from source without an encoder. Its source is a separate download.

## 1.0.0-rc8 · Public Beta

First version with a [ready-made Windows download](https://github.com/SurrealByDesign/PhotoPrivacy/releases/tag/v1.0.0-rc8).

- Device presets again cover 182 models and 198 manufacturer/model combinations, with 164 software and 66 lens values. Some values now come from different [sample photos](catalog/device-sources.md).
- The public test suite again covers the full set of device models and software versions, and runs in GitHub Actions.
- The two native helpers are now built with GCC. They behave as before, without Control Flow Guard, which that compiler does not offer.
- The metadata reader leaves out an optional big-number module, GNU MP, that the app never used. Reading results are unchanged.
- The package includes fuller license notices. Source for the reader components is a separate download.

## 1.0.0-rc7 · Public Beta

- Applied covers, crops and rotations now follow the same original when you save through another tab during the session.
- A pending picture edit blocks saving that photo until you finish or cancel it. A folder run can still process other files.
- Resetting the picture warns that covered details can become visible across tabs. Check the saved copy again after any change.

See the [limits](KNOWN-LIMITATIONS.md) for cases to check.
