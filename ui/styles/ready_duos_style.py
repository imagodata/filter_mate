"""The page of the ready duos (ui/widgets/ready_duos_page.py) in the colours of the dock, light or dark."""
from .mockup_design import apply_tokens


def sheet(dark: bool) -> str:
    return apply_tokens(_SHEET, dark)


_SHEET = """
    QFrame#frame_ready_duos, QWidget#widget_ready_duos, QScrollArea#scroll_ready_duos {
        background: {fm_bg}; border: none;
    }
    QLabel { background: transparent; color: {fm_text}; padding: 0px; border: none; }
    QLabel[fm_muted="true"] { color: {fm_text_muted}; }
    QLabel[fm_strong="true"] { font-weight: 600; }
    QLabel#label_ready_duos_title { font-size: 15px; }
    QFrame#line_ready_duos { background: {fm_group_border}; border: none; }
    QFrame#frame_duo_offer { background: {fm_group}; border: 1px solid {fm_group_border}; border-radius: 6px; }
    QFrame#frame_duo_offer[fm_on="true"] { background: {fm_active}; border-color: {fm_active_border}; }
    QFrame#frame_duo_offer QWidget { background: transparent; }
    QRadioButton, QCheckBox { color: {fm_text}; background: transparent; spacing: 6px; }
    QPushButton {
        background: {fm_field}; color: {fm_text}; border: 1px solid {fm_field_border}; border-radius: 4px;
        padding: 0px 12px; min-height: 32px;
    }
    QPushButton:hover { border-color: {fm_accent}; }
    QPushButton:focus { border-color: {fm_accent}; }
    QPushButton[fm_main="true"] { background: {fm_accent}; color: {fm_accent_text}; font-weight: 600; border: none; }
    QPushButton:disabled { color: {fm_text_disabled}; background: {fm_bg}; }
    QPushButton#pushButton_ready_duos_close {
        background: transparent; border: none; font-size: 16px; padding: 0px; min-height: 24px;
    }
    QPushButton#pushButton_ready_duos_close:hover, QPushButton#pushButton_ready_duos_close:focus {
        background: {fm_hover}; border-radius: 4px;
    }
"""
