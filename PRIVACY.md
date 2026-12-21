# What stays on your computer

PhotoPrivacy reads the files you choose, looks up places and devices in local catalogs and writes copies on your computer. The app works offline. It does not upload your pictures or automatically send beta feedback. GitHub downloads, issues and private vulnerability reports are separate online activities.

## What cleaning changes

A normal clean export leaves out the original embedded details, such as location, captions and camera information. The file still needs information such as its dimensions. A selective edit can keep personal details. Synthetic mode deliberately adds labeled test data. A random name changes only the filename.

Visible clues survive cleaning. Look for faces, reflections, street signs, names, QR codes and distinctive landmarks. Use a solid cover with a margin. Check every edge at full size in the saved file. Never rely on blur or a verification message alone.

## Copies and local traces

- Originals, earlier exports and files in other folders still exist. A mask on one file will not cover a duplicate elsewhere. Use a separate, local practice folder. Cloud backups and sync tools can copy files independently.
- Applied visual edits follow the same source between tabs until you close the app. **Reset image** can expose what you covered. A saved copy has its changes built into the picture. Open it separately to inspect it.
- The app keeps previews, searches, editing history and receipts in the session. It saves appearance preferences in `%LOCALAPPDATA%\PhotoPrivacy\appearance.json`. After closing the app, you can remove that file to reset them.
- Batch Clean places a `.photoprivacy-batch-output` marker in the destination to recognize it later. Optional summaries, filenames, clipboard contents and copied errors can reveal details. Windows may keep recent items and thumbnails. The app does not erase those records.

## If a result surprises you

Stop sharing it. Keep the original and the copy local. Follow the [private reporting steps](SECURITY.md).
