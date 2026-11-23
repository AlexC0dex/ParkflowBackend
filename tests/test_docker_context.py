from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_docker_test_target_sources_are_in_build_context():
    dockerignore_path = ROOT / ".dockerignore"
    if not dockerignore_path.is_file():
        pytest.skip("La comprobación del contexto solo aplica al checkout del repositorio.")
    ignored = {
        line.strip().lstrip("/").rstrip("/")
        for line in dockerignore_path.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    dockerfile = (ROOT / "Dockerfile").read_text()

    assert "tests" not in ignored
    assert "COPY --chown=app:app tests ./tests" in dockerfile
