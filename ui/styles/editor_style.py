"""The dock's existing palette and spacing for nonmodal widget/layout editors."""
from qgis.PyQt.QtGui import QColor, QPalette

from .mockup_design import plugin_is_dark, tokens


def style_editor(dialog):
    palette = tokens(plugin_is_dark(dialog.parentWidget() or dialog))
    dialog.setProperty("fm_own_style", True)
    native = QPalette(dialog.palette())
    for role, name in ((QPalette.ColorRole.Window, "fm_bg"), (QPalette.ColorRole.WindowText, "fm_text"),
                       (QPalette.ColorRole.Base, "fm_field"), (QPalette.ColorRole.Text, "fm_text"),
                       (QPalette.ColorRole.Button, "fm_field"), (QPalette.ColorRole.ButtonText, "fm_text"),
                       (QPalette.ColorRole.Highlight, "fm_active"), (QPalette.ColorRole.HighlightedText, "fm_text")):
        native.setColor(role, QColor(palette[name]))
    dialog.setPalette(native)
    dialog.setStyleSheet(_sheet(palette))


def _sheet(palette):
    # Plain replacement: CSS's own braces are not formatting placeholders.
    sheet = """
        QDialog { background: {fm_bg}; color: {fm_text}; }
        QLabel { background: transparent; color: {fm_text}; padding: 0px; }
        QLineEdit, QComboBox, QDoubleSpinBox, QListWidget, QTreeWidget {
            background: {fm_field}; color: {fm_text}; border: 1px solid {fm_field_border};
            border-radius: 4px; padding: 4px; min-height: 20px;
        }
        QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QListWidget:focus, QTreeWidget:focus {
            border-color: {fm_accent};
        }
        QListWidget::item, QTreeWidget::item { min-height: 24px; }
        QHeaderView::section { background: {fm_header}; color: {fm_text}; padding: 4px; border: none; }
        QPushButton {
            background: {fm_field}; color: {fm_text}; border: 1px solid {fm_field_border};
            border-radius: 4px; padding: 4px 10px; min-height: 24px;
        }
        QPushButton:hover { background: {fm_hover}; border-color: {fm_accent}; }
        QPushButton[fm_widget_kind="true"]:checked {
            background: {fm_active}; border-color: {fm_accent}; font-weight: bold;
        }
        QPushButton[fm_widget_kind="true"]:focus {
            border: 2px solid {fm_accent}; padding: 3px 9px;
        }
        QFrame#frame_dashboard_widget_preview {
            background: {fm_field}; border: 1px solid {fm_field_border}; border-radius: 6px;
        }
        QLabel#label_dashboard_widget_preview_title { font-weight: bold; }
        QPushButton:default { background: {fm_accent}; color: {fm_accent_text}; }
        QPushButton:disabled { background: {fm_bg}; color: {fm_text_disabled}; }
    """
    for key, value in palette.items():
        sheet = sheet.replace("{" + key + "}", value)
    return sheet
