## Python 1.12.10

Full edition for macOS Apple Silicon (build **112010**) and Windows x64 (build **11210**).

- If an indexed RF file fails to reload partway through, the viewer restores the previous data for every unit.
- Changing the tuning session, attaching a different tuning curve or clearing it during reload now keeps your latest choice in the viewer and in figure exports.
- RF matrix CSV export protects recording inputs across open and loading documents.
- RF Results uses the original 2D detection settings to verify QC summaries for projected 1D masks.
- Update **Annotate ROI** to **1.0.2** separately in **Utilities → Add-ons…**. Saving merges changes from different windows. If another editor is writing the same ROI, your edits stay open so you can retry.

## Python 1.12.9

Full edition for macOS Apple Silicon (build **112009**) and Windows x64 (build **11209**).

- Choose **Help → Support Documentation** in the Welcome window or a document to open the [online user guide](https://research.kaicao.me/rfmapping/help) in your browser.
- The macOS release test now runs the viewer’s Tk event loop while checking **⌘R** after closing one document and opening another. It verifies that reloading keeps the selected unit and display settings.

## Python 1.12.8

Full edition for macOS Apple Silicon (build **112008**) and Windows x64 (build **11208**).

- **RF → A − B** shows signed differences between two response windows. Blue marks a smaller response in A, white marks zero, and red marks a larger response in A. Cells without data stay missing. **Sum** defaults to grayscale and remembers your chosen palette.
- Install **Advanced Output** from **Utilities → Add-ons…** to use Figure Studio. Open it from **File → Export Figures…** to compose, preview and export figures. The RF map, matrix CSV and Figure Studio share the same displayed RF values. Matrix CSV export is available directly in the viewer.
- Python add-on API 7 exposes the selected document's RF map and loaded companion paths, typed workspace events, and figure preparation and export. Existing Python add-ons continue to use their declared API versions.

## Python 1.12.7

Full edition for macOS Apple Silicon (build **112007**) and Windows x64 (build **11207**).

Windows ships as a single setup EXE. Run it to install the viewer or move from an earlier portable version. Optional tools are available in **Utilities → Add-ons…**.

The Windows build also applies border style changes made from the Welcome window to documents that join a sync group later. Thin RF borders along the plot perimeter remain visible on rectangular and polar maps.

- Choosing **Region outlines** in **Settings → RF Map → Saved RF overlay** redraws every open RF document. Adjacent 1D bins form one outline per detected region on rectangular and polar maps. Switching back to **Individual bins** restores each bin's border.
- Synced recordings marked `fullHeightBar` use the bar overlay defaults, including recordings saved under a `regular` filename.

## Python 1.12.6

Full edition for macOS Apple Silicon (build **112006**) and Windows x64 (build **11206**). Windows downloads include an installer and a portable ZIP.

The Windows build applies border style changes to every open RF document. Adjacent 1D detections share a single outline in **Region outlines** mode. Synced recordings marked `fullHeightBar` use the bar overlay defaults.

- The RF and RF Results legends list only the saved detection markers drawn for the selected unit. **Overlap** appears where 1D and 2D detections of the same polarity share an original spatial bin.
- **Settings → RF Map → Saved RF overlay → Border style** offers **Individual bins** (default) and **Region outlines**. Outlines trace connected detections and holes on rectangular and polar maps.
- Synced bar maps default to excitatory and inhibitory 1D overlays. Synced square maps default to excitatory and inhibitory 2D overlays, even when the file also has a 1D result. Customize each row in **Settings → Sync → RF overlay layers by stimulus** for both **Sync all windows** and named **Window Sync** groups.

## Python 1.12.5

Full edition for macOS Apple Silicon, build **112005**.

- **Sync all windows** and **Window Sync** groups now share the **RF overlap** switch and the selected excitatory and inhibitory 1D/2D layers. Choose which controls to share in **Settings → Sync**. Each document displays its own saved detections.
- **Inspector → Saved results** identifies the initial grey screen as the baseline. A zero grey-screen SD makes the z-score undefined. The RF view and Inspector mark the affected layer **Not testable**. Missing result files and units excluded by QC have separate labels.

## Python 1.12.4

Full edition for macOS Apple Silicon, build **112004**.

- Open **Utilities → Add-ons…** to browse the official catalog on research.kaicao.me. Existing official installations can update from the new host. The viewer uses GitHub Releases when the static host is unreachable.
- Choose **Sources → Add Source…** to subscribe to a publisher’s catalog. Installs and updates verify the package SHA-256 and remember its publisher.
- Choose **Sources → Add-on Developer Guide** for a working example, a local testing workflow and instructions for publishing your own tools. The Python package includes the `rfmapping-addon-build` command.

## Python 1.12.3

Full edition for macOS Apple Silicon (build **112003**) and Windows x64 (build **11203**). Windows downloads include an installer and a portable ZIP.

- Install **Detect RF** from **Utilities → Add-ons…**, then open it from **Utilities** with an RF document selected. Choose a whole-map baseline, a bottom-two-row baseline, or an independent 2D Gaussian fit. **Overlay** draws the result on the current unit's map. **Highlight overlap** marks bins shared by the methods you ran. **Save As…** writes the selected method's result to a separate NPZ file.
- Recently opened RF documents persist across launches on macOS and Windows and appear in **File → Open Recent** and on the Welcome screen.
- On Windows, the Inspector lets you keep using the mouse in the RF document. The Inspector and Settings use shorter labels.

## Python 1.12.2

Full edition for macOS Apple Silicon, build **112002**, and Windows x64, build **11202**. Windows downloads include an installer and a portable ZIP.

- The viewer warns before downloading **File Labels** for installation or update. **File Labels 1.1.2** repeats the warning before saving and fixes Windows saves for JSON and indexed RF files. Back up the original RF file first. Some older viewers may be unable to open the edited file. Uninstalling the add-on leaves saved edits in place. Without a backup, rerun the original analysis to generate a fresh RF file.
- Open Settings from Welcome to set your defaults before loading a recording. Choose **View → Settings…** on Windows or **RF Map Viewer → Settings…** on macOS. **Help → About RF Map Viewer** shows the version from Welcome or an open document.
- If an add-on has a tool window open when you uninstall it, the Add-ons window explains that you can finish using that window before closing it.

### Also new on Windows since 1.11.21

- Choose **Settings → General → Open RF maps in → Tab** to open recordings in the same window. Drag tabs to reorder them or right-click to organize them into named color groups.
- With two or more RF documents open, choose **Sync all windows** to share unit navigation and display settings. Install **Window Sync** to synchronize the documents in each named group independently.
- Install **Fast Switch** from **Utilities → Add-ons…** and press **Ctrl+J** to move between matching ON and OFF maps at the same cluster. Install **File Labels** there to display probe and shank IDs or save custom labels in an RF file.

## Python 1.12.1

Full edition for macOS Apple Silicon, build **112001**.

- Click **Sync all windows** to link all open RF documents. New windows and tabs join until you click **Stop syncing all** or close all but one document.
- Installing **Window Sync 1.1.0** switches synchronization to the existing named, colored tab groups. Removing it preserves the groups and brings back **Sync all windows**, initially off.

## Python 1.12.0

Full edition for macOS Apple Silicon, build **112000**.

- Install **Fast Switch** from **Utilities → Add-ons…**. Press **⌘J** to compare the matching ON and OFF RF maps at the same cluster. Each named tab group can contain several pairs across windows. Ungrouped tabs can compare within their window.
- **Window Sync 1.1.0** uses the same named, colored groups as the tab strip. Removing the add-on stops synchronization and keeps those groups.
- Workspace add-ons can use API 4 to access the current group, activate another document and expose a keyboard shortcut.

## Python 1.11.23

Full edition for macOS Apple Silicon, build **111023**.

- To sync selected recordings after upgrading, open **Utilities → Add-ons…** and get **Window Sync**. Open **Sync…** in a document and Command-click the other recordings to group. Each group follows its own unit and view settings across windows and tabs.
- Removing Window Sync ends its groups immediately. You can reinstall or update the add-on from the online catalog.

## Python 1.11.22

Full edition for macOS Apple Silicon, build **111022**.

- Open **Utilities → Add-ons…** and install **File Labels**. It displays probe and shank IDs and saves custom labels in JSON or indexed RF files after a compatibility warning.
- Choose **Settings → General → Open RF maps in → Tab** to keep recordings in one window. Drag tabs to reorder them or place them in a named color group. Click the group name to collapse it.
- In **Sync…**, Command-click the documents to synchronize. Multiple groups can navigate independently across windows and tabs.
- Add-ons declare their commands and file-label contributions in a versioned manifest. The viewer checks the online catalog independently of app updates.

## Python 1.11.21

Full edition, macOS Apple Silicon build **111021** and Windows x64 build **11122**.

- The welcome window follows Xcode’s single-column layout, with the original RF icon and the recent recording list below Open.
- Desktop and utility update checks query their own GitHub release tags, including newer Windows builds of the same version.
- Software Update on macOS uses native controls with a default Update Now action and explicit keyboard focus.
- Settings, Inspector and Figure Studio share system text and controls. Save Settings with Command-S on Mac or Ctrl-S on Windows. Export from Figure Studio with Command-Return or Ctrl-Enter.
- Add-on rows place install and update actions beside their descriptions. Utility releases supply their own system symbol and support independent updates. Native buttons dispatch on the viewer’s event loop so refreshing the catalog keeps the window open.

## Python 1.11.20

Full edition, macOS Apple Silicon build **111020** and Windows x64 build **11121**.

- On macOS, the welcome window, document controls and Add-ons catalog use Apple’s SF Symbols. [Apple SF Symbols](https://developer.apple.com/sf-symbols/)
- The welcome window groups Open RF Map and recent recordings in a compact split view.
- The document toolbar groups unit navigation, sidebar controls and file actions. Probe and waveform views share a source sidebar alongside the RF canvas.
- The Inspector groups saved thresholds by dimension and time window, with detected bins beside each threshold.
- The macOS Add-ons window uses native AppKit controls. Choose Get or Update beside a utility, or use its More options menu to remove it.

## Python 1.11.19

Full edition, macOS Apple Silicon build **111019** and Windows x64 build **11120**.

- Auto Update checks GitHub for the matching package, downloads it in the background and installs on quit. Choose Update Now or Skip This Version from the update prompt.

- Windows Setup registers the viewer in Explorer’s **Open with** menu for RF maps and JSON. **Ctrl+Shift+W** closes all viewer windows. Both the portable ZIP and installer identify build **11120**.
- Install optional utilities from **Utilities → Add-ons…** on Windows and macOS. The catalog includes Cross-correlogram, Annotate ROI, and Generate probe and waveforms. Installed tools can be updated individually.
- Name an ROI and save its selected units for each probe in `<name>_unit.npy`. The viewer remembers the chosen label and reads existing ADN annotations.
- Generate probe positions from Kilosort spike locations and waveform companions from calibrated, aligned int16 AP data.
- Export slide and poster figures with calibrated axes, units and color scales. The Detailed style includes processing information.
- Figure Studio exports the current probe region and unit filters and checks that the recording and companion files still match the preview.
- Polar sectors and click selection follow the recorded azimuth bins. Inspector values follow the current spatial smoothing.
- CSV export protects recording inputs. Saved detection overlays and probe attachments check the source identity. ADN selections can be edited by ID, with a prompt for unsaved changes on close.

## Python 1.11.18

macOS Apple Silicon build **111018**, Full edition. Windows remains at 1.11.1.

- Figure Studio offers a Slides / poster style with compact scientific axes.
- The viewer supports RF subtraction windows, saved detection overlays, and ADN selections.

## Python 1.11.1: RF rate correction and saved analysis results

Version **1.11.1**, Full edition. Targets: macOS Apple Silicon (build **111001**)
and Windows x64 (build **11101**).

- Correct RF firing rate to `counts / (stimulusPresentationCounts × response-window seconds)`, including timeline frames, spatial pooling, smoothing, and exports. Files without saved presentation counts open in Spike count mode and explain why Hz is unavailable.
- Add **RF Results** for saved 1D/2D excitatory/inhibitory masks, centers, parameters, and available QC. Results are matched by recorded unit ID and read without rerunning analysis or modifying inputs.
- Choose visible tabs and the initial tab in **Settings → General**. Preferences persist and apply to open and new document windows; number shortcuts follow the visible tabs.
- Retire the separate Free-Moving alpha app, its HDF5 Square/Bar and spherical 3D views, exposure/trial and geometry QA, and alpha packaging. The stable viewer and standalone session/EBC HTML report remain available.

The Windows update also includes the Figure Studio, saved layouts, and viewer
improvements introduced since Windows 1.10.0. Its portable ZIP and Inno Setup
installer use the same Python viewer source. The Windows packages are built
from a packaging-only follow-up commit; the GitHub release body records that
commit when the verified artifacts are uploaded. The existing `python-v1.11.1`
tag and macOS assets remain unchanged.

Swift remains at 1.10.3 and Web at 1.10.2. Historical release notes follow.

## Python 1.11.0: Figure Studio, saved layouts, and viewer lifecycle

Version **1.11.0**. Target: macOS Apple Silicon (build **111000**).

- Arrange scientific figures in Figure Studio using draggable, resizable frames, named size presets, and multiple pages. Save and restore compositions as `.rfmlayout` files.
- Preview the current unit and page; export selected units with independent per-unit RF and waveform scaling, opaque white backgrounds, and recorded source provenance.
- Save viewer defaults in General, RF Map, Waveform, and Tuning Curve settings. Display saved HD Class 3 classifications and accept legacy rate-only tuning files without inventing spike counts or occupancy.
- Close Window and Close All Windows keep the app running. Reopening from the Dock with no open windows shows Welcome; Figure Studio can be reopened after closing.

Windows remains available from Python 1.10.0; Swift and the Free-Moving alpha are unchanged. The Web source receives settings, HD compatibility, recent-file actions, Probe selection, and paired-tab synchronization; its Figure Studio/export and CCG updates are excluded.

## Python 1.10.4: welcome window, independent CCG, and clockwise alignment

Version **1.10.4**. Target: macOS Apple Silicon (build **110004**).

- Start with a compact, single-column welcome window offering Open and native macOS recent documents. The file chooser opens only on request.
- Open Cross-correlogram from Utilities without an RF document. Closing the welcome or RF window leaves the utility running; unavailable recent files return to the welcome window.
- Align RF −90° with HD 270°, RF 90° with HD 90°, and 0° with 0° in line and polar views.
- Center HD line plots without mirroring their values; keep polar curves and angle labels clockwise in both the viewer and figure exports.
- Use opaque white HD plot backgrounds and preserve the source TC angles, counts, and firing rates.

Swift 1.10.3 receives the welcome window and corresponding alignment fixes. Web 1.10.2 receives the alignment fixes.

## Python 1.10.3: probe interaction and cross-correlograms

Version **1.10.3**. Target: macOS Apple Silicon (build **110003**).

- Drag across the probe panel to select a spatial region with a live rectangle; clicking selects the nearest visible unit and clears the region filter.
- Open **RF Map Viewer → Utilities → Cross-correlogram…** to compare two or three units from a session. Positive lag means the second unit fires after the first; plots can be saved as opaque-background PNGs.
- The utility reads the matching probe's ADC spike times and Kilosort cluster assignments through Pynapple.
- Includes a self-contained HTML renderer for exported session-overlay data.

Windows remains available from Python 1.10.0; Free-Moving alpha is unchanged.

## Python 1.10.2: RF metadata compatibility

Version **1.10.2**. Target: macOS Apple Silicon (build **110002**).

- Open JSON and indexed NPZ RF files when `spikeCountDefinition`, `occupancyTimeDefinition`, or `occupancyTimeSecSize` is absent. Validate occupancy against the spatial axes, including MATLAB singleton-axis JSON encoding.
- Reject explicit conflicting definitions or sizes. Continue requiring raw non-negative integer counts, `responseUnits=spike_count`, `responseNormalization=none`, and valid occupancy.
- Preserve read-only input handling; no RF analysis or experimental data changes are required.

Swift 1.10.2 and Web 1.10.1 receive the corresponding RF compatibility fixes.
Windows remains available from Python 1.10.0; Free-Moving alpha is unchanged.

## Python 1.10.1: keyboard, data, display, and performance fixes

Version **1.10.1**. Target: macOS Apple Silicon (build **110001**).

- Focus the visible plot when a document opens, including saved Delay/Timeline startup tabs. Clicking a viewer control leaves text-entry focus so shortcuts resume.
- Accept the keypad/Fn flags macOS attaches to native arrow-key events, while preserving Command, Control, and Option chords.
- Keep F, D, and P working with Caps Lock. Only Shift+P cycles the palette.
- Preserve input-field editing, open-picker navigation, and window-scoped actions.
- Add native Cocoa keyboard regression coverage alongside Tk interaction tests.
- Keep missing-exposure cells missing through temporal smoothing, without excluding sampled zero responses. This corrects Delay/RGB values near holes in the sampling grid.
- Match colored RF exports to the screen's zero-based color scale; Gray keeps its data range.
- Allow nonuniform time bins to be grouped across their full physical duration; the resolution is no longer incorrectly capped by the number of source bins.
- Validate raw-count normalization/definition markers and occupancy dimensions for both JSON and indexed RF files. Preserve large integer IDs and prevent unsigned count-sum overflow.
- Refresh probe filtering, paired selections after background caching, and Auto tuning orientation immediately when their controls change.
- Reuse visible-unit results while rebuilding the picker. A synthetic 512-unit, 1000-bin refresh fell from 54.492 ms to 0.762 ms (remote Linux validation; median).

These fixes correct viewer calculations and contract enforcement; they do not
change RF analysis or experimental inputs. Swift receives the corresponding
fixes in its own 1.10.1 release. Windows remains available from the Python
1.10.0 release; Free-Moving alpha is unchanged.

## Python 1.10.0 stable: indexed RF files and progressive loading

Version **1.10.0**. Targets: macOS Apple Silicon (build **110000**) and
Windows x64 (build **11000**).

- Open both legacy JSON `.rfmap`/`.json` and version-2 compressed NPZ `.rfmap` files, detected by their contents. Recorded unit IDs, spatial coordinates, raw counts, occupancy normalization, and the complete timeline are preserved.
- Display the first loaded unit, then cache remaining units in a background reader. A small bottom-right progress bar shows loaded units; navigation gives the latest uncached selection priority.
- Reuse cached arrays without reading or decompressing them again. Compact integral counts losslessly using the existing unsigned count representation.
- Cancel pending reads when closing or replacing a document, preserve loaded units after errors, and offer Retry. Multi-unit Figure Composer becomes available once all units are cached.
- Includes a Windows installer and portable ZIP, built and smoke-tested by GitHub Actions.
- Preserve unfinished RF time-field edits during background plot redraws; normalize ranges when edits are committed.
- Keep Free-Moving alpha separate.

## Python 1.9.9 maintainability and regression coverage

Internal Python build: **10911**.

- Separate RF data, companion adapters, display calculations, settings, and figure composition from the Tk viewer.
- Initialize internal state explicitly and remove fallback paths for incomplete internal objects. Preserve input validation and asynchronous cancellation.
- Consolidate historical model and Tk tests, retain their distinct behavior checks, and share synthetic fixtures.
- Run the stable model, export, performance, and Tk suites on macOS Apple Silicon for pull requests using the same stable test command as release validation.

## Python 1.9.8 display consistency and responsiveness

Internal Python build: **10910**.

- Share Delay calculation between the GUI and Figure Composer. Smoothed equal peaks retain the GUI's first-interval selection instead of shifting because of floating-point prefix subtraction.
- Match RGB exports to the GUI: zero response is black; absent occupancy remains gray with a missing-data pattern.
- Batch spatial processing and reuse a bounded cache of temporal results. Spatial display controls leave companion panels unchanged, and default-cell selection uses an array reduction.
- Keep one waveform read in flight and replace pending requests with the latest selected unit. Discard stale results after document, channel-mode, visibility, or window changes.
- Explicitly exclude Free-Moving/3D and HDF5 modules from the stable macOS package. The separate alpha release is unchanged.

## Python 1.9.7 RF window subtraction

Internal Python build: **10909**.

- Press **-** to switch between the usual RF window sum and **A − B**. Difference mode exposes four time bounds, initially **(80–160 ms) − (0–80 ms)**.
- Settings saves the default mode and independent Sum, A, and B windows. Switching modes remembers their current ranges, and paired windows synchronize both difference windows.
- Negative RF differences display as gray **NaN**; zero remains zero. Displayed-data CSV and Figure Composer use the same result and include both windows. Timelines retain their full time axis.
- Press **D** to show or hide Display Options, with **Hide (D)** shown on the expanded panel.
- Press **Command+Shift+.** to hide or restore units excluded by the zero-bin filter. This works in the viewer and Settings, saves the preference, and preserves current display controls.
- Ships the Python stable build for macOS Apple Silicon with the existing occupancy-aware RF and companion contracts.

### Distribution notes

- The macOS archive is ad-hoc signed and is not Apple-notarized.
- The release includes a SHA-256 checksum file for the macOS archive. GitHub lists the SHA-256 digest alongside the Windows installer.
