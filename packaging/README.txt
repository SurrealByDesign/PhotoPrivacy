PhotoPrivacy 1.0.0-rc10
Portable public beta for Windows 11 x64

GET STARTED
Right-click the ZIP in File Explorer and choose Extract All. Open the
extracted PhotoPrivacy folder and double-click PhotoPrivacy.exe. Keep the
whole folder together if you move it to another drive. Python, an internet
connection and administrator access are unnecessary.

IF WINDOWS SHOWS A WARNING
This beta has no code-signing certificate, so Windows may say "Windows
protected your PC" or show an unknown publisher. That means Windows does
not recognize the file. It does not say whether the file is safe. Leave
your security settings on. Check that you downloaded the ZIP from
https://github.com/SurrealByDesign/PhotoPrivacy/releases and that its
SHA-256 matches the one published there. If it matches and you choose to
trust it, select More info, then Run anyway. If your antivirus reports a
specific threat, do not run the app. Report it as described in SECURITY.md
on the project page.

CLEAN A PHOTO
In Quick Clean, drop a still JPEG, PNG or HEIC and choose Save clean copy.
The default is a numbered PNG beside your original. Advanced options
change the destination, format, JPEG quality and naming. With 2 to 10
photos use the selector to clean one at a time. Larger selections open
Batch Clean. Use Compare to check the actual saved file.

In Redact & Clean, drop a still JPEG, PNG or HEIC onto the window, or choose
Open photos. Choose a destination, then save. The main Save button exports
all open photos. To export just one, select it, choose Review selected,
then Save reviewed copy. Verify the count before saving. Add photos
keeps your current work. Open photos replaces the collection.

Originals stay in place. Show in folder checks the saved file again
before selecting it. A different destination needs its own export.
If a saved file changes or goes missing, save a fresh copy and check
which file you share. Receipts last only for the current session.
For a supported iPhone JPEG with an HDR gain map, the app uses the
standard dynamic range photo. The exported file omits the gain map.

HEIC PHOTOS
PhotoPrivacy opens HEIC and HEIF photos and saves copies as PNG or JPEG.
It never writes HEIC, so Match original format saves a JPEG. The copy holds
only the main picture, in standard range. Depth maps, HDR information and
other pictures in the file are left out. The app says so when it finds them.
Windows does the HEIC decoding, on this computer. It needs two Microsoft
extensions that some PCs already have. Help in the app links to them:
  HEIF Image Extension (free)
  https://apps.microsoft.com/detail/9pmmsr1cgpwg
  HEVC Video Extensions (Microsoft may charge a small amount)
  https://apps.microsoft.com/detail/9nmzlz57r3t7
PhotoPrivacy does not include or install them. JPEG and PNG photos work
without them.

HIDE SOMETHING VISIBLE
Crop lets you drag around the part to keep. Choose Apply. Use Rectangle,
Brush or Stamp to cover a name, face or address with solid color. Zoom in
to check small text. Undo reverses the last edit in this session. Blur can
leave text or faces recognizable. Use solid coverage for sensitive details.
Choose Review to inspect the composed picture before saving.

In this session, all four workspaces include applied visual edits on the
same source. Finish or cancel pending edits in Redact & Clean before
saving. Reset image restores the original across workspaces and can make
covered details visible again. Original tags remain available for inspection.
An edited JPEG with visual changes must be encoded again. A saved copy
opens as a separate, flattened photo. Closing the app ends this session.

If another app changes a file, PhotoPrivacy stops that copy. Restore the
original file at the same location and select it again to keep your edits.
To work on a replacement in Redact & Clean, remove the old photo from the
session and open the new file. Check it again and redraw any masks.
A verification receipt describes the copy at the time it was saved.

