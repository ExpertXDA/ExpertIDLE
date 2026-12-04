# Исторический WPF-аудит, НЕ рабочий путь установки

Эти исправленные исходники не загружаются и не компилируются Setup.exe.
Callback называется OnLevelValueChanged. Сборочный скрипт tools/audit_legacy_wpf.ps1
явно добавляет System.Xaml.dll. Настоящий C#/WPF-прогон на Linux NOT_RUN.
Текущий GUI-host собирается заранее из windows/native/setup_host.c.
