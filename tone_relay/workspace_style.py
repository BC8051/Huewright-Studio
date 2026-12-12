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
'''
