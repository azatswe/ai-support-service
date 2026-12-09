"""Enforce package direction and keep every SQL/query/mutation boundary in app.db."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "Use explicit absolute imports for layer boundaries"
            yield node.module or ""


INNER_FILES = sorted([*(APP / "domain").rglob("*.py"), *(APP / "services").rglob("*.py")])


@pytest.mark.parametrize("path", INNER_FILES, ids=lambda p: str(p.relative_to(APP)))
def test_inner_layers_do_not_import_frameworks_or_adapters(path):
    allowed = ("app.domain",) if path.is_relative_to(APP / "domain") else ("app.domain", "app.services")
    if path.is_relative_to(APP / "services" / "ports"):
        allowed = ("app.domain", "app.services.ports")
    forbidden = {"fastapi", "starlette", "sqlalchemy", "openai", "pydantic", "pydantic_settings", "jwt", "cryptography", "pwdlib", "pyotp"}
    for name in imports(ast.parse(path.read_text())):
        assert name.split(".")[0] not in forbidden, (path, name)
        if name == "app" or name.startswith("app."):
            assert any(name == prefix or name.startswith(prefix + ".") for prefix in allowed), (path, name)


@pytest.mark.parametrize("path", sorted(APP.rglob("*.py")), ids=lambda p: str(p.relative_to(APP)))
def test_orm_and_sql_are_confined_to_database_package(path):
    if path.is_relative_to(APP / "db"):
        return
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for name in names:
                if name.startswith("sqlalchemy"):
                    # Composition may annotate an injected Session, but never query it.
                    assert path == APP / "dependencies.py", (path, name)
                    assert isinstance(node, ast.ImportFrom) and node.module == "sqlalchemy.orm"
                    assert [a.name for a in node.names] == ["Session"]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            assert node.func.attr not in {"execute", "executemany", "scalar", "scalars", "query", "add_all", "bulk_save_objects", "bulk_insert_mappings", "bulk_update_mappings"}, (path, node.lineno)
            if isinstance(node.func.value, ast.Name) and node.func.value.id in {"db", "session", "connection"}:
                assert node.func.attr not in {"add", "get", "delete", "commit", "rollback", "flush", "refresh", "begin", "connect"}, (path, node.lineno)


@pytest.mark.parametrize("package", ["endpoints", "middleware", "schemas", "security", "integrations"])
def test_outer_adapters_do_not_import_persistence(package):
    for path in (APP / package).rglob("*.py"):
        for name in imports(ast.parse(path.read_text())):
            assert not (name == "app.db" or name.startswith("app.db.")), (path, name)
    if package == "endpoints":
        for path in (APP / package).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    assert node.func.attr not in {"commit", "rollback", "flush", "refresh", "begin"}, (path, node.lineno)


def test_inner_layers_import_without_runtime_configuration():
    env = {key: value for key, value in os.environ.items()
           if key not in {"JWT_PRIVATE_KEY_PATH", "JWT_PUBLIC_KEY_PATH", "DATABASE_URL", "OPENAI_API_KEY"}}
    modules = [".".join(path.relative_to(ROOT).with_suffix("").parts) for path in INNER_FILES]
    code = f"import sys, importlib; sys.path.insert(0, {str(ROOT)!r}); [importlib.import_module(name) for name in {modules!r}]; assert 'app.config' not in sys.modules; assert 'sqlalchemy' not in sys.modules; assert 'fastapi' not in sys.modules"
    result = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, env=env, text=True, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_all_responsibilities_have_canonical_packages():
    for package in ("db", "db/models", "db/repositories", "services", "services/ports", "endpoints", "middleware", "security", "schemas", "domain", "integrations"):
        assert (APP / package / "__init__.py").is_file()
    for old in ("database", "models", "repositories", "application", "ports", "schemas", "security", "mfa", "ai", "domain"):
        assert not (APP / f"{old}.py").exists()
    assert not list((APP / "routers").glob("*.py"))


def test_authentication_and_services_share_canonical_session_dependency(db_engine):
    """An override of get_db remains authoritative across every work-unit factory."""
    import inspect
    from sqlalchemy.orm import Session
    from app.db.session import get_db
    from app.dependencies import get_work, get_account_work, get_auth_service, get_admin_service
    for factory in (get_work, get_account_work):
        parameter = inspect.signature(factory).parameters["db"]
        assert parameter.annotation.__metadata__[0].dependency is get_db
    with Session(db_engine) as db:
        support, accounts = get_work(db), get_account_work(db)
        assert support.db is accounts.db is db
        assert support.tickets.db is support.messages.db is support.faqs.db is db
        assert accounts.accounts.db is accounts.administration.db is db
        assert get_auth_service(accounts).work is accounts
        assert get_admin_service(accounts).work is accounts
