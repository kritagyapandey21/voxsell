"""Schema guardrails that run without a database."""
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.models import Base


def test_all_tables_compile_to_postgres_ddl():
    dialect = postgresql.dialect()
    for table in Base.metadata.sorted_tables:
        CreateTable(table).compile(dialect=dialect)
        for index in table.indexes:
            CreateIndex(index).compile(dialect=dialect)


def test_every_business_table_is_tenant_scoped():
    """Multi-tenancy guard: a new table without tenant_id fails CI."""
    for name, table in Base.metadata.tables.items():
        if name != "tenants":
            assert "tenant_id" in table.c, f"{name} is missing tenant_id"


def test_expected_tables_exist():
    expected = {
        "tenants", "users", "leads", "contacts", "deals", "notes", "tasks", "calls",
        "call_turns", "availability_slots", "appointments", "kb_documents", "kb_chunks",
    }
    assert expected == set(Base.metadata.tables)
