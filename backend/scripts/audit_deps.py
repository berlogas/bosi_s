"""Проверка зависимостей backend через pip-audit.

Игнорируемые уязвимости:

* PYSEC-2026-4403, PYSEC-2026-4404, PYSEC-2026-4405, PYSEC-2026-4406 (orjson).
  orjson приходит транзитивно через fhlmi (paper-qa) и не используется в коде
  boasi_s; сам fhlmi (пакет lmi) его тоже не импортирует. Исправленных версий
  orjson на PyPI пока нет, а удалить пакет нельзя — fhlmi объявляет его в
  зависимостях. Убирать игнор после выхода исправленного orjson или обновления
  fhlmi, снявшего зависимость.

* CVE-2026-145808 / GHSA-p9cj-vqc4-6qf6 (transformers < 5.25.0).
  Уязвимость находится в команде `transformers serve` (эндпоинты /load_model и
  /v1/audio/transcriptions); boasi_s её не запускает. Обновление до 5.25+
  требует huggingface-hub>=2.4, что конфликтует с цепочкой
  fhlmi==1.12.1 -> litellm==1.109.0 -> huggingface-hub<2.0. Убирать игнор
  после обновления fhlmi/litellm, разрешающего huggingface-hub 2.x.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

IGNORED_VULNS = (
    "PYSEC-2026-4403",
    "PYSEC-2026-4404",
    "PYSEC-2026-4405",
    "PYSEC-2026-4406",
    "CVE-2026-145808",
)


def main() -> int:
    lock = Path(__file__).resolve().parent.parent / "requirements.lock"
    cmd = [
        sys.executable,
        "-m",
        "pip_audit",
        "-r",
        str(lock),
        "--no-deps",
        "--disable-pip",
    ]
    for vuln_id in IGNORED_VULNS:
        cmd.extend(["--ignore-vuln", vuln_id])
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
