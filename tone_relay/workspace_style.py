"""A consistent visual hierarchy and visible keyboard focus for the editor shell."""

WORKSPACE_STYLE = '''
QFrame#WorkspaceTabs { background: #1c1e20; border-bottom: 1px solid #34373a; }
QPushButton#WorkspaceTab { background: transparent; color: #c8cac9; border-color: transparent;
                           padding: 6px 11px; font-weight: 650; }
QPushButton#WorkspaceTab:hover { background: #2c2e31; color: #fff6eb; }
QPushButton#WorkspaceTab:checked { background: #3a3128; border-color: #795d3f; color: #ffdbad; }
QPushButton#ToolSearchButton { text-align: left; min-width: 122px; padding-left: 14px;
                               color: #e7e0d6; background: #26282b; border-color: #43464a; }
QPushButton#ToolSearchButton:hover { border-color: #ae8d66; background: #2e3033; }
QPushButton:focus, QPushButton#Tab:focus, QPushButton#Quiet:focus,
QPushButton#Primary:focus, QPushButton#WorkspaceTab:focus, QPushButton#ToolSearchButton:focus,
QComboBox:focus, QLineEdit:focus, QDoubleSpinBox:focus { border-color: #ecba81; }
QPushButton#Quiet:checked { color: #ffdbad; background: #3a3128; border-color: #795d3f; }
QSplitter::handle { background: #1e2022; }
QSplitter::handle:hover { background: #9a7854; }
QWidget#CatalogBar { border-top: 1px solid #303336; background: #1c1e20; }
/* ---- Studio 2.4: quieter, denser develop-application look ---- */
QWidget { font-size: 12px; }
QWidget#Shell, QFrame#Top, QFrame#Footer { background: #1b1c1e; }
QFrame#Side { background: #202124; border: 0; border-right: 1px solid #2c2e31; }
QWidget#Pane, QFrame#Stage { background: #141516; }
QLabel#Brand { font-size: 15px; font-weight: 650; letter-spacing: .3px; }
QLabel#Heading { font-size: 14px; font-weight: 650; color: #ececec; }
QLabel#Section { font-size: 12px; font-weight: 650; color: #dedede; }
QLabel#Muted { color: #a4a7aa; }
QLabel#Meta { color: #8f9396; font-size: 11px; }
QPushButton { background: #2a2c2f; border: 1px solid #36393d; border-radius: 4px; padding: 5px 10px;
              color: #e4e4e4; min-height: 14px; }
QPushButton:hover { background: #33363a; border-color: #4a4e53; }
QPushButton:pressed, QPushButton:checked { background: #3a3d42; border-color: #5a5f65; color: #ffffff; }
QPushButton#Quiet { background: transparent; border-color: transparent; color: #b4b7ba; }
QPushButton#Quiet:hover { background: #2c2e31; color: #f0f0f0; }
QPushButton#Primary { border-radius: 4px; }
QFrame#WorkspaceTabs { background: #1b1c1e; border-bottom: 1px solid #2c2e31; }
QPushButton#WorkspaceTab { background: transparent; color: #a9acaf; border: 0; border-bottom: 2px solid transparent;
                           border-radius: 0; padding: 7px 12px 6px 12px; font-weight: 600; }
QPushButton#WorkspaceTab:hover { color: #f2f2f2; background: transparent; }
QPushButton#WorkspaceTab:checked { color: #ffffff; background: transparent; border-bottom: 2px solid #e2b27a; }
QPushButton#PanelToggle { background: transparent; border: 0; color: #9da1a5; padding: 4px 7px; font-size: 14px; }
QPushButton#PanelToggle:hover { color: #ffffff; background: #2c2e31; }
QPushButton#PanelToggle:checked { color: #e2b27a; background: transparent; }
QSlider::groove:horizontal { background: #45484c; height: 2px; border-radius: 1px; }
QSlider::sub-page:horizontal { background: #45484c; }
QSlider::handle:horizontal { background: #cfd1d3; width: 10px; height: 10px; margin: -4px 0; border-radius: 5px; }
QSlider::handle:horizontal:hover { background: #ffffff; }
QSlider::handle:horizontal:disabled { background: #5b5e62; }
QDoubleSpinBox { background: transparent; border: 1px solid transparent; color: #d9d9d9; padding: 1px 3px; font-size: 12px; }
QDoubleSpinBox:hover { border-color: #3a3d41; }
QDoubleSpinBox:focus { background: #25272a; border-color: #e2b27a; }
QComboBox, QLineEdit { background: #25272a; border: 1px solid #36393d; border-radius: 4px; padding: 4px 7px; }
QPushButton#FoldHeader { text-align: left; background: transparent; border: 0; border-radius: 0;
                         padding: 9px 2px 8px 2px; font-size: 12px; font-weight: 650; color: #e8e8e8; }
QPushButton#FoldHeader:hover { color: #ffffff; background: #24262a; }
QPushButton#FoldHeader:checked { background: transparent; color: #ffffff; }
QFrame#FoldRule { background: #2c2e31; }
QPushButton#FoldHeaderSub { text-align: left; background: transparent; border: 0; border-radius: 0;
    padding: 6px 2px 6px 0; color: #c4c7ca; font-size: 12px; font-weight: 600; }
QPushButton#FoldHeaderSub:hover { color: #ffffff; }
QPushButton#FoldHeaderSub:checked { background: transparent; color: #e6e7e8; }
QPushButton#FoldReset { background: transparent; border: 0; padding: 4px 6px; color: #8d9195; font-size: 11px; }
QPushButton#FoldReset:hover { color: #e8a33d; }
QPushButton#FoldReset:disabled { color: #4b4e52; }
QLabel#SubHead { color: #9a9ea2; font-size: 11px; font-weight: 600; padding-top: 6px; }
QPushButton#Segment { background: #25272a; border: 1px solid #36393d; border-radius: 0; padding: 4px 6px;
                      color: #b4b7ba; font-size: 11px; }
QPushButton#Segment:checked { background: #3d4045; color: #ffffff; border-color: #50545a; }
QTabBar::tab { font-size: 12px; }
QScrollBar:vertical { width: 6px; }
QSplitter::handle { background: #1b1c1e; }
QSplitter::handle:hover { background: #6e6457; }
QLabel#Notice { background: #2f2a22; color: #e9cfa8; border: 1px solid #54462f; border-radius: 4px; padding: 7px 9px; font-size: 11px; }

QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 13px; height: 13px; border: 1px solid #5a5d61; border-radius: 3px; background: #1b1c1e; }
QCheckBox::indicator:hover { border-color: #8a8d91; }
QCheckBox::indicator:checked { background: #d9a35b; border-color: #d9a35b; image: none; }
QCheckBox::indicator:disabled { border-color: #36383b; background: #191a1b; }

QPushButton#EdgeToggle { background: rgba(40, 42, 45, 200); color: #9a9da1; border: 1px solid #34373a; border-radius: 3px; padding: 0; font-size: 11px; min-height: 0; min-width: 0; }
QPushButton#EdgeToggle:hover { background: #3a3d41; color: #f0e6d6; border-color: #6e6457; }
'''
