"""Expert Night · небольшой проект для проверки новой рабочей среды."""
from dataclasses import dataclass


@dataclass
class Palette:
    name: str
    colors: list[str]


def describe(palette: Palette) -> dict:
    """Поставь точку останова слева и нажми Ctrl+F5."""
    result = {
        "name": palette.name,
        "colors": palette.colors,
        "count": len(palette.colors),
    }
    return result


expert = Palette(
    "Expert Night",
    ["#79DFFF", "#FF99C8", "#090B12", "#F3F5FF", "#C8B6FF"],
)
summary = describe(expert)
print("ExpertIDLE / Qt")
print(summary)
print("Выдели строку ниже и нажми Shift+Enter:")
# print(summary["colors"])
