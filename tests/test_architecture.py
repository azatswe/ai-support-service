"""Keep the dependency direction explicit as the support module evolves."""

import ast
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("module, allowed", [
    ("domain", set()),
    ("ports", {"app.domain"}),
    ("application", {"app.domain", "app.ports"}),
])
def test_inner_layers_do_not_import_frameworks_or_adapters(module, allowed):
    tree = ast.parse((ROOT / "app" / f"{module}.py").read_text())
    forbidden = {"fastapi", "sqlalchemy", "openai", "pydantic", "pydantic_settings"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "Use explicit absolute imports for layer boundaries"
            imports = [node.module or ""]
        else:
            continue
        for name in imports:
            assert name.split(".")[0] not in forbidden, (module, name)
            if name == "app" or name.startswith("app."):
                assert name in allowed, (module, name)


def test_inner_layers_import_without_runtime_configuration():
    env = {key: value for key, value in os.environ.items()
           if key not in {"JWT_PRIVATE_KEY_PATH", "JWT_PUBLIC_KEY_PATH", "DATABASE_URL", "OPENAI_API_KEY"}}
    result = subprocess.run(
        [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); import app.domain, app.ports, app.application; assert 'app.config' not in sys.modules"],
        cwd=ROOT, env=env, text=True, capture_output=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
