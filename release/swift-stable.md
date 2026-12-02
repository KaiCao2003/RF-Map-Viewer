RF Map Viewer Swift 1.11.1 · macOS 15 or later · Apple Silicon · build 111001.

- Auto Update checks GitHub for new Swift releases, downloads the app in the background and installs on quit. The app menu also provides manual checks and the update prompt can skip a version.

- Install utilities from **Utilities → Add-ons…**. ROI labels persist and selections save to `<name>_unit.npy`. Utilities run in the shared Python viewer runtime. If it is missing, the app shows the download size and asks before installing it.

Previous release, Swift 1.11.0 (build 111000).

- Align RF/HD display and presentation-based Hz with Python 1.11.18.
- Add current RF result directories, saved baseline statistics and numerical thresholds in Inspector; reject results with mismatched coordinates.
- Reload RF and companions while preserving viewer controls, and remember overlay visibility independently of checked layers.
- Move ADN annotation to Utilities and add HD-class colors and selection filters.

CCG and the newer Python Figure Studio/PDF features remain outside this viewer update. Build 111000.
