# Pillow loads its file format plugins by name. PhotoPrivacy supports these
# two image formats here, and HEIC through pillow_heif; the JPEG plugin also imports Pillow's TIFF/EXIF reader.
hiddenimports = ["PIL.JpegImagePlugin", "PIL.PngImagePlugin", "PIL.IcoImagePlugin",
                 "PIL.ImageCms", "PIL._imagingtk"]
# SPDX-License-Identifier: MPL-2.0
