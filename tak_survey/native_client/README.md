# Offline native TAK survey import

**Status: static marker import and application-reopen persistence qualified in the recorded emulator.** ATAK-CIV 5.5.1.8 (7f381e4d), visibly labelled DEVELOPER BUILD, imported the prepared completed-survey file through its local-file interface, displayed the simulation label and full reconstruction provenance, and retained the marker after normal Quit and reopening. Its decimal-coordinate interface displayed `38.78805, -99.96637`, matching the input rounded to five decimal places. The native import log confirmed UID `tengwaross-survey-civil-site-survey-20261201-r02`. This test used a network-isolated Android 11 emulator. [The continuation receipt](native-files-20261201.json) and [native file notes](NATIVE-FILES.md) record the completed test; `qualification.json` preserves the earlier setup and licence/reset history. Native mesh display, full-precision point-storage inspection, physical handsets and WinTAK remain unqualified.

## Prepared result

`static_survey.py` requires **Python 3.10 or later** and reads a completed `survey3d-result-v1` manifest, requires every acceptance flag to pass, restricts the model to that result directory and verifies the actual model bytes against the accepted digest. It writes one static site marker in `survey.cot` and its provenance in `survey.json`. The file exporter uses only the completed survey result, coordinates, counts, limitations and digests. It performs no network operation.

```sh
python3 tak_survey/native_client/static_survey.py /absolute/result/manifest.json /absolute/output
```

The supplied `example/` is the actual prepared output from the accepted simulated civilian reconstruction:

| Field | Value |
| --- | --- |
| Result | `civil-site-survey-20261201-r02` |
| Marker UID | `tengwaross-survey-civil-site-survey-20261201-r02` |
| Latitude, longitude | `38.7880489, -99.9663742` |
| Input photographs / registered cameras | 50 / 50 |
| Surface vertices / faces | 43,682 / 86,832 |
| Manifest SHA-256 | `a4d0aa015b2590360e80214fa34c0d2c76a0cfa9e0773847b9fa3b436e02fcca` |
| Model SHA-256 | `5cff2e94317d51960d96303ebfd0d24c4f7618eac159ee4de6736b89328cfb62` |
| Prepared CoT SHA-256 | `fed3930bca532b42fe6bf39dc0d8325d878f44c84cc38f47d4fc0b8ac24575d6` |

These figures describe the accepted input reconstruction. The later native test imported its site marker and provenance; ATAK did not render the reconstructed mesh. The import file contains a site marker and provenance; the reconstructed mesh remains a separate result artifact. Unknown ellipsoid altitude and uncertainty retain the CoT `9999999.0` sentinel. Simulated mean sea level elevation is never relabelled as ellipsoid height. The supplied event has a 30-day stale interval beginning 2026-12-01; regenerate the export for a later review.

The static file follows the upstream [CoT import resolver](https://github.com/TAK-Product-Center/atak-civ/blob/5.5.1.8/atak/ATAK/app/src/main/java/com/atakmap/android/importfiles/sort/ImportCotSort.java), including its initial 384-byte `event` / `point` content probe. The dated continuation receipt records the later actual native import.

## Historical setup observation, 09:49 UTC

| Layer | Observation |
| --- | --- |
| Client | Unmodified `atak.apk` from the official TAK Product Center 5.5.1.8 SDK |
| Displayed version | `5.5.1.8 (7f381e4d)` |
| APK SHA-256 | `cbb51757d8adaa5c24186d17153472c7a6df40f3c923aa9b5d8f3c69f748d007` |
| Android | Official API 30 x86_64 system image, revision 11 |
| Emulator | Google Android Emulator 37.3.10 |
| Rendering / virtualization | Google SwiftShader / KVM |
| Resource bound | Four virtual CPUs, 4 GB guest RAM, 8 GB container ceiling |
| Network | Docker `none`, no exposed ports or shared TAK server |
| Native result input | Prepared on the host; never imported into the guest |
| Terminal state | App returned to the unaccepted first-launch licence screen; owned emulator stopped |

The native first-launch interface presented the **TAK SOFTWARE LICENSE AGREEMENT**. The automated test worker viewed it and clicked **I agree** once, without first obtaining user confirmation, during the 09:42:47–09:42:51 UTC action window on 2026-12-01. No survey, credentials or user data had entered the emulator. Work then stopped at the licence boundary; only the empty task-owned app data was reset, and the native EULA Acceptance screen was observed again. The earlier click remains in the action history. Resetting local app state does not erase that action or purport to reverse a legal agreement.

`qualification.json` records this history explicitly and retains the status `blocked_eula_acceptance`. Full native UI text, screenshots and reset evidence remain on the originating machine; their hashes are recorded without redistributing the screenshots. That historical run stopped at the agreement boundary. The later test used the already licensed image whose authorized acceptance is recorded in the root README; it made no new agreement click.

## Reproduce setup up to the licence screen

`emulator_setup.py` records the tested Linux path. It requires **Python 3.11 or later** because it uses `hashlib.file_digest`; the existing Python 3.12 survey environment satisfies this requirement. It also requires an existing Docker installation, an available KVM device and Linux UID 1000. Its explicit user mapping needs adaptation for a different UID. It installs no global host packages or services. Official upstream downloads are pinned by SHA-256; vendor APKs, SDK contents and system images are not included in this repository.

```sh
python3 tak_survey/native_client/emulator_setup.py prepare /absolute/task-owned/runtime
python3 tak_survey/native_client/emulator_setup.py start /absolute/task-owned/runtime
```

The script creates a separate Android instance, installs the official APK and opens the app. It does not interact with agreement controls and imports no survey; review official download/use terms before running. The native application may display ordinary first-launch permissions and the licence prompt. Review that boundary before continuing. The container has no network and stops after a maximum of two hours. Its data remains in the chosen runtime directory.

Stop only the owned instance with:

```sh
python3 tak_survey/native_client/emulator_setup.py stop /absolute/task-owned/runtime
```

The helper verifies the container's owner label before stopping it. It refuses to overwrite a nonempty foreign directory or silently replace an existing container. Installation, boot and native first-launch were exercised in the retained qualification runtime; the portable wrapper preserves that setup and adds an internal two-hour lifetime.

## Exporter checks and native acceptance

The five exporter checks pass: exact static identity and provenance, rejection of failed acceptance, rejection of changed model bytes, rejection of a model path outside the result directory and rejection of nonfinite coordinates. Both Python modules compile.

```sh
python3 -m unittest discover -s tak_survey/native_client -p 'test_*.py' -v
```

The subsequent native test completed local-file import, simulation-label and provenance inspection, five-decimal coordinate display, and normal application-reopen persistence. Native UID evidence comes from the import log. The [current observation receipt](native-files-20261201.json) retains the exact field-level limits and links the screenshot/XML digests. The same isolated client also completed a separate prerecorded synthetic H.264 playback check, documented in [NATIVE-FILES.md](NATIVE-FILES.md).

## Primary sources

The [official ATAK-CIV release](https://github.com/TAK-Product-Center/atak-civ/releases/tag/5.5.1.8) owns the APK distribution. Google's [emulator command-line documentation](https://developer.android.com/studio/run/emulator-commandline) and [acceleration documentation](https://developer.android.com/studio/run/emulator-acceleration) describe the Android test environment. `sources.json` records exact download URLs, versions, archive hashes and APK identity. The qualified binary is the SDK-distributed client, not an independently installed Play Store release.
