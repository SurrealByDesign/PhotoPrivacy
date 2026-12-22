# Your first copy

[Download PhotoPrivacy](README.md#download) for Windows 11 x64, extract the ZIP and open **PhotoPrivacy.exe**. Press **F1** in the app for Help and About. To help test the app, try [the six tasks](BETA-TESTING.md) before reading further.

The filenames below come from the [practice pictures](https://github.com/SurrealByDesign/PhotoPrivacy/releases/download/v1.0.0-rc10/PhotoPrivacy-Practice-1.0.0-rc10.zip), which are fictional. Extract them into their own folder. You can also use copies of your own non-sensitive JPEG, PNG or HEIC files. HEIC needs [two Microsoft extensions](README.md#before-you-start) in Windows.

1. In **Quick Clean**, open **Lake.jpg**. Leave the defaults on. Choose **Save clean copy**. Look for **Verified at save** and the new name, usually **photo-001.png** in a fresh folder.
2. Choose **Compare before and after**. Then choose **Show in folder**. Reopen the numbered copy in **View & Edit**. Check that the original camera and location are gone. The picture should look the same.

![The receipt shows the saved file and the buttons for opening, locating and comparing it.](images/verified-export.png)

![Quick Clean with a fictional practice photo](images/quick-clean.png)

## Three more things to try

### Find a detail and change it

Open the original **Lake.jpg** in **View & Edit**. Expand **Camera and device** and **Location**. Coordinates are stored numbers. A nearby place, if shown, is an estimate. **Privacy highlights** helps you spot details. It changes nothing in the file.

![View & Edit showing the practice camera and made-up coordinates.](images/view-edit.png)

Open **Caption.jpg** and choose **Edit metadata**. Change the description to “Morning paddle”. If needed, add the description field. After using a preset, choose **Apply to fields**. Check **Fields to save** and **Review changes** for omissions. Choose **Save edited copy**. Reopen the new file beside the original and check the text.

### Cover the two email addresses

Open **Contacts.png** in **Redact & Clean**. Select black **Rectangle**. Drag over one address with room around the letters. Choose **Apply**. Repeat for the second address. Use **100%** to check the edges. To trim the picture, choose **Crop**, draw around what should remain and choose **Apply**.

![Solid covers on a synthetic contact sheet](images/redact-clean.png)

Choose a destination. Use **Review** and **Save reviewed copy** for one picture. With several open, use **Review selected** first. Reopen the saved file to check the covers. Blur can leave letters readable.

### Process the practice folder

In **Batch Clean**, choose **Select folder** and pick **Mixed**. Choose an empty destination outside the practice folder. Leave randomization off. Start the batch. Check the verified count and double-click a row for **File details**. Choose **Open output folder**. In this exercise the separate copy of Contacts still shows both addresses.

![A finished batch with three verified files and a button to open the output folder.](images/batch-clean.png)

## If something goes wrong

- Missing files at launch? Check the [setup steps](BUILDING.md). If security software intervenes, stop and [report it privately](FEEDBACK.md).
- Can't save? Check free space and write access. Finish or cancel a pending edit. Read the individual result before retrying.
- Done testing? Close the app. Keep any outputs you need separately. [Settings and local traces](PRIVACY.md)