EDIT METADATA
View & Edit opens original photos directly. Expand Overview sections
or search All metadata. Nearby places are estimates within 100 km from
the offline catalog, never addresses. An incomplete inspection cannot
confirm absence. Switch to Edit metadata for a new copy containing only
the proposed supported fields. Other tags are omitted. Check Review
changes, including GPS precision and any JPEG re-encoding. Add a field,
or choose a device or location from the offline catalogs. You can also
enter coordinates yourself. Choose Apply to fields after using presets.
Review Fields to save, then choose Save edited copy. The new file is saved
beside the photo you opened. That folder must be writable.
Show source tags lists data from the file on disk. In a short window, select
Fields to save to return to the values for your new copy.

CLEAN A WHOLE FOLDER
Drop the folder onto the app or choose Select folder in Batch Clean.
Include subfolders if needed. Choose a separate Destination and Start
batch. Pending edits block only the affected item. Pause, resume or cancel
from the queue. Only copies counted as verified passed the checks in
that run. Retry failed files repeats only the failed items.
Keeping the folder structure retains the original directory names.
Hover over a shortened name, folder or result to read it in full. Choose
File details or double-click a row for the original path, result and any
next steps. Copy error copies the reason to the Windows clipboard. Check
the text for private information before sharing it.

KEYBOARD SHORTCUTS
Alt+1 to Alt+4 follow the tabs from left to right. Click the logo or
press Ctrl+Shift+O for source transfers. Metadata drafts stay in View & Edit.
Ctrl+V pastes pixels into the first three tabs outside text fields.
Original photo tags cannot be inspected from clipboard pixels.
Ctrl+O opens photos or a folder. Ctrl+S saves copies or starts the batch.
Tab and Shift+Tab move between controls. Enter activates a focused button.
Use arrows to browse a list. In an open dropdown or a file list, Home and
End go to the first and last items. In the queue, F8 selects the next
failure and Enter shows file details. Escape closes details or cancels
an active batch. Ctrl+Enter applies a metadata field while typing a value.
While editing, Ctrl+Z undoes, Ctrl+Y redoes, Ctrl+0 fits the photo and
Ctrl+1 shows actual pixels. Hold Space and drag on the photo, or drag with
the middle mouse button, to pan. Press F1 for Help and version information.

OUTPUT AND VERIFICATION
Open Output settings to choose PNG, JPG, JPEG or Match original format.
PNG preserves the edited pixels exactly. JPEG compresses them and may
change colors near edges. Higher quality reduces these changes. When
editing just the metadata of a PhotoPrivacy JPEG, Keep existing JPEG
encoding preserves its image data. Review shows the status of checks.
Saving checks the file format, dimensions and allowed metadata, and
decodes the file again. A failed verification does not publish that copy.

Randomize filenames changes names only. Randomize metadata (synthetic)
adds labeled test data that you select. Both are off by default. Leave
synthetic metadata off for an ordinary clean copy.

PRIVACY
Photos, device lookups and place searches are processed on this computer.
Thumbnails, search text and editing history stay in the session. The app
remembers appearance choices only. A recognizable building, face or
reflection in a picture can still reveal where or who you are. Check the
picture itself before sharing it. Earlier copies and originals still exist.

IF SOMETHING GOES WRONG
If files appear missing, close the app and extract the entire ZIP again
into a new folder. Running the EXE from inside the ZIP or moving only
the EXE can leave required files behind. Use a local folder on which your
account can read and run applications.
On a managed PC, follow your organization's software approval process.
For failed saves, choose a folder you can write to, check free space and
read the individual result. Animated or unsupported images may be refused.

ABOUT AND REMOVAL
Press F1 or choose the question mark, then About PhotoPrivacy, for the
version and acknowledgments.
PhotoPrivacy's own source code is available under the Mozilla Public
License 2.0 at no charge:
https://github.com/SurrealByDesign/PhotoPrivacy/tree/v1.0.0-rc10
The LICENSES folder contains third-party notices, catalog attribution and
the conditions for the included Microsoft runtime code.
To remove the app, close it and delete its extracted application folder.
To remove appearance preferences too, open %LOCALAPPDATA%\PhotoPrivacy in
File Explorer and delete appearance.json. Keep any exported photos you want.
