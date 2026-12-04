"""Built-in visual and motion presets for ExpertIDLE.

The goal is not to become a full theme marketplace. These presets provide a
small curated baseline: classic dark/light, firm Expert-branded variants and a
few special looks. Advanced users may still override individual switches and
colors through settings later.
"""
from __future__ import annotations

DEFAULT_THEME = 'Expert Night'
DEFAULT_ANIMATION_PRESET = 'Ultra'

_THEME_PRESETS = {
    'Expert Night': {
        'bg':'#090B12','panel':'#131521','raised':'#1B1E2F','hover':'#252A40',
        'line':'#30354B','muted':'#ACB2CD','faint':'#707A98','white':'#F3F5FF',
        'cyan':'#79DFFF','pink':'#FF99C8','violet':'#C8B6FF','green':'#A8DFC0','amber':'#F4D18F',
        'description':'Фирменная тёмная тема ExpertIDLE: глубокий фон, голубой и розовый акценты.'
    },
    'Expert Light': {
        'bg':'#F4F7FF','panel':'#FFFFFF','raised':'#F8FAFF','hover':'#EDF2FF',
        'line':'#D8E0F2','muted':'#59627E','faint':'#8B93AB','white':'#090B12',
        'cyan':'#2FB2EA','pink':'#FF6CAD','violet':'#8A6AFF','green':'#4CB88A','amber':'#CC8E1A',
        'description':'Светлая фирменная тема: чистый фон и мягкие фирменные акценты.'
    },
    'Classic Dark': {
        'bg':'#0F1117','panel':'#171B24','raised':'#202534','hover':'#2A3042',
        'line':'#353E54','muted':'#B0B7CC','faint':'#7C859E','white':'#F5F7FF',
        'cyan':'#6ED0FF','pink':'#E49AF3','violet':'#B7A9FF','green':'#9FDCB6','amber':'#E2BF72',
        'description':'Нейтральная тёмная тема без лишней выразительности.'
    },
    'Classic Light': {
        'bg':'#F6F7FB','panel':'#FFFFFF','raised':'#FCFCFE','hover':'#EEF1F7',
        'line':'#D6DBE8','muted':'#556079','faint':'#8993AB','white':'#0E1422',
        'cyan':'#289DE1','pink':'#D96AB8','violet':'#8578E6','green':'#3FAE86','amber':'#B98916',
        'description':'Базовая светлая тема для тех, кто любит видеть код на белом фоне.'
    },
    'System': {
        'bg':'#090B12','panel':'#131521','raised':'#1B1E2F','hover':'#252A40',
        'line':'#30354B','muted':'#ACB2CD','faint':'#707A98','white':'#F3F5FF',
        'cyan':'#79DFFF','pink':'#FF99C8','violet':'#C8B6FF','green':'#A8DFC0','amber':'#F4D18F',
        'description':'Следовать системной теме там, где это возможно; иначе использовать Expert Night.'
    },
    'Aurora': {
        'bg':'#0A0D18','panel':'#13182A','raised':'#1D2440','hover':'#293356',
        'line':'#364269','muted':'#B5BDDB','faint':'#7D88A8','white':'#F6F8FF',
        'cyan':'#7DE8FF','pink':'#FF92D1','violet':'#BFAFFF','green':'#95E3C5','amber':'#F6CF8B',
        'description':'Более выразительная голубо-розовая тема с акцентом на «северное сияние».'
    },
    'Midnight': {
        'bg':'#05070C','panel':'#0D1220','raised':'#161C30','hover':'#232A42',
        'line':'#2B344D','muted':'#A8B0CA','faint':'#67718D','white':'#F2F5FF',
        'cyan':'#71CFF7','pink':'#E68CC2','violet':'#B7ABFF','green':'#8FD2B0','amber':'#D8B56E',
        'description':'Очень тёмная тема с приглушёнными контрастами.'
    },
    'Monochrome': {
        'bg':'#101114','panel':'#17191E','raised':'#1D2028','hover':'#282C35',
        'line':'#353A46','muted':'#BCC1CF','faint':'#7A8294','white':'#F6F8FF',
        'cyan':'#C6D0E5','pink':'#D3C6DB','violet':'#BFC3D0','green':'#B9CEC1','amber':'#CCC1A5',
        'description':'Почти монохромная тема для минималистичного режима.'
    },
    'High Contrast Dark': {
        'bg':'#07080C','panel':'#10131C','raised':'#181C28','hover':'#23293A',
        'line':'#5B6A92','muted':'#E0E7FF','faint':'#9EA9C9','white':'#FFFFFF',
        'cyan':'#82E8FF','pink':'#FF9DD0','violet':'#D2C3FF','green':'#BAF3D6','amber':'#FFD993',
        'description':'Тёмная тема с повышенным контрастом границ и текста.'
    },
    'High Contrast Light': {
        'bg':'#FFFFFF','panel':'#FFFFFF','raised':'#F4F7FF','hover':'#EAF0FF',
        'line':'#8897C2','muted':'#1F2942','faint':'#57627F','white':'#090B12',
        'cyan':'#008FCC','pink':'#E0499B','violet':'#6E5BFF','green':'#1FA06C','amber':'#A66E00',
        'description':'Светлая высококонтрастная тема для максимальной читаемости.'
    },
}

_ANIMATION_PRESETS = {
    'Minimum': {
        'description':'Только базовая обратная связь и минимум движения.',
        'reduced_motion': False,
        'motion_quality': 'economy',
        'motion_speed': 0.85,
        'surface_animations': False,
        'interaction_animations': True,
        'tab_animations': False,
        'aurora_enabled': False,
        'palette_blur': False,
        'soft_shadows': False,
        'glass_enabled': True,
        'glass_density': 0.95,
    },
    'Balanced': {
        'description':'Красиво, но с умеренной нагрузкой. Для большинства устройств.',
        'reduced_motion': False,
        'motion_quality': 'auto',
        'motion_speed': 1.0,
        'surface_animations': True,
        'interaction_animations': True,
        'tab_animations': True,
        'aurora_enabled': True,
        'palette_blur': True,
        'soft_shadows': True,
        'glass_enabled': True,
        'glass_density': 0.86,
    },
    'Ultra': {
        'description':'Максимально выразительный режим. Полный набор визуальных эффектов.',
        'reduced_motion': False,
        'motion_quality': 'full',
        'motion_speed': 1.0,
        'surface_animations': True,
        'interaction_animations': True,
        'tab_animations': True,
        'aurora_enabled': True,
        'palette_blur': True,
        'soft_shadows': True,
        'glass_enabled': True,
        'glass_density': 0.82,
    },
}


def theme_names() -> list[str]:
    return list(_THEME_PRESETS)


def animation_names() -> list[str]:
    return list(_ANIMATION_PRESETS)


def theme_preset(name: str | None) -> dict:
    return dict(_THEME_PRESETS.get(name or DEFAULT_THEME, _THEME_PRESETS[DEFAULT_THEME]))


def animation_preset(name: str | None) -> dict:
    return dict(_ANIMATION_PRESETS.get(name or DEFAULT_ANIMATION_PRESET, _ANIMATION_PRESETS[DEFAULT_ANIMATION_PRESET]))


def apply_theme_colors(colors: dict, target: dict) -> None:
    for key, value in colors.items():
        if key != 'description':
            target[key] = value


def theme_description(name: str | None) -> str:
    return theme_preset(name).get('description', '')


def animation_description(name: str | None) -> str:
    return animation_preset(name).get('description', '')
