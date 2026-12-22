import sys
import traceback


def main():
    try:
        from tone_relay.desktop import main as launch
        launch()
    except Exception:
        if sys.platform == 'darwin':
            show_startup_error(traceback.format_exc())
        raise


def show_startup_error(details):
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication([])
        app.setApplicationName('Huewright')
        dialog = QMessageBox(QMessageBox.Icon.Critical, 'Huewright 啟動失敗',
                             '開啟程式時發生錯誤。「顯示詳細資訊」可查看錯誤內容。')
        dialog.setDetailedText(details)
        dialog.exec()
    except Exception as error:
        print(f'Huewright: {error}', file=sys.stderr)

if __name__ == '__main__':
    main()
