"""Демонстрация фирменной палитры и индикатора выполнения."""
from time import sleep

palette = {
    "Голубой": "#79DFFF",
    "Розовый": "#FF99C8",
    "Чёрный": "#090B12",
    "Белый": "#F3F5FF",
    "Светло-фиолетовый": "#C8B6FF",
}

for name, color in palette.items():
    print(f"{name:20} {color}")
    sleep(0.25)

print("ExpertIDLE: твой код, твои цвета.")
