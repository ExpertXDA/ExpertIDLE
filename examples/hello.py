"""Нажми F5. Ответь в консоли под редактором."""
from random import randint


def greet(name: str) -> str:
    return f"Привет, {name}!"


if __name__ == "__main__":
    name = input("Как тебя зовут? ")
    print(greet(name))
    lucky_number = randint(1, 100)
    print(f"Твоё случайное число: {lucky_number}")
    print("Редактор готов. Можно писать код.")

# После запуска переменные доступны в консоли:
# >>> name
# >>> lucky_number * 2
