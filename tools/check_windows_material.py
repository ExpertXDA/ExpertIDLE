"""Compare composited pixels over two controlled, app-owned backgrounds."""
from pathlib import Path
import argparse
import json
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    from expertidle.native_windows import BackdropBackend, enable_dpi_awareness
    enable_dpi_awareness()
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QApplication, QFrame, QWidget
    from PySide6.QtTest import QTest
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.window import Window
    from expertidle.storage import Settings

    app = QApplication([])
    assert app.platformName() == 'windows'
    apply_style(app)
    screen = app.primaryScreen()
    area = screen.availableGeometry()
    topmost = Qt.WindowType.WindowStaysOnTopHint
    background = QWidget(None, Qt.WindowType.FramelessWindowHint | topmost)
    background.setGeometry(area)
    background.show()
    backend = BackdropBackend()

    def pixels(window, positions):
        screen=window.screen()
        samples = []
        anchor = window.mapToGlobal(QPoint(0, 0)) - screen.geometry().topLeft()
        sentinel = QFrame(window)
        sentinel.setGeometry(12, 72, 12, 12)
        sentinel.setStyleSheet('background: #34fe72; border: 0;')
        sentinel.show()
        sentinel.raise_()
        for ink in ('#ed2020', '#123ee8'):
            background.setStyleSheet('background:' + ink)
            background.repaint()
            window.raise_()
            QTest.qWait(240)
            outer = area.topLeft() - screen.geometry().topLeft()
            control = screen.grabWindow(0, outer.x()+4, outer.y()+4, 1, 1).toImage()
            assert control.pixelColor(0, 0).name() == ink, 'controlled backdrop is obscured'
            def at(x, y):
                pixmap = screen.grabWindow(0, anchor.x()+x, anchor.y()+y, 1, 1)
                return pixmap.toImage().pixelColor(0, 0).name()

            assert at(18, 78) == '#34fe72', 'test window is obscured'
            samples.append([at(x, y) for x, y in positions])
        sentinel.hide()
        return samples

    result = {}
    with tempfile.TemporaryDirectory() as profile:
        window = Window(Settings(Path(profile)), restore=False)
        try:
            window.setWindowFlag(topmost)
            window.resize(1080, 720)
            window.move(area.topLeft() + QPoint(40, 35))
            window.show()
            window.activateWindow()
            QTest.qWait(500)
            positions = [(96, 20), (8, 94), (680, 110), (800, window.height() - 48), (190, 130)]
            controller = window._native_backdrop
            result['workspace'] = {
                'sample_points': positions, 'dwm': controller.result.to_dict(),
                'samples': pixels(window, positions),
                'alpha': window.windowHandle().format().alphaBufferSize(),
                'layered': backend.api.layered(int(window.winId())),
            }
            if args.verify:
                from expertidle.visual_settings import animation_preset
                first, second = result['workspace']['samples']
                assert result['workspace']['layered'] and result['workspace']['alpha'] == 8
                assert controller.result.effective == 'transparent'
                assert first[0] == second[0], 'opaque title must not be faded'
                assert first[3] != second[3], 'background must be visible through workspace'
                def separation(left,right):
                    return sum(abs(int(left[i:i+2],16)-int(right[i:i+2],16)) for i in (1,3,5))
                default_tint=separation(first[3],second[3])
                window.apply_preferences({'window_tint':40})
                QTest.qWait(170)
                first,second=pixels(window,positions)
                lighter_tint=separation(first[3],second[3])
                assert 0<default_tint<lighter_tint, (default_tint,lighter_tint)
                window.apply_preferences({'window_tint':76})
                QTest.qWait(170)
                result['tint']={'default_background_delta':default_tint,'light_background_delta':lighter_tint}
                assert window.grab().save(str(args.output / 'workspace.png'))
                from expertidle.qtui.preferences import PreferencesDialog
                from shiboken6 import isValid
                preview=PreferencesDialog(window,window.data,'motion')
                preview.show()
                QTest.qWait(360)
                preview.preview_surface()
                dialog=preview._surface_preview
                QTest.qWait(380)
                layer=window.surface_transitions.materials[id(dialog)]
                assert layer.image is not None and layer.refresh_count>0
                dialog_id=id(dialog)
                dialog.reject()
                assert not dialog.isVisible()
                ghosts=[g for g in window.surface_transitions.ghosts if isValid(g) and g.owner==dialog_id]
                assert len(ghosts)==1 and ghosts[0].isWindow()
                ghost=ghosts[0]
                assert ghost.windowFlags()&Qt.WindowType.WindowTransparentForInput
                QTest.qWait(60)
                assert ghost.isVisible() and 0<ghost.progress<1
                assert ghost.grab().toImage().pixelColor(ghost.width()//2,ghost.height()//2).alpha()>0
                assert ghost.grab().save(str(args.output/'dialog-closing.png'))
                QTest.qWait(260)
                assert not isValid(ghost) or not ghost.isVisible()
                preview.reject()
                QTest.qWait(350)
                result['close_dialog']='PASS'

                window.apply_preferences({'animation_preset':'Minimum',
                                          'animation_effects':animation_preset('Minimum'),
                                          'motion_quality':'economy'})
                window.activateWindow()
                QTest.qWait(130)
                QTest.keyClick(window,Qt.Key.Key_F1)
                help_window=window._help_dialog
                assert help_window.isVisible()
                QTest.mouseClick(help_window._expert_chrome.close_button,Qt.MouseButton.LeftButton)
                assert not help_window.isVisible()
                QTest.qWait(60)
                help_ghost=next(g for g in window.surface_transitions.ghosts if isValid(g) and g.owner==id(help_window))
                assert help_ghost.motion_effect=='dialog_close' and 0<help_ghost.progress<1
                assert help_ghost.image.width()<=920
                help_frame=help_ghost.grab()
                help_image=help_frame.toImage()
                assert help_image.pixelColor(help_image.width()//2,help_image.height()//2).alpha()>0
                assert help_frame.save(str(args.output/'help-closing.png'))
                window.show_help()
                assert window._help_dialog is help_window and help_window.isVisible()
                assert help_ghost.finished
                help_window.reject()
                QTest.qWait(270)
                result['close_help_minimum']='PASS'

                from expertidle.qtui.about_dialog import AboutDialog
                about=AboutDialog(window)
                about.open()
                QTest.qWait(70)
                QTest.keyClick(about,Qt.Key.Key_Escape)
                assert not about.isVisible()
                QTest.qWait(65)
                assert any(isValid(g) and g.owner==id(about) and 0<g.progress<1
                           for g in window.surface_transitions.ghosts)
                QTest.qWait(260)
                about.deleteLater()
                result['close_about_escape']='PASS'

                window.apply_preferences({'motion_quality':'auto'})
                hwnd = int(window.winId())
                for mode in ('off', 'acrylic', 'mica'):
                    window.apply_preferences({'windows_backdrop': mode})
                    QTest.qWait(170)
                    assert not backend.api.layered(hwnd), mode
                    result[mode] = controller.result.to_dict()
                    if mode == 'off':
                        first, second = pixels(window, positions)
                        assert first == second, 'opaque mode leaked the backdrop'
                    elif backend.capabilities().build >= 22621:
                        assert controller.result.applied, (mode, controller.result)
                window.apply_preferences({'windows_backdrop': 'auto', 'animation_preset': 'Minimum',
                                          'animation_effects': animation_preset('Minimum'),
                                          'motion_speed': 1., 'reduced_motion': False})
                QTest.qWait(240)
                assert backend.api.layered(hwnd)
                QTest.mouseClick(window.main_chrome.close_button, Qt.MouseButton.LeftButton)
                QTest.qWait(50)
                opacity = window.windowOpacity()
                assert window.isVisible() and 0 < opacity < 1, opacity
                QTest.qWait(390)
                assert not window.isVisible(), 'window did not close after transition'
                result['close_minimum'] = {'status':'PASS', 'mid_transition_opacity': opacity}
        finally:
            window.shutdown()
            window.hide()
    background.close()
    (args.output / 'pixels.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
