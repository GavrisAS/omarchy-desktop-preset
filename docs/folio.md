# Folio folders and panes

Desktop Preset detects the exact Folio Wayland class `folio`. Folio chooser
and preview windows have distinct classes and are excluded from save and
inspect. Ordinary applications continue to use their existing launch metadata.

## Save and inspect

In Omarchy's Preset menu, choose **Save**, confirm the pane mode for each
Folio window, and select each unknown folder. To recapture an existing preset
from the terminal, arrange the windows on the desired workspace and run
`desktop_preset save NAME -w N --force --interactive`. A successful overwrite
keeps a timestamped backup. The autostart assignment continues to refer to the
same preset name.

Use `desktop_preset inspect -w N` to see the addresses. For example, with one
single-pane window and one dual-pane window:

```sh
desktop_preset save files -w 3 --non-interactive \
  --mode 0x123 single --location 0x123 '/tmp/example/one' \
  --mode 0x456 dual --location 0x456:left '/tmp/example/two' \
  --location 0x456:right '/tmp/example/three'
desktop_preset location set files w2:right '/tmp/example/four'
desktop_preset validate files
```

On dual-pane save, an explicit assignment suppresses the picker for that side.
Canceling the other picker leaves that side unknown. An unknown mode can carry
a single folder target. Inspect reports unavailable live Folio state, and
validate reports saved provenance and prospective Home fallbacks without
modifying the preset. Local paths and file URIs are supported. See the [v2
schema](preset-v2.md).

## Restore behavior

A cold load launches one ordinary Folio window per saved ID. The stock
`folio.desktop` entry receives a local URI through GIO. The direct `folio
URI` launch also accepts older records without a desktop entry. Missing or
unusable local folders fall back to Home. GVfs and non-file URIs fall back
without attempting to connect or mount. A missing application or desktop
entry is a launch error.

Each Folio window takes its saved position in the Dwindle tree. A stacked pair
can share a column alongside other applications, with independent window IDs,
pane modes and folder targets. Dwindle ratios divide the workspace between
windows. Folio's pane controls divide the contents of an individual window.

A fresh Folio 0.8.4 window starts in single mode. For an explicit dual record,
the loader enables Qt accessibility only in the newly launched Folio process.
It requires a focused Hyprland window with the same address, PID, process start
time, and compositor ID when available. It then verifies the single pane and
shown launch folder, sends Folio's split shortcut, checks the visible
right-side pane control, and sets the right path through the accessible path
field. It reopens that field to verify the result. The UI adapter currently
requires the English accessibility label and left-to-right layout. Its
operation is time bounded. If focus or evidence is lost, the loader reports
partial restore, keeps the window and continues the rest of the layout. The
saved URIs remain intact. Missing folders are resolved independently before
launch, so both panes can open in Home or one side can retain its saved target.

Repeat load reuses only a session-tracked address on the target workspace.
It leaves the window's current navigation and split state alone and reports
that these are unverified on reuse. Untracked Folio windows on the target
workspace prevent rearrangement. The loader never searches other workspaces
for substitute Folio windows. The login hook has no picker or stdin input.
The active pane is not captured, and the tested version has no adjustable
divider control.

## Capability and source investigation

| Scenario | Evidence and support |
| --- | --- |
| Ordinary Folio capture | Unavailable on the tested stock AT-SPI session. Mode and URI fields stay unknown until provided. |
| CWD after window or pane activation | Can change with the active pane. It is process-wide and stayed on a local path after entering Recents. It cannot prove a window or pane URI. |
| Exact launch and local folder | Verified on Omarchy 4.6.0 with Folio 0.8.4 and Hyprland 0.57.2. |
| Dual restore | Verified for fresh, focused windows with English, left-to-right Qt accessibility controls. Other accessibility layouts need independent verification. |
| Virtual places, remote locations, active-pane capture, divider | Unsupported. |
| Native picker | FileChooser v4 reached `folio-chooser` on the tested host. Success with a Unicode directory, cancellation, timeout, and successive requests were exercised. Portal selection follows the system routing. |

In [Folio 0.8.4](https://github.com/omacom/folio/tree/e759cc99ce18edfa1c59a0c206d8f160019fb20c)
and [0.8.6](https://github.com/omacom/folio/tree/65916bb04aac781afe8f6c97ad9e9c4660dcd020),
`Main.qml` and `windows.cpp` manage panes and windows internally.
`backend.cpp` updates CWD only for certain paths. `FileManager1` provides
`ShowFolders`, `ShowItems` and `ShowItemProperties`. It has no window or pane
inventory, setters, or Nautilus location property. `main.cpp` gives the
browser, chooser and preview different application IDs. The chooser is a
portal backend. Its implementation reads folder mode and the initial folder
from the portal request.

A synthetic AT-SPI probe on 0.8.4 found no application registration for an
ordinary Folio launch on a session with accessibility disabled. With Qt
accessibility enabled for a test process, two windows created by Ctrl+N had
the same PID and separate accessible frames. The editable path became
available only after opening the active pane's path editor. The accessible
frame's Wayland position was window-relative. Ordinary panels do not supply a
stable per-window URI inventory that can be read without opening editors or
changing focus. A localized title or basename cannot establish that association.

## Proposed Folio API

Expose a versioned, session-local window state interface with a stable
compositor-correlatable window identifier and an ordered array of pane roles
and current folder URIs (or an explicit unsupported-location result). Return
the mode in the same snapshot. Optionally expose the active pane and divider
fraction if the UI supports them. Provide an idempotent way to open one
window with an initial mode and URIs, with a per-pane result for unreachable
folders. Return the new window identifier. This could be a separate Folio
D-Bus interface alongside the standard FileManager1 methods.

A minimal upstream test should open two windows in one process, each with
two panes, navigate both after launch, and give the windows equal titles.
Assert that the read-only request returns four correctly ordered URIs under
the distinct window identifiers, including when two URIs are equal. Open a
new dual window from one result, verify its two locations and one window
identifier, and repeat the same state request without toggling or changing
the other windows.
