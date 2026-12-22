# Testing PhotoPrivacy

Follow [Building](BUILDING.md) through the first setup. The portable build is optional. Close the app first. Use a disposable Windows desktop and test profile. Tests open Tk windows and exercise Windows file and permission behavior. Do not use personal pictures.

```cmd
.venv\Scripts\python.exe -B tools\private_run.py
```

Six tests inspect the portable ZIP and are skipped unless you have built it. Every other test should pass. Report skips separately. A first failure may indicate a missing build input. Check the final test counts as well as the exit code.

The launcher creates a new non-interactive Windows desktop, checks the worker's desktop name before loading the suite and blocks direct clipboard calls. The clipboard scenarios use generated pixels. No test needs your clipboard. A Windows environment that denies desktop creation will fail the run. Use a separate test environment there. For comparison, the direct command `python -B -m unittest discover -v` opens windows on its current desktop.

## Focused checks

```cmd
.venv\Scripts\python.exe -B tools\private_run.py tests.test_rc5_identity tests.test_rc7 tests.test_rc6
.venv\Scripts\python.exe -B tools\private_run.py tests.test_clean_output tests.test_jpeg_exports tests.test_camera_tags tests.test_batch_engine
.venv\Scripts\python.exe -B tools\private_run.py tests.test_places tests.test_devices tests.test_portable_package
```

The fixtures include generated phone tags, thumbnails, misleading trailers and fictional contact cards. Tests compare original bytes, outgoing fields, pixel regions and failure behavior. The desktop workflows also cover pending edits and receipts. Device tests read the local evidence table. Optional acquisition of original device samples is separate from tests and subject to the sites' terms.

GitHub Actions repeats the documented setup and runs this suite on a hosted Windows Server 2022 runner for code changes. That is automated testing. It does not replace trying the app on a physical Windows 11 desktop. A manual workflow option also builds the portable package and requires the exact package pins. A runner image with different tools can fail those pins. Keep longer batch and endurance exercises separate. For a release, repeat the [practice session](BETA-TESTING.md) on a fresh Windows installation and check the saved files independently. A passing suite cannot establish anonymity.
