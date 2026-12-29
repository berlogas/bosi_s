"""Сквозная проверка shell-скриптов бэкапа: backup -> verify -> restore.

Тесты работают только с временными каталогами (DATA_DIR/BOASI_BACKUP_DIR
передаются в окружении) и не трогают боевые данные. Если bash недоступен
(например, Windows без Git Bash), тесты пропускаются.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "scripts"


def _find_bash() -> str | None:
    candidates: list[str | None] = [os.environ.get("BOASI_TEST_BASH")]
    if sys.platform == "win32":
        candidates += [
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files\Git\usr\bin\bash.exe",
        ]
    else:
        candidates += [shutil.which("bash"), "/bin/bash", "/usr/bin/bash"]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if not path.is_file():
            continue
        if "system32" in str(path).lower():
            continue  # заглушка WSL без установленного дистрибутива
        return str(path)
    return None


BASH = _find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="нужен bash (Git Bash на Windows)")


def _env(data_dir: Path, backups: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "DATA_DIR": data_dir.as_posix(),
            "BOASI_MODE": "local",
            "BOASI_BACKUP_DIR": backups.as_posix(),
            "KEEP_BACKUPS": "0",
            "PYTHONIOENCODING": "utf-8",
            "MSYS_NO_PATHCONV": "1",
        }
    )
    return env


def _run(script: str, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [BASH, (SCRIPTS / script).as_posix(), *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    (data / "sessions" / "s1" / "files").mkdir(parents=True)
    (data / "sessions" / "s1" / "files" / "a.pdf").write_bytes(b"%PDF-1.4 test")
    db_path = data / "boasi.sqlite3"
    with sqlite3.connect(db_path) as con:
        con.execute("CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT NOT NULL)")
        con.execute("INSERT INTO users VALUES ('u1', 'admin')")
        con.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        con.execute("INSERT INTO alembic_version VALUES ('b8f1c2d3e4a5')")
    return data


def test_backup_verify_restore_roundtrip(tmp_path: Path, data_dir: Path) -> None:
    backups = tmp_path / "backups"
    env = _env(data_dir, backups)

    created = _run("backup.sh", [], env)
    assert created.returncode == 0, created.stdout + created.stderr
    archives = sorted(backups.glob("boasi-*.tar.gz"))
    assert len(archives) == 1
    archive = archives[0]
    assert archive.with_name(archive.name + ".sha256").exists()

    verified = _run("verify_backup.sh", [archive.as_posix()], env)
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert "пригоден" in verified.stdout

    target = tmp_path / "restore-target"
    target.mkdir()
    (target / "stale.txt").write_text("старые данные", encoding="utf-8")

    restored = _run(
        "restore.sh",
        [archive.as_posix(), "--force", "--target", target.as_posix()],
        env,
    )
    assert restored.returncode == 0, restored.stdout + restored.stderr
    assert not (target / "stale.txt").exists()
    assert (target / "sessions" / "s1" / "files" / "a.pdf").read_bytes() == b"%PDF-1.4 test"

    with sqlite3.connect(target / "boasi.sqlite3") as con:
        assert con.execute("SELECT username FROM users").fetchall() == [("admin",)]
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    # Страховочная копия прежнего состояния осталась рядом с архивом.
    assert list((backups / "pre-restore").glob("pre-restore-*.tar.gz"))


def test_corrupted_archive_is_rejected_before_cleanup(tmp_path: Path, data_dir: Path) -> None:
    backups = tmp_path / "backups"
    env = _env(data_dir, backups)

    created = _run("backup.sh", [], env)
    assert created.returncode == 0, created.stdout + created.stderr
    archive = next(backups.glob("boasi-*.tar.gz"))

    # Портим содержимое, не трогая .sha256: контрольная сумма обязана не сойтись.
    corrupted = tmp_path / "corrupted"
    corrupted.mkdir()
    broken = corrupted / archive.name
    payload = bytearray(archive.read_bytes())
    payload[len(payload) // 2] ^= 0xFF
    broken.write_bytes(bytes(payload))
    shutil.copyfile(
        archive.with_name(archive.name + ".sha256"),
        corrupted / (broken.name + ".sha256"),
    )

    verified = _run("verify_backup.sh", [broken.as_posix()], env)
    assert verified.returncode != 0

    target = tmp_path / "target"
    target.mkdir()
    marker = target / "keep-me.txt"
    marker.write_text("не должно удалиться", encoding="utf-8")

    restored = _run(
        "restore.sh", [broken.as_posix(), "--force", "--target", target.as_posix()], env
    )
    assert restored.returncode != 0
    assert marker.read_text(encoding="utf-8") == "не должно удалиться"


def test_data_dir_env_overrides_dotenv(tmp_path: Path, data_dir: Path) -> None:
    """DATA_DIR из окружения управляет бэкапом (нужно для cron и тестов)."""
    backups = tmp_path / "backups"
    env = _env(data_dir, backups)

    created = _run("backup.sh", [], env)
    assert created.returncode == 0, created.stdout + created.stderr
    archive = next(backups.glob("boasi-*.tar.gz"))
    import tarfile

    with tarfile.open(archive, "r:gz") as tar:
        names = tar.getnames()
    assert "./.backup-snapshot.sqlite3" in names
    assert "./sessions/s1/files/a.pdf" in names
