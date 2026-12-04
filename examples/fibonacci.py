"""Небольшой пример: функция, аннотации и обычный запуск файла."""

def fibonacci(count: int) -> list[int]:
    sequence = []
    a, b = 0, 1
    for _ in range(count):
        sequence.append(a)
        a, b = b, a + b
    return sequence


if __name__ == "__main__":
    numbers = fibonacci(12)
    print("Первые числа Фибоначчи:")
    print(*numbers, sep=", ")
