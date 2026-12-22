# Desktop architecture

[app.py](../app.py) creates four Tk workspaces and one [VisualSession](../visuals.py). Tk owns the controls. Workers return results to the interface. A session holds draft instructions and revisions in memory.

| Stage | What to inspect |
| --- | --- |
| Open | [photos.py](../photos.py) binds a byte digest and file identity, checks size, handles orientation and color, and converts the working picture to opaque RGB. For HEIC, [heif_file.py](../heif_file.py) reads the file structure, [wic_decoder.py](../wic_decoder.py) has Windows decode the main picture in memory, and [heic_photo.py](../heic_photo.py) applies orientation and color. |
| Inspect | [inspector.py](../inspector.py) calls the [read-only Windows helper](../native/metadata_reader.c) with a single path. Its fixed options invoke local ExifTool via RunPerl. [photo_info.py](../photo_info.py) separates observations, edits and estimates. |
| Compose | [editing.py](../editing.py) replays the current plan on the bound image. Crop removes pixels outside the selection. Opaque tools paint over the selected pixels. Verification checks solid coverage. The flattened export has no editable layers or undo stack. |
| Encode | [photos.py](../photos.py) writes a temporary file using Pillow and selected packets. PNG gets a structural and pixel check. [jpeg_codec.py](../jpeg_codec.py) handles JPEG structure and stream checks. An eligible metadata-only edit may preserve an existing verified JPEG encoding. |
| Publish | The source and visual revision must still agree at publication. A no-overwrite rename publishes the checked file. [receipts.py](../receipts.py) ties the result to an artifact. |
| Batch | [batch_engine.py](../batch_engine.py) scans folders, filters duplicates and outputs, processes rows and reports refusals separately. [synthetic_profiles.py](../synthetic_profiles.py) supplies optional generated values. |
| Look up | [places.py](../places.py) queries the immutable SQLite index. [devices.py](../devices.py) expands the [recorded facts](DATA.md). Neither requires online lookup. |
| Package | [The spec](../packaging/PhotoPrivacy.spec) builds a one-folder Windows application with relative resources. The [build script](../packaging/build_portable.py) checks the locked inputs and assembles notices. |

## Dependency changes

Review changes to the wheel lock, input URLs and SHA-256 values together. Check the selected distribution, bundled native code and notices before changing a pin. Repeat the portable audit and export regressions when packaging changes. Workflow updates are reviewed separately from application dependencies.

## Development and verification

PhotoPrivacy was developed with AI assistance, including implementation, debugging, test preparation and documentation. Review changes against the source, fixtures and observed results. Automated checks cover specific behaviors. They cannot substitute for reviewing the actual saved image or testing on a separate Windows installation.
