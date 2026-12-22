# Changes in PhotoPrivacy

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
