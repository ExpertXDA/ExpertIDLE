"""Запусти через «Запустить с Insights», затем открой «Визуализация алгоритма»."""

numbers = [7, 2, 5, 1, 4]

for right in range(len(numbers) - 1, 0, -1):
    for index in range(right):
        if numbers[index] > numbers[index + 1]:
            numbers[index], numbers[index + 1] = numbers[index + 1], numbers[index]

print(numbers)
