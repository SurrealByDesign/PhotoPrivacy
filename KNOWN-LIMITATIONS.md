# What to watch for

| Situation | What to expect |
| --- | --- |
| Windows | This unsigned beta targets Windows 11 x64. Other systems are outside this test. Managed devices may block it. |
| Input files | Use still JPEG, PNG or HEIC/HEIF files up to 60 megapixels. RAW, AVIF, animated images and 16-bit PNG are not supported. A damaged file or unsupported color information can prevent processing. |
| Picture quality | Output is opaque 8-bit RGB. Transparency becomes white. Color conversion can change appearance. Supported iPhone HDR JPEGs use the standard picture and lose the extra HDR information. JPEG compression can change colors around a cover. |
| HEIC in Windows | Windows decodes HEIC, so it needs Microsoft's [HEIF Image Extension](https://apps.microsoft.com/detail/9pmmsr1cgpwg) (free) and [HEVC Video Extensions](https://apps.microsoft.com/detail/9nmzlz57r3t7) (Microsoft may charge a small amount). Without them, HEIC photos show a message and JPEG and PNG still work. Some less common files are refused because Windows cannot convert them reliably, including 12-bit pictures, 4:2:2 HDR from some cameras and pictures assembled from overlays. |
| HEIC photos | Copies are PNG or JPEG, never HEIC. Only the main picture is saved. HDR information, depth maps, Live Photo video and other pictures are left out. HDR photos are converted to standard range, so bright areas can look different from the phone's display. |
| Inspection | A partial read cannot establish that information is absent. Pasting a picture gives the app pixels only. Open the file itself to inspect its tags. Place suggestions are approximate. Device presets cover [selected models](catalog/device-sources.md). |
| Selective edits | Only supported fields in the proposed copy are saved. Check what will be omitted. Editing a JPEG can require fresh compression. The edited copy goes beside the source, so that folder must allow writing. |
| Switching tabs | Applied picture edits follow the same original in the current session. Metadata drafts stay in View & Edit. Finish or cancel pending picture edits before saving. Resetting can uncover hidden details. Closing loses unsaved edits. Earlier exports stay unchanged. |
| Several photos | Quick Clean saves the selection one at a time for 2–10 photos. Larger groups go to Batch Clean. The main save button in Redact & Clean saves the whole open collection. |
| Folders | Batch Clean may skip links, repeated files, its destination and previous output folders. A failed item can sit beside successful copies. Check individual results. Keeping folder structure can reveal names. |
| Verification | A check describes one saved file at that moment. If the original changes during editing, stop and review the replacement from scratch. If the copy changes later, make and inspect a fresh copy. |

See [privacy guidance](PRIVACY.md) and [how to get help](FEEDBACK.md).
