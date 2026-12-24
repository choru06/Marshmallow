#!/bin/sh
set -eu
base=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)

usage() {
    echo '사용법: start.sh [--check | --dry-run | --doctor | --bake-shaders | --shader-status | --run | --restart]' >&2
    exit 2
}

[ "$#" -le 1 ] || usage
mode=${1:---check}
case "$mode" in --check|--dry-run|--doctor|--bake-shaders|--shader-status|--run|--restart) ;; *) usage ;; esac
# Autostart and launcher runs have no terminal to read. Without a notification
# a start that fails looks as if nothing happened at all.
notify() {
    command -v "$1" >/dev/null 2>&1 && "$@" >/dev/null 2>&1
}
fail() {
    echo "$1" >&2
    case "$mode" in --run|--restart)
        if [ ! -t 2 ]; then
            title='마시멜로 터치 셸을 열지 못했어요'
            body="$1
원인 확인: 터미널에서 sh \"$base/start.sh\" --doctor"
            if ! notify notify-send --app-name='마시멜로 터치' --icon=dialog-warning "$title" "$body"; then
                if [ "${MARSHMALLOW_STANDALONE:-}" != 1 ]; then
                    notify kdialog --title "$title" --passivepopup "$body" 15 || :
                fi
            fi
        fi ;;
    esac
    exit 1
}
# The compiled binary must match the current source and its own recorded
# digest. Old packs or interrupted bakes silently fall back, not load.
shader_ready() {
    source="$base/shaders/$1.frag"
    binary="$source.qsb"
    stamp="$binary.stamp"
    [ -r "$source" ] && [ -s "$binary" ] && [ -r "$binary" ] && [ -r "$stamp" ] || return 1
    command -v sha256sum >/dev/null 2>&1 || return 1
    source_sum=$(sha256sum < "$source") || return 1
    binary_sum=$(sha256sum < "$binary") || return 1
    recorded=$(cat "$stamp") || return 1
    [ "$recorded" = "$source_sum
$binary_sum" ]
}
if [ "$mode" = "--shader-status" ]; then
    for shader in liquid motion-blur glass surface-glass; do
        if shader_ready "$shader"; then printf '%s: ready\n' "$shader"
        else printf '%s: unavailable\n' "$shader"; fi
    done
    exit 0
fi
if [ "$mode" = "--bake-shaders" ]; then
    exec sh "$base/shaders/bake.sh"
fi
if [ "$mode" = "--doctor" ]; then
    command -v python3 >/dev/null || fail '환경 점검에는 Python 3가 필요합니다.'
    [ -r "$base/doctor.py" ] || fail '배포 파일을 읽을 수 없습니다: doctor.py'
    exec python3 -B "$base/doctor.py"
fi
for tool in qs python3 busctl; do
    command -v "$tool" >/dev/null || fail "필수 명령을 찾을 수 없습니다: $tool"
done
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || fail 'Python 3.9 이상이 필요합니다.'
for file in DdayWidget.qml DdayText.js HabitWidget.qml HabitProgress.js ShortcutsWidget.qml SystemWidget.qml SystemMetrics.qml SystemMetrics.js SystemMetricFeed.js \
            standalone/NativeSwitcher.qml standalone/SwitcherLayout.js standalone/NativeWallpaper.qml standalone/NativeWallpaperSettings.qml \
            standalone/TouchKeyboardEdits.js standalone/TouchKeyboardState.qml standalone/TouchKeyboardSheet.qml standalone/TouchKeyboardHost.qml \
            standalone/TouchKeyboardPolicy.js standalone/TouchKeyboardControl.qml standalone/CompositorInputFacts.js standalone/CompositorInputState.qml \
            standalone/WallpaperArt.qml standalone/WallpaperHills.qml standalone/WallpaperRibbon.qml \
            standalone/TouchKeyboard.qml standalone/TouchHangul.js \
            standalone/ReducedMotionSync.qml standalone/ReducedMotionLogic.js \
            templates/DisclosureSection.qml templates/EmptyStateCard.qml templates/InlineConfirmBar.qml templates/MarshmallowSection.qml templates/ScreenPageTemplate.qml templates/StatusChip.qml \
            icons/calendar.svg icons/clipboard.svg icons/cpu.svg icons/heart.svg icons/memo.svg icons/remote.svg icons/sparkle.svg icons/tasks.svg icons/tools.svg icons/volume-mute.svg icons/weather.svg \
            shell.qml HotspotLogic.js HotspotCard.qml WiredSettingsCard.qml WiredSettingsLogic.js ScreenShell.qml DockState.qml DockScene.qml DockWindow.qml Surface.qml SurfaceShadow.qml Corner.qml Controls.qml ExternalStorageUnlock.qml NetworkInfoCard.qml NetworkRoutingCard.qml NetworkConnectivityCard.qml NetworkCopyButton.qml NetworkStatusSeal.qml CapabilityMonitor.qml SpectrumState.qml InputCheckCard.qml InputCheckLogic.js PrinterCard.qml PrinterLogic.js \
            AppearanceSettings.qml InteractionPreview.qml MotionSettings.qml MotionPreview.qml MotionGesturePreview.qml MotionStyle.qml MotionTransition.qml ConfirmationMotion.qml DisclosureMotion.qml DisclosureHeaderGeometry.js InlineDetails.qml KineticDriver.qml Launcher.qml Windows.qml TouchButton.qml AppPointerActions.qml mallow-kit/SemanticKeys.js mallow-kit/LayoutOrder.js mallow-kit/MallowAction.qml PointerPull.qml PointerPullLogic.js ShellGlyph.qml GlyphCache.js PressSurface.qml Config.qml \
            MaterialSurface.qml mallow-kit/MaterialFinishPolicy.js mallow-kit/MaterialDecoration.qml mallow-kit/CrystalFinish.js ShadowLighting.js ThemeStudio.qml ThemeRecipeCard.qml ThemePreview.qml ThemeCatalog.js ThemeDraft.js ThemeReadability.qml SettingsSchema.js JsonValueEqual.js \
            SquircleSurface.qml StartupReveal.qml ShortcutCatalog.js ShortcutGuide.qml \
            ShortcutBinds.js ShortcutLiveKeys.qml ShortcutEditLogic.js ShortcutEditSheet.qml standalone/shortcut_settings.py \
            ThemeEffectsSettings.qml ThemeRoleSettings.qml \
            AccentPreview.qml AppearanceColors.js CalendarInteraction.js CalendarWidget.qml TasksWidget.qml TasksState.qml TasksLogic.js \
            TimerState.qml DesktopWidgets.qml WidgetBoard.qml WidgetLayout.js WidgetLayoutMap.qml ShortcutsNavigation.js WidgetSettings.qml IslandSettings.qml PresetSettings.qml \
            ArtworkGeometry.js ArtworkArrival.js MediaArtwork.qml MediaSeekBar.qml FocusScrollView.qml ScrollContactLock.qml ScrollContactLogic.js SheetHandle.qml SwipeGesture.qml gesture.js ReachLayout.js \
            LauncherLogic.js ScopedFileSearch.js DockEntries.js launcher-catalog/LauncherCatalog.qml launcher-catalog/qmldir SettingsLogic.js ActionQueue.js NotificationPolicy.js \
            Segmented.qml Group.qml ListRow.qml LevelBar.qml ListSync.js Format.js AdjustRow.qml BatteryState.qml BatteryLogic.js BatteryStatus.qml PowerPolicy.js PowerPolicyState.qml PowerPolicyCard.qml MediaCard.qml MediaState.qml MediaQueueLogic.js MediaActionGuard.qml VolumeState.qml Island.qml NotifyCenter.qml ToastCard.qml Notifications.qml Mascot.qml Memo.qml Tips.qml ToastStack.qml TipSearch.js \
            ToolsPanel.qml ToolPage.qml ToolLabel.qml ToolField.qml ToolChoice.qml ToolResult.qml \
            HangulInputNotice.qml HangulInputLogic.js \
            standalone/keyboard_access_settings.py KeyboardAccessLogic.js KeyboardAccessCard.qml standalone/StickyKeysLogic.js standalone/StickyKeysIndicator.qml standalone/StickyKeysHost.qml \
            NavigationIntentButton.qml DesktopNavigatorLogic.js DesktopNavigatorTool.qml DesktopPaletteLogic.js DesktopPaletteTool.qml GroupProfileLogic.js GroupProfileTool.qml \
            WindowSearchLogic.js WindowSearchTool.qml WorkspaceOverviewLogic.js WorkspaceOverviewTool.qml \
            Accessibility.js SnapZoneEditor.qml SnapZoneLogic.js snap_zone_profile.py \
            ToolMath.js UnitTool.qml RatioTool.qml ColorTool.qml CivilDate.js DateCalculator.qml TextTools.js TextCountTool.qml WorldClock.js WorldClockTool.qml \
            SplitMath.js SplitTool.qml RandomPick.js RandomTool.qml \
            CaptureState.qml CaptureHistory.js CaptureSurface.qml CapturePanel.qml capture.py RemoteState.qml RemotePanel.qml remote.py doctor.py \
            bridge.py wifi_nearby.py sleep_guard.py blur-capability.py BlurMonitor.qml design.js motion.js app-launch/AppLauncher.qml app-launch/qmldir icons/Fluent.js \
            recent_files.py standalone/pointer_settings.py PointerSettingsLogic.js PointerSettingsCard.qml RecentOpenLogic.js RecentFilesCard.qml FavoriteFoldersCard.qml FavoriteFolderLogic.js favorite_folders.py RecentFileView.js MagnifierCard.qml SystemTimeCard.qml SystemUpdatesCard.qml SystemUpdatesLogic.js FileBackupCard.qml DiskSpaceCard.qml StorageMeter.qml DiskHealthCard.qml DiskHealthLogic.js session_extras.py clipboard_event.py portal_picker.py cam16_hct.py colorize/LICENSE.txt SessionExtras.qml SessionExtrasCard.qml SessionExtrasLogic.js PalettePicker.qml ClipboardPasteGate.qml DockLiveThumbnail.qml ImeState.qml ImePopup.qml ImeCandidateList.qml ImeLookupLogic.js kimpanel_bridge.py TrayDrawer.qml TrayCollection.qml TrayCollectionContent.qml \
            app-icons/AppIcons.qml app-icons/qmldir app-icons/originals.py app-icons/IconPolicy.js \
            DisplayIdentifyState.qml OutputTestLogic.js SpeakerTestCard.qml speaker_test.py MicrophoneTestCard.qml microphone_test.py portal_record.py RecordingState.qml RecordingResults.qml native_record.py recording_result.py \
            BridgeProcess.qml DeviceState.qml AudioPrivacyState.qml AudioPrivacyLogic.js MediaPrivacyState.qml MediaPrivacyLogic.js PrivacyIndicator.qml PrivacyIndicatorWindow.qml AudioDeviceState.qml AudioDeviceLogic.js AudioDevicePanel.qml NotifierState.qml PairingPanel.qml \
            window-state/WindowStateLogic.js \
            standalone/StandaloneWindowMonitor.qml standalone/report_redaction.py standalone/diagnostic_report.py standalone/IdleInhibitState.qml standalone/LockScreen.qml standalone/LockScreenController.qml standalone/LockSurface.qml standalone/LockRouter.qml standalone/LogoutShortcut.qml standalone/LockScreenSettings.qml standalone/lock_capability.py standalone/NightLightState.qml standalone/NightLightSettings.qml standalone/NightLightLogic.js standalone/AutoRotateState.qml standalone/AutoRotateLogic.js standalone/ScreenIdleAdapter.qml standalone/StandaloneLogic.js standalone/AutoLockState.qml standalone/AutoLockMonitor.qml AutoLockCard.qml standalone/WorkspacePresetState.qml standalone/WorkspacePresetLogic.js standalone/PolkitAgentGate.qml standalone/PolkitAgentHost.qml standalone/PolkitPrompt.qml standalone/PolkitLogic.js standalone/backend.py standalone/compositor_ipc.py standalone/daemon.py standalone/gesture.sh standalone/session_profile.py standalone/session_diagnostics.py standalone/xwayland_notice.py standalone/session_supervisor.py standalone/session_start_guard.py standalone/recovery_ui.py standalone/recovery_ui_model.py standalone/settings_snapshots.py standalone/snapshot_ui_model.py standalone/RecoveryWindow.qml standalone/RecoverySnapshots.qml \
            pairing/backend/pairctl.py pairing/backend/windowpair.js \
            AppLab.qml AppLabState.qml AppLabTransport.qml WeatherSettings.qml WeatherWidget.qml \
            weather/WeatherScene.qml weather/WeatherProvider.qml weather/WeatherLogic.js weather/AnimatedWallpaper.qml \
            weather/VideoWallpaper.qml weather/WallpaperMedia.js \
            AudioMeterLogic.js BatteryIndicator.qml BridgeRequestLogic.js CalendarGrid.js ColorPreview.js ControlTileFinish.js ControlTileMark.qml \
            DockCandy.js mallow-kit/EdgeDetail.js EmptyStateLogic.js FocusGeometry.js GripGeometry.js IslandTimerDial.js LauncherShelf.js LevelGeometry.js \
            MascotExpression.js MediaPickerLogic.js MediaTimeline.js NetworkObservation.js NotificationPresentation.js PaletteSelection.js PolicySaveIntent.js \
            PreviewPolicy.js RowCapsule.js SegmentGeometry.js SettingIntent.js StatusChipLogic.js TextureMath.js TimerProgressDial.qml ToastGeometry.js ToolWell.qml \
            icons/check.svg standalone/SwitcherCandyFrame.js standalone/WallpaperComposition.js standalone/WallpaperPuff.qml \
            standalone/compositor_start_guard.py \
            ../apps/__init__.py ../apps/lab/__init__.py ../apps/lab/cli.py ../apps/lab/catalog.py ../apps/lab/file_io.py \
            ../apps/lab/icon_renderer.py ../apps/lab/manager.py ../apps/lab/storage.py ../apps/lab/theme_adapter.py \
            ../apps/gtk3/gtk.css.in ../source/palettes.json ../source/dark-palettes.json \
            ../apps/styles/Strawberry.qss ../apps/styles/StrawberryDark.qss ../apps/styles/Cream.qss ../apps/styles/CreamDark.qss \
            ../apps/styles/Lavender.qss ../apps/styles/LavenderDark.qss ../apps/styles/Mint.qss ../apps/styles/MintDark.qss \
            ../art/Strawberry-Portrait.svg ../art/Strawberry-Landscape.svg ../art/Cream-Portrait.svg ../art/Cream-Landscape.svg \
            ../art/Lavender-Portrait.svg ../art/Lavender-Landscape.svg ../art/Mint-Portrait.svg ../art/Mint-Landscape.svg \
            icons/apps.svg icons/home.svg icons/windows.svg icons/settings.svg icons/search.svg icons/bell.svg \
            icons/wifi.svg icons/bluetooth.svg icons/next.svg icons/back.svg icons/display.svg icons/battery.svg icons/moon.svg icons/pin.svg icons/lock.svg icons/logout.svg \
            icons/restart.svg icons/power.svg icons/play.svg icons/pause.svg icons/skip-next.svg icons/skip-back.svg icons/timer.svg icons/camera.svg icons/edit.svg icons/help.svg \
            icons/columns.svg icons/dismiss.svg icons/grid.svg icons/keyboard.svg icons/list.svg icons/palette.svg \
            icons/restore.svg icons/speaker.svg icons/microphone.svg icons/sun.svg icons/swap.svg icons/night-light.svg; do
    [ -f "$base/$file" ] && [ -r "$base/$file" ] || fail "배포 파일을 읽을 수 없습니다: $file"
done

# Plasma-only adapters are never required by the independent runtime.
if [ "${MARSHMALLOW_STANDALONE:-}" != 1 ]; then
for plasma_file in ClockWindowState.qml window-state/ActiveWindowState.qml window-state/ActiveWindowMonitor.qml window-state/qmldir \
                   window-state/KWinWindowFeed.qml window-state/windowstate.py window-state/windowstate.js \
                   NotificationAction.qml notification-center/NotificationCenter.qml notification-center/qmldir notification-center/open_history.py \
                   ../native-notifications/desktop_history.py; do
    [ -f "$base/$plasma_file" ] && [ -r "$base/$plasma_file" ] || fail "배포 파일을 읽을 수 없습니다: $plasma_file"
done
fi

# The explicit session mode takes precedence over inherited desktop names.
if [ "${MARSHMALLOW_STANDALONE:-}" = 1 ]; then
    [ "$mode" != "--restart" ] || fail '독립 세션에서는 공용 재시작을 사용할 수 없습니다. 현재 세션을 종료한 뒤 다시 실행하세요.'
    # Match standalone/start.sh and the compositor launcher's preflight.
    # A direct compositor launch also enters this shared script, without the
    # standalone wrapper having resolved and exported a daemon path first.
    daemon=${MARSHMALLOW_DAEMON:-}
    if [ -z "$daemon" ]; then
        if [ -f "$base/bin/marshmallow-daemon" ] && [ -x "$base/bin/marshmallow-daemon" ]; then
            daemon=$base/bin/marshmallow-daemon
        elif [ -f "${base%/*}/build/standalone-rust/release/marshmallow-daemon" ] && [ -x "${base%/*}/build/standalone-rust/release/marshmallow-daemon" ]; then
            daemon=${base%/*}/build/standalone-rust/release/marshmallow-daemon
        else
            daemon=marshmallow-daemon
        fi
    fi
    daemon=$(command -v "$daemon") || fail 'Rust 데몬을 빌드하고 MARSHMALLOW_DAEMON에 실행 파일 경로를 지정하세요.'
    # Resolve a relative executable before Quickshell can change directory.
    case "$daemon" in
        /*) ;;
        */*) daemon=$(CDPATH='' cd -- "$(dirname -- "$daemon")" && pwd -P)/${daemon##*/} ;;
        *) fail 'Rust 데몬은 실행 가능한 파일이어야 합니다.' ;;
    esac
    [ -f "$daemon" ] && [ -x "$daemon" ] || fail 'Rust 데몬은 실행 가능한 파일이어야 합니다.'
    export MARSHMALLOW_DAEMON="$daemon"
fi

if [ "$mode" != "--run" ] && [ "$mode" != "--restart" ]; then
    qs --version
    for font in rounded/NanumSquareRoundR.ttf rounded/NanumSquareRoundB.ttf SUIT-Variable.ttf; do
        [ -f "$base/../typography/$font" ] && [ -r "$base/../typography/$font" ] || echo "글꼴을 읽을 수 없어 대체 글꼴을 사용합니다: $font" >&2
    done
    if [ "${MARSHMALLOW_STANDALONE:-}" = 1 ]; then
        printf '독립 세션 Rust 데몬: %s\n' "$daemon"
        echo '파일 및 명령 점검 완료. 실제 컴포지터 연결은 standalone/start.sh --probe로 확인하세요.'
        exit 0
    fi
    python3 "$base/bridge.py" capabilities | python3 -c '
import json, sys
data = json.load(sys.stdin)
if not data["ok"]:
    raise SystemExit("KDE 기능을 확인할 수 없습니다.")
v = data["value"]
labels = {"Overview": "한눈에 보기", "Grid View": "데스크톱 격자", "Edit Tiles": "창 배치 편집"}
print("KWin 동작:", ", ".join(labels[key] for key in v["shortcuts"] if key in labels) or "현재 세션에서 확인할 수 없음")
print("기기 설정 페이지:", len(v["modules"]))
print("알림 센터 연결 모듈:", "있음" if v["notifications"] else "없음")
print("두 창 나란히:", "사용 가능" if v["pairing"] else "현재 세션에서 사용할 수 없음")'
    echo '점검 완료. 셸을 열려면 --run을 사용하세요.'
    exit 0
fi

case ${WAYLAND_DISPLAY:-} in
    /*) socket=$WAYLAND_DISPLAY ;;
    "") fail 'Wayland 세션 안에서 실행하세요. Plasma Wayland 또는 마시멜로 독립 세션이 필요합니다.' ;;
    *) case ${XDG_RUNTIME_DIR:-} in
           /*) socket=$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY ;;
           *) fail '절대 경로인 XDG_RUNTIME_DIR이 필요합니다.' ;;
       esac ;;
esac
[ -S "$socket" ] || fail '현재 세션의 Wayland 소켓을 열 수 없습니다.'
# Apps started from the shell inherit this environment. Pinning plain "wayland"
# makes Qt 5 apps without qt5-wayland and AppImages with a bundled Qt abort, so
# keep the user's value, or Qt 6's own Wayland choice, and only add a fallback.
case ${QT_QPA_PLATFORM:-} in
    wayland|wayland\;*) ;;
    "") [ "${XDG_SESSION_TYPE:-}" = wayland ] || export QT_QPA_PLATFORM='wayland;xcb' ;;
    *) export QT_QPA_PLATFORM="wayland;$QT_QPA_PLATFORM" ;;
esac
if [ "$mode" = "--restart" ]; then
    [ -r "$base/../touch_session.py" ] || fail '배포 파일을 읽을 수 없습니다: touch_session.py'
    python3 -B -c '
from pathlib import Path
import sys
shell = Path(sys.argv[1])
sys.path.insert(0, str(shell.parent.parent))
from touch_session import stop_shells
try:
    stop_shells(shell)
except (OSError, ValueError) as error:
    sys.exit(f"셸을 다시 시작하지 못했습니다. {error}")
' "$base/shell.qml" || fail '실행 중인 터치 셸을 종료하지 못해 다시 시작하지 않았습니다.'
fi
# Optional, locally baked shader pack. Never compile during shell launch.
# The QML loader checks this flag and the rendering API before loading.
unset MARSHMALLOW_LIQUID_SHADER
if shader_ready liquid; then
    export MARSHMALLOW_LIQUID_SHADER=1
fi
unset MARSHMALLOW_MOTION_BLUR_SHADER
if shader_ready motion-blur; then
    export MARSHMALLOW_MOTION_BLUR_SHADER=1
fi
unset MARSHMALLOW_GLASS_SHADER
if shader_ready glass; then
    export MARSHMALLOW_GLASS_SHADER=1
fi
unset MARSHMALLOW_SURFACE_GLASS_SHADER
if shader_ready surface-glass; then
    export MARSHMALLOW_SURFACE_GLASS_SHADER=1
fi
# Helpers must never write bytecode into the installed tree: the installer
# treats any new file there as a local modification and refuses to update.
export PYTHONDONTWRITEBYTECODE=1
bridge_pid=
# The Plasma compatibility name is shared on the user bus. Standalone
# KWin (or stale KDE environment in another compositor) must not claim it.
if [ "${MARSHMALLOW_STANDALONE:-}" != 1 ]; then
    case ":${XDG_CURRENT_DESKTOP:-}:" in
        *[Kk][Dd][Ee]*|*[Pp]lasma*)
            for daemon in "$base/bin/marshmallow-daemon" "$base/../build/standalone-rust/release/marshmallow-daemon"; do
                if [ -x "$daemon" ]; then
                    "$daemon" --shell-bus "$base/shell.qml" &
                    bridge_pid=$!
                    break
                fi
            done ;;
    esac
fi
cleanup_bridge() {
    if [ -n "$bridge_pid" ]; then
        kill "$bridge_pid" 2>/dev/null || :
        wait "$bridge_pid" 2>/dev/null || :
        bridge_pid=
    fi
}
# sh runs a trap only after its foreground command returns, so the shell runs
# in the background and is waited for: a signal sent to this script still
# reaches it, as it did when the script exec'ed qs directly.
shell_pid=
stop_shell() {
    if [ -n "$shell_pid" ]; then
        kill "$shell_pid" 2>/dev/null || :
        wait "$shell_pid" 2>/dev/null || :
        shell_pid=
    fi
}
guard_pid=
cleanup_guard() {
    if [ -n "$guard_pid" ]; then
        kill "$guard_pid" 2>/dev/null || :
        wait "$guard_pid" 2>/dev/null || :
        guard_pid=
    fi
}
trap 'cleanup_guard; stop_shell; cleanup_bridge' EXIT
trap 'exit 1' HUP INT TERM
qs --no-duplicate --path "$base/shell.qml" &
shell_pid=$!
if [ "${MARSHMALLOW_STANDALONE:-}" = 1 ] && [ "${MARSHMALLOW_SLEEP_GUARD:-}" = 1 ]; then
    python3 -B "$base/sleep_guard.py" watch &
    guard_pid=$!
fi
status=0
wait "$shell_pid" || status=$?
shell_pid=
exit "$status"
